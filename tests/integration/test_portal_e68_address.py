"""E68 lookup excludes ambiguous labels, duplicate IDs and positions."""
import shutil
import subprocess
import unittest
from pathlib import Path


@unittest.skipUnless(shutil.which("node"), "Node required")
class AddressSearch(unittest.TestCase):
    def test_selectable_addresses_are_minimized_and_unique(self):
        subprocess.run(["node","--input-type=module","-e","""
import assert from 'node:assert/strict';
import {addressChoices} from './portal/frontend/ib-note.mjs';
const a={label:'Åvej 1',address_id:'00000000-0000-4000-8000-000000000001',address_revision:3,position:[1,2]};
const b={...a,address_id:'00000000-0000-4000-8000-000000000002',label:'åvej   1'.normalize('NFD')};
const c={...a,address_id:'00000000-0000-4000-8000-000000000003',label:'Åvej 2'};
assert.deepEqual(addressChoices([a,b,c]),[{key:'åvej 2',label:c.label,address_id:c.address_id,address_revision:3}]);
assert.deepEqual(addressChoices([a,{...a,label:'Other'}]),[]);
assert.deepEqual(addressChoices([{...a,address_revision:0}]),[]);
assert.deepEqual(addressChoices([{...a,address_id:'-'.repeat(36)}]),[]);
assert.deepEqual(addressChoices(null),[]);
"""],cwd=Path(__file__).resolve().parents[2],check=True)
