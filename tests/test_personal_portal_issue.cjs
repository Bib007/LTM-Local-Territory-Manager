const assert=require('node:assert/strict');
const fs=require('node:fs');
const vm=require('node:vm');
const source=fs.readFileSync('distrikt/app/app.js','utf8');
const body=source.slice(source.indexOf('async function submitOrdinaryIssue('),source.indexOf('function issue(id='));
async function scenario(preview,cancel=false){
 const fields={card_id:'test-card',publisher_name:'Fictional recipient',date:'2026-03-05'};
 const calls=[],confirmations=[];
 const form={elements:{namedItem:key=>key==='digital_issue'?{checked:true}:{value:fields[key]}},
   querySelector:()=>null,dataset:{}};
 class RequestError extends Error{}
 const context=vm.createContext({
   RequestError, digitalIssueCards:()=>[{id:'test-card'}],
   state:{today:fields.date,publishers:[{name:fields.publisher_name,group:'test',id:'picked'}]},
   PublisherSearch:{normalize:x=>x},I18n:{text:x=>x},saved:()=>{},refresh:async()=>{},
   closeDialog:()=>{},window:{confirm:text=>{confirmations.push(text);return !cancel;}},
   api:async(path,payload)=>{
      calls.push({path,payload:JSON.parse(JSON.stringify(payload))});
      return {json:async()=>path.endsWith('preview')?preview:{status:'received'}};
   }
 });
 const submit=vm.runInContext(body+'\nsubmitOrdinaryIssue',context);
 const result=submit(form,fields,{has:key=>key==='digital_issue',getAll:()=>[]});
 return {result,calls,confirmations};
}
(async()=>{
 const exact={card:'2313',publisher:'Fictional recipient',confirmation:'permit'};
 const okay=await scenario(exact);
 await okay.result;
 assert.deepEqual(okay.calls,[
   {path:'/api/portal/card-preview',payload:{card_id:'test-card',publisher_id:'picked'}},
   {path:'/api/portal/card-issue',payload:{confirmation:'permit',paper_removed:true}},
 ]);
 assert.match(okay.confirmations[0],/Fictional recipient/);
 const mixed=await scenario({...exact,audience:'congregation'});
 await assert.rejects(mixed.result,/valgte forkynder/);
 assert.equal(mixed.confirmations.length,0);
 assert.equal(mixed.calls.length,1);
 const cancel=await scenario(exact,true);
 await cancel.result;
 assert.equal(cancel.calls.length,1);
})().catch(err=>{console.error(err);process.exitCode=1;});
