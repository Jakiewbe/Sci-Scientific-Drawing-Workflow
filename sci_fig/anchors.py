"""Single-source Named Anchor Protocol v1 (`*.anchors.json`) and M1 transform guards.

Pure Python stdlib module (zero top-level PIL / bpy / numpy / yaml dependencies) so both
host-side composition (`flow_specs.py`, `draw2d.py`, `studio3d.py`) and Blender's bundled
Python runtime can import and emit schema-v1 anchor sidecars cleanly.
"""
from __future__ import annotations

from dataclasses import dataclass
import hashlib
import json
import math
import os
from pathlib import Path, PureWindowsPath
import re
import tempfile
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

ANCHOR_SCHEMA_VERSION = 1
ANCHOR_SPACE = "asset_uv_top_left"
VALID_VISIBILITY = frozenset({"visible", "occluded", "unknown"})

_SHA256_RE = re.compile(r"^[0-9a-fA-F]{64}$")
_ALLOWED_TOP_KEYS = frozenset(
    {"version", "asset", "asset_sha256", "space", "size_px", "viewbox", "anchors"}
)
_ALLOWED_ANCHOR_KEYS = frozenset({"uv", "visibility"})


@dataclass(frozen=True)
class AnchorEntry:
    """Single validated named anchor in normalized top-left asset UV space."""

    name: str
    uv: Tuple[float, float]
    visibility: str


@dataclass(frozen=True)
class AnchorResolution:
    """Result of resolving a named anchor for an overlay binding."""

    name: str
    uv: Tuple[float, float]
    visibility: str
    warning: Optional[str] = None


@dataclass(frozen=True)
class AnchorSidecar:
    """Validated v1 `*.anchors.json` sidecar document."""

    version: int
    asset: str
    asset_sha256: str
    space: str
    anchors: Dict[str, AnchorEntry]
    size_px: Optional[Tuple[int, int]] = None
    viewbox: Optional[Tuple[float, float, float, float]] = None
    source_path: Optional[Path] = None
    sidecar_sha256: Optional[str] = None

    def names(self) -> List[str]:
        return list(self.anchors.keys())

    def get(self, name: str) -> Optional[AnchorEntry]:
        return self.anchors.get(name)

    def resolve(self, name: str, *, allow_occluded: bool = False) -> AnchorResolution:
        """Look up a named anchor and enforce visibility semantics."""
        if not isinstance(name, str) or not name.strip():
            raise ValueError("ANCHOR_NAME_INVALID: anchor name must be a non-empty string.")
        entry = self.anchors.get(name)
        if entry is None:
            avail = sorted(self.anchors.keys())
            raise ValueError(
                f"ANCHOR_NOT_FOUND: unknown anchor {name!r} for asset {self.asset!r}. "
                f"Available anchors: {avail!r}."
            )
        if entry.visibility == "occluded":
            if not allow_occluded:
                raise ValueError(
                    f"ANCHOR_OCCLUDED: anchor {name!r} on asset {self.asset!r} is occluded in the rendered view. "
                    "Adjust camera/cutaway so the landmark is visible, or set allow_occluded: true explicitly."
                )
            return AnchorResolution(
                name=entry.name,
                uv=entry.uv,
                visibility="occluded",
                warning=f"Anchor {entry.name!r} is occluded in the rendered view (allowed via allow_occluded=True).",
            )
        if entry.visibility == "unknown":
            return AnchorResolution(
                name=entry.name,
                uv=entry.uv,
                visibility="unknown",
                warning=f"Anchor {entry.name!r} has visibility='unknown' (occlusion raycast was not performed).",
            )
        return AnchorResolution(name=entry.name, uv=entry.uv, visibility="visible", warning=None)

    def to_dict(self) -> Dict[str, Any]:
        payload: Dict[str, Any] = {
            "version": self.version,
            "asset": self.asset,
            "asset_sha256": self.asset_sha256,
            "space": self.space,
        }
        if self.size_px is not None:
            payload["size_px"] = [self.size_px[0], self.size_px[1]]
        if self.viewbox is not None:
            payload["viewbox"] = list(self.viewbox)
        payload["anchors"] = {
            k: {"uv": [entry.uv[0], entry.uv[1]], "visibility": entry.visibility}
            for k, entry in self.anchors.items()
        }
        return payload


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_file(path: Path | str) -> str:
    h = hashlib.sha256()
    with Path(path).open("rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def _get_sandbox_root() -> Optional[Path]:
    """Return active restricted sandbox root when available, without pulling in host-only deps."""
    try:
        from sci_fig.ir.validator import _RESTRICTED_DATA_ROOT

        return _RESTRICTED_DATA_ROOT.get()
    except Exception:
        return None


def _is_finite_real(val: Any) -> bool:
    return type(val) in (int, float) and math.isfinite(float(val))


def _validate_safe_rel_path(
    raw: Any,
    *,
    kind: str,
    allowed_suffixes: Optional[Tuple[str, ...]] = None,
) -> Path:
    if not isinstance(raw, str) or not raw.strip() or "\x00" in raw:
        raise ValueError(f"ANCHOR_PATH_INVALID: {kind} path must be a non-empty relative string.")
    if ":" in raw or raw.replace("/", "\\").startswith("\\\\"):
        raise ValueError(
            f"ANCHOR_PATH_ESCAPE: {kind} path {raw!r} must be a relative path inside the workspace."
        )
    win = PureWindowsPath(raw)
    posix_candidate = Path(raw)
    if (
        win.anchor
        or posix_candidate.anchor
        or ".." in win.parts
        or any(part.rstrip(" .") != part for part in win.parts)
    ):
        raise ValueError(
            f"ANCHOR_PATH_ESCAPE: {kind} path {raw!r} escapes or violates workspace path containment."
        )
    rel = Path(*win.parts)
    if allowed_suffixes is not None and rel.suffix.lower() not in allowed_suffixes:
        raise ValueError(
            f"ANCHOR_PATH_INVALID: {kind} path {raw!r} must have suffix in {allowed_suffixes}."
        )
    return rel


def resolve_anchors_path(raw_path: str, base_dir: Path | str) -> Path:
    """Resolve an `anchors_file` path strictly inside `base_dir` (and sandbox root if active)."""
    rel = _validate_safe_rel_path(raw_path, kind="anchors_file", allowed_suffixes=(".json",))
    root = Path(base_dir or ".").resolve()
    sandbox = _get_sandbox_root()
    candidate = root / rel
    resolved = candidate.resolve()
    if not resolved.is_relative_to(root):
        raise ValueError(
            f"ANCHOR_PATH_ESCAPE: anchors_file {raw_path!r} resolves outside workspace root {root.name!r}."
        )
    if sandbox is not None and not resolved.is_relative_to(sandbox.resolve()):
        raise ValueError(
            f"ANCHOR_PATH_ESCAPE: anchors_file {raw_path!r} resolves outside restricted sandbox root."
        )
    if not resolved.is_file():
        raise ValueError(
            f"ANCHOR_FILE_NOT_FOUND: anchors_file {raw_path!r} not found under {root.name!r}."
        )
    return resolved


def parse_strict_json(raw_text: str, *, source: str = "<anchors>") -> Any:
    """Parse JSON while rejecting duplicate keys at any depth and non-finite constants (NaN/Infinity)."""

    def _no_duplicate_keys(pairs: List[Tuple[str, Any]]) -> Dict[str, Any]:
        out: Dict[str, Any] = {}
        for k, v in pairs:
            if k in out:
                raise ValueError(f"ANCHOR_DUPLICATE_KEY: duplicate JSON key {k!r} in {source}.")
            out[k] = v
        return out

    def _reject_constant(token: str) -> Any:
        raise ValueError(f"ANCHOR_NON_FINITE: non-finite JSON numeric constant {token!r} in {source}.")

    try:
        return json.loads(
            raw_text,
            object_pairs_hook=_no_duplicate_keys,
            parse_constant=_reject_constant,
        )
    except ValueError as exc:
        if str(exc).startswith("ANCHOR_"):
            raise
        raise ValueError(f"ANCHOR_JSON_INVALID: failed to parse {source}: {exc}") from exc


def validate_anchors_payload(
    data: Any,
    *,
    source: str = "<anchors>",
    source_path: Optional[Path] = None,
    sidecar_sha256: Optional[str] = None,
) -> AnchorSidecar:
    """Strictly validate a parsed v1 anchor sidecar mapping and return an `AnchorSidecar`."""
    if not isinstance(data, Mapping):
        raise ValueError(f"ANCHOR_SCHEMA_INVALID: {source} must be a JSON object.")

    extra_top = set(data.keys()) - _ALLOWED_TOP_KEYS
    if extra_top:
        raise ValueError(
            f"ANCHOR_SCHEMA_INVALID: unexpected top-level key(s) {sorted(extra_top)} in {source}."
        )

    version = data.get("version")
    if type(version) is not int or version != ANCHOR_SCHEMA_VERSION:
        raise ValueError(
            f"ANCHOR_UNSUPPORTED_VERSION: expected version={ANCHOR_SCHEMA_VERSION}, got {version!r} in {source}."
        )

    space = data.get("space")
    if space != ANCHOR_SPACE:
        raise ValueError(
            f"ANCHOR_UNSUPPORTED_SPACE: expected space={ANCHOR_SPACE!r}, got {space!r} in {source}."
        )

    asset_raw = data.get("asset")
    asset_rel = _validate_safe_rel_path(asset_raw, kind="asset")
    asset_str = asset_rel.as_posix()

    sha_raw = data.get("asset_sha256")
    if not isinstance(sha_raw, str) or not _SHA256_RE.fullmatch(sha_raw):
        raise ValueError(
            f"ANCHOR_INVALID_HASH: asset_sha256 must be a 64-character hex SHA-256 digest in {source}."
        )
    asset_sha = sha_raw.lower()

    has_size_px = "size_px" in data and data["size_px"] is not None
    has_viewbox = "viewbox" in data and data["viewbox"] is not None
    if has_size_px == has_viewbox:
        raise ValueError(
            f"ANCHOR_SCHEMA_INVALID: {source} must specify exactly one of 'size_px' (raster) or 'viewbox' (SVG)."
        )

    size_px: Optional[Tuple[int, int]] = None
    viewbox: Optional[Tuple[float, float, float, float]] = None
    if has_size_px:
        raw_sz = data["size_px"]
        if (
            not isinstance(raw_sz, (list, tuple))
            or len(raw_sz) != 2
            or any(type(v) is not int or v <= 0 for v in raw_sz)
        ):
            raise ValueError(f"ANCHOR_SCHEMA_INVALID: size_px must be [W, H] positive integers in {source}.")
        size_px = (int(raw_sz[0]), int(raw_sz[1]))
    else:
        raw_vb = data["viewbox"]
        if (
            not isinstance(raw_vb, (list, tuple))
            or len(raw_vb) != 4
            or any(not _is_finite_real(v) for v in raw_vb)
            or float(raw_vb[2]) <= 0.0
            or float(raw_vb[3]) <= 0.0
        ):
            raise ValueError(
                f"ANCHOR_SCHEMA_INVALID: viewbox must be [x, y, w, h] finite numbers with w>0, h>0 in {source}."
            )
        viewbox = (float(raw_vb[0]), float(raw_vb[1]), float(raw_vb[2]), float(raw_vb[3]))

    raw_anchors = data.get("anchors")
    if not isinstance(raw_anchors, Mapping):
        raise ValueError(f"ANCHOR_SCHEMA_INVALID: 'anchors' must be an object mapping names to entries in {source}.")

    parsed_anchors: Dict[str, AnchorEntry] = {}
    for raw_name, raw_entry in raw_anchors.items():
        if not isinstance(raw_name, str) or not raw_name.strip():
            raise ValueError(f"ANCHOR_NAME_INVALID: anchor names must be non-empty strings in {source}.")
        if not isinstance(raw_entry, Mapping):
            raise ValueError(f"ANCHOR_SCHEMA_INVALID: anchor {raw_name!r} must be an object in {source}.")
        extra_entry = set(raw_entry.keys()) - _ALLOWED_ANCHOR_KEYS
        if extra_entry:
            raise ValueError(
                f"ANCHOR_SCHEMA_INVALID: anchor {raw_name!r} has unexpected key(s) {sorted(extra_entry)} in {source}."
            )
        uv_raw = raw_entry.get("uv")
        if (
            not isinstance(uv_raw, (list, tuple))
            or len(uv_raw) != 2
            or any(not _is_finite_real(v) for v in uv_raw)
        ):
            raise ValueError(
                f"ANCHOR_INVALID_UV: anchor {raw_name!r} uv must be two finite numbers [u, v] in {source}."
            )
        u, v = float(uv_raw[0]), float(uv_raw[1])
        if not (0.0 <= u <= 1.0 and 0.0 <= v <= 1.0):
            raise ValueError(
                f"ANCHOR_INVALID_UV: anchor {raw_name!r} uv={[u, v]} is outside [0, 1] in {source}."
            )
        vis = raw_entry.get("visibility")
        if not isinstance(vis, str) or vis not in VALID_VISIBILITY:
            raise ValueError(
                f"ANCHOR_INVALID_VISIBILITY: anchor {raw_name!r} visibility must be one of "
                f"{sorted(VALID_VISIBILITY)}, got {vis!r} in {source}."
            )
        parsed_anchors[raw_name] = AnchorEntry(name=raw_name, uv=(u, v), visibility=vis)

    return AnchorSidecar(
        version=ANCHOR_SCHEMA_VERSION,
        asset=asset_str,
        asset_sha256=asset_sha,
        space=ANCHOR_SPACE,
        anchors=parsed_anchors,
        size_px=size_px,
        viewbox=viewbox,
        source_path=source_path,
        sidecar_sha256=sidecar_sha256,
    )


def build_anchors_payload(
    *,
    asset: str,
    asset_sha256: str,
    anchors: Mapping[str, Mapping[str, Any]],
    size_px: Optional[Sequence[int]] = None,
    viewbox: Optional[Sequence[float]] = None,
) -> Dict[str, Any]:
    """Construct and validate a canonical schema-v1 anchor sidecar dictionary."""
    payload: Dict[str, Any] = {
        "version": ANCHOR_SCHEMA_VERSION,
        "asset": str(asset),
        "asset_sha256": str(asset_sha256).lower(),
        "space": ANCHOR_SPACE,
        "anchors": {
            str(k): {
                "uv": [float(v["uv"][0]), float(v["uv"][1])],
                "visibility": str(v.get("visibility", "visible")),
            }
            for k, v in anchors.items()
        },
    }
    if size_px is not None:
        payload["size_px"] = [int(size_px[0]), int(size_px[1])]
    if viewbox is not None:
        payload["viewbox"] = [float(x) for x in viewbox]
    validated = validate_anchors_payload(payload, source="<build_anchors_payload>")
    return validated.to_dict()


def write_anchors_sidecar(anchors_path: Path | str, payload: Mapping[str, Any]) -> Path:
    """Validate and atomically write a schema-v1 `*.anchors.json` sidecar file."""
    dest = Path(anchors_path)
    validated = validate_anchors_payload(payload, source=dest.name)
    text = json.dumps(validated.to_dict(), indent=2, ensure_ascii=False, allow_nan=False) + "\n"
    dest.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=f".{dest.name}.", suffix=".tmp", dir=str(dest.parent))
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write(text.encode("utf-8"))
        os.replace(str(tmp_path), str(dest))
    except Exception:
        if tmp_path.exists():
            try:
                tmp_path.unlink()
            except OSError:
                pass
        raise
    return dest


def load_anchors_sidecar(
    anchors_path: Path | str,
    *,
    base_dir: Optional[Path | str] = None,
    expected_asset_sha256: Optional[str] = None,
    asset_path: Optional[Path | str] = None,
    verify_asset: bool = True,
) -> AnchorSidecar:
    """Strictly load and verify a schema-v1 `*.anchors.json` sidecar against its bound asset."""
    p = Path(anchors_path)
    if base_dir is not None:
        root = Path(base_dir).resolve()
        if not p.is_absolute():
            p = resolve_anchors_path(str(anchors_path), root)
        else:
            p = p.resolve()
            if not p.is_relative_to(root):
                raise ValueError(
                    f"ANCHOR_PATH_ESCAPE: anchors_path {anchors_path!r} escapes base_dir {root.name!r}."
                )
            sandbox = _get_sandbox_root()
            if sandbox is not None and not p.is_relative_to(sandbox.resolve()):
                raise ValueError(
                    f"ANCHOR_PATH_ESCAPE: anchors_path {anchors_path!r} escapes restricted sandbox root."
                )
            if p.suffix.lower() != ".json":
                raise ValueError(f"ANCHOR_PATH_INVALID: expected .json sidecar, got {p.name!r}.")
            if not p.is_file():
                raise ValueError(f"ANCHOR_FILE_NOT_FOUND: anchors file not found: {p.name!r}.")
    else:
        p = p.resolve()
        sandbox = _get_sandbox_root()
        if sandbox is not None and not p.is_relative_to(sandbox.resolve()):
            raise ValueError(
                f"ANCHOR_PATH_ESCAPE: anchors_path {anchors_path!r} escapes restricted sandbox root."
            )
        if p.suffix.lower() != ".json":
            raise ValueError(f"ANCHOR_PATH_INVALID: expected .json sidecar, got {p.name!r}.")
        if not p.is_file():
            raise ValueError(f"ANCHOR_FILE_NOT_FOUND: anchors file not found: {p.name!r}.")

    raw_bytes = p.read_bytes()
    sidecar_sha = sha256_bytes(raw_bytes)
    parsed = parse_strict_json(raw_bytes.decode("utf-8-sig"), source=p.name)
    sidecar = validate_anchors_payload(
        parsed,
        source=p.name,
        source_path=p,
        sidecar_sha256=sidecar_sha,
    )

    if expected_asset_sha256 is not None:
        exp = str(expected_asset_sha256).lower()
        if not _SHA256_RE.fullmatch(exp):
            raise ValueError(f"ANCHOR_INVALID_HASH: expected_asset_sha256 must be 64-hex, got {expected_asset_sha256!r}.")
        if sidecar.asset_sha256 != exp:
            raise ValueError(
                f"ANCHOR_HASH_MISMATCH: sidecar {p.name!r} records asset_sha256={sidecar.asset_sha256[:12]}... "
                f"but bound asset has sha256={exp[:12]}.... Regenerate the asset and its *.anchors.json sidecar together."
            )
    elif verify_asset:
        check_root = Path(base_dir).resolve() if base_dir is not None else p.parent.resolve()
        if asset_path is not None:
            resolved_asset = Path(asset_path).resolve()
        else:
            resolved_asset = (p.parent / sidecar.asset).resolve()
        if not resolved_asset.is_relative_to(check_root):
            raise ValueError(
                f"ANCHOR_PATH_ESCAPE: asset {sidecar.asset!r} referenced by {p.name!r} escapes workspace root."
            )
        sandbox = _get_sandbox_root()
        if sandbox is not None and not resolved_asset.is_relative_to(sandbox.resolve()):
            raise ValueError(
                f"ANCHOR_PATH_ESCAPE: asset {sidecar.asset!r} referenced by {p.name!r} escapes sandbox root."
            )
        if not resolved_asset.is_file():
            raise ValueError(
                f"ANCHOR_ASSET_MISSING: asset {sidecar.asset!r} referenced by {p.name!r} does not exist."
            )
        actual_sha = sha256_file(resolved_asset)
        if sidecar.asset_sha256 != actual_sha:
            raise ValueError(
                f"ANCHOR_HASH_MISMATCH: sidecar {p.name!r} records asset_sha256={sidecar.asset_sha256[:12]}... "
                f"but {resolved_asset.name!r} on disk has sha256={actual_sha[:12]}.... "
                "Regenerate the asset and its *.anchors.json sidecar together."
            )

    return sidecar


def validate_step_anchor_transform(
    generator: str,
    params: Mapping[str, Any],
    *,
    step_id: str = "",
) -> None:
    """Enforce the M1 exact-UV transform guard for any step binding `anchors_file`.

    In Milestone 1, named anchors map directly onto the uncropped, aspect-preserving
    `fit: contain` layer rectangle. Any cropping, stretching, clipping, or pixel-trimming
    transform that alters asset UV mapping MUST fail explicitly rather than silently
    mis-pointing overlays.
    """
    prefix = f"step {step_id!r}: " if step_id else ""
    if generator == "external_image":
        fit = str(params.get("fit", "contain"))
        if fit != "contain":
            raise ValueError(
                f"ANCHOR_TRANSFORM_UNSUPPORTED: {prefix}anchors_file requires fit='contain' in M1 "
                f"(got fit={fit!r}). Cropped ('cover') or stretched ('fill') image fits shift UV coordinates "
                "and would mis-point overlays. Set fit: contain or crop the source image before emitting anchors."
            )
        if params.get("crop_uv") is not None:
            raise ValueError(
                f"ANCHOR_TRANSFORM_UNSUPPORTED: {prefix}anchors_file cannot be combined with crop_uv in M1. "
                "Crop the image and remap/regenerate *.anchors.json prior to binding."
            )
        if bool(params.get("auto_trim", False)):
            raise ValueError(
                f"ANCHOR_TRANSFORM_UNSUPPORTED: {prefix}anchors_file cannot be combined with auto_trim=true in M1. "
                "Disable auto_trim (or crop/remap anchors via studio3d.run_blender_script(tight_crop=True))."
            )
        remove_bg = params.get("remove_bg", "none")
        if remove_bg not in (None, "none"):
            raise ValueError(
                f"ANCHOR_TRANSFORM_UNSUPPORTED: {prefix}anchors_file cannot be combined with remove_bg={remove_bg!r} in M1. "
                "Render/export with a clean transparent background and remove_bg: none."
            )
        clip = params.get("clip", "none")
        if clip not in (None, "none"):
            raise ValueError(
                f"ANCHOR_TRANSFORM_UNSUPPORTED: {prefix}anchors_file requires clip='none' in M1 "
                f"(got clip={clip!r}), because clipped frames alter the Picture layer rectangle."
            )
        return

    if generator == "external_svg":
        if params.get("preserve_aspect", True) is False:
            raise ValueError(
                f"ANCHOR_TRANSFORM_UNSUPPORTED: {prefix}anchors_file on plot_svg requires preserve_aspect=true in M1 "
                "(got preserve_aspect=false). Anisotropic stretching alters aspect-preserving anchor mapping."
            )
        return

    raise ValueError(
        f"ANCHOR_UNSUPPORTED_ASSET: {prefix}anchors_file is only supported on external image/photo and "
        f"plot_svg steps in M1 (got generator={generator!r})."
    )
