'use strict';
const assert=require('node:assert/strict');
const fs=require('node:fs');
const path=require('node:path');
const vm=require('node:vm');
const source=fs.readFileSync(path.join(__dirname,'../app/app.js'),'utf8');
const read=(a,b)=>{const start=source.indexOf(a),end=source.indexOf(b,start+1);assert.ok(start>=0&&end>start);return source.slice(start,end);};
const people=[
 {id:'p1',name:'Fiktiv <en>',group:'Gruppe A'},{id:'p2',name:'Fiktiv to',group:'Gruppe A'}
];
const prepared={id:'a',number:'700',name:'Fiktivt'}, unprepared={id:'b',number:'701',name:'Andet'};
const listeners=[];
const calls=[];
let approved=false;
const output={textContent:''},button={disabled:false};
const form={id:'portalSharedGroupForm',isConnected:true,reportValidity:()=>true,
 elements:{card_id:{value:'a'},publisher_id:{value:'p1'},second_publisher_id:{value:'p2'}},
 querySelector:selector=>selector==='button'?button:output,
 querySelectorAll:selector=>{assert.equal(selector,'button[type=submit]');return [button];}};
const scope={state:{publishers:people,cards:[prepared,unprepared]},ui:s=>s,
 esc:s=>String(s).replaceAll('<','&lt;').replaceAll('>','&gt;'),
 I18n:{text:s=>s},document:{addEventListener:(event,fn)=>listeners.push([event,fn])},
 window:{confirm:s=>{assert.match(s,/700 · (?:Gruppe A|Fiktiv en · Gruppe A)/);return approved;}},
 api:async (url,body)=>{calls.push([url,body]);return {json:async()=>body.catalog_review
   ?{status:'review_only',card:'700',group:'Gruppe A',publisher:'Fiktiv en',portal_admin_fingerprint:'a'.repeat(64),review_confirmation:'review-only-local'}
   :body.confirm_catalog_review?{status:'desktop_review_recorded'}
   :url.endsWith('preview')
   ?{card:'700',group:'Gruppe A',confirmation:'fictional-permit'}:{status:'received'}};}};
vm.createContext(scope);
vm.runInContext(read('function portalCardPlan(setup)','async function savePortalCardPlan')+
 read("document.addEventListener('submit',async event=>{\n const form=event.target;\n const shared=form.id==='portalSharedGroupForm';",'function portalPublisherPreview'),scope);
const outputHtml=scope.portalCardPlan({planned_portal_cards:['a'],can_issue_beta_card:true});
const formHtml=outputHtml.slice(outputHtml.indexOf('id="portalSharedGroupForm"'));
assert.match(formHtml,/700/);
assert.doesNotMatch(formHtml,/701/);
assert.match(formHtml,/Fiktiv &lt;en&gt;/);
assert.doesNotMatch(scope.portalCardPlan({planned_portal_cards:['a'],can_issue_beta_card:false}),/portalSharedGroupForm/);
assert.doesNotMatch(outputHtml,/portalCatalogSetupReviewForm/);
assert.match(scope.portalCardPlan({planned_portal_cards:['a'],can_review_catalog_setup:true}),/portalCatalogSetupReviewForm/);
const submit=listeners.find(x=>x[0]==='submit')[1];
(async()=>{
 await submit({target:{...form,id:'portalCatalogSetupReviewForm'},preventDefault(){}});
 assert.deepEqual(calls.map(x=>x[0]),['/api/portal/card-preview']);
 assert.equal(calls[0][1].catalog_review,true);
 assert.match(output.textContent,/700 · Fiktiv en · Gruppe A · a{64}/);
 calls.length=0;
 approved=true;
 await submit({target:{...form,id:'portalCatalogSetupReviewForm'},preventDefault(){}});
 assert.deepEqual(calls.map(x=>x[0]),['/api/portal/card-preview','/api/portal/card-preview']);
 assert.equal(calls[1][1].confirm_catalog_review,'review-only-local');
 assert.equal(calls[1][1].acknowledge_review_only,true);
 assert.match(output.textContent,/Kortet er ikke udgivet/);
 calls.length=0;
 approved=false;
 await submit({target:form,preventDefault(){}});
 assert.deepEqual(calls.map(x=>x[0]),['/api/portal/card-preview']);
 assert.equal(calls[0][1].second_publisher_id,'p2');
 approved=true;
 await submit({target:form,preventDefault(){}});
 assert.equal(calls.at(-1)[0],'/api/portal/card-issue');
 assert.equal(calls.at(-1)[1].confirmation,'fictional-permit');
 assert.equal(calls.at(-1)[1].paper_removed,true);
 assert.match(output.textContent,/bekræftet kortet for gruppen/);
 console.log('Shared Portal operator: prepared cards only, scoped preview and explicit paper confirmation');
})().catch(error=>{console.error(error);process.exitCode=1;});
