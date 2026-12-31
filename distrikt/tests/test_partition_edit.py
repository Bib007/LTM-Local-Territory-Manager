import sys
import unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'app'))
from partition_edit import edited_partition

P=[[10,55],[10.03,55],[10.03,55.03],[10,55.03]]
A=[[10,55],[10.015,55],[10.012,55.015],[10.015,55.03],[10,55.03]]
B=[[10.015,55],[10.03,55],[10.03,55.03],[10.015,55.03],[10.012,55.015]]
ROWS=[{'id':str(i),'road':'Fiktiv vej','number':str(i),'postcode':'9999','lng':x,'lat':y,'count':1} for i,(x,y) in enumerate([(10.005,55.01),(10.013,55.015),(10.025,55.02)])]


class PartitionEditTests(unittest.TestCase):
    def test_bent_boundary_changes_address_ownership(self):
        parts=edited_partition(P,ROWS,[A,B],2)
        self.assertEqual([p['visits'] for p in parts],[1,2])
        # Moving the shared knuckle to the right transfers one address.
        a=[p[:] for p in A];b=[p[:] for p in B]
        a[2]=b[4]=[10.018,55.015]
        parts=edited_partition(P,ROWS,[a,b],2)
        self.assertEqual([p['visits'] for p in parts],[2,1])
    def test_gap_overlap_changed_parent_and_address_on_edge_rejected(self):
        for point in ([10.010,55.015],[10.014,55.015]):
            a=[p[:] for p in A];a[2]=point
            with self.assertRaises(ValueError):edited_partition(P,ROWS,[a,B],2)
        rows=[*ROWS,dict(ROWS[0],id='edge',number='99',lng=10.012,lat=55.015)]
        with self.assertRaises(ValueError):edited_partition(P,rows,[A,B],2)
        a=[p[:] for p in A];a[0]=[10.0001,55]
        with self.assertRaises(ValueError):edited_partition(P,ROWS,[a,B],2)
    def test_same_house_across_boundary_rejected(self):
        rows=[*ROWS,dict(ROWS[0],id='other-unit',lng=10.025,lat=55.02)]
        with self.assertRaises(ValueError):edited_partition(P,rows,[A,B],2)
    def test_three_parts_with_t_junction(self):
        a=[[10,55],[10.015,55],[10.015,55.03],[10,55.03]]
        b=[[10.015,55],[10.03,55],[10.03,55.015],[10.015,55.015]]
        c=[[10.015,55.015],[10.03,55.015],[10.03,55.03],[10.015,55.03]]
        rows=[ROWS[0],dict(ROWS[1],lng=10.025,lat=55.01),ROWS[2]]
        self.assertEqual([p['visits'] for p in edited_partition(P,rows,[a,b,c],3)],[1,1,1])

    def test_slide_endpoints_and_remove_bend_preserves_exterior(self):
        a=[[10,55],[10.018,55],[10.017,55.03],[10,55.03]]
        b=[[10.018,55],[10.03,55],[10.03,55.03],[10.017,55.03]]
        parts=edited_partition(P,ROWS,[a,b],2)
        self.assertEqual([p['visits'] for p in parts],[2,1])
        a[1]=b[0]=[10.018,55.0002]
        with self.assertRaises(ValueError):edited_partition(P,ROWS,[a,b],2)

    def test_removing_redundant_exterior_point_preserves_original_shape(self):
        parent=[[10,55],[10.005,55],[10.03,55],[10.03,55.03],[10,55.03]]
        self.assertEqual([p['visits'] for p in edited_partition(parent,ROWS,[A,B],2)],[1,2])

    def test_rounding_at_outer_edge_can_be_split_again(self):
        from territory_partition import split_selected
        edge=dict(ROWS[0],lat=54.9999999)
        parts=edited_partition(P,[edge,*ROWS[1:]],[A,B],2)
        self.assertEqual(parts[0]['members'],[edge])
        companion=dict(ROWS[1],lng=10.011,lat=55.026)
        self.assertEqual(len(split_selected(A,[edge],[companion])),2)
        with self.assertRaises(ValueError):
            edited_partition(P,[dict(edge,lat=54.9999997),*ROWS[1:]],[A,B],2)
