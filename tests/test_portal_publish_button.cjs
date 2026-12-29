/* Exercise the shipped button logic with a fake API, not a live installation. */
const assert=require('node:assert/strict');
const fs=require('node:fs');
const vm=require('node:vm');
const source=fs.readFileSync('distrikt/app/app.js','utf8');
const body=source.slice(source.indexOf('async function publishCommonCard('),source.indexOf(
  "document.addEventListener('submit',event=>{\n const form=event.target;\n if(form.id!=='portalCardPlanForm')return;"));
assert(body.includes('paper_removed'));
async function scenario(response,confirm){
 const calls=[],results=[];
 const button={disabled:false,isConnected:true,form:null,closest:()=>false};
 class RequestError extends Error{}
 const context=vm.createContext({
   card:id=>({id}),commonPublicationAllowed:()=>true,RequestError,
   window:{confirm},I18n:{text:x=>x},saved:x=>results.push(x),refresh:async()=>{},
   toast:()=>{},failed:()=>{},closeDialog:()=>{},
   WriteGuard:{uncertain:false,needsReview:false,requireRefresh(){this.needsReview=true;}},
   api:async(path,body)=>{
      calls.push({path,body:JSON.parse(JSON.stringify(body))});
      return {json:async()=>path.endsWith('preview')?{audience:'congregation',confirmation:'permit',card:'2313'}:response};
   }
 });
 const publish=vm.runInContext(body+'\npublishCommonCard',context);
 await publish(button,'test-card');
 assert.equal(button.disabled,false);
 return {calls,results,guard:context.WriteGuard};
}
(async()=>{
 const confirmed=await scenario({status:'received',members_pending:false},()=>true);
 assert.deepEqual(confirmed.calls,[
   {path:'/api/portal/card-preview',body:{card_id:'test-card',publish_common:true}},
   {path:'/api/portal/card-issue',body:{confirmation:'permit',paper_removed:true}},
 ]);
 assert.deepEqual(confirmed.results,['Kortet er ledigt i Portal.']);
 const cancelled=await scenario({status:'received'},()=>false);
 assert.equal(cancelled.calls.length,1);
 assert.equal(cancelled.results.length,0);
 const ambiguous=await scenario({status:'receipt_unknown'},()=>true);
 assert.equal(ambiguous.calls.length,2);
 assert.equal(ambiguous.results.length,0);
 assert.equal(ambiguous.guard.needsReview,true);
 console.log('Direct button: no publisher, paper confirmation, and no success on unknown receipt.');
})().catch(err=>{console.error(err);process.exitCode=1;});
