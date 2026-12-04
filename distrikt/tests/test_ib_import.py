"""Incomplete fictional XLSX/CSV IB, confirmed imports and atomic effects."""
import base64
from copy import deepcopy
import io
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch
import zipfile
from xml.sax.saxutils import escape
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'app'))
from ib_import import HEADERS,template_xlsx
from card_import import xlsx_rows
from portable import snapshot,Restores
from store import Store

def workbook(headers,rows):
    template=template_xlsx();out=io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(template)) as source,zipfile.ZipFile(out,'w') as result:
        for name in source.namelist():
            raw=source.read(name)
            if name=='xl/worksheets/sheet1.xml':
                table=''.join('<row r="'+str(n)+'">'+''.join('<c r="'+chr(65+i)+str(n)+'" t="inlineStr"><is><t>'+escape(str(value))+'</t></is></c>' for i,value in enumerate(values))+'</row>' for n,values in enumerate([headers]+rows,1))
                text=raw.decode();a=text.index('<sheetData>');b=text.index('</sheetData>')
                raw=(text[:a]+'<sheetData>'+table+text[b:]).encode()
            result.writestr(name,raw)
    return base64.b64encode(out.getvalue()).decode()

class IBImportTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.s=Store(self.temp.name)
        self.card=self.s.mutate('card.save',{'number':'F001','temporary':True})['id']
        for side in ('front','back'):self.s.mutate('revision.approve',{'card_id':self.card,'side':side})
    def tearDown(self):self.s.close();self.temp.cleanup()
    def preview(self,content,**kw):return self.s.mutate('setup.ib.preview',{'content':content,'date':'2026-10-01',**kw})
    def apply(self,p,**kw):return self.s.mutate('setup.ib.apply',{'token':p['token'],'confirm':'IMPORTÉR IB',**kw})

    def test_manual_mode_leaves_unique_local_match_unlinked_until_explicit_edit(self):
        unit={'id':'fictional-unit','entity':'address','road':'Fiktiv vej','number':'1','postcode':'9999','lng':10,'lat':55,'count':1,'type':'Hus'}
        self.s.mutate('geo.import',{'records':[unit],'source':'Fictional local data','label':'Invented'})
        self.s.mutate('geo.assign',{'card_id':self.card,'address_ids':[unit['id']]})
        content='kortnummer;vejnavn;husnummer;postnummer;dato\nF001;Fiktiv vej;1;9999;2024'
        automatic=self.preview(content);self.assertEqual(automatic['rows'][0]['record']['address_id'],unit['id'])
        manual=self.preview(content,address_mode='manual');self.assertNotIn('address_id',manual['rows'][0]['record'])
        self.apply(manual,acknowledge=True);item=self.s.all('ib')[0];ident=item['id']
        self.s.mutate('ib.save',{**item,'address_id':unit['id']})
        linked=self.s.require('ib',ident);self.assertEqual(linked['address_id'],unit['id']);self.assertEqual((linked['date'],linked['date_text']),('','2024'))

    def test_separate_excel_front_and_back_need_no_dar_or_geography(self):
        from test_card_import import xlsx_file
        front=xlsx_file([['M001','','','By','Fiktiv vej','hele vejen','','','','','12']])
        p=self.s.mutate('setup.card-import.preview',front)
        self.s.mutate('setup.card-import.apply',{'token':p['token'],'confirm':'IMPORTÉR KORT'})
        card=next(c for c in self.s.all('cards') if c['number']=='M001')
        self.assertEqual(card['addresses'][0]['numbers'],'hele vejen');self.assertFalse(card.get('address_ids'));self.assertEqual(self.s.all('geo'),[])
        back=workbook(['kortnummer','vejnavn','husnummer','dato'],[['M001','Fiktiv vej','23-25 & 24-26','2024']])
        p=self.preview(back,name='manual-back.xlsx',address_mode='manual');self.assertEqual((p['new'],p['errors']),(1,0))
        self.apply(p,acknowledge=True);item=self.s.all('ib')[0]
        self.assertEqual((item['card_id'],item['number'],item['date_text']),(card['id'],'23-25 & 24-26','2024'));self.assertNotIn('address_id',item)
        self.assertEqual(self.s.all('geo'),[]);self.assertEqual(self.s.require('cards',card['id'])['addresses'][0]['count'],12)

    def test_template_is_blank_text_format_and_no_private_data(self):
        raw=template_xlsx();self.assertEqual(raw,template_xlsx())
        self.assertEqual(xlsx_rows(raw,sheet_name='IB'),[(1,HEADERS)])
        with zipfile.ZipFile(io.BytesIO(raw)) as book:
            xml=book.read('xl/worksheets/sheet1.xml').decode()
            self.assertIn('style="1"',xml);self.assertIn('numFmtId="49"',book.read('xl/styles.xml').decode())
            self.assertNotIn('F001',xml);self.assertNotIn('<f>',xml)
    def test_missing_postcode_column_needs_card_and_explicit_review_then_preserves_manual_line(self):
        raw=workbook(['vejnavn','husnummer'],[['Fiktiv vej','01A']])
        p=self.preview(raw,name='fiktiv.xlsx');self.assertEqual(p['errors'],1)
        before=deepcopy(self.s.require('cards',self.card));revision=self.s.revision
        p=self.preview(raw,name='fiktiv.xlsx',card_id=self.card)
        self.assertEqual((p['new'],p['errors'],p['warnings']),(1,0,1));self.assertIn('postnummer',p['missing_columns'])
        self.assertTrue(any('Postnummer mangler' in w for w in p['rows'][0]['warnings']))
        self.assertEqual(self.s.revision,revision);self.assertEqual(self.s.all('ib'),[])
        with self.assertRaisesRegex(ValueError,'bekræft'):self.apply(p)
        self.apply(p,acknowledge=True);ib=self.s.all('ib')[0]
        self.assertEqual((ib['road'],ib['number'],ib['date']),('Fiktiv vej','01A','2026-10-01'))
        self.assertFalse(ib.get('address_id'));self.assertEqual(ib['missing_fields'],['postcode'])
        after=self.s.require('cards',self.card)
        self.assertEqual(before['addresses'],after['addresses']);self.assertEqual(before['front_revision'],after['front_revision']);self.assertTrue(after['back_revision'])
        self.assertEqual(self.s.all('geo'),[])
    def test_manual_duplicates_skip_and_postcode_can_be_completed_normally(self):
        text='kortnummer;vejnavn;husnummer\nF001;Fiktiv vej;2\nF001;Fiktiv vej;2\n'
        p=self.preview(text);self.assertEqual((p['new'],p['existing']),(1,1))
        self.assertEqual(self.apply(p,acknowledge=True),{'count':1,'skipped':1,'cards':1})
        p=self.preview(text);self.assertEqual((p['new'],p['existing']),(0,2))
        self.assertEqual(self.apply(p),{'count':0,'skipped':2,'cards':0})
        ib=self.s.all('ib')[0];self.s.mutate('ib.save',{**ib,'postcode':'9999'})
        self.assertEqual(self.s.all('ib')[0]['missing_fields'],[])
        self.assertEqual(self.s.all('ib')[0]['postcode'],'9999')
    def test_unmatched_known_postcode_is_explicit_manual_not_a_guessed_address(self):
        p=self.preview('kortnummer;vejnavn;husnummer;postnummer;etage;dør\nF001;Fiktiv ukendt;4;9999;1;tv')
        self.assertEqual(p['warnings'],1);self.apply(p,acknowledge=True)
        ib=self.s.all('ib')[0];self.assertEqual(ib['number'],'4, 1 tv');self.assertEqual(ib['postcode'],'9999');self.assertFalse(ib.get('address_id'))
    def test_month_year_and_text_dates_preserve_uncertainty(self):
        content='kortnummer;vejnavn;husnummer;dato\nF001;Fiktiv vej;1;2025\nF001;Fiktiv vej;2;2025-03\nF001;Fiktiv vej;3;forår 2024'
        p=self.preview(content)
        self.assertEqual((p['new'],p['errors'],p['warnings']),(3,0,3))
        with self.assertRaisesRegex(ValueError,'bekræft'):self.apply(p)
        self.apply(p,acknowledge=True)
        self.assertEqual([(r['date'],r['date_text']) for r in sorted(self.s.all('ib'),key=lambda r:r['number'])],
                         [('', '2025'),('', '2025-03'),('', 'forår 2024')])
        item=next(r for r in self.s.all('ib') if r['number']=='2')
        self.s.mutate('ib.save',{**item,'date':'2025-03-01','date_text':''})
        self.assertEqual(self.s.require('ib',item['id'])['date'],'2025-03-01')
        self.assertNotIn('date_text',self.s.require('ib',item['id']))
    def test_import_month_year_words_and_excel_year_without_invented_date(self):
        cases=[({'content':'kortnummer;vejnavn;husnummer;dato\nF001;Fiktiv vej;1;marts 2024'},'marts 2024'),
               ({'name':'fictional.xlsx','content':workbook(['kortnummer','vejnavn','husnummer','dato'],[['F001','Fiktiv vej','2','2024']]),'encoding':'base64'},'2024')]
        for payload,expected in cases:
            p=self.preview(**payload)
            self.assertEqual((p['new'],p['errors'],p['warnings']),(1,0,1))
            self.apply(p,acknowledge=True)
            item=next(i for i in self.s.all('ib') if i.get('date_text')==expected)
            self.assertEqual(item['date'],'')

    def test_invalid_exact_import_date_does_not_become_free_text(self):
        p=self.preview('kortnummer;vejnavn;husnummer;dato\nF001;Fiktiv vej;1;2025-99-99')
        self.assertEqual(p['errors'],1)
    def test_unknown_card_and_invalid_values_block_whole_file(self):
        for line in ('Ukendt;Fiktiv vej;2;9999','F001;Fiktiv vej;2;99','F001;Fiktiv vej;;9999','F001;'+('x'*121)+';2;9999'):
            p=self.preview('kortnummer;vejnavn;husnummer;postnummer\n'+line,card_id=self.card)
            self.assertEqual(p['errors'],1)
            with self.assertRaises(ValueError):self.apply(p,acknowledge=True)
        self.assertEqual(self.s.all('ib'),[])
    def test_failure_during_normal_domain_write_rolls_back_all_rows_and_revisions(self):
        p=self.preview('kortnummer;vejnavn;husnummer\nF001;Fiktiv vej;2\nF001;Fiktiv vej;3')
        before=deepcopy(self.s.state());original=self.s._mutate
        def fail(action,data):
            if action=='ib.save' and data['number']=='3':raise OSError('Fictional storage failure')
            return original(action,data)
        with patch.object(self.s,'_mutate',side_effect=fail),self.assertRaises(OSError):self.apply(p,acknowledge=True)
        self.assertEqual(self.s.state(),before)
    def test_backup_retains_missing_marker_without_exporting_anything_else(self):
        p=self.preview('kortnummer;vejnavn;husnummer\nF001;Fiktiv vej;2');self.apply(p,acknowledge=True)
        raw=snapshot(self.s,'fictional')
        with tempfile.TemporaryDirectory() as other:
            target=Store(other);restores=Restores(target,'fictional');check=restores.preview(raw)
            restores.apply(check['token'])
            self.assertEqual(target.all('ib')[0]['missing_fields'],['postcode']);target.close()

if __name__=='__main__':unittest.main()
