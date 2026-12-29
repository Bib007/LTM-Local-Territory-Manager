'use strict';
const token=document.querySelector('meta[name="app-token"]').content;
let state=null,page='Forside',selected='',area='',status='Alle',query='',view='Liste',loanTab='Aktive',year=serviceYear(new Date().toISOString().slice(0,10)),reportTab='Rapport';
let deskTab='Udlever',cardTab='Kort';
// Marked returns only guide users through individual, explicitly confirmed forms.
let deskReturnSelected=new Set();
// Dedicated picker selection is independent from inventory bulk selections.
let folderCardPickerSelected=new Set();
// Territory sorting is independent of search, area and placement filters.
let territorySort='number',territoryKind='',territoryFilterOpen=false;
// Mutation acknowledgements can advance state.revision before its records are refreshed.
let historyRevision;
let addressTab='Mangler på kort',addressPostcode='',addressPage=0,ibSort='oldest',ibOnlyUnlinked=false;
let addressFiltersExpanded=false;
let mapImage='',mapDraft=[],mapCard='',editMap=false,saveQueue=Promise.resolve(),autosaveTimer=null,toastTimer=null;
const addressTypes=['Hus','Lejlighed','Lejlighedskompleks','Butik','Kontor','Virksomhed','Andet'];
const el=id=>document.getElementById(id);
const esc=v=>String(v??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const ui=(value,params)=>I18n.label(value,params);
const fmt=s=>s?new Date(s+'T12:00:00').toLocaleDateString('da-DK'):'—';
const cmp=(a,b)=>String(a).localeCompare(String(b),'da',{numeric:true});
const dayDiff=(a,b)=>Math.floor((Date.parse(a+'T12:00:00Z')-Date.parse(b+'T12:00:00Z'))/86400000);
function serviceYear(day){return Number(day.slice(0,4))+(day.slice(5)>='09-01'?1:0);}
const yearLabel=y=>`${y-1}/${y}`;
const card=id=>state.cards.find(c=>c.id===id);
const current=()=>card(selected);
const areaName=id=>state.areas.find(a=>a.id===id)?.name||'Intet område';
const publisherName=(id,fallback='Ukendt')=>state.publishers.find(p=>p.id===id)?.name||fallback;
const loanFor=id=>state.loans.find(l=>l.card_id===id&&!l.returned);
const visitsCount=c=>(c.addresses||[]).reduce((n,a)=>n+a.count,0);
const visitsKnown=c=>!!c.addresses?.length&&!c.addresses.some(a=>a.count_unknown);
const visitsText=c=>visitsKnown(c)?ui('{count} besøg',{count:visitsCount(c)}):ui('Ukendt besøgstal');
const visitTotal=cards=>cards.some(c=>!visitsKnown(c))?null:cards.reduce((n,c)=>n+visitsCount(c),0);
const folderEnabled=()=>state?.settings?.folder_enabled!==false;
const position=c=>c.haos_paper_blocked?'Spærret for papirudlån':c.planned?'Under opbygning':loanFor(c.id)?'Udleverede distriktskort':folderEnabled()&&c.in_folder?'Kort i mappen':'Kort i kassen';
const cardMatchesStatus=(c,filter)=>filter==='Alle'||filter===position(c)||filter==='Udleverede distriktskort'&&portalCardIsOut(c)||filter==='Ledige kort'&&!c.planned&&!c.haos_paper_blocked&&!loanFor(c.id)||filter==='Midlertidige'&&c.temporary||filter==='Portal: klargjort lokalt'&&isPlannedForPortal(c)||filter==='Portal: udgivet til gruppe'&&isPublishedForGroup(c);
const age=c=>{const date=typeof SplitSuggestions!=='undefined'?SplitSuggestions.effectiveDate(c):c.last_completed;return date?dayDiff(state.today,date):Infinity;};
function fourMonths(day){let d=new Date(day+'T12:00:00'),n=d.getDate();d.setDate(1);d.setMonth(d.getMonth()+4);let max=new Date(d.getFullYear(),d.getMonth()+1,0).getDate();d.setDate(Math.min(n,max));return `${d.getFullYear()}-${String(d.getMonth()+1).padStart(2,'0')}-${String(d.getDate()).padStart(2,'0')}`;}
const SaveStatus={kind:'loading',message:'Åbner dine data…',detail:'',guidance:'',
 paint(){
  const node=el('saveState');if(!node)return;
  const explanation=expanded=>`<details class="saveExplanation" ${expanded?'open':''}><summary ${I18n.attribute('aria','{message} · vis hele forklaringen',{message:I18n.text(this.message)})}>${ui(this.message)}</summary><div class="saveExplanationText"><b>${ui(this.message)}</b>${this.detail?`<p>${I18n.errorHTML(this.detail)}</p>`:''}${this.guidance?`<p>${ui(this.guidance)}</p>`:''}${WriteGuard.loginExpired&&this.guidance!=='Login er udløbet. Vent på igangværende gemninger, og notér åbne kladder et sikkert, privat sted, før du genindlæser browseren eller genåbner appen og logger ind igen. Kontrollér resultatet af tidligere gemninger efter login, før du sender noget igen.'?`<p>${ui('Login er udløbet. Vent på igangværende gemninger, og notér åbne kladder et sikkert, privat sted, før du genindlæser browseren eller genåbner appen og logger ind igen. Kontrollér resultatet af tidligere gemninger efter login, før du sender noget igen.')}</p>`:''}<button type="button" data-save-explanation-close>${ui('Luk')}</button></div></details>`;
  const connection=typeof Workspace!=='undefined'?Workspace.connectionState:'connected',showConnection=!['error','review','loading','saving'].includes(this.kind)&&connection!=='connected';
  const kind=showConnection?connection:this.kind,message=showConnection?(connection==='checking'?'Kontrollerer forbindelsen…':'Forbindelsen til hovedsystemet mangler'):this.message;
  node.className=this.kind==='error'?'error':'';node.dataset.saveKind=kind;node.title=I18n.text(message)+(this.detail?' · '+I18n.errorText(this.detail):'');
  const showSavedConnection=this.kind==='saved'&&this.message==='Alle ændringer er gemt'&&!showConnection;
  node.innerHTML=this.detail||this.guidance?explanation(!!node.querySelector?.('.saveExplanation[open]')):ui(showSavedConnection?'Forbundet · alle ændringer er gemt':message);
  if(typeof PresenceUI!=='undefined')PresenceUI.paintBadge();
  const dialog=el('dialog');
  if(dialog&&!dialog.open&&this.kind!=='saving')dialog.querySelector?.('[data-save-progress]')?.remove();
  if(dialog?.open&&document.createElement&&dialog.appendChild){
   let progress=dialog.querySelector('[data-save-progress]');
   if(this.kind==='saving'){
    if(!progress){
     progress=document.createElement('div');
     progress.className='dialogSaveProgress';
     progress.dataset.saveProgress='';
     progress.setAttribute('role','status');
     dialog.appendChild(progress);
    }
    progress.innerHTML=ui(this.message);
   }else progress?.remove();
   let notice=dialog.querySelector('[data-save-feedback]');
   if(!this.detail&&!this.guidance){notice?.remove();return;}
   if(!notice){notice=document.createElement('section');notice.className='dialogSaveFeedback notice';notice.dataset.saveFeedback='';dialog.appendChild(notice);}
   notice.innerHTML=explanation(!!notice.querySelector('.saveExplanation[open]'));
  }
 },
 set(kind,message,detail='',guidance=''){this.kind=kind;this.message=message;this.detail=detail;this.guidance=guidance;this.paint();}
};
class RequestError extends Error{
 constructor(key,kind='rejected',status=0,detail='',writing=false){super(I18n.text(key)+(detail?' '+detail:''));this.name='RequestError';this.uiKey=key;this.uiDetail=detail;this.kind=kind;this.status=status;this.writing=writing;}
 static fromResponse(data,kind='rejected',status=0,writing=false){
  const error=new RequestError(typeof data?.error==='string'?data.error:'Forespørgslen kunne ikke gennemføres. Prøv igen, når forbindelsen svarer.',kind,status,'',writing),info=data?.ui_error,params=info?.params;
  // Only known templates with scalar parameters may replace the original diagnostic.
  if(typeof info?.key==='string'&&Object.prototype.hasOwnProperty.call(I18n.english,info.key)&&params&&typeof params==='object'&&!Array.isArray(params)&&Object.keys(params).length<=20&&[...info.key.matchAll(/\{([a-zA-Z]+)\}/g)].every(match=>Object.prototype.hasOwnProperty.call(params,match[1]))&&Object.entries(params).every(([key,value])=>/^[a-zA-Z]+$/.test(key)&&(typeof value==='string'||typeof value==='number'&&Number.isFinite(value)))){error.uiKey=info.key;error.uiParams={...params};error.message=I18n.format(error.uiKey,error.uiParams);}
  return error;
 }
}
const WriteGuard={uncertain:false,needsReview:false,loginExpired:false,error:null,epoch:0,
 writes(path,body){return !!body&&!(['/api/portal/invite-mail-settings','/api/portal/origin-policy'].includes(path)&&body.action==='status')&&!(path==='/api/mutate'&&typeof body.action==='string'&&body.action.endsWith('.preview'))&&!(path==='/api/profiles/since-login/ack'&&(body.claim_popup===true||body.mark_read===true||typeof body.popup_rendered==='string'))&&!['/api/profiles/edit-base','/api/profiles/edit-base/release','/api/runtime/test','/api/portal/connection-test','/api/portal/publisher-preview','/api/profiles/heartbeat','/api/profiles/guide/preview','/api/photo/read','/api/photo/cancel','/api/share/prepare','/api/share/date-preview','/api/address-source/overture-preview','/api/share/check','/api/address-source/diagnose','/api/restore/preview','/api/profiles/backup/preview','/api/address-source/check','/api/open-data','/api/logout','/api/shutdown','/api/geo/pause'].includes(path);},
 assert(epoch=this.epoch){if(this.uncertain||this.needsReview||epoch!==this.epoch)throw new RequestError('Kontrollér den tidligere ændring med Opdater, før du gemmer igen.','blocked',0,'',true);if(this.loginExpired)throw new RequestError('Login er udløbet · log ind igen.','login',401,'',true);},
 mark(error){this.uncertain=true;this.error=error;this.epoch++;clearTimeout(autosaveTimer);failed(error);},
 requireRefresh(error){this.needsReview=true;this.error=error;this.epoch++;clearTimeout(autosaveTimer);failed(error);},
 reviewed(){this.uncertain=false;this.needsReview=false;this.loginExpired=false;this.error=null;this.epoch++;}
};
function saved(message='Alle ændringer er gemt'){if(PendingSaves.count){saving();return;}if(WriteGuard.uncertain||WriteGuard.needsReview||WriteGuard.loginExpired){failed(WriteGuard.error);return;}SaveStatus.set('saved',message);}
function saving(){if(!WriteGuard.uncertain&&!WriteGuard.needsReview&&!WriteGuard.loginExpired)SaveStatus.set('saving','Gemmer…');}
function failed(message){if(WriteGuard.uncertain){SaveStatus.set('error','Gemning er ikke bekræftet',WriteGuard.error,'Gemningen kan være gennemført. Send ikke ændringen igen. Kontrollér forbindelsen, og notér kladden et sikkert, privat sted, hvis du skal lukke redigeringen. Brug Opdater til at kontrollere de gemte data, før du eventuelt indtaster ændringen igen.');return;}if(WriteGuard.needsReview){SaveStatus.set('review','Ændringen er gemt · opdatér data før næste ændring',WriteGuard.error,'Ændringen er bekræftet gemt på serveren, men oversigten er ikke opdateret. Send ikke ændringen igen. Sikr eventuelle andre kladder privat, og vælg Opdater for at hente oversigten uden at genindlæse appen.');return;}if(WriteGuard.loginExpired||message instanceof RequestError&&message.kind==='login'){SaveStatus.set('error','Login er udløbet · log ind igen.','','Login er udløbet. Vent på igangværende gemninger, og notér åbne kladder et sikkert, privat sted, før du genindlæser browseren eller genåbner appen og logger ind igen. Kontrollér resultatet af tidligere gemninger efter login, før du sender noget igen.');return;}if(message instanceof RequestError){if(!message.writing)return;if(message.kind==='base'){SaveStatus.set('review','Kladden er bevaret · kontrollér redigeringens udgangspunkt',message);return;}if(message.kind==='rejected'){SaveStatus.set('error','Ændringen blev afvist',message);return;}}SaveStatus.set('error','Gemning er ikke bekræftet',message);}
function toast(message){I18n.errorContent(el('toast'),message);el('toast').style.display='block';clearTimeout(toastTimer);toastTimer=setTimeout(()=>el('toast').style.display='none',4500);}
async function api(path,body){
 // Whole-data replacement, exports and session teardown must follow accepted
 // writes. Their existing modal/preview guards remain responsible for approval.
 if(['/api/restore/apply','/api/beta/reset','/api/connections/restore','/api/export/backup','/api/profiles/backup','/api/logout'].includes(path)){const epoch=WriteGuard.epoch;do{await saveQueue;}while(PendingSaves.count);if(body&&path!=='/api/logout')WriteGuard.assert(epoch);}
 if(path==='/api/mutate'&&state?.profile&&!['workflow.undo','restore','recovery.purge'].includes(body?.action)&&!ProfilesUI.canAction(body?.action,body?.data))throw new RequestError('Du har ikke rettighed til denne handling.','rejected',403,'',true);
 const explicitBase=Object.prototype.hasOwnProperty.call(body||{},'profile_snapshot');
 if(path==='/api/mutate'&&state?.profile&&!explicitBase){body={...body,profile_snapshot:ProfilesUI.dialogBase||state.profile.snapshot};}
 const writing=WriteGuard.writes(path,body);if(writing)WriteGuard.assert();
 const problem=(key,kind,status=0,detail='')=>new RequestError(key,kind,status,detail,writing);
 const controller=typeof AbortController==='function'?new AbortController():null,timer=controller?setTimeout(()=>controller.abort(),['/api/share/connect','/api/share/check','/api/address-source/connect','/api/address-source/check','/api/address-source/diagnose'].includes(path)?90000:path==='/api/address-source/overture-preview'?150000:writing?60000:30000):null;
 try{
 const previousState=state,previousRevision=state?.revision,profileGeneration=openDialog.generation,profileContext=path==='/api/mutate'&&state?.profile&&!explicitBase&&typeof EditorBases!=='undefined'?(el('dialog').open?EditorBases.current:EditorBases.page):null;
 let r;try{r=await fetch(path,{method:body?'POST':'GET',headers:{'X-Distrikt-Token':token,...(body?{'Content-Type':'application/json'}:{})},...(controller?{signal:controller.signal}:{}),...(body?.popup_rendered?{keepalive:true}:{}),...(body?{body:JSON.stringify(body)}:{})});}
 catch(error){if(error?.name==='AbortError'){const failure=problem(writing?'Ændringen tog for lang tid at bekræfte. Genindlæs data og kontrollér før du prøver igen.':'Kontrollen tog for lang tid. Forbindelsen er ikke nødvendigvis afbrudt. Prøv et mindre område eller prøv igen.',writing?'uncertain':'timeout');if(writing)WriteGuard.mark(failure);throw failure;}Workspace.connectionChanged('offline');const failure=problem(writing?'Forbindelsen blev afbrudt. Ændringen kan være nået frem; genindlæs data og kontrollér før du prøver igen.':'Ingen forbindelse til appen. Kontrollér Wi-Fi / VPN.',writing?'uncertain':'connection');if(writing)WriteGuard.mark(failure);throw failure;}
 let receiptConfirmed=false;
 const authorization=()=>{if(typeof ProfilesUI==='undefined')return;const raw=r.headers?.get?.('X-LTM-Authorization');if(raw===null||raw===undefined)return;const revision=Number(raw);if(!Number.isSafeInteger(revision)||revision<0)return;if(revision<ProfilesUI.authVersion){const stale=problem('Dine rettigheder er ændret. Opdater oversigten før du fortsætter.','response');if(writing){if(receiptConfirmed)WriteGuard.requireRefresh(stale);else WriteGuard.mark(stale);}throw stale;}ProfilesUI.authVersion=revision;};
 authorization();
 if(typeof r.json==='function'){const read=r.json.bind(r);r.json=async()=>{const payload=await read();authorization();return payload;};}
 if(!r.ok){
  const data=await r.json().catch(()=>({}));
  if(writing&&(r.status>=500||r.status===408)){const failure=problem('Serveren kunne ikke bekræfte ændringen. Kontrollér de gemte data med Opdater før et nyt forsøg.','uncertain',r.status);WriteGuard.mark(failure);throw failure;}
  const key=r.status===401?'Login er udløbet · log ind igen.':typeof data?.error==='string'?data.error:'Forespørgslen kunne ikke gennemføres. Prøv igen, når forbindelsen svarer.';
  const failure=r.status===401?problem(key,'login',r.status):RequestError.fromResponse(data,data?.code==='edit_base_unavailable'?'base':'rejected',r.status,writing);if(r.status===401){WriteGuard.loginExpired=true;if(!WriteGuard.uncertain&&!WriteGuard.needsReview)WriteGuard.error=failure;WriteGuard.epoch++;clearTimeout(autosaveTimer);failed(failure);}throw failure;
 }
 if(body||r.headers?.get?.('content-type')?.includes('application/json')){
  let payload;try{payload=await r.clone().json();if(body&&(!payload||typeof payload!=='object'||Array.isArray(payload)||(path==='/api/mutate'&&(typeof payload.revision!=='string'||!payload.revision))))throw Error('Invalid response');}
  catch(error){const failure=problem(writing?'Svaret på ændringen kunne ikke læses. Kontrollér de gemte data med Opdater før et nyt forsøg.':'Svaret kunne ikke læses. Prøv kontrollen igen.',writing?'uncertain':'response');if(writing)WriteGuard.mark(failure);throw failure;}
  receiptConfirmed=writing;
  // Reuse the validated clone for JSON callers; keep the original response body intact.
  r.json=async()=>{authorization();return payload;};
  if(payload.profile_snapshot&&state?.profile&&!explicitBase){if(profileContext?.base===body.profile_snapshot){EditorBases.accepted(profileContext,payload.profile_snapshot);EditorBases.release(profileContext);}if(el('dialog').open&&openDialog.generation===profileGeneration)ProfilesUI.dialogBase=payload.profile_snapshot;else if(openDialog.generation===profileGeneration&&state===previousState)state.profile.snapshot=payload.profile_snapshot;}
  if(path==='/api/mutate'&&state===previousState&&state?.revision===previousRevision)state.revision=payload.revision;
 }
 authorization();return r;
 }finally{if(timer!==null)clearTimeout(timer);}
}
// Keep navigation independent of ordered writes. A queued payload is owned by its
// original editor; neither navigation nor a later page read may rebase it.
const PendingSaves={count:0,sequence:0,commands:new Map(),
 enqueue(run){
  this.count++;this.sequence++;saving();
  let completed=false;
  const work=saveQueue.then(run).then(result=>{completed=true;return result;});
  const settled=work.finally(()=>{this.count--;if(completed&&!this.count)saved();});
  saveQueue=settled.catch(()=>{});return settled;
 },
 releaseDialog(generation){
  const dialog=el('dialog');if(!dialog.open||generation!==openDialog.generation||typeof dialog.show!=='function'||dialog.dataset.backgroundSave==='yes')return;
  // Releasing the modal top layer must not move an autosaving editor's caret to
  // its first field. The modeless dialog still allows navigation during the save.
  const focused=document.activeElement,restore=dialog.contains?.(focused)&&typeof focused.focus==='function';
  const selection=restore&&typeof focused.selectionStart==='number'&&typeof focused.selectionEnd==='number'
   ?[focused.selectionStart,focused.selectionEnd,focused.selectionDirection]:null;
  // Native dialog.show() autofocus can scroll both the page and a long editor.
  // Preserve both positions while releasing the modal for background writes.
  const pageScroll=[window.scrollX,window.scrollY],dialogScroll=[dialog.scrollLeft,dialog.scrollTop];
  dialog.close();
  dialog.style.position='fixed';dialog.style.inset='calc(var(--shell-height) + 12px) 0 12px';dialog.dataset.backgroundSave='yes';
  dialog.show();
  if(restore&&focused.isConnected!==false){
   focused.focus({preventScroll:true});
   if(selection&&typeof focused.setSelectionRange==='function')focused.setSelectionRange(...selection);
  }
  dialog.scrollLeft=dialogScroll[0];dialog.scrollTop=dialogScroll[1];
  if(typeof window.scrollTo==='function')window.scrollTo({left:pageScroll[0],top:pageScroll[1],behavior:'instant'});
 },
 protectedDraft(){return !!el('dialog')?.open||this.protectPage()||!!(state&&typeof SettingsViewDrafts!=='undefined'&&SettingsViewDrafts.dirty(document));},
 pageStamp(){return JSON.stringify([...(el('app')?.querySelectorAll?.('form')||[])].map(form=>[form.id,FormDrafts.signature(form)]));},
 protectPage(){
  return (page==='Kortopsætning'&&GeoUI.dirty)||[...(el('app')?.querySelectorAll?.('form')||[])].some(form=>form.dataset.saving==='yes'||form.dataset.busy==='yes'||FormDrafts.forms.has(form)&&!FormDrafts.unchanged(form));
 }
};
async function confirmedWrite(path,body,after=async response=>response.json()){
 const pinned=path==='/api/mutate'&&state?.profile&&!Object.prototype.hasOwnProperty.call(body||{},'profile_snapshot'),context=pinned&&typeof EditorBases!=='undefined'?EditorBases.capture():null;
 if(pinned)body={...body,profile_snapshot:ProfilesUI.dialogBase||state.profile.snapshot};
 body=body?JSON.parse(JSON.stringify(body)):body;
 if(context)context.pending++;
 const epoch=WriteGuard.epoch;return PendingSaves.enqueue(async()=>{
  let accepted=false;try{
   WriteGuard.assert(epoch);
   if(context){await context.ready;if(context.error)throw context.error;body.profile_snapshot=context.base;}
   saving();const response=await api(path,body);accepted=true;
   if(context)EditorBases.accepted(context,(await response.json()).profile_snapshot);
   const result=await after(response);if(result===false){const error=new RequestError('En nyere redigering er åbnet. Opdater igen, når du er færdig.','response');WriteGuard.requireRefresh(error);toast(error);}else saved();return result;
  }catch(error){if(accepted)WriteGuard.requireRefresh(error);failed(error);throw error;}
 }).finally(()=>{if(context){context.pending--;EditorBases.release(context);}});
}

async function refresh({guard,beforeRender,snapshot,preserveDrafts=false,deferRender=!state&&!!el('initialDataLoading')}={}){const began=PortalProbeDisplay.clock();const fresh=snapshot??await(await api('/api/state')).json();if(guard&&!guard())return false;PortalProbeDisplay.remember(fresh.settings?.portal_setup,began);state=fresh;historyRevision=fresh.revision;if(!selected&&state.cards.length)selected=state.cards[0].id;if(beforeRender)beforeRender();if(!deferRender&&(!preserveDrafts||!PendingSaves.protectPage()))render();return true;}
function mutationSnapshot(result){
 if(result.state_unavailable===true)throw new RequestError('Ændringen er gemt, men oversigten kunne ikke hentes. Brug Opdater før næste ændring.','response');
 if(!Object.prototype.hasOwnProperty.call(result,'state'))return undefined; // Older servers still use a page read.
 const fresh=result.state;
 if(!fresh||fresh.revision!==result.revision||typeof fresh.today!=='string'||!fresh.settings||typeof fresh.settings!=='object'||Array.isArray(fresh.settings)||!['cards','areas','publishers','loans','completions','ib','ignored','notes','visits','recovery','maps'].every(k=>Array.isArray(fresh[k])))throw new RequestError('Den opdaterede oversigt kunne ikke læses. Kontrollér data med Opdater.','response');
 return fresh;
}
// An editor owns its honest observed base, including queued writes after it closes.
// Page reads may rotate their own bases without rebasing an unseen form value.
const EditorBases={current:null,page:null,pageState:null,pageSnapshot:null,
 open(){
  this.close();
  if(!state?.profile)return;
  const context={base:state.profile.snapshot,generation:openDialog.generation,pending:0,closed:false,error:null};
  this.current=context;this.prepare(context);
 },
 prepare(context){
  context.ready=(async()=>{
   try{
    const result=await(await api('/api/profiles/edit-base',{snapshot:context.base})).json();
    if(typeof result.snapshot!=='string'||!result.snapshot)throw new RequestError('Redigeringens udgangspunkt kunne ikke hentes. Behold kladden og åbn redigeringen igen.','base');
    context.base=result.snapshot;
    if(this.current===context)ProfilesUI.dialogBase=context.base;
   }catch(error){context.error=error;}
   finally{this.release(context);}
  })();
 },
 attach(form){
  if(!state?.profile||this.page?.form===form)return;
  if(this.page){this.page.closed=true;this.release(this.page);}
  this.page={base:state.profile.snapshot,form,pending:0,closed:false,error:null};this.pageState=state;this.pageSnapshot=state.profile.snapshot;this.prepare(this.page);
 },
 retireDetached(){if(this.page?.form&&this.page.form.isConnected===false){this.page.closed=true;this.release(this.page);this.page=null;}},
 capture(){
  if(!state?.profile)return null;
  this.retireDetached();
  if(el('dialog').open&&this.current)return this.current;
  if(this.page?.form)return this.page;
  if(!this.page||this.pageState!==state||this.pageSnapshot!==state.profile.snapshot){if(this.page){this.page.closed=true;this.release(this.page);}this.page={base:state.profile.snapshot,pending:0,closed:false,error:null};this.pageState=state;this.pageSnapshot=state.profile.snapshot;this.prepare(this.page);}
  return this.page;
 },
 close(){const context=this.current;if(!context)return;this.current=null;context.closed=true;this.release(context);},
 release(context){
  // A setup callback may hand its successor to the page; keep that shared lease.
  if(!context.closed||context.pending||context.error||context.released===context.base||context.base===state?.profile?.snapshot)return;
  // A fork still being prepared owns its source until it completes.
  if(!context.ready)return;
  context.ready.then(()=>{if(context.pending||context.error||context.released===context.base||context.base===state?.profile?.snapshot)return;context.released=context.base;api('/api/profiles/edit-base/release',{snapshot:context.base}).catch(()=>{});});
 },
 accepted(context,snapshot){if(!context||!snapshot)return;context.base=snapshot;if(this.current===context)ProfilesUI.dialogBase=snapshot;}
};
const FormDrafts={forms:new WeakMap(),
 signature(form){return JSON.stringify([...(form.querySelectorAll?.('input,select,textarea')||[])].filter(field=>field.id!=='issueCardSearch').map(field=>[field.name||field.dataset.field||'',field.type,(field.type==='checkbox'||field.type==='radio')?field.checked:field.type==='number'&&String(field.value).trim()!==''&&Number.isFinite(Number(field.value))?Number(field.value):String(field.value??'').trim()]));},
 capture(root=el('dialog')){
  EditorBases.retireDetached();
  for(const form of root.querySelectorAll?.('form')||[]){
   const submitUnchanged=['issueForm','finishForm','completionForm','frontLabelsForm'].includes(form.id)||form.dataset.workForm==='complete-task';
   if(this.forms.has(form)||!(submitUnchanged||['cardForm','publisherForm','noteForm','areaForm','visitForm','ibForm','settingsForm','ibMatchSettings','overdueTemplatesForm'].includes(form.id)||form.dataset.workForm==='note'))continue;
   this.forms.set(form,{confirmed:this.signature(form),pending:null,submitUnchanged:submitUnchanged||(!form.dataset.id&&!['settingsForm','ibMatchSettings'].includes(form.id))});
   if(['settingsForm','ibMatchSettings'].includes(form.id)&&!form.closest?.('#dialog'))EditorBases.attach(form);
  }
 },
 unchanged(form){const entry=this.forms.get(form),confirmFolder=form.id==='settingsForm'&&form.dataset.folderTouched==='yes'&&!state.settings.folder_minimum_configured;return !!entry&&!entry.submitUnchanged&&!entry.pending&&!confirmFolder&&entry.confirmed===this.signature(form);},
 dialogChanged(dialog){
  if(!dialog.open)return false;
  const form=dialog.querySelector?.('form'),entry=form&&this.forms.get(form);
  if(!entry)return false;
  const signature=this.signature(form);
  return signature!==(entry.submitted?.signature??entry.pending?.signature??entry.confirmed);
 },
 idle(){if(PendingSaves.count){saving();return;}if(WriteGuard.uncertain||WriteGuard.needsReview||WriteGuard.loginExpired)failed(WriteGuard.error);else{SaveStatus.set('unchanged','Ingen nye ændringer');const error=el('formError');if(error)error.textContent='';}}
};
function mutate(action,data,{close=true,message='Gemt',autosave=false,synchronize,returnTo}={}){
 const epoch=WriteGuard.epoch,payload=JSON.parse(JSON.stringify(data||{})),generation=openDialog.generation,context=EditorBases.capture();
 const commandKey=JSON.stringify([generation,action,payload]);
 if(PendingSaves.commands.has(commandKey))return PendingSaves.commands.get(commandKey);
 const form=el('dialog').open?el('dialog').querySelector?.('form'):null,signature=form?FormDrafts.signature(form):null,origin=page,feedback=el('formError'),savedNote=el('formSaved');
 const draft=close&&['loan.issue','loan.finish','completion.record','publisher.save','area.save','note.save','visit.save','ib.save'].includes(action)&&form?FormDrafts.forms.get(form):null;
 const submitted=draft?{signature}:null;
 if(draft)draft.submitted=submitted;
 const ownsFeedback=()=>generation===openDialog.generation&&origin===page&&el('formError')===feedback;
 // Only self-contained ordinary saves release their modal. Preview/approval,
 // import, security, restore and print workflows retain their existing gates.
 if(['loan.issue','loan.finish','card.save','publisher.save','area.save','note.save','visit.save','ib.save','completion.record','filter.save'].includes(action)||(action==='delete'&&payload.module==='ib'))PendingSaves.releaseDialog(generation);
 if(context)context.pending++;
 let accepted=false;
 const work=PendingSaves.enqueue(async()=>{
  WriteGuard.assert(epoch);
  if(context){await context.ready;if(context.error){const error=context.error;throw new RequestError(error.uiKey||'Redigeringens udgangspunkt kunne ikke hentes. Behold kladden og åbn redigeringen igen.','base',error.status||0,error.uiDetail||'',true);}}
  saving();
  const body={action,data:payload,include_state:true,...(context?{profile_snapshot:context.base}:{})};
  const response=await api('/api/mutate',body);accepted=true;
  const result=await response.json();EditorBases.accepted(context,result.profile_snapshot);
  SaveStatus.set('saving','Ændringen er gemt · opdaterer oversigten…');
  const snapshot=mutationSnapshot(result),geoChanged=(action.startsWith('geo.')||action.startsWith('ignore.')||action.startsWith('address.change.')||action.startsWith('card.restructure.')||['delete','restore','recovery.purge','workflow.undo'].includes(action))&&result?.geo_changed!==false;
  if(synchronize)await synchronize(result,snapshot);
  else{if(geoChanged)await GeoUI.load();await refresh({snapshot,preserveDrafts:true});}saved();
  // Optional UI-only continuation: never restore over a closed/replaced dialog or a newer draft.
  if(close&&generation===openDialog.generation&&origin===page&&el('dialog').open&&(!form||(form.isConnected!==false&&FormDrafts.signature(form)===signature))){if(!returnTo?.())closeDialog();}
  const error=el('formError');if(error&&ownsFeedback())error.textContent='';
  if(!autosave)toast(message);
  const note=el('formSaved');if(note&&note===savedNote&&ownsFeedback()&&(!form||FormDrafts.signature(form)===signature))note.innerHTML=ui('Gemt automatisk');
  return result.result;
 });
 const tracked=work.catch(e=>{if(accepted)WriteGuard.requireRefresh(e);failed(e);const err=el('formError');if(err&&ownsFeedback())I18n.errorContent(err,e);else toast(e);throw e;}).finally(()=>{if(draft&&draft.submitted===submitted)draft.submitted=null;PendingSaves.commands.delete(commandKey);if(context){context.pending--;EditorBases.release(context);}});
 PendingSaves.commands.set(commandKey,tracked);return tracked;
}
const DialogFocus={opener:null,
 capture(dialog){const active=document.activeElement;if(dialog.open&&dialog.contains?.(active))return;if(active&&active!==document.body){let selector='';if(typeof CSS!=='undefined'&&active.dataset){const attributes=['action','work','id','geo','main','cardImport','historyImport','share'].filter(k=>active.dataset[k]!==undefined);if(attributes.length)selector=attributes.map(k=>'[data-'+k.replace(/[A-Z]/g,c=>'-'+c.toLowerCase())+'="'+CSS.escape(active.dataset[k])+'"]').join('');}this.opener={node:active,id:active.id,selector};}else this.opener=null;},
 prepare(dialog){const heading=dialog.querySelector?.('h2,h1,h3');if(heading?.tagName){if(!heading.id)heading.id='ltmDialogTitle-'+openDialog.generation;dialog.setAttribute?.('aria-labelledby',heading.id);dialog.removeAttribute?.('aria-label');}else{dialog.removeAttribute?.('aria-labelledby');dialog.setAttribute?.('aria-label',I18n.text('Dialog'));}
  let index=0;for(const input of dialog.querySelectorAll?.('input:not([type=hidden]),select,textarea')||[]){if(input.labels?.length)continue;const label=input.previousElementSibling;if(label?.tagName==='LABEL'&&!label.htmlFor){if(!input.id)input.id='ltmDialogField-'+openDialog.generation+'-'+index++;label.htmlFor=input.id;}}
 },
 initialTarget(dialog){const field=dialog.querySelector?.('[autofocus]:not(:disabled):not([type=hidden])')||dialog.querySelector?.('input:not([type=hidden]):not(:disabled),select:not(:disabled),textarea:not(:disabled)');return field&&field.tagName!=='SELECT'?field:dialog.querySelector?.('[data-action=close]');},
 prepareInitialFocus(dialog){
  // WebKit may open a native select picker when a dialog programmatically focuses it.
  // Make the close button the native autofocus target BEFORE showModal, not just afterwards.
  const close=dialog.querySelector?.('[data-action=close]');
  if(!close||this.initialTarget(dialog)!==close)return;
  for(const field of dialog.querySelectorAll?.('select[autofocus]')||[]){if(field.tagName==='SELECT')field.removeAttribute?.('autofocus');}
  close.setAttribute?.('autofocus','');
 },
 focus(dialog){const target=this.initialTarget(dialog);if(target!==document.activeElement)target?.focus?.({preventScroll:true});},
 keydown(event,dialog){if(event.key!=='Tab'||event.defaultPrevented||!dialog.open||dialog.dataset.backgroundSave==='yes')return;const fields=[...dialog.querySelectorAll('button,a[href],input:not([type=hidden]),select,textarea,[tabindex],[contenteditable=true]')].filter(node=>node.tabIndex>=0&&!node.matches(':disabled')&&!node.hidden&&node.getClientRects().length&&getComputedStyle(node).visibility!=='hidden');const first=fields[0],last=fields.at(-1),active=document.activeElement;if(!first){event.preventDefault();dialog.focus();return;}if(event.shiftKey&&(active===first||!dialog.contains(active))){event.preventDefault();last.focus({preventScroll:true});}else if(!event.shiftKey&&(active===last||!dialog.contains(active))){event.preventDefault();first.focus({preventScroll:true});}},
 restore(dialog){const saved=this.opener;this.opener=null;if(!saved)return;const target=saved.node?.isConnected?saved.node:(saved.id?document.getElementById(saved.id):null)||(saved.selector?document.querySelector(saved.selector):null);if(target&&target.isConnected!==false&&!dialog.contains?.(target))target.focus?.({preventScroll:true});}
};
function openDialog(html,language='da'){const dialog=el('dialog');if(dialog.dataset.backgroundSave==='yes'&&el('cardForm')?.dataset.id&&dialogDirty){if(!el('cardForm').reportValidity())return;saveCard(false);dialogDirty=false;}if(dialog.dataset.backgroundSave==='yes'){dialog.close();dialog.style.position='';dialog.style.inset='';delete dialog.dataset.backgroundSave;}DialogFocus.capture(dialog);openDialog.generation=(openDialog.generation||0)+1;if(typeof ProfilesUI!=='undefined')ProfilesUI.dialogBase=state?.profile?.snapshot||'';frontResizeObserver?.disconnect();DistrictMap.dispose();clearTimeout(autosaveTimer);dialog.lang=language==='en'?'en':'da';dialog.innerHTML=`<button type="button" class="dialogClose" data-action="close" lang="${I18n.language()}" ${I18n.attribute('aria','Luk')} ${I18n.attribute('title','Luk')}>×</button>`+html;DialogFocus.prepare(dialog);DialogFocus.prepareInitialFocus(dialog);dialog.showModal();EditorBases.open();FormDrafts.capture();dialog.scrollTop=0;I18n.applyShell();DialogFocus.focus(dialog);SaveStatus.paint();if(typeof ProfilesUI!=='undefined')ProfilesUI.dialog();}
function closeDialog(){EditorBases.close();if(typeof ProfilesUI!=='undefined')ProfilesUI.dialogBase='';const dialog=el('dialog');frontResizeObserver?.disconnect();DistrictMap.dispose();clearTimeout(autosaveTimer);dialog.close();dialog.style.position='';dialog.style.inset='';delete dialog.dataset.backgroundSave;DialogFocus.restore(dialog);}
function empty(message){return `<div class="empty">${message}</div>`;}
function searchText(c){return [c.number,c.internal_number,c.name,c.internal_name,areaName(c.area_id),c.kind,...(c.addresses||[]).flatMap(a=>[a.road,a.numbers,a.type])].join(' ').toLowerCase();}
function matches(c,needle=query.trim().toLowerCase()){return (!needle||searchText(c).includes(needle))&&(!area||c.area_id===area);}
function cardSearchRank(c,needle){
 if(!needle)return 0;
 if(String(c.number).toLowerCase()===needle)return 0;
 return String(c.internal_number||'').toLowerCase()===needle?1:2;
}
function internalCardName(c){return c?.internal_name?`<small class="internalCardName" style="display:block;max-width:100%;min-width:0;white-space:normal;overflow-wrap:anywhere;line-height:1.35;margin-top:3px">${ui('Internt navn')}: ${esc(c.internal_name)}</small>`:'';}
function portalCardIsOut(c){
 if(c.haos_paper_blocked!==true||c.haos_portal_progress_unverified===true||c.in_folder||loanFor(c.id))return false;
 const progress=c.haos_portal_progress?.state;
 if(progress)return progress==='retained';
 return c.haos_portal_publication==='personal'||state.portal_card_delivery?.[c.id]==='portal_received';
}
function cardDisplayStatus(c){return portalCardIsOut(c)?'Ude · Portal':position(c);}
function cardLocation(c){return portalCardIsOut(c)||loanFor(c.id)?'issued':folderEnabled()&&c.in_folder?'folder':'box';}
function portalPlanIds(){
 const setup=state.settings?.portal_setup;
 return setup?.state==='setup'&&Array.isArray(setup.planned_portal_cards)
  ? setup.planned_portal_cards : null;
}
function isPlannedForPortal(c){
 return portalPlanIds()?.includes(c.id)===true&&!c.haos_paper_blocked&&!c.haos_portal_hold&&
  !c.planned&&!c.archived&&!c.in_folder&&!loanFor(c.id);
}
function isPublishedForGroup(c){
 return portalPlanIds()!==null&&state.haos_pairing_state==='paired'&&c.haos_portal_publication==='group'&&!c.haos_portal_progress;
}
function portalPlanBadge(c){
 const progress=c.haos_portal_progress;
 if(progress?.state==='retained')return `<span class="badge">${ui('Portal: gennemgået, kort beholdt')} · ${fmt(progress.date)}</span>`;
 if(progress?.state==='returned')return `<span class="badge">${ui('Portal: aflevering bekræftet')} · ${fmt(progress.date)}</span>`;
 if(isPublishedForGroup(c))return `<span class="badge" title="${esc(I18n.text('Portal har kvitteret. Se Portal for den aktuelle udlånsstatus.'))}">${ui('Portal: udgivet til gruppe')}</span>`;
 if(portalPlanIds()!==null&&c.haos_portal_publication==='personal')return `<span class="badge">${ui('Portal har modtaget kortet')}</span>`;
 if(portalPlanIds()!==null&&c.haos_portal_publication==='unconfirmed')return `<span class="badge">${ui('Afventer kvittering fra Portal')}</span>`;
 return isPlannedForPortal(c)?`<span class="badge">${ui('Portal: klargjort lokalt')}</span>`:'';
}
function paperHoldNotice(cards,canOpen){
 const held=cards.filter(card=>card.haos_paper_blocked===true).length;
 if(!held)return '';
 return `<aside class="notice" data-paper-hold-notice>
  <strong>${ui('{count} kort er spærret for papirudlån',{count:held})}</strong>
  <p>${ui('Portal kan stadig have de spærrede kort. Fortsæt med de øvrige papirkort, og afstem de spærrede kort, før de bruges igen.')}</p>
  ${canOpen?`<button type="button" data-action="stock" data-status="Spærret for papirudlån">${ui('Se de spærrede kort')}</button>`:''}
 </aside>`;
}
function portalReconciliationText(c,snapshot){
 if(c.haos_paper_blocked!==true)return '';
 let key='Desktop har ingen bekræftet aflevering i denne visning. Kontrollér den digitale status, før du gør mere.';
 if(c.haos_portal_progress_unverified===true)key='Desktop kunne ikke læse den gemte Portal-kvittering sikkert.';
 else if(c.haos_portal_progress?.state==='returned')key='Afleveringen er bekræftet i Desktop. Det er ikke en frigivelse til papirudlån.';
 else if(c.haos_portal_progress?.state==='retained')key='Gennemgangen er bekræftet i Desktop. Kortet er stadig beholdt digitalt.';
 else if(c.haos_portal_publication==='unconfirmed')key='Kvitteringen for overførslen mangler. Kortet kan allerede være modtaget i Portal.';
 const localConflict=c.in_folder===true||(snapshot.loans||[]).some(row=>row.card_id===c.id&&!row.returned);
 return `<p>${ui(key)}</p>${localConflict?`<p class="warning">${ui('Papirregistreringen siger, at kortet er i mappen eller er udleveret, men kortet er spærret. Afstem den fysiske placering og den digitale kvittering før en ændring.')}</p>`:''}<p class="hint">${ui('Lad papirkortet blive ude af omløb. En statuskontrol gensender ingen handling og ophæver ikke spærringen.')}</p>`;
}
function portalReconciliation(c){
 if(c.haos_paper_blocked!==true)return '';
 return `<aside class="notice" data-portal-reconciliation><strong>${ui('Afstem Portal og papir')}</strong><div data-portal-reconciliation-body>${portalReconciliationText(c,state)}</div><button type="button" data-portal-reconciliation-read="${esc(c.id)}">${ui('Læs status igen')}</button><p role="status" data-portal-reconciliation-result></p></aside>`;
}
async function readPortalReconciliation(button){
 const panel=button.closest('[data-portal-reconciliation]');
 if(!panel||button.disabled)return;
 const output=panel.querySelector('[data-portal-reconciliation-result]');
 const content=panel.querySelector('[data-portal-reconciliation-body]');
 const id=button.dataset.portalReconciliationRead;
 button.disabled=true;
 output.textContent=I18n.text('Henter den gemte status i Desktop…');
 try{
  const fresh=await(await api('/api/state')).json();
  if(!panel.isConnected)return;
  const c=fresh.cards.find(item=>item.id===id);
  if(!c){
   content.replaceChildren();
   output.textContent=I18n.text('Kortet vises ikke længere.');
   return;
  }
  content.innerHTML=portalReconciliationText(c,fresh);
  output.textContent=I18n.text(c.haos_paper_blocked===true?'Status genlæst. Papirspærringen er fortsat aktiv.':'Oversigten er ændret. Genåbn kortet for at se den aktuelle status.');
 }catch{
  if(panel.isConnected)output.textContent=I18n.text('Kortets digitale status kunne ikke bekræftes.');
 }finally{if(panel.isConnected)button.disabled=false;}
}
document.addEventListener('click',event=>{
 const button=event.target.closest?.('[data-portal-reconciliation-read]');
 if(button)void readPortalReconciliation(button);
});
function quickLoanAction(c){if(c.planned||c.haos_paper_blocked)return '';const loan=loanFor(c.id);if(loan)return `<button class="returnAction" data-action="return" data-id="${esc(loan.id)}">${ui('Aflever til kassen')}</button>`;const blocked=state.settings.require_revision&&(c.front_revision||c.back_revision);return `<button class="issueAction" data-action="issue" data-id="${esc(c.id)}" ${blocked?'disabled':''}>${ui(folderEnabled()&&c.in_folder?'Udlever kort':'Udlever fra kassen')}</button>`;}
function moreCardActions(content){
 return `<details class="cardActionMenu"><summary ${I18n.attribute('aria','Flere handlinger')} title="${esc(I18n.text('Flere handlinger'))}"><span aria-hidden="true">···</span></summary><div class="cardActionItems">${content}</div></details>`;
}
function table(cards,selectable=false){
 if(selectable)AdminUI.visible=cards.map(c=>c.id);
 return `<div class="tablewrap"><table class="responsiveCardTable" role="table"><thead role="rowgroup"><tr role="row">${selectable?`<th role="columnheader">${ui('Vælg')}</th>`:''}<th role="columnheader">${ui('Kort')}</th><th role="columnheader">${ui('Område')}</th><th role="columnheader">${ui('Senest gennemgået')}</th><th role="columnheader">${ui('Status')}</th><th role="columnheader"></th></tr></thead><tbody role="rowgroup">${cards.map(c=>`<tr role="row" data-location="${cardLocation(c)}" class="cardRow ${c.id===selected?'selected':''}" data-card-row="${esc(c.id)}" tabindex="0" ${I18n.attribute('aria','Vælg kort {number}',{number:c.number})} aria-selected="${c.id===selected}">${selectable?`<td role="cell"><input type="checkbox" data-bulk-id="${esc(c.id)}" ${I18n.attribute('aria','Vælg kort {number}',{number:c.number})} ${AdminUI.selected.has(c.id)?'checked':''}></td>`:''}<td role="cell"><button class="link" data-action="select" data-id="${c.id}"><b>${esc(c.number)}</b>${c.internal_number?'<small> · Internt: '+esc(c.internal_number)+'</small>':''}${c.name?' · '+esc(c.name):''}${internalCardName(c)}</button><small>${c.temporary?ui('Midlertidigt kort · kun register'):visitsText(c)}</small></td><td role="cell"><span class="cardFieldLabel" aria-hidden="true">${ui('Område')}</span>${esc(areaName(c.area_id))}<small>${ui(c.kind)}</small></td><td role="cell"><span class="cardFieldLabel" aria-hidden="true">${ui('Senest gennemgået')}</span>${fmt(c.last_completed)}${!c.last_completed?`<small>${ui('Ikke oplyst')}</small>`:''}</td><td role="cell"><span class="cardFieldLabel" aria-hidden="true">${ui('Status')}</span><span class="badge statusBadge ${cardLocation(c)}">${ui(cardDisplayStatus(c))}</span>${portalPlanBadge(c)}${taskBadge(c.id)}${c.front_revision||c.back_revision?`<small>${ui(c.front_revision&&c.back_revision?'Ændret forside og bagside':c.front_revision?'Ændret forside':'Ændret bagside')}</small>`:''}</td><td role="cell"><div class="actions rowActions">${quickLoanAction(c)}<button data-action="detail" data-id="${c.id}">${ui('Åbn kort')}</button>${moreCardActions(`${selectable&&folderEnabled()&&!c.haos_paper_blocked&&!loanFor(c.id)?`<button data-action="folder" data-id="${esc(c.id)}">${ui(c.in_folder?'Flyt til kassen':'Læg i mappen')}</button>`:''}<button data-action="show-map" data-id="${c.id}">${ui('Se på kort')}</button>`)}</div></td></tr>`).join('')||`<tr role="row"><td role="cell" colspan="${selectable?6:5}">${ui('Ingen kort fundet.')}</td></tr>`}</tbody></table></div>`;
}
function cardSearchControl(){return `<input id="search" ${I18n.attribute('aria','Søg kort')} ${I18n.attribute('placeholder','Søg nummer, navn, vej eller adressetype')} value="${esc(query)}">`;}
function areaFilterControl(){return `<select id="areaFilter" ${I18n.attribute('aria','Område')}><option value="" data-ui="Alle områder" lang="${I18n.language()}">${esc(I18n.text('Alle områder'))}</option>${state.areas.slice().sort((a,b)=>cmp(a.name,b.name)).map(a=>`<option value="${esc(a.id)}" ${area===a.id?'selected':''}>${esc(a.name)}</option>`).join('')}</select>`;}
function controls(extra='',classes=''){return `<div class="toolbar${classes?' '+classes:''}">${cardSearchControl()}${areaFilterControl()}${extra}</div>`;}
function territoryStatuses(){return ['Alle','Ledige kort','Udleverede distriktskort',...(folderEnabled()?['Kort i mappen']:[]),'Kort i kassen','Midlertidige','Under opbygning',...(status==='Spærret for papirudlån'||state.cards.some(card=>card.haos_paper_blocked===true)?['Spærret for papirudlån']:[]),...(portalPlanIds()?['Portal: klargjort lokalt']:[]),...(portalPlanIds()&&state.haos_pairing_state==='paired'?['Portal: udgivet til gruppe']:[])];}

function details(c){
 if(!c)return `<section class="panel">${empty(ui('Vælg et kort for at udlevere eller se oplysninger.'))}</section>`;
 const l=loanFor(c.id),blocked=state.settings.require_revision&&(c.front_revision||c.back_revision);
 return `<section class="panel details"><span class="badge statusBadge ${cardLocation(c)}">${ui(cardDisplayStatus(c))}</span>${portalPlanBadge(c)}${taskBadge(c.id)}<strong>${ui('Kort')} ${esc(c.number)}</strong><p>${esc(c.name)}${internalCardName(c)}<br><small>${esc(areaName(c.area_id))} · ${ui(c.kind)}</small></p><div class="line"><span>${ui('Senest gennemgået')}</span><b>${fmt(c.last_completed)}</b></div><div class="line"><span>${ui('Besøg')}</span><b>${visitsKnown(c)?visitsCount(c):ui('Ukendt')}</b></div>${l?`<div class="line"><span>${ui('Udleveret til')}</span><b>${esc(publisherName(l.publisher_id))}</b></div>`:''}${portalReconciliation(c)}<div class="actions">${c.haos_paper_blocked?'':l?`<button class="primary returnAction" data-action="return" data-id="${l.id}">${ui('Aflever til kassen')}</button><button data-action="complete" data-id="${l.id}">${ui('Gennemgået · behold kort')}</button>`:c.planned||c.haos_paper_blocked?'':`<button class="primary issueAction" data-action="issue" data-id="${c.id}" ${blocked?'disabled':''}>${ui(folderEnabled()&&c.in_folder?'Udlever kort':'Udlever fra kassen')}</button>${folderEnabled()?`<button data-action="folder" data-id="${c.id}">${ui(c.in_folder?'Flyt til kassen':'Læg i mappen')}</button>`:''}${portalPlanCardButton(c)}`}<button data-action="detail" data-id="${c.id}">${ui('Åbn kort')}</button>${moreCardActions(`<button data-action="show-map" data-id="${c.id}">${ui('Se på kort')}</button>`)}</div>${l&&c.back_revision?`<p class="notice warning">${ui('Det udleverede fysiske kort skal have ajourført IB-bagsiden.')}</p>`:''}${blocked?`<p class="hint">${ui('Print af en ændret side skal bekræftes før udlevering.')}</p>`:''}</section>`;
}
function paperFolderPlan(){const cfg=state.settings,min=folderEnabled()?cfg.folder_minimum:0,eligible=c=>!c.planned&&!c.archived&&!isPlannedForPortal(c)&&!c.haos_portal_hold&&!c.haos_paper_blocked&&!loanFor(c.id)&&!(cfg.require_revision&&(c.front_revision||c.back_revision)),inside=state.cards.filter(c=>c.in_folder&&eligible(c)),available=state.cards.filter(c=>!c.in_folder&&eligible(c)).sort((a,b)=>age(b)-age(a)||cmp(a.number,b.number)),typed=state.cards.filter(c=>!c.planned&&c.kind!=='Ukendt'),rural=cfg.rural_mode==='manual'?cfg.rural_minimum:typed.length?Math.round(min*typed.filter(c=>c.kind==='Land').length/typed.length):0,urban=min-rural,need=Math.max(0,min-inside.length),picked=[],pick=(predicate,n)=>{for(const c of available.filter(predicate)){if(n<=0)break;if(!picked.includes(c)){picked.push(c);n--;}}};pick(c=>c.kind==='Land',Math.min(need,Math.max(0,rural-inside.filter(c=>c.kind==='Land').length)));pick(c=>c.kind==='By',Math.min(need-picked.length,Math.max(0,urban-inside.filter(c=>c.kind==='By').length)));pick(()=>true,need-picked.length);return {need,picked,inside,available,rural,urban,typed:typed.length,shortfall:Math.max(0,need-picked.length)};}

// Alternate between two lists drawn from the oldest eligible stock. A Portal
// pick may not leave too few cards of a kind to satisfy the existing paper plan.
function dailySuggestionPlan(limit=state.settings.portal_suggestion_limit??3){
 const paper=paperFolderPlan(),setup=state.settings.portal_setup,portal=[];
 if(!Number.isInteger(limit)||limit<=0||setup?.state!=='setup'||!Array.isArray(setup.planned_portal_cards))
  return {paper,portal};
 const candidates=portalPlanCards(setup).filter(c=>!(state.settings.require_revision&&(c.front_revision||c.back_revision)))
  .sort((a,b)=>age(b)-age(a)||cmp(a.number,b.number)||cmp(String(a.id),String(b.id)));
 const counts=(cards)=>{const result=new Map();for(const c of cards)result.set(c.kind,(result.get(c.kind)||0)+1);return result;};
 const needed=counts(paper.picked),remaining=counts(paper.available),paperTotal=paper.picked.length;
 const paperEligible=new Set(paper.available.map(c=>c.id)),used=new Set(),picked=[];
 const take=c=>{used.add(c.id);if(paperEligible.has(c.id))remaining.set(c.kind,remaining.get(c.kind)-1);};
 while(picked.length<paperTotal||portal.length<limit){
  const nextPaper=picked.length<paperTotal&&paper.available.find(c=>!used.has(c.id)&&(needed.get(c.kind)||0)>0);
  if(nextPaper){take(nextPaper);needed.set(nextPaper.kind,needed.get(nextPaper.kind)-1);picked.push(nextPaper);}
  const nextPortal=portal.length<limit&&candidates.find(c=>!used.has(c.id)
   &&(!paperEligible.has(c.id)||(remaining.get(c.kind)||0)>(needed.get(c.kind)||0)));
  if(nextPortal){take(nextPortal);portal.push(nextPortal);}
  if(!nextPaper&&!nextPortal)break;
 }
 return {paper:{...paper,picked},portal};
}
function folderPlan(){return dailySuggestionPlan().paper;}


const FolderSuggestions={
 canOpen(){return page==='Udlevering'&&folderEnabled()&&!state.profile?.desk_only&&(typeof ProfilesUI==='undefined'||ProfilesUI.pageAllowed('Udlevering')&&ProfilesUI.has('cards.view'));},
 buttons(cards){return cards.map(c=>this.canOpen()? `<button type="button" id="folderSuggestion-${esc(c.id)}" data-action="folder-suggestion-detail" data-id="${esc(c.id)}" ${I18n.attribute('title','Åbn')}>${esc(I18n.text('Nr.'))} <b>${esc(c.number)}</b> · ${esc(I18n.text(c.kind))}</button>`:`<span>${ui('Nr.')} <b>${esc(c.number)}</b> · ${ui(c.kind)}</span>`).join('');},
 open(id,opener){if(!this.canOpen()||!folderPlan().picked.some(c=>c.id===id))return;opener?.focus?.({preventScroll:true});detail(id,'Kort',{keepSelection:true});},
 fromDialog(){return page==='Udlevering'&&el('dialog')?.open&&DialogFocus.opener?.node?.dataset?.action==='folder-suggestion-detail';},
 capture(){const summary=el('app')?.querySelector?.('.folderSummary');if(page!=='Udlevering'||summary?.dataset?.deskTab!==deskTab)return null;return {left:window.scrollX||0,top:window.scrollY||0,open:summary.querySelector('details')?.open};},
 restore(snapshot){if(!snapshot||page!=='Udlevering')return;const summary=el('app')?.querySelector?.('.folderSummary');if(summary?.dataset?.deskTab!==deskTab)return;const details=summary.querySelector('details');if(details&&snapshot.open!==undefined)details.open=snapshot.open;if(typeof window.scrollTo==='function')window.scrollTo({left:snapshot.left,top:snapshot.top,behavior:'instant'});}
};
 // Select existing cards only. Selection survives searches and is isolated from the inventory list.
 function folderCardPickerRows(search=''){
  const needle=search.trim().toLocaleLowerCase('da-DK');
  const matches=state.cards.filter(c=>[c.number,c.internal_number,c.name,c.internal_name,areaName(c.area_id),c.kind].join(' ').toLocaleLowerCase('da-DK').includes(needle)).sort((a,b)=>cmp(a.number,b.number));
  const shown=matches.slice(0,75);
  return `<div class="tablewrap"><table class="responsiveCardTable" role="table"><thead role="rowgroup"><tr role="row"><th role="columnheader">${ui('Vælg')}</th><th role="columnheader">${ui('Kort')}</th><th role="columnheader">${ui('Område')}</th><th role="columnheader">${ui('Placering')}</th></tr></thead><tbody role="rowgroup">${shown.map(c=>{
   const reason=AdminUI.folderReason(c),placement=loanFor(c.id)?'Udleveret':c.in_folder?'Allerede i mappen':'Kort i kassen';
   return `<tr role="row"><td role="cell"><input type="checkbox" data-folder-card-id="${esc(c.id)}" ${I18n.attribute('aria','Vælg kort {number}',{number:c.number})} ${folderCardPickerSelected.has(c.id)?'checked':''} ${reason?'disabled':''}></td><td role="cell"><b>${esc(c.number)}</b>${c.name?`<small> · ${esc(c.name)}</small>`:''}${c.internal_name?`<small class="internalCardName" style="display:block;max-width:100%;min-width:0;white-space:normal;overflow-wrap:anywhere;line-height:1.35;margin-top:3px">${ui('Internt navn')}: ${esc(c.internal_name)}</small>`:''}</td><td role="cell"><span class="cardFieldLabel" aria-hidden="true">${ui('Område')}</span>${esc(areaName(c.area_id))}</td><td role="cell"><span class="cardFieldLabel" aria-hidden="true">${ui('Placering')}</span>${ui(placement)}</td></tr>`;
  }).join('')||`<tr role="row"><td role="cell" colspan="4">${ui('Ingen eksisterende kort matcher søgningen.')}</td></tr>`}</tbody></table></div>${matches.length>shown.length?`<p class="hint">${ui('Viser {shown} af {total} kort. Søg mere præcist.',{shown:shown.length,total:matches.length})}</p>`:''}`;
 }
 function folderCardPickerFooter(){
  const chosen=[...folderCardPickerSelected].map(id=>card(id)).filter(Boolean);
  const movable=chosen.filter(c=>!AdminUI.folderReason(c));
  const skipped=chosen.length-movable.length;
  const canMove=typeof ProfilesUI==='undefined'||ProfilesUI.canAction('folder.set');
  return `<p class="hint" role="status">${ui('{count} kort valgt på tværs af filtre',{count:chosen.length})}${chosen.length?': '+chosen.map(c=>esc(c.number)+(AdminUI.folderReason(c)?' ('+esc(I18n.text(AdminUI.folderReason(c)))+')':'')).join(' · '):''}</p>${movable.length>500?`<p class="formError">${ui('Vælg højst 500 kort ad gangen.')}</p>`:''}<div class="actions"><button type="button" class="primary" data-action="folder-card-preview" ${movable.length&&movable.length<=500&&canMove?'':'disabled'}>${ui('Læg {count} i mappen',{count:movable.length})}${skipped?' · '+ui('{count} springes over',{count:skipped}):''}</button><button type="button" data-action="folder-card-clear" ${chosen.length?'':'disabled'}>${ui('Fravælg alle')}</button><button type="button" data-action="close">${ui('Annuller')}</button></div>`;
 }
 function chooseFolderCard(){
  if(page!=='Udlevering'||(typeof folderEnabled==='function'&&!folderEnabled()))return;
  if(typeof ProfilesUI!=='undefined'&&!ProfilesUI.canAction('folder.set')){toast(I18n.text('Din rolle giver ikke adgang til denne handling.'));return;}
  folderCardPickerSelected=new Set();
  openDialog(`<h2>${ui('Læg specifikt kort i mappen')}</h2><p class="hint">${ui('Kun placeringen ændres. Kortnummer, historik og udleveringsstatus bevares.')}</p><label for="folderCardSearch">${ui('Søg kortnummer, navn eller område')}</label><input id="folderCardSearch" type="search" autocomplete="off" ${I18n.attribute('placeholder','Søg blandt eksisterende kort')}><div id="folderCardMatches">${folderCardPickerRows()}</div><div id="folderCardFooter">${folderCardPickerFooter()}</div>`,I18n.language());
 }

// Follow the displayed return-list order without moving a newer selection.
const ReturnSelection={
 capture(loanId){
  if(page!=='Udlevering'||!['Aflever','Forkyndere'].includes(deskTab))return null;
  const loan=state.loans.find(l=>l.id===loanId&&!l.returned);
  if(!loan)return null;
  const rows=[...document.querySelectorAll('#app .deskReturns [data-card-row], #app .publisherReturns [data-card-row]')].map(row=>row.dataset.cardRow),index=rows.indexOf(loan.card_id);
  if(index<0)return null;
  return {loanId,cardId:loan.card_id,generation:openDialog.generation,tab:deskTab,query,area,selection:selected,order:rows.slice(index+1).concat(rows.slice(0,index)),applied:false,next:''};
 },
 current(plan){
  return page==='Udlevering'&&deskTab===plan.tab&&query===plan.query&&area===plan.area&&openDialog.generation===plan.generation;
 },
 apply(plan){
  if(!plan||!this.current(plan)||selected!==plan.selection||!state.loans.some(l=>l.id===plan.loanId&&l.returned))return;
  const active=new Set(state.loans.filter(l=>!l.returned).map(l=>l.card_id));
  selected=plan.order.find(id=>active.has(id)&&card(id))||'';
  plan.next=selected;plan.applied=true;
 },
 focus(plan){
  if(!plan?.applied||!plan.next||!this.current(plan)||selected!==plan.next||el('dialog').open)return;
  if(document.activeElement&&document.activeElement!==document.body&&document.activeElement.isConnected!==false)return;
  document.querySelector(`[data-card-row="${CSS.escape(plan.next)}"]`)?.focus?.({preventScroll:true});
 }
};
function deskReturnAllowed(){return typeof ProfilesUI==='undefined'||ProfilesUI.canAction('loan.finish');}
function deskReturnToolbar(loans){
 const active=new Set(state.loans.filter(l=>!l.returned).map(l=>l.id));
 for(const id of deskReturnSelected)if(!active.has(id))deskReturnSelected.delete(id);
 const visibleMarked=loans.filter(l=>deskReturnSelected.has(l.id)),allowed=deskReturnAllowed();
 return `<div class="deskReturnSelect">
   <button type="button" data-action="desk-return-mark-visible" ${!allowed||!loans.length?'disabled':''}>${ui('Markér viste')}</button>
   <button type="button" data-action="desk-return-clear" ${!deskReturnSelected.size?'disabled':''}>${ui('Fjern markering')}</button>
   <strong>${ui('{count} markerede',{count:deskReturnSelected.size})}</strong>
   <button type="button" class="primary" data-action="desk-return-next" ${!allowed||!visibleMarked.length?'disabled':''}>${ui('Aflever næste markerede')}</button>
  </div>`;
}
function deskReturnCheckbox(l){return `<input type="checkbox" data-return-mark="${esc(l.id)}" ${deskReturnSelected.has(l.id)?'checked':''} ${deskReturnAllowed()?'':'disabled'} ${I18n.attribute('aria','Vælg kort {number}',{number:card(l.card_id)?.number})}>`;}
function deskReturnNodes(){
 if(page!=='Udlevering'||!['Aflever','Forkyndere'].includes(deskTab))return [];
 return [...document.querySelectorAll('#app [data-return-rows] input[data-return-mark]')];
}
function deskReturns(){
 const q=query.toLocaleLowerCase(),loans=state.loans.filter(l=>!l.returned)
  .filter(l=>[card(l.card_id)?.number,card(l.card_id)?.internal_number,card(l.card_id)?.name,card(l.card_id)?.internal_name,publisherName(l.publisher_id),areaName(card(l.card_id)?.area_id)].join(' ').toLocaleLowerCase().includes(q))
  .sort((a,b)=>cmp(card(a.card_id)?.number,card(b.card_id)?.number));
 if(!loans.some(l=>l.card_id===selected))selected=loans[0]?.card_id||'';
 return `<div class="workspace"><section class="panel deskReturns">
  ${deskReturnToolbar(loans)}
  <div class="tablewrap"><table class="responsiveCardTable" role="table"><thead role="rowgroup"><tr role="row"><th role="columnheader">${ui('Vælg')}</th><th role="columnheader">${ui('Kort')}</th><th role="columnheader">${ui('Forkynder')}</th><th role="columnheader">${ui('Udleveret')}</th><th role="columnheader">${ui('Handling')}</th></tr></thead>
   <tbody role="rowgroup" id="deskReturnRows" data-return-rows>${loans.map(l=>`<tr role="row" class="cardRow deskReturnRow ${l.card_id===selected?'selected':''}" data-card-row="${esc(l.card_id)}" tabindex="0" ${I18n.attribute('aria','Vælg kort {number}',{number:card(l.card_id)?.number})} aria-selected="${l.card_id===selected}">
    <td role="cell">${deskReturnCheckbox(l)}</td>
    <td role="cell"><button class="link" data-action="select" data-id="${esc(l.card_id)}">${ui('Kort')} ${esc(card(l.card_id)?.number)}</button></td>
    <td role="cell"><span class="cardFieldLabel" aria-hidden="true">${ui('Forkynder')}</span>${esc(publisherName(l.publisher_id))}</td><td role="cell"><span class="cardFieldLabel" aria-hidden="true">${ui('Udleveret')}</span>${fmt(l.assigned)}</td>
    <td role="cell"><button class="primary returnAction" data-action="return" data-id="${esc(l.id)}">${ui('Aflever til kassen')}</button></td></tr>`).join('')||`<tr role="row"><td role="cell" colspan="5">${ui('Ingen udleverede kort fundet.')}</td></tr>`}</tbody>
  </table></div></section>${details(state.cards.find(c=>c.id===selected))}</div>`;
}
function publisherReturns(){const groups=new Map(),needle=query.toLocaleLowerCase().trim();for(const loan of state.loans.filter(l=>!l.returned)){const name=publisherName(loan.publisher_id);if(!name.toLocaleLowerCase().includes(needle))continue;if(!groups.has(loan.publisher_id))groups.set(loan.publisher_id,{id:loan.publisher_id,name,loans:[]});groups.get(loan.publisher_id).loans.push(loan);}const sorted=[...groups.values()].sort((a,b)=>b.loans.length-a.loans.length||cmp(a.name,b.name)||cmp(a.id,b.id)),visible=sorted.flatMap(g=>g.loans);if(!visible.some(l=>l.card_id===selected))selected=visible[0]?.card_id||'';return `<div class="workspace"><section class="panel publisherReturns">${deskReturnToolbar(visible)}<p class="hint">${ui('Flest udleverede kort først. Søg på forkynderens navn, og aflever hvert kort fra listen.')}</p>${sorted.map(g=>`<section class="publisherReturnGroup"><h3>${esc(g.name)} ${publisherGuidanceDisplay(state.publishers.find(p=>p.id===g.id)||{id:g.id})}</h3><div class="tablewrap"><table class="responsiveCardTable" role="table"><thead role="rowgroup"><tr role="row"><th role="columnheader">${ui('Vælg')}</th><th role="columnheader">${ui('Kort')}</th><th role="columnheader">${ui('Udleveret')}</th><th role="columnheader">${ui('Handling')}</th></tr></thead><tbody role="rowgroup" data-return-rows>${g.loans.slice().sort((a,b)=>cmp(card(a.card_id)?.number,card(b.card_id)?.number)).map(l=>`<tr role="row" class="cardRow ${l.card_id===selected?'selected':''}" data-card-row="${esc(l.card_id)}" tabindex="0" ${I18n.attribute('aria','Vælg kort {number}',{number:card(l.card_id)?.number})} aria-selected="${l.card_id===selected}"><td role="cell"><span class="cardFieldLabel" aria-hidden="true">${ui('Vælg')}</span>${deskReturnCheckbox(l)}</td><td role="cell"><button class="link" data-action="select" data-id="${esc(l.card_id)}">${ui('Kort')} ${esc(card(l.card_id)?.number)}</button></td><td role="cell"><span class="cardFieldLabel" aria-hidden="true">${ui('Udleveret')}</span>${fmt(l.assigned)}</td><td role="cell"><button class="returnAction" data-action="return" data-id="${esc(l.id)}" ${I18n.attribute('title','Aflever til kassen')}>${ui('Aflever')}</button></td></tr>`).join('')}</tbody></table></div></section>`).join('')||empty(ui('Ingen udleverede kort fundet.'))}</section>${details(state.cards.find(c=>c.id===selected))}</div>`;}
function canSeePublisherCards(){
 return !state.profile||ProfilesUI.has('cards.view','loans.view','publishers.view');
}
function publisherCardsLookup(){
 if(!canSeePublisherCards())return;
 openDialog(`<h2>${ui('Se specifik forkynders kort')}</h2>${PublisherSearch.field('lookupPublisher')}<div class="publisherLookupSort" id="publisherLookupSort" hidden><label for="publisherLookupSortMode">${ui('Sortér efter')}</label><div><svg aria-hidden="true" width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="M3 5h11M3 10h8M3 15h5M19 5v13m-4-4 4 4 4-4"/></svg><select id="publisherLookupSortMode"><option value="oldest">${esc(I18n.text('Udleveret længst tid siden'))}</option><option value="number">${esc(I18n.text('Kortnummer'))}</option></select></div></div><div id="publisherCardsResults" role="region" ${I18n.attribute('aria','Udleverede distriktskort')}></div>`,I18n.language());
 const input=el('lookupPublisherName'),sort=el('publisherLookupSortMode'),sortRow=el('publisherLookupSort');
 let selectedName='';
 const showCards=value=>{
  selectedName=value;
  const query=PublisherSearch.normalize(value);
  const exact=state.publishers.find(person=>person.name===value);
  const matches=query?state.publishers.filter(person=>[person.name,...(person.aliases||[])].some(name=>PublisherSearch.normalize(name)===query)):[];
  const person=exact||(matches.length===1?matches[0]:null),results=el('publisherCardsResults');
  if(!person){sortRow.hidden=true;results.innerHTML='';return;}
  const knownDate=value=>typeof value==='string'&&/^\d{4}-\d{2}-\d{2}$/.test(value)?value:'9999-99-99';
  const cards=state.cards.map(card=>({card,loan:loanFor(card.id)}))
   .filter(({loan})=>loan?.publisher_id===person.id)
   .sort((a,b)=>(sort.value==='oldest'?knownDate(a.loan.assigned).localeCompare(knownDate(b.loan.assigned)):0)||cmp(a.card.number,b.card.number)||cmp(a.card.id,b.card.id));
  sortRow.hidden=cards.length<2;
  const mapAllowed=!state.profile||ProfilesUI.pageAllowed('Kortoversigt');
  const cardList=cards.map(({card,loan})=>`<li class="publisherLookupCard">
   <div><h4>${ui('Kort')} ${esc(card.number)}</h4>${OverdueLoans.cardDetailsMarkup(card)}</div>
   <dl class="publisherLookupLoan">
    <div><dt>${ui('Udleveret')}</dt><dd>${loan.assigned?`<time datetime="${esc(loan.assigned)}">${esc(fmt(loan.assigned))}</time>`:ui('Ingen dato registreret')}</dd></div>
    <div><dt>${ui('Hvor længe')}</dt><dd>${esc(OverdueLoans.loanAge(loan))}</dd></div>
   </dl>
  </li>`).join('');
  const overdue=cards.filter(({loan})=>loan.cycle_start&&fourMonths(loan.cycle_start)<state.today).length;
  results.innerHTML=`<div class="publisherLookupHeader"><div><h3>${esc(person.name)}</h3>
   <div class="publisherLookupCounts"><span class="badge statusBadge folder">${ui(cards.length===1?'{count} udleveret kort':'{count} udleverede kort',{count:cards.length})}</span>
   ${cards.length?`<span class="badge statusBadge ${overdue?'issued':'box'}">${ui('Heraf {count} kort over 4 måneder',{count:overdue})}</span>`:''}</div></div>
   ${mapAllowed&&cards.length?`<button type="button" class="primary" data-action="publisher-cards-map" data-id="${esc(person.id)}">${ui('Se på vejkort')}</button>`:''}</div>
   ${cards.length?`<ul class="publisherLookupCards" role="list">${cardList}</ul>`:empty(ui('Ingen kort er udleveret til denne forkynder.'))}`;
 };
 PublisherSearch.attach(input,state.publishers,null,showCards);
 sort.addEventListener('change',()=>showCards(selectedName));
}
function home(){
 const sync=state.fictional_haos_sync;
 if(sync){
  const translations=I18n.language()!=='da';
  const heading=translations?'Fictional HAOS beta':'Fiktiv HAOS-beta';
  const status=translations?{ready:'Test territory is ready to send.',sent:'Sent to Portal. Waiting for return.',returned:'Return confirmed in Desktop.',paused:'Transfer paused. No new return confirmed.'}:{ready:'Testkortet er klar til at sende.',sent:'Sendt til Portal. Afventer aflevering.',returned:'Aflevering er bekræftet i Desktop.',paused:'Overførsel sat på pause. Ingen ny aflevering er bekræftet.'};
  const action=sync==='ready'?'offer':sync==='sent'?'return':'';
  const label=action==='offer'?(translations?'Send test territory':'Send testkort'):(translations?'Check for return':'Hent aflevering');
  return `<section class="panel"><h2>${esc(heading)}</h2><p role="status">${esc(status[sync]||'')}</p>${action?`<button class="primary" data-action="fictional-haos-transfer" data-mode="${action}">${esc(label)}</button>`:''}</section>`;
 }
 const desk=state.profile?.desk_only,withFolder=folderEnabled(),suggestions=dailySuggestionPlan(),p=suggestions.paper,needle=query.toLowerCase(),ds=state.cards.filter(c=>!c.planned&&!c.haos_paper_blocked&&(desk||!withFolder||c.in_folder)&&!loanFor(c.id)&&matches(c)).sort((a,b)=>cardSearchRank(a,needle)-cardSearchRank(b,needle)||age(b)-age(a)||cmp(a.number,b.number));
 if(deskTab==='Udlever'&&!ds.some(c=>c.id===selected)&&ds.length)selected=ds[0].id;
 if(desk&&!state.cards.length)return empty(ui('Ingen distriktskort endnu.'));
 if(!state.cards.length)return `<section class="panel welcome"><h2><span data-ui="Begynd med dine kortnumre">Begynd med dine kortnumre</span></h2><p><span data-ui="Et kortnummer er nok. Vejlisten og korttegningen kan du tilføje senere på samme kort.">Et kortnummer er nok. Vejlisten og korttegningen kan du tilføje senere på samme kort.</span></p><button class="primary" data-action="go" data-page="Distrikter"><span data-ui="Gå til Distriktskort og opret kort">Gå til Distriktskort og opret kort</span></button><p class="hint"><span data-ui="Opret derefter forkynderne og registrer de kort, der allerede er udleveret.">Opret derefter forkynderne og registrer de kort, der allerede er udleveret.</span></p><div class="actions"><button data-action="go" data-page="Forkyndere"><span data-ui="Forkyndere">Forkyndere</span></button><button data-action="initial-loan"><span data-ui="Registrer eksisterende udlevering">Registrer eksisterende udlevering</span></button></div></section>`;
 const counts=[...(withFolder?[['Kort i mappen',state.cards.filter(c=>c.in_folder&&!c.haos_paper_blocked&&!loanFor(c.id)).length,'Kort i mappen']]:[]),...((!state.profile||ProfilesUI.pageAllowed('Distrikter'))?[['Udleverede distriktskort',state.loans.filter(l=>!l.returned).length,'Udleverede distriktskort']]:[]),['Kort i kassen',state.cards.filter(c=>!c.planned&&!c.haos_paper_blocked&&(!withFolder||!c.in_folder)&&!loanFor(c.id)).length,'Kort i kassen']];
 return `${paperHoldNotice(state.cards,!state.profile||ProfilesUI.pageAllowed('Distrikter'))}${desk?'':`<div class="deskCounts">${counts.map(([name,count,filter])=>`<button data-action="stock" data-status="${filter}"><strong>${count}</strong><span>${ui(name)}</span></button>`).join('')}</div>`}<div class="deskActions"><div class="tabs deskTabs"><button data-action="desk-tab" data-tab="Udlever" class="${deskTab==='Udlever'?'active':''}" aria-pressed="${deskTab==='Udlever'}"><span aria-hidden="true">↗</span> ${ui('Udlever')}</button><button data-action="desk-tab" data-tab="Aflever" class="${deskTab!=='Udlever'?'active':''}" aria-pressed="${deskTab!=='Udlever'}"><span aria-hidden="true">↙</span> ${ui('Aflever')}</button></div>${canSeePublisherCards()?`<button type="button" class="deskLookupButton" data-action="publisher-cards"><span aria-hidden="true">⌕</span> ${ui('Se specifik forkynders kort')}</button>`:''}</div>${deskTab!=='Udlever'?`<div class="deskReturnOrder" role="group" ${I18n.attribute('aria','Vis efter')}><button data-action="desk-tab" data-tab="Forkyndere" aria-pressed="${deskTab==='Forkyndere'}">${ui('Pr. forkynder')}</button><button data-action="desk-tab" data-tab="Kortorden" aria-pressed="${deskTab==='Aflever'}">${ui('Kortrækkefølge')}</button></div>`:''}${deskTab==='Forkyndere'?`<div class="toolbar"><input id="search" ${I18n.attribute('aria','Søg forkynder')} ${I18n.attribute('placeholder','Søg forkynderens navn')} value="${esc(query)}"></div>${publisherReturns()}`:deskTab==='Aflever'?`<div class="toolbar"><input id="search" ${I18n.attribute('aria','Søg udleveret kort')} ${I18n.attribute('placeholder','Søg kortnummer eller forkynder')} value="${esc(query)}"></div>${deskReturns()}`:`${controls('','deskFilters')}<div class="workspace"><section class="panel"><div class="between"><h2>${ui(desk||!withFolder?'Ledige kort':'Kort i mappen')}</h2><small>${ui('{count} ledige kort',{count:ds.length})}</small></div>${ds.length?table(ds):empty(ui(desk||!withFolder?'Ingen ledige kort matcher.':'Ingen ledige kort matcher. Fyld mappen fra kassen nedenfor.'))}</section>${details(ds.find(c=>c.id===selected))}</div>`}${desk||!withFolder?'':`<section class="panel folderSummary" data-desk-tab="${esc(deskTab)}"><div class="between"><div><h2>${ui('{count} kort skal i mappen',{count:p.need})}</h2><p class="hint">${ui('Minimum {count}',{count:state.settings.folder_minimum})}${p.typed||state.settings.rural_mode==='manual'?` · ${ui('ca. {urban} by / {rural} land',{urban:p.urban,rural:p.rural})}`:''}</p></div><button data-action="folder-card-picker"><span data-ui="Læg specifikt kort i mappen">Læg specifikt kort i mappen</span></button></div>${p.need?`<details ${p.picked.length?'open':''}><summary><span data-ui="Se forslag fra kassen">Se forslag fra kassen</span></summary><div class="picks">${FolderSuggestions.buttons(p.picked)}</div>${p.shortfall?`<p class="hint">${ui('Der mangler {count} yderligere ledige kort.',{count:p.shortfall})}</p>`:''}${p.picked.length?'<button class="primary" data-action="replenish"><span data-ui="Kortene er lagt i mappen">Kortene er lagt i mappen</span></button>':''}</details>`:'<p class="hint"><span data-ui="Mappen er fyldt til det valgte minimum.">Mappen er fyldt til det valgte minimum.</span></p>'}</section>`}${!desk&&deskTab==='Udlever'?dailyPortalSuggestions(suggestions.portal):''}`;
}
function elapsedParts(day,today=state.today){
  if(!day)return null;
  let months=(Number(today.slice(0,4))-Number(day.slice(0,4)))*12+Number(today.slice(5,7))-Number(day.slice(5,7));
  const anniversary=m=>{const d=new Date(day+'T12:00:00'),n=d.getDate();d.setDate(1);d.setMonth(d.getMonth()+m);const max=new Date(d.getFullYear(),d.getMonth()+1,0).getDate();d.setDate(Math.min(n,max));return `${d.getFullYear()}-${String(d.getMonth()+1).padStart(2,'0')}-${String(d.getDate()).padStart(2,'0')}`;};
  if(anniversary(months)>today)months--;months=Math.max(0,months);const days=Math.max(0,dayDiff(today,anniversary(months)));
  return {months,days};
}
function elapsedLabel(day){const parts=elapsedParts(day);if(!parts)return ui('Ingen dato registreret');return ui(`{months} måned${parts.months===1?'':'er'} og {days} dag${parts.days===1?'':'e'} siden`,parts);}

function territoryCards(){
 if((!folderEnabled()&&status==='Kort i mappen')||(status==='Portal: klargjort lokalt'&&!portalPlanIds())||(status==='Portal: udgivet til gruppe'&&(!portalPlanIds()||state.haos_pairing_state!=='paired')))status='Alle';
 const needle=query.trim().toLowerCase();
 const filtered=state.cards.filter(c=>matches(c,needle)&&(!territoryKind||c.kind===territoryKind)&&cardMatchesStatus(c,status));
 // The same age() calculation used by the former Daily use list. Unknown
 // completion dates have Infinity age and therefore come first.
 return filtered.sort((a,b)=>{
  if(territorySort==='oldest'||territorySort==='oldestKnown'){
   const first=age(a),second=age(b);
   if(territorySort==='oldestKnown'&&Number.isFinite(first)!==Number.isFinite(second))return Number.isFinite(first)?-1:1;
   if(first!==second)return second-first;
  }
  if(territorySort==='internal'){
   const first=a.internal_number||'',second=b.internal_number||'';
   if(first!==second)return !first?1:!second?-1:cmp(first,second)||first.localeCompare(second,'da');
  }
  return (territorySort==='number'?cardSearchRank(a,needle)-cardSearchRank(b,needle):0)||cmp(a.number,b.number)||String(a.number).localeCompare(String(b.number),'da')||cmp(a.id,b.id);
 });
}
function territories(){let ds=territoryCards();return `${territoryPortalTools()}<div class="between"><div class="pageFilterButtons toolbar territoryViewSwitch"><button data-action="view" data-view="Liste" aria-pressed="${view==='Liste'}"><span data-ui="Liste">Liste</span></button><button data-action="view" data-view="Kort" aria-pressed="${view==='Kort'}"><span data-ui="Kortvisning">Kort</span></button>${typeof SplitSuggestions!=='undefined'?SplitSuggestions.entry():''}</div><div class="actions pageFilterButtons"><details class="territoryTools"><summary>${ui('Kortværktøjer')}</summary><div class="actions"><button data-action="areas">${ui('Rediger områder')}</button><button data-admin="quick"><span data-ui="Hurtig oprettelse">Hurtig oprettelse</span></button>${(typeof ProfilesUI==='undefined'||ProfilesUI.has('cards.view','cards.edit'))?'<button type="button" data-numbering="start">Offentlige / interne numre</button>':''}${(typeof ProfilesUI==='undefined'||ProfilesUI.has('settings.manage'))?'<button type="button" data-numbering="scheme">Nummerintervaller</button>':''}${typeof TerritoryHelperUI!=='undefined'?TerritoryHelperUI.button():''}${state.numbering_last_batch&&(typeof ProfilesUI==='undefined'||ProfilesUI.has('cards.view','cards.edit'))?'<button type="button" data-numbering="undo">Fortryd seneste nummerændring</button>':''}</div></details><button class="primary" data-action="new-card"><span data-ui="Tilføj kort">Tilføj kort</span></button></div></div><div class="territories territoryCompact"><div><section class="panel"><div class="toolbar territorySearch">${cardSearchControl()}</div><div id="territoryFilterPanel" class="territoryFilterPanel"><div class="toolbar pageFilterToolbar"><label>${ui('Område')}${areaFilterControl()}</label><label>${ui('Status')}<select id="statusFilter">${territoryStatuses().map(v=>`<option value="${esc(v)}" ${v===status?'selected':''} data-ui="${esc(v==='Alle'?'Alle statusser':v)}">${esc(I18n.text(v==='Alle'?'Alle statusser':v))}</option>`).join('')}</select></label><label for="territorySort">${ui('Sortér efter')}<select id="territorySort">${[['number','Kortnummer'],['internal','Internt nummer'],['oldest','Længst tid siden gennemgang'],['oldestKnown','Ældste kendte gennemgang']].map(([value,label])=>`<option value="${value}" ${territorySort===value?'selected':''}>${esc(I18n.text(label))}</option>`).join('')}</select></label><label>${ui('Distriktstype')} <select id="territoryKind">${[['','Alle'],['By','By'],['Land','Land'],['Ukendt','Ukendt']].map(([value,label])=>`<option value="${value}" ${value===territoryKind?'selected':''}>${ui(label)}</option>`).join('')}</select></label><button type="button" data-action="reset-territory-sort" ${territorySort==='number'?'disabled':''}>${ui('Nulstil sortering')}</button>${view==='Liste'?AdminUI.selectShown():''}</div></div><div class="territoryFilterStatus"><b role="status">${ui('{shown} af {total} kort',{shown:ds.length,total:state.cards.length})}</b>${area?`<button data-action="clear-territory-filter" data-filter="area">${esc(areaName(area))} ×</button>`:''}${status!=='Alle'?`<button data-action="clear-territory-filter" data-filter="status">${ui(status)} ×</button>`:''}${query?`<button data-action="clear-territory-filter" data-filter="query">${esc(query)} ×</button>`:''}${territoryKind?`<button data-action="clear-territory-filter" data-filter="kind">${ui(territoryKind)} ×</button>`:''}${area||status!=='Alle'||query||territoryKind?`<button data-action="clear-territory-filter">${ui('Nulstil filtre')}</button>`:''}</div><p class="hint">${ui(territorySort==='oldest'?'{count} kort · ukendt / ældste gennemgang først':territorySort==='internal'?'{count} kort · sorteret efter internt nummer':'{count} kort · sorteret efter kortnummer',{count:ds.length})}</p>${view==='Liste'?`${AdminUI.selection(ds,{standalone:false})}${table(ds,true)}`:`${mapSvg(new Set(),ds)}<button data-action="go" data-page="Kortopsætning"><span data-ui="Kortbillede og grænser">Kortbillede og grænser</span></button>`}</section>${details(ds.find(c=>c.id===selected)||ds[0])}</div></div>`;}
function loans(){const q=query.toLowerCase(),active=state.loans.filter(l=>!l.returned&&(loanTab!=='Opfølgning'||fourMonths(l.cycle_start)<state.today)).filter(l=>[publisherName(l.publisher_id),card(l.card_id)?.number,card(l.card_id)?.internal_number,card(l.card_id)?.name,card(l.card_id)?.internal_name,areaName(card(l.card_id)?.area_id)].join(' ').toLowerCase().includes(q));const [start,end]=yearBounds();return `<div class="tabs">${['Aktive','Historik'].map(t=>`<button data-action="loan-tab" data-tab="${t}" class="${loanTab===t?'active':''}">${ui(t==='Opfølgning'?'Udleveret for længe':t)}</button>`).join('')}</div><div class="toolbar"><input id="search" data-ui-placeholder="Søg forkynder eller kortnummer" placeholder="Søg forkynder eller kortnummer" value="${esc(query)}"><button data-action="initial-loan"><span data-ui="Registrer kort, der allerede er udleveret">Registrer kort, der allerede er udleveret</span></button></div><section class="panel">${loanTab==='Forkyndere'?state.publishers.slice().sort((a,b)=>cmp(a.name,b.name)).filter(p=>p.name.toLowerCase().includes(q)).map(p=>`<div class="line"><span><b>${esc(p.name)}</b><br><small>${ui('{count} udleverede distriktskort',{count:state.loans.filter(l=>l.publisher_id===p.id&&!l.returned).length})}</small></span><div>${state.loans.filter(l=>l.publisher_id===p.id&&!l.returned).map(l=>`<button data-action="detail" data-id="${l.card_id}">${ui('Kort')} ${esc(card(l.card_id)?.number)}</button>`).join(' ')} <button data-action="publisher" data-id="${p.id}"><span data-ui="Rediger">Rediger</span></button></div></div>`).join('')+`<button data-action="publisher"><span data-ui="Tilføj forkynder">Tilføj forkynder</span></button>`:loanTab==='Historik'?`<div class="tablewrap"><table><thead><tr><th><span data-ui="Kort">Kort</span></th><th><span data-ui="Forkynder">Forkynder</span></th><th><span data-ui="Udleveret">Udleveret</span></th><th><span data-ui="Afleveret">Afleveret</span></th><th></th></tr></thead><tbody>${state.loans.filter(l=>l.assigned<=end&&(!l.returned||l.returned>=start)&&[publisherName(l.publisher_id),card(l.card_id)?.number,card(l.card_id)?.internal_number,card(l.card_id)?.name,card(l.card_id)?.internal_name].join(' ').toLowerCase().includes(q)).sort((a,b)=>cmp(b.assigned,a.assigned)).map(l=>`<tr><td>${esc(card(l.card_id)?.number)}</td><td>${esc(publisherName(l.publisher_id))}</td><td>${fmt(l.assigned)}</td><td>${fmt(l.returned)}</td><td><button data-admin="correct" data-id="${l.id}"><span data-ui="Ret">Ret</span></button> ${l.returned?`<button class="danger" data-action="delete" data-module="loans" data-id="${l.id}"><span data-ui="Slet">Slet</span></button>`:ui('Aktiv')}</td></tr>`).join('')}</tbody></table></div><p class="hint">${ui('Udlån, der overlapper tjenesteår {year}. Aflevering og gennemgang er separate registreringer.',{year:yearLabel(year)})}</p>`:`<div class="tablewrap"><table><thead><tr><th><span data-ui="Kort">Kort</span></th><th><span data-ui="Forkynder">Forkynder</span></th><th><span data-ui="Udleveret">Udleveret</span></th><th><span data-ui="Opfølgning fra">Opfølgning fra</span></th><th></th></tr></thead><tbody>${active.map(l=>`<tr><td><button class="link" data-action="detail" data-id="${l.card_id}">${esc(card(l.card_id)?.number)}</button></td><td>${esc(publisherName(l.publisher_id))}</td><td>${fmt(l.assigned)}</td><td><span class="badge ${fourMonths(l.cycle_start)<state.today?'warning':''}">${fmt(fourMonths(l.cycle_start))}</span></td><td><button data-admin="correct" data-id="${l.id}"><span data-ui="Ret">Ret</span></button> <button data-action="complete" data-id="${l.id}"><span data-ui="Gennemgået">Gennemgået</span></button> <button data-action="return" data-id="${l.id}"><span data-ui="Aflever">Aflever</span></button></td></tr>`).join('')||'<tr><td colspan="5"><span data-ui="Ingen aktive udlån fundet.">Ingen aktive udlån fundet.</span></td></tr>'}</tbody></table></div>`}<p class="hint"><span data-ui="Opfølgning efter fire kalendermåneder i den aktuelle gennemgang. Afleverede kort går til kassen.">Opfølgning efter fire kalendermåneder i den aktuelle gennemgang. Afleverede kort går til kassen.</span></p></section>`;}
let publisherGroupFilter='',publisherActiveOnly=false;
const publisherGroupKey=value=>String(value||'').trim().replace(/\s+/g,' ').toLocaleLowerCase();
const publisherRoleLabels={'':'Ingen gruppefunktion',overseer:'Gruppetilsynsmand',assistant:'Assistent',territory_servant:'Distriktstjener'};

const publisherGuidanceDefaults={member:1,pioneer:2,assistant:2,overseer:3};
const publisherGuidanceRoles=[['member','Menighedsforkynder'],['pioneer','Pioner'],['assistant','Assistent i gruppen'],['overseer','Gruppetilsynsmand']];
function publisherGuidance(p){
 const values=state?.settings?.publisher_card_guidance||{};
 const roles=['member'];
 if(p?.pioneer===true)roles.push('pioneer');
 if(p?.group_role==='assistant'||p?.group_role==='overseer')roles.push(p.group_role);
 const recommended=Math.max(...roles.map(role=>Number.isInteger(values[role])&&values[role]>=0&&values[role]<=100?values[role]:publisherGuidanceDefaults[role]));
 const current=p?.id?new Set((state?.loans||[]).filter(l=>l.publisher_id===p.id&&!l.returned).map(l=>l.card_id)).size:0;
 return {current,recommended};
}
function publisherGuidanceText(p){
 const {current,recommended}=publisherGuidance(p);
 return `${current} / ${recommended}`;
}
function publisherGuidanceDisplay(p){
 return `<span class="badge publisherGuidance" ${I18n.attribute('aria','Aktuelt / vejledende antal kort')} title="${esc(I18n.text('Aktuelt / vejledende antal kort'))}">${publisherGuidanceText(p)}</span>`;
}
function publisherIssueGuidance(name){
 const target=el('issuePublisherGuidance');if(!target)return;
 target.hidden=!name.trim();if(target.hidden)return;
 const p=state.publishers.find(p=>[p.name,...(p.aliases||[])].some(alias=>PublisherSearch.normalize(alias)===PublisherSearch.normalize(name)));
 const {current,recommended}=publisherGuidance(p);
 target.textContent=I18n.format('Aktuelt / vejledende: {current} / {recommended} kort',{current,recommended});
}

function publisherGroupInfo(p){return '<small>'+esc(p.group||I18n.text('Ingen tjenestegruppe'))+(p.group_role?' · '+ui(publisherRoleLabels[p.group_role]||'Ingen gruppefunktion'):'')+(p.pioneer?' · '+ui('Pioner'):'')+'</small>';}
function publisherGroupOptions(value=''){const groups=new Map();for(const p of state.publishers){if(p.group)groups.set(publisherGroupKey(p.group),p.group);}return '<option value="" data-ui="Alle tjenestegrupper">'+I18n.text('Alle tjenestegrupper')+'</option><option value="__none__" data-ui="Ingen tjenestegruppe" '+(value==='__none__'?'selected':'')+'>'+I18n.text('Ingen tjenestegruppe')+'</option>'+[...groups].sort((a,b)=>cmp(a[1],b[1])).map(([key,name])=>'<option value="'+esc('group:'+key)+'" '+(value==='group:'+key?'selected':'')+'>'+esc(name)+'</option>').join('');}
function publisherOverviewGroups(people){
 const groups=new Map();
 for(const p of state.publishers){
  const key=p.group?'group:'+publisherGroupKey(p.group):'__none__';
  if(!groups.has(key))groups.set(key,{key,name:p.group||I18n.text('Ingen tjenestegruppe'),people:[]});
 }
 if(publisherGroupFilter==='__none__'&&!groups.has('__none__'))groups.set('__none__',{key:'__none__',name:I18n.text('Ingen tjenestegruppe'),people:[]});
 for(const p of people){
  const key=p.group?'group:'+publisherGroupKey(p.group):'__none__';
  groups.get(key)?.people.push(p);
 }
 return [...groups.values()].filter(g=>publisherGroupFilter?g.key===publisherGroupFilter:g.people.length>0)
  .sort((a,b)=>(a.key==='__none__')-(b.key==='__none__')||cmp(a.name,b.name));
}
function publisherOverviewCard(p){
 const active=state.loans.filter(l=>l.publisher_id===p.id&&!l.returned).sort((a,b)=>cmp(card(a.card_id)?.number,card(b.card_id)?.number));
 return '<article class="publisherItem">'
  +'<div class="publisherItemHeading"><div><button class="link" data-action="publisher-profile" data-id="'+esc(p.id)+'"><b>'+esc(p.name)+'</b></button>'+publisherGroupInfo(p)+'</div>'+publisherGuidanceDisplay(p)+'</div>'
  +(p.contact_email?'<div class="publisherContactEmail"><small>'+ui('Mailadresse')+'</small> '+esc(p.contact_email)+'</div>':'')
  +'<div class="publisherItemLoans"><small>'+ui('Kortnumre')+'</small><div>'+(
   active.map(l=>'<button data-action="detail" data-id="'+esc(l.card_id)+'">'+ui('Nr.')+' '+esc(card(l.card_id)?.number)+'</button>').join(' ')||'—'
  )+'</div></div>'
  +'<div class="publisherItemActions"><button data-action="publisher-profile" data-id="'+esc(p.id)+'">'+ui('Kort og historik')+'</button><button data-action="publisher" data-id="'+esc(p.id)+'">'+ui('Rediger forkynder')+'</button><button class="danger" data-action="delete" data-module="publishers" data-id="'+esc(p.id)+'">'+ui('Slet forkynder')+'</button></div></article>';
}
function publishersPage(){
 if(OverdueLoans.tab==='overdue'&&!OverdueLoans.allowed())OverdueLoans.tab='all';
 const count=OverdueLoans.allowed()?OverdueLoans.count():0;
 const tabs='<div class="tabs publisherTabs"><button data-overdue="tab" data-tab="all" class="'+(OverdueLoans.tab==='all'?'active':'')+'">'+ui('Alle forkyndere')+'</button>'+(OverdueLoans.allowed()?'<button data-overdue="tab" data-tab="overdue" class="'+(OverdueLoans.tab==='overdue'?'active':'')+'">'+ui('Distrikter udleveret for længe')+' <span class="navFollowupCount" aria-label="'+esc(I18n.format('{count} distrikter udleveret for længe',{count}))+'">'+count+'</span></button>':'')+'</div>';
 if(OverdueLoans.tab==='overdue'){publisherActiveOnly=false;return tabs+OverdueLoans.render();}
 const canFilterAssigned=!state.profile||ProfilesUI.has('loans.view');
 if(!canFilterAssigned)publisherActiveOnly=false;
 const activePublishers=publisherActiveOnly?new Set(state.loans.filter(loan=>!loan.returned).map(loan=>loan.publisher_id)):null;
 // No separate person cache, public endpoint or group table: show only the authorized state snapshot.
 if(publisherGroupFilter.startsWith('group:')&&!state.publishers.some(p=>'group:'+publisherGroupKey(p.group)===publisherGroupFilter))publisherGroupFilter='';
 const q=query.toLocaleLowerCase('da-DK').trim();
 const people=state.publishers.slice().sort((a,b)=>cmp(a.name,b.name))
  .filter(p=>[p.name,...(p.aliases||[]),p.group,I18n.text(publisherRoleLabels[p.group_role]||''),p.pioneer?I18n.text('Pioner'):''].join(' ').toLocaleLowerCase('da-DK').includes(q))
  .filter(p=>!publisherGroupFilter||(publisherGroupFilter==='__none__'?!p.group:publisherGroupFilter==='group:'+publisherGroupKey(p.group)))
  .filter(p=>!activePublishers||activePublishers.has(p.id));
 const groups=publisherOverviewGroups(people);
 const stats='<div class="publisherStats" role="status" aria-live="polite">'
  +'<div class="publisherStat"><small>'+ui('Forkyndere i alt')+'</small><strong data-publisher-total>'+state.publishers.length+'</strong></div>'
  +'<div class="publisherStat"><small>'+ui('Forkyndere i visningen')+'</small><strong data-publisher-visible>'+people.length+'</strong></div></div>';
 const toolbar='<div class="toolbar publisherToolbar"><input id="search" '+I18n.attribute('aria','Søg forkynder')+' '+I18n.attribute('placeholder','Søg forkynder')+' value="'+esc(query)+'">'
  +'<select id="publisherGroupFilter" '+I18n.attribute('aria','Tjenestegruppe')+'>'+publisherGroupOptions(publisherGroupFilter)+'</select>'
  +(canFilterAssigned?'<label class="check publisherAssignedFilter"><input type="checkbox" id="publisherActiveOnly" '+(publisherActiveOnly?'checked':'')+'>'+ui('Vis kun forkyndere med udleverede kort')+'</label>':'')
  +(query||publisherGroupFilter||publisherActiveOnly?'<button type="button" data-action="reset-publisher-filters">'+ui('Nulstil filtre')+'</button>':'')
  +'<button class="primary" data-action="publisher">'+ui('Tilføj forkynder')+'</button><button data-publisher-import="open">'+ui('Importér gruppeliste')+'</button></div>';
 const content=groups.length?'<div class="publisherGroups">'+groups.map(g=>'<section class="publisherGroup" data-publisher-group="'+esc(g.key)+'" aria-label="'+esc(g.name)+'">'
  +'<div class="publisherGroupHeading"><h2>'+esc(g.name)+'</h2><span class="publisherGroupCount" data-publisher-count="'+g.people.length+'">'+ui('{count} i gruppen',{count:g.people.length})+'</span></div>'
  +(g.people.length?'<div class="publisherItems">'+g.people.map(publisherOverviewCard).join('')+'</div>':'<p class="hint">'+ui('Ingen forkyndere matcher søgningen i denne gruppe.')+'</p>')+'</section>').join('')+'</div>'
  :'<section class="panel"><p class="empty">'+ui(publisherActiveOnly?'Ingen forkyndere med udleverede kort matcher filtrene.':'Ingen forkyndere fundet. Tilføj dem her eller ved udlevering.')+'</p></section>';
 return tabs+'<div class="publisherOverview">'+stats+toolbar+content+'<p class="hint">'+ui('{count} kort udlånt i alt.',{count:state.loans.filter(l=>!l.returned).length})+'</p></div>';
}
function publisherProfile(id){
 const p=state.publishers.find(p=>p.id===id);if(!p)return;
 const active=state.loans.filter(l=>l.publisher_id===id&&!l.returned).sort((a,b)=>cmp(card(a.card_id)?.number,card(b.card_id)?.number)),history=state.loans.filter(l=>l.publisher_id===id&&l.returned).sort((a,b)=>cmp(b.returned,a.returned)||cmp(b.assigned,a.assigned)||cmp(a.id,b.id));
 openDialog(`<h2>${esc(p.name)}</h2>${publisherGroupInfo(p)}${publisherGuidanceDisplay(p)}<div class="actions"><button data-action="publisher" data-id="${esc(id)}">${ui('Rediger forkynder')}</button><button data-action="publisher-merge" data-id="${esc(id)}">${ui('Sammenlæg forkyndere')}</button><button class="danger" data-action="delete" data-module="publishers" data-id="${esc(id)}">${ui('Slet forkynder')}</button></div><h3>${ui('Aktuelle kort')}</h3>${active.map(l=>`<div class="line"><span><button class="link" data-action="detail" data-id="${l.card_id}"><b>${ui('Kort')} ${esc(card(l.card_id)?.number)}</b></button><br><small>${esc(areaName(card(l.card_id)?.area_id))} · ${ui('Udleveret')} ${fmt(l.assigned)}</small></span><div><button data-action="complete" data-id="${l.id}">${ui('Gennemgået')}</button> <button data-action="return" data-id="${l.id}">${ui('Aflever')}</button></div></div>`).join('')||`<p class="hint">${ui('Ingen udleverede distriktskort.')}</p>`}<h3>${ui('Tidligere udleveringer')}</h3>${history.map(l=>`<div class="line"><span>${ui('Kort')} ${esc(card(l.card_id)?.number)}<br><small>${fmt(l.assigned)} – ${fmt(l.returned)}</small></span><button data-action="detail" data-id="${l.card_id}">${ui('Åbn kort')}</button></div>`).join('')||`<p class="hint">${ui('Ingen afsluttede udlån registreret.')}</p>`}<div class="actions"><button data-action="close">${ui('Luk')}</button></div>`,I18n.language());
}
function yearBounds(){return [`${year-1}-09-01`,`${year}-08-31`<state.today?`${year}-08-31`:state.today];}
function eventsInYear(){const [a,b]=page==='Rapporter'?Workspace.periodBounds():yearBounds();return state.completions.filter(e=>e.date>=a&&e.date<=b);}
function mapSvg(done=new Set(),cards=state.cards,draft=null,forceLegacy=false){if(!forceLegacy&&!draft&&cards.some(c=>c.geo_polygon?.length>=3))return GeoUI.reportMap(done,cards);const mapped=cards.filter(c=>c.polygon?.length>=3),missing=cards.length-mapped.length;if(!mapImage)return `<div class="mapframe">${empty('Intet lokalt kortbillede endnu. Tilføj et billede og tegn grænser under Kortopsætning. Midlertidige kort kan bruges til udlån imens.')}</div>`;return `<div class="mapframe ${editMap?'edit':''}"><svg id="localMap" viewBox="0 0 1000 700" role="img" aria-label="Distriktsgrænser på lokalt kort"><image href="${mapImage}" x="0" y="0" width="1000" height="700" preserveAspectRatio="xMidYMid meet"/>${mapped.map(c=>{const x=c.polygon.reduce((n,p)=>n+p[0],0)/c.polygon.length,y=c.polygon.reduce((n,p)=>n+p[1],0)/c.polygon.length;return `<g><polygon points="${c.polygon.map(p=>p.join(',')).join(' ')}" fill="${done.has(c.id)?'#52aa82':'#8093a4'}" fill-opacity="${done.has(c.id)?'.55':'.18'}" stroke="${done.has(c.id)?'#187149':cardColor(c)}" stroke-width="3"/><text x="${x}" y="${y}" text-anchor="middle" fill="#102a36" stroke="white" stroke-width="3" paint-order="stroke" font-size="18" font-weight="bold">${esc(c.number)}</text></g>`;}).join('')}${draft?.length?`<polyline points="${draft.map(p=>p.join(',')).join(' ')}" fill="#dfad4233" stroke="#c08b19" stroke-width="3"/>${draft.map(p=>`<circle cx="${p[0]}" cy="${p[1]}" r="5" fill="#af7611"/>`).join('')}`:''}</svg></div><p class="hint">${missing?missing+' kort mangler en grænse og vises ikke på kortet.':''}</p>`;}
function monthlyChart(){let events=eventsInYear(),counts=Array.from({length:12},(_,i)=>{let d=new Date(year-1,8+i,1),key=`${d.getFullYear()}-${String(d.getMonth()+1).padStart(2,'0')}`;return {key,label:d.toLocaleDateString('da-DK',{month:'short'}),n:events.filter(e=>e.date.startsWith(key)).length};}),max=Math.max(3,...counts.map(c=>c.n));return `<div class="reportchart"><h3><span data-ui="Gennemgange i tjenesteåret">Gennemgange i tjenesteåret</span></h3><svg viewBox="0 0 760 285" role="img" aria-label="Månedlige gennemgange med gule markører for KTM-besøg">${[0,1,2,3].map(i=>`<line x1="45" y1="${225-i*50}" x2="715" y2="${225-i*50}" stroke="#e1e9ee"/><text x="33" y="${229-i*50}" text-anchor="end" font-size="10" fill="#7a8c98">${Math.round(max*i/3)}</text>`).join('')}${counts.map((c,i)=>{let h=c.n/max*150;return `<rect x="${58+i*54}" y="${225-h}" width="32" height="${Math.max(1,h)}" rx="4" fill="#5b83a3"/><text x="${74+i*54}" y="${216-h}" text-anchor="middle" font-size="11" fill="#42637c">${c.key>state.today.slice(0,7)?'—':c.n}</text><text x="${74+i*54}" y="247" text-anchor="middle" font-size="11" fill="#7a8c98">${c.label}</text>`;}).join('')}${Workspace.visitMarkers(counts,54,58)}</svg>${Workspace.visitDates(counts)}</div>`;}
function allocationRows(start=`${year-1}-09-01`,end=`${year}-08-31`){
  const rows=[];
  const loansByCard=new Map(),completionsByCard=new Map();
  const portal=state.haos_portal_report;
  for(const [records,index] of [[state.loans.concat(portal?.loans||[]),loansByCard],
      [state.completions.concat(portal?.completions||[]),completionsByCard]]){
    for(const record of records){
      if(!index.has(record.card_id))index.set(record.card_id,[]);
      index.get(record.card_id).push(record);
    }
  }
  for(const c of [...state.cards,...(state.archived_cards||[])].filter(c=>!c.planned).sort((a,b)=>cmp(a.number,b.number))){
    const allocations=[],loans=loansByCard.get(c.id)||[],completions=completionsByCard.get(c.id)||[];
    const linked=new Map(loans.map(l=>[l.id,[]])),unlinked=[];
    for(const entry of completions){
      if(linked.has(entry.loan_id))linked.get(entry.loan_id).push(entry);
      else if(entry.date>=start&&entry.date<=end)unlinked.push({person:'',assigned:null,completed:entry.date});
    }
    for(const l of loans.sort((a,b)=>cmp(a.assigned,b.assigned))){
      const finished=linked.get(l.id).sort((a,b)=>cmp(a.date,b.date));
      let cycle=l.assigned;
      for(const e of finished){const assigned=e.assigned||cycle;if(assigned<=end&&e.date>=start)allocations.push({person:publisherName(l.publisher_id),assigned,completed:e.date<=end?e.date:null});cycle=e.date;}
      cycle=l.cycle_start||cycle;
      const completedReturn=typeof l.return_completed==='boolean'?l.return_completed:
        typeof l.return_completion_id!=='undefined'?!!(l.returned&&finished.some(e=>e.id===l.return_completion_id)):
        !!(finished.length&&l.returned===finished[finished.length-1].date);
      if((!l.returned||l.returned>=start)&&cycle<=end&&!completedReturn)allocations.push({person:publisherName(l.publisher_id),assigned:cycle,completed:null});
    }
    for(const entry of unlinked)allocations.push(entry);
    allocations.sort((a,b)=>cmp(a.assigned||a.completed,b.assigned||b.completed));
    const previous=completions.flatMap(e=>[e.date,e.previous_completed]).concat(c.last_completed).filter(d=>d&&d<start).sort().pop();
    for(let i=0;i<Math.max(1,Math.ceil(allocations.length/4));i++)rows.push({number:c.number+(i?(I18n.language()==='en'?' cont.':' forts.'):''),previous,allocations:allocations.slice(i*4,i*4+4)});
  }
  return rows;
}
function s13Appendix(mode='service'){
  const [start,end]=Workspace.periodBounds(mode),rows=allocationRows(start,end);
  return mode==='service'?s13OriginalPages(rows):s13PeriodPages(rows,mode,start,end);
}
function reports(){return Workspace.reports();}
function addressFilterTabs(categories=null){
 const primary=['Mangler på kort','IB'];
 const extra=['Inden for kortgrænse','På kort','Se bort fra','Markerede adresser'];
 const button=name=>`<button type="button" data-action="address-tab" data-tab="${name}" aria-pressed="${addressTab===name}">${ui(name)}${categories&&categories[name]?' · '+categories[name].length:''}</button>`;
 const selectedExtra=extra.includes(addressTab)?' · '+ui(addressTab):'';
 return `<div class="addressFilterLayout"><div class="pageFilterButtons addressFilterTabs">${primary.map(button).join('')}<button type="button" id="addressMoreButton" data-action="toggle-address-filters" aria-expanded="${addressFiltersExpanded}" aria-controls="addressExtraFilters"><span>${ui('… Mere')}${selectedExtra}</span><span aria-hidden="true" class="filterChevron">⌄</span></button><div id="addressExtraFilters" class="addressExtraFilters${addressFiltersExpanded?' is-open':''}">${extra.map(button).join('')}</div></div></div>`;
}
function addressList(){if(addressTab==='Genprint')addressTab='Mangler på kort';
 if(addressTab==='IB')return addressFilterTabs();
 const missing=[],within=[],ignored=[],assigned=[],marked=[];
 const classifications=new Map(),ignoredByAddress=new Map(),ignoredById=new Map(),postcodes=new Set();
 for(const entry of state.ignored||[]){
  if(!ignoredByAddress.has(entry.address_id))ignoredByAddress.set(entry.address_id,entry.id);
  if(!ignoredById.has(entry.id))ignoredById.set(entry.id,entry);
 }
 for(const address of GeoUI.addresses()){
  const tracking=GeoUI.addressTracking(address.id);
  if(tracking)marked.push(address);
  if(address.retired&&!tracking)continue;
  if(address.postcode)postcodes.add(address.postcode);
  const info=GeoUI.data.status?.[address.id]||{};
  const row={owner:info.card_id?info:null,ignored:info.ignored_id||ignoredByAddress.get(address.id),within:info.within||[]};
  classifications.set(address.id,row);
  if(address.retired)continue;
  if(row.owner)assigned.push(address);
  if(row.ignored)ignored.push(address);
  if(!row.owner&&!row.ignored){
   missing.push(address);
   if(row.within.length)within.push(address);
  }
 }
 const categories={'Mangler på kort':missing,'Inden for kortgrænse':within,'På kort':assigned,'Se bort fra':ignored,'Markerede adresser':marked};
 if(addressPostcode&&!postcodes.has(addressPostcode))addressPostcode='';
 const terms=query.trim().toLocaleLowerCase('da-DK').split(/\s+/).filter(Boolean);
 const filtered=(categories[addressTab]||missing).filter(address=>{
  if(addressPostcode&&address.postcode!==addressPostcode)return false;
  const text=[address.road,address.number,address.postcode,address.floor,address.door,address.type,I18n.text(address.type)].join(' ').toLocaleLowerCase('da-DK');
  return terms.every(term=>text.includes(term));
 }).sort((a,b)=>cmp(a.road,b.road)||cmp(a.number,b.number)||cmp(a.postcode,b.postcode)||cmp(a.floor,b.floor)||cmp(a.door,b.door));
 const pages=Math.max(1,Math.ceil(filtered.length/100));addressPage=Math.min(addressPage,pages-1);
 return `${addressFilterTabs(categories)}${addressTab==='IB'?'':`<div class="toolbar pageFilterToolbar"><input id="search" value="${esc(query)}" ${I18n.attribute('placeholder','Søg vej, husnummer eller adressetype')} ${I18n.attribute('aria','Søg adresser')}><select id="addressPostcode" ${I18n.attribute('aria','Postnummer')}><option value="" data-ui="Alle postnumre">${esc(I18n.text("Alle postnumre"))}</option>${[...postcodes].sort(cmp).map(p=>`<option value="${esc(p)}" ${addressPostcode===p?'selected':''}>${esc(p)}</option>`).join('')}</select><button data-geo="data">${ui("Hent adresser")}</button>${query||addressPostcode||addressTab==='Se bort fra'?`<button type="button" data-action="reset-address-filters">${ui('Nulstil filtre')}</button>`:''}</div><section class="panel"><h2>${ui(addressTab)}</h2><p class="hint">${addressTab==='Inden for kortgrænse'?ui('Adresser inden for en gemt distriktsgrænse, som endnu ikke er valgt til et kort.'):addressTab==='Mangler på kort'?ui('Hentede adresser, der endnu ikke er på et distriktskort.'):addressTab==='Se bort fra'?ui('Adresser, der springes over, fx transformerstationer.'):addressTab==='Markerede adresser'?ui('Adresser under opbygning eller markeret som Andet.'):ui('Adresser, der allerede er tilknyttet et distriktskort.')}</p><div class="tablewrap"><table><thead><tr><th>${ui("Adresse")}</th><th>${ui("Type / besøg")}</th><th>${ui("Kort / grænse")}</th><th></th></tr></thead><tbody>${filtered.slice(addressPage*100,(addressPage+1)*100).map(a=>{const s=classifications.get(a.id),i=ignoredById.get(s.ignored);return `<tr><td>${esc(a.road)} <b>${esc(a.number)}</b>${a.floor||a.door?'<small>'+esc([a.floor,a.door].filter(Boolean).join(' '))+'</small>':''}<small>${esc(a.postcode)}</small>${i?'<small>'+esc(i.reason)+' · '+fmt(i.date?.slice(0,10))+'</small>':''}</td><td>${ui(a.type)}<small>${ui('{count} besøg',{count:a.count})}</small>${GeoUI.addressTrackingBadge(a.id)}</td><td>${s.owner?s.owner.reserved?ui('Reserveret til kort {number}',{number:s.owner.card_number}):`<button data-action="detail" data-id="${s.owner.card_id}">${ui('Kort')} ${esc(s.owner.card_number)}</button>`:s.within.map(c=>`<span class="badge">${ui('Grænse for kort {number}',{number:c.card_number})}</span>`).join(' ')||'—'}</td><td><div class="addressActions">${s.ignored?`<button data-action="delete" data-module="ignored" data-id="${s.ignored}">${ui("Ophæv Se bort fra")}</button>`:s.owner?'':`<button data-geo="assign-address" data-id="${esc(a.id)}">${ui("Tilføj til kort")}</button><button data-geo="ignore" data-id="${esc(a.id)}">${ui("Se bort fra")}</button>`}${GeoUI.addressTrackingButton(a.id)}<button data-geo="type" data-id="${esc(a.id)}">${ui("Rediger type")}</button><button data-geo="show-address" data-id="${esc(a.id)}">${ui("Vis på kort")}</button></div></td></tr>`;}).join('')||`<tr><td colspan="4">${ui("Ingen adresser i denne liste.")}</td></tr>`}</tbody></table></div><div class="between"><small>${ui('{count} adresser · side {page} / {pages}',{count:filtered.length,page:addressPage+1,pages})}</small><div class="actions"><button data-action="address-page" data-page="${addressPage-1}" ${addressPage===0?'disabled':''}>${ui("Forrige")}</button><button data-action="address-page" data-page="${addressPage+1}" ${addressPage===pages-1?'disabled':''}>${ui("Næste")}</button></div></div></section>`}`;
}
function ibDateOrder(i){const text=String(i.date_text||i.date||'').trim(),exact=/^\d{4}-\d{2}-\d{2}$/.test(text),month=/^\d{4}-\d{2}$/.test(text),year=/^\d{4}$/.test(text);return exact?{known:true,key:text,precision:3}:month?{known:true,key:text+'-01',precision:2}:year?{known:true,key:text+'-01-01',precision:1}:{known:false,key:text,precision:0};}
function ibOverviewRows(){const rows=state.ib.slice(),byAddress=(a,b)=>cmp(a.road,b.road)||cmp(a.number,b.number)||cmp(card(a.card_id)?.number,card(b.card_id)?.number),byKnown=(a,b,direction)=>{const x=ibDateOrder(a),y=ibDateOrder(b);if(x.known!==y.known)return x.known?-1:1;if(x.known&&x.key!==y.key)return cmp(x.key,y.key)*direction;return byAddress(a,b);};return rows.sort((a,b)=>ibSort==='newest'?byKnown(a,b,-1):ibSort==='address'?byAddress(a,b):ibSort==='card'?cmp(card(a.card_id)?.number,card(b.card_id)?.number)||byAddress(a,b):byKnown(a,b,1));}
function addressesPage(){const rows=ibOverviewRows().filter(item=>!ibOnlyUnlinked||!item.address_id);return addressList()+(addressTab==='IB'?`<section class="panel"><div class="between"><h2>${ui("IB-overblik")}</h2><div class="actions"><button data-action="print-ib-overview" ${rows.length?'':'disabled'}>${ui("Udskriv samlet IB-liste / PDF")}</button>${typeof IBUI!=='undefined'?IBUI.globalButton():''}<button class="primary" data-action="ib">${ui("Tilføj IB")}</button></div></div>${!state.profile||ProfilesUI.has('settings.manage')?`<form id="ibMatchSettings" class="settingsSection"><h3>${ui('Automatiske IB-adresseforslag')}</h3><div class="settingsField"><label for="ibAutoMatchThreshold">${ui('Matchgrænse for automatisk IB-godkendelse (%)')}</label><input id="ibAutoMatchThreshold" name="ib_auto_match_threshold" type="number" min="80" max="99" step="1" required value="${esc(state.settings?.ib_auto_match_threshold??95)}"><p class="hint">${ui('Entydige match på eller over grænsen vælges automatisk. Øvrige forslag skal kontrolleres manuelt. Procenten angiver lighed mellem vejnavne, ikke sandsynligheden for en korrekt adresse.')}</p></div><button>${ui('Gem indstillinger')}</button></form>`:''}<p class="hint">${ui("Datoen er registreringsdatoen. Ændringer kræver kun genprint af bagsiden. Antallet af besøg på forsiden ændres ikke.")} ${ui("Præcise datoer sorteres kronologisk. Måned/år og år bevares som tekst; anden fri datotekst placeres efter de kendte datoer.")}</p><div class="toolbar pageFilterToolbar"><label>${ui("Sortér")} <select id="ibSort"><option value="oldest" ${ibSort==='oldest'?'selected':''}>${ui("Ældste kendte først")}</option><option value="newest" ${ibSort==='newest'?'selected':''}>${ui("Nyeste kendte først")}</option><option value="address" ${ibSort==='address'?'selected':''}>${ui("Adresse")}</option><option value="card" ${ibSort==='card'?'selected':''}>${ui("Kortnummer")}</option></select></label><label class="check"><input type="checkbox" id="ibOnlyUnlinked" ${ibOnlyUnlinked?'checked':''}> ${ui("Vis kun manuelle IB-linjer uden DAR-tilknytning")}</label>${ibOnlyUnlinked||ibSort!=='oldest'?`<button type="button" data-action="reset-ib-filters">${ui('Nulstil filtre')}</button>`:''}</div><div class="tablewrap"><table><tr><th>${ui("Kort")}</th><th>${ui("Vej, nr.")}</th><th>${ui("Dato eller datotekst")}</th><th></th></tr>${rows.map(i=>`<tr><td>${esc(card(i.card_id)?.number)}</td><td>${esc(i.road)} ${esc(i.number)}${i.missing_fields?.includes('postcode')?'<small class="badge warning">'+ui('Postnummer mangler')+'</small>':''}</td><td>${(i.date_text?esc(i.date_text):fmt(i.date))}</td><td><button data-action="ib" data-id="${i.id}">${ui("Rediger")}</button> <button class="danger" data-action="delete" data-module="ib" data-id="${i.id}">${ui("Slet")}</button></td></tr>`).join('')||`<tr><td colspan="4">${ui("Ingen IB registreret.")}</td></tr>`}</table></div></section>`:'');}
function legacyMapSetup(){if(!mapCard&&state.cards.length)mapCard=state.cards[0].id;return `<section class="panel"><h2>${ui("Lokalt kortbillede og distriktsgrænser")}</h2><p class="hint">${ui("Vælg et PNG- eller JPEG-kort fra din Mac. Billedet og de tegnede grænser lagres kun lokalt. Klik hjørnerne rundt om det valgte distrikt, og gem grænsen. Kortnumre uden grænse kan stadig bruges til udlån.")}</p><div class="toolbar"><label>${ui('Lokalt kortbillede')} <input id="mapFile" type="file" accept="image/png,image/jpeg"></label><select id="mapCard" ${I18n.attribute('aria','Kort til grænse')}>${state.cards.slice().sort((a,b)=>cmp(a.number,b.number)).map(c=>`<option value="${c.id}" ${mapCard===c.id?'selected':''}>${esc(I18n.text('Kort'))} ${esc(c.number)} · ${esc(areaName(c.area_id))}${c.internal_name?' · '+esc(c.internal_name):''}</option>`).join('')}</select><button data-action="draw" ${!mapImage||!state.cards.length?'disabled':''}>${ui("Tegn grænse")}</button><button data-action="save-outline" ${!editMap||mapDraft.length<3?'disabled':''}>${ui("Gem grænse")}</button><button data-action="undo-point" ${!mapDraft.length?'disabled':''}>${ui("Fortryd punkt")}</button>${editMap?`<button data-action="cancel-outline">${ui('Annuller tegning')}</button>`:''}</div>${mapSvg(new Set(),state.cards,editMap?mapDraft:null,true)}<p class="hint">${editMap?ui('Tegner kort {number} · {count} punkter.',{number:card(mapCard)?.number,count:mapDraft.length}):''} ${ui('Udskiftning af baggrundsbilledet fjerner de gamle grænser, så de ikke vises på et forkert kort.')}</p></section>`;}
// Compare actual rendered control values, not DOM defaultValue (buttons and
// controls initialized by the browser need not have a matching default).
const SettingsViewDrafts={
 baselines:new WeakMap(),
 signature(form){
  return JSON.stringify([...form.querySelectorAll('input,select,textarea')]
   .filter(field=>!['button','submit','reset','image','hidden'].includes(field.type))
   .map(field=>[field.name||field.id,field.type,
    field.type==='checkbox'||field.type==='radio'?field.checked:
    field.type==='select-multiple'?[...field.selectedOptions].map(o=>o.value):field.value]));
 },
 capture(root){
  for(const form of root.querySelectorAll('#app form'))if(!this.baselines.has(form))this.baselines.set(form,this.signature(form));
 },
 dirty(root){
  return [...root.querySelectorAll('#app form')].some(form=>
   form.dataset.saving==='yes'||form.dataset.busy==='yes'||(this.baselines.has(form)&&this.baselines.get(form)!==this.signature(form))||
   (form.id==='settingsForm'&&form.dataset.folderTouched==='yes'&&!state.settings.folder_minimum_configured));
 },
 canLeave(){
  if(page!=='Indstillinger'||!this.dirty(document))return true;
  if(PendingSaves.count){toast(I18n.text('Vent på, at indstillingerne er gemt.'));return false;}
  return window.confirm(I18n.text('Forlad indstillingerne uden at gemme ændringerne?'));
 }
};
const PortalProbeDisplay={
 deadlines:new WeakMap(), timers:new WeakMap(),
 ttl:300000,
 clock(){const wall=Date.now();return {wall,mono:globalThis.performance?.now?.()??wall};},
 remaining(deadline){
  if(!deadline)return 0;
  const now=this.clock();
  return Math.max(0,Math.min(deadline.wall-now.wall,deadline.mono-now.mono));
 },
 remember(setup,began){
  const ttl=setup?.last_probe_remaining_ms;
  if(Number.isInteger(ttl)&&ttl>0&&ttl<=this.ttl)
   this.deadlines.set(setup,{wall:began.wall+ttl,mono:began.mono+ttl});
 },
 label(setup){
  const states={verified:'Seneste test: Portal svarede Desktop sikkert.',
   fixture_quarantined:'Seneste test nåede Portal. Synkronisering er stadig slået fra.',
   unreachable:'Midlertidigt offline ved seneste test. Portal svarede ikke.',
   unverified:'Forbindelsen kunne ikke bekræftes ved seneste test.'};
  if(!Object.hasOwn(states,setup.last_probe))return '';
  return this.remaining(this.deadlines.get(setup))>0?states[setup.last_probe]:'Forbindelsestjekket er udløbet. Test igen.';
 },
 cancel(output){
  const timer=this.timers.get(output);
  if(timer!==undefined)clearTimeout(timer);
  this.timers.delete(output);
 },
 mount(output,deadline){
  if(!output||!deadline)return;
  this.cancel(output);
  const expire=()=>{
   this.timers.delete(output);
   if(output.isConnected)output.textContent=I18n.text('Forbindelsestjekket er udløbet. Test igen.');
  };
  const time=this.remaining(deadline);
  if(time<=0)expire();
  else this.timers.set(output,setTimeout(expire,Math.ceil(time)));
 }
};
function portalPlanSuggestions(cards,limit=state.settings.portal_suggestion_limit??3){
 const selectable=new Set(cards.map(c=>c.id));
 return dailySuggestionPlan(limit).portal.filter(c=>selectable.has(c.id));
}
function portalPlanCards(setup){
 const planned=new Set(setup.planned_portal_cards);
 return state.cards.filter(card=>!planned.has(card.id)&&!card.haos_paper_blocked&&!card.planned&&
   !card.archived&&!card.in_folder&&!card.haos_portal_hold&&!loanFor(card.id));
}
function portalPlanCardAllowed(c){
 const setup=state.settings?.portal_setup;
 return !!state.profile&&!state.profile.desk_only&&typeof ProfilesUI!=='undefined'&&
   ProfilesUI.canRoute('post','/api/portal/card-plan')&&setup?.state==='setup'&&
   Array.isArray(setup.planned_portal_cards)&&portalPlanCards(setup).some(card=>card.id===c.id);
}
function portalPlanCardButton(c){
 return portalPlanCardAllowed(c)?`<button type="button" data-action="portal-plan-card" data-id="${esc(c.id)}">${ui('Læg klar på Portal')}</button>`:'';
}
function dailyPortalSuggestions(cards){
 const visible=cards.filter(portalPlanCardAllowed);
 if(!visible.length)return '';
 const remaining=20-state.settings.portal_setup.planned_portal_cards.length;
 return `<section class="panel" data-portal-card-plan data-daily-portal-suggestions aria-labelledby="daily-portal-suggestions-title">
 <h2 id="daily-portal-suggestions-title">${ui('Forslag til Portal')}</h2>
 <p class="hint">${ui('Forslagene er andre kort end dem til papirmappen. Klargøring gemmer kun kortet i Desktop, indtil du gør det ledigt i Portal.')}</p>
 <ul>${visible.map(c=>`<li><b>${esc(c.number)}</b> · ${esc(c.name||c.kind)} ${portalPlanCardButton(c)}</li>`).join('')}</ul>
 ${visible.length>1?`<button type="button" data-action="portal-plan-all"${remaining<visible.length?' disabled':''}>${ui('Læg alle forslag klar til Portal')}</button>
 ${remaining<visible.length?`<p class="hint">${ui('Der er ikke plads til alle forslag. Fjern først kort fra klargøring.')}</p>`:''}`:''}
 <p class="hint" role="status" data-portal-plan-status></p></section>`;
}
function territoryPortalTools(){
 const setup=state.settings?.portal_setup;
 const plan=setup?.state==='setup'&&typeof ProfilesUI!=='undefined'&&ProfilesUI.canRoute('post','/api/portal/card-plan')
  ?portalCardPlan(setup):'';
 const receipts=portalCardDeliverySettings(state.cards,state.portal_card_delivery);
 return plan||receipts?`<details class="panel territoryPortalTools"><summary>${ui('Digitale kort · klargøring og kvitteringer')}</summary>${plan}${receipts}</details>`:'';
}
function portalCardPlan(setup,selectedCard=null){
 if(!Array.isArray(setup.planned_portal_cards))return '';
 const planned=new Set(setup.planned_portal_cards);
 const all=(state.cards||[]);
 const cards=portalPlanCards(setup);
 const suggested=portalPlanSuggestions(cards), suggestedIds=new Set(suggested.map(c=>c.id));
 const option=card=>`<option value="${esc(card.id)}"${card.id===selectedCard?' selected':''}>${esc(card.number)} · ${esc(card.name||'')}</option>`;
 const queue=[...planned].filter(id=>!all.find(c=>c.id===id)?.haos_paper_blocked).map(id=>{
  const card=all.find(c=>c.id===id);
  const title=card?[card.number,card.name].filter(Boolean).join(' · '):I18n.text('Kortet vises ikke længere.');
  return `<li>${esc(title)} <button type="button" data-portal-unplan="${esc(id)}">${ui('Fjern fra klargøring')}</button></li>`;
 });
 return `<section class="settingsSection" data-portal-card-plan${selectedCard?' data-portal-plan-dialog':''}>
 <h3>${ui('Klargøring til Ledige i Portal')}</h3>
 <p class="hint">${ui('Valgene gemmes kun i Desktop. Kortene bliver ikke synlige i Portal eller spærret for papirudlån endnu.')}</p>
 ${!selectedCard&&queue.length?`<ul>${queue.join('')}</ul>`:''}
 ${cards.length?`<form id="portalCardPlanForm"><label>${ui('Distriktskort')} <select name="card_id" required><option value="">${ui('Vælg kort')}</option>
 ${suggested.length?`<optgroup label="${esc(I18n.text('Forslag til Portal'))}">${suggested.map(option).join('')}</optgroup>`:''}
 ${cards.filter(card=>!suggestedIds.has(card.id)).map(option).join('')}</select></label>
 <button type="submit">${ui('Læg klar på Portal')}</button></form>`:''}
 <p class="hint" role="status" data-portal-plan-status></p>
 ${selectedCard?'':portalSharedGroupForm(setup,all.filter(card=>planned.has(card.id)&&!card.haos_paper_blocked))}
 ${selectedCard?'':portalCatalogFollowupForm(setup,all.filter(card=>planned.has(card.id)&&!card.haos_paper_blocked))}
 ${selectedCard?'':portalCatalogSetupReviewForm(setup,all.filter(card=>planned.has(card.id)&&!card.haos_paper_blocked))}
 </section>`;
}
function portalSharedGroupForm(setup,cards){
 if(setup.can_issue_beta_card!==true||!cards.length)return '';
 const people=(state.publishers||[]).filter(person=>person.group);
 if(people.length<2)return '';
 const select=(name,label)=>`<label>${ui(label)} <select name="${name}" required><option value="">${ui('Vælg en person')}</option>
   ${people.map(person=>`<option value="${esc(person.id)}">${esc(person.group)} · ${esc(person.name)}</option>`).join('')}</select></label>`;
 return `<form id="portalSharedGroupForm" class="settingsField">
  <h3>${ui('Gør et kort ledigt for en gruppe i Portal')}</h3>
  <p class="hint">${ui('Vælg to godkendte brugere fra samme gruppe. Når du bekræfter, skal papirkortet tages ud af omløb.')}</p>
  <label>${ui('Klargjort distriktskort')} <select name="card_id" required><option value="">${ui('Vælg kort')}</option>
   ${cards.map(card=>`<option value="${esc(card.id)}">${esc(card.number)} · ${esc(card.name||'')}</option>`).join('')}</select></label>
  ${select('publisher_id','Første godkendte bruger')}
  ${select('second_publisher_id','Anden godkendte bruger')}
  <button type="submit">${ui('Kontrollér gruppe og kort')}</button>
  <p class="hint" role="status" data-portal-card-result></p>
 </form>`;
}
function portalCatalogFollowupForm(setup,cards){
 if(setup.can_issue_catalog_followup!==true||!cards.length)return '';
 const people=(state.publishers||[]).filter(person=>person.group);
 if(!people.length)return '';
 return `<form id="portalCatalogFollowupForm" class="settingsField">
  <h3>${ui('Gør endnu et kort ledigt for samme gruppe')}</h3>
  <label>${ui('Klargjort distriktskort')} <select name="card_id" required><option value="">${ui('Vælg kort')}</option>
   ${cards.map(card=>`<option value="${esc(card.id)}">${esc(card.number)} · ${esc(card.name||'')}</option>`).join('')}</select></label>
  <label>${ui('Forkynder til Portal')} <select name="publisher_id" required><option value="">${ui('Vælg en person')}</option>
   ${people.map(person=>`<option value="${esc(person.id)}">${esc(person.group)} · ${esc(person.name)}</option>`).join('')}</select></label>
  <button type="submit">${ui('Kontrollér gruppe og kort')}</button>
  <p class="hint" role="status" data-portal-card-result></p>
 </form>`;
}
function portalCatalogSetupReviewForm(setup,cards){
 if(setup.can_review_catalog_setup!==true||!cards.length)return '';
 const people=(state.publishers||[]).filter(person=>person.group);
 if(!people.length)return '';
 return `<form id="portalCatalogSetupReviewForm" class="settingsField">
  <h3>${ui('Gennemgå opsætning for flere kort i Portal')}</h3>
  <p class="hint">${ui('Viser det valgte kort, gruppen og Portals offentlige nøglefingeraftryk. Intet godkendes eller udgives.')}</p>
  <label>${ui('Klargjort distriktskort')} <select name="card_id" required><option value="">${ui('Vælg kort')}</option>
   ${cards.map(card=>`<option value="${esc(card.id)}">${esc(card.number)} · ${esc(card.name||'')}</option>`).join('')}</select></label>
  <label>${ui('Forkynder til Portal')} <select name="publisher_id" required><option value="">${ui('Vælg en person')}</option>
   ${people.map(person=>`<option value="${esc(person.id)}">${esc(person.group)} · ${esc(person.name)}</option>`).join('')}</select></label>
  <label>${ui('Anden forkynder til gruppegennemgang')} <select name="second_publisher_id"><option value="">${ui('Vælg en person')}</option>
   ${people.map(person=>`<option value="${esc(person.id)}">${esc(person.group)} · ${esc(person.name)}</option>`).join('')}</select></label>
  <button type="submit">${ui('Vis gennemgang')}</button>
  <button type="submit" data-owned-catalog-group-review>${ui('Gennemgå gruppen uden at udgive')}</button>
  <button type="submit" data-owned-catalog-group-issue>${ui('Kontrollér fælles kort til udgivelse')}</button>
  <button type="submit" data-owned-catalog-issue>${ui('Kontrollér det gennemgåede kort til udgivelse')}</button>
  <p class="hint" role="status" data-portal-card-result></p>
 </form>`;
}
async function savePortalCardPlan(button, card_id, planned){
 const panel=button.closest('[data-portal-card-plan]'), output=panel?.querySelector('[data-portal-plan-status]');
 if(!output||button.disabled||!card_id)return;
 button.disabled=true;
 try{
  await api('/api/portal/card-plan',Array.isArray(card_id)?{card_ids:card_id,planned}:{card_id,planned});
  if(button.isConnected){
   if(panel.hasAttribute('data-portal-plan-dialog')){closeDialog();await refresh();}
   else await refresh({guard:()=>button.isConnected});
  }
 }catch(error){if(output.isConnected)output.textContent=error.message;}
 finally{button.disabled=false;}
}
document.addEventListener('submit',event=>{
 const form=event.target;
 if(form.id!=='portalCardPlanForm')return;
 event.preventDefault();
 if(form.reportValidity())void savePortalCardPlan(form.querySelector('button'),form.elements.card_id.value,true);
});
document.addEventListener('click',event=>{
 const button=event.target.closest('[data-portal-unplan]');
 if(button)void savePortalCardPlan(button,button.dataset.portalUnplan,false);
});
document.addEventListener('submit',async event=>{
 const form=event.target;
 const shared=form.id==='portalSharedGroupForm';
 const catalog=form.id==='portalCatalogFollowupForm';
 const owned=form.id==='portalCatalogSetupReviewForm'&&event.submitter?.hasAttribute('data-owned-catalog-issue');
 const groupReview=form.id==='portalCatalogSetupReviewForm'&&event.submitter?.hasAttribute('data-owned-catalog-group-review');
 const groupIssue=form.id==='portalCatalogSetupReviewForm'&&event.submitter?.hasAttribute('data-owned-catalog-group-issue');
 const review=form.id==='portalCatalogSetupReviewForm'&&!owned&&!groupReview&&!groupIssue;
 if(!shared&&!catalog&&!review&&!owned&&!groupReview&&!groupIssue)return;
 event.preventDefault();
 const output=form.querySelector('[data-portal-card-result]'),button=event.submitter||form.querySelector('button');
 const buttons=Array.from(form.querySelectorAll('button[type=submit]'));
 if(button.disabled||!form.reportValidity())return;
 buttons.forEach(item=>item.disabled=true);
 try{
  const card=form.elements.card_id.value, person=form.elements.publisher_id.value;
  if(review)output.textContent='';
  const second=shared||groupReview||groupIssue?form.elements.second_publisher_id.value:null;
  if((shared||groupReview||groupIssue)&&(!second||second===person)){output.textContent=I18n.text('Vælg to forskellige brugere fra samme gruppe.');return;}
  const preview=await(await api('/api/portal/card-preview',{card_id:card,publisher_id:person,
     ...(shared?{second_publisher_id:second}:catalog?{catalog_followup:true}:review?{catalog_review:true,prepare_local_review:true}:groupReview?{catalog_shared_group_review:true,second_publisher_id:second}:groupIssue?{catalog_shared_reviewed_issue:true,second_publisher_id:second}:owned?{catalog_owned_reviewed_issue:true}:{})})).json();
  if(!form.isConnected||form.elements.card_id.value!==card||form.elements.publisher_id.value!==person||
     ((shared||groupReview||groupIssue)&&form.elements.second_publisher_id.value!==second))return;
  if(groupReview){
   if(preview.status!=='shared_group_review_only'||Object.hasOwn(preview,'confirmation')||
      !Array.isArray(preview.members)||preview.members.length!==2||typeof preview.shared_review_confirmation!=='string')
     throw new Error(I18n.text('Portal kunne ikke bekræfte kortet.'));
   const description=[preview.card,preview.group,...preview.members,preview.portal_admin_fingerprint].join(' · ');
   output.textContent=description;
   if(!window.confirm(description+'\n'+I18n.text('Gem kun den lokale gennemgang? Kortet udgives ikke.')))return;
   const recorded=await(await api('/api/portal/card-preview',{
    confirm_shared_group_review:preview.shared_review_confirmation,acknowledge_review_only:true})).json();
   if(form.isConnected&&recorded.status==='paired_shared_group_review_recorded')
    output.textContent=description+' · '+I18n.text('Gennemgangen er bekræftet i Desktop og Portal. Kortet er ikke udgivet.');
   else if(form.isConnected&&recorded.status==='desktop_shared_group_review_recorded')
    output.textContent=description+' · '+I18n.text('Lokal gennemgang gemt i Desktop. Kortet er ikke udgivet.');
   return;
  }
  if(review){
   if(preview.status!=='review_only'||Object.hasOwn(preview,'confirmation')||
      ![preview.card,preview.group,preview.publisher].every(value=>typeof value==='string'&&value)||
      typeof preview.portal_admin_fingerprint!=='string'||!/^[a-f0-9]{64}$/.test(preview.portal_admin_fingerprint))
    throw new Error(I18n.text('Portal kunne ikke bekræfte kortet.'));
   const scope=[preview.card,preview.publisher,preview.group,preview.portal_admin_fingerprint].join(' · ');
   output.textContent=scope;
   if(typeof preview.review_confirmation!=='string'||!preview.review_confirmation||
      !window.confirm(scope+'\n'+I18n.text('Gem kun den lokale gennemgang? Kortet udgives ikke.')))return;
   const recorded=await(await api('/api/portal/card-preview',{
    confirm_catalog_review:preview.review_confirmation,acknowledge_review_only:true})).json();
   if(form.isConnected&&recorded.status==='paired_review_recorded')
    output.textContent=scope+' · '+I18n.text('Gennemgangen er bekræftet i Desktop og Portal. Kortet er ikke udgivet.');
   else if(form.isConnected&&recorded.status==='desktop_review_recorded')
    output.textContent=scope+' · '+I18n.text('Lokal gennemgang gemt i Desktop. Kortet er ikke udgivet.');
   return;
  }
  const destination=shared||catalog||owned||groupIssue?preview.group:preview.publisher;
  if(typeof destination!=='string'||!destination)return;
  if(!window.confirm(preview.card+' · '+destination+'\n'+I18n.text('Bekræft, at papirkortet er taget ud af omløb.')))return;
  const result=await(await api('/api/portal/card-issue',{confirmation:preview.confirmation,paper_removed:true})).json();
  if(!form.isConnected)return;
  output.textContent=I18n.text(({received:(shared||catalog||owned||groupIssue)?'Portal har bekræftet kortet for gruppen.':'Portal har kvitteret for kortet.',
   receipt_unknown:'Kvitteringen mangler. Kortet er fortsat spærret for papirudlån.',
   not_sent:'Kortet blev ikke sendt.'})[result.status]||'Portal kunne ikke bekræfte kortet.');
  if(result.status!=='not_sent'){form.elements.card_id.disabled=true;return;}
 }catch(error){if(form.isConnected)output.textContent=error.message;}
 finally{buttons.forEach(item=>item.disabled=false);}
});
function portalPublisherPreview(setup,{inPortalAdmin=false}={}){
 if(setup.can_preview_publisher!==true)return '';
 const people=(state.publishers||[]).filter(person=>person.group);
 if(!people.length)return `<p class="hint">${ui('Tilføj en forkynder i en tjenestegruppe først.')}</p>`;
 return `<form id="portalPublisherPreviewForm" class="portalInvite">
  <div class="portalInviteIntro">
   <div><p class="portalInviteLabel">${ui('LTM Portal')} <span>Beta</span></p>
    <h3>${ui('Invitationer')}</h3>
    <p class="hint">${ui('Send startlink og engangskode i én mail.')}</p>
   </div>
   <div class="portalInviteMark" aria-hidden="true">✉</div>
  </div>
  <div class="portalInviteStep">
   <span class="portalInviteNumber" aria-hidden="true">1</span>
   <div class="portalInviteStepBody">
    <label for="portalPublisher">${ui('Forkynder til Portal')}</label>
    <select id="portalPublisher" name="publisher_id" required><option value="">${ui('Vælg en person')}</option>
      ${people.map(person=>`<option value="${esc(person.id)}">${esc(person.name)} · ${esc(person.group)}</option>`).join('')}
    </select>
    <button type="submit" aria-describedby="portalInviteNextHint">${ui('Næste')}</button>
    <p id="portalInviteNextHint" class="hint">${ui('Næste kontrollerer valget uden at sende en invitation.')}</p>
    <button type="submit" data-publisher-extra-device hidden>${ui('Send kode til en ekstra adgangsnøgle')}</button>
    <button type="submit" data-publisher-reset hidden>${ui('Nulstil Portal-adgang')}</button>
    <fieldset data-group-intent hidden>
     <legend>${ui('Gruppeflytning i Beta')}</legend>
     <p class="hint" data-group-intent-hint>${ui('Gem et flytteønske. Det ændrer ikke gruppen eller Portal-adgangen.')}</p>
     <label for="portalTransferTarget">${ui('Ny tjenestegruppe')}</label>
     <select id="portalTransferTarget" data-group-intent-target></select>
     <button type="button" data-group-intent-review>${ui('Kontrollér flytteønsket')}</button>
     <button type="button" data-group-intent-save hidden>${ui('Gem flytteønsket')}</button>
     <button type="button" data-group-intent-wake hidden>${ui('Bed Portal kontrollere det gemte flytteønske')}</button>
     <button type="button" data-group-intent-ib-fence hidden>${ui('Sæt nye kort- og IB-anmodninger på pause og kontrollér')}</button>
     <button type="button" data-group-intent-card-account hidden>${ui('Klargør første kortkonto uden at udlevere et kort')}</button>
     <button type="button" data-group-intent-card-fence hidden>${ui('Sæt nye kortanmodninger på pause')}</button>
     <p class="hint" data-group-intent-drain-hint hidden>${ui('Derefter kontrollerer Desktop kort og IB. Adgangen spærres ikke automatisk.')}</p>
     <button type="button" data-group-intent-drain hidden>${ui('Kontrollér alle åbne sager')}</button>
     <button type="button" data-group-intent-retire hidden>${ui('Spær den gamle Portal-adgang')}</button>
     <button type="button" data-group-intent-adopt hidden>${ui('Bekræft spærringen i Portal')}</button>
     <button type="button" data-group-intent-prepare hidden>${ui('Klargør den godkendte målgruppe')}</button>
     <div data-group-transfer-mail hidden>
      <p id="portalTransferTiming" class="hint">${ui('Send først, når modtageren er klar. Koden udløber efter ét minut. En ubrugt, udløbet kode kan erstattes, når du har kontrolleret modtageren igen.')}</p>
      <label for="portalTransferRecipient">${ui('Mailadresse til engangskoden')}</label>
      <input id="portalTransferRecipient" data-group-mail-address type="email" autocomplete="off" maxlength="254" list="portalTransferRecipients" aria-describedby="portalTransferTiming">
      <datalist id="portalTransferRecipients" data-group-mail-choices></datalist>
      <button type="button" data-group-mail-review>${ui('Kontrollér mailadresse')}</button>
      <button type="button" data-group-mail-send hidden>${ui('Send engangskode på mail')}</button>
     </div>
     <button type="button" data-group-intent-handoff hidden>${ui('Udsted engangskode via separat overdragelse')}</button>
     <button type="button" data-group-intent-key-offer hidden>${ui('Kontrollér ny adgangsnøgle efter registrering')}</button>
     <button type="button" data-group-intent-key-ack hidden>${ui('Bekræft nøglen og klargør målgruppen')}</button>
     <button type="button" data-group-intent-prospective hidden>${ui('Klargør kort- og grupperegistre')}</button>
     <button type="button" data-group-intent-disabled-target hidden>${ui('Klargør målgruppen uden at åbne adgang')}</button>
     <button type="button" data-group-intent-active-target-cards hidden>${ui('Åbn Portal-adgang i den godkendte målgruppe')}</button>
     <p role="status" data-group-intent-status></p>
    </fieldset>
   </div>
  </div>
  <div class="portalInviteStep">
   <span class="portalInviteNumber" aria-hidden="true">2</span>
   <div class="portalInviteStepBody">
    <strong>${ui('Mailinvitation')}</strong>
    <p class="hint" data-portal-mail-wait>${ui('Vælg en forkynder og gå videre for at se mulighederne.')}</p>
    <div data-publisher-mail hidden>
     <div data-invite-allowlist>
      <label for="portalInviteRecipient">${ui('Godkendt testmailadresse')}</label>
      <select id="portalInviteRecipient" name="recipient" aria-describedby="portalInviteMailHint"></select>
      <p class="hint" id="portalInviteMailHint">${ui('Den tidligere mailopsætning tillader kun godkendte testadresser.')}
       ${inPortalAdmin&&setup.can_manage_invite_mail===true?ui('Hvis du vil indtaste en anden adresse, skal du først overføre mailopsætningen til Desktop.'):ui('Bed Portaladministratoren om at flytte mailopsætningen til Desktop, hvis du skal kunne indtaste en anden adresse.')}
      </p>
      ${inPortalAdmin&&setup.can_manage_invite_mail===true?`<button type="button" data-invite-use-existing>${ui('Brug eksisterende mailopsætning')}</button>
      <p class="hint" role="status" data-invite-use-existing-status></p>`:''}
     </div>
     <div data-invite-manual-address hidden>
      <label for="portalInviteAddress">${ui('Modtagerens mailadresse')}</label>
      <input id="portalInviteAddress" name="review_recipient" type="email" aria-describedby="portalManualContactNote" maxlength="254" autocomplete="off" spellcheck="false">
      <p class="hint" id="portalManualContactNote" data-invite-contact-note></p>
     </div>
     <fieldset data-invite-style class="settingsField" hidden>
      <legend>${ui('Sprog og hilsen i mailen')}</legend>
      <label>${ui('Mailens sprog')} <select name="mail_language">
       <option value="da"${I18n.language()==='da'?' selected':''}>Dansk</option>
       <option value="en"${I18n.language()==='en'?' selected':''}>English</option>
      </select></label>
      <label>${ui('Hilsen')} <select name="mail_greeting">
       <option value="neutral">${ui('Kære bror eller søster')}</option>
       <option value="brother">${ui('Kære bror')}</option>
       <option value="sister">${ui('Kære søster')}</option>
      </select></label>
     </fieldset>
     <button class="primary" type="button" data-publisher-confirm data-send-invite-mail>${ui('Send invitation på mail')}</button>
    </div>
    <div data-portal-invite-manual hidden>
     <p class="hint">${ui('Overfør uden mail')}</p>
     <button type="button" data-publisher-confirm hidden>${ui('Gem valget lokalt')}</button>
    </div>
   </div>
  </div>
  <div class="portalInviteStep">
   <span class="portalInviteNumber" aria-hidden="true">3</span>
   <div class="portalInviteStepBody">
    <strong>${ui('Adgang og engangskode')}</strong>
    <p class="hint">${ui('Her kan du ændre Portal-adgangen. Ved lokal overførsel skal du selv dele koden og aktivere adgangen.')}</p>
    <div class="portalInviteCode" data-publisher-invite-code hidden>
     <button type="button" data-portal-code-toggle aria-expanded="false" aria-controls="portalInviteCodeValue">${ui('Vis engangskode')}</button>
     <code id="portalInviteCodeValue" tabindex="0" hidden></code>
    </div>
    <div class="portalInviteActions">
     <button type="button" data-publisher-access="enabled" hidden>${ui('Aktivér Portal-adgang')}</button>
     <button type="button" data-publisher-access="disabled" hidden>${ui('Træk adgang tilbage')}</button>
     <button type="button" data-publisher-withdrawal-check hidden>${ui('Kontrollér tilbagekaldelsen')}</button>
    </div>
   </div>
  </div>
  <div class="portalReviewGrid" data-portal-test-actions hidden>
  <section class="portalReviewPanel" data-portal-group-review aria-labelledby="portal-review-group" hidden>
  <h3 id="portal-review-group">${ui('Gruppeadministration')}</h3>
  ${(!state.profile||ProfilesUI.has('settings.manage'))?`<div class="settingsField" data-portal-group-cutoff>
   <label for="portalGroupCutoffMonths">${ui('Grænse for gamle papirkort i gruppen (måneder)')}</label>
   <input id="portalGroupCutoffMonths" type="number" min="1" max="24" step="1" value="4">
   <p class="hint">${ui('Grænsen regnes fra seneste cyklusstart. Send gruppen igen, efter du har gemt.')}</p>
   <button type="button" data-portal-group-cutoff-save>${ui('Gem gruppens grænse')}</button>
  </div>`:''}
  <div class="portalInviteActions">
  <button type="button" data-directory-publish="group.status.project" hidden>${ui('Send fiktiv gruppe til Portal')}</button>
  <button type="button" data-directory-publish="congregation.statistics.project" hidden>${ui('Send gennemgået fiktiv statistik')}</button>
  <button type="button" data-directory-proposal="fetch" hidden>${ui('Hent fiktivt forslag')}</button>
  <button type="button" data-directory-proposal="processed_in_desktop" hidden>${ui('Markér forslag som behandlet')}</button>
  <button type="button" data-directory-proposal="rejected_in_desktop" hidden>${ui('Afvis forslag')}</button>
  </div>
  <p class="portalInviteStatus" role="status" data-portal-group-output></p>
  </section>
  <section class="portalReviewPanel" data-portal-ib-review aria-labelledby="portal-review-ib" hidden>
  <h3 id="portal-review-ib">${ui('IB-indbakke')}</h3>
  <p class="hint">${ui('Viser kun fiktive anmodninger for den valgte forkynder.')}</p>
  <div class="portalInviteActions">
  <button type="button" data-fictional-ib="fetch" hidden>${ui('Hent fiktiv IB-sag')}</button>
  <button type="button" data-fictional-ib="approved" hidden>${ui('Godkend fiktiv IB-dato')}</button>
  <button type="button" data-fictional-ib="rejected" hidden>${ui('Afvis fiktiv IB-dato')}</button>
  </div>
  <p class="portalInviteStatus" role="status" data-portal-ib-output></p>
  </section>
  </div>
  <p class="portalInviteStatus" role="status" tabindex="-1" data-publisher-preview></p>
 </form>`;
}
const directoryReviews = new WeakMap(), fictionalIbReviews = new WeakMap(), portalReviewScope = new WeakMap();
const portalInviteCodes = new WeakMap(), portalInvitePermits = new WeakMap();
const portalGroupReviewEntry = new WeakMap();
function hidePortalPublisherAccess(form){
 delete form.dataset.portalAccessStage;
 directoryReviews.delete(form);fictionalIbReviews.delete(form);portalReviewScope.delete(form);
 form.querySelector('[data-portal-test-actions]').hidden=true;
 for(const panel of form.querySelectorAll('[data-portal-group-review],[data-portal-ib-review]'))panel.hidden=true;
 for(const status of form.querySelectorAll('[data-portal-group-output],[data-portal-ib-output]'))portalInviteStatus(status,'');
 for(const button of form.querySelectorAll('[data-publisher-access],[data-publisher-withdrawal-check],[data-directory-publish],[data-directory-proposal],[data-fictional-ib]')){
  button.hidden=true;
  button.disabled=false;
  delete button.dataset.publisherId;
 }
}
function offerPublisherWithdrawalCheck(form,publisherId){
 const button=form.querySelector('[data-publisher-withdrawal-check]');
 if(!button||form.elements.publisher_id.value!==publisherId)return;
 button.dataset.publisherId=publisherId;
 button.hidden=false;
}
document.addEventListener('click',async event=>{
 const button=event.target.closest('[data-publisher-withdrawal-check]');
 if(!button||button.hidden||button.disabled||!button.dataset.publisherId)return;
 const form=button.form,publisher=button.dataset.publisherId;
 const scope=portalReviewScope.get(form),select=form.elements.publisher_id;
 const live=()=>form.isConnected&&!button.hidden&&button.dataset.publisherId===publisher
  &&select.value===publisher&&portalReviewScope.get(form)===scope;
 if(!scope||!live())return;
 const output=form.querySelector('[data-publisher-preview]');
 button.disabled=true;
 portalInviteStatus(output,I18n.text('Kontrollerer tilbagekaldelsen…'));
 try{
  const result=await(await api('/api/portal/publisher-access',{publisher_id:publisher,check_withdrawal:true})).json();
  if(!live())return;
  const status=result?.status;
  const messages=new Map([
   ['withdrawal_witnessed','Tilbagekaldelsen er registreret, og Desktop og Portal har bekræftede dataversioner. Testen kontrollerer ikke gamle sessioner eller mail.'],
   ['withdrawal_not_recorded','Der er ikke registreret en tilbagekaldelse for det aktuelle valg.'],
   ['withdrawal_unconfirmed','Tilbagekaldelsen er registreret i Desktop, men kunne ikke bekræftes mod de aktuelle dataversioner.']
  ]);
  portalInviteStatus(output,I18n.text(messages.get(status)||'Tilbagekaldelsens status kunne ikke kontrolleres.'),
   status==='withdrawal_witnessed'?'ok':'problem');
 }catch(error){if(live())portalInviteStatus(output,error.message,'problem');}
 finally{if(live())button.disabled=false;}
});
document.addEventListener('click',async event=>{
 const button=event.target.closest('[data-publisher-access]');
 if(!button||button.hidden||button.disabled||!button.dataset.publisherId)return;
 const form=button.form, publisherId=button.dataset.publisherId;
 const select=form.elements.publisher_id, output=form.querySelector('[data-publisher-preview]');
 const scope=portalReviewScope.get(form);
 const live=()=>form.isConnected&&select.value===publisherId&&portalReviewScope.get(form)===scope;
 if(!scope||!live())return;
 const enabled=button.dataset.publisherAccess==='enabled', name=select.selectedOptions[0].textContent;
 const question=enabled?'Aktivér Portal-adgang?':'Træk Portal-adgangen tilbage og gør invitationen ugyldig? Forkynderen beholdes i Desktop. E-mailen kan ikke trækkes tilbage.';
 if(!window.confirm(name+'\n'+I18n.text(question)))return;
 const actions=[...form.querySelectorAll('[data-publisher-access]')];
 for(const item of actions)item.disabled=true;
 try{
  const result=await(await api('/api/portal/publisher-access',{publisher_id:publisherId,enabled})).json();
  if(!live())return;
  if(result.status!==(enabled?'enabled':'disabled')){
   portalInviteStatus(output,I18n.text('Portal kunne ikke bekræfte ændringen.'),'problem');
   return;
  }
  if(!enabled){
   clearPortalMail(form);
   form.querySelector('[data-publisher-extra-device]').hidden=true;
   hidePortalPublisherAccess(form);
   hidePortalGroupIntent(form);
   portalReviewScope.set(form,{});
   form.dataset.portalAccessStage='disabled';
   offerPublisherWithdrawalCheck(form,publisherId);
   const invite=form.querySelector('[data-publisher-confirm]:not([data-send-invite-mail])');
   invite.hidden=true;
   delete invite.dataset.permit;
  }else{
   const block=form.querySelector('[data-publisher-access="disabled"]');
   block.dataset.publisherId=publisherId;
   block.hidden=false;
   button.hidden=true;
   form.dataset.portalAccessStage='enabled';
  }
  portalInviteStatus(output,I18n.text(enabled?'Portal-adgang er aktiveret.':'Tilbagekaldelsen er registreret i Desktop. Brug Kontrollér tilbagekaldelsen for at kontrollere forbindelsen. E-mailen kan ikke trækkes tilbage.'),'ok');
 }catch(error){if(live())portalInviteStatus(output,error.message,'error');}
 finally{for(const item of actions)item.disabled=false;}
});
document.addEventListener('click',async event=>{
 const button=event.target.closest('[data-fictional-ib]');
 if(!button||button.hidden||button.disabled||!button.dataset.publisherId)return;
 const form=button.form, select=form.elements.publisher_id, publisherId=button.dataset.publisherId;
 const scope=portalReviewScope.get(form);
 const live=()=>form.isConnected&&select.value===publisherId&&portalReviewScope.get(form)===scope;
 if(!scope||!live())return;
 const output=form.querySelector('[data-portal-ib-output]'), action=button.dataset.fictionalIb;
 const actions=[...form.querySelectorAll('[data-fictional-ib]')], reviewed=fictionalIbReviews.get(form);
 const request={publisher_id:publisherId};
 if(action!=='fetch'){
  if(!reviewed||reviewed.publisherId!==publisherId||!window.confirm(button.textContent+'?'))return;
  request.decision={case_id:reviewed.case_id,digest:reviewed.digest,status:action};
 }
 const decisionButtons=actions.filter(control=>control.dataset.fictionalIb!=='fetch');
 fictionalIbReviews.delete(form);
 decisionButtons.forEach(control=>{control.hidden=true;});
 portalInviteStatus(output,I18n.text(action==='fetch'?'Kontrollerer indbakken…':'Afventer kvittering fra Portal…'));
 for(const item of actions)item.disabled=true;
 try{
  const result=await(await api('/api/portal/fictional-ib-review',request)).json();
  if(!live())return;
  const item=result.case;
  if(item===null){output.textContent=I18n.text('Ingen fiktiv IB-sag afventer.');return;}
  const kind=item?.kind??'date';
  const labels={
    date:['Ønsket fiktiv IB-dato','Godkend fiktiv IB-dato','Afvis fiktiv IB-dato'],
    delete:['Ønsket fiktiv IB-sletning','Godkend fiktiv IB-sletning','Afvis fiktiv IB-sletning'],
    note:['Fiktiv IB-note','Godkend fiktiv IB-note','Afvis fiktiv IB-note'],
    address:['Fiktiv IB-adresse','Godkend fiktiv IB-adresse','Afvis fiktiv IB-adresse']
  };
  if(!Object.hasOwn(labels,kind)||typeof item?.card_number!=='string'||
     (kind==='date'&&typeof item.new_date!=='string')||
     (['note','address'].includes(kind)&&(typeof item.label!=='string'||typeof item.ib_date!=='string'))||
     typeof item.case_id!=='string'||!/^[a-f0-9]{64}$/.test(item.digest))throw new Error('Ukendt IB-kvittering');
  const label=labels[kind];
  if(item.status==='pending_admin'){
   fictionalIbReviews.set(form,{publisherId,case_id:item.case_id,digest:item.digest});
   decisionButtons.forEach(control=>{
    control.hidden=false;control.dataset.publisherId=publisherId;
    control.textContent=I18n.text(label[control.dataset.fictionalIb==='approved'?1:2]);
   });
   output.textContent=item.card_number+' · '+I18n.text(label[0])+(kind==='delete'?'':': '+(item.label?item.label+' · ':'')+(item.new_date??item.ib_date));
  }else if(['approved','rejected'].includes(item.status)){
   output.textContent=kind==='address'?I18n.text('Den fiktive IB-adresse er registreret i Desktop og kvitteret i Portal.')+' '+item.label:
     I18n.text('IB-afgørelsen er gemt og kvitteret i Portal.');
  }else{throw new Error('Ukendt IB-kvittering');}
 }catch(error){if(live())portalInviteStatus(output,action==='fetch'?error.message:
     I18n.text('Afgørelsen kunne ikke bekræftes. Hent sagen igen, før du prøver igen.'),'problem');}
 finally{if(live())for(const item of actions)item.disabled=false;}
});
document.addEventListener('click',async event=>{
 const button=event.target.closest('[data-directory-proposal]');
 if(!button||button.hidden||button.disabled||!button.dataset.publisherId)return;
 const form=button.form, select=form.elements.publisher_id, publisherId=button.dataset.publisherId;
 const scope=portalReviewScope.get(form);
 const live=()=>form.isConnected&&select.value===publisherId&&portalReviewScope.get(form)===scope;
 if(!scope||!live())return;
 const output=form.querySelector('[data-portal-group-output]');
 const actions=[...form.querySelectorAll('[data-directory-proposal]')], action=button.dataset.directoryProposal;
 const request={publisher_id:publisherId}, reviewed=directoryReviews.get(form);
 if(action!=='fetch'){
  if(!reviewed||reviewed.publisherId!==publisherId||!window.confirm(button.textContent+'?'))return;
  request.decision={proposal_id:reviewed.proposal_id,digest:reviewed.digest,outcome:action};
 }
 const decisionButtons=actions.filter(control=>control.dataset.directoryProposal!=='fetch');
 directoryReviews.delete(form);
 decisionButtons.forEach(control=>{control.hidden=true;});
 portalInviteStatus(output,I18n.text(action==='fetch'?'Kontrollerer indbakken…':'Afventer kvittering fra Portal…'));
 for(const item of actions)item.disabled=true;
 try{
  const result=await(await api('/api/portal/directory-proposal',request)).json();
  if(!live())return;
  const proposal=result.proposal;
  if(proposal===null){output.textContent=I18n.text('Ingen fiktive forslag afventer.');return;}
  if(typeof proposal?.name!=='string'||typeof proposal?.reason!=='string'
     ||typeof proposal.proposal_id!=='string'||!/^[a-f0-9]{64}$/.test(proposal.digest))throw new Error('Ukendt kvittering');
  if(proposal.status==='stored_in_desktop'){
   directoryReviews.set(form,{publisherId,proposal_id:proposal.proposal_id,digest:proposal.digest});
   decisionButtons.forEach(item=>{item.hidden=false;item.dataset.publisherId=publisherId;});
   output.textContent=proposal.name+' · '+proposal.reason;
  }else if(['processed_in_desktop','rejected_in_desktop'].includes(proposal.status)){
   output.textContent=I18n.text('Afgørelsen er gemt og kvitteret i Portal.');
  }else{throw new Error('Ukendt kvittering');}
 }catch(error){if(live())portalInviteStatus(output,action==='fetch'?error.message:
     I18n.text('Afgørelsen kunne ikke bekræftes. Hent sagen igen, før du prøver igen.'),'problem');}
 finally{if(live())for(const item of actions)item.disabled=false;}
});
document.addEventListener('click',async event=>{
 const button=event.target.closest('[data-portal-group-cutoff-save]');
 if(!button||button.disabled||!button.form)return;
 const form=button.form, cutoff=button.closest('[data-portal-group-cutoff]');
 const control=cutoff?.querySelector('input'), group=cutoff?.dataset.group;
 const scope=portalReviewScope.get(form);
 if(!group||!scope||cutoff.hidden||!control?.reportValidity()||cutoff.closest('section').hidden)return;
 const months=Number(control.value), selected=form.elements.publisher_id.value;
 if(!Number.isInteger(months)||months<1||months>24)return;
 button.disabled=true;
 try{
  if(portalReviewScope.get(form)!==scope||form.elements.publisher_id.value!==selected)return;
  await mutate('settings.save',{portal_group_overdue:{group,months}},
    {close:false,message:I18n.text('Grænsen er gemt. Send gruppen igen for at opdatere Portal.')});
 }catch(error){toast(error);}
 finally{if(button.isConnected)button.disabled=false;}
});
document.addEventListener('click',async event=>{
 const button=event.target.closest('[data-directory-publish]');
 if(!button||button.hidden||button.disabled||!button.dataset.publisherId)return;
 const form=button.form, select=form.elements.publisher_id, publisherId=button.dataset.publisherId;
 if(select.value!==publisherId||!window.confirm(button.textContent+'?'))return;
 const scope=portalReviewScope.get(form);
 const live=()=>form.isConnected&&select.value===publisherId&&portalReviewScope.get(form)===scope;
 if(!scope||!live())return;
 const output=form.querySelector('[data-portal-group-output]');
 const actions=[...form.querySelectorAll('[data-directory-publish]')];
 for(const item of actions)item.disabled=true;
 try{
  const result=await(await api('/api/portal/directory-publish',{publisher_id:publisherId,kind:button.dataset.directoryPublish})).json();
  if(live()&&result.state==='delivered'){
   output.textContent=I18n.text('Portal har kvitteret for den fiktive visning.');
  }
 }catch(error){if(live())output.textContent=error.message;}
 finally{if(live())for(const item of actions)item.disabled=false;}
});
function hidePortalInviteCode(form){
 const panel=form.querySelector('[data-publisher-invite-code]');
 const toggle=panel.querySelector('[data-portal-code-toggle]'), value=panel.querySelector('code');
 value.textContent='';
 value.hidden=true;
 toggle.setAttribute('aria-expanded','false');
 toggle.textContent=I18n.text('Vis engangskode');
}
document.addEventListener('click',event=>{
 const toggle=event.target.closest('[data-portal-code-toggle]');
 if(!toggle)return;
 const form=toggle.form, panel=toggle.closest('[data-publisher-invite-code]');
 const entry=portalInviteCodes.get(form), value=panel.querySelector('code');
 if(!value.hidden||!entry||entry.expiresAt<=Date.now()){
  hidePortalInviteCode(form);
  if(!entry||entry.expiresAt<=Date.now())panel.hidden=true;
  return;
 }
 value.textContent=entry.code;
 value.hidden=false;
 toggle.setAttribute('aria-expanded','true');
 toggle.textContent=I18n.text('Skjul engangskode');
});
function clearPortalMail(form){
 portalInviteCodes.delete(form);
 portalInvitePermits.delete(form);
 const output=form.querySelector('[data-publisher-preview]');
 if(output&&output.parentElement!==form)form.append(output);
 const wait=form.querySelector('[data-portal-mail-wait]');
 wait.hidden=false;
 wait.textContent=I18n.text('Vælg en forkynder og gå videre for at se mulighederne.');
 form.querySelector('[data-portal-invite-manual]').hidden=true;
 const panel=form.querySelector('[data-publisher-mail]');
 panel.hidden=true;
 form.elements.recipient.replaceChildren();
 form.elements.review_recipient.value='';
 form.elements.review_recipient.readOnly=false;
 const migration=panel.querySelector('[data-invite-use-existing-status]');
 if(migration)migration.textContent='';
 const send=panel.querySelector('[data-send-invite-mail]');
 send.textContent=I18n.text('Send invitation på mail');
 delete send.dataset.permit;
 form.querySelector('[data-publisher-invite-code]').hidden=true;
 hidePortalInviteCode(form);
}
const portalGroupIntentReview=new WeakMap();
const portalGroupMailOptions=new WeakMap();
const portalGroupMailApproval=new WeakMap();
function hidePortalGroupIntent(form){
 const panel=form.querySelector('[data-group-intent]');
 if(!panel)return;
 portalGroupIntentReview.delete(panel);
 portalGroupMailOptions.delete(panel);
 portalGroupMailApproval.delete(panel);
 const mail=panel.querySelector('[data-group-transfer-mail]');
 if(mail){
  mail.hidden=true;
  const address=mail.querySelector('[data-group-mail-address]');
  address.value='';address.readOnly=false;
  mail.querySelector('[data-group-mail-choices]').replaceChildren();
  mail.querySelector('[data-group-mail-review]').hidden=false;
  mail.querySelector('[data-group-mail-send]').hidden=true;
 }
 panel.hidden=true;
 delete panel.dataset.phase;
 panel.disabled=false;
 panel.querySelector('[data-group-intent-review]').hidden=false;
 panel.querySelector('[data-group-intent-save]').hidden=true;
 panel.querySelector('[data-group-intent-wake]').hidden=true;
 panel.querySelector('[data-group-intent-ib-fence]').hidden=true;
 panel.querySelector('[data-group-intent-card-fence]').hidden=true;
 panel.querySelector('[data-group-intent-drain-hint]').hidden=true;
 panel.querySelector('[data-group-intent-drain]').hidden=true;
 panel.querySelector('[data-group-intent-retire]').hidden=true;
 for(const key of ['adopt','prepare','handoff','key-offer','key-ack','prospective','disabled-target','active-target-cards'])panel.querySelector('[data-group-intent-'+key+']').hidden=true;
 panel.querySelector('[data-group-intent-status]').textContent='';
}
function showPortalGroupIntent(form,result){
 const panel=form.querySelector('[data-group-intent]');
 const storedTarget=result.group_transfer_target_review;
 const resumedTarget=result.group_transfer_resume_target;
 const resumed=typeof resumedTarget==='string'&&typeof storedTarget!=='string'
   &&result.access_stage==='disabled'&&result.publisher_id===form.elements.publisher_id.value;
 const confirmedTarget=typeof storedTarget==='string'||resumed;
 const pending=typeof result.group_transfer_pending_target==='string'&&result.access_stage==='enabled'
  &&result.publisher_id===form.elements.publisher_id.value?result.group_transfer_pending_target:null;
 const targets=confirmedTarget?[resumed?resumedTarget:storedTarget]:pending?[pending]:result.group_transfer_intent_targets;
 if(!panel||!Array.isArray(targets)||!targets.length)return;
 panel.dataset.phase=resumed?'resume':confirmedTarget?'target':'intent';
 if(pending&&!confirmedTarget){
  const wake=panel.querySelector('[data-group-intent-wake]');
  wake.dataset.publisher=result.publisher_id;
  wake.hidden=false;
 }
 const mail=result.group_transfer_mail;
 if(confirmedTarget&&mail&&typeof mail.reviewed_address==='boolean'&&Array.isArray(mail.recipients)
   &&mail.recipients.every(value=>typeof value==='string')&&(mail.reviewed_address||mail.recipients.length)){
  portalGroupMailOptions.set(panel,mail);
  panel.querySelector('[data-group-mail-choices]').replaceChildren(...mail.recipients.map(value=>{
   const option=document.createElement('option');option.value=value;return option;
  }));
 }
 panel.querySelector('[data-group-intent-hint]').textContent=resumed
   ?I18n.text('Fortsæt den gemte gruppeflytning. Portal kontrollerer hvert trin, og adgangen er stadig spærret.')
   :confirmedTarget?I18n.text('Godkend målgruppen for den spærrede konto. Det åbner ikke adgangen.')
   :pending?I18n.text('Flytteønsket er gemt. Fortsæt her uden at oprette et nyt.')
   :I18n.text('Gem et flytteønske. Det ændrer ikke gruppen eller Portal-adgangen.');
 const review=panel.querySelector('[data-group-intent-review]');
 review.hidden=resumed||!!pending;
 review.textContent=confirmedTarget
   ?I18n.text('Kontrollér den spærrede kontos målgruppe'):I18n.text('Kontrollér flytteønsket');
 if(resumed){
  const next=panel.querySelector(portalGroupMailOptions.has(panel)?'[data-group-transfer-mail]':'[data-group-intent-handoff]');
  for(const control of [next,panel.querySelector('[data-group-intent-prepare]'),
     panel.querySelector('[data-group-intent-key-offer]')]){
   control.dataset.publisher=result.publisher_id;control.hidden=false;
  }
 }
 panel.querySelector('[data-group-intent-save]').textContent=confirmedTarget
   ?I18n.text('Godkend og klargør målgruppen'):I18n.text('Gem flytteønsket');
 const select=panel.querySelector('[data-group-intent-target]');
 select.replaceChildren(...targets.map(group=>{
  const option=document.createElement('option');
  option.value=option.textContent=group;
  return option;
 }));
 panel.hidden=false;
}
// This exact refusal is raised before a Portal request or any write.
function groupIntentBusy(error){
 return error instanceof RequestError&&error.kind==='rejected'&&error.status===400
  &&error.uiKey==='En forbindelsestest kører allerede.';
}
document.addEventListener('change',event=>{
 if(!event.target.matches?.('[data-group-intent-target]'))return;
 const panel=event.target.closest('[data-group-intent]');
 portalGroupIntentReview.delete(panel);
 panel.querySelector('[data-group-intent-save]').hidden=true;
 panel.querySelector('[data-group-intent-status]').textContent='';
});
function invalidateGroupMailRecipient(target){
 const panel=target.closest('[data-group-intent]');
 if(!panel)return;
 portalGroupMailApproval.delete(panel);
 panel.querySelector('[data-group-mail-send]').hidden=true;
 panel.querySelector('[data-group-intent-status]').textContent='';
}
document.addEventListener('click',async event=>{
 const button=event.target.closest('[data-group-mail-review],[data-group-mail-send]');
 const mail=button?.closest('[data-group-transfer-mail]');
 const panel=mail?.closest('[data-group-intent]');
 const config=panel&&portalGroupMailOptions.get(panel);
 if(!config||panel.hidden||panel.disabled||mail.hidden||button.hidden)return;
 const form=button.form,publisher=form.elements.publisher_id.value;
 if(!publisher||mail.dataset.publisher!==publisher)return;
 const address=mail.querySelector('[data-group-mail-address]');
 const review=mail.querySelector('[data-group-mail-review]'),send=mail.querySelector('[data-group-mail-send]');
 const keyOffer=panel.querySelector('[data-group-intent-key-offer]');
 const output=panel.querySelector('[data-group-intent-status]');
 const recipient=address.value.trim(), sending=button===send;
 const previous=portalGroupMailApproval.get(panel);
 if(sending&&(previous?.recipient!==recipient||previous.publisher!==publisher))return;
 if(!recipient||!address.checkValidity()||(!config.reviewed_address&&!config.recipients.includes(recipient))){
  output.textContent=I18n.text('Indtast en godkendt mailadresse.');
  return;
 }
 const current={};portalGroupMailApproval.set(panel,current);panel.disabled=true;
 if(sending)send.hidden=true;
 const unchanged=()=>form.isConnected&&!mail.hidden&&portalGroupMailApproval.get(panel)===current
                    &&form.elements.publisher_id.value===publisher&&mail.dataset.publisher===publisher;
 try{
  const request={publisher_id:publisher,recipient};
  if(sending){request.send_transfer_mail=true;request.confirmation=previous.confirmation;}
  else request.review_transfer_mail=true;
  const result=await(await api('/api/portal/publisher-group-intent',request)).json();
  if(!unchanged())return;
  if(!sending&&result.status==='group_transfer_recipient_reviewed'&&result.recipient===recipient
    &&typeof result.confirmation==='string'&&result.confirmation.length===32){
   portalGroupMailApproval.set(panel,{recipient,publisher,confirmation:result.confirmation});
   send.hidden=false;
   output.textContent=I18n.text('Bekræft modtageren, før engangskoden sendes.')+' '+recipient;
  }else if(sending&&result.status==='mail_accepted'){
   // A later code requires a new manual recipient review. Portal refuses
   // replacement while the existing code is valid or if it was redeemed.
   portalGroupMailApproval.delete(panel);address.value='';
   keyOffer.dataset.publisher=publisher;keyOffer.hidden=false;
   output.textContent=I18n.text('Mailtjenesten har modtaget engangskoden. Portal-adgangen er stadig spærret.');
  }else throw new Error();
 }catch(error){
  if(unchanged()){
   const busy=groupIntentBusy(error);
   if(sending&&busy){portalGroupMailApproval.set(panel,previous);send.hidden=false;}
   else if(sending){portalGroupMailApproval.delete(panel);address.value='';}
   output.textContent=I18n.text(busy?'En forbindelsestest kører allerede.'
     :'Afsendelsen er ikke bekræftet. Kontrollér status før et nyt forsøg.');
  }
 }finally{
  if(form.isConnected&&form.elements.publisher_id.value===publisher)panel.disabled=false;
 }
});
async function checkPublisherGroupObligations(publisher){
 return (await api('/api/portal/publisher-group-intent',{publisher_id:publisher,stage_joined_drain:true})).json();
}
function showPublisherGroupObligations(response,{publisher,output,drain,retire}){
 // Only the exact combined-readiness receipt can offer the separate lockout.
 retire.hidden=true;
 if(response?.status==='portal_readiness_recorded'){
  retire.dataset.publisher=publisher;
  retire.hidden=false;
  output.textContent=I18n.text('Ingen åbne sager i Desktop eller Portal. Du kan nu spærre den gamle adgang.');
  return 'ready';
 }
 if(response?.status==='old_group_obligations_pending'){
  const {cards_pending:cardsPending,ib_pending:ibPending}=response;
  if(typeof cardsPending==='boolean'&&typeof ibPending==='boolean'&&(cardsPending||ibPending)){
   output.textContent=I18n.text(cardsPending&&ibPending
    ?'Kort og IB-sager skal afsluttes før gruppeskiftet. Den gamle adgang er ikke spærret.'
    :cardsPending?'Et kort er stadig udlånt eller ikke frigivet efter retur. Den gamle adgang er ikke spærret.'
    :'IB-sager skal afsluttes før gruppeskiftet. Den gamle adgang er ikke spærret.');
   drain.dataset.publisher=publisher;
   drain.hidden=false;
   return 'pending';
  }
 }
 output.textContent=I18n.text('Kunne ikke bekræfte den samlede status.');
 return 'unconfirmed';
}
function displayPreparedGroupTarget(panel,publisher,output){
 output.textContent=I18n.text('Målgruppen er klargjort. Portal-adgangen er stadig spærret.');
 const next=panel.querySelector(portalGroupMailOptions.has(panel)?'[data-group-transfer-mail]':'[data-group-intent-handoff]');
 if(next){next.dataset.publisher=publisher;next.hidden=false;}
}
async function continueToQuarantinedGroupTarget({form,publisher,target,output,stillSelected}){
 output.textContent=I18n.text('Spærringen er bekræftet i Portal. Henter det gemte gruppeskift…');
 const fallback='Spærringen er bekræftet. Kontrollér forkynderen igen for at gennemgå målgruppen.';
 try{
  // Use only the existing read-only admin preview. A newly selected account,
  // changed group, or unconfirmed status must not render recovery controls.
  const preview=await(await api('/api/portal/publisher-preview',{publisher_id:publisher})).json();
  if(!stillSelected())return;
  if(preview?.status!=='preview_only'||preview.publisher_id!==publisher||
     preview.access_stage!=='disabled'||preview.group_transfer_target_review!==target||
     preview.group_transfer_resume_target!=null)throw new Error();
  hidePortalGroupIntent(form);
  showPortalGroupIntent(form,preview);
  output.textContent=I18n.text('Spærringen er bekræftet. Kontrollér og godkend målgruppen nedenfor.');
  form.querySelector('[data-group-intent-review]')?.focus?.({preventScroll:true});
 }catch{
  if(stillSelected())output.textContent=I18n.text(fallback);
 }
}
document.addEventListener('click',async event=>{
 const button=event.target.closest('[data-group-intent-review],[data-group-intent-save],[data-group-intent-wake],[data-group-intent-ib-fence],[data-group-intent-card-account],[data-group-intent-card-fence],[data-group-intent-drain],[data-group-intent-retire],[data-group-intent-adopt],[data-group-intent-prepare],[data-group-intent-handoff],[data-group-intent-key-offer],[data-group-intent-key-ack],[data-group-intent-prospective],[data-group-intent-disabled-target],[data-group-intent-active-target-cards]');
 const panel=button?.closest('[data-group-intent]');
 if(!panel||panel.hidden||panel.disabled||button.hidden)return;
 const form=button.form, publisher=form.elements.publisher_id.value;
 const target=panel.querySelector('[data-group-intent-target]').value;
 const output=panel.querySelector('[data-group-intent-status]');
 const save=panel.querySelector('[data-group-intent-save]');
 const wake=panel.querySelector('[data-group-intent-wake]');
 const fence=panel.querySelector('[data-group-intent-ib-fence]');
 const cardAccount=panel.querySelector('[data-group-intent-card-account]');
 const cardFence=panel.querySelector('[data-group-intent-card-fence]');
 const drain=panel.querySelector('[data-group-intent-drain]');
 const retire=panel.querySelector('[data-group-intent-retire]');
 const adopt=panel.querySelector('[data-group-intent-adopt]');
 const prepare=panel.querySelector('[data-group-intent-prepare]');
 const handoff=panel.querySelector('[data-group-intent-handoff]');
 const keyOffer=panel.querySelector('[data-group-intent-key-offer]');
 const keyAck=panel.querySelector('[data-group-intent-key-ack]');
 const prospective=panel.querySelector('[data-group-intent-prospective]');
 const disabledTarget=panel.querySelector('[data-group-intent-disabled-target]');
 const activeCards=panel.querySelector('[data-group-intent-active-target-cards]');
 const post=[adopt,prepare,handoff,keyOffer,keyAck,prospective,disabledTarget,activeCards].indexOf(button);
 if(post>=0){
  if(button.dataset.publisher!==publisher||!publisher||!target){
   output.textContent=I18n.text('Kontrollér valget igen.');
   return;
  }
  if(button===activeCards&&!window.confirm(I18n.text('Åbn Portal-adgang i den godkendte målgruppe?')+' '+target))return;
  const attempt={};
  const stillSelected=()=>form.isConnected&&!panel.hidden&&portalGroupIntentReview.get(panel)===attempt
    &&form.elements.publisher_id.value===publisher&&panel.querySelector('[data-group-intent-target]').value===target;
  portalGroupIntentReview.set(panel,attempt);
  panel.disabled=true;
  button.hidden=true;
  let retryButton=button;
  const stage=async(index)=>{
   const key=['stage_adopt_retirement','stage_prepare_target','stage_issue_handoff','stage_key_offer','stage_key_ack',
    'stage_prospective_sides','stage_disabled_target','stage_publish_target'][index];
   const response=await(await api('/api/portal/publisher-group-intent',{publisher_id:publisher,[key]:true})).json();
   if(!stillSelected())return false;
   const status=['old_scope_quarantined','target_recovery_prepared','reviewed_transfer_handoff_issued','reviewed_staged_key_transferred',
    'pending_remap_confirmed','side_stages_agree_not_active','disabled_target_delivered','reviewed_target_credential_published'][index];
   if(response?.status!==status)throw new Error();
   return true;
  };
  try{
   if(!await stage(post))return;
   if(post===1){displayPreparedGroupTarget(panel,publisher,output);return;}
   if(post===0){
    await continueToQuarantinedGroupTarget({form,publisher,target,output,stillSelected});
    return;
   }
   if(post===2){
    output.textContent=I18n.text('Engangskoden er afleveret via separat overdragelse. Portal-adgangen er stadig spærret.');
    keyOffer.dataset.publisher=publisher;keyOffer.hidden=false;return;
   }
   if(post===3){
    const mailPanel=panel.querySelector('[data-group-transfer-mail]');
    if(mailPanel)mailPanel.hidden=true;
    portalGroupMailApproval.delete(panel);
    output.textContent=I18n.text('Desktop har bekræftet den registrerede nøgle. Portal-adgangen er stadig spærret.');
    keyAck.dataset.publisher=publisher;keyAck.hidden=false;return;
   }
   if(post===4){
    // The operator requested preparation, not publication. Run each guarded
    // step only on a fresh positive receipt for the same selected move.
    output.textContent=I18n.text('Begge systemer har bekræftet nøglen. Klargør kort- og grupperegistre…');
    retryButton=prospective;
    if(!await stage(5))return;
   }
   if(post===4||post===5){
    output.textContent=I18n.text('Kort- og grupperegistrene er klargjort. Kontrollerer målgruppen…');
    retryButton=disabledTarget;
    if(!await stage(6))return;
   }
   if(post>=4&&post<=6){
    output.textContent=I18n.text('Målgruppen er bekræftet i begge systemer. Portal-adgangen er stadig spærret.');
    activeCards.dataset.publisher=publisher;activeCards.hidden=false;
   }else if(post===7){
    output.textContent=I18n.text('Adgangen er åbnet i den godkendte målgruppe. Brug den nye adgangsnøgle til at logge ind.');
   }
  }catch(error){
   if(stillSelected()){
    const busy=groupIntentBusy(error);
    // Retry only when the server positively reports that no attempt started.
    if(busy){retryButton.dataset.publisher=publisher;retryButton.hidden=false;}
    output.textContent=I18n.text(busy?'En forbindelsestest kører allerede.'
     :error instanceof RequestError&&error.kind==='blocked'?'Kontrollér den tidligere ændring med Opdater, før du gemmer igen.'
     :error instanceof RequestError&&error.kind==='login'?'Login er udløbet · log ind igen.'
     :'Portal bekræftede ikke handlingen. Kontrollér status før et nyt forsøg.');
   }
  }finally{
   if(stillSelected())panel.disabled=false;
  }
  return;
 }
 if([wake,fence,cardAccount,cardFence,drain,retire].includes(button)){
  if(button.dataset.publisher!==publisher)return;
  if(button===retire&&!window.confirm(I18n.text('Spær den gamle adgang i Desktop og Portal? Adgang i den nye gruppe åbnes ikke endnu.')))return;
  const fencing=button===fence, stage={};
  const stillSelected=()=>form.isConnected&&!panel.hidden&&portalGroupIntentReview.get(panel)===stage
   &&form.elements.publisher_id.value===publisher&&panel.querySelector('[data-group-intent-target]').value===target;
  portalGroupIntentReview.set(panel,stage);
  panel.disabled=true;
  button.hidden=true;
  if(button===drain||button===cardFence||fencing)retire.hidden=true;
  let automaticStep='';
  try{
   if(button===drain){
    const checked=await checkPublisherGroupObligations(publisher);
    if(stillSelected())showPublisherGroupObligations(checked,{publisher,output,drain,retire});
    return;
   }
   const operation=button===retire?{stage_retire_old:true}
     :button===cardAccount?{stage_prepare_first_card_account:true}:button===cardFence?{stage_card_fence:true}:fencing?{stage_ib_fence:true}:{stage_wake:true};
   let response=await(await api('/api/portal/publisher-group-intent',{publisher_id:publisher,...operation})).json();
   if(!stillSelected())return;
   if(fencing){
    if(response.status!=='pilot_ib_admission_fenced'){
     output.textContent=I18n.text('Portal bekræftede ikke pausen. Kontrollér status før et nyt forsøg.');
     return;
    }
    // This click explicitly requested both pauses. Continue only after the
    // authoritative IB acknowledgement, for the same selected move.
    automaticStep='card-pause';
    output.textContent=I18n.text('IB-pausen er bekræftet. Sætter nye kortanmodninger på pause…');
    if(cardAccount)cardAccount.dataset.publisher=publisher;
    cardFence.dataset.publisher=publisher;
    response=await(await api('/api/portal/publisher-group-intent',{publisher_id:publisher,stage_card_fence:true})).json();
    if(!stillSelected())return;
   }
   if(button===retire){
    if(response.status==='old_group_scope_retired'){
     // Desktop and Portal independently commit this block. Only continue
     // after Desktop's exact receipt, under the same explicit confirmation.
     automaticStep='portal-block';
     adopt.hidden=true;
     output.textContent=I18n.text('Desktop har spærret den gamle adgang. Afventer bekræftelse fra Portal…');
     const adoption=await(await api('/api/portal/publisher-group-intent',{publisher_id:publisher,stage_adopt_retirement:true})).json();
     if(!stillSelected())return;
     if(adoption.status!=='old_scope_quarantined')throw new Error();
     await continueToQuarantinedGroupTarget({form,publisher,target,output,stillSelected});
    }else{
     showPublisherGroupObligations(response.status==='old_group_obligations_pending'?response:null,
       {publisher,output,drain,retire});
    }
   }else if(button===cardAccount){
    if(response.status!=='first_card_account_confirmed')throw new Error();
    output.textContent=I18n.text('Kortkontoen er klargjort. Der er ikke udleveret et kort.');
   }else if(button===cardFence||fencing){
    if(response.status!=='old_card_admissions_fenced'||typeof response.obligations_pending!=='boolean'){
     output.textContent=I18n.text(fencing?'IB-pausen er gemt, men kortpausen er ikke bekræftet. Kontrollér status under Portal.'
      :'Portal bekræftede ikke kortpausen. Kontrollér status før et nyt forsøg.');
     return;
    }
    if(cardAccount)cardAccount.hidden=true;
    panel.querySelector('[data-group-intent-drain-hint]').hidden=true;
    output.textContent=I18n.text('Kortpausen er bekræftet. Kontrollerer kort og IB…');
    automaticStep='obligations';
    // The existing check verifies both apps and can reconcile a previously
    // approved return. It does not retire access and is never auto-retried.
    const checked=await checkPublisherGroupObligations(publisher);
    if(stillSelected())showPublisherGroupObligations(checked,{publisher,output,drain,retire});
   }else{
    output.textContent=response.status==='intent_scope_exchanged'
     ?I18n.text('Portal har kontrolleret flytteønsket. Ingen adgang er ændret.')
     :I18n.text('Portal bekræftede ikke kontrollen. Flytteønsket er stadig gemt.');
    if(response.status==='intent_scope_exchanged'&&fence){
     fence.dataset.publisher=publisher;fence.hidden=false;
    }
   }
  }catch(error){
   if(stillSelected()){
    const busy=groupIntentBusy(error);
    if(automaticStep==='portal-block'){
     // In a known pre-write busy case only, offer the existing explicit
     // recovery. An ambiguous response needs a fresh status, never a retry.
     if(busy){adopt.dataset.publisher=publisher;adopt.hidden=false;}
    }else if(busy&&automaticStep==='obligations'){drain.dataset.publisher=publisher;drain.hidden=false;}
    else if(automaticStep==='card-pause'&&(busy||error instanceof RequestError&&error.kind==='rejected'&&error.status===403)){
     // The existing separate controls remain available for an explicit
     // recovery (for example an account which has never held a card).
     if(cardAccount)cardAccount.hidden=false;
     cardFence.hidden=false;
     panel.querySelector('[data-group-intent-drain-hint]').hidden=false;
    }else if(busy)button.hidden=false;
    output.textContent=I18n.text(automaticStep==='portal-block'
     ?(busy?'Desktop har spærret adgangen. Bekræft spærringen i Portal, når forbindelsestesten er færdig.'
      :'Desktop har spærret adgangen, men Portal har ikke bekræftet det. Kontrollér status før et nyt forsøg.')
     :automaticStep==='obligations'
     ?(busy?'Kortpausen er gemt. Vent på forbindelsestesten, og kontrollér derefter kort og IB.':'Kortpausen er gemt, men kort og IB kunne ikke bekræftes. Kontrollér status før et nyt forsøg.')
     :automaticStep==='card-pause'?'IB-pausen er gemt, men kortpausen er ikke bekræftet. Kontrollér status under Portal.'
     :busy?'En forbindelsestest kører allerede.':'Portal kunne ikke bekræfte handlingen. Kontrollér status før et nyt forsøg.');
   }
  }finally{
   if(stillSelected())panel.disabled=false;
  }
  return;
 }
 const committing=button===save, prior=portalGroupIntentReview.get(panel);
 const reviewingTarget=panel.dataset.phase==='target';
 if(!publisher||!target||(committing&&(prior?.publisher_id!==publisher||prior.target_group!==target)))return;
 const attempt={};
 portalGroupIntentReview.set(panel,attempt);
 save.hidden=true;
 panel.disabled=true;
 const onCurrentTarget=()=>form.isConnected&&!panel.hidden&&portalGroupIntentReview.get(panel)===attempt
   &&form.elements.publisher_id.value===publisher&&panel.querySelector('[data-group-intent-target]').value===target;
 let preparingTarget=false;
 try{
  const body=reviewingTarget?{publisher_id:publisher,target_review:true}:{publisher_id:publisher,target_group:target};
  if(committing)body.review=prior;
  const result=await(await api('/api/portal/publisher-group-intent',body)).json();
  if(!onCurrentTarget())return;
  const {status,...review}=result;
  if(review.publisher_id!==publisher||review.target_group!==target
     ||status!==(reviewingTarget?(committing?'target_review_recorded':'target_review_only')
                                 :(committing?'intent_recorded':'review_only')))throw new Error();
  if(committing){
   if(!reviewingTarget&&wake){wake.dataset.publisher=publisher;wake.hidden=false;}
   if(reviewingTarget){
    // Approval asked to prepare—not to open access or send an invitation.
    // The existing guarded operation revalidates the recorded target.
    preparingTarget=true;
    output.textContent=I18n.text('Målgruppen er godkendt. Klargør gruppen uden at åbne adgang…');
    const prepared=await(await api('/api/portal/publisher-group-intent',
     {publisher_id:publisher,stage_prepare_target:true})).json();
    if(!onCurrentTarget())return;
    if(prepared?.status!=='target_recovery_prepared')throw new Error();
    displayPreparedGroupTarget(panel,publisher,output);
   }else output.textContent=I18n.text('Flytteønsket er gemt. Gruppe og Portal-adgang er uændret.');
  }else{
   portalGroupIntentReview.set(panel,review);
   output.textContent=reviewingTarget?review.target_group:review.source_group+' → '+review.target_group;
   save.hidden=false;
  }
 }catch(error){
  if(onCurrentTarget()){
   const busy=groupIntentBusy(error);
   if(busy&&committing&&!preparingTarget){
    portalGroupIntentReview.set(panel,prior);
    save.hidden=false;
   }
   if(preparingTarget&&busy&&prepare){
    prepare.dataset.publisher=publisher;
    prepare.hidden=false;
   }
   output.textContent=I18n.text(preparingTarget
    ?(busy?'Målgruppen er godkendt. Klargør den, når forbindelsestesten er færdig.'
      :'Målgruppen er godkendt, men klargøringen kunne ikke bekræftes. Kontrollér status, før du prøver igen.')
    :busy?'En forbindelsestest kører allerede.'
    :'Kunne ikke bekræfte flytteønsket. Kontrollér den aktuelle status.');
  }
 }finally{
  if(portalGroupIntentReview.get(panel)===attempt||!save.hidden)panel.disabled=false;
 }
});
let portalConnectionCheck=null;
function invitationContactDefaults(publisherId,reset){
 const canSave=!reset&&typeof ProfilesUI!=='undefined'&&ProfilesUI.has('publishers.manage','publishers.phone');
 const saved=canSave?state.publishers.find(p=>p.id===publisherId)?.contact_email:'';
 return {
  address:typeof saved==='string'?saved:'',
  note:canSave
   ?'Du kan skrive en anden mailadresse. Når mailtjenesten har accepteret invitationen, gemmes den bekræftede adresse på forkynderen.'
   :'Kontrollér mailadressen før afsendelse. Denne handling ændrer ikke den gemte kontaktadresse.'
 };
}
function portalInvitePresentation(form,reviewed){
 if(!reviewed||reviewed.extraDevice||reviewed.reset)return null;
 const language=form.elements.mail_language?.value;
 const greeting=form.elements.mail_greeting?.value;
 return ['da','en'].includes(language)&&['neutral','brother','sister'].includes(greeting)
  ?{language,greeting}:null;
}
function portalInvitationMailAction(reviewed){
 if(reviewed?.extraDevice)return 'Send kode til en ekstra adgangsnøgle';
 return reviewed?.reset?'Nulstil og send ny invitation':
  reviewed?.activateAfterMail?'Send invitation og aktivér adgang':'Send invitation på mail';
}
function portalInviteStatus(output,message,kind='info'){
 output.dataset.kind=kind;
 output.textContent=message;
}
document.addEventListener('submit',async event=>{
 const form=event.target;
 if(form.id!=='portalPublisherPreviewForm')return;
 event.preventDefault();
 const output=form.querySelector('[data-publisher-preview]');
 const confirm=form.querySelector('[data-publisher-confirm]:not([data-send-invite-mail])');
 const select=form.elements.publisher_id, button=form.querySelector('button');
 const reset=event.submitter?.hasAttribute('data-publisher-reset')===true;
 const extraDevice=event.submitter?.hasAttribute('data-publisher-extra-device')===true;
 if(!form.reportValidity()||button.disabled)return;
 const chosen=select.value;
 const groupEntry=portalGroupReviewEntry.get(form);
 portalGroupReviewEntry.delete(form);
 portalInviteStatus(output,I18n.text('Kontrollerer valget…'));
 clearPortalMail(form);
 hidePortalPublisherAccess(form);
 hidePortalGroupIntent(form);
 confirm.hidden=true;
 delete confirm.dataset.permit;
 button.disabled=true;
 try{
  const scope={};
  portalReviewScope.set(form,scope);
  const result=await(await api('/api/portal/publisher-preview',reset?{publisher_id:chosen,reset:true}:extraDevice?{publisher_id:chosen,extra_device:true}:{publisher_id:chosen})).json();
  if(form.isConnected&&select.value===chosen&&portalReviewScope.get(form)===scope&&result.status==='preview_only'){
   if(extraDevice!==(result.extra_device===true))throw new Error(I18n.text('Portal kunne ikke bekræfte ændringen.'));
   if(groupEntry){
    // This navigation reviews only the exact saved move. Neither an ordinary
    // invitation nor its confirmation controls are mounted by this handoff.
    const expectedTarget=result.access_stage==='enabled'?result.group_transfer_pending_target:
      result.access_stage==='disabled'?(result.group_transfer_target_review??result.group_transfer_resume_target):null;
    if(reset||extraDevice||groupEntry.publisher!==chosen||result.publisher_id!==chosen||expectedTarget!==groupEntry.target){
     portalInviteStatus(output,I18n.text('Det gemte gruppeskift kunne ikke bekræftes. Kontrollér valget under Portal.'),'problem');
     output.focus({preventScroll:true});
     return;
    }
    showPortalGroupIntent(form,result);
    const group=form.querySelector('[data-group-intent]');
    if(group?.hidden===false){
     portalInviteStatus(output,I18n.text('Du har åbnet den gemte gruppeflytning.'));
     group.scrollIntoView({block:'nearest'});
     group.querySelector('button:not([hidden]):not(:disabled)')?.focus({preventScroll:true});
    }
    return;
   }
   form.querySelector('[data-publisher-extra-device]').hidden=result.extra_device_action!==true||extraDevice||reset;
   const portalRole=result.portal_role==='group_assistant'?I18n.text('Gruppeassistent'):
    result.portal_role==='group_overseer'?I18n.text('Gruppetjener'):'';
   const stages=new Map([
    ['unapproved','Portal-adgang er ikke klargjort i Desktop.'],
    ['ready','Portal-adgang kan aktiveres i Desktop.'],
    ['enabled','Portal-adgang er aktiveret i Desktop.'],
    ['disabled','Portal-adgang er spærret i Desktop. Forkynderen er bevaret.']
   ]);
   const stage=stages.get(result.access_stage);
   if(result.access_stage==='disabled'&&result.reset_mail_setup_required===true){
    form.querySelector('[data-portal-mail-wait]').textContent=I18n.text('Vil du give adgang igen? Åbn Portal i Desktop, vælg Vis mailstatus og Brug eksisterende mailopsætning. Gå derefter tilbage og vælg forkynderen igen.');
   }
   const resetAction=form.querySelector('[data-publisher-reset]');
   resetAction.hidden=result.reset_action!==true||reset||extraDevice;
   if(!resetAction.hidden){
    resetAction.textContent=I18n.text(result.access_stage==='disabled'
     ?'Giv adgang igen med en ny invitation':'Nulstil Portal-adgang');
   }
   if(stage)form.dataset.portalAccessStage=result.access_stage;
   if(result.access_stage==='disabled'&&!reset&&!extraDevice)offerPublisherWithdrawalCheck(form,chosen);
   const stamp=Number.isSafeInteger(result.last_desktop_approval_at)&&result.last_desktop_approval_at>0
    ?new Date(result.last_desktop_approval_at*1000):null;
   const lastApproval=stamp&&!Number.isNaN(stamp.getTime())
    ?` · ${I18n.text('Seneste Portal-godkendelse i Desktop')}: ${stamp.toLocaleString()}`:'';
   const loginStamp=Number.isSafeInteger(result.last_portal_sign_in_at)&&result.last_portal_sign_in_at>0
    ?new Date(result.last_portal_sign_in_at*1000):null;
   const lastSignIn=loginStamp&&!Number.isNaN(loginStamp.getTime())
    ?` · ${I18n.text('Seneste godkendte Portal-login')}: ${loginStamp.toLocaleString()}`:'';
   const resetHelp=reset
    ?'Den nye invitation kræver en ny adgangsnøgle. Tidligere adgangsnøgler kommer ikke til at virke igen.'
    :(!resetAction.hidden&&result.access_stage==='disabled'
      ?'Brug en ny invitation for at give adgang igen. Den gamle adgangsnøgle kan ikke genbruges.':'');
   portalInviteStatus(output,`${result.name} · ${result.group}${portalRole?' · '+portalRole:''}. ${I18n.text(stage||'Ingen invitation er sendt.')}${resetHelp?' '+I18n.text(resetHelp):''}${lastApproval}${lastSignIn}`);
   for(const action of form.querySelectorAll('[data-publisher-access]')){
    action.hidden=!((result.access_stage==='ready'&&action.dataset.publisherAccess==='enabled')||
       (result.access_stage==='enabled'&&action.dataset.publisherAccess==='disabled'));
    if(!action.hidden)action.dataset.publisherId=chosen;
   }
   showPortalGroupIntent(form,result);
   if(result.directory_action===true){
    const cutoff=form.querySelector('[data-portal-group-cutoff]');
    if(cutoff){
     const months=result.group_overdue_months;
     cutoff.hidden=!(typeof result.group==='string'&&Number.isInteger(months)&&months>=1&&months<=24);
     if(!cutoff.hidden){
      cutoff.dataset.group=result.group;
      cutoff.querySelector('input').value=months;
     }else delete cutoff.dataset.group;
    }
    form.querySelector('[data-portal-test-actions]').hidden=false;
    form.querySelector('[data-portal-group-review]').hidden=false;
    for(const action of form.querySelectorAll('[data-directory-publish],[data-directory-proposal="fetch"]')){
     action.dataset.publisherId=chosen;
     action.hidden=false;
    }
   }
   if(result.fictional_ib_action===true){
    form.querySelector('[data-portal-test-actions]').hidden=false;
    form.querySelector('[data-portal-ib-review]').hidden=false;
    const action=form.querySelector('[data-fictional-ib="fetch"]');
    action.dataset.publisherId=chosen;
    action.hidden=false;
   }
   if(typeof result.confirmation==='string'){
    confirm.dataset.permit=result.confirmation;
    confirm.textContent=I18n.text(result.delivery===true?'Godkend og overfør til Portal':'Gem valget lokalt');
    confirm.hidden=reset||extraDevice;
    if(reset||extraDevice)delete confirm.dataset.permit;
    form.querySelector('[data-portal-invite-manual]').hidden=reset||extraDevice;
    const wait=form.querySelector('[data-portal-mail-wait]');
    const recipients=result.mail_recipients;
    const manualAddress=result.review_mail_address===true;
    if(manualAddress||(Array.isArray(recipients)&&recipients.length)){
     const panel=form.querySelector('[data-publisher-mail]'), send=panel.querySelector('[data-send-invite-mail]');
     panel.querySelector('[data-invite-allowlist]').hidden=manualAddress;
     panel.querySelector('[data-invite-manual-address]').hidden=!manualAddress;
     const style=panel.querySelector('[data-invite-style]');
     if(style)style.hidden=reset||extraDevice;
     const reviewed={permit:result.confirmation,reviewedAt:Date.now(),manualAddress,recipient:null,reset,extraDevice,
      publisherId:chosen,activateAfterMail:!reset&&!extraDevice&&result.mail_send_activate===true};
     if(manualAddress){
      const defaults=invitationContactDefaults(chosen,reset||extraDevice);
      form.elements.review_recipient.value=defaults.address;
      panel.querySelector('[data-invite-contact-note]').textContent=I18n.text(defaults.note);
      send.textContent=I18n.text(reset?'Kontrollér den nye mailadresse':'Kontrollér mailadresse');
     }
     else{
      const recipient=form.elements.recipient;
      recipient.add(new Option(I18n.text('Vælg en mailadresse'),''));
      for(const address of recipients)recipient.add(new Option(address,address));
      send.textContent=I18n.text(portalInvitationMailAction(reviewed));
     }
     if(reviewed.activateAfterMail)form.querySelector('[data-publisher-access="enabled"]').hidden=true;
     portalInvitePermits.set(form,reviewed);
     send.dataset.permit=result.confirmation;
     panel.hidden=false;
     wait.hidden=true;
    }else if(Array.isArray(recipients)){
     wait.textContent=I18n.text('Se invitationsmailens status og opsætning under Portal i Desktop.');
    }else{
     wait.textContent=I18n.text('Mailinvitationer kræver en godkendt Beta-testprofil og en forkynder med almindelig Portal-adgang.');
    }
   }
  }
 }catch(error){
  if(form.isConnected&&select.value===chosen)portalInviteStatus(output,error.message,'problem');
 }finally{button.disabled=false;}
});
document.addEventListener('click',async event=>{
 const button=event.target.closest?.('[data-invite-use-existing]');
 if(!button||button.hidden||button.disabled||button.closest('[data-invite-allowlist]')?.hidden)return;
 const form=button.form, select=form.elements.publisher_id, chosen=select.value;
 const review=portalInvitePermits.get(form);
 if(!review||review.publisherId!==chosen||review.manualAddress||review.reset||review.extraDevice)return;
 const next=form.querySelector('button[type="submit"]');
 const ordinary=form.querySelector('[data-publisher-confirm]:not([data-send-invite-mail])');
 const send=form.querySelector('[data-send-invite-mail]');
 const status=form.querySelector('[data-invite-use-existing-status]');
 if(next.disabled||send.disabled||ordinary.disabled)return;
 if(!window.confirm(I18n.text('Flyt den eksisterende mailopsætning til Desktop? En eventuel pause bevares.')))return;

 // The mail-settings endpoint invalidates prior invitation permits, even on
 // some failures. Never reuse them, and never retry a write automatically.
 delete ordinary.dataset.permit;
 delete send.dataset.permit;
 ordinary.hidden=true;
 portalInvitePermits.delete(form);
 const scope=portalReviewScope.get(form);
 let previewStarted=false;
 const stillSelected=()=>form.isConnected&&select.value===chosen&&portalReviewScope.get(form)===scope;
 for(const control of [button,next,send])control.disabled=true;
 try{
  const result=await(await api('/api/portal/invite-mail-settings',{action:'use_existing'})).json();
  if(!stillSelected())return;
  if(result.mode==='reviewed'){
   next.disabled=false;
   form.requestSubmit(next);
   previewStarted=true;
  }else if(result.mode==='paused'){
   clearPortalMail(form);
   form.querySelector('[data-portal-mail-wait]').textContent=I18n.text('Invitationsmail er sat på pause. Ingen mail er sendt.');
   next.focus();
  }else{
   throw new Error(I18n.text('Portal kunne ikke bekræfte ændringen.'));
  }
 }catch(error){
  if(stillSelected()){
   status.textContent=error.message+' '+I18n.text('Vælg Næste igen for at hente mailstatus.');
   next.focus();
  }
 }finally{
  button.disabled=false;
  send.disabled=false;
  if(!previewStarted)next.disabled=false;
 }
});
document.addEventListener('change',event=>{
 if(event.target.id!=='portalPublisher')return;
 const form=event.target.form;
 const confirm=form.querySelector('[data-publisher-confirm]:not([data-send-invite-mail])');
 form.querySelector('[data-publisher-preview]').textContent='';
 form.querySelector('[data-publisher-reset]').hidden=true;
 form.querySelector('[data-publisher-extra-device]').hidden=true;
 clearPortalMail(form);
 hidePortalPublisherAccess(form);
 hidePortalGroupIntent(form);
 confirm.hidden=true;
 delete confirm.dataset.permit;
});
document.addEventListener('click',async event=>{
 const button=event.target.closest('[data-publisher-confirm]');
 if(!button||button.hidden||button.disabled||!button.dataset.permit)return;
 const form=button.form, output=form.querySelector('[data-publisher-preview]');
 const select=form.elements.publisher_id, chosen=select.value;
 const confirmation=button.dataset.permit;
 const isMail=button.hasAttribute('data-send-invite-mail'), reviewed=portalInvitePermits.get(form);
 const activateAfterMail=isMail&&reviewed?.activateAfterMail===true&&reviewed.reset!==true;
 if(isMail&&reviewed&&(reviewed.permit!==confirmation||reviewed.publisherId!==chosen))return;
 const manualAddress=isMail&&reviewed?.manualAddress===true;
 const field=manualAddress?form.elements.review_recipient:form.elements.recipient;
 const address=isMail?field.value.trim():'', domain=manualAddress?address.lastIndexOf('@'):-1;
 const recipient=!isMail?null:(domain<0?address:address.slice(0,domain+1)+address.slice(domain+1).toLowerCase());
 const submit=form.querySelector('button[type="submit"]');
 const ordinary=form.querySelector('[data-publisher-confirm]:not([data-send-invite-mail])');
 if(recipient===''||(manualAddress&&!field.checkValidity())){
  portalInviteStatus(output,I18n.text(manualAddress?'Skriv en gyldig mailadresse.':'Vælg den testmailadresse, invitationen skal sendes til.'),'problem');
  field.focus();
  return;
 }
 if(recipient!==null&&reviewed?.permit===confirmation&&Date.now()-reviewed.reviewedAt>=60000){
  clearPortalMail(form);
  delete ordinary.dataset.permit;ordinary.hidden=true;
  portalInviteStatus(output,I18n.text('Godkendelsen er udløbet. Vælg Næste igen.'),'problem');
  submit.focus();
  return;
 }
 if(manualAddress&&reviewed.recipient===null){
  button.disabled=true;
  try{
   const result=await(await api('/api/portal/publisher-confirm',{confirmation,review_recipient:recipient})).json();
   if(!form.isConnected||select.value!==chosen||portalInvitePermits.get(form)!==reviewed)return;
   if(result.status!=='recipient_reviewed'||result.recipient!==recipient||typeof result.confirmation!=='string'){
    portalInviteStatus(output,I18n.text('Portal kunne ikke bekræfte ændringen.'),'problem');
    return;
   }
   field.value=recipient;
   field.readOnly=true;
   ordinary.hidden=true;
   delete ordinary.dataset.permit;
   button.textContent=I18n.text(portalInvitationMailAction(reviewed));
   button.dataset.permit=result.confirmation;
   portalInvitePermits.set(form,{...reviewed,permit:result.confirmation,recipient});
   // Reuse the existing review message so the complete wrapped address is
   // next to Send, rather than relying on the horizontally scrolling input.
   button.before(output);
   portalInviteStatus(output,recipient+' · '+I18n.text(reviewed.reset
    ?'Den gamle adgangsnøgle og invitation bliver ugyldige. Forkynderen og kortene i Desktop bliver ikke slettet.'
    :reviewed.extraDevice
     ?'Den gamle adgangsnøgle forbliver aktiv. Ingen mail er sendt.'
     :'Kontrollér modtageren. Ingen invitation er sendt.'));
  }catch(error){
   if(form.isConnected&&select.value===chosen&&portalInvitePermits.get(form)===reviewed)portalInviteStatus(output,error.message,'problem');
  }finally{button.disabled=false;}
  return;
 }
 if(manualAddress&&(reviewed.permit!==confirmation||reviewed.recipient!==recipient))return;
 const presentation=isMail?portalInvitePresentation(form,reviewed):null;
 const styleNote=presentation?'\n'+(presentation.language==='da'?'Dansk':'English')+' · '+
  I18n.text({neutral:'Kære bror eller søster',brother:'Kære bror',sister:'Kære søster'}[presentation.greeting]):'';
 const activationNote=activateAfterMail?'\n'+I18n.text('Adgangen aktiveres først, når mailtjenesten har accepteret invitationen.'):'';
 if(isMail&&!window.confirm(select.selectedOptions[0].textContent+' · '+recipient+'\n'+I18n.text(portalInvitationMailAction(reviewed))+'?'+styleNote+activationNote))return;
 // Wait only for this tab's known harmless connection check. A server-side
 // conflict might be stateful: do not retry a submitted invitation.
 const check=isMail?portalConnectionCheck:null;
 if(check){
  const readAddress=()=>field.value.trim();
  let timer;
  button.disabled=true;
  portalInviteStatus(output,I18n.text('Invitationen venter på forbindelsestesten. Ingen mail er sendt.'));
  const finished=await Promise.race([check.then(()=>true),new Promise(resolve=>{
   timer=setTimeout(()=>resolve(false),Math.max(0,reviewed.reviewedAt+60000-Date.now()));
  })]);
  clearTimeout(timer);
  button.disabled=false;
  if(!form.isConnected||button.hidden||button.dataset.permit!==confirmation
      ||select.value!==chosen||portalInvitePermits.get(form)!==reviewed)return;
  if(!finished||Date.now()-reviewed.reviewedAt>=60000||readAddress()!==address
      ||JSON.stringify(portalInvitePresentation(form,reviewed))!==JSON.stringify(presentation)){
   clearPortalMail(form);
   delete ordinary.dataset.permit;ordinary.hidden=true;
   portalInviteStatus(output,I18n.text('Godkendelsen er ikke længere gyldig. Vælg Næste igen.'),'problem');
   submit.focus();
   return;
  }
 }
 const request=recipient===null?{confirmation}:activateAfterMail?{confirmation,recipient,activate:true}:{confirmation,recipient};
 if(presentation)request.presentation=presentation;
 clearPortalMail(form);
 portalInviteStatus(output,I18n.text(recipient===null?'Overfører til Portal…':activateAfterMail?'Sender invitation og afventer aktivering…':'Sender invitation…'));
 delete ordinary.dataset.permit;
 ordinary.hidden=true;
 submit.disabled=true;
 select.disabled=true;
 try{
  const result=await(await api('/api/portal/publisher-confirm',request)).json();
  const statusText={
   saved_locally:'Valget er gemt i Desktop. Ingen invitation er sendt.',
   received:'Portal har kvitteret for godkendelsen. Det er ikke en bekræftelse på, at en invitation er sendt.',
   not_sent:'Godkendelsen blev ikke sendt til Portal.',
   receipt_unknown:'Portalens kvittering mangler. Kontrollér status i Portal, før du prøver igen.',
   mail_accepted:'Mailtjenesten har modtaget invitationen. Levering til indbakken er ikke bekræftet.',
   mail_not_sent:'Portal oprettede invitationen, men mailen blev ikke sendt.',
   mail_rejected:'Mailtjenesten afviste invitationen.',
   mail_unknown:'Det er uvist, om mailen er sendt. Tjek indbakken før et nyt forsøg.',
  };
  if(form.isConnected&&select.value===chosen&&Object.hasOwn(statusText,result.status)){
   const acceptedWithActivation=activateAfterMail&&result.status==='mail_accepted';
   const confirmed=acceptedWithActivation&&result.activation==='enabled';
   const kind=(!acceptedWithActivation||confirmed)&&['mail_accepted','received','saved_locally'].includes(result.status)?'ok':'problem';
   const activation=acceptedWithActivation?' '+I18n.text(confirmed?
    'Portal-adgang er aktiveret.':'Aktiveringen er ikke bekræftet. Vælg Næste for at tjekke adgangen, før du sender igen.'):'';
   const contactStatus=result.contact_saved===true?' '+I18n.text('Mailadressen er gemt på forkynderen.')
    :result.contact_saved===false?' '+I18n.text('Mailadressen blev ikke gemt på forkynderen. Du kan gemme den i forkynderoversigten.'):'';
   portalInviteStatus(output,I18n.text(statusText[result.status])+activation+contactStatus,kind);
   if(result.contact_saved===true){
    await refresh({deferRender:true,preserveDrafts:true}).catch(()=>{});
    if(!form.isConnected||select.value!==chosen)return;
   }
   if(confirmed){
    const withdraw=form.querySelector('[data-publisher-access="disabled"]');
    withdraw.dataset.publisherId=chosen;
    withdraw.hidden=false;
    form.dataset.portalAccessStage='enabled';
   }
   if(!activateAfterMail&&form.dataset.portalAccessStage==='unapproved'&&['received','mail_accepted'].includes(result.status)){
    const activate=form.querySelector('[data-publisher-access="enabled"]');
    activate.dataset.publisherId=chosen;
    activate.hidden=false;
    form.dataset.portalAccessStage='ready';
   }
   output.focus();
   if(recipient!==null&&typeof result.code==='string'&&/^[0-9a-f]{64}$/.test(result.code)
      &&Number.isInteger(result.expires_at)&&result.expires_at*1000>Date.now()){
    const panel=form.querySelector('[data-publisher-invite-code]');
    const entry={code:result.code,expiresAt:result.expires_at*1000};
    portalInviteCodes.set(form,entry);
    panel.hidden=false;
    setTimeout(()=>{
     if(portalInviteCodes.get(form)!==entry)return;
     portalInviteCodes.delete(form);
     hidePortalInviteCode(form);
     panel.hidden=true;
    },Math.min(600000,entry.expiresAt-Date.now()));
   }
  }
 }catch(error){
  if(form.isConnected&&select.value===chosen){
   const hint=recipient!==null&&error.status===403?' '+I18n.text('Kontrollér valget igen. Prøv ikke at sende til en bruger med en aktiv konto.'):'';
   const busyHint=activateAfterMail&&groupIntentBusy(error)?' '+I18n.text('Ingen mail er sendt. Vælg Næste og godkend igen, når testen er færdig.'):'';
   portalInviteStatus(output,error.message+hint+busyHint,'problem');
   output.focus();
  }
 }finally{submit.disabled=false;select.disabled=false;}
});
function portalCardReceiptState(card,statuses){
 const delivered=statuses&&Object.hasOwn(statuses,card.id)?statuses[card.id]:null;
 const progress=card.haos_portal_progress;
 if(card.haos_portal_progress_unverified===true)return 'unverified';
 if(progress?.state==='retained'||progress?.state==='returned')return progress.state;
 if(delivered==='portal_received')return 'portal_received';
 return delivered==='awaiting_receipt'||card.haos_portal_publication==='unconfirmed'?'awaiting_receipt':null;
}
function portalConnectionSummary(setup,pairing,cards,statuses){
 if(!setup||setup.state!=='setup')return '';
 const lastCheck=PortalProbeDisplay.label(setup);
 const stateLabel=pairing==='paired'?'Appsene er parret':
                  pairing==='setup'?'Appsene er ikke parret endnu':'Parringen er ikke bekræftet';
 const counts=Object.create(null);
 let date='';
 for(const card of Array.isArray(cards)?cards:[]){
  const receipt=portalCardReceiptState(card,statuses);
  if(!receipt)continue;
  counts[receipt]=(counts[receipt]||0)+1;
  const stamp=card.haos_portal_progress?.date;
  if((receipt==='retained'||receipt==='returned')&&typeof stamp==='string'&&
      /^\d{4}-\d{2}-\d{2}$/.test(stamp)&&stamp>date)date=stamp;
 }
 const incomplete=(counts.awaiting_receipt||0)+(counts.unverified||0);
 return `<section class="settingsSection" data-portal-connection-summary aria-label="${ui('Status for Portal')}">
  <p><strong>${ui(stateLabel)}</strong></p>
  ${date?`<p>${ui('Seneste bekræftede gennemgang eller aflevering')}: ${esc(fmt(date))}</p>`:
    `<p>${ui('Ingen bekræftet gennemgang eller aflevering at vise.')}</p>`}
  ${incomplete?`<p>${ui('Kort med ubekræftet status')}: <strong>${incomplete}</strong>.
   ${ui('Afstem kortkvitteringerne i Distrikter, før du prøver igen.')}</p>`:''}
  ${pairing==='paired'&&Number.isSafeInteger(setup.waiting_invitation_attempts)&&setup.waiting_invitation_attempts>0?
   `<p class="hint" data-portal-invitation-waiting>${ui('Ventende invitationsforsøg')}: <strong>${setup.waiting_invitation_attempts}</strong>.
   ${ui('Tallet er fra da siden blev hentet. Det bekræfter ikke afsendelse eller levering.')}</p>`:''}
  ${!lastCheck&&setup.can_test_connection===true?`<p>${ui('Ingen frisk forbindelsestest. Brug Test forbindelsen nedenfor.')}</p>`:''}
 </section>`;
}
function portalCardDeliverySettings(cards, statuses){
 if(!Array.isArray(cards))return '';
 const sections=[
  ['awaiting_receipt','Afventer kvittering fra Portal',[]],
  ['unverified','Kvitteringen kunne ikke bekræftes',[]],
  ['portal_received','Portal har modtaget kortet',[]],
  ['retained','Portal: gennemgået, kort beholdt',[]],
  ['returned','Portal: aflevering bekræftet',[]]
 ];
 const byStatus=new Map(sections.map(item=>[item[0],item[2]]));
 for(const card of cards){
  const progress=card.haos_portal_progress;
  const status=portalCardReceiptState(card,statuses);
  const verified=status==='retained'||status==='returned';
  if(!status)continue;
  const date=verified&&status===progress.state&&progress.date?` · ${esc(fmt(progress.date))}`:'';
  byStatus.get(status).push(`<li>${esc(card.number||card.name)}${date}</li>`);
 }
 const groups=sections.filter(([, ,rows])=>rows.length).map(([key,label,rows])=>
  `<div data-portal-receipt-state="${key}"><h4>${ui(label)} <span class="badge">${rows.length}</span></h4><ul>${rows.join('')}</ul></div>`);
 if(!groups.length)return '';
 const incomplete=byStatus.get('awaiting_receipt').length||byStatus.get('unverified').length;
 return `<section class="settingsSection" data-portal-card-delivery aria-labelledby="portalCardDeliveryHeading">
 <h3 id="portalCardDeliveryHeading">${ui('Digitale kortkvitteringer')}</h3>
 ${incomplete?`<p class="hint">${ui('En manglende kvittering betyder ikke, at overførslen mislykkedes. Kontrollér kortets status, før du prøver igen.')}</p>`:''}
 <p class="hint">${ui('Kvitteringen viser, at Portal har modtaget kortet. Den viser ikke, om forkynderen har åbnet det.')}</p>
 ${groups.join('')}</section>`;
}
function portalFixtureProposalInbox(cfg){
 const setup=cfg.portal_setup;
 // This form only controls local setup, never a paired installation.
 if(!setup||!['disabled','setup'].includes(setup.state))return '';
 return Array.isArray(cfg.fixture_proposal_inbox)?`<section class="settingsSection" data-fixture-proposal-inbox>
 <h3>${ui('Fiktive forslag modtaget i Desktop')}</h3>
 <p class="hint">${ui('Kun en modtagelseskvittering. Ingen personer er oprettet eller godkendt.')}</p>
 <ul>${(cfg.fixture_proposal_review||cfg.fixture_proposal_inbox).map(row=>{
 const match=row.matches||[];
 const statuses={reject:'Fiktivt forslag afvist.',existing:'Fiktivt match er registreret.',new_name:'Fiktivt nyt navn er registreret.'};
 const attributes=`data-proposal="${esc(row.proposal_id||'')}" data-digest="${esc(row.digest||'')}"`;
 return `<li><strong>${esc(row.name)}</strong> · ${esc(row.reason)}${row.action&&Object.hasOwn(statuses,row.action)?
  `<p>${ui(statuses[row.action])}</p>`:row.proposal_id?`
  <div class="settingsFields">
  ${match.length?`<form data-fixture-decision="existing" ${attributes}><label class="settingsField">${ui('Eksakt match i samme gruppe')}
  <select name="publisher_id" required><option value="">${ui('Vælg en person')}</option>${match.map(person=>`<option value="${esc(String(person.id))}">${esc(person.name)}</option>`).join('')}</select>
  </label><button>${ui('Registrér fiktivt match')}</button></form>`:''}
  <form data-fixture-decision="new_name" ${attributes}><label class="settingsField">${ui('Nyt entydigt testnavn')}
  <input name="new_name" required maxlength="100" autocomplete="off"></label><button>${ui('Registrér nyt testnavn')}</button></form>
  <form data-fixture-decision="reject" ${attributes}><button>${ui('Afvis fiktivt forslag')}</button></form></div>`:''}</li>`;
 }).join('')}</ul>
 <p class="hint" role="status" data-fixture-decision-status></p>
 </section>`:'';
}
function portalCardStartupDiagnosis(reason){
 // Render only known startup outcomes. A successful connection probe is
 // not a successful card check, and none of these implies a bad passkey.
 return new Map([
  ['witness-access-refused','Dataversionskontrollen afviste Desktops adgang til kortkontrollen. Kontrollér kortopsætningen, ikke brugerens adgangsnøgle.'],
  ['witness-route-missing','Dataversionskontrollen svarede, men dens kortfunktion var ikke tilgængelig. Kontrollér, at den opsatte kontrol understøtter kort.'],
  ['witness-pair-conflict','Kortversionerne blev ikke accepteret sammen. Nulstil ikke kortlagrene eller parringen.'],
  ['witness-rate-limit','Dataversionskontrollen fik for mange forespørgsler. Vent med at gentage testen.'],
  ['witness-connection-failed','Desktop kunne ikke få svar fra dataversionskontrollen for kort. Kontrollér netforbindelsen.'],
  ['witness-http-unconfirmed','Dataversionskontrollen svarede med en fejl. Søg efter LTM-CARD-VERSION i Desktop-loggen.'],
  ['witness-response-format','Dataversionskontrollen svarede i et uventet format. Kontrollér, at kortkontrollen peger på den rigtige tjeneste.'],
  ['witness-state-unconfirmed','Dataversionskontrollen bekræftede ikke de gemte kortversioner. Behold kortlagrene og parringen, og kontrollér Desktop-loggen.']
 ]).get(reason)||null;
}
function portalSetupSettings(cfg,{location='legacy'}={}){
 const onPortal=location==='portal', onSettings=location==='settings';
 const setup=cfg.portal_setup;
 // This form only controls local setup, never a paired installation.
 if(!setup||!['disabled','setup'].includes(setup.state))return '';

 if(onSettings)return `<section class="settingsSection" data-portal-general-toggle>
 <h3>${ui('LTM Portal')}</h3>
 ${setup.state==='disabled'
 ?`<form id="portalEnableForm"><button type="submit">${ui('Aktivér Portal')}</button></form>`
 :`<form id="portalDisableForm"><button type="submit">${ui('Sæt lokal Portalopsætning på pause')}</button></form>`}
 </section>`;

 const setupActive=setup.state==='setup';
 const localDeployment=setupActive?{
  not_configured:'Denne HAOS-beta har endnu ingen lokal installationsopsætning.',
  configured:'Den lokale HAOS-opsætning er gemt.',
  invalid:'HAOS-opsætningen kan ikke læses. Den eksisterende konfiguration er ikke ændret.'
 }[state.haos_deployment_state]:null;
 const startupTransport=setupActive?{
  checking:'Desktop prøver at få kontakt til Portal.',
  verified:'Transportforbindelsen blev bekræftet ved opstart. Kort synkroniseres ikke endnu.',
  unverified:'Transportforbindelsen kunne ikke bekræftes ved opstart.'
 }[state.haos_transport_at_startup]:null;
 const startupVersion=setupActive?{
  not_configured:'Den uafhængige kontrol af dataversion er ikke sat op endnu.',
  waiting_for_portal:'Dataversionerne er ikke kontrolleret, fordi Portal ikke svarer.',
  verified:'Dataversionerne på begge apps blev bekræftet ved opstart.',
  unverified:'Dataversionerne kunne ikke bekræftes ved opstart.'
 }[state.haos_data_version_at_startup]:null;
 const startupInvitations=setupActive?{
  verified:'Portalens invitationsmodtager var tilgængelig ved opstart. Ingen invitation er sendt.',
  unverified:'Portal svarede ved opstart, men invitationsmodtageren kunne ikke bekræftes.'
 }[state.haos_invitation_at_startup]:null;
 const startupCards=onPortal&&setup.state==='setup'?{
  not_configured:'Kortforbindelsen er ikke klargjort. Behold parringen og adgangsnøglen.',
  unverified:'Kortdata kunne ikke bekræftes ved opstart. Login kan stadig virke.',
  verified_baseline:'Kortlagrenes startversion blev bekræftet. Det er ikke en test af kortlisterne.',
  verified_read_only:'De gemte kortdata kunne læses ved opstart. Det er ikke en test af kortlisterne.'
 }[state.haos_card_startup]:null;
 const cardReason=onPortal&&setup.state==='setup'&&state.haos_card_startup==='unverified'
  ?portalCardStartupDiagnosis(state.haos_card_startup_reason):null;
 const cardHelp=onPortal&&setup.state==='setup'&&['unverified','not_configured'].includes(state.haos_card_startup)
  ?'<p class="hint" data-portal-card-help>'+ui('Kontrollér, at begge Beta-apps kører. Hvis forbindelsestesten svarer, men kortlisterne stadig fejler, så se efter LTM-CARD i appenes log. Opret ikke en ny invitation for at løse kortfejlen.')+'</p>':'';
 const cardDiagnosis=cardReason?'<p class="hint" data-portal-card-diagnosis>'+ui(cardReason)+'</p>':'';
 const pairingReviewed=setup.first_pairing_reviewed===true;
 const firstPairing=onPortal&&(state.haos_pairing_state==='setup'||state.haos_pairing_state==='unconfirmed'&&setup.can_stage_first_pairing===true)
  &&typeof setup.desktop_setup_fingerprint==='string'
  &&/^[a-f0-9]{64}$/.test(setup.desktop_setup_fingerprint)?`<section class="settingsSection" data-desktop-pairing-identity>
  <h3>${ui('Første parring')}</h3><p class="hint">${ui('Brug dette offentlige fingeraftryk, når Portal skal godkende Desktop. Kontrollér Portalens eget fingeraftryk separat. Visningen ændrer ikke parringen.')}</p>
  <p><code style="overflow-wrap:anywhere">${esc(setup.desktop_setup_fingerprint)}</code></p>
  ${portalFirstPairingWitness(setup)}
  <ol aria-label="${ui('Trin for første parring')}">
   <li data-first-pairing-step="review"${pairingReviewed?'':' aria-current="step"'}>${ui('Kontrollér Portalens offentlige fingeraftryk i Portal, og gem det her i Desktop.')}</li>
   <li data-first-pairing-step="portal"${pairingReviewed?' aria-current="step"':''}>${ui('Indtast Desktops offentlige fingeraftryk i Portal, og godkend parringen dér.')}</li>
   <li>${ui('Når Portal viser, at den venter på Desktop, skal du genstarte Desktop, før de 90 sekunder udløber.')}</li>
  </ol>
  ${pairingReviewed?`<p class="hint" data-first-pairing-reviewed>${ui('Fingeraftrykket er gemt i Desktop. Fortsæt i Portal. Appsene er ikke parret endnu.')}</p>`:''}
  ${setup.can_stage_first_pairing===true?(securePortalMailEntry()?`<form id="portalFirstPairingForm" method="post">
   <label for="portalPeerPin">${ui('Portalens offentlige fingeraftryk')}</label>
   <input id="portalPeerPin" name="portal_pin" type="text" minlength="64" maxlength="64" pattern="[a-f0-9]{64}" required autocomplete="off" spellcheck="false">
   <label><input name="portal_pin_confirmed" type="checkbox" required> ${ui('Jeg har kontrolleret fingeraftrykket i Portalens egen visning.')}</label>
   <button type="submit">${ui('Gem til næste Desktop-opstart')}</button>
   <p role="status" data-first-pairing-result></p>
   </form>`:`<p class="hint">${ui('Brug den beskyttede lokale Desktop-adresse til at gemme Portalens fingeraftryk.')}</p>`):''}
  </section>`:'';

 const last=ui(PortalProbeDisplay.label(setup));
 const pause=`<p id="portalPauseScope" class="hint">${ui('Pausen gælder kun opsætningen på denne enhed. Den gemte adresse og lokale kort bevares. Det er ikke et nødstop for Portal.')}</p>
 <form id="portalDisableForm"><button type="submit" aria-describedby="portalPauseScope">${ui('Sæt lokal Portalopsætning på pause')}</button></form>`;
 const heading=onPortal?`<h2 id="settings-portal-title">${ui('Forbind Desktop og Portal')}</h2>`:
  `<h3 id="settings-portal-title">${ui('LTM Portal')}</h3>`;
 const connectionControls=`<form id="portalAddressForm"><div class="settingsField"><label for="portalBrowserOrigin">${ui('Portaladresse')}</label>
 <input id="portalBrowserOrigin" name="origin" type="url" autocomplete="off" maxlength="255" value="${esc(setup.origin||'')}" required>
 <button type="submit">${ui('Gem Portaladresse')}</button>
 ${onPortal&&setup.provisioned_origin&&setup.provisioned_origin!==setup.origin?`<button type="button" data-use-provisioned-portal-origin>${ui('Brug den parrede Portaladresse')}</button>`:''}</div></form>
 ${setup.can_test_connection===true?`<button type="button" data-portal-connection-test aria-describedby="portalConnectionTestScope">${ui('Test forbindelsen mellem Desktop og Portal')}</button>
 <p id="portalConnectionTestScope" class="hint">${ui('Testen tjekker kun forbindelsen mellem appsene. Den tjekker ikke invitationer, login eller om Portal kan hente Mine distrikter, Ledige kort eller Min gruppe.')}</p>
 ${onPortal&&setup.can_test_card_connection===true?`<button type="button" data-portal-connection-test data-portal-check-cards aria-describedby="portalCardCheckScope">${ui('Kontrollér kortforbindelsen nu')}</button>
 <p id="portalCardCheckScope" class="hint">${ui('Kontrollerer de gemte kortversioner i begge apps uden genstart. Ingen kort eller lån ændres.')}</p>
 <button type="button" data-portal-copy-diagnostics aria-describedby="portalDiagnosticsHelp">${ui('Kopiér kortdiagnostik')}</button>
 <p id="portalDiagnosticsHelp" class="hint">${ui('Kun teknisk status fra Desktop, ingen kortdata eller nøgler.')}</p>
 <p class="hint" role="status" data-portal-diagnostics-status></p>
 <textarea data-portal-diagnostics-report readonly hidden rows="7" aria-label="${ui('Kortdiagnostik')}"></textarea>`:''}
 ${onPortal&&setup.can_test_account_connection===true?`<button type="button" data-portal-connection-test data-portal-check-accounts aria-describedby="portalAccountCheckScope">${ui('Kontrollér kontoversionerne nu')}</button>
 <p id="portalAccountCheckScope" class="hint">${ui('Kontrollerer de gemte kontoversioner i begge apps. Den åbner ikke Portal eller frigiver kort.')}</p>`:''}
 <p class="hint" role="status" data-portal-connection-result>${last}</p>`:''}${!onPortal&&setup.can_preview_publisher===true?portalPublisherPreview(setup):''}`;
 return `<section class="${onPortal?'panel portalAdminConnection':'settingsSection'}" id="settings-portal" aria-labelledby="settings-portal-title">
 ${heading}${onPortal?portalConnectionSummary(setup,state.haos_pairing_state,state.cards,state.portal_card_delivery):''}${firstPairing}${localDeployment?`<p class="hint" role="status">${ui(localDeployment)}</p>`:''}${startupTransport?`<p class="hint" role="status">${ui(startupTransport)}</p>`:''}${startupVersion?`<p class="hint" role="status">${ui(startupVersion)}</p>`:''}${startupInvitations?`<p class="hint" role="status">${ui(startupInvitations)}</p>`:''}${startupCards?`<p class="hint" role="status" data-portal-card-startup>${ui(startupCards)}</p>`:''}${cardDiagnosis}${cardHelp}${setup.state==='disabled'?
 `<p class="hint" role="status">${ui('Portal er slået fra i Desktop.')}</p>
 ${onPortal?'':`<form id="portalEnableForm"><button type="submit">${ui('Aktivér Portal')}</button></form>`}`:
 `<p class="hint">${ui(Workspace.portalPairingLabel())}</p>
 ${onPortal?'':pause}
 ${connectionControls}`}</section>`;
}
function repaintPortalSetupAfterSave(form,origin,generation){
 // The normal save loads the accepted state but protects in-page forms
 // while they are busy. Repaint only after this exact form is done.
 if(!form.isConnected||origin!==page||generation!==openDialog.generation)return;
 delete form.dataset.saving;
 if(!PendingSaves.protectedDraft())render();
}
function syncPortalConnectionAddress(address){
 const output=address.closest('#settings-portal')?.querySelector('[data-portal-connection-result]');
 if(!output)return;
 if(address.value.trim()!==address.defaultValue.trim()){
  PortalProbeDisplay.cancel(output);
  output.dataset.unsavedPortalAddress='';
  output.textContent=I18n.text('Gem Portaladressen, før du tester forbindelsen.');
 }else if(Object.hasOwn(output.dataset,'unsavedPortalAddress')){
  delete output.dataset.unsavedPortalAddress;
  output.textContent='';
 }
}
async function testPortalConnection(button){
 const panel=button.closest('#settings-portal');
 const output=panel?.querySelector('[data-portal-connection-result]');
 if(!output||button.disabled||portalConnectionCheck)return;
 const address=panel.querySelector('#portalBrowserOrigin');
 const addressChanged=()=>address&&address.value.trim()!==address.defaultValue.trim();
 const saveFirst=()=>{output.textContent=I18n.text('Gem Portaladressen, før du tester forbindelsen.');};
 PortalProbeDisplay.cancel(output);
 if(addressChanged()){saveFirst();return;}
 const began=PortalProbeDisplay.clock(),limit=PortalProbeDisplay.ttl;
 button.disabled=true;
 output.textContent=I18n.text('Tester Portalforbindelsen…');
 const stillCurrent=()=>button.isConnected&&output.isConnected;
 let finish;
 portalConnectionCheck=new Promise(resolve=>{finish=resolve;});
 try{
  const checkCards=button.hasAttribute('data-portal-check-cards');
  const checkAccounts=button.hasAttribute('data-portal-check-accounts');
  const result=await (await api('/api/portal/connection-test',checkCards?{check_cards:true}:checkAccounts?{check_accounts:true}:{})).json();
  if(!stillCurrent())return;
  if(addressChanged()){saveFirst();return;}
  const messages={
   verified:'Seneste test: Portal svarede Desktop sikkert. Testen ændrer ikke synkroniseringen.',
   fixture_quarantined:'Portal svarede sikkert. Synkronisering er stadig slået fra.',
   unverified:'Den sikre Portalforbindelse kunne ikke bekræftes.',
   unreachable:'Midlertidigt offline. Portal svarede ikke. Prøv igen senere.',
   unavailable:'Forbindelsestest er ikke tilgængelig.',
   busy:'En forbindelsestest kører allerede.',
  };
  const status=result?.result?.transport;
  output.textContent=I18n.text(result?.ok===true&&Object.hasOwn(messages,status)?messages[status]:messages.unavailable);
  if(checkAccounts&&result?.ok===true&&status==='verified'){
   output.textContent=I18n.text(result.result.accounts==='verified'
    ?'Kontoversionerne er bekræftet. Kontrollen bekræfter ikke tilbagekaldt adgang eller afstemte kort.'
    :'Appsene kunne nå hinanden, men kontoversionerne kunne ikke bekræftes.');
  }
  if(checkCards&&result?.ok===true&&status==='verified'){
   const cards=result.result.cards;
   const messages=new Map([
    ['verified_baseline','Kontrollen bekræftede begge kortlagres startversion. Den tester ikke et bestemt kort eller en kortliste.'],
    ['verified_read_only','Kontrollen bekræftede de gemte kortversioner. Den tester ikke et bestemt kort eller en kortliste.'],
    ['not_configured','Kortforbindelsen er ikke klargjort. Behold parringen og adgangsnøglen.'],
    ['unverified','Appsene kunne nå hinanden, men kortversionerne kunne ikke bekræftes.'],
   ]);
   output.textContent=I18n.text(messages.get(cards)||'Kortversionerne blev ikke kontrolleret.');
   const reason=cards==='unverified'?portalCardStartupDiagnosis(result.result.card_reason):null;
   if(reason)output.textContent+=' '+I18n.text(reason);
  }
  if(result?.ok===true&&['verified','unverified','unreachable','fixture_quarantined'].includes(status))
   PortalProbeDisplay.mount(output,{wall:began.wall+limit,mono:began.mono+limit});
 }catch(error){
  if(stillCurrent()){if(addressChanged())saveFirst();else I18n.errorContent(output,error);}
 }finally{
  portalConnectionCheck=null;
  finish();
  if(stillCurrent())button.disabled=false;
 }
}
function useProvisionedPortalOrigin(button){
 if(page!=='Portal'||!ProfilesUI.pageAllowed('Portal'))return;
 const setup=state.settings?.portal_setup;
 if(setup?.state!=='setup'||!setup.provisioned_origin||button.disabled)return;
 const form=button.closest('#portalAddressForm');
 const address=form?.querySelector('#portalBrowserOrigin');
 if(!address||form.dataset.saving==='yes')return;
 // Save via the existing reviewed mutation and form, never via an external
 // request or by replacing the authority recorded during installation.
 address.value=setup.provisioned_origin;
 syncPortalConnectionAddress(address);
 form.requestSubmit();
}
async function copyPortalCardDiagnostics(button){
 if(page!=='Portal'||!ProfilesUI.pageAllowed('Portal')||button.disabled)return;
 const panel=button.closest('#settings-portal');
 const output=panel?.querySelector('[data-portal-diagnostics-status]');
 const field=panel?.querySelector('[data-portal-diagnostics-report]');
 if(!output||!field)return;
 button.disabled=true;
 field.hidden=true;field.value='';
 const labels=new Map([
  ['confirmed','Seneste kortændring er bekræftet'],
  ['local-only','Gemt lokalt, ikke bekræftet'],
  ['unknown','Ukendt resultat'],
 ]);
 try{
  const result=await (await api('/api/portal/connection-test',{card_diagnostics:true})).json();
  if(!button.isConnected)return;
  const report=result?.diagnostics;
  if(result?.ok!==true||!labels.has(report?.status))throw Error();
  const status=I18n.text(labels.get(report.status));
  const content=`${I18n.text('Kortdiagnostik')}: ${status}\n${JSON.stringify(report,null,2)}`;
  field.value=content;
  try{
   await navigator.clipboard.writeText(content);
   if(button.isConnected)output.textContent=`${status}. ${I18n.text('Kortdiagnostik kopieret.')}`;
  }catch{
   if(button.isConnected){
    field.hidden=false;field.focus();field.select();
    output.textContent=`${status}. ${I18n.text('Kopiér teksten fra feltet nedenfor.')}`;
   }
  }
 }catch{
  if(button.isConnected)output.textContent=I18n.text('Kortdiagnostik kunne ikke hentes.');
 }finally{if(button.isConnected)button.disabled=false;}
}
document.addEventListener('click',event=>{
 const diagnostics=event.target.closest?.('[data-portal-copy-diagnostics]');
 if(diagnostics){event.preventDefault();void copyPortalCardDiagnostics(diagnostics);return;}
 const pairedAddress=event.target.closest?.('[data-use-provisioned-portal-origin]');
 if(pairedAddress){event.preventDefault();useProvisionedPortalOrigin(pairedAddress);return;}
 const button=event.target.closest?.('[data-portal-connection-test]');
 if(button){event.preventDefault();void testPortalConnection(button);}
});
function securePortalMailEntry(){
 // Normal Desktop rejects non-HTTP same-origin requests. Its only supported
 // trustworthy input is the explicitly owned loopback listener or tunnel.
 return window.isSecureContext===true&&window.location.protocol==='http:'&&
  window.location.hostname==='127.0.0.1';
}
const portalWitnessFields=Object.freeze({
 version_token:'Versionsnøgle til Desktop',
 version_setup_key:'Engangsnøgle til første parring',
 card_version_token:'Versionsnøgle til kort',
 directory_version_token:'Versionsnøgle til konti'
});
const portalPeerWitnessFields=Object.freeze({
 version_token:'Portalens versionsnøgle',
 card_version_token:'Portalens kortnøgle',
 directory_version_token:'Portalens kontonøgle'
});
function portalPeerWitnessOptions(){
 return `<details class="settingsField"><summary>${ui('Klargør også Portalens forbindelsesnøgler')}</summary>
  <p class="hint">${ui('Brug dette til en ny Portal, der venter på nøgler fra Desktop. Forbindelsen til Portal åbnes først ved næste opstart.')}</p>
  <label><input type="checkbox" data-portal-witness-include> ${ui('Medtag Portalens tre særskilte nøgler')}</label>
  <label class="settingsField">${ui('Kontrolleret offentligt fingeraftryk for Portal')}
   <input type="text" maxlength="64" autocomplete="off" spellcheck="false" data-portal-witness-pin></label>
  ${Object.entries(portalPeerWitnessFields).map(([field,label])=>`<label class="settingsField">${ui(label)}
   <input type="password" maxlength="43" autocomplete="new-password" spellcheck="false" autocapitalize="none" inputmode="text" data-portal-witness-key="${field}"></label>`).join('')}
 </details>`;
}
function portalFirstPairingWitness(setup){
 if(setup.can_stage_first_pairing_witness!==true)return '';
 if(!securePortalMailEntry())return `<p class="hint">${ui('Brug den beskyttede lokale Desktop-adresse til at indtaste de private forbindelsesnøgler.')}</p>`;
 const ready=setup.first_pairing_witness_ready===true;
 return `<div class="settingsField" data-first-pairing-witness>
  <h4>${ui('Private forbindelsesnøgler')}</h4>
  <p class="hint">${ui(ready?'Nøglerne er klar til første parring. De vises ikke igen.':'Brug de fire særskilte nøgler fra versionstjenestens opsætning. Kladden udløber efter en time, og gemning starter ikke parringen.')}</p>
  ${ready?'':Object.entries(portalWitnessFields).map(([field,label])=>`<label class="settingsField">${ui(label)}
   <input type="password" maxlength="43" autocomplete="new-password" spellcheck="false" autocapitalize="none" inputmode="text" data-pairing-key="${field}"></label>`).join('')}
  ${ready?'':portalPeerWitnessOptions()}
  <label><input type="checkbox" data-pairing-keys-confirm> ${ui('Jeg bekræfter ændringen af den private kladde.')}</label>
  ${ready?'':`<button type="button" data-pairing-keys-action="stage_witness">${ui('Gem private nøgler midlertidigt')}</button>`}
  <button type="button" data-pairing-keys-action="discard_witness">${ui('Ryd kladden til første parring')}</button>
  <p role="status" data-pairing-keys-result></p>
 </div>`;
}
document.addEventListener('click',async event=>{
 const button=event.target.closest('[data-pairing-keys-action]');
 const panel=button?.closest('[data-first-pairing-witness]');
 if(!panel||!securePortalMailEntry()||!panel.querySelector('[data-pairing-keys-confirm]')?.checked)return;
 const action=button.dataset.pairingKeysAction;
 if(action!=='stage_witness'&&action!=='discard_witness')return;
 const result=panel.querySelector('[data-pairing-keys-result]');
 const payload={action,confirmed:true};
 const inputs=[...panel.querySelectorAll('[data-pairing-key]')];
 const peerInputs=[...panel.querySelectorAll('[data-portal-witness-key]')];
 const peerInclude=panel.querySelector('[data-portal-witness-include]');
 const peerPin=panel.querySelector('[data-portal-witness-pin]');
 if(action==='stage_witness'){
  for(const field of Object.keys(portalWitnessFields)){
   const input=inputs.find(item=>item.dataset.pairingKey===field);
   if(!input||!(/^[A-Za-z0-9_-]{43}$/).test(input.value)){
    result.textContent=I18n.text('Indtast alle fire private nøgler.');return;
   }
   payload[field]=input.value;
  }
  if(new Set(Object.keys(portalWitnessFields).map(field=>payload[field])).size!==4){
   result.textContent=I18n.text('De fire private nøgler skal være forskellige.');return;
  }
  if(peerInclude?.checked){
   const peer=peerPin?.value,tokens={};
   if(!peer||!(/^[a-f0-9]{64}$/).test(peer)){
    result.textContent=I18n.text('Indtast det kontrollerede offentlige Portal-fingeraftryk.');return;
   }
   for(const field of Object.keys(portalPeerWitnessFields)){
    const input=peerInputs.find(item=>item.dataset.portalWitnessKey===field);
    if(!input||!(/^[A-Za-z0-9_-]{43}$/).test(input.value)){
     result.textContent=I18n.text('Indtast alle tre private Portal-nøgler.');return;
    }
    tokens[field]=input.value;
   }
   const all=[...Object.values(tokens),...Object.keys(portalWitnessFields).map(field=>payload[field])];
   if(new Set(all).size!==all.length){
    result.textContent=I18n.text('Desktop og Portal skal have forskellige nøgler.');return;
   }
   payload.portal_review={portal_pin:peer,tokens};
  }
 }
 for(const input of [...inputs,...peerInputs])input.value='';
 if(peerInclude)peerInclude.checked=false;
 if(peerPin)peerPin.value='';
 panel.querySelector('[data-pairing-keys-confirm]').checked=false;
 const buttons=[...panel.querySelectorAll('[data-pairing-keys-action]')];
 for(const item of buttons)item.disabled=true;
 try{
  const response=await(await api('/api/portal/first-pairing',payload)).json();
  if(response.state!==(action==='stage_witness'?'staged':'not_staged'))throw new Error();
  await refresh();
  saved(action==='stage_witness'?'Den private kladde er gemt.':'Den private kladde er ryddet.');
 }catch{
  result.textContent=I18n.text('Kontrollér status, før du prøver igen. Ingen nøgler vises her.');
 }finally{
  for(const field of Object.keys(portalWitnessFields))delete payload[field];
  delete payload.portal_review;
  for(const item of buttons)item.disabled=false;
 }
});
function portalMailSettings(setup){
 if(!setup?.can_manage_invite_mail)return '';
 return `<section class="panel portalAdminMail" aria-labelledby="portal-admin-mail">
   <h2 id="portal-admin-mail">${ui('Invitationsmail')}</h2>
   <p class="hint">${ui('Vis mailstatus for at se, om Desktop har overtaget. Hvis Brug eksisterende mailopsætning vises, kan du flytte opsætningen uden at sende mail.')}</p>
   <div class="actions">
    <button type="button" data-portal-mail-setting="status">${ui('Vis mailstatus')}</button>
    <button type="button" data-portal-mail-setting="use_existing" hidden>${ui('Brug eksisterende mailopsætning')}</button>
    <button type="button" data-portal-mail-setting="pause" hidden>${ui('Sæt invitationsmail på pause')}</button>
    <button type="button" data-portal-mail-setting="resume" hidden>${ui('Genoptag invitationsmail')}</button>
   </div>
   ${securePortalMailEntry()?`<div class="settingsField"><label for="portalBrevoKey">${ui('Ny Brevo-nøgle')}</label>
    <input id="portalBrevoKey" type="password" maxlength="512" autocomplete="new-password" spellcheck="false">
    <button type="button" data-portal-mail-setting="configure">${ui('Gem ny Brevo-nøgle')}</button>
    <p class="hint">${ui('Nøglen vises ikke igen. Der sendes ingen mail, når du gemmer.')}</p>
   </div>`:`<p class="hint">${ui('Åbn Desktop via en beskyttet lokal forbindelse på 127.0.0.1 for at indtaste en ny Brevo-nøgle. Eksisterende opsætning kan flyttes her uden at indtaste nøglen.')}</p>`}
   <p role="status" data-portal-mail-setting-result></p>
  </section>`;
}
document.addEventListener('click',async event=>{
 const button=event.target.closest?.('[data-portal-mail-setting]');
 if(!button||button.hidden||button.disabled)return;
 const panel=button.closest('.portalAdminMail'), action=button.dataset.portalMailSetting;
 if(!panel||!['status','use_existing','pause','resume','configure'].includes(action))return;
 const output=panel.querySelector('[data-portal-mail-setting-result]');
 const keyInput=panel.querySelector('#portalBrevoKey');
 if(action==='configure'){
  if(!securePortalMailEntry()||!keyInput)return;
  if(!/^[A-Za-z0-9_.-]{20,512}$/.test(keyInput.value)){
   output.textContent=I18n.text('Indtast en gyldig Brevo-nøgle.');
   keyInput.focus();
   return;
  }
 }
 const question={
  use_existing:'Flyt den eksisterende mailopsætning til Desktop? En eventuel pause bevares.',
  pause:'Sæt invitationsmail på pause? Tidligere invitationer tilbagekaldes ikke.',
  resume:'Genoptag invitationsmail med samme opsætning? Ingen invitation sendes nu.',
  configure:'Gem den nye Brevo-nøgle uden at sende en invitation?',
 }[action];
 if(question&&!window.confirm(I18n.text(question)))return;
 const controls=[...panel.querySelectorAll('[data-portal-mail-setting]')];
 const request=action==='configure'?{action,key:keyInput.value}:{action};
 if(keyInput)keyInput.value='';
 for(const control of controls)control.disabled=true;
 try{
  const result=await(await api('/api/portal/invite-mail-settings',request)).json();
  if(!panel.isConnected)return;
  const messages={
   legacy:'Den tidligere mailopsætning bruges stadig. Flyt den hertil med Brug eksisterende mailopsætning.',
   unconfigured:'Der er ikke gemt en mailopsætning.',
   reviewed:'Desktop styrer invitationsmail. Opsætningen er gemt uden de gamle mailfelter i Home Assistant. Ingen mail er sendt.',
   paused:result.can_resume===true&&result.can_adopt_legacy!==true
    ?'Invitationsmail er på pause. Opsætningen er gemt i Desktop og kan genoptages uden de gamle mailfelter. Ingen mail er sendt.'
    :'Invitationsmail er sat på pause. Ingen mail er sendt.',
  };
  if(!Object.hasOwn(messages,result.mode))throw new Error(I18n.text('Portal kunne ikke bekræfte ændringen.'));
  output.textContent=I18n.text(messages[result.mode]);
  panel.querySelector('[data-portal-mail-setting="use_existing"]').hidden=result.mode!=='legacy'&&result.can_adopt_legacy!==true;
  panel.querySelector('[data-portal-mail-setting="pause"]').hidden=!['legacy','reviewed'].includes(result.mode);
  panel.querySelector('[data-portal-mail-setting="resume"]').hidden=result.mode!=='paused'||result.can_resume!==true;
  if(action!=='status'){
   const invite=document.getElementById('portalPublisherPreviewForm');
   if(invite){
    clearPortalMail(invite);
    const ordinary=invite.querySelector('[data-publisher-confirm]:not([data-send-invite-mail])');
    ordinary.hidden=true;
    delete ordinary.dataset.permit;
   }
  }
 }catch(error){if(panel.isConnected)output.textContent=error.message;}
 finally{for(const control of controls)control.disabled=false;}
});
const PORTAL_ORIGIN_NAMES=Object.freeze({
 off:'Slået fra',local:'Privat adgang',public:'Offentlig adresse med invitation',unavailable:'Ikke tilgængelig',
});
function portalOriginResultValid(result){
 return Number.isSafeInteger(result?.generation)&&result.generation>=0&&Array.isArray(result.eligible)
  &&result.eligible.every(mode=>['off','local','public'].includes(mode))
  &&result.eligible.includes(result.mode)&&result.eligible.includes('off')
  &&Object.hasOwn(PORTAL_ORIGIN_NAMES,result.active)
  &&(!Object.hasOwn(result,'local_adopted')||typeof result.local_adopted==='boolean')
  &&(result.local_adopted!==true||result.eligible.length===2&&result.eligible.includes('off')&&result.eligible.includes('local'));
}
function portalOriginStatusText(result){
 return I18n.format('Ønsket adgang: {mode}. Aktiv adgang: {active}.',
  {mode:I18n.text(PORTAL_ORIGIN_NAMES[result.mode]),active:I18n.text(PORTAL_ORIGIN_NAMES[result.active])});
}
function portalOriginSettings(setup){
 if(!setup?.can_manage_origin)return '';
 return `<section class="panel" data-portal-origin-policy aria-labelledby="portal-admin-origin">
 <h2 id="portal-admin-origin">${ui('Hvor Portal kan åbnes')}</h2>
 <p class="hint">${ui('Kun de adgangsveje, der er klargjort på denne Portal, kan vælges. En offentlig adresse kræver stadig en invitation og adgangsnøgle.')}</p>
 <p class="hint">${ui('Hent adgangsstatus for at se dine muligheder. Hvis offentlig adgang ikke kan vælges, skal installatøren først klargøre betatunnelen. Kontrollér Aktiv adgang efter gemning.')}</p>
 <div class="actions">
  <button type="button" data-portal-origin-action="status">${ui('Hent adgangsstatus')}</button>
  <label for="portalOriginMode">${ui('Ønsket adgang')}</label>
  <select id="portalOriginMode" disabled></select>
  <button type="button" data-portal-origin-action="save" disabled>${ui('Gem Portaladgang')}</button>
  <button type="button" data-portal-origin-action="adopt-local" hidden disabled>${ui('Flyt privat adgang til Desktop og slå den fra')}</button>
 </div>
 <p class="hint" role="status" data-portal-origin-status></p>
 </section>`;
}
document.addEventListener('click',async event=>{
 const button=event.target.closest?.('[data-portal-origin-action]');
 if(!button||button.disabled)return;
 const panel=button.closest('[data-portal-origin-policy]');
 if(!panel)return;
 const select=panel.querySelector('#portalOriginMode');
 const save=panel.querySelector('[data-portal-origin-action="save"]');
 const status=panel.querySelector('[data-portal-origin-action="status"]');
 const adoption=panel.querySelector('[data-portal-origin-action="adopt-local"]');
 const output=panel.querySelector('[data-portal-origin-status]');
 const adopting=button.dataset.portalOriginAction==='adopt-local';
 const saving=adopting||button.dataset.portalOriginAction==='save';
 const generation=Number(select.dataset.generation);
 const previous=adopting?'off':select.value;
 const confirmation=adopting?'Flyt styringen af privat adgang til Desktop og slå adgangen fra nu? Du kan tænde privat adgang igen fra Desktop.':
  'Skift, hvor Portal kan åbnes? Kort og adgangsnøgler bliver bevaret.';
 if(saving&&(!Number.isSafeInteger(generation)||generation<0||!Object.hasOwn(PORTAL_ORIGIN_NAMES,previous)
  ||previous==='unavailable'||!window.confirm(I18n.text(confirmation))))return;
 status.disabled=true;select.disabled=true;save.disabled=true;if(adoption)adoption.disabled=true;
 try{
  const request=saving?{action:'configure',mode:previous,generation}:{action:'status'};
  if(adopting)request.adopt_local=true;
  let result=await(await api('/api/portal/origin-policy',request)).json();
  if(!panel.isConnected)return;
  if(!portalOriginResultValid(result))throw Error(I18n.text('Portal kunne ikke bekræfte ændringen.'));
  if(saving&&(result.mode!==result.active||adopting)){
   output.textContent=I18n.text('Ønsket adgang er gemt. Kontrollerer, om den er aktiv …');
   await new Promise(resolve=>setTimeout(resolve,500));
   if(!panel.isConnected)return;
   try{
    const observed=await(await api('/api/portal/origin-policy',{action:'status'})).json();
    if(!portalOriginResultValid(observed)||observed.generation<result.generation)throw Error();
    result=observed;
   }catch{
    if(panel.isConnected)output.textContent=I18n.text('Ønsket adgang er gemt, men aktiv adgang kunne ikke bekræftes. Hent adgangsstatus igen.');
    return;  // Never resend an acknowledged change or treat the old state as current.
   }
   if(!panel.isConnected)return;
  }
  select.replaceChildren(...['off','local','public'].filter(mode=>result.eligible.includes(mode)).map(mode=>{
   const option=document.createElement('option');
   option.value=mode;option.textContent=I18n.text(PORTAL_ORIGIN_NAMES[mode]);
   return option;
  }));
  select.value=result.mode;
  select.dataset.generation=String(result.generation);
  select.disabled=false;save.disabled=false;
  if(adoption){
   const canAdopt=result.local_adopted!==true&&result.eligible.length===2&&result.eligible.includes('local');
   adoption.hidden=!canAdopt;
   adoption.disabled=!canAdopt;
  }
  const owner=result.local_adopted===true
   ?'Desktop har overtaget privat Portaladgang. Den offentlige tunnel er ikke flyttet.'
   :result.local_adopted===false
    ?(result.eligible.includes('public')
       ?'Den offentlige forbindelse er ikke omfattet af Desktops overtagelse af privat adgang.'
       :'Desktop har ikke bekræftet overtagelse af privat adgang. Behold de gamle HA-felter indtil da.')
    :null;
  output.textContent=portalOriginStatusText(result)+(owner?' '+I18n.text(owner):'');
 }catch(error){if(panel.isConnected)output.textContent=error.message;}
 finally{if(panel.isConnected)status.disabled=false;}
});
function portalSuggestionSettings(cfg,inPortal=false){
 if(cfg.portal_setup?.state!=='setup'||typeof ProfilesUI==='undefined'||
    !ProfilesUI.pageAllowed(inPortal?'Portal':'Indstillinger')||
    !ProfilesUI.canAction?.('settings.save'))return '';
 return `<section class="${inPortal?'panel':'settingsSection'}" aria-labelledby="portal-suggestions-heading">
   ${inPortal?'<h2 id="portal-suggestions-heading">':'<h3 id="portal-suggestions-heading">'}${ui('Kortforslag i Daglig brug')}${inPortal?'</h2>':'</h3>'}
   <form id="portalSuggestionSettings">
    <div class="settingsField"><label for="portalSuggestionLimit">${ui('Antal kortforslag til Portal')}</label>
    <input id="portalSuggestionLimit" name="portal_suggestion_limit" type="number" min="0" max="15" step="1" required value="${esc(String(cfg.portal_suggestion_limit??3))}">
    <p class="hint">${ui('Vælg 0 for at skjule forslag til Portal. Papirmappens minimum bevares.')}</p></div>
    <button type="submit">${ui('Gem indstillinger')}</button>
   </form>
  </section>`;
}
function portalAdminPage(){
 if(!ProfilesUI.pageAllowed('Portal'))return '';
 const cfg=state.settings, setup=cfg.portal_setup;
 if(!setup||!['disabled','setup'].includes(setup.state))return '';
 if(setup.state==='disabled')return `<div class="portalAdminGrid" data-portal-admin-page>${portalSetupSettings(cfg,{location:'portal'})}</div>`;
 const people=setup.can_preview_publisher===true?portalPublisherPreview(setup,{inPortalAdmin:true}):'';
 return `<div class="portalAdminGrid" data-portal-admin-page>
  <div class="portalAdminOverview">
   <p>${ui('Her styrer du Portalens forbindelse, adgang og invitationsmail. Brug kun Home Assistant til at opdatere eller genstarte appsene og til den første tekniske opsætning.')}</p>
  </div>
  ${portalSetupSettings(cfg,{location:'portal'})}
  ${portalOriginSettings(setup)}
  ${portalSuggestionSettings(cfg,true)}
  <section class="panel portalAdminPeople" aria-labelledby="portal-admin-people">
   <h2 id="portal-admin-people">${ui('Invitationer og adgang')}</h2>
   ${people||`<p class="hint">${ui('Invitationer kan først administreres, når den lokale opsætning er klar og der er en forkynder i en tjenestegruppe.')}</p>`}
  </section>
  ${portalMailSettings(setup)}
  ${portalFixtureProposalInbox(cfg)}
 </div>`;
}
function settingsPage(){
 const cfg=state.settings,historyYears=cfg.history_years??2;
 Workspace.normalizeSettingsSection();
 if(Navigation.settingsSection==='usage')return UsageStatsUI.html();
 return `${typeof ProfilesUI!=='undefined'?ProfilesUI.settings():''}<div class="settingsGrid"><section class="panel"><h2 id="settings-general">${ui('Menighedstilpasning')}</h2><p class="hint">${ui('Tilpas navne og arbejdsgange til menigheden. Ændringerne påvirker ikke eksisterende data.')}</p>
${typeof DeskScheduleUI!=='undefined'?DeskScheduleUI.settings():''}
${Workspace.separatePortalSettings()?portalSetupSettings(cfg,{location:'settings'}):''}
${portalSuggestionSettings(cfg)}
<form id="settingsForm"><section class="settingsSection"><div class="settingsField"><label for="settingsCongregation">${ui('Menighedens navn')}</label><input id="settingsCongregation" name="congregation" value="${esc(cfg.congregation)}"></div></section>

<section class="settingsSection"><h3>${ui('Udlevering')}</h3><div class="settingsField"><label for="publisherSuggestionLimit">${ui('Antal ofte valgte forkyndere')}</label><input id="publisherSuggestionLimit" name="publisher_suggestion_limit" type="number" min="0" max="15" step="1" required value="${esc(cfg.publisher_suggestion_limit??5)}"><p class="hint">${ui('Vælg 0 for at skjule forslagene ved udlevering.')}</p></div><label class="check"><input name="require_revision" type="checkbox" ${cfg.require_revision?'checked':''}> ${ui('Kræv bekræftet print før udlevering')}</label></section><section class="settingsSection"><h3>${ui('Vejledende distriktskort pr. forkynder')}</h3><p class="hint">${ui('Tallene er lokale forslag og blokerer aldrig en udlevering. Ved flere roller bruges det højeste antal.')}</p><div class="guidanceSettings">${publisherGuidanceRoles.map(([role,label])=>`<label for="guide_${role}">${ui(label)}</label><input id="guide_${role}" name="guide_${role}" type="number" min="0" max="100" step="1" required value="${esc(cfg.publisher_card_guidance?.[role]??publisherGuidanceDefaults[role])}">`).join('')}</div></section><section class="settingsSection"><h3>${ui('Kortplaceringer og mappe')}</h3><input type="hidden" name="folder_mode_present" value="yes"><label class="check"><input id="settingsFolderEnabled" name="folder_enabled" type="checkbox" ${cfg.folder_enabled===false?'':'checked'}> ${ui('Vi bruger en mappe til ledige distriktskort')}</label><p class="hint">${ui('Slå fra, hvis I kun bruger Hjemme og Ude. Eksisterende mappeplaceringer bevares og kan vises igen, hvis mappen aktiveres senere. Kontrollér hvor de fysiske kort ligger.')}</p><fieldset id="folderWorkflowOptions" ${cfg.folder_enabled===false?'disabled hidden':''}><legend>${ui('Fordeling til mappen')}</legend><div class="settingsFields"><div class="settingsField"><label for="settingsFolderMinimum">${ui('Minimum kort i mappen')}</label><input id="settingsFolderMinimum" name="folder_minimum" type="number" min="0" max="1000" value="${cfg.folder_minimum}" required></div>
<div class="settingsField"><label for="settingsRuralMode">${ui('By / land i mappen')}</label><select id="settingsRuralMode" name="rural_mode" aria-describedby="settingsRuralModeHint"><option value="auto" ${cfg.rural_mode==='auto'?'selected':''} data-ui="Automatisk by/land-fordeling">${esc(I18n.text('Automatisk by/land-fordeling'))}</option><option value="manual" ${cfg.rural_mode==='manual'?'selected':''} data-ui="Vælg minimum landkort selv">${esc(I18n.text('Vælg minimum landkort selv'))}</option></select><p id="settingsRuralModeHint" class="hint">${ui('Automatisk følger kortenes by/land-fordeling.')}</p></div>
<div class="settingsField"><label for="settingsRuralMinimum">${ui('Ønsket minimum landkort · ved manuel fordeling')}</label><input id="settingsRuralMinimum" name="rural_minimum" type="number" min="0" max="${cfg.folder_minimum}" value="${cfg.rural_minimum}" required></div></div></fieldset><h3>${ui('Egne navne på kortenes placering')}</h3><p class="hint">${ui('Skriv den tekst, I bruger i menigheden. Tomme felter bruger standardnavne. Navnene vises i oversigter, filtre og handlinger, men ændrer ikke registrerede udleveringer eller printformularer.')}</p><div class="workflowLabels settingsFields">${[['home','Hjemme / kassen','Kort i kassen'],['folder','I mappen','Kort i mappen'],['issued','Ude / udleveret','Udleverede distriktskort']].map(([key,label,example])=>`<label class="settingsField">${ui(label)}<input name="location_${key}" type="text" maxlength="48" placeholder="${esc(I18n.text(example))}" value="${esc(cfg.location_labels?.[key]||'')}" autocomplete="off"></label>`).join('')}</div></section><div class="actions settingsSaveActions"><button class="primary">${ui('Gem indstillinger')}</button></div></form></section>
<section class="panel"><h2 id="settings-areas">${ui('Områder')}</h2><p class="hint">${ui('Navngiv områderne efter by og land, fx Eksempelby by og Eksempelby land.')}</p>${state.areas.slice().sort((a,b)=>cmp(a.name,b.name)).map(a=>`<div class="line"><span class="areaColorName"><span class="areaColorSwatch" style="background:${areaColor(a)}" aria-hidden="true"></span>${esc(a.name)}</span><button data-action="edit-area" data-id="${a.id}">${ui('Rediger')}</button></div>`).join('')}<button data-action="edit-area">${ui('Tilføj område')}</button></section></div>
<section class="panel"><h2 id="settings-connections">${ui('Forbindelser')}</h2><p class="hint">${ui('Administrer forbindelsen til adressehentning her.')}</p>${Workspace.separatePortalSettings()?'':portalSetupSettings(cfg)}${Workspace.separatePortalSettings()?'':portalCardDeliverySettings(state.cards,state.portal_card_delivery)}${Workspace.separatePortalSettings()?'':portalFixtureProposalInbox(cfg)}${!state.profile||ProfilesUI.has('settings.manage')?`<section class="settingsSection"><h3>${ui('Ekstern datahentning')}</h3><form id="externalDataForm"><label class="check"><input name="external_data_enabled" type="checkbox" role="switch" ${cfg.external_data_enabled!==false?'checked':''}> ${ui('Tillad ekstern datahentning')}</label><p class="hint">${ui('Slå fra for at arbejde med gemte adresser og lokale kortdata uden nye adresseopslag, online kortfliser eller opdateringstjek. Automatisk adressekontrol sættes på pause. Google Drive-deling styres separat.')}</p><button class="primary">${ui('Gem indstillinger')}</button></form></section>`:''}${(!state.profile||ProfilesUI.has('settings.manage'))&&typeof AddressSourceUI.providerHTML==='function'?AddressSourceUI.providerHTML():''}${AddressSourceUI.html(true)}</section>

<section class="panel"><h2 id="settings-printing">${ui('Printprofiler')}</h2><p class="hint">${ui('Forside og IB-bagside huskes hver for sig. Mål og placering kan justeres i printdialogen.')}</p><div class="twocol settingsCards">${['front','back'].map(side=>{const p=state.settings.print_profiles?.[side];return `<div><h3>${ui(side==='front'?'Kortets forside':'IB-bagside')}</h3><p class="hint">${p?`${ui(p.mode==='data'?'Fortrykt kort · kun oplysninger':'Med titler og linjer')}<br>${p.width} × ${p.height} mm · ${ui(p.orientation==='portrait'?'højkant':'liggende')}<br>${ui('Flyt {x} mm vandret / {y} mm lodret',{x:p.x,y:p.y})}`:ui('Standardmål · endnu ingen gemt profil')}</p><button data-action="profile-mode" data-side="${side}">${ui('Indstil tryk')}</button></div>`;}).join('')}</div></section>
<section class="panel"><h2 id="settings-data">${ui('Lokale data og historik')}</h2><p class="hint">${ui('Tag en lokal sikkerhedskopi, og ryd eventuelt gammel historik.')}</p><section class="settingsSection"><h3>${ui('Sikkerhedskopi')}</h3><div class="actions"><button data-action="backup">${ui(canChooseBackupLocation()?'Gem sikkerhedskopi som…':'Hent lokal sikkerhedskopi')}</button>${canChooseBackupLocation()?`<button data-action="backup-download">${ui('Hent lokal sikkerhedskopi')}</button>`:''}</div>${TransferUI.saveHTML()}</section><section class="settingsSection"><h3>${ui('Eksport')}</h3><div class="actions"><button data-action="readable-export">${ui('Eksportér læsearkiv')}</button>${typeof TerritoryHelperExportUI!=='undefined'&&TerritoryHelperExportUI.allowed()?`<button data-action="territory-helper-export"><img src="/territory-helper-icon.webp" width="24" height="24" alt="" style="vertical-align:middle;margin-inline-end:8px">${ui("Eksportér til Territory Helper")}</button>`:''}</div></section><section class="settingsSection"><h3>${ui('Gendan eller flyt data')}</h3>${TransferUI.html()}</section><section class="settingsSection"><h3>${ui('Historik og vedligeholdelse')}</h3><form id="historySettingsForm"><div class="settingsField"><label for="historyYears">${ui('Antal år med historik')}</label><input id="historyYears" name="history_years" type="number" min="1" max="100" step="1" required value="${esc(historyYears)}"><p class="hint">${ui('Grænsen bruges ved import og manuel oprydning. Ændringen sletter ikke eksisterende historik automatisk.')}</p></div><div class="actions settingsSaveActions"><button class="primary">${ui('Gem historikperiode')}</button></div></form><div class="actions"><button data-admin="storage">${ui('Pladsforbrug · kortdata')}</button><button data-action="open-data">${ui('Vis datamappe')}</button><button data-action="cleanup">${ui('Fjern historik ældre end {years} år',{years:historyYears})}</button></div>${TransferUI.betaHTML()}<p class="hint">${ui('Oprydning fjerner kun afsluttede udlån og gennemgange før skæringsdatoen. Aktive udlån og nyere data bevares. Seneste kendte gennemgang på kortet bevares.')}</p><p class="hint">${ui('Slettede kort, IB, besøg og historik kan gendannes i 48 timer ved fejl. Derefter fjernes de fra de aktive databasefiler. Egne sikkerhedskopier kan stadig indeholde tidligere data.')}</p></section>${state.recovery.length?`<section class="settingsSection"><h3>${ui('Gendan ved fejl · kun de seneste 48 timer')}</h3>${state.recovery.map(r=>`<div class="line"><span>${esc(r.label)}<br><small>${ui('Udført af')}: ${esc(r.actor_name||I18n.text(r.actor_id?'Tidligere bruger':'Fælles login / system'))}<br>${ui('{count} poster',{count:r.count})} · ${new Date(r.at).toLocaleString('da-DK')}</small></span><div><button data-action="restore" data-id="${r.batch}">${ui('Gendan')}</button> <button class="danger" data-action="purge-recovery" data-id="${r.batch}">${ui('Slet permanent')}</button></div></div>`).join('')}</section>`:''}</section>${ShareUI.html()}`;}
let territoryScrollTop=0;
function render(){if(!state)return;if(typeof LocalBrand!=='undefined'&&(!state.profile||state.profile.permissions?.includes('settings.manage')))LocalBrand.set(state.settings?.congregation);const folderScroll=FolderSuggestions.capture();const oldTerritoryList=el('app')?.querySelector?.('.territoryCompact .tablewrap');if(oldTerritoryList)territoryScrollTop=oldTerritoryList.scrollTop;if(typeof ProfilesUI!=='undefined'&&!ProfilesUI.pageAllowed(page))page='Forside';if(page!=='Forkyndere')publisherActiveOnly=false;I18n.applyShell();if(typeof SetupUI!=='undefined')SetupUI.dispose();OverviewMap.dispose();ReportMap.dispose();GeoUI.dispose();el('nav').innerHTML=Navigation.html();el('nav').lang=I18n.language();el('congregation').innerHTML=state.settings.congregation?esc(state.settings.congregation.toUpperCase()):ui('MIN MENIGHED');const years=new Set([serviceYear(state.today),year,...state.loans.map(l=>serviceYear(l.assigned)),...state.completions.map(e=>serviceYear(e.date)),...state.visits.map(v=>serviceYear(v.date))]);el('app').innerHTML=`${page==='Forside'?'':`<div class="top"><div><h1 data-ui-title lang="${I18n.language()}">${Navigation.title()}</h1><p data-ui-subtitle lang="${I18n.language()}">${Workspace.subtitle(page)}</p></div>${((page==='Rapporter'&&reportTab==='Rapport'&&(typeof ProfilesUI==='undefined'||ProfilesUI.has('cards.view','history.view','loans.view','publishers.view')))||page==='Udleverede distriktskort')?`<label>${ui('Tjenesteår')} <select id="serviceYear">${[...years].sort((a,b)=>b-a).map(y=>`<option value="${y}" ${y===year?'selected':''}>${yearLabel(y)}</option>`).join('')}</select></label>`:''}</div>`}${typeof ProfilesUI!=='undefined'?ProfilesUI.welcome()+ProfilesUI.notice():''}${page==='Forside'&&typeof DeskScheduleUI!=='undefined'?'<div id="deskCoverSlot">'+DeskScheduleUI.coverPanel()+'</div>':''}${page==='Brugere'?ProfilesUI.adminPage():page==='Portal'?portalAdminPage():page==='Forside'&&state.profile&&!ProfilesUI.has('dashboard.view')?ProfilesUI.home():page==='Opstart'?SetupUI.page():page==='Forside'?(state.fictional_haos_sync?home():Workspace.dashboard()):page==='Vagtplan'?DeskScheduleUI.page():page==='Opgaver'?Workspace.tasks():page==='Opfølgninger'?Workspace.followups():page==='Udlevering'?home():page==='Distrikter'?territories():page==='Kortoversigt'?OverviewMap.page():page==='Udleverede distriktskort'?loans():page==='Forkyndere'?publishersPage():page==='Kortnoter'?notesList():page==='Rapporter'?reports():page==='Adresser'?addressesPage():page==='Kortopsætning'?GeoUI.page():settingsPage()}<div class="foot">LTM ${esc(state.version)} · ${ui('privat distriktsadministration')}${[...new Set([...(state.geo_info?.source_notices||[]),...state.cards.flatMap(c=>(c.geo_addresses||[]).flatMap(a=>a.source_notices||[]))])].map(n=>'<p>'+esc(n)+'</p>').join('')}</div>`;if(page==='Kortoversigt')OverviewMap.mount();if(page==='Kortopsætning')GeoUI.mount();if(page==='Rapporter'&&['Kalender','Rapport','Rullende'].includes(reportTab)&&(typeof ProfilesUI==='undefined'||ProfilesUI.has('cards.view','geo.view','history.view','loans.view','publishers.view')))ReportMap.mount();if(page==='Indstillinger'&&Navigation.settingsSection==='sharing')ShareUI.load();const territoryList=el('app')?.querySelector?.('.territoryCompact .tablewrap');if(territoryList)territoryList.scrollTop=territoryScrollTop;Workspace.afterRender();if(page==='Forside'&&typeof SinceLogin!=='undefined')SinceLogin.load();if((page==='Indstillinger'||page==='Portal')&&state.settings?.portal_setup)PortalProbeDisplay.mount(document.querySelector('[data-portal-connection-result]'),PortalProbeDisplay.deadlines.get(state.settings.portal_setup));if(typeof ProfilesUI!=='undefined')ProfilesUI.afterRender();I18n.applyShell();if(page==='Opstart')SetupUI.mount();FormDrafts.capture(document);if(page==='Indstillinger')SettingsViewDrafts.capture(document);FolderSuggestions.restore(folderScroll);}
function formEnd(label='Gem'){return `<div id="formError" class="formError" role="alert" lang="da"></div><div class="actions"><button class="primary" lang="${I18n.textLanguage(label)}">${ui(label)}</button><button type="button" data-action="close" lang="${I18n.language()}">${ui('Luk')}</button></div>`;}
function areaOptions(id){return `<option value="" data-ui="Intet område endnu">Intet område endnu</option>${state.areas.map(a=>`<option value="${a.id}" ${id===a.id?'selected':''}>${esc(a.name)}</option>`).join('')}`;}
function addressRow(a={road:'',numbers:'',count:0,count_unknown:true,type:'Hus'}){return `<fieldset data-address-row class="addressRow"><div class="rowhead"><b><span data-ui="Adresse / vejlinje">Adresse / vejlinje</span></b><button type="button" data-action="remove-address"><span data-ui="Fjern linje">Fjern linje</span></button></div><div class="twocol"><div><label><span data-ui="Vejnavn">Vejnavn</span></label><input data-field="road" value="${esc(a.road)}" required maxlength="120"></div><div><label><span data-ui="Numre / interval">Numre / interval</span></label><input data-field="numbers" value="${esc(a.numbers)}" data-ui-placeholder="1–5 (ulige) eller 1–12B" placeholder="1–5 (ulige) eller 1–12B" required maxlength="100"></div><div><label><span data-ui="Antal besøg · inkl. IB">Antal besøg · inkl. IB</span></label><input data-field="count" type="number" value="${a.count_unknown?'':a.count}" min="1" max="10000" data-ui-placeholder="Ukendt" placeholder="Ukendt"></div><div><label><span data-ui="Adressetype">Adressetype</span></label><select data-field="type">${addressTypes.map(t=>`<option value="${esc(t)}" data-ui="${esc(t)}" ${t===a.type?'selected':''}>${esc(I18n.text(t))}</option>`).join('')}</select></div></div></fieldset>`;}
let dialogDirty=false, editGeneration=0;
function editNote(id){Workspace.noteForm(id);}
function areaColor(a){return /^#[0-9a-f]{6}$/i.test(a?.map_color||'')?a.map_color:'#477596';}
function cardColor(c){return /^#[0-9a-f]{6}$/i.test(c?.map_color||'')?c.map_color:areaColor((state?.areas||[]).find(a=>a.id===c?.area_id));}
function editCard(id){const c=card(id)||{number:'',name:'',area_id:'',kind:'Ukendt',temporary:true,addresses:[]};const linked=!!(c.address_ids?.length||c.geo_addresses?.length);dialogDirty=false;editGeneration=0;openDialog(`<h2>${id?ui('Kort')+' '+esc(c.number):ui('Tilføj kortnummer')}</h2><form id="cardForm" data-id="${id||''}"><label>Offentligt distriktnummer · trykkes på kortet</label><input name="number" value="${esc(c.number)}" maxlength="30" required autofocus><label>Internt nummer · bogstaver og tal (valgfrit)</label><input name="internal_number" value="${esc(c.internal_number||'')}" maxlength="30" pattern="[A-Za-z0-9]*" autocomplete="off"><p class="hint">Eksempel: T0025, M0101 eller D0201. Dette felt trykkes ikke på kortet.</p><label class="check"><input name="planned" type="checkbox" ${c.planned?'checked':''}> ${ui('Distriktskort under opbygning')}</label><p class="hint">${ui('Kortet kan tegnes og redigeres, mens det er under opbygning. Fjern markeringen, når det kan udleveres.')}</p><label class="check"><input name="temporary" type="checkbox" ${linked?'disabled':''} ${c.temporary?'checked':''}> ${ui('Midlertidigt kort · kun register og udlån')}</label><p class="hint"><span data-ui="Du kan tilføje vejlisten og print senere. Udlånshistorikken følger samme kort.">Du kan tilføje vejlisten og print senere. Udlånshistorikken følger samme kort.</span></p><div class="twocol"><div><label><span data-ui="Område">Område</span></label><select name="area_id">${areaOptions(c.area_id)}</select></div><div><label><span data-ui="Distriktstype">Distriktstype</span></label><select name="kind">${['Ukendt','By','Land'].map(v=>`<option value="${esc(v)}" data-ui="${esc(v)}" ${c.kind===v?'selected':''}>${esc(I18n.text(v))}</option>`).join('')}</select></div></div><label><span data-ui="Navn / lokal beskrivelse · valgfrit">Navn / lokal beskrivelse · valgfrit</span></label><input name="name" value="${esc(c.name)}" maxlength="100"><label><span data-ui="Internt distriktskortnavn · valgfrit">Internt distriktskortnavn · valgfrit</span></label><input name="internal_name" value="${esc(c.internal_name||'')}" maxlength="160" autocomplete="off"><p class="hint">${ui("Kun til menighedens interne brug. Vises ikke på print eller offentligt delte kort.")}</p><label><span data-ui="Farve på kortets grænse">Farve på kortets grænse</span></label><input type="color" name="map_color" value="${cardColor(c)}"><p class="hint">${ui('Når du vælger et område, sættes kortets farve til områdets farve. Du kan vælge en anden farve for netop dette kort.')}</p>${!id&&ProfilesUI.has('history.view','history.edit')?'<label><span data-ui="Seneste gennemgang · hvis kendt">Seneste gennemgang · hvis kendt</span></label><input name="initial_completed" type="date" max="'+state.today+'">':''}<details ${!c.temporary?'open':''}><summary style="margin-top:18px"><span data-ui="Vejliste og adressetyper">Vejliste og adressetyper</span></summary>${typeof FrontLabelsUI==='undefined'?'':FrontLabelsUI.button(c)}<fieldset ${linked?'disabled':''}><div id="addressRows">${c.addresses.map(addressRow).join('')}</div>${!linked?'<button type="button" data-action="add-address" style="margin-top:12px"><span data-ui="Tilføj vejlinje / adresse">Tilføj vejlinje / adresse</span></button>':''}</fieldset>${linked?`<p class="notice"><span data-ui="Vejlisten følger de valgte huse. Ret adresser og besøg i korteditoren, så kort og vejliste stemmer overens.">Vejlisten følger de valgte huse. Ret adresser og besøg i korteditoren, så kort og vejliste stemmer overens.</span></p><button type="button" data-action="geo-card" data-id="${id}"><span data-ui="Tegn og vælg adresser">Tegn og vælg adresser</span></button>`:''}<p class="hint"><span data-ui="Angiv kendte besøgstal, eller lad feltet stå tomt for ukendt. Et interval gemmes som tekst og tælles ikke automatisk. Geografiske adresser kan vælges senere.">Angiv kendte besøgstal, eller lad feltet stå tomt for ukendt. Et interval gemmes som tekst og tælles ikke automatisk. Geografiske adresser kan vælges senere.</span></p></details>${id?'<div id="formSaved" class="save-indicator"><span data-ui="Ændringer gemmes automatisk, når felterne er gyldige.">Ændringer gemmes automatisk, når felterne er gyldige.</span></div>':''}${formEnd(id?'Gem nu':'Opret kort')}</form>`);}
function cardFormData(){const f=el('cardForm'),fd=new FormData(f);return {id:f.dataset.id||undefined,number:fd.get('number'),internal_number:fd.get('internal_number'),internal_name:fd.get('internal_name'),map_color:fd.get('map_color'),name:fd.get('name'),area_id:fd.get('area_id'),kind:fd.get('kind'),temporary:fd.has('temporary'),planned:fd.has('planned'),initial_completed:fd.get('initial_completed'),addresses:[...f.querySelectorAll('[data-address-row]')].map(row=>{const fields=[...row.querySelectorAll('[data-field]')],values=Object.fromEntries(fields.map(input=>[input.dataset.field,input.dataset.field==='count'?Number(input.value):input.value]));if(!String(fields.find(input=>input.dataset.field==='count')?.value??'').trim())values.count_unknown=true;return values;})};}
async function saveCard(close){
 const f=el('cardForm');if(!f||!f.reportValidity())return false;
 const dialogGeneration=openDialog.generation,entry=FormDrafts.forms.get(f),signature=FormDrafts.signature(f);
 if(FormDrafts.unchanged(f)){dialogDirty=false;FormDrafts.idle();if(close)await closeRequested();return true;}
 try{
  let pending=entry?.pending;
  if(!pending||pending.signature!==signature){
   pending={signature};if(entry)entry.pending=pending;
   pending.promise=mutate('card.save',cardFormData(),{close:false,autosave:!close,message:I18n.text('Kort gemt')}).then(()=>{if(entry)entry.confirmed=signature;}).finally(()=>{if(entry?.pending===pending)entry.pending=null;});
  }
  await pending.promise;
  if(dialogGeneration!==openDialog.generation||el('cardForm')!==f)return true;
  dialogDirty=!!entry&&!entry.submitUnchanged&&!FormDrafts.unchanged(f);
  if(dialogDirty&&!WriteGuard.uncertain&&!WriteGuard.needsReview&&!WriteGuard.loginExpired){SaveStatus.set('saving','Nyere ændringer venter på at blive gemt');const note=el('formSaved');if(note)note.innerHTML=ui('Venter på at gemme…');}
  if(close)await closeRequested();return true;
 }catch{return false;}
}
function scheduleCardSave(){const f=el('cardForm');if(!f?.dataset.id)return;if(FormDrafts.unchanged(f)){clearTimeout(autosaveTimer);dialogDirty=false;FormDrafts.idle();const note=el('formSaved');if(note)note.innerHTML=ui('Ingen nye ændringer');return;}dialogDirty=true;editGeneration++;const note=el('formSaved');clearTimeout(autosaveTimer);if(WriteGuard.uncertain||WriteGuard.needsReview||WriteGuard.loginExpired){if(note)note.innerHTML=ui(WriteGuard.loginExpired?'Automatisk gemning er sat på pause. Log ind igen.':'Automatisk gemning er sat på pause. Kontrollér data med Opdater.');return;}if(note)note.innerHTML=ui('Venter på at gemme…');autosaveTimer=setTimeout(()=>{if(f.checkValidity())saveCard(false);else if(note)note.innerHTML=ui('Udfyld felterne for at gemme ændringerne.');},700);}
async function closeRequested(){
 const dialog=el('dialog');
 if((WriteGuard.uncertain||WriteGuard.needsReview||WriteGuard.loginExpired)&&dialog.open){
  const key=WriteGuard.uncertain?'Gemningen er usikker. Luk redigeringen uden at sende igen? Felterne lukkes; kontrollér derefter de gemte data med Opdater.':WriteGuard.needsReview?'Den seneste ændring er gemt, men data er ikke opdateret. Luk redigeringen uden at sende igen, og brug Opdater?':'Login er udløbet. Luk redigeringen uden at sende igen? Log ind igen og kontrollér data.';
  if(dialog.querySelector?.('form')&&!window.confirm(I18n.text(key)))return;
  dialogDirty=false;
  closeDialog();
  return;
 }
 const cardForm=el('cardForm');
 if(cardForm?.dataset.id&&dialogDirty){
  if(!cardForm.reportValidity())return;
  saveCard(false);
  dialogDirty=false;
 }else if(FormDrafts.dialogChanged(dialog)&&!window.confirm(I18n.text('Luk redigeringen uden at gemme ændringerne?'))){
  return;
 }
 closeDialog();
}
function taskCard(id){return [...(state.cards||[]),...(state.archived_cards||[])].find(c=>c.id===id);}
function openCardTasks(id){return (state.notes||[]).filter(n=>n.entity!=='activity'&&n.card_id===id&&!n.resolved&&(!n.recurrence||n.recurrence.next_due<=state.today));}
function taskBadge(id){const count=openCardTasks(id).length;return count?`<span class="badge taskAlert">⚠ ${ui('{count} åbne opgaver',{count})}</span>`:'';}
function taskWarning(id){const tasks=openCardTasks(id);return tasks.length?`<section class="issueTaskAlert" role="status"><strong>${ui('Kontrollér kortets {count} åbne opgaver før udlevering',{count:tasks.length})}</strong><ul>${tasks.slice(0,10).map(n=>`<li>${esc(n.text)}</li>`).join('')}</ul><p>${ui('Opgaver ændrer ikke IB automatisk og spærrer ikke udlevering. Kontrollér rettelserne på kortet.')}</p></section>`:'';}
function cardNotes(id=''){return (state.notes||[]).filter(n=>card(n.card_id)&&(!id||n.card_id===id)).sort((a,b)=>Number(a.resolved)-Number(b.resolved)||cmp(b.date,a.date)||cmp(b.created,a.created));}
function notesList(id=''){const list=cardNotes(id);return `<section class="panel"><div class="between"><h3>${ui(id?'Kortets opgaver':'Opgaver fra indlevering og gennemgang')}</h3><button data-work="card-note" data-id="${id}"><span data-ui="Ny opgave">Ny opgave</span></button></div><p class="hint"><span data-ui="Opgaver gemmes lokalt. En opgave ændrer ikke IB eller kortets besøg. Markér den som udført, når rettelsen er udført.">Opgaver gemmes lokalt. En opgave ændrer ikke IB eller kortets besøg. Markér den som udført, når rettelsen er udført.</span></p>${list.map(n=>`<div class="line"><div>${!id?`<button class="link" data-action="detail" data-id="${n.card_id}">${ui('Kort')} ${esc(card(n.card_id).number)}</button> · `:''}<span class="badge ${n.resolved?'':'warning'}">${ui(n.resolved?'Udført':'Afventer')}</span><small> · ${fmt(n.date)}</small><p style="white-space:pre-wrap">${esc(n.text)}</p>${Workspace.taskOwner(n)}${Workspace.taskImages(n)}${Workspace.taskHistory(n)}</div><div class="actions"><button data-action="note-resolve" data-id="${n.id}" ${n.recurrence?.next_due>state.today?'disabled':''}>${ui(n.resolved?'Genåbn':'Markér udført')}</button><button data-work="edit-note" data-id="${n.id}"><span data-ui="Rediger">Rediger</span></button><button class="danger" data-action="delete" data-module="notes" data-id="${n.id}"><span data-ui="Slet">Slet</span></button></div></div>`).join('')||empty(ui('Ingen opgaver på kortet.'))}</section>`;}
function returnNoteField(){if(typeof ProfilesUI!=='undefined'&&!ProfilesUI.has('notes.view','notes.edit'))return '';const t=value=>esc(I18n.text(value));return `<label for="returnTaskNote" lang="${I18n.language()}">${t('Opgave til senere · valgfri')}</label><textarea id="returnTaskNote" name="note" maxlength="1000" aria-describedby="returnTaskNoteHint" lang="${I18n.language()}" placeholder="${t('Fx tilføj IB, kontrollér numre eller fjern et hus, der ikke findes')}"></textarea><p id="returnTaskNoteHint" class="hint" lang="${I18n.language()}">${t('Gemmes under Opgaver og på kortets Opgaver-fane. Opgaven opretter ikke IB automatisk.')}</p>`;}
function observeFrontCard(front){
 if(!front)return;
 frontResizeObserver?.disconnect();
 fitFrontCard(front);
 frontResizeObserver=new ResizeObserver(()=>fitFrontCard(front));
 frontResizeObserver.observe(front);
}
function detail(id,tab='Kort',{frontSharingOutdated=false,keepSelection=FolderSuggestions.fromDialog()}={}){
 const c=card(id);if(!c)return;
 const selectionChanged=!keepSelection&&selected!==id;if(!keepSelection)selected=id;cardTab=tab;
 const histories=state.loans.filter(l=>l.card_id===id).sort((a,b)=>cmp(b.assigned,a.assigned)),l=loanFor(id),ibs=state.ib.filter(i=>i.card_id===id).sort((a,b)=>cmp(a.road,b.road)||cmp(a.number,b.number));
 const content=tab==='Kort'?`${typeof SplitSuggestions!=='undefined'?SplitSuggestions.cardNotice(c):''}<div class="cardDisplay" lang="da">${frontHTML(c)}</div>${c.import_note?`<details><summary>${ui('Importeret kortnotat')}</summary><p style="white-space:pre-wrap;overflow-wrap:anywhere">${esc(c.import_note)}</p>${typeof TerritoryHelperUI!=='undefined'?TerritoryHelperUI.noteButton(c):''}</details>`:''}${frontSharingOutdated?`<p class="notice">${ui('Forsiden er gemt i LTM. Opdatér den delte PDF, så den også viser ændringen.')} <button data-share="update" data-id="${esc(id)}">${ui('Opdatér PDF på Google Drive')}</button></p>`:''}${DistrictMap.html(id)}${c.planned?`<p class="hint">${ui('Kortet er under opbygning og kan ikke udleveres endnu.')}</p>`:c.temporary?'<p class="hint"><span data-ui="Midlertidigt kort. Nummer og udlevering er klar; vejlisten kan tilføjes senere.">Midlertidigt kort. Nummer og udlevering er klar; vejlisten kan tilføjes senere.</span></p>':''}<div class="actions"><button data-action="edit-card" data-id="${id}"><span data-ui="Rediger kort">Rediger kort</span></button>${typeof FrontLabelsUI==='undefined'?'':FrontLabelsUI.button(c)}<button data-action="geo-card" data-id="${id}"><span data-ui="Tegn og vælg adresser">Tegn og vælg adresser</span></button>${c.geo_polygon?.length>=3?`<button data-geo="export-map" data-id="${id}"><span data-ui="Gem kortbillede · PNG">Gem kortbillede · PNG</span></button>`:''}</div>`:tab==='Noter'?notesList(id):tab==='Adresser'?IBUI.list(id):tab==='IB-bagside'?`<p class="hint">${ui('{count} IB · gemt på dit lokale system',{count:ibs.length})}</p><div class="actions"><button data-action="ib" data-card="${id}"><span data-ui="Tilføj IB">Tilføj IB</span></button>${ibs.length&&!c.archived?IBUI.bulkButton(id):''}</div>${ibs.map(i=>{const candidates=IBUI.suggestions(i);return `<div class="line"><span>${esc(i.road)} ${esc(i.number)}<small> · ${(i.date_text?esc(i.date_text):fmt(i.date))}</small>${!i.address_id?`<small> · ${ui('Manuel vejlinje')}</small>`:''}</span><div>${!i.address_id&&candidates.length?`<button data-ib-suggest="${esc(i.id)}">${ui('Foreslå adresse')}</button>`:''}<button data-action="ib" data-id="${i.id}"><span data-ui="Rediger">Rediger</span></button><button class="danger" data-action="delete" data-module="ib" data-id="${i.id}"><span data-ui="Slet">Slet</span></button></div></div>`;}).join('')||empty(ui('Ingen IB registreret.'))}<details class="backPreview"><summary><span data-ui="Fremvis bagsiden">Fremvis bagsiden</span></summary>${backHTML(c)}</details>`:`<div class="between"><h3><span data-ui="Gennemgange">Gennemgange</span></h3>${l?`<button data-action="complete" data-id="${l.id}"><span data-ui="Gennemgået · behold kort">Gennemgået · behold kort</span></button>`:`<button data-action="record-completion" data-id="${id}"><span data-ui="Registrer kendt gennemgang">Registrer kendt gennemgang</span></button>`}</div>${state.completions.filter(e=>e.card_id===id).sort((a,b)=>cmp(b.date,a.date)).map(e=>`<div class="line"><span>${fmt(e.date)}${e.source==='split-history'?` <small>${ui('Kopieret ved opdeling')}</small>`:''}</span><button class="danger" data-action="delete" data-module="completions" data-id="${e.id}"><span data-ui="Slet">Slet</span></button></div>`).join('')||empty(ui('Ingen registrerede gennemgange.'))}<h3><span data-ui="Udleveringer">Udleveringer</span></h3>${histories.map(l=>`<div class="line"><span>${esc(publisherName(l.publisher_id))}<br><small>${ui('Udleveret')} ${fmt(l.assigned)}</small></span><span>${l.returned?ui('Afleveret')+' '+fmt(l.returned):ui('Aktiv')} <button data-admin="correct" data-id="${l.id}"><span data-ui="Ret">Ret</span></button></span></div>`).join('')||empty(ui('Ingen udleveringer endnu.'))}`;
 openDialog(`<h2>${ui('Kort')} ${esc(c.number)} ${c.name?'· '+esc(c.name):''}</h2><p class="hint">${c.area_id?esc(areaName(c.area_id)):ui('Ingen områdegruppe')} · ${c.geo_polygon?.length>=3?`${ui('Distriktsgrænse gemt')} · `:''}${ui(position(c))}${internalCardName(c)}</p>${l&&c.back_revision?'<p class="notice warning"><span data-ui="IB-bagsiden er ændret. Det udleverede fysiske kort skal ajourføres.">IB-bagsiden er ændret. Det udleverede fysiske kort skal ajourføres.</span></p>':''}<button data-action="show-map" data-id="${id}"><span data-ui="Se på samlet kort">Se på samlet kort</span></button><div class="tabs">${['Kort','Adresser','IB-bagside','Historik','Noter'].map(t=>`<button data-action="card-tab" data-id="${id}" data-tab="${t}" class="${t===tab?'active':''}">${t==='Noter'?ui('Opgaver · {count}',{count:cardNotes(id).filter(n=>!n.resolved).length}):ui(t)}</button>`).join('')}</div>${content}<div class="actions"><button data-action="print-options" data-id="${id}" data-side="front"><span data-ui="Print forside">Print forside</span></button><button data-action="print-options" data-id="${id}" data-side="back"><span data-ui="Print IB-bagside">Print IB-bagside</span></button><button data-action="close"><span data-ui="Luk">Luk</span></button></div>${(tab==='Kort'&&c.front_revision)||(tab==='IB-bagside'&&c.back_revision)?`<p class="notice">${ui('Denne side er ændret.')} <button data-action="approve" data-id="${id}" data-side="${tab==='Kort'?'front':'back'}">${ui(tab==='Kort'?'Bekræft, at forsiden er printet':'Bekræft, at IB-bagsiden er printet')}</button></p>`:''}<details class="cardMore"><summary><span data-ui="Flere handlinger">Flere handlinger</span></summary><div class="actions"><button data-work="split" data-id="${id}"><span data-ui="Opdel kort">Opdel kort</span></button><button data-work="merge" data-id="${id}"><span data-ui="Sammenlæg kort">Sammenlæg kort</span></button>${l?`<button data-action="return" data-id="${l.id}"><span data-ui="Aflever til kassen">Aflever til kassen</span></button>`:`<button data-action="folder" data-id="${id}">${ui(c.in_folder?'Flyt til kassen':'Læg i mappen')}</button>`}<button class="danger" data-action="delete" data-module="cards" data-id="${id}"><span data-ui="Slet kort">Slet kort</span></button></div></details>`);
 if(selectionChanged&&(page==='Distrikter'||page==='Udlevering'))render();
 if(tab==='Kort'){DistrictMap.mount(id);observeFrontCard(el('dialog').querySelector('.cardPreview'));}
}
function recordCompletion(id){const c=card(id);if(!c)return;const l=loanFor(id);if(l){finish(l.id,true);return;}const t=value=>esc(I18n.text(value));openDialog(`<h2>${t('Kendt gennemgang · kort')} ${esc(c.number)}</h2><p class="hint">${t('Registrér en dato, du kender. Kortets placering og udleveringshistorik ændres ikke.')}</p><form id="completionForm" data-id="${id}"><label for="knownCompletionDate">${t('Dato for gennemgang')}</label><input id="knownCompletionDate" name="date" type="date" max="${state.today}" required>${returnNoteField()}${formEnd('Gem gennemgang')}</form>`,I18n.language());}
function portalPaperReserved(c){
 return c?.haos_paper_blocked===true||Boolean(c?.haos_portal_hold);
}
function paperIssueCards(cards,{initial=false,folder=false,fromBox=false}={}){
 return cards.filter(c=>!c.archived&&!c.planned&&!portalPaperReserved(c)&&!loanFor(c.id)
  &&(initial||!folder||(fromBox?!c.in_folder:c.in_folder)));
}
function issueCardLabel(c){
 const area=areaName(c.area_id);
 return [c.number,area,c.name&&c.name!==area?c.name:'',c.internal_name&&c.internal_name!==c.name?c.internal_name:''].filter(Boolean).join(' · ');
}
function issueCardOptions(cards,selected=''){
 return cards.map(c=>`<option value="${esc(c.id)}" ${selected===c.id?'selected':''}>${esc(issueCardLabel(c))}</option>`).join('');
}
function issueBatchPicker(form,search){
 const primary=form.elements.namedItem('card_id'),picker=el('issueExtraCard'),selected=el('issueSelectedCards'),count=el('issueSelectedCount');
 if(!primary||!picker||!selected||!count)return;
 const chosen=new Map();
 const available=()=>paperIssueCards(state.cards,{folder:folderEnabled()})
  .filter(c=>!(state.settings?.require_revision&&(c.front_revision||c.back_revision)));
 const update=()=>{
  chosen.delete(primary.value);
  const eligible=available(),byId=new Map(eligible.map(c=>[c.id,c]));
  const needle=search.value.trim().toLocaleLowerCase('da-DK');
  const matches=eligible.filter(c=>c.id!==primary.value&&!chosen.has(c.id)&&[c.number,c.internal_number,c.name,c.internal_name,areaName(c.area_id)].join(' ').toLocaleLowerCase('da-DK').includes(needle)).sort((a,b)=>cardSearchRank(a,needle)-cardSearchRank(b,needle)||cmp(a.number,b.number));
  picker.hidden=chosen.size>=4;
  picker.innerHTML=picker.hidden?'':matches.length?matches.slice(0,12).map(c=>`<button type="button" data-issue-add="${esc(c.id)}"><span aria-hidden="true">+</span> ${esc(issueCardLabel(c))}</button>`).join(''):`<p class="hint" role="status">${ui(needle?'Ingen ledige kort matcher.':folderEnabled()?'Ingen andre ledige kort i mappen.':'Ingen andre ledige kort.')}</p>`;
  count.textContent=I18n.format('{count} af 5 kort valgt',{count:1+chosen.size});
  selected.innerHTML=[...chosen].map(([id,c])=>`<div class="actions"><input type="hidden" name="additional_card_id" value="${esc(id)}"><span>${esc(issueCardLabel(byId.get(id)||c))}${byId.has(id)?'':' · '+ui('Kan ikke vælges')}</span><button type="button" data-issue-remove="${esc(id)}" ${I18n.attribute('aria','Fjern kort {number}',{number:c.number})}>${ui('Fjern')}</button></div>`).join('');
  el('issueTaskWarning').innerHTML=[primary.value,...chosen.keys()].map(id=>taskWarning(id)).join('');
 };
 search.addEventListener('input',update);
 search.addEventListener('keydown',event=>{
  if(event.isComposing||!['Enter','ArrowDown'].includes(event.key))return;
  // Enter in the search field must not submit the issuance form.
  event.preventDefault();
  picker.querySelector('[data-issue-add]')?.focus();
 });
 picker.addEventListener('click',event=>{
  const button=event.target.closest('[data-issue-add]');
  if(!button||picker.hidden)return;
  const c=available().find(c=>c.id===button.dataset.issueAdd);
  if(c&&c.id!==primary.value&&!chosen.has(c.id)&&chosen.size<4){
   chosen.set(c.id,c);
   search.value='';
  }
  update();
  search.focus();
 });
 primary.addEventListener('change',update);
 selected.addEventListener('click',event=>{
  const button=event.target.closest('[data-issue-remove]');
  if(!button)return;
  const next=button.parentElement.nextElementSibling?.querySelector('[data-issue-remove]')?.dataset.issueRemove;
  const previous=button.parentElement.previousElementSibling?.querySelector('[data-issue-remove]')?.dataset.issueRemove;
  chosen.delete(button.dataset.issueRemove);
  update();
  const remaining=[...selected.querySelectorAll('[data-issue-remove]')];
  (remaining.find(b=>b.dataset.issueRemove===(next||previous))||search).focus();
 });
 update();
}
function digitalIssueCards(){
 const setup=state?.settings?.portal_setup;
 if(setup?.can_issue_beta_card!==true||state.profile?.desk_only)return [];
 return (state.cards||[]).filter(c=>!c.archived&&!c.planned&&!c.in_folder&&!c.haos_portal_hold&&
  !c.haos_paper_blocked&&!loanFor(c.id)&&!(state.settings.require_revision&&(c.front_revision||c.back_revision)));
}
function digitalIssueMode(form,physicalCards){
 const mode=form?.elements?.namedItem?.('digital_issue'), choices=form?.elements?.namedItem?.('card_id');
 if(!mode||!choices)return;
 let lastPhysical=choices.value;
 mode.addEventListener('change',()=>{
  const previous=choices.value;
  if(mode.checked)lastPhysical=previous;
  const cards=mode.checked?digitalIssueCards():physicalCards;
  const preferred=mode.checked?previous:lastPhysical;
  const target=cards.some(c=>c.id===preferred)?preferred:'';
  choices.innerHTML='<option value="">'+ui('Vælg kort')+'</option>'+issueCardOptions(cards,target);
  choices.value=target;
  choices.dispatchEvent(new Event('change'));
 });
}
async function submitOrdinaryIssue(form, fields, fd){
 const extra=fd.getAll('additional_card_id');
 if(!fd.has('digital_issue')){
  if(state.cards.some(c=>(c.id===fields.card_id||extra.includes(c.id))&&portalPaperReserved(c))){
   throw new RequestError('Kortet er spærret for papirudlån. Kontrollér kortkvitteringen i Distrikter.');
  }
  await mutate('loan.issue',{card_id:fields.card_id,publisher_name:fields.publisher_name,date:fields.date,
   initial:fd.has('initial'),from_box:form.dataset.fromBox==='true',...(extra.length?{additional_card_ids:extra}:{})},
   {message:I18n.text('Udlevering gemt')});
  return;
 }
 if(fd.has('initial')||extra.length)throw new RequestError('Digital udlevering gælder ét nyt kort ad gangen.');
 if(fields.date!==state.today)throw new RequestError('Digital udlevering registreres med dags dato.');
 const chosen=digitalIssueCards().find(c=>c.id===fields.card_id);
 if(!chosen)throw new RequestError('Vælg et ledigt kort fra kassen til digital udlevering.');
 const name=PublisherSearch.normalize(fields.publisher_name);
 const matches=state.publishers.filter(p=>p.group&&PublisherSearch.normalize(p.name)===name);
 if(!name||matches.length!==1)throw new RequestError('Vælg en eksisterende forkynder med Portal-adgang.');
 const exact=()=>form.isConnected!==false&&form.elements.namedItem('digital_issue')?.checked===true&&
  ['card_id','publisher_name','date'].every(key=>form.elements.namedItem(key)?.value===fields[key])&&
  !form.querySelector('[name="additional_card_id"]');
 const preview=await (await api('/api/portal/card-preview',{card_id:chosen.id,publisher_id:matches[0].id})).json();
 if(!exact())return;
 if(![preview?.card,preview?.publisher,preview?.confirmation].every(value=>typeof value==='string'&&value))
  throw new RequestError('Portal kunne ikke bekræfte kortet.');
 if(!window.confirm(preview.card+' · '+preview.publisher+'\n'+I18n.text('Bekræft, at papirkortet er taget ud af omløb.')))return;
 if(!exact())return;
 const result=await (await api('/api/portal/card-issue',{confirmation:preview.confirmation,paper_removed:true})).json();
 if(result?.status==='not_sent')throw new RequestError('Kortet blev ikke sendt.');
 const confirmed=result?.status==='received';
 const message=confirmed?'Portal har kvitteret for kortet.':'Kvitteringen mangler. Kontrollér kortets digitale status, før du prøver igen.';
 if(!confirmed)WriteGuard.requireRefresh(new RequestError(message,'response'));
 const sameForm=form.isConnected!==false;
 if(sameForm)closeDialog();
 await refresh({preserveDrafts:true}).catch(()=>{});
 if(confirmed)saved(message);
 if(!confirmed)toast(message);
}
function issue(id='',initial=false){const chosen=card(id);if(chosen?.planned)return;
 if(portalPaperReserved(chosen)){toast(I18n.text('Kortet er spærret for papirudlån. Kontrollér kortkvitteringen i Distrikter.'));return;}
 const fromBox=!initial&&!!chosen&&(!folderEnabled()||!chosen.in_folder);
 const cards=paperIssueCards(state.cards,{initial,folder:folderEnabled(),fromBox}),t=value=>esc(I18n.text(value)),digital=!initial&&digitalIssueCards().length;if(!cards.length&&!digital){toast(I18n.text(initial?'Opret et ledigt kort først.':folderEnabled()?'Læg et ledigt kort i mappen først.':'Der er ingen ledige kort at udlevere.'));return;}id=cards.some(item=>item.id===id)?id:(cards[0]?.id||'');const c=card(id);openDialog(`<h2 tabindex="-1" autofocus>${initial?t('Registrer eksisterende udlån'):t(fromBox&&folderEnabled()?'Udlever fra kassen':'Udlever kort')+(c?' '+esc(c.number):'')}</h2><form id="issueForm" data-from-box="${fromBox}"><label>${t('Kort')}</label><select name="card_id" required>${cards.length?issueCardOptions(cards,id):`<option value="">${ui('Vælg kort')}</option>`}</select>${digital?`<label class="check"><input type="checkbox" name="digital_issue" aria-describedby="digitalIssueHint"> ${ui('Udlever digitalt i Portal')}</label><p class="hint" id="digitalIssueHint">${ui('Fysisk som standard. Digitalt: ét kort fra kassen til en forkynder med Portal-adgang.')}</p>`:''}${!initial&&(!folderEnabled()||!fromBox)?`<details class="issueBatch issueBatchPicker"><summary>${ui('Udlever flere til samme forkynder?')}</summary><p class="hint issueBatchHint">${ui(folderEnabled()?'Vælg op til fire andre ledige kort fra mappen.':'Vælg op til fire andre ledige kort.')}</p><p class="hint" id="issueSelectedCount" role="status" aria-live="polite"></p><div id="issueSelectedCards" class="issueBatchSelected"></div><label for="issueCardSearch">${ui('Søg kortnummer, navn eller område')}</label><input id="issueCardSearch" type="search" autocomplete="off" aria-controls="issueExtraCard"><div id="issueExtraCard" class="publisherSuggestions issueBatchSuggestions" role="group" aria-label="${t('Vælg kort')}" hidden></div></details>`:''}<div id="issueTaskWarning">${c?taskWarning(c.id):''}</div>${PublisherSearch.field()}<p id="issuePublisherGuidance" class="hint" role="status" aria-live="polite" hidden></p><label>${t('Udleveringsdato')}</label><input name="date" type="date" value="${state.today}" max="${state.today}" required>${initial?'<input type="hidden" name="initial" value="yes">':''}${formEnd('Registrer udlevering')}</form>`,I18n.language());PublisherSearch.attach(el('issuePublisherName'),state.publishers,p=>publisherGuidanceText(p),publisherIssueGuidance);
 const form=el('issueForm'),search=el('issueCardSearch');
 const frequency=new Map();
 for(const loan of state.loans)frequency.set(loan.publisher_id,(frequency.get(loan.publisher_id)||0)+1);
 const frequent=state.publishers.filter(person=>frequency.has(person.id)&&!person.exclude_from_suggestions)
  .sort((a,b)=>frequency.get(b.id)-frequency.get(a.id)||cmp(a.name,b.name)||cmp(a.id,b.id)).slice(0,state.settings?.publisher_suggestion_limit??5);
 const publisherField=el('issuePublisherName')?.closest?.('.publisherSearch');
 if(frequent.length&&publisherField){
  const field=el('issuePublisherName');
  publisherField.insertAdjacentHTML('beforebegin',`<h3 id="issueQuickPublishersHeading" class="hint">${ui('Oftest valgte forkyndere')}</h3><div class="issueQuickPublishers" role="group" aria-labelledby="issueQuickPublishersHeading">${frequent.map(person=>`<button type="button" data-issue-publisher="${esc(person.id)}">${esc(person.name)}</button>`).join('')}</div>`);
  form.querySelector('.issueQuickPublishers').addEventListener('click',event=>{
   const button=event.target.closest('[data-issue-publisher]');
   if(!button)return;
   field.value=frequent.find(person=>person.id===button.dataset.issuePublisher).name;
   PublisherSearch.close(field);
   publisherIssueGuidance(field.value);
  });
 }
 if(search?.addEventListener&&form?.elements)issueBatchPicker(form,search);
 if(digital)digitalIssueMode(form,cards);
}
function finish(id,retain){const l=state.loans.find(l=>l.id===id),c=card(l?.card_id);if(!l||!c)return;const canComplete=typeof ProfilesUI==='undefined'||ProfilesUI.canAction('loan.finish',{complete:true});if(retain&&!canComplete)return;const t=value=>esc(I18n.text(value));openDialog(`<h2>${t(retain?'Registrer gennemgang':'Aflever kort')} ${esc(c.number)}</h2><p class="hint">${esc(publisherName(l.publisher_id))}</p><form id="finishForm" data-id="${id}" data-retain="${retain?'yes':'no'}">${retain?`<p>${t('Forkynderen beholder kortet til en ny gennemgang.')}</p>`:`<label for="finishComplete">${t('Er hele distriktet gennemgået?')}</label><select id="finishComplete" name="complete"><option value="yes"${canComplete?' selected':' disabled'}>${t('Ja · registrer gennemgang')}</option><option value="no"${canComplete?'':' selected'}>${t('Nej · aflever uden gennemgang')}</option></select><label class="return-ib-checkbox"><input type="checkbox" name="revise_ib" value="yes"><span>${I18n.language()==='en'?'Does the physical card’s DNC need revision?':'Skal IB på det fysiske kort revideres?'}</span></label>`}<label for="finishDate">${t(retain?'Gennemgangsdato':'Dato for gennemgang / aflevering')}</label><input id="finishDate" name="date" type="date" value="${state.today}" min="${l.cycle_start}" max="${state.today}" required>${!retain?`<p class="notice">${t(folderEnabled()?'Kortet registreres tilbage i kassen derhjemme. Det bliver ikke lagt i mappen.':'Kortet registreres som hjemme efter aflevering.')}</p>`:''}${state.profile?.desk_only?'':returnNoteField()}${formEnd(retain?'Gem gennemgang':'Aflever til kassen')}</form>`,I18n.language());}
function editPublisher(id){const p=state.publishers.find(p=>p.id===id);openDialog(`<h2>${ui(p?'Rediger forkynder':'Tilføj forkynder')}</h2><form id="publisherForm" data-id="${id||''}"><label for="publisherNameField">${ui('Navn')}</label><input id="publisherNameField" name="name" value="${esc(p?.name||'')}" required maxlength="100">${(!state.profile||ProfilesUI.has('publishers.phone'))?`<label for="publisherContactPhone">${ui('Telefonnummer (valgfrit)')}</label><input id="publisherContactPhone" name="contact_phone" type="tel" autocomplete="tel" maxlength="32" placeholder="+45 …" value="${esc(p?.contact_phone||'')}"><p class="hint">${ui('Brug landekode, fx +45. Telefonnummeret gemmes lokalt.')}</p><label for="publisherContactEmail">${ui('Mailadresse (valgfri)')}</label><input id="publisherContactEmail" name="contact_email" type="email" autocomplete="off" maxlength="254" value="${esc(p?.contact_email||'')}"><p class="hint">${ui('Mailadressen gemmes på forkynderen. Der sendes ingen mail.')}</p>`:''}<label for="publisherGroupField">${ui('Tjenestegruppe')}</label><input id="publisherGroupField" name="group" value="${esc(p?.group||'')}" maxlength="100" list="publisherGroups"><datalist id="publisherGroups">${[...new Set(state.publishers.map(p=>p.group).filter(Boolean))].map(g=>'<option value="'+esc(g)+'"></option>').join('')}</datalist><label for="publisherGroupRole">${ui('Gruppefunktion')}</label><select id="publisherGroupRole" name="group_role" aria-describedby="publisherLocalRoleHint">${Object.entries(publisherRoleLabels).map(([value,label])=>'<option value="'+value+'" data-ui="'+esc(label)+'" '+((p?.group_role||'')===value?'selected':'')+'>'+esc(I18n.text(label))+'</option>').join('')}</select><label class="check"><input type="checkbox" name="pioneer" ${p?.pioneer?'checked':''}> ${ui('Pioner')}</label><input type="hidden" name="suggestion_preference_present" value="yes"><label class="check"><input type="checkbox" name="exclude_from_suggestions" ${p?.exclude_from_suggestions?'checked':''}> ${ui('Udelad fra oftest valgte forkyndere')}</label><p id="publisherLocalRoleHint" class="hint">${ui('Tjenestegruppe og funktion giver ikke adgang til appen. Brugere og rettigheder styres særskilt af administratoren.')}</p>${formEnd()}</form>`,I18n.language());}
async function startPublisherGroupMove(form, fields, fd){
 const person=state.publishers.find(p=>p.id===form.dataset.id);
 const target=fields.group.trim(), source=person?.group||'';
 const setup=state.settings.portal_setup;
 if(!person||!source||target===source||state.haos_pairing_state!=='paired'
    ||setup?.can_preview_publisher!==true)return false;

 const generation=openDialog.generation, origin=page, signature=FormDrafts.signature(form);
 const live=()=>form.isConnected&&page===origin&&openDialog.generation===generation
  &&FormDrafts.signature(form)===signature;
 const preview=await (await api('/api/portal/publisher-preview',{publisher_id:person.id})).json();
 if(!live())return true; // Never fall back to writing a modified/closed draft.
 const notConfirmed=()=>new RequestError('Portal kunne ikke bekræfte flytteønsket. Kontrollér status før et nyt forsøg.');
 if(preview.status!=='preview_only'||preview.publisher_id!==person.id||preview.group!==source)throw notConfirmed();
 if(preview.access_stage==='disabled'){
  throw new RequestError('Den spærrede kontos gruppeskift fortsættes under Portal i Desktop.');
 }
 if(preview.access_stage!=='enabled'){
  if(!['ready','unapproved'].includes(preview.access_stage))throw notConfirmed();
  return false;
 }
 if(typeof preview.group_transfer_pending_target==='string'){
  throw new RequestError('Flytteønsket er gemt. Fortsæt det under Portal i Desktop.');
 }
 if(!target||!Array.isArray(preview.group_transfer_intent_targets)||!preview.group_transfer_intent_targets.includes(target)){
  throw new RequestError('Vælg en eksisterende målgruppe for Portal, eller fortsæt gruppeskiftet under Portal i Desktop.');
 }
 const separate=fields.name.trim()!==person.name||fields.group_role!==(person.group_role||'')
   ||fd.has('pioneer')!==(person.pioneer===true)
   ||(fd.has('suggestion_preference_present')&&fd.has('exclude_from_suggestions')!==(person.exclude_from_suggestions===true))
   ||['contact_phone','contact_email'].some(field=>fields[field]!==undefined&&fields[field].trim()!==(person[field]||''));
 if(separate)throw new RequestError('Gem ændringer til navn, kontakt og funktion separat fra Portal-gruppeskiftet.');

 const request={publisher_id:person.id,target_group:target};
 const endpoint='/api/portal/publisher-group-intent';
 const exact=(value,status)=>value?.status===status&&value.publisher_id===person.id
  &&value.source_group===source&&value.target_group===target;
 const checked=await (await api(endpoint,request)).json();
 if(!live())return true;
 if(!exact(checked,'review_only'))throw notConfirmed();
 if(!window.confirm(preview.name+' · '+source+' → '+target+'\n'+I18n.text('Start gruppeskift i Portal? Gruppen og adgangen ændres ikke endnu.')))return true;
 if(!live())return true;
 const {status,...review}=checked;
 const saved=await (await api(endpoint,{...request,review})).json();
 if(!exact(saved,'intent_recorded'))throw notConfirmed();

 // The reviewed stages stay separate. Only open this person's case; never
 // start remote changes or another write automatically.
 if(live()){
  closeDialog();
  try{if(await openPublisherGroupReview(person.id,target))return true;}catch{}
 }
 toast(I18n.text('Flytteønsket er gemt. Fortsæt de resterende trin under Portal i Desktop.'));
 return true;
}
async function openPublisherGroupReview(publisher,target){
 if(!ProfilesUI.pageAllowed('Portal'))return false;
 const index=Navigation.indexFor('Portal'),generation=openDialog.generation;
 if(!index)return false;
 await Navigation.go(index);
 if(page!=='Portal'||el('dialog').open||openDialog.generation!==generation||!ProfilesUI.pageAllowed('Portal'))return false;
 const form=el('portalPublisherPreviewForm'), select=form?.elements.publisher_id;
 const next=form?.querySelector('button[type="submit"]:not([data-publisher-extra-device]):not([data-publisher-reset])');
 if(!form?.isConnected||!next||next.disabled||!Array.from(select?.options||[]).some(option=>option.value===publisher))return false;
 select.value=publisher;
 portalGroupReviewEntry.set(form,{publisher,target});
 form.requestSubmit(next);
 return true;
}
function publisherMergeInfo(p,name=p.name){
 return `<p>${ui('Behold tjenestegruppe, gruppefunktion og pionerstatus fra')} <strong>${esc(name)}</strong>.</p><p>${ui('Tjenestegruppe')}: ${esc(p.group||I18n.text('Ingen tjenestegruppe'))}<br>${ui('Gruppefunktion')}: ${ui(publisherRoleLabels[p.group_role]||'Ingen gruppefunktion')}<br>${ui('Pioner')}: ${ui(p.pioneer?'Ja':'Nej')}</p>`;
}
function mergePublisher(id){
 const p=state.publishers.find(p=>p.id===id);if(!p)return;
 openDialog(`<h2>${ui('Sammenlæg forkyndere')}</h2>${publisherMergeInfo(p)}<p class="hint">${ui('Udleveringer og historik samles. Tidligere navne genkendes ved senere import.')}</p><form id="publisherMergeForm"><input type="hidden" name="target_id" value="${esc(id)}"><label>${ui('Forkynder der skal samles med denne')}</label><select name="source_id" required><option value="">${ui('Vælg forkynder')}</option>${state.publishers.filter(other=>other.id!==id).sort((a,b)=>cmp(a.name,b.name)).map(other=>`<option value="${esc(other.id)}">${esc(other.name)} · ${esc(other.group||I18n.text('Ingen tjenestegruppe'))}</option>`).join('')}</select><label>${ui('Navn efter sammenlægning')}</label><input name="name" value="${esc(p.name)}" maxlength="100" required>${formEnd('Kontrollér sammenlægning')}</form>`,I18n.language());
}
async function previewPublisherMerge(form,fields){
 const generation=openDialog.generation,origin=page,stamp=JSON.stringify(Object.fromEntries(new FormData(form)));
 const response=await(await api('/api/mutate',{action:'publisher.merge.preview',data:fields})).json();
 if(generation!==openDialog.generation||origin!==page||form.isConnected===false||stamp!==JSON.stringify(Object.fromEntries(new FormData(form))))return;
 const result=response.result,payload={...fields,expected:result.expected};
 openDialog(`<h2>${ui('Sammenlæg forkyndere')}</h2><p><strong>${esc(result.target_name)}</strong> + <strong>${esc(result.source_name)}</strong></p><p>${ui('Navn efter sammenlægning')}: <strong>${esc(result.name)}</strong></p>${publisherMergeInfo(result,result.target_name)}<p>${ui('Udleveringer og historik samles. Tidligere navne genkendes ved senere import.')}</p><div class="actions"><button class="primary" data-action="publisher-merge-apply" data-merge="${esc(JSON.stringify(payload))}">${ui('Saml og gem')}</button><button data-action="publisher-merge" data-id="${esc(fields.target_id)}">${ui('Tilbage')}</button><button data-action="close">${ui('Annuller')}</button></div>`,I18n.language());
}
function editArea(id){const a=state.areas.find(a=>a.id===id),color=areaColor(a),count=state.cards.filter(c=>c.area_id===id).length;
 openDialog(`<h2>${ui(a?'Rediger område':'Tilføj område')}</h2><form id="areaForm" data-id="${id||''}" data-original-color="${color}"><label>${ui("Områdenavn")}</label><input name="name" value="${esc(a?.name||'')}" required maxlength="80" ${I18n.attribute('placeholder','Fx Eksempelby land')}><label for="areaMapColor">${ui('Farve for områdets kort')}</label><input id="areaMapColor" name="map_color" type="color" value="${color}">${a?`<p id="areaColorWarning" class="notice areaColorWarning" role="alert" hidden>${ui('Når du ændrer områdets farve, får alle {count} kort i området den nye farve. Tidligere individuelle farvevalg bliver overskrevet.',{count})}</p>`:`<p class="hint">${ui('Områdefarven bruges som udgangspunkt, når kort oprettes eller flyttes hertil. Du kan ændre farven på hvert kort.')}</p>`}${formEnd()}</form>${a?`<div class="actions"><button class="danger" data-action="delete-area" data-id="${a.id}">${ui("Slet området")}</button></div><p class="hint">${ui("Kortene beholdes og flyttes til “Intet område”. Området kan gendannes i 48 timer.")}</p>`:''}`,I18n.language());}
// Store the Tuesday of the visit week; use UTC to avoid local time-zone rollovers.
function ktmTuesday(day){return /^\d{4}-\d{2}-\d{2}$/.test(day)&&new Date(day+'T12:00:00Z').getUTCDay()===2;}
function latestKtmTuesday(day){const d=new Date(day+'T12:00:00Z');d.setUTCDate(d.getUTCDate()-((d.getUTCDay()+5)%7));return d.toISOString().slice(0,10);}
function editVisit(id){
 if(state.profile&&!ProfilesUI.canAction('visit.save'))return;
 const v=state.visits.find(v=>v.id===id);
 openDialog(`<h2>${ui('KTM-besøg')}</h2><form id="visitForm" data-id="${esc(id||'')}"><label for="ktmVisitDate">${ui('Besøgsdato')}</label><input id="ktmVisitDate" name="date" type="date" value="${esc(v?.date||latestKtmTuesday(state.today))}" aria-describedby="ktmTuesdayHint ktmDateStatus" required><p class="hint" id="ktmTuesdayHint">${ui('Vælg tirsdagen i KTM-ugen')}</p><p id="ktmDateStatus" role="status"></p>${formEnd()}</form>`,I18n.language());
 const input=el('ktmVisitDate'),status=el('ktmDateStatus');
 if(input&&status){
  const update=()=>{status.textContent=input.value?I18n.text(input.value>=state.today?'Planlagt KTM-besøg':'Tidligere KTM-besøg'):'';};
  input.addEventListener('input',update);update();
 }
}
function editIB(id,cardId){IBUI.open(id,cardId,'',!!cardId);}
const deleteRecoveryHint='Du kan gendanne ved fejl under Indstillinger i 48 timer. Derefter fjernes data fra databasefilerne. Egne sikkerhedskopier kan stadig indeholde posten.';
function confirmLoanDelete(loan){
 if(state.profile&&!ProfilesUI.canAction('delete',{module:'loans'}))return;
 const territory=taskCard(loan.card_id);
 if(!territory||territory.archived&&!loan.returned)return;
 const status=loan.returned?`${ui('Afleveret')} ${fmt(loan.returned)}`:ui('Stadig udleveret');
 const location=loan.returned?'':`<label for="deleteLoanLocation">${ui('Hvor ligger det fysiske kort?')}</label><select id="deleteLoanLocation" name="location" required><option value="">${ui('Vælg placering')}</option>${folderEnabled()?`<option value="folder">${ui('Kort i mappen')}</option>`:''}<option value="box">${ui('Kort i kassen')}</option></select>`;
 openDialog(`<h2>${ui('Slet fejlagtig udlevering?')}</h2><p><b>${ui('Kort')} ${esc(territory.number)}</b>${territory.name?' · '+esc(territory.name):''}${territory.archived?' · '+ui('arkiveret efter sammenlægning'):''}<br>${ui('Forkynder')}: ${esc(publisherName(loan.publisher_id,I18n.text('Ukendt')))}<br>${ui('Udleveret')} ${fmt(loan.assigned)} · ${status}</p><p>${ui('Udleveringen fjernes. Registrerede gennemgange og noter bevares.')}</p><form id="deleteLoanForm" data-id="${esc(loan.id)}" data-history-revision="${esc(historyRevision)}" data-history-token="${esc(state.loan_delete_tokens?.[loan.id]||'')}">${location}<p class="hint">${ui(deleteRecoveryHint)}</p><div id="formError" class="formError" role="alert"></div><div class="actions"><button class="danger">${ui('Slet udlevering')}</button><button type="button" data-action="close">${ui('Annuller')}</button></div></form>`,I18n.language());
}
function confirmPublisherDelete(id){
 const p=state.publishers.find(p=>p.id===id);if(!p)return;
 if(state.profile&&!ProfilesUI.canAction('delete',{module:'publishers'}))return;
 const related=state.loans.filter(l=>l.publisher_id===id);
 if(related.length){
  openDialog('<h2>'+ui('Forkynderen kan ikke slettes')+'</h2><p><b>'+esc(p.name)+'</b></p><p>'+ui('Forkynderen har registrerede udleveringer eller historik. Behold forkynderen for at bevare rapporterne.')+'</p><div class="actions"><button data-action="close">'+ui('Luk')+'</button></div>',I18n.language());
  return;
 }
 const expected={name:p.name,group:p.group||'',group_role:p.group_role||'',pioneer:p.pioneer===true,aliases:[...(p.aliases||[])]};
 openDialog('<h2>'+ui('Slet forkynder?')+'</h2><p><b>'+esc(p.name)+'</b></p><p>'+ui('Kun forkynderen fjernes fra listen. Kort og anden historik ændres ikke.')+'</p><p class="hint">'+ui(deleteRecoveryHint)+'</p><div class="actions"><button class="danger" data-action="confirm-delete" data-module="publishers" data-id="'+esc(id)+'" data-expected="'+esc(JSON.stringify(expected))+'">'+ui('Ja, slet forkynder')+'</button><button data-action="close">'+ui('Annuller')+'</button></div>',I18n.language());
}
function confirmDelete(module,id){const item=state[module]?.find(i=>i.id===id);if(!item)return;
 if(module==='publishers')return confirmPublisherDelete(id);
 if(module==='loans')return confirmLoanDelete(item);
 const ibReturn=module==='ib'?IBUI.captureReturn(item.card_id):null;
 const completion=module==='completions';
 const territory=completion&&(card(item.card_id)||(state.archived_cards||[]).find(c=>c.id===item.card_id));
 const loan=completion&&state.loans.find(l=>l.id===item.loan_id);
 const details=completion?`<p><b>${ui('Kort')} ${esc(territory?.number||item.card_id)}</b>${territory?.name?' · '+esc(territory.name):''}<br>${fmt(item.date)} · ${ui(loan?'tilknyttet udlevering':'kendt gennemgang')}${loan?' · '+esc(publisherName(loan.publisher_id)):''}</p>`:'';
 openDialog(`<h2>${ui('Slet')} ${module==='cards'?ui('kort')+' '+esc(item.number):ui(module==='ib'?'IB-adressen':module==='visits'?'KTM-besøget':completion?'gennemgangen':'registreringen')}?</h2>${details}<p>${ui(module==='cards'?'Kortet og dets udlån, gennemgange og IB fjernes fra visningen.':'Registreringen fjernes fra visningen.')}</p><p class="hint">${ui(deleteRecoveryHint)}</p><div class="actions"><button class="danger" data-action="confirm-delete" data-module="${module}" data-id="${esc(id)}"><span data-ui="Slet">Slet</span></button><button data-action="close"><span data-ui="Annuller">Annuller</span></button></div>`,I18n.language());IBUI.bindReturn(ibReturn);}
function compactAddressNumbers(value){
 const raw=String(value??'').trim(),note=raw.match(/\s*\((?:lige|ulige|even|odd)\)\s*$/i),body=note?raw.slice(0,note.index):raw;
 const parts=body.split(/[,;]+/).map(s=>s.trim()),key=s=>{const m=s.match(/^(\d+)\s*([A-Za-zÆØÅæøå]*)$/);return m?[Number(m[1]),m[2].toUpperCase()]:null;};
 if(!parts.every(s=>key(s)))return raw.replace(/[–—]/g,'-');
 const values=[...new Set(parts)].sort((a,b)=>key(a)[0]-key(b)[0]||key(a)[1].localeCompare(key(b)[1])),out=[];
 for(const parity of [0,1]){
  const side=values.filter(v=>key(v)[0]%2===parity);
  for(let i=0;i<side.length;i++){let j=i;
   while(j+1<side.length){const [n,a]=key(side[j]),[m,b]=key(side[j+1]);if(!((!a&&!b&&m===n+2)||(n===m&&b.length===1&&((!a&&b==='A')||(a.length===1&&b.charCodeAt(0)===a.charCodeAt(0)+1)))))break;j++;}
   out.push(side[i]+(j>i?'-'+side[j]:''));i=j;
  }
 }
 return out.join(' & ')+(note?note[0]:'');
}
function frontRows(c,english=false){
 let source=c.front_addresses||c.addresses;
 if(!c.front_addresses&&c.geo_addresses?.length){
  const groups=new Map();
  for(const a of c.geo_addresses){
   const parity=parseInt(a.number,10)%2,postcode=a.postcode||'',key=JSON.stringify([a.road,postcode,parity]);
   if(!groups.has(key))groups.set(key,{road:a.road,postcode,numbers:[],count:0,parity});
   const row=groups.get(key);
   row.numbers.push(a.number);
   row.count+=a.count??1;
  }
  source=[...groups.values()].sort((a,b)=>cmp(a.road,b.road)||a.parity-b.parity).map(a=>({
   ...a,numbers:a.numbers.join(', ')+' ('+(a.parity?'ulige':'lige')+')'
  }));
 }
 const streets=new Map(),parity=/\s*\((lige|ulige|even|odd)\)$/i;
 const sideSuffix=side=>side?' ('+(english?side:(side==='odd'?'ulige':'lige'))+')':'';
 const numbered=source.map(a=>{
  const numbers=compactAddressNumbers(a.numbers),marker=numbers.match(parity);
  const shortRange=a.number_style==='range'&&a.short_numbers?compactAddressNumbers(a.short_numbers):'';
  const side=marker?(['ulige','odd'].includes(marker[1].toLowerCase())?'odd':'even'):'';
  const row={...a,numbers,side,shortRange,interval:shortRange||(marker?numbers.slice(0,marker.index):numbers)};
  if(side){
   const key=JSON.stringify([a.road.trim().toLowerCase(),a.postcode||'']);
   if(!streets.has(key))streets.set(key,{odd:[],even:[]});
   row.street=streets.get(key);
   row.street[side].push(row);
  }
  return row;
 });
 const merged=new Set(),rows=[];
 for(const a of numbered){
  if(merged.has(a.street))continue;
  if(a.street?.odd.length&&a.street.even.length){
   merged.add(a.street);
   const sides=[...a.street.odd,...a.street.even];
   const intervals=[...new Set(sides.map(row=>row.interval))].join(' & ');
   const supplements=[...new Set(sides.flatMap(row=>[row.extra_road,row.extra_numbers]).filter(Boolean))];
   rows.push({label:[a.road+' '+intervals,...supplements].join(' – '),count:sides.reduce((sum,row)=>sum+row.count,0),
    ...(sides.some(row=>row.count_unknown)?{count_unknown:true}:{})});
   continue;
  }
  const numbers=a.shortRange?a.shortRange+sideSuffix(a.side):(a.side?a.interval+sideSuffix(a.side):a.numbers);
  rows.push({label:[a.road+' '+numbers,a.extra_road,a.extra_numbers].filter(Boolean).join(' – '),count:a.count,
   ...(a.count_unknown?{count_unknown:true}:{})});
 }
 return rows;
}
function frontStreetMarkup(c,english){return `${frontRows(c,english).map(a=>`<div><span>${esc(a.label)}</span><span>${a.count_unknown?(english?'unknown':'ukendt'):a.count+(english?' visits':' besøg')}</span></div>`).join('')}${c.temporary?'':`<div><b>${english?'Total':'I alt'}</b><b>${visitsKnown(c)?visitsCount(c)+(english?' visits':' besøg'):(english?'not specified':'ikke angivet')}</b></div>`}`;}
function frontHTML(c){const formLanguage=c.form_language||I18n.language(),english=formLanguage==='en';const shared=(state.public_maps||[]).some(p=>p.card_id===c.id);return `<div class="cardPreview" data-form-language="${formLanguage}" lang="${formLanguage}"><img src="${location.origin}/${english?'s12-template-en.png':'s12-template.png'}" alt="S-12"><div class="title">${esc(c.name||(c.area_id?areaName(c.area_id):''))}</div><div class="number">${esc(c.number)}</div><div class="streets">${frontStreetMarkup(c,english)}</div>${shared?`<div class="cardQR"><span>Scan for at se et kort over distriktet</span><img data-card-qr src="${location.origin}/card-qr.svg?card_id=${encodeURIComponent(c.id)}" alt="QR-kode til kort over distriktet"></div>`:''}</div>`;}
function backHTML(c,ibItems=null,continuation=false,compact=false){
 const english=(c.form_language||I18n.language())==='en';
 const items=Array.isArray(ibItems)?ibItems:state.ib.filter(i=>i.card_id===c.id).sort((a,b)=>cmp(a.road,b.road)||cmp(a.number,b.number));
 const roadLabel=compact?(english?'Street':'Vejnavn'):(english?'Street / house no.':'Vejnavn, nr.');
 const row=i=>`<div class="ibRow">${compact?`<span>${esc(i.road)}</span>`:''}<span>${esc(i.number)}</span><span>${i.date_text?esc(i.date_text):fmt(i.date)}</span></div>`;
 const rows=compact?`<section>${items.map(row).join('')}</section>`:[...new Set(items.map(i=>i.road))].map(road=>`<section><h4>${esc(road)}</h4>${items.filter(i=>i.road===road).map(row).join('')}</section>`).join('');
 return `<div class="ibPreview${compact?' ibCompact':''}"${continuation?' data-continuation="yes"':''}><div class="ibHead"><b>${english?'Territory no.':'Kort nr.'} ${esc(c.number)}${continuation?` · ${english?'continued':'fortsat'}`:''}</b><b>${english?'DO NOT CALL':'ØNSKER IKKE BESØG'}</b></div><div class="ibCols"><b>${roadLabel}</b>${compact?`<b>${english?'No.':'Nr.'}</b>`:''}<b>${english?'Date':'Dato'}</b></div>${rows}</div>`;
}
function canChooseBackupLocation(){return globalThis.isSecureContext===true&&typeof globalThis.showSaveFilePicker==='function';}
function archiveName(prefix,now=new Date()){
 const pad=value=>String(value).padStart(2,'0');
 const date=[now.getFullYear(),pad(now.getMonth()+1),pad(now.getDate())].join('-');
 const time=[now.getHours(),now.getMinutes(),now.getSeconds()].map(pad).join('-');
 return prefix+'-'+date+'_'+time+'-'+String(now.getMilliseconds()).padStart(3,'0')+'.zip';
}
function pickArchive(name){
 if(!canChooseBackupLocation())throw Error("Unavailable file picker");

 return globalThis.showSaveFilePicker({id:'ltm-archives',suggestedName:name,types:[{description:I18n.text('ZIP-sikkerhedskopi'),accept:{'application/zip':['.zip']}}]});
}
async function saveDownload(response,name,handle,check=()=>{}){
 if(handle){
  const writer=await handle.createWritable();
  try{
   check();
   const reader=response.body?.getReader();
   if(reader){
    try{for(;;){const {done,value}=await reader.read();if(done)break;check();await writer.write(value);}}
    finally{await reader.cancel().catch(()=>{});reader.releaseLock();}
   }else await writer.write(await response.blob());
   check();await writer.close();
  }catch(error){try{await writer.abort();}catch{}throw error;}
 }else{
  const blob=await response.blob();check();
  const url=URL.createObjectURL(blob),a=document.createElement('a');a.href=url;a.download=name;a.click();setTimeout(()=>URL.revokeObjectURL(url),5000);
 }
}
async function download(path,name,options={}){
 let handle;
 if(options.chooseLocation){
  try{handle=await pickArchive(name);}
  catch(error){if(error?.name==='AbortError')return false;throw Error(I18n.text('Filvælgeren er ikke tilgængelig her. Brug Hent lokal sikkerhedskopi, og vælg placering via browserens downloadindstillinger.'));}
 }
 const r=await api(path);
 if(options.onCreated)await options.onCreated();
 try{await saveDownload(r,name,handle);}
 catch(error){if(!handle)throw error;throw Error(I18n.text('Sikkerhedskopien kunne ikke gemmes på den valgte placering. Kontrollér adgang og ledig plads, eller brug almindelig download.'));}
 return true;
}
async function backup(chooseLocation=false){
 if(backup.busy)return false;backup.busy=true;
 const id=Date.now().toString(36)+'-'+Math.random().toString(36).slice(2,12);
 try{
  const completed=await download('/api/export/backup',archiveName('Distrikt-sikkerhedskopi'),{chooseLocation,onCreated:()=>mutate('backup.record',{id,status:'created'},{close:false,autosave:true})});
  if(!completed)return false;
  await mutate('backup.record',{id,status:chooseLocation?'file_saved':'download_started'},{close:false,message:I18n.text(chooseLocation?'Sikkerhedskopi gemt i valgt fil':'Backupdownload startet · kontrollér filen i browseren')});
  return true;
 }finally{backup.busy=false;}
}
document.addEventListener('input',e=>{if(e.target.id==='portalBrowserOrigin'){syncPortalConnectionAddress(e.target);}else if(e.target.id==='portalTransferRecipient'){invalidateGroupMailRecipient(e.target);}else if(e.target.name==='map_color'&&e.target.form?.id==='areaForm'){const warning=e.target.form.querySelector('#areaColorWarning');if(warning)warning.hidden=e.target.value.toLowerCase()===e.target.form.dataset.originalColor;}else if(e.target.id==='folderCardSearch'){const list=el('folderCardMatches');if(list)list.innerHTML=folderCardPickerRows(e.target.value);}else if(e.target.id==='settingsFolderMinimum'&&e.target.form){e.target.form.dataset.folderTouched='yes';}else if(e.target.id==='search'){query=e.target.value;addressPage=0;const {selectionStart,selectionEnd}=e.target;render();el('search')?.focus({preventScroll:true});el('search')?.setSelectionRange(selectionStart,selectionEnd);}else if(e.target.closest('#cardForm'))scheduleCardSave();});
document.addEventListener('change',async e=>{try{if(e.target.dataset?.returnMark){const id=e.target.dataset.returnMark,active=state.loans.some(l=>l.id===id&&!l.returned);if(active&&e.target.checked&&deskReturnAllowed())deskReturnSelected.add(id);else deskReturnSelected.delete(id);render();deskReturnNodes().find(node=>node.dataset.returnMark===id)?.focus?.({preventScroll:true});}else if(e.target.dataset?.folderCardId){const id=e.target.dataset.folderCardId,c=card(id);if(e.target.checked&&c&&!AdminUI.folderReason(c)&&(typeof ProfilesUI==='undefined'||ProfilesUI.canAction('folder.set')))folderCardPickerSelected.add(id);else{folderCardPickerSelected.delete(id);e.target.checked=false;}const footer=el('folderCardFooter');if(footer)footer.innerHTML=folderCardPickerFooter();}else if(e.target.name==='card_id'&&e.target.form?.id==='issueForm'&&!el('issueExtraCard')){el('issueTaskWarning').innerHTML=taskWarning(e.target.value);}else if(e.target.id==='reportMapNumbers'){Workspace.setReportShowNumbers(e.target.checked);if(el('reportMapAreas'))el('reportMapAreas').checked=Workspace.reportShowAreas;if(ReportMap.tileFailed){const node=el('reportDistrictMap');if(node)node.innerHTML=ReportMap.blankSnapshot();}ReportMap.draw();}else if(e.target.id==='reportMapAreas'){Workspace.setReportShowAreas(e.target.checked);if(el('reportMapNumbers'))el('reportMapNumbers').checked=Workspace.reportShowNumbers;if(ReportMap.tileFailed){const node=el('reportDistrictMap');if(node)node.innerHTML=ReportMap.blankSnapshot();}ReportMap.draw();}
else if(e.target.id==='reportPrintPeriod'){Workspace.reportPeriod=e.target.value;render();}else if(e.target.id==='calendarYear'){const chosen=Number(e.target.value);if(Number.isInteger(chosen)&&chosen>=1900&&chosen<=Number(state.today.slice(0,4)))Workspace.calendarYear=chosen;render();}else if(e.target.id==='serviceYear'){year=Number(e.target.value);render();}else if(e.target.id==='addressPostcode'){addressPostcode=e.target.value;addressPage=0;render();}else if(e.target.id==='settingsFolderEnabled'){const options=el('folderWorkflowOptions');if(options){options.disabled=!e.target.checked;options.hidden=!e.target.checked;}}else if(e.target.id==='ibSort'){ibSort=e.target.value;render();}else if(e.target.id==='ibOnlyUnlinked'){ibOnlyUnlinked=!!e.target.checked;render();}else if(e.target.id==='territoryKind'){territoryKind=e.target.value;render();el('territoryKind')?.focus({preventScroll:true});}else if(e.target.id==='territorySort'){if(['number','internal','oldest','oldestKnown'].includes(e.target.value)){territorySort=e.target.value;render();el('territorySort')?.focus({preventScroll:true});}}else if(e.target.id==='areaFilter'){area=e.target.value;render();el('areaFilter')?.focus({preventScroll:true});}else if(e.target.id==='statusFilter'){status=e.target.value;render();el('statusFilter')?.focus({preventScroll:true});}else if(e.target.id==='mapCard'){mapCard=e.target.value;mapDraft=[];editMap=false;render();}else if(e.target.id==='printOrientation'){let f=e.target.form,w=f.elements.width,h=f.elements.height,a=Number(w.value),b=Number(h.value);w.value=e.target.value==='portrait'?Math.min(a,b):Math.max(a,b);h.value=e.target.value==='portrait'?Math.max(a,b):Math.min(a,b);}else if(e.target.id==='mapFile'){const fileInput=e.target,origin=page,dialogGeneration=openDialog.generation,file=e.target.files[0];if(!file)return;if(file.size>5*1024*1024)throw Error('Billedet må højst være 5 MB.');const data=await new Promise((resolve,reject)=>{const r=new FileReader();r.onload=()=>resolve(r.result);r.onerror=reject;r.readAsDataURL(file);});if(page!==origin||openDialog.generation!==dialogGeneration||el('mapFile')!==fileInput||fileInput.files?.[0]!==file||fileInput.isConnected===false)return;openDialog(`<h2>Brug det nye kortbillede?</h2><p><span data-ui="Billedet lagres kun lokalt. Gamle tegnede grænser fjernes, fordi de ikke nødvendigvis passer til det nye billede.">Billedet lagres kun lokalt. Gamle tegnede grænser fjernes, fordi de ikke nødvendigvis passer til det nye billede.</span></p><div class="actions"><button id="confirmMap" class="primary">Brug billedet</button><button data-action="close">Annuller</button></div>`);el('confirmMap').addEventListener('click',async()=>{const generation=openDialog.generation,origin=page;let accepted=false;try{await mutate('map.save',{image:data,name:file.name});accepted=true;await loadMap();if(page===origin&&generation===openDialog.generation)render();}catch(error){if(accepted)WriteGuard.requireRefresh(error);failed(error);toast(error);}});}else if(e.target.closest('#cardForm'))scheduleCardSave();}catch(e){toast(e);}});
async function loadMap(){const m=await(await api('/api/map')).json();mapImage=m.image||'';}
document.addEventListener('click',async event=>{const map=event.target.closest('#localMap');if(map&&editMap){const pt=map.createSVGPoint();pt.x=event.clientX;pt.y=event.clientY;const p=pt.matrixTransform(map.getScreenCTM().inverse());mapDraft.push([Math.max(0,Math.min(1000,p.x)),Math.max(0,Math.min(700,p.y))]);render();return;}const target=event.target.closest('[data-action]');if(!target)return;event.preventDefault();const d=target.dataset;try{switch(d.action){
case 'publisher-cards':publisherCardsLookup();break;
case 'publisher-cards-map':
 if(canSeePublisherCards()&&(!state.profile||ProfilesUI.pageAllowed('Kortoversigt'))&&state.publishers.some(person=>person.id===d.id)){
  await OverviewMap.open('','Alle','','','Alle',d.id);
 }
 break;
case 'go':if(d.page==='Opfølgninger'){await Workspace.openFollowups();break;}if(!SettingsViewDrafts.canLeave())return;if(d.page==='Adresser'){if(!GeoUI.loaded)await GeoUI.load();addressPage=0;}if(page==='Kortopsætning'&&d.page!==page&&!GeoUI.canLeave())return;if(d.page!==page){if(GeoUI.whole)GeoUI.polygon=(GeoUI.data.main_boundary?.points||[]).map(p=>p.slice());GeoUI.dirty=false;}await closeRequested();if(el('dialog').open)return;page=d.page;query='';area='';render();break;
case 'close':await closeRequested();break;
case 'geo-card':await closeRequested();if(el('dialog').open)return;GeoUI.openCard(d.id);break;
case 'toggle-address-filters':
 addressFiltersExpanded=!addressFiltersExpanded;
 target.setAttribute('aria-expanded',String(addressFiltersExpanded));
 el('addressExtraFilters').classList.toggle('is-open',addressFiltersExpanded);
 break;
case 'address-tab':if(d.tab==='Genprint'){await Workspace.openFollowups('reprint');break;}addressTab=d.tab;addressPage=0;query='';render();
 if(event.detail===0)document.querySelector('[data-action="address-tab"][aria-pressed="true"]')?.focus({preventScroll:true});
 break;
case 'reset-publisher-filters':query='';publisherGroupFilter='';publisherActiveOnly=false;render();break;
case 'reset-address-filters':query='';addressPostcode='';addressPage=0;if(addressTab==='Se bort fra')addressTab='Mangler på kort';render();break;
case 'reset-ib-filters':ibSort='oldest';ibOnlyUnlinked=false;render();break;
case 'address-page':addressPage=Number(d.page);render();break;
case 'publisher-profile':publisherProfile(d.id);break;
case 'publisher-merge':mergePublisher(d.id);break;
case 'publisher-merge-apply':await mutate('publisher.merge',JSON.parse(d.merge),{message:I18n.text('Forkyndere sammenlagt')});break;
case 'new-card':editCard();break;
case 'edit-card':editCard(d.id);break;
case 'select':selected=d.id;render();break;
case 'detail':detail(d.id);break;
case 'folder-suggestion-detail':FolderSuggestions.open(d.id,target);break;
case 'show-map':await OverviewMap.open(d.id);break;
case 'card-tab':detail(d.id,d.tab);break;
case 'note-edit':editNote(d.id);break;
case 'note-resolve':await Workspace.resolveTask(d.id,'',true);break;
case 'record-completion':recordCompletion(d.id);break;
case 'desk-tab':{
 const restoreFocus=target===document.activeElement&&(d.tab==='Udlever'||d.tab==='Aflever');
 deskTab=d.tab==='Kortorden'?'Aflever':d.tab;query='';render();
 if(restoreFocus)el('app').querySelector?.(`.deskTabs button[data-tab="${deskTab}"]`)?.focus({preventScroll:true});
 break;
}
case 'desk-return-mark-visible':if(deskReturnAllowed()){deskReturnNodes().forEach(node=>{if(state.loans.some(l=>l.id===node.dataset.returnMark&&!l.returned))deskReturnSelected.add(node.dataset.returnMark);});render();}break;
case 'desk-return-clear':deskReturnSelected.clear();render();break;
case 'desk-return-next':{if(!deskReturnAllowed()||el('dialog').open)break;const marked=deskReturnNodes().find(node=>node.checked&&deskReturnSelected.has(node.dataset.returnMark)&&state.loans.some(l=>l.id===node.dataset.returnMark&&!l.returned));if(marked)finish(marked.dataset.returnMark,false);break;}
case 'stock':
 if((state.profile&&!ProfilesUI.pageAllowed('Distrikter'))||!territoryStatuses().includes(d.status))break;
 query='';area='';page='Distrikter';status=d.status;
 if(status==='Udleverede distriktskort'||status==='Spærret for papirudlån'){territoryKind='';view='Liste';}
 if(status==='Spærret for papirudlån'){selected='';territoryScrollTop=0;}
 render();break;
case 'print-revisions':printRevisions(d.side);break;
case 'approve-printed':PrintApprovals.open();break;
case 'confirm-printed':await PrintApprovals.confirm();break;
case 'print-defaults':{const f=el('printForm');printOptions(f.dataset.id,f.dataset.side,JSON.parse(f.dataset.ids),true);break;}
case 'issue':issue(d.id);break;
case 'initial-loan':issue('',true);break;
case 'return':finish(d.id,false);break;
case 'complete':finish(d.id,true);break;
case 'folder-card-picker':chooseFolderCard();break;
case 'folder-card-clear':{
 folderCardPickerSelected.clear();
 const list=el('folderCardMatches'),footer=el('folderCardFooter');
 if(list)list.innerHTML=folderCardPickerRows(el('folderCardSearch')?.value||'');
 if(footer)footer.innerHTML=folderCardPickerFooter();
 break;
}
case 'folder-card-preview':
 if(page==='Udlevering')AdminUI.folderPreview([...folderCardPickerSelected]);
 break;
case 'folder':await mutate('folder.set',{ids:[d.id],in_folder:!card(d.id).in_folder},{close:false,message:'Kortets placering gemt'});break;
case 'portal-plan-all':{
 const panel=target.closest('[data-daily-portal-suggestions]');
 if(!panel||target.disabled)break;
 const onScreen=new Set([...panel.querySelectorAll('[data-action="portal-plan-card"]')].map(button=>button.dataset.id));
 const picked=dailySuggestionPlan().portal.filter(portalPlanCardAllowed).map(c=>c.id);
 if(picked.length<2||picked.length!==onScreen.size||picked.some(id=>!onScreen.has(id)))break;
 await savePortalCardPlan(target,picked,true);
 break;
}
case 'portal-plan-card':{
 const c=card(d.id);
 if(c&&portalPlanCardAllowed(c))openDialog(portalCardPlan(state.settings.portal_setup,c.id));
 break;
}
case 'folder-selection':AdminUI.folderPreview();break;
case 'folder-selection-box':{
 const ids=AdminUI.folderIds(state.cards,false);
 if(ids.length)await mutate('folder.set',{ids,in_folder:false,expected_in_folder:true},{close:false,message:'Kortets placering gemt'});
 break;
}
case 'replenish':await mutate('folder.set',{ids:folderPlan().picked.map(c=>c.id),in_folder:true},{close:false,message:'Kortene er registreret i mappen'});break;
case 'view':if(d.view==='Kort'){await OverviewMap.open('',status,area,query,territoryKind||'Alle');}else{view=d.view;render();}break;
case 'show-oldest-cards':
 Workspace.remember();page='Distrikter';query='';area='';status='Ledige kort';territoryKind='';territorySort='oldestKnown';selected=d.id||'';render();break;
case 'toggle-territory-filters':{territoryFilterOpen=!territoryFilterOpen;render();const target=territoryFilterOpen?el('areaFilter'):document.querySelector('[aria-controls="territoryFilterPanel"]');target?.focus?.({preventScroll:true});break;}
 case 'clear-territory-filter':
 if(!d.filter||d.filter==='area')area='';
 if(!d.filter||d.filter==='status')status='Alle';
 if(!d.filter||d.filter==='query')query='';
 if(!d.filter||d.filter==='kind')territoryKind='';
 render();el('search')?.focus({preventScroll:true});break;
case 'reset-territory-sort':territorySort='number';render();break;
case 'area':area=d.id;render();break;
case 'areas':page='Indstillinger';render();break;
case 'edit-area':editArea(d.id);break;
case 'delete-area':openDialog(`<h2>${ui('Slet området?')}</h2><p>${ui("Kortene beholdes under “Intet område”. Gendannelse ved fejl er mulig i 48 timer.")}</p><div class="actions"><button class="danger" data-action="confirm-area-delete" data-id="${d.id}">${ui("Slet området")}</button><button data-action="close">${ui("Annuller")}</button></div>`);break;
case 'confirm-area-delete':{const origin=page,generation=openDialog.generation;await mutate('area.delete',{id:d.id},{message:I18n.text("Området slettet; kortene er bevaret")});if(page===origin&&generation===openDialog.generation&&area===d.id){area='';render();}break;}
case 'loan-tab':loanTab=d.tab;query='';render();break;
case 'publisher':editPublisher(d.id);break;
case 'report-tab':reportTab=d.tab;render();break;
case 'visit':editVisit(d.id);break;
case 'ib':editIB(d.id,d.card);break;
case 'delete':confirmDelete(d.module,d.id);break;
case 'confirm-delete':{
 const guarded=d.module==='publishers'||d.module==='ib';
 if(guarded&&target.disabled)break;
 if(guarded)target.disabled=true;
 const ibReturn=d.module==='ib'?IBUI.currentReturn():null;
 try{await mutate('delete',{module:d.module,id:d.id,...(d.module==='publishers'?{confirmation:'SLET FORKYNDER',expected:JSON.parse(d.expected||'null')}:{})},{message:I18n.text("Slettet · kan gendannes i 48 timer ved fejl"),...(ibReturn?{returnTo:()=>IBUI.restoreReturn(ibReturn)}:{})});}
 finally{if(guarded&&target.isConnected)target.disabled=false;}
 break;}
case 'purge-recovery':if(window.confirm(I18n.text('Slet hele denne gendannelsespost permanent? Den kan derefter ikke gendannes fra appen.')))await mutate('recovery.purge',{batch:d.id},{close:false,message:I18n.text("Posten er slettet permanent")});break;
case 'restore':await mutate('restore',{batch:d.id},{close:false,message:I18n.text("Gendannet")});break;
case 'approve':openDialog(`<h2>${ui(d.side==='front'?'Er kortets forside printet?':'Er IB-bagsiden printet?')}</h2><p>${ui("Bekræft kun, hvis siden er kontrolleret og printet til det fysiske kort. Annuller ellers.")}</p><div class="actions"><button class="primary" data-action="confirm-approve" data-id="${d.id}" data-side="${d.side}">${ui("Ja, siden er kontrolleret og printet")}</button><button data-action="close">${ui("Annuller")}</button></div>`);break;
case 'confirm-approve':await PrintApprovals.confirmSingle(d.id,d.side,target);break;
case 'draw':editMap=true;mapDraft=[];render();break;
case 'undo-point':mapDraft.pop();render();break;
case 'cancel-outline':editMap=false;mapDraft=[];render();break;
case 'save-outline':{const origin=page,generation=openDialog.generation,targetCard=mapCard,draft=mapDraft,stamp=JSON.stringify(mapDraft);await mutate('map.outline',{card_id:mapCard,points:mapDraft},{close:false,message:'Distriktsgrænsen er gemt'});if(page===origin&&generation===openDialog.generation&&mapCard===targetCard&&mapDraft===draft&&JSON.stringify(mapDraft)===stamp){editMap=false;mapDraft=[];render();}break;}
case 'print-report':await printReport();break;
 case 'retry-report-map':ReportMap.retry();break;
 case 'report-without-map':await printReport({withoutBackground:true});break;
 case 'report-view-without-map':closeDialog();Workspace.reportWithoutMap=true;render();break;
 case 'report-print-without-map':if(!PrintPreview.standalone())closeDialog();await printReport({omitMap:true});break;
case 'print-ib-overview':await printIBOverview(ibOverviewRows());break;
case 's13':if(Workspace.reportPeriod==='service'&&!PrintPreview.standalone())await download('/api/export/s13?year='+year+'&language='+I18n.language(),'S-13-'+yearLabel(year).replace('/','-')+'.pdf');else await printReport({s13Only:true});break;
case 'profile-mode':configurePrintMode(d.side);break;
case 'print-options':printOptions(d.id,d.side);break;
case 'open-data':{const r=await(await api('/api/open-data',{})).json();toast(I18n.format('Datamappe på serveren: {path}',{path:r.path}));} break;
case 'fictional-haos-transfer':{
 if(!state.fictional_haos_sync||target.disabled)break;
 target.disabled=true;
 try{const result=await(await api('/api/portal/fictional-haos-transfer',{action:target.dataset.mode})).json();
 if(result.state==='busy')toast(I18n.language()==='da'?'En overførsel er allerede i gang.':'A transfer is already in progress.');
 await refresh();}finally{target.disabled=false;}
 break;}
case 'logout':await api('/api/logout',{});location.replace('/');break;
case 'backup':case 'backup-save':await backup(canChooseBackupLocation());break;
case 'backup-download':await backup();break;
case 'backup-snooze':await mutate('backup.snooze',{}, {close:false,message:I18n.text('Backuppåmindelse udsat til i morgen')});break;
case 'cleanup':{const generation=openDialog.generation,cutoff=state.profile?state.history_cleanup_cutoff:(await(await api('/api/data-info')).json()).cutoff;if(!cutoff)break;const count=state.loans.filter(l=>l.returned&&l.returned<cutoff).length+state.completions.filter(e=>e.date<cutoff).length;if(target.isConnected===false||openDialog.generation!==generation)return;openDialog(`<h2>${ui('Ryd historik før {date}?',{date:fmt(cutoff)})}</h2><p>${ui('{count} afsluttede udlån / gennemgange fjernes. Aktive udlån, nyere registreringer, IB, forkyndere og KTM-besøg beholdes.',{count})}</p><p class="hint">${ui("Seneste kendte gennemgang på kortet bevares. Gendannelse ved fejl er mulig i 48 timer.")}</p><div class="actions"><button class="danger" data-action="confirm-cleanup">${ui("Fjern den gamle historik")}</button><button data-action="close">${ui("Annuller")}</button></div>`);break;}
case 'confirm-cleanup':await mutate('history.cleanup',{},{message:I18n.text("Gammel historik fjernet · 48 timers gendannelse ved fejl")});break;
case 'add-address':el('addressRows').insertAdjacentHTML('beforeend',addressRow());I18n.applyShell();scheduleCardSave();break;
case 'remove-address':target.closest('[data-address-row]').remove();scheduleCardSave();break;
case 'stop':openDialog(`<h2>${ui('Luk den lokale app?')}</h2><p>${ui('Alle gemte registreringer beholdes. Startfilen åbner appen igen.')}</p><div class="actions"><button data-action="confirm-stop">${ui('Luk appen')}</button><button data-action="close">${ui('Annuller')}</button></div>`);break;
case 'confirm-stop':await saveQueue;await api('/api/shutdown',{});el('app').innerHTML=`<section class="panel"><h1>${ui('Appen er lukket')}</h1><p>${ui('Dine gemte registreringer er bevaret. Åbn appens startfil for at starte igen.')}</p></section>`;closeDialog();saved('Appen er lukket');break;
}}catch(e){toast(e);}});
document.addEventListener('submit',async e=>{const form=e.target;if(!['cardForm','issueForm','finishForm','publisherForm','publisherMergeForm','areaForm','noteForm','visitForm','ibForm','settingsForm','ibMatchSettings','overdueTemplatesForm','historySettingsForm','externalDataForm','portalEnableForm','portalDisableForm','portalSuggestionSettings','portalAddressForm','portalFirstPairingForm','driveTransparencyForm','profileModeForm','printForm','completionForm','deleteLoanForm'].includes(form.id))return;e.preventDefault();if(form.dataset.saving==='yes'||!form.reportValidity())return;if(form.id!=='cardForm'&&FormDrafts.unchanged(form)){FormDrafts.idle();if(form.id!=='settingsForm'&&!WriteGuard.uncertain&&!WriteGuard.needsReview&&!WriteGuard.loginExpired){if(form.id!=='ibForm'||!IBUI.restoreReturn(IBUI.currentReturn()))closeDialog();}return;}const areaColorPicker=form.id==='areaForm'?form.querySelector('[name=map_color]'):null;const resetAreaColors=!!(areaColorPicker&&typeof areaColorPicker.value==='string'&&form.dataset.id&&areaColorPicker.value.toLowerCase()!==(form.dataset.originalColor||'#477596'));if(resetAreaColors&&!window.confirm(I18n.text('Farven ændres på alle kort i området, også dem med en tidligere særskilt farve. Vil du fortsætte?')))return;const settingsSignature=page==='Indstillinger'&&SettingsViewDrafts.baselines.has(form)?SettingsViewDrafts.signature(form):null;const confirmedSignature=FormDrafts.forms.has(form)?FormDrafts.signature(form):null;const generation=openDialog.generation,origin=page;form.dataset.saving='yes';const submitButton=form.querySelector('button:not([type=button])');if(submitButton)submitButton.disabled=true;const fd=new FormData(form),fields=Object.fromEntries(fd);try{switch(form.id){
case 'cardForm':clearTimeout(autosaveTimer);await saveCard(true);break;
case 'issueForm':await submitOrdinaryIssue(form,fields,fd);break;
case 'finishForm':{
 const retain=form.dataset.retain==='yes',plan=retain?null:ReturnSelection.capture(form.dataset.id);
 await mutate('loan.finish',{id:form.dataset.id,date:fields.date,complete:retain||fields.complete==='yes',retain,revise_ib:retain?false:fd.has('revise_ib'),note:fields.note},{message:I18n.text(retain?'Gennemgang gemt; kortet beholdes':'Afleveret til kassen'),...(plan?{synchronize:async(result,snapshot)=>refresh({snapshot,preserveDrafts:true,beforeRender:()=>ReturnSelection.apply(plan)})}:{})});
 ReturnSelection.focus(plan);break;
}
case 'publisherMergeForm':await previewPublisherMerge(form,fields);break;
case 'publisherForm':if(await startPublisherGroupMove(form,fields,fd))return;await mutate('publisher.save',{id:form.dataset.id||undefined,name:fields.name,group:fields.group,group_role:fields.group_role,pioneer:fd.has('pioneer'),...(fd.has('suggestion_preference_present')?{exclude_from_suggestions:fd.has('exclude_from_suggestions')}:{}),...(fields.contact_phone!==undefined?{contact_phone:fields.contact_phone}:{}),...(fields.contact_email!==undefined?{contact_email:fields.contact_email}:{})});break;
case 'overdueTemplatesForm':await OverdueLoans.saveTemplates(form);break;
case 'areaForm':await mutate('area.save',{id:form.dataset.id||undefined,name:fields.name,...(fields.map_color?{map_color:fields.map_color}:{}),...(resetAreaColors?{reset_card_colors:true}:{})});break;
case 'noteForm':await mutate('note.save',{id:form.dataset.id,...fields});break;
case 'visitForm':if(fields.date!==state.visits.find(v=>v.id===form.dataset.id)?.date&&!ktmTuesday(fields.date))throw new Error(I18n.text('Vælg tirsdagen i KTM-ugen'));await mutate('visit.save',{id:form.dataset.id||undefined,date:fields.date,scheduled:fields.date>=state.today});break;
case 'ibForm':{const destination=IBUI.currentReturn();await mutate('ib.save',{id:form.dataset.id||undefined,...fields},{message:'IB gemt · kun bagsiden skal genprintes',...(destination?{returnTo:()=>IBUI.restoreReturn(destination)}:{})});break;}
case 'ibMatchSettings':await mutate('settings.save',{ib_auto_match_threshold:Number(fields.ib_auto_match_threshold)},{close:false,message:I18n.text('Indstillinger gemt')});break;
case 'settingsForm':await mutate('settings.save',{...fields,...(fields.publisher_suggestion_limit===undefined?{}:{publisher_suggestion_limit:Number(fields.publisher_suggestion_limit)}),folder_minimum:Number(fields.folder_minimum??state.settings.folder_minimum??0),rural_minimum:Number(fields.rural_minimum??state.settings.rural_minimum??0),publisher_card_guidance:Object.fromEntries(publisherGuidanceRoles.map(([role])=>[role,Number(fields['guide_'+role]??state.settings.publisher_card_guidance?.[role]??publisherGuidanceDefaults[role])])),require_revision:fd.has('require_revision'),folder_enabled:fd.has('folder_mode_present')?fd.has('folder_enabled'):state.settings.folder_enabled!==false,location_labels:Object.fromEntries(['home','folder','issued'].map(key=>[key,fields['location_'+key]??state.settings.location_labels?.[key]??''])),...(form.dataset.folderTouched==='yes'?{folder_minimum_confirmed:true}:{})},{close:false,message:I18n.text("Indstillinger gemt")});break;
case 'driveTransparencyForm':await mutate('settings.save',{drive_map_transparency:Number(fields.drive_map_transparency)},{close:false,message:I18n.text('Indstillinger gemt')});break;
case 'portalSuggestionSettings':{
 const count=Number(fields.portal_suggestion_limit);
 if(!['Portal','Indstillinger'].includes(page)||origin!==page||!ProfilesUI.pageAllowed(page)||
  !ProfilesUI.canAction('settings.save')||state.settings.portal_setup?.state!=='setup'||
  fields.portal_suggestion_limit===''||!Number.isInteger(count)||count<0||count>15)break;
 await mutate('settings.save',{portal_suggestion_limit:count},{close:false,message:I18n.text('Indstillinger gemt')});
 repaintPortalSetupAfterSave(form,origin,generation);break;
}
case 'portalEnableForm':await mutate('portal.setup.enable',{},{close:false,message:I18n.text('Indstillinger gemt')});repaintPortalSetupAfterSave(form,origin,generation);break;
case 'portalDisableForm':await mutate('portal.setup.disable',{},{close:false,message:I18n.text('Den lokale Portalopsætning er sat på pause.')});repaintPortalSetupAfterSave(form,origin,generation);break;
case 'portalAddressForm':await mutate('portal.setup.address',{origin:fields.origin},{close:false,message:I18n.text('Indstillinger gemt')});break;
case 'portalFirstPairingForm':{
 if(!securePortalMailEntry()||!fd.has('portal_pin_confirmed'))break;
 const response=await(await api('/api/portal/first-pairing',{portal_pin:fields.portal_pin,confirmed:true})).json();
 if(response.state!=='staged')throw new Error(I18n.text('Portal kunne ikke bekræfte ændringen.'));
 const pairingSection=form.closest('[data-desktop-pairing-identity]');
 pairingSection?.querySelector('[data-first-pairing-step="review"]')?.removeAttribute('aria-current');
 pairingSection?.querySelector('[data-first-pairing-step="portal"]')?.setAttribute('aria-current','step');
 form.querySelector('[data-first-pairing-result]').textContent=I18n.text('Gemt i Desktop. Portal skal være klar, før du genstarter Desktop. Ingen parring er ændret endnu.');
 break;
}

case 'externalDataForm':await mutate('settings.save',{external_data_enabled:fd.has('external_data_enabled')},{close:false,message:I18n.text('Indstillinger gemt')});break;
case 'historySettingsForm':await mutate('settings.save',{history_years:Number(fields.history_years)},{close:false,message:I18n.text('Indstillinger gemt')});break;
case 'profileModeForm':{const side=form.dataset.side,profile={...defaultPrintProfile(side),...(state.settings.print_profiles?.[side]||{}),mode:fields.mode};await mutate('print.profile.save',{side,profile},{message:I18n.text('Printprofil gemt lokalt')});break;}
case 'printForm':await printCard(form);break;
case 'deleteLoanForm':await mutate('delete',{module:'loans',id:form.dataset.id,history_revision:form.dataset.historyRevision,...(form.dataset.historyToken?{history_token:form.dataset.historyToken}:{}),location:fields.location},{message:I18n.text('Slettet · kan gendannes i 48 timer ved fejl')});break;
case 'completionForm':await mutate('completion.record',{card_id:form.dataset.id,date:fields.date,note:fields.note},{message:I18n.text('Gennemgang gemt')});break;
}if(form.id!=='cardForm'&&confirmedSignature!==null)FormDrafts.forms.get(form).confirmed=confirmedSignature;if(settingsSignature!==null)SettingsViewDrafts.baselines.set(form,settingsSignature);}catch(e){const err=el('formError');if(err&&generation===openDialog.generation&&page===origin&&form.isConnected!==false)I18n.errorContent(err,e);else toast(e);failed(e);}finally{delete form.dataset.saving;if(submitButton)submitButton.disabled=false;}});
document.addEventListener('submit',async event=>{
 const form=event.target;
 if(!form.matches?.('[data-fixture-decision]'))return;
 event.preventDefault();
 const section=form.closest('[data-fixture-proposal-inbox]');
 const output=section?.querySelector('[data-fixture-decision-status]');
 if(!output||section.dataset.saving==='yes'||!form.reportValidity())return;
 const value=new FormData(form),action=form.dataset.fixtureDecision;
 const data={proposal_id:form.dataset.proposal,digest:form.dataset.digest,action};
 if(action==='existing')data.publisher_id=value.get('publisher_id');
 if(action==='new_name')data.new_name=String(value.get('new_name')||'').trim();
 section.dataset.saving='yes';
 const buttons=[...section.querySelectorAll('button')];
 buttons.forEach(button=>button.disabled=true);
 let confirmed=false;
 try{
  const result=await (await api('/api/portal/fixture-proposal-decision',data)).json();
  if(result?.ok!==true||result.action!==action)throw new Error('Afgørelsen er ikke bekræftet.');
  confirmed=true;
  await refresh();
  toast(I18n.text('Fiktiv afgørelse gemt. Ingen person er oprettet eller flyttet.'));
 }catch(error){
  if(confirmed)WriteGuard.requireRefresh(error);
  if(output.isConnected)I18n.errorContent(output,error);
 }finally{
  if(section.isConnected){delete section.dataset.saving;buttons.forEach(button=>button.disabled=false);}
 }
});
el('dialog').addEventListener('keydown',e=>DialogFocus.keydown(e,el('dialog')));
el('dialog').addEventListener('cancel',e=>{e.preventDefault();closeRequested();});
window.addEventListener('beforeunload',e=>{if(dialogDirty||PendingSaves.count||PendingSaves.protectedDraft()||WriteGuard.uncertain||WriteGuard.needsReview){e.preventDefault();e.returnValue='';}});
// Login recap is modal-only. A visible recap remains unread until explicitly confirmed.
const SinceLogin={
 key:null,data:null,status:'idle',request:0,opening:null,ownerId:null,rendered:null,
 owner(){
  if(this.ownerId)return this.ownerId;
  const key='ltm-recap-tab';
  const fresh=()=>Array.from(crypto.getRandomValues(new Uint8Array(16)),byte=>byte.toString(16).padStart(2,'0')).join('');
  let id;
  try{
   if(performance.getEntriesByType('navigation')[0]?.type==='reload')id=sessionStorage.getItem(key);
   if(!/^[a-f0-9]{32}$/.test(id||''))id=fresh();
   sessionStorage.setItem(key,id);
  }catch{if(!id)id=fresh();}
  return this.ownerId=id;
 },
 context(){return JSON.stringify([state?.profile?.user?.id||null,state?.profile?.permissions?.slice().sort()||null]);},
 allowed(){return !state?.profile||ProfilesUI.has('activity.recap')||ProfilesUI.has('users.manage','roles.manage');},
 current(){return this.key===this.context()?this.data:null;},
 news(lang){return this.current()?.news_read?'':ReleaseNews.render(state.version,{lang,has:(...rights)=>ProfilesUI.has(...rights)});},
 events(data){
  return (data?.events||[]).filter(event=>{
   const type=event.action?.split('.')[0],details=event.details||[];
   if(type==='ib'||event.action==='setup.ib.apply')return details.some(row=>row.module==='cards'&&row.changes?.some(change=>change.field==='back_revision'&&change.after===true));
   if(['card','loan','folder','revision','split','geo','map','address'].includes(type))return true;
   return ['delete','restore','workflow.undo'].includes(event.action)&&details.some(row=>['cards','loans'].includes(row.module));
  });
 },
 panel(data,history,news){
  const lang=I18n.language(),t=(da,en)=>lang==='en'?en:da;
  const events=history?this.events(data):[];
  if(!events.length&&!news)return '';
  let body='';
  if(events.length){
   const fmt=at=>new Date(at).toLocaleString(lang==='en'?'en-GB':'da-DK',{dateStyle:'medium',timeStyle:'medium'});
   const period=`<p class="hint">${esc(fmt(data.previous_login_at))} – ${esc(fmt(data.login_at))}</p>`;
   const metrics=ProfilesUI.has('cards.view','loans.view')?`<div class="recapCounts"><div data-direction="out"><strong>${data.issued}</strong><span>${t('Kort udleveret',data.issued===1?'Territory assigned':'Territories assigned')}</span></div><div data-direction="in"><strong>${data.returned}</strong><span>${t('Kort indleveret',data.returned===1?'Territory returned':'Territories returned')}</span></div></div>`:'';
   body=period+`<p><strong>${events.length}</strong> ${t(events.length===1?'handling':'handlinger',events.length===1?'action':'actions')}</p>${metrics}<details class="recapTimeline"><summary>${t('Se ændringer','View changes')}</summary>${ActivityView.render(events,{lang,current:state,has:(...rights)=>ProfilesUI.has(...rights),compact:true})}</details>`;
  }
  return `<div class="recap" data-recap-modal><h2>${ui('Sket siden sidst')}</h2>${news}${body}<div class="actions"><button type="button" class="primary" data-recap-read>${ui('Markér som læst')}</button></div></div>`;
 },
 async open(){
  const data=this.current(),dialog=el('dialog'),version=state?.version;
  if(!data?.login_at||!this.allowed()||page!=='Forside'||dialog.open||document.visibilityState==='hidden'||this.opening===data)return;
  if(data.popupHandled)return;
  const history=!!data.previous_login_at&&!data.read&&this.events(data).length>0;
  const news=!!this.news(I18n.language());
  if(!history&&!news)return;
  const started=performance.now();
  this.opening=data;
  let claimed;
  try{
   claimed=await(await api('/api/profiles/since-login/ack',{login_at:data.login_at,claim_popup:true,version,history,news,owner:this.owner()})).json();
   if(this.current()!==data||!this.allowed()||state?.version!==version)return;
  }catch(error){if(this.current()===data&&page==='Forside')toast(error);return;}
  finally{if(this.opening===data)this.opening=null;}
  if(page!=='Forside'||dialog.open||document.visibilityState==='hidden')return;
  // A delayed response may arrive after another tab can acquire this lease.
  if(performance.now()-started>20000||claimed.busy)return;
  data.popupHandled=true;
  const html=this.panel(data,history&&claimed.history===true,news&&claimed.news===true?this.news(I18n.language()):'');
  if(!html||!claimed.claim)return;
  openDialog(html,I18n.language());
  const rendered={data,claim:claimed.claim,news:claimed.news===true,node:dialog.querySelector('[data-recap-modal]')};
  this.rendered=rendered;
  // Wait for a paint opportunity; a response lost before opening commits nothing.
  requestAnimationFrame(()=>requestAnimationFrame(()=>{
   if(dialog.open&&rendered.node?.isConnected&&document.visibilityState==='visible')void this.acknowledge(rendered);
  }));
 },
 acknowledge(rendered){
  if(this.current()!==rendered.data||!this.allowed())return;
  if(rendered.request)return rendered.request;
  rendered.request=api('/api/profiles/since-login/ack',{login_at:rendered.data.login_at,popup_rendered:rendered.claim})
   .then(response=>response.json()).then(result=>{
    if(!result.ok)throw Error(ui('Åbn Sket siden sidst igen.'));
    if(this.current()===rendered.data&&rendered.news)rendered.data.news_read=true;
    return true;
   }).catch(error=>{
    rendered.request=null;
    if(this.current()===rendered.data&&rendered.node?.isConnected)toast(error);
    return false;
   });
  return rendered.request;
 },
 async mark(button){
  const data=this.current(),key=this.context();
  if(!data?.login_at||!this.allowed())return;
  button.disabled=true;
  try{
   const rendered=this.rendered;
   if(rendered?.data===data&&rendered.node?.isConnected){
    const confirmed=await this.acknowledge(rendered);
    if(!confirmed)return;
   }
   if(this.current()!==data||key!==this.context())return;
   await api('/api/profiles/since-login/ack',{login_at:data.login_at,mark_read:true});
   if(this.current()!==data||key!==this.context())return;
   this.data={...data,read:true};
   if(el('dialog')?.querySelector('[data-recap-modal]')&&el('dialog').open)closeDialog();
  }catch(error){toast(error);}
  finally{button.disabled=false;}
 },
 visitChanged(){
  // Replace only our own modal, not a workflow the user already started.
  const replace=el('dialog')?.open&&el('dialog').querySelector('[data-recap-modal]');
  void this.load(true);
  if(replace)closeDialog();
 },
 async load(force=false){
  if(!state||!this.allowed()){this.key=null;this.data=null;this.status='idle';++this.request;return;}
  const key=this.context();
  if(!force&&this.key===key&&this.status!=='idle'){if(this.status==='ready')void this.open();return;}
  const request=++this.request;
  this.key=key;this.data=null;this.status='loading';
  try{
   const data=await(await api('/api/profiles/since-login')).json();
   if(request!==this.request||key!==this.context()||!this.allowed())return;
   this.data=data;this.status='ready';
  }catch(error){if(request!==this.request||key!==this.context()||!this.allowed())return;this.status='error';if(page==='Forside')toast(error);}
  if(page==='Forside'&&request===this.request)void this.open();
 }
};
document.addEventListener('visibilitychange',()=>{if(document.visibilityState==='visible')void SinceLogin.open();});
document.addEventListener('click',e=>{
 if(e.target.closest('[data-recap-read]'))SinceLogin.mark(e.target.closest('[data-recap-read]'));
});
el('dialog').addEventListener('close',()=>SinceLogin.open());
(async()=>{try{await refresh();year=serviceYear(state.today);
 if(typeof LocalBrand!=='undefined'&&(!state.profile||state.profile.permissions?.includes('settings.manage')))LocalBrand.set(state.settings?.congregation);
 if(typeof ProfilesUI==='undefined'||ProfilesUI.has('geo.view'))await GeoUI.resumeJob();render();saved();Workspace.boot();if(typeof ProfilesUI!=='undefined')ProfilesUI.boot();SinceLogin.load();if(typeof Welcome!=='undefined'&&!state.profile)Welcome.auto();}catch(e){SaveStatus.set('error','Den lokale app kunne ikke åbnes',e.message);el('app').innerHTML=`<section class="panel startupError"><span class="eyebrow">LTM</span><h1>${ui('Den lokale app kunne ikke åbnes')}</h1><p lang="da">${esc(e.message)}</p><p class="hint">${ui('Kontrollér, at appen er startet på computeren eller i Home Assistant. Kontrollér også Wi-Fi eller VPN.')}</p><button class="primary" data-work="reload-app">${ui('Prøv at åbne igen')}</button></section>`;}})();

document.addEventListener('click',event=>{const close=event.target.closest('[data-save-explanation-close]');if(close){const details=close.closest('details');details?.removeAttribute('open');details?.querySelector('summary')?.focus();}});

document.addEventListener('change',event=>{
 if(event.target.id==='publisherGroupFilter'){publisherGroupFilter=event.target.value;render();}
 if(event.target.id==='publisherActiveOnly'){
  publisherActiveOnly=event.target.checked;
  render();
  el('publisherActiveOnly')?.focus({preventScroll:true});
 }
});
