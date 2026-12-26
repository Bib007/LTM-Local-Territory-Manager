const assert=require('node:assert/strict');
const fs=require('node:fs');
const vm=require('node:vm');
const path=require('node:path');
const src=fs.readFileSync(path.join(__dirname,'../frontend/portal-login.mjs'),'utf8');
class Element {
  constructor(tag){this.tag=tag;this.children=[];this.handlers={};this.hidden=false;}
  append(...values){this.children.push(...values);}
  replaceChildren(...values){this.children=values;}
  setAttribute(key,value){this[key]=value;}
  addEventListener(event,fn){this.handlers[event]=fn;}
  focus(){}
}
const busy=[],calls=[];
let discard=0;
const scope={performance:{now:()=>50},setTimeout:()=>1,clearTimeout:()=>{},
  collectPasskey:async options=>{assert.equal(options.kind,'registration');return {fixtureOnly:true};}};
vm.runInNewContext(src.slice(src.indexOf('// Only the owned HAOS composition'))
  .replace('export function','function'),scope);
const root=new Element('section');
root.ownerDocument={documentElement:{lang:'en'},createElement:tag=>new Element(tag)};
const close=scope.mountReviewedTransferRecovery(root,{onBusy:v=>busy.push(v),createReadyClient:async()=>({
  discard:()=>{discard++;},
  send:async(op,body)=>{
    calls.push({op,bodyKeys:Object.keys(body)});
    return op==='auth.transfer.redeem'?{kind:'registration',publicKey:{timeout:6000}}:{status:'credential_staged'};
  }
})});
const event={preventDefault(){}};
(async()=>{
  const [form]=root.children;
  const [label,prepare,register,status]=form.children;
  const [input]=label.children;
  input.value='a'.repeat(64);
  await form.handlers.submit(event);
  assert.equal(input.value,'');assert.equal(register.hidden,false);
  await register.handlers.click();
  assert.equal(register.hidden,true);
  assert.match(status.textContent,/Wait for the owner/);
  await form.handlers.submit(event);
  await register.handlers.click();
  assert.deepEqual(calls.map(c=>c.op),['auth.transfer.redeem','auth.transfer.register']);
  assert.equal(discard,1);assert.deepEqual(busy,[true,false]);
  close();assert.equal(root.hidden,true);
})().catch(err=>{console.error(err);process.exitCode=1;});
