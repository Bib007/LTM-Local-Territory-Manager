"""Independent physical S-12 entries; exclusively fictional addresses."""
import sys
import tempfile
import unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'app'))
from store import Store
from front_labels import token
from overture_licenses import check_output, card_notices
from profile_policy import state_for
from geography import street_rows


class ManualOverturePrint(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.store=Store(self.tmp.name)
        self.id=self.store.mutate('card.save',{'number':'FICT-101','temporary':True})['id']
        self.geo={'id':'overture:fictional','entity':'address','source':'Overture Maps','road':'Kildeprøvevej','number':'7','postcode':'99999','country_code':'NO','count':1,'type':'Hus','lng':10.0,'lat':60.0,'provenance':[{'dataset':'no/countrywide','license':'CC-BY-4.0'}]}
        self.set_geo([self.geo])
        self.rows=[{'road':'Uafhængig prøvevej','numbers':'1–9','count':5},{'road':'Prøvesti','numbers':'hele vejen','count':None}]
    def tearDown(self):self.store.close();self.tmp.cleanup()
    def set_geo(self,rows,ids=None):
        with self.store.transaction():
            c=self.store.require('cards',self.id)
            c.update(geo_addresses=rows,address_ids=ids if ids is not None else [a['id'] for a in rows],addresses=street_rows(rows),temporary=False)
            self.store.put('cards',c)
    def view(self):return next(c for c in self.store.state()['cards'] if c['id']==self.id)
    def save(self,rows,independent=True,expected=None):
        return self.store.mutate('card.front_labels.save',{'card_id':self.id,'expected_token':self.view()['front_labels_token'] if expected is None else expected,'manual_print_rows':rows,'independent':independent})
    def test_real_state_token_matches_stored_addresses_before_permission_projection(self):
        before=self.view()
        stored=self.store.require('cards',self.id)
        self.assertTrue(before['geo_addresses'][0]['clean_print'] is False)
        self.assertEqual(before['front_labels_token'],token(stored))
        self.save(self.rows,expected=before['front_labels_token'])
        saved=self.view()
        self.assertEqual(saved['manual_print_rows'][0]['count'],5)
        self.set_geo([dict(self.geo,number='17')])
        with self.assertRaises(ValueError):self.save([],expected=saved['front_labels_token'])
        self.assertEqual(self.view()['manual_print_rows'],saved['manual_print_rows'])
        self.save([],expected=self.view()['front_labels_token'])
        self.assertEqual(self.view()['manual_print_rows'],[])

    def test_separate_rows_change_front_token_and_keep_digital_data(self):
        before=self.view();self.assertTrue(before['overture_print_blocked'])
        notices=card_notices(self.store.require('cards',self.id));self.assertTrue(notices)
        self.save(self.rows);after=self.view()
        self.assertEqual(after['manual_print_rows'][0]['road'],self.rows[0]['road'])
        self.assertTrue(after['manual_print_rows'][1]['count_unknown'])
        self.assertEqual(before['front_addresses'],after['front_addresses'])
        self.assertEqual(before['geo_addresses'],after['geo_addresses'])
        self.assertEqual(before['addresses'],after['addresses'])
        self.assertTrue(after['overture_print_blocked']);self.assertTrue(after['front_revision'])
        self.assertNotEqual(before['front_print_token'],after['front_print_token'])
        self.assertEqual(before['back_print_token'],after['back_print_token'])
        self.assertEqual(notices,card_notices(self.store.require('cards',self.id)))
        with self.assertRaises(ValueError):check_output([self.store.require('cards',self.id)])
        with self.assertRaises(ValueError):self.save([],expected=before['front_labels_token'])
        self.set_geo([dict(self.geo,number='17')]);self.assertEqual(self.view()['manual_print_rows'],after['manual_print_rows'])
        self.save([]);self.assertEqual(self.view()['manual_print_rows'],[]);self.assertTrue(self.view()['overture_print_blocked'])
    def test_requires_independent_confirmation_and_valid_rows(self):
        for rows,confirmed in [(self.rows,False),([dict(self.rows[0],count=True)],True),([dict(self.rows[0],count=-1)],True),([dict(self.rows[0],road='bad\nroad')],True),([dict(self.rows[0],source_ids=['x'])],True)]:
            with self.subTest(rows=rows,confirmed=confirmed),self.assertRaises(ValueError):self.save(rows,confirmed)
        self.assertFalse(self.view().get('manual_print_rows'))
    def test_gate_linked_missing_and_mixed_sources_and_profile(self):
        self.set_geo([],['overture:missing']);self.assertTrue(self.view()['overture_print_blocked'])
        self.set_geo([self.geo]);self.save(self.rows)
        user={'id':'fictional','name':'Fictional','permissions':{'cards.view','cards.front_text'},'onboarded':True,'revision':1,'desk_only':True}
        c=state_for(dict(self.store.state(),beta=False),user)['cards'][0]
        self.assertTrue(c['overture_print_blocked']);self.assertTrue(c['manual_print_rows']);self.assertNotIn('geo_addresses',c)
        free=dict(self.geo,id='overture:free',country_code='NL',provenance=[{'dataset':'BAG Light','license':'CC0-1.0'}])
        self.set_geo([free,self.geo]);self.assertTrue(self.view()['overture_print_blocked'])
        self.set_geo([free]);self.assertFalse(self.view()['overture_print_blocked'])

    def test_manual_ib_print_is_separate_and_revision_bound(self):
        ident=self.store.mutate('ib.save',{'card_id':self.id,'address_id':self.geo['id'],'date_text':'2024'})['id']
        def row():return next(i for i in self.store.state()['ib'] if i['id']==ident)
        self.assertTrue(row()['ib_print_blocked']);before=self.view()['back_print_token']
        payload={'id':ident,'card_id':self.id,'address_id':self.geo['id'],'date_text':'2024',
                 'manual_print_road':'Uafhængig IB-vej','manual_print_number':'3B','manual_print_expected':before}
        with self.assertRaises(ValueError):self.store.mutate('ib.save',payload)
        self.store.mutate('ib.save',dict(payload,manual_print_independent='yes'))
        after=row();self.assertEqual(after['manual_ib_print'],{'road':'Uafhængig IB-vej','number':'3B'})
        self.assertEqual(after['road'],self.geo['road']);self.assertEqual(after['address_id'],self.geo['id'])
        self.assertNotEqual(before,self.view()['back_print_token'])
        with self.assertRaises(ValueError):self.store.mutate('ib.save',dict(payload,manual_print_number='9',manual_print_independent='yes'))
        self.store.mutate('ib.save',{'id':ident,'card_id':self.id,'address_id':'','road':'Ny fiktiv vej','number':'9','date_text':'2024'})
        self.assertNotIn('manual_ib_print',row());self.assertTrue(row()['ib_print_blocked'])
        self.set_geo([]);self.assertTrue(row()['ib_print_blocked'])

    def test_clean_ib_needs_no_manual_print(self):
        free=dict(self.geo,id='overture:free',country_code='NL',provenance=[{'dataset':'BAG Light','license':'CC0-1.0'}])
        self.set_geo([free]);ident=self.store.mutate('ib.save',{'card_id':self.id,'address_id':free['id'],'date_text':'2024'})['id']
        row=next(i for i in self.store.state()['ib'] if i['id']==ident)
        self.assertFalse(row['ib_print_blocked']);self.assertNotIn('manual_ib_print',row)
        user={'id':'fictional','name':'Fictional','permissions':{'cards.view'},'onboarded':True,'revision':1,'desk_only':True}
        self.assertEqual(state_for(dict(self.store.state(),beta=False),user)['ib'],[])
