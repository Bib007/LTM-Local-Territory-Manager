import io
import json
import sqlite3
import unittest
from contextlib import closing, redirect_stdout

from portal.access_policy import AccessDenied
from portal.haos_card_startup import _check_common_card_history


class CommonCardHistoryDiagnostics(unittest.TestCase):
    def probe(self, version, watermark, *, appending=False):
        log = io.StringIO()
        state = {"watermark": watermark, "portal_stream": "synthetic-private-value"}
        with closing(sqlite3.connect(":memory:")) as db, redirect_stdout(log):
            db.execute(f"PRAGMA user_version={version}")
            if version == 27 and watermark in (0, 1) and not appending:
                self.assertIsNone(_check_common_card_history(db,None,state,(0,1),appending=False))
            else:
                with self.assertRaises((AccessDenied, sqlite3.Error)):
                    _check_common_card_history(db,None,state,(4,) if appending else (0,1),appending=appending)
        return log.getvalue().strip()

    def test_existing_schema_and_history_failures_have_distinct_codes(self):
        for version, watermark, expected in ((26,0,"LTM-CARD-328"), (27,4,"LTM-CARD-329")):
            with self.subTest(version=version, watermark=watermark):
                code, payload = self.probe(version,watermark).split(" ",1)
                self.assertEqual(code,expected)
                self.assertEqual(set(json.loads(payload)),{"role","at","phase","result"})
                self.assertNotIn("synthetic-private-value",payload)

    def test_supported_first_offer_history_is_unchanged(self):
        self.assertEqual(self.probe(27,0),"")
        self.assertEqual(self.probe(27,1),"")

    def test_append_missing_receipt_is_not_admitted(self):
        from unittest.mock import patch
        with patch("portal.assignment_inbox.portal_outbox_high",return_value=0):
            self.assertTrue(self.probe(27,4,appending=True).startswith("LTM-CARD-330 "))
