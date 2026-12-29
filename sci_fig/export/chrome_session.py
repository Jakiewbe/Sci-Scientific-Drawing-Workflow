"""Persistent headless Chrome/Edge DevTools (CDP) preview rasterizer.

Designed strictly for fast interactive preview / inspection PNG rasterization
(`fast_preview=True`). Publication PDF and 600 DPI TIFF exports MUST remain on
the fresh isolated subprocess paths in `sci_fig.export.publication`.

Zero external networking or WebSocket dependencies: communicates strictly over
loopback `127.0.0.1` using a compact stdlib RFC 6455 WebSocket client.
"""
from __future__ import annotations

import atexit
import base64
import collections
import hashlib
import io
import json
import math
import os
import re
import shutil
import socket
import struct
import subprocess
import tempfile
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any, Deque, Dict, List, Optional, Tuple
from xml.etree import ElementTree as ET

import psutil
from PIL import Image

from sci_fig.backends.capabilities import find_chrome_bin

_WS_GUID = "258EAFA5-E914-47DA-95CA-C5AB0DC85B11"
_DEVTOOLS_PORT_RE = re.compile(
    r"DevTools listening on ws://(?:127\.0\.0\.1|localhost|\[::1\]):(\d+)/"
)
_LOOPBACK_HOSTS = frozenset({"127.0.0.1", "localhost", "::1"})
_MASK_CHUNK_BYTES = 65536


class ChromeSessionUnavailable(RuntimeError):
    """Raised when persistent headless Chrome CDP cannot start or serve frames."""


class _CdpCommandError(RuntimeError):
    """Raised when a CDP command returns a protocol-level error payload."""


class _JsEvalError(RuntimeError):
    """Raised when CDP Runtime.evaluate throws a JavaScript exception."""


_SVG_NS = "http://www.w3.org/2000/svg"
_XLINK_NS = "http://www.w3.org/1999/xlink"
_XML_NS = "http://www.w3.org/XML/1998/namespace"
_EVAL_CSP = (
    "default-src 'none'; img-src data:; style-src 'unsafe-inline'; "
    "font-src 'none'; connect-src 'none'; script-src 'none';"
)
_BLOCKED_CDP_URLS = (
    "http://*",
    "https://*",
    "file://*",
    "ftp://*",
    "ws://*",
    "wss://*",
)
_DANGEROUS_SVG_TAGS = frozenset({
    "script",
    "foreignobject",
    "iframe",
    "object",
    "embed",
    "audio",
    "video",
    "animate",
    "animatemotion",
    "animatetransform",
    "animatecolor",
    "set",
    "handler",
    "discard",
    "link",
    "meta",
    "base",
    "applet",
    "frame",
    "frameset",
    "canvas",
    "portal",
})
_URL_ATTRS = frozenset({
    "href",
    "src",
    "srcset",
    "poster",
    "action",
    "formaction",
    "background",
    "ping",
    "cite",
    "codebase",
})
_STYLE_URL_ATTRS = frozenset({
    "fill",
    "stroke",
    "filter",
    "clip-path",
    "mask",
    "marker",
    "marker-start",
    "marker-mid",
    "marker-end",
    "cursor",
    "shape-inside",
    "shape-subtract",
})
_XML_DECL_RE = re.compile(r"^\s*<\?xml[^>]*\?>\s*", re.IGNORECASE)
_ENTITY_DECL_RE = re.compile(r"<!\s*ENTITY\b", re.IGNORECASE)
_DOCTYPE_SUBSET_RE = re.compile(r"<!\s*DOCTYPE\b[^>\[]*\[", re.IGNORECASE)
_DOCTYPE_SIMPLE_RE = re.compile(r"<!\s*DOCTYPE\b[^>]*>", re.IGNORECASE)
_SAFE_FRAGMENT_RE = re.compile(r"""^#[^\s"'<>()\\]+$""")
_SAFE_DATA_IMG_RE = re.compile(
    r"^data:image/(?:png|jpeg);base64,[A-Za-z0-9+/=\s]+$", re.IGNORECASE
)
_SCRIPT_URI_RE = re.compile(r"(?:javascript|vbscript)\s*:", re.IGNORECASE)
_CSS_COMMENT_RE = re.compile(r"/\*.*?\*/", re.DOTALL)
_CSS_HEX_ESC_RE = re.compile(r"\\([0-9a-fA-F]{1,6})\s?")
_CSS_CHAR_ESC_RE = re.compile(r"\\([^\r\n0-9a-fA-F])")
_CSS_IMPORT_RE = re.compile(
    r"""@import\s+(?:url\s*\([^)]*\)|"[^"]*"|'[^']*'|[^;{}\r\n]+)(?:\s+[^;{}\r\n]*)?(?:;|\r?\n|$)""",
    re.IGNORECASE,
)
_CSS_IMPORT_FALLBACK_RE = re.compile(r"@import\b[^;{}\r\n]*;?", re.IGNORECASE)
_CSS_FONT_FACE_RE = re.compile(r"@font-face\s*\{[^}]*\}", re.IGNORECASE | re.DOTALL)
_CSS_URL_RE = re.compile(r"url\s*\(([^)]*)\)", re.IGNORECASE)
_CSS_IMAGE_SET_RE = re.compile(r"(?:-webkit-)?image-set\s*\([^)]*\)", re.IGNORECASE)


def _split_qname(name: str) -> Tuple[str, str]:
    if name.startswith("{") and "}" in name:
        ns, local = name[1:].split("}", 1)
        return ns, local
    return "", name


def _has_script_uri(value: str) -> bool:
    compact = re.sub(r"[\x00-\x20]+", "", value)
    return bool(_SCRIPT_URI_RE.search(compact))


def _is_safe_href_value(value: str, *, local_fragment_only: bool = False) -> bool:
    cleaned = value.strip()
    if not cleaned or _has_script_uri(cleaned):
        return False
    if _SAFE_FRAGMENT_RE.match(cleaned):
        return True
    if not local_fragment_only and _SAFE_DATA_IMG_RE.match(cleaned):
        return True
    return False


def _sanitize_css_text(css: str) -> str:
    """Strip CSS comments, @import, @font-face, non-fragment url(...), and script URIs."""
    if not css:
        return ""
    out = _CSS_COMMENT_RE.sub("", css)

    def _decode_hex_esc(match: re.Match[str]) -> str:
        try:
            cp = int(match.group(1), 16)
            if 0 < cp <= 0x10FFFF:
                return chr(cp)
        except ValueError:
            pass
        return ""

    out = _CSS_HEX_ESC_RE.sub(_decode_hex_esc, out)
    out = _CSS_CHAR_ESC_RE.sub(r"\1", out)
    out = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f]+", "", out)
    out = _CSS_IMPORT_RE.sub("", out)
    out = _CSS_IMPORT_FALLBACK_RE.sub("", out)
    out = _CSS_FONT_FACE_RE.sub("", out)
    out = _CSS_IMAGE_SET_RE.sub("none", out)

    def _clean_url(match: re.Match[str]) -> str:
        inner = match.group(1).strip().strip("'\"").strip()
        if _SAFE_FRAGMENT_RE.match(inner) and not _has_script_uri(inner):
            return f"url({inner})"
        return "none"

    out = _CSS_URL_RE.sub(_clean_url, out)
    out = _SCRIPT_URI_RE.sub("", out)
    if _has_script_uri(out):
        # Defense-in-depth against whitespace-obfuscated javascript:/vbscript: tokens
        out = re.sub(r"(?:j\s*a\s*v\s*a|v\s*b)\s*s\s*c\s*r\s*i\s*p\s*t\s*:", "", out, flags=re.IGNORECASE)
    return out


def _sanitize_svg_for_eval(svg_text: str) -> str:
    """Parse and strictly sanitize SVG XML via ElementTree before loading into Chrome CDP."""
    if not isinstance(svg_text, str) or not svg_text.strip():
        raise ValueError("SVG_EMPTY: SVG markup is empty")
    if _ENTITY_DECL_RE.search(svg_text):
        raise ValueError("SVG_UNSAFE_XML: <!ENTITY> declarations are not allowed")
    if _DOCTYPE_SUBSET_RE.search(svg_text):
        raise ValueError("SVG_UNSAFE_XML: <!DOCTYPE> internal subset is not allowed")

    cleaned = _XML_DECL_RE.sub("", svg_text, count=1)
    cleaned = _DOCTYPE_SIMPLE_RE.sub("", cleaned)

    try:
        root = ET.fromstring(cleaned)
    except ET.ParseError as exc:
        raise ValueError(f"SVG_MALFORMED_XML: {exc}") from exc

    root_ns, root_local = _split_qname(root.tag)
    if root_local.lower() != "svg" or root_ns not in ("", _SVG_NS):
        raise ValueError(f"SVG_INVALID_ROOT: expected <svg>, got <{root.tag}>")

    used_xlink = False

    def _clone_sanitized(el: ET.Element) -> Optional[ET.Element]:
        nonlocal used_xlink
        ns, local = _split_qname(el.tag)
        local_low = local.lower()
        if ns not in ("", _SVG_NS) or local_low in _DANGEROUS_SVG_TAGS:
            return None

        clean_attrs: Dict[str, str] = {}
        for raw_k, raw_v in el.attrib.items():
            ans, alocal = _split_qname(raw_k)
            alocal_low = alocal.lower()
            if alocal_low.startswith("on") or alocal_low == "xmlns" or raw_k.lower().startswith("xmlns:"):
                continue
            if ans == "":
                out_k = alocal
            elif ans == _XLINK_NS:
                out_k = f"xlink:{alocal}"
            elif ans == _XML_NS and alocal_low in ("space", "lang", "id"):
                out_k = f"xml:{alocal}"
            else:
                continue

            if _has_script_uri(raw_v):
                continue

            if alocal_low in _URL_ATTRS:
                if not _is_safe_href_value(raw_v, local_fragment_only=(local_low == "use")):
                    continue
                clean_v = raw_v.strip()
            elif alocal_low == "style":
                clean_v = _sanitize_css_text(raw_v)
            elif alocal_low in _STYLE_URL_ATTRS and "url(" in raw_v.lower():
                clean_v = _sanitize_css_text(raw_v)
            else:
                clean_v = raw_v

            if ans == _XLINK_NS:
                used_xlink = True
            clean_attrs[out_k] = clean_v

        new_el = ET.Element(local, clean_attrs)
        if local_low == "style":
            new_el.text = _sanitize_css_text(el.text or "")
        else:
            new_el.text = el.text

        for child in el:
            san_child = _clone_sanitized(child)
            if san_child is not None:
                san_child.tail = child.tail
                new_el.append(san_child)
            elif child.tail:
                if len(new_el) > 0:
                    new_el[-1].tail = (new_el[-1].tail or "") + child.tail
                else:
                    new_el.text = (new_el.text or "") + child.tail
        return new_el

    clean_root = _clone_sanitized(root)
    if clean_root is None:
        raise ValueError("SVG_INVALID_ROOT: root <svg> element could not be sanitized")
    clean_root.attrib["xmlns"] = _SVG_NS
    if used_xlink:
        clean_root.attrib["xmlns:xlink"] = _XLINK_NS
    return ET.tostring(clean_root, encoding="unicode")


def _build_svg_eval_html(svg_text: str, css_w: float, css_h: float) -> str:
    """Wrap XML-sanitized SVG markup in a CSP-locked HTML5 document sized to exact CSS px."""
    body_svg = _sanitize_svg_for_eval(svg_text)
    return (
        '<!doctype html><html><head><meta charset="utf-8">'
        f'<meta http-equiv="Content-Security-Policy" content="{_EVAL_CSP}">'
        "<title>sci-fig-eval</title><style>"
        "html, body { margin: 0; padding: 0; background: #ffffff; overflow: visible; }"
        f"body > svg {{ display: block !important; width: {css_w:.6f}px !important; height: {css_h:.6f}px !important; }}"
        "</style></head><body>"
        f"{body_svg}"
        "</body></html>"
    )


def _mask_payload(data: bytes, mask_key: bytes) -> bytes:
    """Fast O(N) RFC 6455 XOR masking in pure Python stdlib (64 KiB C-speed int chunks)."""
    n = len(data)
    if n == 0:
        return b""
    out = bytearray(n)
    full_mask_int = int.from_bytes(mask_key * (_MASK_CHUNK_BYTES // 4), "little")
    for offset in range(0, n, _MASK_CHUNK_BYTES):
        chunk = data[offset : offset + _MASK_CHUNK_BYTES]
        clen = len(chunk)
        if clen == _MASK_CHUNK_BYTES:
            mask_int = full_mask_int
        else:
            repeated = (mask_key * ((clen + 3) // 4))[:clen]
            mask_int = int.from_bytes(repeated, "little")
        xored = int.from_bytes(chunk, "little") ^ mask_int
        out[offset : offset + clen] = xored.to_bytes(clen, "little")
    return bytes(out)


class _SimpleWebSocket:
    """Compact RFC 6455 client over stdlib socket for loopback Chrome DevTools."""

    def __init__(self, sock: socket.socket, initial_buf: bytes = b"") -> None:
        self._sock: Optional[socket.socket] = sock
        self._buf = bytearray(initial_buf)

    @classmethod
    def connect(cls, ws_url: str, timeout: float = 10.0) -> "_SimpleWebSocket":
        parsed = urllib.parse.urlparse(ws_url)
        if parsed.scheme != "ws":
            raise ChromeSessionUnavailable(f"Unsupported WebSocket scheme: {parsed.scheme!r}")
        host = (parsed.hostname or "").lower()
        if host not in _LOOPBACK_HOSTS:
            raise ChromeSessionUnavailable(f"Refusing non-loopback CDP WebSocket host: {host!r}")
        port = parsed.port
        if not port:
            raise ChromeSessionUnavailable(f"Missing port in CDP WebSocket URL: {ws_url!r}")
        target = parsed.path or "/"
        if parsed.query:
            target = f"{target}?{parsed.query}"

        deadline = time.monotonic() + max(0.5, float(timeout))
        sock: Optional[socket.socket] = None
        try:
            sock = socket.create_connection((host, port), timeout=max(0.5, deadline - time.monotonic()))
            try:
                sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
            except OSError:
                pass

            ws_key = base64.b64encode(os.urandom(16)).decode("ascii")
            req = (
                f"GET {target} HTTP/1.1\r\n"
                f"Host: {host}:{port}\r\n"
                "Upgrade: websocket\r\n"
                "Connection: Upgrade\r\n"
                f"Sec-WebSocket-Key: {ws_key}\r\n"
                "Sec-WebSocket-Version: 13\r\n"
                "\r\n"
            ).encode("ascii")
            sock.settimeout(max(0.1, deadline - time.monotonic()))
            sock.sendall(req)

            raw = bytearray()
            header_end = -1
            while header_end < 0:
                rem = deadline - time.monotonic()
                if rem <= 0:
                    raise TimeoutError("Timed out waiting for WebSocket handshake response")
                sock.settimeout(rem)
                chunk = sock.recv(4096)
                if not chunk:
                    raise ConnectionError("EOF during WebSocket handshake")
                raw.extend(chunk)
                header_end = raw.find(b"\r\n\r\n")
                if len(raw) > 65536 and header_end < 0:
                    raise ConnectionError("WebSocket handshake headers exceeded 64 KiB")

            header_bytes = bytes(raw[:header_end])
            leftover = bytes(raw[header_end + 4 :])
            lines = header_bytes.decode("iso-8859-1").split("\r\n")
            if not lines or " 101 " not in lines[0]:
                raise ConnectionError(f"WebSocket upgrade rejected: {lines[0] if lines else 'empty'}")

            headers: Dict[str, str] = {}
            for line in lines[1:]:
                if ":" in line:
                    k, v = line.split(":", 1)
                    headers[k.strip().lower()] = v.strip()

            expected_accept = base64.b64encode(
                hashlib.sha1((ws_key + _WS_GUID).encode("ascii")).digest()
            ).decode("ascii")
            if headers.get("sec-websocket-accept") != expected_accept:
                raise ConnectionError("Invalid Sec-WebSocket-Accept in WebSocket handshake")

            return cls(sock, initial_buf=leftover)
        except Exception:
            if sock is not None:
                try:
                    sock.close()
                except OSError:
                    pass
            raise

    def _send_frame(self, opcode: int, payload: bytes, timeout: float = 15.0) -> None:
        if self._sock is None:
            raise ConnectionError("WebSocket is closed")
        n = len(payload)
        header = bytearray()
        header.append(0x80 | (opcode & 0x0F))
        if n < 126:
            header.append(0x80 | n)
        elif n < 65536:
            header.append(0x80 | 126)
            header.extend(struct.pack("!H", n))
        else:
            header.append(0x80 | 127)
            header.extend(struct.pack("!Q", n))
        mask_key = os.urandom(4)
        header.extend(mask_key)
        masked = _mask_payload(payload, mask_key)
        self._sock.settimeout(max(0.5, float(timeout)))
        self._sock.sendall(bytes(header) + masked)

    def send_text(self, text: str, timeout: float = 15.0) -> None:
        self._send_frame(0x1, text.encode("utf-8"), timeout=timeout)

    def _recv_exact(self, n: int, deadline: float) -> bytes:
        if self._sock is None:
            raise ConnectionError("WebSocket is closed")
        while len(self._buf) < n:
            rem = deadline - time.monotonic()
            if rem <= 0:
                raise TimeoutError("WebSocket receive timed out")
            self._sock.settimeout(rem)
            need = max(4096, n - len(self._buf))
            chunk = self._sock.recv(min(need, 262144))
            if not chunk:
                raise ConnectionError("WebSocket closed unexpectedly (EOF)")
            self._buf.extend(chunk)
        data = bytes(self._buf[:n])
        del self._buf[:n]
        return data

    def _read_single_frame(self, deadline: float) -> Tuple[bool, int, bytes]:
        b0, b1 = self._recv_exact(2, deadline)
        fin = bool(b0 & 0x80)
        opcode = b0 & 0x0F
        masked = bool(b1 & 0x80)
        length = b1 & 0x7F
        if length == 126:
            length = struct.unpack("!H", self._recv_exact(2, deadline))[0]
        elif length == 127:
            length = struct.unpack("!Q", self._recv_exact(8, deadline))[0]
        mask_key = self._recv_exact(4, deadline) if masked else b""
        payload = self._recv_exact(length, deadline) if length else b""
        if masked and payload:
            payload = _mask_payload(payload, mask_key)
        return fin, opcode, payload

    def recv_text(self, timeout: float = 30.0) -> str:
        deadline = time.monotonic() + max(0.1, float(timeout))
        fragments: List[bytes] = []
        expecting_continuation = False
        while True:
            fin, opcode, payload = self._read_single_frame(deadline)
            if opcode == 0x9:  # PING
                try:
                    self._send_frame(0xA, payload, timeout=max(0.5, deadline - time.monotonic()))
                except OSError:
                    pass
                continue
            if opcode == 0xA:  # PONG
                continue
            if opcode == 0x8:  # CLOSE
                try:
                    self._send_frame(0x8, payload[:2], timeout=1.0)
                except OSError:
                    pass
                self.close()
                raise ConnectionError("WebSocket closed by remote peer")
            if opcode == 0x1:  # TEXT
                if expecting_continuation:
                    raise ConnectionError("Unexpected TEXT frame during fragmented message")
                fragments.append(payload)
                if fin:
                    return b"".join(fragments).decode("utf-8")
                expecting_continuation = True
            elif opcode == 0x0:  # CONTINUATION
                if not expecting_continuation:
                    raise ConnectionError("Unexpected CONTINUATION frame")
                fragments.append(payload)
                if fin:
                    return b"".join(fragments).decode("utf-8")
            elif opcode == 0x2:  # BINARY
                if not fin:
                    expecting_continuation = True
                else:
                    raise ConnectionError("Unexpected BINARY WebSocket frame from CDP")
            else:
                raise ConnectionError(f"Unsupported WebSocket opcode: 0x{opcode:x}")

    def close(self) -> None:
        sock = self._sock
        self._sock = None
        if sock is not None:
            try:
                sock.settimeout(0.25)
                # Best-effort masked close frame
                mask_key = os.urandom(4)
                sock.sendall(b"\x88\x80" + mask_key)
            except OSError:
                pass
            try:
                sock.close()
            except OSError:
                pass


def _fetch_local_json(url: str, timeout: float) -> Any:
    """Fetch local CDP discovery endpoint while bypassing all system/env proxies."""
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    req = urllib.request.Request(url, headers={"Accept": "application/json"})
    with opener.open(req, timeout=max(0.2, float(timeout))) as resp:
        return json.loads(resp.read().decode("utf-8", errors="replace"))


def _terminate_process_tree(pid: int, extra_procs: Optional[List[psutil.Process]] = None) -> None:
    """Deterministically terminate a process and every descendant via psutil."""
    seen: Dict[int, psutil.Process] = {}
    for ep in extra_procs or ():
        seen[ep.pid] = ep
    try:
        root = psutil.Process(pid)
        for child in root.children(recursive=True):
            seen[child.pid] = child
        seen[root.pid] = root
    except psutil.NoSuchProcess:
        pass
    procs = list(seen.values())
    if not procs:
        return
    for p in procs:
        try:
            p.terminate()
        except psutil.Error:
            pass
    _, alive = psutil.wait_procs(procs, timeout=3.0)
    if alive:
        for p in alive:
            try:
                p.kill()
            except psutil.Error:
                pass
        psutil.wait_procs(alive, timeout=3.0)
    # Wait briefly for Windows kernel PID table teardown on any terminated handle.
    deadline = time.monotonic() + 1.5
    while time.monotonic() < deadline:
        if not any(psutil.pid_exists(p.pid) for p in procs):
            break
        time.sleep(0.05)


def _remove_dir_with_retries(path: Path, attempts: int = 15, delay_sec: float = 0.05) -> None:
    """Remove temporary Chrome user-data/crash-dumps dir cleanly on Windows."""
    if not path.exists():
        return
    for i in range(attempts):
        try:
            shutil.rmtree(path)
            return
        except OSError:
            if i == attempts - 1:
                shutil.rmtree(path, ignore_errors=True)
                return
            time.sleep(delay_sec)


class PersistentChromePreview:
    """Thread-safe persistent headless Chrome/Edge CDP worker for fast PNG previews."""

    def __init__(
        self,
        chrome_bin: Optional[Path] = None,
        *,
        startup_timeout_sec: float = 12.0,
        idle_timeout_sec: float = 300.0,
    ) -> None:
        self._chrome_bin = Path(chrome_bin).resolve() if chrome_bin is not None else None
        self._startup_timeout_sec = float(startup_timeout_sec)
        self._idle_timeout_sec = float(idle_timeout_sec)
        self._lock = threading.RLock()
        self._proc: Optional[subprocess.Popen[str]] = None
        self._ws: Optional[_SimpleWebSocket] = None
        self._temp_dir: Optional[Path] = None
        self._port: Optional[int] = None
        self._frame_id: Optional[str] = None
        self._cmd_id: int = 0
        self._stderr_thread: Optional[threading.Thread] = None
        self._stderr_tail: Deque[str] = collections.deque(maxlen=40)
        self._idle_timer: Optional[threading.Timer] = None
        self._last_used: float = 0.0

    @property
    def pid(self) -> Optional[int]:
        with self._lock:
            return self._proc.pid if self._proc is not None else None

    @property
    def temp_dir(self) -> Optional[Path]:
        with self._lock:
            return self._temp_dir

    @property
    def is_alive(self) -> bool:
        with self._lock:
            return (
                self._proc is not None
                and self._proc.poll() is None
                and self._ws is not None
                and self._frame_id is not None
            )

    def _cancel_idle_timer_unlocked(self) -> None:
        if self._idle_timer is not None:
            self._idle_timer.cancel()
            self._idle_timer = None

    def _schedule_idle_timer_unlocked(self) -> None:
        self._cancel_idle_timer_unlocked()
        if self._idle_timeout_sec <= 0:
            return
        timer = threading.Timer(self._idle_timeout_sec, self._close_if_idle)
        timer.daemon = True
        self._idle_timer = timer
        timer.start()

    def _close_if_idle(self) -> None:
        with self._lock:
            if self._proc is None:
                return
            if (time.monotonic() - self._last_used) >= (self._idle_timeout_sec - 0.1):
                self._close_unlocked()

    def _close_unlocked(self) -> None:
        self._cancel_idle_timer_unlocked()
        ws = self._ws
        self._ws = None
        self._frame_id = None
        self._port = None
        proc = self._proc
        self._proc = None
        pre_children: List[psutil.Process] = []
        if proc is not None:
            try:
                pre_children = psutil.Process(proc.pid).children(recursive=True)
            except psutil.Error:
                pre_children = []
        if ws is not None:
            ws.close()

        if proc is not None:
            _terminate_process_tree(proc.pid, extra_procs=pre_children)
            try:
                proc.wait(timeout=2.0)
            except Exception:
                pass
            if proc.stderr is not None:
                try:
                    proc.stderr.close()
                except OSError:
                    pass

        t = self._stderr_thread
        self._stderr_thread = None
        if t is not None and t.is_alive() and t is not threading.current_thread():
            t.join(timeout=1.0)

        td = self._temp_dir
        self._temp_dir = None
        if td is not None:
            _remove_dir_with_retries(td)

    def close(self) -> None:
        """Deterministically shut down Chrome, kill process tree, and delete temp profile dir."""
        with self._lock:
            self._close_unlocked()

    def _cdp_call_unlocked(
        self, method: str, params: Optional[Dict[str, Any]] = None, *, timeout: float = 30.0
    ) -> Dict[str, Any]:
        if self._ws is None:
            raise ConnectionError("CDP WebSocket is not connected")
        self._cmd_id += 1
        cid = self._cmd_id
        payload = json.dumps({"id": cid, "method": method, "params": params or {}}, ensure_ascii=False)
        deadline = time.monotonic() + max(0.5, float(timeout))
        self._ws.send_text(payload, timeout=max(0.5, deadline - time.monotonic()))
        while True:
            rem = deadline - time.monotonic()
            if rem <= 0:
                raise TimeoutError(f"CDP command {method} timed out after {timeout:.1f}s")
            raw = self._ws.recv_text(timeout=rem)
            msg = json.loads(raw)
            if msg.get("id") == cid:
                if "error" in msg:
                    raise _CdpCommandError(f"CDP {method} failed: {msg['error']}")
                result = msg.get("result")
                return result if isinstance(result, dict) else {}

    def _discover_page_ws_url(self, port: int, deadline: float) -> str:
        list_url = f"http://127.0.0.1:{port}/json"
        last_err: Optional[Exception] = None
        while time.monotonic() < deadline:
            if self._proc is not None and self._proc.poll() is not None:
                raise ChromeSessionUnavailable(
                    f"Chrome exited (code={self._proc.returncode}) during CDP discovery"
                )
            rem = max(0.2, min(2.0, deadline - time.monotonic()))
            try:
                targets = _fetch_local_json(list_url, timeout=rem)
                if isinstance(targets, list):
                    for entry in targets:
                        if (
                            isinstance(entry, dict)
                            and entry.get("type") == "page"
                            and isinstance(entry.get("webSocketDebuggerUrl"), str)
                            and entry["webSocketDebuggerUrl"].startswith("ws://")
                        ):
                            return entry["webSocketDebuggerUrl"]
            except (OSError, urllib.error.URLError, ValueError) as exc:
                last_err = exc
            time.sleep(0.05)
        raise ChromeSessionUnavailable(
            f"Could not discover CDP page target at {list_url}: {last_err or 'no page target found'}"
        )

    def _ensure_started_unlocked(self) -> None:
        if (
            self._proc is not None
            and self._proc.poll() is None
            and self._ws is not None
            and self._frame_id is not None
        ):
            return

        self._close_unlocked()
        chrome = self._chrome_bin or find_chrome_bin()
        if chrome is None or not chrome.is_file():
            raise ChromeSessionUnavailable(
                "Headless Chrome/Edge binary not found for persistent preview session."
            )

        temp_dir = Path(tempfile.mkdtemp(prefix="scifig_cdp_"))
        profile_dir = temp_dir / "chrome_profile"
        dumps_dir = temp_dir / "crash_dumps"
        profile_dir.mkdir()
        dumps_dir.mkdir()
        self._temp_dir = temp_dir
        self._stderr_tail.clear()

        cmd = [
            str(chrome),
            "--headless=new",
            "--disable-gpu",
            "--remote-debugging-port=0",
            f"--user-data-dir={profile_dir.resolve()}",
            f"--crash-dumps-dir={dumps_dir.resolve()}",
            "--host-resolver-rules=MAP * ~NOTFOUND",
            "--no-first-run",
            "--no-default-browser-check",
            "--disable-background-networking",
            "--disable-extensions",
            "about:blank",
        ]
        popen_kwargs: Dict[str, Any] = {
            "stdin": subprocess.DEVNULL,
            "stdout": subprocess.DEVNULL,
            "stderr": subprocess.PIPE,
            "encoding": "utf-8",
            "errors": "replace",
        }
        if os.name == "nt":
            popen_kwargs["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0)

        try:
            proc = subprocess.Popen(cmd, **popen_kwargs)
        except OSError as exc:
            self._close_unlocked()
            raise ChromeSessionUnavailable(f"Failed to launch {chrome.name}: {exc}") from exc

        self._proc = proc
        port_holder: Dict[str, Optional[int]] = {"port": None}
        port_ready = threading.Event()
        stderr_eof = threading.Event()

        def _drain_stderr(stream: Any) -> None:
            try:
                for line in stream:
                    cleaned = line.rstrip("\r\n")
                    if cleaned:
                        self._stderr_tail.append(cleaned)
                    if port_holder["port"] is None:
                        m = _DEVTOOLS_PORT_RE.search(cleaned)
                        if m:
                            port_holder["port"] = int(m.group(1))
                            port_ready.set()
            except Exception:
                pass
            finally:
                stderr_eof.set()

        reader = threading.Thread(
            target=_drain_stderr,
            args=(proc.stderr,),
            name="scifig-chrome-stderr",
            daemon=True,
        )
        self._stderr_thread = reader
        reader.start()

        deadline = time.monotonic() + self._startup_timeout_sec
        try:
            while not port_ready.is_set():
                if proc.poll() is not None or stderr_eof.is_set():
                    tail = " | ".join(list(self._stderr_tail)[-5:])
                    raise ChromeSessionUnavailable(
                        f"{chrome.name} exited before CDP became ready (code={proc.poll()}): {tail}"
                    )
                rem = deadline - time.monotonic()
                if rem <= 0:
                    tail = " | ".join(list(self._stderr_tail)[-5:])
                    raise ChromeSessionUnavailable(
                        f"Timed out waiting {self._startup_timeout_sec:.1f}s for DevTools listening port: {tail}"
                    )
                port_ready.wait(timeout=min(0.1, rem))

            port = port_holder["port"]
            if not port:
                raise ChromeSessionUnavailable("Failed to parse DevTools port from Chrome stderr")
            self._port = port

            ws_url = self._discover_page_ws_url(port, deadline)
            rem = max(1.0, deadline - time.monotonic())
            self._ws = _SimpleWebSocket.connect(ws_url, timeout=rem)

            tree = self._cdp_call_unlocked("Page.getFrameTree", timeout=rem)
            frame_id = tree.get("frameTree", {}).get("frame", {}).get("id")
            if not isinstance(frame_id, str) or not frame_id:
                raise ChromeSessionUnavailable("CDP Page.getFrameTree returned no main frameId")
            self._frame_id = frame_id
            # Enforce browser-layer CDP network egress blocking for all external/local schemes.
            rem = max(1.0, deadline - time.monotonic())
            self._cdp_call_unlocked("Network.enable", {}, timeout=rem)
            rem = max(1.0, deadline - time.monotonic())
            self._cdp_call_unlocked(
                "Network.setBlockedURLs",
                {"urls": list(_BLOCKED_CDP_URLS)},
                timeout=rem,
            )
            self._last_used = time.monotonic()
        except ChromeSessionUnavailable:
            self._close_unlocked()
            raise
        except Exception as exc:
            self._close_unlocked()
            raise ChromeSessionUnavailable(f"Chrome CDP startup failed: {exc}") from exc

    def _render_once_unlocked(
        self,
        html: str,
        pw: int,
        ph: int,
        scale: int,
        css_w: float,
        css_h: float,
        *,
        transparent: bool,
        timeout_sec: float,
    ) -> Image.Image:
        deadline = time.monotonic() + max(1.0, float(timeout_sec))

        def _rem() -> float:
            r = deadline - time.monotonic()
            if r <= 0:
                raise TimeoutError(f"CDP render timed out after {timeout_sec:.1f}s")
            return r

        vp_w = max(1, int(math.ceil(css_w)))
        vp_h = max(1, int(math.ceil(css_h)))
        self._cdp_call_unlocked(
            "Emulation.setDeviceMetricsOverride",
            {
                "width": vp_w,
                "height": vp_h,
                "deviceScaleFactor": float(scale),
                "mobile": False,
            },
            timeout=_rem(),
        )
        if transparent:
            bg_params: Dict[str, Any] = {"color": {"r": 0, "g": 0, "b": 0, "a": 0}}
        else:
            bg_params = {}
        self._cdp_call_unlocked(
            "Emulation.setDefaultBackgroundColorOverride",
            bg_params,
            timeout=_rem(),
        )
        self._cdp_call_unlocked(
            "Emulation.setScriptExecutionDisabled",
            {"value": True},
            timeout=_rem(),
        )
        self._cdp_call_unlocked(
            "Page.setDocumentContent",
            {"frameId": self._frame_id, "html": html},
            timeout=_rem(),
        )
        self._cdp_call_unlocked(
            "Emulation.setScriptExecutionDisabled",
            {"value": False},
            timeout=_rem(),
        )
        self._cdp_call_unlocked(
            "Runtime.evaluate",
            {
                "expression": (
                    "(async () => {"
                    "  if (document.fonts && document.fonts.ready) { await document.fonts.ready; }"
                    "  await new Promise(r => requestAnimationFrame(() => requestAnimationFrame(r)));"
                    "  return true;"
                    "})()"
                ),
                "awaitPromise": True,
                "returnByValue": True,
            },
            timeout=_rem(),
        )
        # Capture using vp_w/vp_h (ceil of css_w/css_h) at scale=1 so odd device pixel
        # dimensions (e.g. pw=2127 @ scale=2 -> css_w=1063.5) never truncate by 1 px,
        # then crop strictly to (0, 0, pw, ph) matching `_run_chrome_raster`.
        shot = self._cdp_call_unlocked(
            "Page.captureScreenshot",
            {
                "format": "png",
                "clip": {
                    "x": 0,
                    "y": 0,
                    "width": vp_w,
                    "height": vp_h,
                    "scale": 1,
                },
                "fromSurface": True,
            },
            timeout=_rem(),
        )
        b64_data = shot.get("data")
        if not isinstance(b64_data, str) or not b64_data:
            raise RuntimeError("CDP Page.captureScreenshot returned empty PNG payload")
        raw_png = base64.b64decode(b64_data)
        with Image.open(io.BytesIO(raw_png)) as im:
            im.load()
            if im.width < pw or im.height < ph:
                raise RuntimeError(
                    f"EXPORT_RASTER_TRUNCATED Chrome CDP screenshot {im.size} smaller than target {(pw, ph)}"
                )
            cropped = im.crop((0, 0, pw, ph))
            if transparent:
                return cropped.convert("RGBA")
            if cropped.mode in ("RGBA", "LA"):
                bg = Image.new("RGB", (pw, ph), (255, 255, 255))
                bg.paste(cropped, mask=cropped.split()[-1])
                return bg
            return cropped.convert("RGB")

    def render_svg_png(
        self,
        svg_text: str,
        width_mm: float,
        height_mm: float,
        dpi: int,
        *,
        transparent: bool = False,
        minimum_pixels: bool = False,
        timeout_sec: float = 30.0,
    ) -> Image.Image:
        """Render SVG markup into an exact `(pw, ph)` Pillow Image over persistent CDP."""
        from sci_fig.export.publication import MAX_EXPORT_MEGAPIXELS, _build_inline_svg_html

        if width_mm <= 0 or height_mm <= 0 or dpi <= 0:
            raise ValueError(
                f"EXPORT_INVALID_SVG_SIZE invalid render dimensions ({width_mm}x{height_mm} mm @ {dpi} DPI)"
            )
        pixels = math.ceil if minimum_pixels else round
        pw = max(1, pixels(width_mm * dpi / 25.4))
        ph = max(1, pixels(height_mm * dpi / 25.4))
        mp = (pw * ph) / 1_000_000.0
        if mp > MAX_EXPORT_MEGAPIXELS:
            raise ValueError(
                f"EXPORT_TOO_LARGE target raster {pw}x{ph} ({mp:.1f} MP) exceeds {MAX_EXPORT_MEGAPIXELS:.0f} MP limit"
            )
        scale = 4 if max(pw, ph) > 4000 else (2 if max(pw, ph) > 2000 else 1)
        css_w = pw / float(scale)
        css_h = ph / float(scale)
        html = _build_inline_svg_html(
            svg_text,
            width_mm,
            height_mm,
            css_w=css_w,
            css_h=css_h,
            transparent=transparent,
        )

        with self._lock:
            self._cancel_idle_timer_unlocked()
            last_exc: Optional[Exception] = None
            for attempt in range(2):
                self._ensure_started_unlocked()
                try:
                    im = self._render_once_unlocked(
                        html,
                        pw,
                        ph,
                        scale,
                        css_w,
                        css_h,
                        transparent=transparent,
                        timeout_sec=timeout_sec,
                    )
                    self._last_used = time.monotonic()
                    self._schedule_idle_timer_unlocked()
                    return im
                except ValueError:
                    self._last_used = time.monotonic()
                    self._schedule_idle_timer_unlocked()
                    raise
                except Exception as exc:
                    last_exc = exc
                    self._close_unlocked()
                    if attempt == 0:
                        continue
            raise ChromeSessionUnavailable(
                f"Persistent Chrome CDP render failed after restart retry: {last_exc}"
            ) from last_exc

    def _eval_once_unlocked(
        self,
        html: str,
        css_w: float,
        css_h: float,
        js_expr: str,
        *,
        timeout_sec: float,
    ) -> Any:
        deadline = time.monotonic() + max(1.0, float(timeout_sec))

        def _rem() -> float:
            r = deadline - time.monotonic()
            if r <= 0:
                raise TimeoutError(f"CDP SVG eval timed out after {timeout_sec:.1f}s")
            return r

        vp_w = max(1, int(math.ceil(css_w)))
        vp_h = max(1, int(math.ceil(css_h)))
        self._cdp_call_unlocked(
            "Emulation.setDeviceMetricsOverride",
            {
                "width": vp_w,
                "height": vp_h,
                "deviceScaleFactor": 1.0,
                "mobile": False,
            },
            timeout=_rem(),
        )
        self._cdp_call_unlocked(
            "Emulation.setScriptExecutionDisabled",
            {"value": True},
            timeout=_rem(),
        )
        self._cdp_call_unlocked(
            "Page.setDocumentContent",
            {"frameId": self._frame_id, "html": html},
            timeout=_rem(),
        )
        self._cdp_call_unlocked(
            "Emulation.setScriptExecutionDisabled",
            {"value": False},
            timeout=_rem(),
        )
        wrapped_expr = (
            "(async () => {"
            "  if (document.fonts && document.fonts.ready) { await document.fonts.ready; }"
            "  await new Promise(r => requestAnimationFrame(() => requestAnimationFrame(r)));"
            f"  return await (\n{js_expr}\n);"
            "})()"
        )
        res = self._cdp_call_unlocked(
            "Runtime.evaluate",
            {
                "expression": wrapped_expr,
                "awaitPromise": True,
                "returnByValue": True,
            },
            timeout=_rem(),
        )
        if "exceptionDetails" in res:
            details = res["exceptionDetails"]
            desc = (
                details.get("exception", {}).get("description")
                or details.get("text")
                or str(details)
            )
            raise _JsEvalError(f"CDP Runtime.evaluate exception: {desc}")
        return res.get("result", {}).get("value")

    def eval_svg_metrics(
        self,
        svg_text: str,
        width_mm: float,
        height_mm: float,
        js_expr: str,
        timeout_sec: float = 15.0,
    ) -> Any:
        """Load SVG into the persistent headless Chrome DOM, wait for fonts+layout, and evaluate JS."""
        if (
            not math.isfinite(width_mm)
            or not math.isfinite(height_mm)
            or width_mm <= 0
            or height_mm <= 0
        ):
            raise ValueError(
                f"EXPORT_INVALID_SVG_SIZE invalid SVG dimensions ({width_mm}x{height_mm} mm)"
            )
        if not isinstance(js_expr, str) or not js_expr.strip():
            raise ValueError("js_expr must be a non-empty JavaScript expression")

        css_w = float(width_mm) * (96.0 / 25.4)
        css_h = float(height_mm) * (96.0 / 25.4)
        # Keep extreme oversized documents within a safe viewport while preserving exact aspect ratio.
        max_dim = max(css_w, css_h)
        if max_dim > 4096.0:
            shrink = 4096.0 / max_dim
            css_w *= shrink
            css_h *= shrink
        html = _build_svg_eval_html(svg_text, css_w, css_h)

        with self._lock:
            self._cancel_idle_timer_unlocked()
            last_exc: Optional[Exception] = None
            for attempt in range(2):
                self._ensure_started_unlocked()
                try:
                    value = self._eval_once_unlocked(
                        html,
                        css_w,
                        css_h,
                        js_expr,
                        timeout_sec=timeout_sec,
                    )
                    self._last_used = time.monotonic()
                    self._schedule_idle_timer_unlocked()
                    return value
                except (ValueError, _JsEvalError):
                    self._last_used = time.monotonic()
                    self._schedule_idle_timer_unlocked()
                    raise
                except Exception as exc:
                    last_exc = exc
                    self._close_unlocked()
                    if attempt == 0:
                        continue
            if isinstance(last_exc, TimeoutError):
                raise TimeoutError(
                    f"Persistent Chrome CDP SVG eval timed out after restart retry: {last_exc}"
                ) from last_exc
            raise ChromeSessionUnavailable(
                f"Persistent Chrome CDP SVG eval failed after restart retry: {last_exc}"
            ) from last_exc


_SINGLETON_LOCK = threading.Lock()
_PREVIEW_CHROME: Optional[PersistentChromePreview] = None


def get_preview_chrome(
    chrome_bin: Optional[Path] = None,
    *,
    startup_timeout_sec: float = 12.0,
    idle_timeout_sec: float = 300.0,
) -> PersistentChromePreview:
    """Return the process-wide thread-safe PersistentChromePreview singleton."""
    global _PREVIEW_CHROME
    raw_bin = Path(chrome_bin) if chrome_bin is not None else find_chrome_bin()
    eff_bin = raw_bin.resolve() if raw_bin is not None else None
    with _SINGLETON_LOCK:
        if _PREVIEW_CHROME is None:
            _PREVIEW_CHROME = PersistentChromePreview(
                chrome_bin=eff_bin,
                startup_timeout_sec=startup_timeout_sec,
                idle_timeout_sec=idle_timeout_sec,
            )
        elif eff_bin is not None and _PREVIEW_CHROME._chrome_bin != eff_bin:
            _PREVIEW_CHROME.close()
            _PREVIEW_CHROME = PersistentChromePreview(
                chrome_bin=eff_bin,
                startup_timeout_sec=startup_timeout_sec,
                idle_timeout_sec=idle_timeout_sec,
            )
        return _PREVIEW_CHROME


def shutdown_preview_chrome() -> None:
    """Shut down the singleton preview Chrome session and clean all child PIDs + temp files."""
    global _PREVIEW_CHROME
    with _SINGLETON_LOCK:
        inst = _PREVIEW_CHROME
        _PREVIEW_CHROME = None
    if inst is not None:
        inst.close()


atexit.register(shutdown_preview_chrome)
