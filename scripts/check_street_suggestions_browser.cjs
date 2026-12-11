'use strict';
const assert=require('node:assert/strict'),path=require('node:path'),fs=require('node:fs'),{spawn}=require('node:child_process'),{createInterface}=require('node:readline');
const {chromium}=require(process.env.PLAYWRIGHT_MODULE||'playwright');
(async()=>{const child=spawn(process.env.PYTHON||'python3',[path.join(__dirname,'fixtures/street_suggestions_server.py')],{stdio:['ignore','pipe','inherit']});let browser;
 try{
  const fixture=await new Promise((resolve,reject)=>{const lines=createInterface({input:child.stdout}),timer=setTimeout(()=>reject(Error('Fixture timed out')),15000);lines.once('line',line=>{clearTimeout(timer);resolve(JSON.parse(line));});child.once('exit',code=>reject(Error('Fixture exited '+code)));});
  browser=await chromium.launch({args:['--no-sandbox'],...(process.env.LTM_CHROME?{executablePath:process.env.LTM_CHROME}:{})});
  const out=process.env.LTM_BROWSER_OUTPUT||'/tmp/ltm-street-suggestions';fs.mkdirSync(out,{recursive:true});
  for(const [index,language,width]of [[0,'en',390],[1,'da',1440]]){
   const context=await browser.newContext({viewport:{width,height:1000}});await context.addCookies([fixture.cookie]);await context.route('**/*',r=>{const u=new URL(r.request().url());if(u.hostname==='tile.openstreetmap.org')return r.abort();assert.equal(u.origin,fixture.origin);return r.continue();});
   const p=await context.newPage(),errors=[],writes=[],downloads=[];let keepDraft=false;
   p.setDefaultTimeout(15000);p.on('pageerror',e=>errors.push(e.stack||e.message));p.on('dialog',d=>keepDraft?d.dismiss():d.accept());p.on('request',r=>{if(r.url().endsWith('/api/geo/download'))downloads.push(r.url());if(r.url().endsWith('/api/mutate')&&r.method()==='POST')writes.push(r.postDataJSON());});
   await p.goto(fixture.origin);await p.waitForFunction(()=>typeof state!=='undefined'&&state&&SaveStatus.kind==='saved');
   if(await p.locator('[data-profile=welcome-done]').count())await p.locator('[data-profile=welcome-done]').click();
   
   console.log('Manual Excel flow',language);
   await p.evaluate(async language=>{I18n.set(language);closeDialog();await SetupUI.open(4);},language);
   await p.locator('[data-card-import=open]').click();
   let mappingRoot;
   async function file(selector,name,data){mappingRoot=selector==='#cardImportFile'?'#cardImportMapping':'#setupIBMapping';await p.locator(selector).setInputFiles({name,mimeType:'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',buffer:Buffer.from(data,'base64')});await p.locator(mappingRoot+' [data-column-change=sheet], '+mappingRoot+' [data-column-change=field]').first().waitFor();const sheets=p.locator(mappingRoot+' [data-column-change=sheet]');if(await sheets.count()&&!await sheets.inputValue())await sheets.selectOption('Import');await p.locator(mappingRoot+' [data-column-change=field]').first().waitFor();}
   async function fields(keys){for(let i=0;i<keys.length;i++)await p.locator(`${mappingRoot} [data-column-change=field][data-column-index="${i}"]`).selectOption(keys[i]);}
   await file('#cardImportFile','manual-front.xlsx',fixture.fronts[index]);await fields(['card','road','number','count']);
   await p.locator(mappingRoot+' [data-column-preview]').click();await p.locator('#cardImportConfirm').waitFor();
   assert.equal(await p.evaluate(()=>state.cards.some(c=>c.number.startsWith('M'))),index>0,'Front preview does not create a card');
   await p.locator('#cardImportConfirm').fill('IMPORTÉR KORT');await p.locator('[data-card-import=apply]').click();console.log('Front submitted',language);await p.waitForFunction(number=>state.cards.some(c=>c.number===number),'M'+index);
   await p.waitForFunction(()=>!document.querySelector('#dialog').open&&SaveStatus.kind==='saved');
   const manualId=await p.evaluate(number=>state.cards.find(c=>c.number===number).id,'M'+index);
   await p.evaluate(async()=>{closeDialog();await SetupUI.open(4);});assert.equal(await p.locator('#setupIBMode').inputValue(),'manual');
   await file('#setupIBFile','manual-back.xlsx',fixture.backs[index]);await fields(['card','road','number','date']);
   await p.locator(mappingRoot+' [data-column-preview]').click();await p.locator('#setupIBConfirm').waitFor();assert.equal(await p.evaluate(()=>SetupUI.ib.errors),0);
   // Changing the linking policy invalidates an already displayed approval.
   await p.locator('#setupIBMode').selectOption('local');assert.equal(await p.locator('#setupIBConfirm').count(),0);
   await p.locator('#setupIBMode').selectOption('manual');await p.locator(mappingRoot+' [data-column-preview]').click();await p.locator('#setupIBConfirm').waitFor();
   await p.locator('#setupIBWarnings').check();await p.locator('#setupIBConfirm').fill('IMPORTÉR IB');await p.locator('[data-setup=ib-apply]').click();console.log('Back submitted',language,await p.locator('#setupError').innerText());
   await p.waitForFunction(id=>state.ib.some(i=>i.card_id===id),manualId);
   const manual=await p.evaluate(id=>({card:card(id),ib:state.ib.find(i=>i.card_id===id),front:frontHTML(card(id)),back:backHTML(card(id))}),manualId);
   assert.ok(!manual.card.address_ids?.length&&!manual.card.geo_addresses?.length);assert.ok(!manual.ib.address_id);
   assert.equal(manual.card.addresses[0].numbers,index===0?'hele vejen':'23-25 & 24-26');assert.ok(manual.front.includes(index===0?'hele vejen':'23-25 &amp; 24-26'));
   assert.equal(manual.ib.date_text,index===0?'marts 2024':'2024');assert.ok(manual.back.includes(manual.ib.date_text));assert.equal(downloads.length,0,'Front/back import needs no DAR download');
   await p.evaluate(id=>{closeDialog();openDialog(frontHTML(card(id))+backHTML(card(id)));},manualId);await p.screenshot({path:path.join(out,`manual-front-back-${language}-${width}.png`),fullPage:true});await p.evaluate(()=>closeDialog());
   // An imported manual line can be linked later to one explicit address on this card.
   const linkId='later-link-'+index;
   await p.evaluate(async({id,linkId,index})=>{await mutate('geo.import',{records:[{id:linkId,entity:'address',road:'Manual road '+index,number:index===0?'1A':'23',postcode:'9999',lng:10,lat:55,count:1,type:'Hus'}],source:'Fictional local data',label:'Explicit later address'});await mutate('geo.assign',{card_id:id,address_ids:[linkId]});const i=state.ib.find(i=>i.card_id===id);IBUI.open(i.id,id);},{id:manualId,linkId,index});
   await p.locator('#ibAddressPick').selectOption(linkId);await p.locator('#ibForm button:not([type=button])').click();
   await p.waitForFunction(({id,linkId})=>state.ib.some(i=>i.id===id&&i.address_id===linkId),{id:manual.ib.id,linkId});
   assert.equal(await p.evaluate(id=>state.ib.find(i=>i.id===id).date_text,manual.ib.id),manual.ib.date_text);
   await p.evaluate(({id,language})=>{I18n.set(language);closeDialog();GeoUI.openCard(id);},{id:fixture.cards[index],language});
   const expected=index===0?['1','3','5','7']:['23','24','25','26'];

   await p.waitForSelector('[data-geo=street-lines]');const before=await p.evaluate(id=>JSON.stringify(card(id)),fixture.cards[index]);writes.length=0;
   await p.locator('[data-geo=street-lines]').click();await p.locator('[name=postcode_0]').fill('9999');
   await p.locator('#streetSuggestionForm button:not([type=button])').click();
   await p.waitForFunction(()=>GeoUI.ids.size===4&&GeoUI.dirty&&GeoUI.streetApproval!==null);
   assert.deepEqual(await p.evaluate(()=>GeoUI.chosen().map(a=>a.number).sort()),expected);
   assert.equal(await p.evaluate(id=>JSON.stringify(card(id)),fixture.cards[index]),before,'Download and preview do not modify the card');
   assert.equal(writes.filter(w=>w.action==='geo.assign').length,0);
   assert.ok(await p.evaluate(()=>document.documentElement.scrollWidth<=innerWidth+1));
   await p.screenshot({path:path.join(out,`street-preview-${language}-${width}.png`),fullPage:true});
   await p.locator('#geoSelection [data-geo=save]').click();await p.locator('[data-geo=confirm-save]').click();
   await p.waitForFunction(id=>card(id).address_ids?.length===4&&SaveStatus.kind==='saved',fixture.cards[index]);
   assert.equal(writes.filter(w=>w.action==='geo.assign').length,1);assert.equal(await p.evaluate(id=>card(id).front_revision,fixture.cards[index]),true);
   for(const wording of ['2024','marts 2024']){
    await p.evaluate(id=>{closeDialog();IBUI.open(null,id);},fixture.cards[index]);
    await p.locator('#ibForm [name=road]').fill('Fictional road '+index);await p.locator('#ibForm [name=number]').fill(wording==='2024'?expected[0]:expected[1]);
    await p.locator('#ibForm [name=date_text]').fill(wording);await p.locator('#ibForm button:not([type=button])').click();
    await p.waitForFunction(({id,wording})=>state.ib.some(i=>i.card_id===id&&i.date_text===wording&&i.date===''),{id:fixture.cards[index],wording});
   }
   const text=await p.evaluate(id=>backHTML(card(id)),fixture.cards[index]);assert.ok(text.includes('marts 2024')&&text.includes('2024'));
   // Compare all IB rows, then keep one manual line and apply only the other.
   const batch=await p.evaluate(async ({id,index,numbers})=>{
    const result=[];
    for(const number of numbers){
     await mutate('ib.save',{card_id:id,road:'fictional Road '+index,number,date_text:'2025'});
     result.push(state.ib.find(i=>i.card_id===id&&i.number===number).id);
    }
    detail(id,'IB-bagside');
    return result;
   },{id:fixture.cards[index],index,numbers:expected.slice(2)});
   await p.locator('[data-ib-bulk-suggest]').click();
   const bulk=p.locator('#ibBulkForm');
   await bulk.waitFor();
   assert.deepEqual(await bulk.locator('th').allTextContents(),language==='en'?['Current address','DAR suggestion']:['Nuværende adresse','DAR-forslag']);
   assert.equal(await bulk.locator('tbody tr').count(),4);
   assert.equal(await bulk.locator('input:checked').count(),2);
   assert.ok(await p.evaluate(()=>{const dialog=document.querySelector('#dialog');return dialog.scrollWidth<=dialog.clientWidth+1;}));
   await bulk.locator(`input[value="${batch[0]}"]`).uncheck();
   assert.equal(await bulk.locator('input:checked').count(),1);
   await bulk.locator('button.primary').click();
   await p.locator('[data-ib-bulk-suggest]').waitFor();
   assert.deepEqual(await p.evaluate(ids=>ids.map(id=>{const i=state.ib.find(row=>row.id===id);return [i.road,!!i.address_id,i.date_text];}),batch),
    [['fictional Road '+index,false,'2025'],['Fictional road '+index,true,'2025']]);
   assert.equal(writes.filter(w=>w.action==='ib.bulk.apply').length,1);
   // DAR text and both free-text supplements share the same S-12 print line.
   const id=fixture.cards[index];
   await p.evaluate(id=>{closeDialog();detail(id);},id);
   await p.locator('[data-action=edit-card]').click();
   const beforeLabels=await p.evaluate(id=>JSON.stringify(card(id).geo_addresses),id);
   await p.locator('#cardForm [data-action=front-labels]').click();
   const form=p.locator('#frontLabelsForm'),row=form.locator('.frontLabelRow').first();
   const street=row.locator('[data-key=road]'),numbers=row.locator('[data-key=numbers]');
   assert.match(await row.innerText(),/DAR · Fictional road/);
   assert.equal(await street.inputValue(),'');
   assert.equal(await numbers.inputValue(),'');
   await street.fill('Side entrance');
   await numbers.fill('Gate B');
   keepDraft=true;
   await p.locator('#dialog .dialogClose').click();
   assert.equal(await form.isVisible(),true,'Declining close must keep the front label editor open');
   const [reloadWarning]=await Promise.all([
    p.waitForEvent('dialog'),
    p.evaluate(()=>{setTimeout(()=>location.reload(),0);})
   ]);
   assert.equal(reloadWarning.type(),'beforeunload');
   assert.equal(await street.inputValue(),'Side entrance');
   assert.equal(await numbers.inputValue(),'Gate B');
   keepDraft=false;
   await form.locator('button.primary').click();
   const front=p.locator('#dialog .cardDisplay:not(#frontLabelPreview) .cardPreview .streets');
   await front.waitFor();
   assert.match(await front.innerText(),/Fictional road .* – Side entrance – Gate B/);
   const streetRows=await front.locator(':scope > div > span:first-child').allTextContents();
   assert.equal(streetRows.length,1);
   assert.match(streetRows[0],index===0?/1-7 \(odd\)/:/23-25 & 24-26/);
   const printed=await p.evaluate(id=>printDocument([card(id)],'front',{...defaultPrintProfile('front'),mode:'full',form_language:I18n.language()}),id);
   assert.match(printed,/Fictional road .* – Side entrance – Gate B/);
   const image=await p.evaluate(async id=>{
    const raster=MapExport.raster;
    let labels;
    MapExport.raster=svg=>{
     labels=[...new DOMParser().parseFromString(svg,'image/svg+xml').querySelectorAll('text')].map(n=>n.textContent);
     return raster.call(MapExport,svg);
    };
    try{
     const blob=await printFrontImage(card(id),{profile:{form_language:I18n.language()}});
     return {type:blob.type,labels:labels.join(' ')};
    }finally{MapExport.raster=raster;}
   },id);
   assert.equal(image.type,'image/png');
   assert.match(image.labels,/Fictional road .* – Side entrance – Gate B/);
   assert.equal(await p.evaluate(id=>JSON.stringify(card(id).geo_addresses),id),beforeLabels);
   await p.reload();
   await p.waitForFunction(id=>state?.cards?.some(c=>c.id===id&&c.front_addresses?.[0]?.extra_numbers==='Gate B'),id);
   await p.evaluate(id=>detail(id),id);
   await p.locator('#dialog [data-action=front-labels]').click();
   assert.equal(await street.inputValue(),'Side entrance');
   assert.equal(await numbers.inputValue(),'Gate B');
   await street.fill('');
   await form.locator('button.primary').click();
   await front.waitFor();
   assert.match(await front.innerText(),/Fictional road .* – Gate B/);
   assert.doesNotMatch(await front.innerText(),/Side entrance/);
   await p.locator('#dialog [data-action=front-labels]').click();
   await row.locator('[data-front-reset]').click();
   await form.locator('button.primary').click();
   await front.waitFor();
   assert.match(await front.innerText(),/Fictional road/);
   assert.doesNotMatch(await front.innerText(),/Gate B/);
   const blocked=fixture.blocked_cards[index], ignoredNumber=index===0?'2':'22';
   await p.evaluate(async ({blocked,ignoredId})=>{
    closeDialog();
    await mutate('ignore.save',{address_id:ignoredId,reason:'Fictional test'});
    GeoUI.openCard(blocked);
   },{blocked,ignoredId:'Fictional road '+index+ignoredNumber});
   const blockedBefore=await p.evaluate(()=>JSON.stringify({card:card(GeoUI.target),ids:[...GeoUI.ids],polygon:GeoUI.polygon,dirty:GeoUI.dirty}));
   writes.length=0;
   await p.locator('[data-geo=street-lines]').click();
   await p.locator('[name=postcode_0]').fill('9999');
   await p.locator('#streetSuggestionForm button:not([type=button])').click();
   const dialogs=p.locator('#dialog');
   const heading=language==='da'?'Adresser, der stopper DAR-forslaget':'Addresses blocking the DAR suggestion';
   await dialogs.getByRole('heading',{name:heading}).waitFor();
   const entries=dialogs.locator('li');
   assert.equal(await entries.count(),2);
   const conflicts=await entries.allTextContents();
   assert.ok(conflicts.some(line=>line.includes('Fictional road '+index+' '+expected[0])&&line.includes((language==='da'?'Ligger allerede på kort ':'Already on card ')+'F'+index)));
   assert.ok(conflicts.some(line=>line.includes('Fictional road '+index+' '+ignoredNumber)&&line.includes(language==='da'?'Markeret Se bort fra':'Marked as ignored')));
   await dialogs.getByRole('button',{name:language==='da'?'Tilbage til kortet':'Back to the map'}).click();
   assert.equal(await p.evaluate(()=>page),'Kortopsætning');
   assert.equal(await p.evaluate(()=>JSON.stringify({card:card(GeoUI.target),ids:[...GeoUI.ids],polygon:GeoUI.polygon,dirty:GeoUI.dirty})),blockedBefore);
   assert.ok(writes.every(write=>write.action==='geo.preview'),'Showing the blocked proposal writes nothing to the card');
   assert.ok(await p.evaluate(()=>document.documentElement.scrollWidth<=innerWidth+1));
   // A real save shortens only the chosen side and keeps street grouping.
   const rangeCard=fixture.range_cards[index];
   const visibleRange='3-67 & 2 & 8';
   const sharedRange=visibleRange;
   const sourceData=id=>p.evaluate(id=>{
    const c=card(id);
    return {geo:c.geo_addresses,ids:c.address_ids,addresses:c.addresses,
     rows:c.front_addresses.map(r=>({numbers:r.numbers,count:r.count,source_ids:r.source_ids}))};
   },id);
   const rangeSource=await sourceData(rangeCard.id);
   await p.evaluate(id=>detail(id),rangeCard.id);
   assert.equal(await p.locator('#dialog .cardQR').count(),1,'Fixture starts with a shared PDF');
   await p.locator('#dialog [data-action=front-labels]').click();
   const evenStyle=form.locator('#frontNumberStyle0'),oddStyle=form.locator('#frontNumberStyle1');
   assert.equal(await evenStyle.inputValue(),'exact');
   assert.equal(await oddStyle.inputValue(),'exact');
   const live=p.locator('#frontLabelPreview .streets');
   const previousWrites=writes.filter(w=>w.action==='card.front_labels.save').length;
   assert.match(await live.innerText(),/3 & 7-9 & 15 & 25 & 67 & 2 & 8/);
   await oddStyle.selectOption('range');
   assert.equal(await evenStyle.inputValue(),'exact');
   assert.ok((await live.innerText()).includes(visibleRange),'Live preview keeps both intervals without redundant parity markers');
   assert.ok((await form.locator('[data-front-current]').nth(1).innerText()).includes(index===0?'3–67 (odd)':'3–67 (ulige)'));
   assert.equal(writes.filter(w=>w.action==='card.front_labels.save').length,previousWrites);
   assert.equal(await p.evaluate(id=>card(id).front_addresses[1].number_style,rangeCard.id),'exact');
   await p.locator('#dialog [data-action=close]').first().click();
   await p.evaluate(id=>detail(id),rangeCard.id);
   await p.locator('#dialog [data-action=front-labels]').click();
   assert.equal(await oddStyle.inputValue(),'exact');
   await oddStyle.selectOption('range');
   assert.ok((await live.innerText()).includes(visibleRange),'Live preview keeps both intervals without redundant parity markers');
   await form.locator('button.primary').click();
   await front.waitFor();
   assert.deepEqual(await front.locator(':scope > div > span:first-child').allTextContents(),['Fiktiv intervalvej '+index+' '+visibleRange]);
   assert.ok((await front.innerText()).includes(language==='en'?'8 visits':'8 besøg'));
   assert.doesNotMatch(await front.innerText(),/\((odd|even|ulige|lige)\)/);
   assert.deepEqual(await sourceData(rangeCard.id),rangeSource,'Saving a range preserves exact intervals, visits and address selection');
   assert.equal(await p.locator('#dialog [data-share=update]').getAttribute('data-id'),rangeCard.id);
   const sharedStreet=await p.evaluate(async id=>{
    const recipe=await(await api('/api/share/prepare',{card_id:id})).json();
    return frontRows(recipe.card)[0].label;
   },rangeCard.id);
   assert.equal(sharedStreet,'Fiktiv intervalvej '+index+' '+sharedRange);
   const rangePrint=await p.evaluate(id=>printDocument([card(id)],'front',{...defaultPrintProfile('front'),mode:'full',form_language:I18n.language()}),rangeCard.id);
   assert.ok(rangePrint.includes(visibleRange.replaceAll('&','&amp;')),'Printed front keeps both intervals without redundant parity markers');
   await p.reload();
   await p.waitForFunction(id=>state?.cards?.some(c=>c.id===id&&c.front_addresses.some(row=>row.number_style==='range')),rangeCard.id);
   assert.deepEqual(await p.evaluate(id=>card(id).geo_addresses.map(a=>a.number).sort(),rangeCard.id),rangeCard.addresses);
   await p.evaluate(id=>detail(id),rangeCard.id);
   await p.locator('#dialog [data-action=front-labels]').click();
   assert.equal(await oddStyle.inputValue(),'range');
   assert.equal(await evenStyle.inputValue(),'exact','The opposite side keeps its saved exact display');
   assert.deepEqual(await sourceData(rangeCard.id),rangeSource,'Reload retains original intervals, visits and selected addresses');
   assert.ok((await live.innerText()).includes(visibleRange));
   await oddStyle.selectOption('exact');
   await form.locator('button.primary').click();
   await front.waitFor();
   assert.match(await front.innerText(),/3 & 7-9 & 15 & 25 & 67 & 2 & 8/);
   // Real saves and reloads on pure odd/even streets retain their marker in both languages.
   for(const pure of fixture.parity_cards){
    const original=await sourceData(pure.id);
    const marker=language==='en'?pure.side:(pure.side==='odd'?'ulige':'lige');
    const expected=pure.range+' ('+marker+')';
    await p.evaluate(id=>detail(id),pure.id);
    await p.locator('#dialog [data-action=front-labels]').click();
    await form.locator('#frontNumberStyle0').selectOption('range');
    assert.ok((await live.innerText()).includes(expected),'Pure street preview retains its parity marker');
    await form.locator('button.primary').click();
    await front.waitFor();
    assert.ok((await front.innerText()).includes(expected));
    assert.ok((await front.innerText()).includes(language==='en'?'6 visits':'6 besøg'));
    const printed=await p.evaluate(id=>printDocument([card(id)],'front',{...defaultPrintProfile('front'),mode:'full',form_language:I18n.language()}),pure.id);
    assert.ok(printed.includes(expected),'Pure street print retains its parity marker');
    assert.deepEqual(await sourceData(pure.id),original);
    await p.reload();
    await p.waitForFunction(id=>state?.cards?.some(c=>c.id===id&&c.front_addresses[0].number_style==='range'),pure.id);
    assert.deepEqual(await sourceData(pure.id),original);
    await p.evaluate(id=>detail(id),pure.id);
    await front.waitFor();
    assert.ok((await front.innerText()).includes(expected),'Reload retains pure parity and range choice');
   }
   // A missing DAR road must show exactly which requested line and range failed,
   // without presenting any single house number as if DAR had identified it.
   await p.evaluate(({id,language})=>{closeDialog();I18n.set(language);GeoUI.openCard(id);},{id:fixture.failed_card,language});
   await p.locator('[data-geo=street-lines]').click();await p.locator('[name=postcode_0]').fill('9999');
   const beforeFailedWrites=writes.filter(w=>w.action==='geo.assign').length;
   await p.locator('#streetSuggestionForm button:not([type=button])').click();
   await p.waitForFunction(()=>!GeoUI.busy&&!StreetSuggestions.pending&&document.querySelector('#geoDownloadStatus')?.textContent?.includes('Unlisted <Test> Way'));
   const errorText=await p.locator('#geoDownloadStatus').innerText();
   for(const expected of ['F-ERR','Unlisted <Test> Way','9999','11–19'])assert.ok(errorText.includes(expected),'Missing error context: '+expected);
   assert.match(errorText,language==='da'?/Husnumrene er fra vejlisten/:/DAR has not identified a specific incorrect house number/);
   assert.equal(await p.locator('#geoDownloadStatus').evaluate(n=>n.hidden),false,'The error remains visible');
   assert.equal(await p.locator('#geoDownloadStatus Test').count(),0,'Escaped street name must not become an HTML element');
   assert.equal(await p.evaluate(id=>card(id).address_ids?.length||0,fixture.failed_card),0,'Failed request cannot save card');
   assert.equal(writes.filter(w=>w.action==='geo.assign').length,beforeFailedWrites);
   await p.locator('[data-geo=street-lines]').click();await p.locator('[name=postcode_0]').fill('9999');
   await p.evaluate(()=>closeDialog());
   assert.deepEqual(errors,[]);await context.close();
  }
  console.log(JSON.stringify({ok:true,real_server:true,languages:['en','da'],widths:[390,1440],preview_without_card_write:true,one_confirmed_save:true,manual_excel_front_and_back_without_dar:true,explicit_later_link:true,manual_year_and_month_year_preserved:true}));
 }finally{if(browser)await browser.close();child.kill('SIGTERM');}
})().catch(error=>{console.error(error);process.exitCode=1;});
