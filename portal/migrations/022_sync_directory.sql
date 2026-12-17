CREATE TABLE d66_group_projections (
    group_id TEXT PRIMARY KEY NOT NULL REFERENCES groups(group_id),
    revision INTEGER NOT NULL CHECK(revision>0),
    event_id TEXT NOT NULL UNIQUE REFERENCES events(event_id),
    envelope BLOB NOT NULL CHECK(length(envelope)>0 AND length(envelope)<=8388608)
) STRICT;
