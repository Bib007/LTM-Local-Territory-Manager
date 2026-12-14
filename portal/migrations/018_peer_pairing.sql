CREATE TABLE d19_peer (
    singleton INTEGER PRIMARY KEY CHECK(singleton=1),
    desktop_id TEXT NOT NULL,
    portal_id TEXT NOT NULL,
    epoch_id TEXT NOT NULL,
    contract_version TEXT NOT NULL CHECK(contract_version='1.0.0')
) STRICT;
CREATE TABLE d19_credentials (
    credential_id TEXT PRIMARY KEY NOT NULL,
    desktop_pin TEXT NOT NULL,
    portal_pin TEXT NOT NULL,
    activated_at INTEGER NOT NULL,
    overlap_until INTEGER,
    revoked_at INTEGER,
    UNIQUE(desktop_pin,portal_pin)
) STRICT;
CREATE TABLE d19_admin_commands (
    nonce TEXT PRIMARY KEY NOT NULL
) STRICT;
CREATE TABLE d19_challenges (
    challenge_id TEXT PRIMARY KEY NOT NULL,
    desktop_id TEXT NOT NULL,
    portal_id TEXT NOT NULL,
    epoch_id TEXT NOT NULL,
    contract_version TEXT NOT NULL CHECK(contract_version='1.0.0'),
    desktop_pin TEXT NOT NULL,
    portal_pin TEXT NOT NULL,
    previous_id TEXT REFERENCES d19_credentials(credential_id),
    verifier BLOB NOT NULL CHECK(length(verifier)=32),
    expires_at INTEGER NOT NULL,
    attempts INTEGER NOT NULL DEFAULT 0 CHECK(attempts BETWEEN 0 AND 5),
    consumed INTEGER NOT NULL DEFAULT 0 CHECK(consumed IN (0,1))
) STRICT;
