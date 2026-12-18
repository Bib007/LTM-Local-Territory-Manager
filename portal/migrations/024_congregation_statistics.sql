CREATE TABLE d66_statistics_projection (
    singleton INTEGER PRIMARY KEY CHECK(singleton=1),
    revision INTEGER NOT NULL CHECK(revision>0),
    as_of TEXT NOT NULL,
    event_id TEXT NOT NULL UNIQUE REFERENCES events(event_id),
    envelope BLOB NOT NULL CHECK(length(envelope)>0 AND length(envelope)<=1048576)
) STRICT;
