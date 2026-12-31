'use strict';
const assert=require('node:assert/strict'),path=require('node:path'),fs=require('node:fs'),{spawn}=require('node:child_process'),{createInterface}=require('node:readline');
const {chromium,webkit}=require(process.env.PLAYWRIGHT_MODULE||'playwright');
(async()=>{const child=spawn(process.env.PYTHON||'python3',[path.join(process.cwd(),'scripts/fixtures/d01_settings_server.py')],{stdio:['ignore','pipe','inherit']});let browser;
try{const fixture=await new Promise((resolve,reject)=>{let timer=setTimeout(()=>reject(Error('Fixture timeout')),15000);createInterface({input:child.stdout}).once('line',l=>{clearTimeout(timer);resolve(JSON.parse(l));});child.once('exit',c=>reject(Error('Fixture exited '+c)));});
const engine=process.env.LTM_BROWSER_ENGINE==='webkit'?webkit:chromium;browser=await engine.launch(engine===chromium?{args:['--no-sandbox'],...(process.env.LTM_CHROME?{executablePath:process.env.LTM_CHROME}:{})}:{ });
for(const lang of ['da','en'])for(const theme of ['light','dark'])for(const width of [390,1440]){
 const ctx=await browser.newContext({viewport:{width,height:900}}),errors=[],writes=[];await ctx.addCookies([fixture.admin]);await ctx.addInitScript(l=>localStorage.setItem('ltm-language',l),lang);await ctx.route('**/*',r=>{let u=new URL(r.request().url());if(u.origin!==fixture.origin)return r.abort();if(u.pathname==='/api/address-source/status')return r.fulfill({status:503,contentType:'application/json',body:JSON.stringify({error:'Fiktiv forbindelsesfejl'})});return r.continue();});
 const p=await ctx.newPage();p.on('pageerror',e=>errors.push(e.message));p.on('request',r=>{if(r.url().endsWith('/api/mutate')&&r.method()==='POST')writes.push(r.postDataJSON());});await p.goto(fixture.origin);await p.waitForFunction(()=>typeof state!=='undefined'&&state&&SaveStatus.kind==='saved');await p.evaluate(t=>Theme.set(t),theme);await p.evaluate(()=>Navigation.go('2:2'));
 await p.locator('[data-work=settings-tab][data-value=connections]').click();await p.locator('#addressSourceStatus').waitFor();await p.waitForFunction(()=>document.querySelector('#addressSourceStatus')?.textContent.includes('Fiktiv forbindelsesfejl'));assert.equal(await p.locator('#connection-backup').count(),1);assert.equal(await p.locator('[data-connection-backup=export]').count(),1);assert.equal(await p.locator('[data-connection-backup=restore]').count(),1);assert.equal(await p.locator('.driveConnectionPanel').evaluate(n=>!!(n.compareDocumentPosition(document.querySelector('#connection-backup'))&Node.DOCUMENT_POSITION_FOLLOWING)),true);
 await p.locator('[data-work=settings-tab][data-value=import]').click();for(const selector of ['[data-history-import=open]','[data-card-import=open]','[data-setup=ib-open]','[data-photo=open]'])assert.equal(await p.locator('#settings-import '+selector).count(),1);
 await p.locator('[data-work=settings-tab][data-value=data]').click();const panel=p.locator('#settings-data').locator('..');assert.equal(await panel.locator('[data-action=backup]').count(),1);assert.equal(await panel.locator('[data-action=readable-export]').count(),1);assert.equal(await panel.locator('#backupImport').count(),1);assert.equal(await panel.locator('#historySettingsForm').count(),1);assert.equal(await panel.locator('#backupHistory').count(),1);
 for(const a of ['backup','readable-export','cleanup'])assert.equal(await panel.locator('[data-action='+a+']').count(),1);
 if(process.env.LTM_BROWSER_OUTPUT&&lang==='da'&&theme==='light'&&width===1440){fs.mkdirSync(process.env.LTM_BROWSER_OUTPUT,{recursive:true});await p.screenshot({path:path.join(process.env.LTM_BROWSER_OUTPUT,'d02-data.png'),fullPage:true});}
 await p.locator('#backupImport').setInputFiles({name:'fictional-invalid.zip',mimeType:'application/zip',buffer:Buffer.from('not a backup')});await p.locator('#toast').waitFor({state:'visible'});assert.equal(await p.locator('#restoreApply').count(),0);assert.equal(writes.length,0);
 await p.locator('[data-work=settings-tab][data-value=connections]').click();
 assert.equal(await p.locator('#settings-sharing').count(),0);
 assert.equal(await p.locator('#driveConnection').count(),0);
 await p.locator('[data-share=toggle-drive]').click();
 await p.waitForFunction(()=>state.settings.drive_sharing_enabled===true&&SaveStatus.kind==='saved');
 await p.locator('#settings-sharing').waitFor({state:'visible'});assert.equal(await p.locator('#driveMapTransparency').count(),1);
 assert.equal(await p.locator('#connection-backup').count(),1);
 p.once('dialog',dialog=>dialog.accept());
 await p.locator('[data-share=toggle-drive]').click();
 await p.waitForFunction(()=>state.settings.drive_sharing_enabled===false&&SaveStatus.kind==='saved');
 assert.equal(await p.locator('#settings-sharing').count(),0);
 assert.equal(await p.locator('#driveConnection').count(),0);
 assert.deepEqual(errors,[]);await ctx.close();
}
const limited=await browser.newContext();await limited.addCookies([fixture.restricted]);await limited.route('**/*',r=>new URL(r.request().url()).origin===fixture.origin?r.continue():r.abort());const rp=await limited.newPage();await rp.goto(fixture.origin);await rp.waitForFunction(()=>typeof state!=='undefined'&&state);await rp.evaluate(()=>Navigation.go('2:2'));assert.equal(await rp.locator('[data-work=settings-tab][data-value=data]').count(),0);await rp.locator('[data-work=settings-tab][data-value=connections]').click();assert.equal(await rp.locator('#connection-backup').count(),1);assert.equal(await rp.locator('#externalDataForm').count(),0);await limited.close();
console.log(`D02 ${process.env.LTM_BROWSER_ENGINE||'chromium'}: connections, import, backup, export, recovery and sharing at 2 languages, 2 themes and 2 widths; denied profile, connection error and invalid backup passed.`);
}finally{await browser?.close();child.kill('SIGTERM');}})().catch(e=>{console.error(e);process.exitCode=1;});
