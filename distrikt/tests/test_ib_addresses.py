"""Exact local IB selection; fictional cards/units in temporary databases."""
import sys
import tempfile
import unittest
from pathlib import Path
from datetime import date
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'app'))
from store import Store

class IBAddressTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.s=Store(self.tmp.name)
        records=[dict(id='unit-a',entity='address',road='Eksempelvej',number='42B',floor='1',door='tv',postcode='9999',lng=10,lat=55,count=1),dict(id='unit-b',entity='address',road='Eksempelvej',number='42B',floor='1',door='th',postcode='9999',lng=10,lat=55,count=1),dict(id='neighbor',entity='address',road='Anden vej',number='9',postcode='9999',lng=10.01,lat=55.01,count=1)]
        self.s.mutate('geo.import',{'records':records,'source':'Fiktive testdata'})
        self.c=self.s.mutate('geo.assign',{'address_ids':['unit-a','unit-b'],'number':'120'})['id']
        self.s.mutate('revision.approve',{'card_id':self.c,'side':'front'})
        self.s.mutate('revision.approve',{'card_id':self.c,'side':'back'})
    def tearDown(self):self.s.close();self.tmp.cleanup()
    def save(self,**extra):
        payload={'card_id':self.c,'address_id':'unit-a','road':'Wrong input ignored','number':'999','date':date.today().isoformat()};payload.update(extra)
        return self.s.mutate('ib.save',payload)
    def test_exact_apartment_canonicalized_without_changing_counts_or_front(self):
        before=self.s.get('cards',self.c);result=self.save();ib=self.s.get('ib',result['id']);after=self.s.get('cards',self.c)
        self.assertEqual(ib['address_id'],'unit-a');self.assertEqual(ib['road'],'Eksempelvej');self.assertEqual(ib['number'],'42B, 1 tv')
        self.assertEqual(before['addresses'],after['addresses']);self.assertEqual(before['geo_addresses'],after['geo_addresses'])
        self.assertFalse(after['front_revision']);self.assertTrue(after['back_revision'])
        self.s.close();self.s=Store(self.tmp.name);self.assertEqual(self.s.get('ib',result['id']),ib)
        self.assertEqual(len(list(Path(self.tmp.name).glob('*.sqlite3'))),11)
    def test_foreign_address_and_duplicate_are_rejected_atomically(self):
        before=self.s.get('cards',self.c)
        with self.assertRaisesRegex(ValueError,'ikke på'):self.save(address_id='neighbor')
        self.assertEqual(self.s.all('ib'),[]);self.assertEqual(self.s.get('cards',self.c),before)
        result=self.save()
        with self.assertRaisesRegex(ValueError,'allerede'):self.save()
        self.save(id=result['id']);self.assertEqual(len(self.s.all('ib')),1)
        self.save(address_id='unit-b');self.assertEqual(len(self.s.all('ib')),2)
    def test_danish_manual_postcode_still_requires_four_digits(self):
        with self.assertRaisesRegex(ValueError, 'fire cifre'):
            self.save(address_id='',road='Eksempelvej',number='42B',postcode='1234 AB')
        self.assertEqual(self.s.all('ib'), [])

    def test_manual_edit_clears_old_binding_and_temporary_cards_remain_supported(self):
        result=self.save()
        self.save(id=result['id'],address_id='',road='Eksempelvej',number='42B')
        self.assertNotIn('address_id',self.s.get('ib',result['id']))
        temporary=self.s.mutate('card.save',{'number':'584','temporary':True})['id']
        ib=self.s.mutate('ib.save',{'card_id':temporary,'road':'Fysisk kortvej','number':'1A','date':date.today().isoformat()})['id']
        self.assertEqual(self.s.get('ib',ib)['number'],'1A')

class IBBulkSuggestionsTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.store = Store(self.tmp.name)
        self.addCleanup(self.store.close)
        records = [
            dict(id=ident, road='Prøvevej', number=number, postcode='9999', lng=10, lat=55, **unit)
            for ident, number, unit in [
                ('house', '1A', {}), ('other-house', '2', {}),
                ('left', '3', {'floor': 'st', 'door': 'tv'}),
                ('right', '3', {'floor': 'st', 'door': 'th'}),
                ('retired', '4', {}), ('outside', '5', {}),
            ]
        ]
        self.store.mutate('geo.import', {'records': records, 'source': 'DAR / Datafordeleren'})
        self.card = self.store.mutate('geo.assign', {'number': '303', 'address_ids': [
            'house', 'other-house', 'left', 'right', 'retired',
        ]})['id']
        row = self.store.get('geo', 'retired')
        row['retired'] = True
        with self.store.transaction():
            self.store.put('geo', row)

    def manual(self, number, **extra):
        return self.store.mutate('ib.save', {'card_id': self.card, 'road': 'prøvevej',
            'number': number, 'date_text': 'marts 2024', **extra})['id']

    def preview(self):
        return self.store.mutate('ib.bulk.preview', {'card_id': self.card})

    def apply(self, plan, selected):
        return self.store.mutate('ib.bulk.apply', {
            'card_id': self.card, 'expected': plan['expected'], 'selected': selected,
        })

    def test_apply_selected_side_by_side_and_undo(self):
        house = self.manual('1a')
        keep = self.manual('2')
        unit = self.manual('3, st. tv')
        for number in ('3', '4', '5'):
            self.manual(number)
        for side in ('front', 'back'):
            self.store.mutate('revision.approve', {'card_id': self.card, 'side': side})
        revision = self.store.revision
        plan = self.preview()
        self.assertEqual(self.store.revision, revision)
        selected = {row['id']: row for row in plan['rows'] if row['selectable']}
        self.assertEqual(set(selected), {house, keep, unit})
        self.assertEqual(selected[house]['before'], 'prøvevej 1a')
        self.assertEqual(selected[house]['after'], 'Prøvevej 1A · 9999')
        kept_item = self.store.get('ib', keep)
        self.assertEqual(self.apply(plan, [house, unit]), {'count': 2})
        linked = self.store.get('ib', unit)
        self.assertEqual((linked['number'], linked['address_id'], linked['date_text']),
                         ('3, st tv', 'left', 'marts 2024'))
        self.assertEqual(self.store.get('ib', keep), kept_item)
        self.assertTrue(self.store.get('cards', self.card)['back_revision'])
        self.assertFalse(self.store.get('cards', self.card)['front_revision'])
        self.store.mutate('workflow.undo', {})
        self.assertNotIn('address_id', self.store.get('ib', unit))
        self.assertFalse(self.store.get('cards', self.card)['back_revision'])

    def test_spelling_variants_and_fuzzy_match_review(self):
        from ib_address_suggestions import road_score
        self.assertEqual(road_score('Fiktivgård', 'Fiktivgaard'),100)
        self.assertEqual(road_score('A.B. Prøve Vej','A. B. Prøvevej'),100)
        self.assertGreaterEqual(road_score('Prøvevje','Prøvevej'),80)
        self.assertLess(road_score('Heltandenvej','Prøvevej'),80)
        typo=self.manual('1a',road='Prøvevje')
        exact=self.manual('2',road='PRØVE VEJ.')
        wrong_unit=self.manual('3, st mf',road='Prøvevje')
        wrong_post=self.manual('3 st tv',road='Prøvevje',postcode='9998')
        plan=self.preview()
        rows={row['id']:row for row in plan['rows']}
        self.assertTrue(rows[typo]['selectable'])
        self.assertTrue(80<=rows[typo]['match_score']<100)
        self.assertEqual(rows[exact]['match_score'],100)
        self.assertFalse(rows[wrong_unit]['selectable'])
        self.assertFalse(rows[wrong_post]['selectable'])
        global_plan=self.store.mutate('ib.global.preview',{})
        self.assertEqual(global_plan['matches'],1)
        self.apply(plan,[typo])
        self.assertEqual(self.store.get('ib',typo)['address_id'],'house')
        self.assertEqual(self.store.get('ib',typo)['date_text'],'marts 2024')

    def test_configurable_threshold_and_stale_approval(self):
        ident=self.manual('1a',road='Prøvevje')
        self.assertFalse(next(r for r in self.preview()['rows'] if r['id']==ident)['auto_selected'])
        for invalid in (79,100,True,80.5,'85'):
            with self.assertRaises(ValueError):
                self.store.mutate('settings.save',{'ib_auto_match_threshold':invalid})
        self.store.mutate('settings.save',{'ib_auto_match_threshold':85})
        plan=self.store.mutate('ib.global.preview',{})
        self.assertEqual((plan['threshold'],plan['matches']),(85,1))
        self.assertTrue(next(r for r in self.preview()['rows'] if r['id']==ident)['auto_selected'])
        self.store.mutate('settings.save',{'ib_auto_match_threshold':99})
        with self.assertRaises(ValueError):
            self.store.mutate('ib.global.apply',{'expected':plan['expected'],'count':1,'confirm':'GODKEND SIKRE IB'})
        self.assertNotIn('address_id',self.store.get('ib',ident))
        self.store.mutate('settings.save',{'ib_auto_match_threshold':80})
        plan=self.store.mutate('ib.global.preview',{})
        self.store.mutate('ib.global.apply',{'expected':plan['expected'],'count':1,'confirm':'GODKEND SIKRE IB'})
        self.assertEqual(self.store.get('ib',ident)['address_id'],'house')

    def test_unique_above_95_percent_approved_in_global_batch(self):
        name='Langfiktivprøvegadenavn'
        self.store.mutate('geo.import',{'source':'DAR / Datafordeleren','records':[
            dict(id='long-road',road=name,number='19',postcode='9999',lng=10,lat=55)]})
        card_id=self.store.mutate('geo.assign',{'number':'F404','address_ids':['long-road']})['id']
        ident=self.store.mutate('ib.save',{'card_id':card_id,'road':name[:-1]+'m',
            'number':'19','date_text':'2024'})['id']
        plan=self.store.mutate('ib.global.preview',{})
        self.assertEqual(plan['matches'],1)
        self.store.mutate('ib.global.apply',{'expected':plan['expected'],'count':1,'confirm':'GODKEND SIKRE IB'})
        self.assertEqual(self.store.get('ib',ident)['address_id'],'long-road')
        self.assertEqual(self.store.get('ib',ident)['date_text'],'2024')

    def test_nearly_equal_road_candidates_stay_manual(self):
        self.store.mutate('geo.import',{'source':'DAR / Datafordeleren','records':[
            dict(id='similar',road='Prøvevag',number='2',postcode='9999',lng=10,lat=55)]})
        with self.store.transaction():
            card=self.store.require('cards',self.card)
            card['geo_addresses'].append(self.store.get('geo','similar'))
            card['address_ids'].append('similar')
            self.store.put('cards',card)
        ident=self.manual('2',road='Prøveveg')
        row=next(r for r in self.preview()['rows'] if r['id']==ident)
        self.assertFalse(row['selectable'])

    def test_stale_and_unapproved_rows_cannot_change_anything(self):
        chosen = self.manual('1a')
        unknown = self.manual('5')
        plan = self.preview()
        with self.assertRaisesRegex(ValueError, 'gyldigt DAR'):
            self.apply(plan, [chosen, unknown])
        self.manual('2')
        with self.assertRaisesRegex(ValueError, 'ændret'):
            self.apply(plan, [chosen])
        self.assertNotIn('address_id', self.store.get('ib', chosen))

    def test_matching_one_unit_respects_existing_registration_and_postcode(self):
        self.store.mutate('ib.save', {'card_id': self.card, 'address_id': 'house', 'date_text': '2024'})
        self.manual(' 1 a')
        self.manual('2', postcode='9998')
        self.manual('3 st tv')
        self.manual('3, st tv')
        self.assertFalse(any(row['selectable'] for row in self.preview()['rows']))


class IBGlobalSuggestionsTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.store = Store(self.temp.name)
        self.addCleanup(self.store.close)
        self.store.mutate('geo.import', {'source':'DAR / Datafordeleren','records':[
            {'id': 'a', 'road': 'Prøvevej', 'number': '1', 'postcode': '9999',
             'lng': 10, 'lat': 55, 'count': 1},
            {'id': 'b', 'road': 'Prøvevej', 'number': '2', 'postcode': '9999',
             'lng': 10, 'lat': 55, 'count': 1},
            {'id': 'c', 'road': 'Andenvej', 'number': '4', 'postcode': '9999',
             'lng': 10, 'lat': 55, 'count': 1},
            {'id': 'left', 'road': 'Prøvevej', 'number': '3',
             'floor': 'st', 'door': 'tv', 'postcode': '9999',
             'lng': 10, 'lat': 55, 'count': 1},
            {'id': 'right', 'road': 'Prøvevej', 'number': '3',
             'floor': 'st', 'door': 'th', 'postcode': '9999',
             'lng': 10, 'lat': 55, 'count': 1},
        ]})
        self.first = self.store.mutate('geo.assign', {
            'number':'101', 'address_ids':['a','b','left','right']})['id']
        self.second = self.store.mutate('geo.assign', {
            'number':'102','address_ids':['c']})['id']

    def manual(self, card_id, road, number, **extra):
        return self.store.mutate('ib.save', {
            'card_id': card_id, 'road': road, 'number': number,
            'date_text':'marts 2024', **extra})['id']

    def plan(self):
        return self.store.mutate('ib.global.preview', {})

    def apply(self, plan, **changes):
        return self.store.mutate('ib.global.apply', {
            'expected': plan['expected'], 'count': plan['matches'],
            'confirm':'GODKEND SIKRE IB', **changes})

    def test_global_approves_only_exact_unlinked_across_cards_and_can_undo(self):
        matched_a=self.manual(self.first,'Prøvevej','1')
        mismatched=self.manual(self.first,'Prøvevej','2',postcode='9998')
        ambiguous=self.manual(self.first,'Prøvevej','3')
        matched_b=self.manual(self.second,'Andenvej','4')
        unknown=self.manual(self.second,'Andenvej','99')
        before={id:self.store.get('ib',id) for id in
                (matched_a,mismatched,ambiguous,matched_b,unknown)}
        self.store.mutate('revision.approve',{'card_id':self.first,'side':'front'})
        self.store.mutate('revision.approve',{'card_id':self.second,'side':'front'})
        revision=self.store.revision
        plan=self.plan()
        self.assertEqual(self.store.revision,revision)
        self.assertEqual((plan['matches'],plan['remaining']),(2,3))
        self.assertEqual({row['number']:(row['matches'],row['remaining'])
                          for row in plan['cards']},{'101':(1,2),'102':(1,1)})
        self.assertEqual(self.apply(plan),{'count':2,'remaining':3,'cards':2})
        self.assertEqual(self.store.get('ib',matched_a)['address_id'],'a')
        self.assertEqual(self.store.get('ib',matched_b)['address_id'],'c')
        for ident in (matched_a,matched_b):
            self.assertEqual(self.store.get('ib',ident)['date_text'],'marts 2024')
        for ident in (mismatched,ambiguous,unknown):
            self.assertEqual(self.store.get('ib',ident),before[ident])
        self.assertFalse(self.store.get('cards',self.first)['front_revision'])
        self.assertFalse(self.store.get('cards',self.second)['front_revision'])
        self.assertTrue(self.store.get('cards',self.first)['back_revision'])
        self.assertTrue(self.store.get('cards',self.second)['back_revision'])
        self.store.mutate('workflow.undo',{})
        for ident,original in before.items():
            self.assertEqual(self.store.get('ib',ident),original)

    def test_stale_count_and_missing_confirmation_never_partially_update(self):
        safe=self.manual(self.first,'Prøvevej','1')
        plan=self.plan()
        self.assertEqual(plan['matches'],1)
        with self.assertRaisesRegex(ValueError,'Bekræft'):
            self.apply(plan,confirm='')
        with self.assertRaisesRegex(ValueError,'ændret'):
            self.apply(plan,count=2)
        self.manual(self.second,'Andenvej','4')
        with self.assertRaisesRegex(ValueError,'ændret'):
            self.apply(plan)
        self.assertNotIn('address_id',self.store.get('ib',safe))
        fresh=self.plan()
        self.assertEqual(fresh['matches'],2)

    def test_global_action_requires_ib_bulk_permission(self):
        from profile_policy import mutation
        reader={'permissions':{'cards.view','ib.view'},'desk_only':False}
        writer={'permissions':{'cards.view','ib.view','ib.bulk'},'desk_only':False}
        for action in ('ib.global.preview','ib.global.apply'):
            with self.assertRaises(PermissionError):
                mutation(reader,action,{},self.store)
            mutation(writer,action,{},self.store)

if __name__=='__main__':unittest.main()
