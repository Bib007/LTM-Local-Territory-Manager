CREATE TABLE e69_publisher_proposals (
  proposal_id TEXT PRIMARY KEY NOT NULL,
  epoch_id TEXT NOT NULL,
  actor_account_id TEXT NOT NULL,
  auth_revision INTEGER NOT NULL CHECK (auth_revision > 0),
  group_id TEXT NOT NULL,
  group_revision INTEGER NOT NULL CHECK (group_revision > 0),
  request_id TEXT NOT NULL,
  operation_id TEXT NOT NULL,
  payload_sha256 TEXT NOT NULL CHECK (length(payload_sha256) = 64),
  name TEXT NOT NULL CHECK (length(name) BETWEEN 1 AND 120),
  reason TEXT NOT NULL CHECK (length(reason) BETWEEN 1 AND 240),
  UNIQUE (epoch_id, request_id),
  UNIQUE (epoch_id, operation_id)
) STRICT;
