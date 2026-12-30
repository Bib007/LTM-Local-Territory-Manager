"""Keep the member action's lazy-load dependencies in both normal HAOS roles."""
import json
from pathlib import Path
import unittest


class CatalogPackageTests(unittest.TestCase):
    def test_acknowledged_catalog_lazy_action_dependency_is_mapped(self):
        root = Path(__file__).resolve().parents[2]
        for role, app in (("desktop", "distrikt"), ("portal", "ltm_portal_fixture_preview")):
            with self.subTest(role=role):
                manifest = root / "packaging" / "haos-beta1" / f"{role}.json"
                files = json.loads(manifest.read_text(encoding="utf-8"))["files"]
                for name in ("haos_offer_ack_browser", "haos_offer_action_trial", "haos_offer_action_successor"):
                    source = f"portal/{name}.py"
                    self.assertEqual(files.get(f"{app}/{source}"), source)
                    self.assertTrue((root / source).is_file())
