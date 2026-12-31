'use strict';
// Real app/HTTP routes, disposable fictional data, no third-party network.
const assert=require('node:assert/strict');
const {spawn}=require('node:child_process');
const {createInterface}=require('node:readline');
const {chromium,webkit}=require(process.env.PLAYWRIGHT_MODULE||'playwright');
const pages=[
 ['0:0','Forside'],['0:1','Udlevering'],['1:0','Distrikter'],['1:1','Kortoversigt'],
 ['1:2','Forkyndere'],['1:3','Opgaver'],['1:4','Opfølgninger'],['2:0','Rapporter'],
 ['2:1','Adresser'],['2:2','Indstillinger']
];
(async()=>{
 const server=spawn(process.env.PYTHON||'python3',['scripts/fixtures/d04_map_server.py'],{stdio:['ignore','pipe','inherit']});
 let browser;
 try{
  const fixture=await new Promise((resolve,reject)=>{
   const timer=setTimeout(()=>reject(Error('D06 fixture timed out')),15000);
   createInterface({input:server.stdout}).once('line',line=>{clearTimeout(timer);try{resolve(JSON.parse(line));}catch(error){reject(error);}});
   server.once('exit',code=>{clearTimeout(timer);reject(Error('D06 fixture exited '+code));});
  });
  const engine=process.env.LTM_BROWSER_ENGINE==='webkit'?webkit:chromium;
  browser=await engine.launch(engine===chromium?{args:['--no-sandbox'],...(process.env.LTM_CHROME?{executablePath:process.env.LTM_CHROME}:{})}:{});
  const failures=[];
  for(const [width,language,theme] of [[320,'da','light'],[390,'en','dark'],[768,'da','dark'],[1440,'en','light']]){
   const ctx=await browser.newContext({viewport:{width,height:900},hasTouch:width<800});
   const errors=[];
   await ctx.addCookies([fixture.admin]);
   await ctx.addInitScript(lang=>localStorage.setItem('ltm-language',lang),language);
   await ctx.route('**/*',r=>new URL(r.request().url()).origin===fixture.origin?r.continue():r.abort());
   const page=await ctx.newPage();page.on('pageerror',error=>errors.push(error.message));
   await page.goto(fixture.origin);
   await page.waitForFunction(()=>typeof state!=='undefined'&&state&&SaveStatus.kind==='saved');
   await page.evaluate(value=>Theme.set(value),theme);
   for(const [index,name] of pages){
    const viewport=await page.evaluate(async({index,name})=>{
     await Navigation.go(index);
     await new Promise(resolve=>requestAnimationFrame(resolve));
     const active=document.querySelector('[aria-current=page]');
     const main=document.querySelector('main');
     const wide=[...main.querySelectorAll('button,input,select,summary')].filter(el=>el.getClientRects().length&&el.getBoundingClientRect().right>innerWidth+2&&!el.closest('.tablewrap')).slice(0,4)
       .map(el=>el.getAttribute('aria-label')||el.textContent.trim().slice(0,60)||el.id);
     return {page,language:document.documentElement.lang,theme:document.documentElement.dataset.theme,
             width:innerWidth,documentWidth:document.documentElement.scrollWidth,
             mainWidth:main.scrollWidth,mainAvailable:main.clientWidth,wide,current:active?.dataset.navigation};
    },{index,name});
    if(viewport.page!==name||viewport.language!==language||viewport.theme!==theme||viewport.current!==index||
       viewport.documentWidth>width+1||viewport.mainWidth>viewport.mainAvailable+1||viewport.wide.length)
     failures.push({width,language,theme,name,viewport});
   }
   const contrast=await page.evaluate(()=>{
    const lum=color=>{
     const channels=color.match(/\d+(?:\.\d+)?/g).slice(0,3).map(Number)
       .map(component=>component/255).map(v=>v<=0.04045?v/12.92:((v+0.055)/1.055)**2.4);
     return channels[0]*0.2126+channels[1]*0.7152+channels[2]*0.0722;
    };
    const tokens=['--bg','--surface','--surface2','--text','--muted','--link'];
    const test=document.createElement('span');document.body.append(test);
    const values=Object.fromEntries(tokens.map(token=>{test.style.color='var('+token+')';return [token,lum(getComputedStyle(test).color)];}));
    test.remove();
    return Object.fromEntries(tokens.slice(3).flatMap(foreground=>tokens.slice(0,3).map(background=>{
     const f=values[foreground],b=values[background];return [foreground+'/'+background,(Math.max(f,b)+0.05)/(Math.min(f,b)+0.05)];
    })));
   });
   for(const [key,ratio] of Object.entries(contrast))assert.ok(ratio>=4.5,`${theme} ${key}: contrast ${ratio.toFixed(2)}`);
   // Real language switch patches controls in place, rather than clearing filters.
   await page.evaluate(()=>Navigation.go('1:3'));
   const owners=page.locator('[data-work-select=task-owner-filter]');
   await owners.selectOption('mine');
   const alternate=language==='da'?'en':'da';
   await page.evaluate(next=>{I18n.set(next);Navigation.localize();},alternate);
   assert.equal(await owners.inputValue(),'mine');
   assert.equal(await owners.locator('option:checked').innerText(),alternate==='en'?'My tasks':'Mine opgaver');
   await page.evaluate(next=>{I18n.set(next);Navigation.localize();},language);
   await page.evaluate(()=>Navigation.go('1:0'));
   const trigger=page.locator('.territoryCompact [data-action=detail]').first();
   await trigger.focus();await trigger.press('Enter');
   const dialog=page.locator('dialog[open]');
   await dialog.waitFor();
   const close=dialog.locator('.dialogClose');
   assert.ok(await close.getAttribute('aria-label'),'Dialog close has an accessible name');
   if(width<800)assert.ok((await close.boundingBox()).height>=44,'Touch dialog close target');
   assert.ok(await dialog.evaluate(node=>document.getElementById(node.getAttribute('aria-labelledby'))?.textContent.trim()));
   await close.focus();await page.keyboard.press('Shift+Tab');
   assert.ok(await dialog.evaluate(node=>node.contains(document.activeElement)),'Keyboard focus stays in the modal');
   await page.keyboard.press('Escape');
   await dialog.waitFor({state:'hidden'});
   assert.ok(await trigger.evaluate(n=>document.activeElement===n),'Keyboard focus returns to its original card action');
   assert.deepEqual(errors,[]);
   console.log(`D06 shell and card dialog: ${width}px / ${language} / ${theme}`);
   await ctx.close();
  }
  assert.deepEqual(failures,[]);
 }finally{await browser?.close();server.kill('SIGTERM');}
})().catch(error=>{console.error(error);process.exitCode=1;});
