"""Controlled Extension Mode (Python Mesh v1) with AST guard, isolated `python -I` subprocess,
runtime audit hook, deterministic dual-run checking, and explicit CLI/MCP trust boundary.

Trust model (honest security posture):
- Python-level AST & audit hooks guard against accidental agent mistakes and enforce pure
  deterministic geometry generation, NOT OS-kernel isolation against adversarial code.
- Real authorization boundary:
  1. CLI requires explicit `--allow-extensions`.
  2. MCP denies extensions by default; requires BOTH `--enable-extensions` AND human-approved
     SHA-256 listed in an out-of-workspace approval registry (`sci-fig ext approve <sha256>`).
"""
from __future__ import annotations

import ast
import hashlib
import json
import math
import os
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import numpy as np

from sci_fig._optional_deps import require_optional

EXTENSION_API_VERSION = "1.0"
ALLOWED_IMPORT_ROOTS = frozenset({"math", "numpy", "scipy", "trimesh", "typing", "__future__"})
FORBIDDEN_CALL_NAMES = frozenset({
    "open",
    "eval",
    "exec",
    "compile",
    "__import__",
    "getattr",
    "setattr",
    "delattr",
    "globals",
    "locals",
    "vars",
    "breakpoint",
    "input",
})
ALLOWED_SVG_PRIM_TYPES = frozenset({"path", "circle", "ellipse", "rect", "polygon", "polyline", "line"})
DEFAULT_MAX_WALL_S = 15.0
HARD_MAX_WALL_S = 30.0
DEFAULT_MAX_FACES = 60_000
HARD_MAX_FACES = 200_000


def default_approval_registry_path() -> Path:
    env_p = os.environ.get("SCI_FIG_APPROVAL_REGISTRY")
    if env_p:
        return Path(env_p)
    return Path.home() / ".sci_fig" / "approved_extensions.json"


def load_approved_extensions(registry_path: Optional[Path] = None) -> Dict[str, Any]:
    reg = Path(registry_path) if registry_path is not None else default_approval_registry_path()
    if not reg.is_file():
        return {"schema_version": "1.0.0", "approved": {}}
    try:
        data = json.loads(reg.read_text(encoding="utf-8"))
    except Exception as exc:
        raise ValueError(f"EXT_REGISTRY_CORRUPT approval registry {reg.name} is unreadable JSON: {exc}") from exc
    if not isinstance(data, dict) or not isinstance(data.get("approved"), dict):
        raise ValueError(f"EXT_REGISTRY_CORRUPT approval registry {reg.name} has invalid structure")
    return data


def is_extension_approved(sha256_hex: str, registry_path: Optional[Path] = None) -> bool:
    reg = load_approved_extensions(registry_path)
    return sha256_hex.lower() in {k.lower() for k in reg.get("approved", {}).keys()}


def approve_extension_sha(
    sha256_hex: str,
    label: str = "",
    registry_path: Optional[Path] = None,
) -> Path:
    h = sha256_hex.strip().lower()
    if len(h) != 64 or any(c not in "0123456789abcdef" for c in h):
        raise ValueError(f"EXT_INVALID_SHA sha256 must be 64 lowercase hex chars, got {sha256_hex!r}")
    reg_path = Path(registry_path) if registry_path is not None else default_approval_registry_path()
    reg_path.parent.mkdir(parents=True, exist_ok=True)
    data = load_approved_extensions(reg_path)
    data.setdefault("approved", {})[h] = {"label": str(label)}
    tmp = reg_path.with_suffix(".tmp.json")
    tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    os.replace(str(tmp), str(reg_path))
    return reg_path


def compute_script_sha256(script_path: Path) -> str:
    return hashlib.sha256(script_path.read_bytes()).hexdigest()


def scan_extension_source(source: str) -> List[str]:
    """Static AST whitelist guard for pure deterministic geometry extension scripts."""
    errs: List[str] = []
    try:
        tree = ast.parse(source)
    except SyntaxError as exc:
        return [f"EXT_SYNTAX_ERROR line {exc.lineno}: {exc.msg}"]

    has_build = False
    for node in ast.walk(tree):
        if isinstance(node, ast.FunctionDef) and node.name == "build":
            has_build = True
        elif isinstance(node, ast.Import):
            for alias in node.names:
                root = alias.name.split(".", 1)[0]
                if root not in ALLOWED_IMPORT_ROOTS:
                    errs.append(f"EXT_FORBIDDEN_IMPORT import '{alias.name}' is not allowed")
        elif isinstance(node, ast.ImportFrom):
            mod = node.module or ""
            root = mod.split(".", 1)[0]
            if node.level != 0 or root not in ALLOWED_IMPORT_ROOTS:
                errs.append(f"EXT_FORBIDDEN_IMPORT from '{mod}' import is not allowed")
        elif isinstance(node, ast.Call):
            if isinstance(node.func, ast.Name) and node.func.id in FORBIDDEN_CALL_NAMES:
                errs.append(f"EXT_FORBIDDEN_CALL call to '{node.func.id}()' is not allowed")
        elif isinstance(node, ast.Attribute):
            if node.attr.startswith("__") and node.attr.endswith("__"):
                errs.append(f"EXT_FORBIDDEN_DUNDER access to '{node.attr}' is not allowed")
        elif isinstance(node, ast.Name):
            if node.id in FORBIDDEN_CALL_NAMES:
                errs.append(f"EXT_FORBIDDEN_CALL reference to '{node.id}' is not allowed")
            elif node.id.startswith("__") and node.id.endswith("__") and node.id not in ("__name__",):
                errs.append(f"EXT_FORBIDDEN_DUNDER reference to '{node.id}' is not allowed")

    if not has_build:
        errs.append("EXT_MISSING_BUILD extension script must define pure function `def build(params, rng):`")
    return errs


def _validate_svg_primitives(prims: Any, color_semantics: Optional[Dict[str, str]]) -> List[Dict[str, Any]]:
    if prims is None:
        return []
    if not isinstance(prims, list):
        raise ValueError("EXT_INVALID_SVG2D svg_primitives must be a list")
    if len(prims) > 2000:
        raise ValueError(f"EXT_INVALID_SVG2D svg_primitives count {len(prims)} exceeds 2000 limit")
    clean: List[Dict[str, Any]] = []
    for i, p in enumerate(prims):
        if not isinstance(p, dict):
            raise ValueError(f"EXT_INVALID_SVG2D primitive[{i}] must be a dict")
        kind = str(p.get("type", "")).lower()
        if kind not in ALLOWED_SVG_PRIM_TYPES:
            raise ValueError(f"EXT_INVALID_SVG2D primitive[{i}] unsupported type {kind!r}")
        for forbidden_k in ("href", "xlink:href", "style", "onload", "onclick", "script", "foreignObject"):
            if forbidden_k in p:
                raise ValueError(f"EXT_INVALID_SVG2D primitive[{i}] forbidden key {forbidden_k!r}")
        # Validate color_key references color_semantics or safe none/neutral
        for ck in ("fill_key", "stroke_key"):
            if ck in p and p[ck] is not None:
                key = str(p[ck])
                if color_semantics is not None and key not in ("none", "ink", "muted", "white") and key not in color_semantics:
                    raise ValueError(f"EXT_INVALID_SVG2D primitive[{i}] {ck}={key!r} not in color_semantics")
        # Validate numeric coordinate fields are strictly finite (never emit NaN/Inf into SVG/PPTX)
        for nk in ("cx", "cy", "r", "rx", "ry", "x", "y", "w", "h", "x1", "y1", "x2", "y2", "stroke_width_mm", "opacity"):
            if nk in p and p[nk] is not None:
                v = p[nk]
                if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(float(v)):
                    raise ValueError(f"EXT_INVALID_SVG2D primitive[{i}] non-finite {nk}={v!r}")
        if "points" in p and p["points"] is not None:
            if not isinstance(p["points"], list):
                raise ValueError(f"EXT_INVALID_SVG2D primitive[{i}] points must be a list")
            for pt in p["points"]:
                if (
                    not isinstance(pt, (list, tuple))
                    or len(pt) != 2
                    or any(isinstance(c, bool) or not isinstance(c, (int, float)) or not math.isfinite(float(c)) for c in pt)
                ):
                    raise ValueError(f"EXT_INVALID_SVG2D primitive[{i}] invalid/non-finite point {pt!r}")
        clean.append(dict(p))
    return clean


_WORKER_BOOTSTRAP = r'''
import json, math, os, sys
from pathlib import Path

payload = json.loads(sys.stdin.read())
script_name = str(payload["script_name"])
src = str(payload["source"])
out_path = Path(payload["out_path"])
params = payload["params"]
seed = int(payload["seed"])

import numpy as np
import trimesh

allowed_out = str(out_path.resolve()).lower()
writing_output = False

def _audit_hook(event, args):
    if event in (
        "subprocess.Popen", "os.system", "os.posix_spawn", "os.spawn", "os.startfile",
        "os.exec", "os.rename", "os.replace", "os.mkdir", "os.makedirs", "os.remove", "os.unlink", "shutil.rmtree",
    ) or event.startswith("os.exec"):
        raise RuntimeError(f"EXT_AUDIT_BLOCKED {event}")
    if event.startswith("socket.") or event.startswith("urllib.") or event.startswith("http.") or event.startswith("ctypes."):
        raise RuntimeError(f"EXT_AUDIT_BLOCKED {event}")
    if event == "open":
        path_arg = str(args[0]) if args else ""
        mode = str(args[1]) if len(args) > 1 else "r"
        if any(m in mode for m in ("w", "a", "x", "+")):
            if not (writing_output and path_arg.lower() == allowed_out):
                raise RuntimeError(f"EXT_AUDIT_BLOCKED write open({path_arg!r})")

sys.addaudithook(_audit_hook)

ns = {"__name__": "sci_fig_ext"}
code = compile(src, script_name, "exec")
exec(code, ns, ns)
build_fn = ns.get("build")
if not callable(build_fn):
    raise RuntimeError("EXT_MISSING_BUILD build() not callable")

rng = np.random.default_rng(np.random.PCG64(seed))
result = build_fn(dict(params), rng)
if not isinstance(result, dict):
    raise RuntimeError("EXT_INVALID_RETURN build() must return a dict")

raw_parts = result.get("parts")
if raw_parts is None and "vertices" in result and "faces" in result:
    raw_parts = [{
        "name": str(result.get("name", "ext_mesh")),
        "vertices": result["vertices"],
        "faces": result["faces"],
        "color_key": result.get("color_key"),
        "metallic": result.get("metallic", 0.15),
        "roughness": result.get("roughness", 0.42),
        "alpha": result.get("alpha", 1.0),
        "is_transparent": result.get("is_transparent", False),
    }]

if not isinstance(raw_parts, list) or not raw_parts:
    raise RuntimeError("EXT_EMPTY_MESH build() must return non-empty parts or vertices+faces")

ser_parts = []
for idx, pt in enumerate(raw_parts):
    if isinstance(pt, dict) and isinstance(pt.get("mesh"), trimesh.Trimesh):
        m = pt["mesh"]
        verts = np.asarray(m.vertices, dtype=np.float64)
        faces = np.asarray(m.faces, dtype=np.int64)
    else:
        verts = np.asarray(pt["vertices"], dtype=np.float64)
        faces = np.asarray(pt["faces"], dtype=np.int64)
    if verts.ndim != 2 or verts.shape[1] != 3 or len(verts) == 0:
        raise RuntimeError(f"EXT_INVALID_MESH part[{idx}] vertices must be (N, 3) non-empty")
    if faces.ndim != 2 or faces.shape[1] != 3 or len(faces) == 0:
        raise RuntimeError(f"EXT_INVALID_MESH part[{idx}] faces must be (M, 3) non-empty")
    if not np.all(np.isfinite(verts)):
        raise RuntimeError(f"EXT_NONFINITE_MESH part[{idx}] contains NaN/Inf vertices")
    if int(faces.min()) < 0 or int(faces.max()) >= len(verts):
        raise RuntimeError(f"EXT_INVALID_MESH part[{idx}] face index out of bounds")
    ser_parts.append({
        "name": str(pt.get("name", f"ext_part_{idx}")),
        "vertices": verts.tolist(),
        "faces": faces.tolist(),
        "color_key": pt.get("color_key"),
        "metallic": float(pt.get("metallic", 0.15)),
        "roughness": float(pt.get("roughness", 0.42)),
        "alpha": float(pt.get("alpha", 1.0)),
        "is_transparent": bool(pt.get("is_transparent", float(pt.get("alpha", 1.0)) < 0.999)),
    })

out_obj = {
    "parts": ser_parts,
    "svg_primitives": result.get("svg_primitives"),
    "anchors": result.get("anchors") or {},
}
writing_output = True
with open(str(out_path.resolve()), "w", encoding="utf-8") as fh:
    json.dump(out_obj, fh)
'''


def _resolve_script_path(entry: str, base_dir: Path) -> Path:
    p = Path(entry)
    if p.is_absolute() or ".." in p.parts:
        raise ValueError(f"EXT_UNSAFE_PATH extension entry must be relative without '..': {entry!r}")
    base_res = base_dir.resolve()
    full = (base_res / p).resolve()
    try:
        full.relative_to(base_res)
    except ValueError as exc:
        raise ValueError(f"EXT_UNSAFE_PATH extension path escapes base_dir: {entry!r}") from exc
    if not full.is_file():
        raise FileNotFoundError(f"EXT_NOT_FOUND extension script not found: {entry!r}")
    return full


def _check_declared_bbox(verts: np.ndarray, declared_bbox: Any) -> None:
    """Enforce 6-tuple [xmin, ymin, zmin, xmax, ymax, zmax] bounds consistently for .py and .sculta extensions."""
    if declared_bbox is not None:
        if not isinstance(declared_bbox, (list, tuple)) or len(declared_bbox) != 6:
            raise ValueError(
                f"EXT_BBOX_INVALID declared_bbox must be a 6-number [xmin, ymin, zmin, xmax, ymax, zmax] list, got {declared_bbox!r}"
            )
        bmin = np.asarray(declared_bbox[:3], dtype=np.float64)
        bmax = np.asarray(declared_bbox[3:], dtype=np.float64)
        vmin = verts.min(axis=0)
        vmax = verts.max(axis=0)
        if np.any(vmin < bmin - 1e-6) or np.any(vmax > bmax + 1e-6):
            raise ValueError(
                f"EXT_BBOX_EXCEEDED mesh bounds {vmin.tolist()}..{vmax.tolist()} exceed declared_bbox={declared_bbox}"
            )


def run_extension_script(
    ext_spec: Dict[str, Any],
    params: Dict[str, Any],
    seed: int,
    color_semantics: Optional[Dict[str, str]],
    base_dir: Path,
    *,
    allow_extensions: bool = False,
    trust_mode: str = "cli",
    approval_registry_path: Optional[Path] = None,
) -> Dict[str, Any]:
    """Execute a validated Python Mesh extension in an isolated `python -I` subprocess."""
    if not allow_extensions:
        raise PermissionError(
            "EXT_DISABLED Extension Mode is disabled by default; pass `--allow-extensions` (CLI) "
            "or start MCP with `--enable-extensions` + human-approved SHA-256."
        )
    api_ver = str(ext_spec.get("api_version", EXTENSION_API_VERSION))
    if api_ver != EXTENSION_API_VERSION:
        raise ValueError(f"EXT_API_MISMATCH expected api_version={EXTENSION_API_VERSION!r}, got {api_ver!r}")

    script_path = _resolve_script_path(str(ext_spec["entry"]), base_dir)
    # Single atomic read eliminates TOCTOU between SHA-256 verification and source execution
    raw_bytes = script_path.read_bytes()
    actual_sha = hashlib.sha256(raw_bytes).hexdigest()
    declared_sha = str(ext_spec.get("sha256", "")).strip().lower()
    if not declared_sha or actual_sha != declared_sha:
        raise ValueError(
            f"EXT_SHA_MISMATCH extension '{ext_spec.get('ext_id')}' declared sha256={declared_sha!r}, "
            f"actual={actual_sha!r}"
        )

    if trust_mode == "mcp" and not is_extension_approved(actual_sha, registry_path=approval_registry_path):
        raise PermissionError(
            f"EXT_PENDING_APPROVAL sha256={actual_sha} is not in approved_extensions.json; "
            f"run `sci-fig ext approve {actual_sha}` from CLI after inspecting the script."
        )

    src = raw_bytes.decode("utf-8")
    max_wall_s = min(HARD_MAX_WALL_S, max(1.0, float(ext_spec.get("max_wall_s", DEFAULT_MAX_WALL_S))))
    max_faces = min(HARD_MAX_FACES, max(1, int(ext_spec.get("max_faces", DEFAULT_MAX_FACES))))
    declared_bbox = ext_spec.get("declared_bbox")

    if script_path.suffix.lower() == ".sculta":
        from sci_fig.backends.geometry_sculta import eval_sculta_source

        raw_parts = eval_sculta_source(src, timeout_s=max_wall_s, strict=True)
        out_parts_sc: List[Dict[str, Any]] = []
        total_faces_sc = 0
        for pname, mesh, is_trans in raw_parts:
            verts_sc = np.asarray(mesh.vertices, dtype=np.float64)
            if len(verts_sc) > 0 and not np.all(np.isfinite(verts_sc)):
                raise ValueError("EXT_NONFINITE_MESH non-finite vertex coordinate returned")
            total_faces_sc += len(mesh.faces)
            if total_faces_sc > max_faces:
                raise ValueError(f"EXT_FACE_LIMIT sculta extension exceeded max_faces={max_faces} ({total_faces_sc})")
            if len(verts_sc) > 0:
                _check_declared_bbox(verts_sc, declared_bbox)
            out_parts_sc.append({
                "name": pname,
                "mesh": mesh,
                "color_key": None,
                "metallic": 0.08,
                "roughness": 0.42,
                "alpha": 1.0,
                "is_transparent": bool(is_trans),
            })
        return {
            "ext_id": ext_spec.get("ext_id"),
            "sha256": actual_sha,
            "parts": out_parts_sc,
            "total_faces": int(total_faces_sc),
            "svg_primitives": [],
            "anchors": {},
        }

    ast_errs = scan_extension_source(src)
    if ast_errs:
        raise ValueError("; ".join(ast_errs))

    trimesh = require_optional(
        "trimesh",
        extra="mesh",
        feature="Python mesh extension execution",
    )

    with tempfile.TemporaryDirectory(prefix="scifig_ext_") as td:
        tmp = Path(td)
        out_json = tmp / "ext_out.json"
        bootstrap = tmp / "_bootstrap.py"
        bootstrap.write_text(_WORKER_BOOTSTRAP, encoding="utf-8")
        # Pass already-verified source bytes directly via stdin (eliminates TOCTOU re-read)
        payload = json.dumps({
            "script_name": script_path.name,
            "source": src,
            "out_path": str(out_json.resolve()),
            "params": params,
            "seed": int(seed),
        })
        min_env = {k: v for k, v in os.environ.items() if k.upper() in ("PATH", "SYSTEMROOT", "WINDIR", "TEMP", "TMP")}
        try:
            proc = subprocess.run(
                [sys.executable, "-I", str(bootstrap)],
                input=payload,
                capture_output=True,
                text=True,
                cwd=str(tmp),
                env=min_env,
                timeout=max_wall_s,
            )
        except subprocess.TimeoutExpired as exc:
            raise TimeoutError(
                f"EXT_TIMEOUT extension '{ext_spec.get('ext_id')}' exceeded {max_wall_s:.1f}s limit"
            ) from exc

        if proc.returncode != 0 or not out_json.is_file():
            err_tail = (proc.stderr or proc.stdout or "").strip()[-600:]
            if "EXT_" in err_tail:
                raise RuntimeError(err_tail)
            raise RuntimeError(f"EXT_EXEC_FAILED exit={proc.returncode}: {err_tail}")

        raw_out = json.loads(out_json.read_text(encoding="utf-8"))

    total_faces = 0
    meshes_out: List[Dict[str, Any]] = []
    for pt in raw_out["parts"]:
        verts = np.asarray(pt["vertices"], dtype=np.float64)
        faces = np.asarray(pt["faces"], dtype=np.int64)
        if not np.all(np.isfinite(verts)):
            raise ValueError("EXT_NONFINITE_MESH non-finite vertex coordinate returned")
        total_faces += int(len(faces))
        if total_faces > max_faces:
            raise ValueError(f"EXT_FACE_LIMIT total faces {total_faces} exceeds max_faces={max_faces}")
        _check_declared_bbox(verts, declared_bbox)
        mesh = trimesh.Trimesh(vertices=verts, faces=faces, process=True)
        trimesh.repair.fix_normals(mesh)
        meshes_out.append({
            "name": str(pt["name"]),
            "mesh": mesh,
            "color_key": pt.get("color_key"),
            "metallic": float(pt.get("metallic", 0.15)),
            "roughness": float(pt.get("roughness", 0.42)),
            "alpha": float(pt.get("alpha", 1.0)),
            "is_transparent": bool(pt.get("is_transparent", False)),
        })

    svg_prims = _validate_svg_primitives(raw_out.get("svg_primitives"), color_semantics)
    return {
        "ext_id": ext_spec.get("ext_id"),
        "sha256": actual_sha,
        "parts": meshes_out,
        "svg_primitives": svg_prims,
        "anchors": raw_out.get("anchors") or {},
        "total_faces": total_faces,
    }


def _canonical_parts_digest(parts: List[Dict[str, Any]]) -> str:
    h = hashlib.sha256()
    for pt in parts:
        h.update(str(pt["name"]).encode("utf-8"))
        m: Any = pt["mesh"]
        vr = np.round(np.asarray(m.vertices, dtype=np.float64), 6)
        fr = np.asarray(m.faces, dtype=np.int64)
        h.update(vr.tobytes())
        h.update(fr.tobytes())
    return h.hexdigest()


def check_extension_determinism(
    script_path: Path,
    params: Optional[Dict[str, Any]] = None,
    seed: int = 42,
    color_semantics: Optional[Dict[str, str]] = None,
    max_wall_s: float = DEFAULT_MAX_WALL_S,
    max_faces: int = DEFAULT_MAX_FACES,
) -> Dict[str, Any]:
    """Dual-run determinism & AST compliance verification (`sci-fig ext check`)."""
    script_path = Path(script_path).resolve()
    sha = compute_script_sha256(script_path)
    ext_spec = {
        "ext_id": script_path.stem,
        "entry": script_path.name,
        "sha256": sha,
        "api_version": EXTENSION_API_VERSION,
        "max_wall_s": max_wall_s,
        "max_faces": max_faces,
    }
    r1 = run_extension_script(ext_spec, params or {}, seed, color_semantics, script_path.parent, allow_extensions=True, trust_mode="cli")
    r2 = run_extension_script(ext_spec, params or {}, seed, color_semantics, script_path.parent, allow_extensions=True, trust_mode="cli")
    d1 = _canonical_parts_digest(r1["parts"])
    d2 = _canonical_parts_digest(r2["parts"])
    if d1 != d2:
        raise ValueError(f"EXT_NONDETERMINISTIC run1={d1[:16]} != run2={d2[:16]}")
    return {
        "ok": True,
        "script": script_path.name,
        "sha256": sha,
        "mesh_digest": d1,
        "part_count": len(r1["parts"]),
        "total_faces": r1["total_faces"],
        "has_svg_primitives": bool(r1["svg_primitives"]),
    }
