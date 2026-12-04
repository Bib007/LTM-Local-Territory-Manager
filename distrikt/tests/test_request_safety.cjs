// Real API/queue/refresh handlers and invented responses; no real server, files or accounts.
'use strict';
const assert=require('node:assert/strict'),fs=require('node:fs'),path=require('node:path'),vm=require('node:vm');
const read=name=>fs.readFileSync(path.join(__dirname,'../app',name),'utf8');
const nodes=new Map(),requests=[],timers=[],windowEvents={};
const get=id=>{if(!nodes.has(id))nodes.set(id,{innerHTML:'',outerHTML:'',textContent:'',value:'',dataset:{},style:{},open:false,hasForm:false,showModal(){this.open=true;},close(){this.open=false;},querySelector(selector){return selector==='form'&&this.hasForm?{}:null;},addEventListener(){}});return nodes.get(id);};
const fixture={revision:'r1',today:'2026-10-17',cards:[],areas:[],notes:[],settings:{}};
const response=(payload,status=200,broken=false)=>({ok:status<400,status,json:async()=>{if(broken)throw Error('Invented broken JSON');return payload;},clone(){return {json:async()=>{if(broken)throw Error('Invented broken JSON');return payload;}};}});
let answer=async()=>response({ok:true}),confirmChoice=false;
const c={console,Date,Intl,Map,Set,Math,Number,String,JSON,Array,Object,Promise,frontResizeObserver:null,DistrictMap:{dispose(){}},
 setTimeout(fn,delay){timers.push({fn,delay});return timers.length;},clearTimeout(id){if(timers[id-1])timers[id-1].cleared=true;},
 window:{addEventListener(type,fn){windowEvents[type]=fn;},confirm:()=>confirmChoice},
 document:{getElementById:get,querySelector:()=>({content:'FICTIONAL_TOKEN'}),querySelectorAll:()=>[],addEventListener(){}},
 fetch:async(url,options={})=>{const request={url,body:options.body?JSON.parse(options.body):null};requests.push(request);return answer(request,options);}};
vm.createContext(c);for(const file of ['i18n.js','geo.js','workspace.js','navigation.js'])vm.runInContext(read(file),c);
const app=read('app.js');vm.runInContext(app.slice(0,app.indexOf('(async()=>{try{await refresh();')),c);
const run=code=>vm.runInContext(code,c);c.fixture=fixture;
run("state=JSON.parse(JSON.stringify(fixture));page='Indstillinger';render=()=>{};GeoUI.loaded=false;GeoUI.dirty=false;I18n.set('en');saved()");
const capture=async promise=>{try{await promise;assert.fail('Expected a rejection');}catch(error){return error;}};
const reset=()=>run("WriteGuard.reviewed();state=JSON.parse(JSON.stringify(fixture));saved();el('dialog').open=false;el('dialog').hasForm=false");
(async()=>{
 // A permanent task deletion must not wait for an unrelated, large geographic download.
 const realGeoLoad=run('GeoUI.load');let geoLoads=0;c.fastGeoLoad=async()=>{geoLoads++;};run('GeoUI.load=fastGeoLoad');
 // A complete, matching acknowledgement finishes without a second state request or a timer.
 const complete={...fixture,revision:'purged',publishers:[],loans:[],completions:[],ib:[],ignored:[],tasks:[],visits:[],recovery:[],maps:[]};
 const beforeSnapshot=requests.length,timersBeforeSnapshot=timers.length;
 answer=async request=>{assert.equal(request.url,'/api/mutate','No follow-up GET after the confirmed deletion');assert.equal(request.body.include_state,true);return response({result:{count:1},revision:complete.revision,geo_changed:false,state:complete});};
 await run("mutate('recovery.purge',{batch:'fictional-task-batch'},{close:false})");
 assert.equal(requests.length,beforeSnapshot+1);assert.equal(run('state.revision'),'purged');assert.equal(run('SaveStatus.kind'),'saved');assert.equal(run('WriteGuard.needsReview'),false);assert.equal(geoLoads,0);
 assert.ok(timers.slice(timersBeforeSnapshot).every(t=>t.delay===4500),'Only the dismissible result message has a timer');
 // Malformed or mismatched snapshots cannot masquerade as fresh data or repeat the write.
 for(const bad of [null,{...complete,revision:'different'},{...complete,cards:null}]){
  reset();const before=requests.length;
  answer=async request=>{assert.equal(request.url,'/api/mutate');return response({result:{count:1},revision:'purged',geo_changed:false,state:bad});};
  await capture(run("mutate('recovery.purge',{batch:'fictional-task-batch'},{close:false})"));
  assert.equal(requests.length,before+1);assert.equal(run('state.revision'),'purged');assert.equal(run('WriteGuard.uncertain'),false);assert.equal(run('WriteGuard.needsReview'),true);
 }
 reset();
 // An older server's receipt is acknowledged while the queue still synchronizes its overview.
 let releaseOverview;
 answer=async request=>request.url==='/api/mutate'?response({result:{count:1},revision:'legacy-confirmed',geo_changed:false}):new Promise(resolve=>releaseOverview=resolve);
 const slowOverview=run("mutate('recovery.purge',{batch:'fictional-task-batch'},{close:false})");
 await new Promise(resolve=>setImmediate(resolve));assert.equal(run('SaveStatus.kind'),'saving');assert.match(run('SaveStatus.message'),/gemt.*opdaterer/);assert.equal(run('state.revision'),'legacy-confirmed');
 releaseOverview(response({...fixture,revision:'legacy-confirmed'}));await slowOverview;assert.equal(run('SaveStatus.kind'),'saved');
 answer=async request=>response(request.url==='/api/state'?{...fixture,revision:'r1'}:{result:{count:1},revision:'saved-delete',geo_changed:false});
 await run("mutate('recovery.purge',{batch:'fictional-task-batch'},{close:false})");
 assert.equal(geoLoads,0,'Non-geographic deletion does not transfer all address/map data');
 answer=async request=>response(request.url==='/api/state'?{...fixture,revision:'r1'}:{result:{},revision:'saved-card',geo_changed:true});
 await run("mutate('card.save',{id:'fictional-card',name:'Fictional updated name'},{close:false})");assert.equal(geoLoads,0,'Ordinary card saves do not introduce a new geographic transfer');
 await run("mutate('delete',{module:'cards',id:'fictional-card'},{close:false})");assert.equal(geoLoads,1,'Changed geographic ownership is refreshed');
 answer=async request=>response(request.url==='/api/state'?{...fixture,revision:'r1'}:{result:{},revision:'old-server'});
 await run("mutate('restore',{batch:'fictional-batch'},{close:false})");assert.equal(geoLoads,2,'Older servers retain the conservative refresh');
 c.realGeoLoad=realGeoLoad;run('GeoUI.load=realGeoLoad');reset();
 // A POST preview is a read: failures preserve drafts and do not claim an uncertain write.
 answer=async()=>{throw Error('Invented offline');};
 for(const code of ["api('/api/state')","api('/api/mutate',{action:'geo.preview',data:{}})","api('/api/share/prepare',{card_id:'fictional'})"]){
  const error=await capture(run(code));c.lastError=error;run('failed(lastError)');assert.equal(error.writing,false);assert.equal(run('WriteGuard.uncertain'),false);assert.equal(run('SaveStatus.kind'),'saved');
 }
 // Known rejections and expired sessions differ from an unknown write outcome.
 answer=async()=>response({error:'Data er ændret fra en anden fane eller enhed. Genindlæs data før du gemmer; dine felter er ikke overskrevet.'},400);
 c.lastError=await capture(run("api('/api/mutate',{action:'note.save',data:{text:'Invented'}})"));run('failed(lastError)');assert.equal(run('WriteGuard.uncertain'),false);assert.match(get('saveState').innerHTML,/The change was rejected/);
 run("I18n.errorContent(el('formError'),lastError)");assert.match(get('formError').textContent,/another tab or device/);run("I18n.set('da');I18n.errorContent(el('formError'),lastError)");assert.match(get('formError').textContent,/anden fane/);run("I18n.set('en')");
 answer=async()=>response({},401);await capture(run("api('/api/state')"));assert.equal(run('WriteGuard.uncertain'),false);assert.equal(run('WriteGuard.loginExpired'),true);assert.match(get('saveState').innerHTML,/session has expired/);
 get('dialog').open=true;get('dialog').hasForm=true;const beforeExpiredClose=requests.length;confirmChoice=false;await run('closeRequested()');assert.equal(get('dialog').open,true);confirmChoice=true;await run('closeRequested()');assert.equal(get('dialog').open,false);assert.equal(requests.length,beforeExpiredClose,'Expired login never triggers autosave on close');
 reset();
 // An ambiguous first write cancels the queued second write and blocks any explicit resend.
 let rejectWrite;answer=()=>new Promise((resolve,reject)=>{rejectWrite=reject;});
 const first=run("mutate('note.save',{text:'FIRST INVENTED NOTE'})");const firstResult=capture(first);
 const second=run("mutate('note.save',{text:'SECOND INVENTED NOTE'})");const secondResult=capture(second);
 await new Promise(resolve=>setImmediate(resolve));const sent=requests.length;rejectWrite(Error('Invented lost response'));
 assert.equal((await firstResult).kind,'uncertain');assert.equal((await secondResult).kind,'blocked');assert.equal(requests.length,sent);assert.equal(run('WriteGuard.uncertain'),true);
 const beforeBlocked=requests.length;await capture(run("api('/api/share/publish',{fixture:true})"));assert.equal(requests.length,beforeBlocked);
 answer=async()=>response({ok:true});await run('Workspace.checkConnection()');run('saved()');assert.equal(run('WriteGuard.uncertain'),true);assert.equal(run('SaveStatus.kind'),'error');
 await run("api('/api/geo/pause',{})");await run("api('/api/logout',{})");assert.equal(run('WriteGuard.uncertain'),true,'Control actions do not prove the earlier write');
 get('cardForm').dataset.id='fictional';const autosaves=timers.filter(t=>t.delay===700).length;run('scheduleCardSave()');assert.equal(timers.filter(t=>t.delay===700).length,autosaves);
 // Declining close preserves the form. Accepting close never invokes autosave or repeats a POST.
 get('dialog').open=true;get('dialog').hasForm=true;get('dialog').innerHTML='INVENTED UNSAVED FORM';get('cardForm').value='INVENTED VALUE';
 const beforeClose=requests.length;confirmChoice=false;await run('closeRequested()');assert.equal(get('dialog').open,true);assert.equal(get('cardForm').value,'INVENTED VALUE');
 confirmChoice=true;await run('closeRequested()');assert.equal(get('dialog').open,false);assert.equal(requests.length,beforeClose);
 // An old manual refresh must not discard a newer edit or release the guard.
 let releaseReview;answer=()=>new Promise(resolve=>releaseReview=resolve);const staleReview=run("Workspace.handle('refresh',{})");await new Promise(resolve=>setImmediate(resolve));run("openDialog('<form>NEWER REVIEW DRAFT</form>')");releaseReview(response({...fixture,revision:'ignored-old-read'}));await staleReview;assert.equal(run('WriteGuard.uncertain'),true);assert.equal(run('state.revision'),'r1');assert.match(get('dialog').innerHTML,/NEWER REVIEW DRAFT/);await run('closeRequested()');
 // A newer page-form edit during refresh also retains the uncertainty guard.
 const field={name:'congregation',type:'text',value:'Fiktiv original'},pageForm={id:'settingsForm',dataset:{},querySelectorAll:()=>[field]};
 get('app').querySelectorAll=()=>[pageForm];
 const pageReview=run("Workspace.handle('refresh',{})");await new Promise(resolve=>setImmediate(resolve));field.value='Fiktiv nyere kladde';releaseReview(response({...fixture,revision:'ignored-page-read'}));await pageReview;
 assert.equal(run('WriteGuard.uncertain'),true);assert.equal(run('state.revision'),'r1');assert.equal(field.value,'Fiktiv nyere kladde');get('app').querySelectorAll=()=>[];
 // Only an explicit fresh snapshot releases the guard; it is still labelled for review.
 answer=async request=>response(request.url==='/api/state'?{...fixture,revision:'r2',notes:[{id:'server-note',text:'FIRST INVENTED NOTE'}]}:{ok:true});
 const beforeReview=requests.length;await run("Workspace.handle('refresh',{})");assert.equal(requests.slice(beforeReview).filter(r=>r.body).length,0);assert.equal(run('WriteGuard.uncertain'),false);assert.equal(run('state.revision'),'r2');assert.equal(run('SaveStatus.kind'),'review');
 // Broken acknowledgements and server errors are uncertain, even when HTTP headers arrived.
 for(const mode of ['broken','empty-revision','missing-revision','server-error']){
  reset();answer=async()=>mode==='server-error'?response({error:'Invented server failure'},500):mode==='empty-revision'?response({result:{},revision:''}):mode==='missing-revision'?response({result:{}}):response({},200,true);
  const error=await capture(run("api('/api/mutate',{action:'note.save',data:{text:'Invented'}})"));assert.equal(error.kind,'uncertain');assert.equal(run('WriteGuard.uncertain'),true);
 }
 reset();answer=async()=>response({},200,true);const brokenPreview=await capture(run("api('/api/mutate',{action:'setup.preview',data:{}})"));assert.equal(brokenPreview.kind,'response');assert.equal(run('WriteGuard.uncertain'),false);
 // A confirmed mutation followed by a failed refresh is saved, but requires a fresh snapshot.
 reset();answer=async request=>{if(request.url==='/api/mutate')return response({result:{id:'known'},revision:'r-confirmed'});throw Error('Invented refresh failure');};
 await capture(run("mutate('note.save',{id:'known',text:'Invented confirmed note'})"));assert.equal(run('WriteGuard.uncertain'),false);assert.equal(run('WriteGuard.needsReview'),true);assert.equal(run('SaveStatus.kind'),'review');assert.match(get('saveState').innerHTML,/The change is saved/);run('saved()');assert.equal(run('SaveStatus.kind'),'review');
 // Queue data is a snapshot. A later success cannot close or clear a newer dialog.
 reset();get('cardForm').dataset.id='';let releaseFirst,revision='r1';const queued=[];
 answer=async request=>{if(request.url==='/api/state')return response({...fixture,revision});queued.push(request.body);if(queued.length===1)return new Promise(resolve=>{releaseFirst=()=>{revision='r3';resolve(response({result:{},revision}));};});revision='r4';return response({result:{},revision});};
 run("openDialog('<form>OLDER FORM</form>');queuedData={text:'ORIGINAL QUEUED VALUE'}");
 const oldSave=run("mutate('note.save',{text:'FIRST'})"),queuedSave=run("mutate('note.save',queuedData)");await new Promise(resolve=>setImmediate(resolve));
 run("queuedData.text='CHANGED AFTER QUEUEING';openDialog('<form>NEWER FORM</form>')");get('formError').textContent='NEWER ERROR';releaseFirst();await Promise.all([oldSave,queuedSave]);
 assert.equal(queued[1].data.text,'ORIGINAL QUEUED VALUE');assert.equal(get('dialog').open,true);assert.match(get('dialog').innerHTML,/NEWER FORM/);assert.equal(get('formError').textContent,'NEWER ERROR');
 assert.equal(run('WriteGuard.uncertain'),false);assert.equal(run('WriteGuard.needsReview'),false);
 // A late card save cannot clear or close a newer form, even for a newly created card.
 reset();get('cardForm').reportValidity=()=>true;get('cardForm').dataset.id='';let releaseCard;
 c.cardWrite=new Promise(resolve=>releaseCard=resolve);run("const realMutate=mutate;cardFormData=()=>({name:'INVENTED'});mutate=()=>cardWrite;openDialog('<form>OLDER CARD</form>')");
 const cardSave=run('saveCard(true)');run("openDialog('<form>NEWER CARD</form>');dialogDirty=true");releaseCard();await cardSave;assert.equal(get('dialog').open,true);assert.equal(run('dialogDirty'),true);assert.match(get('dialog').innerHTML,/NEWER CARD/);run('mutate=realMutate');
 // A timed-out write is not replayed, and its timeout is always cleaned up.
 reset();c.AbortController=class{constructor(){this.signal={addEventListener:(name,fn)=>this.listener=fn};}abort(){this.signal.aborted=true;this.listener?.();}};
 answer=(request,options)=>new Promise((resolve,reject)=>options.signal.addEventListener('abort',()=>reject(Error('Invented timeout'))));
 const timeoutWrite=capture(run("api('/api/mutate',{action:'note.save',data:{text:'Invented timeout'}})"));const timeout=timers.at(-1);assert.equal(timeout.delay,60000);timeout.fn();assert.equal((await timeoutWrite).kind,'uncertain');assert.equal(timeout.cleared,true);assert.equal(run('WriteGuard.uncertain'),true);
 reset();run("Workspace.connectionState='connected'");answer=(request,options)=>new Promise((resolve,reject)=>options.signal.addEventListener('abort',()=>reject(Object.assign(Error('Invented timeout'),{name:'AbortError'}))));const timeoutRead=capture(run("api('/api/state')")),readTimer=timers.at(-1);assert.equal(readTimer.delay,30000);readTimer.fn();const readFailure=await timeoutRead;assert.equal(readFailure.writing,false);assert.equal(readFailure.kind,'timeout');assert.equal(run('Workspace.connectionState'),'connected');assert.equal(readTimer.cleared,true);assert.equal(run('WriteGuard.uncertain'),false);assert.equal(run('SaveStatus.kind'),'saved');
 // A GET timeout also covers a JSON body that stalls after successful HTTP headers.
 reset();answer=async(request,options)=>({ok:true,status:200,headers:{get:()=> 'application/json'},clone:()=>({json:()=>new Promise((resolve,reject)=>options.signal.addEventListener('abort',()=>reject(Error('Invented stalled body'))))})});
 const stalledBody=capture(run("api('/api/state')"));await new Promise(resolve=>setImmediate(resolve));const bodyTimer=timers.at(-1);bodyTimer.fn();assert.equal((await stalledBody).kind,'response');assert.equal(bodyTimer.cleared,true);assert.equal(run('WriteGuard.uncertain'),false);
 // A connection recovery is only liveness. Closing the entire green notice is UI-only.
 reset();run("Workspace.connectionChanged('offline')");
 assert.match(run('Workspace.connectionPanel()'),/Cannot reach the local server/);
 assert.doesNotMatch(run('Workspace.connectionPanel()'),/connection-dismiss/);
 await run("Workspace.handle('connection-dismiss',{})");assert.equal(run('Workspace.connectionIssue'),true);
 answer=async()=>response({ok:true});await run('Workspace.checkConnection(true)');
 assert.match(run('Workspace.connectionPanel()'),/Dismiss connection notice/);
 assert.match(run('Workspace.connectionPanel()'),/confirms neither sign-in nor saving/);
 const dismissalRequests=requests.length;
 run("WriteGuard.mark(new RequestError('Invented lost receipt','uncertain',0,'',true))");
 const previousEpoch=run('WriteGuard.epoch');
 await run("Workspace.handle('connection-dismiss',{})");
 assert.match(run('Workspace.connectionPanel()'),/aria-live="polite" hidden/);
 assert.equal(run('WriteGuard.uncertain'),true);assert.equal(run('WriteGuard.epoch'),previousEpoch);
 assert.match(get('saveState').innerHTML,/Saving is not confirmed/);
 assert.equal(requests.length,dismissalRequests);
 await run('Workspace.checkConnection()');assert.equal(run('Workspace.connectionIssue'),false);
 run("Workspace.connectionChanged('offline')");assert.equal(run('Workspace.connectionIssue'),true);
 assert.doesNotMatch(run('Workspace.connectionPanel()'),/connection-dismiss/);
 await run('Workspace.checkConnection(true)');assert.match(run('Workspace.connectionPanel()'),/connection-dismiss/);
 run("WriteGuard.reviewed();WriteGuard.requireRefresh(new RequestError('Invented stale overview','response'));");
 await run("Workspace.handle('connection-dismiss',{})");assert.equal(run('WriteGuard.needsReview'),true);
 assert.match(get('saveState').innerHTML,/The change is saved/);
 run("WriteGuard.loginExpired=true;failed(WriteGuard.error)");
 assert.match(get('saveState').innerHTML,/session has expired/);
 reset();run("Workspace.connectionChanged('offline')");await run('Workspace.checkConnection(true)');
 run("I18n.set('da')");assert.match(run('Workspace.connectionPanel()'),/Luk forbindelsesbesked/);
 run("I18n.set('en')");
 // Leaving Settings through the real sidebar must not silently erase the current form.
 reset();run("page='Indstillinger';state.settings.folder_minimum_configured=true");
 const settingsInput={name:'congregation',type:'text',value:'Fictional saved value'};
 const settingsForm={id:'settingsForm',dataset:{},querySelectorAll:()=>[settingsInput]};
 c.document.querySelectorAll=selector=>selector==='#app form'?[settingsForm]:[];
 run('SettingsViewDrafts.capture(document)');
 settingsInput.value='Fictional unsaved change';confirmChoice=false;
 await run("Navigation.go('0:0')");
 assert.equal(run('page'),'Indstillinger','Cancelling sidebar navigation preserves the settings page');
 assert.equal(settingsInput.value,'Fictional unsaved change');
 await run("Workspace.openFollowups()");
 assert.equal(run('page'),'Indstillinger','The direct follow-up shortcut also preserves the draft');
 confirmChoice=true;
 await run("Navigation.go('0:0')");
 assert.equal(run('page'),'Forside','Explicitly discarding the draft allows navigation');
 run("page='Indstillinger'");settingsInput.value='Fictional saved value';confirmChoice=false;
 await run("Navigation.go('0:0')");
 assert.equal(run('page'),'Forside','An unchanged form allows navigation without a confirmation');
 // Exercise a new publisher, which has no saved ID or autosave.
 const publisherInput={name:'name',type:'text',value:''};
 const publisherForm={id:'publisherForm',dataset:{id:''},querySelectorAll:()=>[publisherInput]};
 const dialog=get('dialog');
 dialog.querySelectorAll=selector=>selector==='form'?[publisherForm]:[];
 dialog.querySelector=selector=>selector==='form'?publisherForm:null;
 run("openDialog('<form>Fictional publisher</form>')");
 assert.equal(run('FormDrafts.unchanged(el("dialog").querySelector("form"))'),false,'A new form still needs a first write');
 publisherInput.value='Fictional publisher draft';
 await run('closeRequested()');
 assert.equal(dialog.open,true,'Declining discard keeps a new publisher draft open');
 await run("Navigation.go('0:1')");
 assert.equal(run('page'),'Forside','Sidebar navigation also keeps the open draft');
 assert.equal(publisherInput.value,'Fictional publisher draft');
 confirmChoice=true;
 await run('closeRequested()');
 assert.equal(dialog.open,false);
 run("openDialog('<form>Fictional publisher</form>')");
 publisherInput.value='Fictional submitted name';
 let releasePublisher;
 answer=async()=>{await new Promise(resolve=>releasePublisher=resolve);return response({revision:complete.revision,state:complete});};
 const savingPublisher=run("mutate('publisher.save',{name:'Fictional submitted name'})");
 await new Promise(resolve=>setImmediate(resolve));
 assert.equal(run("FormDrafts.dialogChanged(el('dialog'))"),false,'A submitted draft can finish saving in the background');
 publisherInput.value='Fictional newer draft';confirmChoice=false;
 await run('closeRequested()');
 assert.equal(dialog.open,true,'A newer draft still needs discard confirmation while a previous version is saving');
 releasePublisher();await savingPublisher;
 assert.equal(dialog.open,true,'The older save does not close the newer draft');
 reset();run('dialogDirty=false');confirmChoice=false;
 const issueSearch={id:'issueCardSearch',name:'',dataset:{},type:'search',value:''};
 const extraCard={name:'additional_card_id',type:'hidden',value:'fictional-extra-card'};
 const reviseIB={name:'revise_ib',type:'checkbox',checked:false};
 let deskFields=[issueSearch];
 const deskForm={id:'issueForm',dataset:{},querySelectorAll:()=>deskFields};
 dialog.querySelectorAll=selector=>selector==='form'?[deskForm]:[];
 dialog.querySelector=selector=>selector==='form'?deskForm:null;
 run("openDialog('<form>Fictional issue</form>')");
 issueSearch.value='Fictional lookup';
 assert.equal(run("FormDrafts.dialogChanged(el('dialog'))"),false,'Typing in the card lookup is not an edit to the issuance');
 deskFields.push(extraCard);
 await run('closeRequested()');
 assert.equal(dialog.open,true,'A selected additional card is part of the unsubmitted draft');
 const beforeReload={cancelled:false,preventDefault(){this.cancelled=true;}};
 windowEvents.beforeunload(beforeReload);
 assert.equal(beforeReload.cancelled,true,'Browser reload receives the draft protection signal');
 reset();
 const returnForm={id:'finishForm',dataset:{id:'fictional-loan'},querySelectorAll:()=>[reviseIB]};
 dialog.querySelectorAll=selector=>selector==='form'?[returnForm]:[];
 dialog.querySelector=selector=>selector==='form'?returnForm:null;
 run("openDialog('<form>Fictional return</form>')");
 assert.equal(run("FormDrafts.unchanged(el('dialog').querySelector('form'))"),false,'The return still needs a write with default values');
 reviseIB.checked=true;
 await run('closeRequested()');
 assert.equal(dialog.open,true,'Declining discard keeps the DNC choice on the return');
 let releaseReturn;
 answer=async()=>{await new Promise(resolve=>releaseReturn=resolve);return response({revision:complete.revision,state:complete});};
 const savingReturn=run("mutate('loan.finish',{id:'fictional-loan',revise_ib:true})");
 await new Promise(resolve=>setImmediate(resolve));
 await run('closeRequested()');
 assert.equal(dialog.open,false,'A submitted return can close while its receipt is pending');
 releaseReturn();await savingReturn;
 beforeReload.cancelled=false;
 windowEvents.beforeunload(beforeReload);
 assert.equal(beforeReload.cancelled,false,'A completed return does not leave a stale reload warning');
 console.log('Request safety: read-only previews, rejection/login distinction, unknown/invalid acknowledgements, cancelled queued writes, paused autosave, explicit snapshot review, known-save refresh failures and preserved newer dialogs passed.');
})().catch(error=>{console.error(error);process.exitCode=1;});
