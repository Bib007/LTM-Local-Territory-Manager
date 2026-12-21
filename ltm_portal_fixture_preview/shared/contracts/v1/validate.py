"""Synthetic v1 contract checks; run with Python and jsonschema[format]."""
import base64
import copy
import hashlib
import json
from pathlib import Path

from jsonschema import Draft202012Validator, FormatChecker
from referencing import Registry, Resource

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
schemas = {schema["$id"]: schema for schema in (E, M)}
registry = Registry().with_resources((uri, Resource.from_contents(schema)) for uri, schema in schemas.items())
for schema in schemas.values():
    Draft202012Validator.check_schema(schema)
    for pointer in refs(schema):
        uri, fragment = pointer.split("#", 1)
        target = schemas[uri] if uri else schema
        assert fragment.startswith("/"), pointer
        for part in fragment[1:].split("/"):
            part = part.replace("~1", "/").replace("~0", "~")
            target = target[int(part)] if isinstance(target, list) else target[part]
        reference_count += 1

ve = Draft202012Validator(E, format_checker=FormatChecker(), registry=registry)
vm = Draft202012Validator(M, format_checker=FormatChecker(), registry=registry)
vs = vm.evolve(schema={"$ref": M["$id"] + "#/$defs/syncResponse"})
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
request = copy.deepcopy(X["positive_sync"][0])
batch = {key: t[key] for key in ("contract_version", "installation_id", "peer_id", "security_epoch_id", "stream_id")}
batch.update(from_sequence=1, to_sequence=1, events=[t])
jose = {"profile": "jose-poc-v1", "contract_version": "1.0.0", "protected_jwe": "synthetic-container-only", "key_id": "synthetic", "request_id": uid}
for row in (request, batch, jose, r | {"status": "pending"}):
    check(vm, row)
    check(vm, dict(row, contract_version="2.0.0"), False)
check(vm, dict(request, expected_revision=0), False)
check(vm, dict(batch, events=[]), False)
check(vm, dict(batch, events=[t] * 101), False)
check(vm, dict(jose, profile="unknown"), False)
# Every event is validated as both a payload and a full transport envelope.
for row in X["positive_event_payloads"] + [v["data"] for v in X["positive_event_variants"]]:
    check(vm, dict(t, **row))
for row in X["positive_event_variants"]:
    check(ve, row["data"])
for row in X["negative_event_payloads"]:
    check(vm, dict(t, **row["data"]), False)
for row in X["positive_sync"]:
    check(vm, row)
    if "status" in row:
        check(vs, row)
for row in X["negative_sync"]:
    check(vm, row["data"], False)
check(vs, r | {"status": "pending"}, False)  # generic response cannot satisfy sync
check(vm, dict(t, payload={}), False)

# Contract-level relation checks on fixtures only; not a runtime mutation/auth/guard implementation.
relations = 0


def relation(ok):
    global relations
    assert ok
    relations += 1


def fixture_hash(value):
    # ASCII/integers only in these fixtures, not a general JCS implementation.
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def batch_ok(batch, allowed):
    events = batch["events"]
    return ([e["stream_sequence"] for e in events] == list(range(batch["from_sequence"], batch["to_sequence"] + 1))
            and all(all(e[k] == batch[k] for k in ("installation_id", "peer_id", "security_epoch_id", "stream_id", "contract_version"))
                    and e["event_type"] in allowed and fixture_hash(e["payload"]) == e["payload_sha256"] for e in events))


def ack_ok(ack, stream, epoch, sent, previous, previous_commit=None):
    return (ack["stream_id"] == stream and ack["security_epoch_id"] == epoch
            and previous <= ack["contiguous_sequence"] == ack["committed_watermark"] <= sent
            and (previous_commit is None or ack["contiguous_sequence"] != previous or ack["commit_id"] == previous_commit))


for row in X["positive_sync"]:
    if "body" in row:
        relation(fixture_hash(row["body"]) == row["payload_sha256"])
exchange = X["positive_sync"][1]
exchange_result = X["positive_sync"][6]["result"]
db = exchange["body"]["batch"]
pb = exchange_result["batch"]
relation(batch_ok(db, {"reservation.grant"}))
relation(batch_ok(pb, {"digital.return"}))
relation(not batch_ok(dict(db, to_sequence=2), {"reservation.grant"}))
relation(not batch_ok(db, {"digital.return"}))
relation(not batch_ok(dict(db, events=[dict(t, peer_id=uid)]), {"reservation.grant"}))
relation(not batch_ok(dict(db, events=[dict(t, payload_sha256="0" * 64)]), {"reservation.grant"}))
ack = exchange_result["ack"]
relation(ack_ok(ack, db["stream_id"], db["security_epoch_id"], 1, 0))
relation(ack_ok(ack, db["stream_id"], db["security_epoch_id"], 1, 1, ack["commit_id"]))
relation(not ack_ok(dict(ack, commit_id=uid), db["stream_id"], db["security_epoch_id"], 1, 1, ack["commit_id"]))
relation(not ack_ok(dict(ack, contiguous_sequence=2), db["stream_id"], db["security_epoch_id"], 2, 0))
relation(not ack_ok(dict(ack, contiguous_sequence=2, committed_watermark=2), db["stream_id"], db["security_epoch_id"], 1, 0))
relation(not ack_ok(ack, pb["stream_id"], db["security_epoch_id"], 1, 0))
relation(not ack_ok(ack, db["stream_id"], uid, 1, 0))
relation(not ack_ok(ack, db["stream_id"], db["security_epoch_id"], 2, 2))
for kind in ("card.projection.upsert", "physical.loan.project"):
    a = pos[kind]["payload"]["card"]["s12_front"]
    data = base64.b64decode(a["content_b64"], validate=True)
    relation(len(data) == a["byte_length"] and hashlib.sha256(data).hexdigest() == a["content_sha256"])
projection = pos["physical.loan.project"]["payload"]
invalidation = pos["projection.invalidate"]["payload"]


def invalidation_matches(projection, invalidation):
    return (all(projection[k] == invalidation[k] for k in ("card_id", "scope", "loan_id", "account_id"))
            and projection["projection_revision"] == invalidation["previous_projection_revision"] < invalidation["projection_revision"])


relation(invalidation_matches(projection, invalidation))
relation(not invalidation_matches(dict(projection, loan_id=uid), invalidation))
relation(not invalidation_matches(dict(projection, projection_revision=2), invalidation))
relation(not invalidation_matches(projection, dict(invalidation, projection_revision=1)))
relation(not invalidation_matches(dict(projection, account_id=uid), invalidation))
# Ensure full D/P direction coverage and exact grant-to-projection linkage.
directions = [set(M["$defs"][name]["allOf"][1]["properties"]["events"]["items"]["properties"]["event_type"]["enum"]) for name in ("desktopBatch", "portalBatch")]
relation(directions[0].isdisjoint(directions[1]) and directions[0] | directions[1] == set(pos))
grant = pos["reservation.grant"]["payload"]
digital = pos["card.projection.upsert"]["payload"]


def grant_matches(grant, projection):
    return (projection["scope"] == "digital_reservation"
            and all(grant[k] == projection[k] for k in ("card_id", "generation", "handover_id", "card_revision", "projection_revision")))


relation(grant_matches(grant, digital))
relation(not grant_matches(dict(grant, generation=2), digital))
relation(not grant_matches(dict(grant, projection_revision=2), digital))
relation(not grant_matches(grant, projection))
print(f"PASS: 2 meta-schemas, {reference_count} refs, {len(pos)} event types, {count} validation cases, {relations} fixture relation checks")
