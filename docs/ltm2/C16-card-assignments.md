# C16 – Card assignment API

Status: IMPLEMENTERET – REVIEW REQUIRED. Synthetic development only.
Approved base: `6004e33bcbda5c9571744edb449cf0bfe7b6febc`.
Branch: `feature/ltm2-c16-card-assignment-api`. C2 owns review/integration.

## Internal API and authority

`portal.card_assignments.CardAssignments` composes B10 account authority with
the existing B09 policy. Construct it on the **same SQLite connection** as B11
and B62, supply a trusted server adapter, and explicitly opt into `routes()`.
The only route is existing B62 operation `cards.mine`, with exact empty body
`{}`. Identity is supplied by B11 after authentication and crypto binding.
Account, publisher, role, card and loan selectors in that body are rejected.
There is no listener, browser intake route, default authority or default route.

| Internal operation | Authority and effect |
| --- | --- |
| `ingest_desktop(raw_event_bytes)` | Verified A05 D→P event; stage card projection, physical read index, grant or exact invalidation. Returns false for an exact valid duplicate. Caller commits before ACK. |
| `index_digital_loan(loan_id)` | Lookup only. Re-read independent, current P `DigitalLoanStatus`; require exclusive matching grant, generation, handover, projection and account. Update read index only. No claim is created. |
| `mine(policy, verified_session)` | Own active, authorized summaries. Optional internal loan lookup applies the same ownership checks. No file or detail delivery. |

The adapter contract is deliberately internal, following B09/B10's existing
trusted-provider pattern. It is **not a new A05 wire format**. The production
adapter is absent. `SyntheticAuthority` exists only in integration tests; its
pre-authorized event hashes and independent P loan records are in separate test
tables. No browser field, assignment row or boolean in an incoming event is
authority. Its synthetic handover flag is a test substitute, not a freeze proof.

Before a future adapter can be installed it must:

- Authenticate the exact immutable event bytes from the pinned Desktop and
  validate the full existing A05 envelope/payload schemas, direction and hash.
- Verify pairing/epoch, complete applied stream prefix, event ordering, bounded
  freshness, trusted clock and independent anti-rollback guard under this lock.
  C16 pins peer/stream and rejects non-increasing accepted sequences but does
  not implement a common sync inbox or prove absence of omitted events.
- For a grant, prove the exact Desktop freeze and exclusive handover, not just
  the presence of a grant-shaped payload. Projection must already be durable.
- On every read, bind freshness to the exact minimized current projection bytes
  and current authority state, including revocation and scope. No expiry-only
  or cached-proof implementation is sufficient.
- Supply independent current P loan/fencing evidence for digital loans. Never
  manufacture `DigitalLoanStatus` from `assignments`.

All callbacks are trusted, read-only and transaction-bound. No evidence or
session may escape a transaction for reuse by a later operation. Missing or
expired proof denies; no grace period or fallback is installed.

## Ownership and minimized state

Desktop remains authoritative for physical loans. `physical.loan.project`
creates/updates only its owner's physical read index, without generation or
digital grant. Physical return is absent; the existing B09 digital-return
authorization rejects physical scope. Through-review/retain requires a later
authoritative Desktop commit and newer projection. C16 generates no completion.

`card.projection.upsert` and `reservation.grant` never create personal digital
assignments. A future C64 authoritative P loan commit may call
`index_digital_loan` in the same transaction. Reads re-use B09's independent
digital-status validation in addition to its own-loan policy. Disabled accounts,
local deny, changed auth revisions, closed/fenced loans and missing proofs deny.
Pre-auth, recovery-only and incomplete enrollment cannot reach `cards.mine`.

Digital invalidation only closes projection access; it does not close the P
loan or release ownership. Logout and expiry do not free a generation. Existing
digital generation data cannot be overwritten or resurrected. C16 conservatively
refuses physical replacement of a digital projection: safe reconciliation and
ownership transfer are later C64/sync work, not an implicit switch to Desktop.
No timeout, deactivation, logout or disconnected client returns a card to stock.

Incoming addresses, streets and S-12 containers are discarded. C16 never stores,
validates for delivery or serves their contents. Full incoming A05 validation is
the trusted adapter's obligation; an asset schema is not PDF sanitization.
Only `card.base` and required identity/revision bindings are persisted. IB fields
are rejected, flag remains off. Output has card/loan IDs, number/name/area,
visit count/last completion, revisions, issue/cycle dates, loan type and active
status. No account IDs, foreign addresses, IB, secrets or URLs are returned.

## Transactions and linearization

The caller starts `BEGIN IMMEDIATE`; C16 also upgrades the writer lock before
any authority read and uses an operation savepoint. B11/B62 already use this
writer transaction. A failure rolls back projection/index changes, high-water,
event receipt and source cursor together, even if a caller catches the denial.
An outer rollback rolls back everything. Only the outer commit publishes state.
No callback may commit, mutate another database or perform external I/O.

Mutations linearize at outer durable commit after final source/account/deadline
checks. Reads linearize at their final successful current-state and minimum
deadline check under the writer lock. B62 additionally checks the original
request envelope deadline after the handler; expiry rolls back replay state.
Competing writers serialize: an operation is observed before revocation or denied
after it. Revocation does not retroactively revoke a legally completed read.

## Migration and boundaries

Additive `013_card_assignments.sql` is necessary for durable minimized projections,
per-card revision/generation high-water, exact-envelope deduplication and pinned
source cursor. Existing `events`, `cards` and `assignments` remain in use.
Migrations 001–012 are unchanged. Schema 012 upgrade and failed-DDL rollback are
tested. Restart preserves denial and integrity. Restore/clone protection still
requires the independent G41 guard; same-database marks alone do not prove it.

A05 has no D→P event assigning a digital loan to a person; `digital.claim` is
P→D. C16 does not reinterpret grant/projection as an assignment or introduce a
Desktop digital-assignment wire event. If future sync needs that behavior, C2
must resolve it through the approved contract process. Existing B09 group/calendar
and B10 reactivation/replacement/freshness-refresh contract gaps remain deferred.

C64 owns the full claim/reservation/reconciliation state machine and later
return-to-stock transfer. C17 owns details, PDF/S-12 and safe file delivery.
Common inbox/outbox, mTLS, Desktop integration, retention/restore, production
trust/clock and all external gates remain out of scope. C13–C15/C63, passkey,
OTP/mail, frontend, release flows and Desktop data are unchanged.

## Verification

Use only synthetic data and temporary databases:

```sh
python -m unittest discover -s tests/integration -p test_portal_card_assignments.py -v
python -m unittest discover -s tests/integration -p 'test_portal*.py' -v
python shared/contracts/v1/validate.py
python -m pip check
python -m unittest discover -s tests/integration -p test_package_isolation.py -v
```

Tests cover own digital/physical reads, foreign session/list/lookup, manipulated
bindings, closed/revoked/fenced loans, grant without personal assignment, physical
claim/return denial, pre-auth/recovery, event duplicates/revisions/source/hash,
invalidation targets, physical retain projection, rollback, controlled-clock
expiry, concurrent update/revocation, restart, 012 migration and protected JOSE
B11/B62 calls including replay, exact-body rejection and logout without release.
The encrypted integration uses the existing synthetic passkey verifier seam;
actual WebAuthn/Chromium regression remains in the unchanged B12 workflow.

Local macOS/Python 3.13 has pinned crypto/WebAuthn wheels; targeted domain tests
run there. Full portal/A05 checks require unavailable local FastAPI, Starlette,
Uvicorn and jsonschema dependencies. The unchanged PR workflows install the full
pinned environment, run portal/A05/package isolation and actual Chromium tests.
Record exact results and tested commit in the PR/C2 handoff; local dependency
failures and skipped browser tests must not be reported as passes.

## C16-R1 revision

A newer authoritative card revision updates both `cards.number` and
`cards.card_revision` in the same operation savepoint as projection/index/event
state. An unchanged revision cannot change the persisted number, even before a
first projection. Unique-number conflicts and outer failure roll everything back.

Digital index updates retain the original projection, P loan status and account
freshness proofs. After the final account callback, all original proofs and the
final account proof are checked again without further authority callbacks.
A refreshed proof cannot extend this operation's original authorization window.
Clock-advance tests expire each original proof independently at its exact deadline
while the other proofs remain valid, for both index insertion and update.
