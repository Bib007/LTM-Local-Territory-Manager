"""Login recap over the timestamped records visible to a local profile."""
from calendar import monthrange
from datetime import date, datetime, timedelta

from profile_accounts import can_see_recap
from workflow_store import is_ib_review, task_visible


def timestamp(value):
    try:
        parsed = datetime.fromisoformat(value.replace('Z', '+00:00'))
        return parsed if parsed.utcoffset() is not None else None
    except (AttributeError, ValueError):
        return None


def overdue_on(value):
    try:
        start = date.fromisoformat(value)
        year, month = divmod(start.year * 12 + start.month + 3, 12)
        month += 1
        return date(year, month, min(start.day, monthrange(year, month)[1])) + timedelta(days=1)
    except (TypeError, ValueError, OverflowError):
        return None


def recap(runtime, user, previous, current, forced):
    result = dict(events=[], login_at=current, issued=0, returned=0, extra={}, forced=False)
    permissions = user['permissions']
    since, until = timestamp(previous), timestamp(current)
    if not since or not until or not can_see_recap(permissions):
        return result

    def inside(value):
        at = timestamp(value)
        return at is not None and since < at <= until

    result['forced'] = forced
    can_read = {'cards.view', 'loans.view'} <= permissions
    store = runtime.server.store
    with runtime.accounts.lock, store.lock:
        for item in runtime.authors([event for event in store.activity(limit=None)
                                     if event['action'] in ('loan.issue', 'loan.finish') and inside(event['at'])]):
            issued = item['action'] == 'loan.issue'
            for entry in item.get('assignments', []):
                if not issued and entry.get('position') != 'Kort i kassen':
                    continue
                result['issued' if issued else 'returned'] += 1
                if can_read:
                    event = dict(card=entry['card'], at=item['at'], action=item['action'])
                    if 'publishers.view' in permissions:
                        event['publisher'] = entry.get('publisher', '')
                    if 'activity.view' in permissions:
                        event['actor'] = item.get('actor_name', '')
                    result['events'].append(event)

        cards = {card['id'] for card in store.all('cards') if not card.get('archived')} if 'cards.view' in permissions else set()
        notes = [note for note in store.all('notes') if note.get('entity') != 'activity' and inside(note.get('created'))] if {'notes.view', 'ib.view'} & permissions else []
        extra = result['extra']
        if 'notes.view' in permissions:
            extra['tasks'] = sum(not is_ib_review(note) and task_visible(note, user['id']) for note in notes)
        if 'cards.view' in permissions and {'ib.view', 'geo.view'} & permissions and not user.get('desk_only'):
            followups = sum(is_ib_review(note) and not note.get('resolved') and note.get('card_id') in cards
                            for note in notes) if 'ib.view' in permissions else 0
            if 'geo.view' in permissions:
                followups += sum(row.get('entity') == 'address_change' and inside(row.get('at')) for row in store.all('geo'))
            extra['followups'] = followups
        if can_read:
            lower, upper = since.astimezone().date(), until.astimezone().date()
            newly_overdue = set()
            for loan in store.all('loans'):
                threshold = overdue_on(loan.get('cycle_start'))
                if not loan.get('returned') and loan.get('card_id') in cards and threshold and lower < threshold <= upper:
                    newly_overdue.add(loan['card_id'])
            extra['overdue'] = len(newly_overdue)
    return result
