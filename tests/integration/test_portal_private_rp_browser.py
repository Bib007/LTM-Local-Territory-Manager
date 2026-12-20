"""Input boundary checks for the fixed, test-only Chromium handoff."""
import json
import unittest

from portal_private_rp_browser import EXACT_ORIGIN, MAX_HANDOFF, parse_handoff
from scripts.ltm2_haos_portal_app import PROFILE


class HandoffTest(unittest.TestCase):
    def test_only_exact_fictional_origin_and_pinned_descriptor(self):
        value = {"profile": PROFILE, "url": EXACT_ORIGIN + "/#fixture-key=" + "a" * 64,
                 "invitation": "fictional invitation"}
        self.assertEqual(parse_handoff(json.dumps(value).encode()), (value["url"], value["invitation"]))
        for key, invalid in (("url", value["url"].replace(":9444", ":9445")),
                             ("url", value["url"].replace("https:", "http:")),
                             ("url", value["url"].replace("/#", "/?custom=1#")),
                             ("url", value["url"] + "x"),
                             ("profile", "production"),
                             ("invitation", "")):
            with self.subTest(key=key):
                with self.assertRaises(ValueError):
                    parse_handoff(json.dumps({**value, key: invalid}).encode())
        with self.assertRaises(ValueError):
            parse_handoff(b" " * (MAX_HANDOFF + 1))
