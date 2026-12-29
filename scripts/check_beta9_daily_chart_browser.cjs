'use strict';
// Exercise the real drawer and dashboard on a disposable fictional server.
const assert=require('node:assert/strict'),path=require('node:path');
const {spawn}=require('node:child_process'),{createInterface}=require('node:readline');
const {chromium,webkit}=require(process.env.PLAYWRIGHT_MODULE||'playwright');
(async()=>{
 const child=spawn(process.env.PYTHON||'python3',[path.join(__dirname,'fixtures/d01_settings_server.py')],{stdio:['ignore','pipe','inherit']});
 let browser;
 try{
  const fixture=await new Promise((resolve,reject)=>{
   const timer=setTimeout(()=>reject(Error('Fixture timeout')),15000);
   const rl=createInterface({input:child.stdout});
   rl.once('line',line=>{clearTimeout(timer);resolve(JSON.parse(line));});
   child.once('exit',code=>{clearTimeout(timer);reject(Error('Fixture exited '+code));});
  });
  const engine=process.env.LTM_BROWSER_ENGINE==='webkit'?webkit:chromium;
  browser=await engine.launch(engine===chromium?{args:['--no-sandbox'],...(process.env.LTM_CHROME?{executablePath:process.env.LTM_CHROME}:{})}:undefined);
  const errors=[];
  const open=async(language,width,cookie)=>{
   const context=await browser.newContext({viewport:{width,height:820}});
   await context.addCookies([cookie]);
   await context.addInitScript(lang=>{localStorage.setItem('ltm-language',lang);localStorage.setItem('ltm-appearance',lang==='en'?'light':'dark');},language);
   const page=await context.newPage();page.on('pageerror',e=>errors.push(e.message));
   await page.route('**/*',route=>new URL(route.request().url()).origin===fixture.origin?route.continue():route.abort());
   await page.goto(fixture.origin);
   await page.waitForFunction(()=>state?.profile&&SaveStatus.kind==='saved');
   return page;
  };
  const page=await open('da',1440,fixture.admin);
  const fictional=await page.evaluate(async()=>{
   const p=await mutate('publisher.save',{name:'Fiktiv Sorteringsperson'});
   const newer=await mutate('card.save',{number:'F-2',temporary:true});
   const older=await mutate('card.save',{number:'F-10',temporary:true});
   const newerAt=new Date(state.today+'T12:00:00Z'),olderAt=new Date(newerAt);olderAt.setUTCDate(olderAt.getUTCDate()-45);
   await mutate('loan.issue',{card_id:newer.id,publisher_id:p.id,date:newerAt.toISOString().slice(0,10),initial:true});
   await mutate('loan.issue',{card_id:older.id,publisher_id:p.id,date:olderAt.toISOString().slice(0,10),initial:true});
   return {cardIds:[newer.id,older.id],year:state.today.slice(0,4)};
  });
  for(const [language,width,tab] of [['da',1440,page],['en',390,await open('en',390,fixture.admin)]]){
   const current=await tab.evaluate(()=>Workspace.dashboardChartPeriod());
   assert.equal(current.mode,'service');
   assert.equal(await tab.locator('.monthlyComparison tbody tr').first().getAttribute('data-comparison-row'),current.start.slice(0,7));
   await tab.locator('[data-work=dashboard-goals]').click();
   await tab.locator('#dashboardChartPeriod').selectOption('calendar');
   await tab.locator('[data-work-form=dashboard-goals] button.primary').click();
   await tab.waitForFunction(()=>state.settings.dashboard_chart_period==='calendar'&&!document.querySelector('#dialog').open);
   await tab.reload();await tab.waitForFunction(()=>state?.settings.dashboard_chart_period==='calendar'&&SaveStatus.kind==='saved');
   assert.equal(await tab.locator('.monthlyComparison tbody tr').first().getAttribute('data-comparison-row'),fictional.year+'-01');
   assert.equal(await tab.locator('.monthlyComparison tbody tr').last().getAttribute('data-comparison-row'),fictional.year+'-12');
   assert.match(await tab.locator('.monthlyComparison .comparisonLegend').innerText(),language==='da'?/Dette kalenderår/:/This calendar year/);
   assert.match(await tab.locator('.dashboardCoverage h3').innerText(),language==='da'?/tjenesteåret/:/service.year/i);
   await tab.locator('[data-work=dashboard-goals]').click();
   await tab.locator('#dashboardChartPeriod').selectOption('service');
   await tab.locator('[data-work-form=dashboard-goals] button.primary').click();
   await tab.waitForFunction(()=>state.settings.dashboard_chart_period==='service'&&!document.querySelector('#dialog').open);
   const visitDate=await tab.evaluate(()=>{
    const date=new Date(state.today+'T12:00:00Z');
    date.setUTCFullYear(date.getUTCFullYear()-2);
    const stamp=date.toISOString().slice(0,10);
    state.visits.push({id:'fictional-history-visit',date:stamp});
    state.completions.push({card_id:'fictional-history-card',date:stamp});
    return stamp;
   });
   await tab.locator('[data-work=history-trend]').click();
   const history=tab.locator('#historyTrendScroll'),months=history.locator('[data-trend-month]');
   assert.equal(await months.count(),36);
   assert.equal(await months.last().getAttribute('data-trend-month'),await tab.evaluate(()=>state.today.slice(0,7)));
   assert.match(await history.locator('[data-ktm-marker] title').textContent(),language==='da'?/KTM-besøg|KTM besøg/:/visit/i);
   assert.ok((await tab.locator('#historyTrendData .chartData').first().textContent()).includes(await tab.evaluate(d=>fmt(d),visitDate)));
   assert.equal(await history.locator(`[data-trend-month="${visitDate.slice(0,7)}"] .historyTrendCount`).textContent(),'1');
   const originalWidth=Number(await history.locator('svg').getAttribute('width'));
   const latest=await history.evaluate(node=>node.scrollLeft);
   await tab.locator('[data-trend-move=older]').click();
   assert.ok(await history.evaluate(node=>node.scrollLeft)<latest);
   await tab.locator('[data-trend-zoom=in]').click();
   assert.ok(Number(await history.locator('svg').getAttribute('width'))>originalWidth);
   await tab.locator('#historyTrendYears').selectOption('5');
   assert.equal(await months.count(),60);
   assert.equal(await history.evaluate(node=>node.scrollLeft+node.clientWidth>=node.scrollWidth-1),true);
   assert.equal(await tab.evaluate(()=>document.querySelector('#dialog').scrollWidth<=document.querySelector('#dialog').clientWidth+1),true);
   await tab.locator('#dialog').press('Escape');
   await tab.locator('.dashboardWorkButton').click();
   await tab.locator('[data-action=publisher-cards]').click();
   const input=tab.locator('#lookupPublisherName');
   await input.fill('Fiktiv Sorteringsperson');await input.press('ArrowDown');await input.press('Enter');
   const sort=tab.locator('#publisherLookupSortMode'), cards=tab.locator('.publisherLookupCard h4');
   await sort.waitFor();
   const loans=await tab.evaluate(()=>JSON.stringify(state.loans));
   assert.deepEqual((await cards.allTextContents()).map(s=>s.split(' ').at(-1)),['F-10','F-2']);
   await sort.selectOption('number');
   assert.deepEqual((await cards.allTextContents()).map(s=>s.split(' ').at(-1)),['F-2','F-10']);
   assert.equal(await tab.evaluate(()=>JSON.stringify(state.loans)),loans);
   assert.equal(await tab.evaluate(()=>document.querySelector('#dialog').scrollWidth<=document.querySelector('#dialog').clientWidth+1),true);
   await tab.locator('#dialog').press('Escape');
   await tab.evaluate(()=>{territoryKind='Land';view='Kort';});
   await tab.locator('[data-action=stock][data-status="Udleverede distriktskort"]').click();
   assert.equal(await tab.evaluate(()=>page),'Distrikter');
   assert.equal(await tab.locator('#statusFilter').inputValue(),'Udleverede distriktskort');
   assert.equal(await tab.locator('#territoryKind').inputValue(),'');
   assert.deepEqual(await tab.evaluate(()=>territoryCards().map(c=>c.id)),fictional.cardIds);
  }
  const restricted=await open('da',390,fixture.reader);
  assert.equal(await restricted.locator('[data-work=dashboard-goals]').count(),0);
  assert.deepEqual(errors,[]);
  console.log('Daily-use issued card filter, publisher sorting, and persisted home chart period passed in Danish/English at 390/1440 px.');
 }finally{if(browser)await browser.close();child.kill();}
})().catch(err=>{console.error(err);process.exitCode=1;});
