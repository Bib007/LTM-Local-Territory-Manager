CREATE TABLE d24_physical_results (
    source_request_id TEXT PRIMARY KEY NOT NULL,
    source_payload_sha256 TEXT NOT NULL,
    event_id TEXT NOT NULL UNIQUE,
    envelope BLOB NOT NULL
) STRICT;
