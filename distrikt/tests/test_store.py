import sys
import tempfile
import unittest
from datetime import date, timedelta
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'app'))
from store import Store, MODULES
from profile_policy import ACTIONS, require
from pdf_export import s13_pdf, allocation_rows

class StorageTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.s=Store(self.tmp.name)
        self.publisher=self.s.mutate('publisher.save',{'name':'Testperson'})['id']
    def tearDown(self):self.s.close();self.tmp.cleanup()
    def make_card(self,number='120',**extra):
        data={'number':number,'temporary':True,'kind':'By'};data.update(extra)
        return self.s.mutate('card.save',data)['id']
    def issue(self,c,initial=False):
        return self.s.mutate('loan.issue',{'card_id':c,'publisher_id':self.publisher,'date':date.today().isoformat(),'initial':initial})['id']

    def test_add_phone_only_preserves_publisher_and_rejects_overwrite(self):
        person=self.s.mutate('publisher.save',{'name':'Fiktiv kontakt','group':'Fiktiv gruppe','pioneer':True})['id']
        before=self.s.require('publishers',person)
        self.s.mutate('publisher.save',{'id':person,'name':'Ændret fiktiv kontakt'})
        self.s.mutate('publisher.phone.add',{'id':person,'contact_phone':'+45 12 34 56 78','name':'Stale'})
        after=self.s.require('publishers',person)
        self.assertEqual(after['name'],'Ændret fiktiv kontakt')
        self.assertEqual(after['group'],before['group'])
        self.assertEqual(after['pioneer'],before['pioneer'])
        self.assertEqual(after['contact_phone'],'+4512345678')
        self.s.mutate('publisher.phone.add',{'id':person,'contact_phone':'+4512345678'})
        with self.assertRaises(ValueError):self.s.mutate('publisher.phone.add',{'id':person,'contact_phone':'+4587654321'})
        self.assertEqual(self.s.require('publishers',person),after)
        for value in ('','1234',None):
            with self.assertRaises(ValueError):self.s.mutate('publisher.phone.add',{'id':self.publisher,'contact_phone':value})
        self.assertNotIn('contact_phone',self.s.require('publishers',self.publisher))

    def test_manual_reminder_counter_is_atomic_and_cycle_specific(self):
        from concurrent.futures import ThreadPoolExecutor
        card=self.make_card()
        old=(date.today()-timedelta(days=180)).isoformat()
        loan=self.s.mutate('loan.issue',{'card_id':card,'publisher_id':self.publisher,'date':old,'initial':True})['id']
        args={'id':loan,'cycle_start':old,'publisher_id':self.publisher}
        self.assertEqual(self.s.require('loans',loan).get('reminder_count',0),0)
        with ThreadPoolExecutor(max_workers=2) as pool:
            results=list(pool.map(lambda _:self.s.mutate('loan.reminder.add',args)['reminder_count'],range(4)))
        self.assertEqual(sorted(results),[1,2,3,4])
        self.assertEqual(self.s.require('loans',loan)['reminder_count'],4)
        with self.assertRaises(ValueError):self.s.mutate('loan.reminder.add',dict(args,publisher_id='wrong'))
        self.s.mutate('loan.finish',{'id':loan,'date':date.today().isoformat(),'complete':True,'retain':True})
        self.assertEqual(self.s.require('loans',loan).get('reminder_count',0),0)
        with self.assertRaises(ValueError):self.s.mutate('loan.reminder.add',args)
        with self.assertRaises(ValueError):self.s.mutate('loan.reminder.add',dict(args,cycle_start=date.today().isoformat()))

    def test_batch_issue_rolls_back_and_undo_releases_every_card(self):
        first, second = (self.make_card(str(number)) for number in (101, 102))
        self.s.mutate('folder.set', {'ids': [first, second], 'in_folder': True})
        self.issue(second)
        data = {'card_id': first, 'additional_card_ids': [second],
                'publisher_id': self.publisher, 'date': date.today().isoformat()}
        with self.assertRaisesRegex(ValueError, '102'):
            self.s.mutate('loan.issue', data)
        self.assertIsNone(self.s.active_loan(first))
        self.assertTrue(self.s.require('cards', first)['in_folder'])
        self.s.mutate('workflow.undo', {'expected_revision': self.s.revision})
        result = self.s.mutate('loan.issue', data)
        self.assertEqual(len(result['ids']), 2)
        for ident, loan_id in zip((first, second), result['ids']):
            self.assertEqual(self.s.active_loan(ident)['id'], loan_id)
        self.s.mutate('workflow.undo', {'expected_revision': self.s.revision})
        self.assertFalse(any(self.s.active_loan(ident) for ident in (first, second)))

    def test_batch_issue_validates_limit_duplicates_and_common_values(self):
        ids = [self.make_card(str(n)) for n in range(201, 207)]
        self.s.mutate('folder.set', {'ids': ids, 'in_folder': True})
        day = date.today().isoformat()
        base = {'card_id': ids[0], 'publisher_id': self.publisher, 'date': day}
        for extras in ([ids[0]], [ids[1], ids[1]], ids[1:], [], 'invalid'):
            with self.subTest(extras=extras):
                with self.assertRaises(ValueError):
                    self.s.mutate('loan.issue', {**base, 'additional_card_ids': extras})
                self.assertFalse(any(self.s.active_loan(ident) for ident in ids))
                self.assertTrue(all(self.s.require('cards', ident)['in_folder'] for ident in ids))
        result = self.s.mutate('loan.issue', {**base, 'additional_card_ids': ids[1:5]})
        self.assertEqual(len(result['ids']), 5)
        self.assertEqual(len(set(result['ids'])), 5)
        for ident, loan_id in zip(ids[:5], result['ids']):
            loan = self.s.active_loan(ident)
            self.assertEqual(loan['id'], loan_id)
            self.assertEqual(loan['publisher_id'], self.publisher)
            self.assertEqual(loan['assigned'], day)
            self.assertEqual(loan['cycle_start'], day)
            self.assertFalse(self.s.require('cards', ident)['in_folder'])
        self.assertIsNone(self.s.active_loan(ids[5]))

    def test_concurrent_overlapping_batch_issues_are_all_or_nothing(self):
        from concurrent.futures import ThreadPoolExecutor
        from threading import Barrier
        a, b, shared = [self.make_card(str(n)) for n in range(301, 304)]
        self.s.mutate('folder.set', {'ids': [a, b, shared], 'in_folder': True})
        barrier = Barrier(2)
        day = date.today().isoformat()

        def submit(first, name):
            barrier.wait(timeout=5)
            try:
                result = self.s.mutate('loan.issue', {
                    'card_id': first, 'additional_card_ids': [shared],
                    'publisher_name': name, 'date': day})
                return first, name, result
            except ValueError:
                return first, name, None

        with ThreadPoolExecutor(max_workers=2) as pool:
            futures = [pool.submit(submit, a, 'Fiktiv A'), pool.submit(submit, b, 'Fiktiv B')]
            results = [future.result(timeout=10) for future in futures]
        winners = [row for row in results if row[2] is not None]
        losers = [row for row in results if row[2] is None]
        self.assertEqual(len(winners), 1)
        self.assertEqual(len(losers), 1)
        winner, winner_name, result = winners[0]
        loser, loser_name, _ = losers[0]
        self.assertEqual(len(result['ids']), 2)
        self.assertEqual(self.s.active_loan(winner)['publisher_id'], self.s.active_loan(shared)['publisher_id'])
        self.assertEqual(self.s.active_loan(shared)['assigned'], day)
        self.assertIsNone(self.s.active_loan(loser))
        self.assertTrue(self.s.require('cards', loser)['in_folder'])
        names = {publisher['name'] for publisher in self.s.all('publishers')}
        self.assertIn(winner_name, names)
        self.assertNotIn(loser_name, names)

    def test_interrupted_batch_recovers_cleanly_and_can_be_retried_after_restart(self):
        import json
        import subprocess
        import textwrap

        with tempfile.TemporaryDirectory(prefix='ltm-interrupted-issue-') as folder:
            store = Store(folder)
            first, second = [store.mutate('card.save', {
                'number': str(number), 'temporary': True,
            })['id'] for number in (401, 402)]
            store.mutate('folder.set', {'ids': [first, second], 'in_folder': True})
            store.close()
            request = {
                'card_id': first, 'additional_card_ids': [second],
                'publisher_name': 'Fiktiv aktuel forkynder', 'date': date.today().isoformat(),
            }
            worker = textwrap.dedent('''
                import json
                import os
                import sys
                sys.path.insert(0, sys.argv[1])
                from store import Store

                store = Store(sys.argv[2])
                request = json.loads(sys.argv[3])
                save = store.put
                def interrupt_after_first_assignment(module, item):
                    result = save(module, item)
                    if module == 'cards' and item['id'] == request['card_id']:
                        # The publisher, loan and card have been written in SQLite,
                        # but the full batch has not committed.
                        os._exit(79)
                    return result

                store.put = interrupt_after_first_assignment
                store.mutate('loan.issue', request)
            ''')
            app = Path(__file__).resolve().parents[1] / 'app'
            process = subprocess.run(
                [sys.executable, '-c', worker, str(app), folder, json.dumps(request)],
                capture_output=True, timeout=15,
            )
            self.assertEqual(process.returncode, 79, process.stderr.decode(errors='replace'))

            restarted = Store(folder)
            try:
                self.assertEqual(restarted.all('loans'), [])
                self.assertEqual(restarted.all('publishers'), [])
                self.assertTrue(all(restarted.require('cards', ident)['in_folder'] for ident in (first, second)))
                result = restarted.mutate('loan.issue', request)
                self.assertEqual(len(result['ids']), 2)
                self.assertEqual(len(restarted.all('loans')), 2)
                self.assertEqual(len(restarted.all('publishers')), 1)
            finally:
                restarted.close()

    def test_empty_recovery_skips_activity_log_scan(self):
        from unittest.mock import patch
        with patch.object(self.s,'activity',side_effect=AssertionError('unnecessary activity read')):
            self.assertEqual(self.s.recovery(), [])

    def test_undo_expected_revision_cannot_undo_newer_action(self):
        card=self.make_card()
        self.s.mutate('folder.set',{'ids':[card],'in_folder':True})
        loan=self.issue(card)
        revision=self.s.revision
        self.assertEqual(self.s.state()['undo_action'],'loan.issue')
        self.s.mutate('loan.finish',{'id':loan,'date':date.today().isoformat(),'complete':False})
        with self.assertRaises(ValueError):
            self.s.mutate('workflow.undo',{'expected_revision':revision})
        self.assertIsNotNone(self.s.get('loans',loan)['returned'])
        self.s.mutate('workflow.undo',{'expected_revision':self.s.revision})
        self.assertFalse(self.s.get('loans',loan).get('returned'))

    def test_overdue_message_template_persists_and_rejects_invalid_input(self):
        template = 'Hej {fornavn}\n{kort}\nKh {initialer}'
        self.s.mutate('settings.save', {'overdue_message_template': template})
        self.assertEqual(self.s.get('settings', 'config')['overdue_message_template'], template)
        self.s.mutate('settings.save', {'congregation': 'Fiktiv menighed'})
        self.assertEqual(self.s.get('settings', 'config')['overdue_message_template'], template)
        self.s.close()
        self.s = Store(self.tmp.name)
        self.assertEqual(self.s.get('settings', 'config')['overdue_message_template'], template)
        for bad in ('', 'Ingen kortpladsholder', 'x' * 3001, 1234, '{kort}\x00'):
            with self.subTest(bad=repr(bad)):
                with self.assertRaises(ValueError):
                    self.s.mutate('settings.save', {'overdue_message_template': bad})
                self.assertEqual(self.s.get('settings', 'config')['overdue_message_template'], template)

    def test_additional_overdue_templates_and_contact_phone(self):
        extra=[{'name':'Fiktiv','body':'Hej {navn} {kort}','row':'{kortnummer} {kortnavn}'}]
        self.s.mutate('settings.save', {'overdue_message_templates':extra,'overdue_message_row_template':'{kortnummer}'})
        config=self.s.get('settings','config')
        self.assertEqual(config['overdue_message_templates'],extra)
        self.assertEqual(config['overdue_message_row_template'],'{kortnummer}')
        with self.assertRaises(ValueError):
            self.s.mutate('settings.save', {'overdue_message_templates':[{'name':'Fiktiv','body':'Ingen kort','row':'{kortnummer}'}]})
        person=self.s.mutate('publisher.save',{'name':'Fiktiv telefon','contact_phone':'+45 12 34 56 78'})['id']
        self.assertEqual(self.s.get('publishers',person)['contact_phone'],'+4512345678')
        self.s.mutate('publisher.save',{'id':person,'name':'Fiktiv telefon ændret'})
        self.assertEqual(self.s.get('publishers',person)['contact_phone'],'+4512345678')
        with self.assertRaises(ValueError):
            self.s.mutate('publisher.save',{'id':person,'name':'Fiktiv telefon','contact_phone':'1234'})
        self.s.mutate('publisher.save',{'id':person,'name':'Fiktiv telefon','contact_phone':''})
        self.assertEqual(self.s.get('publishers',person)['contact_phone'],'')

    def test_role_guidance_config_is_local_persistent_and_never_blocks_loan_issue(self):
        defaults = {'member': 1, 'pioneer': 2, 'assistant': 2, 'overseer': 3}
        self.assertEqual(self.s.get('settings', 'config')['publisher_card_guidance'], defaults)
        limits = {'member': 0, 'pioneer': 3, 'assistant': 5, 'overseer': 6}
        self.s.mutate('settings.save', {'publisher_card_guidance': limits})
        self.assertEqual(self.s.get('settings', 'config')['publisher_card_guidance'], limits)
        # An older settings client that omits the new field must preserve it.
        self.s.mutate('settings.save', {'congregation': 'Fiktiv menighed'})
        self.assertEqual(self.s.get('settings', 'config')['publisher_card_guidance'], limits)
        self.s.close()
        self.s = Store(self.tmp.name)
        self.assertEqual(self.s.get('settings', 'config')['publisher_card_guidance'], limits)
        loans = []
        for number in ('F100', 'F101', 'F102'):
            ident = self.make_card(number)
            loans.append(self.issue(ident, True))
        self.assertEqual(len([l for l in self.s.all('loans') if not l['returned']]), 3)
        # The member suggestion is zero, yet all three real assignments are valid.
        self.assertEqual(self.s.get('settings', 'config')['publisher_card_guidance']['member'], 0)
        self.s.mutate('loan.finish', {'id': loans[0], 'date': date.today().isoformat(),
                                     'complete': False, 'retain': False})
        self.assertEqual(len([l for l in self.s.all('loans') if not l['returned']]), 2)

    def test_role_guidance_requires_complete_bounded_integers_and_rolls_back(self):
        defaults = {'member': 1, 'pioneer': 2, 'assistant': 2, 'overseer': 3}
        invalid = [
            {}, {'member': 1, 'pioneer': 2}, dict(defaults, member=-1),
            dict(defaults, member=True), dict(defaults, pioneer=3.1),
            dict(defaults, assistant='2'), dict(defaults, overseer=101),
            dict(defaults, other=3), [1, 2, 3, 4],
        ]
        before = self.s.get('settings', 'config')
        for value in invalid:
            with self.subTest(value=value):
                with self.assertRaises(ValueError):
                    self.s.mutate('settings.save', {'publisher_card_guidance': value})
                self.assertEqual(self.s.get('settings', 'config'), before)

    def test_history_years_are_validated_and_persist_without_erasing_history(self):
        self.assertEqual(self.s.history_years(), 2)
        for value in (0, 101, -1, True, 2.5, '5', None):
            with self.subTest(value=value):
                with self.assertRaises(ValueError):
                    self.s.mutate('settings.save', {'history_years': value})
                self.assertEqual(self.s.history_years(), 2)
        self.s.mutate('settings.save', {'history_years': 5})
        self.assertEqual(self.s.history_years(), 5)
        self.s.mutate('settings.save', {'congregation': 'Fiktiv menighed'})
        self.assertEqual(self.s.history_years(), 5)
        self.s.close()
        self.s = Store(self.tmp.name)
        self.assertEqual(self.s.history_years(), 5)

    def test_history_cleanup_follows_selected_years_not_a_fixed_two_year_limit(self):
        card = self.make_card('H100')
        old = (date.today() - timedelta(days=400)).isoformat()
        recent = (date.today() - timedelta(days=100)).isoformat()
        with self.s.transaction():
            for ident, stamp in (('older-than-one-year', old), ('within-one-year', recent)):
                self.s.put('completions', {'id': ident, 'card_id': card, 'date': stamp})
        self.s.mutate('settings.save', {'history_years': 5})
        self.assertEqual(self.s.mutate('history.cleanup', {})['count'], 0)
        self.assertEqual(len(self.s.all('completions')), 2)
        self.s.mutate('settings.save', {'history_years': 1})
        self.assertEqual(self.s.mutate('history.cleanup', {})['count'], 1)
        self.assertIsNone(self.s.get('completions', 'older-than-one-year'))
        self.assertIsNotNone(self.s.get('completions', 'within-one-year'))

    def test_g38_explicit_history_cleanup_keeps_cutoff_and_active_loan_after_restart(self):
        self.s.mutate('settings.save', {'history_years': 1})
        cutoff = self.s.history_cutoff()
        previous = (date.fromisoformat(cutoff) - timedelta(days=1)).isoformat()

        def issue_on(number, day):
            card = self.make_card(number)
            loan = self.s.mutate('loan.issue', {
                'card_id': card, 'publisher_id': self.publisher, 'date': day, 'initial': True,
            })['id']
            return card, loan

        _, excluded = issue_on('G3801', previous)
        self.s.mutate('loan.finish', {'id': excluded, 'date': previous, 'complete': True})
        _, boundary = issue_on('G3802', cutoff)
        self.s.mutate('loan.finish', {'id': boundary, 'date': cutoff, 'complete': True})
        active_card, active = issue_on('G3803', previous)
        self.assertEqual(len(self.s.all('completions')), 2)

        result = self.s.mutate('history.cleanup', {})
        self.assertEqual(result['count'], 2)
        self.s.close()
        self.s = Store(self.tmp.name)
        self.assertIsNone(self.s.get('loans', excluded))
        self.assertEqual(self.s.require('loans', boundary)['returned'], cutoff)
        self.assertEqual(self.s.active_loan(active_card)['id'], active)
        self.assertEqual([row['loan_id'] for row in self.s.all('completions')], [boundary])

        self.s.mutate('restore', {'batch': result['batch']})
        self.assertEqual(self.s.require('loans', excluded)['returned'], previous)
        self.assertEqual({row['loan_id'] for row in self.s.all('completions')}, {excluded, boundary})
        self.assertEqual(self.s.active_loan(active_card)['id'], active)

    def test_separate_files_and_persistence(self):
        c=self.make_card();self.issue(c,True);before=self.s.state()
        self.assertEqual(len(list(Path(self.tmp.name).glob('*.sqlite3'))),len(MODULES))
        self.s.close();self.s=Store(self.tmp.name)
        after=self.s.state()
        for module in ('cards','publishers','loans','ib','visits','completions'):self.assertEqual(before[module],after[module])

    def test_folder_selection_requires_loan_management_permission(self):
        required = ACTIONS['folder.set']
        self.assertEqual(required, frozenset({'cards.view', 'loans.view', 'folder.manage'}))
        with self.assertRaises(PermissionError):
            require({'cards.view', 'loans.view'}, required)
        require({'cards.view', 'loans.view', 'folder.manage'}, required)

    def test_specific_existing_card_stays_the_same_record(self):
        target = self.make_card('F-42')
        other = self.make_card('F-43')
        self.s.mutate('completion.record', {'card_id': target, 'date': '2026-10-01'})
        history = self.s.all('completions')
        original = self.s.get('cards', target)
        before_loans = self.s.all('loans')
        moved = self.s.mutate('folder.set', {
            'ids': [target], 'in_folder': True, 'expected_in_folder': False
        })
        self.assertEqual(moved['count'], 1)
        self.assertTrue(self.s.get('cards', target)['in_folder'])
        self.assertEqual(self.s.get('cards', target)['number'], 'F-42')
        self.assertEqual(self.s.get('cards', other)['in_folder'], False)
        self.assertEqual(self.s.get('cards', target)['last_completed'], original['last_completed'])
        self.assertEqual(self.s.all('completions'), history)
        self.assertEqual(self.s.all('loans'), before_loans)
        self.assertEqual(len(self.s.all('cards')), 2)

    def test_specific_folder_pick_rejects_stale_duplicates_and_issued(self):
        first = self.make_card('F-51')
        second = self.make_card('F-52')
        with self.assertRaisesRegex(ValueError, 'flere gange'):
            self.s.mutate('folder.set', {'ids': [first, first], 'in_folder': True})
        self.assertFalse(self.s.get('cards', first)['in_folder'])
        with self.assertRaisesRegex(ValueError, 'forventet'):
            self.s.mutate('folder.set', {'ids': [first], 'in_folder': True, 'expected_in_folder': 'false'})
        self.s.mutate('folder.set', {'ids': [first], 'in_folder': True, 'expected_in_folder': False})
        with self.assertRaisesRegex(ValueError, 'allerede flyttet'):
            self.s.mutate('folder.set', {'ids': [first, second], 'in_folder': True, 'expected_in_folder': False})
        self.assertFalse(self.s.get('cards', second)['in_folder'])
        loan_id = self.issue(second, True)
        before_loans = self.s.all('loans')
        with self.assertRaisesRegex(ValueError, 'udlånt'):
            self.s.mutate('folder.set', {'ids': [second], 'in_folder': True, 'expected_in_folder': False})
        self.assertFalse(self.s.get('cards', second)['in_folder'])
        self.assertEqual(self.s.all('loans'), before_loans)
        self.assertEqual(self.s.get('loans', loan_id)['returned'], None)

    def test_no_folder_issuance_except_initial(self):
        c=self.make_card()
        with self.assertRaises(ValueError):self.issue(c)
        self.s.mutate('folder.set',{'ids':[c],'in_folder':True});l=self.issue(c)
        self.assertFalse(self.s.get('cards',c)['in_folder'])
        with self.assertRaises(ValueError):self.issue(c,True)
        self.s.mutate('loan.finish',{'id':l,'date':date.today().isoformat(),'complete':True,'retain':False})
        self.assertFalse(self.s.get('cards',c)['in_folder']);self.assertEqual(len(self.s.all('completions')),1)
    def test_deleting_completions_preserves_loan_and_cannot_revive_deleted_date(self):
        card = self.make_card()
        first, second, issued, finished = [
            (date.today() - timedelta(days=offset)).isoformat()
            for offset in (8, 6, 4, 2)
        ]
        for day in (first, second):
            self.s.mutate('completion.record', {'card_id': card, 'date': day})
        loan = self.s.mutate('loan.issue', {'card_id': card, 'publisher_id': self.publisher,
                                           'date': issued, 'initial': True})['id']
        self.s.mutate('loan.finish', {'id': loan, 'date': finished, 'complete': True, 'retain': True})
        original_loan = self.s.get('loans', loan)
        events = {e['date']: e['id'] for e in self.s.all('completions')}

        self.s.mutate('delete', {'module': 'completions', 'id': events[second]})
        self.assertEqual(self.s.get('cards', card)['last_completed'], finished)
        self.assertEqual(self.s.get('completions', events[finished])['previous_completed'], first)
        result = self.s.mutate('delete', {'module': 'completions', 'id': events[finished]})
        self.assertEqual(self.s.get('cards', card)['last_completed'], first)
        self.assertEqual([e['date'] for e in self.s.state()['completions']], [first])
        self.assertEqual(self.s.active_loan(card), original_loan)

        self.s.mutate('restore', {'batch': result['batch']})
        self.assertEqual(self.s.get('cards', card)['last_completed'], finished)
        self.assertEqual(self.s.get('completions', events[finished])['previous_completed'], first)
        self.assertEqual(self.s.active_loan(card), original_loan)

    def test_retained_card_starts_new_cycle(self):
        c=self.make_card();l=self.issue(c,True)
        self.s.mutate('loan.finish',{'id':l,'date':date.today().isoformat(),'complete':True,'retain':True})
        self.assertTrue(self.s.active_loan(c));self.assertEqual(len(self.s.all('completions')),1)
        self.assertEqual(len(allocation_rows(self.s.state(),date.today().year+(date.today().month>=9))[0]['allocations']),2)
    def test_atomic_folder_update(self):
        a=self.make_card('1');b=self.make_card('2');self.issue(b,True)
        with self.assertRaises(ValueError):self.s.mutate('folder.set',{'ids':[a,b],'in_folder':True})
        self.assertFalse(self.s.get('cards',a)['in_folder'])
    def test_duplicate_numbers_and_resurrection(self):
        c=self.make_card('120')
        with self.assertRaises(ValueError):self.make_card('120')
        l=self.issue(c,True);self.s.mutate('ib.save',{'card_id':c,'road':'Testvej','number':'4A','date':date.today().isoformat()})
        deletion=self.s.mutate('delete',{'module':'cards','id':c})
        self.assertEqual(self.s.all('cards'),[]);self.assertEqual(self.s.all('loans'),[]);self.assertEqual(self.s.all('ib'),[])
        with self.assertRaises(ValueError):self.make_card('120')
        self.s.mutate('restore',deletion);self.assertEqual(self.s.active_loan(c)['id'],l);self.assertEqual(len(self.s.all('ib')),1)

    def test_active_loan_recovery_requires_a_card_available_for_assignment(self):
        card_id = self.make_card()
        loan_id = self.issue(card_id, initial=True)
        deletion = self.s.mutate('delete', {'module': 'loans', 'id': loan_id,
            'history_revision': self.s.revision, 'location': 'box'})
        # Older recovery entries do not include overlap metadata and restore
        # directly without rewriting the loan payload.
        with self.s.transaction():
            loan = self.s.get('loans', loan_id, deleted=True)
            loan.pop('delete_overlaps')
            self.s.put('loans', loan)
        self.s.mutate('card.save', dict(self.s.require('cards', card_id), planned=True))

        revision = self.s.revision
        with self.assertRaisesRegex(ValueError, 'Kortet er under opbygning'):
            self.s.mutate('restore', deletion)

        self.assertEqual(self.s.revision, revision)
        self.assertTrue(self.s.require('cards', card_id)['planned'])
        self.assertIsNone(self.s.active_loan(card_id))
        self.assertEqual([loan['_batch'] for loan in self.s.all('loans', deleted=True)],
                         [deletion['batch']])

        self.s.mutate('card.save', dict(self.s.require('cards', card_id), planned=False))
        self.s.mutate('restore', deletion)
        self.assertEqual(self.s.active_loan(card_id)['id'], loan_id)

    def test_returned_loan_can_be_recovered_for_a_planned_card(self):
        card_id = self.make_card()
        loan_id = self.issue(card_id, initial=True)
        day = date.today().isoformat()
        self.s.mutate('loan.finish', {'id': loan_id, 'date': day})
        deletion = self.s.mutate('delete', {'module': 'loans', 'id': loan_id,
            'history_revision': self.s.revision})
        self.s.mutate('card.save', dict(self.s.require('cards', card_id), planned=True))

        self.s.mutate('restore', deletion)

        self.assertIsNone(self.s.active_loan(card_id))
        self.assertEqual(self.s.require('loans', loan_id)['returned'], day)

    def test_ib_only_changes_back(self):
        c=self.make_card();self.s.mutate('ib.save',{'card_id':c,'road':'Testvej','number':'1','date':date.today().isoformat()})
        self.assertTrue(self.s.get('cards',c)['back_revision']);self.assertFalse(self.s.get('cards',c)['front_revision'])
        self.assertEqual(self.s.get('cards',c)['addresses'],[])
    def test_revision_guards_only_when_enabled(self):
        c=self.make_card();self.s.mutate('ib.save',{'card_id':c,'road':'Vej','number':'1','date':date.today().isoformat()})
        cfg=self.s.get('settings','config');cfg['require_revision']=True;self.s.mutate('settings.save',cfg)
        with self.assertRaises(ValueError):self.issue(c,True)
        self.s.mutate('revision.approve',{'card_id':c,'side':'back'});self.issue(c,True)
    def test_edit_keeps_identity_and_history(self):
        c=self.make_card();l=self.issue(c,True)
        self.s.mutate('card.save',dict(self.s.get('cards',c),temporary=False,addresses=[{'road':'Eksempelvej','numbers':'1–5 (ulige)','count':3,'type':'Hus'}]))
        self.assertEqual(self.s.active_loan(c)['id'],l);self.assertTrue(self.s.get('cards',c)['front_revision'])
    def test_expiry_removes_recovery(self):
        c=self.make_card();self.s.mutate('delete',{'module':'cards','id':c})
        with self.s.transaction():self.s.db.execute("UPDATE cards.records SET deleted_at='2000-01-01T00:00:00+00:00' WHERE id=?",(c,))
        self.s.purge_expired();self.assertIsNone(self.s.get('cards',c,deleted=True));self.assertEqual(self.s.recovery(),[])
    def test_cleanup_preserves_active_and_latest_date(self):
        c=self.make_card();old='2000-01-02'
        with self.s.transaction():
            self.s.put('loans',{'id':'old-active','card_id':c,'publisher_id':self.publisher,'assigned':old,'cycle_start':old,'returned':None})
            self.s.put('loans',{'id':'old-finished','card_id':c,'publisher_id':self.publisher,'assigned':old,'cycle_start':old,'returned':'2000-02-01'})
            self.s.create_completion(self.s.get('cards',c),'2000-02-01','old-finished')
        result=self.s.mutate('history.cleanup',{});self.assertEqual(result['count'],2)
        self.assertTrue(self.s.get('loans','old-active'));self.assertIsNone(self.s.get('loans','old-finished'))
        self.assertEqual(self.s.get('cards',c)['last_completed'],'2000-02-01')
        self.s.mutate('restore',{'batch':result['batch']});self.assertTrue(self.s.get('loans','old-finished'))
    def test_no_false_allocation_after_completed_return(self):
        c=self.make_card();l=self.issue(c,True);self.s.mutate('loan.finish',{'id':l,'date':date.today().isoformat(),'complete':True,'retain':False})
        rows=allocation_rows(self.s.state(),date.today().year+(date.today().month>=9));self.assertEqual(len(rows[0]['allocations']),1)
    def test_s13_same_day_retains_then_incomplete_return(self):
        card=self.make_card();loan=self.issue(card,True)
        day=date.today().isoformat()
        for _ in range(2):
            self.s.mutate('loan.finish',{'id':loan,'date':day,'complete':True,'retain':True})
        self.s.mutate('loan.finish',{'id':loan,'date':day,'complete':False,'retain':False})
        events=self.s.all('completions')
        self.assertEqual(len({e['id'] for e in events}),2)
        self.assertIsNone(self.s.require('loans',loan)['return_completion_id'])
        self.assertIsNone(self.s.active_loan(card))
        rows=allocation_rows(self.s.state(),date.today().year+(date.today().month>=9))
        self.assertEqual([a['completed'] for a in rows[0]['allocations']],[day,day,None])

    def test_s13_same_day_completed_return_identifies_final_cycle(self):
        card=self.make_card();loan=self.issue(card,True)
        day=date.today().isoformat()
        self.s.mutate('loan.finish',{'id':loan,'date':day,'complete':True,'retain':True})
        earlier=self.s.all('completions')[0]['id']
        self.s.mutate('loan.finish',{'id':loan,'date':day,'complete':True,'retain':False})
        final=self.s.require('loans',loan)['return_completion_id']
        self.assertNotEqual(final,earlier)
        self.assertEqual(self.s.require('completions',final)['loan_id'],loan)
        rows=allocation_rows(self.s.state(),date.today().year+(date.today().month>=9))
        self.assertEqual([a['completed'] for a in rows[0]['allocations']],[day,day])

    def test_s13_historical_return_without_link_preserves_legacy_result(self):
        card=self.make_card();loan=self.issue(card,True)
        day=date.today().isoformat()
        self.s.mutate('loan.finish',{'id':loan,'date':day,'complete':True,'retain':False})
        legacy=self.s.require('loans',loan);legacy.pop('return_completion_id')
        with self.s.transaction():
            self.s.put('loans',legacy)
        rows=allocation_rows(self.s.state(),date.today().year+(date.today().month>=9))
        self.assertEqual([a['completed'] for a in rows[0]['allocations']],[day])
        self.assertNotIn('return_completion_id',self.s.require('loans',loan))

    def test_s13_delayed_domain_application_across_service_year(self):
        # Apply historical business dates now, not the actual receipt date.
        year=date.today().year-1
        august=f'{year}-08-31';september=f'{year}-09-01'
        card=self.make_card()
        loan=self.s.mutate('loan.issue',{'card_id':card,'publisher_id':self.publisher,
            'date':august,'initial':True})['id']
        self.s.mutate('loan.finish',{'id':loan,'date':august,'complete':True,'retain':True})
        self.s.mutate('loan.finish',{'id':loan,'date':september,'complete':False,'retain':False})
        self.assertEqual(self.s.require('loans',loan)['returned'],september)
        self.assertIsNone(self.s.require('loans',loan)['return_completion_id'])
        state=self.s.state()
        old=allocation_rows(state,year)[0]['allocations']
        new=allocation_rows(state,year+1)[0]['allocations']
        self.assertEqual([(a['assigned'],a['completed']) for a in old],
                         [(august,august),(august,None)])
        self.assertEqual([(a['assigned'],a['completed']) for a in new],[(august,None)])
        self.assertEqual(allocation_rows(state,year+1)[0]['previous'],august)

    def test_portal_split_return_reports_completion_in_original_service_year(self):
        from zoneinfo import ZoneInfo, ZoneInfoNotFoundError
        try: ZoneInfo('Europe/Copenhagen')
        except ZoneInfoNotFoundError: self.skipTest('Synthetic service calendar requires IANA timezone data')
        year=date.today().year-1
        august=f'{year}-08-31';september=f'{year}-09-01'
        card=self.make_card()
        loan=self.s.mutate('loan.issue',{'card_id':card,'publisher_id':self.publisher,
            'date':august,'initial':True})['id']
        with self.s.transaction():
            self.s._mutate('loan.finish',{'id':loan,'date':september,
                'complete':True,'retain':False},portal_return=(september,august))
        record=self.s.require('loans',loan)
        event=self.s.require('completions',record['return_completion_id'])
        self.assertEqual((record['returned'],event['date']),(september,august))
        self.assertEqual([a['completed'] for a in allocation_rows(self.s.state(),year)[0]['allocations']],[august])
        self.assertEqual(allocation_rows(self.s.state(),year+1)[0]['allocations'],[])
        # Editing the closure date cannot edit its independent completion.
        self.s.mutate('history.grid.edit',{'id':loan,'field':'returned',
            'date':f'{year}-09-02','revision':self.s.revision})
        self.assertEqual(self.s.require('completions',event['id'])['date'],august)
        self.assertEqual(self.s.require('loans',loan)['returned'],f'{year}-09-02')
        with self.assertRaises(ValueError):
            self.s.mutate('history.grid.edit',{'id':loan,'field':'returned',
                'date':f'{year}-08-30','revision':self.s.revision})
        self.assertEqual(self.s.require('completions',event['id'])['date'],august)

    def test_pdf_pages_and_text(self):
        for n in range(21):self.make_card(str(n))
        pdf=s13_pdf(self.s.state(),2027);self.assertTrue(pdf.startswith(b'%PDF-1.4'));self.assertIn(b'/Count 2',pdf);self.assertIn(b'2026/2027',pdf)
    def test_areas_can_be_removed_without_deleting_cards(self):
        a=self.s.mutate('area.save',{'name':'Eksempelby by'})['id'];c=self.make_card(area_id=a)
        self.s.mutate('area.delete',{'id':a});self.assertEqual(self.s.get('cards',c)['area_id'],'')
    def test_invalid_map_and_polygon_rejected(self):
        c=self.make_card()
        with self.assertRaises(ValueError):self.s.mutate('map.save',{'image':'data:image/svg+xml;base64,SGVsbG8='})
        with self.assertRaises(ValueError):self.s.mutate('map.outline',{'card_id':c,'points':[[float('nan'),0],[0,3],[3,0]]})
    def test_unknown_extension_fields_preserved(self):
        c=self.make_card();item=self.s.get('cards',c);item['future_field']={'version':2}
        with self.s.transaction():self.s.put('cards',item)
        self.s.mutate('card.save',dict(item,name='Nyt navn'))
        self.assertEqual(self.s.get('cards',c)['future_field'],{'version':2})

    def test_area_recovery_respects_new_assignment(self):
        a=self.s.mutate('area.save',{'name':'Eksempelby by'})['id'];b=self.s.mutate('area.save',{'name':'Eksempelby land'})['id']
        c=self.make_card('120',area_id=a);d=self.make_card('121',area_id=a)
        deletion=self.s.mutate('area.delete',{'id':a})
        with self.assertRaises(ValueError):self.s.mutate('area.save',{'name':'Eksempelby by'})
        self.s.mutate('card.save',dict(self.s.get('cards',d),area_id=b))
        self.s.mutate('restore',deletion)
        self.assertEqual(self.s.get('cards',c)['area_id'],a);self.assertEqual(self.s.get('cards',d)['area_id'],b)
    def test_new_empty_module_does_not_replace_existing_data(self):
        c=self.make_card();l=self.issue(c,True);self.s.close()
        (Path(self.tmp.name)/'ib.sqlite3').unlink()
        self.s=Store(self.tmp.name)
        self.assertEqual(self.s.active_loan(c)['id'],l);self.assertEqual(self.s.all('ib'),[])
    def test_unknown_database_format_stops_before_any_creation(self):
        import sqlite3
        with tempfile.TemporaryDirectory() as other:
            path=Path(other)/'kort.sqlite3'
            db=sqlite3.connect(path);db.execute('PRAGMA user_version=9');db.commit();db.close();before=path.read_bytes()
            with self.assertRaises(RuntimeError):Store(other)
            self.assertEqual(path.read_bytes(),before);self.assertEqual(len(list(Path(other).glob('*.sqlite3'))),1)
    def test_s13_does_not_show_later_year_completion(self):
        state={'cards':[{'id':'c','number':'120','last_completed':'2026-10-01'}], 'publishers':[{'id':'p','name':'Testperson'}],
            'loans':[{'id':'l','card_id':'c','publisher_id':'p','assigned':'2026-07-01','cycle_start':'2026-07-01','returned':'2026-10-01'}],
            'completions':[{'id':'e','card_id':'c','loan_id':'l','assigned':'2026-07-01','date':'2026-10-01','previous_completed':'2025-05-01'}]}
        rows=allocation_rows(state,2026)
        self.assertIsNone(rows[0]['allocations'][0]['completed']);self.assertEqual(rows[0]['previous'],'2025-05-01')

if __name__=='__main__':unittest.main()
