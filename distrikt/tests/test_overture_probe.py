import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0,str(Path(__file__).resolve().parents[2]/'scripts'))
from probe_overture_addresses import bbox_value, inspect_geojson, normalize

BBOX=bbox_value('-71.068,42.353,-71.058,42.363')

def feature(ident,number='12-14',country='US',postcode='02108-1234',unit='3B'):
    return {'type':'Feature','id':ident,'geometry':{'type':'Point','coordinates':[-71.064,42.358]},
            'properties':{'theme':'addresses','type':'address','country':country,
                          'number':number,'street':'Fictional Street','postcode':postcode,
                          'postal_city':'Fictional City','unit':unit,'sources':[{'dataset':'Synthetic','license':'CC0'}]}}

class OvertureProbeTests(unittest.TestCase):
    def test_international_strings_are_not_danish_validated(self):
        for number,postcode in [('12-14','02108-1234'),('7/2','SW1A 1AA'),('1 bis','75001'),('B-8',''),('12丁目','100-0001')]:
            row=normalize(feature('a',number=number,postcode=postcode),BBOX)
            self.assertEqual(row['number'],number)
            self.assertEqual(row['postcode'],postcode)
            self.assertEqual(row['unit'],'3B')
            self.assertEqual(row['provenance'][0]['license'],'CC0')

    def test_reject_invalid_and_do_not_silently_merge(self):
        a=feature('a');conflict=feature('a',number='9')
        invalid=feature('bad',country='')
        b=feature('b');c=feature('c')
        with tempfile.TemporaryDirectory() as directory:
            path=Path(directory)/'fixture.json'
            path.write_text(json.dumps({'type':'FeatureCollection','features':[a,conflict,invalid,b,b,c]}),encoding='utf-8')
            result=inspect_geojson(path,BBOX)
        self.assertEqual(result['received'],6)
        self.assertEqual(result['accepted'],2)
        self.assertEqual(result['conflicting_source_ids'],1)
        self.assertEqual(result['possible_duplicate_addresses'],1)
        self.assertEqual(sum(result['rejected'].values()),1)
        self.assertFalse(result['complete'])
        self.assertEqual(result['database_writes'],0)

    def test_global_coordinates_and_area_limits(self):
        row=feature('a',country='NZ',postcode='')
        row['geometry']['coordinates']=[174.765,-36.845]
        result=normalize(row,bbox_value('174.76,-36.85,174.77,-36.84'))
        self.assertEqual(result['country'],'NZ')
        self.assertEqual(result['postcode'],'')
        for bbox in ('-180,-90,180,90','1,1,0,0','nan,1,2,3','0,0,0.1,0.1'):
            with self.assertRaises(ValueError):bbox_value(bbox)
        with self.assertRaises(ValueError):normalize(row,BBOX)

if __name__=='__main__':
    unittest.main()
