"""E69 synthetic Desktop review. No HTTP, synchronization or account writes.

The fixture supplies trusted group bindings and received proposals, never HTTP
parameters. Only a temporary Desktop with the synthetic schema can use this.
"""
from hashlib import sha256
import json
from unicodedata import normalize
from uuid import UUID

from profile_accounts import ProfileAccounts
from publisher_data import names
from store import Store


def _check(condition):
    if not condition:
        raise ValueError('Forslaget skal kontrolleres igen.')


def _key(value):
    return ' '.join(normalize('NFC', value).casefold().split())


def _text(value, limit):
    _check(type(value) is str and value.isprintable() and 0 < len(value) <= limit
           and value == value.strip())
    return value


# Provisioned only by the synthetic integration fixture. Operational D20 stores
# must first cover receipt/decision evidence in their recovery protocol.
FIXTURE_SCHEMA = """
CREATE TABLE e69_test_groups(group_id TEXT PRIMARY KEY, group_revision INTEGER, name TEXT UNIQUE);
CREATE TABLE e69_test_inbox(proposal_id TEXT PRIMARY KEY, group_id TEXT, group_revision INTEGER,
    name TEXT, reason TEXT, decision TEXT, publisher_id TEXT, reviewer TEXT);
"""


def review(store, accounts, token, proposal_id, *, decision=None, expected=None,
           existing_id=None, new_name=None):
    """Preview or atomically decide one previously received fictional proposal."""
    if (type(store) is not Store or type(accounts) is not ProfileAccounts
            or accounts.root.resolve() != store.root or store._desktop_outbox is not None):
        raise PermissionError
    with accounts.authorized_session(token) as actor:
        if actor['desk_only'] or not {'settings.manage','roles.manage','users.manage',
                                      'publishers.manage','publishers.view'} <= actor['permissions']:
            raise PermissionError
        with store.transaction():
            _check(store.require('settings','config').get('portal_opt_in') is True)
            _check(store.db.execute("""SELECT count(*) FROM main.sqlite_master WHERE type='table'
                AND name IN ('e69_test_groups','e69_test_inbox')""").fetchone()[0]==2)
            _check(type(proposal_id) is str and str(UUID(proposal_id)) == proposal_id)
            row = store.db.execute("""SELECT p.name,p.reason,g.name,g.group_id,g.group_revision
                FROM main.e69_test_inbox p JOIN main.e69_test_groups g
                ON p.group_id=g.group_id AND p.group_revision=g.group_revision
                WHERE p.proposal_id=? AND p.decision IS NULL""", (proposal_id,)).fetchone()
            _check(row is not None)
            name, reason, group, group_id, revision = row
            _check(_text(name,100).startswith('TEST-') and _text(group,100).startswith('TEST-'))
            _text(reason,240)
            _check(type(revision) is int and revision > 0 and str(UUID(group_id)) == group_id)
            people = store.all('publishers')
            by_name = {}
            for person in people:
                for alias in names(person):
                    by_name.setdefault(_key(alias),set()).add(person['id'])
            matches = sorted((p['id'],p['name'],p.get('group','')) for p in people
                             if p['id'] in by_name.get(_key(name),set()))
            version = sha256(json.dumps([proposal_id,list(row),matches],ensure_ascii=False).encode()).hexdigest()
            if decision is None:
                _check(expected is None and existing_id is None and new_name is None)
                return dict(name=name,reason=reason,group=group,version=version,
                            duplicate=bool(matches),matches=[
                                dict(id=pid,name=label,group=team,selectable=team==group)
                                for pid,label,team in matches])
            _check(expected==version and decision in ('existing','create','reject'))
            selected = None
            if decision=='existing':
                _check(new_name is None and any(pid==existing_id and team==group
                                               for pid,_,team in matches))
                selected=existing_id
            elif decision=='create':
                _check(existing_id is None)
                label = name if new_name is None else _text(new_name,100)
                _check(label.startswith('TEST-') and _key(label) not in by_name)
                _check(matches or label==name)
                selected=store._mutate('publisher.save',dict(name=label,group=group))['id']
            else:
                _check(existing_id is None and new_name is None)
            updated=store.db.execute("""UPDATE main.e69_test_inbox SET decision=?,publisher_id=?,reviewer=?
                WHERE proposal_id=? AND decision IS NULL""",(decision,selected,actor['id'],proposal_id))
            _check(updated.rowcount==1)
            return dict(decision=decision,publisher_id=selected)
