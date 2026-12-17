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
  async function login(name,viewport,language,theme,cookie,beforeLogin){
   const context=await browser.newContext({viewport,hasTouch:viewport.width<500});
   await context.addInitScript(({language,theme})=>{localStorage.setItem('ltm-language',language);localStorage.setItem('ltm-appearance',theme);},{language,theme});
   await context.route('**/*',route=>{assert.equal(new URL(route.request().url()).origin,fixture.origin);return route.continue();});
   if(cookie)await context.addCookies([{...cookie,url:fixture.origin}]);
   const page=await context.newPage();page.on('pageerror',e=>errors.push(e.message));page.setDefaultTimeout(15000);
   if(beforeLogin)await beforeLogin(page);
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
  const dialog=page=>page.locator('dialog[open] [data-recap-modal]');
  const noInline=async page=>assert.equal(await page.locator('#app .sinceLogin, #app .recapNews, #app [data-recap-modal]').count(),0,'Recap is never beneath the modal on the dashboard');
  const ready=async page=>page.waitForFunction(()=>typeof SinceLogin!=='undefined'&&SinceLogin.status==='ready'&&!SinceLogin.opening);
  const read=async page=>page.evaluate(async()=>await(await api('/api/profiles/since-login')).json());
  const admin=await login('Fiktiv admin',{width:1440,height:1000},'da','light');
  const popup=dialog(admin);
  await popup.waitFor();await noInline(admin);
  assert.match(await popup.innerText(),/Sket siden sidst/);
  assert.equal(await popup.locator('details.recapTimeline').evaluate(details=>details.open),false);
  assert.equal(await popup.locator('.recapCounts > div').count(),2);
  assert.match(await popup.locator('.recapCounts [data-direction=out]').innerText(),/1\s+Kort udleveret/);
  await popup.getByText('Se ændringer',{exact:true}).click();
  assert.ok(await popup.locator('.activityEvent').first().isVisible());
  assert.doesNotMatch(await popup.innerText(),/Fiktiv offentlig opgave|Fiktiv hemmelig vej/);
  const recapAssignment=popup.locator('.activityEvent').filter({hasText:'Kort udleveret'}).first();
  assert.equal(await recapAssignment.locator('details').evaluate(details=>details.open),false);
  assert.doesNotMatch(await popup.innerText(),/Fiktiv Person/);
  await recapAssignment.locator('summary').click();
  assert.match(await popup.innerText(),/Fiktiv Person/);
  assert.notEqual((await read(admin)).read,true,'Opening row details must not mark the recap read');
  assert.equal(await popup.locator('.recapNews').count(),2);
  assert.equal(await popup.locator('h2 + .recapReleaseHighlights').count(),1,'Release news comes before the activity');
  assert.equal(await popup.locator('#recapReleaseHeading').innerText(),'Nyt i version 1.16');
  assert.equal(await popup.locator('.recapReleaseVersion').count(),0,'The single heading is the only version label');
  assert.equal(await popup.locator('.recapNews img').count(),2);
  for(const image of await popup.locator('.recapNews img').all())assert.ok(await image.evaluate(async img=>{await img.decode();return img.naturalWidth>0;}),'Bundled screenshot must decode');
  assert.equal(await popup.locator('.recapNews [data-action=publisher-cards]').count(),0,'News illustrates, but does not open, the lookup');
  await admin.waitForFunction(()=>SinceLogin.data?.news_read===true);
  const before=await read(admin);assert.equal(before.news_read,true);assert.equal(before.history_shown,true);
  await screenshot(admin,'activity-recap-da-light');
  await admin.keyboard.press('Escape');
  await popup.waitFor({state:'hidden'});
  await admin.reload();await ready(admin);
  await popup.waitFor();
  assert.deepEqual(await read(admin),before,'Refresh keeps exactly the proven interval');
  assert.equal(await popup.locator('.recapNews').count(),0,'Version news does not repeat with unread history');
  assert.equal(await popup.locator('details.recapTimeline').count(),1);
  await noInline(admin);
  await popup.locator('[data-recap-read]').click();await popup.waitFor({state:'hidden'});
  await admin.reload();await ready(admin);
  assert.equal(await dialog(admin).count(),0,'Explicitly read history does not reopen on refresh');
  await admin.evaluate(async()=>{const result=await(await api('/api/activity')).json();Workspace.activityData=result.items;openDialog(Workspace.activity(),I18n.language());});
  await admin.locator('#activitySearch').fill('F101');assert.ok(await admin.locator('.activityEvent:not([hidden])').count()>0);
  await screenshot(admin,'activity-history-da-light');
  const compactEvent=admin.locator('#activityResults .activityEvent:not([hidden])').filter({has:admin.locator('[data-activity-target]')}).first();
  const compactLink=compactEvent.locator('[data-activity-target]').first();
  assert.equal(await compactLink.isVisible(),false);
  await compactEvent.locator('summary').focus();
  await admin.keyboard.press('Enter');
  assert.equal(await compactLink.isVisible(),true);
  await compactLink.click();
  assert.match(await admin.locator('dialog[open] h2').innerText(),/F101/);
  const reader=await login('Fiktiv læser',{width:320,height:844},'en','dark');
  const small=dialog(reader);await small.waitFor();await noInline(reader);
  await small.getByText('View changes',{exact:true}).click();
  assert.match(await small.locator('.recapCounts [data-direction=out]').innerText(),/1\s+Territory assigned/);
  assert.doesNotMatch(await small.innerText(),/Fiktiv Person|Do-not-call|Fiktiv offentlig|Fiktiv admin|Shared login/);
  assert.equal(await small.locator('.recapNews').count(),0);
  await screenshot(reader,'activity-recap-en-dark-mobile');
  const smallAssignment=small.locator('.activityEvent').filter({hasText:'Territory assigned'}).first();
  await smallAssignment.locator('summary').click();
  await smallAssignment.locator('[data-activity-target]').first().click();
  assert.match(await reader.locator('dialog[open] h2').innerText(),/F101/);
  assert.doesNotMatch(await reader.locator('dialog[open]').innerText(),/Fiktiv Person/);
  await reader.keyboard.press('Escape');
  assert.equal(await reader.evaluate(()=>document.documentElement.scrollWidth<=innerWidth),true);
  const first=await login('Fiktiv ny',{width:390,height:844},'en','light');
  assert.equal((await read(first)).first_login,true);assert.equal(await dialog(first).count(),0);
  const empty=await login('Fiktiv ny',{width:390,height:844},'en','light');await ready(empty);
  const emptyInterval=await read(empty);assert.equal(emptyInterval.first_login,false);assert.deepEqual(emptyInterval.events,[]);
  await noInline(empty);assert.equal(await dialog(empty).count(),0);
  await empty.route('**/api/profiles/since-login',route=>route.fulfill({status:503,contentType:'application/json',body:JSON.stringify({error:'Fictional legitimate connector error'})}),{times:1});
  await empty.evaluate(()=>SinceLogin.load(true));
  assert.match(await empty.locator('#toast').innerText(),/Fictional legitimate connector error/);
  assert.equal(await dialog(empty).count(),0);await noInline(empty);
  const legacy=await login(null,{width:390,height:844},'en','dark',fixture.legacy_cookie);await ready(legacy);
  const prior=await read(legacy);assert.deepEqual([prior.previous_login_at,prior.login_at,prior.events],[null,null,[]]);
  assert.equal(await legacy.getByText(/Sign out and back in|History for this login is unavailable/).count(),0);
  assert.equal(await dialog(legacy).count(),0);await noInline(legacy);
  await legacy.evaluate(async()=>{await api('/api/logout',{});});await legacy.reload();
  let historyAckFailures=0;
  await legacy.route('**/api/profiles/since-login/ack',route=>{
   if(route.request().postDataJSON().popup_rendered&&historyAckFailures<2){
    historyAckFailures++;
    return route.fulfill({status:503,contentType:'application/json',body:JSON.stringify({error:'Fictional history receipt write failure'})});
   }
   return route.continue();
  });
  await legacy.locator('#loginName').fill('Fiktiv ældre session');await legacy.locator('#loginPassword').fill('Fiktiv-password-123');await legacy.locator('#loginForm button').click();
  await dialog(legacy).waitFor();await noInline(legacy);
  assert.ok((await read(legacy)).previous_login_at,'First real login after a legacy lease has a verified lower bound');
  const historyPopup=dialog(legacy),markHistory=historyPopup.locator('[data-recap-read]');
  assert.equal(await historyPopup.locator('.recapNews').count(),0);
  await legacy.getByText('Fictional history receipt write failure',{exact:true}).waitFor();
  await markHistory.click();
  await legacy.waitForFunction(()=>!document.querySelector('[data-recap-read]')?.disabled&&SinceLogin.rendered?.request===null);
  assert.equal(historyAckFailures,2);
  assert.ok(await historyPopup.isVisible(),'An unconfirmed history receipt keeps the modal open for retry');
  assert.equal((await read(legacy)).read,undefined);
  await markHistory.click();await historyPopup.waitFor({state:'hidden'});
  const readHistory=await read(legacy);
  assert.equal(readHistory.history_shown,true);
  assert.equal(readHistory.read,true);

  let acceptLost;
  const lost=new Promise(resolve=>{acceptLost=resolve;});
  const news=await login('Fiktiv nyhedslæser',{width:390,height:844},'en','dark',null,async page=>{
   await page.route('**/api/profiles/since-login/ack',async route=>{
    const response=await route.fetch();
    const accepted=await response.json();
    acceptLost(accepted);
    await route.abort();
   },{times:1});
  });
  const abandoned=await lost;
  assert.equal(abandoned.news,true,'The server reserved the news before its response was lost');
  assert.equal((await read(news)).news_read,undefined,'An accepted but lost claim is not a displayed notice');
  assert.equal(await dialog(news).count(),0);
  let ackFailures=0;
  await news.route('**/api/profiles/since-login/ack',route=>{
   if(route.request().postDataJSON().popup_rendered&&ackFailures<2){
    ackFailures++;
    return route.fulfill({status:503,contentType:'application/json',body:JSON.stringify({error:'Fictional receipt write failure'})});
   }
   return route.continue();
  });
  await news.reload();await ready(news);
  const newsPopup=dialog(news);await newsPopup.waitFor();await noInline(news);
  assert.equal(await newsPopup.locator('.recapNews').count(),1,'One version notice is a real modal even without changes');
  assert.equal(await newsPopup.locator('details.recapTimeline').count(),0);
  await news.getByText('Fictional receipt write failure',{exact:true}).waitFor();
  const markNews=newsPopup.locator('[data-recap-read]');
  await markNews.click();
  await news.waitForFunction(()=>!document.querySelector('[data-recap-read]')?.disabled&&SinceLogin.rendered?.request===null);
  assert.equal(ackFailures,2);
  assert.ok(await newsPopup.isVisible(),'An unconfirmed news receipt keeps the modal open for retry');
  assert.equal((await read(news)).news_read,undefined);
  await markNews.click();await newsPopup.waitFor({state:'hidden'});
  assert.equal((await read(news)).read,true);
  await news.reload();await ready(news);assert.equal(await dialog(news).count(),0);await noInline(news);
  const next=await login('Fiktiv nyhedslæser',{width:390,height:844},'en','dark');await ready(next);
  assert.equal(await dialog(next).count(),0,'Same news never reappears after a subsequent login');
  if(await admin.locator('dialog[open]').count())await admin.keyboard.press('Escape');
  await admin.evaluate(async()=>{await mutate('card.save',{number:'F-UNDO',name:'Fiktiv Fortryd',temporary:true},{close:false});});
  assert.equal(await admin.locator('[data-work="undo"]').count(),0,'No undo in ordinary feedback');
  await admin.locator('[data-navigation="2:2"]').click();
  const settingsUndo=admin.locator('.undoSettings [data-work="undo"]');
  assert.equal(await settingsUndo.isEnabled(),true);
  await settingsUndo.click();
  await admin.waitForFunction(()=>!state.cards.some(c=>c.number==='F-UNDO'));
  assert.equal(await settingsUndo.isDisabled(),true);
  const firstVisit=await login('Fiktiv overdragelse',{width:390,height:844},'en','light');
  const firstWindow=await read(firstVisit);
  assert.equal(firstWindow.first_login,true);
  await admin.evaluate(()=>mutate('card.save',{number:'F701',name:'Fiktiv før sidste kontakt',temporary:true},{close:false}));
  await firstVisit.evaluate(async()=>{
   await api('/api/profiles/heartbeat',{presence_tab:'a'.repeat(32),presence_visible:true});
   await api('/api/profiles/heartbeat',{presence_tab:'a'.repeat(32),presence_visible:false});
  });
  await firstVisit.context().close(); // No explicit /api/logout.
  await admin.evaluate(()=>mutate('card.save',{number:'F702',name:'Fiktiv efter sidste kontakt',temporary:true},{close:false}));
  const nextVisit=await login('Fiktiv overdragelse',{width:390,height:844},'en','light');
  const earlier=await read(nextVisit);
  assert.ok(Date.parse(earlier.previous_login_at)>Date.parse(firstWindow.login_at),'Server-confirmed contact advances the preceding visit, not an inferred logout');
  assert.match(JSON.stringify(earlier.events),/F702/);
  assert.doesNotMatch(JSON.stringify(earlier.events),/F701/);
  await dialog(nextVisit).waitFor();
  await nextVisit.context().close();
  await admin.evaluate(()=>mutate('card.save',{number:'F703',name:'Fiktiv mens historikken stadig er ulæst',temporary:true},{close:false}));
  const handoff=await login('Fiktiv overdragelse',{width:390,height:844},'en','light');
  const merged=await read(handoff);await dialog(handoff).waitFor();
  assert.equal(merged.previous_login_at,earlier.previous_login_at);
  assert.match(JSON.stringify(merged.events),/F702/);
  assert.match(JSON.stringify(merged.events),/F703/);
  await dialog(handoff).locator('[data-recap-read]').click();
  await dialog(handoff).waitFor({state:'hidden'});
  await handoff.reload();await ready(handoff);
  assert.equal(await dialog(handoff).count(),0);
  const arrival=await login('Fiktiv genåbning',{width:390,height:844},'en','light');
  const sameBrowser=arrival.context(),initial=await read(arrival);
  const tabPulse=response=>{
   if(!response.url().endsWith('/api/profiles/heartbeat'))return null;
   try{return response.request().postDataJSON();}catch{return null;}
  };
  if(!await arrival.evaluate(()=>typeof PresenceUI!=='undefined'&&PresenceUI.tab)){
   await arrival.waitForResponse(response=>tabPulse(response)?.presence_visible===true&&response.ok());
  }
  await admin.evaluate(()=>mutate('card.save',{number:'F710',name:'Fiktiv mens den oprindelige fane er åben',temporary:true},{close:false}));
  let receivedClose=false;
  sameBrowser.on('response',response=>{if(tabPulse(response)?.presence_closed&&response.ok())receivedClose=true;});
  await arrival.close({runBeforeUnload:true});
  await arrival.waitForEvent('close',{timeout:1500}).catch(()=>{});
  await new Promise(resolve=>setTimeout(resolve,3600));
  if(!receivedClose)await new Promise(resolve=>setTimeout(resolve,12000));
  await admin.evaluate(()=>mutate('card.save',{number:'F711',name:'Fiktiv efter sidste fane lukkede',temporary:true},{close:false}));
  const reopened=await sameBrowser.newPage();
  const visitPulse=reopened.waitForResponse(async response=>tabPulse(response)?.presence_visible===true&&response.ok()&&(await response.json()).recap_changed===true);
  await reopened.goto(fixture.origin);await visitPulse;
  await dialog(reopened).waitFor();
  assert.equal(await reopened.locator('#loginForm').count(),0,'The same browser cookie remains authenticated');
  const changed=await read(reopened);
  assert.notEqual(changed.login_at,initial.login_at,'New recap visit, not a new authentication');
  assert.match(JSON.stringify(changed.events),/F711/);
  if(receivedClose)assert.doesNotMatch(JSON.stringify(changed.events),/F710/);
  await reopened.reload();await dialog(reopened).waitFor();await ready(reopened);
  assert.equal((await read(reopened)).login_at,changed.login_at,'Refreshing a live tab does not create another visit');
  await dialog(reopened).locator('[data-recap-read]').click();await dialog(reopened).waitFor({state:'hidden'});
  assert.deepEqual(errors,[]);
  console.log('Real activity/recap browser checks passed');
 }finally{if(browser)await browser.close();child.kill();}
})().catch(error=>{console.error(error);process.exitCode=1;});
