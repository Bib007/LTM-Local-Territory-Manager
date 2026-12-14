# D20 — Desktop transactional outbox (partial candidate; NOT ready)

Base: `7354bdfde47ae67a347ab940c663abe2b31f8780`. A04 §§3, 5, 6 and A05 §§1–2, 4a, 8 remain normative. D19 unconditional sync quarantine remains untouched. This candidate intentionally has no product activation or recovery API. The normal Store refuses either a D20 guard or a D20 schema marker rather than opening an incompletely integrated dataset.

## Implemented foundation

- Store.transaction retains its existing RLock and BEGIN IMMEDIATE; an internal, explicitly installed transaction participant writes and fsyncs pending guard before BEGIN, writes domain/outbox/registry/commit state within the same connection/transaction, and fsyncs committed guard before returning. Known live rollback restores the previous guard only after rollback and matching durable state. Unknown commit outcome/pending startup never restores automatically.
- The outbox tables reside in the existing file-based settings main database; no extra ATTACH or separate dual-write. Validate DELETE journaling, FULL synchronous, distinct regular files, common root/device/mount, and a conservative Linux local mount allowlist. This is not G41 proof; overlay backing filesystem, fsync, power loss, backup independence, host clone fencing, Mac/Windows support and restore hooks need separate validation.
- Synthetic registry stores opaque UUIDs, card and loan/cycle/object revisions, immutable event ID, stream sequence, installation/peer/epoch, event hash and chained journal head. Physical projection invalidation only: exact A05 payload shape, canonical UTF-8 JCS integer/string subset (reject floats). No replacement projection, no account bootstrap, no reservation ownership transition, no release, no network/ACK API. No new dependency on Portal.
- TEMP triggers cover cards/loans/completions including direct SQL, checking both old and new card identity inside the transaction. Unknown, reserved and unresolved cards deny the transaction; a caught denial also poisons that transaction. Other module writes are not fully guarded yet. Do not use this as a production permission boundary.
- Guard uses an atomic same-directory replace, file fsync and directory fsync; flock serializes the external guard with the Store lock. No auto-create on normal Store startup. Marker and guard detection intentionally stops normal startup until complete integration.

## Remaining D20 work / integration map

| Existing entrypoints | Status and next integration |
| --- | --- |
| Store.put, mark_deleted, create_completion, loan.issue (batch), loan.finish, folder.set/many, completion.record | cards/loans/completions trigger foundation; exercise actual domain batch issuance and paper regression, audit exact loan/cycle and projection revision semantics. |
| Store._mutate card.save/color/front labels, publisher save/merge/delete, area/settings, IB/map/revision | Card rows covered; indirect effects, publisher/auth, IB and map dependencies require common guard and complete event mapping. |
| AdminStore bulk and loan correction; history_loans/history_grid/history_import; WorkflowStore undo/restructure; GeoStore geo mutation; setup/import/profile ReviewedMutation | Audit direct and dependent writes, guard all affected cards and detect untracked writes; no bypass. |
| Store.purge_expired/recovery.purge/restore; portable/connection backup/reset/migration | No automatic restore or generation reset. Implement complete schema/backup/version fencing under G41; startup currently refuses guarded data. |
| D21 | Durable inbox/dedup and expected-revision authorization within same Store transaction, no generic bypass. |
| D24 | Reservation state and generation fences, freeze/grant and closing proof; no ownership changes implemented here. |
| D66 | Complete A05 projection generation, exact physical loan/account binding, stable mapping, full JCS including coordinates, invalidation/replacement, queue capacity and scoped data minimization. |
| F33 | Integrate profile/authorization changes, revocation and operation correlation with same transaction/guard. |

## Verification boundaries

Tests use fictional temporary data and Linux subprocess termination (os._exit), not physical power loss. They exercise participant commit/rollback, concurrent allocation, guard-write faults, missing/stale guard, blocked batch and durable event identity. The process-crash test reads SQLite after process exit without app recovery; startup is deliberately blocked. Full Desktop/Portal/A05/package test results must be recorded only from actual CI or a checkout. No claim of complete D20 acceptance, production readiness, G41 proof, restore correctness or physical crash durability.
