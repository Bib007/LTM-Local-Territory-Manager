# C17 — Protected card delivery (synthetic only)

Base: e11b8731a82c03ac4c45fdf95571b06fd7af0e15. Implements the C17 Portal
authority in the existing B09/B11/B62/C16/C64 boundary. No production listener,
frontend, real data, sync adapter, mail, release or change to A05 schema,
B62 envelope/version/endpoint/algorithms/limits, or migrations 001–014.

## Material and authorization

Opt in with ProtectedCardDelivery as the common authority on the same writer
connection, and its routes() in the existing ContentTransport. Default app
is unchanged; no file endpoint. C16 retains its minimal projection and C64
retains its independent authoritative P loan ledger. Additive migration 015
is needed because 013 deliberately discarded addresses/street lines/S-12.
One current material record per card holds the A05 cardDetail and full
projection SHA-256, atomically alongside the verified C16 event/receipt.
No old 014 material can be reconstructed or adopted; it stays unavailable
until a new permissible verified projection is received. On read the complete
projection must reconstruct to that exact digest and current C16 peer/receipt.
On invalidation, successful unused fence, revoke or release, purge the
current affected material. Account deactivation and expiry deny future
access even if the material remains on disk; do not claim physical secure
erasure of SQLite pages, backups or copies. Approved retention, encryption
at rest and restoreguard still required.

Existing B62 DOMAIN operations cards.detail and cards.s12, neutral POST
/v1/content only. Concrete endpoint validation for these existing operations
(no new operation, wire profile, A05 event or chunk contract):
request exact keys card_id, loan_id, card_revision, loan_revision,
cycle_revision, projection_revision, auth_revision, generation (null for
physical). UUIDs and positive revisions only. No path, URL, actor, role,
asset selection or additional fields. B11 verified session supplies identity;
request revisions are expectations, not authority. Detail result echoes
the exact binding and allowed A05 base/addresses/street_lines, issued_date,
cycle_start and loan_type. S-12 result echoes exact binding plus s12_front
A05 asset. IB never included. No raw sync payload returned. Existing C16
cards.mine summary unchanged; digital generation is known at claim and
physical generation null; generation rediscovery/UX on reconnect remains
a coordinator/browser-integration concern, not a new wire operation.

Own digital access requires active C64 independent loan status and current
matching grant/projection, not assignment index alone. Own physical access
requires exact current verified D projection, active matching assignment and
D ownership, no active P loan, no grant, and wire expiry. B10 enable/local
deny and all original and final account/projection/loan/asset freshness
proofs must hold. The handler retains the exact DB snapshot and receipts,
rechecks source proofs and passes an internal final guard through B62
encryption/cleanup; final guard and session binding checked before commit.
A concurrent D event serializes on the writer lock. Delivery committed
before revocation may already be received/saved; all future reads deny.
A rejected fence with active_loan is not a successful fence (C64); it
requires revoke/reconciliation, not an implicit state change or release.
Physical digital return remains forbidden. Replay uses existing B62 journal;
fresh-nonce exact read retry reauthorizes and rereads immutable current
material, no plaintext result/ciphertext cache.

## Actual PDF validation and approval

A05 max 2 MiB decoded, canonical standard base64, byte length, SHA-256,
application/pdf, asset UUID/revision; max 8 MiB incoming event. At ingest
and before delivery validate actual bytes, not just schema. Restricted
static_pdf accepts a canonical uncompressed PDF 1.4 with exactly one
page, one standard Helvetica font, one bounded ASCII content stream and
five exact objects; validates a small static path/text/color operator
grammar, line count/length, page size and font/stroke limits. Reconstructs
the entire PDF and requires byte equality (xref offsets, stream length,
trailer, EOF, no extra or hidden objects). No arbitrary PDF parser,
compressed data, executable action, annotation, link, form, attachment,
external resource, incremental update or appended content. Other PDF
formats (including legitimate Desktop renderer output outside this subset)
are rejected, not silently rewritten. This is a conservative synthetic
profile, NOT a general PDF sanitizer or approval of real S-12 rendering.
A future Desktop renderer must produce and verify this profile or a reviewed
safe alternative; non-ASCII text and arbitrary image/font PDFs not supported.

Syntax cannot prove a document contains no IB or private notes. Trusted
source.verify_front(exact canonical full projection bytes) must independently
return FrontApproval with matching projection/asset digest, front_only=True
and current verified freshness, at ingest and S-12 delivery. No default
verifier. The fixture registry is not production evidence. The D renderer
and signed/verified approval/provenance, sync, independent restoreguard
remain gates. Do not treat a hash or caller-provided PDF as approval.

B62 existing payload cap is 32 KiB and compact envelope 64 KiB, smaller
than A05 2 MiB sync asset bound. Fail closed if result cannot fit, no
truncation, public URL, large-size exception, unencrypted fallback or
invented chunk contract. Full-sized PDFs/large geodata require separate
coordinator-approved bounded transfer design; this is a known limitation
of C17 with the existing B62 profile.

## Verification and gates

Run the new test_portal_card_delivery.py regressions and existing
test_portal*.py (including isolated B62/B12 Chromium), A05 204 validation
cases / 31 fixture relations, pip check, isolation and all Checks.
Tests use temporary faked data and registered exact synthetic D approvals.
Direct file URLs absent, content adapter sends application/jose/no-store;
error response generic, no sensitive log statements, no cache or plaintext
fallback. Deployment/browser storage, proxy logs, physical clients, active
proxy risk, data retention and key custody still require integration tests.
The already downloaded bytes cannot be remotely deleted. Owner decision A:
D24/D66/F33/I51 offline Desktop safety verification remains mandatory.
No release, integration, or production/data-owner approval.
