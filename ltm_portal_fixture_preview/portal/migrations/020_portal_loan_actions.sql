CREATE TABLE d22_action_receipts (
    request_id TEXT PRIMARY KEY NOT NULL,
    operation_id TEXT NOT NULL UNIQUE,
    account_id TEXT NOT NULL REFERENCES accounts(account_id),
    epoch_id TEXT NOT NULL,
    idempotency_key TEXT NOT NULL,
    payload_sha256 TEXT NOT NULL CHECK(length(payload_sha256)=64),
    loan_id TEXT NOT NULL REFERENCES assignments(loan_id),
    kind TEXT NOT NULL CHECK(kind IN ('digital.retain','physical.retain.request')),
    event_id TEXT NOT NULL UNIQUE REFERENCES events(event_id),
    loan_revision INTEGER NOT NULL CHECK(loan_revision>0),
    cycle_revision INTEGER NOT NULL CHECK(cycle_revision>0),
    UNIQUE(account_id,epoch_id,idempotency_key),
    UNIQUE(kind,loan_id,loan_revision,cycle_revision)
) STRICT;
