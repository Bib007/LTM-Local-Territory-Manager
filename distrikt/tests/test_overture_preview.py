import importlib.util
import io
import json
import subprocess
import urllib.error
import sys
import tempfile
import unittest
from unittest.mock import patch
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'app'))
from overture_preview import bbox_value,parse_preview,failure_code,worker_failure,download_preview,s3_proxy

class OverturePreviewTests(unittest.TestCase):
    def test_diagnostic_codes_never_include_private_content(self):
        for raw,code in [('SSL certificate problem /Users/private','OV-TLS'),
                         ('ModuleNotFoundError: hidden','OV-PACKAGE'),
                         ('Could not resolve host: secret','OV-NET'),
                         ('Operation timed out','OV-TIMEOUT'),
                         ('AccessDenied secret','OV-SOURCE'),
                         ('AWS Error SLOW_DOWN during GetObject','OV-SOURCE-TEMP'),
                         ('HTTP Error 503: Service Unavailable','OV-SOURCE-TEMP'),
                         ('path /private/503-value','OV-WORKER'),
                         ('private path','OV-WORKER')]:
            self.assertEqual(failure_code(1,raw),code)
            self.assertNotIn(raw,str(worker_failure(code)))
        self.assertEqual(failure_code(-11,''),'OV-WORKER-SIGNAL')

    def test_retries_a_transient_fetch_with_clean_output_once(self):
        calls=[]
        def process(args, **kw):
            target=Path(args[-1])
            self.assertFalse(target.exists(), 'Partial files must not cross attempts')
            calls.append(kw['timeout'])
            if len(calls)==1:
                target.write_text('fictional partial file')
                kw['stderr'].write(b'HTTP Error 503: Service Unavailable')
                return subprocess.CompletedProcess(args,1)
            target.write_text(json.dumps({'type':'FeatureCollection','features':[]}))
            return subprocess.CompletedProcess(args,0)
        with patch('overture_preview.available',return_value=True), patch('overture_preview.subprocess.run',side_effect=process), patch('overture_preview.time.sleep') as backoff:
            result=download_preview('4.885,52.365,4.895,52.375')
        self.assertEqual(len(calls),2)
        self.assertLessEqual(calls[1],calls[0])
        self.assertEqual(result['database_writes'],0)
        backoff.assert_called_once_with(2)

    def test_permanent_failure_is_not_retried_and_transient_can_still_exhaust_attempts(self):
        for raw,code,attempts in [(b'AccessDenied private','OV-SOURCE',1),
                                  (b'certificate private','OV-TLS',1),
                                  (b'HTTP Error 429: private','OV-SOURCE-TEMP',3)]:
            with self.subTest(code=code):
                def process(args, **kw):
                    kw['stderr'].write(raw)
                    return subprocess.CompletedProcess(args,1)
                with patch('overture_preview.available',return_value=True), patch('overture_preview.subprocess.run',side_effect=process) as run, patch('overture_preview.time.sleep'):
                    with self.assertRaisesRegex(ValueError,code) as failed:
                        download_preview('4.885,52.365,4.895,52.375')
                self.assertEqual(run.call_count,attempts)
                self.assertNotIn('private',str(failed.exception))

    def test_boundary_job_classifies_source_failure_as_retryable_not_validation(self):
        from geodata import Downloads
        from ui_errors import error_payload
        downloads=Downloads(None,address_source=object())
        downloads.jobs['fictional']={}
        failure=worker_failure('OV-SOURCE-TEMP')
        self.assertEqual(error_payload(failure)['ui_error']['params']['code'],'OV-SOURCE-TEMP')
        with patch('overture_download.download',side_effect=failure):
            downloads.run('fictional','boundary',{'_provider':'overture'})
        self.assertEqual(downloads.jobs['fictional']['reason'],'source')
        self.assertTrue(downloads.jobs['fictional']['retryable'])
        self.assertGreaterEqual(downloads.jobs['fictional']['retry_after'],15)

    def test_native_s3_uses_only_configured_https_proxy_and_honors_no_proxy(self):
        proxy='http://proxy.example.invalid:8080'
        with patch('overture_preview.urllib.request.getproxies',return_value={'https':proxy}), patch('overture_preview.urllib.request.proxy_bypass',return_value=False) as bypass:
            self.assertEqual(s3_proxy(),proxy)
            bypass.assert_called_once_with('overturemaps-us-west-2.s3.us-west-2.amazonaws.com')
        with patch('overture_preview.urllib.request.getproxies',return_value={'https':proxy}), patch('overture_preview.urllib.request.proxy_bypass',return_value=True):
            self.assertIsNone(s3_proxy())
        for config in ({'http':proxy},{'https':'socks5://proxy.example.invalid:8080'}):
            with patch('overture_preview.urllib.request.getproxies',return_value=config), patch('overture_preview.urllib.request.proxy_bypass',return_value=False):
                self.assertIsNone(s3_proxy())

    def test_native_smoke_reports_controlled_reason_without_private_response(self):
        path=Path(__file__).resolve().parents[2]/'scripts/check_native_desktop.py'
        spec=importlib.util.spec_from_file_location('check_native_desktop',path)
        smoke=importlib.util.module_from_spec(spec);spec.loader.exec_module(smoke)
        for supplied,expected in [('OV-SOURCE','OV-SOURCE'),('OV-SOURCE-TEMP','OV-SOURCE-TEMP'),
                                  ('OV-NOT-A-REAL-CODE','unclassified'),('/private/blob','unclassified')]:
            body=json.dumps({'error':'private provider payload','ui_error':{
                'key':smoke.OVERTURE_ERROR_KEY,'params':{'code':supplied}}}).encode()
            failure=urllib.error.HTTPError('http://127.0.0.1/',400,'private',{},io.BytesIO(body))
            with patch.object(smoke.urllib.request,'build_opener') as opener:
                opener.return_value.open.side_effect=failure
                with self.assertRaises(RuntimeError) as raised:
                    smoke.request('http://127.0.0.1','/api/address-source/overture-preview')
            self.assertEqual(str(raised.exception),f'Native Overture preview failed: HTTP 400 ({expected})')
            self.assertNotIn('private',str(raised.exception))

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

    def test_reviewed_country_sources_and_output_permissions(self):
        from overture_licenses import address_permissions, check_output, check_shared_pdf, notices

        def address(country,dataset,license_id):
            return {'source':'Overture Maps','country_code':country,
                    'provenance':[{'dataset':dataset,'license':license_id}]}

        cases = [
            ('SK','sk/countrywide','CC0-1.0',True),
            ('LU','lu/countrywide','CC0-1.0',True),
            ('DE','de/berlin','DL-DE-ZERO-2.0',True),
            ('DE','de/he/statewide','DL-DE-ZERO-2.0',True),
            ('DE','de/nw/statewide','DL-DE-ZERO-2.0',True),
            ('BE','be/bru/bosa-region-brussels-fr','CC-BY-4.0',False),
            ('BE','be/vlg/bosa-region-flanders-nl','CC-BY-4.0',False),
            ('BE','be/wal/bosa-region-wallonia-fr','CC-BY-4.0',False),
            ('FI','fi/countrywide-fi','CC-BY-4.0',False),
            ('NO','no/countrywide','CC-BY-4.0',False),
            ('CZ','ČÚZK','CC-BY-4.0',False),
            ('IT','it/countrywide','CC-BY-4.0',False),
            ('TW','tw/tpe/regionwide','CC-BY-4.0',False),
            ('LV','lv/countrywide','CC-BY-4.0',False),
            ('NZ','nz/countrywide','CC-BY-4.0',False),
        ]
        for country,dataset,license_id,can_print in cases:
            with self.subTest(dataset=dataset):
                item=address(country,dataset,license_id)
                policy=address_permissions(item)
                self.assertTrue(policy['digital_map_allowed'])
                self.assertEqual(policy['clean_print'],can_print)
                self.assertTrue(policy['source_notices'])
                card={'geo_addresses':[item]}
                check_shared_pdf(card)
                if can_print:
                    check_output([card])
                else:
                    with self.assertRaises(ValueError):
                        check_output([card])
                    self.assertIn('https://creativecommons.org/licenses/by/4.0/',policy['source_notices'][0])
                self.assertIsNone(notices(item['provenance'],'DK'))
                item['provenance'].append({'dataset':'other','license':'CC0-1.0'})
                with self.assertRaises(ValueError):
                    check_shared_pdf(card)

        for country,dataset in [('EE','ee/countrywide'),('BR','br/sp/statewide')]:
            item=address(country,dataset,'LicenseRef-Proprietary')
            self.assertFalse(address_permissions(item)['digital_map_allowed'])
            self.assertFalse(address_permissions(item)['clean_print'])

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
        self.assertIn({'country':'NL','dataset':'BAG Light','license':'LicenseRef-Proprietary','count':2},
                      result['restricted_sources'])
        from overture_licenses import REGISTRY_VERSION
        self.assertEqual(result['registry_version'],REGISTRY_VERSION)
        self.assertEqual(result['database_writes'],0)
        self.assertEqual(result['geojson']['features'][0]['id'],'a')
        self.assertEqual(result['sample'][0]['postcode'],'1234 AB')
        self.assertEqual(result['sample'][0]['provenance'][0]['license'],'CC0-1.0')

if __name__=='__main__':unittest.main()
