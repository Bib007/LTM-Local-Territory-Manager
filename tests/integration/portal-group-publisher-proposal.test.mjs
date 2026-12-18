import assert from 'node:assert/strict';
import test from 'node:test';
import {webcrypto} from 'node:crypto';
import {mountPublisherProposal, publisherProposalInput, publisherProposalQueued} from '../../portal/frontend/group-publisher-proposal.mjs';
if(!globalThis.crypto) globalThis.crypto=webcrypto;
const receipt={proposal_id:'12345678-1234-4234-8234-123456789abc',status:'pending_desktop'};

class Element {
  constructor(ownerDocument){this.ownerDocument=ownerDocument;this.children=[];this.handlers={};this.value='';}
  replaceChildren(...children){this.children=children;}
  append(...children){this.children.push(...children);}
  setAttribute(){}
  addEventListener(event,fn){this.handlers[event]=fn;}
  removeEventListener(event){delete this.handlers[event];}
}
function fixture() {
  const doc={createElement:()=>new Element(doc)};
  const root=new Element(doc), calls=[];
  const view=mountPublisherProposal(root,{send:(op,body)=>new Promise(resolve=>calls.push({op,body,resolve}))});
  const [title,,form,status]=root.children;
  const [nameLabel,reasonLabel,button]=form.children;
  const name=nameLabel.children[1],reason=reasonLabel.children[1];
  function send() {return form.handlers.submit({preventDefault(){}});}
  function fill(){name.value=' Fiktiv Person ';reason.value='Kort begrundelse';}
  return {root,view,calls,title,status,name,reason,button,send,fill};
}
test('proposal uses two visible fields and accepts only a pending receipt',()=>{
  assert.deepEqual(publisherProposalInput(' Test ',' A reason '),{name:'Test',reason:'A reason'});
  assert.equal(publisherProposalInput('x'.repeat(100),'Reason').name.length,100);
  for(const name of [' ', 'One\nTwo', 'Invisible\u200bName', 'x'.repeat(101)]){
    assert.throws(()=>publisherProposalInput(name,'Reason'));
  }
  assert.equal(publisherProposalQueued(receipt),true);
  assert.equal(publisherProposalQueued({...receipt,approved:true}),false);
  assert.equal(publisherProposalQueued({...receipt,status:'approved'}),false);
});
test('one in-flight proposal and no personal data left after receipt',async()=>{
  const f=fixture();f.fill();
  const first=f.send();
  await f.send();
  assert.equal(f.button.disabled,true);
  assert.equal(f.calls.length,1);
  assert.equal(f.calls[0].op,'groups.publisher.propose');
  assert.deepEqual(Object.keys(f.calls[0].body).sort(),['idempotency_key','name','reason']);
  f.calls[0].resolve(receipt);await first;
  assert.equal(f.name.value,'');
  assert.equal(f.reason.value,'');
  assert.equal(f.status.textContent,'Gemt i Portal. Afventer Desktop.');
});
test('unconfirmed proposal cannot resend and cleared scope ignores late receipt',async()=>{
  const f=fixture();f.fill();
  const first=f.send();f.calls[0].resolve({status:'rejected'});await first;
  f.fill();await f.send();
  assert.equal(f.calls.length,1);assert.equal(f.button.disabled,true);
  const g=fixture();g.fill();const second=g.send();g.view.clear();
  g.calls[0].resolve(receipt);await second;
  assert.equal(g.root.hidden,true);
  assert.equal(g.status.textContent,'');
  assert.equal(g.name.value,'');
});
