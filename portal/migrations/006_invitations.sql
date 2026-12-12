CREATE TABLE c13_invitations (
    account_id TEXT PRIMARY KEY NOT NULL REFERENCES accounts(account_id) ON DELETE RESTRICT,
    publisher_id TEXT NOT NULL,
    installation_id TEXT NOT NULL,
    epoch_id TEXT NOT NULL,
    revision INTEGER NOT NULL CHECK(revision>0),
    purpose TEXT NOT NULL CHECK(purpose='auth.invitation.verify'),
    sequence INTEGER NOT NULL CHECK(sequence>0),
    issued INTEGER NOT NULL,
    expires INTEGER NOT NULL CHECK(expires>issued AND expires<=issued+600),
    token_hash BLOB UNIQUE CHECK(length(token_hash)=32),
    redemption_hash BLOB CHECK(length(redemption_hash)=32),
    CHECK((token_hash IS NULL) <> (redemption_hash IS NULL))
) STRICT;
