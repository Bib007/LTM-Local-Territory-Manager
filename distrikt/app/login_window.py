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


def preceding_visit(last_login, last_logout):
    """Use explicit sign-out only after an observed login; never guess expiry."""
    login, logout = timestamp(last_login), timestamp(last_logout)
    return last_logout if login is not None and logout is not None and logout >= login else last_login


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
