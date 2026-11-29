import json
import sys
import tempfile
import unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'app'))
from overture_preview import bbox_value,parse_preview,failure_code,worker_failure

class OverturePreviewTests(unittest.TestCase):
    def test_diagnostic_codes_never_include_private_content(self):
        for raw,code in [('SSL certificate problem /Users/private','OV-TLS'),
                         ('ModuleNotFoundError: hidden','OV-PACKAGE'),
                         ('Could not resolve host: secret','OV-NET'),
                         ('Operation timed out','OV-TIMEOUT'),
                         ('AccessDenied secret','OV-SOURCE'),
                         ('private path','OV-WORKER')]:
            self.assertEqual(failure_code(1,raw),code)
            self.assertNotIn(raw,str(worker_failure(code)))
        self.assertEqual(failure_code(-11,''),'OV-WORKER-SIGNAL')

    def test_brandenburg_license_specific_allowlist(self):
        from overture_licenses import notices,check_output,BRANDENBURG_NOTICE
        bb={'dataset':'de/bb/statewide','license':'DL-DE-BY-2.0'}
        self.assertEqual(notices([bb],'DE'),[BRANDENBURG_NOTICE])
        self.assertIsNone(notices([bb],'NL'))
        self.assertIsNone(notices([{'dataset':'unknown','license':'CC0-1.0'}],'NL'))
        self.assertIsNone(notices([{'dataset':'BAG Light','license':'CC0-1.0'}],'DE'))
        with self.assertRaises(ValueError):
            check_output([{'address_ids':['overture:legacy']}], [
                {'id':'overture:legacy','source':'Overture Maps','country_code':'NL'}
            ])
        self.assertIsNone(notices([dict(bb,dataset='de/unknown')],'DE'))
        self.assertIsNone(notices([bb,{'dataset':'unknown','license':'LicenseRef-Proprietary'}],'DE'))
        with self.assertRaises(ValueError):check_output([{'geo_addresses':[{'source':'Overture Maps','provenance':[bb],'country_code':'DE'}]}])
        check_output([{'geo_addresses':[{'source':'Overture Maps','provenance':[{'dataset':'BAG Light','license':'CC0-1.0'}],'country_code':'NL'}]}])

    def test_license_gate(self):
        def feature(ident,licenses):
            return {'type':'Feature','id':ident,'geometry':{'type':'Point','coordinates':[4.89,52.37]},
              'properties':{'country':'NL','street':'Fictief','number':'7/2','postcode':'1234 AB',
              'sources':[{'dataset':'BAG Light','license':x} for x in licenses]}}
        features=[feature('a',['CC0-1.0']),feature('b',['LicenseRef-Proprietary']),
                  feature('c',[]),feature('d',['CC0-1.0','CC-BY-4.0']),
                  feature('e',['CC0-1.0']),feature('e',['LicenseRef-Proprietary'])]
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)/'f.json'
            path.write_text(json.dumps({'type':'FeatureCollection','features':features}))
            result=parse_preview(path,bbox_value('4.885,52.365,4.895,52.375'))
        self.assertEqual(result['accepted'],1)
        self.assertEqual(result['restricted'],4)
        self.assertEqual(result['database_writes'],0)
        self.assertEqual(result['geojson']['features'][0]['id'],'a')
        self.assertEqual(result['sample'][0]['postcode'],'1234 AB')
        self.assertEqual(result['sample'][0]['provenance'][0]['license'],'CC0-1.0')

if __name__=='__main__':unittest.main()
