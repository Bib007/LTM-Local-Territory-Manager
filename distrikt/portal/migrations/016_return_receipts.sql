CREATE TABLE c18_return_receipts (
    account_id TEXT NOT NULL,
    epoch_id TEXT NOT NULL,
    request_id TEXT NOT NULL,
    operation_id TEXT NOT NULL,
    idempotency_key TEXT NOT NULL,
    payload_sha256 TEXT NOT NULL CHECK(length(payload_sha256)=64),
    loan_id TEXT NOT NULL UNIQUE REFERENCES c64_loans(loan_id),
    return_event_id TEXT NOT NULL UNIQUE REFERENCES events(event_id),
    PRIMARY KEY(account_id,epoch_id,request_id),
    UNIQUE(account_id,epoch_id,operation_id),
    UNIQUE(account_id,epoch_id,idempotency_key)
) STRICT;
CREATE TABLE c18_emergency_stop (
    singleton INTEGER PRIMARY KEY CHECK(singleton=1),
    command_id TEXT NOT NULL UNIQUE,
    actor_account_id TEXT NOT NULL REFERENCES accounts(account_id),
    actor_auth_revision INTEGER NOT NULL CHECK(actor_auth_revision>0),
    installation_id TEXT NOT NULL,
    epoch_id TEXT NOT NULL
) STRICT;
