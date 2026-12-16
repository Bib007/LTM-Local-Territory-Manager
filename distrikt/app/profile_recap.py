"""Login recap over the existing activity log, never a moving state summary.

Use the shared history projection and exact per-session interval.
"""
from login_window import timestamp
from activity import recap_event
from profile_accounts import can_see_recap


def activity_in_window(store, previous, current):
    since, until = timestamp(previous), timestamp(current)
    if since is None or until is None or since >= until:
        return []
    events = {}
    for item in store.activity(limit=None):
        at = timestamp(item.get('at'))
        ident = item.get('id')
        if isinstance(ident, str) and at is not None and since < at <= until:
            events.setdefault(ident, (at, item))
    return [item for _, item in sorted(events.values(),
                                       key=lambda pair: (pair[0], pair[1]['id']), reverse=True)]


def recap(runtime, user, previous, current, forced):
    result = dict(events=[], previous_login_at=previous, login_at=current,
                  first_login=current is not None and previous is None,
                  issued=0, returned=0, extra={}, forced=False)
    permissions = user['permissions']
    if not can_see_recap(permissions):
        # Do not expose timestamps or first-login status without recap access.
        return dict(events=[], previous_login_at=None, login_at=None,
                    first_login=False, issued=0, returned=0, extra={}, forced=False)

    result['forced'] = forced
    store = runtime.server.store
    with runtime.accounts.lock, store.lock:
        items = activity_in_window(store, previous, current)
        for item in runtime.authors(items):
            event = recap_event(item, permissions)
            if event is None:
                continue
            result['events'].append(event)
            if event['action'] == 'loan.issue':
                result['issued'] += len(event.get('assignments', []))
            elif event['action'] == 'loan.finish':
                result['returned'] += sum(entry.get('position') == 'Kort i kassen'
                                          for entry in event.get('assignments', []))
    return result
