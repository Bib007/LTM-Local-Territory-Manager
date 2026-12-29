CREATE TABLE c14_decisions (
    recovery_id TEXT PRIMARY KEY NOT NULL,
    admin_verification_id TEXT NOT NULL UNIQUE
) STRICT;
CREATE TABLE c14_grants (
    account_id TEXT PRIMARY KEY NOT NULL REFERENCES accounts(account_id),
    publisher_id TEXT NOT NULL,
    installation_id TEXT NOT NULL,
    epoch_id TEXT NOT NULL,
    expected_revision INTEGER NOT NULL CHECK(expected_revision>0),
    auth_revision INTEGER NOT NULL CHECK(auth_revision>expected_revision),
    recovery_id TEXT NOT NULL UNIQUE REFERENCES c14_decisions(recovery_id),
    purpose TEXT NOT NULL CHECK(purpose='passkey_recovery'),
    issued_at INTEGER NOT NULL,
    expires_at INTEGER NOT NULL CHECK(expires_at>issued_at AND expires_at<=issued_at+600),
    token_hash BLOB UNIQUE CHECK(length(token_hash)=32),
    redemption_hash TEXT CHECK(length(redemption_hash)=64),
    CHECK((token_hash IS NULL) <> (redemption_hash IS NULL))
) STRICT;
CREATE TABLE c14_attempts (
    account_id TEXT NOT NULL REFERENCES c14_grants(account_id),
    attempted_at INTEGER NOT NULL CHECK(attempted_at>0),
    request_hash TEXT NOT NULL CHECK(length(request_hash)=64),
    PRIMARY KEY(account_id,request_hash)
) STRICT;
