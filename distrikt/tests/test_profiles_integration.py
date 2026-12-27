"""The real server, temporary SQLite files, and fictional local accounts only."""
import concurrent.futures
from datetime import date,timedelta
import io
import json
import os
from pathlib import Path
import re
import socket
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
import zipfile
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'app'))
from server import Server,stop_running
from store import Store
from profile_policy import GET,POST,PERMISSIONS,require
from profile_recovery import export_accounts,restore_accounts
from portable import snapshot

class ProfilesIntegrationTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.store=Store(self.temp.name)
        self.card=self.store.mutate('card.save',{'number':'F101','name':'Opdigtet kort','temporary':True})['id']
        self.note=self.store.mutate('note.save',{'text':'Opdigtet privat opgave','card_id':self.card})['id']
        self.server=Server(('127.0.0.1',0),self.store)
        self.server.accounts.bootstrap('Fiktiv admin','Fiktiv-password-123')
        self.thread=threading.Thread(target=self.server.serve_forever,daemon=True);self.thread.start()
        self.admin=self.login('Fiktiv admin','Fiktiv-password-123')

    def tearDown(self):
        self.server.shutdown();self.server.server_close();self.thread.join();self.store.close();self.temp.cleanup()

    def test_incomplete_login_body_does_not_hold_global_account_lock(self):
        entered=threading.Event();handler_class=self.server.RequestHandlerClass
        original_setup=handler_class.setup
        def setup(handler):
            original_setup(handler);stream=handler.rfile
            class ObservedReader:
                def read(self,length=-1):entered.set();return stream.read(length)
                def __getattr__(self,name):return getattr(stream,name)
            handler.rfile=ObservedReader()
        with patch.object(handler_class,'setup',setup):
            connection=socket.create_connection(self.server.server_address,timeout=2)
            try:
                request=('POST /api/login HTTP/1.0\r\nHost: '+self.server.origin.split('://')[1]+'\r\nContent-Type: application/json\r\nContent-Length: 2\r\n\r\n{').encode()
                connection.sendall(request);self.assertTrue(entered.wait(2))
                self.assertEqual(self.state(self.admin)['cards'][0]['id'],self.card)
                connection.sendall(b'}');connection.recv(4096)
            finally:connection.close()

    def request(self,path,data=None,session=None,extra=None):
        headers={'Origin':self.server.origin}
        if session:headers.update(Cookie=session['cookie'],**{'X-Distrikt-Token':session['csrf']})
        if data is not None:headers['Content-Type']='application/json'
        headers.update(extra or {})
        req=urllib.request.Request(self.server.origin+path,data=json.dumps(data).encode() if data is not None else None,headers=headers)
        return urllib.request.urlopen(req,timeout=10)

    def value(self,path,data=None,session=None):
        if path in ('/api/profiles/users/save','/api/profiles/roles/save') and 'edit_snapshot' not in data:
            data={**data,'edit_snapshot':self.value('/api/profiles/admin',session=session)['edit_snapshot']}
        with self.request(path,data,session) as response:return json.load(response)

    def login(self,name,password):
        with self.request('/api/login',{'name':name,'password':password}) as response:
            self.assertTrue(json.load(response)['ok']);cookie=response.headers['Set-Cookie'].split(';')[0]
        token=cookie.split('=',1)[1]
        return {'cookie':cookie,'csrf':self.server.profiles.csrf(token),'token':token}

    def reader(self,rights):
        role=self.value('/api/profiles/roles/save',{'name':'Fiktiv rolle','permissions':rights},self.admin)['id']
        user=self.value('/api/profiles/users/save',{'name':'Fiktiv bruger','password':'Fiktiv-password-456','roles':[role]},self.admin)['id']
        return self.login('Fiktiv bruger','Fiktiv-password-456'),role,user

    def state(self,session):return self.value('/api/state',session=session)

    def change(self,session,base,action,data):
        return self.value('/api/mutate',{'action':action,'data':data,'profile_snapshot':base['profile']['snapshot'],'include_state':True},session)
    def test_f32_unpaired_portal_keeps_local_publisher_accounts_separate(self):
        def setup_state():
            return self.state(self.admin)

        for mode in ('disabled','setup'):
            if mode=='setup':
                self.change(self.admin,setup_state(),'portal.setup.enable',{})
                # A successful manual availability check is not a paired account authority.
                self.server.portal_transport_probe=lambda: True
                self.assertEqual(self.value('/api/portal/connection-test',{},self.admin)['result'],
                                 {'transport':'verified'})
            fresh=setup_state()
            self.assertEqual(fresh['settings']['portal_setup']['state'],mode)
            self.assertNotIn('portal_accounts',fresh['settings'])
            name='Fiktiv lokal '+mode
            saved=self.change(self.admin,fresh,'publisher.save',{'name':name,'group':'Testgruppe'})
            ident=saved['result']['id']
            row=next(row for row in setup_state()['publishers'] if row['id']==ident)
            self.assertEqual(row['name'],name)
            self.assertNotIn('email',row)
            self.assertFalse(any(key.startswith('portal_') for key in row))
            before=self.store.revision
            for action, data in (
                ('publisher.save',{'id':ident,'name':'Må ikke gemmes','portal_email':'fixture@example.invalid'}),
                ('portal.account.invite',{'publisher_id':ident}),
                ('portal.account.disable',{'publisher_id':ident}),
            ):
                with self.subTest(mode=mode, action=action),self.assertRaises(urllib.error.HTTPError) as denied:
                    self.change(self.admin,setup_state(),action,data)
                self.assertEqual(denied.exception.code,403)
            self.assertEqual(self.store.revision,before)
            self.assertEqual(self.store.require('publishers',ident)['name'],name)

    def test_f32_local_editor_keeps_publisher_through_portal_setup_and_pause(self):
        editor, _, _ = self.reader(['publishers.view', 'publishers.manage'])
        setup = lambda action, body: self.change(self.admin, self.state(self.admin), action, body)
        probes = []
        self.server.portal_transport_probe = lambda: probes.append(True) or 'verified'
        ident = None
        for stage, name in [('disabled', 'Fiktiv lokal forkynder'),
                            ('setup', 'Fiktiv rettelse under opsætning'),
                            ('disabled', 'Fiktiv rettelse efter pause')]:
            if ident is not None:
                if stage == 'setup':
                    setup('portal.setup.enable', {})
                    setup('portal.setup.address', {'origin': 'https://portal.example.invalid'})
                else:
                    setup('portal.setup.disable', {})
            with self.subTest(stage=stage, name=name):
                self.assertEqual(self.state(self.admin)['settings']['portal_setup']['state'], stage)
                before = self.state(editor)
                self.assertNotIn('portal_setup', before['settings'])
                if ident is not None:
                    self.assertTrue(any(row['id'] == ident for row in before['publishers']))
                record = {'name': name, 'group': 'Fiktiv gruppe'}
                if ident is not None:
                    record['id'] = ident
                result = self.change(editor, before, 'publisher.save', record)
                if ident is None:
                    ident = result['result']['id']
                for session in (editor, self.admin):
                    rows = [row for row in self.state(session)['publishers'] if row['id'] == ident]
                    self.assertEqual(len(rows), 1)
                    self.assertEqual(rows[0]['name'], name)
                    self.assertNotIn('email', rows[0])
                    self.assertFalse(any(key.startswith('portal_') for key in rows[0]))
        self.assertEqual(probes, [], 'Local publisher edits never run a Portal probe')
        self.assertEqual(len(self.state(editor)['publishers']), 1)

    def test_f33_unpaired_portal_keeps_ordinary_paper_issue_available(self):
        def change(action, data):
            return self.change(self.admin, self.state(self.admin), action, data)

        publisher = change('publisher.save', {'name': 'Fiktiv papirbruger'})['result']['id']
        probes = []
        self.server.portal_transport_probe = lambda: probes.append(True) or 'verified'
        for mode in ('disabled', 'setup', 'paused'):
            if mode == 'setup':
                change('portal.setup.enable', {})
                self.assertEqual(self.value('/api/portal/connection-test', {}, self.admin)['result'],
                                 {'transport': 'verified'})
            elif mode == 'paused':
                change('portal.setup.disable', {})
            with self.subTest(mode=mode):
                fresh = self.state(self.admin)
                self.assertEqual(fresh['settings']['portal_setup']['state'],
                                 'setup' if mode == 'setup' else 'disabled')
                paper = change('card.save', {'number': f'F33-{mode}', 'kind': 'By'})['result']['id']
                change('folder.set', {'ids': [paper], 'in_folder': True})
                issue = change('loan.issue', {'card_id': paper, 'publisher_id': publisher,
                                              'date': fresh['today']})['result']['id']
                row = self.store.active_loan(paper)
                self.assertEqual((row['id'], row['publisher_id']), (issue, publisher))
                self.assertFalse(self.store.require('cards', paper)['in_folder'])
        self.assertEqual(probes, [True], 'Paper issue never runs a Portal availability check')

    def test_f34_paper_review_and_return_reach_s13_after_portal_pause(self):
        from datetime import date
        from pdf_export import allocation_rows

        def change(action, data):
            return self.change(self.admin, self.state(self.admin), action, data)

        publisher = change('publisher.save', {'name': 'Fiktiv F34'})['result']['id']
        card = change('card.save', {'number': 'F334', 'kind': 'By'})['result']['id']
        change('folder.set', {'ids': [card], 'in_folder': True})
        day = self.state(self.admin)['today']
        when = date.fromisoformat(day)
        year = when.year + (when.month >= 9)
        loan = change('loan.issue', {'card_id': card, 'publisher_id': publisher,
                                     'date': day})['result']['id']
        change('portal.setup.enable', {})
        change('loan.finish', {'id': loan, 'date': day, 'complete': True, 'retain': True})
        self.assertEqual(self.store.active_loan(card)['id'], loan)

        change('portal.setup.disable', {})
        change('loan.finish', {'id': loan, 'date': day, 'complete': False, 'retain': False})
        self.assertIsNone(self.store.active_loan(card))
        persisted = self.state(self.admin)
        self.assertEqual(persisted['settings']['portal_setup'], {'state': 'disabled'})
        recorded = next(row for row in persisted['loans'] if row['id'] == loan)
        self.assertEqual(recorded['returned'], day)
        self.assertIs(recorded['return_completed'], False)
        self.assertNotIn('return_completion_id', recorded)
        reader, _, _ = self.reader(['loans.view', 'cards.view'])
        restricted = next(row for row in self.state(reader)['loans'] if row['id'] == loan)
        self.assertNotIn('return_completed', restricted)
        self.assertEqual(len([row for row in persisted['completions'] if row.get('card_id') == card]), 1)
        for language in ('da', 'en'):
            with self.subTest(language=language):
                row = next(row for row in allocation_rows(self.store.state(), year, language) if row['number'] == 'F334')
                self.assertEqual([(a['person'], a['completed']) for a in row['allocations']],
                                 [('Fiktiv F34', day), ('Fiktiv F34', None)])
                with self.request(f'/api/export/s13?year={year}&language={language}', session=self.admin) as response:
                    self.assertEqual(response.headers['Content-Type'], 'application/pdf')
                    pdf = response.read()
                self.assertTrue(pdf.startswith(b'%PDF'))
                self.assertIn(b'(F334)', pdf)
                self.assertEqual(pdf.count(b'(Fiktiv F34)'), 2)

    def test_f34_guarded_portal_progress_remains_readable_after_pause_without_releasing_hold(self):
        # Exercise the real HTTP projection and ACL with verified status
        # supplied by the normal read-model boundary (its witness is tested
        # in the separate HAOS fixture, not this dependency-free suite).
        expected = {"state":"returned","date":"2026-12-24","completed":None}
        self.store._haos_portal_publication_state = lambda: (self.card,"group")
        self.store._haos_portal_progress_state = lambda card: expected if card==self.card else None
        change=lambda action: self.change(self.admin, self.state(self.admin), action, {})
        change("portal.setup.enable")
        self.assertEqual(self.state(self.admin)["cards"][0]["haos_portal_progress"], expected)
        self.assertEqual(self.state(self.admin)["cards"][0]["haos_portal_publication"], "group")
        change("portal.setup.disable")
        after = self.state(self.admin)["cards"][0]
        self.assertEqual(after["haos_portal_progress"],expected)
        self.assertTrue(after["haos_paper_blocked"])
        self.assertNotIn("haos_portal_publication",after)
        reader,_,_ = self.reader(["cards.view","loans.view","history.view"])
        restricted = self.state(reader)["cards"][0]
        self.assertTrue(restricted["haos_paper_blocked"])
        self.assertNotIn("haos_portal_progress",restricted)
        self.assertNotIn("haos_portal_progress_unverified",restricted)
        def invalid_receipt(_card):
            raise ValueError("Fictional unverified receipt")
        self.store._haos_portal_progress_state = invalid_receipt
        disputed = self.state(self.admin)["cards"][0]
        self.assertTrue(disputed["haos_paper_blocked"])
        self.assertTrue(disputed["haos_portal_progress_unverified"])
        self.assertNotIn("haos_portal_progress",disputed)

    def test_g37_local_s13_includes_only_relevant_publisher_information(self):
        from datetime import date

        def change(action, data):
            return self.change(self.admin, self.state(self.admin), action, data)

        day = self.state(self.admin)['today']
        when = date.fromisoformat(day)
        year = when.year + (when.month >= 9)
        publisher = change('publisher.save', {
            'name': 'Fiktiv G37 Rapportnavn',
            'contact_phone': '+45 00000037',
            'group': 'Fiktiv G37 Gruppe som ikke skal med',
        })['result']['id']
        change('publisher.save', {'name': 'Fiktiv G37 Uden udlaan'})
        self.assertEqual(self.store.require('publishers', publisher)['contact_phone'], '+4500000037')
        card = change('card.save', {'number': 'G3701', 'kind': 'By'})['result']['id']
        change('folder.set', {'ids': [card], 'in_folder': True})
        change('loan.issue', {'card_id': card, 'publisher_id': publisher, 'date': day})

        permissions = ['history.view', 'loans.view', 'publishers.view', 'cards.view']
        reader, role, _ = self.reader(permissions)
        for language in ('da', 'en'):
            with self.subTest(language=language):
                path = f'/api/export/s13?year={year}&language={language}'
                with self.request(path, session=reader) as response:
                    self.assertEqual(response.headers['Content-Type'], 'application/pdf')
                    pdf = response.read()
                self.assertIn(b'(G3701)', pdf)
                self.assertIn(b'(Fiktiv G37 Rapportnavn)', pdf)
                for excluded in (b'00000037', b'G37 Gruppe som ikke skal med', b'G37 Uden udlaan'):
                    self.assertNotIn(excluded, pdf)
        # Viewing the publisher list is not by itself permission to export the report.
        self.value('/api/profiles/roles/save',
                   {'id': role, 'name': 'Fiktiv rolle', 'permissions': ['publishers.view']},
                   self.admin)
        with self.assertRaises(urllib.error.HTTPError) as denied:
            self.request(f'/api/export/s13?year={year}&language=da', session=reader)
        self.assertEqual(denied.exception.code, 403)

    def test_f31_portal_opt_in_requires_admin_and_only_changes_local_setup(self):
        admin = self.state(self.admin)
        self.assertEqual(admin['settings']['portal_setup'], {'state': 'disabled'})
        reader, _, _ = self.reader(['settings.manage', 'cards.view'])
        restricted = self.state(reader)
        self.assertNotIn('portal_setup', restricted['settings'])
        with self.assertRaises(PermissionError):
            self.store.mutate('portal.setup.enable', {})
        with self.assertRaises(urllib.error.HTTPError) as denied:
            self.change(reader, restricted, 'portal.setup.enable', {})
        self.assertEqual(denied.exception.code, 403)
        with self.assertRaises(urllib.error.HTTPError) as invalid:
            self.change(self.admin, self.state(self.admin), 'portal.setup.enable', {'state': 'paired'})
        self.assertEqual(invalid.exception.code, 400)
        self.assertEqual(self.state(self.admin)['settings']['portal_setup'], {'state': 'disabled'})
        self.assertIsNone(self.store.get('settings', 'config').get('portal_opt_in'))
        with patch('socket.create_connection', wraps=socket.create_connection) as network:
            result = self.change(self.admin, self.state(self.admin), 'portal.setup.enable', {})
            self.assertTrue(all(call.args[0] == self.server.server_address for call in network.call_args_list))
        self.assertEqual(result['result'], {'state': 'setup'})
        self.assertEqual(self.state(self.admin)['settings']['portal_setup'], {'state': 'setup', 'origin': ''})
        self.assertNotIn('portal_opt_in', self.state(self.admin)['settings'])
        self.assertNotIn('portal_setup', self.state(reader)['settings'])
        self.assertEqual(self.state(reader)['cards'][0]['id'], self.card)
        reopened = Store(self.temp.name)
        try:
            self.assertIs(reopened.get('settings', 'config').get('portal_opt_in'), True)
        finally:
            reopened.close()

    def test_f31_portal_address_is_local_setup_only(self):
        action = 'portal.setup.address'
        origin = {'origin': 'https://Fictional-Portal.test:443/'}
        with self.assertRaises(urllib.error.HTTPError) as disabled:
            self.change(self.admin, self.state(self.admin), action, origin)
        self.assertEqual(disabled.exception.code, 400)
        self.change(self.admin, self.state(self.admin), 'portal.setup.enable', {})
        for value in ('http://fictional.test', 'https://fictional.test/settings',
                      'https://fictional.test:0', 'https://fictional.test?x=1',
                      'https://fictional.test/#top', 'https://[::1]junk'):
            with self.subTest(value=value), self.assertRaises(urllib.error.HTTPError) as invalid:
                self.change(self.admin, self.state(self.admin), action, {'origin': value})
            self.assertEqual(invalid.exception.code, 400)
        reader, _, _ = self.reader(['settings.manage', 'cards.view'])
        with self.assertRaises(urllib.error.HTTPError) as denied:
            self.change(reader, self.state(reader), action, origin)
        self.assertEqual(denied.exception.code, 403)
        with patch('socket.create_connection', wraps=socket.create_connection) as network:
            result = self.change(self.admin, self.state(self.admin), action, origin)
            self.assertTrue(all(call.args[0] == self.server.server_address for call in network.call_args_list))
        expected = {'state': 'setup', 'origin': 'https://fictional-portal.test'}
        self.assertEqual(result['result'], expected)
        self.assertEqual(self.state(self.admin)['settings']['portal_setup'], expected)
        self.assertNotIn('portal_setup', self.state(reader)['settings'])

    def test_f31_recent_manual_probe_is_ephemeral_and_never_automatic(self):
        calls=[]
        self.server.portal_transport_probe=lambda: calls.append(1) or 'verified'
        self.change(self.admin, self.state(self.admin), 'portal.setup.enable', {})
        def setup():
            return self.state(self.admin)['settings']['portal_setup']
        self.assertNotIn('last_probe',setup())
        self.assertEqual(calls,[])
        self.value('/api/portal/connection-test',{},self.admin)
        self.assertEqual(setup()['last_probe'],'verified')
        self.assertEqual(setup()['state'],'setup')
        self.assertNotIn('last_probe',self.store.require('settings','config'))
        last=self.server.portal_last_probe
        self.server.portal_last_probe=(*last[:-2],last[-2]-301,last[-1])
        self.assertNotIn('last_probe',setup())
        self.server.portal_last_probe=last
        self.server.portal_transport_probe=lambda: 'unverified'
        self.assertNotIn('last_probe',setup())
        self.value('/api/portal/connection-test',{},self.admin)
        self.assertEqual(setup()['last_probe'],'unverified')
        self.change(self.admin,self.state(self.admin),'portal.setup.address',{'origin':'https://example.test'})
        self.assertNotIn('last_probe',setup())
        self.assertEqual(calls,[1])

    def test_f31_explicit_transport_route_is_admin_only_and_unlocked(self):
        def probe(session, data=None):
            return self.value('/api/portal/connection-test', {} if data is None else data, session)
        calls = []
        def check():
            self.assertTrue(self.server.accounts.lock.acquire(blocking=False))
            self.server.accounts.lock.release()
            self.assertFalse(self.server.accounts.lock._is_owned())
            self.assertFalse(self.store.lock._is_owned())
            calls.append(True)
            return True

        self.server.portal_transport_probe = check
        self.assertEqual(probe(self.admin)['result'], {'transport': 'unavailable'})
        self.change(self.admin, self.state(self.admin), 'portal.setup.enable', {})
        self.assertFalse(calls)
        reader, _, _ = self.reader(['settings.manage', 'cards.view'])
        with self.assertRaises(urllib.error.HTTPError) as denied:
            probe(reader)
        self.assertEqual(denied.exception.code, 403)
        with self.assertRaises(urllib.error.HTTPError) as invalid:
            probe(self.admin, {'origin': 'https://fictional.test'})
        self.assertEqual(invalid.exception.code, 400)
        self.assertFalse(calls)
        self.assertEqual(probe(self.admin)['result'], {'transport': 'verified'})
        self.assertEqual(calls, [True])
        self.assertEqual(self.state(self.admin)['settings']['portal_setup']['state'], 'setup')
        self.assertIs(self.state(self.admin)['settings']['portal_setup']['can_test_connection'], True)
        self.server.portal_transport_probe = lambda: 'unreachable'
        revision = self.store.revision
        self.assertEqual(probe(self.admin)['result'], {'transport': 'unreachable'})
        self.assertEqual(self.store.revision, revision)
        self.assertEqual(self.state(self.admin)['settings']['portal_setup']['state'], 'setup')
        def changed_during_probe():
            self.change(self.admin, self.state(self.admin), 'portal.setup.address',
                        {'origin': 'https://other.example.test'})
            return True

        self.server.portal_transport_probe = changed_during_probe
        with self.assertRaises(urllib.error.HTTPError) as stale:
            probe(self.admin)
        self.assertEqual(stale.exception.code, 403)
        self.server.portal_transport_probe = None
        self.assertEqual(probe(self.admin)['result'], {'transport': 'unavailable'})

    def test_f31_origin_switch_and_return_invalidates_manual_probe(self):
        def set_address(origin):
            self.change(self.admin, self.state(self.admin), 'portal.setup.address', {'origin': origin})

        def setup():
            return self.state(self.admin)['settings']['portal_setup']

        def probe():
            return self.value('/api/portal/connection-test', {}, self.admin)

        original = 'https://fictional.example.test'
        alternate = 'https://alternate.example.test'
        self.change(self.admin, self.state(self.admin), 'portal.setup.enable', {})
        set_address(original)
        self.server.portal_transport_probe = lambda: 'verified'
        self.assertEqual(probe()['result'], {'transport': 'verified'})
        set_address(original)
        self.assertEqual(setup()['last_probe'], 'verified')
        set_address(alternate)
        self.assertNotIn('last_probe', setup())
        set_address(original)
        self.assertNotIn('last_probe', setup())

        def change_and_return():
            set_address(alternate)
            set_address(original)
            return 'verified'

        self.server.portal_transport_probe = change_and_return
        with self.assertRaises(urllib.error.HTTPError) as stale:
            probe()
        self.assertEqual(stale.exception.code, 403)
        self.assertEqual(setup()['origin'], original)
        self.assertNotIn('last_probe', setup())

    def test_f31_initial_pairing_fingerprint_is_current_admin_only(self):
        calls = []
        public = 'a' * 64
        self.server.haos_pairing_state = 'setup'
        self.server.haos_pairing_fingerprint = lambda: calls.append(True) or public
        initial = self.state(self.admin)
        self.assertNotIn('desktop_setup_fingerprint',initial['settings']['portal_setup'])
        self.assertEqual(calls, [])
        self.change(self.admin,initial,'portal.setup.enable',{})
        calls.clear()  # The authorized enable response may include fresh state.
        reader,_,_ = self.reader(['cards.view','settings.manage','users.manage'])
        self.assertNotIn('desktop_setup_fingerprint',json.dumps(self.state(reader)))
        self.assertEqual(calls, [])
        admin = self.state(self.admin)
        self.assertEqual(admin['settings']['portal_setup']['desktop_setup_fingerprint'],public)
        self.assertEqual(calls,[True])
        self.server.haos_pairing_state = 'paired'
        self.assertNotIn('desktop_setup_fingerprint',self.state(self.admin)['settings']['portal_setup'])
        self.assertEqual(calls,[True])
        self.server.haos_pairing_state = 'setup'
        self.change(self.admin,self.state(self.admin),'portal.setup.disable',{})
        self.assertNotIn('desktop_setup_fingerprint',self.state(self.admin)['settings']['portal_setup'])

    def test_f31_first_pairing_write_uses_current_admin_and_loopback_origin(self):
        calls = []
        path = "/api/portal/first-pairing"
        request = {"portal_pin": "ab" * 32, "confirmed": True}
        self.server.haos_pairing_state = "setup"
        self.server.haos_stage_first_pairing = lambda data: calls.append(data) or {"state": "staged"}
        reader,_,_ = self.reader(["cards.view","settings.manage","users.manage"])
        with self.assertRaises(urllib.error.HTTPError) as error:
            self.value(path, request, self.admin)
        self.assertEqual(error.exception.code, 403)
        self.change(self.admin,self.state(self.admin),"portal.setup.enable",{})
        for session, extra in ((reader, None), (self.admin, {"Origin": "https://elsewhere.invalid"})):
            with self.assertRaises(urllib.error.HTTPError) as error:
                self.request(path, request, session, extra)
            self.assertEqual(error.exception.code, 403)
        self.assertEqual(calls, [])
        self.assertEqual(self.value(path, request, self.admin), {"state": "staged"})
        self.server.haos_pairing_state = "paired"
        with self.assertRaises(urllib.error.HTTPError) as error:
            self.value(path, request, self.admin)
        self.assertEqual(error.exception.code, 403)
        self.assertEqual(calls, [request])

    def test_first_pairing_witness_accepts_only_reviewed_local_administrator_and_returns_no_inputs(self):
        path = "/api/portal/first-pairing"
        request = {"action":"stage_witness","confirmed":True,"version_token":"a"*43}
        calls = []
        self.server.haos_pairing_state = "setup"
        self.server.haos_pairing_fingerprint = lambda: "bc"*32
        self.server.haos_stage_first_pairing = lambda _data: {"state":"staged"}
        self.server.haos_first_pairing_witness = (
            lambda action, fields: calls.append((action,fields)) or {"state":"staged"})
        self.server.haos_first_pairing_witness_ready = lambda: bool(calls)
        reader,_,_ = self.reader(["cards.view","settings.manage","users.manage"])
        with self.assertRaises(urllib.error.HTTPError) as error:
            self.value(path,request,self.admin)
        self.assertEqual(error.exception.code,403)
        self.change(self.admin,self.state(self.admin),"portal.setup.enable",{})
        setup = self.state(self.admin)["settings"]["portal_setup"]
        self.assertTrue(setup["can_stage_first_pairing_witness"])
        self.assertFalse(setup["first_pairing_witness_ready"])
        self.assertNotIn("can_stage_first_pairing",setup)
        self.assertNotIn("can_stage_first_pairing_witness",self.state(reader)["settings"].get("portal_setup",{}))
        for session, extra in ((reader,None),(self.admin,{"Origin":"https://elsewhere.invalid"}),
                               (self.admin,{"X-Distrikt-Token":"wrong"})):
            with self.assertRaises(urllib.error.HTTPError) as error:
                self.request(path,request,session,extra)
            self.assertEqual(error.exception.code,403)
        self.assertEqual(calls,[])
        self.assertEqual(self.value(path,request,self.admin),{"state":"staged"})
        self.assertEqual(calls,[("stage_witness",{"confirmed":True,"version_token":"a"*43})])
        setup = self.state(self.admin)["settings"]["portal_setup"]
        self.assertTrue(setup["first_pairing_witness_ready"])
        self.assertTrue(setup["can_stage_first_pairing"])
        self.assertNotIn("a"*43,json.dumps(setup))
        self.server.haos_pairing_state = "paired"
        with self.assertRaises(urllib.error.HTTPError) as error:
            self.value(path,dict(action="discard_witness",confirmed=True),self.admin)
        self.assertEqual(error.exception.code,403)
        self.assertEqual(len(calls),1)

    def test_f31_origin_policy_http_admits_only_current_admin_with_portal_enabled(self):
        calls = []
        uri = '/api/portal/origin-policy'
        status = {'action':'status'}
        response = {'mode':'local','active':'local','generation':0,'eligible':['local','off']}

        def provider(token, body):
            calls.append(body)
            self.assertEqual(token,self.admin['token'])
            return response

        def rejected(session, csrf=None):
            extra = {'X-Distrikt-Token':csrf} if csrf is not None else None
            with self.assertRaises(urllib.error.HTTPError) as denied:
                self.request(uri,status,session,extra)
            self.assertEqual(denied.exception.code,403)

        # This Desktop-only HTTP test wires a fake provider. Install its
        # workspace predicate before any state read sees that provider.
        reviewed = patch('haos_publisher_selection._reviewed_fictional_workspace', return_value=True)
        reviewed.start()
        self.addCleanup(reviewed.stop)
        self.server.haos_origin_admin = provider
        self.assertEqual(self.state(self.admin)['settings']['portal_setup'],{'state':'disabled'})
        rejected(self.admin)
        self.assertEqual(calls,[])

        self.change(self.admin,self.state(self.admin),'portal.setup.enable',{})
        self.change(self.admin,self.state(self.admin),'portal.setup.address',
                    {'origin':'https://betaportal.localterritorymanager.com'})
        reader,_,_ = self.reader(['cards.view','settings.manage','publishers.view'])
        rejected(reader)
        rejected(self.admin,'wrong-csrf')
        setup = self.state(self.admin)['settings']['portal_setup']
        self.assertTrue(setup['can_manage_origin'])
        self.assertNotIn('provisioned_origin', setup)
        self.server.haos_pairing_state = 'paired'
        self.assertEqual(self.state(self.admin)['settings']['portal_setup']['provisioned_origin'],
                         'https://betaportal.localterritorymanager.com')
        self.assertNotIn('portal_setup', self.state(reader)['settings'])
        self.assertEqual(self.value(uri,status,self.admin),response)
        self.assertEqual(calls,[status])
        self.change(self.admin,self.state(self.admin),'portal.setup.disable',{})
        state = self.state(self.admin)
        self.assertEqual(state['settings']['portal_setup'],{'state':'disabled'})
        rejected(self.admin)
        self.assertEqual(calls,[status])
        self.assertEqual(state['cards'][0]['id'],self.card)
        self.assertEqual(self.change(self.admin,state,'card.save',{'number':'F102','temporary':True})['ok'],True)
        self.assertEqual({card['number'] for card in self.state(self.admin)['cards']},{'F101','F102'})
        self.assertEqual(calls,[status])

    def test_f31_pause_preserves_setup_but_requires_a_fresh_manual_probe(self):
        def change(action, data=None):
            return self.change(self.admin, self.state(self.admin), action, data or {})

        def setup():
            return self.state(self.admin)['settings']['portal_setup']

        def probe():
            return self.value('/api/portal/connection-test', {}, self.admin)

        calls=[]
        origin='https://fictional.example.test'
        self.server.portal_transport_probe=lambda: calls.append(True) or 'verified'
        change('portal.setup.enable')
        change('portal.setup.address', {'origin':origin})
        self.assertEqual(probe()['result'], {'transport':'verified'})
        self.assertEqual(setup()['last_probe'], 'verified')
        cards=self.state(self.admin)['cards']
        reader,_,_=self.reader(['settings.manage','cards.view'])
        with self.assertRaises(urllib.error.HTTPError) as forbidden:
            self.change(reader,self.state(reader),'portal.setup.disable',{})
        self.assertEqual(forbidden.exception.code,403)
        self.assertEqual(change('portal.setup.disable')['result'], {'state':'disabled'})
        self.assertEqual(setup(), {'state':'disabled'})
        self.assertEqual(probe()['result'], {'transport':'unavailable'})
        self.assertEqual(calls, [True])
        self.assertEqual(self.state(self.admin)['cards'], cards)
        reopened = Store(self.temp.name)
        try:
            settings = reopened.require('settings', 'config')
            self.assertIs(settings['portal_opt_in'], False)
            self.assertEqual(settings['portal_browser_origin'], origin)
            self.assertIsNotNone(reopened.get('cards', self.card))
        finally:
            reopened.close()
        change('portal.setup.enable')
        self.assertEqual(setup()['origin'], origin)
        self.assertNotIn('last_probe', setup())
        self.assertEqual(calls, [True])

        def probe_while_setup_changes():
            change('portal.setup.disable')
            change('portal.setup.enable')
            return 'verified'

        self.server.portal_transport_probe=probe_while_setup_changes
        with self.assertRaises(urllib.error.HTTPError) as stale:
            probe()
        self.assertEqual(stale.exception.code,403)
        self.assertNotIn('last_probe', setup())

    def test_presence_feed_reports_explicit_session_events_not_heartbeats(self):
        viewer,_,_=self.reader(['cards.view'])
        url='/api/profiles/online?events=1'
        with self.assertRaises(urllib.error.HTTPError) as denied:
            self.value(url,session=viewer)
        self.assertEqual(denied.exception.code,403)
        baseline=self.value(url,session=self.admin)
        self.assertEqual(baseline['events'],[])
        actor=self.login('Fiktiv bruger','Fiktiv-password-456')
        peer=self.login('Fiktiv bruger','Fiktiv-password-456')
        active=self.value(url,session=self.admin)
        self.assertEqual(active['signed_in'],baseline['signed_in'],'Another session for the same user is not another signed-in user')
        self.value('/api/profiles/heartbeat',{},actor)
        self.value('/api/logout',{},actor)
        result=self.value(url+'&epoch='+baseline['epoch']+'&after='+str(baseline['cursor']),session=self.admin)
        self.assertEqual([(e['kind'],e['name']) for e in result['events']],[('login','Fiktiv bruger'),('login','Fiktiv bruger'),('logout','Fiktiv bruger')])
        self.assertEqual(result['signed_in'],baseline['signed_in'])
        self.assertEqual(self.value(url+'&epoch='+baseline['epoch']+'&after='+str(result['cursor']),session=self.admin)['events'],[])
        reopened=self.value(url,session=self.admin)
        self.assertEqual(reopened['events'],[])
        self.assertEqual(reopened['history'][-3:],result['events'])
        self.assertTrue(all(isinstance(e['at'],int) for e in reopened['history']))
        self.assertIsInstance(self.value('/api/profiles/online',session=self.admin),list)

    def test_presence_tab_expiry_is_not_logout_and_keeps_other_tabs(self):
        actor,_,_=self.reader(['cards.view'])
        server=self.server.accounts
        t=server.clock();server.clock=lambda:t
        feed='/api/profiles/online?events=1'
        def pulse(tab,visible=True,session=actor):
            return self.value('/api/profiles/heartbeat',{'presence_tab':tab*32,'presence_visible':visible},session)
        def status():
            payload=self.value(feed,session=self.admin)
            return next(row['status'] for row in payload['presence'] if row['name']=='Fiktiv bruger')
        with self.assertRaises(urllib.error.HTTPError) as denied:
            self.request('/api/profiles/heartbeat',{'presence_tab':'a'*32,'presence_visible':True},
                         actor,extra={'X-Distrikt-Token':'wrong'})
        self.assertIn(denied.exception.code,(401,403))
        self.assertTrue(pulse('a')['ok'])
        self.assertTrue(pulse('b',False)['ok'])
        self.assertEqual(status(),'online')
        t+=10
        self.assertTrue(pulse('b',False)['ok'])
        t+=6
        self.assertEqual(status(),'background')
        t+=65
        self.assertEqual(status(),'background','A throttled background tab gets time to answer')
        t+=50
        self.assertEqual(status(),'offline')
        self.assertEqual(status(),'offline')
        events=[e['kind'] for e in self.value(feed,session=self.admin)['history'] if e['name']=='Fiktiv bruger']
        self.assertEqual(events.count('left'),1)
        self.assertNotIn('logout',events)
        self.assertTrue(pulse('c')['ok'])
        self.assertEqual(status(),'online')
        self.assertIs(server.presence_pulse(actor['token'],'c'*32,False,True),False)
        t+=2
        self.assertTrue(pulse('d')['ok'])
        t+=2
        self.assertEqual(status(),'online','Reload inside the grace interval is not a departure')
        self.assertIs(server.presence_pulse(actor['token'],'d'*32,False,True),False)
        t+=4
        self.assertEqual(status(),'offline')
        self.assertIs(server.presence_pulse(actor['token'],'e'*32,True),True)
        self.assertIs(server.presence_pulse(actor['token'],'e'*32,True),False)
        t+=16
        self.assertEqual(status(),'offline')
        self.assertIs(server.presence_pulse(actor['token'],'e'*32,True),False,'A suspended tab resuming with its original identity is not a new visit')
        self.assertEqual(status(),'online')
        events=[e['kind'] for e in self.value(feed,session=self.admin)['history'] if e['name']=='Fiktiv bruger']
        self.assertEqual(events,['login','left','returned','left','returned','left','returned'])


    def test_dashboard_targets_are_optional_validated_and_not_global_loan_rules(self):
        baseline=self.state(self.admin)
        wanted={'queue':180,'loan':120}
        separate=self.reader(['cards.view'])[0]
        with self.assertRaises(urllib.error.HTTPError) as denied:
            self.change(separate,self.state(separate),'settings.save',{'dashboard_goal_days':wanted})
        self.assertEqual(denied.exception.code,403)
        for goals in ({'queue':180,'loan':0},{'queue':True,'loan':120},{'queue':180,'fake':120}):
            with self.assertRaises(urllib.error.HTTPError) as invalid:
                self.change(self.admin,self.state(self.admin),'settings.save',{'dashboard_goal_days':goals})
            self.assertEqual(invalid.exception.code,400)
        self.change(self.admin,self.state(self.admin),'settings.save',{'dashboard_goal_days':wanted})
        data=self.state(self.admin)
        self.assertEqual(data['settings']['dashboard_goal_days'],wanted)
        self.assertEqual(data['settings'].get('folder_minimum'),baseline['settings'].get('folder_minimum'))
        self.assertNotIn('dashboard_goal_days',self.state(separate)['settings'])
        self.change(self.admin,data,'settings.save',{'dashboard_goal_days':{'queue':None,'loan':120}})
        self.assertIsNone(self.state(self.admin)['settings']['dashboard_goal_days']['queue'])

    def test_home_chart_period_settings_validation_and_permissions(self):
        reader=self.reader(['cards.view','loans.view','history.view'])[0]
        role=self.value('/api/profiles/roles/save',{'name':'Fiktiv kortlæser','permissions':['cards.view']},self.admin)['id']
        self.value('/api/profiles/users/save',{'name':'Fiktiv kortlæser','password':'Fiktiv-password-789','roles':[role]},self.admin)
        limited=self.login('Fiktiv kortlæser','Fiktiv-password-789')
        self.assertNotIn('dashboard_chart_period',self.state(self.admin)['settings'])
        self.change(self.admin,self.state(self.admin),'settings.save',{'dashboard_chart_period':'calendar'})
        for period in ('monthly',None,False,[]):
            with self.assertRaises(urllib.error.HTTPError) as invalid:
                self.change(self.admin,self.state(self.admin),'settings.save',{'dashboard_chart_period':period})
            self.assertEqual(invalid.exception.code,400)
        with self.assertRaises(urllib.error.HTTPError) as denied:
            self.change(reader,self.state(reader),'settings.save',{'dashboard_chart_period':'calendar'})
        self.assertEqual(denied.exception.code,403)
        self.assertEqual(self.state(self.admin)['settings']['dashboard_chart_period'],'calendar')
        self.assertEqual(self.state(reader)['settings']['dashboard_chart_period'],'calendar')
        self.assertNotIn('dashboard_chart_period',self.state(limited)['settings'])

    def test_scheduled_ktm_visit_keeps_future_records_separate_and_access_controlled(self):
        today=date.today()
        past=(today-timedelta(days=(today.weekday()-1)%7+7)).isoformat()
        future=(today+timedelta(days=(1-today.weekday())%7+7)).isoformat()
        old=self.store.mutate('visit.save',{'date':past,'note':'Fiktiv historik'})['id']
        reader,_,_=self.reader(['history.view'])
        with self.assertRaises(urllib.error.HTTPError) as denied:
            self.change(reader,self.state(reader),'visit.save',{'date':future,'scheduled':True})
        self.assertEqual(denied.exception.code,403)
        for data in ({'date':future},{'date':future,'scheduled':'true'},{'date':past,'scheduled':True}):
            with self.assertRaises(urllib.error.HTTPError) as invalid:
                self.change(self.admin,self.state(self.admin),'visit.save',data)
            self.assertEqual(invalid.exception.code,400)
        new=self.change(self.admin,self.state(self.admin),'visit.save',{'date':future,'scheduled':True})['result']['id']
        visits={v['id']:v for v in self.state(reader)['visits']}
        self.assertEqual(visits[old]['note'],'Fiktiv historik')
        self.assertFalse(visits[old].get('scheduled',False))
        self.assertTrue(visits[new]['scheduled'])
        self.assertEqual(visits[new]['date'],future)
        with self.assertRaises(urllib.error.HTTPError) as too_early:
            self.change(self.admin,self.state(self.admin),'visit.save',{'id':new,'date':future,'scheduled':False})
        self.assertEqual(too_early.exception.code,400)
        self.assertTrue(self.store.get('visits',new)['scheduled'])

    def test_promoted_tools_keep_access_controls_in_both_channels(self):
        reader, role, account = self.reader(['cards.view'])
        desk_role = self.value('/api/profiles/roles/save', {
            'name': 'Fiktiv udlevering', 'permissions': [], 'desk_only': True,
        }, self.admin)['id']
        admin_role = next(row['id'] for row in self.value('/api/profiles/admin', session=self.admin)['roles']
                          if 'users.manage' in row['permissions'])
        calls = (
            ('/api/mutate', {'action': 'setup.territory-helper.preview', 'data': {'uploads': []}}),
            ('/api/export/territory-helper', {'phase': 'boundaries'}),
            ('/api/address-source/overture-preview', {'bbox': [1, 2, 3, 4]}),
        )
        self.value('/api/profiles/users/save', {
            'id': account, 'name': 'Fiktiv bruger', 'roles': [role, admin_role, desk_role],
        }, self.admin)
        self.assertTrue(self.state(reader)['profile']['desk_only'])
        self.value('/api/profiles/users/save', {
            'name': 'Fiktiv læser', 'password': 'Fiktiv-password-789', 'roles': [role],
        }, self.admin)
        restricted = self.login('Fiktiv læser', 'Fiktiv-password-789')
        with patch('overture_preview.download_preview', return_value={'addresses': []}) as preview:
            for beta in (False, True):
                self.server.beta = beta
                with self.subTest(beta=beta):
                    for path, data in calls:
                        for session in (reader, restricted):
                            with self.assertRaises(urllib.error.HTTPError) as denied:
                                self.value(path, data, session)
                            self.assertEqual(denied.exception.code, 403)
                    with self.assertRaises(urllib.error.HTTPError) as invalid_import:
                        self.value(*calls[0], self.admin)
                    self.assertEqual(invalid_import.exception.code, 400)
                    with self.request(*calls[1], self.admin) as response:
                        self.assertEqual(response.status, 200)
                        self.assertTrue(zipfile.is_zipfile(io.BytesIO(response.read())))
                    self.assertEqual(self.value(*calls[2], self.admin), {'addresses': []})
                    self.store.mutate('settings.save', {'external_data_enabled': False})
                    with self.assertRaises(urllib.error.HTTPError) as disabled:
                        self.value(*calls[2], self.admin)
                    self.assertEqual(disabled.exception.code, 400)
                    self.store.mutate('settings.save', {'external_data_enabled': True})
            self.assertEqual(preview.call_count, 2)

    def test_login_summary_uses_profile_window_and_existing_permissions(self):
        reader,_,_=self.reader(['cards.view','loans.view','activity.recap'])
        self.assertEqual(self.value('/api/profiles/since-login',session=reader)['events'],[])
        publisher=self.store.mutate('publisher.save',{'name':'Fiktiv person'})['id']
        day=self.state(self.admin)['today']
        self.change(self.admin,self.state(self.admin),'loan.issue',
                    {'card_id':self.card,'publisher_id':publisher,'date':day,'initial':True})
        loan=self.store.all('loans')[0]['id']
        self.change(self.admin,self.state(self.admin),'loan.finish',{'id':loan,'date':day})
        reader=self.login('Fiktiv bruger','Fiktiv-password-456')
        events=self.value('/api/profiles/since-login',session=reader)['events']
        self.assertEqual([event['action'] for event in events],['loan.finish','loan.issue'])
        self.assertEqual({entry['card'] for event in events for entry in event['assignments']},{'F101'})
        self.assertTrue(all('actor_name' not in event and 'actor_id' not in event and event['actor_hidden'] for event in events))
        self.assertTrue(all('publisher' not in entry for event in events for entry in event['assignments']))
        self.assertNotIn('Fiktiv person',str(events))
        admin=self.login('Fiktiv admin','Fiktiv-password-123')
        admin_events=self.value('/api/profiles/since-login',session=admin)['events']
        loans=[event for event in admin_events if event['action'] in ('loan.issue','loan.finish')]
        self.assertEqual({event['actor_name'] for event in loans},{'Fiktiv admin'})
        self.assertEqual({entry['publisher'] for event in loans for entry in event['assignments']},{'Fiktiv person'})
        self.assertIn('publisher.save',{event['action'] for event in admin_events})

    def test_private_task_access_checks_creator_and_assignee_even_for_admin(self):
        import base64
        from test_task_images import test_png
        reader,_,assignee=self.reader(['notes.view','notes.edit','notes.complete'])
        admin_role=self.value('/api/profiles/admin',session=self.admin)['roles'][0]['id']
        self.value('/api/profiles/users/save',{'name':'Fiktiv anden admin',
                   'password':'Fiktiv-password-789','roles':[admin_role]},self.admin)
        outsider=self.login('Fiktiv anden admin','Fiktiv-password-789')
        attachment={'name':'Fiktiv.png','png':base64.b64encode(test_png()).decode()}
        self.change(self.admin,self.state(self.admin),'note.save',
                    {'text':'Privat fiktiv prøve','private_task':True,'attachments':{'add':[attachment]},
                     'assignee_id':assignee,'assignee_before':None})
        note=next(note for note in self.state(self.admin)['notes'] if note.get('private_task'))
        ident=note['id']
        self.assertIn(ident,{n['id'] for n in self.state(reader)['notes']})
        self.assertNotIn(ident,{n['id'] for n in self.state(outsider)['notes']})
        self.assertNotIn(ident,{n['id'] for n in self.server.profiles.workspace.overview(outsider['token'])['records']['notes']})
        self.assertNotIn('private_creator_id',note)
        path='/task-image.png?task='+ident+'&id='+note['images'][0]['id']
        with self.request(path,session=reader) as response:
            self.assertEqual(response.read(),test_png())
        with self.assertRaises(urllib.error.HTTPError) as hidden:
            self.request(path,session=outsider)
        self.assertEqual(hidden.exception.code,404)
        with self.assertRaises(urllib.error.HTTPError) as denied:
            self.change(outsider,self.state(outsider),'note.resolve',{'id':ident,'resolved':True})
        self.assertEqual(denied.exception.code,403)
        with self.assertRaises(urllib.error.HTTPError) as denied:
            self.request('/api/export/backup',session=outsider)
        self.assertEqual(denied.exception.code,403)
        self.change(reader,self.state(reader),'note.resolve',{'id':ident,'resolved':True})
        self.assertTrue(self.store.require('notes',ident)['resolved'])

    def test_recap_counts_require_detail_access_and_ack_does_not_move_window(self):
        reader,_,_=self.reader(['activity.recap'])
        self.assertTrue(self.value('/api/profiles/since-login',session=reader)['first_login'])
        publisher=self.store.mutate('publisher.save',{'name':'Fiktiv modtager'})['id']
        self.store.mutate('loan.issue',{'card_id':self.card,'publisher_id':publisher,
                          'date':self.state(self.admin)['today'],'initial':True})
        first=self.login('Fiktiv bruger','Fiktiv-password-456')
        recap=self.value('/api/profiles/since-login',session=first)
        self.assertEqual((recap['issued'],recap['returned'],recap['events']),(0,0,[]))
        later=self.login('Fiktiv bruger','Fiktiv-password-456')
        current=self.value('/api/profiles/since-login',session=later)
        self.assertEqual(current['previous_login_at'],recap['login_at'])
        self.assertEqual(self.value('/api/profiles/since-login',session=first),recap)
        self.value('/api/profiles/since-login/ack',{'login_at':recap['login_at']},first)
        self.assertEqual(self.value('/api/profiles/since-login',session=later),current)

    def test_recap_mark_read_is_account_scoped_and_window_bound(self):
        reader,_,_=self.reader(['activity.recap'])
        path='/api/profiles/since-login'
        first=self.value(path,session=reader)
        admin=self.value(path,session=self.admin)
        self.assertNotEqual(first['login_at'],admin['login_at'])
        with self.assertRaises(urllib.error.HTTPError) as wrong:
            self.value(path+'/ack',{'mark_read':True,'login_at':admin['login_at']},reader)
        self.assertEqual(wrong.exception.code,400)
        self.value(path+'/ack',{'mark_read':True,'login_at':first['login_at']},reader)
        self.assertEqual(self.value(path,session=reader),{**first,'read':True})
        self.assertEqual(self.value(path,session=self.admin),admin)
        later=self.login('Fiktiv bruger','Fiktiv-password-456')
        reopened=self.value(path,session=later)
        self.assertEqual(reopened['previous_login_at'],first['login_at'])
        self.assertFalse(reopened.get('read',False))
        self.assertFalse(reopened.get('news_read',False),'Marking only history must not consume unshown news')

    def test_task_assignment_and_completion_do_not_grant_account_admin_or_deletion(self):
        editor,_,owner=self.reader(['notes.view','notes.edit','notes.assign','notes.complete'])
        self.change(editor,self.state(editor),'note.save',{'id':self.note,'text':'Fiktiv opgave','assignee_id':owner,'assignee_before':None})
        self.change(editor,self.state(editor),'note.resolve',{'id':self.note,'resolved':True})
        with self.assertRaises(urllib.error.HTTPError) as denied:
            self.value('/api/profiles/admin',session=editor)
        self.assertEqual(denied.exception.code,403)
        with self.assertRaises(urllib.error.HTTPError) as denied:
            self.change(editor,self.state(editor),'delete',{'module':'notes','id':self.note})
        self.assertEqual(denied.exception.code,403)

    def test_delegated_role_admin_cannot_grant_privileges_or_edit_accounts(self):
        editor,_,_=self.reader(['roles.manage','notes.view'])
        overview=self.value('/api/profiles/admin',session=editor)
        self.assertEqual(overview['users'],[])
        self.value('/api/profiles/roles/save',{'name':'Fiktiv læser','permissions':['notes.view']},editor)
        for path,data in (
            ('/api/profiles/roles/save',{'name':'Fiktiv ulovlig rolle','permissions':['users.manage']}),
            ('/api/profiles/users/save',{'name':'Fiktiv ulovlig bruger','roles':[]}),
        ):
            with self.assertRaises(urllib.error.HTTPError) as denied:
                self.value(path,data,editor)
            self.assertEqual(denied.exception.code,403)

    def test_delegated_account_admin_cannot_assign_roles_outside_authority(self):
        manager,role,_=self.reader(['users.manage','notes.view'])
        overview=self.value('/api/profiles/admin',session=manager)
        self.assertNotIn('Fiktiv admin',[user['name'] for user in overview['users']])
        admin_role=next(item['id'] for item in overview['roles'] if 'roles.manage' in item['permissions'])
        for path,data in (
            ('/api/profiles/users/save',{'name':'Fiktiv konto','roles':[admin_role],'password':'Fiktiv-password-789'}),
            ('/api/profiles/backup/preview',{}),
        ):
            with self.assertRaises(urllib.error.HTTPError) as denied:
                self.value(path,data,manager)
            self.assertEqual(denied.exception.code,403)
        self.value('/api/profiles/users/save',{'name':'Fiktiv konto','roles':[role],'password':'Fiktiv-password-789'},manager)

    def test_reset_replays_real_window_without_fabricating_statistics(self):
        admin=self.state(self.admin)['profile']['user']['id']
        role=self.value('/api/profiles/admin',session=self.admin)['roles'][0]
        self.value('/api/profiles/roles/save',{'id':role['id'],'name':role['name'],
                   'permissions':[right for right in role['permissions'] if right!='activity.recap']},self.admin)
        outsider,_,other=self.reader(['activity.recap','notes.view'])
        self.change(self.admin,self.state(self.admin),'note.save',{'text':'Fiktiv opgave til oversigt'})
        self.change(self.admin,self.state(self.admin),'note.save',{'text':'Fiktiv privat opgave',
                    'private_task':True,'assignee_id':other,'assignee_before':None})
        publisher=self.store.mutate('publisher.save',{'name':'Fiktiv modtager'})['id']
        day=self.state(self.admin)['today']
        loan=self.store.mutate('loan.issue',{'card_id':self.card,'publisher_id':publisher,
                               'date':day,'initial':True})['id']
        self.store.mutate('loan.finish',{'id':loan,'date':day,'revise_ib':True})
        admin_session=self.login('Fiktiv admin','Fiktiv-password-123')
        first=self.value('/api/profiles/since-login',session=admin_session)
        self.assertEqual((first['issued'],first['returned'],first['extra']),(1,1,{}))
        self.assertEqual(sum(event['action']=='note.save' for event in first['events']),1)
        self.assertNotIn('Fiktiv privat opgave',str(first))
        limited=self.login('Fiktiv bruger','Fiktiv-password-456')
        limited_events=self.value('/api/profiles/since-login',session=limited)['events']
        self.assertEqual([event['action'] for event in limited_events],['note.save'])
        self.assertNotIn('Fiktiv modtager',str(limited_events))
        self.value('/api/profiles/since-login/ack',{'login_at':first['login_at']},admin_session)
        self.assertEqual(self.value('/api/profiles/since-login',session=admin_session),first)
        self.value('/api/profiles/since-login/reset',{'user_id':admin},admin_session)
        replay=self.value('/api/profiles/since-login',session=admin_session)
        self.assertEqual(replay,{**first,'forced':True})
        self.value('/api/profiles/since-login/ack',{'login_at':first['login_at']},admin_session)
        self.assertEqual(self.value('/api/profiles/since-login',session=admin_session),first)
        with self.assertRaises(urllib.error.HTTPError) as denied:
            self.value('/api/profiles/since-login/reset',{'user_id':admin},outsider)
        self.assertEqual(denied.exception.code,403)
        self.value('/api/profiles/since-login/reset',{'user_id':other},admin_session)
        self.assertTrue(self.value('/api/profiles/since-login',session=outsider)['first_login'])

    def test_return_only_role_cannot_issue_move_or_record_completion(self):
        publisher=self.store.mutate('publisher.save',{'name':'Fiktiv person'})['id']
        day=self.state(self.admin)['today']
        loan=self.store.mutate('loan.issue',{'card_id':self.card,'publisher_id':publisher,'date':day,'initial':True})['id']
        guest,role,_=self.reader(['cards.view','loans.view','loans.return','publishers.view'])
        for action,data in (
            ('loan.issue',{'card_id':self.card,'publisher_id':publisher,'date':day}),
            ('folder.set',{'ids':[self.card],'in_folder':True}),
            ('loan.finish',{'id':loan,'date':day,'complete':True}),
            ('loan.finish',{'id':loan,'date':day,'note':'Fiktiv note'}),
        ):
            with self.subTest(action=action,data=data), self.assertRaises(urllib.error.HTTPError) as failure:
                self.change(guest,self.state(guest),action,data)
            self.assertEqual(failure.exception.code,403)
        self.change(guest,self.state(guest),'loan.finish',{'id':loan,'date':day})
        self.assertEqual(self.store.require('loans',loan)['returned'],day)
        self.assertTrue(self.state(guest)['undo_available'])
        self.change(guest,self.state(guest),'workflow.undo',{})
        self.assertIsNone(self.store.require('loans',loan)['returned'])
        self.change(guest,self.state(guest),'loan.finish',{'id':loan,'date':day})
        self.value('/api/profiles/roles/save',{'id':role,'name':'Fiktiv rolle','permissions':['cards.view','loans.view']},self.admin)
        self.assertFalse(self.state(guest)['undo_available'])
        with self.assertRaises(urllib.error.HTTPError) as failure:
            self.change(guest,self.state(guest),'workflow.undo',{})
        self.assertEqual(failure.exception.code,403)


    def test_geo_preview_isolation_and_revalidation(self):
        from geo_store import suggest_outline
        self.store.mutate('geo.import',{'records':[{'id':'f1','entity':'address','road':'Fiktivvej','number':'1','postcode':'9999','lng':10,'lat':55,'unknown':{'keep':True}}],'source':'Test','label':'Fiktiv'})
        with self.store.transaction():
            row=self.store.get('geo','f1');row['unknown']={'keep':True};self.store.put('geo',row)
            card=self.store.get('cards',self.card);card['addresses']=[{'road':'Fiktivvej','numbers':'1','count':1}];self.store.put('cards',card)
            self.store.put('geo',{'id':'download:f','entity':'download','complete_road':{'road':'Fiktivvej','postcode':'9999'}})
        rights=['cards.view','cards.edit','geo.view','geo.edit']
        editor,role,user=self.reader(rights)
        original=suggest_outline
        for mode in ('ids','street_lines'):
            for outcome in ('success','rejected','internal','changed','revoked','logout'):
                with self.subTest(mode=mode,outcome=outcome):
                    self.server.accounts.save_role(self.admin['token'],'Fiktiv rolle',rights,ident=role)
                    editor=self.login('Fiktiv bruger','Fiktiv-password-456')
                    entered=threading.Event();release=threading.Event()
                    def held(*args):
                        entered.set()
                        if not release.wait(5):raise RuntimeError('Test did not release preview')
                        if outcome=='rejected':raise ValueError('Fiktiv afvisning')
                        if outcome=='internal':raise RuntimeError('FICTIONAL_PRIVATE_DIAGNOSTIC')
                        return original(*args)
                    before=self.store.revision
                    with patch('geo_store.suggest_outline',held),concurrent.futures.ThreadPoolExecutor() as pool:
                        pending=pool.submit(self.value,'/api/mutate',{'action':'geo.preview','data':{'mode':mode,'address_ids':['f1'],'suggest_outline':True,'card_id':self.card,'postcodes':['9999']}},editor)
                        try:
                            self.assertTrue(entered.wait(2))
                            # Both requests must complete while calculation is held.
                            self.assertEqual(pool.submit(self.state,self.admin).result(timeout=2)['cards'][0]['id'],self.card)
                            if outcome=='changed':self.store.mutate('card.color',{'card_id':self.card,'map_color':'#aabbcc'})
                            if outcome=='revoked':self.server.accounts.save_role(self.admin['token'],'Fiktiv rolle',['cards.view'],ident=role)
                            if outcome=='logout':self.value('/api/logout',{},editor)
                        finally:release.set()
                        if outcome=='success':
                            result=pending.result(timeout=2)
                            self.assertTrue(result['result']['addresses'][0]['unknown']['keep'])
                        else:
                            with self.assertRaises(urllib.error.HTTPError) as caught:pending.result(timeout=2)
                            self.assertEqual(caught.exception.code,401 if outcome=='logout' else 403 if outcome=='revoked' else 500 if outcome=='internal' else 400)
                            message=json.load(caught.exception)['error']
                            self.assertNotIn('FICTIONAL_PRIVATE',message)
                            if outcome=='changed':self.assertIn('ændret',message)
                        if outcome!='changed':self.assertEqual(self.store.revision,before)
                        self.assertTrue(self.store.get('geo','f1')['unknown']['keep'])
                        self.assertEqual(self.state(self.admin)['cards'][0]['id'],self.card)

    def test_publisher_merge_profile_save_alias_assignment_and_actor_owned_undo(self):
        from datetime import date
        target=self.store.mutate('publisher.save',{'name':'Fiktiv mål','group':'Fiktiv gruppe','group_role':'assistant','pioneer':True})['id']
        source=self.store.mutate('publisher.save',{'name':'Fiktiv alias'})['id']
        loan=self.store.mutate('loan.issue',{'card_id':self.card,'publisher_id':source,'date':date.today().isoformat(),'initial':True})['id']
        rights=['publishers.view','publishers.manage','loans.view','loans.manage','loans.issue','cards.view']
        editor,role,_=self.reader(rights)
        base=self.state(editor)
        request={'target_id':target,'source_id':source,'name':'Fiktiv samlet'}
        preview=self.change(editor,base,'publisher.merge.preview',request)['result']
        merged=self.change(editor,base,'publisher.merge',{**request,'expected':preview['expected']})
        self.assertTrue(merged['state']['undo_available'])
        self.assertEqual(merged['state']['publishers'][0]['aliases'],['Fiktiv mål','Fiktiv alias'])
        self.assertEqual(merged['state']['loans'][0]['publisher_id'],target)
        with self.assertRaises(urllib.error.HTTPError) as denied:
            self.change(self.admin,self.state(self.admin),'workflow.undo',{})
        self.assertEqual(denied.exception.code,403)
        restored=self.change(editor,merged['state'],'workflow.undo',{})
        self.assertEqual(len(restored['state']['publishers']),2)
        self.assertEqual(self.store.require('loans',loan)['publisher_id'],source)
        preview=self.change(editor,restored['state'],'publisher.merge.preview',request)['result']
        merged=self.change(editor,restored['state'],'publisher.merge',{**request,'expected':preview['expected']})
        # A stale profile form cannot recreate the source that was absorbed.
        with self.assertRaises(urllib.error.HTTPError) as stale:
            self.change(editor,base,'publisher.save',{'id':source,'name':'Fiktiv alias'})
        self.assertEqual(stale.exception.code,400)
        # Assignment by retained name needs no publisher-management right.
        self.value('/api/profiles/roles/save',{'id':role,'name':'Fiktiv rolle','permissions':[r for r in rights if r!='publishers.manage']},self.admin)
        new_card=self.store.mutate('card.save',{'number':'F102','temporary':True})['id']
        result=self.change(editor,self.state(editor),'loan.issue',{'card_id':new_card,'publisher_name':'Fiktiv alias','date':date.today().isoformat(),'initial':True})
        self.assertEqual(self.store.require('loans',result['result']['id'])['publisher_id'],target)
        self.assertEqual(len(result['state']['publishers']),1)

    def test_publisher_merge_requires_live_permissions_at_apply(self):
        from portable import digest
        target=self.store.mutate('publisher.save',{'name':'Fiktiv første'})['id']
        source=self.store.mutate('publisher.save',{'name':'Fiktiv anden'})['id']
        rights=['publishers.view','publishers.manage','loans.view','loans.manage']
        editor,role,_=self.reader(rights)
        request={'target_id':target,'source_id':source,'name':'Fiktiv samlet'}
        base=self.state(editor)
        preview=self.change(editor,base,'publisher.merge.preview',request)['result']
        self.value('/api/profiles/roles/save',{'id':role,'name':'Fiktiv rolle','permissions':rights[:-1]},self.admin)
        before=digest(self.store)
        for action in ('publisher.merge.preview','publisher.merge'):
            with self.subTest(action=action),self.assertRaises(urllib.error.HTTPError) as denied:
                self.change(editor,base,action,{**request,'expected':preview['expected']})
            self.assertEqual(denied.exception.code,403)
        self.assertEqual(digest(self.store),before)

    def test_history_excel_template_uses_history_import_permissions(self):
        path = '/api/setup/history-template.xlsx'
        rights = ['cards.view', 'cards.edit', 'loans.view', 'loans.manage',
                  'history.view', 'history.edit', 'publishers.view', 'publishers.manage']
        reader, role, _ = self.reader(rights[:-1])
        with self.assertRaises(urllib.error.HTTPError) as denied:
            self.request(path, session=reader)
        self.assertEqual(denied.exception.code, 403)

        self.value('/api/profiles/roles/save', {
            'id': role, 'name': 'Fiktiv rolle', 'permissions': rights,
        }, self.admin)
        from history_xlsx import template_xlsx
        for session in (reader, self.admin):
            with self.subTest(admin=session is self.admin), self.request(path, session=session) as result:
                self.assertEqual(result.headers.get_content_type(),
                                 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')
                self.assertIn('LTM-historik-5-perioder.xlsx', result.headers['Content-Disposition'])
                # Match every part of the workbook, not the time at which
                # the ZIP writer generated its metadata.
                with zipfile.ZipFile(io.BytesIO(result.read())) as actual, \
                     zipfile.ZipFile(io.BytesIO(template_xlsx())) as expected:
                    self.assertEqual(actual.namelist(), expected.namelist())
                    for name in expected.namelist():
                        self.assertEqual(actual.read(name), expected.read(name), name)

    def create_fictional_ib_review(self):
        from datetime import date
        day=date.today().isoformat()
        loan=self.change(self.admin,self.state(self.admin),'loan.issue',{
            'card_id':self.card,'publisher_name':'Fiktiv udleveringsmodtager',
            'date':day,'initial':True})['result']['id']
        self.change(self.admin,self.state(self.admin),'loan.finish',{
            'id':loan,'date':day,'complete':False,'retain':False,'revise_ib':True})
        return 'ib-review:'+loan

    def test_f71_local_group_and_ib_follow_current_rights_without_portal(self):
        review = self.create_fictional_ib_review()
        publisher = self.change(self.admin, self.state(self.admin), 'publisher.save',
            {'name': 'Fiktiv papirbruger F71', 'group': 'Fiktiv gruppe A'})['result']['id']
        read = ['cards.view', 'publishers.view', 'ib.view']
        editor, role, _ = self.reader([*read, 'publishers.manage', 'ib.edit'])
        first = self.state(editor)
        self.assertNotIn('portal_setup', first['settings'])
        self.change(editor, first, 'publisher.save',
                    {'id': publisher, 'name': 'Fiktiv papirbruger F71', 'group': 'Fiktiv gruppe B', 'group_role': 'assistant'})

        def rights(*permissions):
            self.value('/api/profiles/roles/save',
                       {'id': role, 'name': 'Fiktiv rolle', 'permissions': [*read, *permissions]}, self.admin)

        for mode in ('disabled', 'setup'):
            if mode == 'setup':
                self.change(self.admin, self.state(self.admin), 'portal.setup.enable', {})
            with self.subTest(mode=mode):
                saved = self.state(editor)
                row = next(p for p in saved['publishers'] if p['id'] == publisher)
                self.assertEqual((row['group'], row['group_role']), ('Fiktiv gruppe B', 'assistant'))
                self.assertNotIn('email', row)
                self.assertEqual([r['id'] for r in saved['ib_reviews']], [review])
                self.assertNotIn('portal_setup', saved['settings'])
                # Keep the same signed-in session and check the new server rights,
                # not just the controls visible when that session was opened.
                rights('ib.edit')
                with self.assertRaises(urllib.error.HTTPError) as denied:
                    self.change(editor, saved, 'publisher.save',
                                {'id': publisher, 'name': 'Fiktiv papirbruger F71', 'group': 'Fiktiv gruppe C'})
                self.assertEqual(denied.exception.code, 403)
                rights('publishers.manage')
                with self.assertRaises(urllib.error.HTTPError) as denied:
                    self.change(editor, saved, 'ib.review.resolve', {'id': review})
                self.assertEqual(denied.exception.code, 403)
                self.assertEqual(self.store.require('publishers', publisher)['group'], 'Fiktiv gruppe B')
                self.assertFalse(self.store.require('notes', review)['resolved'])

        rights('ib.edit')
        self.change(editor, self.state(editor), 'ib.review.resolve', {'id': review})
        self.assertTrue(self.store.require('notes', review)['resolved'])
        self.assertFalse(self.store.require('notes', self.note)['resolved'])

    def test_ib_review_is_not_a_note_and_note_editor_cannot_close_it_over_http(self):
        review_id=self.create_fictional_ib_review()
        editor,_,_=self.reader(['cards.view','notes.view','notes.edit','notes.complete'])
        projection=self.state(editor)  # GET /api/state includes the server's beta metadata
        self.assertEqual([n['id'] for n in projection['notes']],[self.note])
        self.assertEqual(projection['ib_reviews'],[])
        self.assertNotIn(review_id,json.dumps(projection))
        self.assertEqual(self.server.profiles.workspace.overview(editor['token'])['records']['notes'][0]['id'],self.note)
        with self.assertRaises(PermissionError):
            self.server.profiles.workspace.begin_edit(editor['token'],'notes',review_id)
        before=self.store.require('notes',review_id)
        for action,data in [
            ('note.resolve',{'id':review_id,'resolved':True}),
            ('note.save',{'id':review_id,'card_id':self.card,'text':'Fiktiv ændring'}),
            ('note.task',{'id':review_id}),
            ('note.complete',{'id':review_id,'due':'2026-11-17'}),
            ('note.reply.delete',{'id':review_id,'entry_id':'opdigtet'}),
            ('delete',{'id':review_id,'module':'notes'}),
        ]:
            with self.subTest(action=action):
                with self.assertRaises(urllib.error.HTTPError) as denied:
                    self.change(editor,self.state(editor),action,data)
                self.assertEqual(denied.exception.code,403)
                self.assertEqual(self.store.require('notes',review_id),before)
        with self.assertRaises(urllib.error.HTTPError) as denied:
            self.change(editor,self.state(editor),'ib.review.resolve',{'id':review_id})
        self.assertEqual(denied.exception.code,403)
        # Ordinary tasks retain their own edit and resolution semantics.
        self.change(editor,self.state(editor),'note.resolve',{'id':self.note,'resolved':True})
        self.assertTrue(self.store.require('notes',self.note)['resolved'])
        self.assertFalse(self.store.require('notes',review_id)['resolved'])

    def test_ib_review_editor_can_complete_over_http_without_generic_note_access(self):
        review_id=self.create_fictional_ib_review()
        ib_editor,_,_=self.reader(['cards.view','ib.view','ib.edit'])
        projection=self.state(ib_editor)
        self.assertEqual(projection['notes'],[])
        self.assertEqual([r['id'] for r in projection['ib_reviews']],[review_id])
        self.assertFalse(projection['ib_reviews'][0]['resolved'])
        self.change(ib_editor,projection,'ib.review.resolve',{'id':review_id})
        self.assertTrue(self.store.require('notes',review_id)['resolved'])
        self.assertTrue(self.state(ib_editor)['ib_reviews'][0]['resolved'])
        self.assertEqual(self.state(self.admin)['notes'][0]['id'],self.note)
        with self.assertRaises(urllib.error.HTTPError) as denied:
            self.change(ib_editor,self.state(ib_editor),'ib.review.resolve',{'id':review_id})
        self.assertEqual(denied.exception.code,400)

    def test_dar_suggestion_requires_edit_rights_and_preview_preserves_data(self):
        # This HTTP test exercises authorization and preview/save, while the
        # geometry suite exercises the costly multicluster outline cases.
        points = [(10,55),(10.0005,55),(10,55.0005),(10.002,55.002)]
        records = [dict(id=f'fictional-{i}', entity='address', count=1, type='Hus',
                        road='Fiktiv vej', number=str(i+1), postcode='9999',
                        lng=lng, lat=lat)
                   for i,(lng,lat) in enumerate(points)]
        self.store.mutate('geo.import', {'records':records, 'source':'DAR / Datafordeleren'})
        ids = [a['id'] for a in records[:3]]
        reader, role, _ = self.reader(['cards.view','geo.view'])
        data = {'card_id':self.card, 'address_ids':ids, 'suggest_outline':True}
        before = self.store.state()
        with self.assertRaises(urllib.error.HTTPError) as failure:
            self.change(reader, self.state(reader), 'geo.preview', data)
        self.assertEqual(failure.exception.code, 403)
        self.value('/api/profiles/roles/save', {'id':role, 'name':'Fiktiv rolle',
                   'permissions':['cards.view','geo.view','cards.edit','geo.edit']}, self.admin)
        preview = self.change(reader, self.state(reader), 'geo.preview', data)['result']
        self.assertEqual(preview['outline_status'], 'clear')
        self.assertEqual(before, self.store.state())
        self.assertEqual(len(preview['addresses']), len(ids))
        self.change(reader, self.state(reader), 'geo.assign', {**data,
                    'polygon':preview['outline'], 'outline_expected':preview['outline_expected']})
        card = self.store.require('cards', self.card)
        self.assertEqual(card['geo_polygon'], preview['outline'])
        self.assertEqual(card['geo_outline_source'], 'suggestion')
        self.assertEqual(card['address_ids'], ids)
        self.assertEqual(before['notes'], self.store.state()['notes'])

    def test_task_image_read_and_write_permissions(self):
        from test_task_images import test_png
        import base64
        attachment={'name':'Fiktiv.png','png':base64.b64encode(test_png()).decode()}
        task=self.change(self.admin,self.state(self.admin),'note.save',{'text':'Fiktiv',
            'attachments':{'add':[attachment]}})['result']['id']
        note=next(n for n in self.state(self.admin)['notes'] if n['id']==task)
        image=note['images'][0]['id']
        path='/task-image.png?task='+task+'&id='+image
        reader,role,_=self.reader(['notes.view'])
        with self.request(path,session=reader) as response:
            self.assertEqual(response.headers.get_content_type(),'image/png')
            self.assertEqual(response.read(),test_png())
        self.assertNotIn('png',note['images'][0])
        with self.assertRaises(urllib.error.HTTPError) as failure:
            self.change(reader,self.state(reader),'note.save',{'id':task,'text':'Fiktiv','attachments':{'remove':[image]}})
        self.assertEqual(failure.exception.code,403)
        self.value('/api/profiles/roles/save',{'id':role,'name':'Fiktiv rolle','permissions':['cards.view']},self.admin)
        for session,status in ((reader,403),(None,401)):
            with self.assertRaises(urllib.error.HTTPError) as failure:
                self.request(path,session=session)
            self.assertEqual(failure.exception.code,status)
        with self.assertRaises(urllib.error.HTTPError) as failure:
            self.request(path.replace(task,self.note),session=self.admin)
        self.assertEqual(failure.exception.code,404)

    def test_bulk_folder_two_authenticated_users_and_permission_denial(self):
        """Two different accounts race on one fictional card; only one changes it."""
        guest, guest_role, _ = self.reader(['cards.view', 'loans.view', 'folder.manage'])
        admin_base = self.state(self.admin)
        guest_base = self.state(guest)
        ready = threading.Barrier(2)
        payload = {'ids': [self.card], 'in_folder': True,
                   'expected_in_folder': False}

        def change(session, base):
            ready.wait(timeout=5)
            return self.change(session, base, 'folder.set_many', payload)['result']

        with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
            first = pool.submit(change, self.admin, admin_base)
            second = pool.submit(change, guest, guest_base)
            outcomes = [first.result(), second.result()]
        self.assertEqual(sorted(item['count'] for item in outcomes), [0, 1])
        self.assertTrue(self.store.get('cards', self.card)['in_folder'])
        self.assertEqual(sum(len(item['skipped']) for item in outcomes), 1)

        # Reuse the fictional account after revoking manage; reader() creates a
        # same-named role and user and cannot be called twice in this fixture.
        self.value('/api/profiles/roles/save', {
            'id': guest_role, 'name': 'Fiktiv rolle',
            'permissions': ['cards.view', 'loans.view']
        }, self.admin)
        without_manage = guest
        with self.assertRaises(urllib.error.HTTPError) as error:
            self.change(without_manage, self.state(without_manage),
                        'folder.set_many', payload)
        self.assertEqual(error.exception.code, 403)

    def test_usage_statistics_requires_settings_permission_and_exposes_only_aggregates(self):
        start=self.store.revision
        admin_data=self.value('/api/usage-statistics',session=self.admin)
        self.assertGreaterEqual(admin_data['actions'],2)
        self.assertIn('system_minutes',admin_data)
        self.assertIn('person_minutes',admin_data)
        self.assertNotIn('Opdigtet privat opgave',str(admin_data))
        self.assertNotIn('F101',str(admin_data))
        self.assertEqual(self.store.revision,start)
        with self.assertRaises(PermissionError):
            require({'settings.manage'},GET['/api/usage-statistics'])
        reader,_,_=self.reader(['activity.view'])
        with self.assertRaises(urllib.error.HTTPError) as denied:
            self.value('/api/usage-statistics',session=reader)
        self.assertEqual(denied.exception.code,403)
        # Even an authorized profile cannot obtain the raw audit payload.
        self.assertTrue(all('fields' not in user and 'cards' not in user
                            for user in admin_data['users']))

    def test_activity_and_recovery_name_the_authenticated_actor(self):
        before=self.state(self.admin)
        changed=self.change(self.admin,before,'delete',{'module':'notes','id':self.note})
        event=next(e for e in self.store.activity() if e['action']=='delete')
        self.assertEqual(event['actor_name'],'Fiktiv admin')
        self.assertEqual(event['actor_id'],self.server.accounts.data['users'][event['actor_id']]['id'])
        recovered=self.state(self.admin)['recovery'][0]
        self.assertEqual(recovered['actor_name'],'Fiktiv admin')
        self.assertEqual(recovered['batch'],event['batches'][0])
        self.assertNotIn('Opdigtet privat opgave',str(event))

    def test_reversible_overlap_followup_is_authorized_audited_and_concurrent_safe(self):
        second_card=self.store.mutate('card.save',{'number':'F102','temporary':True})['id']
        key=json.dumps(['checks','overlap',*sorted([self.card,second_card])],separators=(',',':'))
        reader,role,_=self.reader(['cards.view','geo.view'])
        stale_admin=self.state(self.admin)
        read_state=self.state(reader)
        self.assertEqual(read_state['followup_ignores'],[])
        with self.assertRaises(urllib.error.HTTPError) as denied:
            self.change(reader,read_state,'followup.ignore',{'key':key,'ignored':True,'expected_token':''})
        self.assertEqual(denied.exception.code,403)
        self.value('/api/profiles/roles/save',{'id':role,'name':'Fiktiv rolle',
                   'permissions':['cards.view','geo.view','geo.edit']},self.admin)
        enabled=self.state(reader)
        saved=self.change(reader,enabled,'followup.ignore',{'key':key,'ignored':True,
                          'expected_token':'','_actor_name':'Forfalsket'})['state']
        record=saved['followup_ignores'][0]
        self.assertTrue(record['ignored'])
        self.assertEqual(record['history'][0]['actor_name'],'Fiktiv bruger')
        self.assertNotIn('Forfalsket',str(record))
        with self.assertRaises(urllib.error.HTTPError) as stale:
            self.change(self.admin,stale_admin,'followup.ignore',{'key':key,'ignored':True,'expected_token':''})
        self.assertIn(stale.exception.code,(400,409))
        self.assertEqual(len(self.state(reader)['followup_ignores'][0]['history']),1)
        fresh_admin=self.state(self.admin)
        restored=self.change(self.admin,fresh_admin,'followup.ignore',
                             {'key':key,'ignored':False,'expected_token':record['token']})['state']
        events=restored['followup_ignores'][0]['history']
        self.assertEqual([event['ignored'] for event in events],[True,False])
        self.assertEqual([event['actor_name'] for event in events],['Fiktiv bruger','Fiktiv admin'])
        self.assertTrue(all(event['at'] for event in events))
        self.value('/api/profiles/roles/save',{'id':role,'name':'Fiktiv rolle',
                   'permissions':['cards.view']},self.admin)
        self.assertEqual(self.state(reader)['followup_ignores'],[])
    def test_boundary_report_respects_report_geo_and_ib_permissions(self):
        self.store.mutate('geo.main.save',{'points':[[9.99,54.99],[10.01,54.99],[10.01,55.01],[9.99,55.01]]})
        self.store.mutate('geo.manual',{'road':'Fiktiv vej','number':'1','postcode':'9999','lng':10,'lat':55})
        address=self.store.geo_state()['addresses'][0]['id']
        card=self.store.mutate('geo.assign',{'number':'120','address_ids':[address]})['id']
        self.store.mutate('ib.save',{'card_id':card,'road':'Fiktiv vej','number':'1','address_id':address,'date':'2026-01-01'})
        self.store.mutate('ib.save',{'card_id':card,'road':'Manuelt registreret vej','number':'9B','date':'2026-01-01'})
        self.assertEqual(self.state(self.admin)['boundary_report'],{'visits':1,'ib':1,'ib_total':2})
        reader,role,_=self.reader(['reports.view'])
        self.assertNotIn('boundary_report',self.state(reader))
        rights=['reports.view','cards.view','geo.view']
        self.value('/api/profiles/roles/save',{'id':role,'name':'Fiktiv rolle','permissions':rights},self.admin)
        self.assertEqual(self.state(reader)['boundary_report'],{'visits':1})
        self.value('/api/profiles/roles/save',{'id':role,'name':'Fiktiv rolle','permissions':rights+['ib.view']},self.admin)
        self.assertEqual(self.state(reader)['boundary_report'],{'visits':1,'ib':1,'ib_total':2})
        # The new report derives points from cards and includes every active IB.
        admin_totals=self.state(self.admin)['report_summary']['territory_totals']
        self.assertEqual(admin_totals['visit_points'],1)
        self.assertEqual(admin_totals['ib_total'],2)
        self.assertEqual(admin_totals['complete_visit_points'],1)
        self.assertEqual(admin_totals['ib_on_current_cards'],2)
        self.assertEqual(admin_totals['cards_with_ib'],1)
        # Report-only access permits aggregates but never the raw card/IB data.
        self.value('/api/profiles/roles/save',{'id':role,'name':'Fiktiv rolle','permissions':['reports.view']},self.admin)
        report_state=self.state(reader)
        self.assertEqual(report_state['report_summary']['territory_totals']['visit_points'],1)
        for field in ('ib_total','ib_on_current_cards','cards_with_ib'):
            self.assertNotIn(field,report_state['report_summary']['territory_totals'])
        self.assertEqual(report_state['cards'],[])
        self.assertEqual(report_state['ib'],[])


    def test_role_guidance_survives_profile_settings_save_and_real_http_refresh(self):
        # Regression: before this fix the authenticated state stripped the four
        # saved counts, so refreshing the Settings page reset them to defaults.
        defaults = {'member': 1, 'pioneer': 2, 'assistant': 2, 'overseer': 3}
        before = self.state(self.admin)
        other = self.login('Fiktiv admin', 'Fiktiv-password-123')
        stale = self.state(other)
        self.assertEqual(before['settings']['publisher_card_guidance'], defaults)
        changed = {'member': 0, 'pioneer': 4, 'assistant': 1, 'overseer': 7}
        result = self.change(self.admin, before, 'settings.save', {
            'congregation': 'Fiktiv menighed',
            'folder_minimum': 0, 'rural_minimum': 0, 'rural_mode': 'auto',
            'require_revision': False, 'publisher_card_guidance': changed,
        })
        self.assertEqual(result['state']['settings']['publisher_card_guidance'], changed,
                         'A successful save must return the saved values in the write response')
        self.assertEqual(self.state(self.admin)['settings']['publisher_card_guidance'], changed,
                         'A separate GET must retain saved values after rerender/reload')
        self.assertEqual(self.store.get('settings', 'config')['publisher_card_guidance'], changed)

        # A second admin saving a stale, unchanged guidance field must not
        # reverse the newer guidance while editing the congregation name.
        stale_payload = {
            'congregation': 'Ny fiktiv menighed',
            'folder_minimum': 0, 'rural_minimum': 0, 'rural_mode': 'auto',
            'require_revision': False, 'publisher_card_guidance': defaults,
        }
        second = self.change(other, stale, 'settings.save', stale_payload)
        self.assertEqual(second['state']['settings']['publisher_card_guidance'], changed)
        self.assertEqual(self.state(self.admin)['settings']['publisher_card_guidance'], changed)
        self.assertEqual(self.state(self.admin)['settings']['congregation'], 'Ny fiktiv menighed')

        # A publisher-list reader can display the same advisory numbers but may
        # neither edit them nor see unrelated settings.
        reader, role, _ = self.reader(['publishers.view', 'loans.view'])
        visible = self.state(reader)
        self.assertEqual(visible['settings']['publisher_card_guidance'], changed)
        self.assertNotIn('print_profiles', visible['settings'])
        with self.assertRaises(urllib.error.HTTPError) as rejected:
            self.change(reader, visible, 'settings.save', {'publisher_card_guidance': defaults})
        self.assertEqual(rejected.exception.code, 403)
        self.assertEqual(self.state(self.admin)['settings']['publisher_card_guidance'], changed)

        self.value('/api/profiles/roles/save', {'id': role, 'name': 'Fiktiv rolle',
                   'permissions': ['cards.view']}, self.admin)
        self.assertNotIn('publisher_card_guidance', self.state(reader)['settings'])

    def test_group_fields_merge_under_profiles_and_import_requires_current_rights(self):
        ident=self.store.mutate('publisher.save',{'name':'Fiktiv gruppeperson'})['id']
        second=self.login('Fiktiv admin','Fiktiv-password-123')
        a=self.state(self.admin);b=self.state(second)
        self.change(self.admin,a,'publisher.save',{'id':ident,'name':'Fiktiv nyt navn','group':'','group_role':'','pioneer':False})
        result=self.change(second,b,'publisher.save',{'id':ident,'name':'Fiktiv gruppeperson','group':'G01','group_role':'assistant','pioneer':True})
        person=self.store.require('publishers',ident)
        self.assertEqual(person['name'],'Fiktiv nyt navn');self.assertEqual(person['group'],'G01');self.assertTrue(person['pioneer'])
        self.assertEqual(self.value('/api/profiles/conflicts',session=self.admin),[])
        reader,role,user=self.reader(['publishers.view','publishers.manage','publishers.import'])
        state=self.state(reader);self.assertEqual(state['publishers'][0]['group_role'],'assistant')
        with self.request('/api/setup/publisher-template.xlsx',session=reader) as response:self.assertTrue(response.read().startswith(b'PK'))
        plan=self.change(reader,state,'setup.publisher-import.preview',{'name':'fiktiv.csv','content':'navn;tjenestegruppe\nFiktiv B;G02'})['result']
        role_value=next(r for r in self.value('/api/profiles/admin',session=self.admin)['roles'] if r['id']==role)
        self.value('/api/profiles/roles/save',{**role_value,'permissions':['publishers.view']},self.admin)
        with self.assertRaises(urllib.error.HTTPError) as error:
            self.change(reader,self.state(reader),'setup.publisher-import.apply',{'token':plan['token'],'confirm':'IMPORTÉR GRUPPER'})
        self.assertEqual(error.exception.code,403);self.assertEqual(len(self.store.all('publishers')),1)

    def test_different_group_edits_preserve_evidence_and_do_not_grant_account_access(self):
        ident=self.store.mutate('publisher.save',{'name':'Fiktiv gruppeperson','group':'G01'})['id']
        a=self.state(self.admin);second=self.login('Fiktiv admin','Fiktiv-password-123');b=self.state(second)
        self.change(self.admin,a,'publisher.save',{'id':ident,'name':'Fiktiv gruppeperson','group':'G02'})
        self.change(second,b,'publisher.save',{'id':ident,'name':'Fiktiv gruppeperson','group':'G03'})
        reviews=self.value('/api/profiles/conflicts',session=self.admin)
        rows=reviews['rows'] if isinstance(reviews,dict) else reviews
        row=next(r for r in rows if r['module']=='publishers' and r['field']=='group')
        self.assertEqual(row['base']['value'],'G01');self.assertEqual(row['saved']['value'],'G02');self.assertEqual(row['incoming']['value'],'G03')
        self.assertEqual(len(self.server.accounts.data['users']),1)

    def test_public_date_preview_requires_source_read_rights_and_is_read_only(self):
        import base64
        from test_publication_dates import plain_png
        from test_sharing import FakeDrive
        self.server.sharing.drive=FakeDrive()
        with self.store.transaction():
            card=self.store.require('cards',self.card);card['geo_polygon']=[[10,55],[10.1,55],[10.1,55.1]];self.store.put('cards',card)
        reader,_,_=self.reader(['cards.view','geo.view','sharing.manage'])
        with self.assertRaises(urllib.error.HTTPError) as error:self.value('/api/share/prepare',{'card_id':self.card},reader)
        self.assertEqual(error.exception.code,403)
        recipe=self.value('/api/share/prepare',{'card_id':self.card},self.admin);before=self.store.revision
        data={'card_id':self.card,'fingerprint':recipe['fingerprint'],'date_fingerprint':recipe['date_fingerprint'],'png':'data:image/png;base64,'+base64.b64encode(plain_png()).decode()}
        result=self.value('/api/share/date-preview',data,self.admin)
        self.assertTrue(result['png'].startswith('data:image/png;base64,'))
        self.assertEqual(self.store.revision,before);self.assertFalse(self.server.sharing.images.directory.exists())
        self.value('/api/share/publish',{**data,'png':result['png'],'render_revision':7,'date_updates':True},self.admin)
        self.assertTrue(self.store.require('maps','publication:'+self.card)['date_updates'])
        self.assertNotIn('Fiktiv admin',str(recipe))

    def test_normal_app_login_and_every_sensitive_route_is_denied_to_card_reader(self):
        reader,_,_=self.reader(['cards.view']);state=self.state(reader)
        self.assertEqual(state['cards'][0]['name'],'Opdigtet kort')
        self.assertEqual(state['notes'],[]);self.assertEqual(state['ib'],[])
        for path in GET:
            if not GET[path]:continue
            with self.subTest(path=path),self.assertRaises(urllib.error.HTTPError) as error:self.request(path,session=reader)
            self.assertEqual(error.exception.code,403)
        for path in POST:
            if not POST[path]:continue
            with self.subTest(path=path),self.assertRaises(urllib.error.HTTPError) as error:self.request(path,{},reader)
            self.assertEqual(error.exception.code,403)
        for action,data in [('card.save',{'id':self.card,'number':'bad'}),('delete',{'module':'cards','id':self.card}),('geo.token',{'token':'Fictional'}),('unknown.future.action',{})]:
            with self.subTest(action=action),self.assertRaises(urllib.error.HTTPError) as error:self.change(reader,state,action,data)
            self.assertEqual(error.exception.code,403)

    def test_runtime_test_uses_current_settings_permission_and_no_private_payload(self):
        from runtime_status import RuntimeStatus
        sent=[]
        self.server.runtime_status=RuntimeStatus(self.server.address_schedule,'fictional',True,enabled=True,token='fictional-secret',
            pressure=lambda:{'available':True,'high':False},transport=lambda *args:sent.append(args))
        self.server.runtime_status.publish()
        reader,role,_=self.reader(['settings.manage'])
        self.assertTrue(self.state(reader)['runtime_status']['available'])
        self.assertTrue(self.value('/api/runtime/test',{},reader)['ok'])
        self.assertEqual(sent[-1],('events/ltm_status_test',{'entity_id':'sensor.ltm_beta_drift'},'fictional-secret'))
        self.value('/api/profiles/roles/save',{'id':role,'name':'Fiktiv rolle','permissions':['cards.view']},self.admin)
        self.assertNotIn('runtime_status',self.state(reader))
        for path,data in [('/api/runtime/status',None),('/api/runtime/test',{})]:
            with self.assertRaises(urllib.error.HTTPError) as error:self.request(path,data,reader)
            self.assertEqual(error.exception.code,403)
        self.assertEqual(len(sent),2,'Revoked access cannot send another event')

    def test_excel_ib_template_manual_import_and_postcode_merge_use_current_rights(self):
        with self.request('/api/setup/ib-template.xlsx',session=self.admin) as response:
            self.assertTrue(response.read().startswith(b'PK'))
        base=self.state(self.admin)
        preview=self.change(self.admin,base,'setup.ib.preview',{'content':'kortnummer;vejnavn;husnummer\nF101;Fiktiv vej;2'})['result']
        with self.assertRaises(urllib.error.HTTPError):self.change(self.admin,base,'setup.ib.apply',{'token':preview['token'],'confirm':'IMPORTÉR IB'})
        self.change(self.admin,self.state(self.admin),'setup.ib.apply',{'token':preview['token'],'confirm':'IMPORTÉR IB','acknowledge':True})
        other=self.login('Fiktiv admin','Fiktiv-password-123');initial=self.state(self.admin);other_initial=self.state(other);ib=initial['ib'][0]
        self.assertEqual(ib['missing_fields'],['postcode'])
        self.change(self.admin,initial,'ib.save',{**ib,'postcode':'9999'})
        self.change(other,other_initial,'ib.save',{**ib,'date':'2026-10-02','postcode':''})
        merged=self.state(self.admin);saved=merged['ib'][0]
        self.assertEqual((saved['postcode'],saved['date']),('9999','2026-10-02'))
        self.assertEqual(saved['missing_fields'],[]);self.assertEqual(merged['profile']['conflicts'],0)
        # Conflicting edits retain both postcodes and their true observed base.
        other_merged=self.state(other)
        self.change(self.admin,merged,'ib.save',{**saved,'postcode':'9998'})
        self.change(other,other_merged,'ib.save',{**saved,'postcode':'9997'})
        review=self.value('/api/profiles/conflicts',session=self.admin)
        self.assertTrue(any(r['field']=='postcode' for r in review))

    def test_management_permission_does_not_grant_data_or_backup(self):
        manager,_,_=self.reader(['users.manage'])
        state=self.state(manager)
        for name in ('cards','loans','publishers','notes','ib','visits','completions','recovery'):self.assertEqual(state[name],[])
        self.assertNotIn('Opdigtet',json.dumps(state))
        self.assertTrue(self.value('/api/profiles/admin',session=manager)['users'])
        with self.assertRaises(urllib.error.HTTPError) as error:self.request('/api/export/backup',session=manager)
        self.assertEqual(error.exception.code,403)

    def test_backup_notice_is_separate_from_settings_and_export_and_changes_in_session(self):
        reader,role,_=self.reader(['settings.manage'])
        state=self.state(reader)
        self.assertIsNone(state['backup_status']);self.assertIsNone(state['backup_last_day'])
        for key in ('last_backup','backup_snoozed_until','backup_history'):self.assertNotIn(key,state['settings'])
        self.value('/api/profiles/roles/save',{'id':role,'name':'Fiktiv rolle','permissions':['backup.notify']},self.admin)
        state=self.state(reader)
        self.assertIsInstance(state['backup_status'],dict)
        self.assertEqual(state['cards'],[])
        with self.assertRaises(urllib.error.HTTPError) as error:self.request('/api/export/backup',session=reader)
        self.assertEqual(error.exception.code,403)
        self.value('/api/profiles/roles/save',{'id':role,'name':'Fiktiv rolle','permissions':[]},self.admin)
        self.assertIsNone(self.state(reader)['backup_status'])

    def test_connection_and_sharing_permissions_expose_only_their_own_status(self):
        reader,role,_=self.reader(['connections.manage'])
        with patch.object(self.server.sharing,'status',return_value={'connected':True,'account':'Fiktiv konto','cards':[{'card_id':self.card,'number':'F101'}]}):
            self.assertEqual(self.value('/api/connections/drive',session=reader),{'connected':True,'account':'Fiktiv konto'})
            with self.assertRaises(urllib.error.HTTPError):self.request('/api/share/status',session=reader)
            self.value('/api/profiles/roles/save',{'id':role,'name':'Fiktiv rolle','permissions':['sharing.manage','cards.view']},self.admin)
            status=self.value('/api/share/status',session=reader)
            self.assertNotIn('account',status);self.assertEqual(len(status['cards']),1)
            with self.assertRaises(urllib.error.HTTPError):self.request('/api/connections/drive',session=reader)

    def test_desktop_updater_stops_profiles_without_a_browser_session(self):
        # run.json is an OS-owner-only local file, not a profile/data credential.
        for path,headers in [('/api/shutdown',{'X-Distrikt-Token':'fictional-wrong-token'}),
                             ('/api/state',{'X-Distrikt-Token':self.server.token}),
                             ('/api/shutdown',{'X-Distrikt-Token':self.server.token,'Origin':'https://example.invalid'})]:
            with self.subTest(path=path,headers=tuple(headers)),self.assertRaises(urllib.error.HTTPError) as error:
                self.request(path,{} if path.endswith('shutdown') else None,extra=headers)
            self.assertIn(error.exception.code,(401,403))
        (self.store.root/'run.json').write_text(json.dumps({'url':self.server.origin,'token':self.server.token}))
        with patch.dict(os.environ,{'http_proxy':'http://127.0.0.1:1','HTTP_PROXY':'http://127.0.0.1:1','no_proxy':'','NO_PROXY':''}):
            self.assertTrue(stop_running(self.store.root))
        self.thread.join(timeout=5)
        self.assertFalse(self.thread.is_alive())

    def test_desk_role_limits_an_account_with_other_roles_and_fixes_its_language(self):
        reader, role, account = self.reader(['settings.manage','geo.view','cards.view'])
        role_data = self.value('/api/profiles/admin',session=self.admin)['roles']
        admin_role = next(row['id'] for row in role_data if 'users.manage' in row['permissions'])
        desk = self.value('/api/profiles/roles/save',{'name':'Fiktiv udlevering',
                          'permissions':[], 'desk_only':True, 'language':'da'},self.admin)['id']
        self.value('/api/profiles/users/save',{'id':account,'name':'Fiktiv bruger',
                   'roles':[role,admin_role,desk]},self.admin)
        base = self.state(reader)
        self.assertTrue(base['profile']['desk_only'])
        self.assertEqual(base['profile']['language'],'da')
        self.assertEqual(set(base['profile']['permissions']),
                         {'cards.view','loans.view','loans.manage','loans.issue','loans.return','publishers.view','dashboard.view'})
        self.assertEqual(self.value('/api/profiles/heartbeat',{},reader)['language'],'da')
        with self.assertRaises(urllib.error.HTTPError) as forbidden:
            self.value('/api/geo',session=reader)
        self.assertEqual(forbidden.exception.code,403)
        with self.assertRaises(urllib.error.HTTPError) as forbidden:
            self.change(reader,base,'folder.set',{'card_id':self.card,'in_folder':True})
        self.assertEqual(forbidden.exception.code,403)
        publisher = self.store.mutate('publisher.save',{'name':'Fiktiv Forkynder'})['id']
        base = self.state(reader)
        issued = self.change(reader,base,'loan.issue',{'card_id':self.card,'publisher_id':publisher,
                             'date':base['today'],'initial':True})
        loan = issued['result']['id']
        active = self.state(reader)
        with self.assertRaises(urllib.error.HTTPError) as forbidden:
            self.change(reader,active,'loan.finish',{'id':loan,'date':base['today'],'complete':True,'retain':True})
        self.assertEqual(forbidden.exception.code,403)
        self.change(reader,active,'loan.finish',{'id':loan,'date':base['today'],'complete':True})
        self.assertFalse(self.store.active_loan(self.card))
        schedule_role=self.value('/api/profiles/roles/save',{'name':'Fiktiv vagtplan',
                                 'permissions':['desk_schedule.edit']},self.admin)['id']
        self.value('/api/profiles/users/save',{'id':account,'name':'Fiktiv bruger',
                   'roles':[admin_role,desk,schedule_role]},self.admin)
        self.assertIn('desk_schedule.edit',self.state(reader)['profile']['permissions'])
        admin_schedule=self.value('/api/desk-schedule',session=self.admin)
        self.value('/api/desk-schedule',{'action':'toggle','enabled':True,
                   'revision':admin_schedule['revision']},self.admin)
        desk_schedule=self.value('/api/desk-schedule',session=reader)
        self.assertTrue(desk_schedule['can_edit'])
        self.assertFalse(desk_schedule['can_configure'])
        backup = self.value('/api/profiles/backup',session=self.admin)
        self.assertEqual(backup['accounts']['roles'][desk]['language'],'da')

    def test_desk_cover_from_home_for_user_without_schedule_access(self):
        reader,_,_=self.reader([])
        def save(action,**fields):
            plan=self.value('/api/desk-schedule',session=self.admin)
            return self.value('/api/desk-schedule',{'action':action,'revision':plan['revision'],**fields},self.admin)

        today=self.state(self.admin)['today']
        save('toggle',enabled=True)
        save('exception',moved=today)
        key='extra:'+today
        assignee=self.state(self.admin)['profile']['user']['id']
        save('assign',key=key,assignee=assignee)
        self.assertIsNone(self.value('/api/desk-schedule',session=reader))
        self.assertEqual(self.state(reader)['desk_cover']['rows'],[])
        save('request',key=key)
        cover=self.value('/api/profiles/heartbeat',{},reader)['desk_cover']
        self.assertEqual([row['name'] for row in cover['rows']],['Fiktiv admin'])
        self.assertTrue(cover['rows'][0]['can_accept'])
        body={'action':'accept','key':key,'revision':cover['revision']}
        result=self.value('/api/desk-schedule',body,reader)
        self.assertNotIn('enabled',result)
        self.assertTrue(result['cover']['rows'][0]['can_request'])
        self.assertEqual(self.value('/api/desk-schedule',session=self.admin)['rows'][0]['name'],'Fiktiv bruger')
        with self.assertRaises(urllib.error.HTTPError) as rejected:
            self.value('/api/desk-schedule',body,reader)
        self.assertEqual(rejected.exception.code,400)

    def test_loan_manager_can_select_existing_name_but_cannot_create_publishers(self):
        publisher=self.store.mutate('publisher.save',{'name':'Fiktiv Forkynder'})['id']
        second_card=self.store.mutate('card.save',{'number':'F102','temporary':True})['id']
        reader,_,_=self.reader(['cards.view','loans.view','loans.issue','publishers.view'])
        base=self.state(reader)
        data={'card_id':self.card,'publisher_name':'  FIKTIV FORKYNDER  ','date':base['today'],'initial':True}
        self.change(reader,base,'loan.issue',data)
        self.assertEqual(self.store.active_loan(self.card)['publisher_id'],publisher)
        base=self.state(reader)
        with self.assertRaises(urllib.error.HTTPError) as error:self.change(reader,base,'loan.issue',{**data,'card_id':second_card,'publisher_name':'Fiktiv ny person'})
        self.assertEqual(error.exception.code,403)
        self.assertEqual(len(self.store.all('publishers')),1)
        self.change(reader,base,'loan.issue',{'card_id':second_card,'publisher_id':publisher,'date':base['today'],'initial':True})
        with self.assertRaises(urllib.error.HTTPError) as error:self.change(reader,self.state(reader),'loan.issue',data)
        self.assertEqual(error.exception.code,400)

    def test_two_real_http_sessions_merge_independent_card_changes_and_keep_conflicts(self):
        second=self.login('Fiktiv admin','Fiktiv-password-123')
        a=self.state(self.admin);b=self.state(second);initial=a['cards'][0]
        barrier=threading.Barrier(2)
        def save(session,base,changes):
            barrier.wait();return self.change(session,base,'card.save',{**initial,**changes})
        with concurrent.futures.ThreadPoolExecutor(2) as pool:
            futures=[pool.submit(save,self.admin,a,{'name':'Første rettelse'}),pool.submit(save,second,b,{'kind':'By'})]
            for f in futures:f.result()
        saved=self.store.require('cards',self.card)
        self.assertEqual((saved['name'],saved['kind']),('Første rettelse','By'))
        self.assertEqual(self.value('/api/profiles/conflicts',session=second),[])
        a=self.state(self.admin);b=self.state(second);current=a['cards'][0]
        self.change(self.admin,a,'card.save',{**current,'name':'Forslag A'})
        result=self.change(second,b,'card.save',{**current,'name':'Forslag B'})
        self.assertTrue(self.store.require('cards',self.card)['front_revision'])
        self.assertEqual(result['state']['profile']['conflicts'],1)
        rows=self.value('/api/profiles/conflicts',session=second)
        self.assertEqual((rows[0]['base']['value'],rows[0]['saved']['value'],rows[0]['incoming']['value']),('Første rettelse','Forslag A','Forslag B'))
        self.assertTrue(self.value('/api/profiles/conflicts/acknowledge',{'id':rows[0]['id']},second)['changed'])
        self.assertEqual(self.value('/api/profiles/conflicts',session=second),[])
        self.assertEqual(self.store.require('cards',self.card)['name'],'Forslag B')

    def make_card_conflict(self):
        second=self.login('Fiktiv admin','Fiktiv-password-123');a=self.state(self.admin);b=self.state(second)
        self.change(self.admin,a,'card.save',{**a['cards'][0],'name':'Fiktiv A'})
        self.change(second,b,'card.save',{**b['cards'][0],'name':'Fiktiv B'})
        return self.value('/api/profiles/conflicts',session=self.admin)[0]

    def test_choose_earlier_conflict_runs_normal_validation_and_keeps_all_evidence(self):
        row=self.make_card_conflict()
        data={'id':row['id'],'choice':'saved','review_snapshot':row['review_snapshot']}
        self.assertTrue(self.value('/api/profiles/conflicts/resolve',data,self.admin)['ok'])
        self.assertEqual(self.store.require('cards',self.card)['name'],'Fiktiv A')
        self.assertTrue(self.store.require('cards',self.card)['front_revision'])
        evidence=self.store.require('settings',row['id'])
        self.assertTrue(evidence['resolved']);self.assertEqual(evidence['selected'],'saved')
        self.assertEqual((evidence['base']['value'],evidence['saved']['value'],evidence['incoming']['value']),('Opdigtet kort','Fiktiv A','Fiktiv B'))
        self.assertEqual(self.value('/api/profiles/conflicts',session=self.admin),[])
        with self.assertRaises(urllib.error.HTTPError):self.value('/api/profiles/conflicts/resolve',data,self.admin)

    def test_conflict_choice_does_not_overwrite_a_later_change_or_other_session(self):
        row=self.make_card_conflict();data={'id':row['id'],'choice':'saved','review_snapshot':row['review_snapshot']}
        second=self.login('Fiktiv admin','Fiktiv-password-123')
        with self.assertRaises(urllib.error.HTTPError):self.value('/api/profiles/conflicts/resolve',data,second)
        base=self.state(self.admin);self.change(self.admin,base,'card.save',{**base['cards'][0],'name':'Fiktiv nyere'})
        with self.assertRaises(urllib.error.HTTPError) as error:self.value('/api/profiles/conflicts/resolve',data,self.admin)
        self.assertEqual(error.exception.code,400)
        self.assertEqual(self.store.require('cards',self.card)['name'],'Fiktiv nyere')
        self.assertFalse(self.store.require('settings',row['id'])['resolved'])

    def test_conflict_choice_rechecks_rights_and_ack_failure_rolls_back_the_choice(self):
        row=self.make_card_conflict();editor,role,_=self.reader(['cards.view','cards.edit'])
        edit=self.value('/api/profiles/conflicts',session=editor)[0]
        self.value('/api/profiles/roles/save',{'id':role,'name':'Fiktiv rolle','permissions':['cards.view']},self.admin)
        with self.assertRaises(urllib.error.HTTPError) as error:self.value('/api/profiles/conflicts/resolve',{'id':edit['id'],'choice':'saved','review_snapshot':edit['review_snapshot']},editor)
        self.assertEqual(error.exception.code,403)
        before=list(self.store.activity());put=self.store.put
        def fail(module,value):
            if value.get('id')==row['id'] and value.get('resolved'):raise OSError('Fictional disk failure')
            return put(module,value)
        data={'id':row['id'],'choice':'saved','review_snapshot':row['review_snapshot']}
        with patch.object(self.store,'put',side_effect=fail),self.assertRaises(urllib.error.HTTPError):self.value('/api/profiles/conflicts/resolve',data,self.admin)
        self.assertEqual(self.store.require('cards',self.card)['name'],'Fiktiv B')
        self.assertEqual(self.store.activity(),before);self.assertFalse(self.store.require('settings',row['id'])['resolved'])
        self.value('/api/profiles/conflicts/resolve',data,self.admin)

    def test_account_backup_restore_has_password_preview_lease_and_keeps_territory_data(self):
        with self.request('/api/profiles/backup',session=self.admin) as response:
            backup=json.load(response);self.assertIn('attachment',response.headers['Content-Disposition'])
        self.assertEqual(backup['format'],'ltm-account-backup');self.assertNotIn('Fiktiv-password-123',json.dumps(backup))
        second=self.login('Fiktiv admin','Fiktiv-password-123')
        with self.assertRaises(urllib.error.HTTPError):self.value('/api/profiles/backup/preview',{'backup':backup,'password':'Fiktiv-forkert-password'},self.admin)
        preview=self.value('/api/profiles/backup/preview',{'backup':backup,'password':'Fiktiv-password-123'},self.admin)
        self.assertEqual((preview['users'],preview['roles']),(1,1))
        data={'snapshot':preview['snapshot'],'confirmation':'GENDAN KONTI'}
        with self.assertRaises(urllib.error.HTTPError):self.value('/api/profiles/backup/apply',data,second)
        self.value('/api/profiles/roles/save',{'name':'Fiktiv ekstra rolle','permissions':['cards.view']},self.admin)
        with self.assertRaises(urllib.error.HTTPError):self.value('/api/profiles/backup/apply',data,self.admin)
        preview=self.value('/api/profiles/backup/preview',{'backup':backup,'password':'Fiktiv-password-123'},self.admin)
        with self.assertRaises(urllib.error.HTTPError):self.value('/api/profiles/backup/apply',{'snapshot':preview['snapshot'],'confirmation':'Forkert'},self.admin)
        result=self.value('/api/profiles/backup/apply',{'snapshot':preview['snapshot'],'confirmation':'GENDAN KONTI'},self.admin)
        self.assertTrue(result['login_required'])
        for session in (self.admin,second):
            with self.assertRaises(urllib.error.HTTPError):self.state(session)
        self.admin=self.login('Fiktiv admin','Fiktiv-password-123')
        self.assertEqual(len(self.server.accounts.data['roles']),1)
        self.assertEqual(self.state(self.admin)['cards'][0]['number'],'F101')
        self.assertEqual(len(list(self.store.root.glob('accounts-before-restore-*.json'))),1)

    def test_conflict_failure_rolls_back_normal_write_and_its_activity(self):
        second=self.login('Fiktiv admin','Fiktiv-password-123');a=self.state(self.admin);b=self.state(second)
        self.change(self.admin,a,'note.save',{'id':self.note,'card_id':self.card,'text':'Første'})
        before=list(self.store.activity());original=self.store.put
        def fail(module,row):
            if row.get('entity')=='edit-conflict':raise OSError('Fictional disk failure')
            return original(module,row)
        with patch.object(self.store,'put',side_effect=fail):
            with self.assertRaises(urllib.error.HTTPError) as error:self.change(second,b,'note.save',{'id':self.note,'card_id':self.card,'text':'Anden'})
        self.assertEqual(error.exception.code,500)
        self.assertEqual(self.store.require('notes',self.note)['text'],'Første');self.assertEqual(self.store.activity(),before)
        result=self.change(second,b,'note.save',{'id':self.note,'card_id':self.card,'text':'Anden'})
        self.assertEqual(result['state']['profile']['conflicts'],1)

    def test_stale_unchanged_number_is_not_revalidated_as_a_new_number(self):
        second=self.login('Fiktiv admin','Fiktiv-password-123');a=self.state(self.admin);b=self.state(second)
        self.change(self.admin,a,'card.save',{**a['cards'][0],'number':'F102'})
        self.store.mutate('card.save',{'number':'F101','temporary':True})
        result=self.change(second,b,'card.save',{**b['cards'][0],'name':'Fiktiv samtidig rettelse'})
        saved=self.store.require('cards',self.card)
        self.assertEqual((saved['number'],saved['name']),('F102','Fiktiv samtidig rettelse'))
        self.assertEqual(result['state']['profile']['conflicts'],0)

    def test_geographic_save_preserves_an_independent_color_and_boundary(self):
        addresses=[{'id':'fictional-'+str(i),'road':'Fiktivvej','number':str(i),'postcode':'9999','lng':10+i*.001,'lat':55,'count':1} for i in (1,2)]
        self.store.mutate('geo.import',{'records':addresses,'source':'Fictional test'})
        polygon=[[10,54.99],[10.02,54.99],[10.02,55.02],[10,55.02]]
        self.store.mutate('geo.assign',{'card_id':self.card,'address_ids':['fictional-1'],'polygon':polygon,'map_color':'#123456'})
        second=self.login('Fiktiv admin','Fiktiv-password-123');a=self.state(self.admin);b=self.state(second)
        self.change(self.admin,a,'card.color',{'card_id':self.card,'map_color':'#abcdef'})
        a=self.state(self.admin);new_polygon=[[9.99,54.99],[10.02,54.99],[10.02,55.03],[9.99,55.03]]
        self.change(self.admin,a,'geo.boundary',{'card_id':self.card,'polygon':new_polygon})
        result=self.change(second,b,'geo.assign',{'card_id':self.card,'address_ids':['fictional-1','fictional-2'],'polygon':polygon,'map_color':'#123456'})
        actual=self.store.require('cards',self.card)
        self.assertEqual(actual['map_color'],'#abcdef');self.assertEqual(actual['geo_polygon'],new_polygon)
        self.assertEqual(set(actual['address_ids']),{'fictional-1','fictional-2'})
        self.assertEqual(result['state']['profile']['conflicts'],0)

    def test_snapshot_capacity_failure_cannot_commit_an_unacknowledgeable_write(self):
        state=self.state(self.admin);before=self.store.require('cards',self.card)
        self.server.profiles.bases.capacity=len(self.server.profiles.bases._items)
        with self.assertRaises(urllib.error.HTTPError):self.change(self.admin,state,'card.save',{**state['cards'][0],'name':'Må ikke gemmes'})
        self.assertEqual(self.store.require('cards',self.card),before)

    def test_account_admin_forms_merge_and_preserve_access_conflicts_without_granting_them(self):
        reader,role,user=self.reader(['cards.view'])
        second=self.login('Fiktiv admin','Fiktiv-password-123')
        a=self.value('/api/profiles/admin',session=self.admin);b=self.value('/api/profiles/admin',session=second)
        self.value('/api/profiles/roles/save',{'id':role,'name':'Nyt fiktivt rollenavn','permissions':['cards.view'],'edit_snapshot':a['edit_snapshot']},self.admin)
        self.value('/api/profiles/roles/save',{'id':role,'name':'Fiktiv rolle','permissions':['cards.view','notes.view'],'edit_snapshot':b['edit_snapshot']},second)
        self.assertEqual(self.server.accounts.data['roles'][role]['name'],'Nyt fiktivt rollenavn')
        self.assertIn('notes.view',self.server.accounts.data['roles'][role]['permissions'])
        a=self.value('/api/profiles/admin',session=self.admin);b=self.value('/api/profiles/admin',session=second)
        for session,base,rights in [(self.admin,a,['cards.view']), (second,b,['cards.view','ib.view'])]:
            self.value('/api/profiles/roles/save',{'id':role,'name':'Nyt fiktivt rollenavn','permissions':rights,'edit_snapshot':base['edit_snapshot']},session)
        self.assertEqual(self.server.accounts.data['roles'][role]['permissions'],['cards.view'])
        rows=self.value('/api/profiles/conflicts',session=self.admin)
        self.assertEqual(len(rows),1);self.assertEqual(rows[0]['module'],'roles')
        self.assertEqual(self.value('/api/profiles/conflicts',session=reader),[])
        self.value('/api/profiles/conflicts/acknowledge',{'id':rows[0]['id']},self.admin)
        self.assertEqual(self.value('/api/profiles/conflicts',session=self.admin),[])

    def test_conflicting_password_resets_never_return_credential_material(self):
        _,role,user=self.reader(['cards.view']);second=self.login('Fiktiv admin','Fiktiv-password-123')
        a=self.value('/api/profiles/admin',session=self.admin);b=self.value('/api/profiles/admin',session=second)
        for session,base,password in [(self.admin,a,'Fiktiv-password-AAA'),(second,b,'Fiktiv-password-BBB')]:
            self.value('/api/profiles/users/save',{'id':user,'name':'Fiktiv bruger','roles':[role],'password':password,'edit_snapshot':base['edit_snapshot']},session)
        rows=self.value('/api/profiles/conflicts',session=self.admin)
        self.assertEqual(rows[0]['field'],'credential')
        public=json.dumps(rows)
        private=self.server.accounts.data['users'][user]
        self.assertNotIn(private['hash'],public);self.assertNotIn(private['salt'],public)
        self.login('Fiktiv bruger','Fiktiv-password-AAA')
        with self.assertRaises(urllib.error.HTTPError):self.login('Fiktiv bruger','Fiktiv-password-BBB')
        self.value('/api/profiles/conflicts/resolve',{'id':rows[0]['id'],'choice':'incoming','review_snapshot':rows[0]['review_snapshot']},self.admin)
        self.login('Fiktiv bruger','Fiktiv-password-BBB')
        with self.assertRaises(urllib.error.HTTPError):self.login('Fiktiv bruger','Fiktiv-password-AAA')

    def test_conflict_choice_cannot_remove_the_last_administrator(self):
        second=self.login('Fiktiv admin','Fiktiv-password-123')
        a=self.value('/api/profiles/admin',session=self.admin);b=self.value('/api/profiles/admin',session=second)
        role=a['roles'][0]['id']
        for session,base,rights in [(self.admin,a,['users.manage','roles.manage','cards.view']),(second,b,['roles.manage','cards.view'])]:
            self.value('/api/profiles/roles/save',{'id':role,'name':'Administrator','permissions':rights,'edit_snapshot':base['edit_snapshot']},session)
        row=self.value('/api/profiles/conflicts',session=self.admin)[0]
        before=self.server.accounts.path.read_bytes()
        with self.assertRaises(urllib.error.HTTPError):self.value('/api/profiles/conflicts/resolve',{'id':row['id'],'choice':'incoming','review_snapshot':row['review_snapshot']},self.admin)
        self.assertEqual(self.server.accounts.path.read_bytes(),before)
        self.assertTrue(self.value('/api/profiles/admin',session=self.admin)['users'])

    def test_session_bound_bases_and_csrf_and_current_rights(self):
        reader,role,user=self.reader(['cards.view','cards.edit'])
        other=self.login('Fiktiv bruger','Fiktiv-password-456');base=self.state(reader)
        with self.assertRaises(urllib.error.HTTPError) as error:self.change(other,base,'card.save',base['cards'][0])
        self.assertEqual(error.exception.code,400)
        with self.assertRaises(urllib.error.HTTPError) as error:self.request('/api/state',session=reader,extra={'X-Distrikt-Token':self.admin['csrf']})
        self.assertEqual(error.exception.code,403)
        self.value('/api/profiles/roles/save',{'id':role,'name':'Fiktiv rolle','permissions':['cards.view']},self.admin)
        with self.assertRaises(urllib.error.HTTPError) as error:self.change(reader,base,'card.save',{**base['cards'][0],'name':'Afvist'})
        self.assertEqual(error.exception.code,403)
        self.value('/api/profiles/users/save',{'id':user,'name':'Fiktiv bruger','roles':[role],'disabled':True},self.admin)
        with self.assertRaises(urllib.error.HTTPError) as error:self.request('/api/state',session=reader)
        self.assertEqual(error.exception.code,401)

    def test_real_backup_keeps_conflicts_but_not_accounts_and_data_restore_keeps_login(self):
        before=self.state(self.admin)
        with self.request('/api/export/backup',session=self.admin) as response:payload=response.read()
        with zipfile.ZipFile(io.BytesIO(payload)) as archive:self.assertNotIn('profiles.json',archive.namelist())
        preview=self.server.restores.preview(payload)
        self.server.restores.apply(preview['token'])
        self.assertEqual(self.state(self.admin)['profile']['user'],before['profile']['user'])
        path=Path(self.temp.name)/'fictional-account-backup.json'
        export_accounts(self.server.accounts,path)
        ident=self.server.accounts.recover_admin('Fiktiv gendannelse','Fiktiv-password-789')
        self.assertIn(ident,self.server.accounts.data['users'])
        restore_accounts(self.server.accounts,path)
        self.assertNotIn(ident,self.server.accounts.data['users'])
        with self.assertRaises(urllib.error.HTTPError):self.request('/api/state',session=self.admin)
        self.admin=self.login('Fiktiv admin','Fiktiv-password-123')
        self.assertEqual(len(self.state(self.admin)['cards']),1)

    def assign_task(self,owner,before=None,**extra):
        return self.change(self.admin,self.state(self.admin),'note.save',{'id':self.note,'card_id':self.card,'text':'Fictional assigned task','assignee_id':owner,'assignee_before':before,**extra})


    def test_home_personal_task_count_heartbeat_rights_and_live_changes(self):
        """Real HTTP with fictional users; never expose colleagues' task counts."""
        from datetime import date, timedelta
        from profile_features import personal_open_task_count
        viewer, role, owner = self.reader(['notes.view', 'notes.edit', 'notes.complete'])
        admin_id = self.state(self.admin)['profile']['user']['id']
        self.assertEqual(self.value('/api/profiles/heartbeat', {}, viewer)['my_open_tasks'], 0)
        self.assign_task(owner)
        self.assertEqual(self.value('/api/profiles/heartbeat', {}, viewer)['my_open_tasks'], 1)
        self.assertEqual(self.value('/api/profiles/heartbeat', {}, self.admin)['my_open_tasks'], 0)

        other_id = self.server.accounts.save_user(self.admin['token'], 'Fiktiv kollega',
                    [role], password='Fiktiv-password-789')
        other = self.login('Fiktiv kollega', 'Fiktiv-password-789')
        self.assertEqual(self.value('/api/profiles/heartbeat', {}, other)['my_open_tasks'], 0)
        self.assertNotIn(owner, json.dumps(self.value('/api/profiles/heartbeat', {}, other)))
        self.assertNotIn(other_id, json.dumps(self.value('/api/profiles/heartbeat', {}, viewer)))

        self.change(viewer, self.state(viewer), 'note.resolve', {'id': self.note, 'resolved': True})
        self.assertEqual(self.value('/api/profiles/heartbeat', {}, viewer)['my_open_tasks'], 0)
        self.change(viewer, self.state(viewer), 'note.resolve', {'id': self.note, 'resolved': False})
        self.assertEqual(self.value('/api/profiles/heartbeat', {}, viewer)['my_open_tasks'], 1)

        # Another user's reassignment is visible on the next heartbeat.
        self.assign_task(admin_id, before=owner)
        self.assertEqual(self.value('/api/profiles/heartbeat', {}, viewer)['my_open_tasks'], 0)
        self.assertEqual(self.value('/api/profiles/heartbeat', {}, self.admin)['my_open_tasks'], 1)
        self.value('/api/profiles/roles/save', {'id': role, 'name': 'Fiktiv rolle',
                    'permissions': ['cards.view']}, self.admin)
        restricted = self.value('/api/profiles/heartbeat', {}, viewer)
        self.assertNotIn('my_open_tasks', restricted)

        now = date.today().isoformat()
        future = (date.today() + timedelta(days=7)).isoformat()
        sample = [
            {'assignee_id': owner, 'text': 'active', 'task': True, 'resolved': False},
            {'assignee_id': owner, 'text': 'closed', 'task': True, 'resolved': True},
            {'assignee_id': owner, 'text': 'ignored', 'task': True, 'ignored': True},
            {'assignee_id': owner, 'text': 'future', 'task': True, 'recurrence': {'next_due': future}},
            {'assignee_id': owner, 'text': 'due', 'task': True, 'recurrence': {'next_due': now}},
            {'assignee_id': owner, 'text': 'not a task', 'task': False},
            {'assignee_id': admin_id, 'text': 'another user', 'task': True},
            {'assignee_id': owner, 'text': 'activity', 'entity': 'activity'},
        ]
        self.assertEqual(personal_open_task_count(sample, now, owner), 2)
        self.assertEqual(personal_open_task_count(sample, now, admin_id), 1)

    def test_task_ownership_directory_and_private_self_label(self):
        session,role,user=self.reader(['cards.view','notes.view','notes.edit'])
        self.assign_task(user)
        admin=self.state(self.admin)
        self.assertTrue(all(set(u)=={'id','name'} for u in admin['task_users']))
        own=self.state(session);note=next(n for n in own['notes'] if n['id']==self.note)
        self.assertTrue(note['assigned']);self.assertTrue(note['assignee_self'])
        self.assertNotIn('assignee_id',note);self.assertNotIn('task_users',own)
        self.assertNotIn('users.manage',own['profile']['permissions'])
        self.assertEqual(own['loans'],[]);self.assertEqual(own['ib'],[])
        # Another reader may know that the task is assigned, not who owns it.
        other_id=self.server.accounts.save_user(self.admin['token'],'Fictional other',[role],password='Fictional-password-789')
        other=self.login('Fictional other','Fictional-password-789')
        state=self.state(other);other_note=next(n for n in state['notes'] if n['id']==self.note)
        self.assertTrue(other_note['assigned']);self.assertFalse(other_note['assignee_self'])
        self.assertNotIn(user,json.dumps(state));self.assertNotIn('Fiktiv bruger',json.dumps(state))

    def test_task_ownership_rejects_unauthorized_and_invalid_assignments(self):
        session,role,user=self.reader(['cards.view','notes.view','notes.edit'])
        revision=self.store.revision
        with self.assertRaises(urllib.error.HTTPError) as error:
            self.change(session,self.state(session),'note.save',{'id':self.note,'card_id':self.card,'text':'Forbidden','assignee_id':user,'assignee_before':None})
        self.assertEqual(error.exception.code,403);self.assertEqual(self.store.revision,revision)
        for owner in ['user-'+'0'*32,['invalid']]:
            with self.assertRaises(urllib.error.HTTPError) as error:self.assign_task(owner)
            self.assertEqual(error.exception.code,400)
        self.assertNotIn('assignee_id',self.store.require('notes',self.note))
        self.assertEqual(self.store.require('notes',self.note)['text'],'Opdigtet privat opgave')

    def test_task_ownership_explicit_change_cannot_overwrite_new_owner(self):
        session,role,user=self.reader(['cards.view','notes.view','notes.edit'])
        second=self.login('Fiktiv admin','Fiktiv-password-123');stale=self.state(second)
        self.assign_task(user)
        with self.assertRaises(urllib.error.HTTPError) as error:
            self.change(second,stale,'note.save',{'id':self.note,'card_id':self.card,'text':'Stale owner change','assignee_id':self.server.accounts.authorize(self.admin['token'],'users.manage'),'assignee_before':None})
        self.assertEqual(error.exception.code,400)
        self.assertEqual(self.store.require('notes',self.note)['assignee_id'],user)
        # Ordinary note edits omit ownership and preserve the current owner.
        self.change(session,self.state(session),'note.save',{'id':self.note,'card_id':self.card,'text':'Edited by assigned reader'})
        self.change(second,self.state(second),'note.save',{'id':self.note,'card_id':self.card,'text':'Ordinary edit'})
        self.assertEqual(self.store.require('notes',self.note)['assignee_id'],user)

    def test_task_ownership_disabled_account_and_clear(self):
        session,role,user=self.reader(['cards.view','notes.view','notes.edit'])
        self.assign_task(user)
        self.server.accounts.save_user(self.admin['token'],'Fiktiv bruger',[role],ident=user,disabled=True)
        self.assertNotIn(user,[u['id'] for u in self.state(self.admin)['task_users']])
        self.change(self.admin,self.state(self.admin),'note.save',{'id':self.note,'card_id':self.card,'text':'Retains inactive owner'})
        self.assign_task(None,before=user)
        with self.assertRaises(urllib.error.HTTPError) as error:self.assign_task(user)
        self.assertEqual(error.exception.code,400)
        note=next(n for n in self.state(self.admin)['notes'] if n['id']==self.note)
        self.assertFalse(note['assigned']);self.assertIsNone(note['assignee_id'])

    def test_task_ownership_followup_is_unique_and_completion_keeps_assignment(self):
        session,role,user=self.reader(['cards.view','notes.view','notes.edit','notes.complete'])
        key=json.dumps(['checks',self.card,'area'])
        self.assign_task(user,followup_key=key,recurrence={'frequency':'weekly','weekday':__import__('datetime').date.today().weekday()})
        before=len(self.store.state()['notes'])
        with self.assertRaises(urllib.error.HTTPError) as error:
            self.change(self.admin,self.state(self.admin),'note.save',{'text':'Duplicate follow-up','followup_key':key})
        self.assertEqual(error.exception.code,400);self.assertEqual(len(self.store.state()['notes']),before)
        note=self.store.require('notes',self.note)
        self.change(session,self.state(session),'note.complete',{'id':self.note,'due':note['recurrence']['next_due']})
        note=self.store.require('notes',self.note)
        self.assertEqual(note['assignee_id'],user);self.assertEqual(note['followup_key'],key)
        self.assertEqual(len(note['task_history']),1)
        self.assertTrue(self.store.require('cards',self.card)['temporary'])
        # No account identity escapes through a note edit-base response.
        base=self.server.profiles.workspace.begin_edit(session['token'],'notes',self.note)
        self.assertNotIn(user,json.dumps(base))

    def test_task_reply_uses_authenticated_users_and_requires_task_edit_to_delete(self):
        editor,role,user=self.reader(['cards.view','notes.view','notes.complete','notes.reply_delete'])
        self.assign_task(user)
        def task(session):
            return next(n for n in self.state(session)['notes'] if n['id']==self.note)
        old_target=task(editor)['reply_target']
        self.assign_task(None,before=user)
        with self.assertRaises(urllib.error.HTTPError) as stale:
            self.change(editor,self.state(editor),'note.resolve',{'id':self.note,'resolved':True,
                'reply':'Forkert modtager','reply_target':old_target})
        self.assertEqual(stale.exception.code,400)
        self.assertFalse(task(editor)['resolved'])
        self.assign_task(user)
        self.change(editor,self.state(editor),'note.resolve',{
            'id':self.note,'resolved':True,'reply':'Fiktivt svar','reply_target':task(editor)['reply_target'],
            '_task_actor_name':'Forkert afsender','_task_actor_id':'fake'})
        entry=task(self.admin)['task_history'][0]
        self.assertEqual(entry['author'],'Fiktiv bruger')
        self.assertEqual(entry['recipient'],'Fiktiv admin')
        self.assertTrue(entry['recipient_self'])
        self.assertNotIn('recipient_id',entry)
        self.assertNotIn('recipient_self',task(editor)['task_history'][0])
        self.server.accounts.save_role(self.admin['token'],'Fiktiv rolle',['cards.view','notes.view'],ident=role)
        with self.assertRaises(urllib.error.HTTPError) as error:
            self.change(editor,self.state(editor),'note.reply.delete',{'id':self.note,'entry_id':entry['id']})
        self.assertEqual(error.exception.code,403)
        self.change(self.admin,self.state(self.admin),'note.reply.delete',{'id':self.note,'entry_id':entry['id']})
        self.assertTrue(task(self.admin)['resolved'])
        self.assertNotIn('reply',task(self.admin)['task_history'][0])

    def test_task_reply_unread_notification_can_only_be_read_by_recipient(self):
        editor,role,user=self.reader(['notes.view','notes.complete'])
        self.assign_task(user)
        def task(session):
            return next(n for n in self.state(session)['notes'] if n['id']==self.note)
        self.change(editor,self.state(editor),'note.resolve',{
            'id':self.note,'resolved':True,'reply':'Fiktivt svar til opgavefordeleren',
            'reply_target':task(editor)['reply_target']})
        history=task(self.admin)['task_history']
        entry=history[0]
        self.assertTrue(entry['recipient_self'])
        self.assertFalse(entry['read'])
        self.assertNotIn('read_at',entry)
        self.assertNotIn('read',task(editor)['task_history'][0])
        self.assertNotIn('read_at',task(editor)['task_history'][0])
        with self.assertRaises(urllib.error.HTTPError) as forbidden:
            self.change(editor,self.state(editor),'note.reply.read',{
                'id':self.note,'entry_id':entry['id'],
                '_task_actor_id':self.state(self.admin)['profile']['user']['id']})
        self.assertEqual(forbidden.exception.code,403)
        self.assertNotIn('read_at',self.store.require('notes',self.note)['task_history'][0])
        self.change(self.admin,self.state(self.admin),'note.reply.read',{
            'id':self.note,'entry_id':entry['id'],'_task_actor_id':'forged'})
        self.assertTrue(task(self.admin)['task_history'][0]['read'])
        self.assertIn('read_at',self.store.require('notes',self.note)['task_history'][0])
        self.assertTrue(task(self.login('Fiktiv admin','Fiktiv-password-123'))['task_history'][0]['read'])
        # Repeated marking is harmless and cannot revive the notification.
        self.change(self.admin,self.state(self.admin),'note.reply.read',{'id':self.note,'entry_id':entry['id']})
        self.assertTrue(task(self.admin)['task_history'][0]['read'])
        with self.assertRaises(urllib.error.HTTPError) as missing:
            self.change(self.admin,self.state(self.admin),'note.reply.read',{'id':self.note,'entry_id':'missing'})
        self.assertEqual(missing.exception.code,400)

    def test_task_ownership_directory_requires_note_access(self):
        session,role,user=self.reader(['users.manage'])
        state=self.state(session)
        self.assertNotIn('task_users',state);self.assertEqual(state['notes'],[])


    def test_task_ownership_undo_rechecks_account_management(self):
        session,role,user=self.reader(['cards.view','notes.view','notes.edit'])
        admin_id=self.server.accounts.authorize(self.admin['token'],'users.manage')
        roles=self.server.accounts.data['users'][admin_id]['roles']
        self.server.accounts.save_user(self.admin['token'],'Fiktiv bruger',roles,ident=user)
        self.assign_task(user)
        self.server.accounts.save_user(session['token'],'Fiktiv admin',[role],ident=admin_id)
        with self.assertRaises(urllib.error.HTTPError) as error:
            self.change(self.admin,self.state(self.admin),'workflow.undo',{})
        self.assertEqual(error.exception.code,403)
        self.assertEqual(self.store.require('notes',self.note)['assignee_id'],user)


    def test_task_ownership_text_conflict_choice_retains_private_assignment(self):
        session,role,user=self.reader(['cards.view','notes.view','notes.edit'])
        self.assign_task(user)
        a=self.state(self.admin);b=self.state(session)
        for who,base,text in [(self.admin,a,'Fictional text A'),(session,b,'Fictional text B')]:
            self.change(who,base,'note.save',{'id':self.note,'card_id':self.card,'text':text})
        rows=self.value('/api/profiles/conflicts',session=session)
        row=next(r for r in rows if r['module']=='notes' and r['field']=='text')
        self.assertNotIn('assignee_id',json.dumps(rows))
        self.value('/api/profiles/conflicts/resolve',{'id':row['id'],'choice':'saved','review_snapshot':row['review_snapshot']},session)
        note=self.store.require('notes',self.note)
        self.assertEqual(note['text'],'Fictional text A');self.assertEqual(note['assignee_id'],user)


    def test_redistribution_profiles_preserve_history_and_hide_new_membership_metadata(self):
        from test_geography import address
        area=self.store.mutate('area.save',{'name':'Fictional area'})['id']
        rows=[address('move'+str(i),str(i+1),lng=10+i*.001) for i in range(6)]
        self.store.mutate('geo.import',{'records':rows,'source':'Fictional','label':'Fictional local test'})
        self.store.mutate('geo.assign',{'card_id':self.card,'address_ids':[r['id'] for r in rows[:4]]})
        target=self.store.mutate('geo.assign',{'number':'F102','address_ids':[r['id'] for r in rows[4:]]})['id']
        for ident,day in [(self.card,'2026-03-02'),(target,'2026-01-02')]:
            self.store.mutate('card.save',{**self.store.require('cards',ident),'area_id':area})
            self.store.mutate('completion.record',{'card_id':ident,'date':day})
        data={'mode':'transfer','ids':[self.card,target],'address_ids':[rows[0]['id']],'number':'F102'}
        p=self.change(self.admin,self.state(self.admin),'card.restructure.preview',data)['result']
        self.change(self.admin,self.state(self.admin),'card.restructure.apply',{**data,'expected':p['expected'],'confirm':'ÆNDR KORT'})
        reader,role,user=self.reader(['cards.view'])
        state=self.state(reader);card=next(c for c in state['cards'] if c['id']==target)
        self.assertEqual(card['planning_date'],'2026-03-02');self.assertEqual(card['last_completed'],'2026-01-02')
        self.assertNotIn('membership',card['planning_reference']);self.assertEqual(state['completions'],[])
        before=self.store.revision
        with self.assertRaises(urllib.error.HTTPError) as error:self.change(reader,state,'card.restructure.preview',data)
        self.assertEqual(error.exception.code,403);self.assertEqual(self.store.revision,before)


class ProfileActivationTests(unittest.TestCase):
    def test_existing_lan_login_must_authorize_activation_and_data_is_unchanged(self):
        with tempfile.TemporaryDirectory() as root:
            store=Store(root);store.mutate('card.save',{'number':'F201','temporary':True})
            server=Server(('127.0.0.1',0),store,access_host='127.0.0.1',password='Fiktiv-old-password')
            thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
            def request(path,data,cookie=''):
                return urllib.request.urlopen(urllib.request.Request(server.origin+path,data=json.dumps(data).encode(),headers={'Content-Type':'application/json','Origin':server.origin,'Cookie':cookie,'X-Distrikt-Token':server.token}),timeout=10)
            try:
                data={'name':'Fiktiv ejer','password':'Fiktiv-new-password','confirmation':'AKTIVÉR PROFILER'}
                with self.assertRaises(urllib.error.HTTPError):request('/api/profiles/activate',data)
                with request('/api/login',{'password':'Fiktiv-old-password'}) as response:cookie=response.headers['Set-Cookie'].split(';')[0]
                with urllib.request.urlopen(urllib.request.Request(server.origin+'/api/connections/drive',headers={'Origin':server.origin,'Cookie':cookie,'X-Distrikt-Token':server.token}),timeout=10) as response:
                    self.assertEqual(set(json.load(response)),{'connected','account'})
                with request('/api/profiles/activate',data,cookie) as response:self.assertTrue(json.load(response)['ok'])
                self.assertEqual(store.all('cards')[0]['number'],'F201')
                with self.assertRaises(urllib.error.HTTPError):request('/api/login',{'password':'Fiktiv-old-password'})
                # A run.json stop secret must not bypass profile login on LAN/HA.
                with self.assertRaises(urllib.error.HTTPError) as error:request('/api/shutdown',{})
                self.assertEqual(error.exception.code,401)
                with request('/api/login',{'name':'Fiktiv ejer','password':'Fiktiv-new-password'}) as response:self.assertTrue(json.load(response)['ok'])
            finally:server.shutdown();server.server_close();thread.join();store.close()



if __name__=='__main__':unittest.main()
