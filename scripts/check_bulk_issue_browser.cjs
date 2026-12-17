'use strict';
const assert=require('node:assert/strict'),{spawn}=require('node:child_process'),{createInterface}=require('node:readline'),{chromium}=require(process.env.PLAYWRIGHT_MODULE||'playwright');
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
  await ctx.close();
 }
 console.log('Bulk issue keeps the primary card; folder, box, blocked and issued cards, empty and no-folder flows passed in DA at 320px and EN at 1440px.');
}finally{await browser?.close();child.kill('SIGTERM');}})().catch(e=>{console.error(e);process.exitCode=1;});
