CREATE TABLE c16_source (
    singleton INTEGER PRIMARY KEY CHECK(singleton=1),
    peer_id TEXT NOT NULL,
    stream_id TEXT NOT NULL,
    last_sequence INTEGER NOT NULL CHECK(last_sequence>0)
) STRICT;
CREATE TABLE c16_receipts (
    event_id TEXT PRIMARY KEY REFERENCES events(event_id),
    envelope_sha256 TEXT NOT NULL
) STRICT;
CREATE TABLE c16_projections (
    card_id TEXT PRIMARY KEY REFERENCES cards(card_id),
    projection_revision INTEGER NOT NULL CHECK(projection_revision>0),
    scope TEXT NOT NULL CHECK(scope IN ('digital_reservation','own_physical_loan')),
    active INTEGER NOT NULL CHECK(active IN (0,1)),
    generation_high_water INTEGER NOT NULL CHECK(generation_high_water>=0),
    payload BLOB NOT NULL,
    grant_payload BLOB
) STRICT;
