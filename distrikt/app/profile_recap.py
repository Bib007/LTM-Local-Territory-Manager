"""Login recap over the existing activity log, never a moving state summary.

The readable-history integration will supply the broader permission-filtered
event presentation. Until then retain the legacy loan-event response shape.
"""
from login_window import timestamp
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
    if not can_see_recap(permissions) or not {'cards.view', 'loans.view'} <= permissions:
        return result

    result['forced'] = forced
    store = runtime.server.store
    with runtime.accounts.lock, store.lock:
        items = [item for item in activity_in_window(store, previous, current)
                 if item['action'] in ('loan.issue', 'loan.finish')]
        for item in runtime.authors(items):
            issued = item['action'] == 'loan.issue'
            for entry in item.get('assignments', []):
                if not issued and entry.get('position') != 'Kort i kassen':
                    continue
                event = dict(card=entry['card'], at=item['at'], action=item['action'])
                if 'publishers.view' in permissions:
                    event['publisher'] = entry.get('publisher', '')
                if 'activity.view' in permissions:
                    event['actor'] = item.get('actor_name', '')
                result['events'].append(event)
                result['issued' if issued else 'returned'] += 1
    return result
