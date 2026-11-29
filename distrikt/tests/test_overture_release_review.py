"""Fictional data and fake transport only; never writes to application storage."""
import io
import json
from pathlib import Path
import sys
import unittest
sys.path.insert(0,str(Path(__file__).resolve().parents[2]/'scripts'))
from review_overture_release import CATALOG,SAMPLES,SOURCES,latest_release,discovery,release_key,summarize,sample_bounds


class ReleaseReviewTests(unittest.TestCase):
    def test_catalog_and_numeric_revision(self):
        def opener(request,timeout):
            self.assertEqual(request.full_url,CATALOG)
            self.assertEqual(timeout,30)
            return io.BytesIO(b'{"latest":"2026-12-16.10"}')
        self.assertEqual(latest_release(opener),'2026-12-16.10')
        self.assertTrue(discovery('2026-12-16.10','2026-12-16.2')['new_release'])
        self.assertFalse(discovery('2026-12-16.0','2026-12-16.0')['new_release'])
        self.assertTrue(discovery('2026-11-18.0','2026-12-16.0')['catalog_older'])
        for bad in ('latest','2026-02-30.0','2026-11-18.0\nunsafe','https://example.invalid'):
            with self.assertRaises(ValueError):release_key(bad)

    def test_samples_cover_registry(self):
        self.assertEqual(set(SAMPLES),set(SOURCES))
        for center in SAMPLES.values():self.assertEqual(len(sample_bounds(center)),4)

    def test_unknown_and_mixed_licenses_not_approved(self):
        expected=('NL','BAG Light');bbox=[4.88,52.36,4.90,52.38]
        def feature(ident,sources):
            return {'type':'Feature','id':ident,'geometry':{'type':'Point','coordinates':[4.89,52.37]},
                    'properties':{'country':'NL','street':'Fictional road','number':'1','sources':sources}}
        good={'dataset':'BAG Light','license':'CC0-1.0'}
        bad={'dataset':'BAG Light','license':'LicenseRef-Proprietary'}
        data=[feature('one',[good]),feature('two',[bad]),feature('three',[good,bad]),{'bad':True}]
        report=summarize(data,bbox,expected)
        self.assertEqual(report['approved_records'],1)
        self.assertEqual(report['expected_source_records'],1)
        self.assertEqual(report['rejected'],1)
        self.assertTrue(report['needs_review'])
        self.assertEqual(report['unknown_metadata'][0]['count'],2)
        self.assertNotIn('Fictional road',json.dumps(report))
        self.assertFalse(summarize([feature('one',[good])],bbox,expected)['needs_review'])
        self.assertTrue(summarize([],bbox,expected)['needs_review'])

    def test_expansion_policies_keep_attribution_and_output_gates(self):
        from overture_licenses import address_permissions
        keys=[("DE","de/hb/statewide"),("DE","de/ni/statewide"),("DE","de/sh/statewide"),("DE","de/mv/statewide"),("DE","de/hh/statewide"),("DE","de/bw/statewide"),("DE","de/sn/statewide"),("DE","de/th/statewide"),("DE","de/rp/statewide"),("DE","de/st/statewide"),("CA","ca/qc/province")]
        for country,dataset in keys:
            policy=SOURCES[country,dataset]
            address={'source':'Overture Maps','country_code':country,'provenance':[{'dataset':dataset,'license':policy.license_id}]}
            permissions=address_permissions(address)
            self.assertTrue(permissions['digital_map_allowed'])
            self.assertFalse(permissions['clean_print'])
            self.assertEqual(permissions['share_pdf_allowed'],policy.license_id=='CC-BY-4.0')
            self.assertIn(policy.license_url,permissions['source_notices'][0])
            address['provenance'][0]['license']='CC0-1.0'
            self.assertFalse(address_permissions(address)['digital_map_allowed'])

    def test_nad_and_poland_scope_and_license(self):
        from overture_licenses import address_permissions
        for country,dataset,clean in [('US','National Address Database',True),('PL','pl/mazowieckie',False),('PL','pl/malopolskie',False)]:
            policy=SOURCES[country,dataset]
            row={'source':'Overture Maps','country_code':country,'provenance':[{'dataset':dataset,'license':policy.license_id}]}
            result=address_permissions(row)
            self.assertTrue(result['digital_map_allowed'])
            self.assertTrue(result['share_pdf_allowed'])
            self.assertEqual(result['clean_print'],clean)
            self.assertIn(policy.license_url,result['source_notices'][0])
            row['provenance'].append({'dataset':'unreviewed','license':policy.license_id})
            self.assertFalse(address_permissions(row)['digital_map_allowed'])
        self.assertIn('not intended for mailing lists',SOURCES['US','National Address Database'].digital_notice)

    def test_v6_policy_permissions(self):
        from overture_licenses import address_permissions
        for country,dataset,clean,shared in [('US','us/ca/san_francisco',True,True),('US','us/ca/san_diego',False,True),('DE','de/sl/statewide',False,False)]:
            policy=SOURCES[country,dataset]
            row={'source':'Overture Maps','country_code':country,'provenance':[{'dataset':dataset,'license':policy.license_id}]}
            result=address_permissions(row)
            self.assertTrue(result['digital_map_allowed'])
            self.assertEqual(result['clean_print'],clean)
            self.assertEqual(result['share_pdf_allowed'],shared)
            row['provenance'][0]['license']='LicenseRef-Proprietary'
            self.assertFalse(address_permissions(row)['digital_map_allowed'])

    def test_spain_official_continua_attribution(self):
        from overture_licenses import address_permissions
        policy=SOURCES['ES','es/countrywide']
        self.assertIn('Obra derivada de CartoCiudad Continua CC-BY 4.0 scne.es',policy.digital_notice)
        row={'source':'Overture Maps','country_code':'ES','provenance':[{'dataset':'es/countrywide','license':'CC-BY-4.0'}]}
        permissions=address_permissions(row)
        self.assertTrue(permissions['digital_map_allowed'])
        self.assertTrue(permissions['share_pdf_allowed'])
        self.assertFalse(permissions['clean_print'])
        row['provenance'][0]['license']='LicenseRef-Proprietary'
        self.assertFalse(address_permissions(row)['digital_map_allowed'])

    def test_v8_exact_regional_policies(self):
        from overture_licenses import address_permissions
        for country,dataset in [("PL","pl/pomorskie"),("PL","pl/dolnoslaskie"),("PL","pl/wielkopolskie"),("PL","pl/lodzkie"),("PL","pl/slaskie"),("PL","pl/lubelskie"),("PL","pl/podlaskie"),("PL","pl/zachodniopomorskie"),("PL","pl/swietokrzyskie"),("PL","pl/podkarpackie"),("PL","pl/opolskie"),("PL","pl/warminsko-mazurskie"),("PL","pl/lubuskie"),("PL","pl/kujawsko-pomorskie"),("TW","tw/nwt/regionwide"),("TW","tw/tao/regionwide"),("TW","tw/hsz/regionwide"),("TW","tw/tnn/regionwide"),("TW","tw/khh/regionwide"),("TW","tw/txg/regionwide"),("TW","tw/kee/regionwide"),("TW","tw/cha/regionwide"),("TW","tw/hua/regionwide"),("TW","tw/pif/regionwide"),("TW","tw/mia/regionwide-zh"),("TW","tw/hsq/regionwide"),("TW","tw/yun/regionwide"),("TW","tw/ttt/regionwide"),("TW","tw/kin/regionwide"),("TW","tw/pen/regionwide")]:
            policy=SOURCES[country,dataset]
            row={'source':'Overture Maps','country_code':country,'provenance':[{'dataset':dataset,'license':policy.license_id}]}
            result=address_permissions(row)
            self.assertTrue(result['digital_map_allowed'])
            self.assertTrue(result['share_pdf_allowed'])
            self.assertFalse(result['clean_print'])
            row['provenance'][0]['license']='LicenseRef-Proprietary'
            self.assertFalse(address_permissions(row)['digital_map_allowed'])
