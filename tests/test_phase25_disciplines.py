"""Pure-Python checks for cross-disciplinary geometry, journal layouts and spec safety."""
from pathlib import Path
import shutil
import tempfile
import unittest
from unittest.mock import patch

from lxml import etree
from pptx import Presentation

from sci_fig.asset_specs import MODELS, asset_to_ir, resolve_spec_path
from sci_fig.backends.geometry_python import _build_node_parts
from sci_fig.backends.material_library import validate_material_preset
from sci_fig.export.publication import export_figure_project
from sci_fig.flow_specs import build_flow, flow_to_ir, load_flow_spec
from sci_fig.ir.validator import restrict_data_file_root, validate_ir_v1
from sci_fig.modeling import build_asset, compile_spec

ROOT = Path(__file__).resolve().parents[1]


class DisciplineWorkflowTests(unittest.TestCase):
    def test_model_registry_materials_and_mesh_integrity(self):
        for name in ("layered_device", "nanocarrier", "cell_membrane", "separation_membrane",
                     "nanorod_array", "band_diagram", "energy_diagram", "catalytic_cycle"):
            self.assertIn(name, MODELS)
        for preset in ("lipid_shell", "rna_cargo", "ligand_tip", "porous_carbon", "satin_polymer"):
            self.assertEqual(validate_material_preset(preset), [])
        specs = [
            {"model": "nanocarrier", "cargo": "rna_helix", "ligands": 24,
             "core": {"material": "oxide", "radius": .52}, "shell": {"material": "polymer", "thickness": .18}},
            {"model": "cell_membrane", "organic_style": True, "endocytosis_pit": True, "n_lipids": 16, "n_rows": 9},
            {"model": "separation_membrane", "pore_rows": 5, "pore_cols": 7},
            {"model": "crystal", "cif": str(ROOT / "sci_fig" / "lif.cif"), "defect": "vacancy", "site": 2, "show_label": False},
        ]
        for i, spec in enumerate(specs):
            ir = asset_to_ir(spec, ROOT / "tests" / "inline.yaml", prefix=f"m{i}_", data_dir=ROOT / "build" / "phase25_test")
            node = ir["geometry_nodes"][0]
            parts = _build_node_parts(node, ir["visual_direction"]["color_semantics"],
                                      {e["id"]: e for e in ir["evidence"]},
                                      {e["id"]: e for e in ir["scientific_entities"]}, base_dir=ROOT / "build" / "phase25_test")
            self.assertGreater(sum(len(mesh.faces) for _, mesh, _ in parts), 100)
            for _, mesh, _ in parts:
                self.assertTrue(mesh.is_watertight, (spec["model"], mesh))

    def test_all_journal_flows_validate(self):
        seen_layouts = set()
        seen_profiles = set()
        for path in sorted((ROOT / "examples" / "disciplines_v3").glob("*/flow.yaml")):
            flow = load_flow_spec(path)
            seen_layouts.add(flow["layout"])
            seen_profiles.add(flow.get("journal_style", "advanced_materials"))
            ir = flow_to_ir(flow, path, data_dir=ROOT / "build" / "phase25_test")
            self.assertEqual(validate_ir_v1(ir, base_dir=ROOT / "build" / "phase25_test"), [], path.name)
            expected_letters = [chr((65 if flow.get("journal_style") == "science" else 97) + i) for i in range(len(flow["steps"]))]
            self.assertEqual([n["style"]["panel_letter"] for n in ir["layout"]["nodes"]], expected_letters)
        self.assertEqual(len(seen_layouts), 8)
        self.assertGreaterEqual(len(seen_profiles), 4)

    def test_callouts_and_2d_mixed_ir(self):
        path = ROOT / "examples" / "disciplines_v3" / "01_solid_state_battery" / "flow.yaml"
        ir = flow_to_ir(load_flow_spec(path), path, data_dir=ROOT / "build" / "phase25_test")
        self.assertGreaterEqual(len(ir["anchors"]), 3)
        self.assertTrue(any(a["annotation_id"].startswith("ann_s1_callout") for a in ir["layout"]["annotations"]))
        self.assertTrue(any(n["generator"] == "energy_profile" for n in ir["geometry_nodes"]))

    def test_publication_is_fail_closed(self):
        source = (ROOT / "sci_fig" / "export" / "publication.py").read_text(encoding="utf-8")
        self.assertNotIn("_fallback_project_raster", source)
        self.assertNotIn("fallback_im", source)
        with tempfile.TemporaryDirectory() as tmp:
            proj = Path(tmp)
            (proj / "figure_editable.svg").write_text('<svg xmlns="http://www.w3.org/2000/svg" width="10mm" height="10mm"/>', encoding="utf-8")
            with patch("sci_fig.export.publication.find_chrome_bin", return_value=None):
                with self.assertRaisesRegex(RuntimeError, "EXPORT_BACKEND_MISSING"):
                    export_figure_project(proj, formats=("pdf",), dpi=300)

    def test_spec_path_containment_blocks_escape(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            outside_svg = root / "outside.svg"
            outside_svg.write_text('<svg xmlns="http://www.w3.org/2000/svg" width="10" height="10"><text>x</text></svg>', encoding="utf-8")
            outside_cif = root / "outside.cif"
            outside_cif.write_bytes((ROOT / "sci_fig" / "lif.cif").read_bytes())
            outside_yaml = root / "outside.yaml"
            outside_yaml.write_text("model: beaker\n", encoding="utf-8")
            sub = root / "project"
            sub.mkdir()
            spec_path = sub / "spec.yaml"
            out = sub / "out"
            with self.assertRaisesRegex(ValueError, "EXTERNAL_SVG_INVALID_PATH|SPEC_PATH_OUTSIDE_ROOT"):
                asset_to_ir({"model": "plot_svg", "svg_file": "../outside.svg"}, spec_path, data_dir=out)
            with self.assertRaisesRegex(ValueError, "SPEC_PATH_OUTSIDE_ROOT"):
                asset_to_ir({"model": "crystal", "cif": "../outside.cif"}, spec_path, data_dir=out)
            with self.assertRaisesRegex(ValueError, "SPEC_PATH_OUTSIDE_ROOT"):
                flow_to_ir({"steps": [{"asset": "../outside.yaml"}]}, spec_path, data_dir=out)
            self.assertFalse((out / "data").exists())

    def _assert_escape_blocked(self, root, cif, yaml):
        spec = root / "spec.yaml"
        out = root / "out"
        crystal = {"model": "crystal", "cif": cif}
        calls = {
            "resolve": lambda: resolve_spec_path(cif, spec, allowed_suffixes=(".cif",), kind="cif"),
            "asset": lambda: asset_to_ir(crystal, spec, data_dir=out),
            "flow": lambda: flow_to_ir({"steps": [{"asset": yaml}]}, spec, data_dir=out),
            "inline": lambda: flow_to_ir({"steps": [{"asset": crystal}]}, spec, data_dir=out),
        }
        for entry, call in calls.items():
            with self.subTest(entry=entry, cif=cif):
                with self.assertRaisesRegex(ValueError, "SPEC_PATH_OUTSIDE_ROOT"):
                    call()
        self.assertFalse((out / "data").exists())

    def test_drive_relative_and_unc_rejected_before_resolution(self):
        with tempfile.TemporaryDirectory() as tmp:
            for path in ("C:secret", r"\\server\share\a", "//server/share/a"):
                with patch.object(Path, "resolve", side_effect=AssertionError("unsafe path reached filesystem")):
                    self._assert_escape_blocked(Path(tmp), path+".cif", path+".yaml")

    def test_symlink_escape(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "project"
            root.mkdir()
            # A link to the actual bundled lif.cif would be explicitly allowed.
            shutil.copyfile(ROOT/"sci_fig/lif.cif", root.parent/"a.cif")
            (root.parent/"a.yaml").write_text("model: beaker\n", encoding="utf8")
            for name in ("a.cif", "a.yaml"):
                try:
                    (root / name).symlink_to(root.parent / name)
                except (PermissionError, NotImplementedError) as exc:
                    self.skipTest(f"Cannot create symlinks on this system: {exc}")
                except OSError as exc:
                    if getattr(exc, "winerror", None) != 1314:
                        raise
                    # Unprivileged Windows still supports real directory reparse points.
                    import _winapi
                    outside = root.parent / "external"
                    outside.mkdir()
                    for source in ("a.cif", "a.yaml"):
                        shutil.copyfile(root.parent/source, outside/source)
                    junction = root / "link"
                    _winapi.CreateJunction(str(outside), str(junction))
                    try:
                        self.assertTrue((junction/"a.cif").samefile(outside/"a.cif"))
                        self._assert_escape_blocked(root, "link/a.cif", "link/a.yaml")
                    finally:
                        junction.rmdir()
                    return
            self._assert_escape_blocked(root, "a.cif", "a.yaml")

    def test_restricted_root_overrides_spec_directory_and_bundled_cif(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            sandbox = root / "sandbox"
            sandbox.mkdir()
            shutil.copyfile(ROOT/"sci_fig/lif.cif", root/"a.cif")
            (root/"a.yaml").write_text("model: beaker\n", encoding="utf8")
            with restrict_data_file_root(sandbox):
                self._assert_escape_blocked(root, "a.cif", "a.yaml")
                with self.assertRaisesRegex(ValueError, "SPEC_PATH_OUTSIDE_ROOT"):
                    asset_to_ir({"model": "crystal", "cif": str(ROOT/"sci_fig/lif.cif")}, sandbox/"spec.yaml")
            self.assertEqual(resolve_spec_path("a.cif", root/"spec.yaml", allowed_suffixes=(".cif",),
                                               kind="cif"), (root/"a.cif").resolve())

    def test_unknown_scatter_layer_rejected_before_style_conversion(self):
        for style in ("flat", "scientific_2.5d", "soft_3d"):
            with self.subTest(style=style), self.assertRaisesRegex(ValueError, r"scatter\.layer.*missing.*ITO"):
                asset_to_ir(dict(model="layered_device", style=style, layers=[{"id": "ITO"}],
                                 scatter={"layer": "missing"}), ROOT/"device.yaml")

    def _compile_vectors(self, ir, dest):
        self.assertEqual(validate_ir_v1(ir, dest), [])
        res = compile_spec(ir, dest, "preview")
        self.assertEqual(res["rendered_groups"], [])
        shapes = Presentation(res["pptx_path"]).slides[0].shapes
        self.assertFalse(any(s.shape_type == 13 for s in shapes))
        svg = etree.parse(str(res["svg_path"]))
        self.assertFalse(svg.xpath("//*[local-name()='image']"))
        member, = svg.xpath("//*[@id='member_object']")
        primitives = member.xpath(".//*[local-name()='polygon' or local-name()='circle' or "
                                  "local-name()='rect' or local-name()='path' or local-name()='ellipse']")
        self.assertTrue(primitives)
        return primitives, shapes

    def _check_shared_points(self, primitives, shapes):
        sections = [s for s in shapes if s.name.startswith("section_object_")]
        self.assertEqual(len(sections), len(primitives))
        for el, shape in zip(primitives, sections):
            self.assertEqual("#"+str(shape.fill.fore_color.rgb), el.get("fill").upper())
            if etree.QName(el).localname == "circle":
                self.assertAlmostEqual(shape.left.mm + shape.width.mm/2, float(el.get("cx")), delta=.001)
                self.assertAlmostEqual(shape.top.mm + shape.height.mm/2, float(el.get("cy")), delta=.001)
                self.assertAlmostEqual(shape.width.mm/2, float(el.get("r")), delta=.001)
                continue
            # PowerPoint freeforms use 0.01 mm local units, SVG rounds to 0.001 mm.
            points = el.get("points").split()
            vertices = shape._element.xpath(".//a:path/a:moveTo/a:pt | .//a:path/a:lnTo/a:pt")
            self.assertEqual(len(points), len(vertices))
            for point, vertex in zip(points, vertices):
                x, y = map(float, point.split(","))
                self.assertAlmostEqual(shape.left.mm + int(vertex.get("x"))/100, x, delta=.006)
                self.assertAlmostEqual(shape.top.mm + int(vertex.get("y"))/100, y, delta=.006)

    def test_single_layer_device(self):
        with tempfile.TemporaryDirectory() as tmp:
            for style in ("flat", "scientific_2.5d", "soft_3d"):
                with self.subTest(style=style):
                    dest = Path(tmp)/style
                    spec = dict(model="layered_device", layers=[{"id": "ITO"}], style=style)
                    ir = asset_to_ir(spec, Path(tmp)/"device.yaml", data_dir=dest)
                    if style == "soft_3d":
                        self.assertEqual(validate_ir_v1(ir, dest), [])
                    else:
                        self._compile_vectors(ir, dest)

    def test_phase25_native_vector_matrix(self):
        specs = [
            dict(model="layered_device", layers=[{"id": "ITO"}], scatter={"count": 4}),
            dict(model="cell_membrane"), dict(model="nanorod_array"),
            dict(model="separation_membrane", pore_rows=3, pore_cols=5, contaminants=4, water_count=7),
            dict(model="nanocarrier", cargo="rna_helix", ligands=12),
            dict(model="nanocarrier", cargo="drug_beads", ligands=0),
        ]
        with tempfile.TemporaryDirectory() as tmp:
            for style in ("flat", "scientific_2.5d"):
                for i, spec in enumerate(specs):
                    with self.subTest(style=style, spec=spec):
                        dest = Path(tmp)/style/str(i)
                        if spec["model"] == "nanocarrier":
                            spec = dict(spec, ligand_color="#228866", cargo_color="#BD3699")
                        ir = asset_to_ir(dict(spec, style=style), Path(tmp)/"asset.yaml", data_dir=dest)
                        elements, shapes = self._compile_vectors(ir, dest)
                        self.assertGreater(len(shapes), 3)
                        if spec["model"] in ("separation_membrane", "nanocarrier"):
                            self._check_shared_points(elements, shapes)
                        if spec["model"] == "separation_membrane":
                            mouths = [el for el in elements if len(el.get("points", "").split()) > 4]
                            self.assertEqual(len(mouths), spec["pore_rows"] * spec["pore_cols"])
                            self.assertEqual(sum(el.get("fill") == "#C96A4B" for el in elements), 4)
                            self.assertEqual(sum(el.get("fill") == "#2BA6D8" for el in elements), 7)
                        if spec["model"] == "nanocarrier":
                            tags = [etree.QName(el).localname for el in elements if el.get("fill") == "#228866"]
                            self.assertEqual(tags.count("circle"), spec["ligands"])
                            self.assertEqual(tags.count("polygon"), spec["ligands"])
                            cargo = [etree.QName(el).localname for el in elements if el.get("fill") == "#BD3699"]
                            self.assertEqual(set(cargo), {"polygon" if spec["cargo"] == "rna_helix" else "circle"})

    def test_layered_device_2d_and_25d_builds_cleanly(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            spec = {
                "model": "layered_device",
                "layers": [
                    {"id": "ITO", "thickness": 0.16, "color": "#8BB2C4"},
                    {"id": "CsPbI3", "thickness": 0.32, "color": "#4B5E71"},
                    {"id": "Au", "thickness": 0.16, "color": "#C6A34B"},
                ],
                "scatter": {"layer": "CsPbI3", "count": 12, "color": "#4FA69A"},
            }
            for style in ("flat", "scientific_2.5d"):
                dest = root / style
                ir = asset_to_ir({**spec, "style": style}, root / "device.yaml", data_dir=dest)
                _, shapes = self._compile_vectors(ir, dest)
                self.assertGreaterEqual(len(shapes), 4)

    def test_saved_plot_svg_specs_rebuild_without_original_source(self):
        svg_src = ROOT / "examples" / "disciplines_v3" / "04_biomedical_lnp_delivery" / "plot_lnp_kinetics.svg"
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            src_dir = root / "src"
            src_dir.mkdir()
            shutil.copy2(svg_src, src_dir / "local_plot.svg")
            asset_yaml = src_dir / "plot.yaml"
            asset_yaml.write_text(
                "model: plot_svg\nstyle: flat\nsvg_file: local_plot.svg\nplotting_tool: sci-fig-svg\n",
                encoding="utf-8",
            )
            out_asset = root / "out_asset"
            build_asset(asset_yaml, out_asset, quality="preview")
            saved_asset = (out_asset / "asset_spec.json").read_text(encoding="utf-8")
            self.assertIn("data/", saved_asset)
            self.assertNotIn("local_plot.svg", saved_asset)

            flow_yaml = src_dir / "flow.yaml"
            flow_yaml.write_text(
                "title: Vector plot flow\nstyle: flat\nlayout: row\nsteps:\n"
                "  - name: Kinetics\n    asset: {model: plot_svg, svg_file: local_plot.svg, plotting_tool: sci-fig-svg}\n",
                encoding="utf-8",
            )
            out_flow = root / "out_flow"
            build_flow(flow_yaml, out_flow, quality="preview")
            saved_flow = (out_flow / "flow_spec.json").read_text(encoding="utf-8")
            self.assertIn("data/", saved_flow)
            self.assertNotIn("local_plot.svg", saved_flow)

            # Delete original source dir completely; saved specs must rebuild cleanly into fresh dirs.
            shutil.rmtree(src_dir)
            rebuild_asset = root / "rebuild_asset"
            build_asset(out_asset / "asset_spec.json", rebuild_asset, quality="preview")
            self.assertTrue((rebuild_asset / "asset.png").is_file())
            rebuild_flow = root / "rebuild_flow"
            build_flow(out_flow / "flow_spec.json", rebuild_flow, quality="preview")
            self.assertTrue((rebuild_flow / "figure.pdf").is_file())


if __name__ == "__main__":
    unittest.main()
