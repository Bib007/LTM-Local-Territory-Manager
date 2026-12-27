"""E69 approved fixed aggregate, using fictional Desktop records only."""
from datetime import date
import json
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'app'))
from portal_statistics import (congregation_detail_for_review, congregation_projection,
                               select_reviewed_congregation_projection)
from profile_features import summaries
from store import Store


class PortalStatisticsTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.store = Store(folder.name)
        self.addCleanup(self.store.close)

    def test_exact_desktop_report_aggregates_without_person_or_ib_data(self):
        card = self.store.mutate('card.save', {'number': 'Synthetic card 1', 'temporary': True})['id']
        with self.store.lock:
            self.store.put('cards', {'id': 'planned', 'planned': True, 'addresses': [{'count': 90}]})
            self.store.put('cards', {'id': 'archived', 'archived': True, 'addresses': [{'count': 30}]})
            self.store.put('loans', {'id': 'loan', 'card_id': card, 'publisher_id': 'Private example'})
            self.store.put('completions', {'id': 'past', 'card_id': card, 'date': '2026-02-28'})
        as_of = date(2026, 3, 1)
        projection = congregation_projection(self.store, statistics_revision=12,
                                            as_of=as_of, projection_version='1.0.0')
        expected = summaries({
            'cards': [c for c in self.store.all('cards') if not c.get('archived')],
            'loans': self.store.all('loans'), 'completions': self.store.all('completions'),
            'today': as_of.isoformat(), 'revision': 12,
        }, exclude_planned=True)
        self.assertEqual(projection['periods'], expected['periods'])
        self.assertEqual(projection['periods']['calendar']['territories'], 1)
        self.assertEqual(projection['periods']['calendar']['completed_territories'], 1)
        self.assertEqual(projection['periods']['calendar']['assigned'], 1)
        self.assertEqual(projection['territory_totals'],
                         {'visit_points': 0, 'unknown_visit_cards': 1,
                          'complete_visit_points': 0, 'temporary_cards': 1})
        self.assertEqual(set(projection), {'projection_version', 'statistics_revision',
                                          'as_of', 'periods', 'territory_totals'})
        encoded = json.dumps(projection)
        for private in (card, 'Private example', 'Synthetic card 1', 'ib_total'):
            self.assertNotIn(private, encoded)

    def test_revision_and_version_are_explicit(self):
        with self.assertRaises(ValueError):
            congregation_projection(self.store, statistics_revision=True,
                                    as_of=date(2026, 3, 1), projection_version='1.0.0')
        with self.assertRaises(ValueError):
            congregation_projection(self.store, statistics_revision=1,
                                    as_of=date(2026, 3, 1), projection_version='9.0.0')

    def test_local_service_year_trend_and_completed_return_days_are_aggregate_only(self):
        with self.store.lock:
            for card in ({'id':'active'}, {'id':'archived','archived':True}, {'id':'planned','planned':True}):
                self.store.put('cards', card)
            for i, (card, loan, stamp) in enumerate((
                ('active','old','2025-08-31'),
                ('active','a','2025-09-02'),
                ('archived','b','2026-01-10'),
                ('active','c','2026-03-01'),
                ('active','d','2026-03-02'),
                ('planned','e','2026-03-01'),
                ('active','bad','20260228'),
            )):
                self.store.put('completions', {'id':str(i),'card_id':card,'loan_id':loan,'date':stamp})
            for card, lid, assigned, returned, flags in (
                ('active','old','2025-08-01','2025-08-31',{'return_completed':False}),
                ('active','a','2025-09-01','2025-09-02',{'return_completed':True}),
                ('archived','b','2026-01-01','2026-01-10',{}),
                ('active','c','2026-02-01','2026-03-01',{'return_completed':False}),
                ('active','d','2026-03-01','2026-03-02',{'return_completed':True}),
                ('planned','e','2026-02-01','2026-03-01',{'return_completed':True}),
                ('active','bad','2026-03-01','2026-02-28',{'return_completed':True}),
                ('active','unrelated','2026-02-01','2026-03-01',{}),
            ):
                self.store.put('loans', {'id':lid,'card_id':card,'publisher_id':'PRIVATE-SAMPLE',
                                        'assigned':assigned,'returned':returned,**flags})
        day = date(2026, 3, 1)
        result = congregation_detail_for_review(self.store, as_of=day)
        self.assertEqual(result['monthly_completions'], [
            {'month':'2025-09','recorded':1}, {'month':'2025-10','recorded':0},
            {'month':'2025-11','recorded':0}, {'month':'2025-12','recorded':0},
            {'month':'2026-01','recorded':1}, {'month':'2026-02','recorded':0},
            {'month':'2026-03','recorded':1},
        ])
        self.assertEqual(result['completed_return_days'], {'sample_size':2, 'rounded_mean':5})
        self.assertNotIn('PRIVATE-SAMPLE', json.dumps(result))
        published = congregation_projection(self.store,statistics_revision=1,as_of=day,projection_version='1.0.0')
        self.assertFalse(result.keys() & published.keys())
        reviewed = congregation_projection(self.store, statistics_revision=1, as_of=day,
                                            projection_version='1.1.0')
        self.assertEqual(reviewed['reviewed_detail']['rounded_completed_return_days'], None)
        self.assertEqual([row['recorded'] for row in reviewed['reviewed_detail']['monthly_completions']],
                         [None, 0, 0, 0, None, 0, None])
        self.assertNotIn('sample_size', json.dumps(reviewed))

    def test_empty_trend_and_missing_history_do_not_invent_turnaround(self):
        result = congregation_detail_for_review(self.store, as_of=date(2028, 2, 29))
        self.assertEqual(len(result['monthly_completions']), 6)
        self.assertEqual(result['monthly_completions'][-1], {'month':'2028-02','recorded':0})
        self.assertEqual(result['completed_return_days'], {'sample_size':0,'rounded_mean':None})
        with self.assertRaises(ValueError):
            congregation_detail_for_review(self.store, as_of='2028-02-29')

    def test_selects_only_the_exact_independently_reviewed_snapshot(self):
        kwargs = dict(statistics_revision=1, as_of=date(2026, 3, 1))
        base = congregation_projection(self.store, projection_version="1.0.0", **kwargs)
        detail = congregation_projection(self.store, projection_version="1.1.0", **kwargs)
        for reviewed in (base, detail):
            self.assertEqual(select_reviewed_congregation_projection(self.store,
                             verify_disclosure=lambda candidate: candidate == reviewed, **kwargs), reviewed)
        for reviewed in (None, {**detail, "statistics_revision":2},
                         {**detail, "reviewed_detail":{**detail["reviewed_detail"],
                                                       "rounded_completed_return_days":5}}):
            with self.assertRaises(PermissionError):
                select_reviewed_congregation_projection(self.store,
                    verify_disclosure=lambda candidate: candidate == reviewed, **kwargs)
