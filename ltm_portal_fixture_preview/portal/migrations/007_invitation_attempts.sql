CREATE TABLE c13_attempts (
    account_id TEXT NOT NULL REFERENCES c13_invitations(account_id) ON DELETE CASCADE,
    attempted_at INTEGER NOT NULL CHECK(attempted_at>0),
    request_hash TEXT NOT NULL CHECK(length(request_hash)=64),
    PRIMARY KEY(account_id,request_hash)
) STRICT;
