# D19 – Local Desktop ↔ Portal peer pairing

Synthetic-only candidate for D1 review; no real data, deployment or domain
sync authority. Base `c2cd74d7eb4cf7dc4eb65a17bcd2a9c2ee9c2d94`.

## Boundaries and local ceremony

- One durable D/P identity and security epoch. Both sides explicitly install
  separate local administrative credentials and service certificates in private
  POSIX directories (0700, private files 0600 or stricter, no symlinks/hardlinks
  or writable untrusted ancestors). D/P service keys are different EC
  P-256/P-384 keys; certificates have the respective client/server TLS EKU.
  A trusted local operator provisions the CA and certificates out of band;
  issuance of production CA material and platform key stores are not automated.
- P starts locked. Its independently provisioned Ed25519 administrator key
  signs the initial local root command, bound to the P installation and epoch.
  P persists the root fingerprint. D's local HMAC-SHA256 admin commands use a
  separate 256-bit secret in a private local file, with its fingerprint pinned
  in D's peer register. Neither registry silently replaces an admin root.
  These local APIs are not exposed through a browser or network admin route;
  the initial OS-local provisioning process is a trust boundary. F31 UI and
  physical administrator workflows remain deployment gates.
- The operator compares both certificate fingerprints through an independent
  channel and signs the exact local pairing or rotation command. P allows only
  one live challenge, CSPRNG 256-bit code, at most 120 seconds (or earlier
  original admin deadline), five durable attempts, and a single atomic
  redemption. Each side signs the same challenge, code hash, version, identities,
  epoch and both leaf fingerprints using its own private service key. P verifies
  both ECDSA proofs, roles, leaf validity and distinct public keys. The raw code,
  private keys and admin secrets are never persisted in the peer registry.
  TLS independently validates the actual certificate chains and possession.
- P records the credential UUID and pair atomically, then D explicitly installs
  that credential and endpoint in its own separate synthetic registry. No P
  access to D API/DB, no P-initiated network connection, no real Desktop profile
  access. D opens the connection outside its SQLite transaction.
- Separate local loopback TLS 1.3 listener via explicit
  `create_app(..., peer_listener=LocalListenerConfig(...))` composition, or
  `local_listener` within the synthetic storage lifespan. No implicit startup
  from the existing CLI. Distinct from browser and Desktop ports. h11 parses
  bounded HTTP framing; exact A05 sync allowlist, closed request schemas and
  canonical JCS payload hash. Peer identity derives only from the actual TLS
  socket and locally configured server leaf, never client proxy headers.
  No pairing endpoint added: local signed ceremony avoids changing A05.
  Browser routes are unchanged. Existing JSON Schema dependencies have been
  promoted from test-only to pinned Portal runtime dependencies.
- Every subsequent authorization re-reads current credential, epoch and
  revocation binding; no connection-level cached authorization. P and D
  require exact 1.0.0. TLS cert validity is checked again on established
  connections. Explicit signed rotation creates a new credential; old
  credentials have at most 300 seconds overlap and can be immediately revoked.
  Reused historical leaf pins and replacement of a fully revoked peer are
  refused; no deletion of credential or command history. Rotating the P
  listener certificate requires an explicit listener restart with the new
  locally provisioned certificate; old P sessions may therefore end sooner
  than the upper overlap bound. D-client rotation on the same P listener
  supports both credentials during overlap. The original domain proof
  deadlines, card ownership, reservations, journals and generations are not
  touched. Durable local clock high-water denies backwards time, including
  after a rejected expired-code attempt; it is not an independent restoreguard.
- No network I/O in SQLite transactions. FULL synchronous DELETE journaling,
  BEGIN IMMEDIATE and atomic challenge consumption/rotation/revocation.
  Success is returned only after commit. No sync ACK or domain effect is
  implemented here.

## Mandatory independent restoreguard boundary

**Transport success is not application authorization.** D19 deliberately has
no provider capable of proving independently current D and P guard/journal
state, fencing a restored or cloned installation, or verifying G41 recovery.
Both `authorize_sync` methods therefore fail closed unconditionally after
transport binding. A remote `state.guard.state=intact`, a local boolean, a
signed admin command, or the database's own clock high-water cannot substitute
for independent evidence. Valid A05 POSTs return the closed syncResponse
rejection with `QUARANTINED`; unauthorized credentials get `FORBIDDEN`.
GET status has no POST envelope; until its durable status/correlation provider
is present, it returns an empty transport-level 503/403. No success/ready,
protected payload, ACK, event, new grant or reservation release is possible.
D20/D21/D24/D66 must not bypass this gate or use raw transport evidence as
authority. G41 must integrate independently verified newer guard evidence
with the same logical writer lock and durable pending/commit protocol before
any operational sync can be enabled. A restored older credential can still
complete a cryptographic TLS handshake, but never regains sync authority.
Restoring both the database and local clock/credential files is precisely the
case that requires independent G41 evidence, not automatic re-pairing.

## Verification and release gates

Run the existing PR workflow `portal-smoke.yml`: real TLS and pairing tests
under `test_portal_d19*.py`, existing Portal tests, A05 204 validation / 31
relation cases, existing Desktop regressions and package isolation. The TLS
negative tests require no server application receipt even if OpenSSL chooses
an alert, connection reset, broken pipe or EOF. Only temporary synthetic
credentials and test installations are used; no certificate/private key
artifacts are uploaded.

Physical LAN/HAOS deployment, platform key storage (including Windows),
certificate/CA administration and reboot/recovery tests are separate gates.
The Desktop proof helper uses the local OpenSSL CLI for this POSIX synthetic
ceremony; the packaged Desktop sync adapter otherwise uses Python stdlib only.
No new release, real data, public hosting, or A05 schema changes.
Migration 018 is additive; existing 001–017 are unchanged.
