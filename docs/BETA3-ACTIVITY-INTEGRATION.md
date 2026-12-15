# Combined activity and login recap candidate

PR #297 consolidates #293, #294 and #295; do not merge those drafts individually.
No version bump or release is part of this candidate.

- Recap uses the immutable previous/current successful login markers and the
  same permission projection and formatter as history. Counts are based on
  returned authorized events; news is not an event.
- Only domain-authorized actions enter recap. Generic legacy records lacking
  identifiable targets are omitted from recap rather than guessed. The original
  audit log is retained. Private task mutations, including composite recovery,
  are not copied into new public logs. No new task text/addresses/phones.
- Exact loan/completion navigation is read-only for partial readers/archived
  cards, with no name or number guessing. Unsupported/deleted targets remain
  safe non-links. Historical rows lacking fields cannot reconstruct prior data.
- The news registry in `release-news.js` accepts a base Stable version and
  minimum Beta number, localized title/body, explicit rights, optional existing
  application action, and optional **bundled fictional** screenshot and alt text
  in both languages. Only `/recap-news/[a-z0-9-]+.png` assets may be used. No
  remote images, personal data or empty image placeholder. The only approved
  1.16.0 news is specific-publisher lookup. No screenshot is included in this
  candidate pending verified real fixture imagery.
- Dedicated browser CI covers actual local app login, recap/history, record
  navigation, publisher lookup, first/empty states, desktop and touch mobile,
  Danish/English and light/dark. It saves fictional screenshots.
- Focused Python/Node tests cover activity snapshots, multi-issue/return/retain,
  failed transactions, undo, backup preservation, role projection and news.
  The full runtime action matrix is not certified merely by CI pass: use the
  inventory in ACTIVITY-HISTORY.md; separately review intentionally excluded
  legacy/direct administrative operations.

Before release inspect the actual CI screenshots, review any outstanding action
variants, confirm all required checks on the final exact HEAD and obtain owner
approval. Do not populate product news from production screenshots.
