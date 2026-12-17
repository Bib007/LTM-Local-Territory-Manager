"""Synthetic regressions for stable per-authentication recap intervals."""
import concurrent.futures
from datetime import datetime, timezone
from pathlib import Path
import sys
import tempfile
import unittest
from types import SimpleNamespace
from threading import RLock
from unittest.mock import patch

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'app'))
from login_window import timestamp, window_at, restore_window
from profile_accounts import ProfileAccounts
from profile_recap import activity_in_window, mark_read, recap

PASSWORD='Fiktiv-password-123'


class LoginWindowTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.now=[datetime(2026,12,14,15,30,tzinfo=timezone.utc).timestamp()]
        self.accounts=self.new_accounts()
        self.admin_id=self.accounts.bootstrap('Fiktiv A',PASSWORD)
        self.first=self.login()
        role=self.accounts.save_role(self.first,'Fiktiv role',['activity.recap','cards.view','loans.view'])
        self.accounts.save_user(self.first,'Fiktiv B',[role],password=PASSWORD)

    def new_accounts(self):
        return ProfileAccounts(self.temp.name,clock=lambda:1000,wall_clock=lambda:self.now[0])

    def login(self,name='Fiktiv A',remember=False):
        return self.accounts.login(name,PASSWORD,'fictional-client',remember=remember)

    def test_two_users_multiple_devices_reload_ack_and_legacy_cursor(self):
        first=self.accounts.login_window(self.first)
        self.assertIsNone(first[0])
        self.now[0]+=60
        b1=self.login('Fiktiv B')
        self.now[0]+=60
        # Older versions left the unacknowledged lower marker in the account.
        self.accounts.data['users'][self.admin_id]['recap_since']='2020-01-01T00:00:00+00:00'
        a2=self.login(remember=True)
        a2_window=self.accounts.login_window(a2)
        self.assertEqual(a2_window[0],first[1])
        self.now[0]+=60
        b2=self.login('Fiktiv B')
        self.assertEqual(self.accounts.login_window(b2)[0],self.accounts.login_window(b1)[1])
        self.now[0]+=60
        a3=self.login()
        self.assertEqual(self.accounts.login_window(a3)[0],a2_window[1])
        for _ in range(3):
            with self.accounts.authorized_session(a2):pass
            self.assertEqual(self.accounts.login_window(a2),a2_window)
        self.accounts.acknowledge_recap(a2,a2_window[1])
        self.assertEqual(self.accounts.login_window(a2),a2_window)
        self.assertEqual(self.accounts.login_window(self.first),first)
        restarted=self.new_accounts()
        self.assertEqual(restarted.login_window(a2),a2_window)
        self.assertEqual(restarted.data['users'][self.admin_id]['last_login'],self.accounts.login_window(a3)[1])
        with self.assertRaises(PermissionError):restarted.login_window(a3)

    def test_read_receipt_survives_restart_without_consuming_the_window(self):
        def runtime(accounts, version):
            store=SimpleNamespace(root=self.temp.name,lock=RLock(),activity=lambda **_:[])
            server=SimpleNamespace(beta=True,access=None,store=store,
                                   runtime_status=SimpleNamespace(version=version))
            return SimpleNamespace(server=server,accounts=accounts,authors=lambda rows:rows)

        version='1.16.0-beta.3'
        self.now[0]+=60
        session=self.login(remember=True)
        window=self.accounts.login_window(session)
        with self.accounts.authorized_session(session) as user:
            mark_read(runtime(self.accounts,version),user,window[1],window[1],session)
        restarted=self.new_accounts()
        with restarted.authorized_session(session) as user:
            self.assertEqual(restarted.login_window(session),window)
            receipt=recap(runtime(restarted,version),user,*window)
            self.assertTrue(receipt['read'])
            self.assertTrue(receipt['news_read'])
            updated=recap(runtime(restarted,'1.16.0-beta.4'),user,*window)
            self.assertTrue(updated['read'])
            self.assertFalse(updated.get('news_read',False))

    def test_simultaneous_logins_are_serialized(self):
        baseline=self.accounts.login_window(self.first)[1]
        self.now[0]+=60
        with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
            tokens=list(pool.map(lambda _:self.login(),range(2)))
        windows=[self.accounts.login_window(token) for token in tokens]
        self.assertEqual(sum(row[0]==baseline for row in windows),1)
        self.assertEqual(sum(row[0]==row[1] for row in windows),1)
        self.assertEqual(self.accounts.login_window(self.first)[1],baseline)

    def test_verification_and_failed_persistence_do_not_advance_cursor(self):
        first=self.accounts.login_window(self.first)
        self.now[0]+=60
        self.accounts.confirm_password(self.first,PASSWORD,'fictional-client')
        with patch('profile_accounts.write_private',side_effect=OSError('synthetic')):
            with self.assertRaises(OSError):self.login(remember=True)
        self.assertEqual(self.accounts.data['users'][self.admin_id]['last_login'],first[1])
        self.assertEqual(self.accounts.login_window(self.first),first)
        self.assertEqual(self.accounts.login_window(self.login())[0],first[1])

    def test_legacy_remembered_lease_has_no_guessed_window(self):
        token=self.login(remember=True)
        records=self.accounts.remembered.records
        for record in records.values():record.pop('login_window',None)
        self.accounts.remembered._replace(records)
        self.assertEqual(self.new_accounts().login_window(token),(None,None,False))


class ActivityWindowTests(unittest.TestCase):
    def test_dst_bounds_dedup_empty_and_many(self):
        previous='2026-10-25T02:30:00+02:00'
        current='2026-10-25T02:30:00+01:00'
        self.assertEqual((timestamp(current)-timestamp(previous)).total_seconds(),3600)
        self.assertEqual(restore_window(window_at(previous,timestamp(current).timestamp())),
                         ('2026-10-25T00:30:00.000000+00:00','2026-10-25T01:30:00.000000+00:00'))
        rows=[{'id':str(i),'at':'2026-10-25T01:00:00+00:00'} for i in range(450)]
        rows += [rows[0],{'id':'lower','at':previous},{'id':'upper','at':current},
                 {'id':'old','at':'2026-10-25T00:29:59+00:00'},
                 {'id':'future','at':'2026-10-25T01:30:00.000001+00:00'},
                 {'id':'naive','at':'2026-10-25T01:00:00'}]
        class Store:
            def activity(self,limit=200):
                assert limit is None
                return rows
        self.assertEqual(len(activity_in_window(Store(),previous,current)),451)
        self.assertEqual(activity_in_window(Store(),previous,current)[0]['id'],'upper')
        self.assertEqual(activity_in_window(Store(),None,current),[])
        self.assertEqual(activity_in_window(Store(),current,current),[])


if __name__=='__main__':unittest.main()
