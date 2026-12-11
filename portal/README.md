# B07 - synthetic portal service

Python 3.13, from the repository root in an isolated virtual environment:

```sh
python -m venv .venv
# Activate the environment for your platform, then:
python -m pip install -r portal/requirements-test.txt
python -m portal --mode development --fixture small
```

Open http://127.0.0.1:8790/ . `--fixture load` selects 126 invented publishers,
6 groups and 180 cards (small: 6/2/8). UUID5 fixture IDs and labels are deterministic;
installation and epoch UUID4 IDs are new per lifespan. No contacts or addresses.
IB is off. No login, allocation, sync, crypto, mail or tunnel routes/clients.

Each lifespan creates a fresh private temporary directory and exclusively creates
portal.sqlite3 in it. No arbitrary data directory, database URI, restore, config
file, Desktop environment variables or session/cookie reuse. On POSIX use /tmp,
not TMPDIR. No persistence across restarts in B07; normal exit deletes only the
owned directory. An interrupted process can leave synthetic temporary files.
Only the explicit launcher is supported: loopback, distinct port, no proxy headers,
one worker; do not expose via reverse proxy or generic uvicorn CLI. Host filtering
and isolation of code paths are not an OS sandbox against a compromised process.
No production deployment, storage security, recovery or runtime security approval.
Configuration is centralized in the immutable `PortalConfig` and validated
before app creation/launch. The CLI requires `--mode development|test`; fixture
is `small|load`, port defaults to 8790 and must be 1024–65535 excluding Desktop
ports 8787/8788. Host is fixed to 127.0.0.1, worker count to one, and reload,
proxy headers, access logs, WebSockets and server header are disabled.
No environment-based overrides, config-file loader or IB opt-in are supported.
The app factory retains `create_app(mode="test", profile="small")` for A06 tests;
the launcher passes a validated configuration object. Generic uvicorn CLI is
not an approved service entry point.

`GET /health` returns HTTP 200 with
`{"status":"ok","synthetic_only":true,"ib_enabled":false}` only during a successful
lifespan with a readable, matching temporary schema and IB disabled. It returns
HTTP 503 with the same keys and status `unavailable` otherwise. A startup failure
aborts the lifespan (no ready listener); there is no fallback to another DB.
The read-only probe has a bounded SQLite lock wait and never creates a file.
The response contains no IDs, paths, exception text or secrets. This is local
service readiness, not a production security, full integrity, sync or backup check.
B08 owns persistent storage and upgrade migrations; re-evaluate the readiness
probe against the versioned schema there.

The initial numbered SQL migration and checksum journal use stdlib sqlite3 in
one transaction with fixture insertion. No migration of an existing DB; unknown
nonempty schemas are rejected. The smoke tests exercise rollback of initialization.

Tests (from repo root):

```sh
python -m unittest discover -s tests/integration -p 'test_portal*.py' -v
python shared/contracts/v1/validate.py
```

Existing release builders allowlist distrikt/app, templates, translations and
selected root/docs files; native packages use app/templates; the existing HAOS
Dockerfile copies app/templates/run.sh from its own context. A06 lives outside
those paths. The future ltm_portal directory is deliberately not installable.
The isolated smoke workflow runs on the feature push and relevant integration
push/PR, with no release job. It checks actual package entry lists and existing
Desktop Python regressions; no changes to existing release/build files. A61
must verify dependency wheels, mobile/browser/tunnel/crypto, HAOS sandbox and
restore guard; all external gates remain open. No generic mutation endpoint.
