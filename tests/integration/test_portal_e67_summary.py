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
import {projectTerritory, mineCardFacts, availableTerritoryRows as rows, claimReceiptMatches as matches} from './portal/frontend/portal-login.mjs';
assert.equal(projectTerritory([[[10,54],[12,54],[12,55],[10,54]]]).center,'54.50000,11.00000');
assert.equal(projectTerritory([[[179,1],[-179,1],[-179,3],[179,1]]]).center,'2.00000,-180.00000');
assert.equal(projectTerritory([[[10,54],[12,54],[12,55],[11,54]]]),null);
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
const owned = {...card, issued_date:'2026-12-17', addresses:['private'], loan_id:'private'};
assert.deepEqual(mineCardFacts(owned),{name:'Fictional',area:'Test',visits:0,completed:'2026-12-01',issued:'2026-12-17'});
assert.deepEqual(mineCardFacts({}),{name:'',area:'',visits:null,completed:'',issued:''});
assert.deepEqual(mineCardFacts({ ...owned, area:'a'.repeat(161), visit_count:-1,
  last_completed_date:'2026-02-31', issued_date:'2026-12-1' }),
  {name:'Fictional',area:'',visits:null,completed:'',issued:''});
const {binding}=rows({cards:[card]},true)[0];
assert.deepEqual(Object.keys(binding),['card_id','card_revision','projection_revision','generation']);
const receipt={loan_id:'00000000-0000-4000-8000-000000000002', card_id:card.card_id,
               generation:1, loan_revision:1, cycle_revision:1};
assert.equal(matches(receipt,binding),true);
assert.equal(matches({...receipt,generation:2},binding),false);
assert.equal(matches({...receipt,unwanted:'should fail'},binding),false);
assert.equal(matches({...receipt,loan_id:'not a loan'},binding),false);

"""
        subprocess.run(["node", "--input-type=module", "-e", script], cwd=root,
                       check=True, capture_output=True, text=True)
