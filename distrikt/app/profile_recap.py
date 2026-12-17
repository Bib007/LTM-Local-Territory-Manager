"""Login recap over the existing activity log, never a moving state summary.

Use the shared history projection and exact per-session interval.
"""
import json
from pathlib import Path

from access import write_private
from login_window import timestamp
from activity import recap_event
from profile_accounts import can_see_recap



def _receipts(runtime):
    channel = 'beta' if runtime.server.beta else 'stable'
    root = Path(runtime.server.store.root)
    path = root / ('login-visit-recap-' + channel + '.json')
    try:
        payload = json.loads(path.read_text(encoding='utf-8'))
    except (FileNotFoundError, UnicodeError, ValueError):
        payload = {}
    return path, payload if isinstance(payload, dict) else {}


def _receipt_key(runtime, user):
    return ('profile:' + user['id']) if user['id'] else ('shared' if runtime.server.access else 'local')


def mark_read(runtime, user, current, expected, token=None):
    if not can_see_recap(user['permissions']):
        raise PermissionError()
    if timestamp(current) is None or expected != current:
        raise ValueError('Åbn Sket siden sidst igen.')
    with runtime.accounts.lock:
        path, receipts = _receipts(runtime)
        keys = {'local', 'shared'} | {'profile:' + ident for ident in runtime.accounts.data['users']}
        receipts = {key: value for key, value in receipts.items()
                    if key in keys and isinstance(value, dict)}
        key = _receipt_key(runtime, user)
        last = receipts.get(key, {})
        read_at, now = timestamp(last.get('login_at')), timestamp(current)
        receipts[key] = {'login_at': last['login_at'] if read_at and read_at > now else current,
                         'version': runtime.server.runtime_status.version}
        write_private(path, receipts)
        if token:
            runtime.accounts.acknowledge_recap(token, current)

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
        _, receipts = _receipts(runtime)
        receipt = receipts.get(_receipt_key(runtime, user), {})
        if isinstance(receipt, dict):
            read_at, now = timestamp(receipt.get('login_at')), timestamp(current)
            if read_at is not None and now is not None and read_at >= now and not forced:
                result['read'] = True
            if receipt.get('version') == runtime.server.runtime_status.version and not forced:
                result['news_read'] = True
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
