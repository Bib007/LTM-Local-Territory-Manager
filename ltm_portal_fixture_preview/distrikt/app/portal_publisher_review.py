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
CREATE TABLE e69_test_authority(epoch_id TEXT,account_id TEXT PRIMARY KEY,auth_revision INTEGER,
    group_id TEXT,role TEXT);
CREATE TABLE e69_test_receipts(proposal_id TEXT PRIMARY KEY,digest TEXT NOT NULL,
    epoch_id TEXT,account_id TEXT,auth_revision INTEGER);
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
            receipt=store.db.execute("""SELECT digest,epoch_id,account_id,auth_revision
                FROM main.e69_test_receipts WHERE proposal_id=?""",(proposal_id,)).fetchone()
            _check(receipt is not None)
            original=dict(proposal_id=proposal_id,epoch_id=receipt[1],actor_account_id=receipt[2],
                          auth_revision=receipt[3],group_id=group_id,group_revision=revision,
                          name=name,reason=reason)
            _check(receipt[0]==_digest(original))
            _authorize(store,original)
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


def _digest(row):
    return sha256(json.dumps(row,sort_keys=True,ensure_ascii=False,separators=(',',':')).encode()).hexdigest()


def _authorize(store,row):
    _check(store.db.execute("""SELECT 1 FROM main.e69_test_authority a
            JOIN main.e69_test_groups g ON a.group_id=g.group_id
            WHERE a.epoch_id=? AND a.account_id=? AND a.auth_revision=?
            AND a.group_id=? AND g.group_revision=? AND a.role IN ('group_assistant','group_overseer')""",
            (row['epoch_id'],row['actor_account_id'],row['auth_revision'],
             row['group_id'],row['group_revision'])).fetchone() is not None)


def receive_fixture(store, proposal):
    """Import a synthetic row through a previously provisioned authority binding.

    The test host must supply trusted scope independently of the proposal. No
    listener, migration, production peer or untrusted HTTP input uses this.
    """
    _check(type(store) is Store and store._desktop_outbox is None)
    _check(type(proposal) is dict and proposal.keys()=={
        'proposal_id','epoch_id','actor_account_id','auth_revision','group_id',
        'group_revision','name','reason'})
    row=dict(proposal)
    for key in ('proposal_id','epoch_id','actor_account_id','group_id'):
        _check(type(row[key]) is str and str(UUID(row[key]))==row[key])
    for key in ('auth_revision','group_revision'):
        _check(type(row[key]) is int and 1<=row[key]<=2**53-1)
    _check(_text(row['name'],100).startswith('TEST-'))
    _text(row['reason'],240)
    digest=_digest(row)
    pid=row['proposal_id']
    with store.transaction():
        _check(store.require('settings','config').get('portal_opt_in') is True)
        _authorize(store,row)
        existing=store.db.execute("""SELECT r.digest,p.group_id,p.group_revision,p.name,p.reason
            FROM main.e69_test_receipts r LEFT JOIN main.e69_test_inbox p ON p.proposal_id=r.proposal_id
            WHERE r.proposal_id=?""",(pid,)).fetchone()
        payload=(row['group_id'],row['group_revision'],row['name'],row['reason'])
        if existing:
            _check(tuple(existing)==(digest,*payload))
        else:
            _check(not store.db.execute("SELECT 1 FROM main.e69_test_inbox WHERE proposal_id=?",(pid,)).fetchone())
            _check(store.db.execute("SELECT count(*) FROM main.e69_test_inbox").fetchone()[0]<512)
            store.db.execute("INSERT INTO main.e69_test_inbox VALUES (?,?,?,?,?,NULL,NULL,NULL)",(pid,*payload))
            store.db.execute("INSERT INTO main.e69_test_receipts VALUES (?,?,?,?,?)",
                             (pid,digest,row['epoch_id'],row['actor_account_id'],row['auth_revision']))
        return {'proposal_id':pid,'received':True}
