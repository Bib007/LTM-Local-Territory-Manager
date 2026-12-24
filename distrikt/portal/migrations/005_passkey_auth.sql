CREATE TABLE b12_credentials (
    credential_id BLOB PRIMARY KEY NOT NULL CHECK(length(credential_id) BETWEEN 1 AND 1023),
    public_key BLOB NOT NULL CHECK(length(public_key) BETWEEN 1 AND 4096),
    sign_count INTEGER NOT NULL CHECK(sign_count BETWEEN 0 AND 4294967295),
    account_id TEXT NOT NULL REFERENCES accounts(account_id) ON DELETE RESTRICT,
    publisher_id TEXT NOT NULL,
    installation_id TEXT NOT NULL,
    epoch_id TEXT NOT NULL,
    revision INTEGER NOT NULL CHECK(revision>0),
    origin TEXT NOT NULL,
    rp_id TEXT NOT NULL,
    registration_binding_hash TEXT NOT NULL CHECK(length(registration_binding_hash)=64),
    revoked INTEGER NOT NULL DEFAULT 0 CHECK(revoked IN (0,1))
) STRICT;
CREATE INDEX b12_credential_account ON b12_credentials(account_id,revoked,revision);
CREATE TABLE b12_rate_state (
    singleton INTEGER PRIMARY KEY CHECK(singleton=1),
    last_utc_ms INTEGER NOT NULL,
    minute_window INTEGER NOT NULL,
    minute_count INTEGER NOT NULL CHECK(minute_count>=0),
    hour_window INTEGER NOT NULL,
    hour_count INTEGER NOT NULL CHECK(hour_count>=0)
) STRICT;
CREATE TABLE b12_rate_tokens (
    token_hash BLOB PRIMARY KEY NOT NULL CHECK(length(token_hash)=32),
    minute_window INTEGER NOT NULL,
    attempts INTEGER NOT NULL CHECK(attempts>0)
) STRICT;
