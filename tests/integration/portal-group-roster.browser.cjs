const {chromium,webkit}=require(process.env.PLAYWRIGHT_MODULE || 'playwright');
const {createServer}=require('node:http');
const {readFileSync}=require('node:fs');
const assert=require('node:assert/strict');
const assets=new Map(['portal.css','group-roster.mjs','group-roster-view.mjs','group-publisher-proposal.mjs','fixture-statistics.mjs','congregation-stats-view.mjs'].map(n=>['/'+n,readFileSync('portal/frontend/'+n)]));
const index=`<!doctype html><meta name="viewport" content="width=device-width,initial-scale=1"><link rel="stylesheet" href="/portal.css">
<main class="panel frame"><section id="test"></section><section id="statistics"></section></main>
<script type="module">
import {groupRoster} from '/group-roster.mjs';
import {mountGroupRoster} from '/group-roster-view.mjs';
import {mountFixtureStatistics} from '/fixture-statistics.mjs';
const lang = new URLSearchParams(location.search).get('lang');
const make = (i) => ({row_ref: i+1, display_name: i===0 ? '<b>Åse Test</b>' : 'Fiktiv '+i, loans: i===0 ? [
{row_ref:1,card_number:'Kort 104',loan_type:'physical',age_days:130,overdue_boolean:true},
{row_ref:2,card_number:'Kort 12',loan_type:'digital',age_days:23,overdue_boolean:false}] : []});
let members = Array.from({length:21},(_,i)=>make(i));
const paint=opts=>view.paint(groupRoster(members,{language:lang,...opts}),lang);
const view=mountGroupRoster(document.querySelector('#test'),paint);
paint();
window.showEmptyGroup=()=>{members=[];paint();};
window.clearView=()=>view.clear();
const period={start:'2026-09-01',end:'2026-12-18',completions:101,
  territories:180,completed_territories:90,missing:90,assigned:60,home:120,
  missing_assigned:36,missing_home:54};
const stats=mountFixtureStatistics(document.querySelector('#statistics'),{language:lang,
  send:async (op,body)=>{
    if(op!=='statistics.congregation'||Object.keys(body).length) throw Error('Not aggregate-only');
    return {statistics_revision:1,as_of:period.end,periods:{calendar:period,service:period,rolling:period},
      territory_totals:{visit_points:720,unknown_visit_cards:30,complete_visit_points:150,temporary_cards:10}};
  }});
window.clearFigures=()=>stats.dispose();
</script>`;
(async()=>{
  const server=createServer((req,res)=>{
    const p=new URL(req.url,'http://127.0.0.1').pathname;
    res.writeHead(200,{'Content-Type':p==='/'?'text/html':p.endsWith('.mjs')?'text/javascript':'text/css'});
    res.end(p==='/'?index:assets.get(p));
  });
  await new Promise(r=>server.listen(0,'127.0.0.1',r));
  let browser;
  try {
    for(const engine of [chromium,webkit]){
      browser=await engine.launch(engine===chromium?{args:['--no-sandbox']}:{});
      for(const width of [320,390,768,1440]) for(const colorScheme of ['light','dark']) for(const lang of ['da','en']){
        const page=await browser.newPage({viewport:{width,height:750},colorScheme,hasTouch:width<768});
        await page.goto('http://127.0.0.1:'+server.address().port+'/?lang='+lang);
        await page.getByRole('heading',{name:lang==='da'?'Min gruppe':'My group'}).waitFor();
        assert.equal(await page.locator('.group-roster-members > li').count(),21);
        assert.equal(await page.locator('.group-roster-members b').count(),0);
        assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth),width);
        assert.ok(await page.getByRole('searchbox').evaluate(e=>e.getBoundingClientRect().height>=44));
        const search=page.getByRole('searchbox');
        await search.focus();
        await search.pressSequentially('104');
        assert.equal(await search.inputValue(),'104');
        assert.equal(await search.evaluate(e=>document.activeElement===e),true);
        assert.equal(await page.locator('#test').getByRole('status').innerText(),
          lang==='da'?'Viser 1 medlem.':'Showing 1 member.');
        await search.press('Tab');
        const filter=page.getByRole('combobox');
        assert.equal(await filter.evaluate(e=>document.activeElement===e),true);
        await filter.selectOption('overdue');
        assert.equal(await page.locator('.group-roster-members > li').count(),1);
        assert.match(await page.locator('.group-roster-members').innerText(),/Kort 104/);
        assert.doesNotMatch(await page.locator('.group-roster-members').innerText(),/Kort 12/);
        await page.getByRole('searchbox').fill('Does not exist');
        assert.equal(await page.locator('#test').getByRole('status').innerText(),lang==='da'?'Ingen passer til søgningen eller filteret.':'No matches for this search or filter.');
        const roster=page.locator('#test');
        await roster.getByRole('searchbox').fill('');
        await roster.getByRole('combobox').selectOption('physical');
        const cards=roster.locator('.group-roster-members > li');
        assert.equal(await cards.count(),1);
        assert.match(await cards.innerText(),/Kort 104/);
        assert.match(await cards.innerText(),lang==='da'?/Papir/:/Paper/);
        assert.doesNotMatch(await cards.innerText(),/Kort 12/);
        assert.deepEqual(await roster.locator('.group-roster-totals dd').allTextContents(),['21','1','1','1']);
        await filter.selectOption('no-loans');
        assert.equal(await cards.count(),20);
        assert.equal(await roster.getByRole('status').innerText(),lang==='da'?'Viser 20 medlemmer.':'Showing 20 members.');
        await filter.selectOption('all');
        assert.equal(await cards.count(),21);
        assert.equal(await roster.getByRole('status').innerText(),
          lang==='da'?'Gruppeoversigten er indlæst.':'The group overview is loaded.');
        await page.evaluate(()=>window.showEmptyGroup());
        assert.equal(await roster.getByRole('status').innerText(),lang==='da'?'Der er ingen medlemmer i gruppen.':'There are no members in this group.');
        assert.equal(await roster.getByRole('searchbox').isVisible(),false);
        assert.equal(await roster.getByRole('combobox').isVisible(),false);
        assert.equal(await cards.count(),0);
        assert.deepEqual(await roster.locator('.group-roster-totals dd').allTextContents(),['0','0','0','0']);
        await page.evaluate(()=>window.clearView());
        assert.equal(await page.locator('#test').isHidden(),true);
        assert.equal(await page.locator('#test input').inputValue(),'');
        assert.equal(await page.locator('.group-roster-members > li').count(),0);
        const stats=page.locator('#statistics');
        await stats.getByRole('heading',{name:lang==='da'?'Menighedens statistik':'Congregation statistics'}).waitFor();
        assert.equal(await stats.locator('input,select,button,a').count(),0);
        assert.match(await stats.locator('dd').first().innerText(),/50\s*%/);
        assert.deepEqual((await stats.locator('dd').allTextContents()).slice(1),['720','101','120','90','54']);
        assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth),width);
        await page.evaluate(()=>window.clearFigures());
        assert.equal(await stats.isHidden(),true);
        assert.equal(await stats.locator('dd').count(),0);
        await page.close();
      }
      await browser.close(); browser=null;
      console.log('16 isolated group and aggregate layout combinations passed in '+engine.name());
    }
  } finally { await browser?.close(); await new Promise(r=>server.close(r)); }
})().catch(err=>{console.error(err);process.exitCode=1;});
