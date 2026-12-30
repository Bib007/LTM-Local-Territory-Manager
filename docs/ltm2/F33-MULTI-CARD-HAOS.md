# F33: extending the digital folder beyond one card

The normal HAOS Beta pair currently verifies one card handoff, including a
two-member group offer, one winning claim, retain/return, and persistent paper
hold. Local Desktop staging may list several cards. That is not the same as
having published a digital folder of several cards. Do not mark the latter
complete from the one-card journey.

## What must remain unchanged

- Both applications keep their identity, current journals and login.
- A paper hold persists when either app stops, or a stale Desktop workspace
  backup is presented. A missing network receipt does not release paper.
- A published card must have a durable Portal receipt. A cache or only the
  Desktop reservation is not publication evidence.
- Every list/detail/action checks the current account and its entitlement to
  the exact card generation. Receipts for other cards cannot advance it.

## Where the existing operation stops

1. **Paper:** `distrikt/app/haos_normal_desktop_issue.py` reserves through an
   exclusive, fsynced `paper-handoff.json` outside the main working profile.
   `available()` refuses a new operation after the first hold. Trying a second
   low-level freeze also rolls back its card mutation without changing the fence.
2. **Journal:** `haos_shared_group_sender.check_empty_shared_group_pair` checks
   that both witnessed journals are still empty. `shared_group_offer` and
   the HAOS adapters bind their offer to event span 2–4 (plus an optional fifth
   member event). The reader pins exact receipt commit IDs, and
   `SharedCardSource.from_shared_offer` requires exactly one projected card.
3. **Independent witness commitment:** D20's `registry_sha256` already covers
   the historical reservation binding rows and all their digests.
   But the normal shared-group proof consumed by Portal checks the selected
   binding against `targeted_tail_sha256`, which is only the latest binding.
   The current normal message does not provide a verified membership proof
   for an earlier public offer. Removing this equality or exporting raw
   Desktop registry rows would not be a valid solution.
4. **Read and receive:** The normal browser slot selects the one offer at
   sequence 2. A normal receipt verifies the one card, exact account and the
   corresponding one-claim history. Core C64 models reservation generation
   per card; its shape alone does not provide a normal multi-card HAOS route.

The exact failure is exercised in the witnessed HAOS card-account test with a
second eligible, preselected card. The test verifies immutable first-card
fence and both committed journals; the second card stays untouched. It also
continues to sign in and complete the original shared card.

## Additive implementation order

1. Introduce a versioned normal adapter for multiple offers under the same
   independently witnessed card journal; legacy one-card behavior remains
   selected until both roles advertise and prove the new format. Reserve a
   bounded, stable **card generation** identity, not ordinal position in the
   desktop list.
2. Commit an ordered manifest of the reservation bindings and delivery
   references in the guarded state. Each entry must bind the native card ID,
   generation, event span and binding digest, without adding publisher
   records to the witness service. Compare the manifest against both the
   known guarded predecessor and the new stored pointer. The legacy
   single-entry projection must verify against the exact saved tail and
   initial receipt; do not infer missing bindings from it.
3. Introduce per-card paper fences, outside the restored profile, with
   independent durable allocation. Preserve the old fence unchanged as the
   first item's migration evidence. Do not activate a second hold until
   rollback/startup rules ensure a previous binary cannot ignore it. A
   newly upgraded profile or applicant UI is not enough to prove that rule.
4. Stage and deliver one new verified group-grant batch on the next
   acknowledged prefix; retain and check existing receipt mappings. The
   ordinary browser reader may list a bounded number of entitled offers.
   A claim, detail request or return must select a single exact manifest
   entry. Process incoming receipts by whole-stream sequence so an event
   for one card cannot stand in for a gap or event from another.
5. Prove upgrade in isolated Supervisor starting from the exact published
   older pair with one active loan and its original key. After upgrade, add
   a second card, claim both under authorized group scope, then retain one
   and return the other in interleaved order. Check that unauthorized users
   cannot see either card, that no old receipt is rewritten, and that
   interrupted publication, stale restore, replay and unavailable Portal
   never allow paper double issue. Keep both data versions independently
   witnessed throughout.

A separate second instance with its own path and stream could preserve the
single-card proof unchanged, but also needs a second independent witness slot
bound to that lane, per-card paper rollback rules, and an aggregate browser
projection. The existing card-marker endpoint has one observed pair;
pointing a new lane at it would conflate two unrelated journals. No such
second instance is provisioned or enabled by this characterization.

The unmounted `portal/haos_offer_catalog.py` proof-shape prototype is read only.
Its tests select either card after the second is appended to a synthetically
pinned catalog, and reject tampered bindings, wrong streams, stale watermarks,
duplicate/overlapping spans and misuse of a single-card tail as a catalog pin.
It does not change any on-disk schema or accept made-up authority. The next
integration must establish the new digest inside a versioned guarded Desktop
state and independently negotiate that exact state before using the reader.


### Opt-in guarded metadata checkpoint

The unmounted Desktop catalog migration adds a versioned digest of the already
acknowledged one-card catalog through the existing guarded transaction. It
requires the exact negotiated Desktop marker, refuses unpublished entries, and
does not add an event or change Portal's pointer. The paired fixture opts in
explicitly after a retained cycle; independent workerd verification advances
the Desktop revision, rejects the old exact pointer pair, and still allows
the same active card to be read and returned. There is deliberately no command
or HA option to perform this migration on a user's existing data while
multi-card rollback and publication are incomplete.

### First paper hold mirror

The optional local migration can mirror only the existing legacy fence into
its private per-card path. It leaves the old bytes and inode unchanged and is
safe to repeat. The paper check honors either format without clearing either.
The tests deliberately restore a workspace with no per-card hold field and
confirm that the independently stored hold still blocks it; another normal
paper card remains issuable. A misplaced copy and a mismatched catalog entry
are denied. No current path adds a second fence. A future multi-card writer
still needs a downgrade/startup barrier so an older binary cannot ignore
future per-card records.

### Paired preflight and staged downgrade floor

Both applications now have an unmounted capability exchange. It uses their
existing authenticated card link, a per-exchange challenge, and the exact
legacy Desktop/Portal pointers checked against the independent witness at
entry and exit. It exchanges no card, invite, account or backup data. Opt-in
operators may stage a descriptor for each role; both installed legacy slots
stay byte-for-byte unchanged. The staged descriptors are bound to that exact
pair and explicitly disable publication. Advancing either journal invalidates
the preflight; it is not permission to use a newer snapshot.

On both role-specific disposable copies, the real legacy slot loader accepts
the original descriptor and rejects the candidate descriptor as an unknown
format. A separate staged Desktop paper floor requires the preserved
per-card mirror of the exact legacy hold. The old paper check rejects it even
for an unrelated paper card, rather than opening a route to issue from an
older working copy. These stages are not installed; they do not prove an
atomic cross-device cutover, and restoring an entire older deployment volume
is not equivalent to restoring a working-profile backup.

The next write cannot safely reuse the read-only capability or the legacy
one-offer code. Distinguish an independently supervised activation/cutover
ticket from this preflight; only a verified, durable barrier in both roles
and an admissible next offer can enable per-card writes. The paired test
continues to reject the second offer and preserve the original loan today.

### Durable private cutover rehearsal

The unmounted coordinator now performs an actual local slot-file transition
on each role over one authenticated paired link. It archives the exact old
bytes, binds the already verified card checkpoint to the same V1 account-pair
identity, and writes a durable pause before changing the installed files.
Normal card startup and Desktop paper operations deny while paused. The
staged paper floor is installed first on Desktop, and both roles acknowledge
their local exact file changes. Even a completed install remains paused
and explicitly non-publishing.

A shared explicit rollback is accepted only with the same unchanged
checkpoint, role pinning and exact recognized old/new bytes. Both roles
restore original slot bytes and the original paper fence before acknowledging
legacy recovery. An unpause interrupted on one role may be repeated from the
exact persisted rollback receipt; the same transaction cannot start over
after rollback. The independently witnessed fixture exercises failure after
only Desktop's paper barrier is present, and again after only one role has
unpaused. It also checks that the original retained card still returns after
legacy recovery. No complete-volume rollback or hardware restart was
performed. To activate beyond rehearsal, wire the quiesced operator
entrypoint, solve full-volume rollback semantics in the deployment service,
and prove next-span receipts and per-card publication before allowing another
hold.

### Proven next-span receipt in the targeted fixture

The isolated V2 verifier now has an explicit test-only next-targeted-span
capture. The normal and default fixture first-span rules are unchanged.
Separate authenticated Desktop and Portal journals and the local independent
workerd witness admit one exact acknowledged prefix followed by the next
contiguous three-event offer. The receipt adopter checks the independently
witnessed Portal commit, the same authorized target on two distinct card
generations, first reservation and active loan continuity, and no movement
of the older receipt. It rejects the first card's receipt for the second
span and a replay into an already advanced cursor. The authorized member
can claim both cards, a different account sees neither, and the
first Desktop loan survives the second adoption and journal reopen.

This deliberately proves the account-targeted next-span contract, not an
activated shared digital folder. A future normal shared receipt must
additionally match the versioned per-card group binding manifest, persist the
per-card paper hold at the coordinated cutover floor, and replace the old
span-2–4-only group acceptance with an independently checked contiguous
batch admission. No real peer or user installation invokes this fixture.

### Proven follow-up shared-group draft

A separate disposable scenario creates—not sends—the next group offer. It
requires the actual independently witnessed first group offer and two
acknowledged members at watermark 5, reads the exact first offer from its
pinned catalog entry, and rechecks the current Desktop publisher's group and
approval. The fixture-only copy gate accepts just one exact new card record.
A per-card paper fence is appended in the disposable profile; the first
fence and existing active loan stay untouched. The guarded Desktop stager
then commits the new group's three-event offer at 6–8 with a distinct card
binding and the same approved group. The first signed offer is still present
byte-for-byte, Portal's guard does not change, and Desktop's acknowledged
watermark remains 5.

The normal group sender still refuses that new span. Its reader also cannot
serve the first card against the legacy one-card snapshot while the second
span is pending. Therefore the isolated draft must not be enabled as a normal
feature. The next step is a combined catalog proof on the normal peer link
that serves the independent **acknowledged subset** while separately
committing the next pending group offer and validating its exact receipt
before advancing the catalog. No draft or hold has been enabled on real data.

### Proven acknowledged read and next Portal receipt

The unmounted fixture now verifies both exact offer bindings against the
current independent Desktop pointer, while exposing only the acknowledged
first card to the existing browser read adapter. The paired mTLS/workerd
scenario reads the original active assignment before sending the second
offer. Portal accepts the second group batch 6–8 and issues its durable
receipt for the exact offer bytes. An exact retry returns the same
receipt. When Desktop has not adopted that receipt (watermark remains 5),
a fresh paired read still returns the same active first assignment and no
new available card. Both Portal group bindings are present, and neither
original loan row moves. The normal single-card reader rejects the new
snapshot rather than approximating the result.

Still required before activation: Desktop's guarded adoption of that shared
receipt, activating the per-card catalog on both roles, and the actual
multi-card browser journey after adoption. No live profile has changed.

### Proven Desktop adoption and two actor-scoped card reads

The isolated fixture now records the exact 6–8 receipt in the Desktop
delivery journal and moves its witnessed catalog from the one-entry read-only
format to the two-entry **fixture** format in the same guarded transaction.
A mismatched Portal guard digest leaves the acknowledgment floor at 5. The
committed transition does not change domain rows or the journal event head.
The second offer is readable and claimable by the other approved publisher,
not by substituting the original actor's session in that scoped request.
Fresh Portal guards still serve each actor only their own active assignment
after the second claim. Reopening the exact Desktop workspace checks the
independent paired witness and preserves the original loan and ACK=8.

This does not activate the cutover. The two-entry fixture still assumes
exactly Desktop stream 8, two initial grants and one membership update.
It does not prove a future membership change, second-loan Desktop progress,
or same-actor multiple active loans and combined list responses. The paired
cutover descriptor remains paused; no shim may mount this fixture as a
normal browser or card route.

The same-actor list is now separately proven in the unmounted fixture.
One guarded read chooses exact per-card audience proofs from the two
acknowledged entries. The publisher who retained the first loan can claim
the second; their combined `Mine` contains both exact loan IDs. The other
publisher cannot reuse that session/envelope and sees no loans under their
own valid paired scope. The cross-card proof context is read-only and
request-local; action dispatch still uses the selected single-card proof.

The paired fixture now also imports the second claim to Desktop. Portal
replays from cursor zero (its acknowledgment rule is not bypassed), checks
that the already-adopted first-loan prefix matches byte-for-byte, and
authorizes exactly one new claim for the selected second catalog entry.
Desktop verifies the ordinary poll receipt and deduplicates the prefix;
an altered prefix changes no Portal guard, and exact replay creates no
second Desktop loan. Both Desktop loans remain active after guarded reopen.
This does not prove a terminal return for the second card or activate
normal-window progress routing.

The reader now derives its acknowledged frontier from the two exact offer
spans and the witnessed manifest, and checks each bounded intervening
authorization against the Portal event receipts and current group tables.
An additional contract test checks a non-6–8 frontier and rejects mismatched
tail, watermark, or digest. The real paired fixture still stages and adopts
6–8; this is reader support, not evidence that the sender can stage arbitrary
later spans.

Do not turn the cutover's pause marker into a feature flag. The installed
descriptor intentionally lacks an active paired format, the legacy paper
parser refuses it, and current normal transport only carries one offer.
Before any private normal activation: (1) pin the approved operator,
profile, staged card, and exact paired account/card witnesses for each
new hold; (2) install a dual-role active version with a startup barrier
through interrupted writes and a forward recovery path once either
journal has advanced; (3) route the catalog's actual scoped list, claim,
retain/return and Desktop import; (4) project those results per card into
the Desktop UI without discarding either independent paper fence. A
synthetic or fixture-only route success does not meet these launch gates.

### Dual-role read-only boot trial

The existing installed paused descriptors now have an explicit, unmounted
read-only boot protocol. Each side durably records the exact install-receipt
digests for both roles and their matched card/account identities and witness
pointers. Fresh challenges on the existing authenticated connection compare
both installed states and journal digests before lending a compatibility
slot to the read-side source. A valid legacy shared card projection can then
be checked against the actual independent Desktop witness without rewriting
either journal. One missing boot receipt fails closed; the legacy parser,
paper fence check, and guarded Portal writer remain disabled. Rollback
restores the original bytes and permanently disqualifies that boot journal.
The process was exercised in the actual paired mTLS/workerd checkpoint
fixture, not a production launcher. This lease is only for the unchanged
pre-publication checkpoint; it is not a two-card production activation.

The private startup dispatcher also recognizes an explicit **fictional
readiness probe**, only when the isolated host supplies the exact trial
composition. It observes an actual pending verified browser account scope
without claiming that browser request, matches the live paired boot,
validates the committed receipt and active publisher/group in the read-only
Portal registry, and responds with readiness only. The mTLS fixture checks
absent peer participation, absent browser lease, mismatched group, and
legacy/no-trial startup. No browser content is served by this probe, no
normal launcher opts into it, and neither witness pointer advances.

The isolated startup handoff can also run the existing protected browser
read handler on its owning browser worker. It opens Portal in SQLite
`mode=ro` with `query_only`, reacquires the slot lock, independently
reobserves both card pointers and exact installed bytes, and rechecks the
original browser worker's B11/V1 account gate. C17/C64 supplies the own-loan
result; no raw SQL response or browser write route is supplied. The paired
integration exercises the actual lease and read operation across workers,
denies a foreign session and a claim, rejects publication after the scope
changes or closes, and keeps both checkpoints unchanged. Launcher opt-in
remains fixture-only and uses the legacy one-card checkpoint compatibility
trial, not normal active multi-card rollout.

The adopted second catalog entry now has a complete retain/return lifecycle
in the paired fixture, not the normal launcher. Its signed browser action
cannot target the first card. Retain advances only the second cycle; return
closes only the second loan. Portal signs a pure poll covering the already
verified first-loan prefix and imported second claim plus the exact second
retain/return suffix. Desktop adopts and deduplicates that receipt, reopens
with the first loan unchanged and the second closed, and still enforces the
second paper fence. The normal paired writable descriptor, per-card Desktop
UI projection, and normal HAOS activation gates remain deliberately closed.

At the acknowledged two-card fixture checkpoint, both roles now durably
agree on an append-once activation floor keyed to the exact card/account
pair, pinned streams, catalog digest and watermark, and independent
journal pointers. One interrupted prepare leaves no committed floor;
both roles later reproduce the same bytes and cannot replace the floor
with a different transaction. The floor is evidence, not a startup flag
or a reusable write grant: advancing either journal still requires a
separate live typed lease and predecessor proof.

The isolated action dispatcher selects one exact acknowledged card,
generation and pair of revisions from the protected browser request,
regardless of catalog entry ordering. Actual claim/retain/return and
refresh use the existing protected domain routes and keep the first
active card unchanged; an unrelated actor or stale target is denied.
This isolated adapter is not mounted by the normal browser/card dispatcher.

The immutable floor also has a bounded, forward-only paired trial: both
roles persist identical intent which pins the existing cross-role event
prefix and each role's untouched first-card ledger/projection. After the
second-card retain/return, both exact local journals must contain the same
two canonical events, unchanged earlier prefix and unchanged first card;
both latest pointers must advance. Removing one role's child receipt to
simulate an interrupted finish allows only reconstructing the same
receipt; swapping the selected card or trying to reopen the old floor
fails. This trial does not activate a new slot format or route and is not
a general successor journal for arbitrary customer actions.

At that exact child checkpoint, a separate paired installer can now place
a durable legacy-incompatible **paused** descriptor on both roles. The
Desktop installer cross-checks both paper holds against their exact live
outbox identities and archives the former singleton descriptor unchanged.
After one role pauses and the link is interrupted, no role is activated;
the exact paired retry installs matching descriptors and an old slot or
paper parser rejects those bytes. Publication stays disabled. This proves
a downgrade barrier at the later checkpoint, not a normal writer boot or
a generalized subsequent update.

The ordinary private `_BROWSER_READ` opcode now has a default-off,
explicit fictional child reader composition. It accepts both catalog entries
only after a fresh reciprocal startup challenge from the exact installed
child slots and their independent current witnesses. Existing protected
browser handoff runs the C17/C64 query in the browser worker's read-only
transaction and resolves details/S-12 by the exact card and its still-owned
loan. The tested first card stays readable after the second's terminal
receipt; a closed-card detail request, foreign session, stale handoff and
mutation are refused. This is a query-only allowed mode, not a writable
production activation. Making a child writable requires a separate active
descriptor and a restart-safe successor reservation/commit mechanism for
ordinary browser requests; the single rehearsed terminal successor cannot
be substituted for that release gate.

The isolated catalog action dispatcher now reserves an append-once Portal
intent before its existing C17 claim/retain/return call. The intent binds
the exact browser request IDs, body digest, actor, card/generation and
revisions, and its acknowledged shared catalog commit. Outcome recovery
must find that reservation, the exact stream event, and the original C17
receipt under the independently verified Portal guard. It does not replay
the action. The same canonical events are checked after authentic Desktop
adoption, and the independent paired child receipt still reconciles an
interrupted one-role finish. This does not yet compose a general two-role
per-action lease into the writable normal startup: that route remains off.

Each claim, retain and return in the paired fixture now also has an
independent per-role settlement receipt. Portal rechecks its exact C17
receipt and outbound event under its current read-only guard; Desktop
rechecks the separately adopted D23 event. Neither borrows the other's
local proof. The pair exchanges the same request/event digests and current
pointers before persisting the reply. Dropping one role's receipt and
retrying reproduces identical bytes without reexecuting the action.
This is settled-action evidence, not an ordinary writable startup permit.

The ordinary private browser branch also supports a separately provisioned,
default-off **after-write reconnect** at this exact child checkpoint. Both
roles must persist the same latest settled return receipt linked to the
child's exact canonical event and both current pointers; a different or
missing action/role receipt refuses startup. A fresh reciprocal challenge
pins that reconnect record alongside the installed read-only slot. The
browser worker rechecks it before rendering and publication. The paired
test removes one record, observes denial, restores only the same durable
bytes via the two-role installer, and then performs the regular protected
browser read. This closes reconnect for the tested read flow only. It
does not authorize an ordinary write from the publication-disabled slot.

The isolated post-write child now has an explicit versioned **one-retain
writer descriptor**. Both roles derive and install it from their exact
active child/floor and settled return receipts, its approved V1 retain
bytes/actor/card, and witnessed pointers. A fresh reciprocal admission is
mandatory. Partial prepare cannot admit a writer; old slot and paper
source readers still reject the installed structure. The private ordinary
browser route defaults to query-only; the test fixture alone injects this
one-shot mode. The normal protected browser handler tests a wrong request
without consuming intent, then commits the approved retain on the first
card through C17/D21 and rejects replay. Publication/new holds remain
disabled and no later general writable session is mounted. Arbitrary
successor adoption and ordinary Desktop refresh after this new write are
not covered by the one-action descriptor.

The isolated ordinary browser path now also proves a bounded writable
successor. The first mounted retain settles into both journals, then a
fresh reciprocal reconnect admits a separately provisioned return on the
revised active loan. The old retain grant cannot be reused. Both operations
run through the ordinary private browser opcode, emit exact authenticated
receipt-only polls, and are adopted exactly once by Desktop. Both paper
holds stay in place; a guarded reopen sees both loans closed. This is a
two-action fictional demonstration, not yet an open-ended publication
flow or a production active-mode configuration.

The second mounted action no longer requires predeclaring exact browser
request IDs. A genuine Desktop operator permission check, acknowledged
publisher approval, held card identity, both witnesses and short lease
produce a bounded paired setup. In the ordinary private browser opcode,
the first authenticated authorized action within that card/actor/operation
scope binds its actual envelope and consumes the grant. Treat this as one
operation per approved checkpoint: unknown operator credentials and
unapproved action types fail; the isolated return round trip and Desktop
settlement are verified. No active production setting, open-ended successor
loop, or normal second hold/publication is included.

One approved operator scope can now carry across its exact first mounted
settlement without asking the operator to approve the next choice again.
Desktop revalidates the still-live original login, publisher permission,
held card and current pair; the original issued/expiry bounds and both
allowed operations are unchanged. The ordinary browser chooses and binds
an authenticated retain followed by a distinct return only after each
fresh reconnect. A stale retain request or wrong card version is rejected
before consuming the next lease; both current receipts are reconciled. The
test is still limited to one bounded successor and does not add the normal
Desktop new-card hold or publication selector.

The Desktop application now owns an explicit isolated second-card selection
and hold entry point. It refuses opt-out, missing physical confirmation,
foreign peer or publisher scope, and stale checkpoint; it uses the real
Desktop-role independent witness, configured paper-card approval and
existing authenticated private card socket. The existing first hold and
loan are preserved. Its result is a draft with an independent hold, never
a publication receipt. The following paired test sends and adopts the
actual second offer; a normal Desktop UI button and normal complete sender
startup dispatch are still not enabled.

The isolated Desktop sender and normal private Portal startup dispatcher
now exchange the bounded second-card offer behind explicit provisioning.
The Desktop physically confirmed independent hold is sent over the
already authenticated card channel, matched to a live V1 publisher and
both witnessed journals, and acknowledged by the actual Portal inbox.
Retrying after a withheld Desktop ACK sends the same offer and returns
the same committed guard and receipt; only a fresh Desktop comparison
and the exact receipt make its catalog entries acknowledged. This is
normal private transport composition for the isolated opt-in, not a
normal user-visible Desktop selector or open-ended publication policy.

The actual Desktop Portal page now has a second same-group choice backed
by its existing authenticated preview/issue endpoints. The explicitly
provisioned fictional launch arm compares the exact first guarded
checkpoint before the page shows the choice, checks again on preview
and issue, and keeps the existing one-time operator confirmation and
required physical paper-removal confirmation. It does not expose a second
choice without the paired arm. The guarded private send acknowledges the
second card before the UI displays it as published; a lost receipt keeps
paper blocked. The integration uses the actual Desktop HTTP server, cookie,
CSRF, state, preview and issue handlers, actual authenticated mTLS and
workerd, and fixture-provided HAOS transport/addresses. No ordinary
installed live add-on or open-ended successor has been enabled.

## Supported isolated installed opt-in and current capacity

The isolated Beta6 Supervisor option is `fictional_catalog_followup`,
off by default in both Desktop and Portal. Enable it on both add-ons only
for an existing approved fictional normal paired installation, with
`congregation_peer_transport` enabled, then restart both. The normal
Desktop launcher accepts it only after existing-profile admission; Portal
accepts it only in its paired fictional deployment. Desktop verifies the
already acknowledged first shared card (both floors at 5) against the live
Portal, preserves and mirrors the existing paper fence, and migrates only
the catalog metadata under the exact paired witness. The same preparation
runs after the first group acknowledgment if that does not exist when the
option is enabled. No hand-written `catalog-followup-v2.json` is read or
required. Unsupported, stale, unpaired, or one-sided opt-in leaves the
second-card choice hidden; successful readiness enables the normal
operator review and confirmation.

The tested normal-path capacity is **two simultaneous catalog entries**.
The standalone digest's 20-entry bound is not a product capacity: Desktop
second staging/adoption still requires 5→6–8, V2 state only accepts two
entries, the transport carries two explicit offers, and the mounted
successor is a bounded retain→return transition. Expansion should be
versioned, not achieved by deleting those checks. It requires a jointly
verified manifest with every exact acknowledged offer and hold, bounded
per-card transport and protected policy selection, generalized action and
receipt continuation, and a tested third-card migration/rollback matrix
covering unchanged loans, anti-downgrade and incomplete receipt recovery.

**Installed release gate:** configuring the Supervisor option is not
authority to publish. The installed Portal launcher presently leaves the
second publication arm closed: its normal member transport still needs
the paired two-entry claim/retain/return adapter and Desk receipt
reconciliation after ACK 8. The owned fixture provisions both exact
arms together, so its successful app workflow does not imply the
installed option is ready for use.

The installed member compatibility work now verifies a genuine two-entry
**read-only** ACK8 envelope through the normal private browser sender and
handler. It reuses the ordinary ready byte for older single-card readers,
validates both catalog pins and actor-scoped membership, and returns both
actual active loans in the protected list. The real paired fixture tests
this path without injecting the child-browser trial; writes fail closed.
Publishing in an ordinary install remains disabled because installed
claim/retain/return and Desktop reconciliation are not yet composed on
this ordinary ACK8 reader. The isolated writable trial still provides
its separate end-to-end bounded proof.

Ordinary private ACK8 reconciliation now has its own applied transport:
the authenticated Desktop asks for a bounded cursor-zero receipt, both
exact ACKed card generations and live group membership are rechecked, and
the Portal journal's interleaved claims, retains and returns are checked
against each individual ledger. The Desktop verifies the same committed
Portal mark against the independent witness, applies only the new suffix,
and repeated polling leaves both loans and holds unchanged. It is not a
browser write or publication grant.

Ordinary ACK8 member writes now have a bounded compatible branch in the
default-off fictional runtime. The live protected browser chooses an exact
owned card and current V1 membership, tests claim/retain/return on the
existing C17 transaction, and returns a private reconcile hint only after
commit. The normal Desktop worker follows that hint on the authenticated
paired channel, obtaining both card histories and applying only the
unseen suffix. The matching test uses the ordinary normal private browser
and progress lanes, not the preapproved child-writer test object, and
replays claim and return without duplicate events. The packaged second
publication gate stays closed until an assembled Supervisor run verifies
ordinary both-card lifecycle and recovery. No arbitrary generation or
third-card publication is enabled.

An additional ordinary ACK8 member regression now keeps **both** real
card entries active, retains each through the ordinary browser handler,
returns the first while the second remains visible, then returns the
second. The private Desktop progress transport follows the exact guarded
receipt and repeats without duplicating any event. Guarded Desktop reopen
sees both loans closed and both original paper fences byte-identical.
No mounted child-writer test object participates in these member actions.
The installed second publication gate remains closed pending an assembled
Supervisor run (rather than only the owned authenticated transport/app
fixture). Expansion beyond two remains a separate format and migration.

The separate unmounted V3 append proof now checks the smallest next
milestone (three entries) without widening an installed parser: the exact
previous acknowledged catalog stays the only visible prefix, the proposed
new span starts just after the current ACK, its authenticated scope is
restricted to its actual group and generation, and existing physical
cards, local mappings and handoff IDs cannot be reused. These focused
tests validate proof shape only, not a third-card send or a V3 upgrade.

### Assembled Supervisor validation target and the next generation

The explicit `[supervisor-ci] catalog-journey …` request selects the
hosted disposable Supervisor workflow's `--catalog-journey` mode. It
installs the normal Beta packages, opts both fictional roles into the
existing supported settings, and enables the extra publication gate only
in the disposable extracted Portal image. The test publishes the first
same-group card using the ordinary controls, preserves its active
retained loan, then uses the authorized second-card UI/API, claims the
second with the same passkey, returns both by normal browser controls,
checks Desktop's exact terminal receipts, and verifies that both paper
loans are refused with Portal stopped. The normal release archive,
Dockerfile, option defaults and legacy one-card journeys do not enable
the extra image gate.

A third actual card is not an alias or a disabled menu edit. First define
an explicitly negotiated V3 catalog/slot schema and an append-only
receipt stream above the verified two-card ACK (for the stable bounded
case, a starting watermark 8 and next event span 9–11). Replace the
2/6 positional assumptions with the independent ordered catalog pins;
for every new claim use its exact card/generation/revisions, freshly
authorized group, and distinct physical hold. Install only after a real
two-role migration can resume from partial writes, retaining both older
receipt journals and fences. Test that both older offers still read and
operate during interrupted third pending, retry of the third offer makes
exactly one acknowledgment, an unrelated member never sees the third,
and old or restored versions cannot remove any paper hold. The
unmounted V3 proof validates the input shape but is not that upgrade.

### Isolated Desktop expansion floor

`observe_catalog_expansion_floor` is an unmounted read-only prerequisite,
not a third-card writer or publication capability. It reconstructs ACK8 from
the existing sealed Desktop journal and its exact four adopted receipts,
matches the fresh opposite-role committed guard and both witness pointers,
and verifies the separate paper sidecars including the immutable legacy
mirror. The returned observation pins the old catalog, both card generations,
the exact receipts and holds, and the proposed unacknowledged 9–11 span.

A future V3 stage must reacquire this observation under its own guarded
operation and pair both role opt-ins. It must keep the ACK8 offers readable
while staging only the third physical hold, use a dedicated exact 9–11
receipt and durable recovery boundary, then adopt only the matching
independent Portal observation. None of that is activated by this reader.

`read_desktop_v3_pending_offers` decodes the isolated canonical
`haos-desktop-ack8-pending-spans-v3` index only within an existing query-only
transaction. The future paired V3 verifier, not the descriptor or operator,
must supply the current pinned index hash and match the reciprocal checkpoint.
The decoder compares all original D21 receipt rows and reconstructs the
exact acknowledged offer bytes at 2–4 and 6–8, even with a distinct pending
9–11 projection. The pending encoding is checked internally but is not
returned; no receipt exists for it. No default reader or writer is changed,
and no schema activation, real third hold, or V3 adopter exists yet.

The explicitly isolated Desktop preparation adapter can now persist one
owner-only `.catalog-v3-desktop-prepared.json` beside the real ACK8 journal.
The file pins the entire prospective index, both roles' exact observed
checkpoints, and the old receipt and hold records. Creation is exclusive and
synced; readback recomputes the record from the independently re-observed
floor and live group scope. A partial, substituted or stale record is refused
and left intact for inspection. Neither creation nor readback changes the
active slot, actual card journal, ACKs, or physical holds. The record is not
a V3 guard, rollback approval or a Portal receipt. Startup and browser
routing never consult it. A paired migration with guarded role-local commit
and recovery is still required before any recipient can receive a third card.

The unmounted Portal predecessor validator independently reopens the fixed
D21 journal in a query-only transaction after the normal mTLS card witness
comparison. It requires the exact ACK8 role checkpoints and both prior
offer frames, verifies their actual batch/event receipts and live same-group
publisher scope, and correlates the canonical Desktop prepared 9–11 index.
Its result is a predecessor observation, not a signed 9–11 receipt. It
does not write a Portal sidecar, insert a group, acknowledge or advance
the journal. Mounting a commit still requires Desktop's actual witnessed
9–11 events and a versioned Portal intake/adopter that can transact that
exact next batch while preserving old group and loan records.

The Desktop stored-state parser and delivery verifier have a separate
V3-pending dispatch when explicitly supplied the isolated
`IsolatedDesktopPendingV3` observation. It validates the exact state keys,
version, index pin and both old delivery ranges in one query-only
transaction. The normal `DesktopOutbox.verify()` does not supply that type
and refuses V3. The test reopens a disposable projection on disk with real
copied ACK8 receipts and synthetic pending events. This is not a production
migration, a full guarded V3 reopen, or a writer: mounting still needs an
authenticated reciprocal mode negotiation and verified current V3
guard, journal/domain digests, and unchanged Portal ACK8 guard.

The isolated reciprocal preflight uses the existing private V2 card mTLS
pair and its role-pinned independent G41 marker; it then exchanges one
bounded canonical transcript requiring the exact same ACK8 pointers,
prepared-index digest and prospective 9–11 range under distinct roles.
Each caller verifies its own role's local journal snapshot independently.
The preflight refuses a future guard instead of treating a proposed state
as committed. It is not registered in any normal dispatcher, witnesses no
third card, and does not prepare or finish a journal mutation. A future
combined writer must authenticate an actually committed V3 post-state
instead of passing that state to this predecessor-only handshake.

The unmounted Desktop V3 guarded-reopen invariant now requires a physical
committed D20 guard, a fresh independent Desktop successor witness, an
unchanged Portal ACK8 witness, and exactly one successor commit with journal
events 9–11 from that same operation. It rechecks complete local
schema/domain/journal digests and validates the old mappings plus all three
role-local paper holds. It does not turn the prepared ACK8 handshake into
a successor witness. The exercised negative case uses the real ACK8 Store
and genuine reciprocal marker and proves they cannot stand in for a
committed V3 post-state. No positive successor reopen is asserted until a
combined, guarded writer can produce that state. The writer must ensure
that only the third card's ownership/projection rows change, without
updating either old loan.

The unmounted local handoff coordinator persists one exact, owner-only plan
for the selected Profile Store revision, card bytes, paper removal and
prepared generation. It re-observes the role witness and current operator
and publisher before attempting only the local paper/profile step. The
unchanged Store guard requires profile metadata to be written inside the
uncommitted transaction before the independent paper fence is synced.
An interruption after that sync safely rolls back the profile row but
leaves the physical fence in place. The resulting
`fenced-profile-pending` receipt is explicitly not success: another local
call observes it without touching the card, since the existing Store
blocks all edits to an independently held card. No automatic unlock,
authentication bypass, D20 event write or Portal retry is provided.

The unmounted internal V3 draft assertion is separate from read-only
reopen: it requires the actual active Desktop `_Ticket` inside its
persisting phase and the matching still-held role marker and pending disk
guard. It compares the exact freshly checked local handoff plan and physical
hold, both old D21 receipts, and the new operation's 9–11 front-only payload
and complete journal/domain hashes. It does not insert events, commit, or
produce receipts. The tested writable projection is disposable material
validation only, not a guarded ticket. A future combined writer must
provide its own held-marker-compatible local plan/hold recheck; the public
ACK8 observer tries a new witness verify that correctly denies while a
ticket is held. No draft validator is mounted in normal Store execution.

The held-ticket local recheck no longer accepts an arbitrary callback.
It keeps the briefly authorized V1 operator/profile context from before
the V2 card marker prepare, pins the exact held ticket and physical D20
pending guard, and rechecks the same local plan bytes, committed profile
revision and third-card fence inside that ticket. It calls the original
V1 account check and private transport authorization, not a new V2
marker operation. A real disposable test reserves a workerd ticket,
checks it while held, denies wrong/expired/tampered evidence, and rolls
back the empty local SQLite transaction. The isolated witness is then
discarded, not artificially finished or unheld. No 9–11 write or Portal
receipt is produced.

The explicitly isolated Desktop combined writer now inserts one physically
held card, renders its front and commits the exact prepared freeze/projection/
grant at 9–11 inside one ordinary D20 SQLite ticket. The writer requires the
specific successfully negotiated reciprocal transcript, not a plain ACK8
marker. It validates the SQL draft before commit, checks the resulting local
state, finishes the independent Desktop witness, and reopens the physical
guard to verify the resulting pending state. Its outcome only reports
Desktop-pending: ACK remains 8 and the pending reader returns only original
offers 2–4 and 6–8. An ambiguous local marker finish remains quarantined by
the existing transaction mechanism. The ordinary opener does not recognize
V3; no Portal adoption, browser routing, or rollout is included.

The unmounted isolated Portal intake now accepts exact 9–11 bytes from the
already witnessed Desktop successor, only while Portal independently still
witnesses the prepared ACK8 floor. It validates the approved current actor,
canonical prior offers, separate account receipt, and front-only batch. Its
real D21 transaction preserves the old D21 proofs and C64 group, projection,
reservation, loan and outbox rows. It returns a real committed Portal
receipt for 9–11 with the exact committed guard and offer digest. The
test admits private mTLS frames after rejecting altered bytes, wrong scope
and expiry. No normal Portal listener, recipient view, Desktop receipt
adopter, or publication gate is changed; the Desktop watermark is still 8.

The separate isolated Desktop adopter pins the original still-pending
Desktop guard and the independently current committed Portal ACK11 guard
and validates the exact signed receipt, request, response and stored offer.
Its private opener rejects legacy/default use, and its single local
transaction appends only the D21 receipt and its D20 commit/state metadata;
the event head and domain bytes are unchanged. The new current Desktop
witness must finish and be reacquired on reopen. This adopter never resends
the offer and the isolated snapshot reader still only returns the prior
two offers; no ordinary multi-card availability or release is mounted.

The isolated adopted-reader checks both current role witnesses, canonical
catalog entries keyed by card and generation, Portal batch/event receipts,
and exact current scoped publisher evidence before entering the existing
protected C17 available/Mine read. Its optional private inventory reports
all authorized catalog identities with their actual C64 disposition; it
does not turn a returned card into an available one. The mTLS rehearsal
observes three distinct same-group inventory records, two return-pending
and only one currently claimable, and an empty Mine list. Wrong group,
substituted commit and stale opposite pointer are denied. No normal
WebAuthn/UI route, write operation, or rollout is mounted.

An isolated second-card stager can additionally preserve a genuinely
unclaimed first card. It requires a role-local Portal ACK5 receipt on the
private mTLS pair, the same independently witnessed marker pointers,
exact prior offer/receipt rows and C64 digital-ready handover/projection,
and absence of a scoped active loan. The Desktop still checks its exact
old reservation mapping and original physical hold. No proof is inferred
from a missing Desktop loan, and the existing active-loan path is unchanged.
The associated real rehearsal performs actual ACK8 and ACK11 adoption and
then observes all three eligible offers once in protected C17
`cards.available`, with zero claims and foreign group denied. No
production route or publication has been enabled.

The isolated adopted collection now accepts exact C17 claim, retain and
return evidence only with its original live member reauthorization and
one selected verified card/generation. The existing guarded C64 action
executes the request; the other indexed cards are not eligible targets
inside that write. A fresh current Portal witness is reacquired for
each action/read. In the rehearsal, card 3 can be claimed, retained and
returned; Mine shows the exact active loan and then empties, while the
other two remain available and their stored projections, reservations
and loans are unchanged. The original Desktop ACK11 guard is untouched
and the live Portal progress guard advances at the same watermark. The
Portal return is confirmed locally; Desktop D23 receipt import and
normal browser routing are not included.

An isolated terminal D23 descendant now imports the exact three witnessed
events for one adopted card and its authenticated actor (claim, retain and
return). The Portal poll supplies a signed proof of its fresh progress guard,
which is separate from the original ACK11 grant receipt; the latter remains
byte-for-byte unchanged in Desktop D21. The existing D23 committer applies
the validated events locally. Current role witnesses are reacquired on
reopen, the existing completion and return are verified, and replay returns
the same local acknowledgement without new writes. The temporary narrow
path requires the exact terminal prefix at cursor zero; it is not a general
multi-card progress poll, no paper release is done, and no regular browser
or Supervisor route is mounted.
