// Offline Chromium verification. Install Playwright as a development tool, never in the app.
// PLAYWRIGHT_MODULE=/path/to/playwright node scripts/check_geo_browser.cjs
'use strict';
const assert=require('node:assert/strict'),fs=require('node:fs'),path=require('node:path');
const {chromium}=require(process.env.PLAYWRIGHT_MODULE||'playwright');
const root=path.resolve(__dirname,'../distrikt/app'),out=process.env.LTM_BROWSER_OUTPUT;
const points=[[10,55],[10.01,55],[10.01,55.01],[10,55.01]];
const state={revision:'fictional-r1',today:'2026-10-17',version:'fictional',boundary_report:{visits:2,ib:0},cards:[{id:'c1',number:'101',area_id:'a',kind:'By',name:'Vejnavn <fictional>',address_ids:['a1'],geo_polygon:points,addresses:[{road:'Vejnavn',from:'1',count:1,type:'Hus'}],temporary:false,map_color:'#477596'}],areas:[{id:'a',name:'Vejnavn <fictional>'}],publishers:[],loans:[],completions:[],ib:[],ignored:[],notes:[],tasks:[],visits:[],recovery:[],maps:[],settings:{congregation:'Fiktiv menighed',folder_minimum:30,rural_mode:'manual',rural_minimum:5,onboarding:{completed:true}}};
const geo={addresses:[{id:'a1',road:'Vejnavn',number:'1',postcode:'9999',label:'Vejnavn 1',type:'Hus',count:1,lng:10.002,lat:55.002},{id:'a2',road:'Vejnavn',number:'2',postcode:'9999',label:'Vejnavn 2',type:'Hus',count:1,lng:10.004,lat:55.004}],buildings:[],roads:[],info:{addresses:2,buildings:0,roads:0},status:{a1:{card_id:'c1',card_number:'101'}},main_boundary:{points}};
const png=Buffer.from('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+/l9sAAAAASUVORK5CYII=','base64');
(async()=>{
 const browser=await chromium.launch({args:['--no-sandbox'],...(process.env.LTM_CHROME?{executablePath:process.env.LTM_CHROME}:{})});try{
 for(const width of [320,390,768,1440]){
  const context=await browser.newContext({viewport:{width,height:900}}),page=await context.newPage(),errors=[],writes=[],storedState=structuredClone(state),storedGeo=structuredClone(geo);let suggestionStatus=null,dropCardReply=false,acceptDialogs=true,holdAdminPreview=false,releaseAdminPreview,releaseRestore,holdRestructurePreview=true,releaseRestructurePreview,releaseRestructureApply,failNextGeo=false,readableFinished=0,readableImages=0,readableFronts=0,readableBacks=0;page.on('pageerror',e=>errors.push(e.stack||e.message));page.on('dialog',dialog=>acceptDialogs?dialog.accept():dialog.dismiss());
  await context.route('**/*',async route=>{const u=new URL(route.request().url());if(u.hostname==='tile.openstreetmap.org')return route.fulfill({contentType:'image/png',body:png});assert.equal(u.hostname,'ltm.test','No external requests');
   const json=data=>route.fulfill({contentType:'application/json',body:JSON.stringify(u.pathname==='/api/mutate'?{...data,revision:storedState.revision}:data)});
   if(u.pathname==='/api/state')return json(storedState);if(u.pathname==='/api/geo'){if(failNextGeo){failNextGeo=false;return route.abort('connectionreset');}return json(storedGeo);}if(u.pathname==='/api/map')return json({image:''});if(u.pathname==='/api/geo/job')return json({status:'idle'});if(u.pathname==='/api/update-check')return json(null);if(u.pathname==='/api/ping')return json({ok:true});
   if(u.pathname==='/api/geo/suggest')return json({suggestions:[]});
   if(u.pathname==='/s13-background.jpg')return route.fulfill({path:path.resolve(root,'../templates/S-13-background.jpg')});
   if(u.pathname==='/s13-background-en.jpg')return route.fulfill({path:path.resolve(root,'../templates/S-13-E-background.jpg')});
   if(u.pathname==='/s12-template.png')return route.fulfill({path:path.resolve(root,'../templates/S-12-source.png')});
   if(u.pathname==='/s12-template-en.png')return route.fulfill({path:path.resolve(root,'../templates/S-12-E-source.png')});
   if(u.pathname==='/api/connections/drive')return json({connected:false,account:''});if(u.pathname==='/api/share/status')return json({connected:true,account:'Account <fictional>',cards:[{card_id:'c1',number:'101',status:'ready',file_id:'FICTIONAL_FILE',front_url:'https://example.invalid/FICTIONAL',url:'https://example.invalid/FICTIONAL'}]});
   if(u.pathname==='/api/share/prepare')return json({card:state.cards[0],members:geo.addresses,fingerprint:'FICTIONAL_HASH',render_revision:2});
   if(u.pathname==='/api/share/publish'){const data=route.request().postDataJSON();assert.deepEqual(Object.keys(data).sort(),['card_id','fingerprint','png','render_revision','request_id']);assert.match(data.request_id,/^ltm-[a-z0-9-]+$/,'One publish attempt carries a stable idempotency key');assert.match(data.png,/^data:image\/png;base64,/);writes.push({action:'FAKE_SHARE_PUBLISH',data});return json({});}
   if(u.pathname==='/api/share/qr')return route.fulfill({contentType:'image/svg+xml',body:'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 100 100"><rect width="100" height="100" fill="white"/><text x="5" y="50">Fictional</text></svg>'});
   if(u.pathname==='/api/address-source/status')return json({configured:false});
   if(u.pathname==='/api/address-source/diagnose'){assert.deepEqual(route.request().postDataJSON(),{});return json({status:'COMPLETE',probes:[{entity:'DAR_NavngivenVej',variant:'plain',status:'ACCEPTED'},{entity:'DAR_Husnummer',variant:'batch',status:'GQL-REJECTED',codes:['HC0011'],terms:['aliases','arguments','complexity','supported']}]});}
   if(u.pathname==='/api/export/readable/prepare')return json({token:'FICTIONAL_READABLE',revision:storedState.revision,fronts:['c1'],cards:[{card:{id:'c1',number:'101',geo_polygon:points,map_color:'#477596'},name:'Fiktivt eksportkort',members:[geo.addresses[0]]}]});
   if(u.pathname==='/api/export/readable/image'){const data=route.request().postDataJSON();assert.equal(data.token,'FICTIONAL_READABLE');assert.equal(data.card_id,'c1');assert.match(data.png,/^data:image\/png;base64,/);if(data.side==='front')readableFronts++;
    else if(data.side==='back'){
     readableBacks++;assert.equal(data.page,0);assert.equal(data.pages,1);
     const raw=Buffer.from(data.png.slice('data:image/png;base64,'.length),'base64');
     assert.deepEqual([raw.readUInt32BE(16),raw.readUInt32BE(20)],[1560,2200],'IB image must keep the portrait canonical layout');
    }else readableImages++;return json({ok:true});}
   if(u.pathname==='/api/export/readable/cancel')return json({ok:true});
   if(u.pathname==='/api/export/readable/finish'){assert.equal(readableImages,1);assert.equal(readableFronts,1);assert.equal(readableBacks,1);readableFinished++;return route.fulfill({contentType:'application/zip',body:Buffer.from('PK-FICTIONAL-READABLE')});}
   if(u.pathname==='/api/restore/preview')return json({token:'FICTIONAL_RESTORE',warning:'Fictional backup review',counts:{cards:1}});
   if(u.pathname==='/api/restore/apply'){const data=route.request().postDataJSON();assert.equal(data.token,'FICTIONAL_RESTORE');writes.push({action:'FAKE_RESTORE_APPLY',data});await new Promise(resolve=>releaseRestore=resolve);storedState.revision+='-restored';return json({safety_backup:'FICTIONAL-safety.zip'});}
   if(u.pathname==='/api/mutate'){const body=route.request().postDataJSON();writes.push(body);
    if(body.action==='card.save'){assert.equal(Object.hasOwn(body.data,'_revision'),false);const {_revision,...update}=body.data;storedState.cards[0]={...storedState.cards[0],...update};storedState.revision+='-card-accepted';if(dropCardReply){dropCardReply=false;return route.abort('connectionreset');}return json({result:storedState.cards[0]});}
    if(body.action==='card.bulk.preview'){if(holdAdminPreview)await new Promise(resolve=>releaseAdminPreview=resolve);const d=body.data,numbers=d.numbering_mode==='range'?Array.from({length:Number(d.range_end)-Number(d.range_start)+1},(_,i)=>(d.range_prefix||'')+String(Number(d.range_start)+i).padStart(Number(d.range_digits), '0')):d.numbers.split(/[\s,]+/).filter(Boolean);return json({result:{count:numbers.length,numbers,duplicates:[],expected:'FICTIONAL_ADMIN_REVIEW'}});}
    if(body.action==='card.restructure.preview'){if(holdRestructurePreview)await new Promise(resolve=>releaseRestructurePreview=resolve);return json({result:{expected:'FICTIONAL_RESTRUCTURE',numbers:['101'],moving:body.data.address_ids.length,remaining:1,warning:'Fictional restructuring review'}});}
    if(body.action==='card.restructure.apply'){assert.equal(body.data.confirm,'ÆNDR KORT');assert.equal(body.data.expected,'FICTIONAL_RESTRUCTURE');storedState.cards.push({...storedState.cards[0],id:'c2',number:body.data.number,name:body.data.name});storedState.revision+='-restructured';await new Promise(resolve=>releaseRestructureApply=resolve);return json({result:{id:'c2'}});}
    if(body.action==='setup.apply'){assert.equal(body.data.confirm,'OPRET KORT');assert.equal(Object.hasOwn(body.data,'_revision'),false);storedState.cards.push({...storedState.cards[0],id:'c3',number:body.data.cards[0].number,name:body.data.cards[0].name});storedState.revision+='-setup-created';failNextGeo=true;return json({result:{count:1}});}
    if(body.action==='geo.preview'&&body.data.suggest_outline&&suggestionStatus){
     assert.deepEqual(body.data.address_ids,['a1']);assert.equal(body.data.card_id,'c1');
     return json({result:{addresses:[geo.addresses[0]],ignored:[],retired:[],conflicts:[],
      outline:suggestionStatus==='crossing'?points:[],outline_expected:'fictional-signature',outline_status:suggestionStatus}});
    }
    if(body.action==='geo.boundary'||body.action==='geo.main.save'){assert.equal(Object.hasOwn(body.data,'_revision'),false);storedState.revision+='-saved';if(body.action==='geo.boundary')storedState.cards[0].geo_polygon=body.data.polygon;else storedGeo.main_boundary.points=body.data.points;return json({result:{}});}
    if(body.action==='geo.main.import.preview')return json({result:{format:'KML',boundaries:[{name:'Vejnavn <fictional>',points},{name:'Other',points:points.map(([x,y])=>[x+.001,y])},{name:'Invalid',error:'Fictional error'}],skipped:1}});
    if(body.action==='setup.preview'){if(Number(body.data.target)===0)return route.fulfill({status:400,contentType:'application/json',body:JSON.stringify({error:'Besøg pr. kort skal være mellem 1 og 1000.',ui_error:{key:'{label} skal være mellem {low} og {high}.',params:{label:'Besøg pr. kort',low:1,high:1000}}})});return json({result:{token:'FICTIONAL_PLAN',cards:[{key:'new1',number:'F101',name:'Name <fictional>',area_name:'Områdenavn <fictional>',kind:'Land',visits:2,address_ids:['a1','a2'],polygon:points}],visits:2,excluded:{},uncovered:0}});}
    if(body.action==='setup.ib.inspect')return json({result:{width:2,rows:2,columns:[{index:0,label:'vejnavn'},{index:1,label:'husnummer'}],fields:[{key:'road',label:'Vejnavn',required:true},{key:'number',label:'Husnummer / interval',required:true}],sample:[{line:2,values:['Private <fictional>','1']}],issues:[]}});
    if(body.action==='setup.ib.preview')return json({result:{token:'FICTIONAL_IB',new:1,existing:0,errors:1,rows:[{line:2,status:'new',card_number:'101',label:'Private <fictional>',date:'2026-10-17'},{line:3,status:'error',error:'Dato skal være en gyldig dato.',ui_error:{key:'{field} skal være en gyldig dato.',params:{field:'Dato'}}}]}});
    throw Error('Unexpected write '+body.action);}
   const file=path.resolve(root,'.'+(u.pathname==='/'?'/index.html':u.pathname));assert.ok(file.startsWith(root+path.sep));assert.ok(fs.existsSync(file),'Unexpected request '+u.pathname);return route.fulfill({path:file});
  });
  await context.addInitScript(()=>{if(!localStorage.getItem('ltm-language'))localStorage.setItem('ltm-language','da');});await page.goto('http://ltm.test/');await page.waitForFunction(()=>state!==null&&GeoUI.busy===false);
  // Read-only diagnostic remains usable at mobile/desktop widths on both languages.
  await page.evaluate(()=>GeoUI.dataDialog());
  await page.locator('#geoAreaForm [name=addresses]').waitFor({state:'attached'});
  await page.waitForFunction(()=>!el('geoAreaForm').elements.addresses.disabled);
  await page.getByText('Hent veje, bygninger, vandløb og jernbaner i det viste udsnit',{exact:true}).click();
  const areaPost=page.locator('#geoAreaForm [name=postcode]'),areaAddresses=page.locator('#geoAreaForm [name=addresses]');
  assert.equal(await areaPost.isVisible(),false);assert.equal(await areaPost.isDisabled(),true);
  await areaAddresses.check();assert.equal(await areaPost.isVisible(),true);assert.equal(await areaPost.getAttribute('required'),'');
  await areaPost.fill('9999');await areaAddresses.uncheck();assert.equal(await areaPost.isDisabled(),true);
  await page.evaluate(()=>GeoUI.areaSource(true));await areaAddresses.check();assert.equal(await areaPost.isVisible(),false);assert.equal(await areaPost.isDisabled(),true);
  assert.match(await page.locator('#geoAreaSourceHint').innerText(),/alle postnumre/);
  await page.evaluate(()=>{I18n.set('en');Navigation.localize();});assert.match(await page.locator('#geoAreaSourceHint').innerText(),/all postcodes/);
  await page.evaluate(()=>{I18n.set('da');Navigation.localize();GeoUI.areaSource(false);});
  assert.equal(await areaPost.inputValue(),'9999');await areaAddresses.uncheck();
  assert.equal(await page.locator('#geoAreaForm').evaluate(f=>f.checkValidity()),true);
  await page.evaluate(()=>GeoUI.areaSourceFailed());assert.equal(await areaAddresses.isDisabled(),true);assert.match(await page.locator('#geoAreaSourceHint').innerText(),/stadig hentes uden adresser/);
  await page.evaluate(()=>GeoUI.areaSource(false));assert.equal(await areaAddresses.isDisabled(),false);
  if(out)await page.screenshot({path:path.join(out,`map-data-source-${width}.png`),fullPage:true});
  await page.getByText('Hent veje, bygninger, vandløb og jernbaner i det viste udsnit',{exact:true}).click();
  await page.locator('#dialog [data-work=connections]').click();
  assert.equal(await page.locator('#settings-connections').isVisible(),true);
  await page.locator('[data-address-source=diagnose]').click();await page.waitForFunction(()=>el('addressSourceDiagnostic').textContent.includes('COMPLETE'));
  assert.match(await page.locator('#addressSourceDiagnostic').innerText(),/DAR_Husnummer.*batch.*GQL-REJECTED/);
  assert.ok(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth+1),'DAR diagnostic fits narrow connection settings');
  const diagnosticBefore=await page.locator('#addressSourceDiagnostic').innerText();await page.evaluate(()=>{I18n.set('en');Navigation.localize();});
  assert.equal(await page.locator('[data-address-source=diagnose]').innerText(),'Check DAR lookups');
  assert.equal(await page.locator('#addressSourceDiagnostic').innerText(),diagnosticBefore);
  if(out)await page.screenshot({path:path.join(out,`dar-diagnostic-${width}.png`),fullPage:true});
  await page.evaluate(()=>{I18n.set('da');Navigation.localize();closeDialog();});
  await page.evaluate(g=>{GeoUI.loaded=true;GeoUI.data=g;GeoUI.openCard('c1');},geo);
  await page.locator('#geoRangeForm [name=road]').fill('Vejnavn');await page.locator('#geoRangeForm [name=postcode]').fill('9999');await page.locator('#geoRangeForm [name=from]').fill('1');await page.locator('#geoRangeForm [name=to]').fill('8');await page.locator('#geoRangeForm [name=parity]').selectOption('even');
  await page.evaluate(()=>{window.mapBefore=GeoUI.map;window.inputBefore=el('geoRangeRoad');window.polyBefore=JSON.stringify(GeoUI.polygon);window.idsBefore=[...GeoUI.ids].join();GeoUI.mode='move';GeoUI.dirty=true;GeoUI.drawBoundary();GeoUI.updatePanel();el('geoRangeRoad').focus();I18n.set('en');Navigation.localize();});
  assert.ok(await page.evaluate(()=>GeoUI.map===window.mapBefore&&el('geoRangeRoad')===window.inputBefore&&document.activeElement===window.inputBefore&&JSON.stringify(GeoUI.polygon)===window.polyBefore&&[...GeoUI.ids].join()===window.idsBefore&&GeoUI.dirty));
  assert.equal(await page.locator('#geoRangeForm [name=parity]').inputValue(),'even');assert.equal(await page.locator('#geoRangeForm [name=to]').inputValue(),'8');assert.match(await page.locator('#geoSelection').innerText(),/1 addresses selected/);assert.match(await page.locator('#geoModeHint').innerText(),/Drag the orange corners/);
  assert.ok(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth+1),'No horizontal overflow at '+width);assert.ok(await page.locator('#geoTarget').evaluate(n=>n.getBoundingClientRect().right<=innerWidth),'Card selection stays inside viewport');
  if(out){fs.mkdirSync(out,{recursive:true});await page.screenshot({path:path.join(out,`editor-${width}.png`),fullPage:true});}
  // Accepted writes advance the real API wrapper's revision and clear only the saved draft.
  await page.evaluate(()=>GeoUI.saveBoundary());assert.equal(await page.evaluate(()=>GeoUI.dirty),false);assert.match(await page.evaluate(()=>state.revision),/-saved$/);
  if(width===1440){
   suggestionStatus='unavailable';
   const oldBoundary=await page.evaluate(()=>GeoUI.polygon);
   await page.locator('[data-geo=suggest-outline]').click();
   await page.waitForFunction(()=>el('geoNotice').textContent.includes('could not be drawn automatically'));
   assert.deepEqual(await page.evaluate(()=>GeoUI.polygon),oldBoundary);
   assert.equal(await page.evaluate(()=>GeoUI.dirty),false);
   suggestionStatus='crossing';
   await page.locator('[data-geo=suggest-outline]').click();
   await page.waitForFunction(()=>el('geoNotice').textContent.includes('neighboring territory'));
   await page.locator('[data-geo=save]').click();
   assert.match(await page.locator('#dialog .warning').innerText(),/Check the overlap/);
   if(out)await page.locator('#dialog').screenshot({path:path.join(out,'dar-overlap-warning.png')});
   await page.evaluate(()=>{closeDialog();GeoUI.openCard('c1');});
   suggestionStatus=null;
  }
  // Import with real file input, Leaflet map and options. Switching language preserves all three.
  await page.evaluate(()=>BoundaryImportUI.open(false));await page.locator('#boundaryImportFile').setInputFiles({name:'fictional.kml',mimeType:'application/vnd.google-earth.kml+xml',buffer:Buffer.from('<kml/>')});await page.locator('#boundaryImportChoice').waitFor();await page.locator('#boundaryImportChoice').selectOption('1');
  await page.evaluate(()=>{window.importMapBefore=BoundaryImportUI.map;window.fileBefore=el('boundaryImportFile');window.choiceBefore=el('boundaryImportChoice');el('boundaryImportChoice').focus();I18n.set('da');Navigation.localize();});
  assert.ok(await page.evaluate(()=>BoundaryImportUI.map===window.importMapBefore&&el('boundaryImportFile')===window.fileBefore&&el('boundaryImportChoice')===window.choiceBefore&&el('boundaryImportChoice').value==='1'&&el('boundaryImportFile').files.length===1&&document.activeElement===window.choiceBefore));assert.match(await page.locator('#boundaryImportChoice option:checked').innerText(),/4 hjørner/);
  assert.match(await page.locator('#boundaryImportBody').innerText(),/Vejnavn <fictional>/);assert.equal(await page.locator('#boundaryImportBody fictional').count(),0);
  await page.getByRole('button',{name:'Brug grænsen i tegningen'}).click();assert.ok(await page.evaluate(()=>GeoUI.dirty&&!el('dialog').open&&GeoUI.polygon[0][0]===10.001));assert.equal(writes.filter(w=>w.action==='geo.main.import.preview').length,1,'One read-only import preview');
  // Overall boundary language switch preserves corner input, map, zoom and unsaved geometry.
  await page.evaluate(()=>MainBoundaryUI.open());await page.locator('#mainCorner').fill('3');await page.evaluate(()=>{window.wholeMapBefore=GeoUI.map;window.cornerBefore=el('mainCorner');GeoUI.dirty=true;window.zoomBefore=GeoUI.map.getZoom();I18n.set('en');Navigation.localize();});assert.ok(await page.evaluate(()=>GeoUI.map===window.wholeMapBefore&&el('mainCorner')===window.cornerBefore&&el('mainCorner').value==='3'&&GeoUI.map.getZoom()===window.zoomBefore&&GeoUI.dirty));assert.match(await page.locator('#geoSelection').innerText(),/Save overall boundary/);
  if(out)await page.screenshot({path:path.join(out,`overall-${width}.png`),fullPage:true});
  await page.evaluate(()=>GeoUI.saveBoundary(true));assert.equal(await page.evaluate(()=>GeoUI.dirty),false);
  // International zoom must continue showing actual OSM tiles below the old Danish minimum.
  // Tile requests are fulfilled by the existing fictional, offline route.
  await page.evaluate(()=>{
   window.providerBeforeZoom=state.settings.address_provider;
   state.settings.address_provider='overture';
   GeoUI.dispose();GeoUI.view=null;GeoUI.mount();
   GeoUI.map.setView([52.37,4.89],3,{animate:false});
  });
  await page.waitForFunction(()=>GeoUI.map.getZoom()===3&&[...GeoUI.map.getContainer().querySelectorAll('img.leaflet-tile-loaded')].some(img=>img.naturalWidth>0&&new URL(img.src).pathname.startsWith('/3/')));
  await page.evaluate(()=>{GeoUI.map.setZoom(2,{animate:false});});
  await page.waitForFunction(()=>GeoUI.map.getZoom()===2&&[...GeoUI.map.getContainer().querySelectorAll('img.leaflet-tile-loaded')].some(img=>img.naturalWidth>0&&new URL(img.src).pathname.startsWith('/2/')));
  await page.evaluate(()=>{state.settings.address_provider=window.providerBeforeZoom;GeoUI.dispose();GeoUI.view=null;GeoUI.mount();});
  // Advanced setup keeps the real editable nodes/map and exact stored types on language changes.
  await page.evaluate(()=>SetupUI.open());
  await page.locator('#setupIBFile').waitFor();
  assert.equal(await page.locator('.setupSteps,[data-setup=preview],[data-setup=apply]').count(),0,'Active setup offers IB only');
  // Explicit test-only opt-in preserves coverage of the archived generator.
  assert.equal(await page.evaluate(()=>SetupUI.autoDivisionEnabled),false);
  assert.equal(await page.evaluate(()=>SetupUI.advanced().includes('data-setup="open"')),false);
  await page.evaluate(()=>{SetupUI.autoDivisionEnabled=true;return SetupUI.open(2);});await page.locator('[data-setup-option=numbering]').selectOption('prefix');await page.locator('[data-setup-area-field=name]').fill('Områdenavn <fictional>');await page.locator('[data-setup-area-field=kind]').selectOption('Land');await page.locator('[data-setup-area-field=prefix]').fill('F');
  await page.evaluate(()=>{window.areaBefore=document.querySelector('[data-setup-area-field=name]');window.optionsBefore=JSON.stringify(SetupUI.options);window.areasBefore=JSON.stringify(SetupUI.areas);window.areaBefore.focus();I18n.set('da');Navigation.localize();});
  assert.ok(await page.evaluate(()=>document.querySelector('[data-setup-area-field=name]')===window.areaBefore&&document.activeElement===window.areaBefore&&JSON.stringify(SetupUI.areas)===window.areasBefore&&JSON.stringify(SetupUI.options)===window.optionsBefore));assert.equal(await page.locator('[data-setup-area-field=kind]').inputValue(),'Land');assert.match(await page.locator('[data-setup-option=numbering] option:checked').innerText(),/Forbogstaver/);await page.evaluate(()=>{I18n.set('en');Navigation.localize();});assert.match(await page.locator('[data-setup-option=numbering] option:checked').innerText(),/Area prefix letters/);
  await page.locator('[data-setup=preview]').click();await page.locator('#setupConfirm').waitFor();await page.locator('[data-setup-card-field=name]').fill('NEWER Name <fictional>');await page.locator('#setupConfirm').fill('OPRET KORT');
  await page.evaluate(()=>{window.setupMapBefore=SetupUI.map;window.planBefore=JSON.stringify(SetupUI.plan);window.confirmBefore=el('setupConfirm');window.confirmBefore.focus();I18n.set('en');Navigation.localize();});
  assert.ok(await page.evaluate(()=>SetupUI.map===window.setupMapBefore&&JSON.stringify(SetupUI.plan)===window.planBefore&&el('setupConfirm')===window.confirmBefore&&el('setupConfirm').value==='OPRET KORT'&&document.activeElement===window.confirmBefore));assert.match(await page.locator('#app').innerText(),/Create 1 territory cards/);
  assert.ok(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth+1),'Setup has no page overflow at '+width);if(out)await page.screenshot({path:path.join(out,`setup-${width}.png`),fullPage:true});
  await page.evaluate(()=>SetupUI.handle('step',{step:4}));await page.locator('#setupIBFile').setInputFiles({name:'invented.csv',mimeType:'text/csv',buffer:Buffer.from('FICTIONAL CSV')});await page.locator('[data-column-index="0"]').selectOption('road');await page.locator('[data-column-index="1"]').selectOption('number');await page.locator('[data-column-preview]').click();await page.locator('#setupIBConfirm').waitFor();await page.locator('#setupIBConfirm').fill('IMPORTÉR IB');
  await page.evaluate(()=>{window.ibConfirmBefore=el('setupIBConfirm');window.ibDateBefore=el('setupIBDate');window.ibBefore=JSON.stringify(SetupUI.ib);el('setupIBConfirm').focus();I18n.set('da');Navigation.localize();});
  assert.ok(await page.evaluate(()=>el('setupIBConfirm')===window.ibConfirmBefore&&el('setupIBDate')===window.ibDateBefore&&JSON.stringify(SetupUI.ib)===window.ibBefore&&el('setupIBConfirm').value==='IMPORTÉR IB'&&document.activeElement===window.ibConfirmBefore));assert.match(await page.locator('.setupIBRows').innerText(),/Private <fictional>/);assert.equal(await page.locator('.setupIBRows fictional').count(),0);
  assert.match(await page.locator('.setupIBRows').innerText(),/Dato skal være en gyldig dato/);await page.evaluate(()=>{I18n.set('en');Navigation.localize();});assert.match(await page.locator('.setupIBRows').innerText(),/Date must be a valid date/);assert.equal(await page.locator('#setupIBConfirm').inputValue(),'IMPORTÉR IB');
  assert.equal(await page.locator('[data-setup=ib-apply]').isDisabled(),true,'File errors block import');await page.locator('#setupIBDate').fill('2026-10-16');assert.ok(await page.evaluate(()=>SetupUI.ib===null),'Date changes invalidate prior review');assert.equal(writes.filter(w=>!w.action.endsWith('preview')&&!w.action.endsWith('inspect')&&!['geo.boundary','geo.main.save'].includes(w.action)).length,0,'Reviews do not add writes beyond the explicit boundary saves');
  // #20: map gestures use English explicitly, independent of earlier language switches.
  await page.evaluate(()=>{I18n.set('en');Navigation.localize();openDialog(DistrictMap.html('c1'));DistrictMap.mount('c1');window.gestureRecords=JSON.stringify(state.cards);});
   assert.equal(await page.evaluate(()=>I18n.language()),'en');
   assert.equal(await page.locator('#districtMapGestureLabel').innerText(),'Locked · Activate map');
  assert.equal(await page.evaluate(()=>DistrictMap.gesture.enabled()),false);
  const mapPosition=()=>page.evaluate(()=>({zoom:DistrictMap.map.getZoom(),center:DistrictMap.map.getCenter()}));
  const lockedPosition=await mapPosition();
  const wheelConsumed=await page.locator('#districtMap').evaluate(n=>{const e=new WheelEvent('wheel',{bubbles:true,cancelable:true,deltaY:120});n.dispatchEvent(e);return e.defaultPrevented;});
  assert.equal(wheelConsumed,false,'A normal wheel must be left to dialog scrolling');
   assert.equal(await page.locator('#districtMapGestureNotice').evaluate(n=>n.classList.contains('mapGestureNoticeVisible')),true);
    assert.equal(await page.locator('#districtMapGestureNotice').innerText(),'The map is locked. Hold Ctrl/Command to pan or zoom, or choose Activate map.');
   assert.equal(await page.locator('#districtMapGestureNotice').evaluate(n=>getComputedStyle(n).pointerEvents),'none');
   for(const theme of ['light','dark']){
    await page.evaluate(t=>Theme.set(t),theme);
    const contrast=await page.locator('#districtMapActivate').evaluate(n=>{const lum=s=>{const rgb=s.match(/\d+/g).slice(0,3).map(Number).map(v=>{v/=255;return v<=.04045?v/12.92:((v+.055)/1.055)**2.4;});return .2126*rgb[0]+.7152*rgb[1]+.0722*rgb[2];};const s=getComputedStyle(n),a=lum(s.color),b=lum(s.backgroundColor);return (Math.max(a,b)+.05)/(Math.min(a,b)+.05);});
    assert.ok(contrast>=4.5,'Locked activation contrast '+theme);
   }
   await page.locator('#districtMap').evaluate(n=>{const e=new Event('touchmove',{bubbles:true,cancelable:true});n.dispatchEvent(e);if(e.defaultPrevented)throw Error('Locked touchmove consumed');});
  await page.waitForTimeout(150);assert.deepEqual(await mapPosition(),lockedPosition);
  await page.locator('#districtMap').scrollIntoViewIfNeeded();const box=await page.locator('#districtMap').boundingBox();await page.mouse.move(box.x+box.width/2,box.y+box.height/2);await page.mouse.wheel(0,10000);await page.waitForTimeout(200);
  assert.ok(await page.locator('#dialog').evaluate(n=>n.scrollTop>=n.scrollHeight-n.clientHeight-2),'Normal wheel over map can reach dialog bottom');assert.deepEqual(await mapPosition(),lockedPosition);
  await page.locator('#districtMapActivate').click();assert.equal(await page.locator('#districtMapActivate').getAttribute('aria-pressed'),'true');assert.equal(await page.evaluate(()=>DistrictMap.map.keyboard.enabled()&&DistrictMap.map.touchZoom.enabled()&&DistrictMap.map.dragging.enabled()),true);
  assert.equal(await page.locator('#districtMapGestureLabel').innerText(),'Active · Lock map again');
   await page.keyboard.press('ArrowRight');await page.waitForTimeout(300);assert.notDeepEqual((await mapPosition()).center,lockedPosition.center,'Explicit keyboard activation allows panning');
  const movedPosition=await mapPosition();await page.locator('#districtMapActivate').click();assert.deepEqual(await mapPosition(),movedPosition,'Relocking preserves the chosen extent');
   assert.equal(await page.locator('#districtMapGestureLabel').innerText(),'Locked · Activate map');
   await page.locator('#districtMap').evaluate(n=>n.dispatchEvent(new Event('touchmove',{bubbles:true,cancelable:true})));
   assert.ok(await page.locator('#districtMapGestureNotice').evaluate(n=>n.classList.contains('mapGestureNoticeVisible')),'Locked touch movement gives feedback');
    assert.equal(await page.locator('#districtMapGestureNotice').innerText(),'The map is locked. Hold Ctrl/Command to pan or zoom, or choose Activate map.');
  const modifierConsumed=await page.locator('#districtMap').evaluate(n=>{const e=new WheelEvent('wheel',{bubbles:true,cancelable:true,ctrlKey:true,deltaY:-120});n.dispatchEvent(e);return e.defaultPrevented;});
  assert.equal(modifierConsumed,true,'Ctrl wheel is handled by Leaflet');await page.waitForTimeout(200);assert.ok((await mapPosition()).zoom>movedPosition.zoom);await page.evaluate(()=>window.dispatchEvent(new KeyboardEvent('keyup',{key:'Control'})));assert.equal(await page.evaluate(()=>DistrictMap.gesture.enabled()),false);
  assert.equal(await page.evaluate(()=>JSON.stringify(state.cards)===window.gestureRecords),true,'View controls cannot mutate card records');await page.evaluate(()=>closeDialog());
  // Sharing uses fictional local responses and a generated test PNG; no Google account or real upload.
   await page.evaluate(async()=>{page='Indstillinger';Navigation.settingsSection='sharing';render();await ShareUI.load();I18n.set('en');Navigation.localize();openDialog(DistrictMap.html('c1'));DistrictMap.mount('c1');window.originalMapExportBlob=MapExport.blob;MapExport.blob=async(id,kind,options)=>{if(Object.keys(options).sort().join()!=='publicCard,publicMembers')throw Error('Public recipe required');const canvas=document.createElement('canvas');canvas.width=2200;canvas.height=1560;const ctx=canvas.getContext('2d');ctx.fillStyle='#477596';ctx.fillRect(0,0,2200,1560);ctx.fillStyle='white';ctx.font='70px Arial';ctx.fillText('Fictional public preview',120,180);return new Promise(resolve=>canvas.toBlob(resolve,'image/png'));};await ShareUI.prepare('c1');});
  assert.equal(await page.locator('#sharePublish').isDisabled(),true);await page.locator('#shareApproved').check();await page.evaluate(()=>{window.previewBefore=document.querySelector('.sharePreview');window.approvedBefore=el('shareApproved');window.pendingBefore=JSON.stringify(ShareUI.pending);I18n.set('da');Navigation.localize();});
  assert.ok(await page.evaluate(()=>document.querySelector('.sharePreview')===window.previewBefore&&el('shareApproved')===window.approvedBefore&&el('shareApproved').checked&&JSON.stringify(ShareUI.pending)===window.pendingBefore));assert.equal(await page.locator('.sharePreview').getAttribute('alt'),'Kortbilledet som bliver delt');assert.equal(writes.filter(w=>w.action==='FAKE_SHARE_PUBLISH').length,0);
  await page.locator('#sharePublish').click();await page.waitForFunction(()=>!ShareUI.publishing&&!el('dialog').open);assert.equal(writes.filter(w=>w.action==='FAKE_SHARE_PUBLISH').length,1);
  await page.evaluate(()=>ShareUI.qr('c1'));await page.locator('.qrPreview').waitFor();await page.evaluate(()=>{window.qrBefore=document.querySelector('.qrPreview');window.qrSource=window.qrBefore.src;I18n.set('en');Navigation.localize();});assert.ok(await page.evaluate(()=>document.querySelector('.qrPreview')===window.qrBefore&&window.qrBefore.src===window.qrSource));assert.equal(await page.locator('.qrPreview').getAttribute('alt'),'QR code for card image');assert.equal(await page.locator('#dialog a[target=_blank]').getAttribute('href'),'https://example.invalid/FICTIONAL');
  if(out)await page.screenshot({path:path.join(out,`sharing-qr-${width}.png`),fullPage:true});
  // Editing while an administration preview is pending preserves the real textarea and rejects the old result.
  await page.evaluate(()=>{closeDialog();AdminUI.quick();});await page.locator('#adminQuick [name=numbers]').fill('200 201');holdAdminPreview=true;await page.locator('#adminQuick button.primary').click();await page.waitForFunction(()=>document.getElementById('adminQuick')?.dataset.saving==='yes');assert.equal(typeof releaseAdminPreview,'function');await page.locator('#adminQuick [name=numbers]').fill('202');releaseAdminPreview();await page.waitForFunction(()=>!document.getElementById('adminQuick')?.dataset.saving);
  assert.equal(await page.locator('#adminQuick [name=numbers]').inputValue(),'202');assert.equal(await page.locator('[data-admin=confirm]').count(),0);holdAdminPreview=false;await page.locator('#adminQuick button.primary').click();await page.locator('[data-admin=confirm]').waitFor();await page.locator('#dialog .dialogClose').click();
  await page.evaluate(()=>AdminUI.quick());await page.locator('#quickNumberMode').selectOption('range');assert.equal(await page.locator('#adminQuick [name=numbers]').isDisabled(),true);assert.equal(await page.locator('[name=range_start]').isEnabled(),true);
  await page.locator('[name=range_start]').fill('0');await page.locator('[name=range_end]').fill('300');await page.locator('[name=range_digits]').fill('4');await page.locator('[name=range_prefix]').fill('k');await page.evaluate(()=>{I18n.set('en');Navigation.localize();});assert.equal(await page.locator('#quickNumberMode').inputValue(),'range');assert.equal(await page.locator('#quickNumberMode option:checked').innerText(),'Range · inclusive start and end');assert.equal(await page.locator('[name=range_digits]').inputValue(),'4');
  const beforeRange=await page.evaluate(()=>JSON.stringify(state.cards));await page.locator('#adminQuick button.primary').click();await page.locator('[data-admin=confirm]').waitFor();assert.match(await page.locator('#dialog').innerText(),/301/);assert.match(await page.locator('#dialog').innerText(),/k0000/);assert.match(await page.locator('#dialog').innerText(),/k0300/);assert.equal(await page.evaluate(()=>AdminUI.pending.data.range_prefix),'k');assert.equal(await page.evaluate(()=>JSON.stringify(state.cards)),beforeRange,'Range preview creates no cards');await page.locator('#dialog .dialogClose').click();
  // The fake server commits a card change, then loses the reply. No queued/autosave replay is allowed.
  await page.evaluate(()=>{closeDialog();editCard('c1');});dropCardReply=true;await page.locator('#cardForm [name=name]').fill('FIRST INVENTED SAVED NAME');await page.waitForFunction(()=>WriteGuard.uncertain);
  assert.equal(await page.locator('#cardForm [name=name]').inputValue(),'FIRST INVENTED SAVED NAME');await page.evaluate(()=>{I18n.set('en');Navigation.localize();});await page.locator('#dialog .saveExplanation>summary').click();assert.match(await page.locator('#dialog .saveExplanationText').innerText(),/change may have reached the server/);assert.equal(await page.locator('#cardForm [name=name]').inputValue(),'FIRST INVENTED SAVED NAME');await page.locator('#dialog [data-save-explanation-close]').click();
  await page.locator('#cardForm [name=name]').fill('SECOND INVENTED UNSENT NAME');await page.waitForTimeout(850);assert.equal(writes.filter(w=>w.action==='card.save').length,1);assert.match(await page.locator('#formSaved').innerText(),/Automatic saving is paused/);
  acceptDialogs=false;await page.locator('#dialog .dialogClose').click();assert.equal(await page.locator('#dialog').evaluate(n=>n.open),true);assert.equal(await page.locator('#cardForm [name=name]').inputValue(),'SECOND INVENTED UNSENT NAME');
  await page.keyboard.press('Escape');assert.equal(await page.locator('#dialog').evaluate(n=>n.open),true);assert.equal(await page.locator('#cardForm [name=name]').inputValue(),'SECOND INVENTED UNSENT NAME');assert.ok(await page.evaluate(()=>document.getElementById('dialog').contains(document.activeElement)),'Rejected Escape keeps modal focus');
  acceptDialogs=true;await page.locator('#dialog .dialogClose').click();assert.equal(await page.locator('#dialog').evaluate(n=>n.open),false);assert.equal(writes.filter(w=>w.action==='card.save').length,1);
  await page.evaluate(()=>Workspace.handle('refresh',{}));assert.ok(await page.evaluate(()=>!WriteGuard.uncertain&&!WriteGuard.needsReview&&SaveStatus.kind==='review'&&state.cards[0].name==='FIRST INVENTED SAVED NAME'));assert.equal(writes.filter(w=>w.action==='card.save').length,1);
  // A locally mocked backup import is accepted after its dialog is replaced. Preserve the new form.
  await page.evaluate(()=>{page='Indstillinger';Navigation.settingsSection='data';render();});await page.locator('#backupImport').setInputFiles({name:'fictional.zip',mimeType:'application/zip',buffer:Buffer.from('FICTIONAL BACKUP TOKEN TEST ONLY')});await page.locator('#restoreUnderstood').check();await page.locator('#restoreApply').click();for(let attempt=0;attempt<50&&!releaseRestore;attempt++)await page.waitForTimeout(10);assert.equal(typeof releaseRestore,'function');
  await page.locator('#dialog .dialogClose').click();await page.evaluate(()=>openDialog('<form><label>Fictional newer draft<input name="fictionalDraft" value="NEWER UNSAVED RESTORE DRAFT"></label></form>'));releaseRestore();await page.waitForFunction(()=>WriteGuard.needsReview&&!TransferUI.writeBusy);assert.equal(await page.locator('[name=fictionalDraft]').inputValue(),'NEWER UNSAVED RESTORE DRAFT');assert.match(await page.locator('#saveState').innerText(),/change is saved/);assert.equal(writes.filter(w=>w.action==='FAKE_RESTORE_APPLY').length,1);
  await page.locator('#dialog .dialogClose').click();await page.evaluate(()=>Workspace.handle('refresh',{}));assert.equal(await page.evaluate(()=>WriteGuard.needsReview),false);
  // Real split form/review: edited fields invalidate a late preview; a late accepted split keeps a newer note.
  await page.evaluate(g=>{state.cards[0].geo_addresses=g;Workspace.restructureForm('split','c1');},geo.addresses);await page.locator('[data-work-form=restructure] [name=address_ids]').first().check();await page.locator('[data-work-form=restructure] [name=number]').fill('201');await page.locator('[data-work-form=restructure] button.primary').click();for(let attempt=0;attempt<50&&!releaseRestructurePreview;attempt++)await page.waitForTimeout(10);assert.equal(typeof releaseRestructurePreview,'function');await page.locator('[data-work-form=restructure] [name=number]').fill('202');releaseRestructurePreview();await page.waitForFunction(()=>document.querySelector('[data-work-form=restructure]')?.dataset.busy==='no');assert.equal(await page.locator('[name=number]').inputValue(),'202');assert.equal(await page.locator('#restructureConfirm').count(),0);
  holdRestructurePreview=false;await page.locator('[data-work-form=restructure] button.primary').click();await page.locator('#restructureConfirm').waitFor();await page.locator('#restructureConfirm').fill('ÆNDR KORT');await page.locator('[data-work=apply-restructure]').click();for(let attempt=0;attempt<50&&!releaseRestructureApply;attempt++)await page.waitForTimeout(10);assert.equal(typeof releaseRestructureApply,'function');
  await page.evaluate(()=>{closeDialog();Workspace.noteForm('','c1');});await page.locator('[data-work-form=note] [name=text]').fill('NEWER UNSAVED NOTE');releaseRestructureApply();await page.waitForFunction(()=>!Workspace.restructureBusy);assert.equal(await page.locator('[data-work-form=note] [name=text]').inputValue(),'NEWER UNSAVED NOTE');assert.equal(await page.evaluate(()=>page),'Indstillinger');assert.equal(writes.filter(w=>w.action==='card.restructure.apply').length,1);
  // A real setup rejection keeps edited fields and localizes numeric bounds in place.
  await page.evaluate(()=>{closeDialog();SetupUI.open(2);});await page.locator('[data-setup-area-field=name]').first().fill('Historik <fictional>');await page.locator('[data-setup-option=target]').fill('0');await page.locator('[data-setup=preview]').click();await page.waitForFunction(()=>document.getElementById('setupError')?.textContent.includes('must be between'));assert.match(await page.locator('#setupError').innerText(),/Visits per card must be between 1 and 1000/);assert.equal(await page.locator('[data-setup-area-field=name]').first().inputValue(),'Historik <fictional>');assert.equal(await page.evaluate(()=>WriteGuard.uncertain),false);
  await page.evaluate(()=>{window.errorField=document.querySelector('[data-setup-area-field=name]');I18n.set('da');Navigation.localize();});assert.match(await page.locator('#setupError').innerText(),/Besøg pr. kort skal være mellem 1 og 1000/);assert.ok(await page.evaluate(()=>document.querySelector('[data-setup-area-field=name]')===window.errorField));assert.ok(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth+1),'Error remains inside viewport');
  // Creation is accepted, then its data read fails. Keep the plan, mark known saved, and never create twice.
  await page.locator('[data-setup-option=target]').fill('50');await page.locator('[data-setup=preview]').click();await page.locator('#setupConfirm').waitFor();await page.locator('[data-setup-card-field=name]').fill('FICTIONAL SAVED SETUP CARD');await page.locator('#setupConfirm').fill('OPRET KORT');await page.locator('[data-setup=apply]').click();await page.waitForFunction(()=>WriteGuard.needsReview&&!SetupUI.busy);assert.equal(await page.evaluate(()=>WriteGuard.uncertain),false);assert.match(await page.locator('#saveState').innerText(),/Ændringen er gemt/);assert.equal(await page.locator('[data-setup-card-field=name]').inputValue(),'FICTIONAL SAVED SETUP CARD');
  await page.locator('[data-setup=apply]').click();await page.waitForFunction(()=>!SetupUI.busy);assert.equal(writes.filter(w=>w.action==='setup.apply').length,1);await page.evaluate(()=>Workspace.handle('refresh',{}));assert.ok(await page.evaluate(()=>!WriteGuard.needsReview&&state.cards.some(c=>c.id==='c3'&&c.name==='FICTIONAL SAVED SETUP CARD')));assert.equal(writes.filter(w=>w.action==='setup.apply').length,1);
  // Native modal focus: associated labels, in-place language change, Tab/Shift-Tab containment and return.
  await page.evaluate(()=>{page='Distrikter';query='';area='';status='Alle';render();});const launcher=page.locator('[data-action=detail][data-id=c1]').first();await launcher.evaluate(node=>window.dialogLauncher=node);await launcher.click();await page.locator('#dialog [data-action=edit-card]').click();assert.equal(await page.locator('#cardForm [name=number]').evaluate(n=>n===document.activeElement),true);assert.ok(await page.locator('#dialog').evaluate(n=>!!document.getElementById(n.getAttribute('aria-labelledby'))?.textContent.trim()));
  assert.ok(await page.locator('#cardForm').evaluate(form=>[...form.querySelectorAll('input,select,textarea')].filter(n=>n.type!=='hidden'&&!n.matches(':disabled')).every(n=>n.labels.length||n.getAttribute('aria-label')||n.getAttribute('aria-labelledby'))),'Visible card fields have associated labels');await page.evaluate(()=>{window.keyboardField=document.activeElement;I18n.set('en');Navigation.localize();});assert.ok(await page.evaluate(()=>document.activeElement===window.keyboardField));assert.equal(await page.locator('#dialog .dialogClose').getAttribute('aria-label'),'Close');
  for(let index=0;index<30;index++){await page.keyboard.press(index%3===0?'Shift+Tab':'Tab');assert.ok(await page.evaluate(()=>document.getElementById('dialog').contains(document.activeElement)),'Focus remains in the modal');}await page.keyboard.press('Escape');assert.equal(await page.locator('#dialog').evaluate(n=>n.open),false);assert.ok(await page.evaluate(()=>document.activeElement===window.dialogLauncher),'Closing returns to the original card opener');
  // Real print dialog: language changes retain controls; popup embeds unchanged originals.
  await page.evaluate(()=>{I18n.set('da');printOptions('c1','front');});
  await page.locator('#printForm [name=paper]').selectOption('a4');await page.locator('#printForm [name=mode]').selectOption('full');await page.locator('#printForm details.printAdjust').evaluate(n=>n.open=true);await page.locator('#printForm [name=x]').fill('1.5');await page.locator('#printForm [name=remember]').uncheck();
  await page.evaluate(()=>{window.printWidth=el('printForm').elements.width;window.printWidth.focus();I18n.set('en');Navigation.localize();});
  assert.equal(await page.locator('#printForm [name=x]').inputValue(),'1.5');assert.ok(await page.evaluate(()=>el('printForm').elements.width===window.printWidth&&document.activeElement===window.printWidth));assert.equal(await page.locator('#printForm [name=paper] option:checked').innerText(),'A4 · actual-size test');assert.match(await page.locator('#printForm button.primary').innerText(),/Preview and print/);
  assert.ok(await page.locator('#dialog').evaluate(n=>n.scrollWidth<=n.clientWidth+1),'Print controls fit narrow dialogs');if(out)await page.screenshot({path:path.join(out,`print-dialog-${width}.png`),fullPage:true});
  const printPopupPromise=page.waitForEvent('popup');await page.locator('#printForm button.primary').click();const printPopup=await printPopupPromise;await printPopup.waitForFunction(()=>document.getElementById('print')&&!document.getElementById('print').disabled);assert.equal(await printPopup.locator('.sheet').count(),1);assert.equal(await printPopup.locator('#print').innerText(),'Print / save PDF');assert.ok(await printPopup.locator('img').evaluateAll(images=>images.every(img=>img.src.startsWith('data:')&&img.complete&&img.naturalWidth>0)));assert.equal(await page.locator('#dialog').evaluate(n=>n.open),false);
  const pdf=await printPopup.pdf({preferCSSPageSize:true});assert.match(pdf.subarray(0,8).toString(),/%PDF-/);if(out){fs.writeFileSync(path.join(out,`card-${width}.pdf`),pdf);await printPopup.screenshot({path:path.join(out,`print-preview-${width}.png`),fullPage:true});}await printPopup.close();
  await page.evaluate(()=>{printOptions('c1','back');});await page.locator('#printForm [name=remember]').uncheck();const backPopupPromise=page.waitForEvent('popup');await page.locator('#printForm button.primary').click();const backPopup=await backPopupPromise;await backPopup.waitForFunction(()=>document.getElementById('print')&&!document.getElementById('print').disabled);assert.equal(await backPopup.locator('.ibPreview').count(),1);const backPdf=await backPopup.pdf({preferCSSPageSize:true});if(out)fs.writeFileSync(path.join(out,`back-${width}.pdf`),backPdf);await backPopup.close();
  await page.evaluate(()=>{page='Rapporter';reportTab='Rapport';Workspace.reportPeriod='service';Workspace.reportPreview=false;render();});
  assert.equal(await page.locator('.reportOverview').count(),0);
  if(width===390){
   assert.equal(await page.locator('#reportDistrictMap').count(),0,'No map viewport is mounted before preview');
   const popupReady=page.waitForEvent('popup');
   await page.locator('[data-action=print-report]').click();
   const direct=await popupReady;
   await direct.waitForFunction(()=>document.getElementById('printReport')&&!document.getElementById('printReport').disabled);
   assert.ok(await direct.locator('.reportMapSnapshot svg polygon').count()>0,'Direct printing has offline district boundaries');
   assert.equal(await direct.locator('.reportMapSnapshot svg image').count(),0,'Direct printing needs no tile images');
   await direct.close();
  }
  await page.locator('[data-work=report-view]').click();assert.equal(await page.locator('.reportScreenMap').count(),1);
  await page.locator('#reportPrintPeriod').selectOption('calendar');assert.equal(await page.evaluate(()=>Workspace.reportPeriod),'calendar');assert.match(await page.locator('.reportScreenMap h2').innerText(),/Calendar year/);await page.locator('#calendarYear').selectOption('2026');
  await page.locator('#reportPrintPeriod').selectOption('service');

  assert.equal(await page.locator('.report').first().evaluate(node=>node.scrollWidth<=node.clientWidth),true);
  assert.equal(await page.locator('.report').first().locator('.metrics>div').evaluateAll(nodes=>nodes.every(node=>node.scrollWidth<=node.clientWidth)),true);
  if(out)await page.screenshot({path:path.join(out,`report-screen-${width}.png`),fullPage:true});
  const reportPopupPromise=page.waitForEvent('popup');await page.locator('[data-action=print-report]').click();const reportPopup=await reportPopupPromise;await reportPopup.waitForFunction(()=>document.getElementById('printReport')&&!document.getElementById('printReport').disabled);assert.equal(await reportPopup.locator('.reportCover h1').innerText(),'Fiktiv menighed');assert.equal(await reportPopup.locator('.reportRing').count(),1,'Only the selected service-year coverage ring is printed');assert.equal(await reportPopup.locator('.reportMapPage').count(),1,'Only the selected service-year map is printed');assert.equal(await reportPopup.locator('.s13Original').count(),1);assert.ok(await reportPopup.locator('.s13Original image').evaluate(n=>n.getAttribute('href').startsWith('data:')));assert.equal(await reportPopup.locator('#printReport').innerText(),'Print / save PDF');const reportPdf=await reportPopup.pdf({preferCSSPageSize:true});if(out)fs.writeFileSync(path.join(out,`report-${width}.pdf`),reportPdf);assert.ok((reportPdf.toString('latin1').match(/\/Type\s*\/Page\b/g)||[]).length>=4,'Cover, selected overview, selected map and original S-13 are preserved; a long missing-card list may add pages');if(out)fs.writeFileSync(path.join(out,`report-${width}.pdf`),reportPdf);await reportPopup.close();assert.equal(await page.evaluate(()=>Workspace.reportPeriod),'service');
  await page.evaluate(()=>{MapExport.blob=window.originalMapExportBlob;delete window.originalMapExportBlob;page='Indstillinger';Navigation.settingsSection='data';render();});
  assert.equal(await page.locator('[data-action="readable-export"]').evaluate(node=>node.previousElementSibling?.dataset.action),'backup','Archive action must sit immediately next to backup');
  await page.locator('[data-action="readable-export"]').click();
  const archiveDownload=page.waitForEvent('download');await page.locator('#readableExportStart').click();
  const archiveFile=await archiveDownload;
  await page.waitForFunction(()=>!ReadableExportUI.busy);
  const readableStatus=await page.locator('#readableExportProgress').innerText();
  assert.equal(readableStatus,await page.evaluate(()=>I18n.text('Læsearkivet er sendt til browserens downloads. Kontrollér ZIP-filen.')));
  assert.match(archiveFile.suggestedFilename(),/^LTM-laesearkiv-\d{4}-\d{2}-\d{2}_\d{2}-\d{2}-\d{2}-\d{3}\.zip$/);
  assert.equal(readableFinished,1);assert.equal(readableImages,1);assert.equal(readableFronts,1);assert.equal(readableBacks,1);
  assert.equal(await page.locator('#readableExportInclude').count(),0);
  await page.locator('#dialog .dialogClose').click();
  // Publisher suggestions remain readable in the real dark theme, with pointer and keyboard selection.
  await page.evaluate(()=>{state.publishers=[{id:'contrast-one',name:'Fiktiv Navneprøve'},{id:'contrast-two',name:'Fiktiv Navneprøve To'}];issue('c1',true);});await page.locator('#issuePublisherName').fill('Fiktiv');await page.locator('#issuePublisherNames button').first().waitFor();
  const contrast=await page.locator('#issuePublisherNames button').first().evaluate(node=>{const style=getComputedStyle(node),luminance=color=>{const parts=color.match(/[\d.]+/g).slice(0,3).map(Number).map(n=>{n/=255;return n<=.04045?n/12.92:((n+.055)/1.055)**2.4;});return parts[0]*.2126+parts[1]*.7152+parts[2]*.0722;};const a=luminance(style.color),b=luminance(style.backgroundColor);return {ratio:(Math.max(a,b)+.05)/(Math.min(a,b)+.05),background:b};});assert.ok(contrast.ratio>=7&&contrast.background<.1,'Normal suggestions use high-contrast text on dark background');
  await page.locator('#issuePublisherName').press('ArrowDown');assert.equal(await page.locator('#issuePublisherNames [aria-selected=true]').count(),1);const selectedColors=await page.locator('#issuePublisherNames [aria-selected=true]').evaluate(node=>({background:getComputedStyle(node).backgroundColor,color:getComputedStyle(node).color}));assert.equal(selectedColors.color,'rgb(255, 255, 255)');assert.notEqual(selectedColors.background,'rgb(255, 255, 255)');if(out)await page.screenshot({path:path.join(out,`publisher-contrast-${width}.png`),fullPage:true});await page.locator('#issuePublisherName').press('Enter');assert.equal(await page.locator('#issuePublisherName').inputValue(),'Fiktiv Navneprøve');await page.locator('#dialog .dialogClose').click();
  // Live progress uses actual stages and received addresses without an ETA or invented total.
  await page.evaluate(()=>{I18n.set('da');GeoUI.showJob({status:'running',kind:'boundary',activity:'Henter adresser…',message:'Legacy stage 999 / 1000, 60 sek.',received_count:42,completed:999,total:1000,waiting:true});});
  assert.match(await page.locator('#geoDownloadStatus').innerText(),/Henter adresser.*42 adresser modtaget/s);assert.doesNotMatch(await page.locator('#geoDownloadStatus').innerText(),/999|1000|60 sek|%/);assert.equal(await page.locator('[data-geo=pause]').count(),1);assert.ok(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth+1),'Live progress fits the viewport');
  await page.evaluate(()=>{I18n.set('en');GeoUI.showJob({status:'running',kind:'boundary',activity:'Henter adresser…',received_count:43,waiting:true});});assert.match(await page.locator('#geoDownloadStatus').innerText(),/43 addresses received/);
  assert.deepEqual(errors,[]);await context.close();console.log(`Chromium ${width}px: drafts, domain errors, safe writes and native dialog label/focus/keyboard workflows passed.`);
 }
 }finally{await browser.close();}
})().catch(e=>{console.error(e);process.exitCode=1;});
