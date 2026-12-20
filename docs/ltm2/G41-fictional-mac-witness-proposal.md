# G41 Mac witness 1: proposal for fictional Beta 1, not approved admission

The owner selected the existing Mac for test-only witness placement, in a
separate private directory excluded from LTM app backups, without HAOS backup
access. No installer, keys or network configuration on any user device are
authorized here. A full-system Mac restore, unavailable witness or missing
record must halt the fictitious track. Do not recover pairing automatically;
an operator must choose a fresh fictional dataset and epoch, with previous
processes stopped. No real data, addresses, identities or invitations.

A04 §7 and A05 §§4/8 require an independently current guard, exact writer
lock and durable pending-before-write/committed-before-publication sequence.
A05's V2 sync hello and recovery references do not provide that guard. The
existing A05 reconcile operation stays verify-only. D19 quarantine remains.

## Proposed review boundary

Use existing pinned TLS infrastructure and A05 V2 request envelopes for the
Desktop⇄Portal connection, unchanged. Add a separate, test-only authenticated
control connection to the Mac witness, not a Portal/browser route. Pin its
distinct TLS identity during explicit setup; a Desktop certificate alone
never authenticates the witness. Accept only the peer/epoch pair enrolled into
that witness record. Credentials and persistent record are separately guarded
from Desktop and Portal app restore. Do not reuse the admin signing key,
publish this wire profile, add discovery, or accept unbound client metadata.

Define the versioned profile `ltm-g41-mac-witness-1` with closed, separate
objects for pending and committed status. Both carry the paired installation
UUIDs, security epoch, both streams and exact current commit UUID/monotonic
watermark, existing journal tip hashes, exact D19 pair credential identity,
original A05 request/operation UUIDs and JCS request body hash. Pending also
carries the intended writer, reserved next commit UUID and an opaque,
witness-generated attempt UUID. Committed accepts exactly that attempt and
advances exactly that writer's verified slot; it adds its confirmed real
commit UUID/watermark/journal tip. No person, territory, projection, session,
invitation, location, or other application payload. Reject any unknown
profile, stale or nonconsecutive marker, unregistered identity, attempt
mismatch or mixed epoch. A hash/id is correlation, never authentication.

Before a mutating exchange each app must independently establish a fresh,
bound current scope for the exact operation on its existing pinned peer
connection. Witness pending persists before SQLite write. Use existing
trusted D20/D21 local proofs under the existing logical writer lock;
do not allow a supplied hash or a remote self-report to stand in for
verification by the other peer and witness. Witness interactions are outside
SQLite transactions; no async network wait is inserted in a domain TX.
Keep the applicable logical write fence across pending, local commit and
durable witness completion. Hold publication (grant/event/ACK) until all
existing authorizers and the matching completed witness record verify.
The same exact attempt can reconcile via its durable local commit and remote
journal; no timeout, reconnect or retry clears an unresolved pending fence.

The implementation question for review is whether and how to bind the
specific live D19 transport attempt to this witness while the current D21
writer owns only local verified evidence. Each side must pin the witness
independently, correlate its original A05 operation and local time budget
without inheriting a remote process's monotonic clock, and reject on loss of
that proof. A successful authenticated hello is not sufficient. In the first
private test, prefer manual quarantine and new synthetic epoch after ambiguous
commit; recovery that changes existing ownership is excluded.

## Executable scope today

The disconnected test uses the already-tested independent filesystem mark,
protected by the same live D21 writer-lock acquisition. It reads a minimal
versioned `verify_only` record after a real application commit and verifies
the exact current paired epoch/commit and witness durability. The receipt is
a local observable, not signed, not sent anywhere and deliberately a
different profile. No routing, protocol registration, TLS trust change or
authorization uses it. Test interruption before the witness commit yields
no local receipt. Existing D19 gates stay closed.

Approval needed before remote admission: approve the separate test witness
identity/transport and above pending/committed binding and publication
scope, then implement the independently authenticated live verifier inside
both writers. The product decision is not whether to allow restored data;
that remains denied.

## Executable control transport (fictional only)

The `ltm-2.0-fictional-mac-control-1` rehearsal runs a separate loopback
process, with a different provisioned witness certificate and separately
pinned Desktop and Portal client certificates over TLS 1.3. It reads a
private disposable control file (not either app database), accepts only
bounded canonical JSON, and records exact verify/pending/commit markers.
A pending attempt can complete only on its original pinned connection
with the same operation and requested next commit. Stale/foreign pins,
epoch, request and operation replay, and pending across a restarted
witness all fail closed; an exhausted bounded trial also closes rather
than dropping replay history. Every normal response says
`authorization: false`.

A separate integration test brackets a real fictional D21 apply under
the original Portal slot lock. The witness pending round trip occurs
before SQLite has begun its app write, and the witness commit round trip
occurs after D21 committed and rechecked the local guard but before its
fixture response can leave the writer. Application data stays in the
original A05 fixture exchange and never goes to the witness control.
These hooks are installed only by the test. The applicable existing
D20/D21 local proofs stay in place.

This profile is not the final wire proposal. Transport authenticates a
sender, but a sender-provided next journal tip does not prove that the
sender's actual application transaction is committed. Actual distributed
admission must bind both writers' verifiable original live attempt, and
must obtain an independently reliable committed tip on either side under
the existing locks before using these markers as an authorization input.
Do not install this daemon on the Mac or wire it into D19 as an admission
provider. The physical HAOS candidate and production paths remain unchanged.
