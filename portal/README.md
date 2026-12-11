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

Schema version 2, same LTMP application_id as A06. The original 001_initial.sql
is byte-for-byte unchanged. 002_portal_schema.sql adds minimal card metadata,
accounts (disabled by default), assignments (stable loan ID, account/publisher
binding, digital generation vs physical scope, one active loan per card) and
event metadata (stable event ID, epoch/stream/sequence uniqueness and hash).
No raw event payloads, IB event types, credentials, sync, grants, authorization
or state-machine operations are implemented. The storage schema is not the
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

Group status uses the D group snapshot plus P active digital loan status.
Desktop uses a strict calendar deadline from cycle_start (not issued_date);
A05 group physical rows omit cycle_start and only carry overdue_days. Until
B69/D provides an authoritative per-card deadline bound to current group
revision/date, group status is denied, never guessed using a fixed day count.
The disclosure service must certify the exact fixed congregation projection
against small cells, complementary and historical differencing and all scoped
information visible to recipients. No filter is accepted; no disclosure service
is provided by B08/B09, so statistics remain denied absent that evidence.
This deliberately does not claim that a synthetic positive guard or minimum
group size proves privacy. No wire schema or migration changes.
S-12 and free-text content must be sanitized by the authoritative adapter;
a field allowlist alone cannot identify sensitive text hidden in an allowed
field. Actual PDF validation, authenticated provider, clock/restore guard,
session lifecycle and transport remain dependent on later tasks.
