const assert=require('node:assert/strict');
const fs=require('node:fs');
const path=require('node:path');
const vm=require('node:vm');

const app=fs.readFileSync(path.join(__dirname,'../app/app.js'),'utf8');
const callbacks={},calls=[];
const status={};
const target={value:'TEST-SYD'};
const form={isConnected:true,elements:{publisher_id:{value:'same-person'}}};
const review={form,hidden:false,closest:()=>panel};
const save={form,hidden:true,closest:()=>panel};
const keyOffer={form,hidden:false,dataset:{publisher:'same-person'},closest:()=>panel};
const keyAck={form,hidden:true,dataset:{},closest:()=>panel};
const drain={form,hidden:false,dataset:{publisher:'same-person'},closest:()=>panel};
const retire={form,hidden:true,dataset:{},closest:()=>panel};
let drainResponse=null;
class RequestError extends Error{constructor(kind){super(kind);this.kind=kind;}}
let keyGuard=null;
const panel={dataset:{},hidden:false,disabled:false,querySelector:name=>({
 '[data-group-intent-target]':target,
 '[data-group-intent-save]':save,
 '[data-group-intent-key-offer]':keyOffer,
 '[data-group-intent-key-ack]':keyAck,
 '[data-group-intent-drain]':drain,
 '[data-group-intent-retire]':retire,
 '[data-group-intent-status]':status
})[name]};
const receipt={publisher_id:'same-person',source_group:'TEST-NORD',target_group:'TEST-SYD',
 role:'publisher',desktop_revision:7,workspace_revision:12};
const scope={document:{addEventListener(name,fn){callbacks[name]=fn;}},
 I18n:{text:s=>s},RequestError,
 api:async (url,body)=>{
  assert.equal(url,'/api/portal/publisher-group-intent');
  if(body.stage_key_offer&&keyGuard)throw new RequestError(keyGuard);
  calls.push(JSON.parse(JSON.stringify(body)));
  if(body.stage_joined_drain||body.stage_retire_old)return {json:async()=>drainResponse};
  if(body.stage_key_offer)return {json:async()=>({status:'reviewed_staged_key_transferred'})};
  return {json:async()=>({...receipt,status:body.review?'intent_recorded':'review_only'})};
 }};
vm.runInNewContext(app.slice(app.indexOf('const portalGroupIntentReview'),app.indexOf('function portalInviteStatus')),scope);
const click=button=>callbacks.click({target:{closest:()=>button}});
(async()=>{
 await click(save);
 assert.equal(calls.length,0);
 await click(review);
 assert.equal(status.textContent,'TEST-NORD → TEST-SYD');
 assert.equal(save.hidden,false);
 form.elements.publisher_id.value='different-person';
 await click(save);
 assert.equal(calls.length,1);
 form.elements.publisher_id.value='same-person';
 await click(save);
 assert.deepEqual(calls,[{publisher_id:'same-person',target_group:'TEST-SYD'},
  {publisher_id:'same-person',target_group:'TEST-SYD',review:receipt}]);
 assert.match(status.textContent,/Portal-adgang er uændret/);
 assert.equal(save.hidden,true);
 await click(save);
 assert.equal(calls.length,2);
 form.elements.publisher_id.value='different-person';
 await click(keyOffer);
 assert.match(status.textContent,/Kontrollér valget igen/);
 assert.equal(calls.length,2);
 form.elements.publisher_id.value='same-person';
 keyGuard='blocked';
 await click(keyOffer);
 assert.match(status.textContent,/Kontrollér den tidligere ændring med Opdater/);
 assert.equal(keyAck.hidden,true);
 assert.equal(calls.length,2);
 keyOffer.hidden=false; // Fresh reviewed test attempt after guard clearance.
 keyGuard=null;
 await click(keyOffer);
 assert.deepEqual(calls.at(-1),{publisher_id:'same-person',stage_key_offer:true});
 assert.equal(keyAck.hidden,false);
 assert.equal(keyAck.dataset.publisher,'same-person');
 drainResponse={status:'portal_readiness_recorded'};
 await click(drain);
 assert.equal(retire.hidden,false);
 drainResponse={status:'old_group_obligations_pending',cards_pending:true,ib_pending:false};
 await click(retire);
 assert.match(status.textContent,/ikke frigivet efter retur/);
 assert.equal(retire.hidden,true);
 assert.equal(drain.hidden,false);
 for(const [cards_pending,ib_pending,expected] of [
  [false,true,/^IB-sager/],[true,true,/^Kort og IB-sager/],
  [false,false,/^Kunne ikke bekræfte/],['true',false,/^Kunne ikke bekræfte/]
 ]){
  drainResponse={status:'old_group_obligations_pending',cards_pending,ib_pending};
  await click(drain);
  assert.match(status.textContent,expected);
  assert.equal(drain.hidden,false);
  assert.equal(retire.hidden,true);
 }

})().catch(error=>{console.error(error);process.exitCode=1;});
