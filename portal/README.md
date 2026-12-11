# B08 – synthetic portal storage

Python 3.13, from the repository root in an isolated virtual environment:

```sh
python -m venv .venv
# Activate the environment for your platform, then:
python -m pip install -r portal/requirements-test.txt
python -m portal --mode development --fixture small
```

Open http://127.0.0.1:8790/ . The safe default is an isolated temporary database,
deleted on normal exit. `--fixture load` selects 126 invented publishers, 6 groups
and 180 cards (small: 6/2/8). UUID5 fixture IDs/labels are deterministic. New
installation and epoch UUID4 IDs are generated once per database. No contacts or
addresses, IB disabled; no login, roles, sync, domain mutations, mail or tunnel.

## Persistent synthetic opt-in (POSIX only)

```sh
python -m portal --mode development --fixture small --persistent-slot demo
```

The only persistent location is the OS account's home directory (from the POSIX
account database, not HOME), under `.ltm-portal-synthetic/demo/portal.sqlite3`.
Slot names are 1–48 lowercase ASCII letters/digits/hyphens, starting with a
letter/digit; never a path. No custom data directory, URI, import or restore.
Private directories (0700), regular single-link user-owned files (0600), no
symlink ancestors, no shared writable ancestors except root-owned sticky
directories. Foreign/extra files, WAL/SHM and leftover journal files are rejected.
A per-slot OS lock serializes initialization and excludes a second active
service using the same slot (bounded 5-second acquisition). Use a new slot for
another independent fixture profile. Existing slots are **not reseeded**: the
profile selects fixtures only at first creation. Do not copy real data into
these directories. These checks are not a sandbox against malicious code running
as the same OS user, nor proof that a copied database is authentic. POSIX local
filesystem required; no network-share or Windows persistence support. On POSIX
temporary storage ignores TMPDIR and uses the system /tmp. No environment
overrides for data paths or service options.

## Schema and migrations

Schema version 4 (B62), same LTMP application_id as A06. The original 001_initial.sql
is byte-for-byte unchanged. 002_portal_schema.sql adds minimal card metadata,
accounts (disabled by default), assignments (stable loan ID, account/publisher
binding, digital generation vs physical scope, one active loan per card) and
event metadata (stable event ID, epoch/stream/sequence uniqueness and hash).
The B08 schema provides no raw event payloads, IB event types, credentials,
sync or grants; B10 adds account authorization state separately below. The storage schema is not the
A05 wire schema; later tasks must implement canonical UUID/date/payload/hash,
authority, monotonic revisions, tombstones, complete event bodies and durable
inbox/outbox validation before use.

A06/B07 synthetic schema-1 files are supported only in the dedicated private
slot namespace, with matching identity, exact schema, checksum journal and
synthetic fixture labels. An empty pre-existing file is not a new database.
Fresh creation uses O_EXCL; initialize and upgrade use one BEGIN IMMEDIATE
transaction, numbered individual SQL statements (never executescript), checksum
journal, user_version, foreign keys, DELETE journal and synchronous FULL. Existing
versions are compared against trusted migration-created schemas including indexes
and constraints, journal and identity before upgrading; integrity and FK checks
run before/after migrations. No downgrade, destructive recovery, auto-restore
or regeneration. A failed initialization may leave a file; unknown/failed slots
are left for manual review. A leftover crash journal is not automatically opened.
A05's independent recovery/restore guard and filesystem crash evidence remain
separate future work.

## Service

`PortalConfig` validates mode (development/test), fixture (small/load), port
(1024–65535 excluding 8787/8788, default 8790) and optional slot before launch.
Only the explicit launcher is supported: loopback, one worker, no reload,
proxy headers, access logs, server header or WebSockets. Host filtering, no-store
and security headers retained. Do not expose via generic uvicorn CLI/reverse proxy.
No production deployment or security approval.

`GET /health`: HTTP 200 with status ok only after successful migration and a
readable current schema/identity/checksum journal with IB disabled; HTTP 503
with status unavailable before/after lifespan or on failed probe. Startup
failure aborts lifespan. Read-only bounded probe, no creation, secrets, IDs,
paths or exception text in response. Not a complete integrity/recovery check.

## Tests

```sh
python -m unittest discover -s tests/integration -p 'test_portal*.py' -v
python shared/contracts/v1/validate.py
python -m unittest discover -s tests/integration -p test_package_isolation.py -v
```

Existing release builders allowlist Desktop paths; portal/shared contracts remain
outside them. The portal-smoke PR workflow checks Python 3.13, A05 regression,
Desktop tests and actual package manifests. No release or HAOS package changes.
A61 physical/mobile/tunnel/crypto/restore gates remain open.


## B09 – browser access policy (internal only)

`portal.access_policy.AccessPolicy` is a transaction-bound authorization and
field projection service, not an HTTP API. A05 role names: publisher,
group_assistant, group_overseer, administrator. Both group roles have the same
own-group read/proposal access, including publishers without an account. All
four roles have the same ordinary own-loan/card permissions; administrator has
no additional mobile access. Proposals are not domain mutations. Physical
retain is request-only; physical return/claim and delegation are not allowed.
Unknown actions/roles, wrong IDs, revoked/disabled/stale sessions or projections,
recovery-only, pre-auth, absent grants and unverified evidence are denied.
IB remains off, including nested fields and aggregates. No new routes.

The caller supplies a trusted verified Session and an Authority adapter, never
request JSON, and must call inside the same transaction and writer lock as the
read/mutation. The adapter MUST read current committed role, deny, freshness,
projection high-water/tombstone, grant/fence and verified S-12 evidence under
that lock; no cached or user-supplied evidence. B08 has no durable provider for
these yet; no production provider or session is installed. Mutating operations
must also implement their domain CAS, idempotency, journal and transaction.
The policy does not create sessions, issue grants or mutate data.

Group status uses the D group snapshot plus authoritative P active digital
loan status. An assignment and matching card revision alone are insufficient:
current projection/grant, generation, handover, live unfenced loan, matching
account/publisher and loan/cycle/auth revisions, dates and freshness evidence
are required. The provider must validate current fencing/tombstone state under
the transaction lock; it must not derive proof from B08 assignments alone.

Desktop's overdue-loans.js uses fourMonths(cycle_start) < state.today.
app.js fourMonths adds four calendar months, clamps to the last day of the
target month, and does not mark the deadline day itself overdue. A05
group.status.project carries overdue_days but lacks versioned calendar/config
semantics and physical cycle_start (including paper-only members). A versioned
contract revision must be approved before D21/E69/F71 implement this flow.
It must convey current configuration/rule, the physical cycle or equivalent
authoritative evidence, and revision/date/binding semantics. No wire schema
change is made here. The internal OverdueDeadline seam requires authenticated
fresh proof bound to group/revision/as_of, publisher/card/loan type, issue and
cycle dates, and the current configuration revision. The policy checks the
known Desktop calendar rule against the supplied deadline; it never invents
a deadline from issued_date or overdue_days and never uses a fixed 120-day
fallback. Missing, invalid or inconsistent evidence denies the group result.

E69 owns the actual statistical disclosure algorithm, including small cells,
complement attacks, historical differencing and all scoped information visible
to recipients. F71 must integrate the approved projections and enforce these
guards at the actual browser boundary. The disclosure adapter must certify the
exact fixed minimized projection and receives a detached recursively read-only
mapping; attempted mutation cannot affect the response. No filter is accepted;
no disclosure service is provided by B08/B09, so statistics remain denied
absent that evidence. A synthetic positive guard or minimum group size does
not prove privacy. No wire schema or migration changes.
S-12 and free-text content must be sanitized by the authoritative adapter;
a field allowlist alone cannot identify sensitive text hidden in an allowed
field. Actual PDF validation, authenticated provider, clock/restore guard,
session lifecycle and transport remain dependent on later tasks.


## B10 – internal account administration

003 adds durable role, group binding, state and sticky local deny in a separate
table; 001 and 002 remain unchanged. The B08 accounts revision is the Desktop
high-water mark, and its enabled bit is the effective status (including local
deny). Migration 003 explicitly sets all pre-existing enabled account bits to
zero in the migration transaction; it preserves bindings, revisions and
assignments and creates no authorization metadata for legacy rows. Schema-2
accounts cannot be adopted or enabled by the B10 provider.

AccountAdministration is a transaction-bound internal service. Creation requires
a verified Desktop admin decision and a unique stable account/publisher pair;
an invite binds a disabled pending account, not a login. The first snapshot may
share the invite revision; subsequent mutations require strictly newer revisions
and a matching expected current revision. A stale snapshot never changes scope.
A disabled account requires an explicit newer Desktop reactivation, not merely
an enabled snapshot. A role/group revocation blocks access until a newer valid
snapshot; a prior disable is not weakened by revoke. Group membership, role,
effective enable and auth_revision change together. Local deny is separate,
sticky and dominates even a newer Desktop reactivation. B10 has no local-deny
clear operation; a later independently authorized local recovery procedure
must establish safe session invalidation and re-verification before clearing it.

Verified local deny, explicit Desktop disable and disabled/emergency revoke
use a separate deny-only path under the same writer lock and stable binding/
revision CAS. Inconsistent group or effective status must not prevent
emergency restriction. This path does not repair group or role and never
enables access. Ordinary authorization, snapshots and explicit reactivation
still require consistent persisted scope and effective state. A legacy account
may receive an unmanaged deny marker through this path; it cannot be activated,
adopted or re-created through any B10 command. The returned disabled state
is a mutation receipt, not authorization evidence.

The verifier must authenticate the exact immutable internal command in the
current installation and epoch. Separate local and Desktop verifiers default to
deny; no browser role, session or untrusted payload grants admin authority.
The service acquires the SQLite writer lock and uses a savepoint inside the
caller's transaction; the caller owns the final durable commit, event journal
and ACK. No HTTP routes or credentials are provided. The authorization method
is the B09-compatible account portion of an Authority adapter and requires
external trusted freshness bound to the exact current state. It cannot create
that evidence; absent proof denies. B09 rejects old session/assignment
auth_revision, and local deny immediately sets the effective enabled bit false.
B11 must validate current revision/effective enable on every session use and
implement actual session storage/revocation; B12 owns passkey/bootstrap and B62
owns its separate security/transport work. No sync, session, credential, mail,
restore or production transport is implemented here.

A05 v1 authorization.snapshot has no explicit reactivation discriminator,
and revoke/replacement revision ordering and same-revision freshness refresh
need coordinated wire semantics before sync integration. Do not treat an
enabled snapshot as explicit reactivation or lower the high-water mark.
The internal command is not a new wire schema. The later sync adapter must
verify source/epoch/sequence, dedup and freshness, map authenticated admin
decisions with an approved versioned contract, and commit its inbox/outbox
with this mutation. Freshness/restore proof and local-deny recovery are
independent gates; old database restores are not safe rollback.


## B11 – internal session and request security

SessionSecurity is a synthetic internal boundary, not installed on HTTP
routes. An owned connection uses SQLite TEMP tables with temp_store=MEMORY
and BEGIN IMMEDIATE for every operation; all same-DB writers serialize with
B10. Only HMAC-SHA256 digests of independent 256-bit CSPRNG token/CSRF secrets
are stored, using a process-only key. No main-DB migration or backup content.
A restart/new connection loses every session and limiter bucket; no old token
can be restored. Full host/process-memory snapshots, swap and crash dumps
must be excluded or protected by later deployment/backup work. Restore must
stop the old process and require independent guard, fencing and a new epoch
per A04/A05; this service does not implement that guard. A live epoch mismatch
denies access.

Anonymous pre-auth is assertion-only (5 min synthetic). Recovery-only requires
a verified B12 one-use grant, capped at 10 min, and current B10/B09 account
authorization; it cannot reach protected handlers. Only B12 context-bound
passkey verification may create authenticated sessions. The default has no
verifier and denies. Authenticated requests additionally require B62 client
proof over exact operation/body and context; no cookie-only bypass. Adapter
callbacks must be trusted, bound to the exact context and verify/consume proofs
in the same transaction, not accept a browser boolean. No real WebAuthn,
bootstrap or browser-crypto code is implemented. B12 owns credential and
challenge lifecycle, including durable revocation and one-use proof storage;
B62 owns replay journal, request authentication and client binding.

Idle 30 min, absolute 12 h, capped by current verified D freshness. Rotation
changes the internal session ID and both transport and CSRF secrets without extending the original absolute
deadline; logout/purge removes the server record. B10 revision, disable, local
deny and epoch are checked under the writer lock on every protected use,
including rotate; a B10 commit logically invalidates old sessions immediately,
even when the old TEMP record still exists. Account recovery removes old account
contexts in the same transaction. The supplied B09 policy MUST enforce the
specific object/field/operation inside each trusted handler, and never escape
the transaction. After each verification/challenge/authority callback, monotonic
time is resampled and the original idle/absolute deadline is checked again.
Recovery checks the grant deadline; bound contexts recheck current B09/B10
freshness. Earlier observed freshness caps cannot be extended during that
operation, even if a newer proof arrives. Expiry during verification rolls
back callback work and prevents challenge return, issuance, rotation or
handler dispatch. Absolute issuance caps are anchored to request start;
idle refresh on authenticated success is anchored to the final validation,
not handler completion. The session-authorization linearization point is
the final successful deadline/binding/freshness check immediately before
dispatch under BEGIN IMMEDIATE. B09 object/field/operation checks and domain
mutation must then run in that same transaction; result publication is only
after commit. An operation admitted before expiry may finish under that
writer lock; later operations must revalidate. No arbitrary handler is
exposed to the browser. Physical
cleanup of invalid records is bounded by expiry; no later reactivation at a
new revision can revive an old token. Explicit logout of an already invalid
session can be denied; the HTTP adapter must still clear its cookie.

Cookie helper uses __Host- prefix, Secure, HttpOnly, SameSite=Strict, Path=/,
no Domain; transport cookie is not a standalone authenticator. CSRF is
independent per context and exact configured HTTPS Origin is required for all
internal requests. Future routes must reject duplicate headers/cookies, enforce
body limits before parsing, supply trusted origin (including safe handling of
GET without Origin, no permissive fallback), map errors generically and never
log secrets. Existing synthetic routes still issue no cookies. Security headers
are centralized and include no-store, CSP, frame denial, nosniff, no-referrer,
and disabled camera/mic/geolocation. Actual TLS/HSTS, proxy and browser policy
remain deployment gates.

Rate limits are bounded, process-local fixed-minute buckets, global per
operation category plus per opaque token digest; failed checks count even
on rollback. Trusted server purge is independent of browser rate limits.
Synthetic limits only; restart resets counters, and B12/edge
must add durable per-account/invitation attempt and abuse controls before
production. No raw tokens, IPs, passwords or credentials in logs or backups.
No session schema change, real data, release or production access.

## B62 – synthetic content-encryption boundary

See [B62 profile](../docs/ltm2/B62-content-encryption.md). The default app
does **not** mount the neutral content route. A trusted synthetic test host
can explicitly install ContentTransport and install_content_route; no actual
B12 verifier or authorized production domain adapters exist. The browser
module requires an independently authenticated descriptor fingerprint and
uses nonextractable volatile keys. No real data, active-proxy guarantee,
secure private-key provisioning, public listener or release approval.

Migration 004 adds durable replay/idempotency and public key generation
metadata; prior numbered migrations are unchanged. B11's owned transaction
includes journal, bound context transition, authorized domain result and
response encryption before commit. Live session/key binding remains TEMP
MEMORY. Explicit restart revokes retiring generations and invalidates every
live session; revoked keys cannot be re-provisioned as active. Restore guard,
production key custody, mobile testing, retention and B12/domain adapters
remain open. Run the synthetic tests in the B62 workflow; the normal
portal-smoke job runs Python cases and skips the isolated browser test
unless its bundle environment is supplied.
