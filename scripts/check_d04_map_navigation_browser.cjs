'use strict';
const assert=require('node:assert/strict');
const {spawn}=require('node:child_process');
const {createInterface}=require('node:readline');
const {chromium,webkit}=require(process.env.PLAYWRIGHT_MODULE||'playwright');

(async()=>{
 const server=spawn(process.env.PYTHON||'python3',['scripts/fixtures/d04_map_server.py'],{stdio:['ignore','pipe','inherit']});
 let browser;
 try{
  const fixture=await new Promise((resolve,reject)=>{
   const timer=setTimeout(()=>reject(Error('D04 fixture timeout')),15000);
   createInterface({input:server.stdout}).once('line',line=>{clearTimeout(timer);try{resolve(JSON.parse(line));}catch(error){reject(error);}});
   server.once('exit',code=>{clearTimeout(timer);reject(Error('D04 fixture exited '+code));});
  });
  const engine=process.env.LTM_BROWSER_ENGINE==='webkit'?webkit:chromium;
  browser=await engine.launch(engine===chromium?{args:['--no-sandbox']}:{});
  async function session(width,lang,theme,role){
   const ctx=await browser.newContext({viewport:{width,height:880},hasTouch:width<=768});
   await ctx.addCookies([fixture[role]]);
   await ctx.addInitScript(language=>localStorage.setItem('ltm-language',language),lang);
   await ctx.route('**/*',r=>new URL(r.request().url()).origin===fixture.origin?r.continue():r.abort());
   const p=await ctx.newPage(),errors=[];
   p.on('pageerror',error=>errors.push(error.message));
   await p.goto(fixture.origin);
   await p.waitForFunction(()=>typeof state!=='undefined'&&state&&SaveStatus.kind==='saved');
   await p.evaluate(t=>Theme.set(t),theme);
   return {ctx,p,errors};
  }
  async function noHorizontalScroll(p,where){
   const dimensions=await p.evaluate(()=>[innerWidth,document.documentElement.scrollWidth,document.body.scrollWidth]);
   assert.ok(dimensions.slice(1).every(width=>width<=dimensions[0]+1),`${where}: ${dimensions}`);
  }
  for(const [width,lang,theme,role] of [
   [320,'da','light','admin'],[390,'en','dark','reader'],[768,'da','dark','reader'],[1440,'en','light','admin']
  ]){
   const {ctx,p,errors}=await session(width,lang,theme,role);
   await p.evaluate(()=>Navigation.go('1:0'));
   const search=p.locator('#search'),list=p.locator('.territoryCompact [data-card-row]');
   const ids=()=>list.evaluateAll(rows=>rows.map(row=>row.dataset.cardRow));
   assert.ok(await search.isVisible(),'Search is visible without expanding filters');
   assert.ok(await p.locator('#statusFilter').isVisible(),'All filters stay visible at every width');
   assert.ok(await p.locator('#territoryKind').isVisible());
   if(role==='admin')assert.ok(await p.locator('.territoryViewSwitch [data-split-suggestions=open]').isVisible());
   await p.locator('#areaFilter').selectOption(fixture.north);
   await p.locator('#statusFilter').selectOption('Midlertidige');
   await p.locator('#territorySort').selectOption('oldest');
   await search.fill('F101');
   assert.deepEqual(await ids(),[fixture.ids[0]]);
   assert.match(await p.locator('.territoryFilterStatus').innerText(),/Fiktivt område Nord/);
   await noHorizontalScroll(p,'List with active filters');
   const row=list.first();
   await row.locator('[data-action=detail]').click();
   await p.locator('#dialog .dialogClose').click();
   assert.equal(await row.getAttribute('aria-selected'),'true');
   // Details -> focused map retains the matching list filters.
   await row.locator('[data-action=detail]').click();
   await p.locator('#dialog [data-action=show-map]').click();
   const mapSearch=p.locator('[data-overview-field=search]'),mapStatus=p.locator('[data-overview-field=status]');
   const back=p.locator('[data-overview=list]');
   await mapSearch.waitFor();
   assert.equal(await back.innerText(),lang==='en'?'Back to card list':'Tilbage til kortlisten');
   assert.ok((await back.boundingBox()).height>=44);
   const backBox=await back.boundingBox(),resetBox=await p.locator('[data-overview=reset]').boundingBox();
   assert.ok(resetBox.height>=44);
   assert.ok(Math.abs(backBox.y-resetBox.y)<=1&&resetBox.x>=backBox.x+backBox.width+7,'Back and Reset share a padded command row');
   const alignment=await p.locator('.overviewPage .mapBackground').evaluate(n=>{
    const select=n.querySelector('select').getBoundingClientRect(),first=n.querySelector('button').getBoundingClientRect();
    return first.left>=select.right ? Math.abs(first.bottom-select.bottom)<=1 : first.top>=select.bottom+7;
   });
   assert.ok(alignment,'Map controls align on the same baseline or wrap with space');
   assert.equal(await mapSearch.inputValue(),'F101');
   assert.equal(await mapStatus.inputValue(),'Midlertidige');
   assert.equal(await p.locator('[data-overview-field=area]').inputValue(),fixture.north);
   assert.match(await p.locator('#overviewActiveFilters').innerText(),lang==='en'?/Active filters/:/Aktive filtre/);
   const counts=()=>mapStatus.locator('option').evaluateAll(options=>Object.fromEntries(options.map(option=>[option.value,Number(option.textContent.split('·').at(-1))])));
   assert.deepEqual(await counts(),{'Alle':1,'Ledige kort':1,'Udleverede distriktskort':0,'Kort i mappen':0,'Kort i kassen':1,'Midlertidige':1,'Under opbygning':0});
   if(role==='admin'){
    const locale=p.locator('#navigationLanguage');
    if(await locale.isVisible()){
     await locale.selectOption(lang==='en'?'da':'en');
     assert.match(await mapStatus.locator('option:checked').innerText(),lang==='en'?/Midlertidige/:/Temporary/);
     assert.equal(await mapSearch.inputValue(),'F101');
     await locale.selectOption(lang);
    }
   }
   await noHorizontalScroll(p,'Map');
   await p.locator('#overviewAdvancedFilters summary').click();
   await noHorizontalScroll(p,'Expanded map filters');
   await p.locator('[data-overview-field=kind]').selectOption('Land');
   await p.locator('[data-overview-field=color]').selectOption('card');
   const viewport=()=>p.evaluate(()=>[OverviewMap.map.getZoom(),OverviewMap.map.getCenter().lat,OverviewMap.map.getCenter().lng]);
   await p.evaluate(()=>OverviewMap.map.setZoom(15,{animate:false}));
   const before=await viewport();
   await p.locator('#overviewSelected [data-action=detail]').click();
   const edit=p.locator('#dialog [data-action=edit-card]');
   assert.equal(await edit.isEnabled(),role==='admin');
   await p.locator('#dialog .dialogClose').click();
   assert.deepEqual(await viewport(),before);
   assert.equal(await mapSearch.inputValue(),'F101');
   const mapFilters=()=>p.evaluate(()=>({...OverviewMap.filters}));
   const beforeFilters=await mapFilters();
   await p.evaluate(()=>OverviewMap.open());
   assert.deepEqual(await viewport(),before);
   assert.deepEqual(await mapFilters(),beforeFilters);
   await p.locator('#overviewSelected [data-action=detail]').click();
   await p.locator('#dialog [data-action=show-map]').click();
   assert.equal(await p.locator('[data-overview-field=kind]').inputValue(),'Land');
   assert.equal(await mapStatus.inputValue(),'Midlertidige');
   assert.deepEqual(await viewport(),before,'Reopening the same focused card does not zoom');
   await p.evaluate(id=>OverviewMap.open(id),fixture.ids[1]);
   assert.deepEqual(await mapFilters(),beforeFilters,'Explicit focus outside the filter does not reset filters');
   assert.equal(await p.locator('#overviewSelected [data-action=detail]').getAttribute('data-id'),fixture.ids[1]);
   assert.match(await p.locator('#overviewSelected .hint').innerText(),lang==='en'?/outside the active filters/:/uden for de aktive filtre/);
   assert.equal((await counts()).Alle,1,'Explicit focus is not counted as a filter match');
   await p.locator('[data-overview=reset]').click();
   assert.equal(await mapSearch.inputValue(),'');
   assert.equal(await mapStatus.inputValue(),'Alle');
   assert.deepEqual(await counts(),{'Alle':5,'Ledige kort':3,'Udleverede distriktskort':1,'Kort i mappen':1,'Kort i kassen':2,'Midlertidige':2,'Under opbygning':1});
   await mapStatus.selectOption('Ledige kort');
   assert.equal(await p.evaluate(()=>OverviewMap.filtered().length),3);
   await mapStatus.selectOption('Alle');
   assert.equal(await p.locator('[data-overview-field=color]').inputValue(),'card');
   assert.equal(await p.locator('#overviewAdvancedFilters').evaluate(n=>n.open),true);
   await back.click();
   assert.equal(await search.inputValue(),'F101');
   assert.equal(await p.locator('#territorySort').inputValue(),'oldest');
   assert.equal(await p.locator('#areaFilter').inputValue(),fixture.north);
   assert.equal(await p.locator('#statusFilter').inputValue(),'Midlertidige');
   assert.deepEqual(await ids(),[fixture.ids[0]]);
   assert.equal(await row.getAttribute('aria-selected'),'true');
   await p.locator('.territoryFilterStatus [data-action=clear-territory-filter]:not([data-filter])').click();
   assert.deepEqual(new Set(await ids()),new Set(fixture.ids));
   assert.equal(await p.locator('#territorySort').inputValue(),'oldest');
   // Keep the tested width, but use a short viewport even on spacious
   // desktop layouts where five fixture rows can otherwise fit at 480px.
   await p.setViewportSize({width,height:300});
   await p.waitForFunction(()=>document.scrollingElement.scrollHeight>innerHeight);
   await p.evaluate(()=>window.scrollTo({top:240,behavior:'instant'}));
   await p.waitForFunction(()=>window.scrollY>0);
   const scroll=await p.evaluate(()=>window.scrollY);
   await p.locator('.territoryViewSwitch [data-view=Kort]').evaluate(button=>button.click());
   await mapSearch.waitFor();
   await p.evaluate(()=>OverviewMap.map.setView([55.015,10.03],15,{animate:false}));
   await back.click();
   await p.waitForFunction(y=>Math.abs(window.scrollY-y)<=1,scroll);
   await p.locator('.territoryViewSwitch [data-view=Kort]').evaluate(button=>button.click());
   await mapSearch.waitFor();
   const reopened=await viewport();
   assert.equal(reopened[0],15);
   assert.ok(Math.abs(reopened[1]-55.015)<0.00005&&Math.abs(reopened[2]-10.03)<0.00005,'Same list handoff restores map centre');
   assert.deepEqual(errors,[]);
   console.log(`D04 ${width}px / ${lang} / ${theme} / ${role}: passed`);
   await ctx.close();
  }
  for(const role of ['listOnly','desk']){
   const {ctx,p,errors}=await session(390,'en','light',role);
   await p.evaluate(()=>Navigation.go('1:0'));
   assert.equal(await p.locator('[data-navigation="1:1"]').count(),0);
   if(role==='listOnly'){
    assert.equal(await p.locator('.territoryViewSwitch [data-view=Kort]').isVisible(),false);
    await p.locator('.territoryCompact [data-action=detail]').first().click();
    const showMap=p.locator('#dialog [data-action=show-map]');
    assert.equal(await showMap.isVisible(),false);
    await showMap.evaluate(button=>button.click());
    assert.equal(await p.locator('#dialog').evaluate(n=>n.open),true);
    await p.locator('#dialog .dialogClose').click();
   }
   const origin=await p.evaluate(()=>page);
   await p.evaluate(()=>Navigation.go('1:1'));
   await p.evaluate(id=>OverviewMap.open(id),fixture.ids[0]);
   await p.evaluate(()=>OverviewMap.open());
   assert.equal(await p.evaluate(()=>page),origin);
   assert.equal(await p.locator('#overviewMap').count(),0);
   assert.deepEqual(errors,[]);
   await ctx.close();
  }
  console.log('D04: list-only and desk roles cannot enter the map through navigation or direct entry.');
  const restricted=await session(390,'en','dark','mapOnly');
  await restricted.p.evaluate(()=>Navigation.go('1:1'));
  const opts=restricted.p.locator('[data-overview-field=status]');
  assert.doesNotMatch(await opts.locator('option[value="Ledige kort"]').innerText(),/·/);
  assert.match(await opts.locator('option[value="Midlertidige"]').innerText(),/· 2/);
  assert.equal(await opts.getAttribute('aria-describedby'),'overviewLoanStatusHint');
  assert.match(await restricted.p.locator('#overviewLoanStatusHint').innerText(),/counts require access to loans/);
  assert.deepEqual(restricted.errors,[]);
  await restricted.ctx.close();
 }finally{await browser?.close();server.kill('SIGTERM');}
})().catch(error=>{console.error(error);process.exitCode=1;});
