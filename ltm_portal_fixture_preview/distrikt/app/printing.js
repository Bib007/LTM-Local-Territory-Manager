'use strict';
let frontResizeObserver=null;
// Home-screen web apps have no browser back button. Keep the live app and
// its editors mounted; only the temporary print document lives in the frame.
const PrintPreview={
 active:null,
 // A print-profile-only save updates state without replacing the live view.
 // Do not skip a render for any concurrent data or permission change.
 profileOnly(previous,fresh){
  const summaries=['dashboard_summary','report_summary'];
  // api() advances the live top-level revision on receipt, before synchronize
  // installs the fresh state. The old aggregates can still carry the old stamp.
  // Require coherent fresh summaries, but compare old and new aggregate data
  // independently of their redundant revision stamps.
  for(const key of summaries){
   const old=previous[key],next=fresh[key];
   if(old!=null&&(typeof old.revision!=='string'||!old.revision))return false;
   if(next!=null&&(typeof next.revision!=='string'||!next.revision||next.revision!==fresh.revision))return false;
  }
  const view=s=>{
   const {revision,settings,profile,...rest}=s,{print_profiles,...otherSettings}=settings||{}, {snapshot,...otherProfile}=profile||{};
   for(const key of summaries){
    const summary=rest[key];
    if(summary!=null){const {revision:stamp,...data}=summary;rest[key]=data;}
   }
   return {...rest,settings:otherSettings,profile:profile?otherProfile:profile};
  };
  return JSON.stringify(view(previous))===JSON.stringify(view(fresh));
 },
 standalone(){return window.navigator?.standalone===true||window.matchMedia?.('(display-mode: standalone)')?.matches===true;},
 open(message){
  if(!this.standalone())return window.open('','_blank');
  if(this.active)throw Error(I18n.language()==='en'?'Close the current print preview first.':'Luk den aktuelle printvisning først.');
  const owner=page,generation=openDialog.generation,focused=document.activeElement,scroll=[window.scrollX,window.scrollY],positions=[];
  // A zero offset is also part of the live context: modal focus or a
  // print-media transition can move a previously unscrolled container.
  for(const node of document.querySelectorAll('body *'))if(node.scrollTop||node.scrollLeft||node===el('dialog')||node.scrollHeight>node.clientHeight||node.scrollWidth>node.clientWidth)positions.push([node,node.scrollLeft,node.scrollTop]);
  const selection=focused&&typeof focused.selectionStart==='number'?[focused.selectionStart,focused.selectionEnd,focused.selectionDirection]:null;
  const overlay=document.createElement('dialog'),toolbar=document.createElement('div'),back=document.createElement('button'),frame=document.createElement('iframe');
  overlay.id='ltmPrintPreview';overlay.setAttribute('aria-label',I18n.language()==='en'?'Print preview':'Printvisning');
  overlay.style.cssText='position:fixed;inset:0;margin:0;width:100%;height:100%;max-width:none;max-height:none;padding:0;border:0;border-radius:0;box-sizing:border-box;display:flex;flex-direction:column;background:white;overflow:hidden';
  toolbar.style.cssText='flex:none;display:flex;align-items:center;gap:12px;padding:12px;padding-top:max(12px,env(safe-area-inset-top));background:#fff;color:#182b38;border-bottom:1px solid #ccd8df';
  back.type='button';back.textContent=I18n.language()==='en'?'← Back to LTM':'← Tilbage til LTM';back.style.minHeight='44px';
  const title=document.createElement('strong');title.textContent=overlay.getAttribute('aria-label');toolbar.append(back,title);
  frame.title=title.textContent;frame.style.cssText='display:block;flex:1 1 0;min-height:0;width:100%;border:0;background:white';
  // Never include the app's return control in the printed document.
  const style=document.createElement('style');style.textContent='@media print{body:has(#ltmPrintPreview[open])>*{display:none!important}}';
  overlay.append(style,toolbar,frame);document.body.append(overlay);
  const preview={embedded:true,get closed(){return !overlay.open||!overlay.isConnected;},get document(){return frame.contentDocument;},
   print(){if(!this.closed){frame.contentWindow.focus();frame.contentWindow.print();}},
   close:()=>{
    if(this.active!==preview)return;
    this.active=null;overlay.close();overlay.remove();preview.onClose?.();
    // Do not restore over a newer navigation or editor.
    if(page!==owner||openDialog.generation!==generation)return;
    if(focused?.isConnected){focused.focus({preventScroll:true});if(selection)focused.setSelectionRange?.(...selection);}
    for(const [node,x,y] of positions)if(node.isConnected){node.scrollLeft=x;node.scrollTop=y;}
    window.scrollTo({left:scroll[0],top:scroll[1],behavior:'instant'});
   }};
  this.active=preview;
  back.addEventListener('click',preview.close);
  overlay.addEventListener('cancel',event=>{event.preventDefault();preview.close();});
  try{overlay.showModal();back.focus({preventScroll:true});preview.document.open();preview.document.write('<p>'+esc(message|| (I18n.language()==='en'?'Preparing print…':'Forbereder print…'))+'</p>');preview.document.close();return preview;}
  catch(error){preview.close();throw error;}
 }
};
// Print profiles belong to local settings. Opening a print view never approves a revision.
function defaultPrintProfile(side){return {orientation:side==='back'?'portrait':'landscape',paper:'cut',mode:side==='back'?'full':'data',width:side==='back'?94:146,height:side==='back'?146:94,x:0,y:0};}
function printSettings(fields){
 const cfg={};if(fields.form_language!==undefined){if(!['da','en'].includes(fields.form_language))throw Error('Vælg dansk eller engelsk formular.');cfg.form_language=fields.form_language;}for(const key of ['orientation','paper','mode'])cfg[key]=fields[key];
 for(const [key,min,max] of [['width',50,190],['height',50,277],['x',-10,10],['y',-10,10]]){cfg[key]=Number(fields[key]);if(!Number.isFinite(cfg[key])||cfg[key]<min||cfg[key]>max)throw Error('Kontrollér mål og placering.');}
 if(!['portrait','landscape'].includes(cfg.orientation)||!['cut','a4'].includes(cfg.paper)||!['full','data'].includes(cfg.mode))throw Error('Kontrollér retning, papir og tryk.');
 if((cfg.orientation==='portrait')!==(cfg.height>=cfg.width))throw Error('Retning og kortmål stemmer ikke overens.');if(fields.s12_title_x!==undefined)cfg.s12_layout=S12Layout.fromFields(fields);return cfg;
}
function configurePrintMode(side){if(!['front','back'].includes(side))return;const profile={...defaultPrintProfile(side),...(state.settings.print_profiles?.[side]||{})};openDialog(`<h2>${ui(side==='front'?'Kortets forside':'IB-bagside')} · ${ui('Indstil tryk')}</h2><p>${ui('Er papiret allerede fortrykt? Vælg kun oplysninger. På blankt papir vælger du med titler og linjer. Gemning ændrer ikke kortets printstatus og åbner ikke print.')}</p><form id="profileModeForm" data-side="${side}"><label for="profileMode">${ui('Tryk')}</label><select id="profileMode" name="mode">${[['data','Fortrykt kort · kun oplysninger'],['full','Med titler og linjer']].map(([value,label])=>`<option value="${value}" data-ui="${esc(label)}" ${profile.mode===value?'selected':''}>${esc(I18n.text(label))}</option>`).join('')}</select>${formEnd('Gem printvalg')}</form>`,I18n.language());}
function printRevisions(side){const ids=state.cards.filter(c=>c[side+'_revision']).sort((a,b)=>cmp(a.number,b.number)).map(c=>c.id);if(!ids.length){toast('Ingen sider afventer genprint.');return;}printOptions(ids[0],side,ids);}
function printOptions(id,side,ids,defaults=false){
 const cards=(ids||[id]).map(card).filter(Boolean);if(!cards.length)return;
 const cfg=defaults?defaultPrintProfile(side):{...defaultPrintProfile(side),...(state.settings.print_profiles?.[side]||{})};
 const options=(items,value)=>items.map(([key,label])=>`<option value="${key}" data-ui="${esc(label)}" lang="${I18n.language()}" ${key===value?'selected':''}>${esc(I18n.text(label))}</option>`).join('');
 openDialog(`<h2>${ui(side==='front'?'Print forside':'Print IB-bagside')}</h2><p class="hint">${cards.length===1?ui('Kort')+' '+esc(cards[0].number):ui('{count} kort',{count:cards.length})+' · '+cards.map(c=>esc(c.number)).join(', ')} · ${ui(!defaults&&state.settings.print_profiles?.[side]?'din gemte printprofil':'standardmål')}</p><form id="printForm" data-id="${cards[0].id}" data-side="${side}" data-ids="${esc(JSON.stringify(cards.map(c=>c.id)))}"><div class="twocol"><div><label>${ui("Papir")}</label><select name="paper">${options([['cut','Forskåret kort'],['a4','A4 · prøve i rigtig størrelse']],cfg.paper)}</select></div><div><label>${ui("Tryk")}</label><select name="mode">${options([['full','Med titler og linjer'],['data','Fortrykt kort · kun oplysninger']],cfg.mode)}</select></div></div><label>${ui("Formularsprog")}</label><select name="form_language">${options([['en','English'],['da','Dansk']],cfg.form_language||I18n.language())}</select><details class="printAdjust"><summary>${ui("Mål og placering")}</summary><label>${ui("Retning")}</label><select name="orientation" id="printOrientation">${options([['portrait','Højkant · stående'],['landscape','Liggende']],cfg.orientation)}</select><div class="twocol">${[['width','Bredde, mm',50,190],['height','Højde, mm',50,277],['x','Flyt højre / venstre, mm',-10,10],['y','Flyt ned / op, mm',-10,10]].map(([key,label,min,max])=>`<div><label>${ui(label)}</label><input name="${key}" type="number" min="${min}" max="${max}" value="${cfg[key]}" step="0.1" required></div>`).join('')}</div><button type="button" data-action="print-defaults">${ui("Brug standardmål")}</button></details>${side==='front'?S12Layout.controls(cfg,cfg.form_language||I18n.language()):''}<label class="check"><input name="remember" type="checkbox" checked> ${ui(side==='front'?'Husk disse indstillinger til forsider':'Husk disse indstillinger til bagsider')}</label><p class="hint">${ui('Brug 100 % skalering uden sidehoved og sidefod. Prøv på A4 først.')} ${cards.length>1?ui('Der dannes én side pr. kort.'):''}</p><p class="hint">${ui('Originale engelske formularer')}: <a href="/forms/S-12-en.pdf" target="_blank" rel="noopener">S-12 · English PDF</a> · <a href="/forms/S-13-en.pdf" target="_blank" rel="noopener">S-13 · English PDF</a></p>${formEnd('Fremvis og print')}${PrintApprovals.entries.size?`<button type="button" data-action="approve-printed">${ui('Bekræft, at siderne er printet')}</button>`:''}</form>`,I18n.language());
}
// The QR corner stays fixed; the road list uses the space to its left.
function fitFrontCard(front){
 const list=front?.querySelector('.streets');if(!list)return true;
 const scale=front.clientWidth/(146*96/25.4),qr=front.querySelector('.cardQR');
 list.style.width=qr?'74%':'86%';
 if(qr){const caption=qr.querySelector('span');caption.style.fontSize=(7.333*scale)+'px';caption.style.marginBottom=(3.78*scale)+'px';}
 const rows=Array.from(list.children),available=front.clientHeight*(front.dataset.formLanguage==='en'?.74:.76)-list.offsetTop;
 list.style.maxHeight=Math.max(0,available)+'px';list.style.overflow='hidden';
 let fits=false;
 for(let size=12;size>=9.3;size-=.2){
  list.style.fontSize=(size*scale)+'px';list.style.lineHeight='1.2';
  rows.forEach(row=>{row.style.padding=(Math.max(.5,(size-9.3)*1.35+.5)*scale)+'px 0';
   if(row.lastElementChild)row.lastElementChild.style.whiteSpace='nowrap';});
  fits=list.scrollHeight<=available+1&&rows.every(row=>row.scrollWidth<=list.clientWidth+1);
  if(fits)break;
 }
 front.dataset.textFits=String(fits);
 // Never paint over the original form footer, including in an unprintable preview.
 let warning=front.nextElementSibling;
 if(!warning?.classList.contains('frontOverflow'))warning=null;
 if(!fits&&!warning){warning=front.ownerDocument.createElement('div');warning.className='frontOverflow notice';warning.setAttribute('role','alert');front.after(warning);}
 if(warning){warning.hidden=fits;if(!fits){warning.textContent=I18n.text('Vejlisten eller QR-koden har ikke plads på kort:')+' '+I18n.text('Tilpas kortet før print.')+' '+rows.map(row=>row.textContent).join(' · ');}}
 return fits;
}
function cardQRCss(){return '.cardQR{position:absolute;right:2%;bottom:19%;width:14%;text-align:center;color:black;font-family:Arial,sans-serif}.cardQR span{display:block;font-size:5.5pt;line-height:1.15;margin:0 0 1mm;overflow-wrap:normal}.cardQR img{display:block;width:100%;height:auto;aspect-ratio:1;background:white}';}
// Lay out IB entries against the actual browser dimensions, not estimated row counts.
// This also protects the smaller pre-cut cards: each column is filled before continuing.
// Fill the ORIGINAL card dimensions, including when previewed on A4 paper.
// First try a full-width column; use two fixed-width columns if necessary.
// Browser measurements, not a fixed row count, control all page breaks.
function paginateIBSheets(doc){
 const failures=[];
 for(const original of [...doc.querySelectorAll('.sheet.ibSheet')]){
  const preview=original.querySelector('.ibPreview'),head=preview?.querySelector('.ibHead'),labels=preview?.querySelector('.ibCols');
  if(!head||!labels)continue;
  const entries=[];
  for(const section of preview.querySelectorAll('section')){
   const road=section.querySelector('h4');
   for(const row of section.querySelectorAll('.ibRow'))entries.push({road:road?.cloneNode(true),row:row.cloneNode(true)});
  }
  function render(maxColumns){
   let lastSheet=null,currentSheet=null,column=null,lastSection=null,lastRoad=null,columnCount=0,rowCount=0,pageNo=0;
   const added=[],failed=[];
   function nextPage(){
    pageNo++;
    currentSheet=pageNo===1?original:original.cloneNode(true);
    if(pageNo>1){
     // A4 output wraps each physical card in its own paper page. Preserve
     // that wrapper for IB continuation sheets as well as the initial sheet.
     const wrapper=original.parentElement?.classList.contains('paperPage')?original.parentElement.cloneNode(false):null;
     if(wrapper){
      wrapper.append(currentSheet);
      lastSheet.parentElement.after(wrapper);
      added.push(wrapper);
     }else{
      lastSheet.after(currentSheet);
      added.push(currentSheet);
     }
    }
    lastSheet=currentSheet;
    currentSheet.dataset.page=String(pageNo);
    const panel=currentSheet.querySelector('.ibPreview');
    panel.replaceChildren();panel.dataset.columns=String(maxColumns);
    const header=head.cloneNode(true);
    if(pageNo>1){panel.dataset.continuation='yes';header.querySelector('b')?.append(doc.createTextNode(' · '+(doc.documentElement.lang==='en'?'continued':'fortsat')));}
    else delete panel.dataset.continuation;
    panel.append(header);
    const body=doc.createElement('div');body.className='ibBody';panel.append(body);
    columnCount=0;nextColumn();
   }
   function nextColumn(){
    const body=currentSheet.querySelector('.ibBody');
    column=doc.createElement('div');column.className='ibPrintColumn';
    column.append(labels.cloneNode(true));body.append(column);
    columnCount++;lastSection=null;lastRoad=null;rowCount=0;
   }
   function fits(){
    const limit=column.getBoundingClientRect(),box=column.lastElementChild?.getBoundingClientRect();
    return column.clientHeight>0&&column.scrollHeight<=column.clientHeight+1&&column.scrollWidth<=column.clientWidth+1&&(!box||box.bottom<=limit.bottom+1);
   }
   nextPage();
   for(const entry of entries){
    let placed=false;
    while(!placed){
     let addedSection=false;
     const roadText=entry.road?.textContent||'';
     if(!lastSection||lastRoad!==roadText){
      lastSection=doc.createElement('section');
      if(entry.road)lastSection.append(entry.road.cloneNode(true));
      column.append(lastSection);lastRoad=roadText;addedSection=true;
     }
     const row=entry.row.cloneNode(true);lastSection.append(row);
     if(fits()){rowCount++;placed=true;continue;}
     row.remove();
     if(addedSection){lastSection.remove();lastSection=null;lastRoad=null;}
     if(rowCount===0){failed.push(original.dataset.number||'?');break;}
     if(columnCount<maxColumns)nextColumn();else nextPage();
    }
    if(!placed)break;
   }
   return {pages:pageNo,added,failed};
  }
  const single=render(1);
  if(preview.classList.contains('ibCompact')){
   failures.push(...single.failed);
   continue;
  }
  if(single.pages===1&&!single.failed.length)continue;
  single.added.forEach(sheet=>sheet.remove());
  const double=render(2);
  failures.push(...double.failed);
 }
 return failures;
}
function physicalIBItems(c,items){
 const blocked=c?.overture_print_blocked||(c?.geo_addresses||[]).some(a=>a.source==='Overture Maps'&&a.clean_print!==true);
 return items.map(i=>{
  if(!blocked&&!i.ib_print_blocked&&!i.ib_source_restricted)return i;
  const m=i.manual_ib_print;
  if(!m||typeof m.road!=='string'||!m.road.trim()||typeof m.number!=='string'||!m.number.trim())throw Error(I18n.text('Registrér en uafhængig manuel printadresse for hver kildepligtig IB.'));
  return {id:i.id,card_id:i.card_id,road:m.road,number:m.number,date:i.date,date_text:i.date_text};
 });
}
function ibOverviewDocument(items){items=items.flatMap(i=>physicalIBItems(card(i.card_id),[i]));const language=I18n.language(),t=(key,params)=>esc(I18n.format(key,params));return `<!doctype html><html lang="${language}"><head><meta charset="utf-8"><title>${t('IB-overblik')}</title><style>body{margin:0;background:#eee;color:#182b38;font:12px Arial}.bar{background:white;padding:15px;position:sticky;top:0}.page{max-width:180mm;margin:20px auto;background:white;padding:12mm;box-sizing:border-box}.page h1{margin:0 0 3mm}.page p{color:#526976}table{width:100%;border-collapse:collapse}th,td{text-align:left;vertical-align:top;border-bottom:1px solid #ccd8df;padding:2.5mm 2mm}th{background:#edf3f6;font-size:10px}@page{size:A4 portrait;margin:15mm}@media print{body{background:white}.bar{display:none}.page{max-width:none;margin:0;padding:0}thead{display:table-header-group}tr{break-inside:avoid}}</style></head><body><div class="bar"><button id="printIBOverview">${t('Udskriv / gem PDF')}</button><p>${t('A4 · 15 mm margener · listen indeholder private IB-oplysninger.')}</p></div><main class="page"><h1>${t('IB-overblik')}</h1><p>${t('{count} IB · kun lokal udskrift',{count:items.length})}</p><table><thead><tr><th>${t('Kort')}</th><th>${t('Vej, nr.')}</th><th>${t('Dato eller datotekst')}</th></tr></thead><tbody>${items.map(i=>`<tr><td>${esc(card(i.card_id)?.number||'—')}</td><td>${esc(i.road)} ${esc(i.number)}</td><td>${i.date_text?esc(i.date_text):fmt(i.date)}</td></tr>`).join('')}</tbody></table></main></body></html>`;}
async function printIBOverview(items){if(printIBOverview.busy)return;printIBOverview.busy=true;let win;try{win=PrintPreview.open();if(!win)throw Error('Tillad et nyt vindue til print.');win.document.open();win.document.write(ibOverviewDocument(items));win.document.close();win.document.getElementById('printIBOverview').addEventListener('click',()=>win.print());}catch(error){win?.close();throw error;}finally{printIBOverview.busy=false;}}
function physicalFrontCard(c){
 const rows=c.manual_print_rows;
 if(!Array.isArray(rows)||!rows.length)return null;
 if(rows.length>300||rows.some(r=>!r||typeof r.road!=='string'||!r.road.trim()||typeof r.numbers!=='string'||!r.numbers.trim()||!Number.isInteger(r.count)||r.count<0||r.count>10000||(!r.count_unknown&&r.count<1)))return null;
 // Only these independently entered rows may reach the physical front renderer.
 const addresses=rows.map(({road,numbers,count,count_unknown})=>({road,numbers,count,count_unknown}));
 return {...c,addresses,front_addresses:addresses,geo_addresses:[],address_ids:[],front_line_overrides:[],temporary:false};
}
function printDocument(cards,side,cfg,physical=false){
 cards=cards.map(c=>{
  const blocked=c.overture_print_blocked||(c.geo_addresses||[]).some(a=>a.source==='Overture Maps'&&a.clean_print!==true);
  if(physical&&side==='back')return c;
  if(side==='back'&&state.ib.some(i=>i.card_id===c.id&&(i.ib_print_blocked||i.ib_source_restricted)))throw Error(I18n.text('Kortet indeholder Overture-adresser, hvis vilkår for dette format endnu ikke er afklaret.'));
  if(physical&&side==='front'&&c.manual_print_rows?.length){const manual=physicalFrontCard(c);if(manual)return manual;}
  if(blocked)throw Error(I18n.text(physical&&side==='front'?'Opret uafhængige vejlinjer under Manuelle vejlinjer til fysisk print.':'Kortet indeholder Overture-adresser, hvis vilkår for dette format endnu ikke er afklaret.'));
  return c;
 });
 const language=I18n.language(),t=key=>esc(I18n.text(key));
 const {width:w,height:h,x,y,mode,paper}=cfg,formLanguage=cfg.form_language||I18n.language();
 let css=`body{margin:0;background:#eee;font:13px Arial;color:black}.bar{background:white;padding:15px;position:sticky;top:0;z-index:10}.sheet{width:${w}mm;height:${h}mm;background:white;margin:20px auto;outline:1px solid #aaa;break-after:page}.sheet:last-child{break-after:auto}.content{transform:translate(${x}mm,${y}mm)}.cardPreview{position:relative;width:${w}mm;height:${h}mm}.cardPreview>img{position:absolute;inset:0;width:100%;height:100%}${cardQRCss()}.title{position:absolute;left:26%;top:calc(17% - 1mm);font-size:10pt}.number{position:absolute;left:81%;top:calc(17% - 1mm);font-size:10pt}.streets{position:absolute;left:7%;top:30%;width:86%;font-size:9pt}.streets>div{display:flex;justify-content:space-between;gap:2mm;padding:1.5mm 0}.cardPreview[data-form-language=en] .title{left:16.5%;top:17%}.cardPreview[data-form-language=en] .number{left:76.8%;top:17%}.cardPreview[data-form-language=en] .streets{top:25%}.ibPreview{width:${w}mm;height:${h}mm;overflow:hidden;padding:5mm;box-sizing:border-box;font:8pt Arial}.ibHead{display:flex;justify-content:space-between;border-bottom:2px solid black;padding-bottom:3mm;font-size:8pt}.ibCols,.ibRow{display:grid;grid-template-columns:1fr 1fr;border-bottom:1px solid #999;padding:1.15mm 0}.ibPreview h4{color:black;margin:2.2mm 0 .8mm}.ibPreview section{break-inside:avoid}${mode==='data'?'.cardPreview>img,.ibHead,.ibCols{visibility:hidden}.ibHead,.ibCols,.ibRow{border-color:transparent}':''}@page{size:${paper==='a4'?'A4 portrait':w+'mm '+h+'mm'};margin:${paper==='a4'?'10mm':'0'}}@media print{*{-webkit-print-color-adjust:exact;print-color-adjust:exact}body{background:white}.bar{display:none}.sheet{margin:0;outline:0}}`;
 if(side==='front')css+=S12Layout.css(cfg,formLanguage);
 if(paper==='a4')css+=`@page{size:A4 portrait;margin:0}.paperPage{width:210mm;height:297mm;padding:10mm 0 0;box-sizing:border-box;background:white;margin:20px auto;break-after:page;display:flex;justify-content:center;align-items:flex-start;outline:1px solid #aaa}.paperPage:last-child{break-after:auto}.paperPage>.sheet{margin:0;outline:0;break-after:auto}@media print{.paperPage{margin:0;outline:0}}`;
 if(side==='back')css+=`.sheet.ibSheet .content{width:100%;height:100%}.sheet.ibSheet .ibPreview{display:flex;flex-direction:column;overflow:hidden;padding:4mm;font:8pt/1.25 Arial,sans-serif}.sheet.ibSheet .ibHead{flex:none;gap:2mm;align-items:center;padding-bottom:2mm;margin-bottom:1.5mm;font-size:8pt}.sheet.ibSheet .ibHead b{overflow-wrap:anywhere}.sheet.ibSheet .ibBody{display:grid;grid-template-columns:minmax(0,1fr);column-gap:2.5mm;flex:1 1 auto;min-height:0}.sheet.ibSheet .ibPreview[data-columns="2"] .ibBody{grid-template-columns:repeat(2,minmax(0,1fr))}.sheet.ibSheet .ibPrintColumn{flex:1 1 0;min-width:0;min-height:0;height:100%}.sheet.ibSheet .ibCols,.sheet.ibSheet .ibRow{grid-template-columns:minmax(0,1fr) minmax(0,1fr);gap:2mm;line-height:1.2;padding:.55mm 0}.sheet.ibSheet .ibCols{flex:none;font-size:7.8pt;margin-bottom:.7mm}.sheet.ibSheet .ibRow{font-size:8pt;break-inside:avoid}.sheet.ibSheet .ibRow span,.sheet.ibSheet h4{min-width:0;white-space:normal;overflow-wrap:anywhere}.sheet.ibSheet h4{font-size:8pt;line-height:1.2;margin:1.4mm 0 .45mm}.sheet.ibSheet section{break-inside:auto}`;
 if(side==='back'&&physical&&mode==='full')css+=`
  .sheet.ibSheet .ibCompact{padding:6mm clamp(8mm,15%,14mm) 4mm 7mm}
  .sheet.ibSheet .ibCompact .ibHead{border:0;padding:0;margin-bottom:2mm}
  .sheet.ibSheet .ibCompact .ibHead b:first-child{order:1;text-align:right}
  .sheet.ibSheet .ibCompact .ibCols,.sheet.ibSheet .ibCompact .ibRow{grid-template-columns:minmax(0,5fr) minmax(0,2fr) minmax(0,3fr);gap:1.5mm;padding:.4mm 0}
  .sheet.ibSheet .ibCompact .ibCols{background:#e8e8e8;margin:0}
  .sheet.ibSheet .ibCompact .ibCols b{overflow-wrap:anywhere}
 `;
 const sheets=cards.flatMap(c=>side==='front'?[`<section class="sheet" data-width-mm="${w}" data-number="${esc(c.number)}"><div class="content">${frontHTML({...c,form_language:formLanguage})}</div></section>`]:[`<section class="sheet ibSheet" data-width-mm="${w}" data-number="${esc(c.number)}" data-page="1"><div class="content">${backHTML({...c,form_language:formLanguage},physical?physicalIBItems(c,state.ib.filter(i=>i.card_id===c.id)).sort((a,b)=>cmp(a.road,b.road)||cmp(a.number,b.number)):null,false,physical&&mode==='full')}</div></section>`]);
 const pages=paper==='a4'?sheets.map(markup=>`<div class="paperPage">${markup}</div>`):sheets;
 return `<!doctype html><html lang="${formLanguage}"><head><meta charset="utf-8"><title>${language==='en'?'Print territory card':'Print distriktskort'}</title><style>${css}</style></head><body><div class="bar" lang="${language}"><button id="print" disabled>${t('Udskriv / gem PDF')}</button> ${cards.length} ${t('kort')} · ${w} × ${h} mm · ${t(h>w?'højkant':'liggende')} · 100 %<p id="tooLong" role="alert"></p><button id="approvePrinted" hidden>${t('Bekræft print i appen')}</button><p>${t('Udskrivning eller PDF-gemning ændrer ikke kortets printstatus. Bekræft først print i appen, når de fysiske sider er kontrolleret og printet.')}</p></div>${pages.join('')}</body></html>`;
}
async function printCard(form){
 if(form.dataset.printing==='yes')return;form.dataset.printing='yes';
 try{
 const generation=openDialog.generation,origin=page,revision=state.revision,snapshot=state;
 const current=()=>!win.closed&&form.isConnected!==false&&el('printForm')===form&&openDialog.generation===generation&&page===origin&&state===snapshot&&state.revision===revision;
 const language=I18n.language(),t=key=>language==='en'?(I18n.english[key]||key):key;
 const fd=new FormData(form),signature=JSON.stringify([...fd]),cfg=printSettings(Object.fromEntries(fd)),side=form.dataset.side,ids=JSON.parse(form.dataset.ids||JSON.stringify([form.dataset.id])),cards=ids.map(card).filter(Boolean).map(c=>JSON.parse(JSON.stringify(c)));
 if(!cards.length)throw Error('Kortene findes ikke længere.');
 let markup=printDocument(cards,side,cfg,true);
 const win=PrintPreview.open();if(!win)throw Error('Tillad et nyt vindue til print.');
 // Embed print assets before opening the layout: the print view stays self-contained.
 try{
  const sources=[...new Set(Array.from(markup.matchAll(/<img[^>]+src="([^"]+)"/g),m=>m[1]))];
  for(const source of sources){
   if(source.startsWith('data:'))continue;
   const response=await fetch(source);if(!response.ok)throw Error('Kortets printbillede kunne ikke hentes. Genåbn kortet og prøv igen.');
   const blob=await response.blob(),data=await new Promise((resolve,reject)=>{const reader=new FileReader();reader.onload=()=>resolve(reader.result);reader.onerror=reject;reader.readAsDataURL(blob);});
   markup=markup.split('src="'+source+'"').join('src="'+data+'"');
  }
  if(!current()||JSON.stringify([...new FormData(form)])!==signature)throw Error('Printgrundlaget er ændret. Åbn print igen.');
 }catch(error){if(win.embedded&&win.closed)return;win.close();throw error;}

 const loaded=(results,ibErrors=[])=>{if(win.closed)return;const overflow=[],missingQR=[];for(const sheet of win.document.querySelectorAll('.sheet')){const content=sheet.querySelector('.content'),streets=sheet.querySelector('.streets'),qr=sheet.querySelector('.cardQR'),image=qr?.querySelector('img');let collision=false;const fits=fitFrontCard(sheet.querySelector('.cardPreview'));if(streets&&qr){const a=streets.getBoundingClientRect(),b=qr.getBoundingClientRect();collision=a.left<b.right&&a.right>b.left&&a.top<b.bottom&&a.bottom>b.top;}
   const ibOverflow=[...sheet.querySelectorAll('.ibPrintColumn')].some(col=>col.clientHeight===0||col.scrollHeight>col.clientHeight+1||col.scrollWidth>col.clientWidth+1);if(!fits||(side==='front'&&!S12Layout.fits(sheet.querySelector('.cardPreview')))||ibOverflow||content.scrollHeight>sheet.clientHeight+2||content.scrollWidth>sheet.clientWidth+2||(streets&&streets.offsetTop+streets.scrollHeight>sheet.clientHeight)||collision)overflow.push(sheet.dataset.number);
   if(image&&(!image.complete||!image.naturalWidth))missingQR.push(sheet.dataset.number);
  }
  const messages=[];if(ibErrors.length)messages.push((language==='en'?'IB entries do not fit on the printed page: ':'IB-posterne kan ikke være på udskriftssiden: ')+[...new Set(ibErrors)].join(', '));if(results.some(r=>r.status==='rejected'))messages.push(t('Printbilleder kunne ikke indlæses. Åbn print igen.'));if(overflow.length)messages.push(t('Vejlisten eller QR-koden har ikke plads på kort:')+' '+overflow.join(', ')+'. '+t('Tilpas kortet før print.'));if(missingQR.length)messages.push(t('QR-koden kunne ikke indlæses på kort:')+' '+missingQR.join(', ')+'. '+t('Genåbn kortet og kontrollér publiceringen.'));
  win.document.getElementById('tooLong').textContent=messages.join(' ');win.document.getElementById('print').disabled=messages.length>0;
 };
 if(win.embedded)win.document.open();win.document.write(markup);win.document.close();win.document.getElementById('print').addEventListener('click',()=>{if(win.document.getElementById('print').disabled)return;PrintApprovals.remember(cards,side);const approve=win.document.getElementById('approvePrinted');if(approve)approve.hidden=false;win.print();});
 const approve=win.document.getElementById('approvePrinted');if(approve)approve.addEventListener('click',()=>{if(win.embedded)win.close();else window.focus();PrintApprovals.open();});
 const imageTasks=Array.from(win.document.images,img=>img.decode());if(win.document.fonts?.ready)imageTasks.push(win.document.fonts.ready);
 Promise.allSettled(imageTasks).then(results=>loaded(results,side==='back'?paginateIBSheets(win.document,cfg):[]));
 if(fd.has('remember')){try{await mutate('print.profile.save',{side,profile:cfg},{close:false,message:'Printprofil gemt lokalt',...(win.embedded?{synchronize:async(_result,snapshot)=>{const fresh=snapshot??await(await api('/api/state')).json();if(page===origin&&openDialog.generation===generation&&PrintPreview.profileOnly(state,fresh)){state=fresh;historyRevision=fresh.revision;}else await refresh({snapshot:fresh,preserveDrafts:true});}}:{})});}catch(error){toast('Printvisningen er åben. Kontrollér gemmestatus for printprofilen før et nyt forsøg.');return;}}
 if(!win.embedded&&generation===openDialog.generation&&page===origin&&el('printForm')===form)closeDialog();
 }finally{delete form.dataset.printing;}
}

// Rasterize the measured canonical print DOM, rather than inventing a second layout.
async function printFrontImage(c,options={}){
 const cfg={...defaultPrintProfile('front'),...(state.settings.print_profiles?.front||{}),mode:'full',paper:'cut',x:0,y:0,...options.profile};
 let markup=printDocument([c],'front',cfg);
 for(const source of new Set(Array.from(markup.matchAll(/<img[^>]+src="([^"]+)"/g),m=>m[1]))){
  const response=await fetch(source);if(!response.ok)throw Error('Printbilleder kunne ikke indlæses. Åbn print igen.');
  const blob=await response.blob(),data=await new Promise((resolve,reject)=>{const r=new FileReader();r.onload=()=>resolve(r.result);r.onerror=reject;r.readAsDataURL(blob);});
  markup=markup.split('src="'+source+'"').join('src="'+data+'"');
 }
 const frame=document.createElement('iframe');frame.setAttribute('aria-hidden','true');frame.style.cssText='position:fixed;left:-20000px;top:0;width:1200px;height:1000px;border:0;pointer-events:none';document.body.append(frame);
 try{
  const doc=frame.contentDocument;doc.open();doc.write(markup);doc.close();
  await Promise.all(Array.from(doc.images,image=>image.decode()));await doc.fonts.ready;
  const front=doc.querySelector('.cardPreview');if(!fitFrontCard(front)||!S12Layout.fits(front))throw Error('Vejlisten eller QR-koden har ikke plads på kort:');
  const bounds=front.getBoundingClientRect(),parts=[];
  for(const image of front.querySelectorAll('img')){
   const r=image.getBoundingClientRect();parts.push(`<image href="${esc(image.src)}" x="${r.left-bounds.left}" y="${r.top-bounds.top}" width="${r.width}" height="${r.height}"/>`);
  }
  const walker=doc.createTreeWalker(front,NodeFilter.SHOW_TEXT),measure=document.createElement('canvas').getContext('2d');
  while(walker.nextNode()){
   const node=walker.currentNode,style=frame.contentWindow.getComputedStyle(node.parentElement);if(style.visibility==='hidden')continue;
   measure.font=`${style.fontWeight} ${style.fontSize} ${style.fontFamily}`;
   const ascent=measure.measureText('Mg').fontBoundingBoxAscent;if(!Number.isFinite(ascent))throw Error('Browseren understøtter ikke billedeksport.');
   const range=doc.createRange();let line='',box=null;
   const flush=()=>{if(line.trim())parts.push(`<text x="${box.left-bounds.left}" y="${box.top-bounds.top+ascent}" font-family="${esc(style.fontFamily)}" font-size="${style.fontSize}" font-weight="${style.fontWeight}" fill="${style.color}" xml:space="preserve">${esc(line)}</text>`);};
   for(let i=0;i<node.length;i++){
    range.setStart(node,i);range.setEnd(node,i+1);const r=range.getBoundingClientRect();
    if(!r.width)continue;
    if(box&&Math.abs(r.top-box.top)>.5){flush();line='';box=null;}
    if(!box)box=r;line+=node.textContent[i];
   }
   flush();
  }
  const scale=Math.min(2112/bounds.width,1472/bounds.height),x=(2200-bounds.width*scale)/2,y=(1560-bounds.height*scale)/2;
  return await MapExport.raster(`<svg xmlns="http://www.w3.org/2000/svg" width="2200" height="1560"><rect width="2200" height="1560" fill="white"/><g transform="translate(${x} ${y}) scale(${scale})">${parts.join('')}</g></svg>`);
 }finally{frame.remove();}
}


/* Export the real, browser-paginated IB print layout to portrait archive pages.
 * Do not generate a second server-side text list: that loses the original
 * card headers, road groups, columns and continuation pages.
 */
async function printBackImages(c){
 const cfg={...defaultPrintProfile('back'),...(state.settings.print_profiles?.back||{}),mode:'full',paper:'cut',x:0,y:0};
 const frame=document.createElement('iframe');frame.setAttribute('aria-hidden','true');
 frame.style.cssText='position:fixed;left:-20000px;top:0;width:1200px;height:1000px;border:0;pointer-events:none';document.body.append(frame);
 try{
  const doc=frame.contentDocument;doc.open();doc.write(printDocument([c],'back',cfg));doc.close();
  await doc.fonts.ready;
  const failures=paginateIBSheets(doc);
  if(failures.length)throw Error('IB-posterne kan ikke være på udskriftssiden: '+failures.join(', '));
  const pages=[];
  for(const preview of doc.querySelectorAll('.sheet.ibSheet .ibPreview')){
   const bounds=preview.getBoundingClientRect(),parts=[];
   if(!bounds.width||!bounds.height)throw Error('IB-bagsiden kunne ikke dannes.');
   // The lines are read from the exact print DOM after its measured pagination.
   for(const item of preview.querySelectorAll('.ibHead,.ibCols,.ibRow')){
    const style=frame.contentWindow.getComputedStyle(item),thickness=parseFloat(style.borderBottomWidth);
    if(!(thickness>0)||style.borderBottomStyle==='none')continue;
    const r=item.getBoundingClientRect(),y=r.bottom-bounds.top-thickness/2;
    parts.push(`<line x1="${r.left-bounds.left}" y1="${y}" x2="${r.right-bounds.left}" y2="${y}" stroke="${esc(style.borderBottomColor)}" stroke-width="${thickness}"/>`);
   }
   const walker=doc.createTreeWalker(preview,frame.contentWindow.NodeFilter.SHOW_TEXT),measure=document.createElement('canvas').getContext('2d');
   if(!measure)throw Error('Browseren understøtter ikke billedeksport.');
   while(walker.nextNode()){
    const node=walker.currentNode,style=frame.contentWindow.getComputedStyle(node.parentElement);
    if(style.visibility==='hidden'||style.display==='none')continue;
    measure.font=`${style.fontWeight} ${style.fontSize} ${style.fontFamily}`;
    const ascent=measure.measureText('Mg').fontBoundingBoxAscent;
    if(!Number.isFinite(ascent))throw Error('Browseren understøtter ikke billedeksport.');
    const range=doc.createRange();let line='',box=null;
    const flush=()=>{
     if(line.trim())parts.push(`<text x="${box.left-bounds.left}" y="${box.top-bounds.top+ascent}" font-family="${esc(style.fontFamily)}" font-size="${style.fontSize}" font-weight="${style.fontWeight}" fill="${esc(style.color)}" xml:space="preserve">${esc(line)}</text>`);
    };
    for(let i=0;i<node.length;i++){
     range.setStart(node,i);range.setEnd(node,i+1);
     const r=range.getBoundingClientRect();if(!r.width)continue;
     if(box&&Math.abs(r.top-box.top)>.5){flush();line='';box=null;}
     if(!box)box=r;line+=node.textContent[i];
    }
    flush();
   }
   const scale=Math.min(1472/bounds.width,2112/bounds.height),x=(1560-bounds.width*scale)/2,y=(2200-bounds.height*scale)/2;
   const svg=`<svg xmlns="http://www.w3.org/2000/svg" width="1560" height="2200"><rect width="1560" height="2200" fill="white"/><g transform="translate(${x} ${y}) scale(${scale})">${parts.join('')}</g></svg>`;
   pages.push(await MapExport.raster(svg,{width:1560,height:2200}));
  }
  if(!pages.length)throw Error('IB-bagsiden kunne ikke dannes.');
  return pages;
 }finally{frame.remove();}
}

const PrintApprovals={
 entries:new Map(),pending:null,busy:false,singleBusy:new Set(),
 async confirmSingle(id,side,button){
  const key=id+':'+side;if(this.singleBusy.has(key))return;this.singleBusy.add(key);button.disabled=true;
  try{await mutate('revision.approve',{card_id:id,side},{message:I18n.text('Print af siden er bekræftet')});}
  finally{this.singleBusy.delete(key);if(button.isConnected!==false)button.disabled=false;}
 },
 remember(cards,side){for(const c of cards){const token=c[side+'_print_token'];if(token)this.entries.set(c.id+':'+side,{card_id:c.id,side,token,number:c.number});}},
 open(){
  const entries=[...this.entries.values()].filter(e=>card(e.card_id));if(!entries.length){toast(I18n.text('Ingen sider afventer printbekræftelse.'));return;}
  this.pending=entries;
  openDialog(`<h2>${ui('Bekræft, at siderne er printet')}</h2><p>${ui('Vælg kun sider, der er kontrolleret og printet til de fysiske kort. Annuller, hvis ingen er klar.')}</p><p>${ui('{count} sider',{count:entries.length})}</p><div style="max-height:45vh;overflow:auto">${entries.map((e,i)=>`<label class="check"><input type="checkbox" data-printed-index="${i}" checked> ${ui('Kort')} ${esc(e.number)} · ${ui(e.side==='front'?'Kortets forside':'IB-bagside')}</label>`).join('')}</div><div class="actions"><button class="primary" data-action="confirm-printed">${ui('Ja, de valgte sider er kontrolleret og printet')}</button><button data-action="close">${ui('Annuller')}</button></div>`);
 },
 async confirm(){
  if(this.busy||!this.pending)return;
  const entries=[...el('dialog').querySelectorAll('[data-printed-index]:checked')].map(input=>this.pending[Number(input.dataset.printedIndex)]).filter(Boolean);
  if(!entries.length){toast(I18n.text('Vælg de sider, du vil bekræfte som printet.'));return;}
  const pending=this.pending,button=el('dialog').querySelector('[data-action=confirm-printed]');this.busy=true;if(button)button.disabled=true;try{await mutate('revision.approve_many',{entries:entries.map(({number,...e})=>e)},{message:I18n.text('Print af de valgte sider er bekræftet')});for(const e of entries){const key=e.card_id+':'+e.side;if(this.entries.get(key)?.token===e.token)this.entries.delete(key);}if(this.pending===pending)this.pending=null;}finally{this.busy=false;if(button?.isConnected)button.disabled=false;}
 }
};
