CREATE TABLE c64_shared_groups (
    card_id TEXT NOT NULL,
    generation INTEGER NOT NULL CHECK(generation>0),
    group_id TEXT NOT NULL,
    PRIMARY KEY(card_id,generation),
    FOREIGN KEY(card_id,generation) REFERENCES c64_reservations(card_id,generation)
) STRICT;
