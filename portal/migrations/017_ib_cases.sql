CREATE TABLE c65_events (
    event_id TEXT PRIMARY KEY NOT NULL CHECK(length(event_id)=36 AND event_id=lower(event_id)),
    contract_version TEXT NOT NULL CHECK(contract_version='1.0.0'),
    installation_id TEXT NOT NULL,
    peer_id TEXT NOT NULL,
    security_epoch_id TEXT NOT NULL,
    operation_id TEXT NOT NULL,
    request_id TEXT NOT NULL,
    occurred_at TEXT NOT NULL,
    stream_id TEXT NOT NULL,
    stream_sequence INTEGER NOT NULL CHECK(stream_sequence>0),
    event_type TEXT NOT NULL CHECK(event_type IN ('ib.address.report','ib.note.request','ib.delete.request','ib.date.request','ib.case.result')),
    payload_sha256 TEXT NOT NULL CHECK(length(payload_sha256)=64 AND payload_sha256 NOT GLOB '*[^0-9a-f]*'),
    UNIQUE(installation_id,peer_id,security_epoch_id,stream_id,stream_sequence)
) STRICT;
-- A05 §1: D result identities are unique within the inbound peer/epoch.
-- P requests may legitimately be correlated by the same identifiers in the
-- reverse direction; do not make these indexes global across directions.
CREATE UNIQUE INDEX c65_result_request ON c65_events
    (installation_id,peer_id,security_epoch_id,request_id) WHERE event_type='ib.case.result';
CREATE UNIQUE INDEX c65_result_operation ON c65_events
    (installation_id,peer_id,security_epoch_id,operation_id) WHERE event_type='ib.case.result';
CREATE TABLE c65_outbox (
    event_id TEXT PRIMARY KEY NOT NULL REFERENCES c65_events(event_id),
    envelope BLOB NOT NULL CHECK(length(envelope)>0 AND length(envelope)<=8388608)
) STRICT;
CREATE TABLE c65_inbound_receipts (
    event_id TEXT PRIMARY KEY NOT NULL REFERENCES c65_events(event_id),
    envelope_sha256 TEXT NOT NULL CHECK(length(envelope_sha256)=64 AND envelope_sha256 NOT GLOB '*[^0-9a-f]*')
) STRICT;
CREATE TABLE c65_projection_ib (
    card_id TEXT PRIMARY KEY NOT NULL REFERENCES c17_material(card_id) ON DELETE CASCADE,
    projection_revision INTEGER NOT NULL CHECK(projection_revision>0),
    generation INTEGER NOT NULL CHECK(generation>0),
    extras BLOB NOT NULL CHECK(length(extras)>0 AND length(extras)<=8388608)
) STRICT;
CREATE TABLE c65_cases (
    case_id TEXT PRIMARY KEY NOT NULL,
    card_id TEXT NOT NULL REFERENCES cards(card_id),
    loan_id TEXT NOT NULL REFERENCES c64_loans(loan_id),
    generation INTEGER NOT NULL CHECK(generation>0),
    projection_revision INTEGER NOT NULL CHECK(projection_revision>0),
    account_id TEXT NOT NULL,
    epoch_id TEXT NOT NULL,
    auth_revision INTEGER NOT NULL CHECK(auth_revision>0),
    request_id TEXT NOT NULL,
    operation_id TEXT NOT NULL,
    idempotency_key TEXT NOT NULL,
    payload_sha256 TEXT NOT NULL CHECK(length(payload_sha256)=64),
    event_id TEXT NOT NULL UNIQUE REFERENCES c65_events(event_id),
    kind TEXT NOT NULL CHECK(kind IN ('ib.address.report','ib.note.request','ib.delete.request','ib.date.request')),
    ib_id TEXT,
    address_id TEXT,
    expected_ib_revision INTEGER CHECK(expected_ib_revision>0),
    note_sha256 TEXT CHECK(length(note_sha256)=64),
    case_revision INTEGER NOT NULL CHECK(case_revision>0),
    status TEXT NOT NULL CHECK(status IN ('pending_desktop','pending_admin','approved','rejected','conflict','new_in_desktop')),
    UNIQUE(account_id,epoch_id,request_id),
    UNIQUE(account_id,epoch_id,operation_id),
    UNIQUE(account_id,epoch_id,idempotency_key),
    CHECK((kind='ib.address.report' AND ib_id IS NOT NULL AND address_id IS NOT NULL
           AND expected_ib_revision IS NULL AND note_sha256 IS NULL
           AND status IN ('pending_desktop','rejected','conflict','new_in_desktop'))
       OR (kind='ib.note.request' AND address_id IS NULL AND expected_ib_revision IS NULL
           AND note_sha256 IS NOT NULL AND status<>'pending_desktop')
       OR (kind IN ('ib.delete.request','ib.date.request') AND ib_id IS NOT NULL
           AND address_id IS NULL AND expected_ib_revision IS NOT NULL AND note_sha256 IS NULL
           AND status IN ('pending_admin','approved','rejected','conflict'))),
    FOREIGN KEY(card_id,generation) REFERENCES c64_reservations(card_id,generation)
) STRICT;
CREATE INDEX c65_cases_card ON c65_cases(card_id,generation,projection_revision);
CREATE UNIQUE INDEX c65_pending_address ON c65_cases(card_id,address_id)
    WHERE kind='ib.address.report' AND status='pending_desktop';
CREATE UNIQUE INDEX c65_pending_note ON c65_cases(card_id,note_sha256)
    WHERE kind='ib.note.request' AND status='pending_admin';
CREATE UNIQUE INDEX c65_pending_target ON c65_cases(card_id,ib_id)
    WHERE kind IN ('ib.delete.request','ib.date.request') AND status='pending_admin';
CREATE TABLE c65_results (
    case_id TEXT NOT NULL REFERENCES c65_cases(case_id),
    case_revision INTEGER NOT NULL CHECK(case_revision>1),
    event_id TEXT NOT NULL UNIQUE REFERENCES c65_events(event_id) DEFERRABLE INITIALLY DEFERRED,
    status TEXT NOT NULL CHECK(status IN ('pending_admin','approved','rejected','conflict','new_in_desktop')),
    ib_id TEXT,
    PRIMARY KEY(case_id,case_revision)
) STRICT;
