'use strict';
/* Private local workspace. No task, history or search content is shared publicly. */
/* Positive-area intersection of saved simple rings, in local longitude/latitude.
   Open scanline intervals exclude shared edges/vertices. Proper edge crossings
   catch narrow intersections between sample bands. No addresses or map service
   are needed. Cache only geometry; labels and card objects always come from state. */
const ibReviewLabel=(da,en)=>I18n.language()==='en'?en:da;
const BoundaryOverlap={
 epsilon:1e-10,stamp:null,pairs:[],
 ring(points){
  if(!Array.isArray(points)||points.length<3||points.some(p=>!Array.isArray(p)||p.length!==2||!p.every(Number.isFinite)))return null;
  const origin=points[0],area=points.reduce((sum,p,i)=>{const q=points[(i+1)%points.length];return sum+(p[0]-origin[0])*(q[1]-origin[1])-(q[0]-origin[0])*(p[1]-origin[1]);},0);
  if(Math.abs(area)<=this.epsilon*this.epsilon)return null;
  const edges=points.map((p,i)=>[p,points[(i+1)%points.length]]),xs=points.map(p=>p[0]),ys=points.map(p=>p[1]);
  return {points,edges,box:[Math.min(...xs),Math.min(...ys),Math.max(...xs),Math.max(...ys)]};
 },
 intersects(a,b){
  const e=this.epsilon,left=Math.max(a.box[0],b.box[0]),right=Math.min(a.box[2],b.box[2]),bottom=Math.max(a.box[1],b.box[1]),top=Math.min(a.box[3],b.box[3]);
  if(right-left<=e||top-bottom<=e)return false;
  const intervals=(ring,y)=>{
   const xs=[];for(const [p,q] of ring.edges)if((p[1]>y)!==(q[1]>y))xs.push(p[0]+(y-p[1])*(q[0]-p[0])/(q[1]-p[1]));
   xs.sort((x,y)=>x-y);return xs;
  };
  const levels=[...new Set([bottom,top,...a.points.map(p=>p[1]),...b.points.map(p=>p[1])].filter(y=>y>=bottom&&y<=top))].sort((x,y)=>x-y);
  for(let k=1;k<levels.length;k++){
   if(levels[k]-levels[k-1]<=e)continue;
   const y=(levels[k]+levels[k-1])/2,xs=intervals(a,y),ys=intervals(b,y);let i=0,j=0;
   while(i+1<xs.length&&j+1<ys.length){if(Math.min(xs[i+1],ys[j+1])-Math.max(xs[i],ys[j])>e)return true;if(xs[i+1]<ys[j+1])i+=2;else j+=2;}
  }
  const side=(p,q,r)=>{const cross=(q[0]-p[0])*(r[1]-p[1])-(q[1]-p[1])*(r[0]-p[0]),t=e*Math.hypot(q[0]-p[0],q[1]-p[1]);return cross>t?1:cross<-t?-1:0;};
  for(const [p,q] of a.edges)for(const [r,s] of b.edges){
   if(Math.max(p[0],q[0])<Math.min(r[0],s[0])||Math.max(r[0],s[0])<Math.min(p[0],q[0])||Math.max(p[1],q[1])<Math.min(r[1],s[1])||Math.max(r[1],s[1])<Math.min(p[1],q[1]))continue;
   if(side(p,q,r)*side(p,q,s)<0&&side(r,s,p)*side(r,s,q)<0)return true;
  }
  return false;
 },
 collect(cards){
  const stamp=JSON.stringify(cards.map(c=>[c.id,c.geo_polygon]));if(stamp===this.stamp)return this.pairs;
  const rings=cards.map(c=>({id:c.id,ring:this.ring(c.geo_polygon)})).filter(c=>c.ring).sort((a,b)=>a.ring.box[0]-b.ring.box[0]),pairs=[];
  for(let i=0;i<rings.length;i++)for(let j=i+1;j<rings.length&&rings[j].ring.box[0]<rings[i].ring.box[2]-this.epsilon;j++)if(this.intersects(rings[i].ring,rings[j].ring))pairs.push([rings[i].id,rings[j].id]);
  this.stamp=stamp;this.pairs=pairs;return pairs;
 }
};
const REPORT_MAP_NUMBERS_KEY='ltm-report-map-numbers',REPORT_MAP_AREAS_KEY='ltm-report-map-areas';
const MULTI_SPLIT_MAX=20;
const Workspace={memory:{},taskFilter:'open',taskOwnerFilter:'all',taskQuery:'',activityData:[],historyQuery:'',historyLimit:100,checkLimit:100,followupFilter:'all',followupQuery:'',followupLimit:100,followupBusy:false,outsideBusy:false,outsidePreviewSequence:0,outsideReview:null,outsideReviewContext:null,searchQuery:'',restructure:null,restructureContext:null,restructureSequence:0,restructureBusy:false,lastPage:'',scroll:0,reportPeriod:'rolling',reportShowNumbers:(()=>{try{return localStorage.getItem(REPORT_MAP_NUMBERS_KEY)==='true';}catch{return false;}})(),reportShowAreas:(()=>{try{return localStorage.getItem(REPORT_MAP_AREAS_KEY)==='true';}catch{return false;}})(),calendarYear:null,
 setReportShowNumbers(enabled){this.reportShowNumbers=!!enabled;if(enabled)this.setReportShowAreas(false);try{localStorage.setItem(REPORT_MAP_NUMBERS_KEY,String(this.reportShowNumbers));}catch{}},
 setReportShowAreas(enabled){this.reportShowAreas=!!enabled;if(enabled)this.setReportShowNumbers(false);try{localStorage.setItem(REPORT_MAP_AREAS_KEY,String(this.reportShowAreas));}catch{}},
 restructureStamp(form){return JSON.stringify([form.dataset.mode,form.dataset.source,[...new FormData(form)]]);},
 async startSplitEditor(id,addressIds=null){
  const source=card(id);
  if(!source||source.temporary||source.archived||loanFor(id)||source.in_folder)throw Error('Aflever kortene før opdeling eller sammenlægning.');
  const rows=source.geo_addresses||[],limit=Math.max(1,Math.round(rows.reduce((n,a)=>n+(a.count||0),0)/2));
  const selected=addressIds||SplitSuggestions.alternatives(rows,limit)[0]?.units.map(a=>a.id)||[];
  const draft={mode:'split',ids:[id],address_ids:selected,number:'',name:'',internal_number:'',internal_name:'',area_id:source.area_id||'',kind:source.kind||'Ukendt',map_color:cardColor(source),planned:false};
  if(!source.geo_polygon?.length)throw Error('Tegn en grænse på det eksisterende kort før opdeling.');
  if(rows.length<2)throw Error('Vælg adresser på begge kort.');
  this.restructure=null;this.restructureContext=null;
  openDialog(`<h2>${ui('Opdel distriktskort')}</h2><p role="status">${ui('Beregner opdelingsforslag…')}</p><button type="button" data-action="close">${ui('Annuller')}</button>`,I18n.language());
  const sequence=++this.restructureSequence,context={page,generation:openDialog.generation,revision:state.revision};
  const current=()=>sequence===this.restructureSequence&&page===context.page&&openDialog.generation===context.generation&&state.revision===context.revision&&el('dialog').open;
  let result;
  try{result=(await(await api('/api/mutate',{action:'card.restructure.preview',data:{...draft,plan_only:true}})).json()).result;}
  catch(error){if(!current())return;this.splitStartError(id,draft,error);return;}
  if(!current())return;
  this.restructure={...draft,address_ids:result.address_ids||draft.address_ids};this.splitPreviewResult=result;this.restructureContext=context;
  try{this.partitionEditForm();}catch(error){this.splitStartError(id,draft,error);}
 },
 splitStartError(id,draft,error){
  this.restructure=null;this.restructureContext=null;
  openDialog(`<h2>${ui('Korteditoren kunne ikke åbnes')}</h2><p class="notice warning" role="alert" id="splitStartError"></p><div class="actions"><button type="button" id="splitRetry">${ui('Prøv igen')}</button><button type="button" id="splitChooseAddresses">${ui('Adresseliste og alternative forslag')}</button><button type="button" data-action="close">${ui('Luk')}</button></div>`,I18n.language());
  I18n.errorContent(el('splitStartError'),error);
  el('splitRetry').addEventListener('click',()=>this.startSplitEditor(id,draft.address_ids).catch(toast));
  el('splitChooseAddresses').addEventListener('click',()=>this.restructureForm('split',id,draft));
 },
 async previewRestructure(form,payload,editFirst=false){
  payload=JSON.parse(JSON.stringify(payload));
  const sequence=++this.restructureSequence,context={page,generation:openDialog.generation,revision:state.revision,open:!!el('dialog').open},stamp=this.restructureStamp(form);
  const current=()=>sequence===this.restructureSequence&&page===context.page&&openDialog.generation===context.generation&&state.revision===context.revision&&(!context.open||el('dialog').open)&&form.isConnected!==false&&this.restructureStamp(form)===stamp;
  let preview;try{preview=await(await api('/api/mutate',{action:'card.restructure.preview',data:payload})).json();}catch(error){if(!current())return;throw error;}if(!current())return;
  if(payload.mode==='split'&&Array.isArray(preview.result.address_ids))payload.address_ids=preview.result.address_ids;
  this.restructure={...payload,number:preview.result.number||payload.number,expected:preview.result.expected};
  const retained=preview.result.retained_number;
  const renumber=retained&&retained!==preview.result.numbers[0]?ui('Historikkortet ændres fra {old} til {number}.',{old:preview.result.numbers[0],number:retained}):'';
  const moving=['transfer','interim','finalize'].includes(payload.mode);
  const geometry=['split','multi_split'].includes(payload.mode)?this.splitPreviewHTML(preview.result,payload):'';
  this.splitPreviewResult=['split','multi_split'].includes(payload.mode)?preview.result:null;
  if(editFirst&&this.splitPreviewResult&&(Array.isArray(preview.result.polygons)||Array.isArray(preview.result.parts))){
   this.restructureContext=context;
   this.partitionEditForm();return;
  }
  openDialog(`<h2>${ui(['split','multi_split'].includes(payload.mode)?'Bekræft opdeling':payload.mode==='interim'?'Bekræft midlertidigt kort':moving?'Bekræft flytning':'Bekræft sammenlægning')}</h2>${['split','multi_split'].includes(payload.mode)?this.splitSteps(2):''}<p>${ui('Kort')} ${preview.result.numbers.map(esc).join(', ')} → ${ui(moving&&payload.mode!=='interim'?'Kort':'nyt kort')} <b>${esc(preview.result.number||payload.number)}</b></p>${renumber?`<p>${renumber}</p>`:''}<p>${ui('{moving} adresser flyttes. {remaining} bliver tilbage.',{moving:preview.result.moving,remaining:preview.result.remaining})}</p>${geometry}${moving?`<p>${ui('Besøg efter ændringen: {source} på kilden og {target} på modtageren.',{source:preview.result.source_visits,target:preview.result.target_visits})}</p><p>${preview.result.reference_date?ui('Planlægningsdato: {date}',{date:fmt(preview.result.reference_date)}):ui('Ukendt planlægningsdato')}</p><p class="notice">${ui(payload.mode==='interim'?'Kortet får sit eget nummer og kan udleveres. Modtagerkortet ændres først efter aflevering og særskilt afslutning.':'Datoen styrer kortets alder i planlægningen. Gennemgange og S-13-historik ændres ikke.')}</p><p class="notice">${ui('Gennemgangshistorikken bevares. Kontrollér grænserne og genprint begge ændrede sider.')}</p>`:`<p class="notice">${ui(preview.result.warning)}</p>`}<label for="restructureConfirm">${ui('Skriv ÆNDR KORT for at fortsætte')}</label><input id="restructureConfirm" autocomplete="off"><div class="actions">${['split','multi_split'].includes(payload.mode)?`<button type="button" data-work="edit-partition">${ui('Redigér fælles grænser og historikkort')}</button>`:''}${payload.mode==='split'?`<button type="button" data-work="manual-split">${ui('Flyt skillelinjen på kortet')}</button><button type="button" data-work="revise-split">${ui('Ret adressevalg og indstillinger')}</button>`:payload.mode==='multi_split'?`<button type="button" data-work="revise-multi-split">${ui('Ret antal og kortindstillinger')}</button>`:''}<button data-work="apply-restructure" class="danger">${ui('Bekræft ændringen')}</button><button data-action="close">${ui('Annuller')}</button></div>`,I18n.language());
  this.restructureContext={page,generation:openDialog.generation,revision:state.revision};
  if(['split','multi_split'].includes(payload.mode))this.wireSplitPreviewMap(preview.result);
 },
 wireSplitPreviewMap(result){
  const polygons=Array.isArray(result.parts)?result.parts.map(p=>p.polygon):result.polygons;
  if(!Array.isArray(polygons)||polygons.length<2||!polygons.every(p=>Array.isArray(p)&&p.length>=3))return;
  const svg=el('splitCombinedMap'),background=el('splitPreviewBackground'),tiles=el('splitPreviewTiles');
  if(!svg||!tiles||!background)return;
  const frame=this.splitMapFrame(polygons.flat());
  const viewport=this.splitViewport(svg,frame,background,tiles);this.wireSplitControls('splitPreviewZoom',viewport);
 },
 splitPalette(count){const base=['#658ca7','#d18b35','#3c9677','#a26db3','#c75656','#5479b7','#8d923d','#bb678e'];return Array.from({length:count},(_,i)=>base[i%base.length]);},
 splitPreviewHTML(result,payload){
  const multi=Array.isArray(result.parts),source=card(payload.ids[0]),polygons=multi?result.parts.map(p=>p.polygon):result.polygons;
  if(!Array.isArray(polygons)||polygons.length<2||!source)return '';
  const selected=new Set(payload.address_ids||[]),members=(source.geo_addresses||[]).filter(a=>Number.isFinite(a.lng)&&Number.isFinite(a.lat));
  const groups=multi?result.parts.map(p=>{const ids=new Set(p.address_ids);return members.filter(a=>ids.has(a.id));}):[members.filter(a=>selected.has(a.id)),members.filter(a=>!selected.has(a.id))];
  const colors=multi?this.splitPalette(polygons.length):['#d18b35','#658ca7'],names=multi?result.parts.map((p,i)=>p.number||String(i+1)):[result.number||I18n.text('Nyt kort'),result.retained_number||source.number];
  const all=polygons.map((_,i)=>i),combined=multi?'Alle foreslåede kort':'Begge kortgrænser';
  const label=a=>a.label||[a.road,a.number,a.floor,a.door].filter(Boolean).join(' ');
  const map=(indices)=>{
   const frame=this.splitMapFrame(indices.flatMap(i=>polygons[i])),x=p=>frame.x(p).toFixed(2),y=p=>frame.y(p).toFixed(2);
   const context=(result.map_context||[]).map(r=>{
    const coords=r.points.map(p=>x(p)+','+y(p)).join(' ');
    if(r.entity==='building')return `<polygon points="${coords}" fill="#b9c3c4" fill-opacity=".4" stroke="#95a3a5" stroke-width=".5"/>`;
    const color=r.entity==='divider'?(r.divider_type==='rail'?'#777e88':'#82b5d3'):'#b4bdc4';
    return `<polyline points="${coords}" fill="none" stroke="${color}" stroke-width="${r.entity==='road'?3:2}" ${r.divider_type==='rail'?'stroke-dasharray="4 3"':''}><title>${esc(r.name||'')}</title></polyline>`;
   }).join('');
   const shapes=indices.map(i=>`<polygon points="${polygons[i].map(p=>x(p)+','+y(p)).join(' ')}" fill="${colors[i]}" fill-opacity=".16" stroke="${colors[i]}" stroke-width="2"/>`).join('');
   const markers=indices.map(i=>{
    const houses=new Map();for(const a of groups[i]){const k=a.lng+','+a.lat;if(!houses.has(k))houses.set(k,[]);houses.get(k).push(a);}
    const numbered=polygons.length>8&&indices.length>1&&groups[i].length?(()=>{const a=groups[i][0];return `<text x="${x([a.lng,a.lat])}" y="${Number(y([a.lng,a.lat]))-6}" text-anchor="middle" font-weight="700" font-size="8" fill="#172337" stroke="white" stroke-width="2" paint-order="stroke">${i+1}</text>`;})():'';
    return [...houses.values()].map(rows=>{const a=rows[0];return `<circle cx="${x([a.lng,a.lat])}" cy="${y([a.lng,a.lat])}" r="3.5" fill="${colors[i]}" stroke="currentColor" stroke-width=".7"><title>${esc(rows.map(label).join(' / '))}</title></circle>`;}).join('')+numbered;
   }).join('');
   return `<svg ${indices.length>1?'id="splitCombinedMap"':''} viewBox="0 0 300 300" width="100%" style="display:block;max-height:${indices.length>1?340:230}px;touch-action:none" role="img" aria-label="${esc(I18n.text(indices.length>1?combined:'Kortets foreslåede grænse'))}">${indices.length>1?'<g id="splitPreviewTiles"></g>':''}${context}${shapes}${markers}</svg>`;
  };
  return `<section id="splitMapPreview"><h3>${ui(combined)}</h3><p class="hint">${multi?ui('Kontrollér alle de foreslåede kort.'):['manual','edited'].includes(result.split_basis?.kind)?ui('Manuelt valgt skillelinje.'):result.split_basis?.kind&&result.split_basis.kind!=='geometric'?ui('Skel følger {name}.',{name:result.split_basis.name}):ui('Geometrisk deling – kontrollér passage og lokale forhold.')}</p>${map(all)}${this.splitMapControls('splitPreviewZoom')}${this.splitBackgroundOptions('splitPreviewBackground')}<p class="hint">© <a href="https://www.openstreetmap.org/copyright" target="_blank" rel="noopener">OpenStreetMap</a></p><p class="hint">${ui(result.map_context?.length?'Lokalt kortgrundlag · © OpenStreetMap-bidragsydere':'Der er ikke hentet vejkortdata for dette område.')}</p><p class="hint">${ui('Prikkerne viser de valgte adressers geografiske placering. Intet er gemt endnu.')}</p><div style="display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,200px),1fr));gap:12px">${groups.map((rows,i)=>`<section class="panel" data-split-preview-card="${i}"><h3 style="border-left:4px solid ${colors[i]};padding-left:8px">${ui((multi?i===0:i===1)?'Kort':'Nyt kort')} ${esc(names[i])}</h3><p>${ui('{count} besøg',{count:multi?result.parts[i].visits:i?result.remaining_visits:result.visits})}</p>${map([i])}<details><summary>${ui('Se foreslåede adresser')} (${rows.length})</summary><ul>${rows.map(a=>`<li>${esc(label(a))}</li>`).join('')}</ul></details></section>`).join('')}</div></section>`;
 },
 splitMapFrame(points){
  const merc=lat=>Math.log(Math.tan(Math.PI/4+Math.max(-85,Math.min(85,lat))*Math.PI/360))*180/Math.PI,unmerc=y=>(2*Math.atan(Math.exp(y*Math.PI/180))-Math.PI/2)*180/Math.PI;
  const west=Math.min(...points.map(p=>p[0])),south=Math.min(...points.map(p=>merc(p[1]))),width=Math.max(...points.map(p=>p[0]))-west,height=Math.max(...points.map(p=>merc(p[1])))-south,ratio=270/Math.max(width,height,1e-9),x0=15+(270-width*ratio)/2,y0=15+(270-height*ratio)/2+height*ratio;
  const x=p=>x0+(p[0]-west)*ratio,y=p=>y0-(merc(p[1])-south)*ratio;
  return {x,y,ratio,unproject:(px,py)=>[west+(px-x0)/ratio,unmerc(south+(y0-py)/ratio)],shape:r=>r.map(p=>x(p).toFixed(2)+','+y(p).toFixed(2)).join(' ')};
 },
 splitBackgroundOptions(id){
  const offline=state.settings?.external_data_enabled===false,available=!!state.offline_basemap?.available;
  return `<label for="${id}">${ui('Kortbaggrund')}</label><select id="${id}"><option value="local" ${available?'':'selected'}>${ui('Lokale kortdata')}</option>${available?`<option value="protomaps" selected>${ui('Offline vejkort · Protomaps')}</option>`:''}${offline?'':`<option value="road">${ui('Vejkort · OpenStreetMap')}</option>`}</select>`;
 },
 splitTiles(frame,view,mode){
  if(mode==='local'||mode==='road'&&state.settings?.external_data_enabled===false||mode==='protomaps'&&!state.offline_basemap?.available)return '';
  if(!['road','protomaps'].includes(mode))return '';
  const [vx,vy,vw,vh]=view,nw=frame.unproject(vx,vy),se=frame.unproject(vx+vw,vy+vh);
  const lon=x=>Math.max(-180,Math.min(180,x)),lat=y=>Math.max(-85,Math.min(85,y)),fy=y=>(1-Math.asinh(Math.tan(lat(y)*Math.PI/180))/Math.PI)/2;
  let z=Math.max(0,Math.min(mode==='road'?19:21,Math.floor(Math.log2(360*frame.ratio*300/(256*vw)))));
  const indices=()=>{const n=2**z,ix=x=>Math.max(0,Math.min(n-1,Math.floor((lon(x)+180)/360*n))),iy=y=>Math.max(0,Math.min(n-1,Math.floor(fy(y)*n)));return [ix(nw[0]),ix(se[0]),iy(nw[1]),iy(se[1])];};
  let [a,b,c,d]=indices();while((b-a+1)*(d-c+1)>16&&z>0){z--;[a,b,c,d]=indices();}
  const n=2**z,tileLat=i=>Math.atan(Math.sinh(Math.PI*(1-2*i/n)))*180/Math.PI,images=[];
  for(let i=a;i<=b;i++)for(let j=c;j<=d;j++){
   const p=[i/n*360-180,tileLat(j)],q=[(i+1)/n*360-180,tileLat(j+1)],url=mode==='road'?'https://tile.openstreetmap.org/'+z+'/'+i+'/'+j+'.png':'/offline-map-tile.svg?z='+z+'&x='+i+'&y='+j+'&v='+encodeURIComponent(state.offline_basemap?.version||'');
   images.push(`<image href="${esc(url)}" x="${frame.x(p)}" y="${frame.y(p)}" width="${frame.x(q)-frame.x(p)}" height="${frame.y(q)-frame.y(p)}" preserveAspectRatio="none" pointer-events="none" referrerpolicy="strict-origin-when-cross-origin"/>`);
  }
  return images.join('');
 },
 splitViewport(svg,frame,background,tiles,update=()=>{}){
  let view=[0,0,300,300],tileMarkup='';
  const set=v=>{const width=Math.max(25,Math.min(300,v[2]));view=[Math.max(-20,Math.min(320-width,v[0])),Math.max(-20,Math.min(320-width,v[1])),width,width];svg.setAttribute('viewBox',view.join(' '));const mode=background?.value||'local';const next=this.splitTiles(frame,view,mode);if(next!==tileMarkup){tileMarkup=next;tiles.innerHTML=next;}update(view);};
  const point=e=>{const matrix=svg.getScreenCTM();if(!matrix)return null;const p=svg.createSVGPoint();p.x=e.clientX;p.y=e.clientY;return p.matrixTransform(matrix.inverse());};
  const zoom=(factor,center=null)=>{const [x,y,w]=view,p=center||{x:x+w/2,y:y+w/2},next=Math.max(25,Math.min(300,w*factor));set([p.x-(p.x-x)*next/w,p.y-(p.y-y)*next/w,next,next]);};
  svg.addEventListener('wheel',e=>{e.preventDefault();zoom(e.deltaY<0?.8:1.25,point(e));},{passive:false});
  let pan=null;svg.addEventListener('pointerdown',e=>{if(e.button!==0||e.target.closest('[data-part-vertex],[data-part-edge],[data-split-house]'))return;pan={id:e.pointerId,x:e.clientX,y:e.clientY,view:view.slice()};svg.setPointerCapture(e.pointerId);e.preventDefault();});
  svg.addEventListener('pointermove',e=>{if(pan?.id!==e.pointerId)return;const m=svg.getScreenCTM();if(!m)return;const scale=Math.hypot(m.a,m.b);set([pan.view[0]-(e.clientX-pan.x)/scale,pan.view[1]-(e.clientY-pan.y)/scale,pan.view[2]]);});
  for(const type of ['pointerup','pointercancel','lostpointercapture'])svg.addEventListener(type,e=>{if(pan?.id===e.pointerId)pan=null;});
  background?.addEventListener('change',()=>set(view));set(view);
  return {zoom,reset:()=>set([0,0,300,300]),point};
 },
 splitMapControls(prefix){return `<div class="toolbar"><button type="button" id="${prefix}In" aria-label="${esc(I18n.text('Zoom ind'))}">+</button><button type="button" id="${prefix}Out" aria-label="${esc(I18n.text('Zoom ud'))}">−</button><button type="button" id="${prefix}Fit">${ui('Vis hele området')}</button></div>`;},
 wireSplitControls(prefix,viewport){el(prefix+'In')?.addEventListener('click',()=>viewport.zoom(.8));el(prefix+'Out')?.addEventListener('click',()=>viewport.zoom(1.25));el(prefix+'Fit')?.addEventListener('click',viewport.reset);},
 splitSteps(current){
  const steps=['Antal og kortnumre','Grænser og adresser','Gennemse og bekræft'];
  return `<ol class="splitSteps" ${I18n.attribute('aria','Trin i opdelingen')}>${steps.map((label,i)=>`<li ${i===current?'aria-current="step"':''}>${ui(label)}</li>`).join('')}</ol>`;
 },
 splitNumberLookup(){return `<button type="button" class="splitNumberLookup" data-numbering="free-split" aria-haspopup="dialog">${ui('Se hvad der er ledigt?')}</button>`;},
 partitionEditForm(){
  const pending=this.restructure,context=this.restructureContext,result=this.splitPreviewResult;
  if(this.restructureBusy||!['split','multi_split'].includes(pending?.mode)||!result||!context||page!==context.page||openDialog.generation!==context.generation||state.revision!==context.revision||!el('dialog').open)throw Error('Kontrollen er ikke længere gyldig. Åbn og kontrollér ændringen igen.');
  const source=card(pending.ids[0]),parent=source?.geo_polygon,rows=source?.geo_addresses||[],multi=pending.mode==='multi_split',original=multi?0:1;
  let rings=JSON.parse(JSON.stringify(multi?result.parts.map(p=>p.polygon):result.polygons));
  if(!parent?.length||!rows.length||rings.reduce((n,r)=>n+r.length,parent.length)>1200)throw Error('For mange hjørner til manuel opdeling, eller ugyldigt antal kort.');
  const key=p=>p.join(','),round=p=>p.map(x=>Math.round(x*1e7)/1e7),copy=r=>r.map(ring=>ring.map(p=>p.slice()));
  const dist=(p,a,b)=>{const dx=b[0]-a[0],dy=b[1]-a[1],t=Math.max(0,Math.min(1,((p[0]-a[0])*dx+(p[1]-a[1])*dy)/(dx*dx+dy*dy||1)));return Math.hypot(p[0]-a[0]-dx*t,p[1]-a[1]-dy*t);};
  const fixed=p=>parent.some((a,i)=>dist(p,a,parent[(i+1)%parent.length])<=1e-7);
  const onEdge=p=>{const hits=parent.map((a,i)=>dist(p,a,parent[(i+1)%parent.length])<=1e-7?i:-1).filter(i=>i>=0);return hits.length===1?hits[0]:-1;};
  const movable=p=>!fixed(p)||onEdge(p)>=0&&!parent.some(q=>key(p)===key(q));
  // Normalize shared T junctions before editing: a moved junction must be
  // represented by the same vertex in every ring that touches it.
  const normalize=polygons=>{const vertices=[...new Map(polygons.flat().map(p=>[key(p),p])).values()];return polygons.map(ring=>ring.flatMap((a,i)=>{
   const b=ring[(i+1)%ring.length],dx=b[0]-a[0],dy=b[1]-a[1],den=dx*dx+dy*dy;
   return [a,...vertices.filter(p=>key(p)!==key(a)&&key(p)!==key(b)&&dist(p,a,b)<=1e-7).map(p=>({p,t:((p[0]-a[0])*dx+(p[1]-a[1])*dy)/den})).filter(q=>q.t>0&&q.t<1).sort((a,b)=>a.t-b.t).map(q=>q.p)];
  }));};
  rings=normalize(rings);
  if(rings.reduce((n,r)=>n+r.length,parent.length)>1200)throw Error('For mange hjørner til manuel opdeling, eller ugyldigt antal kort.');
  const start=copy(rings),history=[],colors=multi?this.splitPalette(rings.length):['#d18b35','#658ca7'],names=multi?result.parts.map(p=>p.number):[result.number,source.number];
  const frame=this.splitMapFrame(parent),{x,y,shape}=frame;
  const contains=(p,r)=>{let inside=false;for(let i=0;i<r.length;i++){const a=r[i],b=r[(i+1)%r.length],cross=(p[0]-a[0])*(b[1]-a[1])-(p[1]-a[1])*(b[0]-a[0]);if(Math.abs(cross)<1e-12&&p[0]>=Math.min(a[0],b[0])-1e-10&&p[0]<=Math.max(a[0],b[0])+1e-10&&p[1]>=Math.min(a[1],b[1])-1e-10&&p[1]<=Math.max(a[1],b[1])+1e-10)return true;if((a[1]>p[1])!==(b[1]>p[1])&&p[0]<(b[0]-a[0])*(p[1]-a[1])/(b[1]-a[1])+a[0])inside=!inside;}const near=poly=>poly.some((a,i)=>dist(p,a,poly[(i+1)%poly.length])<=1e-7+1e-12);return inside||near(parent)&&near(r);};
  const roads=(result.map_context||[]).map(r=>r.entity==='building'?`<polygon points="${shape(r.points)}" fill="#b9c3c4" fill-opacity=".4"/>`:`<polyline points="${shape(r.points)}" fill="none" stroke="${r.entity==='divider'?'#82b5d3':'#b4bdc4'}" stroke-width="2"/>`).join('');
  const {expected,confirm,split_line,edited_polygons,plan_only,...draft}=pending;
  const settings=multi?`<section class="settingsSection">${draft.new_cards.map((r,i)=>`<label for="partitionCardNumber${i}">${ui('Distriktsnummer')} · ${ui('Kort')} ${i+1}</label><input id="partitionCardNumber${i}" name="new_number_${i}" maxlength="30" required value="${esc(r.number||'')}">${this.splitNumberLookup()}<label for="partitionCardName${i}">${ui('Distriktsnavn (valgfrit)')} · ${ui('Kort')} ${i+1}</label><input id="partitionCardName${i}" name="new_name_${i}" maxlength="100" value="${esc(r.name||'')}">`).join('')}</section>`:`<section class="settingsSection"><label for="partitionCardNumber">${ui('Distriktsnummer')}</label><input id="partitionCardNumber" name="number" maxlength="30" required value="${esc(draft.number||'')}">${this.splitNumberLookup()}<label for="partitionCardName">${ui('Distriktsnavn (valgfrit)')}</label><input id="partitionCardName" name="name" maxlength="100" value="${esc(draft.name||'')}"><details><summary>${ui('Flere kortindstillinger')}</summary><label>${ui('Internt nummer · bogstaver og tal (valgfrit)')}</label><input name="internal_number" maxlength="30" pattern="[A-Za-z0-9]*" value="${esc(draft.internal_number||'')}"><label>${ui('Internt distriktskortnavn · valgfrit')}</label><input name="internal_name" maxlength="160" value="${esc(draft.internal_name||'')}"><div class="twocol"><div><label>${ui('Område')}</label><select name="area_id">${areaOptions(draft.area_id||'')}</select></div><div><label>${ui('Distriktstype')}</label><select name="kind">${['Ukendt','By','Land'].map(v=>`<option value="${v}" ${draft.kind===v?'selected':''}>${esc(I18n.text(v))}</option>`).join('')}</select></div></div><label>${ui('Farve på kortets grænse')}</label><input type="color" name="map_color" value="${esc(draft.map_color||cardColor(source))}"><label class="check"><input name="planned" type="checkbox" ${draft.planned?'checked':''}> ${ui('Distriktskort under opbygning')}</label></details></section>`;
  openDialog(`<h2>${ui('Opdel distriktskort')}</h2>${this.splitSteps(1)}<form data-work-form="partition-edit" data-mode="${pending.mode}" data-source="${esc(source.id)}"><input type="hidden" name="geometry"><div class="partitionSummary"><div id="partitionEditCounts" role="status"></div><div class="toolbar partitionTools" role="group" aria-label="${esc(I18n.text('Kortværktøjer'))}">${[['move','Flyt punkter'],['add','Tilføj punkt'],['remove','Fjern punkt'],['pan','Flyt kort'],...(!multi?[['houses','Vælg huse']]:[])].map(([value,label])=>`<button type="button" data-part-tool="${value}" aria-pressed="${value==='move'}">${ui(label)}</button>`).join('')}<button type="button" id="partitionEditUndo">${ui('Fortryd')}</button></div><p id="partitionToolHint" class="hint"></p></div><div class="partitionColumns"><section class="partitionCanvas"><svg id="partitionEditMap" viewBox="0 0 300 300" width="100%" style="max-height:62vh;display:block;touch-action:none" role="group" aria-label="${esc(I18n.text('Redigér fælles grænser og historikkort'))}"><g id="partitionEditTiles"></g><g id="partitionEditOverlay"></g></svg>${this.splitMapControls('partitionZoom')}${this.splitBackgroundOptions('partitionBackground')}<p class="hint">© <a href="https://www.openstreetmap.org/copyright" target="_blank" rel="noopener">OpenStreetMap</a></p><div id="partitionHouseActions" class="toolbar" hidden><button type="button" id="partitionApplyHouses">${ui('Beregn grænse fra valgte huse')}</button><button type="button" id="partitionCancelHouses">${ui('Annuller adressevalg')}</button></div><div id="partitionPlanWarnings">${(result.plan_warnings||[]).map(message=>`<p class="notice">${ui(message)}</p>`).join('')}${(result.plan_blockers||[]).map(message=>`<p class="notice warning" role="alert">${ui(message)}</p>`).join('')}</div><p id="partitionEditError" role="alert"></p></section><section class="partitionSettings"><label for="partitionOriginal">${ui('Område der skal beholde historikken')}</label><select id="partitionOriginal" name="original">${names.map((n,i)=>`<option value="${i}" ${i===original?'selected':''}>${ui('Område {number}',{number:i+1})} · ${esc(n)}</option>`).join('')}</select>${this.retainedSplitNumber(source,draft)}${settings}<details id="partitionAddressReview"><summary>${ui('Husnumre på hvert kort')}</summary>
   <p class="hint">${ui(multi?'Flyt en fælles grænse for at ændre, hvilket kort et hus tilhører.':'Brug Vælg huse for at flytte en hel adresse mellem de to kort.')}</p>
   <label for="partitionAddressRegion">${ui('Vis husnumre for kort')}</label><select id="partitionAddressRegion"></select>
   <label for="partitionAddressQuery">${ui('Find vej eller husnummer')}</label><input id="partitionAddressQuery" type="search" autocomplete="off">
   <div id="partitionAddressRows" class="partitionAddressRows"></div></details><div class="toolbar"><button type="button" id="partitionEditReset">${ui('Nulstil grænser')}</button>${multi?'':`<button type="button" data-work="partition-addresses">${ui('Adresseliste og alternative forslag')}</button><button type="button" data-work="open-multi-split" data-id="${esc(source.id)}">${ui('Opdel i 3–20 kort')}</button>`}</div><p class="hint">${ui('Serveren kontrollerer grænser og adresser igen. Ingen kort ændres før endelig godkendelse.')}</p>${formEnd('Vis ændringen først')}</section></div></form>`,I18n.language());
  const form=el('dialog').querySelector('[data-work-form=partition-edit]'),svg=el('partitionEditMap'),keep=el('partitionOriginal'),entry={form,draft,revision:state.revision,generation:openDialog.generation,page,valid:false,rings:null};
  this.partitionEdit=entry;this.restructure=null;this.restructureContext=null;
  const owners=()=>{const counts=rings.map(()=>0),ids=rings.map(()=>[]),houses=new Map(),coords=new Map(),unplaced=[];let valid=true;
   for(const a of rows){const p=[a.lng,a.lat],hits=rings.map((r,i)=>contains(p,r)?i:-1).filter(i=>i>=0);if(hits.length!==1){valid=false;unplaced.push(a.label||[a.road,a.number,a.floor,a.door].filter(Boolean).join(' '));continue;}const i=hits[0],house=SplitSuggestions.houseKey(a),coord=key(p);if(houses.has(house)&&houses.get(house)!==i||coords.has(coord)&&coords.get(coord)!==i)valid=false;houses.set(house,i);coords.set(coord,i);counts[i]+=a.count;ids[i].push(a.id);}
   return {counts,ids,unplaced,valid:valid&&counts.every(n=>n>0)};
  };
  const outerRedundant=(p,r)=>{if(!fixed(p))return false;const i=r.findIndex(q=>key(q)===key(p));if(i<0||r.length<=3)return false;const a=r[(i+r.length-1)%r.length],b=r[(i+1)%r.length];return fixed(a)&&fixed(b)&&dist(p,a,b)<=1e-10;};
  const topology=()=>{const vertices=new Map(),edges=new Map();
   rings.forEach((r,ri)=>r.forEach((p,i)=>{const k=key(p),q=r[(i+1)%r.length],ek=JSON.stringify([k,key(q)].sort());if(!vertices.has(k))vertices.set(k,{p,rings:new Set()});vertices.get(k).rings.add(ri);if(!edges.has(ek))edges.set(ek,{a:p,b:q,refs:[]});edges.get(ek).refs.push([ri,i]);}));
   return {vertices:[...vertices.values()].filter(v=>v.rings.size>=2&&movable(v.p)||v.rings.size===1&&outerRedundant(v.p,rings[[...v.rings][0]])),edges:[...edges.values()].filter(e=>e.refs.length===2&&e.refs[0][0]!==e.refs[1][0])};
  };
  let handles=topology(),selectedVertex=null,tool='move',houseDraft=null,houseBusy=false,houseError='';
  const houseGroups=[],houseIndex=new Map(),unassigned=new Set(rows.map(a=>a.id));
  const byHouse=new Map(),byCoordinate=new Map(),rowById=new Map(rows.map(a=>[a.id,a]));
  for(const a of rows){const house=SplitSuggestions.houseKey(a),coord=a.lng+','+a.lat;for(const [map,k] of [[byHouse,house],[byCoordinate,coord]]){if(!map.has(k))map.set(k,[]);map.get(k).push(a.id);}}
  const visitedKeys=new Set();
  for(const seed of rows){if(!unassigned.has(seed.id))continue;const group=[],queue=[seed.id];unassigned.delete(seed.id);
   for(let j=0;j<queue.length;j++){const a=rowById.get(queue[j]);group.push(a.id);for(const [tag,map,k] of [['h',byHouse,SplitSuggestions.houseKey(a)],['c',byCoordinate,a.lng+','+a.lat]]){const visit=tag+':'+k;if(visitedKeys.has(visit))continue;visitedKeys.add(visit);for(const id of map.get(k)||[])if(unassigned.delete(id))queue.push(id);}}
   const index=houseGroups.length;houseGroups.push(group);for(const id of group)houseIndex.set(id,index);
  }
  const review=el('partitionAddressReview'),region=el('partitionAddressRegion'),query=el('partitionAddressQuery'),reviewRows=el('partitionAddressRows');
  let reviewState=null;
  const paintAddressReview=()=>{
   if(!review.open||!reviewState)return;
   const {actual,labels}=reviewState;
   const index=Number(region.value||0),ids=new Set(actual.ids[index]||[]);
   const options=labels.map((label,i)=>`<option value="${i}" ${i===index?'selected':''}>${esc(label)}</option>`).join('');
   if(region.dataset.labels!==JSON.stringify(labels)){region.innerHTML=options;region.dataset.labels=JSON.stringify(labels);}
   const term=query.value.trim().toLocaleLowerCase();
   const label=a=>a.label||[a.road,a.number,a.floor,a.door].filter(Boolean).join(' ');
   const eligible=houseDraft?[...rowById.values()]:(actual.ids[index]||[]).map(id=>rowById.get(id));
   const matched=eligible.filter(a=>label(a).toLocaleLowerCase().includes(term));
   const unique=houseDraft?[...new Map(matched.map(a=>[houseIndex.get(a.id),a])).values()]:matched;
   const rows=unique.slice(0,100).map(a=>houseDraft?
    `<li><label class="check"><input type="checkbox" data-review-house="${houseIndex.get(a.id)}" ${(index===newRegion()?houseDraft.has(a.id):!houseDraft.has(a.id))?'checked':''} ${houseBusy?'disabled':''}> ${esc(label(a))}</label></li>`:
    `<li>${esc(label(a))}</li>`).join('');
   reviewRows.innerHTML=`<p class="hint" role="status">${ui('{count} adresser',{count:ids.size})}${unique.length>100?' · '+ui('Viser de første 100. Brug søgning til at afgrænse listen.'):''}</p>${rows?`<ul>${rows}</ul>`:`<p>${ui('Ingen adresser matcher.')}</p>`}`;
  };
  review.addEventListener('toggle',paintAddressReview);
  region.addEventListener('change',paintAddressReview);
  query.addEventListener('input',paintAddressReview);
  reviewRows.addEventListener('change',event=>{
   const index=event.target.dataset.reviewHouse;
   if(index===undefined||!houseDraft)return;
   toggleHouse(Number(index));
   reviewRows.querySelector(`[data-review-house="${index}"]`)?.focus({preventScroll:true});
  });
  const newRegion=()=>Number(keep.value)===0?1:0;
  const live=()=>entry.form.isConnected&&entry.generation===openDialog.generation&&entry.revision===state.revision&&entry.page===page&&el('dialog').open;
  const toolHints={move:'Træk et punkt for at flytte grænsen.',add:'Klik på et plus på den fælles grænse.',remove:'Klik på et punkt for at fjerne det, hvis grænsen kan bevares.',pan:'Træk kortet for at flytte udsnittet.',houses:'Klik på huse for at flytte dem mellem de to kort. Beregn derefter en ny grænse.'};
  const removable=k=>{if(!k)return false;const matches=rings.filter(r=>r.some(p=>key(p)===k));if(matches.length===1)return outerRedundant(matches[0].find(p=>key(p)===k),matches[0]);if(matches.length!==2||matches.some(r=>r.length<=3)||fixed(matches[0].find(p=>key(p)===k)))return false;const ends=matches.map(r=>{const i=r.findIndex(p=>key(p)===k);return [key(r[(i+r.length-1)%r.length]),key(r[(i+1)%r.length])].sort().join('|');});return ends[0]===ends[1];};
  let symbolScale=1;
  const scaleSymbols=()=>{for(const node of svg.querySelectorAll('[data-part-symbol]'))node.setAttribute('transform',`translate(${node.dataset.x} ${node.dataset.y}) scale(${symbolScale}) translate(${-Number(node.dataset.x)} ${-Number(node.dataset.y)})`);};
  const paint=()=>{
   const actual=owners(),labels=names.slice(),chosen=Number(keep.value);if(multi){for(let i=1;i<labels.length;i++)labels[i]=form.elements['new_number_'+(i-1)].value.trim()||I18n.text('Nyt kort')+' '+i;}else labels[0]=form.elements.number.value.trim()||I18n.text('Nyt kort');labels[original]=form.elements.retained_number.value.trim()||source.number;[labels[original],labels[chosen]]=[labels[chosen],labels[original]];
   const owner=houseDraft?{ids:[[],[]],counts:[0,0]}:actual;
   if(houseDraft)for(const a of rows){const i=houseDraft.has(a.id)?newRegion():chosen;owner.ids[i].push(a.id);owner.counts[i]+=a.count;}
   handles=topology();
   const shapes=rings.map((r,i)=>`<polygon points="${shape(r)}" fill="${colors[i]}" fill-opacity=".18" stroke="${colors[i]}" stroke-width="2"/>`).join('');
   const ownership=new Map();owner.ids.forEach((ids,i)=>ids.forEach(id=>ownership.set(id,i)));
   const dots=rows.map(a=>{const p=[a.lng,a.lat],i=ownership.get(a.id)??-1,active=tool==='houses'&&!multi;return `<circle data-part-symbol data-x="${x(p)}" data-y="${y(p)}" ${active?`data-split-house="${houseIndex.get(a.id)}" tabindex="0" role="button" aria-label="${esc(a.label||a.road+' '+a.number)}" aria-pressed="${houseDraft?.has(a.id)||false}"`:''} cx="${x(p)}" cy="${y(p)}" r="${active?5:3}" fill="${i<0?'#d64c4c':colors[i]}" ${active?'style="cursor:pointer" stroke="white" stroke-width=".8"':'pointer-events="none"'}><title>${esc(a.label||a.road+' '+a.number)}</title></circle>`;}).join('');
   const mids=['move','add'].includes(tool)?handles.edges.map((e,i)=>{const p=round([(e.a[0]+e.b[0])/2,(e.a[1]+e.b[1])/2]);if(fixed(p)||key(p)===key(e.a)||key(p)===key(e.b))return '';return `<g data-part-symbol data-x="${x(p)}" data-y="${y(p)}" data-part-edge="${i}" tabindex="0" role="button" aria-label="${esc(I18n.text('Tilføj knækpunkt'))}" style="cursor:copy"><circle cx="${x(p)}" cy="${y(p)}" r="6" fill="#fff" stroke="#477596" stroke-width="1.5"/><path d="M${x(p)-3} ${y(p)}h6 M${x(p)} ${y(p)-3}v6" stroke="#477596" stroke-width="1.5"/></g>`;}).join(''):'';
   const nodes=['move','remove','add'].includes(tool)?handles.vertices.map((v,i)=>`<circle data-part-symbol data-x="${x(v.p)}" data-y="${y(v.p)}" data-part-vertex="${i}" cx="${x(v.p)}" cy="${y(v.p)}" r="6" fill="${key(v.p)===selectedVertex?'#d64c4c':fixed(v.p)?'#477596':'#d18b35'}" stroke="white" stroke-width="1.5" tabindex="0" role="button" aria-label="${esc(I18n.text(v.rings.size===1?'Vælg punkt på ydergrænsen':fixed(v.p)?'Flyt endepunkt langs ydergrænsen':'Flyt knækpunkt'))}" style="cursor:${tool==='remove'?'pointer':'move'}" opacity="${tool==='remove'&&!removable(key(v.p))?.4:1}"/>`).join(''):'';
   const regionLabels=rings.length>8?owner.ids.map((ids,i)=>{const a=rowById.get(ids[0]);if(!a)return '';const px=x([a.lng,a.lat]),py=y([a.lng,a.lat]);return `<text data-part-symbol data-x="${px}" data-y="${py}" x="${px}" y="${py-6}" text-anchor="middle" font-weight="700" font-size="8" fill="#172337" stroke="white" stroke-width="2" paint-order="stroke" pointer-events="none">${i+1}</text>`;}).join(''):'';
   el('partitionEditOverlay').innerHTML=roads+shapes+dots+mids+nodes+regionLabels;scaleSymbols();
   svg.style.cursor=tool==='pan'?'grab':'default';
   for(const button of form.querySelectorAll('[data-part-tool]')){button.setAttribute('aria-pressed',String(button.dataset.partTool===tool));button.disabled=houseBusy;}
   el('partitionToolHint').textContent=I18n.text(toolHints[tool]);
   el('partitionHouseActions').hidden=tool!=='houses';
   el('partitionApplyHouses').disabled=houseBusy||!houseDraft||owner.counts.some(n=>n<=0);
   el('partitionCancelHouses').disabled=houseBusy;keep.disabled=houseBusy||tool==='houses';
   el('partitionEditReset').disabled=houseBusy;
   el('partitionEditCounts').innerHTML=owner.counts.map((n,i)=>`<div class="partitionCount" style="border-color:${colors[i]}"><span>${ui('Kort')} ${esc(labels[i])}</span><b>${ui('{count} besøg',{count:n})}</b>${i===chosen?`<small>${ui('Beholder historik og udleveringer')}</small>`:''}</div>`).join('');
   reviewState={actual:owner,labels};paintAddressReview();
   const ordered=copy(rings);[ordered[original],ordered[chosen]]=[ordered[chosen],ordered[original]];
   entry.rings=ordered;entry.address_ids=multi?[]:actual.ids[newRegion()];entry.valid=actual.valid&&!(result.plan_blockers||[]).length&&!houseDraft&&!houseBusy&&rings.reduce((n,r)=>n+r.length,parent.length)<=1200;
   form.elements.geometry.value=JSON.stringify(ordered);el('partitionEditError').textContent=houseError||(houseDraft?I18n.text('Beregn en ny grænse for at bruge det ændrede adressevalg.'):actual.valid?'':actual.unplaced.length?I18n.format('Flyt en fælles grænse, så adresserne ligger på ét kort. Kontrollér {count} adresser, bl.a. {addresses}.',{count:actual.unplaced.length,addresses:actual.unplaced.slice(0,5).join(', ')}):I18n.text('Hver adresse skal ligge på præcis ét kort, og alle adresser i samme hus skal blive samlet.'));
   form.querySelector('button.primary').disabled=!entry.valid;el('partitionEditUndo').disabled=houseBusy||!!houseDraft||!history.length;
  };
  const snapshot=()=>{history.push({rings:copy(rings),keep:keep.value});if(history.length>30)history.shift();};
  const chooseTool=value=>{if(houseBusy||drag)return;if(value==='houses'&&!multi){if(!houseDraft)houseDraft=new Set(owners().ids[newRegion()]);}else houseDraft=null;tool=value;selectedVertex=null;houseError='';paint();};
  const toggleHouse=index=>{if(!houseDraft||houseBusy||!houseGroups[index])return;const group=houseGroups[index],selected=group.every(id=>houseDraft.has(id));for(const id of group){if(selected)houseDraft.delete(id);else houseDraft.add(id);}houseError='';paint();};
  const applyHouses=async()=>{
   if(!houseDraft||houseBusy||!live())return;
   const ids=[...houseDraft];if(!ids.length||ids.length>=rows.length)return;
   houseBusy=true;houseError='';paint();
   try{
    const proposal=(await(await api('/api/mutate',{action:'card.restructure.preview',data:{mode:'split',ids:[source.id],address_ids:ids,plan_only:true}})).json()).result;
    if(!live())return;
    if(!Array.isArray(proposal.polygons)||proposal.polygons.length!==2)throw Error('Adresserne kan ikke deles med en fælles grænse uden overlap. Ret adressevalget eller kortgrænsen.');
    const next=normalize(proposal.polygons);
    if(next.reduce((n,r)=>n+r.length,parent.length)>1200)throw Error('For mange hjørner til manuel opdeling, eller ugyldigt antal kort.');
    snapshot();rings=next;keep.value=String(original);houseDraft=null;tool='move';selectedVertex=null;result.plan_warnings=proposal.plan_warnings||[];result.plan_blockers=proposal.plan_blockers||[];el('partitionPlanWarnings').innerHTML=result.plan_warnings.map(message=>`<p class="notice">${ui(message)}</p>`).join('')+result.plan_blockers.map(message=>`<p class="notice warning" role="alert">${ui(message)}</p>`).join('');
   }catch(error){if(live())houseError=I18n.text(error.message||String(error));}
   finally{houseBusy=false;if(live())paint();}
  };
  const insert=i=>{const e=handles.edges[i];if(!e)return null;const p=round([(e.a[0]+e.b[0])/2,(e.a[1]+e.b[1])/2]);if(fixed(p)||key(p)===key(e.a)||key(p)===key(e.b))return null;snapshot();for(const [ri,j] of e.refs)rings[ri].splice(j+1,0,p.slice());paint();return key(p);};
  const remove=k=>{if(!removable(k))return;snapshot();rings=rings.map(r=>r.filter(p=>key(p)!==k));selectedVertex=null;paint();};
  // Snap exterior endpoints to the entire original outline. Crossing a
  // corner transfers the crossed exterior arc to the other child, rather
  // than replacing it with a chord that would change the parent outline.
  const sides=parent.map((a,i)=>{const b=parent[(i+1)%parent.length],dx=x(b)-x(a),dy=y(b)-y(a),length=Math.hypot(dx,dy);return {a,b,length,t:p=>((x(p)-x(a))*dx+(y(p)-y(a))*dy)/(length*length||1)};});
  let perimeter=0;
  for(const side of sides){side.start=perimeter;perimeter+=side.length;}
  const wrap=d=>(d+perimeter)%perimeter;
  const atOn=(p,side)=>side.start+side.length*Math.max(0,Math.min(1,side.t(p)));
  const snap=p=>sides.reduce((best,side)=>{
   if(!side.length)return best;
   const t=Math.max(0,Math.min(1,side.t(p))),a=side.a,b=side.b,point=[a[0]+(b[0]-a[0])*t,a[1]+(b[1]-a[1])*t],d=Math.hypot(x(p)-x(point),y(p)-y(point));
   return !best||d<best.d?{side,t,d}:best;
  },null);
  const moveExterior=(previous,p,old)=>{
   const edge=onEdge(previous),candidate=snap(p);if(edge<0||!candidate)return null;
   const from=sides[edge],{side}=candidate,margin=2e-7/Math.hypot(side.b[0]-side.a[0],side.b[1]-side.a[1]);
   if(margin>=.5)return null;
   const t=Math.max(margin,Math.min(1-margin,candidate.t)),next=round([side.a[0]+(side.b[0]-side.a[0])*t,side.a[1]+(side.b[1]-side.a[1])*t]),k=key(next);
   if(k===old||onEdge(next)<0||rings.some(r=>r.some(q=>key(q)===k)))return null;
   const oldAt=atOn(previous,from),newAt=atOn(next,side),cw=wrap(newAt-oldAt),dir=cw<=perimeter/2?1:-1,distance=dir===1?cw:perimeter-cw;
   const along=at=>wrap((at-oldAt)*dir),passes=p=>{const edge=snap(p);return edge&&fixed(p)&&along(atOn(p,edge.side))<=distance+1e-8;};
   const shared=new Map();
   rings.forEach((r,i)=>r.forEach(q=>{const id=key(q);if(!shared.has(id))shared.set(id,{q,owners:new Set()});shared.get(id).owners.add(i);}));
   // Endpoints may not reorder or collide, including with another cut that
   // already starts at an original corner.
   if([...shared].some(([id,v])=>id!==old&&v.owners.size>1&&passes(v.q)))return null;
   const touched=shared.get(old)?.owners;
   if(!touched||touched.size<2)return null;
   const crossed=sides.filter(s=>along(s.start)<distance).sort((a,b)=>along(a.start)-along(b.start)).map(s=>s.a);
   const adjacent=q=>dist(q,from.a,from.b)<=1e-7;
   let shrinking=0,growing=0;
   const proposed=rings.map((r,ri)=>{
    if(!touched.has(ri))return r;
    const i=r.findIndex(q=>key(q)===old),before=r[(i+r.length-1)%r.length],after=r[(i+1)%r.length],beforeOuter=adjacent(before),afterOuter=adjacent(after);
    if(!beforeOuter&&!afterOuter)return r.map(q=>key(q)===old?next.slice():q);
    if(beforeOuter&&afterOuter)return r;
    const neighbour=afterOuter?after:before;
    if((atOn(neighbour,from)-oldAt)*dir>0){
     shrinking++;
     return r.flatMap(q=>key(q)===old?[next.slice()]:passes(q)?[]:[q]);
    }
    growing++;
    const arc=crossed.map(q=>q.slice()),replacement=beforeOuter?[...arc,next.slice()]:[next.slice(),...arc.reverse()];
    return r.flatMap(q=>key(q)===old?replacement:[q]);
   });
   if(shrinking!==1||growing!==1||proposed.some(r=>r.length<3||new Set(r.map(key)).size!==r.length)||proposed.reduce((n,r)=>n+r.length,parent.length)>1200)return null;
   return {next,rings:proposed};
  };
  // Join a short exterior spur onto a neighbouring divider. Move the
  // outside arc to the opposite region and insert one common T vertex.
  const joinDivider=(old,p)=>{
   if(!multi)return false;
   const node=handles.vertices.find(v=>key(v.p)===old);
   if(!node||node.rings.size!==2||!fixed(node.p))return false;
   const outer=(a,b)=>sides.some(s=>dist(a,s.a,s.b)<=1e-7&&dist(b,s.a,s.b)<=1e-7);
   const screenScale=Math.hypot(svg.getScreenCTM()?.a||0,svg.getScreenCTM()?.b||0);
   if(!screenScale)return false;
   const candidates=handles.edges.map(divider=>({...divider,distance:dist([x(p),y(p)],[x(divider.a),y(divider.a)],[x(divider.b),y(divider.b)])}));
   for(const divider of candidates.filter(e=>e.distance*screenScale<=18).sort((a,b)=>a.distance-b.distance)){
    const refs=divider.refs.map(([i])=>i),common=refs.filter(i=>node.rings.has(i));
    if(common.length!==1)continue;
    const a=divider.a,b=divider.b,dx=x(b)-x(a),dy=y(b)-y(a),den=dx*dx+dy*dy;
    if(!den)continue;
    const t=((x(p)-x(a))*dx+(y(p)-y(a))*dy)/den;
    if(t<=0||t>=1)continue;
    const T=round([a[0]+t*(b[0]-a[0]),a[1]+t*(b[1]-a[1])]),ik=key(T),i=common[0],j=[...node.rings].find(ri=>ri!==i),m=refs.find(ri=>ri!==i);
    if(fixed(T)||rings.some(r=>r.some(q=>key(q)===ik)))continue;
    const rotate=(r,k)=>{const index=r.findIndex(q=>key(q)===k);return index<0?null:[...r.slice(index),...r.slice(0,index)];};
    let middle=rotate(rings[i],old);
    const reverse=outer(middle[0],middle[1]);
    if(reverse)middle=[middle[0],...middle.slice(1).reverse()];
    if(outer(middle[0],middle[1])||!outer(middle.at(-1),middle[0]))continue;
    // Follow the connected divider, including bends, but never jump
    // across a junction into an unrelated part.
    let s=middle.length-1;
    while(s>2&&outer(middle[s-1],middle[s]))s--;
    const touches=(u,v)=>handles.edges.some(e=>e.refs.some(([n])=>n===m)&&[key(e.a),key(e.b)].includes(key(u))&&[key(e.a),key(e.b)].includes(key(v)));
    while(s>2&&touches(middle[s],middle[s-1])){
     if([key(a),key(b)].includes(key(middle[s]))&&[key(a),key(b)].includes(key(middle[s-1])))break;
     if(handles.vertices.find(v=>key(v.p)===key(middle[s-1]))?.rings.size>2){s=2;break;}
     s--;
    }
    if(s<=2||![key(a),key(b)].includes(key(middle[s]))||![key(a),key(b)].includes(key(middle[s-1])))continue;
    const adjoining=rotate(rings[j],old),spur=key(middle[1]),arc=middle.slice(s);
    let joined;
    if(key(adjoining[1])===spur)joined=[...arc.slice().reverse(),T,...adjoining.slice(2)];
    else if(key(adjoining.at(-1))===spur)joined=[...adjoining.slice(1,-1),T,...arc];
    else continue;
    const interior=[T,...middle.slice(2,s)],other=rings[m].flatMap((q,index)=>{const next=rings[m][(index+1)%rings[m].length];return (key(q)===key(a)&&key(next)===key(b))||(key(q)===key(b)&&key(next)===key(a))?[q,T]:[q];});
    const proposed=rings.map((r,n)=>n===i?(reverse?interior.reverse():interior):n===j?joined:n===m?other:r);
    if(proposed.some(r=>r.length<3||new Set(r.map(key)).size!==r.length)||proposed.reduce((n,r)=>n+r.length,parent.length)>1200)continue;
    const before=rings;rings=proposed;
    if(!owners().valid){rings=before;continue;}
    selectedVertex=ik;return true;
   }
   return false;
  };
  const move=(old,p)=>{
   const previous=rings.flat().find(q=>key(q)===old);if(!previous||rings.filter(r=>r.some(q=>key(q)===old)).length<2)return old;
   if(fixed(previous)){
    const result=moveExterior(previous,p,old);if(!result)return old;
    rings=result.rings;p=result.next;
   }else{
    p=round(p);if(fixed(p)||!contains(p,parent)||rings.some(r=>r.some(q=>key(q)===key(p))))return old;
    rings=rings.map(r=>r.map(q=>key(q)===old?p.slice():q));
   }
   const k=key(p);selectedVertex=k;paint();return k;
  };
  const viewport=this.splitViewport(svg,frame,el('partitionBackground'),el('partitionEditTiles'),view=>{symbolScale=view[2]/300;scaleSymbols();});this.wireSplitControls('partitionZoom',viewport);
  const coord=e=>{const q=viewport.point(e);return q?frame.unproject(q.x,q.y):null;};
  let drag=null;
  svg.addEventListener('pointerdown',e=>{if(drag||houseBusy||e.button!==0||tool==='pan'||tool==='houses')return;const v=e.target.closest('[data-part-vertex]'),edge=e.target.closest('[data-part-edge]');if(!v&&!edge)return;let k;if(v){const node=handles.vertices[Number(v.dataset.partVertex)];if(!node)return;k=key(node.p);if(tool==='remove'){e.preventDefault();remove(k);return;}if(tool==='add')return;snapshot();}else{if(tool==='remove')return;k=insert(Number(edge.dataset.partEdge));}if(k===null||k===undefined)return;selectedVertex=k;houseError='';paint();drag={pointer:e.pointerId,k,exterior:multi&&fixed(handles.vertices.find(v=>key(v.p)===k)?.p||[Infinity,Infinity])};svg.setPointerCapture(e.pointerId);e.preventDefault();});
  svg.addEventListener('pointermove',e=>{if(drag?.pointer===e.pointerId){const p=coord(e);if(p&&!drag.exterior)drag.k=move(drag.k,p);else if(p&&drag.exterior){const point=viewport.point(e);let marker=el('partitionDragPoint');if(!marker){marker=document.createElementNS('http://www.w3.org/2000/svg','circle');marker.id='partitionDragPoint';marker.setAttribute('fill','#d64c4c');marker.setAttribute('pointer-events','none');el('partitionEditOverlay').append(marker);}marker.setAttribute('cx',point.x);marker.setAttribute('cy',point.y);marker.setAttribute('r',6*symbolScale);}}});
  for(const type of ['pointerup','pointercancel','lostpointercapture'])svg.addEventListener(type,e=>{if(drag?.pointer===e.pointerId){const p=type==='pointerup'?coord(e):null;if(p&&drag.exterior&&!joinDivider(drag.k,p)){const candidate=snap(p),screenScale=Math.hypot(svg.getScreenCTM()?.a||0,svg.getScreenCTM()?.b||0);if(!candidate||candidate.d*screenScale>18||move(drag.k,p)===drag.k)houseError=I18n.language()==='en'?'This drop does not create a valid shared boundary. Try a connected divider or the outside edge.':'Punktet kan ikke sættes her uden at bryde de fælles grænser. Prøv en tilstødende skillelinje eller ydergrænsen.';}drag=null;paint();}});
  svg.addEventListener('click',e=>{const h=e.target.closest('[data-split-house]');if(h&&tool==='houses')toggleHouse(Number(h.dataset.splitHouse));});
  svg.addEventListener('keydown',e=>{const h=e.target.closest('[data-split-house]');if(h&&tool==='houses'&&['Enter',' '].includes(e.key)){e.preventDefault();const i=Number(h.dataset.splitHouse);toggleHouse(i);svg.querySelector('[data-split-house="'+i+'"]')?.focus();return;}if(houseBusy)return;const v=e.target.closest('[data-part-vertex]'),edge=e.target.closest('[data-part-edge]');if(edge&&['Enter',' '].includes(e.key)){e.preventDefault();const k=insert(Number(edge.dataset.partEdge));const i=handles.vertices.findIndex(v=>key(v.p)===k);svg.querySelector('[data-part-vertex="'+i+'"]')?.focus();return;}if(v&&['Delete','Backspace'].includes(e.key)){e.preventDefault();const node=handles.vertices[Number(v.dataset.partVertex)];if(node)remove(key(node.p));return;}if(v&&['Enter',' '].includes(e.key)){e.preventDefault();const node=handles.vertices[Number(v.dataset.partVertex)];if(node){selectedVertex=key(node.p);paint();}return;}const dir={ArrowLeft:[-1,0],ArrowRight:[1,0],ArrowUp:[0,1],ArrowDown:[0,-1]}[e.key];if(!v||!dir)return;e.preventDefault();const node=handles.vertices[Number(v.dataset.partVertex)];if(!node)return;snapshot();const n=e.shiftKey?10:2,k=move(key(node.p),frame.unproject(x(node.p)+dir[0]*n,y(node.p)-dir[1]*n));const i=handles.vertices.findIndex(v=>key(v.p)===k);svg.querySelector('[data-part-vertex="'+i+'"]')?.focus();});
  for(const button of form.querySelectorAll('[data-part-tool]'))button.addEventListener('click',()=>chooseTool(button.dataset.partTool));
  el('partitionApplyHouses').addEventListener('click',applyHouses);
  el('partitionCancelHouses').addEventListener('click',()=>chooseTool('move'));
  el('partitionEditUndo').addEventListener('click',()=>{if(history.length&&!houseDraft){const previous=history.pop();rings=previous.rings;keep.value=previous.keep;selectedVertex=null;paint();}});
  el('partitionEditReset').addEventListener('click',()=>{snapshot();rings=copy(start);houseDraft=null;houseError='';tool='move';selectedVertex=null;keep.value=String(original);paint();});
  keep.addEventListener('change',paint);form.elements.retained_number.addEventListener('input',paint);if(multi)for(const number of form.querySelectorAll('[name^=new_number_]'))number.addEventListener('input',paint);if(!multi)form.elements.number.addEventListener('input',paint);paint();
 },
 partitionEditPayload(entry){
  const payload={...entry.draft,edited_polygons:entry.rings,retained_number:entry.form.elements.retained_number.value};
  if(payload.mode==='multi_split'){const fields=new FormData(entry.form);payload.new_cards=payload.new_cards.map((r,i)=>({...r,number:fields.get('new_number_'+i),name:fields.get('new_name_'+i)}));}if(payload.mode==='split'&&entry.address_ids?.length)payload.address_ids=entry.address_ids;
  if(payload.mode==='split'){const fields=new FormData(entry.form);for(const key of ['number','name','internal_number','internal_name','area_id','kind','map_color'])payload[key]=fields.get(key);payload.planned=fields.has('planned');}
  return payload;
 },
 manualSplitForm(){
  const pending=this.restructure,context=this.restructureContext,result=this.splitPreviewResult;
  if(this.restructureBusy||pending?.mode!=='split'||!result||!context||page!==context.page||openDialog.generation!==context.generation||state.revision!==context.revision||!el('dialog').open)throw Error('Kontrollen er ikke længere gyldig. Åbn og kontrollér ændringen igen.');
  const source=card(pending.ids[0]),poly=source?.geo_polygon,rows=source?.geo_addresses||[];
  if(!poly?.length||!rows.length||rows.some(a=>!Number.isFinite(a.lng)||!Number.isFinite(a.lat)))throw Error('Tegn en grænse på det eksisterende kort før opdeling.');
  const scale=Math.max(.01,Math.cos(rows.reduce((s,a)=>s+a.lat,0)/rows.length*Math.PI/180)),west=Math.min(...poly.map(p=>p[0])),south=Math.min(...poly.map(p=>p[1])),width=(Math.max(...poly.map(p=>p[0]))-west)*scale,height=Math.max(...poly.map(p=>p[1]))-south,ratio=270/Math.max(width,height,1e-9);
  const x0=15+(270-width*ratio)/2,y0=15+(270-height*ratio)/2+height*ratio;
  const x=p=>x0+(p[0]-west)*scale*ratio,y=p=>y0-(p[1]-south)*ratio;
  const shape=points=>points.map(p=>x(p).toFixed(2)+','+y(p).toFixed(2)).join(' ');
  const path=shape(poly),selected=new Set(pending.address_ids),points=rows.map(a=>[a.lng,a.lat]);
  const avg=group=>[group.reduce((s,a)=>s+a.lng,0)/group.length,group.reduce((s,a)=>s+a.lat,0)/group.length],a=avg(rows.filter(a=>selected.has(a.id))),z=avg(rows.filter(a=>!selected.has(a.id)));
  const angle=pending.split_line?.angle??(Math.round(Math.atan2(z[1]-a[1],(z[0]-a[0])*scale)*180/Math.PI)+360)%360;
  const roads=(result.map_context||[]).map(r=>r.entity==='building'?`<polygon points="${shape(r.points)}" fill="#b9c3c4" fill-opacity=".4"/>`:`<polyline points="${shape(r.points)}" fill="none" stroke="${r.entity==='divider'?'#82b5d3':'#b4bdc4'}" stroke-width="2"/>`).join('');
  const dots=rows.map((r,i)=>`<circle data-manual-dot="${i}" cx="${x(points[i]).toFixed(2)}" cy="${y(points[i]).toFixed(2)}" r="3.5" stroke="currentColor" stroke-width=".7"><title>${esc(r.label||r.road+' '+r.number)}</title></circle>`).join('');
  const {expected,confirm,split_line,edited_polygons,...draft}=pending;
  openDialog(`<h2>${ui('Flyt skillelinjen på kortet')}</h2><p>${ui('Træk den stiplede linje eller brug skyderne. Adresser og besøg flyttes i forhåndsvisningen, ikke i databasen.')}</p><form data-work-form="manual-split" data-mode="split" data-source="${esc(source.id)}"><svg id="manualSplitMap" viewBox="0 0 300 300" width="100%" style="max-height:360px;display:block;touch-action:none;cursor:crosshair" role="img" aria-label="${esc(I18n.text('Flyt skillelinjen på kortet'))}"><defs><clipPath id="manualSplitClip"><polygon points="${path}"/></clipPath></defs>${roads}<polygon points="${path}" fill="#658ca7" fill-opacity=".16"/><polygon id="manualSplitFill" clip-path="url(#manualSplitClip)" fill="#d18b35" fill-opacity=".36"/><polygon points="${path}" fill="none" stroke="#658ca7" stroke-width="2"/><line id="manualSplitLine" stroke="#d18b35" stroke-width="3" stroke-dasharray="6 4" clip-path="url(#manualSplitClip)"/>${dots}</svg>${result.map_context?.length?`<p class="hint">${ui('Lokalt kortgrundlag · © OpenStreetMap-bidragsydere')}</p>`:''}<label for="manualSplitAngle">${ui('Vinkel på skillelinjen')}</label><input id="manualSplitAngle" name="angle" type="range" min="0" max="359" step="1" value="${angle}"><label for="manualSplitPosition">${ui('Placering af skillelinjen')}</label><input id="manualSplitPosition" name="position" type="range" min="0" max="1000" step="1" value="500"><p id="manualSplitCounts" role="status"></p><p id="manualSplitError" role="alert"></p>${formEnd('Vis ændringen først')}<button type="button" data-work="manual-split-back">${ui('Ret adressevalg og indstillinger')}</button></form>`,I18n.language());
  const form=el('dialog').querySelector('[data-work-form=manual-split]'),svg=el('manualSplitMap'),angleNode=el('manualSplitAngle'),position=el('manualSplitPosition');
  const projection=()=>{const t=Number(angleNode.value)*Math.PI/180,nx=Math.cos(t),ny=Math.sin(t),project=p=>p[0]*nx*scale+p[1]*ny,projections=poly.map(project),low=Math.min(...projections),high=Math.max(...projections);return {nx,ny,project,low,high};};
  const initial=projection();position.value=String(pending.split_line?.position??Math.max(0,Math.min(1000,Math.round(((initial.project(a)+initial.project(z))/2-initial.low)/(initial.high-initial.low)*1000))));
  const entry={form,draft,revision:state.revision,generation:openDialog.generation,page,valid:false,ids:[],line:null};
  this.manualSplit=entry;this.restructure=null;this.restructureContext=null;
  const paint=()=>{
   const {nx,ny,project,low,high}=projection(),cut=low+(high-low)*Number(position.value)/1000,offset=(cut-project([west,south]))*ratio,cx=x0+offset*nx,cy=y0-offset*ny,tx=ny,ty=nx,far=800;
   const line=el('manualSplitLine');for(const [k,v] of Object.entries({x1:cx-tx*far,y1:cy-ty*far,x2:cx+tx*far,y2:cy+ty*far}))line.setAttribute(k,v);
   el('manualSplitFill').setAttribute('points',[[cx-tx*far,cy-ty*far],[cx+tx*far,cy+ty*far],[cx+tx*far-nx*far,cy+ty*far+ny*far],[cx-tx*far-nx*far,cy-ty*far+ny*far]].map(p=>p.join(',')).join(' '));
   const houses=new Map(),coords=new Map(),ids=[];let count=0,total=0,invalid=false;
   rows.forEach((r,i)=>{const d=project(points[i])-cut,side=d<0,house=SplitSuggestions.houseKey(r),coord=r.lng+','+r.lat;total+=r.count;if(side){count+=r.count;ids.push(r.id);}if(Math.abs(d)<=1e-10||houses.has(house)&&houses.get(house)!==side||coords.has(coord)&&coords.get(coord)!==side)invalid=true;houses.set(house,side);coords.set(coord,side);svg.querySelector('[data-manual-dot="'+i+'"]').setAttribute('fill',side?'#d18b35':'#658ca7');});
   entry.ids=ids;entry.line={angle:Number(angleNode.value),position:Number(position.value)};entry.valid=!invalid&&ids.length>0&&ids.length<rows.length;
   el('manualSplitCounts').textContent=I18n.format('Valgt: {count} besøg · tilbage: {remaining}',{count,remaining:total-count});
   el('manualSplitError').textContent=entry.valid?'':I18n.text('Flyt linjen, så begge kort får adresser, og ingen huse deles.');
   form.querySelector('button.primary').disabled=!entry.valid;
  };
  const drag=e=>{const matrix=svg.getScreenCTM();if(!matrix)return;const p=svg.createSVGPoint();p.x=e.clientX;p.y=e.clientY;const q=p.matrixTransform(matrix.inverse()),{nx,ny,low,high,project}=projection(),cut=project([west,south])+((q.x-x0)*nx-(q.y-y0)*ny)/ratio;position.value=String(Math.max(0,Math.min(1000,Math.round((cut-low)/(high-low)*1000))));paint();};
  let pointer=null;svg.addEventListener('pointerdown',e=>{if(pointer!==null||e.button!==0)return;pointer=e.pointerId;svg.setPointerCapture(pointer);drag(e);});svg.addEventListener('pointermove',e=>{if(pointer===e.pointerId)drag(e);});for(const type of ['pointerup','pointercancel','lostpointercapture'])svg.addEventListener(type,e=>{if(pointer===e.pointerId)pointer=null;});
  angleNode.addEventListener('input',paint);position.addEventListener('input',paint);paint();
  // This form is a read-only planning request even when its initial sliders
  // have not changed. The submit handler must not treat it as a no-op save.
 },
 manualSplitEntry(form){
  const entry=this.manualSplit;
  if(!entry||entry.form!==form||entry.generation!==openDialog.generation||entry.revision!==state.revision||entry.page!==page||!el('dialog').open)throw Error('Kontrollen er ikke længere gyldig. Åbn og kontrollér ændringen igen.');
  return entry;
 },
 reviseSplit(){
  const pending=this.restructure,context=this.restructureContext;
  if(this.restructureBusy||pending?.mode!=='split'||!context||page!==context.page||openDialog.generation!==context.generation||state.revision!==context.revision||!el('dialog').open)throw Error('Kontrollen er ikke længere gyldig. Åbn og kontrollér ændringen igen.');
  this.restructureForm('split',pending.ids[0],pending);
 },
 remember(){
  this.memory[page]={query,area,status,selected,addressTab,addressPostcode,scroll:window.scrollY||0,
   ...(page==='Distrikter'?{territoryKind,territorySort,territoryFilterOpen}:{})};
 },
 restore(target){
  const m=this.memory[target]||{};query=m.query||'';area=m.area||'';status=m.status||'Alle';selected=m.selected||'';
  addressTab=m.addressTab||'Mangler på kort';addressPostcode=m.addressPostcode||'';this.scroll=m.scroll||0;
  if(target==='Distrikter'){
   territoryKind=m.territoryKind||'';territorySort=m.territorySort||'number';territoryFilterOpen=m.territoryFilterOpen===true;
  }
 },
 subtitle(p){return I18n.text(({Opstart:'Import af IB fra fil',Forside:'Status og udvikling i dette tjenesteår',Udlevering:state?.settings?.folder_enabled===false?'Udlever og aflever kort':'Udlever fra mappen · aflever til kassen',Distrikter:'Find, fremvis og administrer distriktskort',Opgaver:'Private opgaver og planlægning',Opfølgninger:'Kortkontrol, genprint og adresseændringer',Rapporter:'Perioder, korthistorik og KTM-besøg',Adresser:'Adresser, IB og kortgrænser',Kortoversigt:'Find distrikter geografisk',Indstillinger:'Menighed, områder, import, backup og deling'})[p]||'');},
 title(pageName){if(state?.profile?.desk_only&&pageName==='Udlevering')return I18n.text('Ind/udlevering');return I18n.text(({Opstart:'Lokal IB-import',Forside:'Forside',Udlevering:'Daglig brug',Distrikter:'Distriktskort',Opgaver:'Opgaver',Rapporter:'Rapporter og historik',Adresser:'Kort og adresser'})[pageName]||pageName);},
 periodBounds(mode=this.reportPeriod){if(mode==='calendar'){const value=this.calendarYear??Number(state.today.slice(0,4));return [value+'-01-01',[value+'-12-31',state.today].sort()[0]];}if(mode!=='rolling')return yearBounds();const end=state.today,back=new Date(end+'T12:00:00Z'),month=back.getUTCMonth();back.setUTCFullYear(back.getUTCFullYear()-1);if(back.getUTCMonth()!==month)back.setUTCDate(0);return [back.toISOString().slice(0,10),end];},
 chart(start,end){const events=this.reportEvents(start,end),first=new Date(start+'T12:00:00Z'),last=new Date(end+'T12:00:00Z'),months=[];let d=new Date(Date.UTC(first.getUTCFullYear(),first.getUTCMonth(),1,12));while(d<=last){const key=d.toISOString().slice(0,7);months.push({key,label:d.toLocaleDateString('da-DK',{month:'short',year:'2-digit',timeZone:'UTC'}),count:events.filter(e=>e.date.startsWith(key)).length});d.setUTCMonth(d.getUTCMonth()+1);}const max=Math.max(1,...months.map(m=>m.count)),step=660/Math.max(1,months.length);return `<div class="reportchart"><h3>Gennemgange pr. måned</h3><svg viewBox="0 0 760 270" role="img" aria-label="Gennemgange pr. måned"><line x1="45" y1="210" x2="720" y2="210" stroke="#c9d7e1"/>${months.map((m,i)=>{const bar=Math.min(36,step*.6),x=55+i*step+(step-bar)/2,h=m.count/max*145;return `<rect x="${x}" y="${210-h}" width="${bar}" height="${Math.max(1,h)}" rx="5" fill="#628db3"/><text x="${x+bar/2}" y="${201-h}" text-anchor="middle" font-size="12" fill="#54718a">${m.count}</text><text x="${x+bar/2}" y="235" text-anchor="middle" font-size="10" fill="#71889a">${m.label}</text>`;}).join('')}${this.visitMarkers(months,step,55,true,start,end)}</svg>${this.visitDates(months,true,start,end)}</div>`;},
 reportTitle(mode,localized=false){const t=key=>localized?ui(key):key;return mode==='calendar'?t('Kalenderår')+' '+(this.calendarYear??state.today.slice(0,4)):mode==='rolling'?t('Seneste 12 måneder'):t('Tjenesteår')+' '+yearLabel(year);},
 printPeriodPicker(){return `<label for="reportPrintPeriod">${ui('Udskriv periode')}</label><select id="reportPrintPeriod">${[['rolling','Seneste 12 måneder'],['service','Tjenesteår'],['calendar','Kalenderår'],['all','Alle tre perioder']].map(([mode,label])=>`<option value="${mode}" ${this.reportPeriod===mode?'selected':''}>${ui(label)}</option>`).join('')}</select>`;},
 reportDay(day,today=state.today){
  if(typeof day!=='string'||!/^\d{4}-\d{2}-\d{2}$/.test(day)||day.startsWith('0000-'))return false;
  const parsed=new Date(day+'T00:00:00Z');
  return Number.isFinite(parsed.getTime())&&parsed.toISOString().slice(0,10)===day&&day<=today;
 },
 plannedReportIds(){return new Set([...state.cards,...(state.archived_cards||[])].filter(c=>c.planned).map(c=>c.id));},
 reportEvents(start,end,{includePlanned=false}={}){
  const planned=includePlanned?new Set():this.plannedReportIds();
  return state.completions.filter(e=>!planned.has(e.card_id)&&this.reportDay(e.date)&&e.date>=start&&e.date<=end);
 },
 completionCoverage(cards,start,end){
  const ids=new Set(cards.map(c=>c.id)),done=new Set(),lastCompleted=new Map();
  // A dated historical completion can be entered after a more recent one.
  // Preserve both dates; the latest known date alone cannot establish period coverage.
  const record=(id,day)=>{
   if(!ids.has(id)||!this.reportDay(day))return;
   if(day>=start&&day<=end)done.add(id);
   if(day>(lastCompleted.get(id)||''))lastCompleted.set(id,day);
  };
  for(const c of cards)record(c.id,c.last_completed);
  for(const e of state.completions){record(e.card_id,e.date);record(e.card_id,e.previous_completed);}
  return {ids,done,lastCompleted};
 },
 reportInventory(start,end,cards=state.cards){
  cards=cards.filter(c=>!c.planned);
  const {ids,done,lastCompleted}=this.completionCoverage(cards,start,end);
  const events=this.reportEvents(start,end),assigned=new Set(state.loans.filter(l=>!l.returned&&ids.has(l.card_id)).map(l=>l.card_id));
  return {total:ids.size,events:events.length,covered:done.size,missing:ids.size-done.size,assigned:assigned.size,home:ids.size-assigned.size,missingAssigned:[...assigned].filter(id=>!done.has(id)).length,missingHome:[...ids].filter(id=>!done.has(id)&&!assigned.has(id)).length,missingCards:cards.filter(c=>!done.has(c.id)),lastCompleted,completedIds:done};
 },
 reportRings(summary,localized=false){return KtmReportUI.ring(summary,localized);},
 reportMetrics(mode,localized=false){return KtmReportUI.metrics(mode,localized);},
 reportExplanation(localized=false){return (localized?ui:key=>key)('Hver registreret gennemgang tæller, også gentagelser og historik på arkiverede kort. Dækningen omfatter kun aktuelle distriktskort, der er registreret gennemgået i den valgte periode. Manglende registrering betyder ikke nødvendigvis, at kortet aldrig er gennemgået.');},
 reportSummary(mode,includeMap=true,localized=false){const t=key=>localized?ui(key):key,[a,b]=this.periodBounds(mode);return `<section class="report"><div class="eyebrow">${state.settings.congregation?esc(state.settings.congregation):t('DISTRIKT')}</div><h1>${this.reportTitle(mode,localized)}</h1><small>${fmt(a)} – ${fmt(b)} · ${t('Rapport udarbejdet den')} ${fmt(state.today)}</small>${this.reportMetrics(mode,localized)}${KtmReportUI.missing(mode,localized)}<p class="hint">${this.reportExplanation(localized)}</p>${localized?this.reportChart(a,b):this.chart(a,b)}${includeMap?'<h3>'+t('Gennemgåede distrikter')+'</h3>'+ReportMap.html(localized):''}</section>`;},
 boundaryReport(print=false){return KtmReportUI.totals(print);},
 reportOverview(localized=false){if(state.report_summary&&typeof ProfilesUI!=='undefined')return ProfilesUI.summaryHTML(state.report_summary,true);const t=key=>localized?ui(key):key,periods=['calendar','service','rolling'].map(mode=>{const [start,end]=this.periodBounds(mode);return `<article class="reportPeriod" data-report-period="${mode}"><h2>${this.reportTitle(mode,localized)}</h2><p class="periodDates">${fmt(start)} – ${fmt(end)}</p>${this.reportMetrics(mode,localized)}</article>`;}).join('');return `<section class="report reportOverview"><div class="eyebrow">${state.settings.congregation?esc(state.settings.congregation):t('DISTRIKT')}</div><h1>${t('Samlet rapportoversigt')}</h1><p>${t('Rapport udarbejdet den')} ${fmt(state.today)}</p><div class="reportComparison">${periods}</div><p class="hint">${this.reportExplanation(localized)}</p></section>`;},
 reports(){
  const raw=!state.profile||ProfilesUI.has('cards.view','history.view','loans.view','publishers.view');
  const choices=[['Rapport','Print rapport']];
  if(raw)choices.push(['Historik','Gennemgange & historik']);
  if(!state.profile||ProfilesUI.has('history.view'))choices.push(['Besøg','KTM-besøg']);
  if(!choices.some(([key])=>key===reportTab))reportTab='Rapport';
  const tabs=`<div class="tabs">${choices.map(([key,label])=>`<button data-work="report-tab" data-value="${key}" class="${reportTab===key?'active':''}" aria-pressed="${reportTab===key}">${ui(label)}</button>`).join('')}</div>`;
  if(reportTab==='Historik')return tabs+this.history()+this.visitList();
  if(reportTab==='Besøg')return tabs+this.visitList();
  if(raw)return tabs+this.detailedReports();
  return tabs+`<div class="toolbar">${this.printPeriodPicker()}<button data-profile="print-summary">${ui('Print rapportoversigt / PDF')}</button></div>`+this.boundaryReport()+ProfilesUI.summaryHTML(state.report_summary,true,this.reportPeriod);
 },
 detailedReports(){const planned=this.plannedReportIds(),calendarYears=[...new Set([Number(state.today.slice(0,4)),this.calendarYear??Number(state.today.slice(0,4)),...state.completions.filter(e=>!planned.has(e.card_id)).flatMap(e=>[e.date,e.previous_completed]).concat(state.cards.filter(c=>!c.planned).map(c=>c.last_completed)).filter(d=>this.reportDay(d)).map(d=>Number(d.slice(0,4)))])].sort((a,b)=>b-a);return `<div class="toolbar">${(this.reportPeriod==='calendar'||this.reportPeriod==='all')?`<label>${ui('Kalenderår')} <select id="calendarYear">${calendarYears.map(y=>`<option value="${y}" ${y===(this.calendarYear??Number(state.today.slice(0,4)))?'selected':''}>${y}</option>`).join('')}</select></label>`:''}${this.printPeriodPicker()}<label class="check"><input id="reportMapNumbers" type="checkbox" ${this.reportShowNumbers?'checked':''}>${ui('Vis distriktsnumre på rapportkortet')}</label><label class="check"><input id="reportMapAreas" type="checkbox" ${this.reportShowAreas?'checked':''}>${ui('Vis områdenavne på rapportkortet')}</label><button data-work="report-view">${ui('Vis rapport')}</button><button class="primary" data-action="print-report">${ui('Print samlet rapport / PDF')}</button><button data-action="s13">${ui(this.reportPeriod==='service'&&(typeof PrintPreview==='undefined'||!PrintPreview.standalone())?'Hent original udfyldt S-13':'Print S-13-formular for perioden / PDF')}</button></div>`+(this.reportPreview?this.boundaryReport()+this.reportSummary(this.reportPeriod==='all'?'service':this.reportPeriod,false,true)+(!this.reportWithoutMap&&(typeof ProfilesUI==='undefined'||ProfilesUI.has('cards.view','geo.view'))?this.reportMapPage(this.reportPeriod==='all'?'service':this.reportPeriod,true):'')+s13Appendix(this.reportPeriod==='all'?'service':this.reportPeriod):'');},
 reportMapPage(mode,localized=false){const t=key=>localized?ui(key):key,[start,end]=this.periodBounds(mode);return `<section class="report reportScreenMap"><h2>${t('Gennemgåede distrikter')} · ${this.reportTitle(mode,localized)}</h2><p>${fmt(start)} – ${fmt(end)}</p>${ReportMap.html(localized)}</section>`;},
 visitList(){
  if(state.profile&&!ProfilesUI.has('history.view'))return '';
  const canEdit=!state.profile||ProfilesUI.canAction('visit.save'),canDelete=!state.profile||ProfilesUI.canAction('delete',{module:'visits'});
  const rows=(state.visits||[]).slice().sort((a,b)=>Number(this.visitIsUpcoming(b))-Number(this.visitIsUpcoming(a))||(this.visitIsUpcoming(a)?cmp(a.date,b.date):cmp(b.date,a.date)));
  return `<section class="panel"><div class="between"><h2>${ui('KTM-besøg')}</h2>${canEdit?`<button class="primary" data-action="visit">${ui('Tilføj besøg')}</button>`:''}</div>${rows.map(v=>`<div class="line"><span><b>${fmt(v.date)}</b><br><small>${ui(this.visitLabel(v))}${v.note?' · '+esc(v.note):''}</small></span><div>${canEdit?`<button data-action="visit" data-id="${esc(v.id)}">${ui('Rediger')}</button>`:''}${canDelete?` <button class="danger" data-action="delete" data-module="visits" data-id="${esc(v.id)}">${ui('Slet')}</button>`:''}</div></div>`).join('')||empty(ui('Ingen besøg registreret.'))}</section>`;
 },
 chartVisits(months,start='',end='9999-12-31'){
  const keys=new Set(months.map(m=>m.key));
  return (state.visits||[]).filter(v=>typeof v.date==='string'&&v.date>=start&&v.date<=end&&keys.has(v.date.slice(0,7))).slice().sort((a,b)=>cmp(a.date,b.date));
 },
 visitIsUpcoming(v){return v.date>state.today||v.date===state.today&&!!v.scheduled;},
 visitLabel(v){return this.visitIsUpcoming(v)?'Planlagt KTM-besøg':'Tidligere KTM-besøg';},
 visitMarkers(months,step,left=55,print=false,start,end,right=642,showDate=false,baseline=211){
  const visits=this.chartVisits(months,start,end),past=visits.filter(v=>!this.visitIsUpcoming(v)),last=past.at(-1),previous=past.at(-2),next=visits.find(v=>this.visitIsUpcoming(v));
  const tx=key=>esc(print?key:I18n.text(key));
  const markerX=(v,d)=>left+(months.findIndex(m=>m.key===v.date.slice(0,7))+(d.getUTCDate()-.5)/new Date(Date.UTC(d.getUTCFullYear(),d.getUTCMonth()+1,0)).getUTCDate())*step;
  const labels=[null,null,null];
  return visits.map(v=>{
   const d=new Date(v.date+'T12:00:00Z');
   if(!Number.isFinite(d.getTime()))return '';
   const x=markerX(v,d),future=this.visitIsUpcoming(v),color=future?'#42a89c':v===last?'#c69a25':'#d1a534';
   const label=tx(v===last?'Sidste KTM besøg':v===next?'Næste KTM-besøg':future?'Planlagt KTM-besøg':v===previous?'Forrige KTM-besøg':'Tidligere KTM-besøg');
   const textX=Math.min(right,Math.max(showDate?88:112,x)),free=labels.findIndex(previous=>previous===null||textX-previous>(showDate?170:130)),row=free===-1?labels.length-1:free;
   if(free!==-1)labels[free]=textX;
   return `<g data-ktm-marker="${future?'scheduled':'previous'}"><title>${label} · ${fmt(v.date)}</title><line x1="${x}" y1="51" x2="${x}" y2="${baseline}" stroke="${color}" stroke-width="2" ${future?'stroke-dasharray="5 4"':''}/><path d="M${x-4} 53L${x} 46L${x+4} 53" fill="none" stroke="${color}" stroke-width="2"/>${free!==-1||v===last||v===next?`<text x="${textX}" y="${13+row*13}" text-anchor="middle" fill="currentColor" font-size="10">${label}${showDate?' · '+fmt(v.date):''}</text>`:''}</g>`;
  }).join('');
 },
 visitDates(months,print=false,start,end){
  const next=(state.visits||[]).filter(v=>this.visitIsUpcoming(v)).slice().sort((a,b)=>cmp(a.date,b.date))[0];
  const visits=this.chartVisits(months,start,end);
  if(print)return visits.length?`<p>KTM-besøg i perioden</p><ul>${visits.map(v=>`<li>${fmt(v.date)} · ${esc(this.visitLabel(v))}</li>`).join('')}</ul>`:'';
  return (next?`<p class="hint" data-ktm-next><b>${ui('Næste KTM-besøg')}</b> · ${fmt(next.date)}</p>`:'')+(visits.length?`<details class="chartData"><summary>${ui('KTM-besøg i perioden')}</summary><ul>${visits.map(v=>`<li>${fmt(v.date)} · ${ui(this.visitLabel(v))}</li>`).join('')}</ul></details>`:'');
 },
 reportChart(start,end){
  const events=this.reportEvents(start,end),first=new Date(start+'T12:00:00Z'),last=new Date(end+'T12:00:00Z'),months=[],names=['jan','feb','mar','apr','maj','jun','jul','aug','sep','okt','nov','dec'];
  for(let date=new Date(Date.UTC(first.getUTCFullYear(),first.getUTCMonth(),1,12));date<=last;date.setUTCMonth(date.getUTCMonth()+1)){
   const key=date.toISOString().slice(0,7);months.push({key,label:names[date.getUTCMonth()]+' {year}',year:String(date.getUTCFullYear()).slice(-2),count:events.filter(e=>e.date.startsWith(key)).length});
  }
  const max=Math.max(1,...months.map(m=>m.count)),step=660/Math.max(1,months.length);
  const attrs=(key,params)=>`data-ui="${esc(key)}" data-ui-params="${esc(JSON.stringify(params))}" lang="${I18n.language()}"`;
  return `<div class="reportchart"><h3>${ui('Gennemgange pr. måned')}</h3><svg viewBox="0 0 760 270" role="img" ${I18n.attribute('aria','Gennemgange pr. måned. Tallene findes også i tabellen nedenfor.')}><line x1="45" y1="210" x2="720" y2="210" stroke="#c9d7e1"/>${months.map((m,i)=>{const bar=Math.min(36,step*.6),x=55+i*step+(step-bar)/2,h=m.count/max*145;return `<rect x="${x}" y="${210-h}" width="${bar}" height="${Math.max(1,h)}" rx="5" fill="#628db3"/><text x="${x+bar/2}" y="${201-h}" text-anchor="middle" font-size="12" fill="#54718a">${m.count}</text><text x="${x+bar/2}" y="235" text-anchor="middle" font-size="10" fill="#71889a" ${attrs(m.label,{year:m.year})}>${esc(I18n.format(m.label,{year:m.year}))}</text>`;}).join('')}${this.visitMarkers(months,step,55,false,start,end)}</svg>${this.visitDates(months,false,start,end)}${!events.length?`<p class="hint">${ui('Ingen gennemgange registreret i denne periode endnu.')}</p>`:''}<details class="chartData"><summary>${ui('Vis månedstallene som tabel')}</summary><p class="hint">${ui('? betyder ingen registreringer i sammenligningsperioden. Historik kan mangle; det er ikke en bekræftelse af nul gennemgange. Alle tal er gemte registreringer, også for arkiverede kort.')}</p><div class="tablewrap"><table><thead><tr><th>${ui('Måned')}</th><th>${ui('Gennemgange')}</th></tr></thead><tbody>${months.map(m=>`<tr><td>${ui(m.label,{year:m.year})}</td><td>${m.count}</td></tr>`).join('')}</tbody></table></div></details></div>`;
 },
 stats(start,end){
  const events=this.reportEvents(start,end,{includePlanned:true});
  const {done}=this.completionCoverage(state.cards,start,end);
  const cardsById=new Map([...(state.archived_cards||[]),...state.cards].map(c=>[c.id,c]));
  const ibByCard=this.visitEstimateIB();
  const estimates=events.map(e=>this.visitEstimate(cardsById.get(e.card_id),e,ibByCard.get(e.card_id)||0));
  return {events,done,unknownVisits:estimates.filter(value=>value===null).length,
   visits:estimates.reduce((sum,value)=>sum+(value??0),0)};
 },

 monthlyComparison(start,end,today=state.today){
  const names=['jan','feb','mar','apr','maj','jun','jul','aug','sep','okt','nov','dec'],months=[],iso=d=>d.toISOString().slice(0,10);
  const previousDay=stamp=>{const d=new Date(stamp+'T12:00:00Z'),y=d.getUTCFullYear()-1,m=d.getUTCMonth(),day=Math.min(d.getUTCDate(),new Date(Date.UTC(y,m+1,0,12)).getUTCDate());return iso(new Date(Date.UTC(y,m,day,12)));};
  const counts=new Map();
  for(const entry of state.completions)if(this.reportDay(entry.date,today))counts.set(entry.date,(counts.get(entry.date)||0)+1);
  const count=(from,to)=>{let n=0;for(const [day,total] of counts)if(day>=from&&day<=to)n+=total;return n;};
  const first=new Date(start+'T12:00:00Z');first.setUTCDate(1);
  for(let d=first;iso(d)<=end;d.setUTCMonth(d.getUTCMonth()+1)){
   const y=d.getUTCFullYear(),m=d.getUTCMonth(),key=iso(d).slice(0,7),last=iso(new Date(Date.UTC(y,m+1,0,12))),from=key+'-01'>start?key+'-01':start;
   const fullTo=[end,last].sort()[0],to=[fullTo,today].sort()[0],future=from>to;
   // An unstarted current month still has a full, independently known previous-year month.
   const previousFrom=previousDay(from),previousTo=key===today.slice(0,7)&&!future?previousDay(to):
    fullTo===last?iso(new Date(Date.UTC(y-1,m+1,0,12))):previousDay(fullTo);
   const previous=count(previousFrom,previousTo);
   months.push({key,label:names[m]+' {year}',year:String(y).slice(-2),from,to,previousFrom,previousTo,future,count:future?null:count(from,to),previousCount:previous||null});
  }
  return months;
 },
 dashboardChartPeriod(today=state.today,mode=state.settings?.dashboard_chart_period){
  const calendar=mode==='calendar',year=calendar?Number(today.slice(0,4)):serviceYear(today);
  return calendar?{start:`${year}-01-01`,end:`${year}-12-31`,mode:'calendar'}:{start:`${year-1}-09-01`,end:`${year}-08-31`,mode:'service'};
 },
 dashboardChart(start,end,mode='service'){
  const calendar=mode==='calendar',year=Number(start.slice(0,4)),labelPeriod=calendar?`${year} / ${year-1}`:`${yearLabel(serviceYear(start))} / ${yearLabel(serviceYear(start)-1)}`;
  const currentLabel=calendar?'Dette kalenderår':'Dette tjenesteår';
  const months=this.monthlyComparison(start,end),max=Math.max(1,...months.flatMap(m=>[m.count||0,m.previousCount||0])),step=660/Math.max(1,months.length);
  const label=(key,params)=>`data-ui="${esc(key)}" data-ui-params="${esc(JSON.stringify(params))}" lang="${I18n.language()}"`;
  const value=(m,previous)=>!previous&&m.future?ui('Ikke begyndt'):previous&&m.previousCount===null?ui('Ingen registreringer'):ui('{count} registreret',{count:previous?m.previousCount:m.count});
  const range=(from,to)=>`${fmt(from)}–${fmt(to)}`;
  return `<div class="reportchart monthlyComparison"><div class="between"><div><span class="eyebrow">${ui('UDVIKLING')}</span><h3>${ui('Gennemgange pr. måned')}</h3></div><div class="actions"><span class="trendPeriod">${esc(labelPeriod)}</span><button type="button" data-work="history-trend">${ui('Vis flere års historik')}</button></div></div><p class="comparisonLegend"><span><i class="comparisonCurrent" aria-hidden="true"></i>${ui(currentLabel)}</span><span><i class="comparisonPrevious" aria-hidden="true"></i>${ui('Samme måned sidste år')}</span></p><svg viewBox="0 0 760 270" role="img" ${I18n.attribute('aria','Månedlige gennemgange sammenlignet med sidste år. Datoer og tal findes i tabellen.')}><line x1="45" y1="210" x2="720" y2="210" stroke="#405364"/>${months.map((m,i)=>{const bar=Math.min(19,step*.3),center=55+(i+.5)*step;return [m.count,m.previousCount].map((n,j)=>{const x=center+(j?2:-bar-2),h=(n||0)/max*140,missing=n===null;return `${!missing?`<rect data-comparison="${j?'previous':'current'}" data-month="${m.key}" data-count="${n}" x="${x}" y="${210-h}" width="${bar}" height="${h}" rx="3" fill="${j?'#e1ab71':'#7cb8e4'}"/>`:''}<text x="${x+bar/2}" y="${missing?201:201-h}" text-anchor="middle" font-size="10" fill="${j?'#e1ab71':'#b6cbdd'}">${missing?(!j&&m.future?'–':'?'):n}</text>`;}).join('')+`<text x="${center}" y="235" text-anchor="middle" font-size="10" fill="#9cafbf" ${label(m.label,{year:m.year})}>${esc(I18n.format(m.label,{year:m.year}))}</text>`;}).join('')}${this.visitMarkers(months,step,55,false,start,end)}</svg>${this.visitDates(months,false,start,end)}${!months.some(m=>m.count||m.previousCount)?`<p class="hint chartEmpty">${ui('Ingen gennemgange registreret i denne periode endnu.')}</p>`:''}<details class="chartData"><summary>${ui('Vis månedstallene som tabel')}</summary><p class="hint">${ui('? betyder ingen registreringer i sammenligningsperioden. Historik kan mangle; det er ikke en bekræftelse af nul gennemgange. Alle tal er gemte registreringer, også for arkiverede kort.')}</p><div class="tablewrap"><table><thead><tr><th>${ui('Måned')}</th><th>${ui(currentLabel)}</th><th>${ui('Samme måned sidste år')}</th></tr></thead><tbody>${months.map(m=>`<tr data-comparison-row="${m.key}"><td><span ${label(m.label,{year:m.year})}>${esc(I18n.format(m.label,{year:m.year}))}</span></td><td>${value(m,false)}${!m.future?`<small>${range(m.from,m.to)}</small>`:''}</td><td>${value(m,true)}<small>${range(m.previousFrom,m.previousTo)}</small></td></tr>`).join('')}</tbody></table></div></details></div>`;
 },
 historyTrendMonths(years){
  const current=new Date(state.today+'T12:00:00Z');
  const first=new Date(Date.UTC(current.getUTCFullYear(),current.getUTCMonth()-years*12+1,1));
  const next=(state.visits||[]).filter(v=>this.visitIsUpcoming(v)&&this.reportDay(v.date,'9999-12-31')).sort((a,b)=>cmp(a.date,b.date))[0];
  const last=new Date((next?.date||state.today)+'T12:00:00Z');
  const start=first.toISOString().slice(0,10),end=next?.date||state.today,counts=new Map(),returns=new Map();
  for(const entry of state.completions||[]){
   if(!this.reportDay(entry.date))continue;
   const key=entry.date.slice(0,7);
   counts.set(key,(counts.get(key)||0)+1);
  }
  for(const loan of state.loans||[]){
   if(!this.reportDay(loan.returned)||!this.reportDay(loan.assigned)||loan.returned<loan.assigned)continue;
   const key=loan.returned.slice(0,7),month=returns.get(key)||{days:0,count:0};
   month.days+=dayDiff(loan.returned,loan.assigned);month.count++;returns.set(key,month);
  }
  const names=['jan','feb','mar','apr','maj','jun','jul','aug','sep','okt','nov','dec'];
  const length=(last.getUTCFullYear()-first.getUTCFullYear())*12+last.getUTCMonth()-first.getUTCMonth()+1;
  const months=Array.from({length},(_,index)=>{
   const date=new Date(Date.UTC(first.getUTCFullYear(),first.getUTCMonth()+index,1)),key=date.toISOString().slice(0,7);
   const future=key>state.today.slice(0,7),previousKey=(date.getUTCFullYear()-1)+key.slice(4),previous=counts.get(previousKey);
   const count=future?null:counts.get(key)||0,loans=returns.get(key);
   const comparison=future||key===state.today.slice(0,7)||previous===undefined?'unknown':count>previous?'above':count<previous?'below':'same';
   return {key,label:names[date.getUTCMonth()]+' {year}',year:key.slice(2,4),count,comparison,average:loans?Math.round(loans.days/loans.count):null};
  });
  return {months,start,end};
 },
 openHistoryTrend(){
  const comparisons={above:'Flere end samme måned sidste år',below:'Færre end samme måned sidste år',same:'Samme antal som sidste år',unknown:'Ingen sammenligning'};
  const controls=`<div class="historyTrendControls toolbar"><label>${ui('Historikperiode')} <select id="historyTrendYears">${[3,5,10].map(years=>`<option value="${years}">${ui('{count} år',{count:years})}</option>`).join('')}</select></label>
   <div class="actions"><button type="button" data-trend-move="older">${ui('Ældre måneder')}</button><button type="button" data-trend-move="newer">${ui('Nyere måneder')}</button></div>
   <div class="actions"><button type="button" data-trend-zoom="out" ${I18n.attribute('aria','Zoom ud')}>−</button><button type="button" data-trend-zoom="in" ${I18n.attribute('aria','Zoom ind')}>+</button></div></div>`;
  openDialog(`<section class="historyTrend"><h2>${ui('Gennemgange over flere år')}</h2>${controls}
   <p class="historyTrendLegend">${Object.entries(comparisons).map(([comparison,label])=>`<span data-comparison="${comparison}"><i aria-hidden="true"></i>${ui(label)}</span>`).join('')}</p>
   <div id="historyTrendScroll" tabindex="0" role="region" ${I18n.attribute('aria','Rul gennem historikken')}></div>
   <div id="historyTrendDetails" role="status">${ui('Vælg en måned i grafen for at se detaljer.')}</div>
   <p class="hint">${ui('Diagrammet viser gemte gennemgange. Ældre historik kan mangle.')}</p><div id="historyTrendData"></div></section>`,I18n.language());
  const years=el('historyTrendYears'),scroll=el('historyTrendScroll'),data=el('historyTrendData');
  const details=el('historyTrendDetails');
  const dialog=scroll.closest('.historyTrend'),zoomIn=dialog.querySelector('[data-trend-zoom="in"]'),zoomOut=dialog.querySelector('[data-trend-zoom="out"]');
  const older=dialog.querySelector('[data-trend-move="older"]'),newer=dialog.querySelector('[data-trend-move="newer"]');
  const steps=[36,56,86];
  const info=m=>m.average===null?I18n.text('Ingen data'):m.average===1?I18n.text('1 dag'):I18n.format('{count} dage',{count:m.average});
  const monthLabel=m=>I18n.format(m.label,{year:m.year});
  const countText=m=>m.count??'–';
  let zoom=1,span,selected='',keyboardMonth='';
  const paintDetails=()=>{
   const month=span.months.find(m=>m.key===selected);
   details.innerHTML=month?`<strong>${esc(monthLabel(month))}</strong><dl><div><dt>${ui('Gennemgange')}</dt><dd>${countText(month)}</dd></div><div><dt>${ui('Gennemsnitlig udlånstid')}</dt><dd>${esc(info(month))}</dd></div><div><dt>${ui('Sammenligning med sidste år')}</dt><dd>${ui(comparisons[month.comparison])}</dd></div></dl>`:ui('Vælg en måned i grafen for at se detaljer.');
  };
  const activateMonth=node=>{
   const previous=scroll.querySelector('[aria-pressed="true"]');
   previous?.setAttribute('aria-pressed','false');
   const key=node.dataset.trendMonth;
   selected=selected===key?'':key;
   node.setAttribute('aria-pressed',String(!!selected));
   paintDetails();
  };
  const controlsState=()=>{
   older.disabled=scroll.scrollLeft<=1;
   newer.disabled=scroll.scrollLeft+scroll.clientWidth>=scroll.scrollWidth-1;
   zoomIn.disabled=zoom===steps.length-1;
   zoomOut.disabled=zoom===0;
  };
  const paint=zoomOnly=>{
   if(!zoomOnly)span=this.historyTrendMonths(Number(years.value));
   const step=steps[zoom],{months,start,end}=span,left=18,width=months.length*step+left*2;
   if(!months.some(m=>m.key===selected))selected='';
   if(!zoomOnly||!months.some(m=>m.key===keyboardMonth))keyboardMonth=months.at(-1)?.key||'';
   const max=Math.max(1,...months.map(m=>m.count||0)),baseline=328;
   scroll.innerHTML=`<svg width="${width}" height="370" viewBox="0 0 ${width} 370" role="group" ${I18n.attribute('aria','Gennemgange pr. måned. Tallene findes også i tabellen nedenfor.')}><line x1="${left}" y1="${baseline}" x2="${width-left}" y2="${baseline}" stroke="currentColor" opacity=".4"/>
    ${months.map((m,i)=>{
     const center=left+(i+.5)*step,h=(m.count||0)/max*253,bar=Math.min(35,step*.55);
     return `<g data-trend-month="${m.key}" data-comparison="${m.comparison}" role="button" aria-label="${esc(monthLabel(m))}" aria-controls="historyTrendDetails" aria-pressed="${m.key===selected}" tabindex="${m.key===keyboardMonth?'0':'-1'}">
      <rect class="historyTrendHit" x="${center-step/2+1}" y="59" width="${step-2}" height="297" rx="3" fill="transparent"/>
      ${m.count===null?'':`<rect class="historyTrendBar" x="${center-bar/2}" y="${baseline-h}" width="${bar}" height="${h}" rx="3"/>`}
      <text x="${center}" y="${baseline-8-h}" class="historyTrendCount">${countText(m)}</text>
      <text x="${center}" y="350" class="historyTrendMonth">${esc(monthLabel(m))}</text></g>`;
    }).join('')}${this.visitMarkers(months,step,left,false,start,end,width-left-70,true,baseline+1)}</svg>`;
   if(!zoomOnly){
    paintDetails();
    data.innerHTML=this.visitDates(months,false,start,end)+`<details class="chartData"><summary>${ui('Vis månedstallene som tabel')}</summary><div class="tablewrap"><table><thead><tr><th>${ui('Måned')}</th><th>${ui('Gennemgange')}</th><th>${ui('Gennemsnitlig udlånstid')}</th><th>${ui('Sammenligning med sidste år')}</th></tr></thead><tbody>${months.map(m=>`<tr><td>${esc(monthLabel(m))}</td><td>${countText(m)}</td><td>${esc(info(m))}</td><td>${ui(comparisons[m.comparison])}</td></tr>`).join('')}</tbody></table></div></details>`;
   }
  };
  scroll.addEventListener('focusin',event=>{
   const node=event.target.closest('[data-trend-month]');
   if(!node)return;
   scroll.querySelector('[data-trend-month][tabindex="0"]')?.setAttribute('tabindex','-1');
   node.setAttribute('tabindex','0');keyboardMonth=node.dataset.trendMonth;
  });
  scroll.addEventListener('click',event=>{
   const node=event.target.closest('[data-trend-month]');
   if(node)activateMonth(node);
  });
  scroll.addEventListener('keydown',event=>{
   const node=event.target.closest('[data-trend-month]');
   if(!node)return;
   if(event.key==='Enter'||event.key===' '){event.preventDefault();activateMonth(node);return;}
   if(event.key==='ArrowLeft'||event.key==='ArrowRight'){
    event.preventDefault();
    const neighbor=event.key==='ArrowLeft'?node.previousElementSibling:node.nextElementSibling;
    if(neighbor?.hasAttribute('data-trend-month'))neighbor.focus();
   }
  });
  const latest=()=>{scroll.scrollLeft=scroll.scrollWidth;controlsState();};
  const move=direction=>{scroll.scrollLeft+=direction*Math.max(steps[zoom],scroll.clientWidth-steps[zoom]);controlsState();};
  const scale=direction=>{
   const center=(scroll.scrollLeft+scroll.clientWidth/2-18)/steps[zoom],atEnd=newer.disabled;
   zoom+=direction;paint(true);
   if(atEnd)latest();else{scroll.scrollLeft=18+center*steps[zoom]-scroll.clientWidth/2;controlsState();}
  };
  years.addEventListener('change',()=>{paint(false);latest();});
  zoomOut.addEventListener('click',()=>scale(-1));zoomIn.addEventListener('click',()=>scale(1));
  older.addEventListener('click',()=>move(-1));newer.addEventListener('click',()=>move(1));
  scroll.addEventListener('scroll',controlsState,{passive:true});
  if(typeof ResizeObserver==='function'){
   const observer=new ResizeObserver(()=>{if(scroll.isConnected)controlsState();else observer.disconnect();});
   observer.observe(scroll);
   scroll.closest('dialog').addEventListener('close',()=>observer.disconnect(),{once:true});
  }
  paint(false);latest();
 },
 weekdays:['Mandag','Tirsdag','Onsdag','Torsdag','Fredag','Lørdag','Søndag'],
 recurrenceField(n){
  const r=n.recurrence||{},frequency=r.frequency||'',weekdays=this.weekdays.map((day,i)=>`<option value="${i}" ${r.weekday===i?'selected':''} data-ui="${day}">${esc(I18n.text(day))}</option>`).join('');
  const choices=[['','Ingen gentagelse'],['weekly','Ugentligt'],['monthly','En dag i måneden'],['first','Første dag i måneden'],['last','Sidste dag i måneden'],['dates','Faste datoer']];
  return `<label for="taskFrequency">${ui('Gentagelse')}</label><select name="repeat_frequency" id="taskFrequency">${choices.map(([value,label])=>`<option value="${value}" ${frequency===value?'selected':''} data-ui="${label}">${esc(I18n.text(label))}</option>`).join('')}</select>
   <div data-task-frequency="weekly" ${frequency==='weekly'?'':'hidden'}><label>${ui('Ugedag')}<select name="repeat_weekday">${weekdays}</select></label></div>
   <div data-task-frequency="monthly" ${frequency==='monthly'?'':'hidden'}><label>${ui('Dag i måneden')}<input name="repeat_day" type="number" min="1" max="31" value="${r.day||1}"></label></div>
   <div data-task-frequency="dates" ${frequency==='dates'?'':'hidden'}><label>${ui('Faste datoer (ÅÅÅÅ-MM-DD, én pr. linje)')}<textarea name="repeat_dates" rows="3">${esc((r.dates||[]).join('\n'))}</textarea></label></div>${this.taskSchedule(n)}`;
 },

 taskIsOpen(note){return !note.resolved&&note.entity!=='activity'&&(!note.recurrence?.next_due||note.recurrence.next_due<=state.today);},
 actionableTasks(){return (state?.notes||[]).filter(note=>this.taskIsOpen(note));},
 myOpenTasks(){return state?.profile&&ProfilesUI.pageAllowed('Opgaver')?this.actionableTasks().filter(n=>n.assignee_self===true&&!n.ignored&&n.task!==false):[];},
 myTasksWelcome(count=this.myOpenTasks().length){
  if(!state?.profile||!ProfilesUI.pageAllowed('Opgaver')||!Number.isInteger(count)||count<=0)return '';
  return `<div class="welcomeTasksNotice" role="status" style="display:flex;align-items:center;gap:10px 18px;flex-wrap:wrap;margin-top:12px;padding:12px 15px;border:1px solid var(--line);border-radius:9px"><span>${ui(count===1?'Du er ansvarlig for 1 åben opgave':'Du er ansvarlig for {count} åbne opgaver',{count})}</span><button type="button" data-work="my-tasks" class="primary" style="font-size:12px;min-height:34px">${ui('Se mine opgaver')}</button></div>`;
 },

 unreadTaskReplies(){
  if(!state?.profile||!ProfilesUI.pageAllowed('Opgaver'))return [];
  return (state.notes||[]).flatMap(note=>(note.task_history||[])
   .filter(entry=>entry.reply&&entry.recipient_self&&!entry.read)
   .map(entry=>({note,entry})))
   .sort((a,b)=>cmp(b.entry.at||b.entry.date,a.entry.at||a.entry.date));
 },
 replyNotifications(){
  const replies=this.unreadTaskReplies();
  if(!replies.length)return '';
  return `<section class="panel taskReplyNotifications" role="region" aria-label="${esc(I18n.text('Nye svar på dine opgaver'))}"><div class="between"><div><h3>${ui('Nye svar på dine opgaver')}</h3><p class="hint">${ui('{count} ulæste svar',{count:replies.length})}</p></div><button type="button" data-work="task-replies">${ui('Se alle svar')}</button></div>${replies.slice(0,5).map(({note,entry})=>`<div class="line"><div><strong>${esc(note.text)}</strong><p style="white-space:pre-wrap;overflow-wrap:anywhere">${esc(entry.reply)}</p>${entry.author?`<small>${ui('Fra {name}',{name:entry.author})}</small>`:''}</div><button type="button" data-work="read-task-reply" data-id="${esc(note.id)}" data-entry="${esc(entry.id)}">${ui('Markér som læst')}</button></div>`).join('')}</section>`;
 },
 taskHistory(n,allowDelete=true){
  const history=n.task_history||[];
  if(!history.length)return '';
  const canDelete=allowDelete&&(!state.profile||ProfilesUI.canAction('note.reply.delete'));
  return `<details class="taskCompletionHistory"><summary>${ui('Afslutningshistorik · {count}',{count:history.length})}</summary><ol>${[...history].reverse().map(entry=>`<li><small>${entry.due?ui('Planlagt {due} · udført {date}',{due:fmt(entry.due),date:fmt(entry.date)}):ui('Udført {date}',{date:fmt(entry.date)})}</small>${entry.reply?`<p style="white-space:pre-wrap;overflow-wrap:anywhere">${esc(entry.reply)}</p>${entry.author?`<small>${ui('Fra {name}',{name:entry.author})}</small> `:''}${entry.recipient?`<small>${entry.recipient_self?ui('Svar til dig'):ui('Til {name}',{name:entry.recipient})}</small>`:''}${entry.recipient_self&&!entry.read?` <button type="button" data-work="read-task-reply" data-id="${esc(n.id)}" data-entry="${esc(entry.id)}">${ui('Markér som læst')}</button>`:''}${canDelete?` <button type="button" class="danger" data-work="delete-task-reply" data-id="${esc(n.id)}" data-entry="${esc(entry.id)}">${ui('Slet svar')}</button>`:''}`:''}</li>`).join('')}</ol></details>`;
 },
 taskCompletionForm(n,due,cardOrigin=false){
  const recipient=n.assigned_by_name||n.assigned_by?.name;
  const label=recipient?ui('Svar til {name} eller tilføj en note',{name:recipient}):ui('Svar eller note · valgfri');
  openDialog(`<h2>${ui('Markér udført')}</h2><p style="white-space:pre-wrap">${esc(n.text)}</p><form data-work-form="complete-task" data-id="${esc(n.id)}" data-due="${esc(due||'')}" data-reply-target="${esc(n.reply_target||'')}" data-from-card="${cardOrigin?'yes':'no'}"><label for="taskReply">${label}</label><textarea id="taskReply" name="reply" maxlength="1000"></textarea><p class="hint">${ui('Du kan lade feltet stå tomt. Et svar gemmes i opgavens afslutningshistorik.')}</p>${formEnd('Markér udført')}</form>`,I18n.language());
 },
 async resolveTask(id,due,cardOrigin=false){
  const n=state.notes.find(note=>note.id===id);
  if(!n)return;
  if(!n.resolved||n.recurrence){
   const next=n.recurrence?.next_due;
   if(next&&next>state.today)return;
   this.taskCompletionForm(n,due||next,cardOrigin);
   return;
  }
  const generation=openDialog.generation,origin=page;
  await mutate('note.resolve',{id:n.id,resolved:false},{close:false});
  if(cardOrigin&&generation===openDialog.generation&&page===origin)detail(n.card_id,'Noter');
 },
 taskSchedule(n){
  const r=n.recurrence;
  if(!r?.next_due)return '';
  const label={weekly:'Ugentligt',monthly:'Månedligt',first:'Første dag i måneden',last:'Sidste dag i måneden',dates:'Faste datoer'}[r.frequency];
  return `<p class="hint">${r.frequency==='weekly'?ui('Ugentligt · {day}',{day:I18n.text(this.weekdays[r.weekday])}):ui(label)} · ${ui('Næste gang: {date}',{date:fmt(r.next_due)})}${r.next_due<=state.today?' · '+ui('Forfalden'):''}</p>`;
 },
 taskDestinations(){
  if(state.profile&&typeof ProfilesUI==='undefined')return [];
  const allowed=[];
  if(!state.profile||ProfilesUI.settingsAllowed?.('data'))allowed.push(['backup','Åbn indstillinger for sikkerhedskopi']);
  if(state.address_task?.available&&(!state.profile||ProfilesUI.canAction('address.task.configure')))
   allowed.push(['address-check','Indstil automatisk adressekontrol']);
  return allowed;
 },
 taskDestinationField(note){
  if(note.followup_key)return '';
  const choices=this.taskDestinations();
  if(!choices.length||(note.task_target&&!choices.some(([key])=>key===note.task_target)))return '';
  const options=choices.map(([key,label])=>`<option value="${key}" ${key===note.task_target?'selected':''} data-ui="${esc(label)}">${esc(I18n.text(label))}</option>`).join('');
  return `<label for="taskDestination">${ui('Genvej fra opgaven')}</label><select name="task_target" id="taskDestination">
   <option value="" data-ui="Ingen genvej">${esc(I18n.text('Ingen genvej'))}</option>${options}</select>`;
 },
 taskDestinationButton(note){
  const destination=note.task_target&&this.taskDestinations().find(([key])=>key===note.task_target);
  if(destination)return `<button type="button" data-work="task-destination" data-id="${esc(note.id)}">${ui(destination[1])}</button>`;
  if(note.followup_key&&(!state.profile||typeof ProfilesUI!=='undefined'&&ProfilesUI.pageAllowed?.('Opfølgninger')))
   return `<button type="button" data-work="task-destination" data-id="${esc(note.id)}">${ui('Åbn tilknyttet opfølgning')}</button>`;
  return '';
 },
 async openTaskDestination(id){
  const note=state.notes.find(row=>row.id===id);
  if(!note||state.profile&&!ProfilesUI.pageAllowed('Opgaver'))return;
  const destination=note.task_target&&this.taskDestinations().find(([key])=>key===note.task_target);
  if(destination?.[0]==='backup'){await this.handle('backup-settings',{});return;}
  if(destination?.[0]==='address-check'){
   if(!SettingsViewDrafts.canLeave()||page==='Kortopsætning'&&!GeoUI.canLeave())return;
   await closeRequested();
   if(!el('dialog').open)this.addressTaskForm();
   return;
  }
  if(!note.followup_key||state.profile&&!ProfilesUI.pageAllowed('Opfølgninger'))return;
  let category;
  try{[category]=JSON.parse(note.followup_key);}catch{return;}
  if(!['checks','reprint','loans','addresses'].includes(category))return;
  await this.openFollowups(category,note.followup_key);
 },
 taskButton(n){
  const future=n.recurrence&&n.recurrence.next_due>state.today;
  const label=future?'Ikke forfalden':n.resolved?'Genåbn':'Marker udført eller svar';
  const icon=future?'–':n.resolved?'↶':'✓';
  const due=n.recurrence?' data-due="'+esc(n.recurrence.next_due)+'"':'';
  return '<button type="button" class="taskCheck'+(n.resolved?' taskCheckDone':' primary')+'" data-work="resolve" data-id="'+esc(n.id)+'"'+due+(future?' disabled':'')+' '+I18n.attribute('aria',label)+' '+I18n.attribute('title',label)+' aria-pressed="'+!!n.resolved+'"><span class="taskCheckIcon" aria-hidden="true">'+icon+'</span><span class="taskCheckLabel">'+ui(label)+'</span></button>';
 },
 recurringTasks(){
  const due=(state.notes||[]).filter(n=>!n.resolved&&n.recurrence?.next_due&&n.recurrence.next_due<=state.today).sort((a,b)=>cmp(a.recurrence.next_due,b.recurrence.next_due));
  if(!due.length)return '';
  return `<section id="recurringTasks" class="panel"><h3>${ui('Planlagte opgaver klar til handling')}</h3><p class="hint">${ui('Markér kun udført, når arbejdet er gjort. Opgavetekst og historik bevares.')}</p>${due.slice(0,50).map(n=>`<article class="taskRow"><div><p>${esc(n.text)}</p>${typeof TerritoryHelperUI==='undefined'?'':TerritoryHelperUI.taskDiagnostics(n)}${this.taskOwner(n)}${this.taskSchedule(n)}</div><div class="actions">${this.taskDestinationButton(n)}${this.taskButton(n)}<button data-work="edit-note" data-id="${esc(n.id)}">${ui('Rediger')}</button></div></article>`).join('')}<button data-work="tasks">${ui('Se opgaver →')}</button>${due.length>50?`<p>${ui('De første 50 vises; se alle under Opgaver.')}</p>`:''}</section>`;
 },
 backupReminder(){
  if(typeof ProfilesUI!=='undefined'&&!ProfilesUI.has('backup.notify'))return '';
  const config=state.settings,last=Date.parse(config.last_backup||''),today=Date.parse(state.today+'T00:00:00Z');
  const lastDay=state.backup_status?.last_day||state.backup_last_day||(Number.isFinite(last)?new Date(last).toISOString().slice(0,10):null);
  const age=lastDay?Math.floor((today-Date.parse(lastDay+'T00:00:00Z'))/86400000):null;
  if((state.backup_status?.snoozed_until||config.backup_snoozed_until)>state.today||(age!==null&&age<14))return '';
  return `<section id="backupReminder" class="panel notice"><h3>${ui('Tid til en privat sikkerhedskopi')}</h3><p>${age===null?ui('Ingen backupoverførsel er registreret endnu.'):ui('Der er gået mindst 14 dage siden sidste registrerede backupoverførsel.')}</p><p class="hint">${ui('Browserdownload bekræfter ikke, at filen ligger på disken. Kontrollér filen. Ingen automatisk backup eller upload.')}</p>${!state.profile||ProfilesUI.canRoute('get','/api/export/backup')?`${state.profile?.backup_requires_private_filter?backupDownloadControls():''}<div class="actions">${state.profile?.backup_requires_private_filter?'':`<button class="primary" data-action="backup">${ui('Hent sikkerhedskopi nu')}</button>`}<button data-action="backup-snooze">${ui('Udsæt til i morgen')}</button><button data-work="backup-settings">${ui('Åbn indstillinger for sikkerhedskopi')}</button></div>`:`<p class="hint">Bed en administrator med backupadgang om at hente og kontrollere sikkerhedskopien.</p>`}</section>`;
 },
 backupHistory(){
  const labels={created:'ZIP oprettet · overførsel ikke bekræftet',download_started:'Browserdownload startet · kontrollér filen',file_saved:'Filskrivning bekræftet af filvælgeren'};
  return `<details id="backupHistory"><summary>${ui('Lokal backuphistorik')}</summary><p class="hint">${ui('Seneste 100 forsøg. Ingen filstier eller nøgler gemmes. Historikken følger sikkerhedskopiens data ved gendannelse.')}</p><p>${state.settings.last_backup?ui('Senest registrerede backupoverførsel: {date}',{date:new Date(state.settings.last_backup).toLocaleString('da-DK')}):ui('Ingen backupoverførsel er registreret endnu.')}</p>${[...(state.settings.backup_history||[])].reverse().map(entry=>`<div class="line"><span>${ui(labels[entry.status]||'Ukendt backupstatus')}</span><small>${esc(new Date(entry.at).toLocaleString('da-DK'))}</small></div>`).join('')||`<p>${ui('Ingen detaljeret backuphistorik endnu. Tidligere registreringer er ikke bevis for filskrivning.')}</p>`}</details>`;
 },
 intervalLabel(value,plain=false){
  if(!Number.isFinite(value)||value<0)return plain?I18n.text('Ikke nok historik endnu'):ui('Ikke nok historik endnu');
  const total=Math.round(value),months=Math.floor(total/30),days=total%30,fmt=plain?(key,values)=>I18n.format(key,values):ui;
  if(!months)return fmt(days===1?'{days} dag':'{days} dage',{days});
  if(!days)return fmt(months===1?'{months} måned':'{months} måneder',{months});
  return fmt(months===1?(days===1?'{months} måned og {days} dag':'{months} måned og {days} dage'):(days===1?'{months} måneder og {days} dag':'{months} måneder og {days} dage'),{months,days});
 },

 visitEstimateIB(){
  const counts=new Map();
  for(const item of state.ib||[])counts.set(item.card_id,(counts.get(item.card_id)||0)+1);
  return counts;
 },
 visitEstimate(territory,entry,ibCount){
  if(territory&&visitsKnown(territory))return Math.max(0,visitsCount(territory)-ibCount);
  // A completion may retain the estimated visit points saved with the record.
  return entry&&!entry.visits_unknown&&Number.isInteger(entry.visits)&&entry.visits>=0?entry.visits:null;
 },
 coverageVisitEstimate(events,cards,covered=new Set(events.map(entry=>entry.card_id))){
  // The progress bar measures distinct CURRENT territories: only one visit
  // estimate per completed territory, even if it was completed many times.
  const latest=new Map(),ibByCard=this.visitEstimateIB();
  for(const entry of events)if(covered.has(entry.card_id)){
   const prior=latest.get(entry.card_id);
   if(!prior||entry.date>=prior.date)latest.set(entry.card_id,entry);
  }
  let value=0,unknown=0;
  for(const c of cards){
   if(!covered.has(c.id))continue;
   const estimate=this.visitEstimate(c,latest.get(c.id),ibByCard.get(c.id)||0);
   if(estimate!==null)value+=estimate;
   else unknown++;
  }
  return {value,unknown};
 },
 serviceYearTarget(today){
  const year=serviceYear(today),start=`${year-1}-09-01`,end=`${year}-09-01`;
  return Math.round(Math.max(0,Math.min(1,dayDiff(today,start)/dayDiff(end,start)))*100);
 },
 rollingCompletionStart(today){
  const year=Number(today.slice(0,4))-1,month=Number(today.slice(5,7)),day=Number(today.slice(8,10));
  const last=new Date(Date.UTC(year,month,0)).getUTCDate();
  return `${year}-${String(month).padStart(2,'0')}-${String(Math.min(day,last)).padStart(2,'0')}`;
 },
 dashboardCoverage(covered,total,visitEstimate=null,canWork=false,today=state.today){
  const pct=total?Math.round(covered/total*100):0,remaining=Math.max(0,total-covered),summary=ui('{covered} af {total} forskellige kort gennemgået',{covered,total});
  const target=this.serviceYearTarget(today),difference=pct-target;
  const paceLabel=difference>0?ui('{count} procentpoint foran årets mål',{count:difference}):difference<0?ui('{count} procentpoint bag årets mål',{count:-difference}):ui('På niveau med årets mål');
  const progressLabel=typeof I18n.attribute==='function'?I18n.attribute('aria','Dækning i tjenesteåret'):`aria-label="${esc(I18n.text('Dækning i tjenesteåret'))}"`;
  return `<section class="panel dashboardCoverage">
   <div class="dashboardCoverageTop"><div><span class="dashboardEyebrow">${ui('Årets fremdrift')}</span><h3>${ui('Dækning i tjenesteåret')}</h3></div>${canWork?`<button class="dashboardWorkButton" data-work="desk">${ui('Gå til daglig brug →')}</button>`:`<span class="dashboardCoverageTag">${ui('Dette tjenesteår')}</span>`}</div>
   <div class="dashboardCoverageMetrics">
    <div class="dashboardCoverageAmount"><strong>${pct}%</strong><span>${summary}</span></div>
    ${visitEstimate?`<div class="dashboardCoverageVisits"><small>${ui('Anslåede besøg på gennemgåede kort')}</small><strong>${Number(visitEstimate.value).toLocaleString('da-DK')}</strong>${visitEstimate.unknown?`<span>${ui('Nogle kort har ukendt besøgstal og er ikke medregnet.')}</span>`:''}</div>`:''}
   </div>
   <div class="dashboardProgressTrack" style="position:relative" role="progressbar" ${progressLabel} aria-valuemin="0" aria-valuemax="100" aria-valuenow="${pct}"><span aria-hidden="true" style="width:${pct}%"></span><i class="dashboardTargetMarker" aria-hidden="true" style="left:clamp(0px,calc(${target}% - 2.5px),calc(100% - 5px))"></i></div>
   <div class="dashboardCoverageFoot dashboardTargetCaption"><span>${ui('Mål i dag: {percent} %',{percent:target})}</span>${total?`<b>${paceLabel}</b>`:''}</div>
   <div class="dashboardCoverageFoot"><span>${ui('Fremdrift mod alle aktuelle distriktskort')}</span><b>${total?ui(remaining===1?'1 kort tilbage':'{remaining} kort tilbage',{remaining}):ui('Ingen distriktskort endnu')}</b></div>
   <p class="srOnly">${summary}</p>
  </section>`;
 },
 dashboardFact(label,value,{work='',action='',status=''}={}){
  const content=`<span>${ui(label)}</span><strong>${Number(value).toLocaleString('da-DK')}</strong>`;
  return work?`<button class="dashboardFact" data-work="${work}">${content}</button>`:
   action?`<button class="dashboardFact" data-action="${action}" data-status="${esc(status)}">${content}</button>`:
   `<div class="dashboardFact">${content}</div>`;
 },
 dashboardStatsActions(){
  if(!this.canSeeDashboardStatistics())return '';
  return `<div class="dashboardQuickActions">
   <button type="button" class="primary dashboardStatsButton" data-work="dashboard-stats" aria-haspopup="dialog">${ui('Flere statistikker')}</button>
   ${this.canSeePopularity()?'<button type="button" class="dashboardStatsButton" data-work="dashboard-popularity" aria-haspopup="dialog">'+ui('Popularitet')+'</button>':''}
  </div>`;
 },
 canSeeDashboardStatistics(){
  return !state.profile||ProfilesUI.has('dashboard.view','dashboard.statistics');
 },
 canSeePopularity(){
  return this.canSeeDashboardStatistics()&&(!state.profile||ProfilesUI.has('cards.view','loans.view','history.view'));
 },
 popularityRows(start,end){
  const rows=new Map(state.cards.map(card=>[card.id,{card,issues:0,completions:0}]));
  for(const loan of state.loans){
   const row=rows.get(loan.card_id);
   if(row&&this.reportDay(loan.assigned)&&loan.assigned>=start&&loan.assigned<=end)row.issues++;
  }
  for(const event of this.reportEvents(start,end,{includePlanned:true})){
   const row=rows.get(event.card_id);
   if(row)row.completions++;
  }
  return [...rows.values()];
 },
 popularityResults(mode,metric,order){
  if(!this.canSeePopularity())return '';
  const periods=state.dashboard_summary?.periods;
  const dates=mode==='all'?[...state.loans.map(l=>l.assigned),...state.completions.map(e=>e.date)]:[];
  const allStart=dates.reduce((first,d)=>this.reportDay(d)&&d<first?d:first,state.today);
  const period=mode==='all'?{start:allStart,end:state.today}:periods?.[mode]||periods?.rolling;
  if(!period)return '';
  const {start,end}=period;
  const months=mode==='rolling'?12:(dayDiff(end,start)+1)/30.4375;
  const sortKey=metric==='issues'?'issues':'completions',direction=order==='least'?1:-1;
  const nf=new Intl.NumberFormat(I18n.language()==='da'?'da-DK':'en',{maximumFractionDigits:2});
  const rate=count=>nf.format(count/(mode==='all'?Math.max(1,months):months));
  const rows=this.popularityRows(start,end).sort((a,b)=>direction*(a[sortKey]-b[sortKey])||cmp(a.card.number,b.card.number)||cmp(a.card.id,b.card.id));
  const heading=(label,key)=>`<th scope="col"${sortKey===key?' aria-sort="'+(direction===1?'ascending':'descending')+'"':''}>${ui(label)}</th>`;
  return `<p class="hint popularityPeriod">${fmt(start)} – ${fmt(end)}</p>
   ${rows.length?`<div class="tablewrap"><table class="popularityTable"><thead><tr>
    <th scope="col">${ui('Kort')}</th>${heading('Udleveringer','issues')}${heading('Gennemgange','completions')}
   </tr></thead><tbody>${rows.map(({card,issues,completions})=>`<tr>
    <th scope="row">${esc(card.number)}${card.name?`<small>${esc(card.name)}</small>`:''}</th>
    <td><strong>${nf.format(issues)}</strong><small>${ui('{rate} pr. måned',{rate:rate(issues)})}</small></td>
    <td><strong>${nf.format(completions)}</strong><small>${ui('{rate} pr. måned',{rate:rate(completions)})}</small></td>
   </tr>`).join('')}</tbody></table></div>`:`<p>${ui('Ingen distriktskort endnu.')}</p>`}`;
 },
 openPopularity(){
  if(page!=='Forside'||!this.canSeePopularity())return;
  const picker=(id,label,options)=>`<label for="${id}">${ui(label)}<select id="${id}" data-work-select="popularity">${options.map(([value,text])=>`<option value="${value}">${ui(text)}</option>`).join('')}</select></label>`;
  openDialog(`<div class="dashboardStatsDialog popularityDialog">
   <h2>${ui('Popularitet af distriktskort')}</h2>
   <p class="hint">${ui('Udleveringer og registrerede gennemgange tælles hver for sig. Gennemsnittet pr. måned dækker hele den valgte periode.')}</p>
   <div class="popularityFilters">
    ${picker('popularityPeriod','Periode',[['rolling','Seneste 12 måneder'],['all','Altid'],['service','Tjenesteåret indtil nu'],['calendar','Kalenderåret indtil nu']])}
    ${picker('popularityMetric','Sortér efter',[['completions','Gennemgange'],['issues','Udleveringer']])}
    ${picker('popularityOrder','Rækkefølge',[['most','Mest populære først'],['least','Mindst populære først']])}
   </div>
   <div id="popularityResults">${this.popularityResults('rolling','completions','most')}</div>
  </div>`,I18n.language());
 },
 updatePopularity(){
  const result=el('popularityResults');
  if(result)result.innerHTML=this.popularityResults(el('popularityPeriod').value,el('popularityMetric').value,el('popularityOrder').value);
 },
 moreStats(){
  const summary=state.dashboard_summary;
  if(!summary?.periods?.service||!this.canSeeDashboardStatistics())return;
  const {periods,territory_totals:totals={}}=summary,s=periods.service;
  const nf=new Intl.NumberFormat(I18n.language()==='da'?'da-DK':'en',{maximumFractionDigits:2});
  const number=value=>Number.isFinite(value)?nf.format(value):'–';
  const average=(total,count)=>count>0&&Number.isFinite(total)?total/count:null;
  const share=(part,total)=>Number.isFinite(part)&&total>0?Math.round(100*part/total):null;
  const row=(label,value,pct=null)=>`<div><dt>${ui(label)}${pct===null?'':`<span class="dashboardStatsTrack" aria-hidden="true"><i style="width:${pct}%"></i></span>`}</dt><dd>${typeof value==='string'?value:number(value)}${pct===null?'':`<small>${number(pct)} %</small>`}</dd></div>`;
  const section=(title,rows,note='')=>`<section class="dashboardStatsSection"><h3>${ui(title)}</h3><dl>${rows.join('')}</dl>${note?'<p class="hint">'+ui(note)+'</p>':''}</section>`;
  const ring=(label,part,total)=>{
   const pct=share(part,total);
   if(pct===null)return '';
   return `<div class="dashboardStatsShare"><span class="dashboardStatsRing" style="--stats-share:${pct}%" aria-hidden="true"></span><div><strong>${number(pct)} %</strong><span>${ui(label)}</span></div></div>`;
  };
  const showIB=Number.isInteger(totals.ib_total)&&(!state.profile||ProfilesUI.has('ib.view'));
  const completeCards=s.territories-totals.unknown_visit_cards;
  const loans=(!state.profile||ProfilesUI.has('loans.view'))?this.dashboardLoanStats():null;
  const showCompletionTime=!state.profile||ProfilesUI.has('loans.view','history.view');
  const duration=value=>value===null?null:ui('{count} dage i gennemsnit',{count:number(value)});
  const content=`
   <div class="dashboardStatsDialog">
    <h2>${ui('Flere statistikker')}</h2>
    <div class="dashboardStatsShares">
     ${ring('Kort gennemgået i tjenesteåret',s.completed_territories,s.territories)}
     ${ring('Kort udleveret lige nu',s.assigned,s.territories)}
     ${showIB?ring('Kort med mindst én IB',totals.cards_with_ib,s.territories):''}
    </div>
    ${section('Distriktskort lige nu',[
     row('Antal distriktskort',s.territories),row('Udleverede kort',s.assigned),
     row('Ledige kort',s.home,share(s.home,s.territories)),row('Midlertidige kort',totals.temporary_cards)
    ])}
    ${section('Besøg på kortene',[
     row('Antal kendte besøg',totals.visit_points),
     row('Gennemsnitligt antal besøg pr. kort',average(totals.complete_visit_points,completeCards)),
     row('Kort med manglende besøgstal',totals.unknown_visit_cards,share(totals.unknown_visit_cards,s.territories))
    ],'Besøg er steder registreret på kortene, inklusive IB. Kort medregnes kun i gennemsnittet, når alle vejlinjer har et antal besøg.')}
    ${showIB?section('Ingen besøg (IB)',[
     row('Antal IB',totals.ib_total),row('IB på aktuelle kort',totals.ib_on_current_cards),
     row('Gennemsnitlige IB pr. aktuelt kort',average(totals.ib_on_current_cards,s.territories)),
     row('Aktuelle kort med IB',totals.cards_with_ib,share(totals.cards_with_ib,s.territories)),
     row('Aktuelle kort uden IB',s.territories-totals.cards_with_ib)
    ]):''}
    ${loans?section('Udlevering og aflevering',[
     row('Udleveringer de seneste 12 måneder',loans.issued),
     row('Afleveringer de seneste 12 måneder',loans.returned),
     row('Tid fra udlevering til aflevering',duration(loans.returnAverage)),
     ...(showCompletionTime?[row('Tid fra udlevering til aflevering med gennemgang',duration(this.completedReturnAverage()))]:[]),
     row('Tid ude for aktive udleveringer',duration(loans.activeAverage)),
     row('Aktive udleveringer til opfølgning',loans.overdue,share(loans.overdue,loans.active))
    ],'Tider for afleverede kort er beregnet ud fra de seneste 12 måneder.') : ''}
    ${[['service','Tjenesteåret indtil nu'],['rolling','Seneste 12 måneder'],['calendar','Kalenderåret indtil nu']].map(([key,label])=>{
     const p=periods[key];
     if(!p)return '';
     return section(label,[
      row('Registrerede gennemgange',p.completions),row('Forskellige aktuelle kort gennemgået',p.completed_territories,share(p.completed_territories,p.territories)),
      row('Aktuelle kort endnu ikke gennemgået',p.missing),
      row('Heraf udleveret nu',p.missing_assigned),row('Heraf ledige nu',p.missing_home)
     ],'Flere gennemgange af samme kort tæller hver gang i det samlede antal.');
    }).join('')}
   </div>`;
  openDialog(content,I18n.language());
 },
 dashboardSummary(summary){
  const s=summary.periods.service,year=serviceYear(summary.as_of),canWork=ProfilesUI.pageAllowed('Udlevering');
  return `<div class="dashboardHome" data-dashboard-layout="compact-summary">
    <div class="dashboardPrimary dashboardPrimarySummary">
     ${this.dashboardCoverage(s.completed_territories,s.territories,null,canWork,summary.as_of)}
    </div>
    <div class="dashboardQuickFacts">
      ${this.dashboardFact('Udleveret nu',s.assigned)}
      ${this.dashboardFact('Hjemme nu',s.home)}
      ${this.dashboardFact('Aktuelle distrikter',s.territories)}
    </div>
    ${this.dashboardStatsActions()}
    ${typeof DeskScheduleUI!=='undefined'?DeskScheduleUI.upcomingPanel():''}
    ${this.backupReminder()}
    ${this.recurringTasks()}
   </div>`;
 },
 dashboardLoanStats(){
  const cutoff=this.rollingCompletionStart(state.today),returnedDays=[],activeDays=[];
  let issued=0,returned=0,active=0,overdue=0;
  for(const loan of state.loans){
   const assigned=this.reportDay(loan.assigned);
   if(assigned&&loan.assigned>=cutoff)issued++;
   if(!loan.returned){
    active++;
    if(assigned)activeDays.push(dayDiff(state.today,loan.assigned));
    if(this.reportDay(loan.cycle_start)&&fourMonths(loan.cycle_start)<state.today)overdue++;
   }else if(this.reportDay(loan.returned)&&loan.returned>=cutoff){
    returned++;
    if(assigned&&loan.returned>=loan.assigned)returnedDays.push(dayDiff(loan.returned,loan.assigned));
   }
  }
  const mean=days=>days.length?days.reduce((sum,value)=>sum+value,0)/days.length:null;
  return {issued,returned,active,overdue,returnAverage:mean(returnedDays),activeAverage:mean(activeDays)};
 },
 completedReturnAverage(){
  // Only a return explicitly completed on the same date is a finished
  // assignment. An older retained-card completion or a return without
  // a completed territory must not enter the average.
  const cutoff=this.rollingCompletionStart(state.today);
  const completed=new Set(state.completions.filter(e=>e.loan_id&&this.reportDay(e.date)&&e.date>=cutoff).map(e=>e.loan_id+'|'+e.date));
  const durations=state.loans.filter(l=>l.id&&this.reportDay(l.assigned)&&completed.has(l.id+'|'+l.returned))
   .map(l=>dayDiff(l.returned,l.assigned)).filter(d=>Number.isInteger(d)&&d>=0);
  return durations.length?durations.reduce((sum,d)=>sum+d,0)/durations.length:null;
 },
 oldestQueueCard(){
  // The district-wide queue includes available cards in both the box and
  // folder. Undated cards are reported separately, not assigned a fake age.
  const active=new Set(state.loans.filter(l=>!l.returned).map(l=>l.card_id));
  const queue=state.cards.filter(c=>!c.planned&&!active.has(c.id));
  const known=queue.filter(c=>this.reportDay(c.last_completed));
  known.sort((a,b)=>a.last_completed.localeCompare(b.last_completed)||cmp(a.number,b.number)||cmp(a.id,b.id));
  const next=known[0];
  return {days:next?dayDiff(state.today,next.last_completed):null,value:next?elapsedLabel(next.last_completed):ui(queue.length?'Ukendt':'Ingen kort i køen'),card:next||null,unknown:queue.length-known.length};
 },
 dashboardGoal(key,days){
  const goal=state.settings.dashboard_goal_days?.[key];
  if(!Number.isInteger(goal)||goal<1)return '';
  const valid=Number.isFinite(days)&&days>=0,over=valid&&days>goal,diff=valid?Math.ceil(Math.abs(goal-days)):null;
  const label=diff===0?'Grænsen er nået.':over?(diff===1?'{count} dag over grænsen':'{count} dage over grænsen'):(diff===1?'{count} dag til grænsen':'{count} dage til grænsen');
  return `<div class="dashboardGoal${over?' dashboardGoalOver':''}" data-dashboard-goal="${key}">${valid?`<progress max="${goal}" value="${Math.min(days,goal)}" aria-label="${esc(I18n.text(key==='queue'?'Grænse for ældste ledige kort · dage':'Grænse for gennemsnitlig udleveringstid · dage'))}"></progress>`:''}<span>${ui('Grænse: {duration}',{duration:this.intervalLabel(goal,true)})}</span>${valid?`<strong>${ui(label,{count:diff})}</strong>`:''}</div>`;
 },
 dashboardGoalsForm(){
  if(state.profile&&!ProfilesUI.canAction('settings.save'))return;
  const goals=state.settings.dashboard_goal_days||{};
  const canTask=!!state.profile&&ProfilesUI.has('settings.manage','notes.view','notes.edit','notes.assign');
  const input=(key,label)=>`<div class="dashboardGoalEdit"><label for="dashboardGoal-${key}">${ui(label)}</label><div><input id="dashboardGoal-${key}" name="${key}" type="number" min="1" max="1095" step="1" value="${Number.isInteger(goals[key])?goals[key]:''}">${canTask&&Number.isInteger(goals[key])?`<button type="button" class="link" data-work="dashboard-goal-task" data-value="${key}">${ui('Opret opgave om grænsen')}</button>`:''}</div></div>`;
  const period=state.settings.dashboard_chart_period==='calendar'?'calendar':'service';
  openDialog(`<h2>${ui('Redigér forside')}</h2><form data-work-form="dashboard-goals">${input('queue','Grænse for ældste ledige kort · dage')}${input('loan','Grænse for gennemsnitlig udleveringstid · dage')}<p class="hint">${ui('Grænserne er vejledende og ændrer ikke gennemgangsstatistik eller regler for udlån. Et tomt felt slår grænsen fra.')}</p><label for="dashboardChartPeriod">${ui('Gennemgange pr. måned')}</label><select id="dashboardChartPeriod" name="chart_period"><option value="service" ${period==='service'?'selected':''}>${esc(I18n.text('Tjenesteår (sep.–aug.)'))}</option><option value="calendar" ${period==='calendar'?'selected':''}>${esc(I18n.text('Kalenderår (jan.–dec.)'))}</option></select>${formEnd()}</form>`,I18n.language());
 },
 dashboard(){
  if(state.dashboard_summary&&(!this.canSeeDashboardStatistics()||!ProfilesUI.has('cards.view','history.view','loans.view','publishers.view','notes.view','geo.view')))return this.dashboardSummary(state.dashboard_summary);
  const y=serviceYear(state.today),start=`${y-1}-09-01`,s=this.stats(start,state.today),ids=new Set(state.cards.map(c=>c.id));
  const chart=this.dashboardChartPeriod();
  const out=new Set(state.loans.filter(l=>!l.returned&&ids.has(l.card_id)).map(l=>l.card_id)).size,total=state.cards.length,home=total-out,covered=s.done.size;
  const returnAverage=this.completedReturnAverage(),avg=returnAverage===null?ui('Ikke nok historik endnu'):this.intervalLabel(returnAverage),oldest=this.oldestQueueCard();
  const open=this.actionableTasks().length,folder=state.settings.folder_enabled===false?0:state.cards.filter(c=>c.in_folder&&!loanFor(c.id)).length,box=Math.max(0,home-folder);
  return `<div class="dashboardHome" data-dashboard-layout="compact">
    <div class="dashboardPrimary">
      ${this.dashboardCoverage(covered,total,this.coverageVisitEstimate(s.events,state.cards,s.done),true)}
      <section class="panel dashboardSpotlight dashboardQueue">
       <h3>${ui('Ældste kort i rækken')}</h3>
       <strong class="dashboardAverageValue dashboardQueueValue">${oldest.card?`<button class="link" data-action="show-oldest-cards" data-id="${esc(oldest.card.id)}" ${I18n.attribute('aria','Vis ældste ledige kort')}>${oldest.value}</button>`:oldest.value}</strong>
       ${this.dashboardGoal('queue',oldest.days)}
       ${oldest.unknown?`<span class="dashboardSpotlightNote">${ui(oldest.unknown===1?'1 ledigt kort uden kendt gennemgangsdato.':'{count} ledige kort uden kendt gennemgangsdato.',{count:oldest.unknown})}</span>`:''}
      </section>
      <section class="panel dashboardSpotlight dashboardAverage">
       <h3>${ui('Gennemsnitlig udlånstid')}</h3>
       <strong class="dashboardAverageValue">${avg}</strong>
       ${this.dashboardGoal('loan',returnAverage)}
      </section>
    </div>
    <div class="dashboardQuickFacts">
      ${this.dashboardFact('Udleveret nu',out)}
      ${state.settings.folder_enabled===false?'':this.dashboardFact('Kort i mappen',folder,{action:'stock',status:'Kort i mappen'})}
      ${this.dashboardFact('Kort i kassen',box,{action:'stock',status:'Kort i kassen'})}
      ${this.dashboardFact('Åbne opgaver',open,{work:'tasks'})}
    </div>
    ${!total?`<section class="dashboardStart panel"><div><h3>${ui('Begynd med dit første kort')}</h3><p class="hint">${ui('Et kortnummer er nok til at komme i gang. Adresser og grænser kan tilføjes senere.')}</p></div><button class="primary" data-action="new-card">${ui('Tilføj første kortnummer')}</button></section>`:''}
    <div class="dashboardLower"><section class="panel dashboardTrend">${this.dashboardChart(chart.start,chart.end,chart.mode)}</section><div class="dashboardNext">${typeof DeskScheduleUI!=='undefined'?DeskScheduleUI.upcomingPanel():''}${this.followupsSummary()}</div></div>
    ${this.dashboardStatsActions()}
    <div class="dashboardBelow">${typeof Onboarding!=='undefined'?Onboarding.panel():''}${this.backupReminder()}${this.recurringTasks()}${this.addressTaskPanel(true)}</div>
    ${!state.profile||ProfilesUI.canAction('settings.save')?`<div class="actions"><button type="button" data-work="dashboard-goals"><span aria-hidden="true">✎</span> ${ui('Redigér forside')}</button></div>`:''}
   </div>`;
 },

 addressTaskProgress(n){
  return `${n.status==='waiting'&&n.last_problem?`<p class="notice"><strong>${ui('Seneste afbrydelse:')}</strong> ${I18n.errorHTML(n.last_problem)}</p>`:''}${n.progress&&Number.isInteger(n.progress.total)&&n.progress.total>0?`<p>${ui('Udsnit kontrolleret: {done} af {total}',{done:Number(n.progress.completed||0),total:Number(n.progress.total)})}</p>`:''}${n.status==='waiting'&&n.retry_streak?`<p class="hint">${ui('Afbrydelser siden ny fremdrift: {count}',{count:Number(n.retry_streak)})}</p>`:''}`;
 },
 addressTaskPanel(dashboard=false){
  const n=state.address_task;if(!n?.available)return '';
  const states={idle:'Slået fra',scheduled:'Planlagt',running:'Kører',waiting:'Venter og prøver igen',complete:'Færdig',stopping:'Stopper'};
  const pending=Math.max(0,Number(n.pending)||0);
  if(dashboard&&!pending&&!n.run&&!['running','waiting','stopping'].includes(n.status))return '';
  const message=n.status==='complete'&&!pending?'Adressekontrollen er færdig. Ingen adresseændringer afventer gennemgang.':n.message;
  const result=n.last_result||{},busy=!!n.run,displayDate=value=>new Date(value).toLocaleString(I18n.language()==='en'?'en-GB':'da-DK');
  return `<section class="panel" id="addressTask"><div class="between"><h3>${ui('Automatisk adressekontrol')}</h3>${dashboard?`<button data-work="tasks">${ui('Se opgaver →')}</button>`:`<button data-work="address-task">${ui('Indstil opgave')}</button>`}</div><p><b>${ui(states[n.status]||'Planlagt')}</b>${n.enabled?' · '+ui('Hver {days}. dag kl. {time} (serverens lokale tid)',{days:n.days,time:n.time}):''}</p>${n.completed_at?`<p>${ui('Senest færdig: {date}',{date:displayDate(n.completed_at)})}</p><p>${n.provider==='overture'?ui('{new} nye · {changed} ændrede',{new:Number(result.new||0),changed:Number(result.changed||0)}):ui('{new} nye · {changed} ændrede · {retired} foreslået fjernet',{new:Number(result.new||0),changed:Number(result.changed||0),retired:Number(result.retired||0)})}</p>`:''}${message?`<p class="hint">${I18n.errorHTML(message)}</p>`:''}${n.provider==='overture'&&n.identity_conflicts?`<p>${ui('{count} mulige Overture-ID-skift kræver manuel kontrol.',{count:n.identity_conflicts})}</p>`:''}${this.addressTaskProgress(n)}${n.retry_at&&n.enabled?`<p>${ui('Næste forsøg: {date}',{date:displayDate(n.retry_at)})}</p>`:!busy&&n.enabled?`<p>${ui('Næste kontrol: {date}',{date:displayDate(n.next_due)})}</p>`:''}<p class="hint">${ui('Ændringer kræver gennemgang og godkendelse. Eksisterende kort ændres ikke automatisk.')}${busy?' '+ui('Vent på en komplet kontrol, før du gennemgår forslagene.'):''}</p>${pending?`<button data-work="address-changes">${ui('Gennemgå adresseændringer · {count}',{count:pending})}</button>`:''}</section>`;
 },
 addressTaskForm(){const n=state.address_task;if(!n?.available)return;openDialog(`<h2>${ui('Automatisk adressekontrol')}</h2><form data-work-form="address-task"><label class="check"><input name="enabled" type="checkbox" ${n.enabled?'checked':''}><span data-ui="Kontrollér adresser automatisk">Kontrollér adresser automatisk</span></label><label>${ui('Hyppighed · antal dage')}</label><input name="days" type="number" min="1" max="30" value="${Number(n.days||7)}" required><label><span data-ui="Klokkeslæt · serverens lokale tid">Klokkeslæt · serverens lokale tid</span></label><input name="time" type="time" value="${esc(n.time||'02:00')}" required><p class="hint"><span data-ui="Kontrollen bruger den gemte samlede distriktsgrænse og den valgte adressekilde. Slå fra for at stoppe en igangværende kontrol efter det aktuelle opslag. Ved fejl venter opgaven og prøver automatisk igen. Appen skal køre i Home Assistant.">Kontrollen bruger den gemte samlede distriktsgrænse og den valgte adressekilde. Slå fra for at stoppe en igangværende kontrol efter det aktuelle opslag. Ved fejl venter opgaven og prøver automatisk igen. Appen skal køre i Home Assistant.</span></p>${formEnd()}</form>`,I18n.language());},
 tasks(){
  const q=this.taskQuery.trim().toLocaleLowerCase('da-DK');
  const items=state.notes.filter(n=>this.taskFilter==='replies'&&n.task_history?.some(entry=>entry.reply&&entry.recipient_self)
   ||this.taskFilter==='all'||this.taskFilter==='planned'&&n.recurrence?.next_due>state.today&&!n.resolved
   ||this.taskFilter==='done'&&n.resolved||this.taskFilter==='open'&&this.taskIsOpen(n))
   .filter(n=>this.taskOwnerFilter==='all'||this.taskOwnerFilter==='mine'&&n.assignee_self
    ||this.taskOwnerFilter==='unassigned'&&!n.assigned&&!n.assignee_id)
   .filter(n=>this.taskOwnerFilter!=='mine'||this.taskFilter!=='open'||n.task!==false&&!n.ignored)
   .filter(n=>{
    if(!q)return true;
    const c=taskCard(n.card_id),owner=(state.task_users||[]).find(u=>u.id===n.assignee_id);
    const diagnostics=(n.territory_helper_diagnostics?.rows||[]).flatMap(row=>Object.values(row.context));
    return [n.text,...diagnostics,c?.number,c?.internal_number,owner?.name].join(' ').toLocaleLowerCase('da-DK').includes(q);
   })
   .sort((a,b)=>(this.taskFilter==='planned'?cmp(a.recurrence.next_due,b.recurrence.next_due):0)||cmp(b.created,a.created));
  const statusTabs=[['open','Åbne opgaver'],['planned','Planlagte opgaver'],['done','Udførte'],['all','Alle'],...((this.taskFilter==='replies'||state.notes.some(n=>n.task_history?.some(h=>h.recipient_self)))?[['replies','Svar til mig']]:[])].map(([k,t])=>`<button data-work="task-filter" data-value="${k}" aria-pressed="${this.taskFilter===k}" class="${this.taskFilter===k?'active':''}">${ui(t)}</button>`).join('');
  const ownerPicker=state.profile?`<label class="taskOwnerPicker"><span>${ui('Ansvarshavende')}</span><select data-work-select="task-owner-filter">${[['all','Alle ansvarshavende'],['mine','Mine opgaver'],['unassigned','Uden ansvarshavende']].map(([k,t])=>`<option value="${k}" ${this.taskOwnerFilter===k?'selected':''} data-ui="${esc(t)}">${esc(I18n.text(t))}</option>`).join('')}</select></label>`:'';
  return `<div class="taskControls"><div class="taskSearchRow"><input data-work-input="tasks" value="${esc(this.taskQuery)}" ${I18n.attribute('placeholder','Søg opgave eller kortnummer')} ${I18n.attribute('aria','Søg opgaver')}><button class="primary" data-work="new-task">${ui('Ny opgave')}</button></div><div class="taskFilterRow"><div class="taskStatusFilters" role="group" ${I18n.attribute('aria','Status')}>${statusTabs}</div>${ownerPicker}${this.taskFilter!=='open'||this.taskOwnerFilter!=='all'||this.taskQuery?`<button type="button" data-work="reset-task-filters">${ui('Nulstil filtre')}</button>`:''}</div></div><section class="panel taskList"><p class="hint">${ui('Vælg Marker udført eller svar for at afslutte og eventuelt skrive et svar. Planlagte opgaver flyttes til næste dato. Andre opgaver findes under Udførte og kan genåbnes med Genåbn.')}</p>${items.slice(0,200).map(n=>`<article class="taskRow"><div><p>${esc(n.text)}</p>${this.taskOwner(n)}${this.taskSchedule(n)}${this.taskImages(n)}${this.taskHistory(n)}<small>${n.card_id?`${ui('Kort')} ${esc(taskCard(n.card_id)?.number||I18n.text('arkiveret'))}`:ui('Generel')} · ${fmt(n.date)} · ${ui('Opgave')}</small></div><div class="actions">${this.taskDestinationButton(n)}${this.taskButton(n)}${n.territory_helper_diagnostics&&typeof TerritoryHelperUI!=='undefined'?TerritoryHelperUI.reviewButton(n.id):''}${card(n.card_id)?`<button data-action="detail" data-id="${n.card_id}">${ui('Åbn kort')}</button>`:''}<button data-work="edit-note" data-id="${n.id}">${ui('Rediger')}</button><button data-action="delete" data-module="notes" data-id="${n.id}" ${I18n.attribute('aria','Slet opgave')}>${ui('Slet')}</button></div></article>`).join('')||empty(ui('Ingen opgaver i denne visning.'))}<p class="hint">${ui('{count} i alt',{count:items.length})}${items.length>200?` · ${ui('De første 200 vises; afgræns søgningen.')}`:''}. ${ui('Alt gemmes privat på hovedsystemet.')}</p></section>${this.addressTaskPanel()}`;
 },
 taskOwner(n){if(!n.assigned&&!n.assignee_id)return '';const name=(state.task_users||[]).find(u=>u.id===n.assignee_id)?.name;return `<p class="hint taskOwner">${name?ui('Ansvarshavende: {name}',{name}):ui(n.assignee_self?'Du er ansvarshavende':n.assignee_id?'Ansvarshavende: inaktiv eller fjernet bruger':'En ansvarshavende er valgt')}</p>`;},
 taskOwnerField(n){if(n.private_task||!state.profile||!Array.isArray(state.task_users)||!ProfilesUI.has('notes.edit','notes.assign'))return '';const users=state.task_users,missing=n.assignee_id&&!users.some(u=>u.id===n.assignee_id);return `<label for="taskAssignee">${ui('Ansvarshavende (valgfri)')}</label><select id="taskAssignee" name="assignee_id"><option value="" data-ui="Ingen ansvarshavende">${esc(I18n.text('Ingen ansvarshavende'))}</option>${missing?`<option value="${esc(n.assignee_id)}" selected data-ui="Inaktiv eller fjernet bruger">${esc(I18n.text('Inaktiv eller fjernet bruger'))}</option>`:''}${users.map(u=>`<option value="${esc(u.id)}" ${n.assignee_id===u.id?'selected':''}>${esc(u.name)}</option>`).join('')}</select><input type="hidden" name="assignee_before" value="${esc(n.assignee_id||'')}"><p class="hint">${ui('Tildeling giver ingen nye rettigheder. Du skal have ret til opgavetildeling for at ændre den ansvarshavende.')}</p>`;},
 taskImages(note, editable=false){
  if(!note.images?.length)return '';
  return `<div class="taskImages">${note.images.map(image=>{
   const src='/task-image.png?task='+encodeURIComponent(note.id)+'&amp;id='+encodeURIComponent(image.id);
   return `<figure><a href="${src}" target="_blank" rel="noopener" ${I18n.attribute('aria','Åbn opgavebillede: {name}',{name:image.name})}><img src="${src}" loading="lazy" decoding="async" alt="${esc(image.name)}"></a><figcaption>${esc(image.name)}</figcaption>${editable?`<label class="check"><input name="removeImage" type="checkbox" value="${esc(image.id)}"> ${ui('Fjern ved gemning')}</label>`:''}</figure>`;
  }).join('')}</div>`;
 },
 taskImageChanges(form){
  const picker=form.elements?.taskImages;
  const remove=[...(form.querySelectorAll?.('[name=removeImage]:checked')||[])].map(input=>input.value);
  const files=Array.from(picker?.files||[]);
  if(!files.length&&!remove.length)return {};
  const kept=form.querySelectorAll('[name=removeImage]').length-remove.length;
  if(kept+files.length>5)throw Error(I18n.format('Du kan højst vedhæfte {count} billeder til en opgave.',{count:5}));
  if(!files.length)return {attachments:{remove}};
  return this.prepareTaskImages(files).then(add=>({attachments:{add,remove}}));
 },
 async prepareTaskImages(files){
  const images=[];
  for(const file of files){
   if(file.size>12_000_000)throw Error(I18n.text('Vælg PNG- eller JPEG-billeder på højst 12 MB hver.'));
   const png=await PhotoImportUI.png(file,1200);
   if(png.length>2_666_668)throw Error(I18n.text('Et klargjort opgavebillede må højst fylde 2 MB.'));
   images.push({name:file.name.slice(0,150),png});
  }
  return images;
 },
 noteForm(id='',cardId='',followup=null,seed=''){const n=state.notes.find(n=>n.id===id)||{text:followup?I18n.format(followup.text,followup.params):seed,card_id:cardId,task:true,...(followup?{followup_key:followup.key}:{})};openDialog(`<h2>${ui(id?'Rediger opgave':'Ny opgave')}</h2><form data-work-form="note" data-id="${id}"><label>${ui('Tilknytning')}</label><select name="card_id"><option value="" data-ui="Generel · uden distriktskort">${esc(I18n.text('Generel · uden distriktskort'))}</option>${[...state.cards,...(state.archived_cards||[]).filter(c=>c.id===n.card_id)].map(c=>`<option value="${c.id}" ${n.card_id===c.id?'selected':''}>${esc(I18n.text('Kort'))} ${esc(c.number)} · ${esc(c.name)}</option>`).join('')}</select><label>${ui('Tekst')}</label><textarea name="text" maxlength="1000" required>${esc(n.text)}</textarea>${this.taskDestinationField(n)}${this.taskOwnerField(n)}${!n.id&&!n.followup_key&&state.profile&&ProfilesUI.has('notes.edit','notes.assign')?`<label class="check"><input type="checkbox" name="private_task"> ${ui('Privat opgave · kun dig og den ansvarshavende')}</label>`:''}${n.followup_key?`<input type="hidden" name="followup_key" value="${esc(n.followup_key)}"><p class="hint">${ui('Tilknyttet en opfølgning. Opgaven markeres udført særskilt; kort og genprint ændres ikke.')}</p>`:''}${this.recurrenceField(n)}${this.taskHistory(n,false)}${this.taskImages(n,true)}
 <label for="taskImages">${ui('Vedhæft billeder')}</label>
 <input id="taskImages" name="taskImages" type="file" accept="image/png,image/jpeg,.png,.jpg,.jpeg" multiple>
 <p class="hint">${ui('Op til 5 billeder pr. opgave. Vælg PNG eller JPEG. Billederne gemmes sammen med opgaven.')}</p>
 ${formEnd()}</form>`,I18n.language());},

 history(){if(typeof HistoryGrid!=='undefined')return HistoryGrid.render();const q=this.historyQuery.toLowerCase(),cards=[...state.cards,...(state.archived_cards||[])].filter(c=>searchText(c).includes(q)).sort((a,b)=>cmp(a.number,b.number));return `<div class="toolbar"><input data-work-input="history" value="${esc(this.historyQuery)}" data-ui-placeholder="Søg kort, område eller vej" placeholder="Søg kort, område eller vej" data-ui-aria="Søg i korthistorik" aria-label="Søg i korthistorik"></div><section class="panel"><h2><span data-ui="Udleveringer og gennemgange">Udleveringer og gennemgange</span></h2><p class="hint"><span data-ui="Ét kort pr. række. Udlevering, aflevering og gennemgang er forskellige registreringer.">Ét kort pr. række. Udlevering, aflevering og gennemgang er forskellige registreringer.</span></p><div class="tablewrap"><table class="historyTable"><thead><tr><th><span data-ui="Kort / seneste gennemgang">Kort / seneste gennemgang</span></th><th><span data-ui="Udlevering → aflevering · nyeste først">Udlevering → aflevering · nyeste først</span></th></tr></thead><tbody>${cards.slice(0,this.historyLimit).map(c=>{const loans=state.loans.filter(l=>l.card_id===c.id).sort((a,b)=>cmp(b.assigned,a.assigned));return `<tr><td><b>${esc(c.number)} ${esc(c.name)}</b><small>${esc(areaName(c.area_id))}${c.archived?' · '+ui('arkiveret efter sammenlægning'):''}</small><small>${ui('Senest gennemgået')} ${fmt(c.last_completed)}</small>${!c.archived?`<button data-action="detail" data-id="${c.id}"><span data-ui="Åbn kort">Åbn kort</span></button>`:''}</td><td>${loans.slice(0,3).map(l=>this.loanLine(l)).join('')||ui('Ingen udleveringer')}${loans.length>3?`<details><summary>${ui('{count} tidligere udleveringer',{count:loans.length-3})}</summary>${loans.slice(3).map(l=>this.loanLine(l)).join('')}</details>`:''}<details><summary><span data-ui="Alle registrerede gennemgange">Alle registrerede gennemgange</span></summary>${state.completions.filter(e=>e.card_id===c.id).sort((a,b)=>cmp(b.date,a.date)).map(e=>`<p>${fmt(e.date)}${' · '+ui(loans.some(l=>l.id===e.loan_id)?'tilknyttet udlevering':'kendt gennemgang')} <button data-action="delete" data-module="completions" data-id="${e.id}">${ui('Slet gennemgang')}</button></p>`).join('')||ui('Ingen gennemgange registreret.')}</details></td></tr>`;}).join('')}</tbody></table></div>${cards.length>this.historyLimit?'<button data-work="more-history"><span data-ui="Vis 100 flere kort">Vis 100 flere kort</span></button>':''}</section>`;},

 loanLine(l,events=state.completions.filter(e=>e.card_id===l.card_id&&e.loan_id===l.id).sort((a,b)=>cmp(a.date,b.date))){
  const canDelete=(l.returned||!taskCard(l.card_id)?.archived)&&(!state.profile||ProfilesUI.canAction('delete',{module:'loans'}));
  const remove=canDelete?`<button data-action="delete" data-module="loans" data-id="${esc(l.id)}">${ui('Slet udlevering')}</button>`:'';
  return `<div class="historyLoan"><span>${fmt(l.assigned)} → <b>${l.returned?fmt(l.returned):ui('Stadig udleveret')}</b></span><small>${esc(publisherName(l.publisher_id,I18n.text('Ukendt')))}${events.length?' · '+ui('gennemgået')+' '+events.map(e=>fmt(e.date)).join(', '):' · '+ui('ingen gennemgang registreret')}</small><div class="actions"><button data-admin="correct" data-id="${esc(l.id)}"><span data-ui="Ret udlevering">Ret udlevering</span></button>${remove}</div></div>`;
 },

 filters(){const views=state.settings.saved_views||[];return `<div class="savedViews"><label>${ui('Gemte visninger')} <select data-work-select="view"><option value="" data-ui="Vælg visning…">${esc(I18n.text('Vælg visning…'))}</option>${views.map(v=>`<option value="${v.id}">${esc(v.name)}</option>`).join('')}</select></label><button data-work="save-view">${ui('Gem denne visning')}</button></div>`;},
 connectionState:'connected',connectionIssue:false,checkingConnection:false,
 connectionPanel(){const mode=this.connectionState,title=mode==='offline'?'Forbindelsen til hovedsystemet mangler':mode==='checking'?'Kontrollerer forbindelsen…':'Forbindelsen svarer igen',message=mode==='connected'?'Serveren svarer igen. Det bekræfter hverken login eller gemning. Se gemmestatus, og brug Opdater til at kontrollere data, når dine kladder er sikret. Appen genindlæses ikke, og ingen ændring sendes igen automatisk.':'Kontrollér Wi-Fi eller VPN, og vælg Kontrollér forbindelse. Behold appen åben, så dine kladder ikke forsvinder. Hvis det stadig ikke virker, så vent på igangværende gemninger og sikr kladderne privat, før du genindlæser browseren eller genåbner appen fra hjemmeskærmen.';return `<section id="connectionNotice" class="connectionNotice ${mode==='connected'?'restored':''}" role="status" aria-live="polite" ${!this.connectionIssue?'hidden':''}><div><strong>${ui(title)}</strong><p>${ui(message)}</p></div>${mode==='connected'?`<button type="button" class="connectionDismiss" data-work="connection-dismiss" ${I18n.attribute('aria','Luk forbindelsesbesked')} ${I18n.attribute('title','Luk forbindelsesbesked')}>×</button>`:`<button type="button" data-work="connection-check" ${this.checkingConnection?'disabled':''}>${ui('Kontrollér forbindelse')}</button>`}</section>`;},
 paintConnection(){const node=el('connectionNotice');if(node)node.outerHTML=this.connectionPanel();if(typeof SaveStatus!=='undefined')SaveStatus.paint();},
 connectionTimer:null,connectionDelay:2000,connectionBooted:false,
 scheduleConnection(delay){
  if(!this.connectionBooted)return;
  if(this.connectionTimer!==null)clearTimeout(this.connectionTimer);
  this.connectionTimer=setTimeout(()=>{this.connectionTimer=null;this.checkConnection(this.connectionIssue&&this.connectionState!=='connected');},delay);
 },
 connectionChanged(mode){
  const changed=this.connectionState!==mode;this.connectionState=mode;
  if(mode!=='connected')this.connectionIssue=true;
  if(changed)this.paintConnection();
  if(changed&&mode==='offline'&&!this.checkingConnection){this.connectionDelay=2000;this.scheduleConnection(this.connectionDelay);}
 },
 async checkConnection(showProgress=false){
  if(this.checkingConnection)return;
  if(this.connectionTimer!==null){clearTimeout(this.connectionTimer);this.connectionTimer=null;}
  this.checkingConnection=true;
  const wasDisconnected=this.connectionState!=='connected';
  if(showProgress&&this.connectionIssue)this.connectionChanged('checking');
  const controller=typeof AbortController==='function'?new AbortController():null,timer=setTimeout(()=>controller?.abort(),6000);
  try{
   const response=await fetch('/api/ping',{cache:'no-store',...(controller?{signal:controller.signal}:{})});
   this.connectionChanged(response.ok?'connected':'offline');
   if(response.ok&&wasDisconnected&&state?.profile&&typeof ProfilesUI!=='undefined'&&typeof ProfilesUI.poll==='function')void ProfilesUI.poll();
  }catch{this.connectionChanged('offline');}
  finally{
   clearTimeout(timer);this.checkingConnection=false;
   if(this.connectionState==='connected'){this.connectionDelay=2000;this.scheduleConnection(30000);}
   else{this.scheduleConnection(this.connectionDelay);this.connectionDelay=Math.min(30000,this.connectionDelay*2);}
   if(showProgress)this.paintConnection();
  }
 },
 menu(open,returnFocus=false){document.body?.classList.toggle('menuOpen',open);const button=document.querySelector('.mobileMenu');button?.setAttribute?.('aria-expanded',String(open));if(!open&&returnFocus)button?.focus?.();},

 followupItems(includeIgnored=false){
  if(state.profile?.desk_only)return [];
  const results=[],keys=new Set(),cards=new Map((state.cards||[]).map(c=>[c.id,c])),ignoredByKey=new Map((state.followup_ignores||[]).map(r=>[r.key,r]));
  const add=(category,parts,text,extra={})=>{const key=JSON.stringify([category,...parts]);if(!keys.has(key)){keys.add(key);results.push({key,category,text,...extra});}};
  for(const review of state.ib_reviews||[]){
   if(!review.resolved&&cards.has(review.card_id)&&(!state.profile||typeof ProfilesUI==='undefined'||ProfilesUI.has('ib.view')))
    add('ib-review',[review.id],ibReviewLabel('Revidér IB på det fysiske kort','Review DNC on the physical card'),{card:cards.get(review.card_id),ibReview:review});
  }
  for(const task of state.notes||[]){
   if(task.resolved||task.card_id&&!cards.has(task.card_id))continue;
   const key=task.card_id||task.followup_key?.match(/^\["checks","([a-f0-9]{64})","territory-helper"\]$/)?.[1];
   if(!key||task.followup_key!==JSON.stringify(['checks',key,'territory-helper']))continue;
   add('checks',[key,'territory-helper'],'Kontrollér importen fra Territory Helper',{card:cards.get(task.card_id),importTask:task});
  }
  if(!state.profile||typeof ProfilesUI==='undefined'||ProfilesUI.has('geo.view')){
   const addresses=new Map(GeoUI.addresses().map(a=>[a.id,a])),ignored=new Set((state.ignored||[]).map(i=>i.address_id)),owners=new Map();
  for(const c of cards.values())for(const id of new Set(c.address_ids||[])){if(!owners.has(id))owners.set(id,[]);owners.get(id).push(c.id);}
  for(const c of cards.values()){
   const extra={card:c};
   if(state.areas?.length&&!c.area_id&&!(c.geo_polygon?.length>=3))add('checks',[c.id,'area'],'Mangler områdegruppe',extra);
   if(c.temporary&&!c.planned)add('checks',[c.id,'addresses'],'Midlertidigt kort · vejliste mangler',extra);
   if(!c.temporary&&!c.planned&&!c.geo_polygon?.length&&(state.profile||state.settings.onboarding?.answers?.mode!=='desk'))add('checks',[c.id,'boundary'],'Mangler geografisk grænse',extra);
   for(const id of new Set(c.address_ids||[])){
    if(owners.get(id).length>1)add('checks',[c.id,'duplicate',id],'Adresse valgt på flere kort: {address}',{...extra,params:{address:addresses.get(id)?.label||id}});
    if(ignored.has(id))add('checks',[c.id,'ignored',id],'Valgt adresse er også markeret Se bort fra: {address}',{...extra,params:{address:addresses.get(id)?.label||id}});
    if(addresses.get(id)?.retired)add('checks',[c.id,'retired',id],'Adresse på kortet er nedlagt hos DAR: {address}',{...extra,params:{address:addresses.get(id)?.label||id}});
   }
   for(const review of c.coordinate_review||[]){
    const a=(c.imported_addresses||[]).find(a=>a.id===review.id);
    if(a)add('checks',[c.id,'coordinate',review.id],'{address} · {reason}',{...extra,params:{address:[a.road,a.number,a.floor,a.door,a.postcode].filter(Boolean).join(' '),reason:I18n.text(review.reason)}});
   }
   if(c.front_revision)add('reprint',[c.id,'front'],'Kortets forside skal genprintes',{...extra,side:'front'});
   if(c.back_revision)add('reprint',[c.id,'back'],loanFor(c.id)?'Udleveret fysisk kort · print IB-bagsiden igen':'IB-bagsiden skal genprintes',{...extra,side:'back'});
  }
  for(const [first,second] of BoundaryOverlap.collect([...cards.values()])){
   const a=cards.get(first),b=cards.get(second);
   add('checks',['overlap',...[first,second].sort()],'Grænsen overlapper kort {number} · kontrollér begge kort',{card:a,relatedCard:b,params:{number:b.number}});
  }
  for(const change of GeoUI.data.changes||[])add('addresses',[change.id],({new:'Ny adresse',changed:'Ændret adresse',retired:'Udgået adresse'})[change.kind]||'Adresseændring',{change});
  }
  // Reuse the same Danish numeric collation for every comparison in this collection.
  const compare=new Intl.Collator('da',{numeric:true}).compare;
  return results.sort((a,b)=>compare(a.card?.number||'',b.card?.number||'')||compare(a.category,b.category)||compare(a.key,b.key)).map(item=>{const ignoreInfo=ignoredByKey.get(item.key)||null;return {...item,ignoreInfo,ignored:!!ignoreInfo?.ignored,canIgnore:item.category==='checks'&&JSON.parse(item.key)[1]==='overlap'};}).filter(item=>includeIgnored||!item.ignored);
 },
 followupInstruction(item){
  if(item.ibReview)return ibReviewLabel('Åbn IB-bagsiden og kontrollér det fysiske kort. Afslut opfølgningen, når IB er revideret. Indleveringen ændrer ikke IB.','Open the DNC back side and check the physical card. Complete the follow-up once DNC is reviewed. Returning the card does not change DNC.');
  if(item.change)return 'Kontrollér adressen og det viste besøgstal. Vælg Godkend eller Afvis. En godkendt ændring skal bagefter indarbejdes på de berørte kort.';
  if(item.loan)return 'Følg op med kortholderen. Registrér Gennemgået, hvis distriktet er gennemgået, eller Aflever, hvis kortet skal tilbage i kassen.';
  if(item.side)return item.side==='back'&&item.card&&loanFor(item.card.id)?'Kortet er udleveret. Print den rettede IB-bagside, og giv kortholderen besked, hvis oplysningerne kom fra en anden. Bekræft først print, når den nye bagside er på kortet.':'Åbn kortet, kontrollér oplysningerne, og print den viste side. Bekræft først print, når det fysiske kort er klar.';
  if(item.relatedCard)return 'Åbn begge kort, og sammenlign deres grænser. Ret et utilsigtet overlap i korteditoren; der ændres intet automatisk.';
  const kind=JSON.parse(item.key)[2];
  return ({coordinate:'Kontrollér den importerede adresse, hent eventuelt flere lokale adresser, og kør koordinatforslaget igen.',area:'Redigér kortet, vælg en områdegruppe, og gem.',addresses:'Åbn kortet, og tilføj den korrekte vejliste, når den er kendt. Kortnummer og udlån kan bruges imens.',boundary:'Åbn kortets geografiske visning, og tegn den korrekte grænse i korteditoren.',duplicate:'Undersøg begge kort. Vælg hvilket kort adressen hører til på, og ret adressevalget i korteditoren.',ignored:'Kontrollér om adressen skal bruges eller fortsat springes over. Ret adressevalget eller markeringen Se bort fra.',retired:'Kontrollér den nedlagte adresse. Fjern den ikke fra kortet, før ændringen og eventuel IB er gennemgået.'})[kind]||'Åbn kortet, kontrollér forholdet, og gem den relevante rettelse.';
 },
 followupAudit(item){
  if(!item.ignored)return '';
  const event=item.ignoreInfo?.history?.slice(-1)[0],at=event?.at?new Date(event.at):null;
  const date=at&&!Number.isNaN(at.getTime())?at.toLocaleString(I18n.language()==='en'?'en-GB':'da-DK'):'—';
  return `<p class="hint">${ui('Ignoreret af')} ${esc(event?.actor_name||I18n.text('Fælles login / system'))} · ${esc(date)}</p>`;
 },
 followupAction(item){
  if(!item.canIgnore||(typeof ProfilesUI!=='undefined'&&!ProfilesUI.canAction('followup.ignore')))return '';
  return `<button data-work="followup-ignore" data-key="${esc(item.key)}" data-value="${item.ignored?'activate':'ignore'}" data-token="${esc(item.ignoreInfo?.token||'')}">${ui(item.ignored?'Genaktivér':'Se bort fra')}</button>`;
 },
 ibReviewControls(item){
  if(!item.ibReview||(state.profile&&typeof ProfilesUI!=='undefined'&&!ProfilesUI.canAction('ib.review.resolve')))return '';
  const cardId=esc(item.card.id),reviewId=esc(item.ibReview.id);
  return '<button data-work="ib-review-open" data-id="'+cardId+'">'+ibReviewLabel('Åbn IB-redigering','Open DNC editor')+'</button><button data-work="ib-review-resolve" data-id="'+reviewId+'">'+ibReviewLabel('Afslut IB-opfølgning','Complete DNC follow-up')+'</button>';
 },
 followupRow(item){
  const c=item.card,change=item.change,label=change&&(change.after.label||[change.after.road,change.after.number].join(' '));
  return `<article class="line followupRow" data-followup="${esc(item.key)}" data-category="${item.category}"><div>${c?`<strong>${ui('Kort')} ${esc(c.number)}</strong><small>${esc(c.name||'')}</small>`:`<strong>${esc(label||I18n.text('Territory Helper'))}</strong>`}<p><strong>${ui(item.text,item.params)}</strong></p>${this.taskOwner((state.notes||[]).find(n=>n.followup_key===item.key)||{})}${item.importTask?`<p style="white-space:pre-wrap">${esc(item.importTask.text)}</p>${typeof TerritoryHelperUI==='undefined'?'':TerritoryHelperUI.taskDiagnostics(item.importTask)+TerritoryHelperUI.reviewButton(item.importTask.id)}`:''}<p class="hint"><b>${ui('Næste skridt:')}</b> ${ui(this.followupInstruction(item))}</p>${this.followupAudit(item)}${item.loan?`<small>${esc(publisherName(item.loan.publisher_id))} · ${ui('Udleveret')} ${fmt(item.loan.assigned)}</small>`:''}${change?.before?`<small>${ui('Før:')} ${esc(change.before.label)} · ${ui('{count} besøg',{count:change.before.count})}<br>${ui('Efter:')} ${esc(label)} · ${ui('{count} besøg',{count:change.after.count})}</small>`:''}</div><div class="actions">${this.ibReviewControls(item)}${c&&!item.ibReview&&!item.side&&!change&&!item.importTask?`<button class="primary" data-action="detail" data-id="${esc(c.id)}">${ui('Åbn kort')}</button>`:''}${!item.ibReview&&!item.importTask&&Array.isArray(state.task_users)&&ProfilesUI.has('notes.view','notes.edit','users.manage')?`<button data-work="followup-task" data-key="${esc(item.key)}">${ui((state.notes||[]).some(n=>n.followup_key===item.key)?'Åbn tilknyttet opgave':'Opret opgave med ansvarshavende')}</button>`:''}${c&&(item.ibReview||item.side||change||item.importTask)?`<button data-action="detail" data-id="${esc(c.id)}">${ui('Åbn kort')}</button>`:''}${item.relatedCard?`<button data-action="detail" data-id="${esc(item.relatedCard.id)}">${ui('Åbn kort {number}',{number:item.relatedCard.number})}</button>`:''}${item.side?`<button data-action="print-options" data-id="${esc(c.id)}" data-side="${item.side}">${ui(item.side==='front'?'Print forside':'Print bagside')}</button><button data-action="approve" data-id="${esc(c.id)}" data-side="${item.side}">${ui(item.side==='front'?'Bekræft, at forsiden er printet':'Bekræft, at IB-bagsiden er printet')}</button>`:''}${change?`${this.addressReviewButtons(change)}`:''}${this.followupAction(item)}</div></article>`;
 },

 async previewOutsideChanges(){
  if(this.outsideBusy||this.followupFilter!=='addresses')return;
  if(typeof ProfilesUI!=='undefined'&&!ProfilesUI.canAction('address.change.outside.preview'))throw Error(I18n.text('Du har ikke rettighed til denne handling.'));
  const origin=page,generation=openDialog.generation,sequence=++this.outsidePreviewSequence;
  this.outsideBusy=true;
  try{
   const response=await(await api('/api/mutate',{action:'address.change.outside.preview',data:{}})).json();
   if(page!==origin||this.followupFilter!=='addresses'||generation!==openDialog.generation||sequence!==this.outsidePreviewSequence)return;
   const preview=response.result;
   if(!preview||typeof preview.count!=='number'||typeof preview.expected!=='string')throw Error(I18n.text('Forhåndsvisningen kunne ikke kontrolleres. Prøv igen.'));
   this.outsideReview=preview;
   const examples=preview.examples.map(a=>'<div>'+esc(a.label)+' <small>'+ui(({new:'Ny adresse',changed:'Ændret adresse',retired:'Udgået adresse'})[a.kind]||'Adresseændring')+'</small></div>').join('')||'<p class="hint">'+ui('Ingen adresseændringer uden for grænsen.')+'</p>';
   const list='<details><summary>'+ui('Se adresserne, der afvises ({count})',{count:preview.count})+'</summary><div class="geoSelectedList">'+examples+'</div>'+(preview.count>preview.examples.length?'<p class="hint">'+ui('Kun de første {count} vises i listen.',{count:preview.examples.length})+'</p>':'')+'</details>';
   openDialog('<h2>'+ui('Afvis adresser uden for distriktsgrænsen')+'</h2><p><strong>'+ui('{count} adresseændringer ligger sikkert uden for den gemte samlede distriktsgrænse.',{count:preview.count})+'</strong></p><p class="hint">'+ui('Kun afventende adresseændringer afvises. Eksisterende adresser, kort, udleveringer og IB ændres ikke. Adresser på selve grænsen beholdes.')+'</p><p class="hint">'+ui('{count} ændringer med tidligere placering indenfor grænsen beholdes til manuel gennemgang.',{count:preview.protected})+' '+ui('{count} ændringer uden sikre koordinater beholdes til manuel gennemgang.',{count:preview.uncertain})+'</p>'+list+'<label for="outsideConfirm">'+ui('Skriv AFVIS UDENFOR for at bekræfte.')+'</label><input id="outsideConfirm" autocomplete="off" spellcheck="false" maxlength="20"><div id="formError" class="formError" role="alert"></div><div class="actions"><button class="danger" data-work="reject-outside-apply" '+(preview.count?'':'disabled')+'>'+ui('Afvis {count} adresseændringer',{count:preview.count})+'</button><button data-action="close">'+ui('Annuller')+'</button></div>',I18n.language());
   this.outsideReviewContext={page:origin,generation:openDialog.generation};
  }finally{this.outsideBusy=false;}
 },
 async rejectOutsideChanges(){
  const preview=this.outsideReview,context=this.outsideReviewContext;
  if(this.outsideBusy||!preview||!context||page!==context.page||openDialog.generation!==context.generation||!el('dialog').open)return;
  if(typeof ProfilesUI!=='undefined'&&!ProfilesUI.canAction('address.change.outside.reject'))throw Error(I18n.text('Du har ikke rettighed til denne handling.'));
  if(el('outsideConfirm')?.value!=='AFVIS UDENFOR')throw Error(I18n.text('Skriv AFVIS UDENFOR for at bekræfte.'));
  this.outsideBusy=true;
  try{
   await mutate('address.change.outside.reject',{expected:preview.expected,confirm:'AFVIS UDENFOR'},{message:'Adresseændringer uden for grænsen er afvist'});
   if(this.outsideReview===preview){this.outsideReview=null;this.outsideReviewContext=null;}
   const origin=page,generation=openDialog.generation;
   await GeoUI.load();
   if(page===origin&&generation===openDialog.generation&&!el('dialog').open)render();
  }finally{this.outsideBusy=false;}
 },
 followupFiltersExpanded:false,
 toggleFollowupFilters(){
  const button=el('followupMoreButton'),panel=el('followupExtraFilters');
  if(!button||!panel)return;
  this.followupFiltersExpanded=!this.followupFiltersExpanded;
  button.setAttribute('aria-expanded',String(this.followupFiltersExpanded));
  panel.classList.toggle('is-open',this.followupFiltersExpanded);
 },
 followups(){
  if(this.followupFilter==='loans')this.followupFilter='all';
  const allItems=this.followupItems(true),items=allItems.filter(r=>!r.ignored),q=(this.followupQuery||'').trim().toLocaleLowerCase(),tabs=[['all','Alle'],['ib-review',ibReviewLabel('Revidér IB','Review DNC')],...(!state.profile||typeof ProfilesUI==='undefined'||ProfilesUI.has('geo.view')?[['checks','Kortkontrol'],['reprint','Genprint'],['addresses','Adresseændringer'],['ignored','Ignorerede']]:[])],visible=(this.followupFilter==='ignored'?allItems.filter(r=>r.ignored):items).filter(r=>(this.followupFilter==='all'||this.followupFilter==='ignored'||r.category===this.followupFilter)&&[r.card?.number,r.card?.name,r.relatedCard?.number,r.relatedCard?.name,I18n.format(r.text,r.params),r.change?.before?.label,r.change?.after?.label,r.loan&&publisherName(r.loan.publisher_id)].join(' ').toLocaleLowerCase().includes(q));
  const tabButton=([key,label])=>`<button type="button" data-work="followup-filter" data-value="${key}" class="${this.followupFilter===key?'active':''}" aria-pressed="${this.followupFilter===key}">${ui(label)} · ${key==='ignored'?allItems.filter(r=>r.ignored).length:items.filter(r=>key==='all'||r.category===key).length}</button>`;
  const activeExtra=tabs.find(([key])=>key!=='all'&&key===this.followupFilter);
  return `<div class="followupFilterLayout"><div class="tabs followupTabs">${tabButton(tabs[0])}<button type="button" id="followupMoreButton" data-work="toggle-followup-filters" aria-expanded="${this.followupFiltersExpanded}" aria-controls="followupExtraFilters"><span>${ui('… Mere')}${activeExtra?' · '+ui(activeExtra[1]):''}</span><span aria-hidden="true" class="followupMoreChevron">⌄</span></button><div id="followupExtraFilters" class="followupExtraFilters${this.followupFiltersExpanded?' is-open':''}">${tabs.slice(1).map(tabButton).join('')}</div></div></div><div class="toolbar"><input data-work-input="followups" value="${esc(this.followupQuery||'')}" ${I18n.attribute('placeholder','Søg kort, adresse eller opfølgning')} ${I18n.attribute('aria','Søg opfølgninger')}>${this.followupFilter!=='all'||this.followupQuery?`<button type="button" data-work="reset-followup-filters">${ui('Nulstil filtre')}</button>`:''}</div><section class="panel"><p class="hint">${ui('Hvert punkt tæller for sig. Forside og bagside vises hver for sig; bekræft først print af en side, når den er kontrolleret og printet.')}</p>${['all','checks'].includes(this.followupFilter)&&items.some(r=>r.canIgnore)&&(typeof ProfilesUI==='undefined'||ProfilesUI.canAction('followup.ignore'))?`<div class="actions"><button data-work="followup-ignore-all" ${this.followupBusy?'disabled':''}>${ui('Se bort fra alle overlappende adresser')}</button><span class="hint">${ui('Kun kortoverlap ignoreres; dobbeltregistrerede adresser skal stadig kontrolleres.')}</span></div>`:''}${this.followupFilter==='reprint'?`<div class="actions"><button data-action="print-revisions" data-side="front" ${!items.some(r=>r.side==='front')?'disabled':''}>${ui('Print ændrede forsider')}</button><button data-action="print-revisions" data-side="back" ${!items.some(r=>r.side==='back')?'disabled':''}>${ui('Print ændrede bagsider')}</button></div>`:''}${this.followupFilter==='addresses'?'<div class="actions"><button data-work="reject-outside-preview" '+(!GeoUI.data.main_boundary||!items.some(r=>r.category==='addresses')||(typeof ProfilesUI!=='undefined'&&!ProfilesUI.canAction('address.change.outside.preview'))?'disabled':'')+'>'+ui('Afvis alle adresser uden for distriktsgrænsen')+'</button></div>'+(!GeoUI.data.main_boundary?'<p class="hint">'+ui('Gem den samlede distriktsgrænse før du afviser adresseændringer.')+'</p>':''):''}<p data-followup-count>${ui('Til opfølgning: {count}',{count:visible.length})}</p>${visible.slice(0,this.followupLimit).map(r=>this.followupRow(r)).join('')||empty(ui('Ingen punkter i denne visning.'))}${visible.length>this.followupLimit?`<button data-work="more-followups">${ui('Vis flere')}</button>`:''}</section>${!state.profile||typeof ProfilesUI==='undefined'||ProfilesUI.has('geo.view')?`<p class="hint">${ui('Kortkontrol ændrer ikke dine kort. Adresseændringer kræver særskilt godkendelse og skal derefter indarbejdes på relevante kort.')}</p><button data-work="missing">${ui('Vis adresser uden kort')}</button>`:''}`;
 },
 async openFollowups(filter='all',key=''){
  const allowed=()=>typeof ProfilesUI==='undefined'||ProfilesUI.pageAllowed('Opfølgninger');
  const geoAllowed=()=>!state.profile||typeof ProfilesUI==='undefined'||ProfilesUI.has('geo.view');
  if(!allowed()||!SettingsViewDrafts.canLeave())return;
  await closeRequested();if(el('dialog').open||!allowed())return;
  if(page==='Kortopsætning'&&!GeoUI.canLeave())return;
  const origin=page,generation=openDialog.generation,profile=state.profile?.user?.id;
  const request={};this.followupOpenRequest=request;
  const current=()=>this.followupOpenRequest===request&&origin===page&&generation===openDialog.generation&&!el('dialog').open&&profile===state.profile?.user?.id&&allowed();
  this.followupOpenFeedback?.remove();this.followupOpenFeedback=null;
  if(geoAllowed()){
   const feedback=document.createElement('div');this.followupOpenFeedback=feedback;
   const dismiss=()=>{feedback.remove();if(this.followupOpenFeedback===feedback)this.followupOpenFeedback=null;};
   feedback.className='dialogSaveProgress';feedback.dataset.followupOpenFeedback='loading';
   feedback.setAttribute('role','status');feedback.setAttribute('aria-atomic','true');
   el('app').prepend(feedback);feedback.innerHTML=ui('Indlæser opfølgninger…');
   try{await GeoUI.load();}
   catch{
    if(!current()||!geoAllowed()||!feedback.isConnected){dismiss();return;}
    feedback.className='panel';feedback.dataset.followupOpenFeedback='error';feedback.removeAttribute('role');
    feedback.innerHTML=`<p role="alert">${ui('Opfølgninger kunne ikke indlæses.')}</p><button type="button">${ui('Prøv igen')}</button>`;
    feedback.querySelector('button').addEventListener('click',()=>{if(current())void this.openFollowups(filter);});
    return;
   }
   const stillMounted=feedback.isConnected;dismiss();
   if(!stillMounted||!geoAllowed())return;
  }
  if(!current())return;
  this.remember();this.followupFilter=filter;this.followupQuery='';this.followupLimit=100;GeoUI.dirty=false;page='Opfølgninger';this.menu(false);
  if(key){
   const index=this.followupItems().filter(item=>item.category===filter).findIndex(item=>item.key===key);
   if(index>=0)this.followupLimit=Math.max(100,index+1);
  }
  render();
  if(key){
   const row=[...(el('app')?.querySelectorAll('[data-followup]')||[])].find(el=>el.dataset.followup===key);
   if(!row){toast('Den tilknyttede opfølgning er ikke længere åben.');return;}
   window.requestAnimationFrame(()=>{
    if(!row.isConnected)return;
    row.querySelector('button:not(:disabled)')?.focus({preventScroll:true});
    row.scrollIntoView({block:'center'});
   });
  }
 },
 followupsSummary(){const loaded=(typeof GeoUI!=='undefined'&&GeoUI.loaded)||!!state?.ib_reviews?.length||!!(state?.profile&&typeof ProfilesUI!=='undefined'&&!ProfilesUI.has('geo.view')),items=loaded?this.followupItems():[];return `<section class="panel dashboardAttention"><span class="eyebrow">${ui('NÆSTE SKRIDT')}</span><h3>${ui('Opfølgninger')}</h3><p class="hint">${ui('Kortkontrol, genprint og adresseændringer samlet ét sted. For gamle udleveringer findes under Forkyndere.')}</p>${loaded?`<p><b>${ui('Til opfølgning: {count}',{count:items.length})}</b></p>${items.slice(0,3).map(r=>`<button class="attentionCard" data-work="followups" data-value="${r.category}"><span>${r.card?`${ui('Kort')} ${esc(r.card.number)}`:esc(r.change.after.label||'')}<small>${ui(r.text,r.params)}</small></span><span aria-hidden="true">→</span></button>`).join('')}`:''}<button class="attentionLink" data-work="followups">${ui('Åbn opfølgninger →')}</button></section>`;},
 settingsGroups(){
  const allowed=k=>typeof ProfilesUI==='undefined'||ProfilesUI.settingsAllowed(k);
  return [
   ['work','Dagligt arbejde',[
    ['general','Menighedstilpasning'],['areas','Områder'],['printing','Printprofiler'],
    ...(typeof DeskScheduleUI!=='undefined'&&state.desk_schedule?.can_configure?[['schedule','Vagtplan']]:[]),
   ]],
   ['system','Data og forbindelser',[['connections','Forbindelser'],['import','Import'],['data','Backup, eksport og historik']]],
   ['administration','Adgang og aktivitet',[
    ...(typeof ProfilesUI!=='undefined'?[['users','Brugere og roller']]:[]),
    ...(typeof UsageStatsUI!=='undefined'?[['usage','Brugsstatistik']]:[]),
   ]],
  ].map(([key,title,tabs])=>[key,title,tabs.filter(([tab])=>allowed(tab))]).filter(([, ,tabs])=>tabs.length);
 },
 settingsTabs(){return this.settingsGroups().flatMap(([, ,tabs])=>tabs);},
 normalizeSettingsSection(){
  if(Navigation.settingsSection==='sharing')Navigation.settingsSection='connections';
  const tabs=this.settingsTabs();
  if(!tabs.some(([k])=>k===Navigation.settingsSection))Navigation.settingsSection=tabs[0]?.[0]||'general';
 },
 settingsNav(){
  const button=([k,t])=>`<button type="button" data-work="settings-tab" data-value="${k}" class="${Navigation.settingsSection===k?'active':''}" ${Navigation.settingsSection===k?'aria-current="page"':''}>${ui(t)}</button>`;
  const groups=this.settingsGroups().map(([key,title,tabs])=>`
   <div class="settingsNavGroup" role="group" aria-labelledby="settings-group-${key}">
    <span class="settingsNavLabel" id="settings-group-${key}">${ui(title)}</span>
    <div class="settingsSectionTabs">${tabs.map(button).join('')}</div>
   </div>`).join('');
  return `<nav class="settingsSectionNav" ${I18n.attribute('aria','Indstillinger')}>${groups}</nav>`;
 },
 async inspect(kind){if(!['checks','addressChanges'].includes(kind))return;const generation=openDialog.generation,origin=page;if(kind==='addressChanges'||!GeoUI.loaded)await GeoUI.load();if(openDialog.generation!==generation||page!==origin)return;openDialog(this[kind](),I18n.language());},
 tools(){return `<div class="toolbar compactTools"><button data-work="editor">${ui("Rediger distriktskort")}</button><button data-work="boundary">${ui("Samlet distriktsgrænse")}</button></div>`;},
 checks(){return this.followups();},
 addressReviewButtons(change){
  const attributes=`data-id="${esc(change.id)}" data-expected="${esc(change.review_token)}"`;
  return `<button data-work="accept-address" ${attributes}>${ui('Godkend')}</button> <button data-work="reject-address" ${attributes}>${ui('Afvis')}</button>`;
 },
 addressChanges(){const changes=GeoUI.data.changes||[];return `<section class="panel"><h2>${ui("Adresseændringer til kontrol")}</h2><p class="hint">${ui("Nye, ændrede og udgåede adresser fra adresseopdateringer. Eksisterende distriktskort ændres ikke automatisk; godkendte adresseændringer skal efterfølgende indarbejdes i relevante kort.")}</p>${changes.slice(0,150).map(c=>`<div class="line"><div><b>${esc(c.after.label||c.after.road+' '+c.after.number)}</b><small>${ui(({new:'Ny adresse',changed:'Ændret adresse',retired:'Udgået adresse'})[c.kind]||'Adresseændring')} · ${fmt(c.at.slice(0,10))}</small>${c.before?`<p class="hint">${ui('Før:')} ${esc(c.before.label)} · ${ui('{count} besøg',{count:c.before.count})}<br>${ui('Efter:')} ${esc(c.after.label)} · ${ui('{count} besøg',{count:c.after.count})}${c.after.retired?' · '+ui('udgået'):''}</p>`:''}</div><div>${this.addressReviewButtons(c)}</div></div>`).join('')||empty(ui('Ingen adresseændringer afventer kontrol.'))}<p class="hint">${ui('{count} ændringer',{count:changes.length})}${changes.length>150?' · '+ui('de første 150 vises'):''}</p></section>`;},
 activity(){const lang=I18n.language(),t=(da,en)=>lang==='en'?en:da;return `<section class="panel"><div class="between"><h2>${ui('Ændringshistorik')}</h2><button data-work="activity">${ui('Opdater')}</button></div><p class="hint">${t('Seneste 200 handlinger. Historiske værdier vises kun, når de er registreret. Følsomt indhold kopieres ikke til historikken.','Latest 200 actions. Historical values are shown only when recorded. Sensitive content is not copied into the activity history.')}</p><label for="activitySearch">${t('Søg i ændringshistorik','Search activity history')}</label><input id="activitySearch" type="search" autocomplete="off"><div id="activityResults">${ActivityView.render(this.activityData,{lang,current:state,compact:true,has:(...rights)=>ProfilesUI.has(...rights)})||empty(ui('Ingen handlinger endnu.'))}</div></section>`;},
 retainedSplitNumber(source,draft){
  return `<label for="retainedSplitNumber">${ui('Kortnummer på historikkortet')}</label><input id="retainedSplitNumber" name="retained_number" maxlength="30" autocomplete="off" placeholder="${esc(source.number)}" value="${esc(draft?.retained_number||'')}"><p class="hint">${ui('Lad feltet stå tomt for at beholde nummeret. Udleveringer og noter følger historikkortet.')}</p>`;
 },
 multiSplitForm(id,draft=null,suggestedCount=3){
  const c=card(id);if(!c||loanFor(id)||c.in_folder)throw Error('Aflever kortene før opdeling eller sammenlægning.');
  this.restructure=null;this.restructureContext=null;
  const count=draft?.new_cards?.length+1||Math.max(3,Math.min(MULTI_SPLIT_MAX,suggestedCount));
  const fields=Array.from({length:MULTI_SPLIT_MAX-1},(_,i)=>{const r=draft?.new_cards?.[i]||{},area=r.area_id??c.area_id??'',kind=r.kind||c.kind||'Ukendt',color=r.map_color||cardColor(c);return `<fieldset data-multi-card="${i}" ${i>=count-1?'hidden disabled':''}><legend>${ui('Nyt kort')} ${i+1}</legend><label for="multiSplitNumber${i}">${ui('Distriktsnummer')}</label><input id="multiSplitNumber${i}" name="number" maxlength="30" value="${esc(r.number||'')}">${this.splitNumberLookup()}<label for="multiSplitName${i}">${ui('Distriktsnavn (valgfrit)')}</label><input id="multiSplitName${i}" name="name" maxlength="100" value="${esc(r.name||'')}"><label>${ui('Internt nummer · bogstaver og tal (valgfrit)')}</label><input name="internal_number" maxlength="30" pattern="[A-Za-z0-9]*" value="${esc(r.internal_number||'')}"><label>${ui('Internt distriktskortnavn · valgfrit')}</label><input name="internal_name" maxlength="160" value="${esc(r.internal_name||'')}"><label>${ui('Område')}</label><select name="area_id">${areaOptions(area)}</select><label>${ui('Distriktstype')}</label><select name="kind">${['Ukendt','By','Land'].map(v=>`<option value="${v}" ${kind===v?'selected':''}>${esc(I18n.text(v))}</option>`).join('')}</select><label>${ui('Farve på kortets grænse')}</label><input type="color" name="map_color" value="${esc(color)}"><label class="check"><input name="planned" type="checkbox" ${r.planned?'checked':''}> ${ui('Distriktskort under opbygning')}</label></fieldset>`;}).join('');
  openDialog(`<h2>${ui('Opdel i 3–20 kort')}</h2>${this.splitSteps(0)}<p>${ui('Det største af de foreslåede kort beholder som udgangspunkt det oprindelige kortnummer. Gennemgangsdatoer kopieres til alle nye kort. Angiv numre og indstillinger for de øvrige kort.')}</p><p class="hint">${I18n.language()==='en'?'You can preview without card numbers. Add them before final confirmation.':'Se opdelingen uden kortnumre. Angiv dem inden den endelige bekræftelse.'}</p><form data-work-form="multi-split" data-mode="multi_split" data-source="${esc(id)}">${this.retainedSplitNumber(c,draft)}<label for="multiSplitCount">${ui('Samlet antal kort')}</label><select id="multiSplitCount" name="count">${Array.from({length:MULTI_SPLIT_MAX-2},(_,i)=>`<option value="${i+3}" ${count===i+3?'selected':''}>${i+3}</option>`).join('')}</select><details><summary>${ui('Flere kortindstillinger')}</summary>${fields}</details>${formEnd('Vis ændringen først')}</form>`,I18n.language());
 },
 reviseMultiSplit(){
  const p=this.restructure,c=this.restructureContext;
  if(this.restructureBusy||p?.mode!=='multi_split'||!c||c.page!==page||c.generation!==openDialog.generation||c.revision!==state.revision||!el('dialog').open)throw Error('Kontrollen er ikke længere gyldig. Åbn og kontrollér ændringen igen.');
  this.multiSplitForm(p.ids[0],p);
 },
 restructureForm(mode,id,draft=null){const c=card(id);this.restructure=null;this.restructureContext=null;openDialog(`<h2>${ui(mode==='split'?'Opdel distriktskort':'Sammenlæg distriktskort')}</h2><p class="notice">${ui('Ingen ændring foretages, før du har set en forhåndsvisning og skrevet en ekstra bekræftelse. Udleverede kort skal afleveres først.')}</p><form data-work-form="restructure" data-mode="${mode}" data-source="${id||''}">${mode==='split'?this.retainedSplitNumber(c,draft):''}${mode==='merge'?`<label>${ui('Vælg 2–20 færdige kort')}</label><select name="ids" multiple size="7">${state.cards.filter(c=>!c.temporary&&!loanFor(c.id)).map(c=>`<option value="${c.id}" ${c.id===id?'selected':''}>${esc(c.number)} · ${esc(c.name)}</option>`).join('')}</select>`:`<p>${ui('Kort {number} · vælg adresser til det nye kort',{number:c?.number})}</p><button type="button" data-work="open-multi-split" data-id="${esc(id)}">${ui('Opdel i 3–20 kort')}</button><input data-work-input="split-search" ${I18n.attribute('placeholder','Find vej eller husnummer')} ${I18n.attribute('aria','Find adresse til opdeling')}><div class="settingsSection"><label for="splitDesiredVisits">${ui('Ønsket antal besøg på det nye kort')}</label><input id="splitDesiredVisits" type="number" min="1" max="1000" step="1" value="${Math.max(1,Math.min(1000,Math.round((c?.geo_addresses||[]).reduce((sum,a)=>sum+(a.count||0),0)/2)))}"><button type="button" data-work="split-alternatives">${ui('Find alternative opdelinger')}</button><div id="splitAlternatives"></div><p id="splitLiveCounts" role="status"></p></div><div id="splitHousePicker"></div><div class="splitAddresses">${(c?.geo_addresses||[]).map(a=>`<label class="check" data-split-label><input type="checkbox" name="address_ids" value="${esc(a.id)}"> ${esc(a.label||a.road+' '+a.number)}</label>`).join('')}</div>`}<label for="restructureCardNumber">${ui(mode==='split'?'Distriktsnummer':'Nyt kortnummer')}</label><input id="restructureCardNumber" name="number" required maxlength="30">${mode==='split'?this.splitNumberLookup():''}<label for="restructureCardName">${ui(mode==='split'?'Distriktsnavn (valgfrit)':'Navn på det nye kort')}</label><input id="restructureCardName" name="name" maxlength="100"><label>${ui('Internt nummer · bogstaver og tal (valgfrit)')}</label><input name="internal_number" maxlength="30" pattern="[A-Za-z0-9]*"><label>${ui('Internt distriktskortnavn · valgfrit')}</label><input name="internal_name" maxlength="160"><div class="twocol"><div><label>${ui('Område')}</label><select name="area_id">${areaOptions(c?.area_id||'')}</select></div><div><label>${ui('Distriktstype')}</label><select name="kind">${['Ukendt','By','Land'].map(v=>`<option value="${v}" ${c?.kind===v?'selected':''}>${esc(I18n.text(v))}</option>`).join('')}</select></div></div><label>${ui('Farve på kortets grænse')}</label><input type="color" name="map_color" value="${cardColor(c||{})}"><label class="check"><input name="planned" type="checkbox"> ${ui('Distriktskort under opbygning')}</label>${formEnd('Vis ændringen først')}</form>`,I18n.language());
  if(draft){const form=el('dialog').querySelector('[data-work-form=restructure]'),selected=new Set(draft.address_ids);if(mode==='split'&&form.elements.retained_number)form.elements.retained_number.value=draft.retained_number||'';for(const field of ['number','name','internal_number','internal_name','area_id','kind','map_color'])if(draft[field]!==undefined&&form.elements[field])form.elements[field].value=draft[field];form.elements.planned.checked=!!draft.planned;for(const input of form.querySelectorAll('input[name=address_ids]'))input.checked=selected.has(input.value);if(typeof FormDrafts!=='undefined')FormDrafts.capture(form);}
  if(mode==='split'){const form=el('dialog').querySelector('[data-work-form=restructure]');this.wireSplitHousePicker(form);this.splitCounts(form);}
 },
 wireSplitHousePicker(form){
  const source=card(form.dataset.source),poly=source?.geo_polygon,rows=(source?.geo_addresses||[]).filter(a=>Number.isFinite(a.lng)&&Number.isFinite(a.lat)),node=el('splitHousePicker');
  if(!node||!poly?.length||!rows.length)return;
  const frame=this.splitMapFrame(poly),groups=new Map();
  for(const a of rows){const k=a.lng+','+a.lat;if(!groups.has(k))groups.set(k,[]);groups.get(k).push(a);}
  const houses=[...groups.values()],dots=houses.map((g,i)=>`<circle data-split-house="${i}" cx="${frame.x([g[0].lng,g[0].lat])}" cy="${frame.y([g[0].lng,g[0].lat])}" r="5" stroke="white" stroke-width="1.2" tabindex="0" role="button" aria-label="${esc(g.map(a=>a.label||a.road+' '+a.number).join(' / '))}" style="cursor:pointer"/>`).join('');
  node.innerHTML=`<p class="hint">${ui('Klik på et hus for at vælge eller fravælge det på det nye kort.')}</p><svg id="splitHouseMap" viewBox="0 0 300 300" width="100%" style="max-height:340px;display:block;touch-action:none" role="group" aria-label="${esc(I18n.text('Vælg adresser på kortet'))}"><g id="splitHouseTiles"></g><polygon points="${frame.shape(poly)}" fill="#658ca7" fill-opacity=".08" stroke="#658ca7" stroke-width="2"/>${dots}</svg>${this.splitMapControls('splitHouseZoom')}${this.splitBackgroundOptions('splitHouseBackground')}<p class="hint">© <a href="https://www.openstreetmap.org/copyright" target="_blank" rel="noopener">OpenStreetMap</a></p>`;
  const svg=el('splitHouseMap'),viewport=this.splitViewport(svg,frame,el('splitHouseBackground'),el('splitHouseTiles'));this.wireSplitControls('splitHouseZoom',viewport);
  const select=e=>{const marker=e.target.closest('[data-split-house]');if(!marker)return;const g=houses[Number(marker.dataset.splitHouse)],inputs=[...form.querySelectorAll('input[name=address_ids]')],input=inputs.find(n=>n.value===g[0].id);if(!input)return;input.checked=!input.checked;input.dispatchEvent(new Event('change',{bubbles:true}));};
  svg.addEventListener('click',select);svg.addEventListener('keydown',e=>{if(['Enter',' '].includes(e.key)&&e.target.closest('[data-split-house]')){e.preventDefault();select(e);}});
  form.splitHousePaint=selected=>{for(const marker of svg.querySelectorAll('[data-split-house]')){const g=houses[Number(marker.dataset.splitHouse)],active=g.every(a=>selected.has(a.id));marker.setAttribute('fill',active?'#d18b35':'#658ca7');marker.setAttribute('aria-pressed',String(active));}};
 },
 splitCounts(form){
  if(!form||form.dataset.mode!=='split')return;
  const source=card(form.dataset.source),selected=new Set([...form.querySelectorAll('input[name=address_ids]:checked')].map(n=>n.value)),rows=source?.geo_addresses||[];
  const count=rows.filter(a=>selected.has(a.id)).reduce((sum,a)=>sum+(a.count||0),0),total=rows.reduce((sum,a)=>sum+(a.count||0),0),node=el('splitLiveCounts');
  if(node)node.textContent=I18n.format('Valgt: {count} besøg · tilbage: {remaining}',{count,remaining:total-count});
  form.splitHousePaint?.(selected);
 },
 findSplitAlternatives(){
  const form=el('dialog').querySelector('[data-work-form=restructure][data-mode=split]'),source=form&&card(form.dataset.source),limit=Number(el('splitDesiredVisits')?.value);
  if(!source||!Number.isInteger(limit)||limit<1||limit>1000)throw Error('Vælg et helt antal fra 1 til 1.000.');
  const rows=source.geo_addresses||[],choices=SplitSuggestions.alternatives(rows,limit),total=rows.reduce((sum,a)=>sum+a.count,0);
  this.splitChoices={form,revision:state.revision,choices};
  el('splitAlternatives').innerHTML=choices.length?choices.map((choice,i)=>`<button type="button" data-work="pick-split-alternative" data-value="${i}">${ui('Forslag {number}: {count} / {remaining} besøg',{number:i+1,count:choice.count,remaining:total-choice.count})}</button>`).join(''):`<p class="hint">${ui('Ingen yderligere opdelinger fundet.')}</p>`;
 },
 pickSplitAlternative(index){
  const entry=this.splitChoices,form=el('dialog').querySelector('[data-work-form=restructure][data-mode=split]');
  if(!entry||entry.form!==form||entry.revision!==state.revision||!entry.choices[index])throw Error('Kontrollen er ikke længere gyldig. Åbn og kontrollér ændringen igen.');
  const selected=new Set(entry.choices[index].units.map(a=>a.id));for(const input of form.querySelectorAll('input[name=address_ids]'))input.checked=selected.has(input.value);
  this.splitCounts(form);
 },
 runtimePanel(){const n=state.runtime_status;if(!n?.available)return '';const value=n.value,labels={idle:'LTM svarer',working:'Adressekontrol arbejder',waiting:'Planlagt ventetid',error:'Gentagne afbrydelser',unresponsive:'Vedvarende svarproblemer',pressure:'Vedvarende ressourcepres',unknown:'Ressourcemåling ikke tilgængelig',stopped:'Stoppet'};const url='https://github.com/Bib007/LTM-Local-Territory-Manager/blob/v'+encodeURIComponent(state.version)+'/homeassistant/ltm-status.yaml';return `<section id="runtimePanel"><h3><span data-ui="Drift og beskeder i Home Assistant">Drift og beskeder i Home Assistant</span></h3><p><b>${ui(labels[value?.state]||'Afventer første måling')}</b>${n.delivery_failed?' · '+ui('Status kunne ikke afleveres til Home Assistant.'):''}</p><p class="hint"><span data-ui="Målingen dækker LTM&#x27;s svar, automatisk adressekontrol og tilgængeligt Linux-ressourcepres. Den er ikke en fuld kontrol af Home Assistant. Normale pauser udløser ingen fejlbesked.">Målingen dækker LTM&#x27;s svar, automatisk adressekontrol og tilgængeligt Linux-ressourcepres. Den er ikke en fuld kontrol af Home Assistant. Normale pauser udløser ingen fejlbesked.</span></p><p><span data-ui="Driftsoplysning:">Driftsoplysning:</span><code>${esc(n.entity)}</code>${n.last_sent?` · ${ui('Senest afleveret {date}',{date:new Date(n.last_sent).toLocaleString(I18n.language()==='en'?'en-GB':'da-DK')})}`:''}</p><p><a href="https://my.home-assistant.io/redirect/blueprint_import/?blueprint_url=${encodeURIComponent(url)}" target="_blank" rel="noopener noreferrer"><span data-ui="Klargør driftsbeskeder i Home Assistant">Klargør driftsbeskeder i Home Assistant</span></a></p><p><span data-ui="Importér opskriften, vælg stabil eller beta, vælg din telefon og tilføj eventuelt egne noter. Gem automationen, og send derefter en prøve herfra. Installation og opdatering ændrer ikke dine eksisterende automationer.">Importér opskriften, vælg stabil eller beta, vælg din telefon og tilføj eventuelt egne noter. Gem automationen, og send derefter en prøve herfra. Installation og opdatering ændrer ikke dine eksisterende automationer.</span></p><button data-work="runtime-test" ${this.runtimeBusy?'disabled':''}><span data-ui="Send én prøvebesked">Send én prøvebesked</span></button><p id="runtimeTestResult" role="status"></p><p class="hint"><span data-ui="Faste driftsbeskeder indeholder ingen distriktsdata. Telefonbeskeder bruger din valgte Home Assistant-beskedtjeneste. Driftsstatus kan slås fra i HA-appens indstillinger med Driftsstatus til Home Assistant.">Faste driftsbeskeder indeholder ingen distriktsdata. Telefonbeskeder bruger din valgte Home Assistant-beskedtjeneste. Driftsstatus kan slås fra i HA-appens indstillinger med Driftsstatus til Home Assistant.</span></p></section>`;},
 async runtimeTest(){if(this.runtimeBusy)return;this.runtimeBusy=true;const button=document.querySelector('[data-work="runtime-test"]'),node=el('runtimeTestResult');if(button)button.disabled=true;try{const result=await(await api('/api/runtime/test',{})).json();if(node?.isConnected)I18n.errorContent(node,result.message);}catch(error){if(node?.isConnected)node.textContent=error.message;else toast(error);}finally{this.runtimeBusy=false;if(button)button.disabled=false;}},
 undoSettings(){
  const available=state.undo_available&&state.revision;
  const label=state.undo_action==='card.restructure.apply'?'Fortryd hele opdelingen':state.undo_action==='loan.issue'?'Fortryd udlevering':state.undo_action==='loan.finish'?'Fortryd aflevering eller gennemgang':'Fortryd sidste handling';
  return `<section class="panel undoSettings"><h2>${ui('Fortryd sidste handling')}</h2><p class="hint">${ui('Seneste handling kan fortrydes i op til 2 minutter.')}</p><button type="button" data-work="undo" data-revision="${esc(available?state.revision:'')}" ${available?'':'disabled'}>${ui(available?label:'Fortryd sidste handling')}</button></section>`;
 },
 connectionControls(){
  const panel=el('settings-connections')?.closest('.panel');
  if(!panel)return;
  const canConnect=!state.profile||ProfilesUI.has('connections.manage');
  const canShare=!state.profile||ProfilesUI.settingsAllowed('sharing');
  if(canConnect)AddressSourceUI.load();
  if(canConnect&&typeof ShareUI.connectionHTML==='function'){
   panel.insertAdjacentHTML('beforeend',ShareUI.connectionHTML());
   if(ShareUI.enabled())ShareUI.loadConnection();
  }
  if(canShare&&ShareUI.enabled()){
   panel.insertAdjacentHTML('beforeend',ShareUI.html());
   ShareUI.load();
  }
  if(canConnect&&typeof ConnectionBackupUI!=='undefined')panel.insertAdjacentHTML('beforeend',ConnectionBackupUI.html());
 },
 mountSettings(app){
  const heading=app.querySelector('.top');
  if(heading)heading.insertAdjacentHTML('afterend',this.settingsNav());
  else app.insertAdjacentHTML('afterbegin',this.settingsNav());
  const selected=Navigation.settingsSection;
  if(selected==='import'&&typeof SetupUI!=='undefined'){
   app.querySelector('.foot')?.insertAdjacentHTML('beforebegin',SetupUI.imports());
  }
  for(const key of ['general','areas','printing','schedule','connections','import','data','users']){
   const panel=el('settings-'+key)?.closest('.panel');
   if(!panel)continue;
   if(typeof ProfilesUI!=='undefined'&&!ProfilesUI.settingsAllowed(key))panel.remove();
   else panel.hidden=key!==selected;
  }
  if(selected==='connections')this.connectionControls();
  if(selected!=='data')return;
  const dataHeading=el('settings-data'),panel=dataHeading?.closest('.panel');
  if(!panel)return;
  if(typeof ProfilesUI==='undefined'||ProfilesUI.has('settings.manage')){
   dataHeading.insertAdjacentHTML('afterend',`<div class="notice"><b>${ui('Installeret version {version}',{version:state.version})}</b><p>${ui('Hent en frisk privat backup før en Home Assistant-opdatering. Afinstaller ikke appen.')}</p>${this.backupHistory()}</div>`);
  }
  if(typeof ProfileBackupUI!=='undefined')panel.insertAdjacentHTML('beforeend',ProfileBackupUI.html());
  panel.insertAdjacentHTML('beforeend',this.runtimePanel());
 },
 afterRender(){if(typeof window.requestAnimationFrame!=='function')return;const same=this.lastPage===page,y=same?(window.scrollY||0):this.scroll;this.lastPage=page;this.scroll=0;
  const app=el('app');if(!app)return;
  if(typeof UserJourney!=='undefined')UserJourney.view(page,reportTab);
  if(page==='Indstillinger')this.mountSettings(app);
  if(page==='Kortoversigt')app.insertAdjacentHTML('beforeend',this.filters());
  if(page==='Adresser')app.insertAdjacentHTML('afterbegin',this.tools());
  if(page==='Kortopsætning'&&typeof SetupUI!=='undefined'&&SetupUI.returning)app.insertAdjacentHTML('afterbegin','<button data-setup="return"><span data-ui="← Tilbage til opsætning">← Tilbage til opsætning</span></button>');
  if(page==='Indstillinger'&&!state.profile?.desk_only)app.insertAdjacentHTML('beforeend',this.undoSettings());
  if(page!=='Forside'&&!state.profile?.desk_only&&!el('globalSearchBar'))app.insertAdjacentHTML('afterbegin',`<div class="globalSearchBar" id="globalSearchBar"><button data-work="search"><span aria-hidden="true">⌕</span> ${ui('Søg på tværs · kort, vej, område, forkynder')} <kbd aria-hidden="true">⌘ / Ctrl K</kbd></button><button data-work="refresh" ${I18n.attribute('aria','Opdater data fra hovedsystemet')}><span aria-hidden="true">↻</span> ${ui('Opdater')}</button></div>`);
  app.insertAdjacentHTML('afterbegin',this.connectionPanel());

  window.requestAnimationFrame(()=>window.scrollTo(0,y));
 },

 searchDialog(q=''){if(state.profile?.desk_only)return;openDialog(`<div class="searchHeading"><span class="eyebrow">${ui('SØG PÅ DIT LOKALE SYSTEM')}</span><h2>${ui('Søg på tværs')}</h2></div><input id="workspaceSearch" data-work-input="global-search" value="${esc(q)}" ${I18n.attribute('placeholder','Kortnummer, vej, område eller forkynder')} ${I18n.attribute('aria','Søg i appen')} autofocus><div id="workspaceSearchResults" aria-live="polite"></div>`,I18n.language());this.searchResults(q);},
 searchResults(q){const node=el('workspaceSearchResults');if(!node)return;const needle=q.toLowerCase().trim();if(!needle){node.innerHTML=`<div class="searchEmpty"><strong>${ui('Find det, du skal bruge')}</strong><p>${ui('Søg efter kort, veje, områder eller forkyndere. Intet sendes til en søgetjeneste.')}</p></div>`;return;}const cards=state.cards.filter(c=>searchText(c).includes(needle)).sort((a,b)=>cardSearchRank(a,needle)-cardSearchRank(b,needle)),people=state.publishers.filter(p=>p.name.toLowerCase().includes(needle));node.innerHTML=`<h3>${ui('Distriktskort')} · ${cards.length}</h3>${cards.slice(0,30).map(c=>`<div class="line searchResult"><span><b>${esc(c.number)}</b> · ${esc(c.name)}<small>${esc(areaName(c.area_id))} · ${ui(position(c))}</small></span><button data-action="detail" data-id="${c.id}">${ui('Åbn')}</button></div>`).join('')||`<p class="hint">${ui('Ingen kort matcher din søgning.')}</p>`}${cards.length>30?`<p class="hint">${ui('De første 30 kort vises. Afgræns søgningen for at finde flere.')}</p>`:''}<h3>${ui('Forkyndere')} · ${people.length}</h3>${people.slice(0,20).map(p=>`<div class="line searchResult"><span>${esc(p.name)}</span><button data-action="publisher-profile" data-id="${p.id}">${ui('Se kort')}</button></div>`).join('')||`<p class="hint">${ui('Ingen forkyndere matcher din søgning.')}</p>`}${people.length>20?`<p class="hint">${ui('De første 20 forkyndere vises. Afgræns søgningen for at finde flere.')}</p>`:''}`;},

 async handle(action,d){switch(action){
  case 'desk':page='Udlevering';render();break;case 'tasks':page='Opgaver';render();break;
  case 'task-replies':{
   if(!state?.profile||!ProfilesUI.pageAllowed('Opgaver'))break;
   await refresh({beforeRender:()=>{this.taskFilter='replies';this.taskOwnerFilter='all';this.taskQuery='';page='Opgaver';}});
   break;
  }
  case 'read-task-reply':{
   const generation=openDialog.generation,origin=page,fromCard=el('dialog').open;
   const note=state.notes.find(n=>n.id===d.id);
   await mutate('note.reply.read',{id:d.id,entry_id:d.entry},{close:false,message:'Svar markeret som læst'});
   if(fromCard&&note?.card_id&&generation===openDialog.generation&&page===origin)detail(note.card_id,'Noter');
   break;
  }
  case 'my-tasks':{
   if(!state?.profile||!ProfilesUI.pageAllowed('Opgaver'))break;
   // Fetch a fresh authorized projection so assignments changed in another
   // session appear immediately, without requiring a manual page reload.
   await refresh({beforeRender:()=>{this.taskFilter='open';this.taskOwnerFilter='mine';this.taskQuery='';page='Opgaver';}});
   break;
  }
  case 'mobile-menu':this.menu(!document.body.classList.contains('menuOpen'));break;case 'close-menu':this.menu(false,true);break;
  case 'address-task':this.addressTaskForm();break;
  case 'runtime-test':await this.runtimeTest();break;
  case 'card-note':this.noteForm('',d.id);break;
  case 'reset-task-filters':
   this.taskFilter='open';this.taskOwnerFilter='all';this.taskQuery='';render();
   document.querySelector('[data-work-input="tasks"]')?.focus?.({preventScroll:true});break;
  case 'task-filter':
   this.taskFilter=d.value;if(d.value==='replies')this.taskOwnerFilter='all';render();
   document.querySelector('[data-work="task-filter"][aria-pressed="true"]')?.focus?.({preventScroll:true});break;
  case 'task-owner-filter':
   this.taskOwnerFilter=d.value;render();
   document.querySelector('[data-work-select="task-owner-filter"]')?.focus?.({preventScroll:true});break;
  case 'followup-task':{const item=this.followupItems().find(r=>r.key===d.key);if(item){const task=state.notes.find(n=>n.followup_key===item.key);this.noteForm(task?.id||'',item.card?.id||'',item);}break;}case 'new-task':this.noteForm();break;case 'edit-note':this.noteForm(d.id);break;
  case 'resolve':await this.resolveTask(d.id,d.due);break;
  case 'delete-task-reply':{
   if(!window.confirm(I18n.text('Slet svaret permanent? Opgavens afslutning bliver stående.')))break;
   const generation=openDialog.generation,origin=page,fromCard=el('dialog').open;
   const n=state.notes.find(note=>note.id===d.id);
   await mutate('note.reply.delete',{id:d.id,entry_id:d.entry},{close:false,message:'Svar slettet'});
   if(fromCard&&n?.card_id&&generation===openDialog.generation&&page===origin)detail(n.card_id,'Noter');
   break;
  }
  case 'undo':if(page!=='Indstillinger'||state.profile?.desk_only||!state.undo_available||!d.revision||d.revision!==state.revision||PendingSaves.count||WriteGuard.uncertain||WriteGuard.needsReview||WriteGuard.loginExpired)break;await mutate('workflow.undo',{expected_revision:d.revision});break;
  case 'search':this.searchDialog();break;
  case 'history-trend':if(page==='Forside')this.openHistoryTrend();break;
  case 'dashboard-stats':if(page==='Forside')this.moreStats();break;
  case 'dashboard-popularity':this.openPopularity();break;
  case 'connection-check':await this.checkConnection(true);break;
  case 'connection-dismiss':if(this.connectionState==='connected'&&this.connectionIssue){this.connectionIssue=false;this.paintConnection();document.querySelector('[data-work="refresh"]')?.focus?.({preventScroll:true});}break;
  case 'reload-app':if(PendingSaves.count||PendingSaves.protectedDraft()){toast('Kladden er bevaret. Vent på igangværende gemninger, og afslut redigeringen, eller notér kladden et sikkert, privat sted, før du lukker den. Opdater data før et nyt gemmeforsøg. Genindlæs ikke browseren med åbne kladder.');break;}window.location.reload();break;
   case 'refresh':{const waitPage=page,waitGeneration=openDialog.generation,waitStamp=GeoUI.draftStamp?.(false),formStamp=PendingSaves.pageStamp(),sequence=PendingSaves.sequence;await saveQueue;if(page!==waitPage||openDialog.generation!==waitGeneration||GeoUI.draftStamp?.(false)!==waitStamp||PendingSaves.pageStamp()!==formStamp||PendingSaves.count||PendingSaves.sequence!==sequence)break;if(PendingSaves.protectedDraft()){toast('Kladden er bevaret. Vent på igangværende gemninger, og afslut redigeringen, eller notér kladden et sikkert, privat sted, før du lukker den. Opdater data før et nyt gemmeforsøg. Genindlæs ikke browseren med åbne kladder.');break;}const review=SaveStatus.kind==='error'||SaveStatus.kind==='review'||WriteGuard.uncertain||WriteGuard.needsReview,origin=page,generation=openDialog.generation,stamp=GeoUI.draftStamp?.();const current=()=>page===origin&&openDialog.generation===generation&&!PendingSaves.protectedDraft()&&GeoUI.draftStamp?.()===stamp&&!PendingSaves.count&&PendingSaves.sequence===sequence&&PendingSaves.pageStamp()===formStamp;if(GeoUI.loaded)await GeoUI.load();const updated=await refresh({guard:current,preserveDrafts:true});if(updated===false){toast('En nyere redigering er åbnet. Opdater igen, når du er færdig.');break;}WriteGuard.reviewed();if(typeof IssueQueue!=='undefined')IssueQueue.reconcile();this.connectionIssue=false;this.connectionState='connected';this.paintConnection();if(review)SaveStatus.set('review','Data opdateret · kontrollér tidligere ændring');else saved();toast('Data opdateret fra hovedsystemet');break;}
  case 'connections':if(!SettingsViewDrafts.canLeave())break;if(page==='Kortopsætning'&&!GeoUI.canLeave())break;await closeRequested();if(el('dialog').open)break;this.remember();GeoUI.dirty=false;page='Indstillinger';Navigation.settingsSection='connections';render();break;
  case 'task-destination':await this.openTaskDestination(d.id);break;
  case 'backup-settings':
   if(!this.settingsTabs().some(([key])=>key==='data')||!SettingsViewDrafts.canLeave())break;
   await closeRequested();
   if(el('dialog').open)break;
   this.remember();
   page='Indstillinger';
   Navigation.settingsSection='data';
   render();
   const heading=el('settings-data');
   heading?.setAttribute?.('tabindex','-1');
   heading?.focus?.({preventScroll:true});
   heading?.scrollIntoView?.({block:'start'});
   break;
  case 'settings-tab':{
   const target=d.value==='advanced'?'import':d.value;
   if(!this.settingsTabs().some(([k])=>k===target))break;
   if(target===Navigation.settingsSection&&target!=='users')break;
   if(typeof SettingsViewDrafts!=='undefined'&&SettingsViewDrafts.dirty(document)){toast(I18n.text('Gem ændringerne, før du skifter fane.'));break;}
   if(target==='users'&&state.profile)await ProfilesUI.openAdmin();
   else{Navigation.settingsSection=target;render();}
   document.querySelector('.settingsSectionNav [aria-current="page"]')?.focus({preventScroll:true});
   break;
  }
  case 'report-view':this.reportPreview=true;this.reportWithoutMap=false;render();if(typeof UserJourney!=='undefined')UserJourney.record('report_preview');break;
  case 'report-tab':reportTab=d.value;render();break;
  case 'more-history':this.historyLimit+=100;render();break;case 'more-checks':this.checkLimit+=100;render();break;
  case 'editor':if(!GeoUI.loaded)await GeoUI.load();GeoUI.openCard('');break;
  case 'boundary':if(!GeoUI.loaded)await GeoUI.load();MainBoundaryUI.open();break;
  case 'checks':await this.openFollowups('checks');break;
  case 'followups':await this.openFollowups(d.value||'all');break;
   case 'ib-review-open':{
    const review=(state.ib_reviews||[]).find(r=>r.card_id===d.id&&!r.resolved);
    if(review&&(!state.profile||typeof ProfilesUI==='undefined'||ProfilesUI.canAction('ib.review.resolve')))detail(d.id,'IB-bagside');
    break;
   }
   case 'ib-review-resolve':{
    const review=(state.ib_reviews||[]).find(r=>r.id===d.id&&!r.resolved);
    if(!review||state.profile&&typeof ProfilesUI!=='undefined'&&!ProfilesUI.canAction('ib.review.resolve'))break;
    if(!window.confirm(ibReviewLabel('Er IB på det fysiske kort gennemgået?','Has DNC on the physical card been reviewed?')))break;
    await mutate('ib.review.resolve',{id:review.id},{close:false,message:ibReviewLabel('IB-opfølgning afsluttet','DNC follow-up completed')});
    break;
   }
  case 'followup-ignore-all':{
   if(this.followupBusy)break;
   if(typeof ProfilesUI!=='undefined'&&!ProfilesUI.canAction('followup.ignore'))throw Error(I18n.text('Du har ikke rettighed til denne handling.'));
   const items=this.followupItems().filter(r=>r.canIgnore);
   if(!items.length||!window.confirm(I18n.format('Se bort fra alle {count} kendte kortoverlap? De kan genaktiveres under Ignorerede.',{count:items.length})))break;
   this.followupBusy=true;
   try{
    for(const item of items)await mutate('followup.ignore',{key:item.key,ignored:true,expected_token:item.ignoreInfo?.token||''},{close:false,autosave:true});
   }finally{this.followupBusy=false;if(page==='Opfølgninger')render();}
   break;
  }
  case 'followup-ignore':{
   if(this.followupBusy)break;
   const item=this.followupItems(true).find(r=>r.key===d.key);
   if(!item||!item.canIgnore)break;
   if(typeof ProfilesUI!=='undefined'&&!ProfilesUI.canAction('followup.ignore'))throw Error('Du har ikke rettighed til denne handling.');
   const ignored=d.value==='ignore';if((d.value!=='ignore'&&d.value!=='activate')||ignored===item.ignored)break;
   if(ignored&&!window.confirm(I18n.text('Se bort fra dette kendte kortoverlap? Det kan genaktiveres under Ignorerede.')))break;
   this.followupBusy=true;
   try{await mutate('followup.ignore',{key:item.key,ignored,expected_token:item.ignoreInfo?.token||''},{close:false});}
   finally{this.followupBusy=false;}break;
  }
  case 'reject-outside-preview':await this.previewOutsideChanges();break;
  case 'reject-outside-apply':await this.rejectOutsideChanges();break;
  case 'reset-followup-filters':this.followupFilter='all';this.followupQuery='';this.followupLimit=100;render();document.querySelector('[data-work-input="followups"]')?.focus?.({preventScroll:true});break;
  case 'toggle-followup-filters':this.toggleFollowupFilters();break;
  case 'followup-filter':this.followupFilter=d.value;this.followupLimit=100;render();document.querySelector('[data-work="followup-filter"][aria-pressed="true"]')?.focus?.({preventScroll:true});break;
  case 'more-followups':this.followupLimit+=100;render();break;
  case 'address-changes':await this.openFollowups('addresses');break;
  case 'missing':if(typeof ProfilesUI!=='undefined'&&!ProfilesUI.pageAllowed('Adresser'))break;closeDialog();page='Adresser';addressTab='Mangler på kort';render();break;
  case 'accept-address':case 'reject-address':if(window.confirm(I18n.text(action==='accept-address'?'Godkend denne ændring i adresseregisteret? Eksisterende kort skal kontrolleres særskilt.':'Afvis denne adresseændring?'))){const generation=openDialog.generation,origin=page;await mutate('address.change.review',{id:d.id,decision:action==='accept-address'?'accept':'reject',expected:d.expected});if(generation===openDialog.generation&&origin===page&&page!=='Opfølgninger')openDialog(this.addressChanges(),I18n.language());}break;
  case 'dashboard-goals':this.dashboardGoalsForm();break;
  case 'dashboard-goal-task':if(state.profile&&ProfilesUI.has('settings.manage','notes.view','notes.edit','notes.assign')&&['queue','loan'].includes(d.value))this.noteForm('','',null,I18n.text(d.value==='queue'?'Gennemgå og opdatér grænsen for det ældste ledige kort.':'Gennemgå og opdatér grænsen for gennemsnitlig udleveringstid.'));break;
  case 'activity':{const generation=openDialog.generation,origin=page,section=Navigation.settingsSection,result=await(await api('/api/activity')).json();if(openDialog.generation!==generation||page!==origin||Navigation.settingsSection!==section)return;this.activityData=result.items;openDialog(this.activity(),I18n.language());break;}
  case 'split':await this.startSplitEditor(d.id);break;case 'merge':this.restructureForm('merge',d.id||'');break;
  case 'save-view':openDialog(`<h2>${ui('Gem visning')}</h2><form data-work-form="save-view"><label>${ui('Navn')}</label><input name="name" maxlength="60" required>${formEnd('Gem visning')}</form>`,I18n.language());break;
  case 'delete-view':await mutate('filter.delete',{id:d.id});break;
  case 'split-alternatives':this.findSplitAlternatives();break;
  case 'pick-split-alternative':this.pickSplitAlternative(Number(d.value));break;
  case 'open-multi-split':this.multiSplitForm(d.id);break;
  case 'revise-multi-split':this.reviseMultiSplit();break;
  case 'edit-partition':this.partitionEditForm();break;
  case 'partition-addresses':{const e=this.partitionEdit;if(!e||e.draft.mode!=='split'||e.revision!==state.revision||e.generation!==openDialog.generation||e.page!==page||!el('dialog').open)throw Error('Kontrollen er ikke længere gyldig. Åbn og kontrollér ændringen igen.');this.restructureForm('split',e.draft.ids[0],this.partitionEditPayload(e));break;}
  case 'manual-split':this.manualSplitForm();break;
  case 'manual-split-back':{const f=el('dialog').querySelector('[data-work-form=manual-split]'),entry=this.manualSplitEntry(f);this.restructureForm('split',entry.draft.ids[0],{...entry.draft,address_ids:entry.ids});break;}
  case 'revise-split':this.reviseSplit();break;
  case 'apply-restructure':{if(this.restructureBusy)break;const context=this.restructureContext,pending=this.restructure;if(!pending||!context||page!==context.page||openDialog.generation!==context.generation||state.revision!==context.revision||!el('dialog').open)throw new RequestError('Kontrollen er ikke længere gyldig. Åbn og kontrollér ændringen igen.','rejected',0,'',true);const confirm=el('restructureConfirm').value;if(confirm!=='ÆNDR KORT')throw new RequestError('Kontrollér forhåndsvisningen og skriv ÆNDR KORT for at bekræfte.','rejected',0,'',true);this.restructureBusy=true;try{await mutate('card.restructure.apply',{...pending,confirm});if(this.restructure===pending){this.restructure=null;this.restructureContext=null;}if(page!==context.page||openDialog.generation!==context.generation)break;const created=state.cards.find(c=>c.number===pending.number);page='Distrikter';query=pending.number;status='Alle';area='';selected=created?.id||'';render();toast(['transfer','interim','finalize'].includes(pending.mode)?'Flytningen er gemt. Kontrollér grænserne og genprint de ændrede sider.':'Det nye kort er klar. Kontrollér grænsen og genprint de ændrede sider.');}finally{this.restructureBusy=false;}break;}
 }},
 async submit(form){const fd=new FormData(form),data=Object.fromEntries(fd);switch(form.dataset.workForm){
  case 'complete-task':{
   const n=state.notes.find(note=>note.id===form.dataset.id);
   if(!n)return;
   const due=form.dataset.due;
   const generation=openDialog.generation,origin=page;
   await mutate(due?'note.complete':'note.resolve',{id:n.id,reply:data.reply,...(form.dataset.replyTarget?{reply_target:form.dataset.replyTarget}:{}),...(due?{due}:{resolved:true})});
   if(form.dataset.fromCard==='yes'&&generation===openDialog.generation&&page===origin)detail(n.card_id,'Noter');
   break;
  }
  case 'dashboard-goals':{
   if(state.profile&&!ProfilesUI.canAction('settings.save'))return;
   const days=value=>value===''?null:Number(value);
   await mutate('settings.save',{dashboard_goal_days:{queue:days(data.queue),loan:days(data.loan)},dashboard_chart_period:data.chart_period});break;
  }
  case 'address-task':await mutate('address.task.configure',{enabled:data.enabled==='on',days:Number(data.days),time:data.time});break;
  case 'note':{
   const generation=openDialog.generation;
   const imageChanges=Workspace.taskImageChanges(form);
   const images=imageChanges instanceof Promise?await imageChanges:imageChanges;
   if(openDialog.generation!==generation||form.isConnected===false)break;
   await mutate('note.save',{id:form.dataset.id||undefined,card_id:data.card_id||null,text:data.text,task:true,...(data.private_task==='on'?{private_task:true}:{}),...(data.assignee_id===undefined||data.assignee_id===data.assignee_before?{}:{assignee_id:data.assignee_id||null,assignee_before:data.assignee_before||null}),...(data.followup_key===undefined?{}:{followup_key:data.followup_key}),...(data.task_target===undefined?{}:{task_target:data.task_target}),...(data.repeat_frequency===undefined?{}:{recurrence:data.repeat_frequency?{frequency:data.repeat_frequency,...(data.repeat_frequency==='weekly'?{weekday:Number(data.repeat_weekday)}:data.repeat_frequency==='monthly'?{day:Number(data.repeat_day)}:data.repeat_frequency==='dates'?{dates:data.repeat_dates.split(/\s+/).filter(Boolean)}:{})}:null}),...images});break;
  }
  case 'save-view':await mutate('filter.save',{name:data.name,view:{page,query,area,status,addressTab,addressPostcode,...(page==='Kortoversigt'?{filters:OverviewMap.filters}:{})}});break;
  case 'redistribute':{if(!['latest','interim','finalize'].includes(data.policy))throw Error('Vælg et forløb');const payload={mode:data.policy==='latest'?'transfer':data.policy,ids:fd.getAll('ids'),address_ids:fd.getAll('address_ids'),number:data.policy==='interim'?data.interim_number:data.target_number,name:data.policy==='interim'?data.interim_name:''};await this.previewRestructure(form,payload);break;}
  case 'partition-edit':{const entry=this.partitionEdit;if(!entry||entry.form!==form||entry.generation!==openDialog.generation||entry.revision!==state.revision||entry.page!==page||!el('dialog').open||!entry.valid)throw Error('Kontrollen er ikke længere gyldig. Åbn og kontrollér ændringen igen.');await this.previewRestructure(form,this.partitionEditPayload(entry));break;}
  case 'multi-split':{const fields=[...form.querySelectorAll('[data-multi-card]:not([disabled])')];const new_cards=fields.map(f=>Object.fromEntries([...f.querySelectorAll('input,select')].map(n=>[n.name,n.type==='checkbox'?n.checked:n.value])));await this.previewRestructure(form,{mode:'multi_split',ids:[form.dataset.source],new_cards,retained_number:data.retained_number,plan_only:true},true);break;}
  case 'manual-split':{const entry=this.manualSplitEntry(form);if(!entry.valid)throw Error('Flyt linjen, så begge kort får adresser, og ingen huse deles.');await this.previewRestructure(form,{...entry.draft,address_ids:entry.ids,split_line:entry.line});break;}
  case 'restructure':{const payload={mode:form.dataset.mode,ids:form.dataset.mode==='split'?[form.dataset.source]:fd.getAll('ids'),number:data.number,name:data.name,retained_number:data.retained_number,internal_number:data.internal_number,internal_name:data.internal_name,area_id:data.area_id,kind:data.kind,map_color:data.map_color,planned:fd.has('planned'),address_ids:fd.getAll('address_ids')};await this.previewRestructure(form,payload,payload.mode==='split');break;}
 }},
 applyView(id){const item=(state.settings.saved_views||[]).find(v=>v.id===id);if(!item)return;this.remember();const v=item.view;page=['Distrikter','Kortoversigt','Adresser'].includes(v.page)?v.page:'Distrikter';query=v.query||'';area=v.area||'';status=v.status||'Alle';addressTab=v.addressTab||'Mangler på kort';addressPostcode=v.addressPostcode||'';if(page==='Kortoversigt'&&v.filters)OverviewMap.filters={...OverviewMap.filters,...v.filters};render();toast('Visning: '+item.name);},
 boot(){if(typeof window.addEventListener!=='function')return;window.addEventListener('offline',()=>this.connectionChanged('offline'));window.addEventListener('online',()=>{this.checkConnection(true);});this.connectionBooted=true;this.scheduleConnection(this.connectionState==='connected'?30000:2000);
  // Populate follow-ups on first opening, without redrawing a page/form the user opened meanwhile.
  if(typeof GeoUI!=='undefined'&&!GeoUI.loaded&&(typeof ProfilesUI==='undefined'||ProfilesUI.has('geo.view','cards.view')))GeoUI.load().then(()=>{if(page==='Forside'){const summary=document.querySelector('.dashboardAttention');if(summary)summary.outerHTML=this.followupsSummary();}}).catch(error=>toast(error));
 }

};
document.addEventListener('click',async e=>{const b=e.target.closest('[data-work]');if(!b)return;e.preventDefault();const generation=openDialog.generation,origin=page;try{await Workspace.handle(b.dataset.work,b.dataset);}catch(error){toast(error);const node=el('formError');if(node&&generation===openDialog.generation&&page===origin)I18n.errorContent(node,error);}});
document.addEventListener('submit',async e=>{const f=e.target;if(!f.dataset?.workForm)return;e.preventDefault();e.stopImmediatePropagation();if(f.dataset.busy==='yes'||!f.reportValidity())return;if(!['manual-split','partition-edit'].includes(f.dataset.workForm)&&FormDrafts.unchanged(f)){FormDrafts.idle();if(!WriteGuard.uncertain&&!WriteGuard.needsReview&&!WriteGuard.loginExpired)closeDialog();return;}const generation=openDialog.generation,origin=page;f.dataset.busy='yes';try{await Workspace.submit(f);}catch(error){const n=el('formError');if(n&&generation===openDialog.generation&&page===origin&&f.isConnected!==false)I18n.errorContent(n,error);toast(error);}finally{f.dataset.busy='no';}});
document.addEventListener('input',e=>{const kind=e.target.dataset?.workInput;if(!kind)return;const q=e.target.value;if(kind==='global-search'){Workspace.searchResults(q);return;}if(kind==='split-search'){document.querySelectorAll('[data-split-label]').forEach(n=>n.hidden=!n.textContent.toLowerCase().includes(q.toLowerCase()));return;}if(kind==='followups'){Workspace.followupQuery=q;Workspace.followupLimit=100;}if(kind==='tasks')Workspace.taskQuery=q;if(kind==='history')Workspace.historyQuery=q;const {selectionStart,selectionEnd}=e.target;render();const n=document.querySelector('[data-work-input="'+kind+'"]');n?.focus({preventScroll:true});n?.setSelectionRange(selectionStart,selectionEnd);});
document.addEventListener('change',e=>{
 const form=e.target.form;if(e.target.id==='multiSplitCount'&&form?.dataset.workForm==='multi-split'){for(const f of form.querySelectorAll('[data-multi-card]'))f.disabled=f.hidden=Number(f.dataset.multiCard)>=Number(e.target.value)-1;}
 if(form?.dataset.workForm==='restructure'&&form.dataset.mode==='split'&&e.target.name==='address_ids'){
  const rows=card(form.dataset.source)?.geo_addresses||[],changed=rows.find(a=>a.id===e.target.value);
  if(changed){const keys=new Set([SplitSuggestions.houseKey(changed)]),coords=new Set([changed.lng+','+changed.lat]),ids=new Set();let more=true;while(more){more=false;for(const a of rows){const key=SplitSuggestions.houseKey(a),coord=a.lng+','+a.lat;if(!ids.has(a.id)&&(keys.has(key)||Number.isFinite(a.lng)&&Number.isFinite(a.lat)&&coords.has(coord))){ids.add(a.id);keys.add(key);coords.add(coord);more=true;}}}for(const n of form.querySelectorAll('input[name=address_ids]'))if(ids.has(n.value))n.checked=e.target.checked;}
  Workspace.splitCounts(form);
 }
 const kind=e.target.dataset?.workSelect;if(kind==='view')Workspace.applyView(e.target.value);if(kind==='task-owner-filter')Workspace.handle('task-owner-filter',{value:e.target.value});if(kind==='popularity')Workspace.updatePopularity();});

document.addEventListener('keydown',event=>{
 if(event.key==='Escape'&&document.body?.classList.contains('menuOpen')&&!el('dialog').open){event.preventDefault();Workspace.menu(false,true);return;}
 if(event.key?.toLowerCase()!=='k'||!(event.metaKey||event.ctrlKey)||event.altKey||event.repeat||el('dialog').open||event.target?.closest?.('input,textarea,select,[contenteditable="true"]'))return;
 event.preventDefault();Workspace.searchDialog();
});

document.addEventListener('change',event=>{
 const field=event.target;
 if(field.id==='taskFrequency')for(const section of field.form.querySelectorAll('[data-task-frequency]'))section.hidden=section.dataset.taskFrequency!==field.value;
});

// Filter rendered, authorized content only; keep the dialog and input focused.
document.addEventListener('input',e=>{if(e.target.id!=='activitySearch')return;const q=e.target.value.trim().toLocaleLowerCase();const root=el('activityResults');if(!root)return;let header=null,visible=false;for(const node of root.children){if(node.classList.contains('activityDay')){if(header)header.hidden=!visible;header=node;visible=false;}else if(node.classList.contains('activityEvent')){node.hidden=!node.textContent.toLocaleLowerCase().includes(q);visible=visible||!node.hidden;}}if(header)header.hidden=!visible;});
