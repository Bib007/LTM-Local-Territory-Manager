# D22 — Portal outbox (partial synthetic candidate)

Base: `d1bf93390795320e89803edd0b82df4a17cd9ce6`. D21 push-CI #49403604980 verified successful.
No migration or wire contract change. No production listener activation.

The first increment reads the existing C64/C65 journal in shared P stream order.
It verifies complete sequence coverage, exact stored JCS envelopes, event-row
identity, payload hashes, P direction and closed A05 portalBatch schema. The
D21 dispatcher retains its writer lock, verified scope, original deadlines,
durable request receipts, pending fence and committed guard. No P ACK is
accepted, no rows removed and no receive cursor advanced. Until D23 provides
verified commit evidence, only receive_after=0 is supported. With a nonempty
P journal, combined D intake is still denied; pure D-initiated exchange
can read at most 100 events and a bounded response.

This is NOT completion of D22. Offline retain/return dispatch, physical
retain requests, complete fault-injection coverage and full candidate CI
remain required. Existing production quarantine and G41 remain unchanged.
No changes to D23, D24, D66, real data or release.
