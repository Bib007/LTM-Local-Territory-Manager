CREATE TABLE d66_authorization_windows (
    account_id TEXT PRIMARY KEY NOT NULL REFERENCES accounts(account_id),
    revision INTEGER NOT NULL CHECK(revision>0),
    event_id TEXT NOT NULL UNIQUE REFERENCES events(event_id),
    issued_at TEXT NOT NULL,
    expires_at TEXT NOT NULL
) STRICT;
CREATE TABLE d66_ib_snapshots (
    card_id TEXT PRIMARY KEY NOT NULL REFERENCES cards(card_id),
    revision INTEGER NOT NULL CHECK(revision>0),
    event_id TEXT NOT NULL UNIQUE REFERENCES c65_events(event_id) DEFERRABLE INITIALLY DEFERRED,
    envelope BLOB NOT NULL CHECK(length(envelope)>0 AND length(envelope)<=1048576)
) STRICT;
CREATE TABLE d66_ib_submission_contexts (
    case_id TEXT PRIMARY KEY NOT NULL REFERENCES c65_cases(case_id),
    desktop_sequence INTEGER NOT NULL CHECK(desktop_sequence>0)
) STRICT;
