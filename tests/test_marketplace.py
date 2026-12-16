"""Check the files the Marketplace installs from the repository."""
import importlib.util
import json
from pathlib import Path
import tempfile
import shutil
import unittest

ROOT = Path(__file__).resolve().parents[1]
DOMAIN = "balans_energie"
COMPONENT = ROOT / "custom_components" / DOMAIN


class MarketplaceTests(unittest.TestCase):
    def test_metadata(self):
        repo = json.loads((ROOT / "hacs.json").read_text())
        manifest = json.loads((COMPONENT / "manifest.json").read_text())
        self.assertEqual(repo["name"], manifest["name"])
        self.assertEqual(manifest["domain"], DOMAIN)
        for key in ("documentation", "issue_tracker", "codeowners", "version"):
            self.assertTrue(manifest[key])
        self.assertTrue(manifest["issue_tracker"].startswith("https://"))

    @unittest.skipUnless(importlib.util.find_spec("homeassistant"), "Requires HA")
    def test_installed_component(self):
        from homeassistant.components.marketplace.repositories.integration import (
            _check_loadable_manifest, _validated_domain,
        )
        from homeassistant.components.marketplace.utils.validate import valid_version

        repo = json.loads((ROOT / "hacs.json").read_text())
        valid_version(repo["homeassistant"])
        with tempfile.TemporaryDirectory() as tmp:
            installed = Path(tmp) / "custom_components" / DOMAIN
            shutil.copytree(COMPONENT, installed, ignore=shutil.ignore_patterns("__pycache__"))
            _check_loadable_manifest(installed, _validated_domain(installed.name))
            for path in ("brand/icon.png", "frontend/balans-energie-card.js",
                         "translations/nl.json", "translations/en.json", "icons.json",
                         "__init__.py", "config_flow.py", "sensor.py", "binary_sensor.py",
                         "dashboard.py", "live.py", "prices.py", "services.yaml"):
                self.assertGreater((installed / path).stat().st_size, 0)
