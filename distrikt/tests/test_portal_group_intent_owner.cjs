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
const panel={dataset:{},hidden:false,disabled:false,querySelector:name=>({
 '[data-group-intent-target]':target,
 '[data-group-intent-save]':save,
 '[data-group-intent-status]':status
})[name]};
const receipt={publisher_id:'same-person',source_group:'TEST-NORD',target_group:'TEST-SYD',
 role:'publisher',desktop_revision:7,workspace_revision:12};
const scope={document:{addEventListener(name,fn){callbacks[name]=fn;}},
 I18n:{text:s=>s},
 api:async (url,body)=>{
  assert.equal(url,'/api/portal/publisher-group-intent');
  calls.push(JSON.parse(JSON.stringify(body)));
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
})().catch(error=>{console.error(error);process.exitCode=1;});
