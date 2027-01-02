'use strict';
const assert=require('node:assert/strict'),path=require('node:path'),fs=require('node:fs'),{spawn}=require('node:child_process'),{createInterface}=require('node:readline');
const {chromium}=require(process.env.PLAYWRIGHT_MODULE||'playwright');
(async()=>{const child=spawn(process.env.PYTHON||'python3',[path.join(__dirname,'fixtures/split_suggestions_server.py')],{stdio:['ignore','pipe','inherit']});let browser;
 try{
  const fixture=await new Promise((resolve,reject)=>{const lines=createInterface({input:child.stdout}),timer=setTimeout(()=>reject(Error('Fixture timed out')),15000);lines.once('line',line=>{clearTimeout(timer);resolve(JSON.parse(line));});child.once('exit',code=>reject(Error('Fixture exited '+code)));});
  browser=await chromium.launch({args:['--no-sandbox'],...(process.env.LTM_CHROME?{executablePath:process.env.LTM_CHROME}:{})});const out=process.env.LTM_BROWSER_OUTPUT||'/tmp/ltm-split-suggestions';fs.mkdirSync(out,{recursive:true});
  for(const width of [1440,390]){
   const context=await browser.newContext({viewport:{width,height:1000}});await context.addCookies([fixture.cookie]);await context.route('**/*',r=>{assert.equal(new URL(r.request().url()).origin,fixture.origin);return r.continue();});const p=await context.newPage(),errors=[],requests=[];p.on('pageerror',e=>errors.push(e.message));p.on('request',r=>{if(r.url().endsWith('/api/mutate')&&r.method()==='POST')requests.push(r.postDataJSON());});
   await p.goto(fixture.origin);await p.waitForFunction(()=>typeof state!=='undefined'&&state&&SaveStatus.kind==='saved');if(await p.locator('[data-profile=welcome-done]').count())await p.locator('[data-profile=welcome-done]').click();await p.waitForFunction(()=>['ready','error'].includes(SinceLogin.status)&&!SinceLogin.opening);if(await p.locator('[data-recap-read]').isVisible())await p.locator('[data-recap-read]').click();
   if(width<800)await p.locator('.mobileMenu').click();await p.locator('[data-navigation="1:0"]').click();assert.equal(await p.evaluate(()=>Onboarding.plan().some(t=>t.action==='split-suggestions')),true);
   const before=await p.evaluate(()=>JSON.stringify([state.cards,state.loans,state.completions,state.notes]));requests.length=0;
   await p.locator('[data-split-suggestions=open]').click();await p.locator('#splitTarget').fill('4');const source=p.locator(`[data-split-card="${fixture.cards.source}"]`);assert.equal(await p.locator('[data-split-card]').count(),1);assert.match(await source.innerText(),/Possible new card: 4/);assert.doesNotMatch(await source.innerText(),/card 102: 2/);assert.equal(await source.locator('[data-split-suggestions=transfer]').count(),0);assert.equal(await source.locator('card').count(),0);
   const popup=p.locator('#splitFreeNumbersDialog'),popupResult=popup.locator('#freeCardNumbers');
   const topLookup=p.getByRole('button',{name:'Available card numbers',exact:true});
   await topLookup.click();await popup.getByRole('heading',{name:'Available card numbers'}).waitFor();
   await popupResult.locator('ul li').first().waitFor();
   const available=await popupResult.innerText();
   await p.keyboard.press('Escape');
   await popup.waitFor({state:'detached'});
   assert.equal(await topLookup.evaluate(button=>document.activeElement===button),true);
   assert.equal(await p.locator('#splitTarget').inputValue(),'4');
   await p.locator('#splitBoxOnly').uncheck();const issued=p.locator(`[data-split-card="${fixture.cards.issued}"]`);assert.match(await issued.innerText(),/Issued card/);assert.equal(await issued.locator('[data-split-suggestions=split]').count(),0);await p.locator('#splitBoxOnly').check();
   await p.locator('#navigationLanguage').selectOption('da');assert.equal(await p.locator('#splitTarget').inputValue(),'4');assert.equal(await p.locator('#splitBoxOnly').isChecked(),true);assert.match(await source.innerText(),/Muligt nyt kort: 4/);await p.locator('#splitTarget').fill('1.5');assert.match(await p.locator('#splitSuggestionResults [role=alert]').innerText(),/helt antal/);await p.locator('#splitTarget').fill('4');assert.equal(await p.evaluate(()=>JSON.stringify([state.cards,state.loans,state.completions,state.notes])),before);assert.equal(requests.length,0,'Planning must not call mutate');assert.ok(await p.evaluate(()=>document.documentElement.scrollWidth<=innerWidth+1));await p.screenshot({path:path.join(out,'split-suggestions-da-'+width+'.png'),fullPage:false});
   await p.locator('#navigationLanguage').selectOption('en');
   // The default offline provider is selected as soon as the editor is drawn.
   // Supply local synthetic tiles only, never reach out to a map service.
   await context.route('**/offline-map-tile.svg?*',r=>r.fulfill({contentType:'image/svg+xml',body:'<svg xmlns="http://www.w3.org/2000/svg" width="256" height="256"/>'}));
   await p.evaluate(()=>{state.offline_basemap={available:true,version:'fictional'};});
   await source.locator('[data-split-suggestions=split]').click();
   const editor=p.locator('[data-work-form=partition-edit]'),form=p.locator('[data-work-form=restructure]');
   await editor.waitFor();assert.equal(requests.length,1);assert.equal(requests[0].action,'card.restructure.preview');assert.equal(requests[0].data.plan_only,true);assert.equal(requests[0].data.address_ids.length,4);
   assert.equal(await editor.locator('[name=number]').inputValue(),'');
   assert.equal(await p.locator('#partitionBackground').inputValue(),'protomaps');assert.ok(await p.locator('#partitionEditTiles image').count()>0);
   assert.equal(await p.locator('#restructureConfirm').count(),0);
   await editor.locator('[name=number]').fill('103');await editor.locator('[name=name]').fill('Fictional reviewed split');await editor.locator('[name=retained_number]').fill('120');
   const editorLookup=editor.getByRole('button',{name:'See which numbers are available'});
   assert.equal(await editor.getByLabel('Territory number',{exact:true}).inputValue(),'103');
   assert.equal(await editor.getByLabel('Territory name (optional)',{exact:true}).inputValue(),'Fictional reviewed split');
   const geometryBeforeLookup=await editor.locator('[name=geometry]').inputValue();
   await editorLookup.click();await popupResult.locator('ul li').first().waitFor();
   assert.equal(await popupResult.innerText(),available);
   await popup.getByRole('button',{name:'Close',exact:true}).click();
   await popup.waitFor({state:'detached'});
   assert.equal(await editorLookup.evaluate(button=>document.activeElement===button),true);
   assert.equal(await editor.locator('[name=number]').inputValue(),'103');
   assert.equal(await editor.locator('[name=name]').inputValue(),'Fictional reviewed split');
   assert.equal(await editor.locator('[name=retained_number]').inputValue(),'120');
   assert.equal(await editor.locator('[name=geometry]').inputValue(),geometryBeforeLookup);
   assert.equal(requests.length,1,'Number lookup must not trigger preview or save');
   assert.equal(await p.locator('[data-part-tool=move]').getAttribute('aria-pressed'),'true');
   await p.locator('[data-part-tool=pan]').click();assert.equal(await p.locator('[data-part-vertex]').count(),0);
   await p.locator('[data-part-tool=houses]').click();const h=p.locator('#partitionEditMap [data-split-house][aria-pressed=true]').first(),hi=await h.getAttribute('data-split-house'),same=p.locator('#partitionEditMap [data-split-house="'+hi+'"]');await h.press('Enter');assert.equal(await same.getAttribute('aria-pressed'),'false');assert.equal(await editor.locator('button.primary').isDisabled(),true);const review=p.locator('#partitionAddressReview');
   await review.locator('summary').click();
   await review.locator('#partitionAddressRegion').selectOption('0');
   const checkbox=review.locator(`[data-review-house="${hi}"]`);
   assert.equal(await checkbox.isChecked(),false);
   await checkbox.check();
   assert.equal(await same.getAttribute('aria-pressed'),'true');
   await review.locator('summary').click();
   await p.locator('#partitionApplyHouses').click();await p.locator('[data-part-tool=move][aria-pressed=true]').waitFor();assert.equal(requests.length,2);assert.equal(requests[1].data.plan_only,true);assert.equal(await editor.locator('[name=number]').inputValue(),'103');
   await p.locator('[data-work=partition-addresses]').click();await form.waitFor();assert.equal(await form.locator('[name=number]').inputValue(),'103');assert.equal(await form.locator('[name=address_ids]:checked').count(),4);
   const markerIndex=await p.locator('[data-split-house][aria-pressed=true]').first().getAttribute('data-split-house'),marker=p.locator('[data-split-house="'+markerIndex+'"]');await marker.press('Enter');assert.equal(await form.locator('[name=address_ids]:checked').count(),3);await marker.press('Enter');assert.equal(await form.locator('[name=address_ids]:checked').count(),4);
   await p.locator('[data-work=split-alternatives]').click();assert.ok(await p.locator('[data-work=pick-split-alternative]').count()>=2);await p.locator('[data-work=pick-split-alternative]').first().click();assert.match(await p.locator('#splitLiveCounts').innerText(),/Selected: 4 visits/);
   await form.locator('[name=address_ids]:checked').last().uncheck();await form.locator('button.primary').click();await editor.waitFor();assert.equal(requests.length,3);assert.equal(requests[2].data.address_ids.length,3);
   await editor.locator('button.primary').click();await p.locator('#restructureConfirm').waitFor();assert.equal(requests.length,4);assert.equal(requests[3].data.edited_polygons.length,2);assert.equal(requests[3].data.retained_number,'120');assert.match(await p.locator('#dialog').innerText(),/history changes from 101 to 120/);
   assert.equal(await p.locator('#restructureConfirm').inputValue(),'');assert.equal(await p.evaluate(()=>state.cards.length),3,'Preview must not split');
   await p.locator('#splitMapPreview').waitFor();assert.equal(await p.locator('[data-split-preview-card]').count(),2);assert.equal(await p.locator('#splitMapPreview svg').count(),3);assert.equal(await p.locator('#splitMapPreview > svg circle').count(),8);
   await p.locator('#splitPreviewZoomIn').click();assert.notEqual(await p.locator('#splitCombinedMap').getAttribute('viewBox'),'0 0 300 300');await p.locator('#splitPreviewZoomFit').click();assert.equal(await p.locator('#splitCombinedMap').getAttribute('viewBox'),'0 0 300 300');
   await p.locator('[data-work=manual-split]').click();await p.locator('#manualSplitMap').waitFor();await p.locator('#manualSplitAngle').fill('0');await p.locator('#manualSplitPosition').fill('500');assert.match(await p.locator('#manualSplitCounts').innerText(),/Selected: 4 visits/);await p.locator('#manualSplitPosition').fill('0');assert.equal(await p.locator('[data-work-form=manual-split] button.primary').isDisabled(),true);await p.locator('#manualSplitPosition').fill('500');await p.locator('[data-work-form=manual-split] button.primary').click();await p.locator('#splitMapPreview').waitFor();assert.equal(requests.length,5);assert.deepEqual(requests[4].data.split_line,{angle:0,position:500});
   await p.locator('[data-work=edit-partition]').click();await editor.waitFor();await p.locator('#partitionOriginal').selectOption('0');const endpoint=p.locator('[data-part-vertex][aria-label="Move endpoint along the outer boundary"]').first(),geometryBefore=await p.locator('[name=geometry]').inputValue();await endpoint.press('ArrowRight');assert.notEqual(await p.locator('[name=geometry]').inputValue(),geometryBefore);await p.locator('#partitionEditUndo').click();assert.equal(await p.locator('[name=geometry]').inputValue(),geometryBefore);await p.locator('[data-part-edge]').first().press('Enter');assert.ok(await p.locator('[data-part-vertex]').count()>=3);await p.locator('[data-part-vertex][aria-label="Move boundary vertex"]').first().press('Delete');assert.equal(await p.locator('[data-part-vertex][aria-label="Move boundary vertex"]').count(),0);await p.locator('[data-part-edge]').first().press('Enter');
   // With a real automatic split, move both outside endpoints past a
   // corner onto the side edges; the server must accept the rebuilt outline.
   const parent=await p.evaluate(id=>card(id).geo_polygon,fixture.cards.source);
   const screen=point=>p.evaluate(({point,parent})=>{const frame=Workspace.splitMapFrame(parent),svg=document.querySelector('#partitionEditMap'),target=svg.createSVGPoint();target.x=frame.x(point);target.y=frame.y(point);const q=target.matrixTransform(svg.getScreenCTM());return {x:q.x,y:q.y};},{point,parent});
   const endpointPoints=()=>p.locator('[data-part-vertex][aria-label="Move endpoint along the outer boundary"]').evaluateAll(nodes=>nodes.map(node=>({x:Number(node.getAttribute('cx')),y:Number(node.getAttribute('cy')),rect:node.getBoundingClientRect().toJSON()})));
   const dragEndpoint=async(side,point)=>{
    const from=(await endpointPoints()).sort((a,b)=>side==='top'?a.y-b.y:b.y-a.y)[0].rect,to=await screen(point);
    await p.mouse.move(from.x+from.width/2,from.y+from.height/2);await p.mouse.down();await p.mouse.move(to.x,to.y,{steps:10});await p.mouse.up();
   };
   await p.locator('#partitionEditMap').scrollIntoViewIfNeeded();
   const west=parent[0][0],east=parent[1][0],south=parent[0][1],north=parent[2][1],height=north-south;
   const sideGeometry=()=>p.locator('[name=geometry]').inputValue().then(JSON.parse);
   const sharedSide=async(lng)=>{const [a,b]=await sideGeometry();return a.find(q=>q[0]===lng&&q[1]>south&&q[1]<north&&b.some(r=>r.join()===q.join()));};
   await dragEndpoint('bottom',[west,south+height*.2]);assert.ok(await sharedSide(west),'Bottom endpoint reaches the west edge past the corner');
   await dragEndpoint('top',[east,north-height*.2]);assert.ok(await sharedSide(east),'Top endpoint reaches the east edge past the corner');
   assert.ok(await sharedSide(west),'Moving the second endpoint preserves the first');
   assert.equal(await editor.locator('button.primary').isEnabled(),true);
   await editor.locator('button.primary').click();await p.locator('#splitMapPreview').waitFor();assert.equal(requests.length,6);assert.equal(requests[5].data.edited_polygons.length,2);assert.equal(await p.locator('[data-split-preview-card]').count(),2);
   assert.equal(await p.evaluate(()=>JSON.stringify([state.cards,state.loans,state.completions,state.notes])),before);assert.ok(requests.every(r=>r.action==='card.restructure.preview'));
   // Alternating addresses on a straight street cannot be separated by one
   // straight cut. Planning must still open the editable map, not the old form.
   await p.evaluate(id=>Workspace.startSplitEditor(id,card(id).geo_addresses.filter((_,i)=>i%2===0).map(a=>a.id)),fixture.cards.source);
   await editor.waitFor();assert.equal(await form.count(),0);assert.equal(await p.locator('#partitionEditMap').count(),1);
   assert.match(await p.locator('#partitionPlanWarnings').innerText(),/initial proposal could not be used/);
   assert.equal(await p.locator('#restructureConfirm').count(),0);
   assert.equal(requests.length,7);assert.equal(requests[6].data.plan_only,true);
   assert.equal(await p.evaluate(()=>JSON.stringify([state.cards,state.loans,state.completions,state.notes])),before);
   await p.locator('#dialog .dialogClose').click();await p.locator('[data-split-suggestions=open]').click();assert.equal(await p.locator('#splitTarget').inputValue(),'50','Temporary trial target resets to congregation limit when reopening');assert.equal(await p.locator('#splitBoxOnly').isChecked(),true);if(width===1440){await p.locator('#splitTarget').fill('51');await p.locator('[data-split-suggestions=save-limit]').click();await p.waitForFunction(()=>state.settings.split_visit_limit===51&&SaveStatus.kind==='saved');await p.locator('#dialog .dialogClose').click();await p.reload();await p.waitForFunction(()=>typeof state!=='undefined'&&state&&SaveStatus.kind==='saved');await p.locator('[data-navigation=\"1:0\"]').click();await p.locator('[data-split-suggestions=open]').click();assert.equal(await p.locator('#splitTarget').inputValue(),'51');await p.locator('#splitTarget').fill('50');await p.locator('[data-split-suggestions=save-limit]').click();await p.waitForFunction(()=>state.settings.split_visit_limit===50&&SaveStatus.kind==='saved');}assert.deepEqual(errors,[]);await context.close();
   console.log('PASS actual split planner '+width+'px: local-only calculation, language and preferences, box/issued guard, exact proposed addresses and explicit server preview without apply.');
  }

  const multiContext=await browser.newContext({viewport:{width:1440,height:1000}});
  await multiContext.addCookies([fixture.cookie]);
  await multiContext.route('**/*',r=>new URL(r.request().url()).origin===fixture.origin?r.continue():r.abort());
  const multiPage=await multiContext.newPage();
  await multiPage.goto(fixture.origin);await multiPage.waitForFunction(()=>typeof state!=='undefined'&&state);
  await multiPage.evaluate(()=>SplitSuggestions.open());
  await multiPage.locator('#splitTarget').fill('2');
  await multiPage.locator(`[data-split-card="${fixture.cards.source}"] [data-split-suggestions=multi]`).click();
  assert.equal(await multiPage.locator('.splitSteps [aria-current=step]').textContent(),'Number of cards and card numbers');
  const count=multiPage.locator('#multiSplitCount');
  assert.equal(await count.locator('option').count(),18);
  assert.equal(await multiPage.locator('[data-work-form=multi-split] details').evaluate(el=>el.open),false,'Card settings are collapsed before preview');
  await count.selectOption('20');
  assert.equal(await multiPage.locator('[data-multi-card]:not([disabled])').count(),19);
  assert.deepEqual(await multiPage.evaluate(()=>[Workspace.splitPalette(20).length,Workspace.splitPalette(20)[8]===Workspace.splitPalette(20)[0]]),[20,true]);
  await count.selectOption('3');
  await multiPage.locator('[data-work-form=multi-split] button.primary').click();
  const multiEdit=multiPage.locator('[data-work-form=partition-edit]');await multiEdit.waitFor();
  assert.equal(await multiEdit.locator('[name^=new_number_]').count(),2);
  assert.equal(await multiEdit.locator('[name=new_number_0]').inputValue(),'');
  assert.equal(await multiPage.locator('.splitSteps [aria-current=step]').textContent(),'Boundaries and addresses');
  await multiEdit.locator('#partitionAddressReview summary').click();
  const addressRegions=multiEdit.locator('#partitionAddressRegion'),addressRows=multiEdit.locator('#partitionAddressRows li');
  await addressRows.first().waitFor();
  assert.equal(await addressRegions.locator('option').count(),3);
  assert.ok(await addressRows.count()>0);
  await addressRegions.selectOption('1');
  const address=(await addressRows.first().textContent()).trim();
  await multiEdit.locator('#partitionAddressQuery').fill(address);
  assert.equal(await addressRows.count(),1);
  await multiEdit.locator('#partitionAddressReview summary').click();

  const synthetic=await multiPage.evaluate(id=>{
   const source=card(id),P=source.geo_polygon,point=(x,y)=>[Number((P[0][0]+(P[1][0]-P[0][0])*x).toFixed(7)),Number((P[0][1]+(P[2][1]-P[0][1])*y).toFixed(7))];
   const S=point(.25,1),E=point(.52,1),T=point(.45,.62),V=point(.9,0),B=point(.3,0),K=point(.29,.83),Q=point(.292,.664),Q1=point(.27,.915),L=point(.1,0),U=point(.1,1);
   const spec=[[E,T,V,B,K,S],[L,B,K,S,U],[E,P[2],P[1],V,T],[P[0],L,U,P[3]]];
   Workspace.restructure={...Workspace.partitionEdit.draft,new_cards:[{},{},{}]};Workspace.restructureContext={page,generation:openDialog.generation,revision:state.revision};Workspace.splitPreviewResult.parts=spec.map((polygon,i)=>({polygon,number:i?'':source.number}));
   Workspace.partitionEditForm();
   const svg=document.querySelector('#partitionEditMap'),frame=Workspace.splitMapFrame(P);
   const grab=Array.from(svg.querySelectorAll('[data-part-vertex]')).find(el=>Math.abs(Number(el.getAttribute('cx'))-frame.x(E))<.01&&Math.abs(Number(el.getAttribute('cy'))-frame.y(E))<.01);
   const rect=grab.getBoundingClientRect(),target=svg.createSVGPoint();target.x=frame.x(Q);target.y=frame.y(Q);
   const project=p=>{target.x=frame.x(p);target.y=frame.y(p);const q=target.matrixTransform(svg.getScreenCTM());return [q.x,q.y];};return {from:[rect.x+rect.width/2,rect.y+rect.height/2],to:project(Q),to1:project(Q1),invalid:project(point(.8,.5)),Q,Q1};
  },fixture.cards.source);
  const dragTo=async point=>{await multiPage.mouse.move(...synthetic.from);await multiPage.mouse.down();await multiPage.mouse.move(...point);await multiPage.mouse.up();};
  const geometry=()=>multiPage.evaluate(()=>Workspace.partitionEdit.rings);
  const oldGeometry=await geometry();
  await dragTo(synthetic.invalid);
  assert.match(await multiPage.locator('#partitionEditError').innerText(),/valid shared boundary|bryde de fælles/);
  assert.deepEqual(await geometry(),oldGeometry);
  for(const [target,world] of [[synthetic.to1,synthetic.Q1],[synthetic.to,synthetic.Q]]){
   await dragTo(target);
   const moved=await geometry();
   const shared=moved.slice(0,3).flat().find(q=>moved.slice(0,3).every(r=>r.some(p=>p.join()===q.join()))&&Math.hypot(q[0]-world[0],q[1]-world[1])<.00006);
   assert.ok(shared,'A common T point is accepted on each side of the bend');
   assert.deepEqual(moved[3],oldGeometry[3],'An unrelated fourth region is untouched');
   if(target===synthetic.to1){await multiPage.locator('#partitionEditUndo').click();assert.deepEqual(await geometry(),oldGeometry);}
  }
  const symbol=multiPage.locator('[data-part-vertex]').first();
  const symbolWidth=async()=>await symbol.evaluate(x=>x.getBoundingClientRect().width);
  const oldWidth=await symbolWidth();await multiPage.locator('#partitionZoomIn').click();assert.ok(Math.abs((await symbolWidth())-oldWidth)<.8);
  await multiPage.locator('#partitionZoomFit').click();
  await multiEdit.locator('button.primary').click();assert.equal(await multiEdit.count(),1,'Cannot commit without numbers');
  await multiEdit.locator('[name=new_number_0]').fill('103');await multiEdit.locator('[name=new_number_1]').fill('105');await multiEdit.locator('[name=new_number_2]').fill('106');
  await multiEdit.locator('button.primary').click();await multiPage.locator('#restructureConfirm').waitFor();
  assert.equal(await multiPage.evaluate(()=>state.cards.length),3,'No cards are written in previews');
  const largeId=await multiPage.evaluate(async()=>{
   closeDialog();
   const records=Array.from({length:20},(_,i)=>({entity:'address',id:'large-fixture-'+i,road:'Fictional large split road',number:String(i+1),postcode:'9999',lng:10+i*.001,lat:55.1,count:1,type:'Hus'}));
   await mutate('geo.import',{records,source:'Fictional local test',label:'Large fictional split'},{close:false});
   const card=await mutate('geo.assign',{number:'901',address_ids:records.map(x=>x.id)},{close:false});return card.id;
  });
  await multiPage.evaluate(id=>Workspace.multiSplitForm(id),largeId);
  await count.selectOption('20');
  await multiPage.locator('[data-work-form=multi-split] button.primary').click();await multiEdit.waitFor();
  assert.equal(await multiEdit.locator('[name^=new_number_]').count(),19);
  assert.equal(await multiPage.locator('#partitionEditOverlay text').count(),20);
  assert.equal(await multiPage.evaluate(()=>state.cards.length),4,'Twenty-way preview creates no cards');
  await multiContext.close();

  // Existing transfer/finalization regression through internal form helper and real SQLite server; no public transfer suggestion button.
  const context=await browser.newContext({viewport:{width:1440,height:1000}});await context.addCookies([fixture.cookie]);await context.route('**/*',r=>new URL(r.request().url()).origin===fixture.origin?r.continue():r.abort());
  const p=await context.newPage(),errors=[],writes=[];p.on('pageerror',e=>errors.push(e.message));p.on('request',r=>{if(r.url().endsWith('/api/mutate')&&r.method()==='POST')writes.push(r.postDataJSON());});
  await p.goto(fixture.origin);await p.waitForFunction(()=>typeof state!=='undefined'&&state&&SaveStatus.kind==='saved');
  async function planner(target){await p.locator('[data-navigation="1:0"]').click();await p.locator('[data-split-suggestions=open]').click();await p.locator('#splitTarget').fill(String(target));}
  async function approve(){await p.locator('#restructureConfirm').fill('ÆNDR KORT');await p.locator('[data-work=apply-restructure]').evaluate(b=>{b.click();b.click();});try{await p.waitForFunction(()=>!document.querySelector('#dialog').open&&SaveStatus.kind==='saved',{},{timeout:10000});}catch(error){throw Error(JSON.stringify(await p.evaluate(()=>({save:SaveStatus.kind,message:SaveStatus.message,detail:String(SaveStatus.detail||''),toast:document.querySelector('#toast')?.textContent,dialog:document.querySelector('#dialog')?.innerText})))+' '+error.message);}}
  await planner(4);assert.equal(await p.locator('[data-split-suggestions=transfer]').count(),0);await p.evaluate(ids=>{const source=card(ids.source),target=card(ids.target);SplitSuggestions.transferForm(source,target,source.geo_addresses.slice(0,2));},fixture.cards);const transfer=p.locator('[data-work-form=redistribute]');await transfer.locator('[name=policy]').selectOption('latest');await p.locator('#navigationLanguage').selectOption('da');assert.equal(await transfer.locator('[name=policy]').inputValue(),'latest');await p.locator('#navigationLanguage').selectOption('en');await transfer.locator('button.primary').click();await p.locator('#restructureConfirm').waitFor();assert.match(await p.locator('#dialog').innerText(),/Scheduling reference/);const start=writes.filter(x=>x.action==='card.restructure.apply').length;await approve();assert.equal(writes.filter(x=>x.action==='card.restructure.apply').length,start+1,'Double click must not repeat apply');
  let moved=await p.evaluate(id=>state.cards.find(c=>c.id===id),fixture.cards.target);assert.equal(moved.last_completed,'2026-01-02');assert.equal(moved.planning_date,'2026-03-02');assert.equal(moved.address_ids.length,4);assert.equal(await p.evaluate(()=>state.completions.length),2);
  await planner(5);assert.equal(await p.locator('[data-split-suggestions=transfer]').count(),0);await p.evaluate(ids=>{const source=card(ids.source),target=card(ids.target);SplitSuggestions.transferForm(source,target,source.geo_addresses.slice(0,1));},fixture.cards);const interim=p.locator('[data-work-form=redistribute]');await interim.locator('[name=policy]').selectOption('interim');await interim.locator('[name=interim_number]').fill('I105');await interim.locator('[name=interim_name]').fill('Fictional batch');await p.locator('#navigationLanguage').selectOption('da');assert.equal(await interim.locator('[name=interim_number]').inputValue(),'I105');assert.equal(await interim.locator('[name=policy]').inputValue(),'interim');await interim.locator('button.primary').click();await approve();
  const stage=await p.evaluate(()=>state.cards.find(c=>c.number==='I105'));assert.equal(stage.last_completed,null);assert.equal(stage.interim_transfer.status,'pending');assert.equal(await p.evaluate(id=>state.cards.find(c=>c.id===id).address_ids.length,fixture.cards.target),4);
  await p.evaluate(async id=>await mutate('loan.issue',{card_id:id,publisher_name:'Fictional interim reader',date:state.today,initial:true}),stage.id);await planner(5);assert.equal(await p.locator('[data-split-suggestions=finalize]').isDisabled(),true);await p.locator('#dialog .dialogClose').click();await p.evaluate(async id=>await mutate('loan.finish',{id:loanFor(id).id,date:state.today,complete:true,retain:false}),stage.id);
  const completed=await p.evaluate(()=>JSON.stringify(state.completions));await planner(5);await p.locator('[data-split-suggestions=finalize]').click();await p.locator('[data-work-form=redistribute] button.primary').click();await approve();assert.equal(await p.evaluate(()=>JSON.stringify(state.completions)),completed);assert.equal(await p.evaluate(id=>state.archived_cards.find(c=>c.id===id).interim_transfer.status,stage.id),'finalized');
  moved=await p.evaluate(id=>state.cards.find(c=>c.id===id),fixture.cards.target);assert.equal(moved.last_completed,'2026-01-02');assert.equal(moved.planning_date,await p.evaluate(()=>state.today));assert.equal(moved.address_ids.length,5);
  await p.locator('#navigationLanguage').selectOption('en');await p.evaluate(id=>detail(id),fixture.cards.target);assert.match(await p.locator('#dialog').innerText(),/Scheduling reference/);assert.match(await p.locator('#dialog').innerText(),/Completion events and S-13 history stay unchanged/);await p.setViewportSize({width:390,height:1000});await p.screenshot({path:path.join(out,'transfer-reference-en-390.png'),fullPage:false});assert.deepEqual(errors,[]);await context.close();
  console.log('PASS preserved internal transfer and interim issue/return/finalize, real typed approval, duplicate guard, retained history, scheduling reference and print reminders.');
 }finally{if(browser)await browser.close();child.kill('SIGTERM');}
})().catch(e=>{console.error(e);process.exitCode=1});
