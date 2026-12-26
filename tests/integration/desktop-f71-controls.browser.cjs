'use strict';
// Isolated Desktop component check, not an installed Supervisor journey.
// Uses the actual Desktop markup and handlers with bounded fictional API doubles.
const assert = require('node:assert/strict');
const {readFileSync} = require('node:fs');
const {join} = require('node:path');
const {chromium} = require(process.env.PLAYWRIGHT_MODULE || 'playwright');

const app = readFileSync(join(__dirname,'../../distrikt/app/app.js'),'utf8');
const start = app.indexOf('function portalPublisherPreview(setup){');
const end = app.indexOf("document.addEventListener('click',async event=>{\n const button=event.target.closest('[data-publisher-confirm]');",start);
assert.ok(start >= 0 && end > start, 'Exact Desktop F71 controls must be present');

const fixtures = [
 {id:'fixture-north',name:'TEST-NORD Leder',group:'TEST-NORD',role:'group_overseer'},
 {id:'fixture-south',name:'TEST-SYD Leder',group:'TEST-SYD',role:'group_overseer'},
 {id:'fixture-borrower',name:'TEST-HAOS Helene',group:'TEST-NORD',role:'publisher'},
];
const bootstrap = `
 const state={publishers:${JSON.stringify(fixtures)},settings:{portal_group_overdue_months:{'TEST-NORD':2,'TEST-SYD':5}}};
 const ui=String, esc=String, I18n={text:String};
 const calls=[], pending=[];
 let notice='',paired=true;
 function toast(error){notice=String(error.message??error);}
 async function mutate(action,data,options){
  calls.push({action,data});
  state.settings.portal_group_overdue_months[data.portal_group_overdue.group]=data.portal_group_overdue.months;
  notice=options.message;
 }
 async function api(path,data){
  calls.push({path,data});
  if(path==='/api/portal/publisher-preview'){
   const p=state.publishers.find(row=>row.id===data.publisher_id);
   return {json:async()=>({status:'preview_only',name:p.name,group:p.group,portal_role:p.role,
     access_stage:'enabled',directory_action:paired&&p.role==='group_overseer',
     group_overdue_months:paired&&p.role==='group_overseer'?state.settings.portal_group_overdue_months[p.group]:undefined,
     fictional_ib_action:paired&&p.role==='publisher'})};
  }
  if(path!=='/api/portal/fictional-ib-review')throw Error('Unexpected component request');
  return new Promise((resolve,reject)=>pending.push({
   response:caseRow=>resolve({json:async()=>({case:caseRow})}),
   fail:()=>reject(Error('Fictional uncertain response'))
  }));
 }
`;

(async()=>{
 const browser=await chromium.launch({args:['--no-sandbox'],
   ...(process.env.LTM_CHROME?{executablePath:process.env.LTM_CHROME}:{})});
 try {
  const page=await browser.newPage(), errors=[];
  page.on('pageerror',error=>errors.push(error.message));
  page.on('dialog',dialog=>dialog.accept());
  await page.setContent('<main></main>');
  await page.addScriptTag({content:bootstrap+app.slice(start,end)+
   "\ndocument.querySelector('main').innerHTML=portalPublisherPreview({can_preview_publisher:true});"});
  const choose=async id=>{
   await page.locator('#portalPublisher').selectOption(id);
   await page.getByRole('button',{name:'Kontrollér valget',exact:true}).click();
   await page.waitForFunction(()=>!document.querySelector('#portalPublisherPreviewForm button').disabled);
  };
  const group=page.locator('[data-portal-group-review]');
  const cutoff=group.locator('[data-portal-group-cutoff]');
  const month=cutoff.locator('input');
  const save=cutoff.locator('[data-portal-group-cutoff-save]');
  const inbox=page.locator('[data-portal-ib-review]');
  const fetch=inbox.locator('[data-fictional-ib="fetch"]');
  const approve=inbox.locator('[data-fictional-ib="approved"]');
  const reject=inbox.locator('[data-fictional-ib="rejected"]');
  const output=inbox.locator('[data-portal-ib-output]');
  await choose('fixture-north');
  assert.equal(await month.inputValue(),'2');
  assert.equal(await inbox.isVisible(),false);
  await month.fill('25');
  await save.click();
  assert.equal(await page.evaluate(()=>calls.filter(x=>x.action).length),0);
  await month.fill('3');
  await save.click();
  assert.deepEqual(await page.evaluate(()=>calls.filter(x=>x.action)),[
   {action:'settings.save',data:{portal_group_overdue:{group:'TEST-NORD',months:3}}}
  ]);
  assert.match(await page.evaluate(()=>notice),/Send gruppen igen/);
  await choose('fixture-south');
  assert.equal(await month.inputValue(),'5');
  await choose('fixture-north');
  assert.equal(await month.inputValue(),'3');
  await page.evaluate(()=>{paired=false;});
  await choose('fixture-borrower');
  assert.equal(await group.isVisible(),false);
  assert.equal(await inbox.isVisible(),false);

  await page.evaluate(()=>{paired=true;});
  await choose('fixture-borrower');
  assert.equal(await inbox.isVisible(),true);
  assert.equal(await group.isVisible(),false);
  const exact=(suffix,extra)=>({
   card_number:'TEST-F71',case_id:'fixture-'+suffix,digest:suffix.repeat(64),
   status:'pending_admin',...extra
  });
  const date=exact('d',{new_date:'2026-12-02'});
  const deletion=exact('e',{kind:'delete'});
  const note=exact('a',{kind:'note',label:'Fiktiv note til test',ib_date:'2026-12-02'});
  const address=exact('b',{kind:'address',label:'Fiktiv Testvej 2',ib_date:'2026-12-02',status:'approved'});
  const respond=row=>page.evaluate(value=>pending.shift().response(value),row);
  const begin=async control=>{
   await control.click();
   await page.waitForFunction(()=>pending.length===1);
  };
  await begin(fetch);
  await choose('fixture-north');
  await respond(date);
  assert.equal(await inbox.isVisible(),false);
  assert.equal(await approve.isVisible(),false);
  await choose('fixture-borrower');
  const review=async (sample,control,status,label)=>{
   await begin(fetch);
   await respond(sample);
   await control.waitFor({state:'visible'});
   assert.match(await control.innerText(),label);
   await begin(control);
   assert.deepEqual(await page.evaluate(()=>calls.at(-1)),{
    path:'/api/portal/fictional-ib-review',
    data:{publisher_id:'fixture-borrower',decision:{case_id:sample.case_id,digest:sample.digest,status}}
   });
   assert.equal(await control.isVisible(),false);
   await respond({...sample,status});
   await page.getByText('IB-afgørelsen er gemt og kvitteret i Portal.',{exact:true}).waitFor();
  };
  await review(date,approve,'approved',/IB-dato/);
  await review(deletion,reject,'rejected',/IB-sletning/);
  await review(note,approve,'approved',/IB-note/);
  const checkedBefore=await page.evaluate(()=>calls.filter(row=>row.data?.decision).length);
  await begin(fetch);
  await respond(address);
  await output.getByText(/registreret i Desktop og kvitteret i Portal/).waitFor();
  assert.equal(await approve.isVisible(),false);
  assert.equal(await reject.isVisible(),false);
  assert.equal(await page.evaluate(()=>calls.filter(row=>row.data?.decision).length),checkedBefore);
  assert.deepEqual(errors,[]);
  console.log('Desktop F71 controls: paired-only visibility, two group cutoffs and four distinct fictional IB receipts passed in Chromium.');
 } finally {await browser.close();}
})().catch(error=>{console.error(error);process.exitCode=1;});
