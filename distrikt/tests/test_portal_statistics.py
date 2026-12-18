"""E69 approved fixed aggregate, using fictional Desktop records only."""
from datetime import date
import json
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'app'))
from portal_statistics import congregation_projection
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
