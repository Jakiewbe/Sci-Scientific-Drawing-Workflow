"""Exercise an actual Cycles warm edit and cache hit, without timing assertions."""
import tempfile
import unittest
from pathlib import Path

from sci_fig.backends.render_engines import shutdown_persistent_workers
from sci_fig.modeling import build_asset
from PIL import Image


class PreviewTests(unittest.TestCase):
    def test_preview_reuses_geometry_and_pixels(self):
        self.addCleanup(shutdown_persistent_workers)
        source = Path(__file__).resolve().parents[1]/"examples/showcase_v3/03_shell.yaml"
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp)
            first = build_asset(source, out)
            self.assertEqual(first["rendered_groups"], ["scene"])
            with Image.open(out/"asset.png") as im:
                self.assertEqual(im.size, (512, 512))
                self.assertEqual(im.mode, "RGBA")
                self.assertEqual(im.getchannel("A").getextrema(), (0,255))
            second = build_asset(source, out, changes=["azimuth=31"])
            self.assertEqual(second["geometry_cached_groups"], ["scene"])
            third = build_asset(source, out, changes=["azimuth=31"])
            self.assertEqual(third["cached_groups"], ["scene"])
            self.assertFalse(third["rendered_groups"])


if __name__ == "__main__":
    unittest.main()
