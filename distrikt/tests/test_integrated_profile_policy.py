"""Offline regressions for the combined task/role and area-colour changes."""
import sys
import tempfile
import unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'app'))
from store import Store
from profile_policy import mutation, state_for
from profile_edits import capture, ReviewedMutation


class IntegratedPolicyTests(unittest.TestCase):
    def test_task_undo_checks_ownership_without_breaking_state_reads(self):
        with tempfile.TemporaryDirectory() as root:
            store = Store(root)
            self.addCleanup(store.close)
            card = store.mutate('card.save', {'number': 'F1', 'temporary': True})['id']
            note = store.mutate('note.save', {'card_id': card, 'text': 'Fictional task'})['id']
            store.mutate('note.resolve', {'id': note, 'resolved': True})
            store._undo['actor_id'] = 'user-fictional'
            user = {'id': 'user-fictional', 'permissions': {'notes.view', 'notes.complete'}}
            mutation(user, 'workflow.undo', {}, store)
            with self.assertRaises(PermissionError):
                mutation(dict(user, id='user-other'), 'workflow.undo', {}, store)

    def test_card_readers_receive_area_colours_without_settings_access(self):
        with tempfile.TemporaryDirectory() as root:
            store = Store(root)
            self.addCleanup(store.close)
            store.mutate('area.save', {'name': 'Fictional area', 'map_color': '#123456'})
            raw = dict(store.state(), beta=True, address_task={})
            user = {'id': 'user-fictional', 'name': 'Fictional', 'onboarded': True,
                    'revision': 1, 'permissions': {'cards.view'}}
            result = state_for(raw, user)
            self.assertEqual(result['areas'][0]['map_color'], '#123456')
            self.assertNotIn('overdue_message_template', result['settings'])

    def test_overdue_contact_and_templates_are_permission_filtered(self):
        from profile_workspace import can_view_conflict_field
        with tempfile.TemporaryDirectory() as root:
            store=Store(root)
            self.addCleanup(store.close)
            person=store.mutate('publisher.save',{'name':'Fiktiv','contact_phone':'+4512345678'})['id']
            store.mutate('settings.save',{'overdue_message_row_template':'{kortnummer}','overdue_message_templates':[{'name':'Fiktiv','body':'{kort}','row':'{kortnummer}'}]})
            raw=dict(store.state(),beta=True,address_task={})
            user={'id':'fictional','name':'Fiktiv','onboarded':True,'revision':1,'permissions':{'publishers.view'}}
            self.assertNotIn('contact_phone',state_for(raw,user)['publishers'][0])
            self.assertNotIn('overdue_message_templates',state_for(raw,user)['settings'])
            self.assertFalse(can_view_conflict_field(user,'publishers','contact_phone'))
            loan_reader=dict(user,permissions={'publishers.view','loans.view'})
            self.assertNotIn('contact_phone',state_for(raw,loan_reader)['publishers'][0])
            self.assertFalse(can_view_conflict_field(loan_reader,'publishers','contact_phone'))
            viewer=dict(user,permissions={'publishers.view','loans.view','publishers.phone_view'})
            self.assertEqual(state_for(raw,viewer)['publishers'][0]['contact_phone'],'+4512345678')
            self.assertEqual(state_for(raw,viewer)['settings']['overdue_message_row_template'],'{kortnummer}')
            self.assertTrue(can_view_conflict_field(viewer,'publishers','contact_phone'))
            with self.assertRaises(PermissionError):mutation(viewer,'publisher.phone.add',{'id':person,'contact_phone':'+4512345678'},store)
            mutation(dict(viewer,permissions={'publishers.view','publishers.phone','loans.view'}),'publisher.phone.add',{'id':person,'contact_phone':'+4512345678'},store)
            with self.assertRaises(PermissionError):mutation(viewer,'loan.reminder.add',{},store)
            mutation(dict(viewer,permissions={'cards.view','publishers.view','loans.view','loans.reminders'}),'loan.reminder.add',{},store)
            desk=dict(viewer,desk_only=True,permissions={'publishers.view','loans.view','publishers.manage'})
            self.assertNotIn('contact_phone',state_for(raw,desk)['publishers'][0])
            self.assertFalse(can_view_conflict_field(desk,'publishers','contact_phone'))
            with self.assertRaises(PermissionError):
                mutation(desk,'publisher.save',{'id':person,'contact_phone':'+4512345678'},store)
            with self.assertRaises(PermissionError):mutation(desk,'publisher.phone.add',{'id':person,'contact_phone':'+4512345678'},store)
            base=capture(store)
            store.mutate('publisher.save',{'id':person,'name':'Fiktiv','contact_phone':'+4587654321'})
            store.mutate('publisher.save',{'id':person,'name':'Fiktiv ny','contact_phone':'+45 12 34 56 78'},review=ReviewedMutation(base,'fictional'))
            self.assertEqual(store.require('publishers',person)['contact_phone'],'+4587654321')

    def test_workflow_settings_follow_profile_access_and_remain_reviewable(self):
        with tempfile.TemporaryDirectory() as root:
            store = Store(root)
            self.addCleanup(store.close)
            store.mutate('settings.save', {'history_years': 5, 'overdue_message_template': 'Fictional {kort}'})
            user = {'id': 'user-fictional', 'name': 'Fictional', 'onboarded': True, 'revision': 1}
            raw = dict(store.state(), beta=True, address_task={})
            admin = state_for(raw, dict(user, permissions={'settings.manage'}))
            self.assertEqual(admin['settings']['history_years'], 5)
            self.assertEqual(admin['settings']['overdue_message_template'], 'Fictional {kort}')
            viewer = state_for(raw, dict(user, permissions={'publishers.view', 'loans.view'}))
            self.assertEqual(viewer['settings']['overdue_message_template'], 'Fictional {kort}')
            reader = state_for(raw, dict(user, permissions={'history.view'}))
            self.assertEqual(reader['settings']['history_years'], 5)
            self.assertNotIn('overdue_message_template', reader['settings'])
            for field, first, second in [('history_years', 6, 7),
                                        ('overdue_message_template', 'First {kort}', 'Second {kort}')]:
                base = capture(store)
                store.mutate('settings.save', {field: first})
                review = ReviewedMutation(base, 'user-fictional')
                store.mutate('settings.save', {field: second}, review=review)
                self.assertEqual([row['field'] for row in review.conflicts], [field])
                self.assertEqual(store.require('settings', 'config')[field], second)
                self.assertEqual(review.conflicts[0]['saved']['value'], first)
                self.assertEqual(review.conflicts[0]['incoming']['value'], second)


if __name__ == '__main__':
    unittest.main()
