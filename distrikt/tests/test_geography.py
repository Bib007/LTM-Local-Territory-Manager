import io
import json
import math
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'app'))
from store import Store, MODULES
from geography import point_in_polygon, valid_polygon, in_number_range, format_numbers, enclosing_outline, utm32_to_wgs84, decode_dar
from geodata import Downloads

POLYGON=[[9.99,54.99],[10.02,54.99],[10.02,55.02],[9.99,55.02]]
def address(id='a',number='1',floor='',door='',lng=10,lat=55,**extra):
    return dict(id=id,entity='address',road='Eksempelvej',number=number,postcode='9999',floor=floor,door=door,lng=lng,lat=lat,**extra)
def dar_unit(id='unit',number='42',floor=None,door=None):
    return {'id_lokalid':id,'status':'3','etagebetegnelse':floor,'doerbetegnelse':door,'adressebetegnelse':'Fiktiv testadresse',
        'husnummer':{'id_lokalid':'house','husnummertekst':number,'vejnavn':'Eksempelvej','postnummer':{'postnr':'9999'},
            'adgangspunkt':{'geometri':{'crs':{'properties':{'name':'EPSG:25832'}},'coordinates':[500000,6094791.420874]}}}}

class GeometryTests(unittest.TestCase):
    def test_polygon_includes_edges_and_handles_concave_shape(self):
        self.assertTrue(point_in_polygon([10,55],POLYGON));self.assertTrue(point_in_polygon([9.99,55],POLYGON));self.assertFalse(point_in_polygon([10.5,55],POLYGON))
        shape=[[10,55],[10.02,55],[10.02,55.02],[10.01,55.01],[10,55.02]]
        self.assertFalse(point_in_polygon([10.01,55.018],shape));self.assertTrue(point_in_polygon([10.001,55.001],shape))
    def test_invalid_boundaries(self):
        for poly in [[[10,55],[10,55],[10,55]],[[10,55],[10.01,55.01],[10.02,55.02]],[[10,55],[10.02,55.02],[10,55.02],[10.02,55]],[[math.nan,55],[10,55],[10,55.1]]]:
            with self.assertRaises(ValueError):valid_polygon(poly)
    def test_letters_parity_and_exact_ranges(self):
        self.assertTrue(in_number_range('12B','1','12B'));self.assertFalse(in_number_range('12C','1','12B'))
        self.assertTrue(in_number_range('12C','1','12'));self.assertFalse(in_number_range('43','42','58','even'))
        self.assertTrue(in_number_range('42A','42','58','even'))
        with self.assertRaises(ValueError):in_number_range('42','58','42')
    def test_compact_first_last_number_format(self):
        self.assertEqual(format_numbers(['5','1','3']),'1–5 (ulige)');self.assertEqual(format_numbers(['2','4','6']),'2–6 (lige)')
        self.assertEqual(format_numbers(['1','3','7']),'1–3 & 7 (ulige)');self.assertEqual(format_numbers(['1A','1C']),'1A & 1C (ulige)')
        self.assertEqual(format_numbers(['1','2','3']),'2 (lige) & 1–3 (ulige)')
    def test_mixed_sides_letters_gaps_and_long_rows(self):
        from geography import street_rows
        numbers=['2','4','6','5A','7','9B','40','52']
        records=[address(str(i),n) for i,n in enumerate(numbers)]
        rows=street_rows(records)
        self.assertEqual([r['numbers'] for r in rows],['2–6 & 40 & 52 (lige)','5A & 7 & 9B (ulige)'])
        self.assertEqual(sum(r['count'] for r in rows),len(records))
        long=street_rows([address(str(i),str(i)+'A') for i in range(1,180,2)])
        self.assertTrue(all(len(r['numbers'])<=100 for r in long))
        self.assertEqual(sum(r['count'] for r in long),90)
        for i in range(1,180,2):self.assertIn(str(i)+'A',', '.join(r['numbers'] for r in long))
    def test_owner_disjoint_intervals(self):
        self.assertEqual(format_numbers(['20','22','24','28','30']),'20–24 & 28–30 (lige)')
        self.assertEqual(format_numbers(['36A','36B','36C','36E']),'36A–36C & 36E (lige)')
    def test_front_summary_ignores_internal_letters_but_splits_missing_bases(self):
        from geography import front_summaries
        numbers=['4A','4C','26A','26D']+[str(n) for n in range(2,53,2) if n not in (4,22,26,48)]
        units=[address(str(i),n) for i,n in enumerate(numbers)]
        units += [dict(address('odd'+str(i),n),road='Fictional Lane') for i,n in enumerate(['3','7','9A','9B'])]
        c={'geo_addresses':units};front_summaries([c])
        self.assertEqual([r['numbers'] for r in c['front_addresses']],['2–20 & 24–46 & 50–52 (lige)','3 & 7–9B (ulige)'])
        self.assertEqual(sum(r['count'] for r in c['front_addresses']),len(units))
        self.assertEqual(c['geo_addresses'],units)
        # Explicitly selected 22 joins the runs; letter variants never create a gap.
        c['geo_addresses']=units+[address('extra22','22')];front_summaries([c])
        self.assertEqual(c['front_addresses'][0]['numbers'],'2–46 & 50–52 (lige)')
        old={'geo_addresses':[{'id':'legacy'}],'addresses':[{'road':'Old road','numbers':'1-9'}]}
        front_summaries([old]);self.assertNotIn('front_addresses',old)
    def test_utm_and_outline(self):
        lng,lat=utm32_to_wgs84(500000,6094791.420874)
        self.assertAlmostEqual(lng,9,places=6);self.assertAlmostEqual(lat,55,places=6)
        for points in [[[10,55]],[[10,55],[10.001,55.001]],[[10,55],[10.001,55],[10,55.001]]]:
            shape=enclosing_outline(points)
            for p in points:self.assertTrue(point_in_polygon(p,shape))
    def test_dar_apartments_are_independent_units(self):
        units=decode_dar([dar_unit('u1'),dar_unit('u2',floor='1',door='tv')])
        self.assertEqual(len(units),2);self.assertEqual(units[1]['count'],1);self.assertEqual(units[1]['type'],'Lejlighed')
        closed=dar_unit('closed');closed['status']='4';self.assertEqual(decode_dar([closed]),[])

class GeoStorageTests(unittest.TestCase):
    def setUp(self):self.tmp=tempfile.TemporaryDirectory();self.s=Store(self.tmp.name)
    def tearDown(self):self.s.close();self.tmp.cleanup()
    def add(self,records):return self.s.mutate('geo.import',{'records':records,'source':'Test','label':'Fiktive adresser'})
    def test_auto_boundary_counts_all_units_and_skips_outside(self):
        self.add([address('a1','1'),address('a2','1',floor='1',door='tv'),address('a3','3'),address('out','5',lng=10.5)])
        preview=self.s.mutate('geo.preview',{'mode':'polygon','polygon':POLYGON});self.assertEqual(len(preview['addresses']),3);self.assertEqual(preview['visits'],3)
    def test_assign_keeps_loans_and_ib_and_enables_front_print(self):
        c=self.s.mutate('card.save',{'number':'120','temporary':True})['id'];p=self.s.mutate('publisher.save',{'name':'Testperson'})['id']
        l=self.s.mutate('loan.issue',{'card_id':c,'publisher_id':p,'date':'2026-01-01','initial':True})['id']
        ib=self.s.mutate('ib.save',{'card_id':c,'road':'Eksempelvej','number':'1','date':'2026-01-01'})['id']
        self.add([address('a1','1'),address('a3','3'),address('a5','5')]);self.s.mutate('geo.assign',{'card_id':c,'address_ids':['a1','a3','a5']})
        card=self.s.get('cards',c);self.assertFalse(card['temporary']);self.assertEqual(card['addresses'][0]['numbers'],'1–5 (ulige)');self.assertEqual(card['addresses'][0]['count'],3)
        self.assertEqual(self.s.active_loan(c)['id'],l);self.assertIsNotNone(self.s.get('ib',ib));self.assertTrue(card['front_revision']);self.assertTrue(card['geo_polygon'])
    def test_reopen_repairs_old_labels_without_losing_membership(self):
        self.add([address('a','5A'),address('b','7'),address('c','40')])
        ident=self.s.mutate('geo.assign',{'number':'F001','address_ids':['a','b','c']})['id']
        c=self.s.get('cards',ident);members=c['geo_addresses'];c['addresses']=[dict(c['addresses'][0],numbers='5A–40')]
        with self.s.transaction():self.s.put('cards',c)
        self.s.close();self.s=Store(self.tmp.name)
        fixed=self.s.get('cards',ident)
        self.assertEqual([r['numbers'] for r in fixed['addresses']],['40','5A & 7 (ulige)'])
        self.assertEqual(fixed['geo_addresses'],members);self.assertTrue(fixed['front_revision'])
        self.s.close();self.s=Store(self.tmp.name)
        self.assertEqual(self.s.get('cards',ident),fixed)
    def test_bulk_auto_assign_preserves_selection_and_rejects_stale_card(self):
        self.add([address('old','1'),address('new','2')])
        ident=self.s.mutate('geo.assign',{'number':'120','address_ids':['old'],'polygon':POLYGON})['id']
        before=self.s.get('cards',ident)
        expected={'polygon':before['geo_polygon'],'address_ids':before['address_ids'],'addresses':before['addresses']}
        data={'card_id':ident,'polygon':POLYGON,'address_ids':['old','new'],'auto_expected':expected}
        with self.assertRaisesRegex(ValueError,'Kortet er ændret'):
            self.s.mutate('geo.assign',dict(data,address_ids=['new']))
        self.assertEqual(self.s.get('cards',ident),before)
        self.s.mutate('geo.assign',data)
        after=self.s.get('cards',ident)
        self.assertEqual(set(after['address_ids']),{'old','new'})
        self.assertEqual(after['geo_polygon'],POLYGON)
        with self.assertRaisesRegex(ValueError,'Kortet er ændret'):
            self.s.mutate('geo.assign',data)
        self.assertEqual(self.s.get('cards',ident),after)

    def test_bulk_coordinate_assignment_keeps_original_points_without_creating_boundary(self):
        self.add([address('dar','1')])
        ident=self.s.mutate('card.save',{'number':'120','temporary':True})['id']
        before=self.s.get('cards',ident)
        original=[dict(address('f'*32,'1'),road='Tidligere vejnavn',numbers='1',type='Hus',count=1)]
        before['imported_addresses']=original
        before['addresses']=[{'road':'Tidligere vejnavn','numbers':'1','type':'Hus','count':1}]
        with self.s.transaction():self.s.put('cards',before)
        expected={'polygon':[],'address_ids':[],'addresses':before['addresses'],'imported_addresses':original}
        data={'card_id':ident,'polygon':[],'address_ids':['dar'],'auto_expected':expected}
        stale=dict(expected,imported_addresses=[])
        with self.assertRaisesRegex(ValueError,'Kortet er ændret'):
            self.s.mutate('geo.assign',dict(data,auto_expected=stale))
        self.s.mutate('geo.assign',data)
        after=self.s.get('cards',ident)
        self.assertEqual(after['imported_addresses'],original)
        self.assertEqual(after['geo_polygon'],[])
        self.assertEqual(after['address_ids'],['dar'])
        self.assertEqual(after['addresses'][0]['road'],'Eksempelvej')

    def test_partial_coordinate_assignment_keeps_unmatched_street_rows(self):
        self.s.mutate('geo.import',{'records':[address('dar','1')],'source':'DAR','label':'Fiktive adresser'})
        ident=self.s.mutate('card.save',{'number':'120','temporary':True})['id']
        before=self.s.get('cards',ident)
        a=dict(address('a'*32,'1'),numbers='1',count=1,type='Hus')
        b=dict(address('b'*32,'9'),numbers='9',count=1,type='Hus',lng=None,lat=None)
        before['imported_addresses']=[a,b]
        before['addresses']=[{'road':'Eksempelvej','numbers':'1 & 9 (ulige)','type':'Hus','count':2}]
        with self.s.transaction():self.s.put('cards',before)
        expected={'polygon':[],'address_ids':[],'addresses':before['addresses'],'imported_addresses':[a,b]}
        self.s.mutate('geo.assign',{'card_id':ident,'polygon':[],'address_ids':['dar'],'auto_expected':expected,'coordinate_bulk':True})
        after=self.s.get('cards',ident)
        self.assertEqual(after['address_ids'],['dar'])
        self.assertEqual(after['imported_addresses'],[a,b])
        self.assertEqual(after['coordinate_review'],[{'id':b['id'],'reason':'Mangler koordinater'}])
        self.assertEqual(sum(r['count'] for r in after['addresses']),2)
        self.s.close();self.s=Store(self.tmp.name)
        self.assertEqual(self.s.get('cards',ident)['addresses'],after['addresses'])

    def test_range_new_card_and_conflict_reservation(self):
        self.add([address('a42','42'),address('a42b','42B'),address('a43','43'),address('a58','58')])
        p=self.s.mutate('geo.preview',{'mode':'range','road':'Eksempelvej','postcode':'9999','from':'42','to':'58','parity':'even'})
        self.assertEqual(len(p['addresses']),3)
        c=self.s.mutate('geo.assign',{'number':'120','address_ids':['a42','a42b']})['id']
        with self.assertRaises(ValueError):self.s.mutate('geo.assign',{'number':'121','address_ids':['a42']})
        self.assertEqual(len(self.s.all('cards')),1)
        self.s.mutate('delete',{'module':'cards','id':c})
        self.assertNotIn('card_id',self.s.geo_state()['status']['a42'])
        self.s.mutate('geo.assign',{'number':'121','address_ids':['a42']})
    def test_duplicate_import_ids_do_not_inflate_units(self):
        self.add([address('a','1'),address('same-physical-unit','1')]);self.assertEqual(self.s.geo_info()['addresses'],1);result=self.s.mutate('geo.assign',{'number':'120','address_ids':['a','a']})
        self.assertEqual(result['visits'],1)
    def test_bulk_ignore_has_one_shared_reason_and_is_atomic(self):
        self.add([address('a','1'),address('b','2'),address('c','3')])
        self.s.mutate('geo.assign',{'number':'120','address_ids':['c']})
        for invalid in (['a','c'],['a','missing'],['a','a'],[]):
            with self.assertRaises((ValueError,KeyError)):
                self.s.mutate('ignore.save',{'address_ids':invalid,'reason':'Fiktiv fælles note'})
            self.assertEqual(self.s.all('ignored'),[])
        result=self.s.mutate('ignore.save',{'address_ids':['a','b'],'reason':'Fiktiv fælles note'})
        self.assertEqual(result['count'],2)
        self.assertEqual({i['address_id']:i['reason'] for i in self.s.all('ignored')},{'a':'Fiktiv fælles note','b':'Fiktiv fælles note'})
        self.assertEqual(len({i['date'] for i in self.s.all('ignored')}),1)
        self.assertEqual(self.s.mutate('geo.preview',{'address_ids':['a','b']})['ignored'],['a','b'])
        with self.assertRaises(ValueError):
            self.s.mutate('ignore.save',{'address_ids':['a','b'],'reason':'Må ikke overskrive'})
        self.assertTrue(all(i['reason']=='Fiktiv fælles note' for i in self.s.all('ignored')))

    def test_ignore_and_recovery_are_local(self):
        self.add([address()]);self.s.mutate('ignore.save',{'address_id':'a','reason':'Transformerstation'})
        preview=self.s.mutate('geo.preview',{'address_ids':['a']});self.assertEqual(preview['ignored'],['a'])
        with self.assertRaises(ValueError):self.s.mutate('geo.assign',{'number':'120','address_ids':['a']})
        item=self.s.all('ignored')[0];deletion=self.s.mutate('delete',{'module':'ignored','id':item['id']});self.assertEqual(self.s.all('ignored'),[])
        self.s.mutate('restore',deletion);self.assertEqual(len(self.s.all('ignored')),1)
    def test_address_tracking_survives_refresh_and_can_be_changed_or_cleared(self):
        self.add([address()])
        self.s.mutate('geo.address_tracking',{'address_id':'a','status':'construction'})
        self.assertEqual(self.s.geo_state()['status']['a']['tracking'],'construction')
        self.add([address(lat=55.001)])
        self.assertEqual(self.s.geo_state()['status']['a']['tracking'],'construction')
        self.s.mutate('geo.address_tracking',{'address_id':'a','status':'other'})
        with self.assertRaisesRegex(ValueError,'Ugyldig adressemarkering'):
            self.s.mutate('geo.address_tracking',{'address_id':'a','status':'invalid'})
        self.assertEqual(self.s.geo_state()['status']['a']['tracking'],'other')
        self.s.mutate('geo.address_tracking',{'address_id':'a','status':''})
        self.assertNotIn('tracking',self.s.geo_state()['status']['a'])

    def test_planned_territory_can_start_with_only_a_boundary(self):
        ident=self.s.mutate('geo.assign',{'number':'120','address_ids':[],'polygon':POLYGON,'planned':True})['id']
        planned=self.s.get('cards',ident)
        self.assertTrue(planned['planned'])
        self.assertEqual(planned['geo_polygon'],POLYGON)
        self.assertEqual(planned['addresses'],[])
        with self.assertRaisesRegex(ValueError,'under opbygning'):
            self.s.mutate('loan.issue',{'card_id':ident,'publisher_name':'Fiktiv forkynder','date':'2026-11-01','from_box':True})
        with self.assertRaisesRegex(ValueError,'under opbygning'):
            self.s.mutate('folder.set',{'ids':[ident],'in_folder':True})
        self.add([address()])
        assigned=self.s.mutate('geo.assign',{'card_id':ident,'address_ids':['a'],'polygon':POLYGON})
        self.assertEqual(assigned['id'],ident)
        ready=self.s.get('cards',ident)
        self.assertTrue(ready['planned'])
        self.s.mutate('card.save',dict(ready,planned=False))
        self.s.mutate('loan.issue',{'card_id':ident,'publisher_name':'Fiktiv forkynder','date':'2026-11-01','from_box':True})

    def test_csv_geojson_validation_is_atomic(self):
        self.s.mutate('geo.import_file',{'content':'road;number;postcode;lng;lat;floor;door\nEksempelvej;1;9999;10;55;st;tv\n','name':'Test.csv'})
        self.assertEqual(self.s.geo_info()['addresses'],1)
        with self.assertRaises(ValueError):self.add([address('good','3'),address('bad','5',lng=math.nan)])
        self.assertIsNone(self.s.get('geo','good'))
        geo={'type':'FeatureCollection','features':[{'type':'Feature','geometry':{'type':'Point','coordinates':[10.002,55.002]},'properties':{'road':'Eksempelvej','number':'7','postcode':'9999'}}]}
        self.s.mutate('geo.import_file',{'content':json.dumps(geo),'name':'Test.geojson'});self.assertEqual(self.s.geo_info()['addresses'],2)
    def test_import_never_replaces_invalid_visit_counts_with_an_estimate(self):
        for value in (0,-1,2.5,False,'2.5'):
            with self.subTest(count=value):
                rows=[dict(address('good','3'),count='4'),dict(address('bad','5'),count=value)]
                with self.assertRaisesRegex(ValueError,'Kontrollér adressetype og besøgsantal'):
                    self.add(rows)
                self.assertIsNone(self.s.get('geo','good'))
                self.assertIsNone(self.s.get('geo','bad'))
        self.add([dict(address('good','3'),count='4'),dict(address('whole','5'),count=2.0),address('default','7')])
        self.assertEqual([self.s.require('geo',ident)['count'] for ident in ('good','whole','default')],[4,2,1])
    def test_refresh_marks_retired_units_without_changing_cards(self):
        def load(records):return self.s.mutate('geo.import',{'records':records,'source':'DAR / Adressevælger','label':'Test','complete_road':{'road':'Eksempelvej','postcode':'9999'}})
        load([address('a'),address('b','3')]);c=self.s.mutate('geo.assign',{'number':'120','address_ids':['a','b']})['id'];before=self.s.get('cards',c)['addresses']
        load([address('a')]);self.assertTrue(self.s.get('geo','b')['retired']);self.assertEqual(self.s.get('cards',c)['addresses'],before)
        p=self.s.mutate('geo.preview',{'mode':'polygon','polygon':POLYGON,'card_id':c});self.assertEqual(len(p['addresses']),1)
    def test_v1_files_survive_new_modules(self):
        c=self.s.mutate('card.save',{'number':'120','temporary':True})['id'];self.s.close()
        for file in ('geodata.sqlite3','se_bort_fra.sqlite3'):(Path(self.tmp.name)/file).unlink()
        self.s=Store(self.tmp.name);self.assertEqual(self.s.get('cards',c)['number'],'120');self.assertEqual(len(list(Path(self.tmp.name).glob('*.sqlite3'))),11)
    def test_cold_geo_state_reuses_rows_for_info_and_keeps_refresh_fresh(self):
        # A cold snapshot should decode the geo table once, even when info is cold.
        self.add([address('fictional-a','1'),address('fictional-b','3')])
        with patch.object(self.s,'all',wraps=self.s.all) as reads:
            cold=self.s.geo_state()
        geo_reads=[call for call in reads.call_args_list if call.args==('geo',)]
        self.assertEqual(len(geo_reads),1)
        self.assertEqual(cold['info']['addresses'],2)
        self.assertEqual(len(cold['status']),2)
        self.assertIs(self.s.geo_state(),cold)

        # A card-only edit still invalidates ownership, but not the geo info.
        card_id=self.s.mutate('card.save',{'number':'F001','temporary':True})['id']
        with self.s.transaction():
            card=self.s.require('cards',card_id)
            card['address_ids']=['fictional-a']
            self.s.put('cards',card)
        assigned=self.s.geo_state()
        self.assertIsNot(assigned,cold)
        self.assertEqual(assigned['status']['fictional-a']['card_id'],card_id)
        self.assertEqual(assigned['info']['addresses'],2)

        # Real geo writes invalidate both caches and expose new records promptly.
        with self.s.transaction():
            self.s.put('geo',address('fictional-c','5'))
        updated=self.s.geo_state()
        self.assertEqual(updated['info']['addresses'],3)
        self.assertIn('fictional-c',updated['status'])
        self.assertEqual(updated['status']['fictional-a']['card_id'],card_id)

        # geo_info is also valid when called independently, without geo_state.
        self.s._info_cache=None
        self.assertEqual(self.s.geo_info()['addresses'],3)

    def test_token_never_appears_in_state_or_geo_response(self):
        self.s.mutate('geo.token',{'token':'SECRETTESTVALUE'})
        self.assertNotIn('SECRETTESTVALUE',json.dumps(self.s.state()));self.assertNotIn('SECRETTESTVALUE',json.dumps(self.s.geo_state()))

class DownloadTests(unittest.TestCase):
    def test_public_road_download_decodes_all_units(self):
        with tempfile.TemporaryDirectory() as tmp:
            s=Store(tmp);d=Downloads(s);requests=[]
            def request(host,path,params=None,query=None):
                requests.append((host,path,params))
                if path=='/soeg':return {'status':'ok','fund':[{'type':'navngivenvejpostnummer','vejnavn':'Eksempelvej','postnr':'9999'}]}
                if path.endswith('/soeg'):return {'status':'ok','fund':[{'type':'adresse','id':'u1'},{'type':'adresse','id':'u2'}]}
                return {'status':'ok','adresser':[dar_unit('u1'),dar_unit('u2',floor='1',door='tv')]}
            d.request=request
            result=d.road({'road':'Eksempelvej','postcode':'9999'},lambda **kwargs:None)
            self.assertEqual(result['count'],2);self.assertEqual(s.geo_info()['addresses'],2)
            self.assertTrue(all(host=='adressevaelger.dk' for host,path,params in requests));self.assertNotIn('card_id',str(requests));s.close()
    def test_truncated_or_missing_data_never_marked_complete(self):
        with tempfile.TemporaryDirectory() as tmp:
            s=Store(tmp);d=Downloads(s)
            def request(host,path,params=None,query=None):
                if path=='/soeg':return {'status':'ok','fund':[{'type':'navngivenvejpostnummer','vejnavn':'Eksempelvej','postnr':'9999'}]}
                if path.endswith('/soeg'):return {'status':'ok','fund':[{'type':'adresse','id':'u1'},{'type':'adresse','id':'u2'}]}
                return {'status':'ok','adresser':[dar_unit('u1')]}
            d.request=request
            with self.assertRaises(ValueError):d.road({'road':'Eksempelvej','postcode':'9999'},lambda **kwargs:None)
            self.assertEqual(s.geo_info()['addresses'],0);s.close()

if __name__=='__main__':unittest.main()
