"""Run with the clean wheel interpreter outside the checkout, in a temporary directory.

Requires Chrome/Edge and the installed scidrawing-mcp entry point. No test SDK.
"""
from __future__ import annotations

import hashlib
from importlib import metadata, resources
import json
from pathlib import Path
import re
import subprocess
import sys
import tempfile
from threading import Timer
from time import perf_counter

from jsonschema.validators import validator_for
from PIL import Image, ImageDraw

import sci_fig
from sci_fig.skills_catalog import list_skills, read_schema_v1, read_skill


def verify(workspace: Path, expected_version: str = "0.5.1") -> dict:
    version = metadata.version("sci-drawing-workflow")
    assert sci_fig.__version__ == version == expected_version
    assert sys.prefix != sys.base_prefix
    assert Path(sci_fig.__file__).resolve().is_relative_to(Path(sys.prefix))
    assert resources.files("sci_fig").joinpath("lif.cif").read_bytes().strip()
    skills = list_skills()
    assert len(skills) == 11
    expected = {sk["uri"]: read_skill(sk["id"]) for sk in skills}
    expected["sci-fig://schema/v1"] = read_schema_v1()
    spec = {
        "layout": "free_canvas", "canvas": [183, 90], "style": "flat",
        "steps": [{"id": "sample", "x": 50, "y": 18, "w": 82, "h": 60,
                   "chrome": "none", "label_position": "none",
                   "asset": {"model": "image", "image_file": "sample.png"}}],
        "overlays": [{"id": "title_main", "type": "text", "pos": [91, 9],
                      "text": "Coating (schematic)", "font_size_pt": 10}],
    }
    img = Image.new("RGB", (1260, 930), "white")
    ImageDraw.Draw(img).ellipse((90, 60, 1170, 870), fill="#246788")
    img.save(workspace / "sample.png")
    (workspace / "flow.json").write_text(json.dumps(spec), encoding="utf8")
    exe = Path(sys.executable).with_name("scidrawing-mcp.exe" if sys.platform == "win32" else "scidrawing-mcp")
    checks = []

    # 1. Verify --profile core exposes exact 8 core tools + 12 resources with zero host-path leaks
    with subprocess.Popen([str(exe), "--workspace", str(workspace), "--profile", "core"], cwd=workspace,
                          stdin=subprocess.PIPE, stdout=subprocess.PIPE) as core_proc:
        def core_req(method, params, label=None):
            identifier = len(checks) + 1
            body = {"jsonrpc": "2.0", "id": identifier, "method": method, "params": params}
            start = perf_counter()
            core_proc.stdin.write(json.dumps(body).encode() + b"\n")
            core_proc.stdin.flush()
            raw = core_proc.stdout.readline()
            assert raw, f"No reply to core {method}"
            response = json.loads(raw)
            assert response["jsonrpc"] == "2.0" and response["id"] == identifier
            assert "error" not in response, f"core:{method}"
            text = raw.decode("utf8")
            assert not re.search(r"(?<![\w:])[A-Za-z]:[\\/]|/(?:Users|home|tmp|var/tmp)/", text), label or f"core:{method}"
            assert workspace.name not in text
            checks.append({"request": label or f"core:{method}", "seconds": round(perf_counter()-start, 4),
                           "bytes": len(raw), "sha256": hashlib.sha256(raw).hexdigest()})
            return response["result"]

        core_timeout = Timer(60, core_proc.kill)
        core_timeout.start()
        try:
            core_init = core_req("initialize", {"protocolVersion": "2025-06-18", "capabilities": {},
                                                "clientInfo": {"name": "release-check-core", "version": version}})
            assert core_init["serverInfo"]["version"] == version
            core_proc.stdin.write(b'{"jsonrpc":"2.0","method":"notifications/initialized"}\n')
            core_proc.stdin.flush()
            core_tools = core_req("tools/list", {})["tools"]
            assert len(core_tools) == len({t["name"] for t in core_tools}) == 8
            for tool in core_tools:
                validator_for(tool["inputSchema"]).check_schema(tool["inputSchema"])
            core_catalog = core_req("resources/list", {})["resources"]
            assert len(core_catalog) == 12 and {r["uri"] for r in core_catalog} == set(expected)
            core_proc.stdin.close()
            assert core_proc.wait(timeout=10) == 0
        finally:
            core_timeout.cancel()
            if core_proc.poll() is None:
                core_proc.kill()

    # 2. Verify full profile (28 tools + 12 resources + end-to-end build/critique/review/sandbox)
    with subprocess.Popen([str(exe), "--workspace", str(workspace)], cwd=workspace,
                          stdin=subprocess.PIPE, stdout=subprocess.PIPE) as process:
        def request(method, params, label=None):
            identifier = len(checks) + 1
            body = {"jsonrpc": "2.0", "id": identifier, "method": method, "params": params}
            start = perf_counter()
            process.stdin.write(json.dumps(body).encode() + b"\n")
            process.stdin.flush()
            raw = process.stdout.readline()
            assert raw, f"No reply to {method}"
            response = json.loads(raw)
            assert response["jsonrpc"] == "2.0" and response["id"] == identifier
            assert "error" not in response, method
            text = raw.decode("utf8")
            assert not re.search(r"(?<![\w:])[A-Za-z]:[\\/]|/(?:Users|home|tmp|var/tmp)/", text), label or method
            assert workspace.name not in text
            checks.append({"request": label or method, "seconds": round(perf_counter()-start, 4),
                           "bytes": len(raw), "sha256": hashlib.sha256(raw).hexdigest()})
            return response["result"]

        def call(name, reject=False, **arguments):
            result = request("tools/call", {"name": name, "arguments": arguments}, name)
            assert result["isError"] == reject, result["content"][0]["text"][:400]
            payload = result["structuredContent"]
            assert json.loads(result["content"][0]["text"]) == payload
            return payload

        timeout = Timer(180, process.kill)
        timeout.start()
        try:
            init = request("initialize", {"protocolVersion": "2025-06-18", "capabilities": {},
                                          "clientInfo": {"name": "release-check", "version": version}})
            assert init["serverInfo"]["version"] == version
            process.stdin.write(b'{"jsonrpc":"2.0","method":"notifications/initialized"}\n')
            process.stdin.flush()
            tools = request("tools/list", {})["tools"]
            assert len(tools) == len({t["name"] for t in tools}) == 28
            for tool in tools:
                schema = tool["inputSchema"]
                validator_for(schema).check_schema(schema)
            catalog = request("resources/list", {})["resources"]
            assert len(catalog) == 12 and {r["uri"] for r in catalog} == set(expected)
            for uri, source in expected.items():
                item, = request("resources/read", {"uri": uri}, uri)["contents"]
                assert item["uri"] == uri and item["text"] == source
            assert call("probe")["sci_fig_version"] == version
            assert "free_canvas" in call("list_models")["flow_layouts"]
            assert call("flow_build", spec_file="flow.json", out_dir="result", quality="final")["ok"]
            assert call("inspect_render", out_dir="result")["ok"]
            critique = call("critique_figure", out_dir="result", journal="nature_double")
            assert critique["ok"] and critique["verdict"] == "PASS", critique["recommended_actions"]
            assert call("review_external_figure", figure_file="result/figure_editable.pptx")["status"] == "PASS"
            rejected = call("review_external_figure", reject=True, figure_file="../outside.png")
            assert rejected["error_code"] == "PATH_TRAVERSAL"
            process.stdin.close()
            assert process.wait(timeout=10) == 0
        finally:
            timeout.cancel()
            if process.poll() is None:
                process.kill()
    return {
        "version": version,
        "checks": checks,
        "core_tools": len(core_tools),
        "full_tools": len(tools),
        "tools": len(tools),
        "resources": len(catalog),
        "sandbox": rejected["error_code"],
        "host_paths": 0,
        "critique": critique["verdict"],
    }


if __name__ == "__main__":
    expected_version = sys.argv[1] if len(sys.argv) > 1 else "0.5.1"
    with tempfile.TemporaryDirectory(prefix="stdio-") as temp:
        res = verify(Path(temp), expected_version=expected_version)
        print(json.dumps(res, indent=2))
        print(
            f"WHEEL_SMOKE_PASS version={res['version']} core_tools={res['core_tools']} "
            f"full_tools={res['full_tools']} resources={res['resources']} "
            f"sandbox={res['sandbox']} host_paths={res['host_paths']} critique={res['critique']}"
        )
