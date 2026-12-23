"""Phase 4 end-to-end test suite: MCP stdio JSON-RPC 2.0, workspace path sandbox, data_file isolation,
concurrency lock serialization & re-entrancy, zero host path leakage, CLI parity, and packaging."""
from __future__ import annotations

import copy
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import sci_fig.mcp.server as mcp_server_mod
import sci_fig.skills_catalog as skills_catalog_mod
from sci_fig.compositor.atomic import project_exclusive_lock
from sci_fig.mcp.sandbox import SandboxError, WorkspaceSandbox
from sci_fig.skills_catalog import list_skills, read_schema_v1, read_skill

_EXPECTED_TOOLS = {
    "figure_init",
    "figure_compose",
    "figure_sync",
    "figure_deliver",
    "probe",
    "validate",
    "build",
    "edit",
    "lock",
    "unlock",
    "audit",
    "analyze-ref",
    "export",
    "asset_build", "asset_explore", "asset_pick", "asset_history", "asset_revert",
    "flow_build", "flow_explore", "flow_pick", "flow_history", "flow_revert",
    "paper_build", "list_models", "inspect_render", "critique_figure", "review_external_figure",
}

_EXPECTED_SKILLS = {
    "sci-fig-workflow",
    "scientific-semantics",
    "visual-narrative-composition",
    "semantic-color-lookdev",
    "reference-analysis",
    "typography-chem-notation",
    "publication-compliance",
    "figure-critique-compliance",
    "optoelectronic-device-figures",
    "biomedical-delivery-figures",
    "figure-grill-interview",
}

_LEAK_PATTERNS = [
    re.compile(r"(?<![A-Za-z0-9_])[A-Za-z]:(?:\\|/(?!\s))"),
    re.compile(r"\\\\[A-Za-z0-9_.-]+\\"),
    re.compile(r"(?<![A-Za-z0-9_.:/-])/(?:Users|home|root|tmp|var|etc|opt|usr|private|mnt|Volumes)/"),
]


def _iter_json_strings(val: Any):
    if isinstance(val, str):
        yield val
        stripped = val.strip()
        if stripped.startswith("{") or stripped.startswith("["):
            try:
                nested = json.loads(stripped)
            except Exception:
                nested = None
            if nested is not None:
                yield from _iter_json_strings(nested)
    elif isinstance(val, list):
        for item in val:
            yield from _iter_json_strings(item)
    elif isinstance(val, dict):
        for k, v in val.items():
            yield str(k)
            yield from _iter_json_strings(v)


def _assert_no_host_paths(raw_text: str, workspace: Path) -> None:
    forbidden_literals = {
        str(ROOT),
        ROOT.as_posix(),
        str(workspace.resolve()),
        workspace.resolve().as_posix(),
        str(Path.home().resolve()),
        Path.home().resolve().as_posix(),
        str(Path(tempfile.gettempdir()).resolve()),
        Path(tempfile.gettempdir()).resolve().as_posix(),
    }
    low = raw_text.lower() if os.name == "nt" else raw_text
    for lit in forbidden_literals:
        if not lit:
            continue
        needle = lit.lower() if os.name == "nt" else lit
        assert needle not in low, f"Host path literal leaked in MCP output: {lit!r} inside {raw_text[:400]!r}"
    try:
        parsed = json.loads(raw_text)
        strings = list(_iter_json_strings(parsed))
    except Exception:
        strings = [raw_text]
    for s in strings:
        for pat in _LEAK_PATTERNS:
            m = pat.search(s)
            assert m is None, f"Host path pattern {m.group(0)!r} leaked in MCP string: {s[:400]!r}"


class _McpStdioClient:
    def __init__(self, workspace: Path, lock_timeout: float = 15.0) -> None:
        self.workspace = workspace
        self.proc = subprocess.Popen(
            [
                sys.executable,
                "-m",
                "sci_fig.mcp",
                "--workspace",
                str(workspace),
                "--lock-timeout",
                str(lock_timeout),
            ],
            cwd=str(workspace),
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )
        self._next_id = 1
        self.raw_frames: List[str] = []

    def send_raw(self, raw_line: str) -> Dict[str, Any]:
        assert self.proc.stdin is not None and self.proc.stdout is not None
        self.proc.stdin.write((raw_line + "\n").encode("utf-8"))
        self.proc.stdin.flush()
        line_bytes = self.proc.stdout.readline()
        assert line_bytes, f"MCP server exited prematurely; stderr={self.proc.stderr.read().decode('utf-8', errors='replace') if self.proc.stderr else ''}"
        line_str = line_bytes.decode("utf-8").rstrip("\r\n")
        self.raw_frames.append(line_str)
        _assert_no_host_paths(line_str, self.workspace)
        return json.loads(line_str)

    def notify(self, method: str, params: Optional[Dict[str, Any]] = None) -> None:
        assert self.proc.stdin is not None
        msg: Dict[str, Any] = {"jsonrpc": "2.0", "method": method}
        if params is not None:
            msg["params"] = params
        self.proc.stdin.write((json.dumps(msg) + "\n").encode("utf-8"))
        self.proc.stdin.flush()

    def request(self, method: str, params: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        rid = self._next_id
        self._next_id += 1
        msg: Dict[str, Any] = {"jsonrpc": "2.0", "id": rid, "method": method}
        if params is not None:
            msg["params"] = params
        resp = self.send_raw(json.dumps(msg))
        assert resp.get("jsonrpc") == "2.0" and resp.get("id") == rid, f"Mismatched RPC response: {resp}"
        return resp

    def call_tool(self, name: str, arguments: Optional[Dict[str, Any]] = None) -> Tuple[Dict[str, Any], bool, Dict[str, Any]]:
        resp = self.request("tools/call", {"name": name, "arguments": arguments or {}})
        assert "result" in resp, f"Expected tool result, got error: {resp}"
        res = resp["result"]
        assert isinstance(res.get("content"), list) and len(res["content"]) == 1
        text_item = res["content"][0]
        assert text_item.get("type") == "text"
        payload = json.loads(text_item["text"])
        return payload, bool(res.get("isError")), res

    def close(self) -> Tuple[int, str]:
        if self.proc.stdin:
            self.proc.stdin.close()
        rc = self.proc.wait(timeout=10)
        stderr_txt = self.proc.stderr.read().decode("utf-8", errors="replace") if self.proc.stderr else ""
        return rc, stderr_txt


def test_mcp_protocol_lifecycle_and_resources() -> None:
    with tempfile.TemporaryDirectory() as td:
        ws = Path(td) / "ws"
        ws.mkdir()

        # Test protocol negotiation on 2025-06-18 (structuredContent present)
        c1 = _McpStdioClient(ws)
        try:
            init = c1.request(
                "initialize",
                {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "test", "version": "1"}},
            )
            assert init["result"]["protocolVersion"] == "2025-06-18"
            assert init["result"]["serverInfo"]["name"] == "sci-fig-mcp"
            c1.notify("notifications/initialized")

            ping = c1.request("ping")
            assert ping["result"] == {}

            tlist = c1.request("tools/list")
            tools = tlist["result"]["tools"]
            assert {t["name"] for t in tools} == _EXPECTED_TOOLS
            for t in tools:
                assert t["inputSchema"].get("additionalProperties") is False, f"{t['name']} missing additionalProperties: false"

            rlist = c1.request("resources/list")
            uris = {r["uri"] for r in rlist["result"]["resources"]}
            assert "sci-fig://schema/v1" in uris
            for sk in _EXPECTED_SKILLS:
                assert f"sci-fig://skills/{sk}" in uris, f"Missing resource for skill {sk}"

            schema_read = c1.request("resources/read", {"uri": "sci-fig://schema/v1"})
            schema_obj = json.loads(schema_read["result"]["contents"][0]["text"])
            assert schema_obj["$schema"].startswith("https://json-schema.org/draft/2020-12")

            wf_read = c1.request("resources/read", {"uri": "sci-fig://skills/sci-fig-workflow"})
            assert "sci-fig-mcp" in wf_read["result"]["contents"][0]["text"]

            missing_res = c1.request("resources/read", {"uri": "sci-fig://skills/nonexistent-skill"})
            assert missing_res["error"]["code"] == -32002

            # structuredContent included for 2025-06-18
            probe_payload, is_err, raw_res = c1.call_tool("probe", {})
            assert not is_err and probe_payload["ok"] is True
            assert raw_res.get("structuredContent") == probe_payload

            # Error frames: unknown method (-32601), unknown tool (-32602), malformed & NaN JSON (-32700)
            unk_m = c1.request("nonexistent/method")
            assert unk_m["error"]["code"] == -32601
            unk_t = c1.request("tools/call", {"name": "no_such_tool", "arguments": {}})
            assert unk_t["error"]["code"] == -32602
            bad_json = c1.send_raw("{not-json")
            assert bad_json["error"]["code"] == -32700
            nan_json = c1.send_raw('{"jsonrpc":"2.0","id":999,"method":"ping","params":{"x":NaN}}')
            assert nan_json["error"]["code"] == -32700
            inf_json = c1.send_raw('{"jsonrpc":"2.0","id":1000,"method":"ping","params":{"x":1e999}}')
            assert inf_json["error"]["code"] == -32700
        finally:
            rc, err = c1.close()
            assert rc == 0, f"Unexpected MCP exit code {rc}: {err}"

        # Exact MAX_LINE_BYTES boundary (excluding CRLF): exact limit succeeds, +1 byte fails -32700
        exact_frame = b'{"jsonrpc":"2.0","id":1,"method":"ping","params":{"pad":"'
        pad_len = 32
        exact_frame += b"x" * pad_len + b'"}}'
        limit = len(exact_frame)
        over_frame = b'{"jsonrpc":"2.0","id":2,"method":"ping","params":{"pad":"' + b"x" * (pad_len + 1) + b'"}}'
        in_buf = io.BytesIO(exact_frame + b"\r\n" + over_frame + b"\r\n")
        out_buf = io.BytesIO()
        with mock.patch.object(mcp_server_mod, "MAX_LINE_BYTES", limit):
            mcp_server_mod.run_mcp_server(ws, in_stream=in_buf, out_stream=out_buf)
        boundary_resps = [json.loads(line) for line in out_buf.getvalue().decode("utf-8").splitlines() if line.strip()]
        assert len(boundary_resps) == 2
        assert boundary_resps[0]["result"] == {} and boundary_resps[0]["id"] == 1
        assert boundary_resps[1]["error"]["code"] == -32700

        # Test protocol negotiation on 2024-11-05 (no structuredContent)
        c2 = _McpStdioClient(ws)
        try:
            init2 = c2.request("initialize", {"protocolVersion": "2024-11-05", "capabilities": {}})
            assert init2["result"]["protocolVersion"] == "2024-11-05"
            _, is_err2, raw_res2 = c2.call_tool("probe", {})
            assert not is_err2 and "structuredContent" not in raw_res2
        finally:
            rc2, _ = c2.close()
            assert rc2 == 0

    print("PASS test_mcp_protocol_lifecycle_and_resources")


def test_mcp_probe_and_zero_host_path_leakage() -> None:
    with tempfile.TemporaryDirectory() as td:
        ws = Path(td) / "ws"
        ws.mkdir()
        client = _McpStdioClient(ws)
        try:
            client.request("initialize", {"protocolVersion": "2025-06-18"})
            probe, is_err, _ = client.call_tool("probe", {})
            assert not is_err and probe["ok"] is True
            for section, name in (("geometry", "sculta"), ("render", "blender_cpu"), ("render", "jolteon_cpu")):
                entry = probe[section][name]
                assert "path" not in entry, f"probe leaked 'path' key in {section}.{name}: {entry}"
                assert "executable" in entry

            # Trigger multiple error paths and verify zero host paths leak in any frame
            outside = str(ROOT / "examples" / "fe3o4_lif_multiscale.figure.json")
            p1, e1, _ = client.call_tool("validate", {"ir_file": outside})
            assert e1 and p1["error_code"] == "PATH_OUTSIDE_WORKSPACE"

            p2, e2, _ = client.call_tool("audit", {"project_dir": "missing.project"})
            assert e2 and p2["error_code"] == "FILE_NOT_FOUND"

            p3, e3, _ = client.call_tool("build", {"ir_file": "missing.json", "out_dir": "out.project", "extra": 1})
            assert e3 and p3["error_code"] == "INVALID_ARGUMENTS"
        finally:
            rc, _ = client.close()
            assert rc == 0
    print("PASS test_mcp_probe_and_zero_host_path_leakage")


def test_mcp_strict_path_sandbox_and_data_file_containment() -> None:
    with tempfile.TemporaryDirectory() as td:
        base = Path(td)
        ws = base / "ws"
        ws.mkdir()
        (ws / ".git").mkdir()
        outside_file = base / "secret.json"
        outside_file.write_text("{}", encoding="utf-8")

        # Direct unit tests of WorkspaceSandbox including symlink escape & symlink write rejection
        sb = WorkspaceSandbox(ws)
        for bad_raw, exp_code in (
            ("", "INVALID_PATH"),
            ("a\x00b", "INVALID_PATH"),
            ("\\\\server\\share\\x", "PATH_OUTSIDE_WORKSPACE"),
            ("//server/share/x", "PATH_OUTSIDE_WORKSPACE"),
            ("C:relative.json", "PATH_OUTSIDE_WORKSPACE"),
            ("../secret.json", "PATH_TRAVERSAL"),
            (str(outside_file), "PATH_OUTSIDE_WORKSPACE"),
        ):
            try:
                sb.resolve_path(bad_raw)
                raise AssertionError(f"Expected SandboxError({exp_code}) for {bad_raw!r}")
            except SandboxError as exc:
                assert exc.code == exp_code, f"For {bad_raw!r}, expected {exp_code}, got {exc.code}"

        # Mocked symlink escape and symlink write checks (always runs even without Windows symlink privilege)
        with mock.patch.object(Path, "is_symlink", return_value=True), mock.patch.object(
            Path, "resolve", return_value=outside_file.resolve()
        ):
            try:
                sb.resolve_path("escape_link/file.json")
                raise AssertionError("Expected SYMLINK_ESCAPE")
            except SandboxError as exc:
                assert exc.code == "SYMLINK_ESCAPE"

        inside_target = ws / "real_dir"
        inside_target.mkdir()
        with mock.patch.object(Path, "is_symlink", return_value=True):
            try:
                sb.resolve_path("sym_inside/out.json", allow_write=True)
                raise AssertionError("Expected SYMLINK_WRITE_FORBIDDEN")
            except SandboxError as exc:
                assert exc.code == "SYMLINK_WRITE_FORBIDDEN"

        # Real symlink test when OS permits creating symlinks
        real_sym = ws / "sym_out"
        try:
            real_sym.symlink_to(outside_file)
            try:
                sb.resolve_path("sym_out")
                raise AssertionError("Expected SYMLINK_ESCAPE on real symlink")
            except SandboxError as exc:
                assert exc.code == "SYMLINK_ESCAPE"
        except (OSError, NotImplementedError):
            pass

        # Copy fe3o4_lif_multiscale.figure.json into isolated ws WITHOUT examples/data/lif_rocksalt.cif
        fe_ir = json.loads((ROOT / "examples" / "fe3o4_lif_multiscale.figure.json").read_text(encoding="utf-8"))
        (ws / "fe.figure.json").write_text(json.dumps(fe_ir, indent=2), encoding="utf-8")

        client = _McpStdioClient(ws)
        try:
            client.request("initialize", {"protocolVersion": "2025-06-18"})

            # data_file containment: REPO_ROOT/examples/data/lif_rocksalt.cif MUST be blocked inside MCP!
            val_fail, is_err, _ = client.call_tool("validate", {"ir_file": "fe.figure.json"})
            assert not is_err and val_fail["valid"] is False
            assert any("ev_lif_cif" in e for e in val_fail["errors"]), f"Expected missing data_file error, got {val_fail}"

            # Failed build MUST NOT create ghost out_dir or lockfile
            bld_fail, bld_err, _ = client.call_tool(
                "build",
                {"ir_file": "fe.figure.json", "out_dir": "ghost_out.project", "backend": "vector2d"},
            )
            assert bld_err and bld_fail["error_code"] == "IR_VALIDATION_FAILED"
            assert not (ws / "ghost_out.project").exists(), "Failed build must not create ghost out_dir!"

            # Copy lif_rocksalt.cif inside workspace -> validate & vector2d build MUST now pass!
            (ws / "examples" / "data").mkdir(parents=True)
            shutil.copy2(ROOT / "examples" / "data" / "lif_rocksalt.cif", ws / "examples" / "data" / "lif_rocksalt.cif")

            val_ok, is_err_ok, _ = client.call_tool("validate", {"ir_file": "fe.figure.json"})
            assert not is_err_ok and val_ok["valid"] is True

            # Reject writing into .git or workspace root '.'
            for bad_out, exp_code in ((".", "WORKSPACE_ROOT_FORBIDDEN"), (".git/out.project", "PROTECTED_PATH")):
                r_bad, e_bad, _ = client.call_tool(
                    "build",
                    {"ir_file": "fe.figure.json", "out_dir": bad_out, "backend": "vector2d"},
                )
                assert e_bad and r_bad["error_code"] == exp_code, f"For out_dir={bad_out!r}: {r_bad}"

            # Build real project in workspace and verify audit.out + analyze-ref.out overwrite guards
            bld_ok, bld_ok_err, _ = client.call_tool(
                "build",
                {"ir_file": "fe.figure.json", "out_dir": "fe.project", "backend": "vector2d"},
            )
            assert not bld_ok_err and bld_ok["project_dir"] == "fe.project"

            for prot in ("fe.project/figure_ir.json", "fe.project/assets/evil.json", "fe.project/.locks.json"):
                a_bad, a_err, _ = client.call_tool("audit", {"project_dir": "fe.project", "out": prot})
                assert a_err and a_bad["error_code"] == "PROTECTED_OUTPUT_PATH", f"Protected {prot}: {a_bad}"

            shutil.copy2(ROOT / "examples" / "out_multiscale_2d.project" / "qa_phase1_2d_ppt.jpg", ws / "ref.jpg")
            r_over, e_over, _ = client.call_tool("analyze-ref", {"image_path": "ref.jpg", "out": "ref.jpg"})
            assert e_over and r_over["error_code"] == "PROTECTED_OUTPUT_PATH"
        finally:
            rc, _ = client.close()
            assert rc == 0
    print("PASS test_mcp_strict_path_sandbox_and_data_file_containment")


def test_mcp_end_to_end_workflow_build_audit_lock_edit_unlock_ref() -> None:
    with tempfile.TemporaryDirectory() as td:
        ws = Path(td) / "ws"
        ws.mkdir()
        ec_ir = json.loads((ROOT / "examples" / "electrocatalysis_nanosheet.figure.json").read_text(encoding="utf-8"))
        shutil.copy2(ROOT / "examples" / "out_electrocatalysis_25d.project" / "qa_phase3_25d_ppt_and_chrome.jpg", ws / "ref.jpg")

        client = _McpStdioClient(ws)
        try:
            client.request("initialize", {"protocolVersion": "2025-06-18"})

            # 1. analyze-ref
            ref_res, ref_err, _ = client.call_tool(
                "analyze-ref",
                {"image_path": "ref.jpg", "max_colors": 5, "out": "reports/ref_brief.json"},
            )
            assert not ref_err and ref_res["ok"] is True
            assert ref_res["out_path"] == "reports/ref_brief.json"
            assert (ws / "reports" / "ref_brief.json").is_file()

            # 2. validate (inline IR)
            val_res, val_err, _ = client.call_tool("validate", {"ir": ec_ir})
            assert not val_err and val_res["valid"] is True

            # 3. build (2.5d vector2d)
            bld_res, bld_err, _ = client.call_tool(
                "build",
                {"ir": ec_ir, "out_dir": "ec_25d.project", "backend": "vector2d", "modality": "2.5d"},
            )
            assert not bld_err and bld_res["modality"] == "2.5d"
            assert bld_res["svg_path"] == "ec_25d.project/figure_editable.svg"
            assert bld_res["pptx_path"] == "ec_25d.project/figure_editable.pptx"

            # 4. audit (nature_double, strict=True)
            aud_res, aud_err, _ = client.call_tool(
                "audit",
                {
                    "project_dir": "ec_25d.project",
                    "journal": "nature_double",
                    "strict": True,
                    "out": "reports/ec_audit.json",
                },
            )
            assert not aud_err and aud_res["overall_status"] == "PASS" and aud_res["passed"] is True
            assert (ws / "reports" / "ec_audit.json").is_file()

            # 5. lock -> direct edit fails LOCK_VIOLATION -> via_override=True succeeds
            lck_res, lck_err, _ = client.call_tool("lock", {"project_dir": "ec_25d.project", "object_id": "obj_ng"})
            assert not lck_err and "obj_ng" in lck_res["locked_objects"]

            viol_res, viol_err, _ = client.call_tool(
                "edit",
                {
                    "project_dir": "ec_25d.project",
                    "backend": "vector2d",
                    "operations": [{"op": "set_param", "object_id": "obj_ng", "key": "width", "scale": 1.1}],
                },
            )
            assert viol_err and viol_res["error_code"] == "LOCK_VIOLATION"

            # dry_run does not modify revision
            dry_res, dry_err, _ = client.call_tool(
                "edit",
                {
                    "project_dir": "ec_25d.project",
                    "backend": "vector2d",
                    "dry_run": True,
                    "operations": [
                        {"op": "set_param", "object_id": "obj_ng", "key": "width", "scale": 1.1, "via_override": True}
                    ],
                },
            )
            assert not dry_err and dry_res["status"] == "DRY_RUN_OK"

            ov_res, ov_err, _ = client.call_tool(
                "edit",
                {
                    "project_dir": "ec_25d.project",
                    "backend": "vector2d",
                    "operations": [
                        {"op": "set_param", "object_id": "obj_ng", "key": "width", "scale": 1.1, "via_override": True}
                    ],
                },
            )
            assert not ov_err and ov_res["status"] == "EDITED_AND_COMPILED"
            assert ov_res["compile"]["svg_path"] == "ec_25d.project/figure_editable.svg"

            # 6. unlock -> second unlock returns UNLOCK_NOT_FOUND
            unl_res, unl_err, _ = client.call_tool("unlock", {"project_dir": "ec_25d.project", "object_id": "obj_ng"})
            assert not unl_err and unl_res["status"] == "UNLOCKED"

            unl2_res, unl2_err, _ = client.call_tool("unlock", {"project_dir": "ec_25d.project", "object_id": "obj_ng"})
            assert unl2_err and unl2_res["error_code"] == "UNLOCK_NOT_FOUND"
        finally:
            rc, _ = client.close()
            assert rc == 0
    print("PASS test_mcp_end_to_end_workflow_build_audit_lock_edit_unlock_ref")


def test_mcp_concurrency_lock_protection() -> None:
    with tempfile.TemporaryDirectory() as td:
        ws = Path(td) / "ws"
        ws.mkdir()
        proj = ws / "conc.project"

        # 1. Re-entrancy check on project_exclusive_lock (same thread nests, removes lockfile on outermost exit;
        #    other thread must block until outermost exit)
        lock_file = proj / ".sci_fig.commit.lock"
        other_acquired = threading.Event()
        with project_exclusive_lock(proj, timeout_sec=5.0):
            assert lock_file.is_file()
            with project_exclusive_lock(proj, timeout_sec=5.0):
                assert lock_file.is_file()

                def _other() -> None:
                    with project_exclusive_lock(proj, timeout_sec=5.0):
                        other_acquired.set()

                t = threading.Thread(target=_other, daemon=True)
                t.start()
                time.sleep(0.08)
                assert not other_acquired.is_set(), "Other thread must wait while parent holds nested lock"
            assert lock_file.is_file(), "Inner re-entrant exit must NOT release OS lockfile"
        t.join(timeout=5.0)
        assert other_acquired.is_set(), "Other thread should acquire lock after outermost exit"
        assert not lock_file.exists()

        # Build a valid project inside ws
        ec_ir = json.loads((ROOT / "examples" / "electrocatalysis_nanosheet.figure.json").read_text(encoding="utf-8"))
        shutil.rmtree(proj)
        c_init = _McpStdioClient(ws)
        try:
            c_init.request("initialize", {"protocolVersion": "2025-06-18"})
            b_res, b_err, _ = c_init.call_tool(
                "build",
                {"ir": ec_ir, "out_dir": "conc.project", "backend": "vector2d", "modality": "2.5d"},
            )
            assert not b_err
        finally:
            c_init.close()

        # 2. Cross-process lock timeout check across edit / lock / unlock / build
        with project_exclusive_lock(proj, timeout_sec=5.0):
            c_to = _McpStdioClient(ws, lock_timeout=0.35)
            try:
                c_to.request("initialize", {"protocolVersion": "2025-06-18"})
                for tool_name, tool_args in (
                    (
                        "edit",
                        {
                            "project_dir": "conc.project",
                            "backend": "vector2d",
                            "operations": [{"op": "set_text", "target_kind": "title", "value": "Blocked"}],
                        },
                    ),
                    ("lock", {"project_dir": "conc.project", "object_id": "obj_ng"}),
                    ("unlock", {"project_dir": "conc.project", "object_id": "obj_ng"}),
                    ("build", {"ir": ec_ir, "out_dir": "conc.project", "backend": "vector2d", "modality": "2.5d"}),
                ):
                    res_to, err_to, _ = c_to.call_tool(tool_name, tool_args)
                    assert err_to and res_to["error_code"] == "CONCURRENT_LOCK_TIMEOUT", (
                        f"Expected CONCURRENT_LOCK_TIMEOUT on {tool_name}, got {res_to}"
                    )
            finally:
                c_to.close()

        # 3. Two concurrent MCP subprocesses running edits on the same project serialize cleanly
        c_a = _McpStdioClient(ws, lock_timeout=15.0)
        c_b = _McpStdioClient(ws, lock_timeout=15.0)
        results: List[Tuple[str, Dict[str, Any], bool]] = []
        r_lock = threading.Lock()
        barrier = threading.Barrier(2)

        def _worker(tag: str, client: _McpStdioClient, key: str, hex_val: str) -> None:
            client.request("initialize", {"protocolVersion": "2025-06-18"})
            barrier.wait(timeout=5.0)
            res, is_err, _ = client.call_tool(
                "edit",
                {
                    "project_dir": "conc.project",
                    "backend": "vector2d",
                    "operations": [{"op": "set_color", "color_key": key, "hex": hex_val}],
                },
            )
            with r_lock:
                results.append((tag, res, is_err))

        t_a = threading.Thread(target=_worker, args=("A", c_a, "nanosheet", "#1E3A8A"))
        t_b = threading.Thread(target=_worker, args=("B", c_b, "catalyst_particle", "#9A3412"))
        try:
            t_a.start()
            t_b.start()
            t_a.join(timeout=20.0)
            t_b.join(timeout=20.0)
        finally:
            c_a.close()
            c_b.close()

        assert len(results) == 2 and all(not err for _, _, err in results), f"Concurrent edits should serialize cleanly: {results}"
        revs = sorted(res["revision"] for _, res, _ in results)
        assert revs == [1, 2], f"Expected sequential revisions [1, 2], got {revs}"
        final_ir = json.loads((proj / "figure_ir.json").read_text(encoding="utf-8"))
        assert final_ir["visual_direction"]["color_semantics"]["nanosheet"] == "#1E3A8A"
        assert final_ir["visual_direction"]["color_semantics"]["catalyst_particle"] == "#9A3412"
    print("PASS test_mcp_concurrency_lock_protection")


def test_cli_mcp_parity_and_packaging() -> None:
    # 1. `sci-fig probe --redact-paths` zero host paths
    p_probe = subprocess.run(
        [sys.executable, "-m", "sci_fig.cli", "probe", "--redact-paths"],
        cwd=str(ROOT),
        capture_output=True,
        text=True,
        check=True,
    )
    _assert_no_host_paths(p_probe.stdout, ROOT)
    probe_data = json.loads(p_probe.stdout)
    assert "path" not in probe_data["render"]["blender_cpu"]
    assert "executable" in probe_data["render"]["blender_cpu"]

    # 2. `sci-fig mcp --help` and `sci-fig-mcp --help`
    p_cli_mcp = subprocess.run(
        [sys.executable, "-m", "sci_fig.cli", "mcp", "--help"],
        cwd=str(ROOT),
        capture_output=True,
        text=True,
        check=True,
    )
    assert "--workspace" in p_cli_mcp.stdout and "--lock-timeout" in p_cli_mcp.stdout

    venv_scripts = Path(sys.executable).parent
    mcp_exe = venv_scripts / ("sci-fig-mcp.exe" if os.name == "nt" else "sci-fig-mcp")
    if mcp_exe.is_file():
        p_exe = subprocess.run([str(mcp_exe), "--help"], capture_output=True, text=True, check=True)
        assert "--workspace" in p_exe.stdout

    # 3. skills_catalog SSOT + schema_v1.json + packaged _skills_data fallback + pyproject.toml console_scripts
    assert (ROOT / "skills" / "__init__.py").is_file(), "skills/__init__.py required for Python <=3.11 wheel resources"
    skills = list_skills()
    assert {s["id"] for s in skills} == _EXPECTED_SKILLS
    for s in skills:
        assert read_skill(s["id"]).strip()
    assert json.loads(read_schema_v1())["$schema"].startswith("https://json-schema.org/draft/2020-12")

    with tempfile.TemporaryDirectory() as td:
        pkg_skills = Path(td) / "_skills_data"
        shutil.copytree(ROOT / "skills", pkg_skills)
        with mock.patch.object(skills_catalog_mod, "_repo_skills_dir", return_value=None), mock.patch.object(
            skills_catalog_mod, "_packaged_skills_dir", return_value=pkg_skills
        ):
            pkg_listed = skills_catalog_mod.list_skills()
            assert {s["id"] for s in pkg_listed} == _EXPECTED_SKILLS
            assert "sci-fig-mcp" in skills_catalog_mod.read_skill("sci-fig-workflow")

    pyproj = (ROOT / "pyproject.toml").read_text(encoding="utf-8")
    assert 'sci-fig-mcp = "sci_fig.mcp.server:main"' in pyproj
    scripts = pyproj.split("[project.scripts]", 1)[1].split("[", 1)[0].splitlines()
    for name in ("scidrawing", "sci-fig"):
        assert f'{name} = "sci_fig.cli:main"' in scripts
        exe = venv_scripts / (name + ".exe" if os.name == "nt" else name)
        if exe.is_file():
            help_text = subprocess.check_output([str(exe), "--help"], text=True)
            assert help_text.startswith(f"usage: {name} "), help_text
    print("PASS test_cli_mcp_parity_and_packaging")


if __name__ == "__main__":
    test_mcp_protocol_lifecycle_and_resources()
    test_mcp_probe_and_zero_host_path_leakage()
    test_mcp_strict_path_sandbox_and_data_file_containment()
    test_mcp_end_to_end_workflow_build_audit_lock_edit_unlock_ref()
    test_mcp_concurrency_lock_protection()
    test_cli_mcp_parity_and_packaging()
    print("ALL PHASE 4 AGENT ECOSYSTEM, MCP, SANDBOX, LOCK & PACKAGING TESTS PASSED!")
