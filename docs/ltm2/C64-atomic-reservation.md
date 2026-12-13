# C64 – Atomic self-service reservation

Implementation candidate, REVIEW REQUIRED; not approved for integration or real data.
Base: eaa50d83d46e1fff3f0dfb4c44b5d37a909a4e3b. Branch: feature/ltm2-c64-atomic-reservation.
C2 owns independent review and integration.

## Authority and state

The opt-in Reservations service extends C16 on the same connection as B11/B62.
Desktop owns in_box, in_folder and physical_issued. Portal does not infer a
physical placement from missing or stale data; the existing physical projection
is only an own-loan index, never a grant. A04/A05 do not transport a general
inventory of unreserved box/folder cards. Real D Store guards and offline
physical-write enforcement belong to later Desktop integration (24/33/66).
No synthetic production adapter is supplied.

A verified exact C16 grant creates digital_ready, only for the matching
projection/generation/handover. Claim uses a generation/revision CAS, a unique
authoritative P loan and immutable request/operation/idempotency identities.
The actor is the authenticated B11 session, not a browser-supplied identity.
The C16 index and the exact existing A05 digital.claim event plus outbox and
receipt are in the same writer transaction and operation savepoint.
The P loan ledger, not assignments, is the source of DigitalLoanStatus.
A legacy C16-only digital generation is not adopted as unused or released.
Exact retries reauthorize the same active loan; altered identifiers/payloads,
foreign actors, closed loans and stale revisions deny.

The only newly enabled browser operations are existing B62 cards.available and
cards.claim. Available exposes A05 base fields, card/projection revision and
generation for claim CAS; no addresses, street lines, S-12, IB or identity data.
Exact claim body: card_id, card_revision, projection_revision, generation and
idempotency_key. C17 owns protected materials. IB stays off. No plaintext route
or default listener. UTC date is a synthetic development policy, not a decision
on real congregation calendar configuration.

## Fencing, revoke and reconciliation

Authenticated reservation.fence serializes with claim: unused generations
receive a permanent tombstone and fence.result; already claimed active
generations receive active_loan, not a tombstone. Fence before grant blocks
late projection/grant. D digital.revoke closes only the exact P loan, emits
digital.return complete=false and digital.revoke.result in order, and closes
the C16 index. It leaves digital_return_pending, not digital_ready/in_box.
Request/operation/event identities are durable; conflicting re-enveloped
commands deny. Ordinary browser retain/return remains disabled pending the
separate end-to-end loan flow; physical browser return cannot mutate anything.

Surrender is an internal, trusted sync-only seam. It requires an exact A05 ACK
from the authenticated durable ACK/restore journal, a complete P prefix through
the closing watermark and no active loan/index. It writes the tombstone and
reservation.surrender in one transaction. The exact existing D
reservation.release must match the locally persisted surrender or unused
fence.result proof, and a separately verified D ACK covering that proof event.
Only then is D's committed in_box ownership projected locally. The previous
generation remains permanently closed; only a new verified higher generation
can reopen digital availability. A projection alone cannot do so.

The trusted source must implement verify_closing_ack(raw) to return
ClosingAckEvidence bound to the exact canonical A05 ACK, P/D installation and
epoch, with current B09 freshness. It must prove the actual durable D import,
accepted ACK, complete prefix and independent anti-rollback guard. Returning
the caller's bytes, reconstructing an ACK from outbox or a boolean is NOT valid.
No real verifier or common sync journal exists here; absence denies. C16's
verify_desktop/projection_freshness retain their existing exact-event,
exclusive D-freeze, complete-prefix, current-source and trusted-clock
obligations. No new wire events or contract/schema changes. The trusted local
P stream_id must be configured and durably pinned, not derived from browser
input; later common sync must adopt that exact stream and complete outbox.
The synthetic ACK fixture in tests is not a production verifier.

## Transactions and limits

Every operation uses C16's writer lock and savepoint in the caller's transaction.
B62 preserves the envelope deadline; C64 retains original account/projection
proofs, C16 retains original status/projection/account proofs, and B11 now
rechecks the original authenticated session cap after the protected callback.
No timeout, logout, network failure or restart releases a reservation.
Additive migration 014; migrations 001–013 untouched. C16 migration tests
explicitly target 013 to preserve their original regression semantics.

No Desktop write-path implementation, common sync/transport, restoreguard,
real ACK verifier, browser retain/return, protected material, mail, hosting,
release, frontend, real data or Drive changes. End-to-end offline Desktop
double-issue prevention cannot be demonstrated by Portal-only fixtures; C2 must
retain that gate. B09/B10 existing calendar/group and reactivation/refresh
gaps remain. Production integration requires the complete D and P authority
and verified sync, as well as G01–G06.

## Verification

Run the following on the exact candidate in the pinned environment:

```sh
python -m unittest discover -s tests/integration -p test_portal_reservations.py -v
python -m unittest discover -s tests/integration -p 'test_portal*.py' -v
python shared/contracts/v1/validate.py
python -m pip check
python -m unittest discover -s tests/integration -p test_package_isolation.py -v
```

Tests written for two simultaneous claims, account disable/claim and
fence/claim races, stale revisions, no grant/physical/recovery, durable retry,
changed payload, index/event rollback, original deadline, restart, exact ACK
and surrender/release, 013-to-014 migration, A05 event payloads, and encrypted
B62 requests. Local checkout/network and required JOSE/WebAuthn dependencies
are unavailable in the authoring environment. CI results must be recorded
separately for the exact tested SHA; a written test is not a passed test.
