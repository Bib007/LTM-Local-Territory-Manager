"""E68 closed display payload and component lifecycle without a server route."""
from pathlib import Path
import shutil
import subprocess
import unittest


@unittest.skipUnless(shutil.which("node"), "Node required for Portal browser module")
class IbDisplayView(unittest.TestCase):
    def test_exact_result_and_minimized_rows(self):
        self.run_node("""
const row={address:'Fiktiv <adresse>',date:'2026-12-01'};
assert.deepEqual(readIbDisplay({state:'ready',entries:[row]}),{state:'ready',entries:[row]});
assert.deepEqual(readIbDisplay({state:'unavailable'}),{state:'unavailable'});
assert.deepEqual(readIbDisplay({state:'ready',entries:[]}),{state:'ready',entries:[]});
for(const invalid of [{state:'unavailable',entries:[]},{state:'ready',entries:[{...row,note:'private'}]},
                      {state:'ready',entries:[{...row,date:'2026-02-31'}]},
                      {state:'ready',entries:[{...row,address:'    '}]}]){
  assert.throws(()=>readIbDisplay(invalid),/Unconfirmed/);
}
""")

    def test_explicit_read_dedup_empty_error_language_and_scope_clear(self):
        self.run_node("""
const doc={createElement:()=>new Element(doc),createTextNode:text=>({textContent:text})};
class Element {
  constructor(ownerDocument){this.ownerDocument=ownerDocument;this.children=[];this.handlers={};}
  replaceChildren(...children){this.children=children;}
  append(...children){this.children.push(...children);}
  setAttribute(){}
  addEventListener(event,fn){this.handlers[event]=fn;}
  removeEventListener(event){delete this.handlers[event];}
  focus(){this.ownerDocument.activeElement=this;}
}
const root=new Element(doc), requests=[];
const ui=mountProtectedIbList(root,{read:(binding,signal)=>new Promise(resolve=>requests.push({binding,signal,resolve}))});
const [title,button,hide,status,list]=root.children;
assert.equal(root.hidden,true);
ui.setCard({loan_id:'fixture-one'});
assert.equal(root.hidden,false);
assert.equal(requests.length,0);
const first=button.handlers.click();
await button.handlers.click();
assert.equal(requests.length,1);
assert.equal(button.disabled,true);
ui.setCard({loan_id:'fixture-two'});
assert.equal(requests[0].signal.aborted,true);
requests[0].resolve({state:'ready',entries:[{address:'STALE CANARY',date:'2026-12-01'}]});
await first;
assert.equal(list.children.length,0);
const second=button.handlers.click();
assert.equal(requests[1].binding.loan_id,'fixture-two');
requests[1].resolve({state:'ready',entries:[{address:'Literal <address>',date:'2026-12-01'}]});
await second;
assert.equal(list.children[0].children[0].textContent,'Literal <address> · ');
assert.equal(list.children[0].children[1].dateTime,'2026-12-01');
hide.handlers.click();
assert.equal(list.children.length,0);
ui.setLanguage('en');
assert.equal(title.textContent,'Manage IB');
const third=button.handlers.click();
requests[2].resolve({state:'unavailable'});
await third;
assert.match(status.textContent,/unavailable/);
const fourth=button.handlers.click();
requests[3].resolve({state:'ready',entries:[]});
await fourth;
assert.match(status.textContent,/No approved/);
ui.clear();
assert.equal(root.hidden,true);
assert.equal(status.textContent,'');
ui.dispose();
assert.equal(root.children.length,0);
""")

    def run_node(self, script):
        root = Path(__file__).resolve().parents[2]
        prefix = (
            "import assert from 'node:assert/strict';\n"
            "import {mountProtectedIbList,readIbDisplay} from './portal/frontend/protected-ib-list.mjs';\n"
        )
        subprocess.run(["node", "--input-type=module", "-e", prefix + script],
                       cwd=root, check=True, capture_output=True, text=True)
