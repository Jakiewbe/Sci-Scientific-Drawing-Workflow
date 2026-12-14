"""Single-source-of-truth loader for Figure IR v1 schema and modular Design Skills."""
from __future__ import annotations

import importlib.resources as importlib_resources
import re
import sys
from pathlib import Path
from typing import Dict, List, Optional

_SKILL_NAME_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,63}$")


def _parse_frontmatter(md_text: str, fallback_name: str) -> Dict[str, str]:
    """Extract YAML frontmatter `name` and `description` cleanly without PyYAML."""
    name = fallback_name
    description = ""
    lines = md_text.splitlines()
    if lines and lines[0].strip() == "---":
        for line in lines[1:]:
            stripped = line.strip()
            if stripped == "---":
                break
            if ":" in line:
                k, v = line.split(":", 1)
                key = k.strip().lower()
                val = v.strip().strip('"').strip("'")
                if key == "name" and val:
                    name = val
                elif key == "description" and val:
                    description = val
    return {"name": name, "description": description}


def _repo_skills_dir() -> Optional[Path]:
    cand = Path(__file__).resolve().parents[1] / "skills"
    if cand.is_dir() and any(cand.glob("*/SKILL.md")):
        return cand
    return None


def _packaged_skills_dir() -> Optional[Path]:
    cand = Path(__file__).resolve().parent / "_skills_data"
    if cand.is_dir() and any(cand.glob("*/SKILL.md")):
        return cand
    return None


def _shared_data_skills_dir() -> Optional[Path]:
    cand = Path(sys.prefix) / "share" / "sci-fig" / "skills"
    if cand.is_dir() and any(cand.glob("*/SKILL.md")):
        return cand
    return None


def _iter_skill_entries() -> List[Dict[str, str]]:
    entries: List[Dict[str, str]] = []
    seen: set[str] = set()

    # 1. Editable checkout (`skills/`), wheel site-packages (`sci_fig/_skills_data/`), or shared data
    fs_root = _repo_skills_dir() or _packaged_skills_dir() or _shared_data_skills_dir()
    if fs_root is not None:
        for child in sorted(fs_root.iterdir(), key=lambda p: p.name):
            if not child.is_dir():
                continue
            md_path = child / "SKILL.md"
            if not md_path.is_file():
                continue
            meta = _parse_frontmatter(md_path.read_text(encoding="utf-8"), child.name)
            seen.add(child.name)
            entries.append(
                {
                    "id": child.name,
                    "name": meta["name"],
                    "description": meta["description"],
                    "uri": f"sci-fig://skills/{child.name}",
                }
            )
        return entries

    # 2. Installed wheel package resources (`sci_fig._skills_data`, regular package via skills/__init__.py)
    try:
        pkg_root = importlib_resources.files("sci_fig._skills_data")
        for child in sorted(pkg_root.iterdir(), key=lambda p: p.name):
            if not child.is_dir() or child.name in seen:
                continue
            md_res = child.joinpath("SKILL.md")
            if not md_res.is_file():
                continue
            meta = _parse_frontmatter(md_res.read_text(encoding="utf-8"), child.name)
            seen.add(child.name)
            entries.append(
                {
                    "id": child.name,
                    "name": meta["name"],
                    "description": meta["description"],
                    "uri": f"sci-fig://skills/{child.name}",
                }
            )
    except (ModuleNotFoundError, FileNotFoundError):
        pass
    return entries


def list_skills() -> List[Dict[str, str]]:
    """Return sorted metadata for all bundled Design & Workflow Skills."""
    return _iter_skill_entries()


def read_skill(skill_id: str) -> str:
    """Read the markdown contents of a bundled skill by directory ID."""
    if not isinstance(skill_id, str) or not _SKILL_NAME_RE.match(skill_id):
        raise FileNotFoundError(f"Unknown skill '{skill_id}'")

    fs_root = _repo_skills_dir() or _packaged_skills_dir() or _shared_data_skills_dir()
    if fs_root is not None:
        md_path = fs_root / skill_id / "SKILL.md"
        if md_path.is_file():
            return md_path.read_text(encoding="utf-8")

    try:
        md_res = importlib_resources.files("sci_fig._skills_data").joinpath(skill_id, "SKILL.md")
        if md_res.is_file():
            return md_res.read_text(encoding="utf-8")
    except (ModuleNotFoundError, FileNotFoundError):
        pass
    raise FileNotFoundError(f"Skill '{skill_id}' not found")


def read_schema_v1() -> str:
    """Read Figure IR v1 JSON Schema text from packaged `sci_fig.ir` resources."""
    schema_res = importlib_resources.files("sci_fig.ir").joinpath("schema_v1.json")
    return schema_res.read_text(encoding="utf-8")
