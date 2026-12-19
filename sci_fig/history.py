"""Small, project-local revisions, separate from Figure IR manual edit locks."""
from __future__ import annotations

from datetime import datetime, timezone
import hashlib
import io
import json
from pathlib import Path
import re

from PIL import Image, ImageDraw, ImageFont, ImageOps

from sci_fig.compositor.atomic import atomic_commit_files, project_exclusive_lock


def white_preview(image, size=(512, 512)):
    image = ImageOps.contain(image.convert("RGBA"), size, Image.Resampling.LANCZOS)
    canvas = Image.new("RGB", size, "white")
    canvas.paste(image, ((size[0]-image.width)//2, (size[1]-image.height)//2), image)
    return canvas


def label_font(size, bold=False):
    for font in (("msyhbd.ttc" if bold else "msyh.ttc"), ("DejaVuSans-Bold.ttf" if bold else "DejaVuSans.ttf")):
        try:
            return ImageFont.truetype(font, size)
        except OSError:
            continue
    return ImageFont.load_default(size=size)


def jpeg(image, limit=None):
    for quality in (89, 82, 74, 65, 55, 42, 30, 18, 10):
        out = io.BytesIO()
        image.save(out, "JPEG", quality=quality, optimize=True)
        if limit is None or out.tell() <= limit:
            return out.getvalue()
    raise ValueError("History preview exceeds size budget")


def _json(obj):
    return json.dumps(obj, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()


def _local(root, *parts):
    path = root.joinpath(*parts)
    if path.resolve() != root.resolve().joinpath(*parts):
        raise ValueError("History paths cannot redirect outside their revision")
    return path


def list_history(out_dir: Path) -> list[dict]:
    index = _local(out_dir, ".history", "index.json")
    if not index.exists():
        return []
    records = json.loads(index.read_text(encoding="utf8"))
    if not isinstance(records, list) or any(
        not isinstance(item, dict) or not isinstance(item.get("rev"), str)
        or not re.fullmatch(r"r[0-9]{3,}", item["rev"]) for item in records
    ):
        raise ValueError("Invalid history index")
    ids = [int(item["rev"][1:]) for item in records]
    if ids != sorted(set(ids)):
        raise ValueError("Invalid revision order")
    return records


def _compare(previous, current, before, after):
    image = Image.new("RGB", (1060, 602), "#F1F5F9")
    draw = ImageDraw.Draw(image)
    changes = ", ".join(after["changes"])
    if "reverted_from" in after:
        changes = "Revert to " + after["reverted_from"]
    elif not changes:
        changes = " / ".join(filter(None, (after["paper_style"], after["style"], after["quality"])))
    font = label_font(16)
    text = changes[:120]
    while text and draw.textlength(text, font=font) > 1000:
        text = text[:-1]
    draw.text((20, 10), text + ("…" if text != changes else ""), font=font, fill="#475569")
    for x, title, meta, panel in ((12, "Before", before, previous), (536, "After", after, current)):
        draw.text((x+8, 40), f'{title} ({meta["rev"]})', font=label_font(21, True), fill="#183B56")
        image.paste(panel, (x, 78))
    return jpeg(image)


def commit_build(out, staged, spec, result, preview, *, kind, quality, changes, samples, reverted_from):
    """Commit the index and previews atomically with the short-form deliverables."""
    raw = _json(spec)
    digest = hashlib.sha256(raw).hexdigest()
    with project_exclusive_lock(out):
        records = list_history(out)
        last = records[-1] if records else None
        if last and not reverted_from and (last["spec_sha256"], last["quality"], last.get("samples")) == (digest, quality, samples):
            atomic_commit_files(staged, lock_dir=out)
            return last["rev"]
        rev = f'r{int(last["rev"][1:])+1 if last else 1:03d}'
        ps = spec.get("paper_style", {})
        meta = dict(rev=rev, kind=kind, timestamp=datetime.now(timezone.utc).isoformat(timespec="seconds"),
                    quality=quality, samples=samples, style=spec.get("style", ps.get("style", "soft_3d")),
                    paper_style=ps.get("name"), changes=list(changes), spec_sha256=digest,
                    rendered_groups=result["rendered_groups"], cached_groups=result["cached_groups"])
        if reverted_from:
            meta["reverted_from"] = reverted_from
        panel = white_preview(preview)
        if last:
            with Image.open(_local(out, ".history", last["rev"], "preview.jpg")) as image:
                staged[out/"compare_latest.jpg"] = _compare(image, panel, last, meta)
        payloads = {"spec.json": raw, "preview.jpg": jpeg(panel, 36000), "meta.json": _json(meta)}
        for name, data in payloads.items():
            staged[_local(out, ".history", rev, name)] = data
        records.append(meta)
        total = sum(map(len, payloads.values()))
        retained = [meta]
        for item in reversed(records[:-1]):
            total += sum(_local(out, ".history", item["rev"], name).stat().st_size for name in payloads)
            if len(retained) >= 10 or total + len(_json([item, *retained])) >= 500_000:
                break
            retained.insert(0, item)
        if sum(map(len, payloads.values())) + len(_json([meta])) >= 500_000:
            raise ValueError("Spec exceeds the 500 KB history budget")
        staged[_local(out, ".history", "index.json")] = _json(retained)
        atomic_commit_files(staged, lock_dir=out)
        for item in records[:-len(retained)]:
            folder = _local(out, ".history", item["rev"])
            for name in payloads:
                _local(out, ".history", item["rev"], name).unlink()
            if not any(folder.iterdir()):
                folder.rmdir()
        return rev


def revert_project(out_dir: Path, rev: str, *, kind: str, quality=None, samples=None) -> dict:
    from sci_fig.flow_specs import build_flow
    from sci_fig.modeling import build_asset

    if kind not in ("asset", "flow"):
        raise ValueError("Expected asset or flow")
    with project_exclusive_lock(out_dir):
        record = next((m for m in list_history(out_dir) if m["rev"] == rev and m["kind"] == kind), None)
        if record is None:
            raise ValueError(f"Unknown {kind} revision: {rev!r}")
        raw = _local(out_dir, ".history", rev, "spec.json").read_bytes()
        if hashlib.sha256(raw).hexdigest() != record["spec_sha256"]:
            raise ValueError("Revision spec checksum mismatch")
        build = build_asset if kind == "asset" else build_flow
        # Paths inside the snapshot stay relative to the original project, including data/.
        return build(out_dir/f"{kind}_spec.json", out_dir, quality=quality or record["quality"],
                     samples=samples if samples is not None else record.get("samples"),
                     _spec=json.loads(raw), _reverted_from=rev)
