CREATE TABLE c63_delivery (
    request_hash BLOB PRIMARY KEY NOT NULL CHECK(length(request_hash)=32),
    account_id TEXT NOT NULL REFERENCES accounts(account_id),
    created INTEGER NOT NULL CHECK(created>0),
    status TEXT NOT NULL CHECK(status IN ('reserved','accepted','failed','uncertain','expired'))
) STRICT;
CREATE INDEX c63_created ON c63_delivery(created);
