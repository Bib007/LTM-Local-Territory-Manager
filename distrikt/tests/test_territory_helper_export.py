import csv
import io
import json
import tempfile
import unittest
from pathlib import Path
import sys
from xml.etree import ElementTree as ET
import zipfile
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'app'))
from territory_helper_export import build_files,write_export,PUBLISHERS,ASSIGNMENTS,LOCATIONS
from store import Store

class TerritoryHelperExportTests(unittest.TestCase):
    def test_template_headers_and_private_review(self):
        a={'id':'a','road':'Testvej','number':'4A','floor':'','door':'','postcode':'0123',
           'lat':55.1,'lng':10.1,'type':'Hus'}
        b={**a,'id':'b','number':'7','lat':None,'lng':None}
        c={'id':'c','number':'001','kind':'By','name':'Test, Æøå','geo_polygon':[[10,55],[10.2,55],[10.1,55.2]],
           'imported_addresses':[a,b],'addresses':[]}
        files=build_files({'cards':[c],'publishers':[{'id':'p','name':'Test Person'}],
           'loans':[{'id':'l','card_id':'c','publisher_id':'p','assigned':'2026-01-02','returned':None}],
           'ib':[{'id':'ib','card_id':'c','road':'Testvej','number':'4A','postcode':'0123'}],
           'completions':[],'geo':[],'boundary':{'points':c['geo_polygon']}})
        for name,headers in [('Forkyndere.csv',PUBLISHERS),('Tildelinger.csv',ASSIGNMENTS),('Lokationer.csv',LOCATIONS)]:
            self.assertTrue(files[name].startswith(b'\xef\xbb\xbf'))
            rows=list(csv.reader(io.StringIO(files[name].decode('utf-8-sig'))))
            self.assertEqual(rows[0],list(headers))
        locations=list(csv.DictReader(io.StringIO(files['Lokationer.csv'].decode('utf-8-sig'))))
        self.assertEqual(len(locations),1)
        self.assertEqual(locations[0]['Status'],'Do not call')
        self.assertEqual(locations[0]['Territory number'],'001')
        self.assertEqual(locations[0]['Postal code'],'0123')
        assignments=list(csv.DictReader(io.StringIO(files['Tildelinger.csv'].decode('utf-8-sig'))))
        self.assertEqual(assignments[0]['Assigned'],'1/2/2026')
        self.assertEqual(assignments[0]['Returned'],'')
        self.assertTrue(any(x['reason'].startswith('Location lacks') for x in json.loads(files['Eksportkontrol.json'])))
        root=ET.fromstring(files['Distrikter.kml'])
        self.assertEqual(root.find('.//{*}Placemark/{*}name').text,'001')
        self.assertIn('Samlet-distriktsgraense.kml',files)
    def test_linked_ib_never_falls_back_to_other_unit(self):
        a={'id':'a','road':'Testvej','number':'4A','floor':'1','door':'tv','postcode':'1234',
           'lat':55.1,'lng':10.1,'type':'Lejlighed'}
        b={**a,'id':'b','door':'th'}
        c={'id':'c','number':'001','kind':'By','geo_addresses':[a,b]}
        base={'cards':[c],'publishers':[],'loans':[],'geo':[],'completions':[]}
        ib={'id':'ib','card_id':'c','road':'Testvej','number':'4A, 1 tv','postcode':'1234'}
        for rows,expected in [([dict(ib,address_id='missing')],['Unknown','Unknown']),
                              ([ib],['Do not call','Unknown']),
                              ([dict(ib,address_id='b')],['Unknown','Do not call'])]:
            files=build_files(dict(base,ib=rows))
            locations=list(csv.DictReader(io.StringIO(files['Lokationer.csv'].decode('utf-8-sig'))))
            self.assertEqual([r['Status'] for r in locations],expected)

    def test_read_only_archive(self):
        with tempfile.TemporaryDirectory() as tmp:
            store=Store(tmp)
            try:
                revision=store.revision
                out=io.BytesIO()
                write_export(store,out)
                self.assertEqual(store.revision,revision)
                with zipfile.ZipFile(out) as z:
                    self.assertIn('Forkyndere.csv',z.namelist())
                    self.assertIn('Eksportkontrol.json',z.namelist())
            finally:
                store.close()

if __name__=='__main__':unittest.main()
