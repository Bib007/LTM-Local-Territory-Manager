// Fictional public recipes/status/files. No Google account, credentials or real upload.
'use strict';
const assert=require('node:assert/strict'),fs=require('node:fs'),path=require('node:path'),vm=require('node:vm');
const read=n=>fs.readFileSync(path.join(__dirname,'../app',n),'utf8'),nodes=new Map(),writes=[];
const get=id=>{if(!nodes.has(id))nodes.set(id,{innerHTML:'',textContent:'',value:'',checked:false,disabled:false,dataset:{},style:{},open:false,showModal(){this.open=true;},close(){this.open=false;},addEventListener(){}});return nodes.get(id);};
class Reader{readAsDataURL(){this.result='data:image/png;base64,RklDVElPTkFM';this.onload();}}
const c={console,Date,Intl,Map,Set,Math,Number,String,JSON,Array,Object,Promise,writes,FileReader:Reader,frontResizeObserver:null,DistrictMap:{map:{},id:'c1',dispose(){this.map=null;}},setTimeout(){},clearTimeout(){},window:{confirm:()=>true,addEventListener(){}},document:{getElementById:get,querySelector:()=>({content:'FICTIONAL'}),querySelectorAll:()=>[],addEventListener(){}},fetch(){throw Error('Network forbidden');}};
vm.createContext(c);for(const n of ['i18n.js','share-ui.js'])vm.runInContext(read(n),c);const src=read('app.js');vm.runInContext(src.slice(0,src.indexOf('(async()=>{try{await refresh();')),c);const run=s=>vm.runInContext(s,c);
run(`state={revision:'fictional-r1',settings:{drive_sharing_enabled:true},cards:[{id:'c1',number:'101',name:'Kort <fictional>',address_ids:['a1'],geo_polygon:[[10,55],[10.01,55],[10,55.01]]}],ib:[{road:'PRIVATE_INVENTED_IB'}],publishers:[{name:'PRIVATE_INVENTED_PERSON'}],areas:[],public_maps:[]};page='Indstillinger';Navigation={settingsSection:'sharing'};render=()=>{};toast=()=>{};MapBackground={change:async()=>{}};MapExport={osmSnapshot:()=>({backgroundImage:'data:image/png;base64,RklDVElPTkFM',viewBounds:[10,55,10.01,55.01]}),blob:async(id,kind,options)=>{if(Object.keys(options).sort().join()!=='publicCard,publicMembers')throw Error('Only public recipe');return {};}};`);
const statuses=['unpublished','queued','retry','failed','published','ready','access_retry','access_failed','withdraw_retry','withdraw_failed','private','review'];c.statuses=statuses;c.shareFixture={connected:true,account:'Account <fictional>',cards:[{card_id:'c1',number:'101',status:'ready',front_url:'https://example.invalid/FICTIONAL',url:'https://example.invalid/FICTIONAL',file_id:'fake',render_refresh:true}]};c.recipe={card:{id:'c1',number:'101',name:'Public'},members:[{id:'a1',road:'Public road'}],fingerprint:'FICTIONAL_HASH',render_revision:2};
const contract=html=>(html.match(/(?:data-share|data-id|href|download|id)="[^"]*"/g)||[]).join('\n');
(async()=>{
 run('MapExport.publicTransparency=()=>45');
 run('delete state.settings.drive_sharing_enabled');
 assert.equal(run('ShareUI.html()'),'');
 assert.doesNotMatch(run('ShareUI.connectionHTML()'),/id="driveConnection"/);
 assert.equal(await run('ShareUI.load()'),false);
 run('state.settings.drive_sharing_enabled=true');
 assert.match(run('ShareUI.html()'),/id="driveTransparencyForm"/);
 assert.match(run('ShareUI.html()'),/id="driveMapTransparency"[^>]*value="45"/);
 assert.doesNotMatch(run('ShareUI.connectionHTML()'),/driveTransparencyForm/);
 run("state.profile={};ProfilesUI={has:()=>false}");assert.doesNotMatch(run('ShareUI.html()'),/driveTransparencyForm/);run("state.profile=null;delete globalThis.ProfilesUI");
 const contracts={};for(const lang of ['da','en']){run(`I18n.set('${lang}');ShareUI.data=shareFixture`);assert.match(run('ShareUI.html()'),lang==='en'?/page 2 is the print front/:/side 2 er printforsiden/);contracts[lang]=[];for(const status of statuses){run(`ShareUI.data={...shareFixture,cards:[{...shareFixture.cards[0],status:'${status}'}]}`);const html=run('ShareUI.content()');contracts[lang].push(contract(html));assert.doesNotMatch(html,/PRIVATE_|<fictional>/);assert.match(html,/Kort &lt;fictional&gt;/);}run('ShareUI.data={...shareFixture,cards:[{...shareFixture.cards[0],status:"access_retry",access_pending:true,issued:false}]}');assert.match(run('ShareUI.content()'),lang==='en'?/Waiting for Google to close access/:/Afventer lukning hos Google/);assert.doesNotMatch(run('ShareUI.content()'),/data-share="update"[^]*?Open preview/);}
 assert.deepEqual(contracts.en,contracts.da);
 // Out-of-order polling cannot replace newer access status or restore a stale public QR link.
 let oldRelease,newRelease;c.oldStatus=new Promise(r=>oldRelease=r);c.newStatus=new Promise(r=>newRelease=r);run('let loads=0;api=()=>++loads===1?oldStatus:newStatus');const old=run('ShareUI.load()'),recent=run('ShareUI.load()');newRelease({json:async()=>({...c.shareFixture,cards:[{...c.shareFixture.cards[0],status:'private',front_url:null,url:null}]})});await recent;oldRelease({json:async()=>c.shareFixture});await old;assert.equal(run('ShareUI.data.cards[0].status'),'private');assert.equal(run('state.public_maps.length'),0);
 // While reading a local connection file, polling never rebuilds its selected input.
 get('shareStatus').innerHTML='KEEP FILE INPUT';run('ShareUI.connecting=true;api=async()=>({json:async()=>shareFixture})');await run('ShareUI.load()');assert.equal(get('shareStatus').innerHTML,'KEEP FILE INPUT');run('ShareUI.connecting=false');
 // Slow preparation cannot replace a newer dialog; no publish request is made.
 let release;c.pending=new Promise(r=>release=r);run("DistrictMap.map={};DistrictMap.id='c1';api=()=>pending");let pending=run("ShareUI.prepare('c1')");run("openDialog('<form>NEWER DRAFT</form>')");release({json:async()=>c.recipe});await pending;assert.match(get('dialog').innerHTML,/NEWER DRAFT/);assert.equal(run('ShareUI.pending'),null);
 // Positive preview: exact public recipe, revision and approval gate; unapproved does nothing.
 run("DistrictMap.map={};DistrictMap.id='c1';api=async()=>({json:async()=>recipe})");await run("ShareUI.prepare('c1')");assert.match(get('dialog').innerHTML,/Publish card 101/);assert.doesNotMatch(get('dialog').innerHTML,/PRIVATE_/);get('shareApproved').checked=false;run('api=async(url,data)=>{writes.push({url,data});return {json:async()=>shareFixture}}');await run('ShareUI.publish()');assert.equal(writes.length,0);

 // Fictional slow rendering: do not post an upload until the new preview is complete and approved.
 let renderRelease;c.renderWait=new Promise(r=>renderRelease=r);c.originalRender=run('MapExport.blob');
 run('MapExport.blob=async()=>renderWait');get('shareHouseNumbers').checked=false;
 let rendering=run('ShareUI.updateHouseNumbers(false)');assert.equal(run('ShareUI.activity.phase'),'generating');assert.equal(get('shareHouseNumbers').disabled,true);
 get('shareApproved').checked=true;await run('ShareUI.publish()');assert.equal(writes.length,0,'A click cannot upload while generating');
 await run('ShareUI.updateHouseNumbers(true)');assert.equal(get('shareHouseNumbers').checked,true,'Overlapping toggle restores the saved choice');
 renderRelease({});await rendering;assert.equal(run('ShareUI.pending.showHouseNumbers'),false);assert.equal(run('ShareUI.activity.phase'),'complete');assert.equal(get('shareApproved').checked,false);
 // A failed regeneration preserves the previous PNG and offers one retry.
 const beforePNG=run('ShareUI.pending.png'),beforeId=run('ShareUI.pending.request_id');
 run('MapExport.blob=async()=>{throw Error("Fictional render failure")}');get('shareHouseNumbers').checked=true;
 await assert.rejects(run('ShareUI.updateHouseNumbers(true)'),/Fictional render failure/);
 assert.equal(run('ShareUI.pending.png'),beforePNG);assert.equal(run('ShareUI.pending.request_id'),beforeId);
 assert.equal(run('ShareUI.activity.retry'),'house');assert.equal(get('shareHouseNumbers').checked,false);
 run('MapExport.blob=async()=>({})');await run('ShareUI.retryHouseNumbers()');
 assert.equal(run('ShareUI.pending.showHouseNumbers'),true);assert.equal(run('ShareUI.activity.phase'),'complete');
 assert.notEqual(run('ShareUI.pending.request_id'),beforeId);run('MapExport.blob=originalRender');
 // Only a reported active worker may display "uploading"; queueing is not upload progress.
 run('ShareUI.progress("queued","c1",{watchUpload:true})');
 run('ShareUI.observeUpload([{card_id:"c1",status:"queued",upload_active:false}])');assert.equal(run('ShareUI.activity.phase'),'queued');
 run('ShareUI.observeUpload([{card_id:"c1",status:"queued",upload_active:true}])');assert.equal(run('ShareUI.activity.phase'),'uploading');
 run('ShareUI.observeUpload([{card_id:"c1",status:"retry",upload_active:false}])');assert.equal(run('ShareUI.activity.phase'),'queued');
 run('ShareUI.observeUpload([{card_id:"c1",status:"ready",upload_active:false,outdated:false}])');assert.equal(run('ShareUI.activity.phase'),'complete');
 // A changed data revision requires a new preview before sending any write.
 get('shareApproved').checked=true;run('state.revision="changed"');await assert.rejects(run('ShareUI.publish()'),/new preview/);assert.equal(writes.length,0);run('state.revision="fictional-r1"');
 // Deduplicate publish and preserve a newer dialog/navigation after the accepted write.
 let publishRelease;c.publishPending=new Promise(r=>publishRelease=r);run("api=async(url,data)=>{if(url==='/api/share/publish'){writes.push({url,data});return publishPending;}return {json:async()=>shareFixture};}");pending=run('ShareUI.publish()');await run('ShareUI.publish()');assert.equal(writes.length,1);assert.deepEqual(Object.keys(writes[0].data).sort(),['card_id','fingerprint','png','render_revision','request_id']);run("openDialog('<form>NEWER EDIT</form>');page='Distrikter'");publishRelease({});await pending;assert.equal(run('page'),'Distrikter');assert.match(get('dialog').innerHTML,/NEWER EDIT/);assert.equal(run('ShareUI.publishing'),false);
 // Late QR retrieval also respects newer modals.
 run("page='Indstillinger';api=async(url)=>url==='/api/share/status'?{json:async()=>shareFixture}:pending");c.pending=new Promise(r=>release=r);pending=run("ShareUI.qr('c1')");await new Promise(r=>setImmediate(r));run("openDialog('<form>NEWER QR DRAFT</form>')");release({text:async()=>'<svg/>'});await pending;assert.match(get('dialog').innerHTML,/NEWER QR DRAFT/);
 // An abandoned connection file is not sent; malformed syntax never echoes file bytes.
 let fileRelease;c.file={size:20,text:()=>new Promise(r=>fileRelease=r)};c.input=get('driveConnection');run('api=async(url,data)=>{writes.push({url,data});return {json:async()=>shareFixture}}');const before=writes.length;pending=run('ShareUI.connectFile(file,input)');run("page='Forside'");fileRelease('{"fictional_fixture":true}');await pending;assert.equal(writes.slice(before).filter(w=>w.url==='/api/share/connect').length,0);assert.equal(get('driveConnection').disabled,false);
 c.bad={size:20,text:async()=>'{PRIVATE_INVENTED_BYTES'};await assert.rejects(run('ShareUI.connectFile(bad,input)'),e=>/not valid JSON/.test(e.message)&&!/PRIVATE_/.test(e.message));assert.equal(run('ShareUI.connecting'),false);
 // Explicit disconnect/withdraw cancellations never send a write.
 c.window.confirm=()=>false;const beforeCancel=writes.length;await run("ShareUI.handle('withdraw','c1')");await run("ShareUI.handle('disconnect')");assert.equal(writes.length,beforeCancel);
 // The actual approved publish handler sends identical public-only bytes/keys on both languages.
 const approved={};for(const language of ['da','en']){run(`I18n.set('${language}');page='Indstillinger';state.revision='fictional-r1';DistrictMap.map={};DistrictMap.id='c1';api=async(url,data)=>{writes.push({url,data});return {json:async()=>url==='/api/share/prepare'?recipe:shareFixture};}`);await run("ShareUI.prepare('c1')");get('shareApproved').checked=true;const start=writes.length;await run('ShareUI.publish()');approved[language]=JSON.parse(JSON.stringify(writes.slice(start).find(w=>w.url==='/api/share/publish').data));}assert.match(approved.en.request_id,/^ltm-[a-z0-9-]{12,}$/);assert.match(approved.da.request_id,/^ltm-[a-z0-9-]{12,}$/);const stripRequestId=({request_id,...rest})=>rest;assert.deepEqual(stripRequestId(approved.en),stripRequestId(approved.da));
 // Dated previews use exactly the server-rendered PNG and explicit date-update approval.
 c.recipe={...c.recipe,render_revision:7,date_updates:true,date_fingerprint:'FICTIONAL_DATES'};const dated={};
 for(const language of ['da','en']){
  run(`I18n.set('${language}');page='Indstillinger';state.revision='fictional-r1';DistrictMap.map={};DistrictMap.id='c1';api=async(url,data)=>{writes.push({url,data});return {json:async()=>url==='/api/share/prepare'?recipe:url==='/api/share/date-preview'?{png:'data:image/png;base64,SERVER_DATED_IMAGE',date_fingerprint:recipe.date_fingerprint}:shareFixture};}`);
  await run("ShareUI.prepare('c1')");assert.match(get('dialog').innerHTML,/SERVER_DATED_IMAGE/);get('shareApproved').checked=true;const start=writes.length;await run('ShareUI.publish()');dated[language]=JSON.parse(JSON.stringify(writes.slice(start).find(w=>w.url==='/api/share/publish').data));
 }
 assert.match(dated.en.request_id,/^ltm-[a-z0-9-]{12,}$/);assert.deepEqual(stripRequestId(dated.en),stripRequestId(dated.da));assert.equal(dated.en.date_updates,true);assert.equal(dated.en.date_fingerprint,'FICTIONAL_DATES');assert.equal(dated.en.png,'data:image/png;base64,SERVER_DATED_IMAGE');
 let dateRelease;c.datePending=new Promise(r=>dateRelease=r);run("DistrictMap.map={};DistrictMap.id='c1';api=async(url)=>url==='/api/share/prepare'?{json:async()=>recipe}:datePending");
 const datedPending=run("ShareUI.prepare('c1')");await new Promise(r=>setImmediate(r));run("openDialog('<form>NEWER DATE DRAFT</form>')");dateRelease({json:async()=>({png:'OLD DATE PREVIEW'})});await datedPending;assert.match(get('dialog').innerHTML,/NEWER DATE DRAFT/);assert.equal(run('ShareUI.pending'),null);
 c.good={size:26,text:async()=>'{"fictional_fixture":true}'};run('api=async(url,data)=>{writes.push({url,data});return {json:async()=>shareFixture}}');await run('ShareUI.connectFile(good,input)');assert.deepEqual(JSON.parse(JSON.stringify(writes.findLast(w=>w.url==='/api/share/connect').data)),{fictional_fixture:true});assert.equal(get('driveConnection').value,'');
 // The bulk flow reviews cards individually and publishes only the chosen preview.
 const startBatch=writes.length;
 run(`closeDialog();page='Indstillinger';state.cards.push({id:'c2',number:'102'});globalThis.GeoUI={loaded:true};
 MapExport.blob=async(id,kind,options)=>{if(options.publicCard.id!==id||kind!=='local')throw Error('wrong public recipe');return {};};
 api=async(url,data)=>{writes.push({url,data});return {json:async()=>url==='/api/share/prepare'?
 {...recipe,card:{...recipe.card,id:data.card_id,number:data.card_id==='c1'?'101':'102'},date_updates:false}:
 url==='/api/share/publish'?{ok:true}:shareFixture};};`);
 await run('ShareUI.startBatch()');
 assert.match(get('shareBatch').innerHTML,/101/);
 await run('ShareUI.batchRender(false)');
 assert.doesNotMatch(get('shareBatch').innerHTML,/id="shareBatchNumbers" checked/);
 await run('ShareUI.batchAdvance(true)');
 assert.match(get('shareBatch').innerHTML,/102/);
 await run('ShareUI.batchAdvance(false)');
 assert.equal(writes.slice(startBatch).filter(w=>w.url==='/api/share/publish').length,0);
 await run('ShareUI.batchPublish()');
 assert.deepEqual(writes.slice(startBatch).filter(w=>w.url==='/api/share/publish').map(w=>w.data.card_id),['c1']);
 console.log('Sharing/QR: bilingual stable actions/URLs, escaped fictional data, access states, newest polling, abandoned preview/QR/file guards, unchanged public-only approval payload, revision check and duplicate/late publish protection passed.');
})().catch(e=>{console.error(e);process.exitCode=1;});
