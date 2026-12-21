'use strict';
// Regenerate the four bundled news illustrations from LTM itself, with no external requests.
// PLAYWRIGHT_MODULE=/path/to/playwright node scripts/capture_release_news.cjs
const assert=require('node:assert/strict'),path=require('node:path');
const {spawn}=require('node:child_process'),{createInterface}=require('node:readline');
const {chromium}=require(process.env.PLAYWRIGHT_MODULE||'playwright');
const target=path.resolve(__dirname,'../distrikt/app/recap-news');

(async()=>{
 const child=spawn(process.env.PYTHON||'python3',[path.join(__dirname,'fixtures/d01_settings_server.py')],{stdio:['ignore','pipe','inherit']});
 let browser;
 try{
  const fixture=await new Promise((resolve,reject)=>{
   const reader=createInterface({input:child.stdout}),timer=setTimeout(()=>reject(Error('Fixture timed out')),15000);
   reader.once('line',line=>{clearTimeout(timer);resolve(JSON.parse(line));});
   child.once('exit',code=>{clearTimeout(timer);reject(Error('Fixture exited '+code));});
  });
  browser=await chromium.launch({args:['--no-sandbox']});
  for(const lang of ['da','en']){
   const context=await browser.newContext({viewport:{width:1180,height:840},deviceScaleFactor:1});
   await context.addCookies([fixture.admin]);
   await context.route('**/*',route=>{
    assert.equal(new URL(route.request().url()).origin,fixture.origin,'Fixture requests must stay local');
    return route.continue();
   });
   await context.addInitScript(language=>{
    localStorage.setItem('ltm-language',language);localStorage.setItem('ltm-appearance','light');
   },lang);
   const page=await context.newPage();
   await page.goto(fixture.origin);
   await page.waitForFunction(()=>typeof state!=='undefined'&&state&&SinceLogin.status==='ready');
   await page.evaluate(()=>{
    // Replace harmless throwaway fixture metrics with stable fictional examples.
    const card=state.cards[0];
    state.today='2026-12-17';
    state.settings.dashboard_goal_days={queue:360,loan:120};
    state.cards=[{...card,last_completed:'2026-02-13'}];
    state.publishers=[{id:'sample-pub',name:'Fiktiv person'}];
    state.loans=[{id:'sample-loan',card_id:card.id,publisher_id:'sample-pub',assigned:'2026-08-03',returned:'2026-10-19'}];
    state.completions=[{loan_id:'sample-loan',card_id:card.id,date:'2026-10-19',visits:2}];
    render();
   });
   const queue=page.locator('.dashboardQueue'),average=page.locator('.dashboardAverage');
   await queue.waitFor();await average.waitFor();
   assert.match(await queue.innerText(),lang==='da'?/Grænse: 12 måneder/:/Limit: 12 months/);
   assert.match(await average.innerText(),lang==='da'?/Grænse: 4 måneder/:/Limit: 4 months/);
   const clip=async (...locators)=>{
    const boxes=await Promise.all(locators.map(l=>l.boundingBox()));
    const left=Math.max(0,Math.floor(Math.min(...boxes.map(b=>b.x)))-5);
    const top=Math.max(0,Math.floor(Math.min(...boxes.map(b=>b.y)))-5);
    const right=Math.ceil(Math.max(...boxes.map(b=>b.x+b.width)))+5;
    const bottom=Math.ceil(Math.max(...boxes.map(b=>b.y+b.height)))+5;
    return {x:left,y:top,width:right-left,height:bottom-top};
   };
   await page.screenshot({path:path.join(target,`dashboard-limits-${lang}.png`),clip:await clip(queue,average),animations:'disabled'});
   await page.locator('#nav button').filter({hasText:lang==='da'?/^Daglig brug$/:/^Territory desk$/}).click();
   const lookup=page.locator('.deskLookupButton'),deskActions=page.locator('.deskActions');
   await lookup.waitFor();
   assert.equal(await page.locator('#lookupPublisherName').count(),0,'Capture the button, not the opened lookup');
   await page.addStyleTag({content:'#app{max-width:620px}.deskLookupButton{outline:2px solid #087ab0!important;outline-offset:3px!important}'});
   const heading=page.locator('h1[data-ui-title]');
   assert.match(await heading.innerText(),lang==='da'?/Daglig brug/:/Territory desk/);
   await page.screenshot({path:path.join(target,`publisher-button-${lang}.png`),clip:await clip(heading,deskActions),animations:'disabled'});
   await context.close();
  }
  console.log('Captured four localized release-news illustrations from fictional in-app views.');
 }finally{if(browser)await browser.close();child.kill();}
})().catch(err=>{console.error(err);process.exitCode=1;});
