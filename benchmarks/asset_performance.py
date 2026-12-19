"""Cycles CPU, fresh project, changed-camera warm render and unchanged cache replay."""
import argparse
import json
import platform
import sys
import threading
import time
from pathlib import Path

import psutil
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def measure(spec, out, quality):
    start = time.perf_counter()
    root = psutil.Process()
    stop = threading.Event()
    peak = 0

    def sample():
        nonlocal peak
        while not stop.is_set():
            total = 0
            for proc in [root, *root.children(recursive=True)]:
                try:
                    total += proc.memory_info().rss
                except psutil.NoSuchProcess:
                    continue
            peak = max(peak,total)
            stop.wait(.04)

    sampler = threading.Thread(target=sample, daemon=True)
    sampler.start()
    try:
        from sci_fig.modeling import build_asset
        from sci_fig.backends.render_engines import shutdown_persistent_workers
        out.mkdir(parents=True,exist_ok=False)
        first = build_asset(spec,out,quality)
        cold = time.perf_counter()
        import math
        camera = json.loads((out/"figure_ir.json").read_text(encoding="utf8"))["scene_groups"][0]["camera"]
        dx, dy, _ = [a-b for a,b in zip(camera["eye"],camera["target"])]
        azimuth = math.degrees(math.atan2(dx,-dy))
        changes = [f"azimuth={azimuth+3 if azimuth<350 else azimuth-3}"]
        second = build_asset(spec,out,quality,changes=changes)
        warm = time.perf_counter()
        third = build_asset(spec,out,quality,changes=changes)
        done = time.perf_counter()
        if not first["rendered_groups"] or not second["rendered_groups"] or third["rendered_groups"]:
            raise RuntimeError("Expected fresh, changed, then cached builds")
        entry = json.loads((out/"figure_ir.json").read_text(encoding="utf8"))["edit_state"]["render_cache"]["scene"]
        if entry["backend"] != "blender_cpu":
            raise RuntimeError("Expected Cycles CPU")
        stats = dict(model=spec.stem,quality=quality,pixels=first["pixels"],cpu=platform.processor(),
                     installed_memory_gib=round(psutil.virtual_memory().total/2**30,1),
                     cold_start_ms=round(1000*(cold-start)),warm_render_ms=round(1000*(warm-cold)),
                     cached_ms=round(1000*(done-warm)),peak_rss_mb=round(peak/2**20,1),
                     glb_faces=entry["render_meta"].get("mesh_faces"),backend=entry["backend"])
        (out/"metrics.json").write_text(json.dumps(stats,indent=2))
        print(json.dumps(stats))
    finally:
        stop.set()
        sampler.join()
        if "shutdown_persistent_workers" in locals():
            shutdown_persistent_workers()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("spec",type=Path)
    parser.add_argument("--out",type=Path,required=True)
    parser.add_argument("--quality",choices=["preview","final"],default="preview")
    args = parser.parse_args()
    measure(args.spec,args.out,args.quality)
