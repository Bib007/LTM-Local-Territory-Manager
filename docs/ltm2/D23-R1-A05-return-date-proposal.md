# D23-R1 — A05 return-date correction (proposal only)

**Historical R1 proposal. D2 approved the scoped contract correction in D23-R2.** See the [normative A05 v2 amendment](A05-contracts.md#d23-r2--normativt-tillæg-for-a05-200-syntetisk). Operational transition remains unapproved.
D23-R1 deliberately keeps all A05 1.0.0 schemas, pairing, existing journal
bytes, event IDs and wire validators unchanged.

## Problem

A05 1.0.0 `digital.return` contains `completion_date` only when
`complete=true`; no business return date is present for `complete=false`.
The envelope `occurred_at` is audit-only. Desktop receives events later and
must not substitute the receipt day. Portal currently writes
`assignments.closed_at` when committing a closure; neither that DB field nor
a calendar date derived from it is currently a D-visible A05 return payload.

The existing Desktop `loan.finish` takes one business date; its S-13
completion and loan closure can be distinct. R1 introduces the local
`return_completion_id` linkage (explicit null for a non-completing return;
missing key = historical data). It does not solve the missing wire date.

## Proposed exact contract: 2.0.0

A mandatory property changes the accepted payload language, and 1.0.0
uses closed schemas/exact version matching. Propose **2.0.0**, not a silent
1.0.0 edit or an optional field that leaves the date ambiguous. Keep v1
schemas as immutable historical validators; create a separately reviewed
v2 contract bundle (events/messages/examples plus A05 amendment).

In the v2 `digital.return` payload add:

```json
{
  "properties": {
    "return_date": {"type": "string", "format": "date"}
  },
  "required": ["return_date"]
}
```

This is a delta to the existing closed payload; all existing required fields,
identities, hashes, conditional completion and revoke rules remain. Both
ordinary and revoke-generated return events require an ISO calendar date
YYYY-MM-DD, not a timestamp or a nullable field. The versioned message
envelope references the v2 payload.

- At the **first authoritative successful P closure transaction**, capture
  one trusted server instant and derive its service day with the agreed,
  provisioned service timezone (A05 pilot Europe/Copenhagen). Persist that
  instant as the authoritative closure timestamp and include its day as
  `return_date` in the same committed event. Do not accept it from the
  browser, derive it from `occurred_at`, recompute it on retry, or use D's
  reception date. A failed clock/calendar configuration or a future or
  backwards closure day relative to the current loan cycle must fail closed.
- `complete=false`: no completion ID or date; D closes on return_date
  through loan.finish with complete=false; no completion/revision of the
  completed cycle. S-13 records the uncompleted allocation.
- `complete=true`: completion_id and completion_date remain required.
  Proposed rule: cycle_start <= completion_date <= return_date, and retain
  A05's inclusive previous-completion floor. The return_date is the actual
  closure service day; an allowed earlier completion_date is not overwritten.
  D must extend the existing loan.finish domain operation with an internal,
  validated split completion/closure date path, not introduce a second
  report engine. Existing paper/UI calls keep their current single-date
  behavior. Record final completion identity separately from both dates.
  R1's report suppresses the extra allocation when the explicit linked
  completion exists; after v2 the dates can differ, so that predicate must
  be identity-based (the linked completion must belong to this loan; date
  equality with return_date is not required). Retain's rules are unchanged.
- Revoke uses the same authoritative closure path and return_date when it
  actually closes a loan: complete=false, revoke_request_id, no completion.
  already_closed refers to the original event, original date/complete value
  and sequence; it must not emit a second closure or synthesize new dates.
  No revoke/fence/surrender/release authority is added here.

## Validation and pairing impact

Before approval, leave all D19–D23 runtime contract checks at 1.0.0. After
approval, update **together**: shared v2 JSON schemas/strict semantic
validators and fixtures; C18 ordinary/retry closure, C64 common closure and
C64 revoke path; D21/D22 poll/exchange and D23 version-dispatched event
validation; D20 journal verification; pairing provision/challenge/redeem,
credential binding, peer hello, exact request/batch/version checks,
contract metadata, fixture manifests, JOSE profile version bindings where
they use A05 and regression expectations. A v1 peer must reject v2 before
mutation and vice versa. No negotiation or downgrade to obtain acceptance.
Use a coordinator-approved coordinated cutover; do not silently re-pair,
reset watermarks, reuse a fenced generation or change epochs. Credential
and stream transition rules and independent restore evidence must be
approved with D24/G41 before any operational rollout.

## Existing journals and cutover

- Never rewrite original canonical event bytes, payload hashes, event IDs,
  request/operation IDs, sequence, commit IDs, epoch or journal heads.
- Historical v1 records remain verifiable with the original validator.
  Do not reinterpret a previously imported completed v1 return or change
  its historical report. Mixed-version batches are not permitted under
  current A05 identity rules. Establish an audited, fully reconciled v1
  prefix and explicit version-transition boundary before sending new v2
  traffic; historical records stay in the original journal.
- An unimported v1 incomplete return has no sufficient business date in the
  wire event. Keep it quarantined; no ACK beyond the missing event, no
  invented date, no automatic skip/release. If exact authoritative Portal
  closure evidence (e.g. original committed closed_at with the matching
  event/loan/request and provisioned calendar) is available, a separately
  reviewed D24 reconciliation protocol could attach that evidence without
  altering the original event. If evidence is insufficient, manual
  coordinator-approved reconciliation is required; this proposal does not
  authorize that process. The transition must not bypass unresolved v1
  prefixes. v1 complete=true keeps the existing D23 compatibility mapping
  of the original completion date, not a newly invented return day.

## Acceptance matrix for the later implementation

- Strict v1/v2 schema and pair/hello/batch mismatch; missing/extra/invalid
  date and contradictory complete/revoke fields denied without mutation.
- Ordinary complete true (same day and earlier completion), false, revoke
  close and already_closed; time zone and midnight 31 Aug/1 Sep; delayed
  D receipt across service year; backwards/future closure; no completion
  when false; stable explicit final completion identity when true.
- Commit-before-ACK; failed commit, lost response, exact retry (same bytes,
  timestamp, business date, IDs), changed request denied, restart.
- Golden v1 journal hashes, legacy S-13, no migration of original bytes,
  no mixed-version or unproved prefix and no release on a version change.

## R1 implementation boundaries

Physical retain rejection is a D20-guarded outbox result correlated to the
original request ID/hash in the same transaction as the inbox row. Known
historical D-issued physical projection evidence is required; unknown
targets or invalid transport are not acknowledged. A rejected request creates
no completion and does not change domain records. D24 owns Portal result
consumption and general conflict/retry reconciliation; D66/F33 own real
account/authorization authority. No production activation; G41 remains.
