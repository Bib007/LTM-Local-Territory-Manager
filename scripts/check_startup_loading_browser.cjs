'use strict';
// Use a disposable fixture and hold only its already-authorized responses.
const assert=require('node:assert/strict');
const path=require('node:path');
const {spawn}=require('node:child_process');
const {createInterface}=require('node:readline');
const {chromium,webkit}=require(process.env.PLAYWRIGHT_MODULE||'playwright');

(async()=>{
 const child=spawn(process.env.PYTHON||'python3',[path.join(__dirname,'fixtures/d01_settings_server.py')],{stdio:['ignore','pipe','inherit'],env:{...process.env,DISTRIKT_HOME_ASSISTANT:'1'}});
 let browser;
 try{
  const fixture=await new Promise((resolve,reject)=>{
   const reader=createInterface({input:child.stdout}),timer=setTimeout(()=>reject(Error('Fixture timed out')),15000);
   reader.once('line',line=>{clearTimeout(timer);resolve(JSON.parse(line));});
   child.once('exit',code=>{clearTimeout(timer);reject(Error('Fixture exited '+code));});
  });
  const engine=process.env.LTM_BROWSER_ENGINE==='webkit'?webkit:chromium;
  browser=await engine.launch(engine===chromium?{args:['--no-sandbox'],...(process.env.LTM_CHROME?{executablePath:process.env.LTM_CHROME}:{})}:undefined);
  const oldName='Fiktivt navn fra forrige session',name='Fiktiv menighed 01';
  const pageFor=async({language,width,reducedMotion,authenticated=true})=>{
   const context=await browser.newContext({viewport:{width,height:720},reducedMotion});
   if(authenticated)await context.addCookies([fixture.admin]);
   await context.addInitScript(({language,oldName})=>{
    localStorage.setItem('ltm-language',language);
    localStorage.setItem('ltm-appearance',language==='en'?'light':'dark');
    localStorage.setItem('ltm-congregation',oldName);
   },{language,oldName});
   const page=await context.newPage();
   await page.route('**/*',route=>{
    assert.equal(new URL(route.request().url()).origin,fixture.origin);
    return route.continue();
   });
   return page;
  };
  const anonymous=await pageFor({language:'en',width:320,reducedMotion:'reduce',authenticated:false});
  await anonymous.context().addInitScript(()=>localStorage.setItem('ltm-local-brand-v1',JSON.stringify({scope:'different-installation',name:'Fiktiv anden installation'})));
  await anonymous.goto(fixture.origin);
  assert.equal(await anonymous.locator('#loginForm').count(),1);
  assert.equal(await anonymous.locator('#initialDataLoading').count(),0);
  assert.doesNotMatch(await anonymous.locator('body').innerText(),/Fiktiv/);
  await anonymous.context().close();

  for(const [language,width,reducedMotion] of [['da',320,'reduce'],['en',1440,'no-preference']]){
   const page=await pageFor({language,width,reducedMotion});
   let allowState,allowJob;
   const stateGate=new Promise(resolve=>{allowState=resolve;});
   const jobGate=new Promise(resolve=>{allowJob=resolve;});
   await page.route('**/api/state',async route=>{
    await stateGate;
    const response=await route.fetch();
    assert.equal(response.ok(),true,'state must be authorized');
    const data=await response.json();
    data.settings.congregation=name;
    await route.fulfill({response,json:data});
   },{times:1});
   await page.route('**/api/geo/job',async route=>{await jobGate;await route.continue();},{times:1});
   await page.goto(fixture.origin);
   const screen=page.locator('#initialDataLoading');
   const congregation=screen.locator('#initialDataCongregation');
   const status=screen.getByRole('status');
   assert.equal(await status.innerText(),language==='da'?'Åbner dine lokale data…':'Opening your local data…');
   assert.equal(await congregation.isVisible(),false);
   assert.doesNotMatch(await page.locator('body').innerText(),/Fiktiv/);
   assert.equal(await screen.locator('img').evaluate(async img=>{await img.decode();return img.naturalWidth>0;}),true);
   assert.equal(await screen.locator('.initialDataSpinner').evaluate(el=>getComputedStyle(el).animationName),reducedMotion==='reduce'?'none':'initialDataSpin');
   assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth),true);
   allowState();
   await congregation.waitFor();
   assert.equal(await congregation.innerText(),name);
   assert.equal(await page.locator('#nav button').count(),0,'no premature controls');
   allowJob();
   await screen.waitFor({state:'detached'});
   await page.waitForFunction(()=>document.querySelector('#congregation')?.textContent==='FIKTIV MENIGHED 01');
   await page.context().clearCookies();
   await page.goto(fixture.origin);
   await page.locator('#loginForm').waitFor();
   assert.equal(await page.locator('#rememberLogin').count(),0);
   assert.equal(await page.locator('#initialDataCongregation').innerText(),name);
   assert.equal(await page.locator('.loginBrand img').evaluate(async img=>{await img.decode();return img.naturalWidth>0;}),true);
   if(width>=1440){
    const brand=await page.locator('.loginBrand').evaluate(n=>({
     logo:n.querySelector('img').getBoundingClientRect().width, line:n.clientWidth,
    }));
    assert.ok(brand.logo>=Math.min(416,brand.line*.62)-1,'desktop sign-in gives the logo more room beside the known name');
   }
   assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth),true);
   await page.locator('#loginLanguage').selectOption(language==='en'?'da':'en');
   assert.equal(await page.locator('#loginPassword').getAttribute('autocomplete'),'current-password');
   assert.equal(await page.locator('#loginForm button').innerText(),language==='en'?'Log ind':'Sign in');
   await page.locator('#loginName').fill('Fiktiv admin');
   await page.locator('#loginPassword').fill('Fiktiv-password-123');
   let releaseReload;
   const reloadGate=new Promise(resolve=>{releaseReload=resolve;});
   await page.route('**/api/state',async route=>{await reloadGate;await route.continue();},{times:1});
   await page.locator('#loginForm button').click();
   await page.locator('#initialDataLoading').waitFor();
   assert.equal(await page.locator('#initialDataCongregation').isVisible(),false,
    'the authorized server value is empty because the fixture only injected a name in the first state response');
   releaseReload();
   await page.waitForFunction(()=>typeof state!=='undefined'&&state&&document.querySelector('#nav')?.childElementCount>0);

   await page.context().close();
  }

  // Persist a rename through the real HA-mode named-profile server, not a
  // synthetic intercepted state. A clean browser must not receive it at login.
  const owner=await pageFor({language:'da',width:320,reducedMotion:'reduce'});
  await owner.goto(fixture.origin);
  await owner.waitForFunction(()=>document.querySelector('#nav')?.childElementCount>0);
  const renamed='Fiktiv <Omnavngivet> & menighed';
  await owner.evaluate(()=>{page='Indstillinger';Navigation.settingsSection='general';render();});
  await owner.locator('#settingsCongregation').fill(renamed);
  await owner.locator('#settingsForm button.primary').click();
  await owner.waitForFunction(name=>state.settings.congregation===name,renamed,{timeout:5000});
  const clean=await pageFor({language:'da',width:320,reducedMotion:'reduce',authenticated:false});
  assert.doesNotMatch(await (await clean.goto(fixture.origin)).text(),/Omnavngivet/);
  await clean.context().addCookies([fixture.admin]);
  await clean.route('**/app.js',route=>route.abort(),{times:1});
  await clean.route('**/theme.js',route=>route.abort(),{times:1});
  const html=await (await clean.goto(fixture.origin)).text();
  assert.match(html,/<p id="initialDataCongregation">Fiktiv &lt;Omnavngivet&gt; &amp; menighed<\/p>/);
  const nameNode=clean.locator('#initialDataCongregation');
  assert.equal(await nameNode.innerText(),renamed);
  const sideBySide=async page=>page.locator('.startupBrandLine').evaluate(element=>{
   const logo=element.querySelector('img').getBoundingClientRect(),line=element.getBoundingClientRect();
   const name=element.lastElementChild.getBoundingClientRect();
   return logo.left>=line.left&&logo.right<=name.left&&name.right<=line.right&&
    Math.abs((logo.top+logo.bottom-name.top-name.bottom)/2)<=1&&
    logo.width>=Math.min(360,line.width*.55)&&document.documentElement.scrollWidth<=innerWidth;
  });
  const brandStyle=()=>nameNode.evaluate(n=>{
   const style=getComputedStyle(n),logo=n.parentElement.querySelector('img');
   return {type:Number.parseFloat(style.fontSize),weight:Number(style.fontWeight),
    divider:Number.parseFloat(style.borderInlineStartWidth),logoWidth:logo.getBoundingClientRect().width,lineWidth:n.parentElement.clientWidth};
  });
  const assertBrandScale=async()=>{
   await clean.setViewportSize({width:320,height:720});
   assert.equal(await sideBySide(clean),true);
   const compact=await brandStyle();
   assert.ok(compact.type<22&&compact.weight===650&&compact.divider>=2,'phone keeps the compact name treatment');
   for(const width of [390,768,1440]){
    await clean.setViewportSize({width,height:720});
    assert.equal(await sideBySide(clean),true);
    const w=await brandStyle();
    assert.ok(w.divider>=2,'name and logo keep a separator');
    if(width>=768)assert.ok(w.type>compact.type&&w.weight===750&&w.logoWidth>compact.logoWidth,'wide screens use a larger bolder name and logo');
    if(width===1440)assert.ok(w.logoWidth>=Math.min(416,w.lineWidth*.62)-1,'desktop sign-in and loading use the enlarged logo within their respective layouts');
   }
  };
  await assertBrandScale();
  await clean.setViewportSize({width:320,height:720});
  await clean.context().clearCookies();
  await clean.context().addCookies([fixture.reader]);
  await clean.evaluate(()=>localStorage.clear());
  await clean.route('**/app.js',route=>route.abort(),{times:1});
  assert.match(await (await clean.goto(fixture.origin)).text(),/Fiktiv &lt;Omnavngivet&gt; &amp; menighed/);
  assert.equal(await nameNode.innerText(),renamed,'authenticated restricted role gets just the loader label even with no cache');
  const restrictedState=await clean.evaluate(async()=>await (await fetch('/api/state',{headers:{'X-Distrikt-Token':document.querySelector('meta[name=app-token]').content}})).json());
  assert.equal(restrictedState.settings.congregation,'','the restricted API projection is unchanged');
  assert.equal(Object.hasOwn(restrictedState.settings,'overdue_message_templates'),false);
  assert.equal(restrictedState.profile.permissions.includes('settings.manage'),false);
  await clean.reload();
  await clean.waitForFunction(()=>document.querySelector('#nav')?.childElementCount>0);
  await clean.context().clearCookies();
  await clean.goto(fixture.origin);
  assert.equal(await nameNode.innerText(),renamed,'redacted settings must not clear a learned installation name');
  await assertBrandScale();
  assert.ok((await clean.locator('.loginPage main').boundingBox()).width>=550,'named login leaves room for the full wordmark');
  await clean.context().close();
  await owner.context().close();

  const failed=await pageFor({language:'en',width:320,reducedMotion:'reduce'});
  await failed.route('**/api/state',route=>route.fulfill({status:503,json:{error:'Fictional connection failure'}}),{times:1});
  await failed.goto(fixture.origin);
  await failed.locator('.startupError').waitFor();
  assert.equal(await failed.locator('#initialDataLoading').count(),0);
  assert.equal(await failed.getByRole('button',{name:'Try opening again'}).count(),1);
  assert.equal(await failed.locator('#headerCongregation').innerText(),renamed);
  assert.equal(await failed.locator('#nav button').count(),0);
  console.log('Initial data loader: DA/EN, reduced motion, narrow/wide layout, authorized name, transition, and error state passed');
 }finally{if(browser)await browser.close();child.kill();}
})().catch(error=>{console.error(error);process.exitCode=1;});
