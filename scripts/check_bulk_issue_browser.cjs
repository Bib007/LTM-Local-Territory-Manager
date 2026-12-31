'use strict';
const assert=require('node:assert/strict'),{spawn}=require('node:child_process'),{createInterface}=require('node:readline'),{chromium}=require(process.env.PLAYWRIGHT_MODULE||'playwright');
const deferred=()=>{let resolve;const promise=new Promise(done=>{resolve=done;});return {promise,resolve};};
async function checkIssueQueue(page,lang){
 const prefix=lang==='da'?'M':'Q';
 await page.reload();
 await page.waitForFunction(()=>state?.profile&&SaveStatus.kind==='saved');
 const seed=await page.evaluate(async prefix=>{
  await mutate('settings.save',{folder_enabled:false,require_revision:false});
  const cards=[];
  for(let i=1;i<=6;i++)cards.push((await mutate('card.save',{number:prefix+i})).id);
  await Navigation.go('0:1');
  return cards;
 },prefix);
 const writes=[];
 let next;
 const hold=mode=>{next={mode,arrived:deferred(),release:deferred()};return next;};
 await page.route('**/api/mutate',async route=>{
  const body=route.request().postDataJSON();
  if(body.action!=='loan.issue')return route.continue();
  writes.push(body.data);
  if(!next)return route.continue();
  const gate=next;next=null;
  const receipt=gate.mode==='reject'?null:await route.fetch();
  gate.arrived.resolve();
  await gate.release.promise;
  if(gate.mode==='lost')return route.abort('connectionreset');
  if(gate.mode==='reject')return route.fulfill({status:409,contentType:'application/json',body:JSON.stringify({error:'Fictional rejection'})});
  return route.fulfill({response:receipt});
 });
 const form=page.locator('#issueForm'),queue=page.locator('#issueQueue');
 const open=async(i,name)=>{
  await page.evaluate(id=>issue(id),seed[i]);
  const publisher=form.locator('#issuePublisherName');
  await publisher.fill(name);
  if(await form.locator('#issuePublisherNames [role=option]').count()){
   await publisher.press('ArrowDown');
   await publisher.press('Enter');
  }
  await publisher.press('Tab');
 };
 const send=async()=>{
  await form.locator('button.primary').click();
  try{await form.waitFor({state:'hidden',timeout:7000});}
  catch(error){
   const feedback=await form.locator('#formError').textContent();
   throw Error('Issue form stayed open: '+feedback,{cause:error});
  }
 };
 const settled=()=>page.waitForFunction(()=>PendingSaves.count===0&&[...IssueQueue.entries.values()].every(e=>e.status!=='pending'));
 const first=hold('success');
 await open(0,'Fictional first publisher');
 await form.locator('.issueBatch summary').click();
 await form.locator('#issueCardSearch').fill(prefix+'2');
 await form.locator(`[data-issue-add="${seed[1]}"]`).click();
 await send();
 await first.arrived.promise;
 assert.ok((await queue.innerText()).includes(prefix+'1, '+prefix+'2'));
 await open(2,'Fictional next publisher');
 assert.equal(await page.locator('#dialog [data-save-progress]').count(),0,'The preceding queued issue must not cover the new form');
 const choices=await form.locator('[name=card_id] option').evaluateAll(options=>options.map(option=>option.value));
 assert(!choices.includes(seed[0])&&!choices.includes(seed[1]));
 await send();
 assert.match(await queue.innerText(),lang==='da'?/2 venter/:/2 pending/);
 assert.equal(writes.length,1);
 first.release.resolve();
 await settled();
 assert.equal(writes.length,2);
 assert.equal(await queue.locator('li').count(),0);
 assert.deepEqual(await page.evaluate(ids=>ids.map(id=>publisherName(loanFor(id)?.publisher_id)),seed.slice(0,3)),['Fictional first publisher','Fictional first publisher','Fictional next publisher']);

 const rejection=hold('reject');
 await open(3,'Fictional retained publisher');
 await send();await rejection.arrived.promise;rejection.release.resolve();await settled();
 assert.match(await queue.innerText(),/Fictional retained publisher/);
 assert.match(await queue.innerText(),lang==='da'?/Udleveringen blev afvist/:/The assignment was rejected/);
 assert.equal(await page.evaluate(id=>!!loanFor(id),seed[3]),false);
 await queue.locator('[data-action=issue-queue-retry]').click();
 await settled();
 assert.equal(await page.evaluate(id=>publisherName(loanFor(id)?.publisher_id),seed[3]),'Fictional retained publisher');

 const loss=hold('lost');
 await open(4,'Fictional lost receipt');await send();await loss.arrived.promise;
 await open(5,'Fictional unsent draft');await send();
 loss.release.resolve();await settled();
 assert.match(await queue.innerText(),lang==='da'?/Udleveringen blev ikke sendt/:/The assignment was not sent/);
 assert.equal(writes.filter(w=>w.card_id===seed[4]).length,1);
 assert.equal(writes.filter(w=>w.card_id===seed[5]).length,0);
 await queue.locator('[data-work=refresh]').click();
 await page.waitForFunction(()=>!WriteGuard.uncertain&&IssueQueue.entries.size===1);
 assert.match(await queue.innerText(),/Fictional unsent draft/);
 assert.doesNotMatch(await queue.innerText(),/Fictional lost receipt/);
 await queue.locator('[data-action=issue-queue-retry]').click();
 await settled();
 assert.equal(await queue.locator('li').count(),0);
 assert.equal(writes.filter(w=>w.card_id===seed[4]).length,1);
 assert.equal(writes.filter(w=>w.card_id===seed[5]).length,1);
 console.log('Daily-use queue allows a second publisher before receipt, reserves all selected cards, keeps rejected drafts and reconciles lost receipts without replay.');
}
(async()=>{const child=spawn('python3',['scripts/fixtures/task_ownership_server.py'],{stdio:['ignore','pipe','inherit']});let browser;
try{
 const fixture=await new Promise((ok,fail)=>{const timeout=setTimeout(()=>fail(Error('Fixture timeout')),10000);createInterface({input:child.stdout}).once('line',l=>{clearTimeout(timeout);ok(JSON.parse(l));});child.once('exit',c=>fail(Error('Fixture exited '+c)));});
 browser=await chromium.launch(process.env.LTM_CHROME?{executablePath:process.env.LTM_CHROME,args:['--no-sandbox']}:{});
 for(const [lang,width] of [['da',320],['en',1440]]){
  const ctx=await browser.newContext({viewport:{width,height:720}});await ctx.addCookies([fixture.admin]);await ctx.addInitScript(l=>localStorage.setItem('ltm-language',l),lang);await ctx.route('**/*',r=>new URL(r.request().url()).origin===fixture.origin?r.continue():r.abort());
  const p=await ctx.newPage();await p.goto(fixture.origin);await p.waitForFunction(()=>typeof state!=='undefined'&&state&&SaveStatus.kind==='saved');
  await p.evaluate(()=>{const seed=state.cards[0];state.settings.folder_enabled=true;state.settings.require_revision=true;
   const make=(id,changes={})=>({...seed,id,number:id,in_folder:true,archived:false,planned:false,front_revision:false,back_revision:false,...changes});
   state.cards=[make('F201'),make('F202'),make('F203',{in_folder:false}),make('F204',{front_revision:true}),make('F205'),make('F206',{planned:true}),make('F207',{in_folder:false})];
   state.loans=[{id:'one',card_id:'F205',publisher_id:'fictional-existing',assigned:state.today,cycle_start:state.today}];
   issue('F201');});
  const form=p.locator('#issueForm'),picker=form.locator('.issueBatch');
  await picker.locator('summary').click();
  assert.equal(await form.locator('[name=card_id]').inputValue(),'F201');
  assert.deepEqual(await picker.locator('[data-issue-add]').evaluateAll(nodes=>nodes.map(el=>el.dataset.issueAdd)),['F202']);
  assert.match(await picker.locator('.issueBatchHint').innerText(),lang==='da'?/fra mappen/:/from the folder/);
  await picker.locator('#issueCardSearch').fill('F203');assert.equal(await picker.locator('[data-issue-add]').count(),0);
  await picker.locator('#issueCardSearch').fill('F202');await picker.locator('[data-issue-add=F202]').click();
  assert.equal(await form.locator('[name=additional_card_id]').inputValue(),'F202');
  assert.equal(await form.locator('[name=card_id]').inputValue(),'F201');
  assert.match(await picker.locator('#issueExtraCard').innerText(),lang==='da'?/Ingen andre ledige kort i mappen/:/No other available cards in the folder/);
  const remove=picker.getByRole('button',{name:lang==='da'?'Fjern kort F202':'Remove card F202'});
  await remove.scrollIntoViewIfNeeded();
  assert.equal(await picker.evaluate(el=>el.querySelector('#issueSelectedCards').getBoundingClientRect().bottom<=el.querySelector('#issueExtraCard').getBoundingClientRect().top),true);
  await remove.click();
  assert.equal(await form.locator('[name=additional_card_id]').count(),0);
  assert.equal(await picker.locator('#issueCardSearch').evaluate(el=>document.activeElement===el),true);
  assert.equal(await picker.locator('[data-issue-add=F202]').count(),1);
  assert.equal(await p.evaluate(()=>document.documentElement.scrollWidth<=innerWidth),true);
  await p.evaluate(()=>{closeDialog();issue('F203');});
  assert.equal(await form.locator('[name=card_id]').inputValue(),'F203');
  assert.equal(await form.locator('.issueBatch').count(),0);
  await p.evaluate(()=>{closeDialog();state.settings.folder_enabled=false;issue('F203');});
  await picker.locator('summary').click();
  assert.deepEqual(await picker.locator('[data-issue-add]').evaluateAll(nodes=>nodes.map(el=>el.dataset.issueAdd)),['F201','F202','F207']);
  await p.evaluate(()=>{closeDialog();issue('F203',true);});
  assert.equal(await form.locator('.issueBatch').count(),0);
  await p.keyboard.press('Escape');
  if(width===1440){
   const menu=p.locator('[data-sidebar-toggle]');
   assert.match(await menu.innerText(),/^[‹›]$/u);
   assert.equal((await menu.boundingBox()).width,44);
   assert.equal(await menu.getAttribute('aria-label'),'Collapse menu');
   await menu.click();assert.equal(await menu.getAttribute('aria-label'),'Expand menu');
   assert.equal(await menu.getAttribute('aria-expanded'),'false');
   assert.equal(await menu.evaluate(el=>el===document.activeElement),true);
  }
  await checkIssueQueue(p,lang);
  await ctx.close();
 }
 console.log('Bulk issue keeps the primary card; folder, box, blocked and issued cards, empty and no-folder flows passed in DA at 320px and EN at 1440px.');
}finally{await browser?.close();child.kill('SIGTERM');}})().catch(e=>{console.error(e);process.exitCode=1;});
