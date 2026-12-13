# C18 – Revocation and expiry

Synthetic implementation candidate for C3 review. Base bc9d7beb1b70b44b34086a9ee0e64679f4156188. No production authorization or integration approval.

## Authority, transitions and linearization

C16/C64/C17 remain the authority chain: current B10 account/revision, B11 session and B62 exact signed request, exact C16 projection and grant, C64 independent active loan/generation and current reservation state. The assignment index supplies lookup IDs, never independent authority. C17 material validation, exact front approval, B62 caps and no-store are unchanged. Physical delivery remains D-owned.

* A verified D digital.revoke and an authorized P digital return share the C64 close primitive under the existing writer lock/savepoint. The one active P loan becomes inactive with incremented loan_revision; the matching assignment is closed, return event/outbox and C17 material removal commit together. P state becomes digital_return_pending. No reservation release, automatic stock placement, TTL release or generation reuse.
* A05 digital.return has complete=false without completion fields or complete=true with one server-generated completion_id and validated completion_date. The B62 loans.return adapter requires exact C17 binding + idempotency_key, accepts optional complete (default true) and completion_date (only for true). For the existing C64 synthetic UTC calendar, the date must be within cycle_start and server today and strictly after the projected previous completion if present. Same-day previous-completion ambiguity fails closed; the production D calendar/prior-completion semantics and retain flow need coordinated integration/review. No S-13 calculation. A false return never invents a completion.
* Additive 016 stores only exact return identities/hashes and event/loan references. Exact retries require current actor, original revision/generation and authoritative closed ledger/event, return a minimal closed receipt, never reopen material or perform another mutation. A newer generation or stale account revision denies. Browser physical return rejects without domain/replay mutations; the current B62 neutral encrypted denial is preserved. Mapping the specific A05 PHYSICAL_RETURN_FORBIDDEN reason/message without existence leakage and without committing replay/domain state remains a C3 contract issue.
* C16 invalidation stops access while preserving active digital ownership. A rejected active-loan fence is not a successful fence. Duplicate exact D events are idempotent and older/mismatched events fail closed; actual complete stream prefix, ACK and restore protection remain trusted-adapter requirements.
* Revocation, expiry, account disable, auth revision changes and emergency deny never implicitly free any reservation. Only C64's existing verified ACK/surrender/release path may transfer ownership back. Read/delivery linearizes under the shared writer lock after final guards; a concurrent revoke/return/stop wins before delivery or after a legally completed delivery. Return and claim publish only after durable commit. Original domain proofs, B11 monotonic session cap and B62 message deadlines are rechecked after callbacks and encrypted response sealing; expired tentative mutations and replay state roll back.

## O06 and internal adapter changes

The maximum effective C16/C64/C17 proof deadline is min(authenticated expires_at, issued_at + 8 h). No equality-at-deadline acceptance and no future-issuance grace. Freshness now carries an explicit clock_skew_seconds measurement in the internal adapter object (not A05 wire data). Missing, nonnumeric or absolute skew >60 s denies card authority. The adapter must supply authenticated normalized UTC timestamps and measured clock skew bound to the exact state and independent guard, not derive freshness from the current browser or manufacture new issued_at while offline. No production verifier is supplied. Synthetic fixture issuance is fixed rather than refreshed on each call. C18 enforces the attested skew and deadline in the Portal; actual clock measurement, monotonic restart/restore and anti-rollback remain production-sync/deployment prerequisites.

30 s online polling and <=60 s online revoke are targets for the later common sync adapter. This branch does not implement polling or measure that end-to-end target. Existing local writer serialization enforces deny after commit, not a measured real-world network or 5 s emergency SLA.

B10 local_deny now requires the trusted verifier to authenticate exact actor_account_id/actor_auth_revision in AccountCommand, and independently checks the current persisted enabled administrator. Non-local commands must not carry these actor fields. This is a stricter internal verifier contract, not an A05 wire change. The new trusted local-only activate_emergency_stop(EmergencyStopCommand) seam requires a separate verify_local_stop callback authenticating the exact command, actor and installation/epoch and current persisted administrator. There is no default verifier, browser endpoint or implicit technical-operator authority. It persists a global deny latch under the same writer lock even if Desktop and its freshness proof are unavailable. Account authority and B09/B11 deny all subsequent protected access; the latch is not cleared by account snapshots, restart, login or epoch change. There is no clear/re-enable API; coordinated explicit recovery and independent restoreguard are required. No loan or reservation is released. Existing temporary sessions are logically invalidated through durable deny checks; no cross-process in-memory session purge is claimed.

Downloaded copies, screenshots and PDF files cannot reliably be remotely erased. No new public file URL, plaintext fallback, cryptographic profile or sensitive logging.

## Verification and gates

New synthetic regression file tests cached offline proof, exact 8h expiry, measured skew, return true/false, physical denial, retry, original proof expiry after callback and sealing, race among revoke/return/claim, active-loan fence, duplicate/late events, restart/epoch change, disabled and revised accounts, admin-only local and installation stop, failure rollback and additive migration. Existing C16/C64/C17 tests retain their assertions (C64 test unwraps the new ProtectedResult guard, B10/B11 synthetic fixtures now provision an independent admin, C16 fixtures attest a fixed issuance and zero skew). Run on the exact candidate:

```sh
python -m unittest discover -s tests/integration -p test_portal_c18_revocation.py -v
python -m unittest discover -s tests/integration -p 'test_portal*.py' -v
python shared/contracts/v1/validate.py
python -m pip check
python -m unittest discover -s tests/integration -p test_package_isolation.py -v
```

Local checkout/network is unavailable in the authoring environment. CI evidence must be separately recorded on the exact tested HEAD; written tests are not passed tests. Existing Checks, portal-smoke, B12 Chromium and B62 workflows remain required. No CI workflow edits.

C3 must review internal adapter changes, the return-body mapping, physical error mapping, and synthetic calendar restrictions. No production sync/ACK/clock verifier, actual Desktop renderer, large PDF/geodata, C65, deployment, independent restoreguard or restore/re-pair protocol is implemented. D24/D66/F33/I51 offline Desktop gate (owner decision A) and G01–G06 remain open. No real data, hosting, release, email, Drive edits or merge.
