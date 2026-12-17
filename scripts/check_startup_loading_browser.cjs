'use strict';
// Use a disposable fixture and hold only its already-authorized responses.
const assert=require('node:assert/strict');
const path=require('node:path');
const {spawn}=require('node:child_process');
const {createInterface}=require('node:readline');
const {chromium,webkit}=require(process.env.PLAYWRIGHT_MODULE||'playwright');

(async()=>{
 const child=spawn(process.env.PYTHON||'python3',[path.join(__dirname,'fixtures/d01_settings_server.py')],{stdio:['ignore','pipe','inherit']});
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
   await page.locator('#initialDataCongregation').waitFor();
   assert.equal(await page.locator('#initialDataCongregation').innerText(),name);
   releaseReload();
   await page.waitForFunction(()=>typeof state!=='undefined'&&state&&document.querySelector('#nav')?.childElementCount>0);

   await page.context().close();
  }

  const failed=await pageFor({language:'en',width:320,reducedMotion:'reduce'});
  await failed.route('**/api/state',route=>route.fulfill({status:503,json:{error:'Fictional connection failure'}}),{times:1});
  await failed.goto(fixture.origin);
  await failed.locator('.startupError').waitFor();
  assert.equal(await failed.locator('#initialDataLoading').count(),0);
  assert.equal(await failed.getByRole('button',{name:'Try opening again'}).count(),1);
  assert.doesNotMatch(await failed.locator('body').innerText(),/Fiktiv/);
  console.log('Initial data loader: DA/EN, reduced motion, narrow/wide layout, authorized name, transition, and error state passed');
 }finally{if(browser)await browser.close();child.kill();}
})().catch(error=>{console.error(error);process.exitCode=1;});
