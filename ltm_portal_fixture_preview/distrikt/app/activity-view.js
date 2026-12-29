'use strict';
/* Shared activity presentation. No data fetching, writes or login calculations. */
const ActivityView=(()=>{
 const actions=Object.freeze({
 'loan.issue':['Kort udleveret','Territory assigned','↗'],
 'loan.finish':['Kort indleveret / gennemgået','Territory returned / completed','↙'],
 'loan.correct':['Udlevering rettet','Assignment corrected','✎'],
 'loan.reminder.add':['Påmindelse registreret','Reminder recorded','◷'],
 'history.grid.add':['Udleveringshistorik tilføjet','Assignment history added','+'],
 'history.grid.edit':['Udleveringshistorik rettet','Assignment history corrected','✎'],
 'history.cleanup':['Gammel historik ryddet','Old history cleaned up','−'],
 'completion.record':['Gennemgang registreret','Completion recorded','✓'],
 'visit.save':['KTM-besøg gemt','Circuit overseer visit saved','✓'],
 'card.save':['Distriktskort gemt','Territory saved','✎'],
 'card.color':['Kortfarve ændret','Territory colour changed','✎'],
 'card.front_labels.save':['Vejlinjer på kortforside ændret','Territory front labels changed','✎'],
 'card.bulk.create':['Flere kort oprettet','Territories created in bulk','+'],
 'card.bulk.edit':['Flere kort ændret','Territories changed in bulk','✎'],
 'card.numbering.apply':['Kortnumre ændret','Territory numbers changed','✎'],
 'card.numbering.undo':['Kortnummerændring fortrudt','Territory renumbering undone','↶'],
 'card.restructure.apply':['Kort opdelt eller sammenlagt','Territories split or merged','✎'],
 'folder.set':['Kort flyttet','Territory moved','↔'],
 'folder.set_many':['Flere kort flyttet','Territories moved','↔'],
 'geo.assign':['Kortets adresser og grænse gemt','Territory addresses and boundary saved','✎'],
 'geo.boundary':['Distriktsgrænse ændret','Territory boundary changed','✎'],
 'geo.type':['Adressetype ændret','Address type changed','✎'],
 'geo.manual':['Adresse gemt','Address saved','✎'],
 'geo.address_tracking':['Adressekontrol ændret','Address tracking changed','✎'],
 'geo.token':['Adresseforbindelse opdateret','Address connection updated','✓'],
 'geo.import':['Adresser importeret','Addresses imported','+'],
 'geo.import_file':['Adressefil importeret','Address file imported','+'],
 'geo.postcode.save':['Postnummer gemt','Postcode saved','✎'],
 'geo.postcode.road':['Vejens postnummer gemt','Road postcode saved','✎'],
 'geo.main.save':['Samlet grænse gemt','Overall boundary saved','✎'],
 'geo.main.prune':['Adresser uden for grænsen fjernet','Addresses outside boundary removed','−'],
 'geo.main.download.save':['Samlet grænse importeret','Overall boundary imported','+'],
 'geo.main.download.tile':['Kortdata hentet','Map data downloaded','↓'],
 'map.save':['Kortbillede gemt','Map image saved','✎'],
 'map.outline':['Kortgrænse gemt','Map outline saved','✎'],
 'ignore.save':['Adresse markeret Se bort fra','Address marked to ignore','✓'],
 'address.change.review':['Adresseændring behandlet','Address change reviewed','✓'],
 'address.change.outside.reject':['Adresseændringer uden for grænsen afvist','Outside-boundary address changes rejected','−'],
 'address.task.configure':['Adressekontrol planlagt','Address check scheduled','◷'],
 'followup.ignore':['Opfølgning ignoreret eller genaktiveret','Follow-up ignored or reactivated','✓'],
 'split.suggestion.ignore':['Opdelingsforslag ignoreret','Split suggestion ignored','−'],
 'split.suggestion.restore':['Opdelingsforslag genaktiveret','Split suggestion reactivated','↶'],
 'ib.save':['IB-registrering gemt','Do-not-call record saved','✎'],
 'ib.bulk.apply':['IB-adresseforslag godkendt','Do-not-call address suggestions approved','✓'],
 'ib.global.apply':['IB-adresser godkendt samlet','Do-not-call addresses approved in bulk','✓'],
 'ib.review.resolve':['IB-opfølgning afsluttet','Do-not-call follow-up completed','✓'],
 'publisher.save':['Forkynder gemt','Publisher saved','✎'],
 'publisher.merge':['Forkyndere sammenlagt','Publishers merged','↔'],
 'publisher.phone.add':['Telefonoplysning tilføjet','Phone information added','+'],
 'note.save':['Opgave gemt','Task saved','✎'],
 'note.task':['Opgave aktiveret','Task activated','✓'],
 'note.resolve':['Opgavestatus ændret','Task status changed','✓'],
 'note.complete':['Planlagt opgave udført','Scheduled task completed','✓'],
 'note.reply.read':['Opgavesvar læst','Task reply read','✓'],
 'note.reply.delete':['Opgavesvar slettet','Task reply deleted','−'],
 'revision.approve':['Print bekræftet','Print confirmed','✓'],
 'revision.approve_many':['Flere print bekræftet','Prints confirmed in bulk','✓'],
 'settings.save':['Indstillinger ændret','Settings changed','✎'],
 'portal.setup.enable':['Portal-opsætning aktiveret','Portal setup enabled','✓'],
 'portal.setup.disable':['Portal-opsætning sat på pause','Portal setup paused','◷'],
 'portal.setup.address':['Portal-adresse gemt','Portal address saved','✎'],
 'portal.setup.test':['Portal-forbindelse kontrolleret','Portal connection checked','✓'],
 'print.profile.save':['Printindstillinger gemt','Print settings saved','✎'],
 'area.save':['Område gemt','Area saved','✎'],
 'area.delete':['Område slettet','Area deleted','−'],
 'area.numbering.save':['Områdenumre gemt','Area numbering saved','✎'],
 'filter.save':['Filtervisning gemt','Saved view saved','✎'],
 'filter.delete':['Filtervisning slettet','Saved view deleted','−'],
 'backup.record':['Backup registreret','Backup recorded','✓'],
 'backup.snooze':['Backuppåmindelse udsat','Backup reminder postponed','◷'],
 'delete':['Post slettet','Record deleted','−'],
 'restore':['Sletning gendannet','Deleted record restored','↶'],
 'recovery.purge':['Slettede poster fjernet permanent','Deleted records permanently removed','−'],
 'workflow.undo':['Handling fortrudt','Action undone','↶'],
 'setup.apply':['Distriktskort oprettet fra opsætning','Territories created during setup','+'],
 'setup.defaults':['Opstartsstandarder gemt','Setup defaults saved','✓'],
 'setup.onboarding.save':['Opstart gemt','Setup progress saved','✓'],
 'setup.onboarding.task':['Opstartsopgave opdateret','Setup task updated','✓'],
 'setup.ib.apply':['IB importeret lokalt','Do-not-call records imported locally','+'],
 'setup.publisher-import.apply':['Forkyndere importeret','Publishers imported','+'],
 'setup.history-import.apply':['Historik importeret','History imported','+'],
 'setup.card-import.apply':['Distriktskort importeret','Territories imported','+'],
 'setup.territory-helper.apply':['Territory Helper-data importeret','Territory Helper data imported','+'],
 'setup.territory-helper.review':['Import kontrolleret','Import reviewed','✓'],
 'setup.territory-helper.repair':['Import rettet','Import corrected','✎'],
 });
 const fields=Object.freeze({
 number:['Nummer','Number'],name:['Navn','Name'],internal_number:['Internt nummer','Internal number'],internal_name:['Internt navn','Internal name'],
 scheduled:['Planlagt besøg','Scheduled visit'],dashboard_goal_days:['Mål på forsiden','Dashboard targets'],area_id:['Område','Area'],kind:['Distriktstype','Territory type'],planned:['Under opbygning','In preparation'],archived:['Arkiveret','Archived'],temporary:['Midlertidigt','Temporary'],
 last_completed:['Seneste gennemgang','Last completion'],in_folder:['I mappen','In folder'],front_revision:['Forside skal printes','Front needs printing'],back_revision:['IB-bagside skal printes','DNC back needs printing'],map_color:['Kortfarve','Territory colour'],
 geo_polygon:['Distriktsgrænse','Territory boundary'],address_ids:['Adressevalg','Address selection'],geo_addresses:['Adressedata','Address data'],addresses:['Vejliste','Street list'],address_count:['Antal valgte adresser','Selected address count'],front_labels:['Vejlinjer','Street labels'],import_note:['Importnotat','Import note'],
 assigned:['Udleveringsdato','Assignment date'],returned:['Indleveringsdato','Return date'],cycle_start:['Gennemgangsstart','Cycle start'],reminder_count:['Påmindelser','Reminders'],publisher_id:['Forkynder','Publisher'],
 date:['Dato','Date'],previous_completed:['Forrige gennemgang','Previous completion'],visits:['Besøg','Visits'],visits_unknown:['Ukendt antal besøg','Unknown visit count'],
 group:['Tjenestegruppe','Field service group'],group_role:['Gruppefunktion','Group role'],pioneer:['Pioner','Pioneer'],exclude_from_suggestions:['Udeladt fra forslag','Excluded from suggestions'],contact_phone:['Telefonoplysning','Phone information'],aliases:['Tidligere navne','Previous names'],
 road:['Vej','Street'],postcode:['Postnummer','Postcode'],date_text:['Datotekst','Date text'],address_id:['Adressetilknytning','Address link'],
 resolved:['Afsluttet','Completed'],resolved_at:['Afsluttet tidspunkt','Completion time'],text:['Opgavetekst','Task text'],assignee_id:['Ansvarlig','Assignee'],recurrence:['Gentagelse','Recurrence'],task_history:['Opgavehistorik','Task history'],note:['Notat','Note'],
 folder_enabled:['Mappefunktion','Folder feature'],folder_minimum:['Minimum i mappen','Folder minimum'],rural_mode:['Landdistrikter','Rural territories'],rural_minimum:['Minimum landdistrikter','Rural minimum'],require_revision:['Kræv printgodkendelse','Require print confirmation'],history_years:['Historikår','History years'],ib_auto_match_threshold:['IB-matchgrænse','DNC match threshold'],external_data_enabled:['Eksterne data','External data']
 });
 const modules=Object.freeze({cards:['Distrikt','Territory'],loans:['Udlevering','Assignment'],completions:['Gennemgang','Completion'],publishers:['Forkynder','Publisher'],ib:['IB-registrering','Do-not-call record'],notes:['Opgave','Task'],visits:['KTM-besøg','Circuit overseer visit'],settings:['Indstillinger','Settings'],geo:['Adressedata','Address data'],maps:['Kortbillede','Map image'],ignored:['Ignoreret adresse','Ignored address']});
 const operations=Object.freeze({created:['Oprettet','Created'],updated:['Ændret','Changed'],deleted:['Slettet','Deleted'],restored:['Gendannet','Restored']});
 const positions=Object.freeze({issued:['Udleveret','Assigned'],box:['Kort i kassen','Territory in the box'],folder:['Kort i mappen','Territory in the folder'],'Udleveret':['Udleveret','Assigned'],'Kort i kassen':['Kort i kassen','Territory in the box'],'Kort i mappen':['Kort i mappen','Territory in the folder']});
 const records=value=>Array.isArray(value)?value.filter(row=>row&&typeof row==='object'&&!Array.isArray(row)):[];
 const list=value=>Array.isArray(value)?value:[];
 const own=(object,key)=>Object.prototype.hasOwnProperty.call(object,key);
 const tr=(pair,lang)=>pair[lang==='en'?1:0];
 const locale=lang=>lang==='en'?'en-GB':'da-DK';
 const label=(object,key,lang,fallback)=>tr(own(object,key)?object[key]:fallback,lang);
 function actionLabel(event,lang='da'){
  if(event.action==='loan.finish'){
   const a=records(event.assignments);
   if(a.length&&a.every(x=>x.complete&&x.position==='Udleveret'))return tr(['Gennemgået – kort beholdt','Completed – territory retained'],lang);
   if(a.length&&a.every(x=>x.complete&&x.position==='Kort i kassen'))return tr(['Indleveret og gennemgået','Returned and completed'],lang);
   if(a.length&&a.every(x=>!x.complete&&x.position==='Kort i kassen'))return tr(['Indleveret uden gennemgang','Returned without completion'],lang);
  }
  const module={ 'card.save':'cards','publisher.save':'publishers','ib.save':'ib','note.save':'notes' }[event.action];
  const matched=module?records(event.details).filter(r=>r.module===module):[];
  if(matched.length===1){const op=matched[0].operation;
   const names={'cards':{created:['Distriktskort oprettet','Territory created'],updated:['Distriktskort ændret','Territory changed']},'publishers':{created:['Forkynder oprettet','Publisher created'],updated:['Forkynder ændret','Publisher changed']},'ib':{created:['IB-registrering oprettet','Do-not-call record created'],updated:['IB-registrering ændret','Do-not-call record changed']},'notes':{created:['Opgave oprettet','Task created'],updated:['Opgave ændret','Task changed']}};
   if(own(names[module],op))return tr(names[module][op],lang);
  }
  return label(actions,event.action,lang,['Ældre eller ukendt ændring','Older or unknown change']);
 }
 function dateText(value,lang){
  if(typeof value!=='string')return '';
  const day=/^\d{4}-\d{2}-\d{2}$/.test(value);
  const parsed=new Date(day?value+'T00:00:00Z':value);
  if(!Number.isFinite(parsed.getTime()))return '';
  return day?parsed.toLocaleDateString(locale(lang),{timeZone:'UTC'}):parsed.toLocaleString(locale(lang));
 }
 function valueText(value,lang,field){
  if(value===null||value==='')return tr(['Ingen værdi','No value'],lang);
  if(typeof value==='boolean')return tr(value?['Ja','Yes']:['Nej','No'],lang);
  if(typeof value==='number')return String(value);
  if(typeof value!=='string')return '—';
  if(['date','assigned','returned','cycle_start','last_completed','previous_completed','resolved_at'].includes(field))return dateText(value,lang)||'—';
  if(field==='kind')return label({By:['By','Urban'],Land:['Land','Rural'],Ukendt:['Ukendt','Unknown']},value,lang,['Ukendt','Unknown']);
  if(field==='group_role')return label({member:['Medlem','Member'],assistant:['Gruppeassistent','Group assistant'],overseer:['Gruppetilsynsmand','Group overseer']},value,lang,['Ikke angivet','Not specified']);
  return value;
 }
 function changeText(change,lang,module){
  const pair=module==='ib'&&change.field==='number'?['Husnummer','House number']:own(fields,change.field)?fields[change.field]:null;
  if(!pair)return null;
  const name=tr(pair,lang),before=own(change,'before'),after=own(change,'after');
  if(!before&&!after)return name+' · '+tr(['ændret','changed'],lang);
  if(before&&after)return name+': '+valueText(change.before,lang,change.field)+' → '+valueText(change.after,lang,change.field);
  return name+': '+valueText(before?change.before:change.after,lang,change.field)+(before?' · '+tr(['Tidligere værdi','Previous value'],lang):'');
 }
 const positionText=(value,lang)=>label(positions,value,lang,['Ukendt placering','Unknown location']);
 function format(event,lang='da'){
  const title=actionLabel(event,lang),cardNumbers=[...new Set(list(event.cards).filter(x=>typeof x==='string'||typeof x==='number').map(String).concat(records(event.details).filter(r=>r.card_number).map(r=>String(r.card_number))))];
  const rows=records(event.details).map(row=>{
   const title=label(modules,row.module,lang,['Post','Record'])+' · '+label(operations,row.operation,lang,['Ændring','Change']);
   const context=[row.card_number&&cardNumbers.length!==1?tr(['Distrikt','Territory'],lang)+' '+row.card_number:'',row.label||''].filter(Boolean).join(' · ');
   const changes=records(row.changes).map(c=>changeText(c,lang,row.module)).filter(Boolean);
   if(row.publisher_name){const role=event.action==='loan.issue'?['Udleveret til','Assigned to']:event.action==='loan.finish'&&row.position_after==='box'?['Indleveret af','Returned by']:['Forkynder','Publisher'];changes.unshift(tr(role,lang)+': '+row.publisher_name);}
   if(row.position_after)changes.push(tr(['Placering ved handlingen','Location at time of action'],lang)+': '+(row.position_before?positionText(row.position_before,lang)+' → ':'')+positionText(row.position_after,lang));
   return {title,context,changes,target:row};
  });
  const legacy=[];
  // Older events contain snapshots only, never infer a before value from current state.
  if(!rows.some(r=>r.target.module==='loans'))for(const item of records(event.assignments).filter(row=>typeof row.card==='string'||typeof row.card==='number')){
   legacy.push([tr(['Distrikt','Territory'],lang)+' '+item.card,item.publisher,dateText(item.date,lang),item.position?positionText(item.position,lang):'',item.complete?tr(['Gennemgang registreret','Completion recorded'],lang):''].filter(Boolean).join(' · '));
  }
  if(!rows.some(r=>r.target.module==='cards')){
   for(const c of records(event.changes)){const line=changeText(c,lang,'cards');if(line)legacy.push(line);}
   const seen=new Set(records(event.changes).map(c=>c.field));
   const changed=list(event.fields).filter(k=>typeof k==='string'&&own(fields,k)&&!seen.has(k)).map(k=>tr(fields[k],lang));
   if(changed.length)legacy.push(tr(['Ændrede felter','Changed fields'],lang)+': '+changed.join(', '));
  }
  return {title,icon:own(actions,event.action)?actions[event.action][2]:'·',cardNumbers,rows,legacy,
    actor:event.actor_hidden?'':event.actor_name||tr(event.actor_id?['Tidligere bruger','Former user']:['Aktør ikke registreret','Actor not recorded'],lang),
    result:event.result_status==='recorded'?tr(['Registreret','Recorded'],lang):'',
    at:dateText(event.at,lang),day:typeof event.at==='string'&&Number.isFinite(new Date(event.at).getTime())?new Date(event.at).toLocaleDateString(locale(lang)):'',
    omitted:event.details_omitted||0,count:Number.isInteger(event.count)?event.count:null};
 }
 // Resolve only exact IDs from the current, already permission-filtered state.
 // No links by historical name/number; a missing/archived object stays unavailable.
 function destination(row,current,has){
  if(!row||!current||row.operation==='deleted')return null;
  const find=(module,id)=>current[module]?.find(x=>x.id===id);
  if(row.module==='publishers'&&has('publishers.view')&&find('publishers',row.id))return {kind:'publisher',id:row.id};
  if(row.module==='notes'&&has('notes.view')&&find('notes',row.id))return {kind:has('notes.edit')?'task':'task-read',id:row.id};
  if(row.module==='ib'&&has('cards.view','ib.view','ib.edit')&&find('ib',row.id)?.card_id===row.card_id&&find('cards',row.card_id))return {kind:'ib',id:row.id,cardId:row.card_id};
  if(!row.card_id||!has('cards.view'))return null;
  if(!find('cards',row.card_id)){
   if(!find('archived_cards',row.card_id))return null;
   if(row.module==='cards'&&row.id===row.card_id)return {kind:'archived-card',id:row.card_id};
   if(['loans','completions'].includes(row.module)&&has(row.module==='loans'?'loans.view':'history.view')&&find(row.module,row.id)?.card_id===row.card_id)return {kind:'archived-history',id:row.id,cardId:row.card_id,module:row.module};
   return null;
  }
  if(['loans','completions'].includes(row.module)&&has(row.module==='loans'?'loans.view':'history.view')&&find(row.module,row.id)?.card_id===row.card_id)return {kind:has('loans.view','history.view','publishers.view')?'history':'history-read',id:row.id,cardId:row.card_id,module:row.module};
  if(row.module==='cards'&&row.changes?.some(c=>['geo_polygon','addresses','address_ids','geo_addresses'].includes(c.field))&&has('cards.view','geo.view','cards.edit','geo.edit'))return {kind:'geo',id:row.card_id};
  if(row.module==='ib'&&has('ib.view')&&find('ib',row.id)?.card_id===row.card_id)return {kind:'ib-read',id:row.id,cardId:row.card_id};
  if(row.module==='cards'&&row.id===row.card_id)return {kind:'card',id:row.card_id};
  return null;
 }
 const safe=(v)=>String(v??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'})[c]);
 function render(events,{lang='da',current=null,has=()=>false,compact=false}={}){
  let day=null;
  return records(events).map(event=>{
   const model=format(event,lang),group=day!==model.day;day=model.day;
   const title=(model.cardNumbers.length?tr(['Distrikt','Territory'],lang)+' '+model.cardNumbers.join(', ')+' – ':'')+model.title;
   const linked=new Set();
   const labelFor=(d,row)=>tr(({
    publisher:['Åbn forkynder','Open publisher'],geo:['Åbn korteditor','Open map editor'],
    task:['Åbn opgave','Open task'],'task-read':['Åbn opgave','Open task'],
    ib:['Åbn IB-post','Open do-not-call record'],'ib-read':['Åbn IB-post','Open do-not-call record'],
   })[d.kind]??(row.module==='loans'?['Åbn udlevering','Open assignment']:row.module==='completions'?['Åbn gennemgang','Open completion']:['Åbn distriktskort','Open territory card']),lang);
   const body=model.rows.map(row=>{
    const dest=destination(row.target,current,has),lines=row.changes.map(c=>'<div>'+safe(c)+'</div>').join('');
    const target={module:row.target.module,id:row.target.id,card_id:row.target.card_id,operation:row.target.operation,changes:records(row.target.changes).filter(c=>own(fields,c.field)).map(c=>({field:c.field}))};
    const key=dest?JSON.stringify([dest.kind,dest.id,dest.cardId,dest.module]):null;
    const showLink=dest&&(!compact||!linked.has(key));
    if(showLink)linked.add(key);
    const button=showLink?'<button type="button" class="link" data-activity-target="'+safe(JSON.stringify(target))+'">'+safe(compact?labelFor(dest,row.target):tr(['Åbn relevant post','Open related record'],lang))+' →</button>':row.target.operation==='deleted'?'<small>'+safe(tr(['Posten blev slettet ved handlingen','The record was deleted at the time of this action'],lang))+'</small>':'';
    return '<div class="activityRecord"><b>'+safe(row.title)+'</b>'+(row.context?' <small>'+safe(row.context)+'</small>':'')+lines+button+'</div>';
   }).join('');
   const extra=model.omitted?'<p class="hint">'+safe(model.omitted+' '+tr(['yderligere poster ikke vist','additional records not shown'],lang))+'</p>':'';
   if(compact){
    const time='<time datetime="'+safe(event.at)+'">'+safe(model.at||tr(['Ukendt tidspunkt','Unknown time'],lang))+'</time>';
    const meta=[model.actor?'<span class="activityActor">'+safe(model.actor)+'</span>':'',safe(model.result)].filter(Boolean).join(' · ');
    const headline=model.title+(model.cardNumbers.length?' · '+tr(['Distrikt','Territory'],lang)+' '+model.cardNumbers.join(', '):'');
    const legacy=model.legacy.map(c=>'<div>'+safe(c)+'</div>').join('');
    return (group?'<h3 class="activityDay">'+safe(day||tr(['Ukendt dato','Unknown date'],lang))+'</h3>':'')+
     '<article class="activityEvent activityEventCompact"><details><summary><span class="activityDot" aria-hidden="true">'+safe(model.icon)+'</span><span class="activitySummaryLines"><strong>'+safe(headline)+'</strong><small>'+(meta?meta+' · ':'')+time+'</small></span><span class="activityDetailsLabel">'+safe(tr(['Detaljer','Details'],lang))+'</span></summary>'+
     '<div class="activityCompactBody"><strong>'+safe(title)+'</strong><p class="hint">'+time+(meta?' · '+meta:'')+(model.count===null?'':' · '+safe(model.count+' '+tr(model.count===1?['post','record']:['poster','records'],lang)))+'</p>'+legacy+body+extra+'</div></details></article>';
   }
   const details=body?(model.rows.length>3?'<details><summary>'+safe(tr(['Vis ændringer','Show changes'],lang))+' ('+model.rows.length+')</summary>'+body+extra+'</details>':body+extra):extra;
   return (group?'<h3 class="activityDay">'+safe(day||tr(['Ukendt dato','Unknown date'],lang))+'</h3>':'')+
    '<article class="activityEvent"><div class="activityDot" aria-hidden="true">'+safe(model.icon)+'</div><div class="activityBody"><strong>'+safe(title)+'</strong><small>'+(model.actor?safe(model.actor)+' · ':'')+'<time datetime="'+safe(event.at)+'">'+safe(model.at||tr(['Ukendt tidspunkt','Unknown time'],lang))+'</time>'+(model.result?' · '+safe(model.result):'')+(model.count===null?'':' · '+safe(model.count+' '+tr(model.count===1?['post','record']:['poster','records'],lang)))+'</small>'+
    model.legacy.map(c=>'<div>'+safe(c)+'</div>').join('')+details+'</div></article>';
  }).join('');
 }
 async function navigate(row){
  const dest=destination(row,state,(...rights)=>ProfilesUI.has(...rights));
  if(!dest)return;
  if(dest.kind==='geo'){await closeRequested();if(!el('dialog').open&&destination(row,state,(...rights)=>ProfilesUI.has(...rights))?.kind==='geo')await GeoUI.openCard(dest.id);return;}
  if(dest.kind==='publisher')publisherProfile(dest.id);
  if(dest.kind==='task')Workspace.noteForm(dest.id);
  if(dest.kind==='task-read'){
   const note=state.notes.find(n=>n.id===dest.id);if(!note)return;
   openDialog('<h2>'+safe(tr(['Opgave','Task'],I18n.language()))+'</h2><p style="white-space:pre-wrap;overflow-wrap:anywhere">'+safe(note.text)+'</p>'+Workspace.taskOwner(note)+Workspace.taskSchedule(note)+Workspace.taskImages(note)+Workspace.taskHistory(note,false),I18n.language());
  }
  if(dest.kind==='ib')editIB(dest.id,dest.cardId);
  if(dest.kind==='ib-read'){
   detail(dest.cardId,'IB-bagside');const button=[...el('dialog').querySelectorAll('[data-id]')].find(n=>n.dataset.id===dest.id&&n.dataset.action==='ib');
   button?.closest('.line')?.scrollIntoView({block:'center'});
  }
  if(dest.kind==='card')detail(dest.id);
  if(dest.kind==='archived-card'||dest.kind==='archived-history'||dest.kind==='history-read'){
   const lang=I18n.language(),c=(dest.kind==='history-read'?state.cards:state.archived_cards).find(x=>x.id===(dest.cardId||dest.id));if(!c)return;
   const lines=[dest.kind==='history-read'?tr(['Nuværende post (skrivebeskyttet)','Current record (read only)'],lang):tr(['Nuværende status: Arkiveret','Current status: Archived'],lang)];
   if(dest.kind!=='archived-card'){
    const record=state[dest.module].find(x=>x.id===dest.id&&x.card_id===c.id);if(!record)return;
    if(dest.module==='loans'){
     if(ProfilesUI.has('publishers.view'))lines.push(tr(['Forkynder','Publisher'],lang)+': '+publisherName(record.publisher_id,tr(['Ukendt','Unknown'],lang)));
     lines.push(tr(['Udleveringsdato','Assignment date'],lang)+': '+(dateText(record.assigned,lang)||'—'));
     lines.push(tr(['Indleveringsdato','Return date'],lang)+': '+(dateText(record.returned,lang)||'—'));
    }else lines.push(tr(['Gennemgangsdato','Completion date'],lang)+': '+(dateText(record.date,lang)||'—'));
   }
   openDialog('<h2>'+safe(tr(['Distrikt','Territory'],lang)+' '+c.number+(c.name?' · '+c.name:''))+'</h2>'+lines.map(line=>'<p>'+safe(line)+'</p>').join(''),lang);
  }
  if(dest.kind==='history'){
   detail(dest.cardId,'Historik');
   const button=[...el('dialog').querySelectorAll('[data-id]')].find(n=>n.dataset.id===dest.id&&(n.dataset.admin==='correct'||n.dataset.module===dest.module));
   if(button){const line=button.closest('.line')||button;line.scrollIntoView({block:'center'});line.setAttribute('tabindex','-1');line.focus({preventScroll:true});}
  }
 }
 if(typeof document!=='undefined')document.addEventListener('click',async e=>{
  const b=e.target.closest('[data-activity-target]');if(!b)return;
  e.preventDefault();try{await navigate(JSON.parse(b.dataset.activityTarget));}catch(err){toast(err);}
 });
 return {actions,fields,actionLabel,format,render,destination,navigate};
})();
if(typeof module!=='undefined'&&module.exports)module.exports=ActivityView;
