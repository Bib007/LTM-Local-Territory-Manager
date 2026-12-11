"""Synthetic v1 contract checks; run with Python and jsonschema[format]."""
import copy
import hashlib
import json
from pathlib import Path

from jsonschema import Draft202012Validator, FormatChecker

ROOT = Path(__file__).resolve().parent
E, M, X = (json.loads((ROOT / name).read_text(encoding="utf-8")) for name in (
    "events.schema.json", "messages.schema.json", "examples.json"))


def refs(node):
    if isinstance(node, dict):
        if "$ref" in node:
            yield node["$ref"]
        for value in node.values():
            yield from refs(value)
    elif isinstance(node, list):
        for value in node:
            yield from refs(value)


reference_count = 0
for schema in (E, M):
    Draft202012Validator.check_schema(schema)
    for ref in refs(schema):
        assert ref.startswith("#/"), ref
        target = schema
        for part in ref[2:].split("/"):
            target = target[part.replace("~1", "/").replace("~0", "~")]
        reference_count += 1

ve = Draft202012Validator(E, format_checker=FormatChecker())
vm = Draft202012Validator(M, format_checker=FormatChecker())
count = 0


def check(validator, data, expected=True):
    global count
    assert validator.is_valid(data) == expected, (expected, data)
    count += 1


pos = {row["event_type"]: row for row in X["positive_event_payloads"]}
assert set(pos) == {row["properties"]["event_type"]["const"] for row in E["oneOf"]}
assert set(pos) == set(M["$defs"]["event"]["properties"]["event_type"]["enum"])
assert len(pos) == len(X["positive_event_payloads"])
for row in pos.values():
    check(ve, row)
for row in X["negative_event_payloads"]:
    check(ve, row["data"], False)

t = X["positive_transport"]
check(vm, t)
check(ve, {"event_type": t["event_type"], "payload": t["payload"]})
# This simple fixture has only ASCII keys/strings, booleans and integers;
# sorted compact JSON is equivalent to JCS here, not a general JCS implementation.
assert hashlib.sha256(json.dumps(t["payload"], sort_keys=True, separators=(",", ":")).encode()).hexdigest() == t["payload_sha256"]
uid = t["event_id"]
for kind, patch, expected in (
    ("digital.return", {"complete": True, "completion_id": uid, "completion_date": "2026-12-11"}, True),
    ("digital.return", {"completion_date": "2026-12-11"}, False),
    ("physical.retain.result", {"status": "committed", "reason_code": "none", "committed_loan_revision": 2, "committed_cycle_revision": 2, "completion_id": uid}, True),
    ("physical.retain.result", {"reason_code": "none"}, False),
    ("physical.retain.result", {"completion_id": uid}, False),
    ("ib.case.result", {"status": "new_in_desktop"}, True),
    ("digital.claim", {"cycle_date": "2026-02-30"}, False),
):
    row = copy.deepcopy(pos[kind])
    row["payload"].update(patch)
    check(ve, row, expected)
for key, value in (
    ("contract_version", "2.0.0"), ("contract_version", "1.0.1"),
    ("stream_sequence", 0), ("card_revision", 0), ("loan_revision", -1),
    ("auth_revision", 1.5), ("cycle_revision", 0), ("generation", 0),
    ("installation_id", "BAD"), ("installation_id", "AAAAAAAA-AAAA-4AAA-8AAA-AAAAAAAAAAAA"),
    ("occurred_at", "2026-12-11T13:00:00+01:00"),
):
    check(vm, dict(t, **{key: value}), False)

r = {key: t[key] for key in ("contract_version", "request_id", "operation_id")}
err = {"code": "CONFLICT", "message": "Conflict", "retryable": False, "correlation_id": uid}
for patch, expected in (
    ({"status": "committed"}, False),
    ({"status": "committed", "committed_at": t["occurred_at"], "result": {}}, True),
    ({"status": "rejected"}, False),
    ({"status": "rejected", "error": err}, True),
    ({"status": "pending"}, True),
    ({"status": "pending", "committed_at": t["occurred_at"]}, False),
    ({"status": "pending", "error": err}, False),
    ({"status": "rejected", "error": err, "committed_at": t["occurred_at"]}, False),
    ({"status": "committed", "committed_at": t["occurred_at"], "result": {}, "error": err}, False),
):
    check(vm, r | patch, expected)
request = {key: t[key] for key in ("contract_version", "installation_id", "peer_id", "security_epoch_id", "request_id", "operation_id", "occurred_at", "payload_sha256")}
request.update(endpoint="/v1/sync/hello", idempotency_key=uid, body={})
batch = {key: t[key] for key in ("contract_version", "installation_id", "peer_id", "security_epoch_id", "stream_id")}
batch.update(from_sequence=1, to_sequence=1, events=[t], ack={"stream_id": t["stream_id"], "security_epoch_id": t["security_epoch_id"], "contiguous_sequence": 0, "committed_watermark": 0, "commit_id": uid})
jose = {"profile": "jose-poc-v1", "contract_version": "1.0.0", "protected_jwe": "synthetic-container-only", "key_id": "synthetic", "request_id": uid}
for row in (request, batch, jose, r | {"status": "pending"}):
    check(vm, row)
    check(vm, dict(row, contract_version="2.0.0"), False)
check(vm, dict(request, expected_revision=0), False)
check(vm, dict(batch, events=[]), False)
check(vm, dict(batch, events=[t] * 101), False)
check(vm, dict(jose, profile="unknown"), False)
print(f"PASS: 2 meta-schemas, {reference_count} refs, {len(pos)} event types, {count} validation cases")
