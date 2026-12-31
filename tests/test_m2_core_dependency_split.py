"""Milestone 2 Track A regression suite: Lightweight Core Dependency Split & Actionable Optional Extras."""
from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import textwrap
from pathlib import Path

import pytest
from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

try:
    import tomllib  # Python 3.11+
except ModuleNotFoundError:  # pragma: no cover - Python 3.10 fallback
    import tomli as tomllib  # type: ignore[no-redef]


_BLOCKER_PROLOGUE = textwrap.dedent(
    """
    import importlib.abc
    import sys

    BLOCKED = frozenset({"scipy", "trimesh", "ase", "skimage", "rdkit"})

    class _HeavyDepBlocker(importlib.abc.MetaPathFinder):
        def find_spec(self, fullname, path, target=None):
            root = fullname.split(".", 1)[0]
            if root in BLOCKED:
                raise ModuleNotFoundError(
                    f"Blocked optional heavy dependency in core-only test: {fullname!r}",
                    name=fullname,
                )
            return None

    for _mod in list(sys.modules):
        if _mod.split(".", 1)[0] in BLOCKED:
            del sys.modules[_mod]
    sys.meta_path.insert(0, _HeavyDepBlocker())

    def _assert_none_loaded():
        loaded = sorted(m for m in sys.modules if m.split(".", 1)[0] in BLOCKED)
        assert not loaded, f"Heavy optional dependencies leaked into sys.modules: {loaded}"
    """
)


def _run_core_only_subprocess(script_body: str, *, cwd: Path | None = None) -> subprocess.CompletedProcess[str]:
    env = dict(os.environ)
    existing_pp = env.get("PYTHONPATH", "")
    env["PYTHONPATH"] = f"{ROOT}{os.pathsep}{existing_pp}" if existing_pp else str(ROOT)
    full_script = _BLOCKER_PROLOGUE + "\n" + textwrap.dedent(script_body)
    return subprocess.run(
        [sys.executable, "-c", full_script],
        cwd=str(cwd or ROOT),
        env=env,
        capture_output=True,
        text=True,
        timeout=180,
    )


def test_pyproject_core_split_and_optional_extras():
    pyproject_path = ROOT / "pyproject.toml"
    raw = pyproject_path.read_text(encoding="utf-8")
    assert "License ::" not in raw, "PEP 639 forbids License :: classifiers alongside license expression"

    assert tomllib is not None, "Python 3.11+ tomllib required in test runtime"
    data = tomllib.loads(raw)
    proj = data["project"]
    assert proj["name"] == "sci-drawing-workflow"
    assert proj["version"] == "0.5.1"
    assert proj["license"] == "MIT AND GPL-3.0-or-later"

    deps = proj["dependencies"]
    dep_names = {
        d.split(";")[0].split(">=")[0].split("<")[0].split("==")[0].strip().lower()
        for d in deps
    }
    for forbidden in ("scipy", "trimesh", "ase", "scikit-image", "rdkit"):
        assert forbidden not in dep_names, f"{forbidden} must NOT be in core dependencies"
    for required in (
        "numpy",
        "pillow",
        "python-pptx",
        "pypdf",
        "lxml",
        "jsonschema",
        "psutil",
        "pyyaml",
        "ruamel.yaml",
        "tomli",
    ):
        assert required in dep_names, f"Core dependency {required} missing"
    assert any("tomli>=2.0" in d and "python_version < '3.11'" in d for d in deps)

    extras = proj["optional-dependencies"]
    assert set(extras["mesh"]) == {"trimesh>=4.0", "scikit-image>=0.22", "scipy>=1.12"}
    assert set(extras["crystal"]) == {"ase>=3.23", "scipy>=1.12"}
    assert set(extras["analysis"]) == {"scipy>=1.12"}
    assert set(extras["chemistry"]) == {"rdkit>=2023.9"}
    assert set(extras["full"]) == {"trimesh>=4.0", "scikit-image>=0.22", "ase>=3.23", "scipy>=1.12"}
    assert set(extras["all"]) == {"trimesh>=4.0", "scikit-image>=0.22", "ase>=3.23", "scipy>=1.12", "rdkit>=2023.9"}
    assert "pytest>=8.0" in extras["dev"]

    urls = proj["urls"]
    for key in ("Homepage", "Repository", "Documentation", "Issues", "Changelog"):
        assert key in urls and urls[key].startswith("https://")
    assert "SVG/PPTX" in proj["description"] or "editable SVG/PPTX" in proj["description"]


def test_core_only_imports_capabilities_and_pure_helpers():
    script = """
    import json
    from PIL import Image

    import sci_fig.cli
    from sci_fig.mcp.server import _build_tool_specs
    import sci_fig.draw2d
    import sci_fig.studio3d
    import sci_fig.anchors
    import sci_fig.flow_specs
    import sci_fig.deliver
    import sci_fig.validation.external_review
    import sci_fig.pptx_bridge
    from sci_fig.backends.capabilities import probe_capabilities
    from sci_fig.backends.molecule_adapter import (
        VALID_CHEMICAL_SYMBOLS,
        chemical_symbols,
        has_rdkit,
        resolve_molecule_graph,
    )
    from sci_fig.backends.image_prep import auto_trim_image, match_exposure_image

    # Exercise core surfaces
    specs = _build_tool_specs()
    assert len(specs) == 28, f"Expected 28 MCP tools, got {len(specs)}"

    caps = probe_capabilities(redact_paths=True)
    assert set(("geometry", "render", "qa_viewers", "optional_packages")) <= set(caps.keys())
    assert caps["geometry"]["python_mesh"]["available"] is False
    assert caps["geometry"]["rdkit"]["available"] is False
    assert caps["optional_packages"] == {
        "scipy": False,
        "trimesh": False,
        "ase": False,
        "skimage": False,
        "rdkit": False,
    }

    # Pure-Python 119 IUPAC chemical_symbols table
    assert len(chemical_symbols) == 119
    assert chemical_symbols[0] == "X"
    assert chemical_symbols[1] == "H"
    assert chemical_symbols[6] == "C"
    assert chemical_symbols[79] == "Au"
    assert chemical_symbols[118] == "Og"
    assert "Au" in VALID_CHEMICAL_SYMBOLS and "Og" in VALID_CHEMICAL_SYMBOLS
    assert has_rdkit() is False
    mol = resolve_molecule_graph({"smiles": "O=C=O"})
    assert len(mol["atoms"]) == 3

    # Pure NumPy+Pillow image preprocessing helpers
    im = Image.new("RGBA", (80, 80), (255, 255, 255, 255))
    for x in range(25, 55):
        for y in range(25, 55):
            im.putpixel((x, y), (40, 100, 180, 255))
    trimmed = auto_trim_image(im, pad_px=2)
    assert trimmed.size[0] < 80 and trimmed.size[1] < 80
    exposed = match_exposure_image(trimmed, mode="auto")
    assert exposed.size == trimmed.size

    # Also verify lazy-decoupled heavy modules can be imported without pulling heavy deps
    import sci_fig.backends.crystal_layout
    import sci_fig.backends.extension_runner
    import sci_fig.backends.geometry_python
    import sci_fig.backends.geometry_sculta
    import sci_fig.backends.material_meshes
    import sci_fig.backends.mesh_shoot
    import sci_fig.backends.render_scene_ir
    import sci_fig.backends.runtime_installer
    import sci_fig.design.reference_analyzer

    _assert_none_loaded()
    print(json.dumps({"ok": True, "tools": len(specs)}))
    """
    proc = _run_core_only_subprocess(script)
    assert proc.returncode == 0, f"STDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}"
    payload = json.loads(proc.stdout.strip().splitlines()[-1])
    assert payload["ok"] is True


def test_core_only_e2e_draw2d_free_canvas_deliver_and_review():
    with tempfile.TemporaryDirectory(prefix="m2_core_e2e_") as td:
        ws = Path(td)
        script = f"""
        import json
        import math
        from pathlib import Path
        from PIL import Image

        from sci_fig.cli import main as cli_main
        from sci_fig.draw2d import Canvas, IsoProjection
        from sci_fig.validation.external_review import review_external_figure

        ws = Path({str(ws)!r})

        # 1. Build 2.5D isometric asset + v1 anchors sidecar via draw2d
        canvas = Canvas(
            84.0,
            58.0,
            title="Core-Only Isometric Stack",
            desc="Generated with zero scipy/trimesh/ase/skimage/rdkit",
        )
        iso = IsoProjection(origin=(42.0, 39.0), scale=4.0, angle_deg=30.0)
        canvas.rect(1.0, 1.0, 82.0, 56.0, fill="#FFFFFF", stroke="#404448", stroke_width=0.25, rx=1.8)
        with canvas.layer(id="iso_stack"):
            base_pts = iso.iso_box(canvas, -3.0, -2.4, 0.0, 6.0, 4.8, 1.4, fill="#404448", stroke="#1C1F22")
            mid_pts = iso.iso_box(canvas, -3.0, -2.4, 1.4, 6.0, 4.8, 1.7, fill="#0072B2", stroke="#1C1F22")
            hex_fp = [(1.75 * math.cos(i * math.pi / 3.0), 1.75 * math.sin(i * math.pi / 3.0)) for i in range(6)]
            iso.iso_prism(canvas, hex_fp, 3.1, 1.2, fill="#D55E00", stroke="#1C1F22")
            top_pts = iso.iso_cylinder(canvas, 0.0, 0.0, 4.3, 0.95, 1.3, fill="#CC79A7", stroke="#1C1F22")

        canvas.mark_anchor("cathode_top", *top_pts["top_center"], visibility="visible")
        canvas.mark_anchor("electrolyte_edge", *mid_pts["right_center"], visibility="visible")
        canvas.mark_anchor("anode_base", *base_pts["right_center"], visibility="visible")

        svg_path = ws / "stack_25d.svg"
        save_info = canvas.save(svg_path, check_palette=True)
        assert Path(save_info["anchors_path"]).is_file()

        # 2. Compose free_canvas flow.yaml referencing anchors_file
        flow_yaml = ws / "flow.yaml"
        flow_yaml.write_text(
            "title: Core-only delivery test\\n"
            "layout: free_canvas\\n"
            "canvas_preset: nature_double\\n"
            "canvas: [183.0, 96.0]\\n"
            "style: flat\\n"
            "font_family: Arial\\n"
            "steps:\\n"
            "  - id: stack_panel\\n"
            "    unit: mm\\n"
            "    x: 12.0\\n"
            "    y: 22.0\\n"
            "    w: 84.0\\n"
            "    h: 58.0\\n"
            "    anchors_file: stack_25d.anchors.json\\n"
            "    asset:\\n"
            "      model: plot_svg\\n"
            "      svg_file: stack_25d.svg\\n"
            "      plotting_tool: sci_fig.draw2d\\n"
            "overlays:\\n"
            "  - id: lbl_title\\n"
            "    type: text\\n"
            "    unit: mm\\n"
            "    pos: [91.5, 9.0]\\n"
            "    text: \\"Solid Electrolyte Stack (schematic)\\"\\n"
            "    font_size_pt: 9.5\\n"
            "    bold: true\\n"
            "    color: '#0F172A'\\n"
            "  - id: callout_top\\n"
            "    type: elbow_callout\\n"
            "    target: {{ref: stack_panel, anchor: cathode_top}}\\n"
            "    end: {{ref: stack_panel, anchor: cathode_top, offset_mm: [52.0, -3.0]}}\\n"
            "    text: \\"Top Collector\\"\\n"
            "    font_size_pt: 8.5\\n"
            "    color: '#192E43'\\n"
            "    dot: true\\n"
            "  - id: callout_mid\\n"
            "    type: elbow_callout\\n"
            "    target: {{ref: stack_panel, anchor: electrolyte_edge}}\\n"
            "    end: {{ref: stack_panel, anchor: electrolyte_edge, offset_mm: [44.0, 0.0]}}\\n"
            "    text: \\"Electrolyte Core\\"\\n"
            "    font_size_pt: 8.5\\n"
            "    color: '#192E43'\\n"
            "    dot: true\\n"
            "  - id: lbl_anode\\n"
            "    type: text\\n"
            "    pos: {{ref: stack_panel, anchor: anode_base, offset_mm: [58.0, 7.0]}}\\n"
            "    text: \\"Anode Substrate\\"\\n"
            "    font_size_pt: 8.5\\n"
            "    color: '#192E43'\\n",
            encoding="utf-8",
        )

        # 3. Run `scidrawing deliver --strict` via CLI entrypoint
        out_dir = ws / "delivered"
        import io
        from contextlib import redirect_stdout
        buf = io.StringIO()
        with redirect_stdout(buf):
            rc = cli_main([
                "deliver",
                str(flow_yaml),
                "--out",
                str(out_dir),
                "--journal",
                "nature_double",
                "--dpi",
                "300",
                "--strict",
            ])
        assert rc == 0, f"deliver --strict failed rc={{rc}} output={{buf.getvalue()}}"
        deliver_res = json.loads(buf.getvalue())
        assert deliver_res["delivery_ready"] is True, deliver_res

        # 4. Run review_external_figure on SVG, PPTX, and PNG (including text-residue graceful skip)
        svg_rev = review_external_figure(out_dir / "figure_editable.svg", journal="nature_double")
        assert svg_rev["status"] == "PASS", svg_rev

        pptx_rev = review_external_figure(out_dir / "figure_editable.pptx", journal="nature_double")
        assert pptx_rev["status"] == "PASS", pptx_rev

        png_candidates = sorted((out_dir / "exports").glob("*.png"))
        assert png_candidates, "Expected exported PNG deliverable"
        png_rev = review_external_figure(png_candidates[0], journal="nature_double")
        assert png_rev["status"] == "PASS", png_rev
        assert png_rev["metrics"]["text_residue"]["skipped"] is True
        assert "sci-drawing-workflow[analysis]" in png_rev["metrics"]["text_residue"]["skipped_reason"]

        _assert_none_loaded()
        print(json.dumps({{"ok": True, "delivery_ready": deliver_res["delivery_ready"]}}))
        """
        proc = _run_core_only_subprocess(script, cwd=ws)
        assert proc.returncode == 0, f"STDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}"
        payload = json.loads(proc.stdout.strip().splitlines()[-1])
        assert payload["ok"] is True
        assert payload["delivery_ready"] is True


def test_core_only_missing_optional_dependency_messages():
    with tempfile.TemporaryDirectory(prefix="m2_missing_extras_") as td:
        ws = Path(td)
        # Prepare tiny valid fixture files inside temp workspace
        ref_png = ws / "ref.png"
        Image.new("RGB", (120, 90), (255, 255, 255)).save(ref_png)
        cif_file = ws / "sample.cif"
        cif_file.write_text((ROOT / "sci_fig" / "lif.cif").read_text(encoding="utf-8"), encoding="utf-8")
        dummy_obj = ws / "cube.obj"
        dummy_obj.write_text("v 0 0 0\nv 1 0 0\nv 0 1 0\nf 1 2 3\n", encoding="utf-8")

        script = f"""
        import json
        from pathlib import Path
        from PIL import Image

        from sci_fig.backends.crystal_layout import compute_crystal_cif_layout
        from sci_fig.backends.image_prep import detect_text_residue, remove_background_floodfill
        from sci_fig.backends.mesh_shoot import shoot_external_mesh
        from sci_fig.backends.open_assets import _mesh
        from sci_fig.backends.geometry_python import build_scene_group_glb
        from sci_fig.backends.render_vector2d import _extract_cif_2d_projection
        from sci_fig.design.reference_analyzer import analyze_reference_image, extract_layout_skeleton
        from sci_fig.pptx_bridge import _inspect_open_asset

        ws = Path({str(ws)!r})
        ref_png = ws / "ref.png"
        cif_file = ws / "sample.cif"
        dummy_obj = ws / "cube.obj"

        def _expect_missing(fn, extra):
            try:
                fn()
            except (RuntimeError, ValueError) as exc:
                msg = str(exc)
                assert "MISSING_OPTIONAL_DEPENDENCY" in msg, f"Missing tag in: {{msg!r}}"
                assert f'pip install "sci-drawing-workflow[{{extra}}]"' in msg, f"Missing install hint for {{extra}} in: {{msg!r}}"
                return msg
            raise AssertionError(f"Expected MISSING_OPTIONAL_DEPENDENCY for extra={{extra}}")

        # 1. crystal extra
        node = {{"object_id": "c1", "entity_id": "e1", "generator": "crystal_cif", "params": {{"supercell": [1, 1, 1]}}}}
        ent_map = {{"e1": {{"id": "e1", "evidence_ref": "ev1", "evidence_type": "data_derived"}}}}
        ev_map = {{"ev1": {{"id": "ev1", "data_file": "sample.cif"}}}}
        _expect_missing(
            lambda: compute_crystal_cif_layout(node, {{}}, ev_map, ent_map, base_dir=ws),
            "crystal",
        )
        _expect_missing(
            lambda: _extract_cif_2d_projection(node, {{}}, {{"eye": [3, -3, 2], "target": [0, 0, 0], "fov_deg": 35, "resolution": [256, 256]}}, ev_map, ent_map, base_dir=ws),
            "crystal",
        )
        _expect_missing(lambda: _inspect_open_asset(cif_file), "crystal")

        # 2. mesh extra (when Blender runtime is present, mesh_shoot reports MISSING_OPTIONAL_DEPENDENCY)
        from unittest.mock import patch as _patch
        _expect_missing(lambda: _mesh(Path("cube.obj"), dummy_obj.read_bytes(), ws), "mesh")
        _expect_missing(lambda: _inspect_open_asset(dummy_obj), "mesh")
        _expect_missing(
            lambda: build_scene_group_glb(
                {{"group_id": "g1", "member_object_ids": ["s1"]}},
                {{"s1": {{"object_id": "s1", "generator": "substrate_slab", "params": {{}}}}}},
                {{}},
                {{}},
                {{}},
                ws / "out.glb",
                base_dir=ws,
            ),
            "mesh",
        )
        with _patch("sci_fig.backends.mesh_shoot.select_cycles_runtime", return_value=("bpy", Path(sys.executable))):
            _expect_missing(
                lambda: shoot_external_mesh(dummy_obj, ws / "shots", base_dir=ws),
                "mesh",
            )

        # 3. analysis extra (analyze-ref + remove_bg)
        _expect_missing(lambda: analyze_reference_image(ref_png), "analysis")
        _expect_missing(lambda: extract_layout_skeleton(ref_png), "analysis")
        im = Image.new("RGB", (64, 64), (255, 255, 255))
        _expect_missing(lambda: remove_background_floodfill(im, mode="white"), "analysis")

        # 4. detect_text_residue degrades gracefully when scipy is absent
        res = detect_text_residue(im)
        assert res["suspected"] is False
        assert res["regions"] == []
        assert res["warning"] is None
        assert res["skipped"] is True
        assert "sci-drawing-workflow[analysis]" in res["skipped_reason"]

        _assert_none_loaded()
        print(json.dumps({{"ok": True}}))
        """
        proc = _run_core_only_subprocess(script, cwd=ws)
        assert proc.returncode == 0, f"STDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}"
        payload = json.loads(proc.stdout.strip().splitlines()[-1])
        assert payload["ok"] is True


def test_detect_text_residue_and_capabilities_when_extras_installed():
    from sci_fig._optional_deps import has_optional
    from sci_fig.backends.capabilities import probe_capabilities
    from sci_fig.backends.image_prep import detect_text_residue
    from sci_fig.backends.molecule_adapter import has_rdkit

    caps = probe_capabilities(redact_paths=True)
    opt = caps["optional_packages"]
    for pkg in ("scipy", "trimesh", "ase", "skimage"):
        assert opt[pkg] is has_optional(pkg)
    assert opt["rdkit"] is has_rdkit()
    assert caps["geometry"]["rdkit"]["available"] is opt["rdkit"]
    assert caps["geometry"]["python_mesh"]["available"] is (
        opt["trimesh"] and opt["skimage"] and opt["scipy"]
    )

    if not has_optional("scipy"):
        pytest.skip("optional extra 'analysis' (scipy) not installed in this environment")

    # With scipy installed, detect_text_residue runs normally (not skipped)
    clean_img = Image.new("RGB", (240, 160), (255, 255, 255))
    draw = ImageDraw.Draw(clean_img)
    draw.ellipse((60, 30, 180, 130), fill=(35, 110, 175))
    res = detect_text_residue(clean_img)
    assert res.get("skipped") is not True
    assert res["suspected"] is False
    assert res["regions"] == []


def test_broken_rdkit_dll_falls_back_to_builtin_and_reports_unavailable():
    script = textwrap.dedent(
        """
        import importlib.abc
        import importlib.machinery
        import json
        import sys

        class _BrokenRdkitLoader(importlib.abc.Loader):
            def create_module(self, spec):
                return None

            def exec_module(self, module):
                raise OSError("Simulated broken RDKit native DLL load failure")

        class _BrokenRdkitFinder(importlib.abc.MetaPathFinder):
            def find_spec(self, fullname, path, target=None):
                if fullname == "rdkit" or fullname.startswith("rdkit."):
                    return importlib.machinery.ModuleSpec(
                        fullname,
                        _BrokenRdkitLoader(),
                        is_package=(fullname == "rdkit"),
                    )
                return None

        for _m in list(sys.modules):
            if _m == "rdkit" or _m.startswith("rdkit."):
                del sys.modules[_m]
        sys.meta_path.insert(0, _BrokenRdkitFinder())

        from sci_fig.backends.capabilities import probe_capabilities
        from sci_fig.backends.molecule_adapter import has_rdkit, resolve_molecule_graph

        assert has_rdkit() is False
        caps = probe_capabilities(redact_paths=True)
        assert caps["geometry"]["rdkit"]["available"] is False
        assert caps["optional_packages"]["rdkit"] is False

        # Curated/built-in SMILES must fall back cleanly instead of leaking OSError
        mol = resolve_molecule_graph({"smiles": "O=C=O"})
        assert mol["source"] == "builtin_verified_smiles"
        assert len(mol["atoms"]) == 3
        print(json.dumps({"ok": True}))
        """
    )
    env = dict(os.environ)
    existing_pp = env.get("PYTHONPATH", "")
    env["PYTHONPATH"] = f"{ROOT}{os.pathsep}{existing_pp}" if existing_pp else str(ROOT)
    proc = subprocess.run(
        [sys.executable, "-c", script],
        cwd=str(ROOT),
        env=env,
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert proc.returncode == 0, f"STDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}"
    assert json.loads(proc.stdout.strip().splitlines()[-1])["ok"] is True


def test_python_mesh_unavailable_when_only_scipy_blocked():
    script = textwrap.dedent(
        """
        import importlib.abc
        import json
        import sys

        class _ScipyOnlyBlocker(importlib.abc.MetaPathFinder):
            def find_spec(self, fullname, path, target=None):
                if fullname == "scipy" or fullname.startswith("scipy."):
                    raise ModuleNotFoundError(f"Blocked scipy: {fullname}", name=fullname)
                return None

        for _m in list(sys.modules):
            if _m == "scipy" or _m.startswith("scipy."):
                del sys.modules[_m]
        sys.meta_path.insert(0, _ScipyOnlyBlocker())

        from sci_fig.backends.capabilities import probe_capabilities

        caps = probe_capabilities(redact_paths=True)
        assert caps["optional_packages"]["scipy"] is False
        assert caps["geometry"]["python_mesh"]["available"] is False
        print(json.dumps({"ok": True}))
        """
    )
    env = dict(os.environ)
    existing_pp = env.get("PYTHONPATH", "")
    env["PYTHONPATH"] = f"{ROOT}{os.pathsep}{existing_pp}" if existing_pp else str(ROOT)
    proc = subprocess.run(
        [sys.executable, "-c", script],
        cwd=str(ROOT),
        env=env,
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert proc.returncode == 0, f"STDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}"
    assert json.loads(proc.stdout.strip().splitlines()[-1])["ok"] is True


def test_cli_and_mcp_surface_missing_optional_dependency_without_traceback():
    with tempfile.TemporaryDirectory(prefix="m2_cli_mcp_missing_") as td:
        ws = Path(td)
        ref_png = ws / "ref.png"
        Image.new("RGB", (120, 90), (255, 255, 255)).save(ref_png)
        script = f"""
        import io
        import json
        from contextlib import redirect_stderr, redirect_stdout
        from pathlib import Path

        from sci_fig.cli import main as cli_main
        from sci_fig.mcp.server import McpServer

        ws = Path({str(ws)!r})
        ref_png = ws / "ref.png"

        # 1. CLI analyze-ref returns rc=1 with crisp stderr and zero Traceback
        out_buf, err_buf = io.StringIO(), io.StringIO()
        with redirect_stdout(out_buf), redirect_stderr(err_buf):
            rc = cli_main(["analyze-ref", str(ref_png)])
        stderr_txt = err_buf.getvalue()
        assert rc == 1, f"Expected rc=1, got {{rc}}"
        assert "MISSING_OPTIONAL_DEPENDENCY" in stderr_txt, stderr_txt
        assert 'pip install "sci-drawing-workflow[analysis]"' in stderr_txt, stderr_txt
        assert "Traceback" not in stderr_txt, stderr_txt

        # 2. MCP analyze-ref returns structured MISSING_OPTIONAL_DEPENDENCY
        srv_full = McpServer(ws, profile="full")
        payload_ref, is_err_ref = srv_full._call_tool_payload("analyze-ref", {{"image_path": "ref.png"}})
        assert is_err_ref is True, payload_ref
        assert payload_ref["error_code"] == "MISSING_OPTIONAL_DEPENDENCY", payload_ref
        assert 'pip install "sci-drawing-workflow[analysis]"' in payload_ref["message"], payload_ref

        # 3. MCP figure_init(ref_image=...) returns structured MISSING_OPTIONAL_DEPENDENCY
        srv_core = McpServer(ws, profile="core")
        payload_init, is_err_init = srv_core._call_tool_payload(
            "figure_init", {{"ref_image": "ref.png", "out_path": "init_out"}}
        )
        assert is_err_init is True, payload_init
        assert payload_init["error_code"] == "MISSING_OPTIONAL_DEPENDENCY", payload_init
        assert 'pip install "sci-drawing-workflow[analysis]"' in payload_init["message"], payload_init

        _assert_none_loaded()
        print(json.dumps({{"ok": True}}))
        """
        proc = _run_core_only_subprocess(script, cwd=ws)
        assert proc.returncode == 0, f"STDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}"
        assert json.loads(proc.stdout.strip().splitlines()[-1])["ok"] is True


def test_mesh_shoot_backend_priority_and_bpy_smoke_requires_no_host_trimesh():
    with tempfile.TemporaryDirectory(prefix="m2_3d_order_") as td:
        ws = Path(td)
        dummy_obj = ws / "cube.obj"
        dummy_obj.write_text("v 0 0 0\nv 1 0 0\nv 0 1 0\nf 1 2 3\n", encoding="utf-8")
        script = f"""
        import json
        import sys
        from pathlib import Path
        from unittest.mock import patch

        from sci_fig.backends.mesh_shoot import shoot_external_mesh
        from sci_fig.backends.runtime_installer import _smoke_test_bpy_python

        ws = Path({str(ws)!r})
        dummy_obj = ws / "cube.obj"

        # 1. With BOTH Blender and trimesh absent, mesh_shoot reports BACKEND_UNAVAILABLE first
        with patch("sci_fig.backends.mesh_shoot.select_cycles_runtime", return_value=None):
            try:
                shoot_external_mesh(dummy_obj, ws / "shots", base_dir=ws)
            except RuntimeError as exc:
                assert "BACKEND_UNAVAILABLE" in str(exc), str(exc)
            else:
                raise AssertionError("Expected BACKEND_UNAVAILABLE")

        # 2. runtime_installer._smoke_test_bpy_python does NOT require host trimesh
        captured = {{}}

        def _fake_run_safe(cmd, timeout_sec=120):
            captured["cmd"] = list(cmd)
            out_png = Path(cmd[-1])
            out_png.write_bytes(b"\\x89PNG\\r\\n\\x1a\\n" + b"0" * 64)
            return {{"exit_code": 0, "elapsed_ms": 12, "stderr_tail": ""}}

        with patch("sci_fig.backends.runtime_installer._run_safe", side_effect=_fake_run_safe):
            smoke_res = _smoke_test_bpy_python(Path(sys.executable))
        assert smoke_res["png_bytes"] > 0
        assert captured["cmd"][0] == str(Path(sys.executable))
        assert captured["cmd"][1].endswith("_bpy_smoke.py")

        _assert_none_loaded()
        print(json.dumps({{"ok": True}}))
        """
        proc = _run_core_only_subprocess(script, cwd=ws)
        assert proc.returncode == 0, f"STDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}"
        assert json.loads(proc.stdout.strip().splitlines()[-1])["ok"] is True


def test_cli_parser_errors_exit_2_without_name_error():
    from contextlib import redirect_stderr
    import io
    from sci_fig.cli import main as cli_main

    with tempfile.TemporaryDirectory(prefix="m2_cli_parser_err_") as td:
        ws = Path(td)
        img = ws / "fig.png"
        Image.new("RGB", (64, 64), (255, 255, 255)).save(img)
        pptx_stub = ws / "deck.pptx"
        pptx_stub.write_bytes(b"")
        board_jpg = ws / "board.jpg"

        # 1. review with same input and --out path -> SystemExit(2)
        err_buf = io.StringIO()
        with redirect_stderr(err_buf), pytest.raises(SystemExit) as exc1:
            cli_main(["review", str(img), "--out", str(img)])
        assert exc1.value.code == 2
        assert "separate paths" in err_buf.getvalue()

        # 2. review with --board on a .pptx -> SystemExit(2)
        err_buf = io.StringIO()
        with redirect_stderr(err_buf), pytest.raises(SystemExit) as exc2:
            cli_main(["review", str(pptx_stub), "--board", str(board_jpg)])
        assert exc2.value.code == 2
        assert "--board requires a raster input" in err_buf.getvalue()

        # 3. analyze-ref with --paper-style-out colliding with input -> SystemExit(2)
        err_buf = io.StringIO()
        with redirect_stderr(err_buf), pytest.raises(SystemExit) as exc3:
            cli_main(["analyze-ref", str(img), "--paper-style-out", str(img)])
        assert exc3.value.code == 2
        assert "separate paths" in err_buf.getvalue()


def test_cli_build_and_init_plus_mcp_figure_init_propagate_missing_optional_dependency():
    with tempfile.TemporaryDirectory(prefix="m2_build_init_missing_") as td:
        ws = Path(td)
        cif_dir = ws / "cif_only"
        cif_dir.mkdir()
        (cif_dir / "sample.cif").write_text((ROOT / "sci_fig" / "lif.cif").read_text(encoding="utf-8"), encoding="utf-8")

        mesh_dir = ws / "mesh_only"
        mesh_dir.mkdir()
        (mesh_dir / "cube.obj").write_text("v 0 0 0\nv 1 0 0\nv 0 1 0\nf 1 2 3\n", encoding="utf-8")

        script = f"""
        import io
        import json
        from contextlib import redirect_stderr, redirect_stdout
        from pathlib import Path

        from sci_fig.asset_specs import asset_to_ir
        from sci_fig.cli import main as cli_main
        from sci_fig.mcp.server import McpServer

        ws = Path({str(ws)!r})
        cif_dir = ws / "cif_only"
        mesh_dir = ws / "mesh_only"

        def _run_cli(argv):
            out_buf, err_buf = io.StringIO(), io.StringIO()
            with redirect_stdout(out_buf), redirect_stderr(err_buf):
                rc = cli_main(argv)
            return rc, out_buf.getvalue(), err_buf.getvalue()

        # 1. CLI build on CIF IR (ase blocked) -> rc=1, MISSING_OPTIONAL_DEPENDENCY, no Traceback
        cif_ir = asset_to_ir({{"model": "crystal", "cif": "sample.cif"}}, cif_dir / "spec.yaml")
        cif_ir_path = cif_dir / "crystal.ir.json"
        cif_ir_path.write_text(json.dumps(cif_ir), encoding="utf-8")
        rc, _, err = _run_cli(["build", str(cif_ir_path), "--out", str(ws / "out_cif"), "--backend", "vector2d"])
        assert rc == 1, f"Expected rc=1, got {{rc}} err={{err}}"
        assert "MISSING_OPTIONAL_DEPENDENCY" in err, err
        assert 'pip install "sci-drawing-workflow[crystal]"' in err, err
        assert "Traceback" not in err, err

        # 2. CLI build on external_mesh IR (trimesh blocked) -> rc=1, MISSING_OPTIONAL_DEPENDENCY, no Traceback
        import hashlib
        obj_sha = hashlib.sha256((mesh_dir / "cube.obj").read_bytes()).hexdigest()
        mesh_ir = {{
            "ir_version": "1.1.0",
            "meta": {{"figure_id": "mesh", "title": "Mesh", "canvas_mm": {{"width": 84, "height": 90}}, "dpi": 300, "style_profile": "advanced_materials"}},
            "scientific_entities": [{{"id": "subject", "name": "Mesh", "kind": "external_mesh", "evidence_type": "schematic", "evidence_ref": "source"}}],
            "scientific_relations": [],
            "evidence": [{{"id": "source", "tier": "schematic", "source": "cube.obj"}}],
            "visual_direction": {{"narrative_flow": "single_asset", "modality": "hybrid_3d", "color_semantics": {{}}, "abstraction_level": "detail"}},
            "geometry_nodes": [{{"object_id": "object", "entity_id": "subject", "generator": "external_mesh", "params": {{"mesh_file": "cube.obj", "mesh_sha256": obj_sha}}, "seed": 42, "evidence_type": "schematic"}}],
            "scene_groups": [{{"group_id": "scene", "member_object_ids": ["object"], "render_granularity": "asset", "camera": {{"eye": [4.0, -8.0, 4.0], "target": [0, 0, 0], "fov_deg": 20.0, "resolution": [512, 512]}}}}],
            "anchors": [],
            "layout": {{"nodes": [{{"kind": "scene_group", "node_id": "view", "entity_id": "subject", "ref_id": "scene", "x_mm": 0, "y_mm": 0, "w_mm": 84, "h_mm": 90, "label": "Mesh", "style": {{"numbering": "none", "label_position": "bottom", "evidence_display": "none"}}}}], "connectors": [], "annotations": []}},
            "constraints": {{"hard": {{"min_font_pt": 7, "forbid_text_overlap": True, "require_evidence_tagging": True, "forbid_hypothetical_overclaim": True}}, "soft": {{}}}},
            "provenance": {{"engine_version": "0.5.1", "seeds": {{"global": 42}}, "journal_ai_policy_notice": "Check disclosure policy."}},
            "edit_state": {{"locked_objects": [], "user_overrides": {{}}, "render_cache": {{}}, "revision_log": []}},
        }}
        mesh_ir_path = mesh_dir / "mesh.ir.json"
        mesh_ir_path.write_text(json.dumps(mesh_ir), encoding="utf-8")
        rc, _, err = _run_cli(["build", str(mesh_ir_path), "--out", str(ws / "out_mesh"), "--backend", "auto"])
        assert rc == 1, f"Expected rc=1, got {{rc}} err={{err}}"
        assert "MISSING_OPTIONAL_DEPENDENCY" in err, err
        assert 'pip install "sci-drawing-workflow[mesh]"' in err, err
        assert "Traceback" not in err, err

        # 3. CLI init on CIF-only dir -> rc=1, MISSING_OPTIONAL_DEPENDENCY + crystal hint
        rc, _, err = _run_cli(["init", str(cif_dir), "--out", str(ws / "cif_flow.yaml")])
        assert rc == 1, f"Expected rc=1, got {{rc}} err={{err}}"
        assert "MISSING_OPTIONAL_DEPENDENCY" in err, err
        assert 'pip install "sci-drawing-workflow[crystal]"' in err, err
        assert "Traceback" not in err, err

        # 4. CLI init on mesh-only dir -> rc=1, MISSING_OPTIONAL_DEPENDENCY + mesh hint
        rc, _, err = _run_cli(["init", str(mesh_dir), "--out", str(ws / "mesh_flow.yaml")])
        assert rc == 1, f"Expected rc=1, got {{rc}} err={{err}}"
        assert "MISSING_OPTIONAL_DEPENDENCY" in err, err
        assert 'pip install "sci-drawing-workflow[mesh]"' in err, err
        assert "Traceback" not in err, err

        # 5. MCP figure_init(source_dir=...) on CIF-only & mesh-only dirs -> structured MISSING_OPTIONAL_DEPENDENCY
        srv = McpServer(ws, profile="core")
        p_cif, err_cif = srv._call_tool_payload(
            "figure_init", {{"source_dir": "cif_only", "out_path": "mcp_cif.yaml"}}
        )
        assert err_cif is True and p_cif["error_code"] == "MISSING_OPTIONAL_DEPENDENCY", p_cif
        assert 'pip install "sci-drawing-workflow[crystal]"' in p_cif["message"], p_cif

        p_mesh, err_mesh = srv._call_tool_payload(
            "figure_init", {{"source_dir": "mesh_only", "out_path": "mcp_mesh.yaml"}}
        )
        assert err_mesh is True and p_mesh["error_code"] == "MISSING_OPTIONAL_DEPENDENCY", p_mesh
        assert 'pip install "sci-drawing-workflow[mesh]"' in p_mesh["message"], p_mesh

        # 6. MCP build on CIF IR (wrapped validation error) -> structured MISSING_OPTIONAL_DEPENDENCY
        srv_full = McpServer(ws, profile="full")
        p_bld, err_bld = srv_full._call_tool_payload(
            "build", {{"ir_file": "cif_only/crystal.ir.json", "out_dir": "mcp_out_cif", "backend": "vector2d"}}
        )
        assert err_bld is True and p_bld["error_code"] == "MISSING_OPTIONAL_DEPENDENCY", p_bld
        assert 'pip install "sci-drawing-workflow[crystal]"' in p_bld["message"], p_bld

        # 7. MCP validate & audit preserve report contracts when trimesh is missing on external_mesh IR
        p_val, err_val = srv_full._call_tool_payload(
            "validate", {{"ir_file": "mesh_only/mesh.ir.json"}}
        )
        assert err_val is False, p_val
        assert p_val["valid"] is False, p_val
        assert any("MISSING_OPTIONAL_DEPENDENCY" in e for e in p_val["errors"]), p_val

        # Create a minimal project dir containing the external_mesh IR for MCP audit
        mesh_proj = ws / "mesh_proj"
        mesh_proj.mkdir()
        (mesh_proj / "cube.obj").write_text((mesh_dir / "cube.obj").read_text(encoding="utf-8"), encoding="utf-8")
        (mesh_proj / "figure_ir.json").write_text(json.dumps(mesh_ir), encoding="utf-8")
        p_aud, err_aud = srv_full._call_tool_payload(
            "audit", {{"project_dir": "mesh_proj", "base_dir": "mesh_proj"}}
        )
        assert err_aud is False, p_aud
        assert p_aud["overall_status"] == "FAIL", p_aud
        assert any("MISSING_OPTIONAL_DEPENDENCY" in json.dumps(issue) for issue in p_aud.get("issues", [])), p_aud

        # 8. Existing empty dir or PermissionError mentioning MISSING_OPTIONAL_DEPENDENCY is never misclassified
        tricky_dir = ws / "MISSING_OPTIONAL_DEPENDENCY"
        tricky_dir.mkdir()
        p_tricky, err_tricky = srv_full._call_tool_payload(
            "audit", {{"project_dir": "MISSING_OPTIONAL_DEPENDENCY"}}
        )
        assert err_tricky is True, p_tricky
        assert p_tricky["error_code"] == "FILE_NOT_FOUND", p_tricky

        from sci_fig.mcp.server import _classify_error_code
        assert (
            _classify_error_code(PermissionError("MISSING_OPTIONAL_DEPENDENCY/report.json"))
            != "MISSING_OPTIONAL_DEPENDENCY"
        )

        _assert_none_loaded()
        print(json.dumps({{"ok": True}}))
        """
        proc = _run_core_only_subprocess(script, cwd=ws)
        assert proc.returncode == 0, f"STDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}"
        assert json.loads(proc.stdout.strip().splitlines()[-1])["ok"] is True
