'use strict';
const ReadableExportUI={busy:false,
 open(){openDialog(`<h2>${ui('Eksportér læsearkiv')}</h2><p>${ui('Samlet ZIP med PDF-kort, KML, S-13-historik og CSV-tabeller. Arkivet indeholder også IB, navne og opgaver og skal opbevares privat.')}</p><p class="hint">${ui('Læsearkivet medtager kortbilleder som PDF og PNG, dannet ud fra lokale kortdata. Brug en lokal sikkerhedskopi til gendannelse.')}</p><div class="actions"><button class="primary" id="readableExportStart">${ui('Dan og hent læsearkiv')}</button>${canChooseBackupLocation()?`<button id="readableExportSave">${ui('Gem læsearkiv som…')}</button>`:''}<button data-action="close">${ui('Annuller')}</button></div><p id="readableExportProgress" role="status"></p>`,I18n.language());},
 async request(path,data,signal){const r=await fetch('/api/export/readable/'+path,{method:'POST',headers:{'Content-Type':'application/json','X-Distrikt-Token':token},body:JSON.stringify(data),signal});if(!r.ok){const error=await r.json();throw RequestError.fromResponse(error,'rejected',r.status,false);}return r;},
 async start(chooseLocation=false){
  if(this.busy)return;
  const buttons=[el('readableExportStart'),el('readableExportSave')].filter(Boolean),progress=el('readableExportProgress'),snapshot=state,revision=state.revision,origin=page,generation=openDialog.generation,controller=new AbortController();
  const name=archiveName('LTM-laesearkiv');
  let handle,job;
  const current=()=>{if(controller.signal.aborted||page!==origin||state.revision!==revision||openDialog.generation!==generation||el('readableExportProgress')!==progress||!el('dialog').open){controller.abort();throw Error(I18n.text('Eksportgrundlaget er ændret. Start igen.'));}};
  const message=(key,params={})=>{current();progress.dataset.ui=key;progress.dataset.uiParams=JSON.stringify(params);progress.textContent=I18n.format(key,params);};
  this.busy=true;for(const button of buttons)button.disabled=true;const watch=setInterval(()=>{try{current();}catch{controller.abort();}},100);const timer=setTimeout(()=>controller.abort(),3600000);
  try{
   if(chooseLocation){try{handle=await pickArchive(name);}catch(error){if(error.name==='AbortError')return;throw error;}}
   message('Forbereder læsearkiv…');if(!GeoUI.loaded)await GeoUI.load();current();
   job=await(await this.request('prepare',{editable:true},controller.signal)).json();current();if(job.revision!==revision||!job.editable)throw Error(I18n.text('Eksportgrundlaget er ændret. Start igen.'));
   for(let i=0;i<job.fronts.length;i++){
    const id=job.fronts[i],front=[...snapshot.cards,...(snapshot.archived_cards||[])].find(c=>c.id===id);if(!front)throw Error(I18n.text('Eksportgrundlaget er ændret. Start igen.'));
    message('Danner kort {index} af {total}…',{index:i+1,total:job.fronts.length});
    const blob=await printFrontImage(front);current();
    const png=await new Promise((resolve,reject)=>{const reader=new FileReader();reader.onload=()=>resolve(reader.result);reader.onerror=reject;reader.readAsDataURL(blob);});current();
    await this.request('image',{token:job.token,card_id:id,side:'front',png},controller.signal);current();
    const backs=await printBackImages(front);current();
    for(let page=0;page<backs.length;page++){
     const backPng=await new Promise((resolve,reject)=>{const reader=new FileReader();reader.onload=()=>resolve(reader.result);reader.onerror=reject;reader.readAsDataURL(backs[page]);});current();
     await this.request('image',{token:job.token,card_id:id,side:'back',page,pages:backs.length,png:backPng},controller.signal);current();
    }
   }
   for(let i=0;i<job.cards.length;i++){
    const item=job.cards[i],card={...item.card,name:item.name};message('Danner kort {index} af {total}…',{index:i+1,total:job.cards.length});
    const blob=await MapExport.blob(card.id,'local',{publicCard:card,publicMembers:item.members});current();
    const png=await new Promise((resolve,reject)=>{const reader=new FileReader();reader.onload=()=>resolve(reader.result);reader.onerror=reject;reader.readAsDataURL(blob);});current();
    await this.request('image',{token:job.token,card_id:card.id,png},controller.signal);current();
   }
   message('Samler læsearkiv…');
   const response=await this.request('finish',{token:job.token},controller.signal);current();
   await saveDownload(response,name,handle,current);
   message(handle?'Læsearkivet er gemt i den valgte fil.':'Læsearkivet er sendt til browserens downloads. Kontrollér ZIP-filen.');
  }catch(error){if(el('readableExportProgress')===progress&&openDialog.generation===generation){delete progress.dataset.ui;delete progress.dataset.uiParams;progress.textContent=error.name==='AbortError'?I18n.text('Eksporten blev afbrudt. Start igen.'):I18n.text(error.message);}}
  finally{clearTimeout(timer);clearInterval(watch);if(job)this.request('cancel',{token:job.token},undefined).catch(()=>{});this.busy=false;for(const button of buttons)button.disabled=false;}
 }
};
document.addEventListener('click',event=>{if(event.target.closest('[data-action="readable-export"]'))ReadableExportUI.open();const start=event.target.closest('#readableExportStart,#readableExportSave');if(start)ReadableExportUI.start(start.id==='readableExportSave');});

const TerritoryHelperExportUI={busy:false,
 allowed(){return !state.profile?.desk_only&&(typeof ProfilesUI==='undefined'||ProfilesUI.canRoute('post','/api/export/territory-helper'));},
 open(){if(!this.allowed())return;
  openDialog(`<h2><img src="/territory-helper-icon.webp" width="32" height="32" alt="" style="vertical-align:middle;margin-inline-end:8px">${ui('Eksportér til Territory Helper')}</h2>
  <p>${ui('Trin 1 henter kun KML-kortgrænser. Trin 2 henter forkyndere, tildelinger, lokationer og IB-status efter match af de importerede kort.')}</p>
  <p class="hint">${ui('Filerne opdeles automatisk efter Territory Helpers importgrænser: 500 distrikter, 200 forkyndere, 500 tildelingsrækker og 1.000 lokationer pr. fil. Importér alle nummererede delfiler i den angivne rækkefølge.')}</p>
  <p class="notice">${ui('ZIP-filen indeholder private distriktsoplysninger. LTM sender intet til Territory Helper. Kontrollér eksportkontrollen og importér kun i den rigtige menighed. Eksporten er ikke en LTM-sikkerhedskopi.')}</p>
  <label for="thExportType">${ui('Distriktstype i Territory Helper')}</label>
  <input id="thExportType" type="text" value="(Imported)" maxlength="100" required autocomplete="off">
  <p class="hint">${ui('Brug det præcise navn på distriktstypen i Territory Helper. KML-import opretter ofte typen (Imported). Samme type bruges i tildelings- og lokationsfilerne.')}</p>
  <label for="thExportPhase">${ui('Eksporttrin')}</label><select id="thExportPhase"><option value="boundaries">${ui('1. Eksportér kun kortgrænser')}</option><option value="matched">${ui('2. Match importerede kort og eksportér øvrige data')}</option></select>
  <label for="thExportDestination">${ui('Trin 2: Distriktsfil eksporteret fra Territory Helper')}</label><input id="thExportDestination" type="file" accept=".kml,.json,.geojson">
  <p class="hint">${ui('Territory Helper kan ændre kortnumrene. Eksportér først kortgrænserne, importér dem i Territory Helper, og eksportér distrikterne derfra igen. Ved trin 2 matcher LTM grænserne og anvender de faktiske kortnumre i lokationer og tildelinger. Ved manglende eller tvetydigt match stoppes eksporten.')}</p>
  <p class="hint">${ui('Kontrollér kortnumre og distriktstype i Territory Helper før trin 2. Distriktsmatch.json og eksportkontrollen medfølger kun i trin 2.')}</p>
  <div class="actions"><button class="primary" id="thExportDownload">${ui('Dan og hent eksportpakke')}</button>${canChooseBackupLocation()?'<button id="thExportSave">'+ui('Gem eksportpakke som…')+'</button>':''}<button data-action="close">${ui('Annuller')}</button></div><p id="thExportStatus" role="status"></p>`,I18n.language());},
 async start(chooseLocation){if(this.busy)return;this.busy=true;
  const status=el('thExportStatus'),typeInput=el('thExportType'),phaseInput=el('thExportPhase'),destinationInput=el('thExportDestination'),buttons=[el('thExportDownload'),el('thExportSave'),typeInput,phaseInput,destinationInput].filter(Boolean),generation=openDialog.generation;
  const target_type=typeInput.value.trim(),phase=phaseInput.value,file=destinationInput.files?.[0];
  const check=()=>{if(openDialog.generation!==generation||!el('dialog').open)throw Error(I18n.text('Eksporten blev afbrudt. Start igen.'));};
  const name=archiveName('LTM-Territory-Helper');let handle;
  for(const b of buttons)b.disabled=true;
  try{if(chooseLocation){try{handle=await pickArchive(name);}catch(e){if(e.name==='AbortError')return;throw e;}}
   check();if(!target_type)throw Error(I18n.text('Angiv den præcise distriktstype i Territory Helper (1–100 tegn).'));status.textContent=I18n.text('Danner eksportpakke…');
   if(phase==='matched'&&(!file||file.size>2000000))throw Error(I18n.text('Vælg en distriktsfil fra Territory Helper (maks. 2 MB).'));
   const destination=phase==='matched'?await file.text():null;check();
   const r=await fetch('/api/export/territory-helper',{method:'POST',headers:{'Content-Type':'application/json','X-Distrikt-Token':token},body:JSON.stringify({target_type,phase,destination})});
   if(!r.ok)throw RequestError.fromResponse(await r.json(),'rejected',r.status,false);
   check();await saveDownload(r,name,handle,check);check();status.textContent=I18n.text('Eksportpakken er hentet. Læs importvejledningen og eksportkontrollen i ZIP-filen.');
  }catch(e){if(status?.isConnected)status.textContent=I18n.text(e.message);}
  finally{this.busy=false;for(const b of buttons)b.disabled=false;}
 }
};
document.addEventListener('click',event=>{if(event.target.closest('[data-action="territory-helper-export"]'))TerritoryHelperExportUI.open();const button=event.target.closest('#thExportDownload,#thExportSave');if(button)TerritoryHelperExportUI.start(button.id==='thExportSave');});
