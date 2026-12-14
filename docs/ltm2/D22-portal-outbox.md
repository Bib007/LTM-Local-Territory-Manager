# D22 — Portal outbox (partial synthetic candidate)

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
