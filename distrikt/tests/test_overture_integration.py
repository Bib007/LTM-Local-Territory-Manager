import sys
import tempfile
import unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'app'))
from store import Store
from geography import valid_polygon,valid_danish_coordinate,street_rows
from overture_licenses import REVIEWED_RELEASE
from overture_download import convert,tiles

def feature(ident='a',number='12-14',lng=4.89):
    return {'type':'Feature','id':ident,'geometry':{'type':'Point','coordinates':[lng,52.37]},
        'properties':{'source_id':ident,'country':'NL','road':'Fictief','number':number,'postcode':'1234 AB','city':'Teststad','overture_release':REVIEWED_RELEASE,'unit':'3B','provenance':[{'dataset':'BAG Light','license':'CC0-1.0'}]}}
class IntegrationTests(unittest.TestCase):
    def test_world_polygon_and_dar_separation(self):
        polygon=[[4.885,52.365],[4.895,52.365],[4.895,52.375],[4.885,52.375]]
        self.assertEqual(valid_polygon(polygon),polygon)
        with self.assertRaises(ValueError):valid_danish_coordinate(polygon[0])
        self.assertTrue(tiles([4.885,52.365,4.895,52.375]))
        rows,skipped=convert({'geojson':{'features':[feature(),feature('outside',lng=5)]}},polygon)
        self.assertEqual(len(rows),1)
        self.assertEqual(rows[0]['postcode'],'1234 AB')
        self.assertEqual(street_rows([dict(rows[0],source='Overture Maps')])[0]['numbers'],'12-14')
    def test_store_and_assign_international_address_without_mutating_dar(self):
        with tempfile.TemporaryDirectory() as tmp:
            store=Store(tmp)
            try:
                rows,_=convert({'geojson':{'features':[feature()]}})
                row=rows[0]
                store.mutate('geo.import',{'records':rows,'source':'Overture Maps','label':'Test','review_changes':True})
                with self.assertRaisesRegex(ValueError, 'udgivelsesversion'):
                    store.mutate('geo.import', {'records':[dict(row, overture_release='unknown')],
                                               'source':'Overture Maps', 'label':'Test'})
                self.assertEqual(store.require('geo',row['id'])['overture_release'],REVIEWED_RELEASE)
                result=store.mutate('geo.assign',{'number':'A1','mode':'ids','address_ids':[row['id']],
                 'polygon':[[4.885,52.365],[4.895,52.365],[4.895,52.375],[4.885,52.375]]})
                card=store.get('cards',result['id'])
                self.assertEqual(card['address_ids'],[row['id']])
                self.assertEqual(card['geo_addresses'][0]['country_code'],'NL')
                self.assertEqual(card['geo_addresses'][0]['number'],'12-14')
                changed=dict(row,number='13')
                store.mutate('geo.import',{'records':[changed],'source':'Overture Maps','label':'Test','review_changes':True})
                self.assertEqual(store.get('geo',row['id'])['number'],'12-14')
                self.assertEqual(store.get('geo','change:'+row['id'])['kind'],'changed')
                self.assertEqual(store.get('cards',card['id'])['address_ids'],[row['id']])
            finally:store.close()

    def test_international_ib_preserves_postcode_and_literal_unit(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = Store(tmp)
            self.addCleanup(store.close)
            rows, _ = convert({'geojson': {'features': [feature(number='7/2'), feature('b', number='12-14')]}})
            store.mutate('geo.import', {'records':rows, 'source':'Overture Maps', 'label':'Fiktiv'})
            card_id = store.mutate('geo.assign', {'number':'A1', 'address_ids':[a['id'] for a in rows]})['id']
            before = store.require('cards', card_id)['addresses']
            saved = store.mutate('ib.save', {'card_id':card_id, 'address_id':rows[0]['id'],
                                             'date':'2025-01-01'})['id']
            item = store.require('ib', saved)
            self.assertEqual((item['number'],item['postcode']),('7/2, 3B','1234 AB'))

            preview = store.mutate('setup.ib.preview', {'content':
                'kortnummer;vejnavn;husnummer;postnummer;dør;dato\nA1;Fictief;12-14;1234ab;3B;2025-01-01'})
            self.assertEqual((preview['errors'],preview['new']),(0,1))
            store.mutate('setup.ib.apply', {'token':preview['token'],'confirm':'IMPORTÉR IB'})
            imported = next(i for i in store.all('ib') if i['id'] != saved)
            self.assertEqual((imported['number'], imported['postcode'], imported['address_id']),
                             ('12-14, 3B', '1234 AB', rows[1]['id']))
            self.assertEqual(store.require('cards', card_id)['addresses'],before)

    def test_international_note_suggestions_use_only_unambiguous_local_literals(self):
        from territory_helper_import import international_note_roads
        with tempfile.TemporaryDirectory() as tmp:
            store = Store(tmp)
            try:
                rows, _ = convert({'geojson': {'features':[feature(number='12-14'),feature('b','7/2')]}})
                rows = [dict(a, road='Fictief 02') for a in rows]
                store.mutate('geo.import', {'records':rows,'source':'Overture Maps','label':'Fiktiv'})
                note = {'import_note':'• Fictief 02: 12-14, 7/2\nFictief 02 7/3\nFictief 02 7/2 lukket'}
                self.assertEqual(international_note_roads(store, note), [
                    {'road':'Fictief 02','postcode':'1234 AB','city':'Teststad',
                     'country':'NL','numbers':'12-14, 7/2'},
                ])
                other, _ = convert({'geojson': {'features':[feature('other','7/2')]}})
                other[0].update(road='Fictief 02',city='Anden by')
                store.mutate('geo.import', {'records':other,'source':'Overture Maps','label':'Fiktiv'})
                self.assertEqual(international_note_roads(store, note), [])
            finally:
                store.close()

    def test_overture_coordinate_match_is_exact_and_unambiguous(self):
        from geo_store import imported_point_matches
        row = dict(id='nl-1', source='Overture Maps', country_code='NL',
                   road='Boeier 02', number='12', postcode='8242 AB', floor='', door='',
                   lng=4.89, lat=52.37)
        point = dict(id='th-1', road='Boeier 02', number='12', postcode='8242AB',
                     floor='', door='', lng=4.89001, lat=52.37001)
        card = {'imported_addresses': [point]}
        self.assertEqual(imported_point_matches(card, [row]), ([row], 0))
        for change in ({'number': '13'}, {'road': 'Boeier 03'}, {'door': 'B'},
                       {'postcode': '8242 AC'}, {'lat': 52.38}, {'retired': True}):
            self.assertEqual(imported_point_matches(card, [dict(row, **change)]), ([], 1))
        self.assertEqual(imported_point_matches(card, [row, dict(row, id='nl-2')]), ([], 1))
        apartment = dict(row, id='nl-3', door='B')
        self.assertEqual(imported_point_matches(card, [row, apartment]), ([row], 0))
        self.assertEqual(imported_point_matches({'imported_addresses': [dict(point, door='B')]},
                                                [row, apartment]), ([apartment], 0))
        self.assertEqual(imported_point_matches({'imported_addresses': [dict(point, lng=None)]}, [row]), ([], 1))
        dar = dict(row, id='dar-1', source='DAR / Adressevælger', postcode='8242AB')
        self.assertEqual(imported_point_matches(card, [row, dar]), ([], 1))

    def test_international_th_location_import_and_cached_match(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = Store(tmp)
            try:
                preview = store.mutate('setup.territory-helper.preview', {'files': {
                    'cards': 'TerritoryId,TerritoryNumber,Label,TerritoryType\na,01,Fictief,City',
                    'locations': 'TerritoryId,Street,HouseNumber,PostalCode,Latitude,Longitude\na,Fictief,12,1234 AB,52.37,4.89'}})
                ident = store.mutate('setup.territory-helper.apply', {'token': preview['token'], 'index': 0})['id']
                card = store.require('cards', ident)
                self.assertEqual(card['imported_addresses'][0]['postcode'], '1234 AB')
                rows, _ = convert({'geojson': {'features': [feature(number='12')]}})
                row = dict(rows[0], door='', type='Hus')
                store.mutate('geo.import', {'records': [row], 'source': 'Overture Maps', 'label': 'Test', 'review_changes': True})
                result = store.geo_preview_snapshot()[0].geo_preview({'mode': 'imported_points', 'card_id': ident})
                self.assertEqual([a['id'] for a in result['addresses']], [row['id']])
                self.assertEqual(result['unmatched_points'], 0)
                self.assertEqual(store.require('cards', ident)['imported_addresses'], card['imported_addresses'])
            finally:
                store.close()

if __name__=='__main__':unittest.main()
