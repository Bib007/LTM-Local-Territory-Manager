'use strict';
const overviewFilterDefaults={status:'Alle',area:'',kind:'Alle',completion:'Alle',ageFilter:'Alle',after:'',before:'',publisher:'',revision:'Alle',year:0,search:''};
const OverviewMap={map:null,layer:null,focus:'',savedView:null,fitOnMount:true,advancedOpen:false,listEntry:null,
 filters:{...overviewFilterDefaults,color:'age',recentMonths:6,months:12},
 mapped(c){return c.geo_polygon?.length>=3;},
 inYear(c){const y=this.filters.year||serviceYear(state.today);return state.completions.some(e=>e.card_id===c.id&&serviceYear(e.date)===Number(y));},
 filtered({ignoreStatus=false}={}){const f=this.filters,q=f.search.trim().toLowerCase();return state.cards.filter(c=>(ignoreStatus||cardMatchesStatus(c,f.status))&&(!f.area||c.area_id===f.area)&&(f.kind==='Alle'||c.kind===f.kind)&&(!q||searchText(c).includes(q))&&(f.completion==='Alle'||(f.completion==='Gennemgået'?this.inYear(c):!this.inYear(c)))&&(f.ageFilter==='Alle'||f.ageFilter==='Ingen dato'&&!c.last_completed||f.ageFilter==='Under intervallet'&&c.last_completed&&age(c)<f.months*365.25/12||f.ageFilter==='Mindst intervallet'&&c.last_completed&&age(c)>=f.months*365.25/12)&&(!f.after||c.last_completed&&c.last_completed>=f.after)&&(!f.before||c.last_completed&&c.last_completed<=f.before)&&(!f.publisher||loanFor(c.id)?.publisher_id===f.publisher)&&(f.revision==='Alle'||(f.revision==='Afventer genprint'?c.front_revision||c.back_revision:!c.front_revision&&!c.back_revision)));},
 color(c){const f=this.filters;if(f.color==='card')return cardColor(c);if(f.color==='year')return this.inYear(c)?'#258454':'#88939e';if(f.color==='status')return {'Kort i mappen':'#258454','Udleverede distriktskort':'#426fbc','Kort i kassen':'#b87d29'}[position(c)];if(!c.last_completed)return '#8b79ac';const days=Math.max(0,age(c)),recent=f.recentMonths*365.25/12,old=f.months*365.25/12;return days<recent?'#258454':days<old?'#d49a25':'#bd4a43';},
 legendEntries(){const f=this.filters;return f.color==='age'?[['Under {months} måneder','#258454',{months:f.recentMonths}],['{from}–{to} måneder','#d49a25',{from:f.recentMonths,to:f.months}],['{months} måneder eller mere','#bd4a43',{months:f.months}],['Ingen registreret gennemgang','#8b79ac']]:f.color==='status'?[['Kort i mappen','#258454'],['Udleverede distriktskort','#426fbc'],['Kort i kassen','#b87d29']]:f.color==='year'?[['Gennemgået i {year}','#258454',{year:yearLabel(Number(f.year)||serviceYear(state.today))}],['Ikke registreret gennemgået','#88939e']]:[['Kortets gemte grænsefarve',null]];},
 legend(){return this.legendEntries().map(([key,color,params])=>[I18n.format(key,params),color]);},
 activeFilterLabels(){
  const f=this.filters,labels=[];
  if(f.status!=='Alle')labels.push(ui(f.status));
  if(f.area)labels.push(esc(areaName(f.area)));
  if(f.search.trim())labels.push(esc(f.search.trim()));
  for(const key of ['kind','completion','ageFilter','revision'])if(f[key]!=='Alle')labels.push(ui(f[key]));
  if(f.after)labels.push(ui('Senest gennemgået fra')+': '+esc(fmt(f.after)));
  if(f.before)labels.push(ui('Senest gennemgået til')+': '+esc(fmt(f.before)));
  if(f.publisher)labels.push(esc(publisherName(f.publisher)));
  if(f.completion!=='Alle'||Number(f.year)&&Number(f.year)!==serviceYear(state.today))labels.push(ui('Tjenesteår')+': '+esc(yearLabel(Number(f.year)||serviceYear(state.today))));
  if(f.ageFilter==='Under intervallet'||f.ageFilter==='Mindst intervallet')labels.push(esc(f.months)+' '+ui('måneder'));
  return labels;
 },
 activeFilterSummary(){const labels=this.activeFilterLabels();return labels.length?`<b>${ui('Aktive filtre')}:</b> ${labels.map(label=>`<span class="badge">${label}</span>`).join(' ')}`:'';},
 canCountLoanStatus(){return typeof ProfilesUI==='undefined'||ProfilesUI.has('loans.view');},
 statusOptions(){
  // Show how many cards each choice would yield with the other filters unchanged.
  const cards=this.filtered({ignoreStatus:true}),counts=new Map();
  const add=key=>counts.set(key,(counts.get(key)||0)+1);
  for(const c of cards){
   const current=position(c);
   add(current);
   if(current==='Kort i mappen'||current==='Kort i kassen')add('Ledige kort');
   if(c.temporary)add('Midlertidige');
  }
  return territoryStatuses().map(value=>{
   const label=value==='Alle'?'Alle statusser':value;
   const count=value==='Alle'?cards.length:counts.get(value)||0;
   const showCount=this.canCountLoanStatus()||['Alle','Midlertidige','Under opbygning'].includes(value);
   return `<option value="${esc(value)}" ${value===this.filters.status?'selected':''}>${esc(I18n.text(label))}${showCount?' · '+count:''}</option>`;
  }).join('');
 },
 updateStatusOptions(){
  const field=document.querySelector('[data-overview-field="status"]');
  if(field)field.innerHTML=this.statusOptions();
 },
 options(values,value){return values.map(v=>`<option value="${esc(v)}" ${String(v)===String(value)?'selected':''} data-ui="${esc(v)}" lang="${I18n.language()}">${esc(I18n.text(v))}</option>`).join('');},
 page(){const f=this.filters;if(!folderEnabled()&&f.status==='Kort i mappen')f.status='Alle';if(!f.year)f.year=serviceYear(state.today);const years=[...new Set([f.year,serviceYear(state.today),...state.completions.map(e=>serviceYear(e.date))])].sort((a,b)=>b-a);return `<section class="panel overviewPage"><div class="overviewNav pageFilterButtons">${(typeof ProfilesUI==='undefined'||ProfilesUI.pageAllowed('Distrikter'))?`<button type="button" data-overview="list">${ui('Tilbage til kortlisten')}</button>`:''}<button type="button" data-overview="reset">${ui("Nulstil filtre")}</button><span id="overviewActiveFilters" role="status">${this.activeFilterSummary()}</span></div><div class="toolbar overviewFilters pageFilterToolbar"><label>${ui("Søg kort, vej eller område")} <input data-overview-field="search" value="${esc(f.search)}" ${I18n.attribute('placeholder','Kortnummer eller vejnavn')}></label><label>${ui("Område")} <select data-overview-field="area"><option value="" data-ui="Alle områder">${esc(I18n.text("Alle områder"))}</option>${state.areas.slice().sort((a,b)=>cmp(a.name,b.name)).map(a=>`<option value="${esc(a.id)}" ${f.area===a.id?'selected':''}>${esc(a.name)}</option>`).join('')}</select></label><label>${ui('Status')} <select data-overview-field="status" ${this.canCountLoanStatus()?'':'aria-describedby="overviewLoanStatusHint"'}>${this.statusOptions()}</select></label><label>${ui("Farver")} <select data-overview-field="color">${[['age','Tid siden gennemgang'],['status','Mappen / udleveret / kassen'],['year','Gennemgået i tjenesteåret'],['card','Kortets egen farve']].map(([v,l])=>`<option value="${v}" ${f.color===v?'selected':''} data-ui="${esc(l)}" lang="${I18n.language()}">${esc(I18n.text(l))}</option>`).join('')}</select></label></div>${this.canCountLoanStatus()?'':`<p id="overviewLoanStatusHint" class="hint">${ui('Optælling efter udlånsstatus kræver adgang til udlån.')}</p>`}<details id="overviewAdvancedFilters" class="overviewAdvanced pageFilterButtons" ${this.advancedOpen?'open':''}><summary>${ui("Flere filtre · type, tjenesteår, forkynder og genprint")}</summary><div id="overviewIntervals" class="overviewIntervals" role="group" ${I18n.attribute('aria','Farveintervaller (måneder)')} ${f.color==='age'?'':'hidden'}><label><i class="overviewIntervalGreen" aria-hidden="true"></i>${ui('Grøn under')} <input type="number" data-overview-field="recentMonths" min="1" max="119" step="1" inputmode="numeric" value="${f.recentMonths}" ${I18n.attribute('aria','Grøn under (måneder)')}> ${ui('måneder')}</label><label><i class="overviewIntervalRed" aria-hidden="true"></i>${ui('Rød fra')} <input type="number" data-overview-field="months" min="2" max="120" step="1" inputmode="numeric" value="${f.months}" ${I18n.attribute('aria','Rød fra (måneder)')}> ${ui('måneder')}</label></div><div class="toolbar"><label>${ui("Distriktstype")} <select data-overview-field="kind">${this.options(['Alle','By','Land','Ukendt'],f.kind)}</select></label><label>${ui("Gennemgang")} <select data-overview-field="completion">${this.options(['Alle','Gennemgået','Ikke gennemgået'],f.completion)}</select></label><label>${ui("Tjenesteår")} <select data-overview-field="year">${years.map(y=>`<option value="${y}" ${Number(f.year)===y?'selected':''}>${yearLabel(y)}</option>`).join('')}</select></label><label>${ui("Tid siden gennemgang")} <select data-overview-field="ageFilter">${this.options(['Alle','Ingen dato','Under intervallet','Mindst intervallet'],f.ageFilter)}</select></label><label>${ui("Senest gennemgået fra")} <input type="date" data-overview-field="after" value="${esc(f.after)}" max="${state.today}"></label><label>${ui("Senest gennemgået til")} <input type="date" data-overview-field="before" value="${esc(f.before)}" max="${state.today}"></label><label>${ui("Forkynder")} <select data-overview-field="publisher"><option value="" data-ui="Alle forkyndere">${esc(I18n.text("Alle forkyndere"))}</option>${state.publishers.slice().sort((a,b)=>cmp(a.name,b.name)).map(p=>`<option value="${esc(p.id)}" ${f.publisher===p.id?'selected':''}>${esc(p.name)}</option>`).join('')}</select></label><label>${ui("Genprint")} <select data-overview-field="revision">${this.options(['Alle','Afventer genprint','Ingen ændrede sider'],f.revision)}</select></label></div></details><p class="hint">${ui("Farverne følger de to valgte månedgrænser. Filteret Under/Mindst intervallet bruger den røde grænse. Ukendte datoer vises særskilt.")}</p><div class="overviewLayout"><div class="overviewMapMain">${MapBackground.toolbar('overviewMap',{controls:`<button class="primary" data-overview="boundary">${ui("Vis hele distriktet")}</button><button data-overview="fit">${ui("Vis filtrerede kort")}</button><button data-overview="focus-fit" ${this.filtered().some(c=>c.id===this.focus&&this.mapped(c))?'':'disabled'}>${ui("Zoom til kortet")}</button><button data-overview="unfocus">${ui("Fjern fremhævning")}</button>`})}<div id="overviewMap" class="overviewMap" ${I18n.attribute('aria','Samlet distriktskort med filtre')}></div><div id="overviewLegend" class="overviewLegend"></div><p class="hint" id="overviewCount" role="status"></p></div><section id="overviewSelected" class="overviewSelected" aria-live="polite"></section></div><div id="overviewMissing"></div></section>`;},
 async open(id='',statusPreset='Alle',areaPreset='',searchPreset='',kindPreset='Alle',publisherPreset=''){
  if(typeof ProfilesUI!=='undefined'&&!ProfilesUI.pageAllowed('Kortoversigt'))return;
  const origin=page,generation=openDialog.generation;
  await closeRequested();
  if(page!==origin||openDialog.generation!==generation||el('dialog').open)return;
  if(page==='Kortopsætning'&&!GeoUI.canLeave())return;
  if(!GeoUI.loaded)await GeoUI.load();
  if(page!==origin||openDialog.generation!==generation||el('dialog').open)return;
  if(origin==='Kortoversigt'&&arguments.length<=1){
   if(id&&card(id)){
    const changed=this.focus!==id;
    this.focus=id;selected=id;this.draw();
    if(changed)this.fit();
    document.querySelector('#overviewSelected [data-action="detail"]')?.focus({preventScroll:true});
   }
   return;
  }
  let listEntry=null;
  if(origin==='Distrikter'){
   Workspace.remember();
   if(id&&territoryCards().some(c=>c.id===id)){
    statusPreset=status;areaPreset=area;searchPreset=query;kindPreset=territoryKind||'Alle';
   }
   listEntry=JSON.stringify([statusPreset,areaPreset,searchPreset,kindPreset]);
  }
  const reopen=!!listEntry&&listEntry===this.listEntry&&!id;
  this.listEntry=listEntry;
  if(!reopen){
   this.focus=id;this.fitOnMount=true;
   this.filters={...this.filters,...overviewFilterDefaults,status:statusPreset,area:areaPreset,search:searchPreset,kind:kindPreset,publisher:publisherPreset};
  }
  if(id)selected=id;
  if(!reopen)MapBackground.mode='road';
  page='Kortoversigt';render();
  if(origin!=='Kortoversigt')document.querySelector('[data-overview="list"]')?.focus({preventScroll:true});
 },
 dispose(){if(this.map){const c=this.map.getCenter();this.savedView={center:[c.lat,c.lng],zoom:this.map.getZoom()};MapBackground.detach('overviewMap');this.map.remove();}this.map=null;this.layer=null;},
 mount(){const node=el('overviewMap');if(!node||typeof L==='undefined')return;this.map=L.map(node,{preferCanvas:true,minZoom:6,maxZoom:21}).setView(this.savedView?.center||[56,10],this.savedView?.zoom||13);this.map.attributionControl?.setPrefix('Leaflet');this.layer=L.layerGroup().addTo(this.map);MapBackground.attach('overviewMap',this.map,()=>this.draw(),()=>this.fit());this.map.on('zoomend',()=>this.draw());this.draw();if(this.fitOnMount||!this.savedView)this.fit();this.fitOnMount=false;},
 fit({includeFocus=true}={}){if(!this.map)return;const rows=this.filtered(),focused=includeFocus&&card(this.focus),points=focused&&this.mapped(focused)?focused.geo_polygon:rows.filter(c=>this.mapped(c)).flatMap(c=>c.geo_polygon);const all=points.length?points:GeoUI.data.main_boundary?.points||[];if(all.length)this.map.fitBounds(all.map(p=>[p[1],p[0]]),{padding:[30,30],maxZoom:18,animate:false});},
 draw(){if(!this.map||!this.layer)return;this.layer.clearLayers();const rows=this.filtered(),mapped=rows.filter(c=>this.mapped(c)),c=card(this.focus);
  const outside=c&&!rows.includes(c);
  const visible=outside&&this.mapped(c)?[...mapped,c]:mapped;
  if(MapBackground.mode==='local'){for(const r of GeoUI.data.roads||[])L.polyline(r.points.map(p=>[p[1],p[0]]),{color:'#bcc6c7',weight:3,interactive:false}).addTo(this.layer);for(const b of GeoUI.data.buildings||[])L.polygon(b.points.map(p=>[p[1],p[0]]),{color:'#a6b6ac',weight:1,fillColor:'#d5ddd4',fillOpacity:.65,interactive:false}).addTo(this.layer);}
  for(const c of visible){const focused=c.id===this.focus,muted=this.focus&&!focused,color=this.color(c);L.polygon(c.geo_polygon.map(p=>[p[1],p[0]]),{color:focused?'#173d55':color,weight:focused?4:2,opacity:muted?.45:1,fillColor:color,fillOpacity:focused?.4:muted?.08:.25}).addTo(this.layer).bindTooltip(()=>`${ui('Kort')} ${esc(c.number)} · ${c.area_id?esc(areaName(c.area_id)):ui('Intet område')}<br>${ui(position(c))}<br>${ui('Senest gennemgået:')} ${fmt(c.last_completed)}`).on('click',()=>{this.focus=c.id;selected=c.id;this.draw();});
   const points=c.geo_polygon.map(p=>{const a=this.map.latLngToLayerPoint([p[1],p[0]]);return [a.x,a.y];}),label=ReportMap.label(points,c.number);if(label.size)L.marker(this.map.layerPointToLatLng([label.x,label.y]),{interactive:false,icon:L.divIcon({className:'reportMapLabel',html:`<span style="font-size:${label.size.toFixed(1)}px;opacity:${muted?.55:1}">${esc(c.number)}</span>`,iconSize:[0,0]})}).addTo(this.layer);
  }
  const boundary=GeoUI.data.main_boundary?.points;if(boundary?.length>=3)L.polygon(boundary.map(p=>[p[1],p[0]]),{color:'#b83b35',weight:2,fill:false,dashArray:'8 5',interactive:false}).addTo(this.layer);
  if(this.focus){const counts=new Map();for(const a of MapExport.members(this.focus)){const key=a.lng+'|'+a.lat;for(let j=0;j<a.count;j++){const i=counts.get(key)||0;counts.set(key,i+1);const angle=i*2.39996,r=Math.sqrt(i)*.000008;L.circleMarker([a.lat+Math.sin(angle)*r,a.lng+Math.cos(angle)*r/Math.cos(a.lat*Math.PI/180)],{radius:4,color:'white',weight:1,fillColor:'#ca4c43',fillOpacity:1}).addTo(this.layer).bindTooltip(esc(a.road)+' '+esc(a.number));}}}
  const active=el('overviewActiveFilters');if(active)active.innerHTML=this.activeFilterSummary();
  el('overviewLegend').innerHTML=this.legendEntries().map(([label,color,params])=>`<span>${color?`<i style="background:${color}"></i>`:''}${ui(label,params)}</span>`).join('');el('overviewCount').innerHTML=ui('{matching} kort matcher · {mapped} vises på kortet · {missing} mangler geografisk grænse.',{matching:rows.length,mapped:mapped.length,missing:rows.length-mapped.length});
  const zoomButton=document.querySelector('[data-overview="focus-fit"]');if(zoomButton)zoomButton.disabled=!c||!this.mapped(c);el('overviewSelected').innerHTML=c?`<h2>${ui("Kort")} ${esc(c.number)}</h2>${outside?`<p class="hint">${ui('Det valgte kort ligger uden for de aktive filtre.')}</p>`:''}<p>${c.name?esc(c.name):c.area_id?esc(areaName(c.area_id)):ui('Intet område')}</p><span class="badge">${ui(position(c))}</span><p>${ui('Senest gennemgået')}<br><b>${fmt(c.last_completed)}</b><br><small>${c.last_completed?elapsedLabel(c.last_completed):ui('Ingen registreret gennemgang')}</small></p><p>${visitsText(c)} · ${ui(c.kind)}</p>${loanFor(c.id)?`<p>${ui('Udleveret til')} ${esc(publisherName(loanFor(c.id).publisher_id))}</p>`:''}<div class="actions"><button data-action="detail" data-id="${c.id}">${ui("Åbn distriktskort")}</button>${!this.mapped(c)?`<button data-action="geo-card" data-id="${c.id}">${ui("Tilføj grænse")}</button>`:''}</div>`:`<h3>${ui("Vælg et distrikt på kortet")}</h3><p class="hint">${ui("Klik en farvet grænse for at fremhæve distriktet og se kortnummer og seneste gennemgang. Det valgte kort viser også de besøgspunkter, der må vises.")}</p>`;
  const missing=rows.filter(c=>!this.mapped(c));el('overviewMissing').innerHTML=missing.length?`<details class="overviewAdvanced"><summary>${ui('{count} kort mangler geografisk grænse',{count:missing.length})}</summary><div class="picks">${missing.map(c=>`<button data-action="geo-card" data-id="${c.id}">${ui('Kort {number} · tilføj grænse',{number:c.number})}</button>`).join('')}</div></details>`:'';
 },
 change(key,value){
  if(!Object.prototype.hasOwnProperty.call(this.filters,key))return;
  const f=this.filters;
  if(key==='recentMonths'||key==='months'){
   const number=Number(value),input=document.querySelector('[data-overview-field="'+key+'"]');
   if(!Number.isInteger(number)||number<1||number>120){if(input)input.value=f[key];return;}
   if(key==='recentMonths'){f.recentMonths=Math.min(number,119);if(f.months<=f.recentMonths)f.months=f.recentMonths+1;}
   else{f.months=Math.max(2,number);if(f.recentMonths>=f.months)f.recentMonths=f.months-1;}
   for(const field of ['recentMonths','months']){const node=document.querySelector('[data-overview-field="'+field+'"]');if(node)node.value=f[field];}
  }else f[key]=key==='year'?Number(value):value;
  if(key==='color'){const intervals=el('overviewIntervals');if(intervals)intervals.hidden=f.color!=='age';}
  if(key!=='status'&&key!=='color')this.updateStatusOptions();
  if(key!=='color'&&!this.filtered().some(c=>c.id===this.focus))this.focus='';
  this.draw();
  if(key!=='color')this.fit();
 },
 handle(action){if(action==='boundary'){this.focus='';this.draw();const boundary=GeoUI.data.main_boundary?.points||[],points=boundary.length>=3?boundary:state.cards.filter(c=>this.mapped(c)).flatMap(c=>c.geo_polygon);if(this.map&&points.length)this.map.fitBounds(points.map(([lng,lat])=>[lat,lng]),{padding:[16,16],maxZoom:17});}else if(action==='fit')this.fit({includeFocus:false});else if(action==='focus-fit')this.fit();else if(action==='unfocus'){this.focus='';this.draw();this.fit();}else if(action==='reset'){this.filters={...this.filters,...overviewFilterDefaults};this.focus='';this.fitOnMount=true;render();document.querySelector('[data-overview-field="search"]')?.focus({preventScroll:true});}}
};
document.addEventListener('click',async e=>{
 const button=e.target.closest('[data-overview]');if(!button)return;
 e.preventDefault();
 if(button.dataset.overview==='list'){
  try{
   await Navigation.go('1:0');
   if(page==='Distrikter')document.querySelector('.territoryViewSwitch [data-view="Kort"]')?.focus({preventScroll:true});
  }catch(error){toast(error);}
 }else OverviewMap.handle(button.dataset.overview);
});
document.addEventListener('toggle',e=>{if(e.target.id==='overviewAdvancedFilters'&&e.target.isConnected)OverviewMap.advancedOpen=e.target.open;},true);
document.addEventListener('change',e=>{const key=e.target.dataset.overviewField;if(key&&key!=='search')OverviewMap.change(key,e.target.value);});
document.addEventListener('input',e=>{if(e.target.dataset.overviewField==='search')OverviewMap.change('search',e.target.value);});
