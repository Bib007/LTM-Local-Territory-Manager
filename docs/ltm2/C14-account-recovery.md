# C14 · Synthetic administrator-controlled reset

Desktop owns the A05 account.recovery.authorize decision. Use AccountRecovery
on the B10 authority and connection owned by create_passkey_transport, sharing
its UTC clock. Supply its verify_grant as the B12 verifier and optionally pass
the existing Invitations instance for C13. The internal authorize(transport,
decision) call owns the B11 writer transaction. No browser issuer or listener.

RecoveryDecision normalizes A05 account_id, publisher_id, auth_revision,
recovery_id, admin_verification_id, purpose passkey_recovery and expires_at.
Installation, security epoch, issued_at and expected prior revision are trusted
envelope/adapter context. Times are UTC seconds. No A05 schema changes.
verify_admin must independently authenticate the exact current Desktop decision
and its verification evidence, including envelope context, both at authorization
and at redemption. Absence denies. No user-supplied role or flag is trusted.
The real signed Desktop inbox and delivery integration remain pending.

Only an existing enabled B10 account with fresh authority and no local deny
qualifies. The new revision must strictly advance the expected current revision.
Role, group and enabled status cannot change. Migration 008 retains unique
decision and verification IDs for replay rejection (one pair per approved
reset, retention policy needed before production). It retains one grant per
account. Supersession invalidates any prior grant, including pending invitations.
A live reset prevents overlapping invitation issuance. No scope expansion.

Authorization commits the revision, decision IDs, old credential revocation,
challenge and session removal (including pending assertions), B62 binding
removal and new digest together. Other clients are unaffected. B11/B62 TEMP
state requires one service owner per database. Commit failure yields no secret.
Only after commit can trusted code receive the 256-bit bearer secret. Never put
it in logs, URLs, sync or plaintext mail. A lost response requires another
approved newer reset. Possession before first use remains a risk.

Confirmed B62 pre_auth sends auth.recover with exactly
{"recovery_token":"<64 lowercase hex characters>"} in the encrypted payload.
B12 ingress budgets remain. The C13 sliding limit is reused in a separate
recovery bucket (five signed presentations per account per 600 seconds).
Charges survive restart, reissue and redemption rollback. Unknown digests
allocate no account rows. B62 rechecks binding and deadlines after charge.
The B12 verifier requires the matching signed request digest, current authority,
revision and freshness. Token consumption, nonce, session/key rotation and
final deadline checks share the original B12 redemption transaction. Only
recovery_only is issued, capped by freshness and the 600-second grant.
A fresh UV passkey is required for ordinary access. Credential tombstones
remain subject to B12 capacity limits. Restores require A04 epoch rotation.

No OTP or alternate login. C15 owns OTP and trusted ingress/source budgets.
C63 owns delivery. Real data, deployment and release remain out of scope.
