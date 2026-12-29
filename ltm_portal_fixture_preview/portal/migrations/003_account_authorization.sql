CREATE TABLE account_authorization (
    account_id TEXT PRIMARY KEY NOT NULL REFERENCES accounts(account_id),
    role TEXT CHECK(role IN ('publisher','group_assistant','group_overseer','administrator')),
    group_id TEXT REFERENCES groups(group_id),
    state TEXT NOT NULL CHECK(state IN ('pending','active','disabled','revoked','unmanaged')),
    local_deny INTEGER NOT NULL DEFAULT 0 CHECK(local_deny IN (0,1)),
    CHECK((role IS NULL) = (group_id IS NULL)),
    CHECK(state <> 'active' OR role IS NOT NULL),
    CHECK(state <> 'unmanaged' OR role IS NULL)
) STRICT;
UPDATE accounts SET enabled=0 WHERE enabled<>0;
