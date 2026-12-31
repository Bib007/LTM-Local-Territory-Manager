"""Bounded, local history of explicitly named application views."""
from datetime import datetime, timedelta, timezone

from activity import recap_event
from profile_policy import require

WINDOW = timedelta(days=30)
LIMIT = 5000
RIGHTS = {
    'daily': ('cards.view', 'loans.view'),
    'territories': ('cards.view',),
    'map': ('cards.view', 'geo.view'),
    'card': ('cards.view',),
    'card_history': ('cards.view', 'history.view'),
    'reports': ('reports.view',),
    'report_history': ('reports.view', 'history.view'),
    'report_preview': ('reports.view',),
    'report_print': ('reports.view',),
    'recap': ('activity.recap',),
    'recap_changes': ('activity.recap',),
    'recap_detail': ('activity.recap',),
}
CARD_EVENTS = {'card', 'card_history'}
AUDIT_ACTIONS = {'loan.issue', 'loan.finish'}


def create_table(db):
    db.execute("""CREATE TABLE IF NOT EXISTS notes.user_journey (
        id INTEGER PRIMARY KEY, actor TEXT NOT NULL, at TEXT NOT NULL,
        event TEXT NOT NULL, target TEXT NOT NULL)""")
    db.execute("CREATE INDEX IF NOT EXISTS notes.journey_time ON user_journey(at)")
    purge(db, datetime.now(timezone.utc))


def purge(db, now):
    db.execute("DELETE FROM notes.user_journey WHERE at < ?", ((now - WINDOW).isoformat(),))


def record(store, user, data):
    if user is None:
        raise PermissionError()
    event = data.get('event')
    if not isinstance(event, str) or event not in RIGHTS or set(data) - {'event', 'target_id'}:
        raise ValueError('Ukendt handling i brugerforløbet.')
    rights = user['permissions']
    if not (event.startswith('recap') and {'users.manage', 'roles.manage'} <= set(rights)):
        require(rights, RIGHTS[event])
    target = data.get('target_id', '')
    if not isinstance(target, str) or len(target) > 100 or (event in CARD_EVENTS or event == 'recap_detail') != bool(target):
        raise ValueError('Ukendt handling i brugerforløbet.')
    now = datetime.now(timezone.utc)
    # This log does not change the territory revision or create undo entries.
    with store.lock, store.db:
        if event in CARD_EVENTS and not store.get('cards', target):
            raise ValueError('Vælg et gyldigt kort.')
        if event == 'recap_detail':
            detail = store.get('notes', target)
            if not detail or detail.get('entity') != 'activity' or not recap_event(detail, rights):
                raise PermissionError()
        recent = store.db.execute(
            "SELECT actor,event,target,at FROM notes.user_journey ORDER BY id DESC LIMIT 1"
        ).fetchone()
        if recent and tuple(recent)[:3] == (user['id'], event, target) and recent['at'] >= (now - timedelta(seconds=2)).isoformat():
            return
        purge(store.db, now)
        store.db.execute("INSERT INTO notes.user_journey(actor,at,event,target) VALUES(?,?,?,?)",
                         (user['id'], now.isoformat(), event, target))
        store.db.execute("""DELETE FROM notes.user_journey WHERE id <=
            (SELECT id FROM notes.user_journey ORDER BY id DESC LIMIT 1 OFFSET ?)""", (LIMIT,))


def entries(store, user, actor='', *, login_events=()):
    if user is None:
        raise PermissionError()
    require(user['permissions'], ('settings.manage', 'activity.view'))
    if len(actor) > 100:
        raise ValueError('Vælg en gyldig bruger.')
    rights = set(user['permissions'])
    now = datetime.now(timezone.utc)
    window_start = now - WINDOW
    cutoff = window_start.isoformat()
    with store.lock:
        actors = {row[0] for row in store.db.execute(
            "SELECT DISTINCT actor FROM notes.user_journey WHERE at >= ?", (cutoff,))}
        params = (cutoff, actor) if actor else (cutoff,)
        match = ' AND actor=?' if actor else ''
        rows = store.db.execute(
            "SELECT actor,at,event,target FROM notes.user_journey WHERE at >= ?" + match
            + " ORDER BY id DESC LIMIT 200", params).fetchall()
        result = []
        for row in rows:
            item = {'actor_id': row['actor'], 'at': row['at'], 'event': row['event']}
            if row['event'] in CARD_EVENTS and 'cards.view' in rights:
                card = store.get('cards', row['target'])
                if card:
                    item['cards'] = [card['number']]
            if row['event'] == 'recap_detail':
                detail = store.get('notes', row['target'])
                detail = recap_event(detail, rights) if detail and detail.get('entity') == 'activity' else None
                if detail:
                    domain = detail['action'].split('.')[0]
                    item['event'] = {'loan': 'recap_loan', 'card': 'recap_card', 'ib': 'recap_ib'}.get(domain, row['event'])
                    item['cards'] = detail.get('cards', [])
                    item['detail_at'] = detail['at']
            result.append(item)
        if {'cards.view', 'loans.view'} <= rights:
            for audit in store.activity(limit=None):
                if audit['at'] < cutoff:
                    break
                if audit['action'] not in AUDIT_ACTIONS or not audit.get('actor_id'):
                    continue
                actors.add(audit['actor_id'])
                if actor and audit['actor_id'] != actor:
                    continue
                kept = any(a.get('complete') and a.get('position') == 'Udleveret'
                           for a in audit.get('assignments', []))
                result.append({'actor_id': audit['actor_id'], 'at': audit['at'],
                               'event': 'loan.keep' if kept else audit['action'],
                               'cards': audit.get('cards', [])})
    for ident, milliseconds in login_events:
        if not window_start.timestamp()*1000 <= milliseconds <= now.timestamp()*1000:
            continue
        actors.add(ident)
        if not actor or actor == ident:
            result.append({'actor_id': ident, 'at': datetime.fromtimestamp(milliseconds/1000, timezone.utc).isoformat(),
                           'event': 'login'})
    return {'items': sorted(result, key=lambda row: row['at'], reverse=True)[:200],
            'actors': [{'actor_id': ident} for ident in sorted(actors)]}
