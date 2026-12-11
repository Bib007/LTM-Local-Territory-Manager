# A06 - synthetic development only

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
not TMPDIR. No persistence across restarts in A06; normal exit deletes only the
owned directory. An interrupted process can leave synthetic temporary files.
Only the explicit launcher is supported: loopback, distinct port, no proxy headers,
one worker; do not expose via reverse proxy or generic uvicorn CLI. Host filtering
and isolation of code paths are not an OS sandbox against a compromised process.
No production deployment, storage security, recovery or runtime security approval.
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
