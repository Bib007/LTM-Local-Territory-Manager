import sys
import tempfile
import unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'app'))
from store import Store
from geography import valid_polygon,valid_danish_coordinate,street_rows
from overture_download import convert,tiles

def feature(ident='a',number='12-14',lng=4.89):
    return {'type':'Feature','id':ident,'geometry':{'type':'Point','coordinates':[lng,52.37]},
        'properties':{'source_id':ident,'country':'NL','road':'Fictief','number':number,'postcode':'1234 AB','city':'Teststad','unit':'3B','provenance':[{'dataset':'Test CC0','license':'CC0-1.0'}]}}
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
if __name__=='__main__':unittest.main()
