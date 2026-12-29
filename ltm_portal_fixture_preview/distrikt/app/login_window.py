"""UTC visit boundaries; an authenticated lease owns an immutable interval."""
from datetime import datetime, timezone
import json
from pathlib import Path


def timestamp(value):
    try:
        parsed = datetime.fromisoformat(value.replace('Z', '+00:00'))
        return parsed.astimezone(timezone.utc) if parsed.utcoffset() is not None else None
    except (AttributeError, TypeError, ValueError, OverflowError):
        return None


def window_at(previous, wall_time):
    """The lower marker is the preceding successful login, never an ACK."""
    current = datetime.fromtimestamp(wall_time, timezone.utc)
    lower = timestamp(previous)
    # A clock rollback must not move the persisted cursor backwards.
    if lower is not None and current < lower:
        current = lower
    return (lower.isoformat(timespec='microseconds') if lower is not None else None,
            current.isoformat(timespec='microseconds'))


def preceding_visit(last_login, last_logout, last_contact=None):
    """Use sign-out or a confirmed contact, never an inferred closure or expiry."""
    login, logout, contact = timestamp(last_login), timestamp(last_logout), timestamp(last_contact)
    if login is not None and logout is not None and logout >= login:
        return last_logout
    return last_contact if login is not None and contact is not None and contact >= login else last_login


class RecapContacts:
    """One private, throttled contact timestamp for each current account lease."""
    def __init__(self, path):
        self.path = Path(path)
        try:
            value = json.loads(self.path.read_text(encoding='utf-8'))
        except (FileNotFoundError, UnicodeError, ValueError):
            value = {}
        self.saved = value if isinstance(value, dict) else {}
        self.latest = {**self.saved}

    @staticmethod
    def _time(row, login):
        return row[1] if isinstance(row, list) and len(row) in (2, 3) and row[0] == login else None

    def last(self, ident, login):
        return self._time(self.latest.get(ident), login)

    def visit(self, ident, login):
        row = self.latest.get(ident)
        if self._time(row, login) is not None and len(row) == 3:
            return restore_window(row[2])
        return None, None

    def _save(self, ident, row, users):
        from access import write_private
        records = {key: value for key, value in self.saved.items() if key in users}
        records[ident] = row
        write_private(self.path, records)
        self.saved = records

    def reopen(self, ident, login, now, users):
        contact = self.last(ident, login)
        if timestamp(contact) is None:
            return False
        previous, current = window_at(contact, now)
        if timestamp(current) <= timestamp(previous):
            return False
        row = [login, current, [previous, current]]
        self._save(ident, row, users)
        self.latest[ident] = row
        return True

    def record(self, ident, login, now, users, *, flush=False):
        previous = timestamp(self.last(ident, login))
        candidate = window_at(login, now)[1]
        point = timestamp(candidate)
        if previous is not None and point < previous:
            return
        visit = self.visit(ident, login)
        row = [login, candidate, list(visit)] if visit[1] is not None else [login, candidate]
        self.latest[ident] = row
        saved = timestamp(self._time(self.saved.get(ident), login))
        if saved is not None and (point <= saved or not flush and (point - saved).total_seconds() < 45):
            return
        self._save(ident, row, users)

def restore_window(value):
    """Legacy remembered leases have no reliable session-specific interval."""
    if not isinstance(value, (tuple, list)) or len(value) != 2:
        return None, None
    previous, current = value
    upper, lower = timestamp(current), timestamp(previous)
    if upper is None or (previous is not None and (lower is None or lower > upper)):
        return None, None
    return (lower.isoformat(timespec='microseconds') if lower is not None else None,
            upper.isoformat(timespec='microseconds'))


class InstallationVisits:
    """One local/shared principal; persist only the most recent visit marker.

    The caller holds its existing server/account or access lock. Native and
    shared-password installations, and Stable/Beta, use distinct files.
    """
    def __init__(self, root, channel):
        self.path = Path(root) / ('login-visit-' + channel + '.json')

    def prepare(self, wall_time):
        try:
            value = json.loads(self.path.read_text(encoding='utf-8'))
            previous = preceding_visit(value.get('last_login'), value.get('last_logout')) if isinstance(value, dict) else None
        except (FileNotFoundError, ValueError, UnicodeError):
            previous = None
        return window_at(previous, wall_time)

    def commit(self, window):
        from access import write_private
        write_private(self.path, {'last_login': window[1]})

    def logout(self, login_at, wall_time):
        from access import write_private
        try:
            value = json.loads(self.path.read_text(encoding='utf-8'))
        except (FileNotFoundError, ValueError, UnicodeError):
            return
        if isinstance(value, dict) and login_at is not None and login_at == value.get('last_login'):
            value['last_logout'] = window_at(login_at, wall_time)[1]
            write_private(self.path, value)
