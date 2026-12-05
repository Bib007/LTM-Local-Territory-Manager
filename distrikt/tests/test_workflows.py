"""Local user workflows, independent print settings and atomic new-person issue."""
import sys
import tempfile
import unittest
from datetime import date,timedelta
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'app'))
from store import Store,MODULES

class WorkflowTests(unittest.TestCase):
    def setUp(self):self.tmp=tempfile.TemporaryDirectory();self.s=Store(self.tmp.name)
    def tearDown(self):self.s.close();self.tmp.cleanup()
    def card(self):return self.s.mutate('card.save',{'number':'120','temporary':True})['id']
    def profile(self,side='front'):
        return {'orientation':'landscape' if side=='front' else 'portrait','paper':'cut','mode':'data','width':146 if side=='front' else 94,'height':94 if side=='front' else 146,'x':1.5,'y':-2}
    def test_scheduled_tasks_handle_short_months_and_finish_fixed_dates(self):
        from unittest.mock import patch
        class LocalDate(date):
            @classmethod
            def today(cls):return cls(2028,2,29)

        with patch('workflow_store.date',LocalDate):
            def task(**rule):
                return self.s.mutate('note.save',{'text':'Fiktiv opgave','recurrence':rule})['id']

            monthly=task(frequency='monthly',day=31)
            self.assertEqual(self.s.get('notes',monthly)['recurrence']['next_due'],'2028-02-29')
            self.s.mutate('note.complete',{'id':monthly,'due':'2028-02-29'})
            self.assertEqual(self.s.get('notes',monthly)['recurrence']['next_due'],'2028-03-31')
            self.assertEqual(self.s.get('notes',task(frequency='first'))['recurrence']['next_due'],'2028-03-01')
            self.assertEqual(self.s.get('notes',task(frequency='last'))['recurrence']['next_due'],'2028-02-29')

            fixed=task(frequency='dates',dates=['2028-02-29','2028-02-29'])
            self.s.mutate('note.complete',{'id':fixed,'due':'2028-02-29'})
            done=self.s.get('notes',fixed)
            self.assertTrue(done['resolved'])
            self.assertNotIn('recurrence',done)
            self.assertEqual(len(done['task_history']),1)
            with self.assertRaises(ValueError):
                self.s.mutate('note.complete',{'id':fixed,'due':'2028-02-29'})

    def test_desk_plan_moves_assignment_and_only_one_substitute_can_accept(self):
        from types import SimpleNamespace
        from desk_schedule import cover_view,view,write

        admin={'id':'admin','permissions':{'settings.manage'}}
        desk={'id':'desk','permissions':{'loans.issue','loans.return'}}
        substitute={'id':'substitute','permissions':set()}
        other={**desk,'id':'other'}
        people=[admin,desk,substitute,other]
        accounts=SimpleNamespace(data={'users':{p['id']:{**p,'name':p['id'].capitalize()} for p in people}},
                                 _permissions=lambda data,user:user['permissions'])
        self.assertIsNone(view(self.s,accounts,desk))
        self.assertEqual(view(self.s,accounts,admin)['enabled'],False)
        def change(actor,action,**fields):
            return write(self.s,accounts,actor,{'action':action,'revision':view(self.s,accounts,actor)['revision'],**fields})

        today=date.today()
        original=today.isoformat()
        moved=(today+timedelta(days=1)).isoformat()
        change(admin,'toggle',enabled=True)
        change(admin,'weekdays',days=[today.weekday()])
        self.assertEqual(view(self.s,accounts,desk)['rows'][0]['date'],original)
        with self.assertRaises(PermissionError):
            change(desk,'assign',key=original,assignee='desk')
        editor={**desk,'permissions':desk['permissions']|{'desk_schedule.edit'}}
        change(editor,'assign',key=original,assignee='desk')
        change(admin,'exception',original=original,moved=moved)
        self.assertEqual(view(self.s,accounts,desk)['rows'][0]['date'],moved)
        self.assertIsNone(view(self.s,accounts,substitute))
        self.assertEqual(cover_view(self.s,accounts,substitute)['rows'],[])
        change(desk,'request',key=original)
        waiting=cover_view(self.s,accounts,substitute)
        offer=waiting['rows'][0]
        self.assertEqual((offer['date'],offer['name']),(moved,'Desk'))
        self.assertTrue(offer['can_accept'])
        self.assertNotIn('assignee',offer)
        self.assertFalse(cover_view(self.s,accounts,desk)['rows'][0]['can_accept'])
        receipt=write(self.s,accounts,substitute,{'action':'accept','key':original,'revision':waiting['revision']})
        self.assertTrue(receipt['cover']['rows'][0]['can_request'])
        self.assertNotIn('enabled',receipt)
        with self.assertRaises(ValueError):
            write(self.s,accounts,other,{'action':'accept','key':original,'revision':waiting['revision']})
        self.assertEqual(view(self.s,accounts,desk)['rows'][0]['name'],'Substitute')
        self.assertEqual(cover_view(self.s,accounts,other)['rows'],[])
        change(admin,'toggle',enabled=False)
        self.assertIsNone(view(self.s,accounts,desk))

    def test_print_profiles_are_independent_persistent_and_keep_private_records(self):
        c=self.card();l=self.s.mutate('loan.issue',{'card_id':c,'publisher_name':'Fiktiv person','initial':True,'date':date.today().isoformat()})['id']
        self.s.mutate('ib.save',{'card_id':c,'road':'Eksempelvej','number':'1','date':date.today().isoformat()})
        before={m:self.s.all(m) for m in ['cards','publishers','loans','ib']}
        for side in ['front','back']:self.s.mutate('print.profile.save',{'side':side,'profile':self.profile(side)})
        self.s.close();self.s=Store(self.tmp.name)
        self.assertEqual(self.s.get('settings','config')['print_profiles']['front']['width'],146)
        self.assertEqual(self.s.get('settings','config')['print_profiles']['back']['width'],94)
        self.assertEqual({m:self.s.all(m) for m in before},before)
        self.assertEqual(self.s.active_loan(c)['id'],l)
        self.assertEqual(len(list(Path(self.tmp.name).glob('*.sqlite3'))),len(MODULES))
    def test_invalid_profile_rolls_back_and_cannot_inject_print_css(self):
        cfg=self.s.get('settings','config')
        for key,value in [('width',float('nan')),('height',400),('x','0; color:red'),('paper','external'),('orientation','portrait')]:
            profile=self.profile();profile[key]=value
            with self.assertRaises(ValueError):self.s.mutate('print.profile.save',{'side':'front','profile':profile})
            self.assertEqual(self.s.get('settings','config'),cfg)
    def test_settings_changes_preserve_saved_profiles(self):
        self.s.mutate('print.profile.save',{'side':'front','profile':self.profile()})
        self.s.mutate('settings.save',{'folder_minimum':10,'rural_minimum':2,'rural_mode':'manual','congregation':'Test'})
        self.assertEqual(self.s.get('settings','config')['print_profiles']['front']['x'],1.5)
    def test_known_completion_changes_no_placement_and_keeps_latest_when_backdated(self):
        c=self.card();self.s.mutate('folder.set',{'ids':[c],'in_folder':True})
        day=date.today().isoformat();self.s.mutate('completion.record',{'card_id':c,'date':day})
        self.s.mutate('completion.record',{'card_id':c,'date':'2000-01-01'})
        self.assertEqual(self.s.get('cards',c)['last_completed'],day);self.assertTrue(self.s.get('cards',c)['in_folder'])
        self.assertEqual(len(self.s.all('completions')),2);self.assertEqual(self.s.all('loans'),[])
        with self.assertRaises(ValueError):self.s.mutate('completion.record',{'card_id':c,'date':day})
    def test_active_card_uses_loan_completion_instead_of_unrelated_manual_event(self):
        c=self.card();self.s.mutate('loan.issue',{'card_id':c,'publisher_name':'Testperson','initial':True,'date':date.today().isoformat()})
        with self.assertRaises(ValueError):self.s.mutate('completion.record',{'card_id':c,'date':date.today().isoformat()})
        self.assertEqual(self.s.all('completions'),[])
    def test_geographic_card_rejects_manual_list_drift_but_keeps_metadata_editable(self):
        from test_geography import address
        self.s.mutate('geo.import',{'records':[address('a1'),address('a2','3')],'source':'Test','label':'Fiktive adresser'})
        c=self.s.mutate('geo.assign',{'number':'120','address_ids':['a1']})['id']
        before=self.s.get('cards',c)
        edited=dict(before,addresses=[dict(before['addresses'][0],count=12)])
        with self.assertRaises(ValueError):self.s.mutate('card.save',edited)
        self.assertEqual(self.s.get('cards',c),before)
        self.s.mutate('card.save',dict(before,name='Ny lokal beskrivelse'))
        self.assertEqual(self.s.get('cards',c)['address_ids'],['a1'])
        self.s.mutate('geo.assign',{'card_id':c,'address_ids':['a1','a2']})
        self.assertEqual(self.s.get('cards',c)['addresses'][0]['count'],2)
        self.assertEqual(self.s.geo_state()['status']['a2']['card_id'],c)

    def test_ktm_tuesday_validation_and_historical_notes(self):
        # All identifiers and note contents are synthetic; no personal data is used.
        created=self.s.mutate('visit.save',{'date':'2026-10-06','note':'Fiktiv arkivbemærkning'})['id']
        self.assertEqual(self.s.get('visits',created)['note'],'Fiktiv arkivbemærkning')
        self.s.mutate('visit.save',{'id':created,'date':'2026-10-13'})
        self.assertEqual(self.s.get('visits',created),{'id':created,'date':'2026-10-13','note':'Fiktiv arkivbemærkning'})
        self.assertEqual(self.s.mutate('visit.save',{'date':'2026-10-13'})['id'] is not None,True)
        with self.assertRaisesRegex(ValueError,'Vælg tirsdagen i KTM-ugen'):
            self.s.mutate('visit.save',{'date':'2026-10-07'})
        with self.assertRaisesRegex(ValueError,'Vælg tirsdagen i KTM-ugen'):
            self.s.mutate('visit.save',{'id':created,'date':'2026-10-08'})
        with self.assertRaises(ValueError):
            self.s.mutate('visit.save',{'date':'2026-02-30'})
        with self.assertRaises(ValueError):
            self.s.mutate('visit.save',{'date':'2099-01-01'})
        with self.s.transaction():
            self.s.put('visits',{'id':'historic','date':'2026-09-10','note':'Bevaret gammel tekst'})
        self.s.mutate('visit.save',{'id':'historic','date':'2026-09-10'})
        self.assertEqual(self.s.get('visits','historic')['note'],'Bevaret gammel tekst')
        with self.assertRaisesRegex(ValueError,'Vælg tirsdagen i KTM-ugen'):
            self.s.mutate('visit.save',{'id':'historic','date':'2026-09-11'})
        self.s.close();self.s=Store(self.tmp.name)
        self.assertEqual(self.s.get('visits',created)['note'],'Fiktiv arkivbemærkning')
        self.assertEqual(self.s.get('visits','historic')['date'],'2026-09-10')
        self.assertEqual(self.s.get('visits','historic')['note'],'Bevaret gammel tekst')

    def test_person_and_issue_commit_together_and_name_reuses_existing(self):
        c=self.card();future=(date.today()+timedelta(days=1)).isoformat()
        with self.assertRaises(ValueError):self.s.mutate('loan.issue',{'card_id':c,'publisher_name':'Skal rulles tilbage','initial':True,'date':future})
        self.assertEqual(self.s.all('publishers'),[]);self.assertEqual(self.s.all('loans'),[])
        pid=self.s.mutate('publisher.save',{'name':'Testperson'})['id']
        l=self.s.mutate('loan.issue',{'card_id':c,'publisher_name':'  TESTPERSON  ','initial':True,'date':date.today().isoformat()})['id']
        self.assertEqual(self.s.get('loans',l)['publisher_id'],pid);self.assertEqual(len(self.s.all('publishers')),1)

if __name__=='__main__':unittest.main()
