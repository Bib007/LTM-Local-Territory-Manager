'use strict';
// Real Desktop Server, ProfileAccounts, markup and Store. No mocked HTTP
// endpoints; only the fixture's existing Portal-readiness boundary is stubbed.
const assert=require('node:assert/strict');
const {spawn}=require('node:child_process');
const {createInterface}=require('node:readline');
const {join}=require('node:path');
const {chromium}=require(process.env.PLAYWRIGHT_MODULE||'playwright');

(async()=>{
 const child=spawn(process.env.PYTHON||'python3',[join(__dirname,'../../scripts/fixtures/f71_desktop_server.py')],
  {stdio:['ignore','pipe','inherit'],env:{...process.env,LTM_CHANNEL:'beta'}});
 let browser;
 try{
  const fixture=await new Promise((resolve,reject)=>{
   const timer=setTimeout(()=>reject(Error('Fixture startup timed out')),10000);
   createInterface({input:child.stdout}).once('line',line=>{clearTimeout(timer);resolve(JSON.parse(line));});
   child.once('exit',code=>{clearTimeout(timer);reject(Error('Fixture exited '+code));});
  });
  browser=await chromium.launch({args:['--no-sandbox'],
   ...(process.env.LTM_CHROME?{executablePath:process.env.LTM_CHROME}:{})});
  const page=await browser.newPage(),errors=[];
  page.setDefaultTimeout(10000);
  page.on('pageerror',e=>errors.push(e.message));
  await page.addInitScript(()=>localStorage.setItem('ltm-language','da'));
  await page.route('**/*',route=>{
   assert.equal(new URL(route.request().url()).origin,fixture.origin,'Only the isolated Desktop server may be contacted');
   return route.continue();
  });
  await page.goto(fixture.origin);
  await page.locator('#loginName').fill('Fiktiv admin');
  await page.locator('#loginPassword').fill('Fiktiv-password-123');
  await page.locator('#loginForm button').click();
  const cutoff=page.locator('[data-portal-group-cutoff]');
  const month=cutoff.locator('input');
  const open=async()=>{
   await page.waitForFunction(()=>typeof state!=='undefined'&&state?.profile&&SaveStatus.kind==='saved');
   const welcome=page.locator('[data-profile=welcome-done]');
   if(await welcome.count())await welcome.click();
   await page.locator('#nav').getByRole('button',{name:'Portal',exact:true}).click();
   await page.locator('#portalPublisher').waitFor();
  };
  const choose=async name=>{
   await page.locator('#portalPublisher').selectOption(fixture.groups[name]);
   const response=page.waitForResponse(r=>r.url()===fixture.origin+'/api/portal/publisher-preview'&&r.status()===200);
   await page.getByRole('button',{name:'Kontrollér valget',exact:true}).click();
   const data=await (await response).json();
   await cutoff.waitFor({state:'visible'});
   assert.equal(data.group,name);
   assert.equal(data.group_overdue_months,Number(await month.inputValue()));
   for(const forbidden of ['portal_group_overdue_months','other_groups','store_path'])
    assert.equal(Object.hasOwn(data,forbidden),false);
   return data.group_overdue_months;
  };
  const save=async months=>{
   await month.fill(String(months));
   const response=page.waitForResponse(r=>r.url()===fixture.origin+'/api/mutate'&&r.status()===200);
   await cutoff.locator('[data-portal-group-cutoff-save]').click();
   await response;
   await page.waitForFunction(()=>SaveStatus.kind==='saved');
  };
  await open();
  assert.equal(await choose('TEST-NORD'),2);
  await save(3);
  assert.equal(await choose('TEST-SYD'),5);
  await save(6);
  await page.reload();
  await open();
  assert.equal(await choose('TEST-SYD'),6);
  assert.equal(await choose('TEST-NORD'),3);
  const state=await page.evaluate(async()=>await(await api('/api/state')).json());
  assert.equal(Object.hasOwn(state.settings,'portal_group_overdue_months'),false,
   'The whole group configuration is still absent from the scoped state response');
  assert.deepEqual(errors,[]);
  console.log('Real Desktop HTTP and browser: separate 3/6-month group cutoffs survive reload; bulk state remains private.');
 }finally{
  await browser?.close();
  child.kill('SIGTERM');
 }
})().catch(error=>{console.error(error);process.exitCode=1;});
