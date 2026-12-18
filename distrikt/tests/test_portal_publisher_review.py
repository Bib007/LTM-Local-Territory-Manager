import sys
import tempfile
import unittest
from pathlib import Path
from uuid import uuid4

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'app'))
from portal_publisher_review import FIXTURE_SCHEMA, review, receive_fixture
from profile_accounts import ProfileAccounts
from store import Store


class ReviewTests(unittest.TestCase):
    def setUp(self):
        folder=tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.store=Store(folder.name)
        self.addCleanup(self.store.close)
        self.accounts=ProfileAccounts(folder.name)
        self.accounts.bootstrap('TEST-Admin','Fiktiv-password-123')
        self.token=self.accounts.login('TEST-Admin','Fiktiv-password-123','fixture')
        self.db=self.store.db
        self.db.executescript(FIXTURE_SCHEMA)
        self.pid,self.gid=str(uuid4()),str(uuid4())
        with self.store.transaction():
            self.store._mutate('portal.setup.enable',{})
            self.db.execute("INSERT INTO e69_test_groups VALUES (?,1,'TEST-A')",(self.gid,))
            epoch,actor=str(uuid4()),str(uuid4())
            self.db.execute("INSERT INTO e69_test_authority VALUES (?,?,1,?,'group_assistant')",(epoch,actor,self.gid))
        self.proposal=dict(proposal_id=self.pid,epoch_id=epoch,actor_account_id=actor,auth_revision=1,
                           group_id=self.gid,group_revision=1,name='TEST-Anne',reason='Fiktivt forslag')
        receive_fixture(self.store,self.proposal)

    def test_receipt_replay_and_revocation(self):
        self.assertTrue(receive_fixture(self.store,self.proposal)['received'])
        for changes in [dict(name='TEST-Changed'),dict(auth_revision=True),dict(epoch_id=str(uuid4())),
                        dict(group_id=str(uuid4())),dict(role='group_overseer')]:
            with self.assertRaises(ValueError):
                receive_fixture(self.store,dict(self.proposal,**changes))
        self.assertEqual(self.db.execute("SELECT COUNT(*) FROM e69_test_inbox").fetchone()[0],1)
        version=self.call()['version']
        with self.store.transaction():
            self.db.execute("UPDATE e69_test_authority SET role='publisher'")
        with self.assertRaises(ValueError):
            self.call(decision='create',expected=version)
        with self.assertRaises(ValueError):
            receive_fixture(self.store,self.proposal)
        self.assertEqual(self.store.all('publishers'),[])

    def test_changed_inbox_content_blocks_review(self):
        with self.store.transaction():
            self.db.execute("UPDATE e69_test_inbox SET reason='Edited'")
        with self.assertRaises(ValueError):
            self.call()

    def call(self,**kw):
        return review(self.store,self.accounts,self.token,self.pid,**kw)

    def add_person(self,group='TEST-A'):
        return self.store.mutate('publisher.save',dict(name='TEST-ANNE',group=group))['id']

    def test_existing_no_automatic_creation_or_group_change(self):
        pid=self.add_person()
        view=self.call()
        self.assertTrue(view['duplicate'])
        self.assertEqual(self.call(decision='existing',existing_id=pid,expected=view['version'])['publisher_id'],pid)
        self.assertEqual(len(self.store.all('publishers')),1)
        with self.assertRaises(ValueError):
            self.call(decision='create',expected=view['version'])

    def test_new_requires_unique_name_after_warning(self):
        self.add_person('TEST-B')
        view=self.call()
        self.assertFalse(view['matches'][0]['selectable'])
        with self.assertRaises(ValueError):
            self.call(decision='existing',existing_id=view['matches'][0]['id'],expected=view['version'])
        with self.assertRaises(ValueError):
            self.call(decision='create',expected=view['version'])
        result=self.call(decision='create',expected=view['version'],new_name='TEST-Anne M')
        self.assertEqual(self.store.require('publishers',result['publisher_id'])['group'],'TEST-A')
        self.assertEqual(len(self.accounts.data['users']),1)

    def test_stale_preview_and_rejection(self):
        version=self.call()['version']
        self.add_person()
        with self.assertRaises(ValueError):
            self.call(decision='create',expected=version)
        self.call(decision='reject',expected=self.call()['version'])
        self.assertEqual(len(self.store.all('publishers')),1)

    def test_wrong_role_and_changed_group_denied(self):
        role=self.accounts.save_role(self.token,'TEST-Reader',['publishers.view'])
        self.accounts.save_user(self.token,'TEST-Reader',[role],password='Fiktiv-password-345')
        reader=self.accounts.login('TEST-Reader','Fiktiv-password-345','fixture')
        with self.assertRaises(PermissionError):
            review(self.store,self.accounts,reader,self.pid)
        with self.store.transaction():
            self.db.execute('UPDATE e69_test_groups SET group_revision=2')
        with self.assertRaises(ValueError):
            self.call()

    def test_decision_failure_rolls_back_creation(self):
        import sqlite3
        self.db.execute("""CREATE TRIGGER stop_review BEFORE UPDATE ON e69_test_inbox
            BEGIN SELECT RAISE(ABORT,'fixture'); END""")
        with self.assertRaises(sqlite3.IntegrityError):
            self.call(decision='create',expected=self.call()['version'])
        self.assertEqual(self.store.all('publishers'),[])

    def test_disabled_or_missing_inbox_denies_access(self):
        with self.store.transaction():
            config=self.store.require('settings','config')
            config['portal_opt_in']=False
            self.store.put('settings',config)
        with self.assertRaises(ValueError):
            self.call()
        with self.store.transaction():
            self.store._mutate('portal.setup.enable',{})
            self.db.execute('DROP TABLE e69_test_inbox')
        with self.assertRaises(ValueError):
            self.call()

    def test_retained_alias_also_triggers_warning(self):
        pid=self.add_person()
        with self.store.transaction():
            person=self.store.require('publishers',pid)
            person.update(name='TEST-New',aliases=['TEST-Anne'])
            self.store.put('publishers',person)
        self.assertEqual(self.call()['matches'][0]['id'],pid)
