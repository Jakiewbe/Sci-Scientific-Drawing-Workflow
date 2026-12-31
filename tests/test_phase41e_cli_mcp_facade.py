"""Phase 41E tests: Unified CLI subcommands, setup-mcp, fast_preview hook, MCP --profile core|full, and 4 Facades."""
from __future__ import annotations

import contextlib
import io
import json
import os
import re
import subprocess
import sys
import tempfile
import unittest

try:
    import tomllib
except ModuleNotFoundError:  # pragma: no cover - Python 3.10 fallback
    import tomli as tomllib  # type: ignore[no-redef]
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple
from unittest import mock

from PIL import Image, ImageDraw
from pptx import Presentation
from pptx.util import Mm, Pt

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import sci_fig
from sci_fig.backends.capabilities import select_cycles_runtime
from sci_fig.cli import main as cli_main
from sci_fig.flow_specs import build_flow, load_flow_spec
from sci_fig.mcp.server import (
    CORE_PROFILE_TOOLS,
    McpServer,
    _build_tool_specs,
    run_mcp_server,
)
from sci_fig.setup_mcp import (
    SUPPORTED_MCP_CLIENTS,
    default_client_config_path,
    detect_mcp_command,
    setup_mcp_client,
)

_LEAK_PATTERNS = [
    re.compile(r"(?<![A-Za-z0-9_])[A-Za-z]:(?:\\|/(?!\s))"),
    re.compile(r"\\\\[A-Za-z0-9_.-]+\\"),
    re.compile(r"(?<![A-Za-z0-9_.:/-])/(?:Users|home|root|tmp|var|etc|opt|usr|private|mnt|Volumes)/"),
]


def _iter_strings(obj: Any):
    if isinstance(obj, str):
        yield obj
    elif isinstance(obj, list):
        for item in obj:
            yield from _iter_strings(item)
    elif isinstance(obj, dict):
        for k, v in obj.items():
            yield str(k)
            yield from _iter_strings(v)


def _assert_no_host_paths(payload: Any, workspace: Path) -> None:
    raw = json.dumps(payload, ensure_ascii=False)
    forbidden = {
        str(ROOT),
        ROOT.as_posix(),
        str(workspace.resolve()),
        workspace.resolve().as_posix(),
        str(Path.home().resolve()),
        Path.home().resolve().as_posix(),
        str(Path(tempfile.gettempdir()).resolve()),
        Path(tempfile.gettempdir()).resolve().as_posix(),
    }
    low = raw.lower() if os.name == "nt" else raw
    for lit in forbidden:
        if not lit:
            continue
        needle = lit.lower() if os.name == "nt" else lit
        assert needle not in low, f"Host path literal leaked: {lit!r} in {raw[:400]!r}"
    for s in _iter_strings(payload):
        for pat in _LEAK_PATTERNS:
            m = pat.search(s)
            assert m is None, f"Host path pattern {m.group(0)!r} leaked in string: {s[:400]!r}"


def _run_cli_capture(argv: List[str]) -> Tuple[int, str, str]:
    out_buf = io.StringIO()
    err_buf = io.StringIO()
    with contextlib.redirect_stdout(out_buf), contextlib.redirect_stderr(err_buf):
        rc = cli_main(argv)
    return rc, out_buf.getvalue(), err_buf.getvalue()


def _make_clean_png(path: Path, size: Tuple[int, int] = (900, 600), bg: str = "#FFFFFF", fg: str = "#1D4ED8") -> Path:
    im = Image.new("RGB", size, bg)
    draw = ImageDraw.Draw(im)
    w, h = size
    draw.rectangle((w // 6, h // 6, 5 * w // 6, 5 * h // 6), fill=fg, outline="#0F172A", width=max(2, min(w, h) // 60))
    im.save(path, dpi=(300, 300))
    return path


def _make_ref_two_panel_png(path: Path) -> Path:
    im = Image.new("RGB", (800, 480), "#FFFFFF")
    draw = ImageDraw.Draw(im)
    draw.rectangle((40, 40, 360, 420), fill="#0072B2", outline="#0F172A", width=4)
    draw.rectangle((440, 40, 760, 420), fill="#D55E00", outline="#0F172A", width=4)
    im.save(path, dpi=(300, 300))
    return path


def _make_draft_pptx(pptx_path: Path, img_path: Path) -> Path:
    prs = Presentation()
    prs.slide_width = Mm(183)
    prs.slide_height = Mm(105)
    slide = prs.slides.add_slide(prs.slide_layouts[6])
    pic = slide.shapes.add_picture(str(img_path), Mm(12), Mm(18), width=Mm(72), height=Mm(48))
    pic.name = "Hero Panel"
    tb = slide.shapes.add_textbox(Mm(12), Mm(6), Mm(72), Mm(10))
    tb.name = "Title Label"
    r = tb.text_frame.paragraphs[0].add_run()
    r.text = "CO2 Activation"
    r.font.size = Pt(10)
    r.font.bold = True
    prs.save(str(pptx_path))
    return pptx_path


def _make_tiny_cube_obj(path: Path) -> Path:
    path.write_text(
        "\n".join(
            [
                "v -0.5 -0.5 -0.5",
                "v 0.5 -0.5 -0.5",
                "v 0.5 0.5 -0.5",
                "v -0.5 0.5 -0.5",
                "v -0.5 -0.5 0.5",
                "v 0.5 -0.5 0.5",
                "v 0.5 0.5 0.5",
                "v -0.5 0.5 0.5",
                "f 1 2 3 4",
                "f 5 8 7 6",
                "f 1 5 6 2",
                "f 2 6 7 3",
                "f 3 7 8 4",
                "f 4 8 5 1",
            ]
        )
        + "\n",
        encoding="utf-8",
    )
    return path


class TestPhase41ECliMcpFacade(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory(prefix="phase41e_")
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)

    def tearDown(self) -> None:
        from sci_fig.export.chrome_session import shutdown_preview_chrome

        shutdown_preview_chrome()

    # ------------------------------------------------------------------
    # 1. fast_preview hook & final-quality isolation in build_flow
    # ------------------------------------------------------------------
    def test_build_flow_fast_preview_auto_and_final_isolation(self) -> None:
        src = self.root / "fp_case"
        src.mkdir()
        _make_clean_png(src / "panel.png")
        flow_yaml = src / "flow.yaml"
        flow_yaml.write_text(
            "layout: free_canvas\n"
            "canvas: [120, 80]\n"
            "style: flat\n"
            "steps:\n"
            "  - id: p1\n"
            "    unit: mm\n"
            "    x: 10\n"
            "    y: 12\n"
            "    w: 75\n"
            "    h: 50\n"
            "    asset: {model: image, image_file: panel.png}\n",
            encoding="utf-8",
        )
        recorded: List[Tuple[str, bool]] = []
        from sci_fig.export.publication import export_figure_project as real_export

        def _spy_export(*args: Any, **kwargs: Any) -> Dict[str, Any]:
            recorded.append((str(kwargs.get("allow_draft")), bool(kwargs.get("fast_preview"))))
            return real_export(*args, **kwargs)

        with mock.patch("sci_fig.flow_specs.export_figure_project", side_effect=_spy_export):
            build_flow(flow_yaml, src / "out_prev_auto", quality="preview")
            build_flow(flow_yaml, src / "out_prev_false", quality="preview", fast_preview=False)
            build_flow(flow_yaml, src / "out_final_default", quality="final")
            build_flow(flow_yaml, src / "out_final_forced", quality="final", fast_preview=True)

        self.assertEqual(
            recorded,
            [
                ("True", True),   # preview + None -> fast_preview=True
                ("True", False),  # preview + False -> fast_preview=False
                ("False", False), # final + None -> fast_preview=False
                ("False", False), # final + True -> strictly isolated fast_preview=False!
            ],
        )

    # ------------------------------------------------------------------
    # 2. setup_mcp_client (client schemas, dry-run, atomic merge, TOML/OpenCode, fallback)
    # ------------------------------------------------------------------
    def test_setup_mcp_dry_run_atomic_merge_and_fallback(self) -> None:
        ws = self.root / "my_ws"
        ws.mkdir()

        # Verify default config paths for all clients
        home = Path.home()
        self.assertEqual(default_client_config_path("claude-code"), home / ".claude.json")
        self.assertEqual(default_client_config_path("cursor"), home / ".cursor" / "mcp.json")
        self.assertEqual(
            default_client_config_path("antigravity"),
            home / ".gemini" / "antigravity" / "mcp_config.json",
        )
        self.assertEqual(default_client_config_path("codex"), home / ".codex" / "config.toml")
        self.assertEqual(
            default_client_config_path("opencode"),
            home / ".config" / "opencode" / "opencode.json",
        )
        self.assertIsNone(default_client_config_path("generic"))

        # Dry-run across all 7 clients never touches disk and emits exact client-specific schema
        cfg_file = self.root / "nested" / "client_mcp.cfg"
        for client_name in SUPPORTED_MCP_CLIENTS:
            res = setup_mcp_client(client_name, ws, profile="core", write=False, config_path=cfg_file)
            self.assertTrue(res["ok"])
            self.assertTrue(res["dry_run"])
            self.assertFalse(res["written"])
            self.assertIn("--workspace", res["args"])
            self.assertIn("--profile", res["args"])
            self.assertEqual(res["args"][-1], "core")
            if client_name == "codex":
                self.assertEqual(res["format"], "toml")
                self.assertIn("mcp_servers", res["config"])
                self.assertNotIn("mcpServers", res["config"])
                self.assertIn("scidrawing", res["config"]["mcp_servers"])
                self.assertIn("[mcp_servers.scidrawing]", res["config_text"])
                parsed_toml = tomllib.loads(res["config_text"])
                self.assertEqual(parsed_toml, res["config"])
                self.assertEqual(
                    parsed_toml["mcp_servers"]["scidrawing"],
                    {"command": res["command"], "args": res["args"]},
                )
            elif client_name == "opencode":
                self.assertEqual(res["format"], "json")
                self.assertNotIn("mcpServers", res["config"])
                expected_entry = {"type": "local", "command": [res["command"], *res["args"]]}
                self.assertEqual(res["entry"], expected_entry)
                self.assertEqual(res["config"], {"mcp": {"servers": {"scidrawing": expected_entry}}})
                self.assertEqual(json.loads(res["config_text"]), res["config"])
            else:
                self.assertEqual(res["format"], "json")
                self.assertIn("scidrawing", res["config"]["mcpServers"])
                self.assertEqual(
                    res["config"]["mcpServers"]["scidrawing"],
                    {"command": res["command"], "args": res["args"]},
                )
                self.assertEqual(json.loads(res["config_text"]), res["config"])
        self.assertFalse(cfg_file.exists(), "dry-run must not write config file")

        # generic + write=True without config_path raises cleanly
        with self.assertRaisesRegex(ValueError, "config-path"):
            setup_mcp_client("generic", ws, write=True)

        # Atomic merge into existing JSON preserves unrelated top-level keys and other mcpServers!
        for json_client in ("claude-code", "cursor", "antigravity"):
            client_cfg = self.root / "nested" / f"{json_client}_mcp.json"
            client_cfg.parent.mkdir(parents=True, exist_ok=True)
            client_cfg.write_text(
                json.dumps(
                    {
                        "theme": "dark",
                        "mcpServers": {
                            "other_tool": {"command": "other-mcp", "args": ["--flag"]},
                        },
                    },
                    indent=2,
                ),
                encoding="utf-8",
            )
            rc, stdout, stderr = _run_cli_capture(
                [
                    "setup-mcp",
                    "--client",
                    json_client,
                    "--workspace",
                    str(ws),
                    "--profile",
                    "full",
                    "--write",
                    "--config-path",
                    str(client_cfg),
                ]
            )
            self.assertEqual(rc, 0, stderr)
            cli_payload = json.loads(stdout)
            self.assertTrue(cli_payload["written"])
            self.assertEqual(cli_payload["format"], "json")
            self.assertEqual(cli_payload["preserved_servers"], ["other_tool"])

            merged = json.loads(client_cfg.read_text(encoding="utf-8"))
            self.assertEqual(merged["theme"], "dark")
            self.assertIn("other_tool", merged["mcpServers"])
            self.assertEqual(merged["mcpServers"]["other_tool"], {"command": "other-mcp", "args": ["--flag"]})
            self.assertIn("scidrawing", merged["mcpServers"])
            self.assertEqual(merged["mcpServers"]["scidrawing"]["args"][-2:], ["--profile", "full"])

        # Fallback to `[sys.executable, "-m", "sci_fig.mcp"]` when console script is absent
        with mock.patch.object(Path, "is_file", return_value=False):
            cmd, prefix = detect_mcp_command()
            self.assertEqual(Path(cmd).resolve(), Path(sys.executable).resolve())
            self.assertEqual(prefix, ["-m", "sci_fig.mcp"])

    def test_setup_mcp_codex_toml_merge_comment_preservation_and_safe_failure(self) -> None:
        ws = self.root / "codex_ws"
        ws.mkdir()
        extra_root = self.root / "codex_extra"
        extra_root.mkdir()

        # 1. Fresh config.toml creation via CLI
        fresh_toml = self.root / "codex_fresh" / "config.toml"
        rc, stdout, stderr = _run_cli_capture(
            [
                "setup-mcp",
                "--client",
                "codex",
                "--workspace",
                str(ws),
                "--profile",
                "core",
                "--write",
                "--config-path",
                str(fresh_toml),
            ]
        )
        self.assertEqual(rc, 0, stderr)
        payload = json.loads(stdout)
        self.assertTrue(payload["written"])
        self.assertEqual(payload["format"], "toml")
        self.assertEqual(payload["preserved_servers"], [])
        parsed_fresh = tomllib.loads(fresh_toml.read_text(encoding="utf-8"))
        self.assertEqual(
            parsed_fresh["mcp_servers"]["scidrawing"],
            {"command": payload["command"], "args": payload["args"]},
        )

        # 2. Append into existing TOML preserving comments, unrelated tables, multiline strings, and nested arrays
        existing_toml = self.root / "codex_existing" / "config.toml"
        existing_toml.parent.mkdir(parents=True, exist_ok=True)
        existing_toml.write_text(
            '# Top-level user comment\n'
            'model = "gpt-5"\n'
            'matrix = [\n'
            '  [1, 2],\n'
            '  [3, 4],\n'
            ']\n'
            '\n'
            '# Keep other MCP server untouched\n'
            '[mcp_servers.other]\n'
            'command = "other-mcp"\n'
            'args = ["--flag", "value"]\n'
            '\n'
            '[notes]\n'
            'example = """\n'
            '[mcp_servers.scidrawing]\n'
            'command = "fake-inside-multiline-string"\n'
            '"""\n'
            '\n'
            '# Profile comment\n'
            '[profiles.dev]\n'
            'approval_policy = "on-request"\n',
            encoding="utf-8",
        )
        res_append = setup_mcp_client(
            "codex", ws, profile="core", write=True, config_path=existing_toml
        )
        self.assertTrue(res_append["written"])
        self.assertEqual(res_append["preserved_servers"], ["other"])
        text_after_append = existing_toml.read_text(encoding="utf-8")
        for kept in ("# Top-level user comment", "# Keep other MCP server untouched", "# Profile comment"):
            self.assertIn(kept, text_after_append)
        parsed_append = tomllib.loads(text_after_append)
        self.assertEqual(parsed_append["model"], "gpt-5")
        self.assertEqual(parsed_append["matrix"], [[1, 2], [3, 4]])
        self.assertEqual(
            parsed_append["mcp_servers"]["other"],
            {"command": "other-mcp", "args": ["--flag", "value"]},
        )
        self.assertIn('command = "fake-inside-multiline-string"', parsed_append["notes"]["example"])
        self.assertEqual(parsed_append["profiles"]["dev"]["approval_policy"], "on-request")
        self.assertEqual(
            parsed_append["mcp_servers"]["scidrawing"],
            {"command": res_append["command"], "args": res_append["args"]},
        )

        # 3. Update an existing [mcp_servers.scidrawing] section in-place while preserving surrounding comments & sub-tables
        inplace_toml = self.root / "codex_inplace" / "config.toml"
        inplace_toml.parent.mkdir(parents=True, exist_ok=True)
        inplace_toml.write_text(
            '# Header comment\n'
            'model = "gpt-5"\n'
            '\n'
            '[mcp_servers.other]\n'
            'command = "other-mcp"\n'
            'args = ["--keep"]\n'
            '\n'
            '# Comment directly above scidrawing\n'
            '[mcp_servers.scidrawing]\n'
            'command = "old-scidrawing"\n'
            'args = [\n'
            '  "--workspace",\n'
            '  "old",\n'
            ']\n'
            '\n'
            '# Comment directly above scidrawing env subtable\n'
            '[mcp_servers.scidrawing.env]\n'
            'CUSTOM_FLAG = "1"\n'
            '\n'
            '# Comment directly above profiles\n'
            '[profiles.fast]\n'
            'model = "o4-mini"\n',
            encoding="utf-8",
        )
        res_update = setup_mcp_client(
            "codex",
            ws,
            profile="full",
            allow_roots=[extra_root],
            prefer_python_module=True,
            write=True,
            config_path=inplace_toml,
        )
        self.assertEqual(res_update["preserved_servers"], ["other"])
        text_after_update = inplace_toml.read_text(encoding="utf-8")
        for kept in (
            "# Header comment",
            "# Comment directly above scidrawing",
            "# Comment directly above scidrawing env subtable",
            "# Comment directly above profiles",
        ):
            self.assertIn(kept, text_after_update)
        self.assertNotIn("old-scidrawing", text_after_update)
        parsed_update = tomllib.loads(text_after_update)
        self.assertEqual(parsed_update["mcp_servers"]["other"], {"command": "other-mcp", "args": ["--keep"]})
        self.assertEqual(parsed_update["mcp_servers"]["scidrawing"]["command"], res_update["command"])
        self.assertEqual(parsed_update["mcp_servers"]["scidrawing"]["args"], res_update["args"])
        self.assertEqual(parsed_update["mcp_servers"]["scidrawing"]["env"], {"CUSTOM_FLAG": "1"})
        self.assertEqual(parsed_update["profiles"]["fast"], {"model": "o4-mini"})

        # 4. Unsafe / unparseable TOML configs fail cleanly WITH manual TOML snippet and leave file untouched
        unsafe_cases = [
            ("invalid_syntax", "[mcp_servers.broken\ncommand = 123\n"),
            ("inline_mcp_servers", 'mcp_servers = { other = { command = "x", args = [] } }\n'),
            ("inline_scidrawing", '[mcp_servers]\nscidrawing = { command = "old", args = [] }\n'),
            ("dotted_scidrawing", 'mcp_servers.scidrawing.command = "old"\n'),
            ("non_table_mcp_servers", 'mcp_servers = "disabled"\n'),
        ]
        for label, bad_content in unsafe_cases:
            with self.subTest(case=label):
                bad_path = self.root / f"codex_bad_{label}.toml"
                bad_path.write_text(bad_content, encoding="utf-8")
                with self.assertRaises(ValueError) as ctx:
                    setup_mcp_client("codex", ws, profile="core", write=True, config_path=bad_path)
                msg = str(ctx.exception)
                self.assertIn("[mcp_servers.scidrawing]", msg)
                self.assertIn("command =", msg)
                self.assertIn("args =", msg)
                self.assertEqual(bad_path.read_text(encoding="utf-8"), bad_content)

    def test_setup_mcp_opencode_v2_schema_and_round_trip_merge(self) -> None:
        ws = self.root / "oc_ws"
        ws.mkdir()
        extra_root = self.root / "oc_extra"
        extra_root.mkdir()
        oc_cfg = self.root / "opencode" / "opencode.json"
        oc_cfg.parent.mkdir(parents=True, exist_ok=True)
        oc_cfg.write_text(
            json.dumps(
                {
                    "$schema": "https://opencode.ai/config.json",
                    "theme": "system",
                    "mcp": {
                        "enabled": True,
                        "servers": {
                            "other_tool": {
                                "type": "local",
                                "command": ["other-mcp", "--stdio"],
                            }
                        },
                    },
                },
                indent=2,
            ),
            encoding="utf-8",
        )

        # Dry-run inspects existing mcp.servers without modifying file
        before_raw = oc_cfg.read_text(encoding="utf-8")
        dry = setup_mcp_client("opencode", ws, profile="core", write=False, config_path=oc_cfg)
        self.assertTrue(dry["dry_run"])
        self.assertEqual(dry["preserved_servers"], ["other_tool"])
        self.assertEqual(oc_cfg.read_text(encoding="utf-8"), before_raw)

        # CLI --write merges under mcp.servers.scidrawing per OpenCode V2 spec
        rc, stdout, stderr = _run_cli_capture(
            [
                "setup-mcp",
                "--client",
                "opencode",
                "--workspace",
                str(ws),
                "--allow-roots",
                str(extra_root),
                "--profile",
                "full",
                "--write",
                "--config-path",
                str(oc_cfg),
            ]
        )
        self.assertEqual(rc, 0, stderr)
        cli_payload = json.loads(stdout)
        self.assertTrue(cli_payload["written"])
        self.assertEqual(cli_payload["preserved_servers"], ["other_tool"])

        merged = json.loads(oc_cfg.read_text(encoding="utf-8"))
        self.assertEqual(merged["$schema"], "https://opencode.ai/config.json")
        self.assertEqual(merged["theme"], "system")
        self.assertTrue(merged["mcp"]["enabled"])
        self.assertNotIn("mcpServers", merged)
        self.assertEqual(
            merged["mcp"]["servers"]["other_tool"],
            {"type": "local", "command": ["other-mcp", "--stdio"]},
        )
        sci_entry = merged["mcp"]["servers"]["scidrawing"]
        self.assertEqual(sci_entry["type"], "local")
        self.assertIsInstance(sci_entry["command"], list)
        self.assertEqual(sci_entry["command"], [cli_payload["command"], *cli_payload["args"]])
        self.assertEqual(sci_entry["command"][-2:], ["--profile", "full"])
        self.assertIn(str(extra_root.resolve()), sci_entry["command"])

        # Non-object mcp or mcp.servers fails cleanly without touching disk
        for bad_label, bad_doc in (
            ("non_dict_mcp", {"mcp": "invalid"}),
            ("non_dict_servers", {"mcp": {"servers": ["not-a-dict"]}}),
        ):
            with self.subTest(case=bad_label):
                bad_oc = self.root / f"bad_oc_{bad_label}.json"
                raw_bad = json.dumps(bad_doc)
                bad_oc.write_text(raw_bad, encoding="utf-8")
                with self.assertRaises(ValueError) as ctx:
                    setup_mcp_client("opencode", ws, write=True, config_path=bad_oc)
                self.assertIn("scidrawing", str(ctx.exception))
                self.assertEqual(bad_oc.read_text(encoding="utf-8"), raw_bad)

    # ------------------------------------------------------------------
    # 3. Unified CLI subcommands: init, import, sync, preview, mesh shoot, analyze-ref, flow build
    # ------------------------------------------------------------------
    def test_cli_init_import_sync_autofix_analyze_ref_preview_and_mesh(self) -> None:
        # 3a. `init`
        assets_dir = self.root / "raw_assets"
        assets_dir.mkdir()
        _make_clean_png(assets_dir / "1_sem.png", (1200, 800))
        _make_clean_png(assets_dir / "2_tem.png", (1200, 800), fg="#0F766E")

        init_yaml = assets_dir / "flow.yaml"
        rc, out, err = _run_cli_capture(
            ["init", str(assets_dir), "--out", str(init_yaml), "--journal", "nature_double", "--cols", "2"]
        )
        self.assertEqual(rc, 0, err)
        init_res = json.loads(out)
        self.assertEqual(init_res["steps"], 2)
        self.assertTrue(init_yaml.is_file())

        # 3b. `flow build --autofix --write-back --journal nature_double --fast-preview`
        af_dir = self.root / "af_case"
        af_dir.mkdir()
        _make_clean_png(af_dir / "panel.png", (1200, 900))
        af_yaml = af_dir / "flow.yaml"
        af_yaml.write_text(
            "# Keep this comment\n"
            "layout: free_canvas\n"
            "canvas: [140, 90]\n"
            "style: flat\n"
            "font_family: Arial\n"
            "steps:\n"
            "  - id: p1\n"
            "    unit: mm\n"
            "    x: 10\n"
            "    y: 16\n"
            "    w: 90\n"
            "    h: 67.5\n"
            "    asset: {model: image, image_file: panel.png}\n"
            "overlays:\n"
            "  - id: ov_1\n"
            "    type: text\n"
            "    unit: mm\n"
            "    pos: [55, 7]\n"
            "    text: First Label\n"
            "    font_size_pt: 8.0\n"
            "  - id: ov_2\n"
            "    type: text\n"
            "    unit: mm\n"
            "    pos: [55, 7.2]\n"
            "    text: Colliding Label\n"
            "    font_size_pt: 5.5\n",
            encoding="utf-8",
        )
        af_out = af_dir / "built.project"
        rc, out, err = _run_cli_capture(
            [
                "flow",
                "build",
                str(af_yaml),
                "--out",
                str(af_out),
                "--autofix",
                "--write-back",
                "--journal",
                "nature_double",
                "--fast-preview",
            ]
        )
        self.assertEqual(rc, 0, err)
        af_res = json.loads(out)
        self.assertIn("autofix", af_res)
        self.assertTrue(af_res["autofix"]["moved"])
        self.assertTrue(af_res["autofix"]["resized"])
        self.assertTrue(af_res["write_back"]["changed"])
        self.assertIn("# Keep this comment", af_yaml.read_text(encoding="utf-8"))
        self.assertTrue(Path(af_res["png"]).is_file())

        # 3c. `import` + `sync` (--dry-run and real write with --no-backup)
        draft_pptx = _make_draft_pptx(self.root / "draft.pptx", assets_dir / "1_sem.png")
        imp_dir = self.root / "imported"
        rc, out, err = _run_cli_capture(["import", str(draft_pptx), "--out", str(imp_dir), "--journal", "nature_double"])
        self.assertEqual(rc, 0, err)
        imp_res = json.loads(out)
        imp_yaml = Path(imp_res["flow_yaml"])
        self.assertTrue(imp_yaml.is_file())

        # Build imported project, edit PPTX, run `sync`
        imp_proj = imp_dir / "proj"
        build_flow(imp_yaml, imp_proj, quality="preview")
        prs = Presentation(str(imp_proj / "figure_editable.pptx"))
        for sh in prs.slides[0].shapes:
            if sh.name == "image_s1_view":
                sh.left = int(sh.left + Mm(6.0))
        edited_pptx = imp_dir / "edited.pptx"
        prs.save(str(edited_pptx))

        before_yaml = imp_yaml.read_text(encoding="utf-8")
        rc, out, err = _run_cli_capture(["sync", str(edited_pptx), "--to", str(imp_yaml), "--dry-run"])
        self.assertEqual(rc, 0, err)
        dry_sync = json.loads(out)
        self.assertTrue(dry_sync["dry_run"])
        self.assertTrue(dry_sync["changes"])
        self.assertEqual(imp_yaml.read_text(encoding="utf-8"), before_yaml)

        rc, out, err = _run_cli_capture(["sync", str(edited_pptx), "--to", str(imp_yaml), "--no-backup"])
        self.assertEqual(rc, 0, err)
        real_sync = json.loads(out)
        self.assertFalse(real_sync["dry_run"])
        self.assertIsNone(real_sync["backup_path"])
        self.assertNotEqual(imp_yaml.read_text(encoding="utf-8"), before_yaml)

        # 3d. `analyze-ref --skeleton-out --canvas-preset` + collision guard
        ref_img = _make_ref_two_panel_png(self.root / "ref.png")
        skel_yaml = self.root / "skeleton.yaml"
        rc, _, err = _run_cli_capture(["analyze-ref", str(ref_img), "--skeleton-out", str(ref_img)])
        self.assertEqual(rc, 2)
        self.assertIn("--skeleton-out", err)

        rc, out, err = _run_cli_capture(
            ["analyze-ref", str(ref_img), "--skeleton-out", str(skel_yaml), "--canvas-preset", "nature_single"]
        )
        self.assertEqual(rc, 0, err)
        ref_res = json.loads(out)
        self.assertEqual(ref_res["canvas_preset"], "nature_single")
        self.assertTrue(skel_yaml.is_file())
        skel_flow = load_flow_spec(skel_yaml)
        self.assertEqual(skel_flow["layout"], "free_canvas")
        self.assertEqual(skel_flow["canvas_preset"], "nature_single")

        # 3e. `preview` CLI forwards cleanly to serve_preview and triggers shutdown_preview_chrome
        fake_session = mock.MagicMock(url="http://127.0.0.1:8765/")
        with mock.patch("sci_fig.preview_server.serve_preview", return_value=fake_session) as mock_serve, mock.patch(
            "sci_fig.export.chrome_session.shutdown_preview_chrome"
        ) as mock_shutdown:
            rc, out, err = _run_cli_capture(["preview", str(init_yaml), "--port", "8765", "--no-open"])
        self.assertEqual(rc, 0, err)
        mock_serve.assert_called_once_with(init_yaml, out_dir=None, port=8765, open_browser=False, block=True)
        mock_shutdown.assert_called_once()
        self.assertTrue(json.loads(out)["ok"])

        # 3f. `mesh shoot` CLI argument parsing & execution
        cube_obj = _make_tiny_cube_obj(self.root / "cube.obj")
        shots_dir = self.root / "cli_shots"
        fake_mesh_res = {
            "source_mesh": "cube.obj",
            "preset": "journal_studio",
            "views": [{"name": "front", "azimuth_deg": 35.0, "elevation_deg": 25.0, "file": "front.png"}],
            "out_dir": str(shots_dir),
        }
        with mock.patch("sci_fig.backends.mesh_shoot.shoot_external_mesh", return_value=fake_mesh_res) as mock_shoot:
            rc, out, err = _run_cli_capture(
                [
                    "mesh",
                    "shoot",
                    str(cube_obj),
                    "--out",
                    str(shots_dir),
                    "--preset",
                    "journal_studio",
                    "--views",
                    "front:35:25,side:80:15",
                    "--resolution",
                    "256",
                    "--samples",
                    "4",
                    "--material",
                    "#2B6CB0",
                    "--perspective",
                ]
            )
        self.assertEqual(rc, 0, err)
        mock_shoot.assert_called_once_with(
            cube_obj,
            shots_dir,
            preset="journal_studio",
            views=[("front", 35.0, 25.0), ("side", 80.0, 15.0)],
            resolution=256,
            samples=4,
            ortho=False,
            material_override="#2B6CB0",
        )
        self.assertEqual(json.loads(out)["source_mesh"], "cube.obj")

    # ------------------------------------------------------------------
    # 4. MCP --profile core (8 tools) vs --profile full (28 tools) + stdio & cleanup
    # ------------------------------------------------------------------
    def test_mcp_profiles_core_and_full_over_stdio_and_shutdown_hook(self) -> None:
        ws = self.root / "mcp_ws"
        ws.mkdir()

        core_specs = _build_tool_specs("core")
        full_specs = _build_tool_specs("full")
        self.assertEqual([t["name"] for t in core_specs], list(CORE_PROFILE_TOOLS))
        self.assertEqual(len(core_specs), 8)
        self.assertEqual(len(full_specs), 28)
        self.assertEqual(
            [t["name"] for t in full_specs[:4]],
            ["figure_init", "figure_compose", "figure_sync", "figure_deliver"],
        )
        for spec in full_specs:
            self.assertIs(
                spec["inputSchema"].get("additionalProperties"),
                False,
                f"Tool {spec['name']} missing additionalProperties: false",
            )

        # Verify stdio subprocess for `--profile core`
        env = dict(os.environ)
        env["PYTHONPATH"] = str(ROOT)
        proc = subprocess.Popen(
            [sys.executable, "-m", "sci_fig.mcp", "--workspace", str(ws), "--profile", "core"],
            cwd=str(ws),
            env=env,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )
        try:
            assert proc.stdin is not None and proc.stdout is not None
            frames = [
                {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2025-06-18"}},
                {"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}},
                {"jsonrpc": "2.0", "id": 3, "method": "tools/call", "params": {"name": "asset_build", "arguments": {}}},
                {"jsonrpc": "2.0", "id": 4, "method": "tools/call", "params": {"name": "list_models", "arguments": {}}},
            ]
            for fr in frames:
                proc.stdin.write((json.dumps(fr) + "\n").encode("utf-8"))
            proc.stdin.flush()
            proc.stdin.close()
            out_lines = [line.decode("utf-8").strip() for line in proc.stdout.readlines() if line.strip()]
            rc = proc.wait(timeout=15)
        finally:
            if proc.poll() is None:
                proc.kill()
        self.assertEqual(rc, 0)
        self.assertEqual(len(out_lines), 4)
        resps = [json.loads(line) for line in out_lines]
        for r in resps:
            _assert_no_host_paths(r, ws)
        listed_names = [t["name"] for t in resps[1]["result"]["tools"]]
        self.assertEqual(listed_names, list(CORE_PROFILE_TOOLS))
        # Unexposed tool in core profile returns -32602 Unknown tool
        self.assertEqual(resps[2]["error"]["code"], -32602)
        # list_models mentions all 7 open_workflow_helpers
        lm_payload = resps[3]["result"]["structuredContent"]
        helpers = lm_payload["open_workflow_helpers"]
        for key in ("init", "import", "sync", "preview", "mesh_shoot", "autofix", "image_prep"):
            self.assertIn(key, helpers)

        # Verify run_mcp_server calls shutdown_preview_chrome() in finally block
        in_buf = io.BytesIO(b'{"jsonrpc":"2.0","id":1,"method":"ping"}\n')
        out_buf = io.BytesIO()
        with mock.patch("sci_fig.export.chrome_session.shutdown_preview_chrome") as mock_shut:
            rc_inproc = run_mcp_server(ws, profile="core", in_stream=in_buf, out_stream=out_buf)
        self.assertEqual(rc_inproc, 0)
        mock_shut.assert_called_once()

    # ------------------------------------------------------------------
    # 5. End-to-end tests of all 4 MCP Facades + extended flow_build/analyze-ref + sandbox security
    # ------------------------------------------------------------------
    def test_mcp_four_facades_end_to_end_and_sandbox_isolation(self) -> None:
        ws = self.root / "facade_ws"
        ws.mkdir()
        (ws / ".git").mkdir()
        folder = ws / "inputs"
        folder.mkdir()
        _make_clean_png(folder / "1_panel_a.png", (1200, 800), fg="#0072B2")
        _make_clean_png(folder / "2_panel_b.png", (1200, 800), fg="#D55E00")
        draft_pptx = _make_draft_pptx(ws / "draft.pptx", folder / "1_panel_a.png")
        ref_img = _make_ref_two_panel_png(ws / "ref.png")
        cube_obj = _make_tiny_cube_obj(ws / "cube.obj")

        server = McpServer(ws, profile="core")

        # 5a. figure_init — folder mode
        fi_folder, err = server._call_tool_payload(
            "figure_init",
            {"source_dir": "inputs", "out_path": "proj_folder/flow.yaml", "journal": "nature_double", "cols": 2},
        )
        self.assertFalse(err, fi_folder)
        self.assertTrue(fi_folder["ok"])
        self.assertEqual(fi_folder["mode"], "folder")
        self.assertEqual(fi_folder["flow_yaml"], "proj_folder/flow.yaml")
        self.assertTrue((ws / "proj_folder" / "flow.yaml").is_file())
        _assert_no_host_paths(fi_folder, ws)

        # 5b. figure_init — pptx mode
        fi_pptx, err = server._call_tool_payload(
            "figure_init",
            {"pptx_file": "draft.pptx", "out_path": "proj_pptx", "journal": "nature_double"},
        )
        self.assertFalse(err, fi_pptx)
        self.assertEqual(fi_pptx["mode"], "pptx")
        self.assertEqual(fi_pptx["flow_yaml"], "proj_pptx/flow.yaml")
        self.assertTrue((ws / "proj_pptx" / "flow.yaml").is_file())
        _assert_no_host_paths(fi_pptx, ws)

        # 5c. figure_init — ref_image mode (produces layout skeleton + paper_style.yaml)
        fi_ref, err = server._call_tool_payload(
            "figure_init",
            {"ref_image": "ref.png", "out_path": "proj_ref/skeleton.yaml", "journal": "nature_double"},
        )
        self.assertFalse(err, fi_ref)
        self.assertEqual(fi_ref["mode"], "ref_image")
        self.assertEqual(fi_ref["flow_yaml"], "proj_ref/skeleton.yaml")
        self.assertEqual(fi_ref["paper_style_yaml"], "proj_ref/paper_style.yaml")
        self.assertTrue((ws / "proj_ref" / "skeleton.yaml").is_file())
        self.assertTrue((ws / "proj_ref" / "paper_style.yaml").is_file())
        _assert_no_host_paths(fi_ref, ws)

        # figure_init rejects missing or multiple sources
        bad_src, err = server._call_tool_payload(
            "figure_init", {"out_path": "bad/flow.yaml", "source_dir": "inputs", "pptx_file": "draft.pptx"}
        )
        self.assertTrue(err)
        self.assertEqual(bad_src["error_code"], "INVALID_ARGUMENTS")

        # 5d. figure_compose — with autofix=True, write_back=True, debug_grid=True
        fc_yaml = ws / "compose_case" / "flow.yaml"
        fc_yaml.parent.mkdir()
        _make_clean_png(fc_yaml.parent / "sample.png", (1260, 930), fg="#0072B2")
        fc_yaml.write_text(
            "# Facade compose test\n"
            "layout: free_canvas\n"
            "canvas: [183, 90]\n"
            "style: flat\n"
            "font_family: Arial\n"
            "steps:\n"
            "  - id: hero\n"
            "    unit: mm\n"
            "    x: 40\n"
            "    y: 16\n"
            "    w: 82\n"
            "    h: 60\n"
            "    asset: {model: image, image_file: sample.png}\n"
            "overlays:\n"
            "  - id: title_a\n"
            "    type: text\n"
            "    unit: mm\n"
            "    pos: [81, 8]\n"
            "    text: Sample Heading\n"
            "    font_size_pt: 9.0\n"
            "    bold: true\n"
            "  - id: title_b\n"
            "    type: text\n"
            "    unit: mm\n"
            "    pos: [81, 8.2]\n"
            "    text: Overlapping Note\n"
            "    font_size_pt: 5.5\n",
            encoding="utf-8",
        )
        fc_res, err = server._call_tool_payload(
            "figure_compose",
            {
                "spec_file": "compose_case/flow.yaml",
                "out_dir": "compose_case/out",
                "autofix": True,
                "write_back": True,
                "quality": "preview",
                "journal": "nature_double",
                "debug_grid": True,
            },
        )
        self.assertFalse(err, fc_res)
        for req_key in ("ok", "out_dir", "verdict", "png", "svg_path", "pptx_path", "autofix", "issue_count", "top_actions"):
            self.assertIn(req_key, fc_res, f"Missing key {req_key} in figure_compose response")
        self.assertTrue(fc_res["ok"])
        self.assertEqual(fc_res["out_dir"], "compose_case/out")
        self.assertEqual(fc_res["debug_grid"], "compose_case/out/debug_grid.jpg")
        self.assertTrue(fc_res["autofix"]["moved"])
        self.assertTrue(fc_res["autofix"]["resized"])
        self.assertTrue((ws / fc_res["png"]).is_file())
        self.assertTrue((ws / fc_res["svg_path"]).is_file())
        self.assertTrue((ws / fc_res["pptx_path"]).is_file())
        self.assertTrue((ws / fc_res["debug_grid"]).is_file())
        _assert_no_host_paths(fc_res, ws)

        # 5e. figure_sync — mode='pptx_sync'
        prs = Presentation(str(ws / "compose_case" / "out" / "figure_editable.pptx"))
        for sh in prs.slides[0].shapes:
            if sh.name == "image_s1_view":
                sh.left = int(sh.left + Mm(5.0))
        edited_p = ws / "compose_case" / "edited.pptx"
        prs.save(str(edited_p))

        fs_pptx, err = server._call_tool_payload(
            "figure_sync",
            {
                "mode": "pptx_sync",
                "pptx_file": "compose_case/edited.pptx",
                "flow_yaml": "compose_case/flow.yaml",
                "dry_run": False,
                "backup": True,
            },
        )
        self.assertFalse(err, fs_pptx)
        self.assertEqual(fs_pptx["mode"], "pptx_sync")
        self.assertEqual(fs_pptx["updated_steps"], ["hero"])
        _assert_no_host_paths(fs_pptx, ws)

        # 5f. figure_sync — mode='mesh_shoot'
        if select_cycles_runtime("auto") is not None:
            fs_mesh, err = server._call_tool_payload(
                "figure_sync",
                {
                    "mode": "mesh_shoot",
                    "mesh_file": "cube.obj",
                    "out_dir": "mesh_shots",
                    "preset": "journal_studio",
                    "views": [["front_iso", 35, 25]],
                    "resolution": 128,
                    "samples": 2,
                    "material_override": "#2B6CB0",
                },
            )
            self.assertFalse(err, fs_mesh)
            self.assertEqual(fs_mesh["mode"], "mesh_shoot")
            self.assertEqual(fs_mesh["out_dir"], "mesh_shots")
            self.assertTrue((ws / "mesh_shots" / "front_iso.png").is_file())
            self.assertTrue((ws / "mesh_shots" / "contact_sheet.jpg").is_file())
            _assert_no_host_paths(fs_mesh, ws)
        else:
            fake_out = ws / "mesh_shots"
            fake_out.mkdir(exist_ok=True)
            with mock.patch(
                "sci_fig.backends.mesh_shoot.shoot_external_mesh",
                return_value={
                    "source_mesh": "cube.obj",
                    "out_dir": str(fake_out),
                    "manifest_path": str(fake_out / "shoot_manifest.json"),
                    "contact_sheet_path": str(fake_out / "contact_sheet.jpg"),
                    "views": [{"name": "front_iso", "file": "front_iso.png"}],
                    "view_paths": {"front_iso": str(fake_out / "front_iso.png")},
                },
            ):
                fs_mesh, err = server._call_tool_payload(
                    "figure_sync",
                    {
                        "mode": "mesh_shoot",
                        "mesh_file": "cube.obj",
                        "out_dir": "mesh_shots",
                        "preset": "journal_studio",
                        "resolution": 128,
                        "samples": 2,
                    },
                )
                self.assertFalse(err, fs_mesh)
                self.assertEqual(fs_mesh["out_dir"], "mesh_shots")
                _assert_no_host_paths(fs_mesh, ws)

        # 5g. figure_deliver — final build -> 5 formats + PASS/WARN verdict
        # Build clean final figure for delivery check
        clean_yaml = ws / "deliver_case" / "flow.yaml"
        clean_yaml.parent.mkdir()
        _make_clean_png(clean_yaml.parent / "sample.png", (1260, 930), fg="#246788")
        clean_yaml.write_text(
            "layout: free_canvas\n"
            "canvas: [183, 90]\n"
            "style: flat\n"
            "font_family: Arial\n"
            "steps:\n"
            "  - id: sample\n"
            "    unit: mm\n"
            "    x: 50\n"
            "    y: 18\n"
            "    w: 82\n"
            "    h: 60\n"
            "    asset: {model: image, image_file: sample.png}\n"
            "overlays:\n"
            "  - id: title_main\n"
            "    type: text\n"
            "    unit: mm\n"
            "    pos: [91, 9]\n"
            "    text: Coating (schematic)\n"
            "    font_size_pt: 10.0\n",
            encoding="utf-8",
        )
        fc_final, err = server._call_tool_payload(
            "figure_compose",
            {
                "spec_file": "deliver_case/flow.yaml",
                "out_dir": "deliver_case/project",
                "quality": "final",
                "journal": "nature_double",
            },
        )
        self.assertFalse(err, fc_final)

        fd_res, err = server._call_tool_payload(
            "figure_deliver",
            {"project_dir": "deliver_case/project", "journal": "nature_double"},
        )
        self.assertFalse(err, fd_res)
        for req_key in ("ok", "delivery_ready", "audit_status", "review_status", "exported_files", "findings_summary"):
            self.assertIn(req_key, fd_res)
        self.assertTrue(fd_res["ok"])
        self.assertTrue(fd_res["delivery_ready"], fd_res)
        self.assertEqual(fd_res["audit_status"], "PASS")
        self.assertIn(fd_res["review_status"], ("PASS", "WARN"))
        self.assertEqual(
            set(fd_res["exported_files"].keys()),
            {"svg", "pptx", "pdf", "png", "tiff", "manifest"},
        )
        for rel_p in fd_res["exported_files"].values():
            self.assertTrue((ws / rel_p).is_file(), f"Missing exported deliverable: {rel_p}")
        _assert_no_host_paths(fd_res, ws)

        # 5h. Extended full-profile tools: flow_build (--autofix) & analyze-ref (skeleton_out)
        full_server = McpServer(ws, profile="full")
        ar_res, err = full_server._call_tool_payload(
            "analyze-ref",
            {"image_path": "ref.png", "skeleton_out": "ar_skel.yaml", "canvas_preset": "thesis_a4"},
        )
        self.assertFalse(err, ar_res)
        self.assertEqual(ar_res["skeleton_out"], "ar_skel.yaml")
        self.assertTrue((ws / "ar_skel.yaml").is_file())
        _assert_no_host_paths(ar_res, ws)

        fb_res, err = full_server._call_tool_payload(
            "flow_build",
            {
                "spec_file": "deliver_case/flow.yaml",
                "out_dir": "deliver_case/full_flow_out",
                "quality": "preview",
                "autofix": True,
                "debug_grid": True,
                "journal": "nature_double",
            },
        )
        self.assertFalse(err, fb_res)
        self.assertTrue((ws / "deliver_case" / "full_flow_out" / "debug_grid.jpg").is_file())
        _assert_no_host_paths(fb_res, ws)

        # 5i. Strict sandbox path-escape rejection + zero host path leakage on ALL 4 Facades!
        escape_cases = [
            ("figure_init", {"source_dir": "../outside", "out_path": "x/flow.yaml"}),
            ("figure_init", {"source_dir": str(folder.resolve()), "out_path": "x/flow.yaml"}),
            ("figure_init", {"pptx_file": r"\\server\share\a.pptx", "out_path": "x"}),
            ("figure_init", {"ref_image": "ref.png", "out_path": ".git/evil.yaml"}),
            ("figure_compose", {"spec_file": "../escape.yaml", "out_dir": "out"}),
            ("figure_compose", {"spec_file": "deliver_case/flow.yaml", "out_dir": "."}),
            ("figure_sync", {"mode": "pptx_sync", "pptx_file": "../a.pptx", "flow_yaml": "deliver_case/flow.yaml"}),
            ("figure_sync", {"mode": "mesh_shoot", "mesh_file": str(cube_obj.resolve()), "out_dir": "shots"}),
            ("figure_deliver", {"project_dir": "../outside_proj"}),
            ("figure_deliver", {"project_dir": "deliver_case/project", "out_dir": "deliver_case/project/assets"}),
        ]
        for tool_name, bad_args in escape_cases:
            with self.subTest(tool=tool_name, args=bad_args):
                err_payload, is_err = server._call_tool_payload(tool_name, bad_args)
                self.assertTrue(is_err, f"Expected sandbox rejection for {tool_name}({bad_args})")
                self.assertIn(
                    err_payload["error_code"],
                    {
                        "PATH_TRAVERSAL",
                        "PATH_OUTSIDE_WORKSPACE",
                        "PROTECTED_PATH",
                        "WORKSPACE_ROOT_FORBIDDEN",
                        "SANDBOX_VIOLATION",
                    },
                    err_payload,
                )
                _assert_no_host_paths(err_payload, ws)

    def test_setup_mcp_codex_preserves_unrelated_user_keys_in_scidrawing_table(self) -> None:
        try:
            import tomllib
        except ModuleNotFoundError:  # pragma: no cover - Python 3.10 fallback
            import tomli as tomllib  # type: ignore[no-redef]
        from sci_fig.setup_mcp import setup_mcp_client

        ws = self.root / "codex_preserve_ws"
        ws.mkdir()
        cfg = self.root / "codex_config.toml"
        cfg.write_text(
            '# Global Codex settings\n'
            'model = "o3"\n'
            '\n'
            '[mcp_servers.scidrawing]  # keep header comment\n'
            'startup_timeout_sec = 45  # slow startup allowed\n'
            'enabled = true\n'
            'command = "old-scidrawing-mcp"\n'
            'args = [\n'
            '  "--workspace",\n'
            '  "/old/workspace",\n'
            ']\n'
            '\n'
            '[mcp_servers.other]\n'
            'command = "other-mcp"\n'
            'args = ["--flag"]\n',
            encoding="utf-8",
        )
        res = setup_mcp_client(
            client="codex",
            workspace=ws,
            profile="core",
            config_path=cfg,
            write=True,
        )
        self.assertTrue(res["written"], res)
        self.assertEqual(res["preserved_servers"], ["other"])
        text = cfg.read_text(encoding="utf-8")
        self.assertIn("# Global Codex settings", text)
        self.assertIn("# slow startup allowed", text)
        parsed = tomllib.loads(text)
        self.assertEqual(parsed["model"], "o3")
        self.assertEqual(parsed["mcp_servers"]["other"], {"command": "other-mcp", "args": ["--flag"]})
        entry = parsed["mcp_servers"]["scidrawing"]
        self.assertEqual(entry["startup_timeout_sec"], 45)
        self.assertIs(entry["enabled"], True)
        self.assertIn("--workspace", entry["args"])
        self.assertIn(str(ws.resolve()), entry["args"])
        self.assertNotIn("/old/workspace", entry["args"])

        # Hygiene 6: NaN float values in preserved keys & missing tomllib fail cleanly
        import math
        import sci_fig.setup_mcp as setup_mcp_mod

        nan_cfg = self.root / "codex_nan.toml"
        nan_cfg.write_text(
            'threshold = nan\n'
            '[mcp_servers.scidrawing]\n'
            'custom_nan = nan\n'
            'command = "old"\n'
            'args = []\n',
            encoding="utf-8",
        )
        nan_res = setup_mcp_client(client="codex", workspace=ws, profile="core", config_path=nan_cfg, write=True)
        self.assertTrue(nan_res["written"], nan_res)
        nan_parsed = tomllib.loads(nan_cfg.read_text(encoding="utf-8"))
        self.assertTrue(math.isnan(nan_parsed["threshold"]))
        self.assertTrue(math.isnan(nan_parsed["mcp_servers"]["scidrawing"]["custom_nan"]))

        with mock.patch.object(setup_mcp_mod, "tomllib", None):
            with self.assertRaisesRegex(ValueError, "tomllib"):
                setup_mcp_client(client="codex", workspace=ws, profile="core", config_path=nan_cfg, write=True)
            with self.assertRaises(RuntimeError):
                setup_mcp_mod._update_toml_section_body(['command = "old"'], "scidrawing-mcp", [])


if __name__ == "__main__":
    unittest.main()
