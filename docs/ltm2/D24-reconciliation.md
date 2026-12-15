# D24 – Conflict, retry and ownership reconciliation

Base: `69cc2993bfbc5a4089180a3b5de0b4fdf01e75e7`.
Synthetic candidate only; Draft PR #296. No product listener, activation,
release, real-data test or operational migration. D19 quarantine and G41
remain independent gates. D66's IB, accounts, groups and broader projections
are excluded. Existing Store operations and S-13 remain authoritative.

## Commit and retry boundaries

P accepts `/v1/sync/ack` only on the existing authenticated D19 socket,
inside the D21 writer scope, pending/committed guard and original deadlines.
The ACK must cover an actually sent prefix, the exact stream/epoch and an
independently supplied local `ClosingAckEvidence` for the actual D20/D23
import commit. The synthetic source reads the hash-verified guarded Desktop
snapshot, including exact immutable envelopes and their commit identities;
it does not echo the network ACK or reconstruct proof from P's outbox.
This fixture witness is not independent anti-rollback evidence for G41.

The original ACK response is stored in `d21_requests` in the same commit.
Known exact older ACKs are no-ops; an unknown lower prefix, changed commit,
over-ACK or cursor beyond an accepted prefix is denied. Retrying the same
request returns its original bytes. Neither a cursor nor a transport success
transfers ownership. Historical events and receipts are retained.

P polls may start at an accepted prefix and return up to 100 contiguous
events per batch. D validates each event and commits one event per existing
Store transaction. A later failure leaves only the actually committed
prefix. A bounded retry recovers the original prefix/commit; no skip or
success is returned for the failed suffix. D intake can continue with a
nonempty P outbox; D delivery proofs remain bound to exact request, response,
batch and committed P receipt. The former total 100-event snapshot cap is
removed; the wire batch and body bounds remain.

## Ownership

An explicit guarded local D24 command can emit only `digital.revoke` or
`reservation.fence`, with an exact generation and stable request/operation.
Revoke additionally requires the imported original claim/loan. Altered
retries and stale generations deny. Neither command changes D ownership.
C64 serializes revoke/fence against authoritative P claim/retain/return.

D imports a revoke return through the existing `loan.finish` path, including
A05 v2's distinct return/completion dates. Its result must match the original
D command/hash, loan/generation and already imported return event, sequence
and final revision. An ordinary return that won the race keeps its original
completion. A result alone cannot release stock.

A complete exact closing ACK allows C64 to atomically surrender and retain
its permanent tombstone. D requires the surrender's exact previously
committed closing prefix/commit, the original handover, closed imported loan
and every issued revoke result. Alternatively, an unused-fence result must
match the exact local command/handover and prove that generation unclaimed.
Only the verified imported proof and the D ownership change plus
`reservation.release` commit together under D20. The release points to the
proof event and this exact D import commit. A guard failure after commit
quarantines the Store; no paper success or ACK is exposed.

P projects release only through existing C64 proof checks. A later digital
allocation needs an explicit new paper-removal confirmation and the next
higher generation. The original freeze/grant, imports, return, surrender,
fence, release and C64 tombstones remain in their journals.

## Physical retain results

P stores the exact D result and source request/hash in additive migration
021. It validates loan/card, committed expected loan/cycle increments and
success/rejection semantics. Result import does not modify or reopen a loan.
A browser retry remains pending until the corresponding live projection,
loan/cycle and account/publisher/auth binding all match; current policy and
original proof deadlines are checked again. Invalidation, a different loan,
stale scope or missing projection cannot yield historical active success.
D-generated invalidation, replacement and result retain their stream order;
a result delivered ahead of the missing prefix is denied without a cursor
jump. No physical return operation is introduced.

## Explicit version boundary; no operational transition

Original v1 schemas, journal bytes, IDs, hashes, sequences, dates, commit IDs,
epochs, guards and watermarks are never rewritten. D23's original schema
and uniqueness constraints remain unchanged. A fresh, explicitly provisioned
v2 D24 fixture has a separate schema constant permitting only validated
revoke return/result pairs to share request/operation IDs. That schema and
D24 capability are included in its guarded registry hash. Existing D23
stores cannot silently opt in by changing constraints; no runtime ALTER,
re-pairing, epoch rotation or journal-reset implementation is provided.

A future operational cutover must be separately reviewed and authorized:

1. Inventory both original guarded v1 journals, credentials, epochs,
   reservations, tombstones and every pending event/ACK; preserve their bytes.
2. Reconcile a complete contiguous v1 prefix with exact commit evidence on
   both sides. Unresolved returns block that prefix and any dependent release.
3. An unimported v1 incomplete return has no business return date. Keep it
   quarantined. Never use occurred_at, receipt day or a reconstructed date.
   Attaching original authoritative closure evidence needs a separately
   reviewed manual reconciliation protocol; this change supplies none.
   Existing completed v1 history and its S-13 interpretation remain intact.
4. Approve an audited version/credential/stream boundary with independent
   G41 restore/fencing evidence before any v2 traffic. No mixed-version
   batch, negotiation, downgrade, prefix skip or reuse of a fenced generation.
5. A new v2 fixture is for tests, not a way to abandon an unresolved v1
   reservation. Production remains quarantined until the separate gates pass.

## Validation and limits

The handoff in PR #296 records exact HEAD, CI links, commands and results.
The tests use only temporary fictional fixtures and actual loopback mTLS.
The developer machine blocks loopback listeners and PyPI DNS; therefore the
full Portal/Linux guard suite must be verified by CI, not inferred from a
local compile or a skipped test. Physical power loss, independent restore,
legacy-binary fencing and platform storage guarantees remain G41 work.

## D24-R1 – concurrent closure and historical receipts

The ACK dispatcher selects one pending reservation in stable card/generation
order per current complete ACK. That surrender advances the P stream;
subsequent reservations wait for the next exact ACK covering that new prefix.
C64 still requires current stream-high == closing watermark. No shared
closing proof is stretched across later, unacknowledged surrender events.

A valid surrender is imported even if an issued D revoke/fence remains in
flight. The existing immutable inbox entry records the pending proof; D
ownership stays reserved. Later command results drain in normal P sequence.
Only after every issued command has its exact source/hash-bound result can
a guarded metadata import commit release. Revoke must be closed/already_closed;
a fence rejection merely settles its command and supplies no closure proof.
Release references the original surrender/unused-fence event and the exact D
commit/prefix through the last required result. Original events and dates are
unchanged. No secondary domain ledger, startup repair or cursor skip is used.

New local commands serialize per generation. An outstanding command blocks
another new fence/revoke; imported return, surrender or unused-fence tombstone
blocks unnecessary new commands. An active imported claim cannot use unused
fence. Exact historical command retries remain no-ops. Previously issued
multiple commands are drained from the original journals. Old candidate
snapshots that already released with unresolved commands fail the guarded
startup audit; no journal rewrite or automatic recovery is attempted.

An authenticated historical poll can return the original ACK only when every
included event matches the committed D inbox byte-for-byte. Its recorded
remote high-waters may predate later P imports or D delivery ACKs. Any new
suffix still requires the current high-water checks. A changed historical
event fails. After the original attempt deadline expires or D restarts, retry
the exact durable request on a fresh current D19 connection, receive its exact
stored response and committed witness, and revalidate the existing prefix.
This grants no new domain access, renews no old source window and never lowers
a cursor. Missing commit/guard evidence remains quarantined under G41.

R1 focused regressions run before the complete Portal suite in the existing
workflow. They cover three simultaneous returns with common ACK, dropped
responses, guarded reopen and all three releases; surrender before one/two
late revoke results; multiple legacy fences; concurrent command admission;
old polls after both journal directions advance; changed or unimported old
suffixes; and quarantine of an old premature-release snapshot.
