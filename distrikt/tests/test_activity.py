"""Synthetic audit capture, permissions and immutable legacy rows."""
import sys
import tempfile
import unittest
from datetime import date, timedelta
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'app'))
from store import Store
from activity import project

class ActivityTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.store = Store(self.tmp.name)
        self.card = self.store.mutate('card.save', {'number': 'FIK-27'})['id']
        self.person = self.store.mutate('publisher.save', {'name': 'Fiktiv Person'})['id']

    def tearDown(self):
        self.store.close()
        self.tmp.cleanup()

    def day(self, days):
        return (date.today() - timedelta(days=days)).isoformat()

    def test_grid_add_edit_preserves_snapshots_and_filters(self):
        loan = self.store.mutate('history.grid.add', {'revision':self.store.revision,
            'card_id':self.card,'publisher_id':self.person,'assigned':self.day(30)})['id']
        old = self.store.activity()[0]
        self.assertEqual(old['action'], 'history.grid.add')
        self.assertEqual(old['result_status'],'recorded')
        entry = next(r for r in old['details'] if r['module']=='loans')
        self.assertEqual(entry['id'],loan)
        self.assertEqual(entry['card_number'],'FIK-27')
        self.assertEqual(entry['publisher_name'],'Fiktiv Person')
        self.store.mutate('history.grid.edit', {'revision':self.store.revision,
            'id':loan,'field':'returned','date':self.day(5)})
        new = self.store.activity()[0]
        row = next(r for r in new['details'] if r['module']=='loans')
        self.assertIn({'field':'returned','before':None,'after':self.day(5)},row['changes'])
        self.assertEqual(self.store.get('notes',old['id']),old)
        limited = project(new, {'activity.view','cards.view','loans.view'})
        self.assertNotIn('publisher_name', next(r for r in limited['details'] if r['module']=='loans'))
        self.assertEqual(project(new, {'activity.view'})['details'],[])
        self.assertEqual(self.store.get('notes',new['id']),new)

    def test_legacy_record_unchanged(self):
        legacy = {'action':'loan.finish','cards':['FIK-27'],'assignments':[
            {'card':'FIK-27','publisher':'Fiktiv Person','position':'Kort i kassen'}]}
        masked = project(legacy, {'activity.view','cards.view','loans.view'})
        self.assertNotIn('publisher',masked['assignments'][0])
        self.assertEqual(legacy['assignments'][0]['publisher'],'Fiktiv Person')
        self.assertNotIn('details',masked)

    def test_issue_return_positions_and_no_completion(self):
        loan = self.store.mutate('loan.issue',{'card_id':self.card,'publisher_id':self.person,
            'date':self.day(10),'initial':True})['id']
        issued = next(r for r in self.store.activity()[0]['details'] if r['module']=='loans')
        self.assertEqual(issued['position_after'],'issued')
        self.store.mutate('loan.finish',{'id':loan,'date':self.day(1),'complete':False})
        event = self.store.activity()[0]
        returned = next(r for r in event['details'] if r['module']=='loans')
        self.assertEqual((returned['position_before'],returned['position_after']),('issued','box'))
        self.assertFalse(self.store.all('completions'))

    def test_completed_and_retained_has_distinct_completion_and_placement(self):
        loan = self.store.mutate('loan.issue',{'card_id':self.card,'publisher_id':self.person,
            'date':self.day(10),'initial':True})['id']
        self.store.mutate('loan.finish',{'id':loan,'date':self.day(1),'complete':True,'retain':True})
        event = self.store.activity()[0]
        assignment = next(r for r in event['details'] if r['module']=='loans')
        completion = next(r for r in event['details'] if r['module']=='completions')
        self.assertEqual((assignment['position_before'],assignment['position_after']),('issued','issued'))
        self.assertEqual(completion['id'],self.store.all('completions')[0]['id'])
        self.assertIsNone(self.store.get('loans',loan)['returned'])

    def test_protected_values_and_rights(self):
        self.store.mutate('ib.save',{'card_id':self.card,'road':'PRIVATE_TEST_ROAD',
            'number':'PRIVATE_TEST_NUMBER','date':self.day(8)})
        event = self.store.activity()[0]
        self.assertNotIn('PRIVATE_TEST',str(event))
        self.assertTrue(any(row['module']=='ib' for row in event['details']))
        projected = project(event,{'activity.view','cards.view'})
        self.assertFalse(any(row['module']=='ib' for row in projected['details']))
        self.assertFalse(any(c['field']=='back_revision' for row in projected['details'] for c in row['changes']))
        note = self.store.mutate('note.save',{'text':'PRIVATE_TEST_TASK','task':True})['id']
        self.store.mutate('note.resolve',{'id':note,'resolved':True})
        self.assertNotIn('PRIVATE_TEST',str(self.store.activity()))
        event = self.store.activity()[0]
        self.assertTrue(any(row['module']=='notes' for row in event['details']))
        self.assertFalse(any(row['module']=='notes' for row in project(event,{'activity.view'})['details']))

    def test_deletion_and_backup_roundtrip_preserve_event(self):
        from portable import snapshot, Restores
        person = self.store.require('publishers', self.person)
        expected = {key: person.get(key, False if key == 'pioneer' else '')
                    for key in ('name', 'group', 'group_role', 'pioneer')}
        expected['aliases'] = person.get('aliases', [])
        self.store.mutate('delete', {'module':'publishers', 'id':self.person,
            'confirmation':'SLET FORKYNDER', 'expected':expected})
        event = self.store.activity()[0]
        row = next(r for r in event['details'] if r['module']=='publishers')
        self.assertEqual((row['operation'],row['id']),('deleted',self.person))
        data = snapshot(self.store,'1.16.0-beta.2')
        restore = Restores(self.store,'1.16.0-beta.2')
        preview = restore.preview(data)
        restore.apply(preview['token'])
        self.assertEqual(self.store.get('notes',event['id']),event)

    def test_multi_issue_return_and_failed_write_are_exact(self):
        second = self.store.mutate('card.save', {'number': 'FIK-28'})['id']
        base = {'card_id': self.card, 'additional_card_ids': [second],
                'publisher_id': self.person, 'date': self.day(10), 'from_box': True}
        before = self.store.activity()
        with self.assertRaises(ValueError):
            self.store.mutate('loan.issue', {**base, 'additional_card_ids': ['missing']})
        self.assertEqual(self.store.activity(), before)
        self.assertFalse(self.store.all('loans'))
        result = self.store.mutate('loan.issue', base)
        issued = self.store.activity()[0]
        self.assertEqual({row['id'] for row in issued['details'] if row['module']=='loans'},
                         set(result['ids']))
        self.assertEqual({entry['card'] for entry in issued['assignments']}, {'FIK-27','FIK-28'})
        self.store.mutate('loan.finish', {'id': result['ids'][0], 'date':self.day(1),
                                          'complete':True, 'retain':False})
        event = self.store.activity()[0]
        self.assertEqual(event['assignments'][0]['position'], 'Kort i kassen')
        self.assertTrue(event['assignments'][0]['complete'])
        self.assertEqual({row['id'] for row in event['details'] if row['module']=='loans'},
                         {result['ids'][0]})
        self.assertTrue(any(row['module']=='completions' for row in event['details']))
        self.store.mutate('workflow.undo', {'expected_revision':self.store.revision})
        self.assertEqual(self.store.activity()[0]['action'], 'workflow.undo')
        self.assertEqual(self.store.get('notes', issued['id']), issued)
        self.assertTrue(self.store.active_loan(self.card))

    def test_recap_domains_do_not_reveal_derived_card_changes(self):
        from activity import recap_event
        self.store.mutate('ib.save', {'card_id':self.card,'road':'FICTIONAL_PRIVATE','number':'88','date':self.day(2)})
        event=self.store.activity()[0]
        self.assertIsNone(recap_event(event,{'cards.view','loans.view','activity.recap'}))
        allowed=recap_event(event,{'cards.view','ib.view','activity.recap'})
        self.assertTrue(allowed['actor_hidden'])
        self.assertNotIn('count',allowed)
        self.assertNotIn('FICTIONAL_PRIVATE',str(allowed))
        self.assertNotIn('batches',allowed)
        self.assertIsNone(recap_event({'action':'delete','count':1}, {'activity.recap','notes.view'}))
