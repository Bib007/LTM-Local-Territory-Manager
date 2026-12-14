# D19 – Peer pairing (incomplete transport scaffold)

Status: BLOCKED / draft only. Do not merge or activate as a pairing implementation.

Base: c2cd74d7eb4cf7dc4eb65a17bcd2a9c2ee9c2d94.

The two new modules provide isolated TLS 1.3 context/connection primitives and
real synthetic loopback tests. No production listener, route, sync handler,
bootstrap, credential registry or database migration has been wired in.
The existing browser listener and all domain state remain untouched.

The client uses a locally provisioned CA, endpoint identity and exact leaf
fingerprint. The server requires a client certificate and obtains the presented
fingerprint from the TLS socket, not from HTTP headers. A successful handshake
is NOT application authorization, revocation checking, pairing or restore proof.
The raw socket must not be used by sync until all independent authorization
checks are integrated. The client is deliberately loopback-only.

## Remaining D19 gates

- Dedicated local mTLS listener and closed A05 route/body allowlists.
- Authorized local bootstrap, independent fingerprints, both key bindings,
  durable single-use challenge redemption and rate limits.
- Durable installation, peer, credential, epoch and exact version binding.
- Secure local private-key provisioning and storage, validity checks and
  durable authorized rotation/revocation, including established connections.
- Independent restoreguard evidence, quarantine on missing evidence, and
  fencing of older state without resetting any existing journal or reservation.
- Full required negative and concurrent integration tests, existing regression
  and package isolation tests, and CI on the exact candidate.
- Physical LAN/HAOS and platform key-storage tests remain separate gates.

No contract changes and no migrations. No new application authorization paths.
The scaffold was tested in a temporary directory, not a full checkout, because
direct Git/DNS access was unavailable. The six tests use locally generated
OpenSSL test credentials and real loopback TLS; they are not full D19 tests.

Command: PYTHONDONTWRITEBYTECODE=1 python -m unittest discover -s tests/integration -p test_d19_peer_tls.py -v

Local result: six passed on Python 3.13.5 / OpenSSL 3.5.5.
