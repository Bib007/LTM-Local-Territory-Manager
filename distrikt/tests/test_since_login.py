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
from profile_recap import acknowledge_popup, activity_in_window, claim_popup, mark_read, recap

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
            return SimpleNamespace(server=server,accounts=accounts,authors=lambda rows:rows,recap_claims={})

        version='1.16.0-beta.3'
        self.now[0]+=60
        session=self.login(remember=True)
        window=self.accounts.login_window(session)
        with self.accounts.authorized_session(session) as user:
            live=runtime(self.accounts,version)
            claim=claim_popup(live,user,window[1],window[1],version,False,True,'a'*32)
            self.assertTrue(acknowledge_popup(live,user,window[1],window[1],claim['claim']))
            mark_read(live,user,window[1],window[1],session)
        restarted=self.new_accounts()
        with restarted.authorized_session(session) as user:
            self.assertEqual(restarted.login_window(session),window)
            receipt=recap(runtime(restarted,version),user,*window)
            self.assertTrue(receipt['read'])
            self.assertTrue(receipt['news_read'])
            updated=recap(runtime(restarted,'1.16.0-beta.4'),user,*window)
            self.assertTrue(updated['read'])
            self.assertFalse(updated.get('news_read',False))

    def test_only_actual_latest_logout_moves_lower_bound_and_it_survives_restart(self):
        self.now[0]+=5.75
        newest=self.login(remember=True)
        newest_upper=self.accounts.login_window(newest)[1]
        self.now[0]+=1.25
        self.accounts.logout(self.first)
        self.assertNotIn('last_logout',self.accounts.data['users'][self.admin_id])
        self.now[0]+=0.5
        self.accounts.logout(newest)
        logout=self.accounts.data['users'][self.admin_id]['last_logout']
        self.assertEqual((timestamp(logout)-timestamp(newest_upper)).total_seconds(),1.75)
        self.assertEqual(self.accounts.data['users'][self.admin_id]['last_login'],newest_upper)
        self.accounts=self.new_accounts()
        self.now[0]+=2.25
        a=self.login()
        self.assertEqual(self.accounts.login_window(a)[0],logout)
        b=self.login('Fiktiv B')
        self.assertIsNone(self.accounts.login_window(b)[0])
        self.accounts.sessions[a]['expires']=999
        self.now[0]+=600
        self.accounts.logout(a)
        self.assertEqual(self.accounts.data['users'][self.admin_id]['last_logout'],logout,'Expiry is not sign-out')
        active=self.accounts.data['users'][self.admin_id]['last_login']
        self.assertEqual(self.accounts.login_window(self.login())[0],active)

    def test_last_contact_survives_abandoned_tab_and_restart_but_never_becomes_logout(self):
        old = self.accounts.login_window(self.first)[1]
        self.now[0] += 12.5
        self.accounts.record_recap_contact(self.first, flush=True)
        self.now[0] += 2
        restarted = self.new_accounts()
        self.accounts = restarted
        token = self.login()
        lower, current, _ = restarted.login_window(token)
        self.assertEqual((timestamp(lower)-timestamp(old)).total_seconds(),12.5)
        self.assertEqual((timestamp(current)-timestamp(lower)).total_seconds(),2)
        self.assertNotIn('last_logout',restarted.data['users'][self.admin_id])
        self.now[0] += 0.75
        restarted.record_recap_contact(token)
        self.now[0] += 1
        restarted.logout(token)
        self.now[0] += 1
        following = self.login()
        self.assertEqual((timestamp(restarted.login_window(following)[0])-timestamp(current)).total_seconds(),1.75)

    def test_same_authenticated_lease_gets_new_recap_visit_only_on_confirmed_return(self):
        token=self.login(remember=True)
        auth_window=self.accounts.login_window(token)
        self.now[0]+=10.25
        self.accounts.record_recap_contact(token,flush=True)
        self.assertEqual(self.accounts.login_window(token),auth_window,'Ordinary contact is not a new visit')
        self.now[0]+=18.5
        presence_sequence=self.accounts.presence_sequence
        self.assertTrue(self.accounts.record_recap_return(token))
        lower,upper,_=self.accounts.login_window(token)
        self.assertEqual((timestamp(lower)-timestamp(auth_window[1])).total_seconds(),10.25)
        self.assertEqual((timestamp(upper)-timestamp(lower)).total_seconds(),18.5)
        self.assertEqual(self.accounts.presence_sequence,presence_sequence,'No auth event from recap visit')
        self.assertEqual(self.accounts.data['users'][self.admin_id]['last_login'],auth_window[1])
        self.assertNotIn('last_logout',self.accounts.data['users'][self.admin_id])
        self.now[0]+=3
        self.accounts.record_recap_contact(token,flush=True)
        self.accounts=self.new_accounts()
        self.assertEqual(self.accounts.login_window(token),(lower,upper,False))
        self.now[0]+=20
        self.assertTrue(self.accounts.record_recap_return(token))
        later=self.accounts.login_window(token)
        self.assertEqual((timestamp(later[0])-timestamp(upper)).total_seconds(),3)
        self.assertEqual((timestamp(later[1])-timestamp(later[0])).total_seconds(),20)

    def test_portable_account_backup_omits_authentication_timestamps(self):
        from profile_recovery import backup_value, parsed_backup
        self.now[0]+=2.25
        self.accounts.logout(self.first)
        original=self.accounts.data['users'][self.admin_id]
        self.assertIn('last_logout',original)
        portable=backup_value(self.accounts)
        copied=parsed_backup(portable)['users'][self.admin_id]
        self.assertNotIn('last_login',copied)
        self.assertNotIn('last_logout',copied)
        self.assertIn('last_logout',original)
        self.assertEqual(copied['name'],original['name'])

    def test_atomic_popup_claims_isolate_users_and_remain_stable_across_version_changes(self):
        claims={}
        def runtime(version):
            store=SimpleNamespace(root=self.temp.name,lock=RLock(),activity=lambda **_:[])
            server=SimpleNamespace(beta=True,access=None,store=store,
                                   runtime_status=SimpleNamespace(version=version))
            return SimpleNamespace(server=server,accounts=self.accounts,authors=lambda rows:rows,recap_claims=claims)
        v1='1.16.0-beta.5';v2='1.16.0-beta.6'
        self.now[0]+=1.125
        token=self.login(remember=True)
        a=self.accounts.login_window(token)[1]
        def claim(version,token,current,owner='a'):
            with self.accounts.authorized_session(token) as user:
                previous=self.accounts.login_window(token)[0]
                return claim_popup(runtime(version),user,current,current,version,True,True,owner*32,previous)
        def ack(version,token,current,receipt):
            with self.accounts.authorized_session(token) as user:
                return acknowledge_popup(runtime(version),user,current,current,receipt)
        with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
            outcomes=list(pool.map(lambda owner:claim(v1,token,a,owner),['a','b']))
        self.assertEqual(sum(bool(result.get('claim')) for result in outcomes),1)
        self.assertEqual(sum(bool(result.get('busy')) for result in outcomes),1)
        owner,old=next((tab,result['claim']) for tab,result in zip('ab',outcomes) if result.get('claim'))
        with self.accounts.authorized_session(token) as user:
            snapshot=recap(runtime(v1),user,None,a,False)
        self.assertNotIn('news_read',snapshot)
        self.assertNotIn('history_shown',snapshot)
        reloaded=claim(v1,token,a,owner)
        self.assertNotEqual(reloaded['claim'],old)
        self.assertFalse(ack(v1,token,a,old),'The old response must not consume the recovered lease')
        self.assertTrue(ack(v1,token,a,reloaded['claim']))
        self.assertTrue(ack(v1,token,a,reloaded['claim']),'Confirm is idempotent when its response was lost')
        with self.accounts.authorized_session(token) as user:
            unread=recap(runtime(v1),user,self.accounts.login_window(token)[0],a,False)
            self.assertNotIn('read',unread,'Painting the dialog does not mark its history read')
            mark_read(runtime(v1),user,a,a,token)
        self.accounts=self.new_accounts()
        after=claim(v2,token,a)
        self.assertEqual((after['history'],after['news']),(False,True),'A new version may show news only')
        self.assertTrue(ack(v2,token,a,after['claim']))
        self.assertEqual(claim(v1,token,a),{'history':False,'news':False},'A downgrade does not replay known news')
        self.now[0]+=1
        following=self.login()
        upper=self.accounts.login_window(following)[1]
        after=claim(v2,following,upper)
        self.assertEqual((after['history'],after['news']),(True,False),'New login can have its own recap, not same news')
        reader=self.login('Fiktiv B');br=self.accounts.login_window(reader)[1]
        self.assertFalse(ack(v2,reader,br,after['claim']),'Another user cannot confirm the receipt')
        with patch('profile_recap.monotonic',return_value=1e15):
            replacement=claim(v2,following,upper,'b')
        self.assertIn('claim',replacement,'Abandoned tabs do not block another tab indefinitely')
        self.assertFalse(ack(v2,following,upper,after['claim']))
        other=claim(v2,reader,br)
        self.assertEqual((other['history'],other['news']),(False,True),'A first login can see news, not invented history')
        self.now[0]+=30
        next_login=self.login()
        prev,newest,_=self.accounts.login_window(next_login)
        with self.accounts.authorized_session(next_login) as user:
            combined=recap(runtime(v2),user,prev,newest,False)
            self.assertEqual(combined['previous_login_at'],a,'Unread earlier activity carries to the new login')
            self.assertNotIn('read',combined)
            claim_popup(runtime(v2),user,newest,newest,v2,True,False,'c'*32,prev)
        with self.accounts.authorized_session(following) as user:
            mark_read(runtime(v2),user,upper,upper,following)
        with self.accounts.authorized_session(next_login) as user:
            pending=recap(runtime(v2),user,prev,newest,False)
            self.assertEqual(pending['previous_login_at'],upper,'An older tab cannot clear the newer unread interval')
            self.assertNotIn('read',pending)

    def test_shared_login_records_explicit_logout_but_not_expired_token(self):
        from access import Access
        access=Access(self.temp.name,PASSWORD)
        with patch('access.time.time', side_effect=lambda:self.now[0]):
            token=access.login(PASSWORD,'fictional-client')
            cookie=access.cookie_name+'='+token
            initial=access.login_window(cookie)[1]
            self.now[0]+=3.875
            access.logout(cookie)
            self.now[0]+=1
            new=Access(self.temp.name)
            following=new.login(PASSWORD,'fictional-client')
            previous,current=new.login_window(new.cookie_name+'='+following)
            self.assertEqual((timestamp(previous)-timestamp(initial)).total_seconds(),3.875)
            self.assertEqual((timestamp(current)-timestamp(previous)).total_seconds(),1)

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
