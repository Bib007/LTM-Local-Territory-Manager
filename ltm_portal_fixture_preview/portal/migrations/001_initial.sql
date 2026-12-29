CREATE TABLE schema_migrations (version INTEGER PRIMARY KEY, checksum TEXT NOT NULL);
CREATE TABLE instance (installation_id TEXT PRIMARY KEY, epoch_id TEXT NOT NULL, ib_enabled INTEGER NOT NULL CHECK(ib_enabled=0));
CREATE TABLE groups (group_id TEXT PRIMARY KEY, label TEXT NOT NULL);
CREATE TABLE publishers (publisher_id TEXT PRIMARY KEY, group_id TEXT NOT NULL REFERENCES groups(group_id), label TEXT NOT NULL);
CREATE TABLE cards (card_id TEXT PRIMARY KEY, number TEXT NOT NULL UNIQUE, label TEXT NOT NULL, card_revision INTEGER NOT NULL CHECK(card_revision>0));
