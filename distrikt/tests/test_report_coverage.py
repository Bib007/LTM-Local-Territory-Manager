"""Fictional aggregate-only coverage regression for LTM #33."""
import copy
import sys
import tempfile
import unittest
from contextlib import closing
from pathlib import Path

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'app'))
from pdf_export import allocation_rows
from profile_features import summaries
from store import Store


class ReportCoverageTests(unittest.TestCase):
    def test_recorded_days_and_current_assignment_counts(self):
        raw={
            'today':'2026-10-16','revision':'fictional-33',
            'cards':[
                {'id':'fictional-a','last_completed':'2026-10-12'},
                {'id':'fictional-b','last_completed':'2026-08-31'},
                {'id':'fictional-c','last_completed':'2026-02-30'},
                {'id':'fictional-d'},
                {'id':'fictional-e'},
            ],
            'loans':[
                {'card_id':'fictional-c','assigned':None,'returned':None},
                {'card_id':'fictional-d','assigned':'2026-08-01','returned':'2026-09-01'},
            ],
            'completions':[
                {'card_id':'fictional-a','date':'2026-09-01','created':'2026-10-16'},
                {'card_id':'fictional-b','date':'2026-08-31','previous_completed':'2025-10-16'},
                {'card_id':'fictional-c','date':'2026-02-30'},
                {'card_id':'fictional-c','date':None},
                {'card_id':'fictional-d','date':'2026-10-17'},
                {'card_id':'fictional-e','date':'2026-10-16'},
                {'card_id':'fictional-archived','date':'2026-09-01'},
            ],
            'ib':[],
        }
        original=copy.deepcopy(raw)
        summary=summaries(raw)
        service=summary['periods']['service']
        self.assertEqual((service['start'],service['end']),('2026-09-01','2026-10-16'))
        self.assertEqual((service['completions'],service['completed_territories'],service['missing']),(3,2,3))
        self.assertEqual((service['missing_assigned'],service['missing_home']),(1,2))
        self.assertEqual(summary['periods']['calendar']['completed_territories'],3)
        self.assertEqual(summary['periods']['rolling']['completed_territories'],3)
        self.assertEqual(raw,original)
        self.assertNotIn('fictional-a',str(summary))
        self.assertNotIn('fictional-c',str(summary))

    def test_retained_dates_are_coverage_not_additional_events(self):
        raw={
            'today':'2026-10-16','revision':'fictional-33',
            'cards':[{'id':'fictional-retained','last_completed':None}],
            'loans':[],
            # A later-known date may survive on a manually backdated event.
            'completions':[{'card_id':'fictional-retained','date':'2025-10-15','previous_completed':'2025-10-16'}],
        }
        rolling=summaries(raw)['periods']['rolling']
        self.assertEqual(rolling['completions'],0)
        self.assertEqual(rolling['completed_territories'],1)
        self.assertEqual(rolling['missing'],0)


    def test_planned_territories_are_excluded_from_reports_and_s13(self):
        raw={
            'today':'2026-10-16','revision':'fictional',
            'cards':[
                {'id':'ready','number':'10','addresses':[{'count':12}]},
                {'id':'planned','number':'20','planned':True,'addresses':[{'count':40}]},
            ],
            'archived_cards':[{'id':'archived','number':'30'}],
            'publishers':[],'loans':[],
            'completions':[
                {'card_id':'planned','date':'2026-10-01'},
                {'card_id':'archived','date':'2026-10-01'},
            ],
        }
        report=summaries(raw,exclude_planned=True)
        for period in report['periods'].values():
            self.assertEqual((period['territories'],period['completions'],period['missing']),(1,1,1))
        self.assertEqual(report['territory_totals']['visit_points'],12)
        self.assertEqual(summaries(raw)['periods']['service']['territories'],2)
        self.assertEqual([row['number'] for row in allocation_rows(raw,2027)],['10','30'])
        raw['cards'][1]['planned']=False
        self.assertEqual(summaries(raw,exclude_planned=True)['periods']['service']['territories'],2)

    def test_corrected_history_and_reissue_survive_until_the_card_is_deleted(self):
        with tempfile.TemporaryDirectory() as root, closing(Store(root)) as store:
            card=store.mutate('card.save',{'number':'FIK-123'})['id']
            publisher=store.mutate('publisher.save',{'name':'Fiktiv Forkynder'})['id']
            loan=store.mutate('history.grid.add',{
                'card_id':card,'publisher_id':publisher,'assigned':'2024-09-10',
                'returned':'2024-09-20','completed':True,'revision':store.revision,
            })['id']
            store.mutate('history.grid.edit',{
                'id':loan,'field':'returned','date':'2024-09-21','revision':store.revision,
            })
            store.mutate('history.grid.add',{
                'card_id':card,'publisher_id':publisher,'assigned':'2024-10-10',
                'revision':store.revision,
            })
            raw=dict(store.state(),today='2024-10-16')
            service=summaries(raw,exclude_planned=True)['periods']['service']
            self.assertEqual((service['territories'],service['completions'],service['completed_territories']),(1,1,1))
            self.assertEqual(allocation_rows(raw,2025)[0]['allocations'],[
                {'person':'Fiktiv Forkynder','assigned':'2024-09-10','completed':'2024-09-21'},
                {'person':'Fiktiv Forkynder','assigned':'2024-10-10','completed':None},
            ])

            store.mutate('delete',{'module':'cards','id':card})
            deleted=dict(store.state(),today='2024-10-16')
            service=summaries(deleted,exclude_planned=True)['periods']['service']
            self.assertEqual((service['territories'],service['completions'],service['completed_territories']),(0,0,0))
            self.assertEqual(allocation_rows(deleted,2025),[])
            self.assertEqual(len(store.all('completions',deleted=True)),1)


if __name__=='__main__':
    unittest.main()
