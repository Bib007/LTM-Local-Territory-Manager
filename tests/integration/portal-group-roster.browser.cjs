const {chromium}=require(process.env.PLAYWRIGHT_MODULE || 'playwright');
const {createServer}=require('node:http');
const {readFileSync}=require('node:fs');
const assert=require('node:assert/strict');
const assets=new Map(['portal.css','group-roster.mjs','group-roster-view.mjs','group-publisher-proposal.mjs'].map(n=>['/'+n,readFileSync('portal/frontend/'+n)]));
const index=`<!doctype html><meta name="viewport" content="width=device-width,initial-scale=1"><link rel="stylesheet" href="/portal.css">
<main class="panel frame"><section id="test"></section></main>
<script type="module">
import {groupRoster} from '/group-roster.mjs';
import {mountGroupRoster} from '/group-roster-view.mjs';
const lang = new URLSearchParams(location.search).get('lang');
const make = (i) => ({publisher_id: 'p'+i, display_name: i===0 ? '<b>Åse Test</b>' : 'Fiktiv '+i, loans: i===0 ? [
{card_id:'1',card_number:'Kort 104',loan_type:'physical',age_days:130,overdue_boolean:true},
{card_id:'2',card_number:'Kort 12',loan_type:'digital',age_days:23,overdue_boolean:false}] : []});
const members = Array.from({length:21},(_,i)=>make(i));
const view=mountGroupRoster(document.querySelector('#test'),opts=>view.paint(groupRoster(members,{language:lang,...opts}),lang));
view.paint(groupRoster(members,{language:lang}),lang);
window.clearView=()=>view.clear();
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
    browser=await chromium.launch({args:['--no-sandbox']});
    for(const width of [320,390,768,1440]) for(const colorScheme of ['light','dark']) for(const lang of ['da','en']){
      const page=await browser.newPage({viewport:{width,height:750},colorScheme});
      await page.goto('http://127.0.0.1:'+server.address().port+'/?lang='+lang);
      await page.getByRole('heading',{name:lang==='da'?'Min gruppe':'My group'}).waitFor();
      assert.equal(await page.locator('.group-roster-members > li').count(),21);
      assert.equal(await page.locator('.group-roster-members b').count(),0);
      assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth),width);
      assert.ok(await page.getByRole('searchbox').evaluate(e=>e.getBoundingClientRect().height>=44));
      await page.getByRole('searchbox').fill('104');
      await page.getByRole('combobox').selectOption('overdue');
      assert.equal(await page.locator('.group-roster-members > li').count(),1);
      assert.match(await page.locator('.group-roster-members').innerText(),/Kort 104/);
      assert.doesNotMatch(await page.locator('.group-roster-members').innerText(),/Kort 12/);
      await page.getByRole('searchbox').fill('Does not exist');
      assert.equal(await page.getByRole('status').innerText(),lang==='da'?'Ingen passer til søgningen eller filteret.':'No matches for this search or filter.');
      await page.evaluate(()=>window.clearView());
      assert.equal(await page.locator('#test').isHidden(),true);
      assert.equal(await page.locator('#test input').inputValue(),'');
      assert.equal(await page.locator('.group-roster-members > li').count(),0);
      await page.close();
    }
    console.log('16 isolated Chromium combinations passed');
  } finally { await browser?.close(); await new Promise(r=>server.close(r)); }
})().catch(err=>{console.error(err);process.exitCode=1;});
