const assert = require('node:assert/strict');
const { spawn } = require('node:child_process');
const { createInterface } = require('node:readline');
const path = require('node:path');
const { chromium } = require(process.env.PLAYWRIGHT_MODULE || 'playwright');

(async () => {
 const child = spawn('python3', [path.join(__dirname, 'fixtures/street_suggestions_server.py')]);
 child.stderr.pipe(process.stderr);
 let browser;
 try {
  const fixture = await new Promise((resolve, reject) => {
   const timer = setTimeout(() => reject(Error('Fixture timed out')), 15000);
   createInterface({input:child.stdout}).once('line', line => {
    clearTimeout(timer);
    try { resolve(JSON.parse(line)); } catch(error) { reject(error); }
   });
   child.once('exit', code => { clearTimeout(timer); reject(Error('Fixture exited '+code)); });
  });
  browser = await chromium.launch({headless:true, ...(process.env.LTM_CHROME ? {executablePath:process.env.LTM_CHROME} : {})});
  for (const width of [1440, 390, 320]) {
   const context = await browser.newContext({viewport:{width,height:850},locale:'da-DK'});
   await context.addCookies([fixture.cookie]);
   await context.addInitScript(() => localStorage.setItem('ltm-language','da'));
   const page = await context.newPage();
   page.setDefaultTimeout(8500);
   const unexpected = [];
   page.on('pageerror', err => unexpected.push(err.message));
   await page.goto(fixture.origin);
   await page.waitForFunction(() => typeof state !== 'undefined' && state);
   // Ignore the unrelated release recap shown once to a new fixture browser.
   const appDialog = page.locator('#dialog');
   if (await appDialog.isVisible()) await page.evaluate(() => closeDialog());
   const button = page.locator('#helpSearchOpen');
   assert.match(await button.innerText(),/Brug for hjælp/,await page.evaluate(()=>I18n.language()));
   const box = await button.boundingBox();
   assert.ok(box && box.x >= 0 && box.x + box.width <= width + 1, JSON.stringify(box));
   await button.click();
   const help = page.getByRole('dialog',{name:'Brug for hjælp?'});
   const input = help.getByRole('searchbox');
   assert.equal(await input.evaluate(el => el === document.activeElement), true);
   for (const query of ['ændr tiderne på forsiden', 'sidste 30 dage', 'statistikperiode', 'statistikperide']) {
    await input.fill(query);
    const top = help.locator('[data-help-topic]').first();
    assert.equal(await top.getAttribute('data-help-topic'),'statistics',query);
    assert.ok((await top.innerText()).includes('Gennemgange pr. måned'),query);
   }
   await input.fill('opdele et stort kort');
   assert.equal(await help.locator('[data-help-topic]').first().getAttribute('data-help-topic'),'split');
   await input.fill('fukzzxy');
   assert.match(await help.getByRole('status').innerText(),/Ingen vejledning/);
   await input.fill('<img src=x onerror=alert(1)>');
   assert.equal(await help.locator('img').count(),0);
   await page.keyboard.press('Escape');
   await help.waitFor({state:'hidden'});
   assert.equal(await button.evaluate(el => el === document.activeElement), true);
   if(width===1440){
    await page.locator('#nav [data-navigation="1:0"]').click();
    await button.click();
    await input.fill('statistikperiode');
    await help.getByRole('button',{name:'Åbn Redigér forside'}).click();
    const settings = appDialog.locator('#dashboardChartPeriod');
    await settings.waitFor();
    assert.deepEqual(await settings.locator('option').evaluateAll(options=>options.map(o=>o.value)),['service','calendar']);
    await page.keyboard.press('Escape');
    await page.evaluate(()=>I18n.set('en'));
    await page.locator('#helpSearchOpen').click();
    const english=page.getByRole('dialog',{name:'Need help?'});
    await english.getByRole('searchbox').fill('last 30 days');
    assert.equal(await english.locator('[data-help-topic]').first().getAttribute('data-help-topic'),'statistics');
   }
   assert.deepEqual(unexpected,[]);
   await context.close();
   console.log('Help search passed at '+width+'px');
  }
 } finally {
  await browser?.close();
  child.kill();
 }
})().catch(error => { console.error(error); process.exitCode = 1; });
