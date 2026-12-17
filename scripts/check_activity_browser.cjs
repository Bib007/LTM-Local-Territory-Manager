'use strict';
const assert=require('node:assert/strict'),path=require('node:path'),fs=require('node:fs');
const {spawn}=require('node:child_process'),{createInterface}=require('node:readline');
const {chromium,webkit}=require(process.env.PLAYWRIGHT_MODULE||'playwright');
(async()=>{
 const child=spawn(process.env.PYTHON||'python3',[path.join(__dirname,'fixtures/activity_server.py')],{stdio:['ignore','pipe','inherit']});
 let browser;
 try{
  const fixture=await new Promise((resolve,reject)=>{
   const lines=createInterface({input:child.stdout}),timer=setTimeout(()=>reject(Error('Fixture timed out')),15000);
   lines.once('line',line=>{clearTimeout(timer);resolve(JSON.parse(line));});
   child.once('exit',code=>reject(Error('Fixture exited '+code)));
  });
  const engine=process.env.LTM_BROWSER_ENGINE==='webkit'?webkit:chromium;
  browser=await engine.launch({...((engine===chromium)?{args:['--no-sandbox']}:{}),...(process.env.LTM_CHROME?{executablePath:process.env.LTM_CHROME}:{})});
  const errors=[];
  async function login(name,viewport,language,theme,cookie){
   const context=await browser.newContext({viewport,hasTouch:viewport.width<500});
   await context.addInitScript(({language,theme})=>{localStorage.setItem('ltm-language',language);localStorage.setItem('ltm-appearance',theme);},{language,theme});
   await context.route('**/*',route=>{assert.equal(new URL(route.request().url()).origin,fixture.origin);return route.continue();});
   if(cookie)await context.addCookies([{...cookie,url:fixture.origin}]);
   const page=await context.newPage();page.on('pageerror',e=>errors.push(e.message));page.setDefaultTimeout(15000);
   await page.goto(fixture.origin);
   if(!cookie){await page.locator('#loginName').fill(name);await page.locator('#loginPassword').fill('Fiktiv-password-123');await page.locator('#loginForm button').click();}
   await page.waitForFunction(()=>typeof state!=='undefined'&&state&&SinceLogin.status==='ready');
   const welcome=page.locator('[data-profile=welcome-done]');if(await welcome.count()){await welcome.click();await welcome.waitFor({state:'hidden'});}
   return page;
  }
  async function screenshot(page,name){
   if(!process.env.LTM_BROWSER_OUTPUT)return;
   fs.mkdirSync(process.env.LTM_BROWSER_OUTPUT,{recursive:true});
   await page.screenshot({path:path.join(process.env.LTM_BROWSER_OUTPUT,name+'.png'),fullPage:true});
  }
  async function newsLayout(page){
   const news=page.locator('.sinceLogin .recapNews');
   assert.equal(await news.count(),1);
   assert.ok(await news.isVisible());
   assert.equal(await news.evaluate(el=>{
    const a=el.getBoundingClientRect(),b=el.closest('.sinceLogin').getBoundingClientRect();
    return getComputedStyle(el).position!=='fixed'&&a.width>0&&a.height>0&&
      a.left>=b.left-1&&a.right<=b.right+1&&a.top>=b.top-1&&a.bottom<=b.bottom+1;
   }),true,'Product news must remain inside recap, not become the global fixed sidebar');
  }
  const admin=await login('Fiktiv admin',{width:1440,height:1000},'da','light');
  const popup=admin.locator('dialog[open] [data-recap-modal]');
  await popup.waitFor();assert.match(await popup.innerText(),/Sket siden sidst/);
  assert.equal(await popup.locator('details.recapTimeline').evaluate(details=>details.open),false);
  assert.equal(await popup.locator('.recapCounts > div').count(),2);
  assert.match(await popup.locator('.recapCounts [data-direction=out]').innerText(),/1\s+Kort udleveret/);
  await popup.getByText('Se ændringer',{exact:true}).click();
  assert.ok(await popup.locator('.activityEvent').first().isVisible());
  await admin.keyboard.press('Escape');
  const panel=admin.locator('.sinceLogin');
  await panel.getByText('Se ændringer',{exact:true}).click();
  assert.ok(await panel.locator('.activityEvent').count()>=2);
  assert.doesNotMatch(await panel.innerText(),/Fiktiv offentlig opgave/);
  assert.match(await panel.innerText(),/Fiktiv Person/);
  assert.doesNotMatch(await panel.innerText(),/Fiktiv hemmelig vej/);
  await newsLayout(admin);
  const preview=panel.locator('[data-release-news-image]');
  assert.ok(await preview.locator('img').evaluate(img=>img.complete&&img.naturalWidth>0));
  await preview.click();
  await admin.locator('dialog[open] .recapNewsLarge').waitFor({timeout:4000}).catch(async error=>{throw Error(error.message+' '+errors.join('; ')+' '+await admin.locator('#dialog').innerText());});
  await admin.keyboard.press('Escape');
  await screenshot(admin,'activity-recap-da-light');
  const loan=panel.locator('.activityEvent').filter({hasText:'Kort udleveret'}).first();
  const link=loan.locator('[data-activity-target]').first();await link.click();
  await admin.locator('dialog[open]').waitFor();assert.match(await admin.locator('dialog h2').innerText(),/F101/);
  await admin.keyboard.press('Escape');
  await panel.locator('.recapNews [data-action=publisher-cards]').click();
  assert.match(await admin.locator('dialog h2').innerText(),/Se specifik forkynders kort/);
  await admin.locator('#lookupPublisherName').fill('Fiktiv Person');
  await admin.locator('[data-publisher-option]').first().click();
  assert.match(await admin.locator('#publisherCardsResults').innerText(),/Fiktiv Person/);
  assert.match(await admin.locator('#publisherCardsResults').innerText(),/F101/);
  await screenshot(admin,'activity-publisher-lookup-da-light');
  if(process.env.LTM_BROWSER_OUTPUT)await admin.locator('dialog[open]').screenshot({path:path.join(process.env.LTM_BROWSER_OUTPUT,'activity-publisher-lookup-dialog-da-light.png')});
  await admin.keyboard.press('Escape');
  if(process.env.LTM_BROWSER_OUTPUT){
   await admin.evaluate(()=>{I18n.set('en');publisherCardsLookup();});
   await admin.locator('#lookupPublisherName').fill('Fiktiv Person');
   await admin.locator('[data-publisher-option]').first().click();
   await admin.locator('dialog[open]').screenshot({path:path.join(process.env.LTM_BROWSER_OUTPUT,'activity-publisher-lookup-dialog-en-light.png')});
   await admin.keyboard.press('Escape');
   await admin.evaluate(()=>{I18n.set('da');Navigation.localize();});
  }
  // Same events, real history endpoint, and stable period after refresh.
  const before=await admin.evaluate(async()=>await(await api('/api/profiles/since-login')).json());
  await admin.reload();await admin.waitForFunction(()=>typeof SinceLogin!=='undefined'&&SinceLogin.status==='ready');
  assert.deepEqual(await admin.evaluate(async()=>await(await api('/api/profiles/since-login')).json()),before);
  await admin.locator('dialog[open] [data-recap-modal]').waitFor();await admin.keyboard.press('Escape');
  await admin.evaluate(async()=>{const result=await(await api('/api/activity')).json();Workspace.activityData=result.items;openDialog(Workspace.activity(),I18n.language());});
  await admin.locator('#activitySearch').fill('F101');assert.ok(await admin.locator('.activityEvent:not([hidden])').count()>0);
  await screenshot(admin,'activity-history-da-light');
  const reader=await login('Fiktiv læser',{width:320,height:844},'en','dark');
  await reader.locator('dialog[open] [data-recap-modal]').waitFor();await reader.keyboard.press('Escape');
  const small=reader.locator('.sinceLogin');await small.getByText('View changes',{exact:true}).click();
  assert.match(await small.locator('.recapCounts [data-direction=out]').innerText(),/1\s+Territory assigned/);
  assert.match(await small.locator('.recapCounts [data-direction=in]').innerText(),/0\s+Territories returned/);
  assert.doesNotMatch(await small.innerText(),/Fiktiv Person|Do-not-call|Fiktiv offentlig|Fiktiv admin|Shared login/);
  assert.equal(await small.locator('.recapNews').count(),0);
  await small.locator('.activityEvent').filter({hasText:'Territory assigned'}).locator('[data-activity-target]').first().click();
  assert.match(await reader.locator('dialog[open] h2').innerText(),/F101/);
  assert.doesNotMatch(await reader.locator('dialog[open]').innerText(),/Fiktiv Person/);
  await reader.keyboard.press('Escape');
  assert.equal(await reader.evaluate(()=>document.documentElement.scrollWidth<=innerWidth),true);
  await screenshot(reader,'activity-recap-en-dark-mobile');
  const first=await login('Fiktiv ny',{width:390,height:844},'en','light');
  assert.equal(await first.evaluate(()=>SinceLogin.data.first_login),true);
  assert.equal(await first.locator('.sinceLogin, [data-recap-modal]').count(),0);
  const empty=await login('Fiktiv ny',{width:390,height:844},'en','light');
  assert.equal(await empty.evaluate(()=>SinceLogin.data.first_login),false);
  assert.equal(await empty.evaluate(()=>SinceLogin.events(SinceLogin.data).length),0);
  assert.equal(await empty.locator('.sinceLogin, [data-recap-modal]').count(),0);
  await empty.route('**/api/profiles/since-login',route=>route.fulfill({status:503,contentType:'application/json',body:'{}'}),{times:1});
  await empty.evaluate(()=>SinceLogin.load(true));
  assert.match(await empty.locator('.sinceLogin').innerText(),/History for this login is unavailable/);
  await empty.locator('[data-recap-retry]').click();
  await empty.waitForFunction(()=>SinceLogin.status==='ready');
  assert.equal(await empty.locator('.sinceLogin, [data-recap-modal]').count(),0);
  const legacy=await login(null,{width:390,height:844},'en','dark',fixture.legacy_cookie);
  assert.deepEqual(await legacy.evaluate(()=>[SinceLogin.data.previous_login_at,SinceLogin.data.login_at,SinceLogin.data.events]),[null,null,[]]);
  assert.match(await legacy.locator('.sinceLogin').innerText(),/Sign out and back in/);
  assert.equal(await legacy.locator('[data-recap-retry], [data-recap-read], [data-recap-modal]').count(),0);
  await legacy.evaluate(()=>{I18n.set('da');render();});
  assert.match(await legacy.locator('.sinceLogin').innerText(),/Log ud og ind igen/);
  await legacy.evaluate(async()=>{await api('/api/logout',{});});
  await legacy.reload();
  await legacy.locator('#loginName').fill('Fiktiv ældre session');
  await legacy.locator('#loginPassword').fill('Fiktiv-password-123');
  await legacy.locator('#loginForm button').click();
  await legacy.waitForFunction(()=>typeof SinceLogin!=='undefined'&&SinceLogin.status==='ready');
  assert.equal(await legacy.evaluate(()=>!!SinceLogin.data.previous_login_at&&!!SinceLogin.data.login_at),true);
  assert.equal(await legacy.getByText(/Log ud og ind igen|Sign out and back in/).count(),0);
  const mobileAdmin=await login('Fiktiv admin',{width:390,height:844},'en','dark');
  const mobilePopup=mobileAdmin.locator('dialog[open] [data-recap-modal]');
  assert.equal(await mobilePopup.count(),0,'News alone does not interrupt an empty login window');
  await newsLayout(mobileAdmin);
  assert.equal(await mobileAdmin.evaluate(()=>document.documentElement.scrollWidth<=innerWidth),true);
  await screenshot(mobileAdmin,'activity-news-en-dark-mobile');
  await mobileAdmin.locator('[data-recap-open]').click();
  await mobilePopup.locator('[data-recap-read]').click();
  await mobilePopup.waitFor({state:'hidden'});
  await mobileAdmin.locator('.sinceLogin').waitFor({state:'hidden'});
  await mobileAdmin.reload();
  await mobileAdmin.waitForFunction(()=>typeof SinceLogin!=='undefined'&&SinceLogin.status==='ready');
  assert.equal(await mobileAdmin.locator('.sinceLogin').count(),0);
  assert.equal(await mobileAdmin.locator('[data-recap-modal]').count(),0);
  assert.ok(await reader.evaluate(async()=>!(await (await api('/api/profiles/since-login')).json()).read));
  assert.deepEqual(errors,[]);
  console.log('Real activity/recap browser checks passed');
 }finally{if(browser)await browser.close();child.kill();}
})().catch(error=>{console.error(error);process.exitCode=1;});
