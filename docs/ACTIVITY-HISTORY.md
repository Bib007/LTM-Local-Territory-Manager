# Readable activity history — beta.3 development
Control Center: `ltm-wish-readable-change-history`. Base: `362c92e65250ce316715f6377c9e4bede2da7def`.

## Contract and integration

`distrikt/app/activity-view.js` exposes the global `ActivityView` (also exported for Node tests).
* `actionLabel(event, lang)`: localized title, including return/completion/retain variants. Unknown keys never become visible labels.
* `format(event, lang)`: plain-text presentation model with title, timestamp, actor, card numbers, record rows, changes and legacy snapshots. No network, writes or login calculations. The caller supplies an already-authorized activity event.
* `render(events, {lang, current, has})`: escaped, date-grouped HTML. Only use an authorized current state and permission predicate.
* `destination(row, current, has)`: stable-ID route descriptor or null. No number/name resolution. Missing/deleted records are not opened; a current archived card or its exact authorized history record opens an explicitly read-only current-state view. Existing application dialogs and server authorization remain authoritative.

For the parallel “Sket siden sidst” work, import/use the formatter and destination resolver rather than duplicating dictionaries. Existing recap projection does not currently return complete activity events: adapt only the already-permitted fields at the caller; do not broaden permissions or use unfiltered audit records. Login/recap calculations are not changed here.

New events have additive `details_version: 1`, `details` and `details_omitted` properties, persisted within the guarded mutation transaction. Legacy keys, action codes and historical rows are retained. Before/after distinguish absent from explicit null. No migrations, new database or rewriting old rows. At most 100 detailed rows per event; existing aggregate count remains. No raw address/IB text, task content, phone values, credentials or opaque settings payloads are copied. Protected fields can have a change marker. Server projection strips unauthorized fields/objects; client navigation independently checks permissions and exact current IDs.

## Action inventory

Inspected the centralized producer in store.py, the policy GROUPS registry, and action dispatch in history_grid.py, admin_store.py, geo_store.py, workflow_store.py, setup_store.py, territory_numbers.py, main_boundary.py, followup_store.py, ib_address_suggestions.py and ib_global_suggestions.py. This is a static candidate inventory, not proof of a runtime event for every path. Preview/inspect paths are excluded from write coverage, except a historical key can safely fall back to a generic label. The formatter also accepts shared-mode generic deletion/restore and setup actions.

| Action code | Coverage |
| --- | --- |
| `loan.issue` | Mapped; subject to changed-row tracking and existing audit conditions |
| `loan.finish` | Mapped; subject to changed-row tracking and existing audit conditions |
| `loan.correct` | Mapped; subject to changed-row tracking and existing audit conditions |
| `loan.reminder.add` | Mapped; subject to changed-row tracking and existing audit conditions |
| `history.grid.add` | Mapped; subject to changed-row tracking and existing audit conditions |
| `history.grid.edit` | Mapped; subject to changed-row tracking and existing audit conditions |
| `history.cleanup` | Mapped; subject to changed-row tracking and existing audit conditions |
| `completion.record` | Mapped; subject to changed-row tracking and existing audit conditions |
| `visit.save` | Mapped; subject to changed-row tracking and existing audit conditions |
| `card.save` | Mapped; subject to changed-row tracking and existing audit conditions |
| `card.color` | Mapped; subject to changed-row tracking and existing audit conditions |
| `card.front_labels.save` | Mapped; subject to changed-row tracking and existing audit conditions |
| `card.bulk.create` | Mapped; subject to changed-row tracking and existing audit conditions |
| `card.bulk.edit` | Mapped; subject to changed-row tracking and existing audit conditions |
| `card.numbering.apply` | Mapped; subject to changed-row tracking and existing audit conditions |
| `card.numbering.undo` | Mapped; subject to changed-row tracking and existing audit conditions |
| `card.restructure.apply` | Mapped; subject to changed-row tracking and existing audit conditions |
| `folder.set` | Mapped; subject to changed-row tracking and existing audit conditions |
| `folder.set_many` | Mapped; subject to changed-row tracking and existing audit conditions |
| `geo.assign` | Mapped; subject to changed-row tracking and existing audit conditions |
| `geo.boundary` | Mapped; subject to changed-row tracking and existing audit conditions |
| `geo.type` | Mapped; subject to changed-row tracking and existing audit conditions |
| `geo.manual` | Mapped; subject to changed-row tracking and existing audit conditions |
| `geo.address_tracking` | Mapped; subject to changed-row tracking and existing audit conditions |
| `geo.token` | Mapped; subject to changed-row tracking and existing audit conditions |
| `geo.import` | Label for compatibility; excluded from central activity logging or scheduled separately |
| `geo.import_file` | Label for compatibility; excluded from central activity logging or scheduled separately |
| `geo.postcode.save` | Label for compatibility; excluded from central activity logging or scheduled separately |
| `geo.postcode.road` | Label for compatibility; excluded from central activity logging or scheduled separately |
| `geo.main.save` | Mapped; subject to changed-row tracking and existing audit conditions |
| `geo.main.prune` | Mapped; subject to changed-row tracking and existing audit conditions |
| `geo.main.download.save` | Label for compatibility; excluded from central activity logging or scheduled separately |
| `geo.main.download.tile` | Label for compatibility; excluded from central activity logging or scheduled separately |
| `map.save` | Mapped; subject to changed-row tracking and existing audit conditions |
| `map.outline` | Mapped; subject to changed-row tracking and existing audit conditions |
| `ignore.save` | Mapped; subject to changed-row tracking and existing audit conditions |
| `address.change.review` | Mapped; subject to changed-row tracking and existing audit conditions |
| `address.change.outside.reject` | Mapped; subject to changed-row tracking and existing audit conditions |
| `address.task.configure` | Label for compatibility; excluded from central activity logging or scheduled separately |
| `followup.ignore` | Mapped; subject to changed-row tracking and existing audit conditions |
| `split.suggestion.ignore` | Mapped; subject to changed-row tracking and existing audit conditions |
| `split.suggestion.restore` | Mapped; subject to changed-row tracking and existing audit conditions |
| `ib.save` | Mapped; subject to changed-row tracking and existing audit conditions |
| `ib.bulk.apply` | Mapped; subject to changed-row tracking and existing audit conditions |
| `ib.global.apply` | Mapped; subject to changed-row tracking and existing audit conditions |
| `ib.review.resolve` | Mapped; subject to changed-row tracking and existing audit conditions |
| `publisher.save` | Mapped; subject to changed-row tracking and existing audit conditions |
| `publisher.merge` | Mapped; subject to changed-row tracking and existing audit conditions |
| `publisher.phone.add` | Mapped; subject to changed-row tracking and existing audit conditions |
| `note.save` | Mapped; subject to changed-row tracking and existing audit conditions |
| `note.task` | Mapped; subject to changed-row tracking and existing audit conditions |
| `note.resolve` | Mapped; subject to changed-row tracking and existing audit conditions |
| `note.complete` | Mapped; subject to changed-row tracking and existing audit conditions |
| `note.reply.read` | Mapped; subject to changed-row tracking and existing audit conditions |
| `note.reply.delete` | Mapped; subject to changed-row tracking and existing audit conditions |
| `revision.approve` | Mapped; subject to changed-row tracking and existing audit conditions |
| `revision.approve_many` | Mapped; subject to changed-row tracking and existing audit conditions |
| `settings.save` | Mapped; subject to changed-row tracking and existing audit conditions |
| `print.profile.save` | Mapped; subject to changed-row tracking and existing audit conditions |
| `area.save` | Mapped; subject to changed-row tracking and existing audit conditions |
| `area.delete` | Mapped; subject to changed-row tracking and existing audit conditions |
| `area.numbering.save` | Mapped; subject to changed-row tracking and existing audit conditions |
| `filter.save` | Mapped; subject to changed-row tracking and existing audit conditions |
| `filter.delete` | Mapped; subject to changed-row tracking and existing audit conditions |
| `backup.record` | Mapped; subject to changed-row tracking and existing audit conditions |
| `backup.snooze` | Mapped; subject to changed-row tracking and existing audit conditions |
| `delete` | Mapped; subject to changed-row tracking and existing audit conditions |
| `restore` | Mapped; subject to changed-row tracking and existing audit conditions |
| `recovery.purge` | Mapped; subject to changed-row tracking and existing audit conditions |
| `workflow.undo` | Mapped; subject to changed-row tracking and existing audit conditions |
| `setup.apply` | Mapped; subject to changed-row tracking and existing audit conditions |
| `setup.defaults` | Mapped; subject to changed-row tracking and existing audit conditions |
| `setup.onboarding.save` | Mapped; subject to changed-row tracking and existing audit conditions |
| `setup.onboarding.task` | Mapped; subject to changed-row tracking and existing audit conditions |
| `setup.ib.apply` | Mapped; subject to changed-row tracking and existing audit conditions |
| `setup.publisher-import.apply` | Mapped; subject to changed-row tracking and existing audit conditions |
| `setup.history-import.apply` | Mapped; subject to changed-row tracking and existing audit conditions |
| `setup.card-import.apply` | Mapped; subject to changed-row tracking and existing audit conditions |
| `setup.territory-helper.apply` | Mapped; subject to changed-row tracking and existing audit conditions |
| `setup.territory-helper.review` | Mapped; subject to changed-row tracking and existing audit conditions |
| `setup.territory-helper.repair` | Mapped; subject to changed-row tracking and existing audit conditions |

`loan.finish` variants: returned without completion; returned and completed; completion retained; mixed/legacy generic label. `loan.issue` can include additional card IDs. Grid add can create a historical returned or open loan and optional completion; edit can change assigned or returned date. Generic delete/restore/undo and bulk/import actions are represented per tracked record. The current audit producer explicitly skips private note changes and the geo.import, geo.postcode and geo.main.download prefixes. Address schedule configuration is a separate server path. Direct user/role administration and backup export are not covered by the existing central audit producer; this PR does not introduce new logging for those endpoints.

## Verification and limitations

Run `TZ=Europe/Copenhagen node distrikt/tests/test_activity_view.cjs` and `python -m unittest discover -s distrikt/tests -p test_activity.py -v` on fictional data. Then the existing CI suite.
Navigation is exact for supported active card, publisher, task, IB and loan/completion routes; other records, deleted objects and legacy records without IDs may have no route. Archived card/loan/completion views are read-only and use current authorized state. Geo address counts are selected IDs, not household/visit totals. The initial candidate does not include dedicated browser screenshots, comprehensive navigation tests or tests executing every mutation variant. Do not approve the release without completing these checks.
