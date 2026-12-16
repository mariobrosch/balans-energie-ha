"""Check the frontend assets shipped with the integration."""
import json
from pathlib import Path
import struct
import unittest

COMPONENT = Path(__file__).resolve().parents[1] / "custom_components" / "balans_energie"


class IconTests(unittest.TestCase):
    def test_icon_coverage(self):
        icons = json.loads((COMPONENT / "icons.json").read_text())["entity"]
        for file in ("strings.json", "translations/nl.json", "translations/en.json"):
            names = json.loads((COMPONENT / file).read_text())["entity"]
            for platform in ("sensor", "binary_sensor"):
                self.assertEqual(set(icons[platform]), set(names[platform]))
                for icon in icons[platform].values():
                    self.assertTrue(icon["default"].startswith("mdi:"))

    def test_brand_sizes(self):
        for name, size in (("icon.png", 256), ("icon@2x.png", 512)):
            data = (COMPONENT / "brand" / name).read_bytes()
            self.assertEqual(data[:8], b"\x89PNG\r\n\x1a\n")
            self.assertEqual(struct.unpack(">II", data[16:24]), (size, size))
