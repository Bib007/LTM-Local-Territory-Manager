import base64
from copy import deepcopy
from hashlib import sha256
import json
import sqlite3
import unittest
from uuid import uuid4

from haos_card_projection import read_reviewed_front
from portal.access_policy import AccessDenied
from portal.haos_card_front import verify_front_only
from portal.s12_pdf import static_pdf, validate_asset


class NormalFrontTests(unittest.TestCase):
    def setUp(self):
        self.db = sqlite3.connect(":memory:")
        self.addCleanup(self.db.close)
        self.db.executescript("""
            ATTACH DATABASE ':memory:' AS cards;
            ATTACH DATABASE ':memory:' AS ib;
            CREATE TABLE cards.records(id,payload,deleted_at);
            CREATE TABLE ib.records(payload,deleted_at);
            CREATE TABLE d20_cards(local_id,ownership,card_revision);
        """)
        self.card_id = str(uuid4())
        self.db.execute("INSERT INTO main.d20_cards VALUES (?,'desktop',2)",(self.card_id,))
        self.db.execute("INSERT INTO cards.records VALUES (?,?,NULL)",(self.card_id,json.dumps({
            "id":self.card_id,"name":"Ærø (Nord)","number":"17",
            "geo_polygon":[[10.4,54.89],[10.5,54.89],[10.51,54.9],[10.4,54.89]],
            "geo_addresses":[{"road":"DO-NOT-INCLUDE-ADDRESS"}],"notes":"DO-NOT-INCLUDE-NOTES",
            "last_completed":"2026-09-10"
        })))

    def test_front_copies_only_approved_display_fields(self):
        detail = read_reviewed_front(self.db,self.card_id,revision=2)
        self.assertEqual(detail["base"]["name"],"Ærø (Nord)")
        self.assertEqual(detail["base"]["boundary_simplified"][0][0],[10.4,54.89])
        asset = verify_front_only(detail)
        pdf = base64.b64decode(asset["content_b64"])
        self.assertIn(b"AEroe  Nord",pdf)
        self.assertIn(b"2026-09-10",pdf)
        self.assertNotIn(b"DO-NOT-INCLUDE",pdf)
        self.assertNotIn("DO-NOT-INCLUDE",json.dumps(detail))

    def test_stale_card_and_existing_ib_are_denied(self):
        with self.assertRaises(AccessDenied):
            read_reviewed_front(self.db,self.card_id,revision=1)
        self.db.execute("INSERT INTO ib.records VALUES (?,NULL)",(json.dumps({"card_id":self.card_id}),))
        with self.assertRaises(AccessDenied):
            read_reviewed_front(self.db,self.card_id,revision=2)

    def test_a_valid_pdf_is_not_mistaken_for_the_approved_front(self):
        detail = read_reviewed_front(self.db,self.card_id,revision=2)
        injected = static_pdf(b"BT /F1 14 Tf 30 40 Td (Different contents) Tj ET\n")
        asset = dict(detail["s12_front"],content_b64=base64.b64encode(injected).decode("ascii"),
                     content_sha256=sha256(injected).hexdigest(),byte_length=len(injected))
        validate_asset(asset)
        with self.assertRaises(AccessDenied):
            verify_front_only(dict(detail,s12_front=asset))
        modified = deepcopy(detail)
        modified["base"]["boundary_simplified"][0][1][0] += .001
        with self.assertRaises(AccessDenied):
            verify_front_only(modified)
