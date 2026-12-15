# Sket siden sidst — backend phase (draft)
 
- Wish: `ltm-wish-since-last-login`; target 1.16.0-beta.3.
- Base: `362c92e65250ce316715f6377c9e4bede2da7def`. No release or version change.
- Reproduced in an isolated synthetic replay of the original cursor expressions:
  Monday 16:30 -> Wednesday 18:15 -> Thursday 18:15 without ACK. Thursday
  incorrectly inherited Monday as its lower bound; the Wednesday session's
  upper bound also moved to Thursday. The original implementation could
  manufacture a seven-day reset and counted loans without detail permissions.
- Each successful profile login now captures the immediately preceding account
  login and an upper UTC timestamp under the existing account lock. Session
  restoration uses its own window, not the latest account record. Existing
  remembered leases without window metadata return an unknown interval; they
  never guess from another lease. Verify-only password checks and modal ACK do
  not advance or consume a window. An administrative replay can only replay
  a known active window; it no longer invents history.
- The period filter uses the existing activity records, inclusive upper and
  exclusive lower bound, aware timestamps, event IDs and no 200-row cap.
  Legacy loan counts are derived from permitted details. Removed current-state
  task/follow-up and overdue counters; actual events must come from the shared
  history integration.
- This is NOT the completed feature. The old modal is unchanged. Before review,
  integrate the approved CHANGE HISTORY formatter/navigation and permission
  projection, and implement the dashboard panel and first/empty states.
- The backend also supports native and legacy LAN/shared-password installations.
  Native registers its first authorized dashboard recap request once per server
  process; reloading the browser does not create a visit. If a native launcher
  reuses its running server, it is the same program session. A shared password
  cannot establish individual users, so each successful shared login advances
  the existing shared principal. Both modes persist only the latest UTC marker
  in their own private, channel-specific files. A remembered lease is the same
  authenticated session after restart, not a new password login or page refresh.
  The new profile-less GET is guarded by the existing CSRF/host/LAN checks.
  If a visit marker cannot be persisted, a new recap cannot be established;
  no session or timestamp is invented.
- The history store deliberately excludes private task changes; never bypass
  that protection to fill a recap. Some older events lack a stable target ID;
  use a safe history fallback from the shared implementation.
- Synthetic unit and HTTP tests are included; execute the focused tests and
  real browser scenarios on a checked-out candidate. No production data.
