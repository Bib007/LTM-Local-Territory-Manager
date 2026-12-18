"""E67 available-card display accepts only the minimized C17 shape."""
from pathlib import Path
import shutil
import subprocess
import unittest


@unittest.skipUnless(shutil.which("node"), "Node required for Portal browser module")
class AvailableSummaryTests(unittest.TestCase):
    def test_strict_display_shape_no_geometry_or_hidden_ids(self):
        root = Path(__file__).resolve().parents[2]
        script = """
import assert from 'node:assert/strict';
import {availableTerritoryRows as rows} from './portal/frontend/portal-login.mjs';
const card={card_id:'00000000-0000-4000-8000-000000000001', number:'E67', name:'Fictional',
            area:'Test', boundary_simplified:[[[1,2]]], visit_count:0, last_completed_date:'2026-12-01',
            card_revision:1, projection_revision:1, generation:1};
assert.deepEqual(rows({cards:[card]}),[{number:'E67',name:'Fictional',area:'Test',visits:0,completed:'2026-12-01'}]);
assert.deepEqual(rows({cards:[]}),[]);
for(const cards of [[{...card,addresses:['synthetic canary']}],[{...card,generation:0}],
                    [{...card,last_completed_date:'2026-02-31'}],[card,card]]){
  assert.throws(()=>rows({cards}),/Unconfirmed/);
}
assert.equal(rows({cards:[{...card,visit_count:null,last_completed_date:null}]})[0].visits,null);
"""
        subprocess.run(["node", "--input-type=module", "-e", script], cwd=root,
                       check=True, capture_output=True, text=True)
