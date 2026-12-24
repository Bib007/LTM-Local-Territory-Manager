CREATE TABLE c64_reservation_recipients (
    card_id TEXT NOT NULL,
    generation INTEGER NOT NULL CHECK(generation>0),
    handover_id TEXT NOT NULL,
    card_revision INTEGER NOT NULL CHECK(card_revision>0),
    projection_revision INTEGER NOT NULL CHECK(projection_revision>0),
    account_id TEXT NOT NULL,
    publisher_id TEXT NOT NULL,
    group_id TEXT NOT NULL,
    authorization_revision INTEGER NOT NULL CHECK(authorization_revision>0),
    PRIMARY KEY(card_id,generation),
    FOREIGN KEY(card_id,generation) REFERENCES c64_reservations(card_id,generation)
) STRICT;
