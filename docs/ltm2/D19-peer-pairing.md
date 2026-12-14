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


## D19-R1 — Exact socket binding and original time boundaries

Desktop authorization now accepts only sockets created by that exact local
DesktopPeerStore. A weak, identity-keyed registry retains immutable handshake
evidence: the complete LocalBinding (credential UUID, both certificate pins,
installations, peer, epoch, exact contract and endpoint), local and remote leaf
validity intervals, original monotonic certificate expiry, and the actual SSL
context. OpenSSL loads a private temporary directory's **public certificate
chain snapshot**, the same bytes whose leaf pin and validity were verified;
the original certificate path is not reopened after fingerprinting. No private
key is copied. Each authorization re-reads current durable credential state,
compares the complete binding, checks the live TLS socket and the original
local/remote validity bounds. A raw/unregistered socket, or an old socket
presented with the successor credential ID, is denied even when the Portal pin
is unchanged.

UTC high-water remains durable in the existing schema. Independently, both
local adapters use bounded process-local monotonic evidence. On Linux the
default elapsed clock is CLOCK_BOOTTIME; other platform sleep/clock behavior
remains a physical deployment gate. Clock regression/unavailability denies.
No short-lived window is reconstructed from a database, copied snapshot,
received deadline or new process. Losing process proof denies old admin
commands, pending codes and old overlapping credentials. Current durable
credentials still provide transport evidence only; G41 continues to deny all
sync authority. This is not an independent restoreguard.

Local ceremony (no new wire fields or A05 endpoints):

1. Before signing any P or D admin command, call the respective local
   `prepare_admin()` to generate its nonce and original UTC/monotonic window,
   at most 120 seconds. Sign that exact nonce/deadline. The command consumes the
   monotonic evidence as well as journaling its nonce. P's issued pairing code
   inherits the *same* original window, not a new lifetime at issuance.
2. Before P authorizes a rotation, D calls `prepare_rotation(old_id, ...)`
   for the exact proposed pins and identity. The local operator separately signs
   `rotation_intent_message` using a fresh admin ticket and invokes
   `arm_rotation`. This durably fences the old D credential at the original
   D upper bound (at most 300 seconds from preparation); there is no undo.
   An interrupted authorized preflight can therefore retire the old credential
   even if the successor was never installed. This is intentional fail-closed
   behavior, not an automatic recovery or a domain reservation release.
3. P's signed rotation approval includes the D-generated rotation ID, which is
   used as the P challenge ID. After successful dual-possession redemption,
   `rotation_receipt` signs the committed P old-credential overlap deadline,
   rotation ID, previous and new credential IDs, full peer identity and both
   pins with P's local service key. Only the public P leaf and signature are
   transferred through the local ceremony. D verifies the receipt against its
   independently approved P pin and the exact pre-armed rotation; its own
   local admin signs the receipt's rotation ID and deadline as part of install.
4. D installation takes the earlier of the original D monotone/UTC bound and
   the signed P UTC bound, never installation time plus 300 seconds. A late
   receipt cannot create a new origin. Missing/expired intent or overlap proof,
   invalid receipt, or restart before installation denies instead of extending
   old access. Restart after installation retires only the unprovable old
   overlapping credential, not the current durable one. P likewise checks its
   original overlap on every authorization and never restarts it.

All these commands are local control formats, not A05 schema changes.
Migration 018 and all previous migrations are byte-for-byte unchanged. No
domain rows, event sequences, tombstones, reservations, or proof deadlines
are changed by this revision. Tests deliberately use separate injected UTC
and monotonic clocks to reproduce frozen UTC and backwards clocks without
mocking TLS. A new DeadlineBook simulates loss of process evidence, with the
same on-disk database. Real mTLS is still exercised on loopback.

### Separate CI finding for D1 (not changed in R1)

Previous exact-head Python 3.12 job
[151667348104](https://github.com/Bib007/LTM-Local-Territory-Manager/actions/runs/49293624310/job/151667348104)
failed only
`test_history_excel_template_uses_history_import_permissions` (admin=False):
1174 tests, one failure, one skip. In
`distrikt/tests/test_profiles_integration.py:421`, the downloaded XLSX is
compared byte-for-byte to a separately generated `template_xlsx()`.
`distrikt/app/history_xlsx.py:140-142` calls `ZipFile.writestr(filename, xml)`
with default current-time ZIP metadata. The log shows header bytes
`ti\x8e]` versus `ui\x8e]` (DOS time 0x6974 vs 0x6975, exactly one
two-second tick). A local isolated reproduction with identical XML and
`zipfile.time.time` advanced by two seconds produces unequal archives but
equal decompressed entry bytes; the DOS-time field increments by one.

Proposed separate test-only fix for D1 approval: retain all 403/permission,
content-type, filename checks and compare the exact ZIP entry names and each
uncompressed entry's bytes instead of incidental ZIP timestamps (also reject
duplicate entry names). Alternatively, if deterministic XLSX bytes are a
product requirement, implement fixed ZipInfo timestamps and compression in
a separate approved change with a reproducibility regression. Neither
`history_xlsx.py` nor its existing permission test is modified or bypassed
in D19-R1.
