"""Measure a full-resolution shell edit and text-only revision on a showcase copy."""
import hashlib
import json
from pathlib import Path
import shutil
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from sci_fig.backends.render_engines import shutdown_persistent_workers
from sci_fig.flow_specs import build_flow


def measure(root, dest):
    shutil.copytree(root/"08_flow", dest)
    records = []
    def digest():
        return {path.name: hashlib.sha256(path.read_bytes()).hexdigest()
                for path in sorted((dest/"assets_standalone").glob("*.png"))}
    previous = digest()
    if len(previous) != 4:
        raise ValueError("Expected the four-step showcase")
    try:
        for changes, expected in [(["3.shell.thickness=0.16"], ["s3_scene"]),
                                  (["3.shell.thickness=0.16","2.condition=Ar / H₂"], [])]:
            start = time.perf_counter()
            result = build_flow(root/"flow.yaml", dest, "final", changes=changes)
            elapsed = round((time.perf_counter()-start)*1000)
            current = digest()
            changed = [k for k in current if current[k]!=previous[k]]
            if (result["rendered_groups"] != expected or len(result["cached_groups"]) != 4-len(expected)
                    or changed != (["step_03.png"] if expected else [])):
                raise RuntimeError((result,changed))
            records.append(dict(changes=changes,elapsed_ms=elapsed,changed_files=changed,
                                rendered=result["rendered_groups"],cached=result["cached_groups"],
                                svg=result["svg_sha256"],pptx=result["pptx_sha256"]))
            previous = current
        if any(records[0][k]==records[1][k] for k in ("svg","pptx")):
            raise RuntimeError("Missing layout refresh")
        (dest/"edits.json").write_text(json.dumps(records,indent=2),encoding="utf8")
        print(json.dumps(records))
    finally:
        shutdown_persistent_workers()


if __name__ == "__main__":
    measure(ROOT/"examples/showcase_v3", Path(sys.argv[1]))
