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
