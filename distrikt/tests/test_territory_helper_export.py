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
from territory_helper_export import build_files,write_export,PUBLISHERS,ASSIGNMENTS,LOCATIONS,split_import,IMPORT_LIMITS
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

    def test_split_boundaries_exact_and_overflow(self):
        for name,limit in IMPORT_LIMITS.items():
            for count in (0,1,limit-1,limit,limit+1,limit*2,limit*2+1):
                with self.subTest(name=name,count=count):
                    rows=list(range(count))
                    parts=list(split_import(name,rows))
                    self.assertEqual([r for _,part in parts for r in part],rows)
                    self.assertTrue(all(len(part)<=limit for _,part in parts))
                    self.assertEqual(len(parts),max(1,(count+limit-1)//limit))
                    self.assertEqual(len({filename for filename,_ in parts}),len(parts))
                    if count<=limit:self.assertEqual(parts[0][0],name)

    def test_large_export_all_parts_preserve_rows_headers_and_order(self):
        polygon=[[10,55],[10.2,55],[10.1,55.2]]
        cards=[{'id':f'c{i}','number':str(i+1).zfill(3),'kind':'By','geo_polygon':polygon}
               for i in range(501)]
        cards[0]['imported_addresses']=[
            {'id':f'a{i}','road':'Fiktivvej','number':str(i+1),'postcode':'0123',
             'lat':55.1,'lng':10.1,'type':'Hus'} for i in range(2001)]
        people=[{'id':f'p{i}','name':f'Person{i:03} Fiktiv'} for i in range(201)]
        loans=[{'id':f'l{i:04}','card_id':'c0','publisher_id':'p0',
                'assigned':'2026-01-02','returned':'2026-01-03'} for i in range(1001)]
        # History on ONE territory must still split by assignment row count.
        files=build_files({'cards':cards,'publishers':people,'loans':loans,
                           'ib':[],'completions':[],'geo':[],'boundary':{'points':polygon}})
        def collect(prefix,headers,counts):
            names=sorted(n for n in files if n.startswith(prefix+'-') and n.endswith('.csv'))
            self.assertEqual(len(names),len(counts))
            result=[]
            for name,count in zip(names,counts):
                reader=csv.DictReader(io.StringIO(files[name].decode('utf-8-sig')))
                self.assertEqual(reader.fieldnames,list(headers))
                rows=list(reader)
                self.assertEqual(len(rows),count)
                result.extend(rows)
                self.assertIn(name,files['Importvejledning.txt'].decode('utf-8'))
                self.assertIn(name,files['Eksportkontrol.txt'].decode('utf-8'))
            return result
        p=collect('Forkyndere',PUBLISHERS,[200,1])
        self.assertEqual([r['First name'] for r in p],[f'Person{i:03}' for i in range(201)])
        a=collect('Tildelinger',ASSIGNMENTS,[500,500,1])
        self.assertEqual(len(a),1001)
        self.assertTrue(all(r['Territory number']=='001' and r['Returned']=='1/3/2026' for r in a))
        locations=collect('Lokationer',LOCATIONS,[1000,1000,1])
        self.assertEqual([r['Number'] for r in locations],[str(i+1) for i in range(2001)])
        names=sorted(n for n in files if n.startswith('Distrikter-') and n.endswith('.kml'))
        self.assertEqual(len(names),2)
        numbers=[]
        for name,count in zip(names,[500,1]):
            marks=ET.fromstring(files[name]).findall('.//{*}Placemark')
            self.assertEqual(len(marks),count)
            numbers.extend(mark.find('{*}name').text for mark in marks)
        self.assertEqual(numbers,[c['number'] for c in cards])
        self.assertIn('Samlet-distriktsgraense.kml',files)
        self.assertNotIn('Samlet-distriktsgraense.kml (',files['Eksportkontrol.txt'].decode('utf-8'))

    def test_destination_type_matches_kml_assignments_and_locations(self):
        a={'id':'a','road':'Testvej','number':'1','lat':55.1,'lng':10.1}
        c={'id':'c','number':'001','kind':'By','geo_polygon':[[10,55],[10.2,55],[10.1,55.2]],
           'geo_addresses':[a]}
        snapshot={'cards':[c],'publishers':[{'id':'p','name':'Test Person'}],
                  'loans':[{'id':'l','card_id':'c','publisher_id':'p','assigned':'2026-01-02'}],
                  'ib':[],'geo':[],'completions':[]}
        for kind in ('(Imported)','Eget distrikt'):
            files=build_files(snapshot,kind)
            for filename in ('Tildelinger.csv','Lokationer.csv'):
                rows=list(csv.DictReader(io.StringIO(files[filename].decode('utf-8-sig'))))
                self.assertEqual(rows[0]['Territory type'],kind)
                self.assertEqual(rows[0]['Territory number'],'001')
            root=ET.fromstring(files['Distrikter.kml'])
            self.assertEqual(root.find('.//{*}Data[@name="TerritoryType"]/{*}value').text,kind)
            self.assertEqual(json.loads(files['Distriktsmatch.json'])[0]['territory_helper_type'],kind)
        data_only=build_files(snapshot,'(Imported)',False)
        self.assertFalse(any(n.endswith('.kml') for n in data_only))
        self.assertIn('Tildelinger.csv',data_only)
        self.assertIn('Lokationer.csv',data_only)
        duplicate={**snapshot,'cards':[c,dict(c,id='c2')]}
        with self.assertRaisesRegex(ValueError,'samme nummer'):build_files(duplicate)
        with self.assertRaises(ValueError):build_files(snapshot,' ')
        with self.assertRaises(ValueError):build_files(snapshot,'(Imported)','false')

    def test_two_step_export_remaps_actual_renumbered_polygons(self):
        a={'id':'a','road':'Testvej','number':'1','lat':55.1,'lng':10.1}
        c={'id':'c','number':'2','kind':'By','geo_polygon':[[10,55],[10.2,55],[10.1,55.2]],'geo_addresses':[a]}
        d={'id':'d','number':'10','kind':'By','geo_polygon':[[11,55],[11.2,55],[11.1,55.2]]}
        snap={'cards':[c,d],'publishers':[{'id':'p','name':'Test Person'}],
              'loans':[{'id':'l','card_id':'c','publisher_id':'p','assigned':'2026-01-02'}],
              'ib':[],'geo':[],'completions':[]}
        first=build_files(snap,phase='boundaries')
        self.assertEqual(set(first),{'Distrikter.kml'})
        self.assertNotIn(b'Test Person',first['Distrikter.kml'])
        self.assertNotIn('Tildelinger.csv',first)
        self.assertNotIn('Lokationer.csv',first)
        renamed=[dict(d,number='3'),dict(c,number='17',geo_polygon=list(reversed(c['geo_polygon'])))]
        from territory_helper_export import kml
        actual=kml(renamed,'TH','(Imported)').decode()
        second=build_files(snap,phase='matched',destination=actual)
        self.assertFalse(any(name.endswith('.kml') for name in second))
        for name in ('Tildelinger.csv','Lokationer.csv'):
            rows=list(csv.DictReader(io.StringIO(second[name].decode('utf-8-sig'))))
            self.assertEqual(rows[0]['Territory number'],'17')
        with self.assertRaises(ValueError):build_files(snap,phase='matched',destination=kml(renamed[:1],'TH','(Imported)').decode())
        with self.assertRaises(ValueError):build_files(snap,phase='matched',destination=kml([renamed[0],dict(renamed[1],number='3')],'TH','(Imported)').decode())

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
