# D22-R1 — Portal outbox (synthetic candidate)

Base: `d1bf93390795320e89803edd0b82df4a17cd9ce6`. D21 push-CI #49403604980 verified successful.
Migration 020 adds only action receipts; no wire contract change. No production listener activation.

The first increment reads the existing C64/C65 journal in shared P stream order.
It verifies complete sequence coverage, exact stored JCS envelopes, event-row
identity, payload hashes, P direction and closed A05 portalBatch schema. The
D21 dispatcher retains its writer lock, verified scope, original deadlines,
durable request receipts, pending fence and committed guard. No P ACK is
accepted, no rows removed and no receive cursor advanced. Until D23 provides
verified commit evidence, only receive_after=0 is supported. With a nonempty
P journal, combined D intake is still denied; pure D-initiated exchange
can read at most 100 events and a bounded response.

Digital retain now writes the completion event, increments the loan and
cycle revisions and preserves the loan/generation in the same transaction.
Return reuses C18. Physical retain journals a pending request, does not
mutate the physical assignment, and cannot close it. Stable receipts are
bound to request, operation, actor, epoch, payload and expected revisions.
The private D21 dispatcher exposes these operations in the synthetic scope.
A fresh, authenticated hello with a complete D prefix and independent
synthetic verification of every applied D21 receipt identity/envelope hash
can retain the original source witness and detached certificate bounds
for local offline operations. A later new incoming batch invalidates it.
The witness stays process-local, can never authorize sync, and is bounded by
the original witness deadline, original TLS monotonic validity and live
local D19 revocation/clock state. It is not reconstructed from restored DBs
or retries. A restart preserves all events but requires fresh D contact
before new actions. Tests cover disconnected retain/return and physical
request, exact retry, changed body, wrong identity/stream/credential/socket,
guard mismatch, precommit rollback, postcommit guard failure quarantine,
original deadline expiry, retry without new authority, bounded prefix and
fresh OS-process reading of exact durable bytes. Actual abrupt power-loss,
full application process-restart operation and independent restore evidence
remain external gates. Mixed actual C65 transmission is D66 integration. Existing production quarantine and G41 remain unchanged.
No changes to D23, D24, D66, real data or release.


## R1 review closure

- Store loan.finish permits completion on the current cycle_start date.
  create_completion writes an independent completion ID and advances
  last_completed only to a later maximum. D20 explicitly increments loan
  and cycle revisions for same-day retain. allocation_rows / s13_pdf read
  those individual completions and suppress the phantom post-return row;
  Portal never calculates S-13. R1 removes the strict date-increase rule
  and accepts equality with the projected last_completed_date. It keeps
  the existing synthetic UTC calendar and rejects dates before cycle_start
  or after trusted today. A05 §1 also requires checking previous completion:
  the existing historical lower bound is retained, now inclusive. **D2
  decision:** Desktop permits a backdate within the current cycle but
  before a later historical last_completed; A05 does not specify whether
  that is admissible in P. R1 denies that ambiguous case conservatively,
  rather than silently relaxing the previous-history check. No wire
  change; production shared service-day timezone remains an existing gate.
- An exact retain retry returns its original minimal result only while
  the resulting active cycle and current scope remain exact. After a later
  retain or closure it fails closed; the immutable receipt/event survives,
  no new mutation or historical access is granted. Physical requests
  remain pending only for the unchanged current projection. Historical
  reconciliation/status across changed revisions is D24, not a new API here.
- The common C64/C65 append validates the generated P envelope, direction,
  identity/hash and closed event-specific A05 schema before insert, inside
  the domain savepoint. Poll repeats validation, never reconstructs events.
- The restart regression compares all raw bytes across a new OS reader
  process and a reopened guarded adapter with a fresh real TLS handshake.
  Both digital.retain and digital.return appear in the full authorized
  poll in original sequence with identical IDs/bytes; closed loan and
  remaining physical assignment are checked. The OS reader is still raw
  SQL; a full application-process/physical restart remains unverified.
- Negative tests cover invalid event rollback (claim/retain/return),
  same-day repeated retains and completed return, physical retain on the
  same day, older/future dates, superseded and closed retain retries.
