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
  // Check the actual settings entry and form with a disposable HAOS-like
  // response. No email delivery, version witness or real addresses are used.
  const beta=await browser.newContext({viewport:{width:390,height:900}});
  await beta.addCookies([fixture.admin]);
  await beta.addInitScript(()=>localStorage.setItem('ltm-language','en'));
  await beta.route('**/*',r=>new URL(r.request().url()).origin===fixture.origin?r.continue():r.abort());
  const withHaosState=data=>{
   data.haos_deployment_state='configured';
   if(data.settings.portal_setup?.state==='setup')Object.assign(data.settings.portal_setup,{origin:'https://betaportal.localterritorymanager.com',can_preview_publisher:true});
   data.publishers=[...data.publishers,{id:'test-invite',name:'TEST-Publisher',group:'TEST-PORTAL'}];
   return data;
  };
  await beta.route('**/api/state',async route=>{
   const response=await route.fetch();
   await route.fulfill({response,json:withHaosState(await response.json())});
  });
  await beta.route('**/api/mutate',async route=>{
   const response=await route.fetch(), data=await response.json();
   if(data.state)withHaosState(data.state);
   await route.fulfill({response,json:data});
  });
  const mail='approved@example.test', permit='reviewed-fictional-permit', code='a'.repeat(64);
  await beta.route('**/api/portal/publisher-preview',route=>{
   assert.deepEqual(route.request().postDataJSON(),{publisher_id:'test-invite'});
   return route.fulfill({json:{status:'preview_only',name:'TEST-Publisher',group:'TEST-PORTAL',
    confirmation:permit,delivery:true,mail_recipients:[mail],access_action:true,access_stage:'unapproved'}});
  });
  let sends=0;
  await beta.route('**/api/portal/publisher-confirm',route=>{
   sends++;
   assert.deepEqual(route.request().postDataJSON(),{confirmation:permit,recipient:mail});
   return route.fulfill({json:{status:'mail_accepted',code,expires_at:Math.floor(Date.now()/1000)+360}});
  });
  const portal=await beta.newPage();await portal.goto(fixture.origin);
  await portal.waitForFunction(()=>typeof state!=='undefined'&&state);
  await portal.evaluate(()=>Navigation.go('2:2'));
  await portal.locator('[data-work=settings-tab][data-value=portal]').click();
  await portal.locator('#settings-portal-page').waitFor();
  assert.equal(await portal.getByRole('heading',{name:'Invitations',exact:true}).count(),0);
  await portal.locator('.mobileMenu').click();
  await portal.locator('#nav [data-navigation="2:3"]').click();
  await portal.locator('#portalEnableForm').waitFor();
  assert.equal(await portal.locator('#portalAddressForm,#portalPublisherPreviewForm,#portalBrevoKey').count(),0);
  const activated=portal.waitForResponse(r=>r.url().endsWith('/api/mutate')&&r.request().postDataJSON()?.action==='portal.setup.enable');
  await portal.locator('#portalEnableForm button').click();
  assert.ok((await activated).ok(),'Activate Portal through the existing protected Desktop mutation');
  await portal.getByRole('heading',{name:'Invitations',exact:true}).waitFor();
  const paused=portal.waitForResponse(r=>r.url().endsWith('/api/mutate')&&r.request().postDataJSON()?.action==='portal.setup.disable');
  await portal.locator('#portalDisableForm button').click();
  assert.ok((await paused).ok(),'Pause only local Portal setup through the existing protected mutation');
  await portal.locator('[data-portal-admin-page] #portalEnableForm').waitFor();
  assert.equal(await portal.locator('#portalAddressForm,#portalPublisherPreviewForm,#portalBrevoKey').count(),0);
  const resumed=portal.waitForResponse(r=>r.url().endsWith('/api/mutate')&&r.request().postDataJSON()?.action==='portal.setup.enable');
  await portal.locator('#portalEnableForm button').click();
  assert.ok((await resumed).ok(),'Resume local Portal setup from the same page');
  await portal.getByRole('heading',{name:'Invitations',exact:true}).waitFor();
  await portal.getByLabel('Publisher for Portal').selectOption('test-invite');
  await portal.getByRole('button',{name:'Review selection',exact:true}).click();
  const send=portal.getByRole('button',{name:'Send invitation by email',exact:true});
  await send.click();
  await portal.getByText('Choose the test email address to receive the invitation.',{exact:true}).waitFor();
  assert.equal(sends,0);
  await portal.getByLabel('Approved test email address').selectOption(mail);
  const review = [];
  portal.once('dialog', async dialog => {
   review.push([dialog.type(),dialog.message()]);
   await dialog.accept();
  });
  await send.click();
  assert.equal(review[0]?.[0],'confirm');
  assert.match(review[0][1],/approved@example\.test/);
  await portal.getByText('The mail service accepted the invitation. Inbox delivery is not confirmed.',{exact:true}).waitFor();
  assert.equal(sends,1);
  const codeValue=portal.locator('#portalInviteCodeValue');
  assert.equal(await codeValue.textContent(),'');
  await portal.getByRole('button',{name:'Show one-time code',exact:true}).click();
  assert.equal(await codeValue.textContent(),code);
  await portal.getByRole('button',{name:'Hide one-time code',exact:true}).click();
  assert.equal(await codeValue.textContent(),'');
  assert.equal(await portal.getByRole('button',{name:'Enable Portal access',exact:true}).isVisible(),true);
  assert.ok(await portal.locator('[data-portal-admin-page]').evaluate(panel=>panel.scrollWidth-panel.clientWidth)<=2);
  await beta.close();
  console.log(`D01 ${process.env.LTM_BROWSER_ENGINE||'chromium'}: 9 tabs × 2 languages × 2 themes × 3 widths, setup reopening, saved settings and restricted account passed.`);
 }finally{await browser?.close();child.kill('SIGTERM');}
})().catch(error=>{console.error(error);process.exitCode=1;});
