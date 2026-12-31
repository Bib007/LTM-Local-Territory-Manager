'use strict';
const assert=require('node:assert/strict'),path=require('node:path'),{spawn}=require('node:child_process'),{createInterface}=require('node:readline');
async function openUsers(page){
  await page.locator('#nav [data-navigation="2:2"]').click();
  // Settings remembers its last tab. Leave any already-rendered users form
  // before reopening it so the test waits for the freshly loaded role data.
  await page.locator('[data-work=settings-tab][data-value=general]').click();
  if(await page.locator('.settingsAdvanced:not([open])').count())await page.locator('.settingsAdvanced>summary').click();await page.locator('[data-work=settings-tab][data-value=users]').click();
  await page.locator('#profileRole').waitFor();
}
const {chromium,webkit}=require(process.env.PLAYWRIGHT_MODULE||'playwright');
(async()=>{
 const child=spawn(process.env.PYTHON||'python3',[path.join(__dirname,'fixtures/profiles_server.py')],{stdio:['ignore','pipe','inherit']});let browser;
 try{
  const fixture=await new Promise((resolve,reject)=>{const lines=createInterface({input:child.stdout}),timer=setTimeout(()=>reject(Error('Fixture timed out')),15000);lines.once('line',line=>{clearTimeout(timer);resolve(JSON.parse(line));});child.once('exit',code=>reject(Error('Fixture exited '+code)));});
  const engine=process.env.LTM_BROWSER_ENGINE==='webkit'?webkit:chromium;
  browser=await engine.launch({...((engine===chromium)?{args:['--no-sandbox']}:{}),...(process.env.LTM_CHROME?{executablePath:process.env.LTM_CHROME}:{})});
  const errors=[];let watched;
  process.on('unhandledRejection',e=>console.error(e));
  async function newPage(width){const context=await browser.newContext({viewport:{width,height:900}});await context.addInitScript(()=>{if(!localStorage.getItem('ltm-language'))localStorage.setItem('ltm-language','da');});await context.route('**/*',route=>{assert.equal(new URL(route.request().url()).origin,fixture.origin,'Only the temporary local server is contacted');return route.continue();});const page=await context.newPage();page.setDefaultTimeout(15000);page.on('pageerror',e=>errors.push(e.message));return page;}
  async function ready(page){await page.waitForFunction(()=>typeof state!=='undefined'&&state&&SaveStatus.kind==='saved');}
  async function assertNoPersonalGuide(page){await page.waitForFunction(()=>typeof state!=='undefined'&&state!==null);assert.equal(await page.locator('#personalGuideTour').count(),0);assert.equal(await page.evaluate(()=>typeof PersonalGuide),'undefined');}
  async function login(page,name,password){await page.goto(fixture.origin);await page.locator('#loginName').fill(name);await page.locator('#loginPassword').fill(password);await page.locator('#loginForm button').click();await ready(page);const intro=page.locator('[data-profile=welcome-done]'),seen=!!await intro.count();if(seen)await intro.click();return seen;}
  const admin=await newPage(1440);watched=admin;await admin.goto(fixture.origin);await ready(admin);
  await admin.locator('[data-navigation="2:2"]').click();if(await admin.locator('.settingsAdvanced:not([open])').count())await admin.locator('.settingsAdvanced>summary').click();await admin.locator('[data-work=settings-tab][data-value=users]').click();await admin.locator('[data-profile=activate]').click();
  await admin.locator('#profileActivate input[name=name]').fill('Fiktiv admin');await admin.locator('#profileActivate input[name=password]').fill('Fiktiv-password-123');await admin.locator('#profileActivate input[name=repeat]').fill('Fiktiv-password-123');await admin.locator('#profileActivate input[name=confirmation]').fill('AKTIVÉR PROFILER');await admin.locator('#profileActivate button').click();
  await admin.locator('#loginName').waitFor();await login(admin,'Fiktiv admin','Fiktiv-password-123');await assertNoPersonalGuide(admin);
  // Regression: in profile mode the values were stored successfully but the
  // filtered /api/state response silently dropped them and reset the inputs.
  await admin.locator('[data-navigation="2:2"]').click();
  await admin.locator('[data-work=settings-tab][data-value=general]').click();
  const suggested={member:'0',pioneer:'4',assistant:'1',overseer:'7'};
  for(const [role,value] of Object.entries(suggested))
    await admin.locator('#settingsForm [name="guide_'+role+'"]').fill(value);
  await admin.locator('#settingsForm button.primary').click();
  await admin.waitForFunction(()=>state.settings.publisher_card_guidance?.overseer===7&&SaveStatus.kind==='saved');
  for(const [role,value] of Object.entries(suggested))
    assert.equal(await admin.locator('#settingsForm [name="guide_'+role+'"]').inputValue(),value,
      'Settings must not revert to default counts after the confirmed save');
  await admin.reload();await ready(admin);await assertNoPersonalGuide(admin);
  await admin.locator('[data-navigation="2:2"]').click();
  await admin.locator('[data-work=settings-tab][data-value=general]').click();
  for(const [role,value] of Object.entries(suggested))
    assert.equal(await admin.locator('#settingsForm [name="guide_'+role+'"]').inputValue(),value,
      'Saved card guidance must survive a real server reload');
  await admin.locator('#nav [data-navigation="0:0"]').click();
  assert.equal(await admin.locator('.dashboardCoverage [role="progressbar"]').count(),1,'Administrators see service-year coverage');assert.equal(await admin.locator('.dashboardTrend').count(),1,'Home retains the monthly comparison');assert.equal(await admin.locator('.reportOverview').count(),0,'Report layout stays off the home page');
  await openUsers(admin);await admin.locator('#profileRole input[name=name]').fill('Kortredaktør');
  for(const right of ['dashboard.view','cards.view','cards.edit','geo.view','notes.view','notes.edit','notes.complete','presence.view','settings.manage'])await admin.locator(`#profilePermissions input[value="${right}"]`).check();
  await admin.evaluate(()=>window.profileDraftNode=document.querySelector('#profileRole input[name=name]'));
  const heading=admin.locator('#app h1[data-ui-title]'),homeNav=admin.locator('#nav [data-navigation="0:0"]');
  assert.equal(await heading.innerText(),'Indstillinger');
  assert.equal(await homeNav.getAttribute('title'),'Forside');
  assert.equal(await homeNav.locator('.sidebarNavLabel').innerText(),'Forside');
  const homeIcon=await homeNav.locator('.navIcon').innerHTML();
  await heading.evaluate(node=>window.profilePageHeading=node);
  await admin.locator('#navigationLanguage').selectOption('en');
  assert.equal(await heading.innerText(),'Settings');
  assert.equal(await heading.getAttribute('lang'),'en');
  assert.equal(await heading.evaluate(node=>node===window.profilePageHeading),true);
  assert.equal(await homeNav.getAttribute('title'),'Home');
  assert.equal(await homeNav.locator('.sidebarNavLabel').innerText(),'Home');
  assert.equal(await homeNav.locator('.navIcon').innerHTML(),homeIcon,'Language switching preserves the home icon');
  assert.equal(await homeNav.locator('.navIcon svg').count(),1);
  assert.equal(await admin.locator('#profileRole button').innerText(),'Save role');
  assert.equal(await admin.locator('#profileRole input[name=name]').inputValue(),'Kortredaktør');
  assert.equal(await admin.evaluate(()=>window.profileDraftNode===document.querySelector('#profileRole input[name=name]')),true,'Language changes preserve the form and unsaved draft');
  assert.equal(await admin.locator('#profilePermissions input:checked').count(),9);
  assert.match(await admin.locator('#profilePermissions').innerText(),/View recent activity/);
  assert.match(await admin.evaluate(()=>ProfileBackupUI.html()),/Download account backup/);
  await admin.locator('#profileRole button').click();await admin.waitForFunction(()=>[...(document.querySelector('#profileRole [name="entityId"]')?.options||[])].some(o=>o.text==='Kortredaktør'));
  const role=await admin.locator('#profileRole [name="entityId"] option').filter({hasText:'Kortredaktør'}).getAttribute('value');
  await admin.locator('#profileUser input[name=name]').fill('Fiktiv redaktør');await admin.locator('#profileUser input[name=password]').fill('Fiktiv-password-456');await admin.locator(`#profileRoles input[value="${role}"]`).check();
  await admin.locator('#navigationLanguage').selectOption('da');
  assert.equal(await heading.innerText(),'Indstillinger');
  assert.equal(await homeNav.getAttribute('title'),'Forside');
  assert.equal(await homeNav.locator('.sidebarNavLabel').innerText(),'Forside');
  assert.equal(await homeNav.locator('.navIcon').innerHTML(),homeIcon);
  assert.equal(await admin.locator('#profileUser input[name=password]').inputValue(),'Fiktiv-password-456');
  assert.equal(await admin.locator('#profileUser input[name=name]').inputValue(),'Fiktiv redaktør');
  assert.equal(await admin.locator(`#profileRoles input[value="${role}"]`).isChecked(),true);
  await admin.locator('#profileUser > button.primary').click();
  await admin.waitForFunction(()=>[...(document.querySelector('#profileUser select')?.options||[])].some(o=>o.text==='Fiktiv redaktør'));
  await admin.waitForFunction(()=>PresenceUI.rows?.size>0);
  const editor=await newPage(390);await login(editor,'Fiktiv redaktør','Fiktiv-password-456');await assertNoPersonalGuide(editor);assert.equal(await editor.locator('#nav [data-profile=admin]').count(),0);
  assert.ok((await editor.locator('.profileWelcome').innerText()).includes('Velkommen, Fiktiv redaktør'));
  assert.equal(await editor.locator('#backupReminder').count(),0);
  assert.equal(await editor.locator('.dashboardCoverage [role="progressbar"]').count(),1,'Restricted profiles see compact coverage');assert.equal(await editor.locator('.reportOverview').count(),0);assert.deepEqual(await editor.evaluate(()=>state.loans),[],'Home presentation must not grant raw loan access');
  await editor.locator('.mobileMenu').click();await editor.locator('[data-navigation="2:2"]').click();
  assert.equal(await editor.locator('[data-work=settings-tab][data-value=connections]').count(),0);
  assert.equal(await editor.locator('[data-work=settings-tab][data-value=users]').count(),0);
  assert.equal(await editor.locator('#settings-connections').count(),0);assert.equal(await editor.locator('#profilePermissions').count(),0);
  // The actual mobile settings view shows the authorized projection only.
  await editor.locator('[data-work=settings-tab][data-value=usage]').click();
  assert.equal(await editor.locator('#usagePresenceResult').count(),0);
  await editor.locator('[data-presence-history]').click();
  await editor.locator('#usagePresenceResult > .presenceNames:not(.presenceTimeline)').getByText('Fiktiv admin',{exact:true}).waitFor();
  await editor.keyboard.press('Escape');
  await editor.locator('dialog').waitFor({state:'hidden'});
  assert.equal(await editor.locator('#usageStatsResult, header #profilePresence').count(),0);
  assert.equal(await editor.evaluate(()=>document.documentElement.scrollWidth<=innerWidth),true);
  await admin.setViewportSize({width:320,height:844});
  await admin.evaluate(()=>PresenceUI.poll());
  const notice=admin.locator('.presenceNotice').filter({hasText:'Fiktiv redaktør'});
  await notice.waitFor();
  assert.match(await notice.innerText(),/Loggede på LTM/);
  assert.equal(await notice.locator('strong').innerText(),'Fiktiv redaktør');
  assert.equal(await notice.locator('[role=status] span').innerText(),'Loggede på LTM');
  assert.equal(await notice.getAttribute('data-kind'),'signin');
  assert.match(await notice.locator('.presenceCountdown').innerText(),/^(?:10|[1-9]) s$/);
  await admin.locator('#saveState [data-presence-online]').waitFor();
  const bounds=await notice.boundingBox();
  assert.ok(bounds.x>=0&&bounds.x+bounds.width<=320);
  await admin.evaluate(()=>PresenceUI.poll());
  assert.equal(await notice.count(),1,'Identical online snapshots do not repeat notices');
  await notice.getByRole('button',{name:'Luk aktivitetsbesked'}).click();
  assert.equal(await notice.count(),0);
  await admin.reload();await ready(admin);
  await admin.waitForFunction(()=>PresenceUI.history.some(e=>e.name==='Fiktiv redaktør'&&e.key==='Loggede på LTM'));
  assert.equal(await admin.locator('.presenceNotice').count(),0,'Seeded history must not reopen toasts after reload');
  // The actual logout button and immediate login survive in the Settings history.
  await editor.locator('.mobileMenu').click();
  await editor.locator('[data-action=logout]').click();
  await editor.locator('#loginName').waitFor();
  await login(editor,'Fiktiv redaktør','Fiktiv-password-456');
  await admin.evaluate(()=>PresenceUI.poll());
  await admin.waitForFunction(()=>PresenceUI.history.some(e=>e.name==='Fiktiv redaktør'&&e.key==='Loggede af en LTM-session'));
  // Navigating away and back reuses the cookie. Only the observer receives the
  // explicit, correctly labelled session notice, and genuine login stays separate.
  await editor.evaluate(()=>PresenceUI.pulse());
  await editor.route(fixture.origin+'/presence-away',route=>route.fulfill({contentType:'text/html',body:'<!doctype html><title>Fictional page outside LTM</title>'}));
  await editor.goto(fixture.origin+'/presence-away');
  const leftToast=admin.locator('.presenceNotice').filter({hasText:'Fiktiv redaktør'}).filter({hasText:'Forlod LTM'});
  await leftToast.waitFor({timeout:26000});
  assert.match(await leftToast.locator('.presenceCountdown').innerText(),/^(?:10|[1-9]) s$/);
  await editor.goto(fixture.origin);await ready(editor);
  const returnToast=admin.locator('.presenceNotice').filter({hasText:'Fiktiv redaktør'}).filter({hasText:'Tilbage i LTM'});
  await returnToast.waitFor();
  assert.equal(await returnToast.getAttribute('data-kind'),'signin');
  await admin.evaluate(()=>PresenceUI.poll());
  assert.equal(await returnToast.count(),1);

  await admin.locator('.mobileMenu').click();
  await admin.locator('[data-navigation="2:2"]').click();
  await admin.locator('[data-work=settings-tab][data-value=usage]').click();
  await admin.locator('[data-presence-history]').click();
  const timeline=admin.locator('#usagePresenceResult .presenceTimeline');
  assert.match(await timeline.innerText(),/Fiktiv redaktør · Loggede af en LTM-session/);
  assert.match(await timeline.innerText(),/Fiktiv redaktør · Tilbage i LTM/);
  await admin.waitForFunction(()=>{
    const list=document.querySelector('#usagePresenceResult .presenceTimeline');
    const [first,second]=list?.children||[];
    return first&&second&&second.getBoundingClientRect().top-first.getBoundingClientRect().bottom>=3;
  },null,{timeout:5000}); // Wait for live updates and measure actual space in both engines.
  await admin.keyboard.press('Escape');
  await admin.locator('dialog').waitFor({state:'hidden'});
  await admin.setViewportSize({width:1440,height:900});
  // Open two real forms from the same observed card, then autosave different
  // fields. Production state, HTTP authorization and SQLite are all used.
  for(const p of [admin,editor]){if(p.viewportSize().width<800)await p.locator('.mobileMenu').click();await p.locator('[data-navigation="1:0"]').click();await p.locator(`[data-action=detail][data-id="${fixture.card}"]`).first().click();await p.locator(`[data-action=edit-card][data-id="${fixture.card}"]`).first().click();}
  await admin.locator('#cardForm input[name=name]').fill('Fiktiv rettelse A');await admin.waitForFunction(()=>state.cards[0].name==='Fiktiv rettelse A'&&SaveStatus.kind==='saved');
  await editor.locator('#cardForm select[name=kind]').selectOption('By');await editor.waitForFunction(()=>state.cards[0].kind==='By'&&SaveStatus.kind==='saved');
  assert.equal(await editor.evaluate(()=>state.cards[0].name),'Fiktiv rettelse A');assert.equal(await editor.evaluate(()=>state.profile.conflicts),0);
  // The editor's still-open form retains its honest observed base, rather
  // than silently adopting an external name that has not been shown there.
  await editor.locator('#cardForm input[name=name]').fill('Fiktiv rettelse B');await editor.waitForFunction(()=>state.cards[0].name==='Fiktiv rettelse B'&&SaveStatus.kind==='saved');
  assert.equal(await editor.evaluate(()=>state.profile.conflicts),1);
  await editor.locator('#cardForm [data-action=close]').click();await editor.locator('.mobileMenu').click();await editor.locator('#nav [data-navigation="0:0"]').click();await editor.locator('[data-profile=conflicts]').click();
  await editor.locator('.profileConflict').waitFor();assert.ok((await editor.locator('.profileConflict').innerText()).includes('Fiktiv rettelse A'));assert.ok((await editor.locator('.profileConflict').innerText()).includes('Fiktiv rettelse B'));
  assert.ok(await editor.evaluate(()=>document.documentElement.scrollWidth<=innerWidth+1));
  await editor.screenshot({path:process.env.LTM_PROFILE_SCREENSHOT||'/tmp/ltm-profiles-app-mobile.png',fullPage:true});
  await editor.locator('[data-profile=resolve][data-choice=saved]').click();await editor.waitForFunction(()=>!document.querySelector('.profileConflict'));
  assert.equal(await editor.evaluate(()=>state.cards[0].name),'Fiktiv rettelse A');
  assert.equal(await editor.evaluate(()=>state.profile.conflicts),0);assert.equal(await editor.locator('#profileConflictNotice button').count(),0,'Conflict reminder clears immediately without a reload');
  await admin.locator('#cardForm input[name=name]').fill('Fiktiv rettelse C');await admin.waitForFunction(()=>state.cards[0].name==='Fiktiv rettelse C'&&SaveStatus.kind==='saved');
  await editor.evaluate(()=>mutate('card.save',{...state.cards[0],name:'Fiktiv rettelse D'},{close:false}));
  await editor.evaluate(()=>ProfilesUI.conflicts());await editor.locator('[data-profile=acknowledge]').click();await editor.waitForFunction(()=>!document.querySelector('.profileConflict'));
  assert.equal(await editor.locator('#profileConflictNotice button').count(),0,'Acknowledgement also clears the reminder immediately');
  await editor.locator('.dialogClose').click();
  // A real conflicting street-list field must be shown as ordinary labelled
  // values, never as the JSON representation used by the old review screen.
  await admin.locator('#cardForm [data-action=close]').click();
  await admin.evaluate(async id=>{await mutate('card.save',{...card(id),temporary:false,addresses:[{road:'Fiktiv udgangsvej',numbers:'1-19',count:5,type:'Hus'}]},{close:false});},fixture.card);
  for(const p of [admin,editor]){await p.evaluate(()=>refresh());await p.evaluate(id=>editCard(id),fixture.card);}
  await admin.locator('#cardForm [data-field=road]').fill('Fiktiv tidligere vej');
  await admin.waitForFunction(()=>state.cards[0].addresses[0].road==='Fiktiv tidligere vej'&&SaveStatus.kind==='saved');
  await editor.locator('#cardForm [data-field=road]').fill('Fiktiv senere vej');
  await editor.waitForFunction(()=>state.profile.conflicts===1&&SaveStatus.kind==='saved');
  await editor.locator('#cardForm [data-action=close]').click();
  await editor.evaluate(()=>ProfilesUI.conflicts());
  assert.equal(await editor.locator('.profileConflict pre').count(),0);
  assert.ok((await editor.locator('.profileReviewValues').first().innerText()).includes('Vejnavn'));
  assert.ok((await editor.locator('.profileAlternatives').innerText()).includes('Fiktiv tidligere vej'));
  assert.ok((await editor.locator('.profileAlternatives').innerText()).includes('Fiktiv senere vej'));
  assert.ok(!(await editor.locator('.profileConflict').innerText()).includes('"road"'));
  assert.ok(await editor.evaluate(()=>document.documentElement.scrollWidth<=innerWidth+1));
  await editor.evaluate(()=>{I18n.set('en');Navigation.localize();});
  assert.match(await editor.locator('.profileReviewIntro').innerText(),/Review changes/);assert.match(await editor.locator('.profileConflict h3').innerText(),/Card F101/);assert.match(await editor.locator('.profileConflictHeading p').innerText(),/Road list/);
  assert.match(await editor.locator('.profileReviewValues').first().innerText(),/Road name/);
  assert.match(await editor.locator('.profileAlternatives').innerText(),/Fiktiv tidligere vej/);
  assert.equal(await editor.locator('[data-profile=resolve][data-choice=saved]').getAttribute('aria-label'),'Use earlier change');
  await editor.screenshot({path:'/tmp/ltm-profile-fields-english-mobile.png',fullPage:true});
  await editor.evaluate(()=>{I18n.set('da');Navigation.localize();});
  await editor.screenshot({path:'/tmp/ltm-profile-fields-mobile.png',fullPage:true});
  await editor.locator('[data-profile=resolve][data-choice=saved]').click();
  await editor.waitForFunction(()=>state.profile.conflicts===0);
  assert.equal(await editor.evaluate(()=>state.cards[0].addresses[0].road),'Fiktiv tidligere vej');
  await editor.locator('.dialogClose').click();
  let releaseOld,oldStarted,delayState=true;const oldReady=new Promise(r=>oldStarted=r),oldRelease=new Promise(r=>releaseOld=r);
  await editor.route('**/api/state',async route=>{if(delayState){delayState=false;const response=await route.fetch();oldStarted();await oldRelease;await route.fulfill({response});}else await route.continue();});
  await editor.evaluate(()=>{window.oldProfileRead=refresh().then(()=>false,()=>true);});await oldReady;
  await admin.locator('#cardForm [data-action=close]').click();await openUsers(admin);
  await admin.locator('#profileRole [name="entityId"]').selectOption(role);await admin.locator('#profilePermissions input[value="cards.edit"]').uncheck();await admin.locator('#profilePermissions input[value="backup.notify"]').check();await admin.locator('#profileRole button').click();
  await admin.waitForFunction(()=>document.querySelector('#profileRole [name="entityId"]')?.value==='');
  await editor.evaluate(()=>ProfilesUI.poll());
  await editor.waitForFunction(()=>!state.profile.permissions.includes('cards.edit'));releaseOld();assert.equal(await editor.evaluate(()=>window.oldProfileRead),true,'A delayed old authorization response must not replace newer access');
  await editor.locator('#backupReminder').waitFor();assert.equal(await editor.locator('#backupReminder [data-action=backup]').count(),0,'Backup notification does not grant export access');
  await editor.locator('.mobileMenu').click();await editor.locator('#nav [data-navigation="1:0"]').click();await editor.locator(`[data-action=detail][data-id="${fixture.card}"]`).first().click();
  assert.equal(await editor.locator('[data-action=edit-card]').isDisabled(),true);await editor.locator('.dialogClose').click();
  let dropped=false;
  await editor.route('**/api/mutate',async route=>{if(!dropped&&route.request().postDataJSON().action==='note.save'){dropped=true;await route.fetch();await route.abort('failed');}else await route.continue();});
  await editor.evaluate(async()=>{try{await mutate('note.save',{text:'Fiktiv afbrudt kvittering'});}catch{}});
  assert.equal(await editor.evaluate(()=>WriteGuard.uncertain),true);
  await editor.evaluate(async()=>{try{await mutate('note.save',{text:'Må ikke sendes igen'});}catch{}});
  await editor.locator('[data-work=refresh]').click();
  await editor.waitForFunction(()=>!WriteGuard.uncertain);
  assert.equal(await editor.evaluate(()=>state.notes.filter(n=>n.text==='Fiktiv afbrudt kvittering').length),1);
  assert.equal(await editor.evaluate(()=>state.notes.some(n=>n.text==='Må ikke sendes igen')),false);
  await assertNoPersonalGuide(editor);
  await editor.locator('.mobileMenu').click();await editor.locator('[data-action=logout]').click();await editor.locator('#loginName').waitFor();
  await admin.locator('[data-navigation="2:2"]').click();if(await admin.locator('.settingsAdvanced:not([open])').count())await admin.locator('.settingsAdvanced>summary').click();await admin.locator('[data-work=settings-tab][data-value=connections]').click();
  await admin.locator('#driveConnectionSettings').waitFor();
  assert.equal(await admin.locator('#driveConnection').count(),0);
  assert.equal(await admin.locator('[data-profile=activate]').count(),0);assert.equal(await admin.locator('#profileUser').isVisible(),false);
  if(await admin.locator('.settingsAdvanced:not([open])').count())await admin.locator('.settingsAdvanced>summary').click();await admin.locator('[data-work=settings-tab][data-value=data]').click();
  await admin.setViewportSize({width:390,height:900});
  await admin.waitForFunction(()=>document.querySelector('aside').getBoundingClientRect().right<=1);
  await admin.locator('#runtimePanel').waitFor();
  assert.ok((await admin.locator('#runtimePanel').innerText()).includes('sensor.ltm_beta_drift'));
  assert.ok(await admin.evaluate(()=>document.documentElement.scrollWidth<=innerWidth+1));
  await admin.locator('#runtimePanel').scrollIntoViewIfNeeded();
  await admin.screenshot({path:'/tmp/ltm-runtime-mobile.png'});
  await admin.locator('[data-work=runtime-test]').click();
  await admin.locator('#runtimeTestResult').filter({hasText:'Prøvehændelsen er sendt'}).waitFor();
  await admin.locator('[data-work=runtime-test]').click();
  await admin.locator('#runtimeTestResult').filter({hasText:'Vent et minut'}).waitFor();
  await admin.setViewportSize({width:1440,height:900});
  if(await admin.locator('.settingsAdvanced:not([open])').count())await admin.locator('.settingsAdvanced>summary').click();await admin.locator('[data-work=settings-tab][data-value=import]').click();
  await admin.locator('[data-setup=ib-open]').click();
  const templateReady=admin.waitForEvent('download');await admin.locator('[data-setup=ib-template][data-format=xlsx]').click();
  assert.equal((await templateReady).suggestedFilename(),'IB-import-skabelon.xlsx');
  // Complete an older HTTP preview while the next XLSX File is still read.
  // The old callback must leave the new input node and its File alive.
  let releaseIB,startedIB;const ibStarted=new Promise(r=>startedIB=r),ibReleased=new Promise(r=>releaseIB=r);let delayIB=true;
  const ibRoute=async route=>{if(delayIB&&route.request().postDataJSON()?.action==='setup.ib.preview'){delayIB=false;const response=await route.fetch();startedIB();await ibReleased;await route.fulfill({response});}else await route.continue();};
  await admin.route('**/api/mutate',ibRoute);
  await admin.evaluate(()=>{window.ibPreviewOriginal=SetupUI.previewIB;window.ibFinished=0;SetupUI.previewIB=async function(){try{return await window.ibPreviewOriginal.call(this);}finally{window.ibFinished++;}};});
  async function mapColumns(kind,fields){if(kind==='ib'){await admin.locator('[data-column-change=sheet]').waitFor();await admin.locator('[data-column-change=sheet]').selectOption('IB');}await admin.locator('[data-column-change=field]').first().waitFor();for(let i=0;i<fields.length;i++)await admin.locator(`[data-column-index="${i}"]`).selectOption(fields[i]);await admin.locator('[data-column-preview]').click();}
  await admin.locator('#setupIBFile').setInputFiles(fixture.ib_file);await mapColumns('ib',['card','road','number']);await ibStarted;
  await admin.evaluate(()=>{window.ibArrayBufferOriginal=File.prototype.arrayBuffer;window.ibFileNode=document.querySelector('#setupIBFile');File.prototype.arrayBuffer=function(){const result=window.ibArrayBufferOriginal.call(this);return new Promise(resolve=>{window.ibNextFile=async()=>resolve(await result);});};});
  await admin.locator('#setupIBFile').setInputFiles({name:'fiktiv-ny.xlsx',mimeType:'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',buffer:require('node:fs').readFileSync(fixture.ib_file)});
  await admin.waitForFunction(()=>typeof window.ibNextFile==='function');releaseIB();await admin.waitForFunction(()=>window.ibFinished===1);
  assert.equal(await admin.evaluate(()=>window.ibFileNode.isConnected),true,'Old completion cannot replace the newly selected File owner');
  await admin.evaluate(()=>{File.prototype.arrayBuffer=window.ibArrayBufferOriginal;window.ibNextFile();});
  await mapColumns('ib',['card','road','number']);await admin.locator('.setupIBRows').waitFor();
  assert.equal(await admin.evaluate(()=>SetupUI.ibName),'fiktiv-ny.xlsx');
  await admin.evaluate(()=>{SetupUI.previewIB=window.ibPreviewOriginal;});await admin.unroute('**/api/mutate',ibRoute);
  assert.ok((await admin.locator('.setupIBRows').innerText()).includes('Postnummer mangler'));
  assert.ok((await admin.locator('.setupIBRows').innerText()).includes('Manuel IB-linje'));
  await admin.setViewportSize({width:390,height:900});
  await admin.waitForFunction(()=>document.querySelector('aside').getBoundingClientRect().right<=1);
  assert.ok(await admin.evaluate(()=>document.documentElement.scrollWidth<=innerWidth+1));
  await admin.screenshot({path:'/tmp/ltm-ib-import-mobile.png',fullPage:true});
  await admin.locator('#setupIBConfirm').fill('IMPORTÉR IB');await admin.locator('[data-setup=ib-apply]').click();
  await admin.locator('#setupError').filter({hasText:'Gennemgå og bekræft'}).waitFor();assert.equal(await admin.evaluate(()=>state.ib.length),0);
  await admin.locator('#setupIBWarnings').check();await admin.locator('[data-setup=ib-apply]').click();
  await admin.waitForFunction(()=>state.ib.length===1&&!SetupUI.ib);
  assert.ok(await admin.evaluate(()=>backHTML(card(state.ib[0].card_id)).includes('Fiktiv Excelvej')));
  assert.ok(await admin.evaluate(()=>state.ib[0].missing_fields.includes('postcode')));
  await admin.evaluate(()=>{page='Adresser';addressTab='IB';render();});
  await admin.locator('.badge').filter({hasText:'Postnummer mangler'}).waitFor();
  await admin.locator('[data-action=ib][data-id]').click();
  await admin.locator('#ibForm input[name=postcode]').fill('9999');
  await admin.locator('#ibForm button:not([type=button])').click();
  await admin.waitForFunction(()=>state.ib[0].postcode==='9999'&&state.ib[0].missing_fields.length===0&&SaveStatus.kind==='saved');
  assert.equal(await admin.locator('.badge').filter({hasText:'Postnummer mangler'}).count(),0);
  await admin.setViewportSize({width:1440,height:900});
  await admin.locator('[data-navigation="2:2"]').click();
  if(await admin.locator('.settingsAdvanced:not([open])').count())await admin.locator('.settingsAdvanced>summary').click();await admin.locator('[data-work=settings-tab][data-value=import]').click();
  await admin.locator('[data-card-import=open]').click();
  const cardTemplate=admin.waitForEvent('download');await admin.locator('[data-card-import=xlsx]').click();
  assert.equal((await cardTemplate).suggestedFilename(),'LTM-kort-import-skabelon.xlsx');
  await admin.locator('#cardImportFile').setInputFiles({name:'fiktive-intervaller.csv',mimeType:'text/csv',buffer:Buffer.from('kortnummer;vejnavn;husnummer\nF107;Fiktiv intervalvej;1–19\nF108;;')});
  await mapColumns('card',['card','road','number']);await admin.locator('#cardImportPreview h3').waitFor();
  assert.ok((await admin.locator('#cardImportPreview').innerText()).includes('Besøgstal mangler på 2 kort'));
  assert.ok((await admin.locator('#cardImportPreview').innerText()).includes('1 manuelle vejlinjer'));
  await admin.locator('#cardImportConfirm').fill('IMPORTÉR KORT');await admin.locator('[data-card-import=apply]').click();
  await admin.waitForFunction(()=>state.cards.some(c=>c.number==='F107')&&!document.querySelector('#dialog').open);
  const interval=await admin.evaluate(()=>state.cards.find(c=>c.number==='F107').id);
  await admin.evaluate(id=>{page='Distrikter';render();editCard(id);},interval);
  assert.equal(await admin.locator('#cardForm .addressRow input[data-field=count]').inputValue(),'');
  assert.ok(await admin.evaluate(id=>frontHTML(card(id)).includes('ikke angivet'),interval));
  await admin.locator('#cardForm [data-action=close]').click();
  await admin.evaluate(id=>mutate('completion.record',{card_id:id,date:state.today},{close:false}),interval);
  assert.equal(await admin.evaluate(id=>state.completions.find(e=>e.card_id===id).visits_unknown,interval),true);
  await admin.setViewportSize({width:390,height:900});
  await admin.waitForFunction(()=>document.querySelector('aside').getBoundingClientRect().right<=1);
  await admin.evaluate(()=>{page='Distrikter';render();});
  assert.ok(await admin.evaluate(()=>document.documentElement.scrollWidth<=innerWidth+1));
  await admin.screenshot({path:'/tmp/ltm-manual-cards-mobile.png',fullPage:true});
  await admin.setViewportSize({width:1440,height:900});
  await admin.evaluate(id=>editCard(id),interval);
  await admin.locator('#cardForm .addressRow input[data-field=count]').fill('8');
  await admin.waitForFunction(id=>card(id).addresses[0].count===8&&SaveStatus.kind==='saved',interval);
  assert.equal(await admin.evaluate(id=>!!card(id).addresses[0].count_unknown,interval),false);
  assert.equal(await admin.evaluate(id=>state.completions.find(e=>e.card_id===id).visits_unknown,interval),true,'Filling the current count cannot rewrite historical unknown counts');
  await admin.locator('#cardForm [data-action=close]').click();
  await admin.locator('[data-navigation="2:2"]').click();
  await admin.evaluate(()=>{page='Forkyndere';render();});
  await admin.locator('[data-publisher-import=open]').click();
  const publisherTemplate=admin.waitForEvent('download');await admin.locator('[data-publisher-import=xlsx]').click();
  assert.equal((await publisherTemplate).suggestedFilename(),'Forkynder-import-skabelon.xlsx');
  await admin.locator('#publisherImportFile').setInputFiles(fixture.publisher_file);
  await admin.locator('#publisherImportPreview h3').filter({hasText:'2 nye'}).waitFor();
  assert.equal(await admin.evaluate(()=>state.publishers.length),0,'Reading a list does not create publishers');
  await admin.locator('#publisherImportConfirm').fill('IMPORTÉR GRUPPER');await admin.locator('[data-publisher-import=apply]').click();
  await admin.waitForFunction(()=>state.publishers.length===2&&!document.querySelector('#dialog').open);
  assert.equal(await admin.evaluate(()=>state.publishers.find(p=>p.name==='Fiktiv Gruppe A').group_role),'overseer');
  assert.equal((await admin.locator('[data-publisher-total]').innerText()).trim(),'2','Total counts all imported fictional publishers');
  assert.equal((await admin.locator('[data-publisher-visible]').innerText()).trim(),'2','All-view count includes both groups');
  assert.equal(await admin.locator('.publisherGroup').count(),2,'All-view groups are separated');
  await admin.locator('#publisherGroupFilter').selectOption('group:gruppe 01');
  assert.equal((await admin.locator('[data-publisher-total]').innerText()).trim(),'2');
  assert.equal((await admin.locator('[data-publisher-visible]').innerText()).trim(),'1');
  assert.equal(await admin.locator('.publisherGroup').count(),1);
  assert.ok((await admin.locator('#app').innerText()).includes('Pioner'));
  const person=await admin.evaluate(()=>state.publishers.find(p=>p.name==='Fiktiv Gruppe A').id);
  await admin.locator('[data-action=publisher][data-id="'+person+'"]').click();
  await admin.locator('#publisherForm input[name=group]').fill('Gruppe 02');
  await admin.locator('#publisherForm input[name=pioneer]').uncheck();
  await admin.locator('#publisherForm button:not([type=button])').click();
  await admin.waitForFunction(id=>state.publishers.find(p=>p.id===id).group==='Gruppe 02'&&!document.querySelector('#dialog').open,person);
  assert.equal(await admin.evaluate(id=>state.publishers.find(p=>p.id===id).pioneer,person),false);
  await admin.locator('#publisherGroupFilter').selectOption('group:gruppe 02');
  assert.equal((await admin.locator('[data-publisher-total]').innerText()).trim(),'2','Moving to another group keeps the total');
  assert.equal((await admin.locator('[data-publisher-visible]').innerText()).trim(),'1','Moving to another group updates the filtered count');
  for(const width of [390,768,1440]){
   await admin.setViewportSize({width,height:900});
   assert.ok(await admin.evaluate(()=>document.documentElement.scrollWidth<=innerWidth+1),'Publisher groups must not cause horizontal overflow at '+width+'px');
   assert.equal(await admin.locator('.publisherGroup').count(),1,'Group remains visible at '+width+'px');
  }
  assert.equal(await admin.locator('#app [data-action=publisher-profile]').filter({hasText:'Fiktiv Gruppe B'}).count(),0);
  // End-to-end deletion uses only fictional publishers and requires an explicit second click.
  await admin.locator('#publisherGroupFilter').selectOption('');
  const removable=await admin.evaluate(()=>state.publishers.find(p=>p.name==='Fiktiv Gruppe B').id);
  const deleteButton=admin.locator('[data-action=delete][data-module=publishers][data-id="'+removable+'"]');
  await deleteButton.click();
  assert.ok((await admin.locator('#dialog').innerText()).includes('Slet forkynder?'));
  assert.ok((await admin.locator('#dialog').innerText()).includes('Fiktiv Gruppe B'));
  await admin.locator('#dialog [data-action=close]').last().click();
  assert.equal(await admin.evaluate(()=>state.publishers.length),2,'Cancelling must not delete anything');
  await deleteButton.click();
  await admin.locator('#dialog [data-action=confirm-delete][data-module=publishers]').click();
  await admin.waitForFunction(()=>state.publishers.length===1&&!document.querySelector('#dialog').open);
  assert.equal((await admin.locator('[data-publisher-total]').innerText()).trim(),'1','Confirmed deletion updates totals');
  assert.ok(await admin.evaluate(()=>state.recovery.some(entry=>entry.label==='Fiktiv Gruppe B')),'Deleted publisher is recoverable');
  await admin.locator('#publisherGroupFilter').selectOption('group:gruppe 02');
  await admin.setViewportSize({width:390,height:900});
  await admin.waitForFunction(()=>document.querySelector('aside').getBoundingClientRect().right<=1);
  assert.ok(await admin.evaluate(()=>document.documentElement.scrollWidth<=innerWidth+1));
  await admin.screenshot({path:'/tmp/ltm-publisher-groups-mobile.png',fullPage:true});
  await admin.setViewportSize({width:1440,height:900});
  await admin.locator('[data-navigation="2:2"]').click();
  if(await admin.locator('.settingsAdvanced:not([open])').count())await admin.locator('.settingsAdvanced>summary').click();await admin.locator('[data-work=settings-tab][data-value=data]').click();
  const downloadReady=admin.waitForEvent('download');await admin.locator('[data-profile=account-backup]').click();const accountDownload=await downloadReady,backupPath=await accountDownload.path();
  const accountBackup=JSON.parse(require('node:fs').readFileSync(backupPath,'utf8'));assert.equal(accountBackup.format,'ltm-account-backup');assert.equal(Object.keys(accountBackup.accounts.users).length,2);
  await admin.locator('.profileAccountBackup summary').filter({hasText:'Gendan konti og roller fra fil'}).click();
  await admin.locator('#profileAccountPreview input[name=backup]').setInputFiles(backupPath);await admin.locator('#profileAccountPreview input[name=password]').fill('Fiktiv-password-123');await admin.locator('#profileAccountPreview button').click();
  await admin.locator('#profileAccountApply').waitFor();await admin.locator('#profileAccountApply input[name=confirmation]').fill('GENDAN KONTI');await admin.locator('#profileAccountApply button').click();await admin.locator('#loginName').waitFor();
  assert.equal(await login(admin,'Fiktiv admin','Fiktiv-password-123'),false,'Restored introduction remains completed');
  await assertNoPersonalGuide(admin);
  // Real authenticated desktop/mobile flow with independent accounts. No
  // invented live data, remote origins or manually refreshed task counts.
  const mobileTasks=await newPage(390);
  await login(mobileTasks,'Fiktiv redaktør','Fiktiv-password-456');
  await assertNoPersonalGuide(mobileTasks);
  assert.equal(await admin.locator('.welcomeTasksNotice').count(),0);
  assert.equal(await mobileTasks.locator('.welcomeTasksNotice').count(),0);
  const mobileUser=await admin.evaluate(()=>state.task_users.find(u=>u.name==='Fiktiv redaktør')?.id);
  assert.ok(mobileUser,'The fictional editor must exist in the restored account directory');
  await admin.evaluate(async ({owner,cardId})=>{
    await mutate('note.save',{card_id:cardId,text:'Fiktiv mobilopgave',assignee_id:owner,assignee_before:null},{close:false});
    await mutate('note.save',{card_id:cardId,text:'Fiktiv administrationsopgave',assignee_id:state.profile.user.id,assignee_before:null},{close:false});
    await mutate('note.save',{card_id:cardId,text:'Fiktiv opgave uden ejer'},{close:false});
  },{owner:mobileUser,cardId:fixture.card});
  await admin.waitForFunction(()=>document.querySelector('.welcomeTasksNotice')?.textContent.includes('1 åben opgave'));
  assert.ok((await admin.locator('.welcomeTasksNotice').innerText()).includes('1 åben opgave'),
    'Desktop counts only the admin-owned task, not the mobile user or unassigned task');
  assert.ok((await admin.locator('.welcomeTasksNotice').boundingBox()).width>100);
  await admin.locator('[data-work="my-tasks"]').click();
  await admin.waitForFunction(()=>page==='Opgaver'&&Workspace.taskOwnerFilter==='mine'&&Workspace.taskFilter==='open');
  assert.deepEqual(await admin.evaluate(()=>[page,Workspace.taskOwnerFilter,Workspace.taskFilter,Workspace.taskQuery]),
    ['Opgaver','mine','open',''],'Desktop link selects only current open tasks');
  assert.ok((await admin.locator('#app').innerText()).includes('Fiktiv administrationsopgave'));
  assert.ok(!(await admin.locator('#app').innerText()).includes('Fiktiv mobilopgave'));
  await admin.evaluate(()=>{page='Forside';render();});

  // The editor's already-open homepage receives the new count through its
  // existing authenticated heartbeat, without a manual reload or navigation.
  await mobileTasks.waitForFunction(()=>!ProfilesUI.polling);
  await mobileTasks.evaluate(()=>ProfilesUI.poll());
  await mobileTasks.locator('.welcomeTasksNotice').waitFor();
  assert.ok((await mobileTasks.locator('.welcomeTasksNotice').innerText()).includes('1 åben opgave'));
  assert.ok(await mobileTasks.evaluate(()=>document.documentElement.scrollWidth<=innerWidth+1),
    'The welcome shortcut must not overflow a phone viewport');
  await mobileTasks.screenshot({path:'/tmp/ltm-my-tasks-mobile.png',fullPage:true});
  await mobileTasks.evaluate(()=>{Workspace.taskFilter='done';Workspace.taskOwnerFilter='all';Workspace.taskQuery='irrelevant';});
  await mobileTasks.locator('[data-work="my-tasks"]').click();
  await mobileTasks.waitForFunction(()=>page==='Opgaver'&&Workspace.taskOwnerFilter==='mine'&&Workspace.taskFilter==='open');
  assert.deepEqual(await mobileTasks.evaluate(()=>[page,Workspace.taskOwnerFilter,Workspace.taskFilter,Workspace.taskQuery]),
    ['Opgaver','mine','open',''],'The button resets stale task filters and search');
  assert.ok((await mobileTasks.locator('#app').innerText()).includes('Fiktiv mobilopgave'));
  assert.ok(!(await mobileTasks.locator('#app').innerText()).includes('Fiktiv administrationsopgave'));
  assert.equal(await mobileTasks.locator('.taskRow').count(),1);
  await mobileTasks.locator('.taskRow [data-work="resolve"]').click();
  await mobileTasks.locator('[data-work-form=complete-task] button.primary').click();
  await mobileTasks.waitForFunction(()=>state.notes.find(n=>n.text==='Fiktiv mobilopgave')?.resolved===true);
  await mobileTasks.evaluate(()=>{page='Forside';render();});
  assert.equal(await mobileTasks.locator('.welcomeTasksNotice').count(),0,'Completed tasks vanish immediately without reload');

  await admin.evaluate(async()=>{
    // The editor just changed this record in another session. Refresh the
    // observed base before attempting an intentional reopen.
    await refresh();
    const id=state.notes.find(n=>n.text==='Fiktiv mobilopgave').id;
    await mutate('note.resolve',{id,resolved:false},{close:false});
  });
  await mobileTasks.waitForFunction(()=>!ProfilesUI.polling);
  await mobileTasks.evaluate(()=>ProfilesUI.poll());
  await mobileTasks.locator('.welcomeTasksNotice').waitFor();
  await mobileTasks.locator('#navigationLanguage').selectOption('en');
  await mobileTasks.evaluate(()=>render());
  assert.ok((await mobileTasks.locator('.welcomeTasksNotice').innerText()).includes('You are responsible for 1 open task'));
  await mobileTasks.locator('#navigationLanguage').selectOption('da');
  await mobileTasks.evaluate(()=>render());
  await admin.evaluate(async()=>{
    await refresh();
    const id=state.notes.find(n=>n.text==='Fiktiv mobilopgave').id;
    await mutate('note.resolve',{id,resolved:true},{close:false});
  });
  await mobileTasks.waitForFunction(()=>!ProfilesUI.polling);
  await mobileTasks.evaluate(()=>ProfilesUI.poll());
  assert.equal(await mobileTasks.locator('.welcomeTasksNotice').count(),0,
    'A colleague finishing the task clears the already-open home notice on the next heartbeat');
  await openUsers(admin);
  const roleForm=admin.locator('#profileRole');
  await roleForm.locator('[name="name"]').fill('Fiktiv udleveringsrolle');
  await roleForm.locator('[name="language"]').selectOption('en');
  await roleForm.locator('[name="desk_only"]').check();
  assert.equal(await admin.locator('#profilePermissions').isVisible(),false);
  await roleForm.locator('button').click();
  const deskRole=roleForm.locator('[name="entityId"] option').filter({hasText:'Fiktiv udleveringsrolle'});
  await deskRole.waitFor({state:'attached'});
  const deskRoleId=await deskRole.getAttribute('value');
  const accountForm=admin.locator('#profileUser');
  await accountForm.locator('[name="name"]').fill('Fiktiv udlevering');
  await accountForm.locator('[name="password"]').fill('Fiktiv-desk-456');
  await accountForm.locator(`#profileRoles input[value="${deskRoleId}"]`).check();
  await accountForm.locator('button[type=submit]').click();
  await accountForm.locator('[name="entityId"] option').filter({hasText:'Fiktiv udlevering'}).waitFor({state:'attached'});
  const desk=await newPage(1100);
  await login(desk,'Fiktiv udlevering','Fiktiv-desk-456');
  assert.deepEqual(await desk.locator('#nav [data-navigation]').evaluateAll(nodes=>nodes.map(node=>node.dataset.navigation)),['0:0','0:1','1:2']);
  assert.equal(await desk.locator('#navigationLanguage').count(),0);
  assert.equal(await desk.evaluate(()=>I18n.language()),'en');
  await desk.locator('#nav [data-navigation="0:1"]').click();
  assert.equal(await desk.locator('#app h1[data-ui-title]').innerText(),'Check-in and check-out');
  const deskNav=desk.locator('#nav [data-navigation="0:1"]');
  assert.equal(await deskNav.getAttribute('title'),'Check-in and check-out');
  assert.equal(await deskNav.locator('.sidebarNavLabel').innerText(),'Check-in and check-out');
  assert.equal(await deskNav.locator('.navIcon svg').count(),1);
  assert.equal(await desk.locator('.folderSummary').count(),0);
  await admin.locator('#nav [data-navigation="0:0"]').click();
  await admin.locator('[data-work="dashboard-goals"]').click();
  await admin.locator('#dashboardGoal-queue').fill('180');
  await admin.locator('#dashboardGoal-loan').fill('120');
  await admin.locator('[data-work-form="dashboard-goals"] button.primary').click();
  await admin.waitForFunction(()=>state.settings.dashboard_goal_days?.loan===120);
  assert.equal(await admin.locator('#app [data-work="dashboard-goal-task"]').count(),0,'The task button stays off the dashboard');
  await admin.locator('[data-work="dashboard-goals"]').click();
  await admin.locator('#dialog [data-work="dashboard-goal-task"][data-value="queue"]').click();
  const goalTask=admin.locator('form[data-work-form="note"]');
  assert.match(await goalTask.locator('[name="text"]').inputValue(),/ældste ledige kort/);
  await goalTask.locator('[name="assignee_id"]').selectOption({label:'Fiktiv redaktør'});
  await goalTask.locator('button.primary').click();
  await admin.waitForFunction(()=>state.notes.some(n=>n.text.includes('ældste ledige kort')&&n.assigned));
  assert.deepEqual(errors,[]);

  console.log('Normal app: profile activation, own settings tabs, hidden connections, backup notification rights, two sessions, merged autosaves, conflict choice/acknowledgement with immediate reminder update, changed access, unknown save result, account backup/confirmed restore, manual intervals/register import, unknown historical counts, later count editing, local Excel group import, group filtering/editing, login and mobile layout passed.');
 }catch(e){for(const context of browser?.contexts()||[])for(const p of context.pages()){console.error('Browser state:',await p.locator('body').innerText());await p.screenshot({path:'/tmp/ltm-profiles-failure-'+(await p.viewportSize()).width+'.png',fullPage:true});}throw e;}finally{if(browser)await browser.close();child.kill('SIGTERM');await new Promise(resolve=>child.once('exit',resolve));}
})().catch(e=>{console.error(e);process.exitCode=1;});
