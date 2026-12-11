CREATE TABLE b62_nonces (
    nonce_hash TEXT PRIMARY KEY NOT NULL CHECK(length(nonce_hash)=64),
    expires_at INTEGER NOT NULL CHECK(expires_at>0)
) STRICT;
CREATE TABLE b62_auth_requests (
    request_hash TEXT PRIMARY KEY NOT NULL CHECK(length(request_hash)=64),
    operation_hash TEXT UNIQUE NOT NULL CHECK(length(operation_hash)=64)
) STRICT;
CREATE TABLE b62_domain_requests (
    request_hash TEXT PRIMARY KEY NOT NULL CHECK(length(request_hash)=64),
    operation_hash TEXT UNIQUE NOT NULL CHECK(length(operation_hash)=64),
    idempotency_hash TEXT UNIQUE CHECK(idempotency_hash IS NULL OR length(idempotency_hash)=64),
    fingerprint TEXT NOT NULL CHECK(length(fingerprint)=64)
) STRICT;
