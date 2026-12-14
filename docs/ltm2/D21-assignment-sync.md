# D21 — assignment sync foundation (incomplete, review required)

Exact base: `a19559efd27885c4659a5151f4baf60acf4676d8`. This draft is intentionally not an operational
synchronizer. D19's unconditional production quarantine, G41 independent
restore evidence, D20's guarded transaction boundary and A05 schemas are unchanged.

## Implemented

- Local-only initial prefix snapshot of the verified synthetic D20 journal.
  D19 rechecks the exact socket credential before and after the Store-locked
  snapshot; identities must match the durable D20 state. No network sends,
  cursor updates, ACK import or Store write bypass.
- Portal read-only A05 hello/exchange/ack preflight: exact request/batch/event
  binding, pinned stream IDs, closed local schema, direction/allowed event
  family, JCS hashes, sequence range, duplicate event IDs, envelope revisions,
  cursor/ACK bounds. An old range is only a retry candidate, not an accepted
  duplicate. A mixed old/new range is conservatively denied; the later durable
  receiver must implement retry semantics.
- Synthetic tests for preflight and a D19 real TLS/D20 committed prefix,
  including restart and the unchanged production denial.

## Blocking contract discrepancy

D19's `PairingRegistry._instance` binds Portal's instance ID to
`Binding.portal_id`. A05 D→P wire envelopes use Desktop's installation ID
and Portal's peer ID. D20 emits this orientation. In contrast,
`CardAssignments._envelope` currently compares the *sender* installation ID
to Portal's local instance ID. C16 stores the wire peer as `c16_source.peer_id`;
C64 `_append` assumes that value is Desktop and reverses the IDs again.
C64 command handlers and C65/card-delivery joins depend on this convention.
A wire rewrite would break the exact envelope hash and authentication boundary.
An explicit compatible correction of these internal identity assumptions and
regressions across C16/C17/C18/C64/C65 is required before application intake.

## Not implemented / must remain blocked

No transactional Portal inbox/durable ACK result or guard commit, D20
freeze/grant or physical projection producer, new assignment or claim
authority, retry commit-ID proof, or D/P exchange loop. No domain mutation
is performed by this draft. The local preflight is not a guard or freeze
verifier, and a syntactically valid ACK is not a commit proof. Neither helper
is mounted on any listener. D24 and D66 ownership is unchanged.

Required next work: correct the C identity semantics without weakening
existing authorization; add a transaction-bound common inbox and local
pending/committed guard; generate minimal projection/freeze/grant events
through a narrowly authorized D20 ticket; prove durable ACK, lost ACK and
crash/error cases, original deadlines and no double issue. G41 still gates
production. Do not merge this incomplete draft.

Local checkout/network access unavailable in this execution environment.
New tests have been authored; actual results must be taken from exact-head
GitHub Actions. No claims of completed integration or passing tests.
