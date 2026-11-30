import sys
import unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'app'))
from geography import international_rows
class LayoutTests(unittest.TestCase):
    def test_locality_groups_postcodes_without_inventing_numbers(self):
        rows=[dict(id=str(n),road='Boeier 02',city='Lelystad',country_code='NL',postcode=p,number=str(n),type='Hus',count=1)
              for n,p in [(1,'8242CD'),(3,'8242CD'),(5,'8242CE'),(9,'8242CG'),(2,'8242CC')]]
        result=international_rows(rows)
        self.assertEqual(len(result),1)
        self.assertEqual(result[0]['road'],'Boeier 02')
        self.assertEqual(result[0]['count'],5)
        self.assertIn('1–5',result[0]['numbers'])
        self.assertIn('9',result[0]['numbers'])
        self.assertNotIn('5–9',result[0]['numbers'])
        exact=international_rows(rows,{'international_number_style':'exact'})
        self.assertEqual(exact[0]['numbers'],'1 & 2 & 3 & 5 & 9')
        self.assertEqual(len(international_rows(rows,{'international_street_grouping':'postcode'})),4)
    def test_unknown_locality_is_not_merged(self):
        rows=[dict(id=str(n),road='Main',country_code='US',postcode=p,number='12-14',count=1) for n,p in [(1,'12345'),(2,'54321')]]
        self.assertEqual(len(international_rows(rows)),2)
        self.assertTrue(all(r['numbers']=='12-14' for r in international_rows(rows)))
if __name__=='__main__':unittest.main()
