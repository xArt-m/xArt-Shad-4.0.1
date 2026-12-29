"""Dependency-free validation of the tracked Android/Flutter icon assets."""
import os
import struct
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


class AssetScenarios(unittest.TestCase):
    def test_icon_dimensions_and_rgba(self):
        expected = {
            "icon_master.png": 1024, "logo.png": 512,
            "adaptive_fg.png": 432, "adaptive_bg.png": 432,
        }
        for density, size in {"mdpi": 48, "hdpi": 72, "xhdpi": 96,
                              "xxhdpi": 144, "xxxhdpi": 192}.items():
            for name in ("ic_launcher.png", "ic_launcher_round.png"):
                expected["legacy/mipmap-%s/%s" % (density, name)] = size
        for relative, size in expected.items():
            path = os.path.join(ROOT, "assets", "icon", relative)
            with open(path, "rb") as f:
                header = f.read(33)
            self.assertEqual(header[:8], b"\x89PNG\r\n\x1a\n", relative)
            width, height, _bits, color = struct.unpack(">IIBB", header[16:26])
            self.assertEqual((width, height), (size, size), relative)
            self.assertEqual(color, 6, relative)  # RGBA, including adaptive alpha

    def test_patcher_uses_every_generated_legacy_density(self):
        path = os.path.join(ROOT, "tools", "patch_android.py")
        with open(path, encoding="utf-8") as f:
            source = f.read()
        for density in ("mdpi", "hdpi", "xhdpi", "xxhdpi", "xxxhdpi"):
            self.assertIn(density, source)
        self.assertIn("adaptive_fg.png", source)
        self.assertIn("adaptive_bg.png", source)


if __name__ == "__main__":
    unittest.main(verbosity=2)
