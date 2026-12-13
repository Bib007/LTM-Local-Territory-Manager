CREATE TABLE c17_material (
    card_id TEXT PRIMARY KEY NOT NULL REFERENCES c16_projections(card_id),
    projection_revision INTEGER NOT NULL CHECK(projection_revision>0),
    card_revision INTEGER NOT NULL CHECK(card_revision>0),
    payload_sha256 TEXT NOT NULL CHECK(length(payload_sha256)=64),
    detail BLOB NOT NULL CHECK(length(detail)>0 AND length(detail)<=8388608)
) STRICT;
