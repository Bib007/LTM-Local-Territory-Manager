"""A05 v2 closed schemas, with immutable v1 fixtures as compatibility controls."""
import copy
import hashlib
import json
from pathlib import Path
import unittest

import rfc8785
from jsonschema import Draft202012Validator, FormatChecker
from referencing import Registry, Resource

ROOT = Path(__file__).resolve().parents[2] / "shared/contracts"


def validators(version):
    events, messages = [json.loads((ROOT / version / filename).read_text())
                        for filename in ("events.schema.json", "messages.schema.json")]
    registry = Registry().with_resources((s["$id"], Resource.from_contents(s))
                                         for s in (events, messages))
    for schema in (events, messages):
        Draft202012Validator.check_schema(schema)
    return (Draft202012Validator(events, registry=registry, format_checker=FormatChecker()),
            Draft202012Validator({"$ref": messages["$id"] + "#/$defs/event"},
                                 registry=registry, format_checker=FormatChecker()))


class ReturnDateContractTests(unittest.TestCase):
    def test_exact_v2_schema_and_v1_compatibility(self):
        v1, e1 = validators("v1")
        v2, e2 = validators("v2")
        original = json.loads((ROOT / "v1/examples.json").read_text())
        fixtures = json.loads((ROOT / "v2/examples.json").read_text())["positive_event_payloads"]
        envelope = original["positive_transport"]
        for row in fixtures:
            self.assertTrue(v2.is_valid(row))
            self.assertFalse(v1.is_valid(row))
            event = dict(envelope, **row)
            event.update(contract_version="2.0.0",
                         payload_sha256=hashlib.sha256(rfc8785.dumps(row["payload"])).hexdigest())
            self.assertTrue(e2.is_valid(event))
            self.assertFalse(e1.is_valid(event))
            for invalid in (None, "2026-02-30", "2026-09-01T00:00:00Z"):
                self.assertFalse(v2.is_valid(dict(row,payload=dict(row["payload"],return_date=invalid))))
            missing = copy.deepcopy(row)
            missing["payload"].pop("return_date")
            self.assertFalse(v2.is_valid(missing))
        for row in original["positive_event_payloads"]:
            self.assertTrue(v1.is_valid(row))
            if row["event_type"] != "digital.return":
                self.assertTrue(v2.is_valid(row))
            else:
                self.assertFalse(v2.is_valid(row))
        for invalid in original["negative_event_payloads"]:
            row=copy.deepcopy(invalid["data"])
            if row.get("event_type") == "digital.return":
                row["payload"]["return_date"]="2026-09-01"
            self.assertFalse(v2.is_valid(row),invalid["name"])
        self.assertTrue(e1.is_valid(envelope))
        self.assertFalse(e2.is_valid(envelope))


if __name__ == "__main__":
    unittest.main()
