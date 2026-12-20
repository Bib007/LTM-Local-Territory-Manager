CREATE TABLE c15_codes (
    account_id TEXT PRIMARY KEY NOT NULL REFERENCES accounts(account_id),
    operation TEXT NOT NULL CHECK(operation IN ('auth.invitation.verify','auth.recover')),
    handle_hash BLOB UNIQUE NOT NULL CHECK(length(handle_hash)=32),
    verifier BLOB NOT NULL CHECK(length(verifier)=32),
    issued INTEGER NOT NULL,
    expires INTEGER NOT NULL CHECK(expires>issued AND expires<=issued+300)
) STRICT;
CREATE TABLE c15_attempts (
    request_mac TEXT PRIMARY KEY NOT NULL CHECK(length(request_mac)=64),
    source_mac BLOB NOT NULL CHECK(length(source_mac)=32),
    account_id TEXT REFERENCES accounts(account_id),
    attempted INTEGER NOT NULL CHECK(attempted>0)
) STRICT;
