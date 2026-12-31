"""Invented private records in a temporary store; no network or real account."""
import base64,hashlib,io,json,struct,sys,tempfile,unittest,zipfile,zlib
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'app'))
from store import Store
from readable_export import ReadableExport,csv_file,png_image,write_image_pdf

def png(width=2200,height=1560):
    def chunk(kind,raw):return struct.pack('>I',len(raw))+kind+raw+struct.pack('>I',zlib.crc32(kind+raw)&0xffffffff)
    return b'\x89PNG\r\n\x1a\n'+chunk(b'IHDR',struct.pack('>IIBBBBB',width,height,8,2,0,0,0))+chunk(b'IDAT',zlib.compress((b'\0'+b'\xff\xff\xff'*width)*height))+chunk(b'IEND',b'')

class ReadableExportTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.store=Store(self.tmp.name)
        with self.store.transaction():
            cfg=self.store.get('settings','config');cfg.update(congregation='Fiktiv',api_key='DO_NOT_EXPORT_KEY',password='DO_NOT_EXPORT_PASSWORD');self.store.put('settings',cfg)
            self.store.put('cards',{'id':'c','number':'001','name':'Kort (fiktivt)','area_id':'a','addresses':[{'road':'Eksempelvej','numbers':'1; 9','count':2}],'geo_polygon':[[10,55],[10.01,55],[10.01,55.01]],'address_ids':['one','ib']})
            self.store.put('cards',{'id':'arch','number':'002','archived':True,'addresses':[],'last_completed':'2023-08-01'})
            self.store.put('settings',{'id':'a','name':'Område (fiktivt)'})
            self.store.put('publishers',{'id':'p','name':'Fiktiv Forkynder'})
            self.store.put('loans',{'id':'l','card_id':'c','publisher_id':'p','assigned':'2024-09-03','cycle_start':'2024-09-03','returned':None})
            self.store.put('completions',{'id':'e','card_id':'c','loan_id':'l','date':'2024-10-02','previous_completed':'2023-10-01','visits':2})
            self.store.put('notes',{'id':'n','task':True,'text':'=Fiktiv opgave\nAnden linje 😀','created':'2024-10-01','resolved':False})
            self.store.put('visits',{'id':'v','date':'2024-10-01','note':'Fiktiv bemærkning'})
            for ident,number in [('one','1'),('ib','9')]:self.store.put('geo',{'id':ident,'entity':'address','road':'Eksempelvej','number':number,'floor':'2','door':'tv','postcode':'9999','count':1,'lng':10,'lat':55})
            self.store.put('geo',{'id':'config','token':'DO_NOT_EXPORT_TOKEN'})
            self.store.put('ib',{'id':'i','card_id':'c','address_id':'ib','road':'Eksempelvej','number':'9 2 tv','date':'2024-01-01'})
        self.export=ReadableExport(self.store)
        self.raw_front=png();self.raw_back=png(1560,2200)
    def tearDown(self):self.export.clear();self.store.close();self.tmp.cleanup()
    def finish(self,token):
        out=io.BytesIO();self.export.finish(token,out);return out.getvalue()
    def test_complete_private_zip_allowlists_and_exact_addresses(self):
        revision=self.store.revision;job=self.export.prepare();self.assertEqual(len(job['cards']),1)
        self.assertEqual([a['id'] for a in job['cards'][0]['members']],['one','ib']);self.assertTrue(job['cards'][0]['members'][1]['saved_point']);self.assertEqual(job['cards'][0]['members'][1]['number'],'9');self.assertNotIn('floor',job['cards'][0]['members'][1])
        self.assertNotIn('ib',job['cards'][0]['card']);self.assertNotIn('notes',job)
        self.export.image({'token':job['token'],'card_id':'c','png':'data:image/png;base64,'+base64.b64encode(png()).decode()})
        for ident in job['fronts']:
            self.export.image({'token':job['token'],'card_id':ident,'side':'front','png':'data:image/png;base64,'+base64.b64encode(self.raw_front).decode()})
            self.export.image({'token':job['token'],'card_id':ident,'side':'back','page':0,'pages':1,'png':'data:image/png;base64,'+base64.b64encode(self.raw_back).decode()})
        raw=self.finish(job['token']);self.assertEqual(self.store.revision,revision)
        with zipfile.ZipFile(io.BytesIO(raw)) as z:
            names=z.namelist();self.assertEqual(len([n for n in names if n.startswith('PDF/')]),4)
            self.assertEqual(z.read('PNG/0001-001.png'),self.raw_front)
            self.assertIn('PNG/0001-001.png',z.read('SHA256SUMS.txt').decode())
            guide_name='START-HER-Guide-til-overdragelse.pdf'
            guide=z.read(guide_name)
            self.assertIn(b'/Count 3',guide)
            self.assertIn(b'Videre uden LTM',guide)
            self.assertIn(b'distriktskort.kml',guide)
            self.assertIn(guide_name,z.read('LAES-MIG.txt').decode())
            self.assertIn(guide_name,z.read('SHA256SUMS.txt').decode())
            self.assertIn('S-13/S-13-2022-2023.pdf',names);self.assertIn('CSV/omraader.csv',names)
            from xml.etree import ElementTree
            kml=ElementTree.fromstring(z.read('KML/distriktskort.kml'))
            ns={'k':'http://www.opengis.net/kml/2.2'}
            ring=kml.find('.//k:LinearRing/k:coordinates',ns).text.split()
            self.assertEqual(ring[0],ring[-1])
            self.assertEqual(len(kml.findall('.//k:Point',ns)),2)
            self.assertNotIn(b'Fiktiv Forkynder',z.read('KML/distriktskort.kml'))
            addresses=z.read('CSV/adresser.csv').decode('utf-8-sig');self.assertIn(';1;2;tv;9999;',addresses);self.assertIn(';9;2;tv;9999;',addresses);self.assertNotIn('1–9',addresses)
            self.assertIn("'=Fiktiv opgave",z.read('CSV/opgaver.csv').decode('utf-8-sig'))
            self.assertIn('😀',z.read('CSV/opgaver.csv').decode());self.assertIn(b'U+1F600',z.read('PDF/04-alle-opgaver.pdf'))
            backs=z.read('PDF/02-alle-IB-bagsider.pdf')
            self.assertIn(b'/Count 2',backs)  # active and archived card backs
            self.assertIn(b'/MediaBox [0 0 595.28 841.89]',backs)
            self.assertIn(b'/Predictor 15',backs)
            self.assertIn(';9 2 tv;',z.read('CSV/ib.csv').decode('utf-8-sig'))
            for n in names:
                value=z.read(n)
                for secret in (b'DO_NOT_EXPORT_KEY',b'DO_NOT_EXPORT_PASSWORD',b'DO_NOT_EXPORT_TOKEN'):self.assertNotIn(secret,value)
            for row in z.read('SHA256SUMS.txt').decode().splitlines():
                digest,n=row.split('  ',1);self.assertEqual(hashlib.sha256(z.read(n)).hexdigest(),digest)
    def test_editable_archive_forms_cover_all_pages_and_empty_fields(self):
        from resource_paths import vendor_dir
        sys.path.insert(0,str(vendor_dir()))
        sys.path.insert(0,str(vendor_dir()/'pypdf-7.4.2.zip'))
        from pypdf import PdfReader, PdfWriter
        with self.store.transaction():
            card=self.store.require('cards','c')
            card['addresses']=[{'road':'Fiktivvej %02d'%i,'numbers':'1–9','count':5} for i in range(25)]
            self.store.put('cards',card)
            for i in range(30):
                self.store.put('ib',{'id':'fictional-'+str(i),'card_id':'c','road':'Fiktivvej','number':str(i+1),'date':'2024-01-01'})
        job=self.export.prepare(editable=True)
        self.assertTrue(job['editable']);self.assertEqual(job['fronts'],[])
        for item in job['cards']:
            self.export.image({'token':job['token'],'card_id':item['card']['id'],'png':'data:image/png;base64,'+base64.b64encode(self.raw_front).decode()})
        with zipfile.ZipFile(io.BytesIO(self.finish(job['token']))) as z:
            self.assertIn('PNG/0001-001.png',z.namelist())
            front=PdfReader(io.BytesIO(z.read('PDF/01-alle-forsider.pdf')))
            back=PdfReader(io.BytesIO(z.read('PDF/02-alle-IB-bagsider.pdf')))
            s13=PdfReader(io.BytesIO(z.read('S-13/S-13-2024-2025.pdf')))
            for pdf in (front,back,s13):
                fields=pdf.get_fields()
                self.assertTrue(fields)
                self.assertTrue(all(page.get('/Annots') for page in pdf.pages))
                self.assertTrue(all(field.get('/FT')=='/Tx' for field in fields.values()))
                self.assertTrue(any(field.get('/V')=='' for field in fields.values()))
                self.assertTrue(all(not (field.get('/Ff',0)&1) for field in fields.values()))
            self.assertEqual(len(front.pages),4)
            self.assertEqual(len(back.pages),3)
            self.assertEqual(len(s13.get_fields()),282)
            self.assertEqual(front.get_fields()['page_0003_street_01']['/V'],'Fiktivvej 24 1–9')
            writer=PdfWriter(clone_from=front)
            writer.update_page_form_field_values(writer.pages[0],{'page_0001_territory_number':'F-NEW'},auto_regenerate=False)
            out=io.BytesIO();writer.write(out)
            self.assertEqual(PdfReader(out).get_fields()['page_0001_territory_number']['/V'],'F-NEW')

    def test_editable_archive_preserves_ib_license_gate_and_revision_guard(self):
        with self.store.transaction():
            row=self.store.require('ib','i')
            row['ib_source_restricted']=True
            self.store.put('ib',row)
        with self.assertRaisesRegex(ValueError,'vilkår'):
            self.export.prepare(editable=True)
        with self.store.transaction():
            row=self.store.require('ib','i')
            row.pop('ib_source_restricted')
            self.store.put('ib',row)
        job=self.export.prepare(editable=True)
        self.export.image({'token':job['token'],'card_id':'c','png':'data:image/png;base64,'+base64.b64encode(self.raw_front).decode()})
        from archive_forms import front_pdf
        def changed(state):
            with self.store.transaction():
                self.store.put('notes',{'id':'during-form-export','task':True,'text':'Ny fiktiv opgave'})
            return front_pdf(state)
        with patch('archive_forms.front_pdf',side_effect=changed):
            with self.assertRaisesRegex(ValueError,'Data er ændret'):self.finish(job['token'])

    def test_token_revision_completeness_and_replacement(self):
        first=self.export.prepare();second=self.export.prepare()
        with self.assertRaises(ValueError):self.finish(first['token'])
        with self.assertRaisesRegex(ValueError,'Ikke alle'):self.finish(second['token'])
        with self.assertRaises(ValueError):self.export.image({'token':second['token'],'card_id':'foreign','png':''})
        with self.store.transaction():self.store.put('notes',{'id':'new','task':True,'text':'Fiktiv'})
        with self.assertRaisesRegex(ValueError,'Data er ændret'):self.finish(second['token'])
    def test_data_changed_during_pdf_generation_stops_download(self):
        job=self.export.prepare();self.export.image({'token':job['token'],'card_id':'c','png':'data:image/png;base64,'+base64.b64encode(png()).decode()})
        for ident in job['fronts']:
            self.export.image({'token':job['token'],'card_id':ident,'side':'front','png':'data:image/png;base64,'+base64.b64encode(self.raw_front).decode()})
            self.export.image({'token':job['token'],'card_id':ident,'side':'back','page':0,'pages':1,'png':'data:image/png;base64,'+base64.b64encode(self.raw_back).decode()})
        def change(out,images,count,**kwargs):
            with self.store.transaction():self.store.put('notes',{'id':'during-export','task':True,'text':'Fiktiv nyere opgave'})
            out.write(b'%PDF-FICTIONAL')
        with patch('readable_export.write_image_pdf',side_effect=change):
            with self.assertRaisesRegex(ValueError,'Data er ændret'):self.finish(job['token'])
        self.assertIsNotNone(self.store.get('notes','during-export'))

    def test_missing_canonical_front_blocks_finish(self):
        job=self.export.prepare()
        self.assertEqual(job['fronts'],['c','arch'])
        self.export.image({'token':job['token'],'card_id':'c','png':'data:image/png;base64,'+base64.b64encode(png()).decode()})
        with self.assertRaisesRegex(ValueError,'Ikke alle forsider'):self.finish(job['token'])

    def test_missing_back_page_and_portrait_continuation(self):
        job=self.export.prepare()
        encoded=lambda raw:'data:image/png;base64,'+base64.b64encode(raw).decode()
        self.export.image({'token':job['token'],'card_id':'c','png':encoded(self.raw_front)})
        for ident in job['fronts']:
            self.export.image({'token':job['token'],'card_id':ident,'side':'front','png':encoded(self.raw_front)})
        with self.assertRaisesRegex(ValueError,'Ikke alle IB-bagsider'):self.finish(job['token'])
        self.export.image({'token':job['token'],'card_id':'c','side':'back','page':0,'pages':2,'png':encoded(self.raw_back)})
        self.export.image({'token':job['token'],'card_id':'arch','side':'back','page':0,'pages':1,'png':encoded(self.raw_back)})
        with self.assertRaisesRegex(ValueError,'Ikke alle IB-bagsider'):self.finish(job['token'])
        with self.assertRaisesRegex(ValueError,'Ugyldig IB-side'):
            self.export.image({'token':job['token'],'card_id':'c','side':'back','page':-1,'pages':2,'png':encoded(self.raw_back)})
        with self.assertRaisesRegex(ValueError,'IB-sideantallet'):
            self.export.image({'token':job['token'],'card_id':'c','side':'back','page':1,'pages':3,'png':encoded(self.raw_back)})
        with self.assertRaises(ValueError):
            self.export.image({'token':job['token'],'card_id':'c','side':'back','page':1,'pages':2,'png':encoded(self.raw_front)})
        self.export.image({'token':job['token'],'card_id':'c','side':'back','page':1,'pages':2,'png':encoded(self.raw_back)})
        with zipfile.ZipFile(io.BytesIO(self.finish(job['token']))) as z:
            raw=z.read('PDF/02-alle-IB-bagsider.pdf')
            self.assertIn(b'/Count 3',raw)
            self.assertEqual(raw.count(b'/MediaBox [0 0 595.28 841.89]'),3)

    def test_prepare_reads_geography_once_for_many_cards(self):
        with self.store.transaction():
            for i in range(25):self.store.put('cards',{'id':'extra-'+str(i),'number':str(100+i),'addresses':[]})
        with patch.object(self.store,'all',wraps=self.store.all) as reads:
            self.export.prepare()
        self.assertLessEqual(sum(call.args==('geo',) and not call.kwargs.get('deleted',False) for call in reads.call_args_list),2)

    def test_bag_sources_are_exported_and_unassigned_restricted_rows_block_the_archive(self):
        from readable_export import tables
        with self.store.transaction():
            row=self.store.require('geo','one')
            row.update(source='Overture Maps',country_code='NL',
                       provenance=[{'dataset':'BAG Light','license':'CC0-1.0'}])
            self.store.put('geo',row)
        prepared=self.export.prepare()
        self.assertIn('BAG Light',prepared['cards'][0]['card']['source_notices'][0])
        sources=tables(self.store.state(),self.store.all('geo'))['CSV/adressekilder.csv']
        self.assertIn('one;NL;BAG Light;CC0-1.0;Kadaster',sources.decode('utf-8-sig'))
        with self.store.transaction():
            self.store.put('geo',dict(row,id='unassigned',country_code='DE',
                provenance=[{'dataset':'de/bb/statewide','license':'DL-DE-BY-2.0'}]))
        with self.assertRaisesRegex(ValueError,'vilkår'):
            self.export.prepare()

    def test_unknown_manual_counts_remain_unknown_in_print_and_csv(self):
        from readable_export import tables
        state=self.store.state()
        state['cards']=[{'id':'manual','number':'F107','addresses':[{'road':'Fiktiv intervalvej','numbers':'1–19','count':0,'count_unknown':True}]}]
        files=tables(state,[])
        text=files['CSV/adresser.csv'].decode('utf-8-sig')
        self.assertIn('besøg ukendt',text);self.assertIn('1–19',text)
        import csv
        rows=list(csv.reader(io.StringIO(text),delimiter=';'))
        self.assertEqual(rows[1][9],'')

    def test_csv_formulas_and_multiline_values(self):
        import csv
        rows=list(csv.reader(io.StringIO(csv_file(['tekst'],[['=1+1'],['+Fiktiv'],['@SUM(1)'],['Linje\n"to";æøå']]).decode('utf-8-sig')),delimiter=';'))
        self.assertEqual(rows[1],["'=1+1"]);self.assertEqual(rows[4],['Linje\n"to";æøå'])
    def test_rgba_predictors_and_white_alpha_compositing(self):
        previous=bytes([10,20,30,255,100,120,140,128]);current=bytes([40,50,60,255,180,190,200,0])
        for f in range(5):
            packed=bytearray()
            for row,above in [(previous,bytes(8)),(current,previous)]:
                packed.append(f)
                for x,value in enumerate(row):
                    a=row[x-4] if x>=4 else 0;b=above[x];c=above[x-4] if x>=4 else 0;p=a+b-c
                    da,db,dc=abs(p-a),abs(p-b),abs(p-c);paeth=a if da<=db and da<=dc else b if db<=dc else c
                    predictor=[0,a,b,(a+b)//2,paeth][f];packed.append((value-predictor)&255)
            def chunk(kind,raw):return struct.pack('>I',len(raw))+kind+raw+struct.pack('>I',zlib.crc32(kind+raw)&0xffffffff)
            raw=b'\x89PNG\r\n\x1a\n'+chunk(b'IHDR',struct.pack('>IIBBBBB',2,2,8,6,0,0,0))+chunk(b'IDAT',zlib.compress(packed))+chunk(b'IEND',b'')
            result,w,h=png_image(raw);pixels=zlib.decompress(result)
            self.assertEqual((w,h),(2,2));self.assertEqual(pixels[:4],bytes([0,10,20,30]));self.assertEqual(pixels[-3:],b'\xff\xff\xff')

    def test_rgb_pdf_has_embedded_image_and_valid_page(self):
        raw=png();packed,w,h=png_image(raw);self.assertEqual((w,h),(2200,1560));self.assertEqual(len(zlib.decompress(packed)),1560*(1+2200*3))
        out=io.BytesIO();write_image_pdf(out,[raw],1);value=out.getvalue();self.assertIn(b'/Count 1',value);self.assertIn(b'/Predictor 15',value);self.assertTrue(value.startswith(b'%PDF-'))

if __name__=='__main__':unittest.main()
