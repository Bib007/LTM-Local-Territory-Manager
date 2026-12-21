'use strict';
const assert=require('node:assert/strict'),{spawn}=require('node:child_process'),{createInterface}=require('node:readline'),{chromium}=require(process.env.PLAYWRIGHT_MODULE||'playwright');
(async()=>{const child=spawn('python3',['scripts/fixtures/task_ownership_server.py'],{stdio:['ignore','pipe','inherit']});let browser;
try{
 const fixture=await new Promise((ok,fail)=>{const timeout=setTimeout(()=>fail(Error('Fixture timeout')),10000);createInterface({input:child.stdout}).once('line',l=>{clearTimeout(timeout);ok(JSON.parse(l));});child.once('exit',c=>fail(Error('Fixture exited '+c)));});
 browser=await chromium.launch(process.env.LTM_CHROME?{executablePath:process.env.LTM_CHROME,args:['--no-sandbox']}:{});
 for(const [lang,width] of [['da',320],['en',1440]]){
  const ctx=await browser.newContext({viewport:{width,height:720}});await ctx.addCookies([fixture.admin]);await ctx.addInitScript(l=>localStorage.setItem('ltm-language',l),lang);await ctx.route('**/*',r=>new URL(r.request().url()).origin===fixture.origin?r.continue():r.abort());
  const p=await ctx.newPage();await p.goto(fixture.origin);await p.waitForFunction(()=>typeof state!=='undefined'&&state&&SaveStatus.kind==='saved');
  await p.evaluate(()=>{const cards=state.cards; cards.push({...cards[0],id:'fictional-card-2',number:'F222'}); const id='fictional-publisher-b6'; state.today='2026-03-20';state.publishers=[...state.publishers,{id,name:'Fiktiv B6'}];state.loans=[{id:'one',publisher_id:id,card_id:cards[0].id,assigned:'2026-01-20',cycle_start:'2026-01-20'}, {id:'two',publisher_id:id,card_id:cards[1].id,assigned:'2025-11-19',cycle_start:'2025-11-19'}];Navigation.go('1:2');});
  await p.locator('[data-overdue=tab][data-tab=overdue]').click();const print=p.locator('[data-overdue=print-options]'),open=p.locator('[data-overdue=upcoming]');
  assert.equal(await print.evaluate(el=>el.parentElement===el.nextElementSibling.parentElement),true);
  assert.match(await p.locator('[data-overdue=edit-templates]').innerText(),/✎/);
  const scroll=await p.evaluate(()=>{document.querySelector('#app').style.minHeight='180vh';window.scrollTo(0,200);return window.scrollY;});
  await open.evaluate(el=>el.focus({preventScroll:true}));await p.keyboard.press('Enter');
  const dialog=p.locator('#dialog');assert.equal(await dialog.locator('[data-upcoming-loans]').count(),1);
  assert.equal(await p.evaluate(()=>getComputedStyle(document.documentElement).overflowY),'hidden');await p.mouse.move(5,5);await p.mouse.wheel(0,600);
  assert.equal(await p.evaluate(()=>window.scrollY),scroll);await p.keyboard.press('Escape');
  assert.equal(await dialog.evaluate(el=>el.open),false);assert.equal(await p.evaluate(()=>window.scrollY),scroll);
  assert.equal(await open.evaluate(el=>el===document.activeElement),true);
  await p.evaluate(()=>publisherCardsLookup());await p.locator('#lookupPublisherName').fill('Fiktiv B6');await p.locator('[data-publisher-option]').click();
  assert.deepEqual(await p.locator('.publisherLookupCounts .badge').allTextContents(),lang==='da'?['2 udleverede kort','Heraf 1 kort over 4 måneder']:['2 assigned territory cards','1 held for over 4 months']);
  await ctx.close();
 }
 console.log('Upcoming loan modal locks background and restores focus; publisher totals/threshold passed in DA at 320px and EN at 1440px.');
}finally{await browser?.close();child.kill('SIGTERM');}})().catch(e=>{console.error(e);process.exitCode=1;});
