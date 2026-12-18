"""Synthetic handoff only. Direct fixture handoff is not a D21 transport."""
import os
from pathlib import Path
import sys
import tempfile
import unittest

from test_portal_e69_proposal_transport import ProposalFixture, OP
from test_portal_content_encryption import Client
from uuid import uuid4


class DesktopHandoffTests(unittest.TestCase):
    def test_encrypted_submission_then_separate_desktop_administrator(self):
        app=str(Path(__file__).resolve().parents[2]/'distrikt'/'app')
        sys.path.insert(0,app)
        self.addCleanup(sys.path.remove,app)
        from portal_publisher_review import review, FIXTURE_SCHEMA, receive_fixture
        from profile_accounts import ProfileAccounts
        from store import Store
        f=ProposalFixture()
        self.addCleanup(f.close)
        client=Client(f).login()
        receipt=client.send(OP,dict(name='TEST-Ada',reason='TEST-Reason',idempotency_key=str(uuid4())))
        self.assertEqual(receipt['status'],'pending_desktop')
        row=f.db.execute("""SELECT proposal_id,group_id,group_revision,name,reason,epoch_id,actor_account_id,auth_revision
                            FROM e69_publisher_proposals WHERE proposal_id=?""",
                         (receipt['proposal_id'],)).fetchone()
        with tempfile.TemporaryDirectory() as root:
            accounts=ProfileAccounts(root)
            accounts.bootstrap('TEST-Admin','Fiktiv-password-123')
            token=accounts.login('TEST-Admin','Fiktiv-password-123','fixture')
            store=Store(root)
            try:
                store.db.executescript(FIXTURE_SCHEMA)
                with store.transaction():
                    store._mutate('portal.setup.enable',{})
                    store.db.execute("INSERT INTO e69_test_groups VALUES (?,1,'TEST-A')",(f.g,))
                    store.db.execute("INSERT INTO e69_test_authority VALUES (?,?,1,?,'group_assistant')",(f.e,f.a,f.g))
                proposal=dict(zip(('proposal_id','group_id','group_revision','name','reason','epoch_id',
                                   'actor_account_id','auth_revision'),row))
                self.assertTrue(receive_fixture(store,proposal)['received'])
                view=review(store,accounts,token,receipt['proposal_id'])
                self.assertEqual(view['reason'],'TEST-Reason')
                self.assertFalse(view['duplicate'])
                self.assertEqual(store.all('publishers'),[])
                result=review(store,accounts,token,receipt['proposal_id'],decision='create',expected=view['version'])
                saved=store.require('publishers',result['publisher_id'])
                self.assertEqual((saved['name'],saved['group']),('TEST-Ada','TEST-A'))
                self.assertNotIn('TEST-Reason',str(saved))
                self.assertEqual(len(accounts.data['users']),1)
            finally:
                store.close()

    @unittest.skipUnless(os.environ.get('PORTAL_SHELL_BROWSER')=='1','Chromium fixture')
    def test_browser_duplicate_choices_in_temporary_desktop(self):
        from playwright.sync_api import sync_playwright
        from unittest.mock import patch
        app=Path(__file__).resolve().parents[2]/'distrikt'/'app'
        with patch.object(sys,'path',[str(app),*sys.path]):
            from portal_publisher_review import review, FIXTURE_SCHEMA, receive_fixture
            from profile_accounts import ProfileAccounts
            from store import Store
            with tempfile.TemporaryDirectory() as root, sync_playwright() as pw:
                accounts=ProfileAccounts(root)
                accounts.bootstrap('TEST-Admin','Fiktiv-password-123')
                token=accounts.login('TEST-Admin','Fiktiv-password-123','fixture')
                store=Store(root)
                browser=pw.chromium.launch()
                try:
                    store.db.executescript(FIXTURE_SCHEMA)
                    group,epoch,actor=str(uuid4()),str(uuid4()),str(uuid4())
                    with store.transaction():
                        store._mutate('portal.setup.enable',{})
                        store.db.execute("INSERT INTO e69_test_groups VALUES (?,1,'TEST-A')",(group,))
                        store.db.execute("INSERT INTO e69_test_authority VALUES (?,?,1,?,'group_overseer')",(epoch,actor,group))
                    store.mutate('publisher.save',dict(name='TEST-Ada',group='TEST-A'))
                    for language in ('da','en'):
                        pid=str(uuid4())
                        receive_fixture(store,dict(proposal_id=pid,group_id=group,group_revision=1,
                            actor_account_id=actor,auth_revision=1,epoch_id=epoch,
                            name='TEST-Ada',reason='TEST-<img src=x>'))
                        view=review(store,accounts,token,pid)
                        page=browser.new_page(viewport={'width':320,'height':660})
                        page.set_default_timeout(4000)
                        page.set_content('<main></main>')
                        page.add_script_tag(path=str(app/'portal-publisher-review.js'))
                        page.expose_function('decide',lambda data:review(store,accounts,token,pid,**data))
                        page.evaluate("([v,l])=>{window.dispose=mountPublisherReview(document.querySelector('main'),v,decide,l)}",[view,language])
                        self.assertTrue(page.get_by_role('alert').is_visible())
                        self.assertEqual(page.locator('img').count(),0)
                        if language=='da':
                            page.get_by_role('button',name='Vælg eksisterende',exact=False).click()
                            page.get_by_text('Afgørelsen er gemt.').wait_for()
                            self.assertEqual(len(store.all('publishers')),1)
                        else:
                            create=page.get_by_role('button',name='Create new person')
                            self.assertTrue(create.is_disabled())
                            page.get_by_label('Unique name').fill('TEST-Ada M')
                            create.click()
                            page.get_by_text('Decision saved.').wait_for()
                            self.assertEqual(len(store.all('publishers')),2)
                        self.assertNotIn('TEST-Ada',page.locator('main').inner_text())
                        page.evaluate('()=>dispose()')
                        page.close()
                finally:
                    browser.close()
                    store.close()
