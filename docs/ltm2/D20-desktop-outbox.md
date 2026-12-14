# D20 — Desktop transactional outbox, R1 synthetic candidate

Base: `7354bdfde47ae67a347ab940c663abe2b31f8780`; A04 §§3,5,6 and A05 §§1–2,4a,8 are normative. D19 unconditional sync quarantine remains untouched. No production activation, transport, recovery, release or ownership transitions.

## Implementation and boundaries

- Existing Store RLock and BEGIN IMMEDIATE; file-based settings main, ten attached files, DELETE journals, FULL synchronous, distinct files under the same root/device/mount. Local Linux mount allowlist is conservative; overlay/backing storage and actual power-loss guarantees remain G41/platform work.
- Explicit test-only Store opening of pre-provisioned fixture: all existing databases opened read/write without creation; committed guard and journal/registry/domain hashes, mappings and watermark checked before access. No migrations/purge during synthetic startup. Default application startup refuses guard/schema marker. No production bootstrap or dependency on Portal packages.
- Guard pending (file fsync, atomic replace, directory fsync) before BEGIN; commit evidence in same SQLite transaction; committed guard before success. Known in-process rollback restores previous mark only with matching domain/registry/journal; no startup recovery. Post-commit guard error clears caches, closes connection and fails access. Instance flock prevents concurrent synthetic opens; writer flock and Store lock serialize guard.
- Durable per-commit operation/request IDs, event IDs, stream sequence, installation/peer/epoch, card/object/cycle revisions and journal chain. Canonicalization uses pinned rfc8785 (including floats); local normative jsonschema registry validates envelope, payload and D-to-P direction. No arbitrary public enqueue. Current emitted event is exact A05 physical projection invalidation with actual local active loan and explicit publisher/account mapping from the fictional fixture. D66 owns replacement/projected content; D24 owns reservation generations; D21 owns inbound application/dedup. No fabricated binding.
- Common SQL TEMP triggers inspect before/after record identity and deletion metadata across all 11 records tables. Connection authorizer denies unknown writes, registry writes outside internal persistence, direct commit before ticket, and schema/attach mutations. Global settings/publisher/geo/ignored/visits edits conservatively fence all cards: if any is reserved/unresolved, reject entire transaction; otherwise invalidate affected physical projections conservatively. IB/maps/notes with direct card references require D ownership. New/unmapped cards deny; no identity bootstrap or generic bypass. Local note images denied while guarded. This is intentionally more restrictive than final per-object dependency mapping.
- Stable identity of existing local loans is provisioned in test fixture. New local loans receive new persistent object identity; retain keeps loan ID, explicitly marks same-day cycle transition; no revision reset on undo. Existing card and object revision granularity is conservative (global edits may advance all card revisions). Operation replay/dedup and complete per-object revision semantics for future adapters still need D1/D21/D66 verification.

## Audited paths and limits

| Entry point / SQL boundary | Guard and test |
| --- | --- |
| Store.put, mark_deleted, create_completion, loan.issue batch, loan.finish, folder.set/many, completion.record | cards/loans/completions triggers; actual batch blocked, retain/return/reissue, transaction rollback |
| Store._mutate IB/map/card/settings, publisher save/merge | old/new direct reference or global fence; IB and settings/publisher direct tests |
| AdminStore.admin_mutate, loan_correction; history_loans.apply_loans, history_grid.mutate_grid, history_import.apply | shared records write boundary; no separate authority; dedicated end-to-end correction/import tests still required |
| WorkflowStore.workflow_mutate undo/restructure and GeoStore.geo_mutate / MainBoundaryStore | shared SQL and old/new records; direct geo and delete tests; exact undo/split and geo imports need focused regression |
| Store.purge_expired/recovery.purge/restore | old/deleted row checks, no generation reset; task image writes denied |
| portable.Restores.preview/apply/reset_beta and write_snapshot | guarded path denied before legacy snapshot/restore; test checks snapshot and preview; platform backup/connection backup/legacy binary isolation remain G41 |
| D21, D24, D66, F33 | explicit future authorization, reservation and generation fence, projections/invalidation/identity mapping, profile revocation. No Portal effects in D20. |

## Test execution and deployment limits

D20 tests are discovered by Portal smoke integration with pinned dependencies; ordinary Desktop suite without these dependencies skips guarded synthetic tests and runs existing paper regressions. The integration wrapper fails rather than silently skipping when dependencies/platform are absent. Tests cover synthetic process exit before DB commit, after DB commit before guard mark, and after guard mark; normal restart and event identity; cross-file rollback, disk guard-write failures, missing/stale guard, selective file restore, WAL refusal, actual batch issue and JCS. No claim of physical power-loss durability, filesystem restore immunity, complete call-graph coverage outside Store SQL, or production readiness. An independently rolled-back guard+DB+peer or restored host requires G41 evidence. Full platform backup and external profile JSON authority remain blocked; no real data.
