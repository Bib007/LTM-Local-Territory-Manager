CREATE TABLE c64_reservations (
    card_id TEXT NOT NULL,
    generation INTEGER NOT NULL CHECK(generation>0),
    handover_id TEXT NOT NULL,
    card_revision INTEGER,
    projection_revision INTEGER,
    state TEXT NOT NULL CHECK(state IN ('digital_ready','digital_issued','digital_return_pending','ownership_unresolved','in_box')),
    PRIMARY KEY(card_id,generation),
    CHECK((card_revision IS NULL AND projection_revision IS NULL AND state IN ('ownership_unresolved','in_box'))
        OR (card_revision IS NOT NULL AND projection_revision IS NOT NULL AND card_revision>0 AND projection_revision>0))
) STRICT;
CREATE TABLE c64_loans (
    loan_id TEXT PRIMARY KEY,
    card_id TEXT NOT NULL REFERENCES cards(card_id),
    generation INTEGER NOT NULL,
    account_id TEXT NOT NULL,
    publisher_id TEXT NOT NULL,
    auth_revision INTEGER NOT NULL CHECK(auth_revision>0),
    loan_revision INTEGER NOT NULL CHECK(loan_revision>0),
    cycle_revision INTEGER NOT NULL CHECK(cycle_revision>0),
    issued_date TEXT NOT NULL,
    cycle_start TEXT NOT NULL,
    active INTEGER NOT NULL CHECK(active IN (0,1)),
    return_event_id TEXT REFERENCES events(event_id),
    FOREIGN KEY(card_id,generation) REFERENCES c64_reservations(card_id,generation),
    FOREIGN KEY(account_id,publisher_id) REFERENCES accounts(account_id,publisher_id),
    UNIQUE(card_id,generation),
    CHECK((active=1 AND return_event_id IS NULL) OR (active=0 AND return_event_id IS NOT NULL))
) STRICT;
CREATE UNIQUE INDEX c64_one_active_loan ON c64_loans(card_id) WHERE active=1;
CREATE TABLE c64_receipts (
    account_id TEXT NOT NULL,
    epoch_id TEXT NOT NULL,
    request_id TEXT NOT NULL,
    operation_id TEXT NOT NULL,
    idempotency_key TEXT NOT NULL,
    payload_sha256 TEXT NOT NULL,
    loan_id TEXT NOT NULL UNIQUE REFERENCES c64_loans(loan_id),
    PRIMARY KEY(account_id,epoch_id,request_id),
    UNIQUE(account_id,epoch_id,operation_id),
    UNIQUE(account_id,epoch_id,idempotency_key)
) STRICT;
CREATE TABLE c64_stream (
    singleton INTEGER PRIMARY KEY CHECK(singleton=1),
    installation_id TEXT NOT NULL,
    peer_id TEXT NOT NULL,
    epoch_id TEXT NOT NULL,
    stream_id TEXT NOT NULL
) STRICT;
CREATE TABLE c64_outbox (
    event_id TEXT PRIMARY KEY REFERENCES events(event_id),
    envelope BLOB NOT NULL
) STRICT;
CREATE TABLE c64_commands (
    request_id TEXT PRIMARY KEY,
    operation_id TEXT NOT NULL UNIQUE,
    event_id TEXT NOT NULL UNIQUE,
    payload_sha256 TEXT NOT NULL
) STRICT;
CREATE TABLE c64_closures (
    card_id TEXT NOT NULL,
    generation INTEGER NOT NULL,
    proof_event_id TEXT NOT NULL UNIQUE REFERENCES events(event_id),
    proof_kind TEXT NOT NULL CHECK(proof_kind IN ('surrender','unused_fence')),
    surrender_ack BLOB,
    release_event_id TEXT UNIQUE,
    FOREIGN KEY(card_id,generation) REFERENCES c64_reservations(card_id,generation),
    PRIMARY KEY(card_id,generation),
    CHECK((proof_kind='surrender' AND surrender_ack IS NOT NULL) OR
          (proof_kind='unused_fence' AND surrender_ack IS NULL))
) STRICT;
