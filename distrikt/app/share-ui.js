'use strict';
Object.assign(I18n.english,{
 'Side 3 og videre · Adresseliste':'Page 3 onward · Address list',
 'Adresseliste':'Address list',
 'Adresser i dette distrikt':'Addresses in this territory',
 'Kortets adresseliste mangler. Dan en ny forhåndsvisning.':'The address list is missing. Generate a new preview.',
 'Alle adresser fra kortets godkendte adressevalg, grupperet efter vej og postnummer.':'All addresses from the approved card selection, grouped by street and postcode.',
 '{count} adresser':'{count} addresses',
 '{count} registrerede vejlinjer':'{count} recorded street lines',
 'Manuelle nummerintervaller vises, som de er registreret.':'Manual number ranges are shown exactly as recorded.',
 'Ingen adresser er registreret til offentlig visning.':'No addresses are registered for public viewing.',
 'Jeg har kontrolleret alle PDF-sider, inklusive adresselisten, og godkender deling samt automatisk opdatering af datoerne.':'I have reviewed all PDF pages, including the address list, and approve sharing and automatic date updates.',
 'Del en godkendt PDF uden login, mens kortet er udleveret. Side 1 er kortet, side 2 printforsiden, og side 3 og videre viser adresselisten. IB-listen bliver på det fysiske korts bagside.':'Share an approved PDF without sign-in while a card is issued. Page 1 is the map, page 2 the print front, and page 3 onward the address list. The do-not-call list stays on the physical card back.'
});
const ShareUI={loadSequence:0,qrSequence:0,connecting:false,publishing:false,data:null,busy:false,timer:null,pending:null,
 connection:null,connectionSequence:0,connectionChecking:false,activity:null,failedHouseChoice:null,retryingIds:new Set(),
 uploadRequestId(){return 'ltm-'+Date.now().toString(36)+'-'+Math.random().toString(36).slice(2)+'-'+Math.random().toString(36).slice(2);},
 imageData(blob){
  return new Promise((resolve,reject)=>{
   const reader=new FileReader();
   reader.onload=()=>resolve(reader.result);
   reader.onerror=()=>reject(Error(I18n.text('Kortbilledet kunne ikke læses.')));
   reader.readAsDataURL(blob);
  });
 },
 activityHTML(){
  const a=this.activity;if(!a)return '';
  const labels={preparing:'Forbereder kortbilledet…',generating:'Genererer kortbilledet…',submitting:'Gemmer godkendelsen i uploadkøen…',queued:'Venter på at Google-upload starter',uploading:'Uploader til Google Drive…',complete:a.preview?'Færdig · forhåndsvisningen er klar (ikke uploadet)':'Færdig · Google Drive har bekræftet uploaden',error:'Handlingen kunne ikke gennemføres'};
  const active=['preparing','generating','submitting','uploading'].includes(a.phase);
  const number=a.preview?a.number:state?.cards?.find(c=>c.id===a.id)?.number;
  const retry=a.retry==='house'?'retry-house-numbers':a.retry==='update'?'update':null;
  return `<span class="shareActivityLine">${active?'<span class="shareSpinner" aria-hidden="true"></span>':''}<strong>${number?ui('Kort')+' '+esc(number)+' · ':''}${ui(labels[a.phase]||labels.error)}</strong></span>${a.error?`<span class="shareActivityError">${esc(a.error)}</span>`:''}${retry?`<button type="button" data-share="${retry}" ${retry==='update'?`data-id="${esc(a.id)}"`:''}>${ui('Prøv igen')}</button>`:''}`;
 },
 progress(phase,id,options={}){
  this.activity={phase,id,...options};
  for(const key of ['shareActivity','shareProgress']){const node=el(key);if(node)node.innerHTML=this.activityHTML();}
 },
 mountProgress(){
  const dialog=el('dialog');if(!dialog?.open||el('shareProgress')||typeof document.createElement!=='function')return;
  const node=document.createElement('p');node.id='shareProgress';node.className='shareProgress';node.setAttribute('role','status');node.setAttribute('aria-live','polite');node.innerHTML=this.activityHTML();dialog.prepend(node);
 },
 observeUpload(rows){
  const a=this.activity;if(!a?.watchUpload)return;const row=rows.find(r=>r.card_id===a.id);if(!row)return;
  if(row.upload_active)this.progress('uploading',a.id,{watchUpload:true});
  else if(['queued','retry'].includes(row.status))this.progress('queued',a.id,{watchUpload:true});
  else if(['ready','published'].includes(row.status)&&!row.outdated)this.progress('complete',a.id);
  else if(['failed','review','withdraw_failed'].includes(row.status))this.progress('error',a.id,{error:row.error||I18n.text('Uploaden blev afbrudt. Kontrollér forbindelsen, og prøv igen.')});
 },
 async retryUpload(id){
  if(this.retryingIds.has(id))return;this.retryingIds.add(id);
  try{await this.write('retry',{card_id:id});}
  finally{this.retryingIds.delete(id);}
 },
 connectionHTML(){return `<section class="driveConnectionPanel"><h3>Google Drive</h3><p><span data-ui="Forbind kontoen til godkendte digitale kort. Deling og QR administreres på sin egen fane.">Forbind kontoen til godkendte digitale kort. Deling og QR administreres på sin egen fane.</span></p><div id="driveConnectionStatus">${this.connectionContent()}</div></section>`;},
 connectionContent(){const d=this.connection;if(!d)return '<p>Henter forbindelsen…</p>';return `<p class="badge">${d.connected?ui('Google-forbindelse gemt · {account}',{account:d.account||'Google Drive'}):ui('Google Drive er ikke forbundet')}</p><details ${!d.connected?'open':''}><summary>${ui('Forbind din Google-konto')}</summary><ol><li>${ui('Følg docs/GOOGLE-DRIVE.md i programpakken for at oprette Google-klienten.')}</li><li>${ui('Kør Forbind-Google-Drive på din Mac eller Windows-pc, og vælg klientfilen.')}</li><li>${ui('Vælg den dannede forbindelsesfil nedenfor. Filen indeholder loginadgang; slet den fra Downloads bagefter.')}</li></ol><label>${ui('Forbindelsesfil')} <input id="driveConnection" ${this.connecting?'disabled':''} type="file" accept=".json,application/json"></label></details>${d.connected?`<button data-share="disconnect">${ui('Afbryd Google-forbindelsen')}</button><p class="hint">${ui('Afbrydelse stopper upload. Allerede delte billeder forbliver tilgængelige, indtil du fjerner deres deling.')}</p>`:''}<button data-share="connection-load">${ui('Opdater forbindelse')}</button>${d.connected?`<button data-share="connection-check">${ui('Kontrollér gemt Google-forbindelse')}</button>`:''}<p id="driveConnectionCheck" role="status"></p>`;},
 async loadConnection({required=false}={}){
  const sequence=++this.connectionSequence,node=el('driveConnectionStatus');
  try{const data=await(await api('/api/connections/drive')).json();if(sequence!==this.connectionSequence)return false;this.connection=data;if(node&&el('driveConnectionStatus')===node&&!this.connecting)node.innerHTML=this.connectionContent();return true;}
  catch(error){if(sequence===this.connectionSequence&&node&&el('driveConnectionStatus')===node)I18n.errorContent(node,error);if(required)throw error;return false;}
 },
 async checkConnection(){
  if(this.connectionChecking)return;this.connectionChecking=true;
  const node=el('driveConnectionCheck');
  if(node)node.textContent=I18n.text('Kontrollerer Google-forbindelsen…');
  try{const result=await(await api('/api/share/check',{})).json();
   if(node&&el('driveConnectionCheck')===node)node.textContent=I18n.format('Google Drive-forbindelse kontrolleret · {account}',{account:result.account||'Google Drive'});
  }catch(error){if(node&&el('driveConnectionCheck')===node)I18n.errorContent(node,error);else toast(error);}
  finally{this.connectionChecking=false;}
 },
 context(){return {page,generation:openDialog.generation,dialogOpen:!!el('dialog').open,revision:state.revision};},
 sameContext(c){return c&&c.page===page&&c.generation===openDialog.generation&&(!c.dialogOpen||el('dialog').open)&&c.revision===state.revision;},
 async connectFile(file,node){
  if(this.connecting)return;this.connecting=true;node.disabled=true;const context=this.context(),current=()=>this.sameContext(context)&&el('driveConnection')===node;
  try{if(file.size>32768)throw Error(I18n.text('Vælg den lille Google-forbindelsesfil.'));const text=await file.text();if(!current())return;let data;try{data=JSON.parse(text);}catch{throw Error(I18n.text('Forbindelsesfilen er ikke gyldig JSON. Vælg den dannede forbindelsesfil.'));}
   await confirmedWrite('/api/share/connect',data,async()=>{await this.loadConnection({required:true});if(current())toast(I18n.text('Google Drive er forbundet. Slet forbindelsesfilen fra Downloads.'));return true;});
  }finally{this.connecting=false;if(el('driveConnection')===node){node.value='';node.disabled=false;}await this.loadConnection();}
 },
 html(){return `<section class="panel" id="settings-sharing"><h2>${ui("Deling og QR · Google Drive")}</h2><p>${ui("Del en godkendt PDF uden login, mens kortet er udleveret. Side 1 er kortet, side 2 printforsiden, og side 3 og videre viser adresselisten. IB-listen bliver på det fysiske korts bagside.")}</p>${!state.profile||ProfilesUI.has('settings.manage')?`<form id="driveTransparencyForm" class="settingsSection"><label for="driveMapTransparency">${ui('Gennemsigtighed')} · <output id="driveTransparencyValue">${MapExport.publicTransparency()} %</output></label><input type="range" id="driveMapTransparency" name="drive_map_transparency" min="0" max="100" step="1" value="${MapExport.publicTransparency()}"><p class="hint">${ui('0 % = helt synlig kortbaggrund. 100 % = skjult kortbaggrund. Besøgsprikker, husnumre og distriktsgrænser bevarer deres farver. Gælder nye digitale kortbilleder på Google Drive.')}</p><button class="primary">${ui('Gem indstillinger')}</button></form>`:''}<div id="shareStatus">${this.content()}</div></section>`;},
 addressPreview(recipe){
  const entries=recipe.address_list;
  if(!Array.isArray(entries))throw Error(I18n.text('Kortets adresseliste mangler. Dan en ny forhåndsvisning.'));
  const groups=[];
  for(const entry of entries){
   const road=String(entry.road||''),postcode=String(entry.postcode||'');
   if(!groups.length||groups[groups.length-1].road!==road||groups[groups.length-1].postcode!==postcode)groups.push({road,postcode,rows:[]});
   groups[groups.length-1].rows.push(String(entry.label||''));
  }
  const manual=entries.some(e=>e.manual),count=ui(manual?'{count} registrerede vejlinjer':'{count} adresser',{count:entries.length});
  return `<h3>${ui('Side 3 og videre · Adresseliste')}</h3><div id="shareAddressPreview" class="shareAddressSheet" role="group" ${I18n.attribute('aria','Adresseliste')}><div class="shareAddressHead"><small>LTM / ${ui('Adresser i dette distrikt')}</small><h4>${ui('Adresseliste')}</h4><span>${ui('Kort')} ${esc(recipe.card.number)} · ${esc(recipe.card.name||'')}</span></div><div class="shareAddressMeta"><span>${ui('Alle adresser fra kortets godkendte adressevalg, grupperet efter vej og postnummer.')}</span><strong>${count}</strong></div><div class="shareAddressColumns">${groups.map(g=>`<section class="shareAddressGroup"><h5>${esc(g.road)}${g.postcode?' · '+esc(g.postcode):''}</h5><ul>${g.rows.map(label=>`<li>${esc(label)}</li>`).join('')}</ul></section>`).join('')||`<p>${ui('Ingen adresser er registreret til offentlig visning.')}</p>`}</div>${manual?`<p class="shareAddressFoot">${ui('Manuelle nummerintervaller vises, som de er registreret.')}</p>`:''}${(recipe.card.source_notices||[]).map(notice=>`<p class="shareAddressFoot">${esc(notice)}</p>`).join('')}</div>`;
 },
 content(){const d=this.data;if(!d)return `<button data-share="load">${ui("Vis forbindelse og delte kort")}</button>`;const byId=new Map(d.cards.map(r=>[r.card_id,r])),rows=[...state.cards.map(c=>({...byId.get(c.id),card_id:c.id,number:c.number,name:c.name,status:byId.get(c.id)?.status||'unpublished',mapped:!!(c.geo_polygon?.length||c.geo_addresses?.length||c.address_ids?.length),manual:!!c.addresses?.length&&!c.geo_addresses?.length&&!c.address_ids?.length})),...d.cards.filter(r=>!state.cards.some(c=>c.id===r.card_id)).map(r=>({...r,mapped:false,manual:false}))].sort((a,b)=>cmp(a.number,b.number));return `<div class="between"><span class="badge">${d.connected?ui('Google Drive er forbundet'):ui('Google Drive er ikke forbundet')}</span><div class="actions"><button data-share="load">${ui("Opdater status")}</button>${d.connected&&(!state.profile||ProfilesUI.has('sharing.manage','cards.view','geo.view','loans.view','history.view'))?'<button data-share="batch">'+ui('Gennemgå alle kort til udgivelse')+'</button>':''}</div></div><p class="hint">${ui("Vælg Opdater Google Drive-upload ved kortet nedenfor. Du ser billedet før deling. HA uploader bagefter og forsøger igen ved midlertidige fejl, også når browseren lukkes. Offentlig adgang åbnes ved udlevering og lukkes ved aflevering, når appen kan nå Google. Ændringer kan være forsinkede, hvis appen er stoppet eller uden forbindelse. Samme QR-link virker igen ved genudlevering, også for tidligere kortholdere. Efter adresse-/IB-ændringer fjernes adgangen til det gamle billede, når appen kan nå Google. Du skal danne og godkende et nyt billede; QR-linket bevares.")}</p><div id="shareActivity" class="shareProgress" role="status" aria-live="polite">${this.activityHTML()}</div>${rows.length?`<div class="tablewrap"><table><thead><tr><th>${ui("Kort")}</th><th>${ui("Status")}</th><th>${ui("Senest publiceret")}</th><th></th></tr></thead><tbody>${rows.map(r=>`<tr><td>${esc(r.number)}${r.name?`<small>${esc(r.name)}</small>`:''}</td><td>${r.upload_active?'<span class="shareSpinner" aria-hidden="true"></span> ':''}${ui(this.label(r))}${r.render_refresh?`<small>${ui('Dan og godkend et nyt kortbillede for at opdatere billedet på Google Drive.')}</small>`:''}${r.date_error?'<small>'+esc(I18n.text(r.date_error))+'</small>':''}${r.error?`<small>${esc(r.error)}</small>`:''}${r.close_error?`<small>${esc(r.close_error)}</small>`:''}</td><td>${r.published?esc(new Date(r.published).toLocaleString('da-DK')):'—'}</td><td><div class="actions"><button data-share="update" data-id="${esc(r.card_id)}" ${!d.connected||(!r.mapped&&!r.manual)?'disabled':''} ${I18n.attribute('title',!r.mapped&&!r.manual?'Tilføj kortets geografiske grænse, adresser eller manuelle vejlinjer først':!d.connected?'Forbind Google Drive først':'Dan og kontrollér et nyt kortbillede')}>${ui("Opdater Google Drive-upload")}</button>${!r.mapped?`<small>${ui('Geografisk kort mangler')}</small>`:''}${r.status==='published'&&!r.access_pending&&r.url?`<a class="button" target="_blank" rel="noopener" href="${esc(r.url)}">${ui("Åbn preview")}</a>`:''}${['published','ready','access_retry','access_failed'].includes(r.status)&&(r.front_url||r.url)&&!r.outdated?`<button data-share="qr" data-id="${esc(r.card_id)}">${ui("QR-kode")}</button>`:''}${r.close_error||['access_retry','access_failed','withdraw_retry','withdraw_failed'].includes(r.status)?`<button data-share="retry" data-id="${esc(r.card_id)}">${ui("Prøv adgangsændring igen")}</button>`:''}${['retry','failed'].includes(r.status)?`<button data-share="retry" data-id="${esc(r.card_id)}">${ui("Prøv upload igen")}</button>`:''}${r.file_id&&r.status!=='private'?`<button data-share="withdraw" data-id="${esc(r.card_id)}">${ui("Fjern offentlig adgang")}</button>`:''}</div></td></tr>`).join('')}</tbody></table></div>`:`<p>${ui("Ingen kort er publiceret endnu.")}</p>`}`;},
 label(r){if(r.upload_active)return 'Uploader til Google Drive';if(r.date_update_pending&&!r.date_error)return 'Kortets datoer opdateres automatisk';if(r.outdated)return 'Kortet er ændret · nyt billede nødvendigt';if(r.status==='access_failed')return 'Adgangsændring stoppet · billedet kan stadig være offentligt';if(r.access_pending)return r.issued&&!r.close_pending?'Afventer åbning hos Google':'Afventer lukning hos Google · billedet kan stadig være offentligt';return ({unpublished:'Ikke uploadet',queued:'Venter på upload',retry:'Forsøger upload igen',failed:'Upload stoppet efter 5 forsøg',published:'Åbent · kortet er udleveret',ready:'Lukket · kortet er ikke udleveret',access_retry:'Afventer Google-adgang',withdraw_retry:'Forsøger at fjerne gammel deling',withdraw_failed:'Gammel deling kunne ikke fjernes',private:'Privat · deling fjernet manuelt',review:'Kontrollér og publicér igen'}[r.status]||r.status);},
 async load({required=false}={}){
  clearTimeout(this.timer);const sequence=++this.loadSequence,node=el('shareStatus');
  try{const data=await(await api('/api/share/status')).json();if(sequence!==this.loadSequence)return;this.data=data;this.observeUpload(data.cards);
   if(state)state.public_maps=data.cards.filter(r=>['published','ready','access_retry','access_failed'].includes(r.status)&&!r.outdated&&(r.front_url||r.url)).map(r=>({card_id:r.card_id,url:r.front_url||r.url}));
   if(node&&el('shareStatus')===node&&!this.connecting)node.innerHTML=this.content();
   if(data.cards.some(r=>['queued','retry','withdraw_retry','access_retry'].includes(r.status)||r.access_pending||r.date_update_pending))this.timer=setTimeout(()=>this.load(),5000);return true;
  }catch(error){if(sequence===this.loadSequence&&node&&el('shareStatus')===node&&!this.connecting)I18n.errorContent(node,error);if(required)throw error;}
 },
 async update(id){
  if(this.busy||this.opening||this.publishing)return;this.opening=true;
  try{await closeRequested();if(el('dialog').open)return;this.progress('preparing',id);const context=this.context();if(!GeoUI.loaded)await GeoUI.load();if(!this.sameContext(context))return;
   if(!card(id))throw Error(I18n.text('Kortet findes ikke længere.'));detail(id);this.mountProgress();await this.prepare(id);
  }catch(error){this.progress('error',id,{error:error?.message||I18n.text('Kortbilledet kunne ikke dannes.'),retry:'update'});throw error;}finally{this.opening=false;}
 },
 async prepare(id){
  if(this.busy||this.publishing)throw Error(I18n.text('Vent på det igangværende kortbillede.'));this.busy=true;this.pending=null;this.progress('preparing',id);this.mountProgress();const context=this.context(),map=DistrictMap.map,validMap=!!map&&DistrictMap.id===id,current=()=>this.sameContext(context)&&DistrictMap.map===map&&DistrictMap.id===id;
  try{
  const manualCandidate=!!card(id)?.addresses?.length&&!card(id)?.geo_addresses?.length&&!card(id)?.address_ids?.length;
   if(!validMap&&!manualCandidate)throw Error(I18n.text('Åbn kortets geografiske visning først.'));
   const recipe=await(await api('/api/share/prepare',{card_id:id})).json();if(!current())return;
   const manualOnly=recipe.geography_missing;
   if(!manualOnly){await MapBackground.change('districtMap',state.offline_basemap?.bounds_cover_area?'protomaps':'road');if(!current())return;}
   this.progress('generating',id);
   const blob=await MapExport.blob(id,manualOnly?'local':'osm',{publicCard:recipe.card,publicMembers:recipe.members,...(recipe.pdf?{sharedPdf:true}:{}),...(manualOnly?{manualFrontRows:recipe.manual_front_rows,manualIBWithheld:recipe.manual_ib_withheld}:{})});if(!current())return;
   let png=await this.imageData(blob);if(!current())return;
   const front=recipe.pdf?await this.imageData(await MapExport.sharedFront(recipe)):null;if(!current())return;
   if(recipe.date_updates){const preview=await(await api('/api/share/date-preview',{card_id:id,fingerprint:recipe.fingerprint,date_fingerprint:recipe.date_fingerprint,png})).json();if(!current())return;png=preview.png;}
   this.pending={card_id:id,fingerprint:recipe.fingerprint,render_revision:recipe.render_revision,png,request_id:this.uploadRequestId(),showHouseNumbers:true,...(front?{front_png:front}:{}),...(recipe.date_updates?{date_updates:true,date_fingerprint:recipe.date_fingerprint}:{})};
   this.previewRecipe={recipe,manualOnly,background:manualOnly?{}:MapExport.osmSnapshot(id,{tight:true,publicCard:recipe.card,publicMembers:recipe.members})};
   const addressPage=front&&recipe.render_revision>=13?this.addressPreview(recipe):'';
   const pages=front?`<h3>${ui('Side 1 · Digitalt kort')}</h3><img id="shareMapPreview" class="sharePreview" src="${png}" ${I18n.attribute('alt','Side 1 · Digitalt kort')}><h3>${ui('Side 2 · Kortets printforside')}</h3><img class="sharePreview" src="${front}" ${I18n.attribute('alt','Side 2 · Kortets printforside')}>${addressPage}`:`<img id="shareMapPreview" class="sharePreview" src="${png}" ${I18n.attribute('alt','Kortbilledet som bliver delt')}>`;
   this.progress('complete',id,{preview:true,number:recipe.card.number});this.failedHouseChoice=null;
   openDialog(`<h2>${ui('Publicér kort {number}',{number:recipe.card.number})}</h2><div id="shareProgress" class="shareProgress" role="status" aria-live="polite">${this.activityHTML()}</div><p>${ui(front?'Mens kortet er udleveret, kan alle med linket åbne, hente og videresende PDF-filen. Ellers gemmes den privat til næste udlevering.':'Mens kortet er udleveret, kan alle med QR-linket se, hente og videresende billedet uden login. Ellers gemmes det privat til næste udlevering.')}</p>${recipe.manual_ib_withheld?`<p class="notice warning">${ui('Nogle manuelle vejlinjer er udeladt, fordi de ikke kunne kontrolleres sikkert mod IB.')}</p>`:''}${manualOnly?'':`<label class="check"><input type="checkbox" id="shareHouseNumbers" checked> ${ui('Vis husnumre og streger på kortet')}</label>`}${pages}<label class="check"><input type="checkbox" id="shareApproved"> ${ui(front?'Jeg har kontrolleret alle PDF-sider, inklusive adresselisten, og godkender deling samt automatisk opdatering af datoerne.':recipe.date_updates?'Jeg har kontrolleret kortbilledet og godkender deling samt automatisk opdatering af de to datoer.':'Jeg har kontrolleret kortbilledet og vil dele det.')}</label><div class="actions"><button data-share="publish" id="sharePublish" class="primary" disabled>${ui('Publicér på Google Drive')}</button><button data-action="close">${ui('Annuller')}</button></div><p class="hint">${ui(recipe.date_updates?'Det godkendte kortgrundlag gemmes lokalt. De to datoer opdateres på samme Google-fil og QR-link, når registreringerne ændres. Øvrige kortændringer kræver nyt preview og godkendelse.':'Opdatering bruger samme fil og QR-link. Der uploades kun billedet ovenfor.')}</p>`);this.approvalContext=this.context();
  }catch(error){if(!validMap||current())throw error;}finally{this.busy=false;}
 },
 async updateHouseNumbers(checked){
  if(this.busy||this.publishing||!this.pending||!this.previewRecipe){const toggle=el('shareHouseNumbers');if(toggle&&this.pending)toggle.checked=this.pending.showHouseNumbers;return;}
  const {recipe,manualOnly,background}=this.previewRecipe,context=this.approvalContext,pending=this.pending,image=el('shareMapPreview'),toggle=el('shareHouseNumbers'),approve=el('shareApproved'),publish=el('sharePublish');
  if(!image||!toggle||!this.sameContext(context))return;
  this.busy=true;toggle.disabled=true;approve.checked=false;approve.disabled=true;publish.disabled=true;this.progress('generating',pending.card_id);
  try{
   const blob=await MapExport.blob(pending.card_id,'local',{...background,publicCard:recipe.card,publicMembers:recipe.members,sharedPdf:!!recipe.pdf,showHouseNumbers:checked});
   let png=await this.imageData(blob);
   if(!this.sameContext(context)||this.pending!==pending||el('shareMapPreview')!==image)return;
   if(recipe.date_updates){const preview=await(await api('/api/share/date-preview',{card_id:pending.card_id,fingerprint:recipe.fingerprint,date_fingerprint:recipe.date_fingerprint,png})).json();png=preview.png;}
   if(!this.sameContext(context)||this.pending!==pending||el('shareMapPreview')!==image)return;
   // A user must explicitly approve the newly generated image, even if the checkbox changed during rendering.
   approve.checked=false;pending.png=png;pending.showHouseNumbers=checked;pending.request_id=this.uploadRequestId();image.src=png;this.failedHouseChoice=null;this.progress('complete',pending.card_id,{preview:true,number:recipe.card.number});
  }catch(error){if(el('shareHouseNumbers')===toggle){toggle.checked=pending.showHouseNumbers;this.failedHouseChoice=checked;this.progress('error',pending.card_id,{error:error?.message||I18n.text('Kortbilledet kunne ikke dannes.'),retry:'house'});}throw error;}
  finally{this.busy=false;if(el('shareHouseNumbers')===toggle){toggle.disabled=false;approve.disabled=false;}}
 },
 async retryHouseNumbers(){if(this.failedHouseChoice!==null&&this.failedHouseChoice!==undefined)await this.updateHouseNumbers(this.failedHouseChoice);},
 async publish(){
  if(this.publishing||this.busy||!el('shareApproved')?.checked||!this.pending)return;
  if(!this.sameContext(this.approvalContext))throw Error(I18n.text('Kortdata er ændret. Dan og kontrollér et nyt preview.'));
  const button=el('sharePublish'),pending=this.pending,context=this.context();this.publishing=true;button.disabled=true;const toggle=el('shareHouseNumbers');if(toggle)toggle.disabled=true;this.progress('submitting',pending.card_id);
  try{const payload={...pending};delete payload.showHouseNumbers;await confirmedWrite('/api/share/publish',payload,async()=>{if(this.pending===pending)this.pending=null;this.progress('queued',pending.card_id,{watchUpload:true});
   if(this.sameContext(context)){closeDialog();page='Indstillinger';Navigation.settingsSection='sharing';render();}
   await this.load({required:true});toast(I18n.text('Billedet er lagt i uploadkøen. Du kan lukke browseren.'));return true;});
  }catch(error){if(el('sharePublish')===button){button.disabled=false;this.progress('error',pending.card_id,{error:error?.message||I18n.text('Uploaden blev afbrudt. Kontrollér forbindelsen, og prøv igen.')});}throw error;}finally{this.publishing=false;if(el('shareHouseNumbers')===toggle)toggle.disabled=false;}
 },
 async startBatch(){
  if(this.busy||this.opening||this.publishing)return;
  this.opening=true;
  try{await closeRequested();}
  finally{this.opening=false;}
  if(el('dialog').open)return;
  const cards=[...state.cards].sort((a,b)=>cmp(a.number,b.number));
  if(!cards.length)return;
  this.batch={cards,index:0,approved:[],skipped:[],current:null,context:this.context()};
  openDialog('<div id="shareBatch"></div>');
  this.batch.context=this.context();
  await this.batchRender();
 },
 batchPanel(content){
  const node=el('shareBatch');
  if(node)node.innerHTML=`<h2>${ui('Samlet udgivelse på Google Drive')}</h2>${content}<div class="actions"><button data-action="close">${ui('Luk')}</button></div>`;
 },
 async batchRender(showNumbers=true){
  const batch=this.batch;
  if(this.busy||!batch||!this.sameContext(batch.context)||!el('shareBatch'))return;
  const current=batch.cards[batch.index];
  batch.current=null;
  if(!current){
   this.batchPanel(`<p>${ui('{count} kort godkendt til upload',{count:batch.approved.length})}</p>${batch.skipped.length?`<p>${ui('Sprunget over')}: ${batch.skipped.map(esc).join(', ')}</p>`:''}
    ${batch.approved.length?`<p>${ui('Udleverede kort kan åbnes af alle med linket. Øvrige kort uploades privat. Datoer opdateres automatisk, hvor funktionen er tilgængelig.')}</p><button class="primary" data-share="batch-publish">${ui('Udgiv alle godkendte kort')}</button>`:''}`);
   return;
  }
  const heading=`<p>${ui('Kort')} ${esc(current.number)} · ${esc(current.name||'')} · ${batch.index+1}/${batch.cards.length}</p>`;
  this.busy=true;
  this.batchPanel(heading+`<p role="status">${ui('Genererer kortbilledet…')}</p>`);
  try{
   if(!GeoUI.loaded)await GeoUI.load();
   const id=current.id,recipe=await(await api('/api/share/prepare',{card_id:id})).json();
   const {card:publicCard,members:publicMembers}=recipe;
   let png=await this.imageData(await MapExport.blob(id,'local',{publicCard,publicMembers,sharedPdf:!!recipe.pdf,showHouseNumbers:showNumbers,
    manualFrontRows:recipe.manual_front_rows,manualIBWithheld:recipe.manual_ib_withheld}));
   const front=recipe.pdf?await this.imageData(await MapExport.sharedFront(recipe)):null;
   const fingerprint={card_id:id,fingerprint:recipe.fingerprint,date_fingerprint:recipe.date_fingerprint};
   if(recipe.date_updates)png=(await(await api('/api/share/date-preview',{...fingerprint,png})).json()).png;
   if(!el('shareBatch'))return;
   if(!this.sameContext(batch.context)){
    this.batchPanel(`<p role="alert">${ui('Kortdata er ændret. Dan og kontrollér et nyt preview.')}</p>`);
    return;
   }
   batch.current={...fingerprint,render_revision:recipe.render_revision,png,request_id:this.uploadRequestId(),
    ...(front?{front_png:front}:{}),...(recipe.date_updates?{date_updates:true}:{})};
   this.batchPanel(heading+
    (recipe.geography_missing?'':`<p class="hint">${ui('Forhåndsvisningen viser kortet med lokalt gemte vejlinjer.')}</p>`)+
    (recipe.manual_ib_withheld?`<p class="notice warning">${ui('Nogle manuelle vejlinjer er udeladt, fordi de ikke kunne kontrolleres sikkert mod IB.')}</p>`:'')+
    (recipe.geography_missing?'':`<label class="check"><input type="checkbox" id="shareBatchNumbers" ${showNumbers?'checked':''}> ${ui('Vis husnumre og streger på kortet')}</label>`)+
    `<img class="sharePreview" src="${png}" ${I18n.attribute('alt','Side 1 · Digitalt kort')}><div class="actions"><button class="primary" data-share="batch-approve">${ui('Godkend kort og fortsæt')}</button><button data-share="batch-skip">${ui('Spring kort over')}</button></div>`);
  }catch(error){
   if(this.sameContext(batch.context))this.batchPanel(heading+`<p role="alert">${esc(error.message)}</p><div class="actions"><button data-share="batch-render">${ui('Prøv igen')}</button><button data-share="batch-skip">${ui('Spring kort over')}</button></div>`);
  }finally{this.busy=false;}
 },
 batchAdvance(approved){
  const batch=this.batch;
  if(this.busy||!batch||!this.sameContext(batch.context)||!batch.cards[batch.index])return;
  const number=batch.cards[batch.index].number;
  if(approved){
   if(!batch.current)return;
   batch.approved.push({number,payload:batch.current});
  }else batch.skipped.push(number);
  batch.index++;
  return this.batchRender();
 },
 async batchPublish(){
  const batch=this.batch;
  if(this.busy||this.publishing||!batch?.approved.length||!this.sameContext(batch.context)||batch.index!==batch.cards.length)return;
  this.publishing=true;
  const failures=[];
  let queued=0;
  try{
   for(const item of batch.approved){
    if(el('shareBatch'))this.batchPanel(`<p role="status">${ui('Kort')} ${esc(item.number)} · ${queued+failures.length+1}/${batch.approved.length}</p>`);
    try{await confirmedWrite('/api/share/publish',item.payload);queued++;}
    catch(error){failures.push({number:item.number,error:I18n.text(error.message)});}
   }
   batch.approved=[];
   if(el('shareBatch'))this.batchPanel(`<p role="status">${ui('{count} kort lagt i uploadkøen',{count:queued})}</p>${failures.length?`<ul>${failures.map(item=>`<li>${esc(item.number)} · ${esc(item.error)}</li>`).join('')}</ul>`:''}`);
   else toast(I18n.format('{count} kort lagt i uploadkøen',{count:queued}));
   await this.load();
  }finally{this.publishing=false;}
 },
 async qr(id){
  const sequence=++this.qrSequence,context=this.context(),loaded=await this.load();if(!loaded||sequence!==this.qrSequence||!this.sameContext(context))return;
  const row=this.data?.cards.find(r=>r.card_id===id),url=row?.front_url||row?.url;if(!url)throw Error(I18n.text('Upload kortet først.'));
  const svg=await(await api('/api/share/qr?card_id='+encodeURIComponent(id))).text();if(sequence!==this.qrSequence||!this.sameContext(context))return;
  const latest=this.data?.cards.find(r=>r.card_id===id);if(!latest||latest.outdated||!['published','ready','access_retry','access_failed'].includes(latest.status)||(latest.front_url||latest.url)!==url)return;
  const data='data:image/svg+xml;charset=utf-8,'+encodeURIComponent(svg);openDialog(`<h2>${ui('QR · kort {number}',{number:row.number})}</h2><img class="qrPreview" src="${data}" ${I18n.attribute('alt','QR-kode til kortbilledet')}><p><a target="_blank" rel="noopener" href="${esc(url)}">${ui('Åbn Google-linket')}</a></p><div class="actions"><a class="button" href="${data}" download="QR-kort-${esc(row.number).replace(/[^0-9A-Za-z_-]/g,'_')}.svg">${ui('Hent QR-kode')}</a><button data-share="print-qr" data-id="${esc(id)}">${ui('Print QR-mærke')}</button><button data-action="close">${ui('Luk')}</button></div><p class="hint">${ui('Linket er lukket for offentlig adgang, når kortet ikke er udleveret. QR-koden ændres ikke ved opdatering eller genudlevering. Tidligere kortholdere med samme link kan derfor også åbne det, når det genåbnes. Den vises automatisk nederst til højre på kortets forside og følger med ved print.')}</p>`);
 },
 async printQR(id){const row=this.data?.cards.find(r=>r.card_id===id);if(!row)return;const win=window.open('','_blank');if(!win)throw Error(I18n.text('Tillad et nyt vindue til print.'));try{const svg=await(await api('/api/share/qr?card_id='+encodeURIComponent(id))).text();if(win.closed)return;win.document.write(`<!doctype html><meta charset="utf-8"><title>${esc(I18n.format('QR · kort {number}',{number:row.number}))}</title><style>body{font:14px Arial;margin:15mm;color:black}img{width:35mm;height:35mm;display:block}@page{size:A4;margin:15mm}@media print{button{display:none}}</style><button id="print">${ui("Print QR-mærke")}</button><p>${ui('kort {number}',{number:row.number})}</p><img src="data:image/svg+xml;charset=utf-8,${encodeURIComponent(svg)}" ${I18n.attribute('alt','QR-kode')}>`);win.document.close();win.document.getElementById('print').addEventListener('click',()=>win.print());}catch(error){win.close();throw error;}},
 async write(action,data){return confirmedWrite('/api/share/'+action,data,async()=>{if(action==='disconnect')await this.loadConnection({required:true});else await this.load({required:true});return true;});},
 async handle(action,id){switch(action){case 'connection-load':await this.loadConnection();break;case 'connection-check':await this.checkConnection();break;case 'load':await this.load();break;case 'batch':await this.startBatch();break;case 'batch-render':await this.batchRender();break;case 'batch-approve':this.batchAdvance(true);break;case 'batch-skip':this.batchAdvance(false);break;case 'batch-publish':await this.batchPublish();break;case 'prepare':await this.prepare(id);break;case 'update':await this.update(id);break;case 'publish':await this.publish();break;case 'retry-house-numbers':await this.retryHouseNumbers();break;case 'qr':await this.qr(id);break;case 'print-qr':await this.printQR(id);break;case 'retry':await this.retryUpload(id);break;case 'withdraw':if(!window.confirm(I18n.text('Fjern offentlig adgang til kortbilledet? QR-linket virker først igen efter ny publicering.')))return;await this.write('withdraw',{card_id:id});break;case 'disconnect':if(!window.confirm(I18n.text('Afbryd Google-forbindelsen? Delte billeder forbliver offentlige. Fjern deres offentlige adgang først, hvis de skal lukkes.')))return;await this.write('disconnect',{});break;}}
};
document.addEventListener('click',async e=>{const button=e.target.closest('[data-share]');if(!button||button.disabled)return;e.preventDefault();button.disabled=true;try{await ShareUI.handle(button.dataset.share,button.dataset.id);}catch(error){toast(error);}finally{if(button.isConnected!==false)button.disabled=false;}});
document.addEventListener('input',e=>{if(e.target.id==='driveMapTransparency'){const output=el('driveTransparencyValue');if(output)output.textContent=e.target.value+' %';}});
document.addEventListener('change',async e=>{try{if(e.target.id==='shareBatchNumbers')await ShareUI.batchRender(e.target.checked);if(e.target.id==='shareApproved')el('sharePublish').disabled=!e.target.checked||ShareUI.busy||ShareUI.publishing;if(e.target.id==='shareHouseNumbers')await ShareUI.updateHouseNumbers(e.target.checked);if(e.target.id==='driveConnection'){const file=e.target.files[0];if(file)await ShareUI.connectFile(file,e.target);}}catch(error){toast(error);}});
