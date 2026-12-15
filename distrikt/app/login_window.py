"""UTC visit boundaries; an authenticated lease owns an immutable interval."""
from datetime import datetime, timezone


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
