'use strict';
// Actual server and isolated fictional accounts; no external traffic.
const assert=require('node:assert/strict'),fs=require('node:fs'),path=require('node:path'),{spawn}=require('node:child_process'),{createInterface}=require('node:readline');
const {chromium,webkit}=require(process.env.PLAYWRIGHT_MODULE||'playwright');
(async()=>{
 const child=spawn(process.env.PYTHON||'python3',[path.join(__dirname,'fixtures/d01_settings_server.py')],{stdio:['ignore','pipe','inherit']});let browser;
 try{
  const fixture=await new Promise((resolve,reject)=>{const timer=setTimeout(()=>reject(Error('Fixture timeout')),15000);createInterface({input:child.stdout}).once('line',line=>{clearTimeout(timer);resolve(JSON.parse(line));});child.once('exit',code=>reject(Error('Fixture exited '+code)));});
  const engine=process.env.LTM_BROWSER_ENGINE==='webkit'?webkit:chromium;
  browser=await engine.launch(engine===chromium?{args:['--no-sandbox'],...(process.env.LTM_CHROME?{executablePath:process.env.LTM_CHROME}:{})}:{});
  for(const language of ['da','en'])for(const theme of ['light','dark'])for(const width of [390,768,1440]){
   const context=await browser.newContext({viewport:{width,height:900}}),errors=[];
   await context.addCookies([fixture.admin]);await context.addInitScript(lang=>localStorage.setItem('ltm-language',lang),language);
   await context.route('**/*',r=>new URL(r.request().url()).origin===fixture.origin?r.continue():r.abort());
   const p=await context.newPage();p.on('pageerror',e=>errors.push(e.message));await p.goto(fixture.origin);await p.waitForFunction(()=>typeof state!=='undefined'&&state&&SaveStatus.kind==='saved');
   await p.evaluate(t=>Theme.set(t),theme);
   // Open settings through the same navigation handler, then use each visible tab.
   await p.evaluate(()=>Navigation.go('2:2'));await p.locator('#settings-general').waitFor();
   assert.equal(await p.locator('#app [data-welcome=open]').count(),0);
   assert.equal(await p.locator('#app [data-split-suggestions=open]').count(),0);assert.equal(await p.locator('#splitVisitLimit, #settingsForm [data-overdue=edit-templates]').count(),0);assert.equal(await p.locator('#settingsFolderEnabled').evaluate(n=>n.closest('section')===document.querySelector('.workflowLabels').closest('section')),true);
   assert.equal(await p.locator('#nav [data-welcome=open]').count(),1);
   const tabs=await p.locator('.settingsSectionTabs button').evaluateAll(ns=>ns.map(n=>n.dataset.value));
   assert.deepEqual(tabs,['general','areas','printing','usage','connections','import','data','sharing','users']);
   for(const key of tabs){await p.locator(`[data-work=settings-tab][data-value=${key}]`).click();await p.locator('#settings-'+key).waitFor({state:'visible'});assert.equal(await p.locator('[aria-current=page][data-work=settings-tab]').getAttribute('data-value'),key);const overflow=await p.locator('#settings-'+key).evaluate(n=>{const panel=n.closest('.panel');return panel.scrollWidth-panel.clientWidth;});assert.ok(overflow<=2,`${language}/${theme}/${width}/${key}: overflow ${overflow}`);}
   await p.locator('[data-work=settings-tab][data-value=general]').click();
   const guide=p.locator('#nav [data-welcome=open]');if(width<751)await p.locator('.mobileMenu').click();await guide.click();assert.equal(await p.locator('#dialog').evaluate(n=>n.open),true);assert.ok(await p.locator('[data-onboarding-answer=mode]').count());await p.locator('.dialogClose').click();
   if(process.env.LTM_BROWSER_OUTPUT&&((width===1440&&language==='da'&&theme==='light')||(width===390&&language==='en'&&theme==='dark'))){fs.mkdirSync(process.env.LTM_BROWSER_OUTPUT,{recursive:true});await p.screenshot({path:path.join(process.env.LTM_BROWSER_OUTPUT,`d01-${language}-${theme}-${width}.png`),fullPage:true});}
   if(width===1440&&language==='da'&&theme==='light'){
    const oldLimit=await p.evaluate(()=>state.settings.split_visit_limit);await p.locator('#settingsCongregation').fill('Fiktiv menighed');await p.locator('#settingsForm button.primary').click();await p.waitForFunction(()=>state.settings.congregation==='Fiktiv menighed'&&SaveStatus.kind==='saved');await p.reload();await p.waitForFunction(()=>typeof state!=='undefined'&&state&&SaveStatus.kind==='saved');await p.evaluate(()=>Navigation.go('2:2'));await p.locator('#settingsCongregation').waitFor();assert.equal(await p.locator('#settingsCongregation').inputValue(),'Fiktiv menighed');assert.equal(await p.evaluate(()=>state.settings.split_visit_limit),oldLimit);
   }
   assert.deepEqual(errors,[]);await context.close();
  }
  const restricted=await browser.newContext();await restricted.addCookies([fixture.restricted]);await restricted.route('**/*',r=>new URL(r.request().url()).origin===fixture.origin?r.continue():r.abort());const rp=await restricted.newPage();await rp.goto(fixture.origin);await rp.waitForFunction(()=>typeof state!=='undefined'&&state);assert.equal(await rp.locator('#nav [data-welcome=open]').count(),0);await rp.evaluate(()=>Navigation.go('2:2'));assert.equal(await rp.locator('[data-work=settings-tab][data-value=general]').count(),0);assert.equal(await rp.locator('[data-work=settings-tab][data-value=connections]').count(),1);await restricted.close();
  const reader=await browser.newContext();await reader.addCookies([fixture.reader]);await reader.route('**/*',r=>new URL(r.request().url()).origin===fixture.origin?r.continue():r.abort());const rpage=await reader.newPage();await rpage.goto(fixture.origin);await rpage.waitForFunction(()=>typeof state!=='undefined'&&state);await rpage.evaluate(()=>Navigation.go('1:0'));await rpage.locator('[data-split-suggestions=open]').click();assert.equal(await rpage.locator('[data-split-suggestions=save-limit]').count(),0);await reader.close();
  console.log(`D01 ${process.env.LTM_BROWSER_ENGINE||'chromium'}: 9 tabs × 2 languages × 2 themes × 3 widths, setup reopening, saved settings and restricted account passed.`);
 }finally{await browser?.close();child.kill('SIGTERM');}
})().catch(error=>{console.error(error);process.exitCode=1;});
