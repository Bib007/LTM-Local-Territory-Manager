ALTER TABLE cards ADD COLUMN area TEXT NOT NULL DEFAULT '' CHECK(length(area)<=200);
ALTER TABLE cards ADD COLUMN visit_count INTEGER CHECK(visit_count IS NULL OR (typeof(visit_count)='integer' AND visit_count>=0));
ALTER TABLE cards ADD COLUMN last_completed_date TEXT;
CREATE TABLE accounts (
    account_id TEXT PRIMARY KEY NOT NULL CHECK(length(account_id)=36 AND account_id=lower(account_id)),
    publisher_id TEXT NOT NULL UNIQUE REFERENCES publishers(publisher_id),
    auth_revision INTEGER NOT NULL CHECK(auth_revision>0),
    enabled INTEGER NOT NULL DEFAULT 0 CHECK(enabled IN (0,1)),
    UNIQUE(account_id,publisher_id)
) STRICT;
CREATE TABLE assignments (
    loan_id TEXT PRIMARY KEY NOT NULL CHECK(length(loan_id)=36 AND loan_id=lower(loan_id)),
    card_id TEXT NOT NULL REFERENCES cards(card_id),
    publisher_id TEXT NOT NULL REFERENCES publishers(publisher_id),
    account_id TEXT NOT NULL,
    scope TEXT NOT NULL CHECK(scope IN ('digital_reservation','own_physical_loan')),
    generation INTEGER,
    card_revision INTEGER NOT NULL CHECK(card_revision>0),
    loan_revision INTEGER NOT NULL CHECK(loan_revision>0),
    cycle_revision INTEGER NOT NULL CHECK(cycle_revision>0),
    auth_revision INTEGER NOT NULL CHECK(auth_revision>0),
    issued_date TEXT NOT NULL,
    cycle_start TEXT NOT NULL,
    closed_at TEXT,
    FOREIGN KEY(account_id,publisher_id) REFERENCES accounts(account_id,publisher_id),
    CHECK((scope='digital_reservation' AND generation IS NOT NULL AND generation>0)
          OR (scope='own_physical_loan' AND generation IS NULL))
) STRICT;
CREATE UNIQUE INDEX assignments_one_active_card ON assignments(card_id) WHERE closed_at IS NULL;
CREATE TABLE events (
    event_id TEXT PRIMARY KEY NOT NULL CHECK(length(event_id)=36 AND event_id=lower(event_id)),
    contract_version TEXT NOT NULL CHECK(contract_version='2.0.0'),
    installation_id TEXT NOT NULL,
    peer_id TEXT NOT NULL,
    security_epoch_id TEXT NOT NULL,
    operation_id TEXT NOT NULL,
    request_id TEXT NOT NULL,
    occurred_at TEXT NOT NULL,
    stream_id TEXT NOT NULL,
    stream_sequence INTEGER NOT NULL CHECK(stream_sequence>0),
    event_type TEXT NOT NULL CHECK(event_type IN (
        'reservation.freeze','reservation.grant','reservation.fence','reservation.surrender',
        'reservation.release','digital.claim','digital.retain','digital.return','digital.revoke',
        'physical.retain.request','physical.retain.result','authorization.snapshot',
        'authorization.revoke','account.invite','account.disable','group.proposal',
        'card.projection.upsert','physical.loan.project','projection.invalidate',
        'group.status.project','congregation.statistics.project','digital.revoke.result',
        'reservation.fence.result','account.recovery.authorize')),
    payload_sha256 TEXT NOT NULL CHECK(length(payload_sha256)=64 AND payload_sha256 NOT GLOB '*[^0-9a-f]*'),
    UNIQUE(installation_id,peer_id,security_epoch_id,stream_id,stream_sequence)
) STRICT;

CREATE TABLE a05_v2_fixture (
    singleton INTEGER PRIMARY KEY CHECK(singleton=1),
    contract_version TEXT NOT NULL CHECK(contract_version='2.0.0'),
    service_timezone TEXT NOT NULL CHECK(service_timezone='Europe/Copenhagen')
) STRICT;
