CREATE TABLE d21_state (
    singleton INTEGER PRIMARY KEY CHECK(singleton=1),
    desktop_id TEXT NOT NULL, portal_id TEXT NOT NULL, epoch_id TEXT NOT NULL,
    desktop_stream TEXT NOT NULL, portal_stream TEXT NOT NULL,
    watermark INTEGER NOT NULL CHECK(watermark>=0),
    revision INTEGER NOT NULL CHECK(revision>0), commit_id TEXT NOT NULL,
    journal_head TEXT NOT NULL, witness_key_sha256 TEXT NOT NULL
) STRICT;
CREATE TABLE d21_batches (
    first_sequence INTEGER NOT NULL CHECK(first_sequence>0),
    last_sequence INTEGER NOT NULL CHECK(last_sequence>=first_sequence),
    batch_sha256 TEXT NOT NULL, commit_id TEXT NOT NULL UNIQUE,
    ack BLOB NOT NULL,
    PRIMARY KEY(first_sequence,last_sequence)
) STRICT;
CREATE TABLE d21_inbox (
    sequence INTEGER PRIMARY KEY CHECK(sequence>0),
    event_id TEXT NOT NULL UNIQUE REFERENCES events(event_id),
    envelope_sha256 TEXT NOT NULL,
    commit_id TEXT NOT NULL REFERENCES d21_batches(commit_id)
) STRICT;
CREATE TABLE d21_operations (
    operation_id TEXT PRIMARY KEY, request_id TEXT NOT NULL UNIQUE,
    last_sequence INTEGER NOT NULL CHECK(last_sequence>0)
) STRICT;
CREATE TABLE d21_freezes (
    card_id TEXT PRIMARY KEY, generation INTEGER NOT NULL CHECK(generation>0),
    handover_id TEXT NOT NULL UNIQUE, card_revision INTEGER NOT NULL CHECK(card_revision>0),
    event_id TEXT NOT NULL UNIQUE REFERENCES events(event_id),
    operation_id TEXT NOT NULL, request_id TEXT NOT NULL,
    projection_event_id TEXT UNIQUE REFERENCES events(event_id),
    projection_revision INTEGER,
    grant_event_id TEXT UNIQUE REFERENCES events(event_id)
) STRICT;
CREATE TABLE d21_requests (
    request_id TEXT PRIMARY KEY, operation_id TEXT NOT NULL UNIQUE,
    idempotency_key TEXT NOT NULL UNIQUE, envelope_sha256 TEXT NOT NULL,
    response BLOB NOT NULL
) STRICT;
