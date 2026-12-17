"""Login recap over the existing activity log, never a moving state summary.

Use the shared history projection and exact per-session interval.
"""
import json
import secrets
from time import monotonic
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


def _seen(receipt):
    versions = receipt.get('seen_versions', [])
    result = [value for value in versions if isinstance(value, str)] if isinstance(versions, list) else []
    if isinstance(receipt.get('version'), str) and receipt['version'] not in result:
        result.append(receipt['version'])  # Migrate the old single-version read receipt.
    return result


def _principal(runtime, user, current, expected):
    if not can_see_recap(user['permissions']):
        raise PermissionError()
    if timestamp(current) is None or expected != current:
        raise ValueError('Åbn Sket siden sidst igen.')
    path, receipts = _receipts(runtime)
    keys = {'local', 'shared'} | {'profile:' + ident for ident in runtime.accounts.data['users']}
    receipts = {key: value for key, value in receipts.items() if key in keys and isinstance(value, dict)}
    key = _receipt_key(runtime, user)
    return path, receipts, key, receipts.get(key, {}).copy()


def _already(receipt, field, current):
    marker = timestamp(receipt.get(field))
    return marker is not None and marker >= timestamp(current)


def _unread_start(receipt, previous, current, forced=False):
    """Retain an offered but unread interval when the next visit starts."""
    if forced:
        return previous
    pending, upper = timestamp(receipt.get('unread_from')), timestamp(current)
    if pending is None or upper is None or pending >= upper:
        return previous
    start = min(pending, timestamp(previous) or pending)
    read = timestamp(receipt.get('login_at'))
    if read is not None and read < upper:
        start = max(start, read)
    return start.isoformat(timespec='microseconds')


def claim_popup(runtime, user, current, expected, version, history, news, owner, previous=None, forced=False):
    # Pending claims are short-lived process state, never durable read receipts.
    with runtime.accounts.lock:
        path, receipts, key, last = _principal(runtime, user, current, expected)
        if not isinstance(owner, str) or len(owner) != 32 or any(c not in '0123456789abcdef' for c in owner):
            raise ValueError('Åbn Sket siden sidst igen.')
        claims = runtime.recap_claims
        now = monotonic()
        start = _unread_start(last, previous, current, forced)
        show_history = history and timestamp(start) is not None and (forced or not _already(last, 'login_at', current))
        show_news = news and version == runtime.server.runtime_status.version and version not in _seen(last)
        if not (show_history or show_news):
            return {'history':False,'news':False}
        active = claims.get(key)
        if active and active['until'] > now and (timestamp(active['current']) > timestamp(current) or
                active['current'] == current and active['owner'] != owner):
            return {'history':False,'news':False,'busy':True}
        if show_history and not forced:
            oldest = timestamp(last.get('unread_from'))
            latest = timestamp(last.get('unread_through'))
            if oldest is None or timestamp(start) < oldest:
                last['unread_from'] = start
            if latest is None or timestamp(current) > latest:
                last['unread_through'] = current
            receipts[key] = last
            write_private(path, receipts)
        claim = secrets.token_hex(16)
        claims[key] = dict(claim=claim, owner=owner, until=now + 30, current=current, version=version,
                           history=show_history, news=show_news)
        return {'history':show_history,'news':show_news,'claim':claim}


def acknowledge_popup(runtime, user, current, expected, claim):
    with runtime.accounts.lock:
        path, receipts, key, last = _principal(runtime, user, current, expected)
        if not isinstance(claim, str):
            return False
        if last.get('rendered_claim') == [current, claim]:
            return True  # The durable write succeeded; a retry may be recovering a lost response.
        active = runtime.recap_claims.get(key)
        if not active or active['current'] != current or active['claim'] != claim:
            return False
        if active['history'] and not _already(last, 'popup_at', current):
            last['popup_at'] = current
        version = active['version']
        if active['news'] and version == runtime.server.runtime_status.version:
            seen = _seen(last)
            if version not in seen:
                last['seen_versions'] = seen + [version]
        last['rendered_claim'] = [current, claim]
        receipts[key] = last
        write_private(path, receipts)
        if not active['history']:
            del runtime.recap_claims[key]
        return True


def mark_read(runtime, user, current, expected, token=None):
    with runtime.accounts.lock:
        path, receipts, key, last = _principal(runtime, user, current, expected)
        if not _already(last, 'login_at', current):
            last['login_at'] = current
        through = timestamp(last.get('unread_through'))
        if through is not None and through <= timestamp(current):
            last.pop('unread_from', None)
            last.pop('unread_through', None)
        receipts[key] = last
        write_private(path, receipts)
        active = runtime.recap_claims.get(key)
        if active and active['current'] == current:
            del runtime.recap_claims[key]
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
            if now is not None and _already(receipt, 'popup_at', current):
                result['history_shown'] = True
            if runtime.server.runtime_status.version in _seen(receipt):
                result['news_read'] = True
            result['previous_login_at'] = _unread_start(receipt, previous, current, forced)
        items = activity_in_window(store, result['previous_login_at'], current)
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
