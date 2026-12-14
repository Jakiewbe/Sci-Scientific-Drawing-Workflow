"""Runtime backend capability discovery and safe render routing."""
from __future__ import annotations

import os
import shutil
import sys
from pathlib import Path
from typing import Any, Dict, Optional

REPO_ROOT = Path(__file__).resolve().parents[2]


def find_blender_bin() -> Optional[Path]:
    env_p = os.environ.get("BLENDER_BIN")
    if env_p and Path(env_p).is_file():
        return Path(env_p)
    which = shutil.which("blender")
    if which:
        return Path(which)
    if sys.platform == "darwin":
        mac_app = Path("/Applications/Blender.app/Contents/MacOS/Blender")
        if mac_app.is_file():
            return mac_app
    portable_root = Path(r"D:\blender_portable")
    if portable_root.exists():
        for exe in sorted(portable_root.rglob("blender.exe")):
            return exe
    for pf in (Path(r"C:\Program Files\Blender Foundation"),):
        if pf.exists():
            for exe in sorted(pf.rglob("blender.exe"), reverse=True):
                return exe
    return None


def find_jolteon_bin() -> Optional[Path]:
    env_p = os.environ.get("JOLTEON_BIN")
    if env_p and Path(env_p).is_file():
        return Path(env_p)
    which = shutil.which("jolteon")
    if which:
        return Path(which)
    local = REPO_ROOT / "vendor" / "jolteon" / "target" / "release" / ("jolteon.exe" if os.name == "nt" else "jolteon")
    return local if local.is_file() else None


def find_sculta_bin() -> Optional[Path]:
    env_p = os.environ.get("SCULTA_BIN")
    if env_p and Path(env_p).is_file():
        return Path(env_p)
    which = shutil.which("sculta")
    if which:
        return Path(which)
    local = REPO_ROOT / "vendor" / "sculta" / "target" / "release" / ("sculta.exe" if os.name == "nt" else "sculta")
    return local if local.is_file() else None


def find_chrome_bin() -> Optional[Path]:
    for cand in (
        Path(r"C:\Program Files\Google\Chrome\Application\chrome.exe"),
        Path(r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe"),
    ):
        if cand.is_file():
            return cand
    if sys.platform == "darwin":
        mac_chrome = Path("/Applications/Google Chrome.app/Contents/MacOS/Google Chrome")
        if mac_chrome.is_file():
            return mac_chrome
    w = (
        shutil.which("chrome")
        or shutil.which("chromium")
        or shutil.which("chromium-browser")
        or shutil.which("google-chrome")
    )
    return Path(w) if w else None


def probe_capabilities(*, redact_paths: bool = False) -> Dict[str, Any]:
    blender = find_blender_bin()
    jolteon = find_jolteon_bin()
    sculta = find_sculta_bin()
    chrome = find_chrome_bin()
    powerpoint_ok = os.name == "nt" and Path(r"C:\Program Files\Microsoft Office\root\Office16\POWERPNT.EXE").is_file()
    try:
        import rdkit  # noqa: F401
        rdkit_ok = True
    except Exception:
        rdkit_ok = False

    def _bin_fields(path: Optional[Path]) -> Dict[str, Any]:
        if redact_paths:
            return {"executable": path.name if path else None}
        return {"path": str(path) if path else None}

    return {
        "geometry": {
            "python_mesh": {"available": True, "role": "primary_general_and_data_derived"},
            "sculta": {
                "available": sculta is not None,
                **_bin_fields(sculta),
                "license": "GPL-3.0 (external CLI)",
                "role": "optional_fast_cad_booleans",
            },
            "rdkit": {
                "available": rdkit_ok,
                "role": "optional_2d_smiles_depiction",
            },
        },
        "render": {
            "blender_cpu": {
                "available": blender is not None,
                **_bin_fields(blender),
                "supports_transparency": True,
                "role": "default_publication_quality",
            },
            "jolteon_cpu": {
                "available": jolteon is not None,
                **_bin_fields(jolteon),
                "supports_transparency": False,  # Verified Issue #29 & CPU refractive noise
                "role": "optional_fast_opaque_preview",
            },
            "vector2d": {"available": True, "supports_transparency": True, "role": "native_2d_svg_pptx"},
        },
        "qa_viewers": {
            "powerpoint_com": powerpoint_ok,
            "chrome_svg": chrome is not None,
            "illustrator_gui": False,
        },
    }


def select_render_backend(
    preferred: str,
    has_transparent_materials: bool,
    caps: Optional[Dict[str, Any]] = None,
) -> str:
    """Safe backend router: automatically prevents Jolteon from silently rendering transparent materials opaque."""
    caps = caps or probe_capabilities()
    r_caps = caps["render"]
    if preferred == "vector2d":
        return "vector2d"
    if preferred == "jolteon":
        if has_transparent_materials:
            raise ValueError(
                "BACKEND_GUARD Jolteon CPU does not support glTF alphaMode=BLEND transparency reliably "
                "(upstream Issue #29 & CPU refractive noise). Use 'blender' or 'auto' for transparent scenes."
            )
        if not r_caps["jolteon_cpu"]["available"]:
            raise RuntimeError("Jolteon binary requested but not available")
        return "jolteon_cpu"
    if preferred == "blender":
        if not r_caps["blender_cpu"]["available"]:
            raise RuntimeError("Blender binary requested but not available")
        return "blender_cpu"

    # Auto routing: transparent/coupled scenes -> Blender CPU; opaque scenes -> Blender CPU if available else Jolteon
    if has_transparent_materials:
        if r_caps["blender_cpu"]["available"]:
            return "blender_cpu"
        raise RuntimeError("Transparent 3D scene requires Blender CPU, which was not found")
    if r_caps["blender_cpu"]["available"]:
        return "blender_cpu"
    if r_caps["jolteon_cpu"]["available"]:
        return "jolteon_cpu"
    raise RuntimeError("No 3D render backend available (neither Blender nor Jolteon found)")
