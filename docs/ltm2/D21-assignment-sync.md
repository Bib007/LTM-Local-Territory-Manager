# D21-R1 — synthetic assignment sync (review required)

Integration base: `a19559efd27885c4659a5151f4baf60acf4676d8`.
R1 starts from `d95f588d6438be5e1f6abacd1c39948095eecb57`.
No A05 wire schema or migration 001–018 changes.

## Identity and journal quarantine

A05 D→P sender installation=Desktop, peer=Portal; P→D sender
installation=Portal, peer=Desktop. C16 c16_source.peer_id remains the
remote Desktop ID. C17 delivery joins, C64 outbound/ACK proof and C65
result joins use the correct direction. Portal-local session, freshness
and authorization binding is unchanged. D19 remains authoritative;
D21 pins both streams. Reversed, old-epoch and conflicting journal
histories are rejected, not rewritten. Bare history is checked for
orientation but never confers authority.

## Durable synthetic D→P path

- D20's guarded ticket produces fixture-only physical projections or
  freeze/projection/grant for a free digital card with explicit
  paper-removal confirmation. Freeze, reservation ownership fence and
  events commit together; actual card/loan/account bindings and
  revisions are checked. Physical changes invalidate the old projection
  and can be projected again. Freeze alone is not claim authority.
- Migration 019 adds state, batches, inbox, operation/request receipts
  and freezes. The exclusive temporary B08 fixture uses actual D19
  socket binding under its write transaction, closed A05 validation,
  JCS hashes and contiguous sequences. The test-local witness reads
  committed D20 guard, journal and ownership, not a received assertion.
  Existing C16/C64 domain rules are retained. The grant must match the
  committed freeze and projection. Partial batches roll back.
- Portal uses SQLite DELETE/FULL and fsynced pending fence before BEGIN,
  domain and receipts in one commit, then fsynced committed guard and
  fence removal before ACK. Exact retries return stored responses and
  original commit IDs; no cursor jump. Guard uncertainty quarantines.
  Original proof windows and aggregate final checks precede commit.
- Optional D21 Desktop fixture delivery ledger is covered by D20 guard
  hashing. The next batch is the next unacknowledged prefix. Sender
  checks actual D19 binding, exact request, response, local event
  journal and original attempt window. Separate local fixture receipt
  checks actual Portal committed guard, stored response, batch and
  event receipts. An out-of-band 32-byte fixture HMAC key is hash-pinned
  in both databases; the narrow Store ticket rechecks the signed proof,
  request, response and batch before persisting the ACK. The key is
  neither sent on wire nor stored in the database. Duplicate ACK is a
  no-op. This symmetric fixture proof is NOT independent G41 evidence.

## Verification and boundaries

Integration tests exercise real D19 loopback TLS, synthetic physical
initial/update sync, split freeze/projection/grant, duplicate claim
denial, lost ACK and reopen, wrong identities, sequence gaps, stale
revisions, injected SQLite/guard failures, and proof expiry. Exact-head
CI results are recorded in the PR handoff.

Only a private, explicitly provisioned temporary B08 fixture is allowed.
No new product route, listener, Store authorization bypass or production
activation. D19's unconditional production quarantine and G41 remain.
Capture is limited to 100 total D events; one unreleased digital
generation per card. No P→D ingestion, positive P-stream ACK, surrender,
release or full D24 lifecycle. The synthetic receiver refuses a nonempty
Portal outbox; C64 claim is tested separately after the last guarded
exchange. D66 real account/group/IB/material and geometry flows are
excluded. No generic browser writer integration, pending-guard recovery
or independent power-loss proof. The test transport uses real TLS
sockets but is not a new HTTP production route. No production data.
