'use strict';
const ReportMap={map:null,layer:null,tiles:null,resizeObserver:null,tileTimeout:null,tileTimeoutMs:12000,tileFailed:false,
 offline(){return typeof state!=='undefined'&&state?.settings?.external_data_enabled===false;},
 completedIds(mode){return typeof Workspace!=='undefined'?Workspace.reportInventory(...Workspace.periodBounds(mode)).completedIds:new Set(eventsInYear().map(e=>e.card_id));},
 showNumbers(){return !this.showAreas()&&(typeof Workspace==='undefined'||Workspace.reportShowNumbers!==false);},
 showAreas(){return typeof Workspace!=='undefined'&&Workspace.reportShowAreas===true;},
 labelCards(cards){
  if(!this.showAreas())return this.showNumbers()?cards:[];
  const names=new Map((state.areas||[]).map(a=>[a.id,a.name])),groups=new Map();
  for(const c of cards){if(!names.get(c.area_id))continue;if(!groups.has(c.area_id))groups.set(c.area_id,[]);groups.get(c.area_id).push(c.points);}
  return [...groups].map(([id,polygons])=>{
   const anchors=polygons.map(points=>{const a=this.label(points,names.get(id));let area=0;for(let i=0;i<points.length;i++){const p=points[i],q=points[(i+1)%points.length];area+=p[0]*q[1]-q[0]*p[1];}return {...a,weight:Math.max(.00001,Math.abs(area)),points};});
   const weight=anchors.reduce((n,a)=>n+a.weight,0),x=anchors.reduce((n,a)=>n+a.x*a.weight,0)/weight,y=anchors.reduce((n,a)=>n+a.y*a.weight,0)/weight;
   const nearest=anchors.slice().sort((a,b)=>Math.hypot(a.x-x,a.y-y)-Math.hypot(b.x-x,b.y-y))[0];
   const centre=polygons.some(p=>this.inside([x,y],p));
   return {id,number:names.get(id),points:nearest.points,polygons,areaAnchor:{x:centre?x:nearest.x,y:centre?y:nearest.y,size:14,callout:false}};
  });
 },
 aspectRatio(){const points=this.points();if(points.length<2)return 1.4;
  // Web Mercator, som kortbaggrunden bruger: breddegrader kan ikke sammenlignes direkte med længdegrader.
  const xs=points.map(p=>p[0]*Math.PI/180),ys=points.map(p=>Math.log(Math.tan(Math.PI/4+Math.max(-85,Math.min(85,p[1]))*Math.PI/360))),width=Math.max(...xs)-Math.min(...xs),height=Math.max(...ys)-Math.min(...ys);
  return width>0&&height>0?Math.max(.6,Math.min(2.5,width/height)):1.4;
 },
 boundary(){const points=GeoUI.data.main_boundary?.points||[];return points.length>=3?points:[];},
 points(){return [...this.boundary(),...this.cards().flatMap(c=>c.geo_polygon)];},
 legend(localized=false){const key='Grøn udfyldning = gennemgået i den valgte periode. Rød stiplet linje = samlet distriktsgrænse'+(this.boundary().length?'.': ' (ikke oprettet endnu).');return localized?ui(key):key;},
 territories(){return state.cards.filter(c=>!c.planned);},
 cards(){return this.territories().filter(c=>c.geo_polygon?.length>=3);},
 missingCount(cards=this.cards()){return this.territories().length-cards.length;},
 html(localized=false){const t=key=>localized?ui(key):key,cards=this.cards();return `<div id="reportDistrictMap" class="reportDistrictMap" style="aspect-ratio:${this.aspectRatio().toFixed(4)}" ${localized?I18n.attribute('aria','Gennemgåede distrikter på OpenStreetMap'):'aria-label="Gennemgåede distrikter på OpenStreetMap"'}>${this.points().length?t('Indlæser OpenStreetMap…'):t('Ingen distriktskort har en geografisk grænse endnu.')}</div><p class="hint">${t('Kort:')} © <a href="https://www.openstreetmap.org/copyright" target="_blank" rel="noopener">${t('OpenStreetMap-bidragsydere')}</a>. ${this.legend(localized)} ${this.missingCount(cards)} ${t('kort mangler geografisk grænse.')}</p><p class="hint" id="reportMapLabelNotice" hidden></p><div id="reportMapFailure" class="reportMapFailure" role="alert" hidden><p id="reportMapFailureText"></p><div class="actions"><button type="button" data-action="retry-report-map">${I18n.language()==='en'?'Retry':'Prøv igen'}</button><button type="button" data-action="report-without-map">${I18n.language()==='en'?'Generate without basemap':'Generér uden baggrundskort'}</button></div></div>`;},
 dispose(){clearTimeout(this.tileTimeout);this.tileTimeout=null;this.resizeObserver?.disconnect();this.resizeObserver=null;if(this.map)this.map.remove();this.map=null;this.layer=null;this.tiles=null;},
 clearFailure(){const notice=el('reportMapFailure');if(notice)notice.hidden=true;this.tileFailed=false;},
 failed(error,mode='view'){const first=!this.tileFailed;this.tileFailed=true;clearTimeout(this.tileTimeout);this.tileTimeout=null;const notice=el('reportMapFailure'),message=el('reportMapFailureText');if(notice)notice.hidden=false;if(message)message.textContent=(I18n.language()==='en'?'The OpenStreetMap basemap is unavailable. Retry or generate without the basemap.':'OpenStreetMap-kortgrundlaget er ikke tilgængeligt. Prøv igen, eller generér uden baggrundskort.')+(error?.message?' '+error.message:'');const node=el('reportDistrictMap');if(node&&!this.map&&this.points().length)node.innerHTML=this.blankSnapshot();
  if((first||mode==='print')&&(mode==='print'||typeof printReport==='undefined'||!printReport.busy)&&typeof openDialog==='function'&&typeof page!=='undefined'&&page==='Rapporter'&&!el('dialog')?.open){
   openDialog(`<h2>${ui('Kortvisning kunne ikke indlæses')}</h2><div class="actions"><button class="primary" data-action="report-${mode}-without-map">${ui('Prøv uden grafisk kortvisning')}</button><button data-action="close">${ui('Luk')}</button></div>`,I18n.language());
  }
 },
 retry(){this.clearFailure();this.mount();},
 fit(){const points=this.points();if(this.map&&points.length)this.map.fitBounds(points.map(p=>[p[1],p[0]]),{padding:[16,16],maxZoom:18,animate:false});},
 mount(){this.dispose();const node=el('reportDistrictMap');if(!node||!this.points().length)return;if(this.offline()&&!state.offline_basemap?.available){node.innerHTML=this.blankSnapshot();return;}if(typeof L==='undefined'){this.failed(Error('Kortbiblioteket kunne ikke indlæses.'));return;}this.tileFailed=false;node.innerHTML='';this.map=L.map(node,{preferCanvas:false,minZoom:0,maxZoom:21,attributionControl:true,zoomControl:false,scrollWheelZoom:false,doubleClickZoom:false,touchZoom:false,boxZoom:false,keyboard:false,dragging:false});this.map.attributionControl?.setPrefix('Leaflet');this.tiles=L.tileLayer(this.offline()?MapBackground.tileURL():'https://tile.openstreetmap.org/{z}/{x}/{y}.png',{maxNativeZoom:this.offline()?21:19,maxZoom:21,crossOrigin:'anonymous',referrerPolicy:'strict-origin-when-cross-origin',attribution:`© <a href="https://www.openstreetmap.org/copyright">${ui('OpenStreetMap-bidragsydere')}</a>`}).addTo(this.map);const map=this.map;let failed=false,loaded=false;this.tiles.on('tileload',()=>{if(this.map===map)loaded=true;});this.tiles.on('tileerror',()=>{if(this.map!==map||failed)return;failed=true;this.failed(Error('Kortfliserne kunne ikke hentes.'));});const armTimeout=()=>{if(this.map!==map||this.tileFailed||this.tileTimeout!==null)return;this.tileTimeout=setTimeout(()=>{if(this.map!==map)return;this.tileTimeout=null;if(!this.tileFailed&&(!loaded||this.tiles.isLoading()))this.failed(Error('Tidsgrænsen for kortindlæsning blev overskredet.'));},this.tileTimeoutMs);};this.tiles.on('loading',armTimeout);this.tiles.on('load',()=>{if(this.map===map&&!failed&&loaded){clearTimeout(this.tileTimeout);this.tileTimeout=null;}});armTimeout();this.layer=L.layerGroup().addTo(this.map);this.map.on('zoomend',()=>this.draw());this.fit();this.draw();if(typeof ResizeObserver!=='undefined'){this.resizeObserver=new ResizeObserver(()=>{if(this.map!==map)return;map.invalidateSize({pan:false});this.fit();this.draw();});this.resizeObserver.observe(node);}setTimeout(()=>{if(this.map===map){map.invalidateSize({pan:false});this.fit();this.draw();}},0);},
 label(points,number){const xs=points.map(p=>p[0]),ys=points.map(p=>p[1]);let area=0,cx=0,cy=0;for(let i=0;i<points.length;i++){const a=points[i],b=points[(i+1)%points.length],cross=a[0]*b[1]-b[0]*a[1];area+=cross;cx+=(a[0]+b[0])*cross;cy+=(a[1]+b[1])*cross;}
  const width=Math.max(...xs)-Math.min(...xs),height=Math.max(...ys)-Math.min(...ys),size=Math.min(13,Math.sqrt(Math.abs(area)/2)*.22,width*.65/(Math.max(1,String(number).length)*.65),height*.45);
  let x=Math.abs(area)>1e-8?cx/(3*area):xs.reduce((a,b)=>a+b,0)/xs.length,y=Math.abs(area)>1e-8?cy/(3*area):ys.reduce((a,b)=>a+b,0)/ys.length;
  // A concave polygon's centroid can lie outside its own district.
  if(!this.inside([x,y],points)){let best=0;for(let row=0;row<12;row++){const at=Math.min(...ys)+(row+.5)*height/12,intersections=[];for(let i=0;i<points.length;i++){const a=points[i],b=points[(i+1)%points.length];if((a[1]>at)!==(b[1]>at))intersections.push(a[0]+(at-a[1])*(b[0]-a[0])/(b[1]-a[1]));}intersections.sort((a,b)=>a-b);for(let j=0;j+1<intersections.length;j+=2){const span=intersections[j+1]-intersections[j];if(span>best){best=span;x=(intersections[j+1]+intersections[j])/2;y=at;}}}}
  return {size:Math.max(11,size),x,y,callout:size<11};},
 inside(p,points){let inside=false;for(let i=0,j=points.length-1;i<points.length;j=i++){const a=points[i],b=points[j];if((a[1]>p[1])!==(b[1]>p[1])&&p[0]<(b[0]-a[0])*(p[1]-a[1])/(b[1]-a[1])+a[0])inside=!inside;}return inside;},
 labels(cards,width,height,minSize=11,fixedSize=false){const placed=[],boxes=[],padding=3;
  const entries=cards.map(c=>({...(c.areaAnchor||this.label(c.points,c.number)),card:c})).sort((a,b)=>Number(b.callout)-Number(a.callout)||String(a.card.number).localeCompare(String(b.card.number),'da',{numeric:true}));
  for(const anchor of entries){const units=Array.from(String(anchor.card.number)).reduce((sum,glyph)=>sum+(/[0-9]/.test(glyph)?.7:1.1),0),base=fixedSize?minSize:Math.max(minSize,anchor.size),size=anchor.card.areaAnchor?Math.max(8,Math.min(base,(width-12)/Math.max(1,units))):base,w=Math.max(size,units*size)+6,h=size+6;
   const clamp=(v,lo,hi)=>Math.max(lo,Math.min(hi,v)),box=(x,y)=>({left:x-w/2,right:x+w/2,top:y-h/2,bottom:y+h/2}),free=b=>b.left>=padding&&b.right<=width-padding&&b.top>=padding&&b.bottom<=height-padding&&!boxes.some(a=>a.left<b.right+padding&&a.right>b.left-padding&&a.top<b.bottom+padding&&a.bottom>b.top-padding);
   let position=null;const centre=box(anchor.x,anchor.y);
   if(!anchor.callout&&free(centre)&&[[centre.left,centre.top],[centre.right,centre.top],[centre.right,centre.bottom],[centre.left,centre.bottom]].every(p=>(anchor.card.polygons||[anchor.card.points]).some(poly=>this.inside(p,poly))))position=[anchor.x,anchor.y];
   for(let radius=anchor.callout?16:0;!position&&radius<=Math.max(width,height)*1.5;radius+=12){for(let step=0;step<16;step++){const angle=step*Math.PI/8,x=clamp(anchor.x+radius*Math.cos(angle),padding+w/2,width-padding-w/2),y=clamp(anchor.y+radius*Math.sin(angle),padding+h/2,height-padding-h/2);if(free(box(x,y))){position=[x,y];break;}}}
   if(!position)for(let y=padding+h/2;y<=height-padding-h/2&&!position;y+=h+padding)for(let x=padding+w/2;x<=width-padding-w/2;x+=w+padding)if(free(box(x,y))){position=[x,y];break;}
   if(!position){placed.push({id:anchor.card.id,number:anchor.card.number,overflow:true});continue;}
   const [x,y]=position;boxes.push(box(x,y));placed.push({id:anchor.card.id,number:anchor.card.number,x,y,size,width:w,height:h,anchorX:anchor.x,anchorY:anchor.y,leader:anchor.callout||Math.hypot(x-anchor.x,y-anchor.y)>3});
  }return placed;
 },
 overlays(to,width,height,done,minSize=11,fixedSize=false){const cards=this.cards().map(c=>({...c,points:c.geo_polygon.map(to)})),labels=this.labels(this.labelCards(cards),width,height,minSize,fixedSize);
  const polygons=cards.map(c=>`<polygon points="${c.points.map(p=>p.join(',')).join(' ')}" fill="${done.has(c.id)?'#52aa82':cardColor(c)}" fill-opacity="${done.has(c.id)?'.38':'.12'}" stroke="${done.has(c.id)?'#187149':cardColor(c)}" stroke-width="1.5"/>`).join(''),outer=this.boundary().length?`<polygon points="${this.boundary().map(to).map(p=>p.join(',')).join(' ')}" fill="none" stroke="#b83b35" stroke-width="3" stroke-dasharray="8 5"/>`:'';
  const visible=labels.filter(l=>!l.overflow),leaders=visible.filter(l=>l.leader).map(l=>`<line x1="${l.anchorX}" y1="${l.anchorY}" x2="${l.x}" y2="${l.y}" stroke="#263f4d" stroke-width="2" stroke-linecap="round"/>`).join('');
  return {markup:polygons+outer+leaders+visible.map(l=>`<rect x="${l.x-l.width/2}" y="${l.y-l.height/2}" width="${l.width}" height="${l.height}" rx="3" fill="white" fill-opacity=".92"/><text x="${l.x}" y="${l.y}" text-anchor="middle" dominant-baseline="central" font-family="Arial" font-size="${l.size.toFixed(1)}" font-weight="bold" fill="#183746">${esc(l.number)}</text>`).join(''),overflow:labels.filter(l=>l.overflow).map(l=>l.number)};
 },
 draw(){if(!this.map||!this.layer)return;this.layer.clearLayers();const done=this.completedIds(),cards=this.cards(),size=this.map.getSize(),to=p=>{const a=this.map.latLngToContainerPoint([p[1],p[0]]);return [a.x,a.y];};
  for(const c of cards)L.polygon(c.geo_polygon.map(p=>[p[1],p[0]]),{color:done.has(c.id)?'#187149':cardColor(c),weight:1.5,fillColor:done.has(c.id)?'#52aa82':cardColor(c),fillOpacity:done.has(c.id)?.38:.12}).addTo(this.layer).bindTooltip(()=>(this.showNumbers()?ui('Kort')+' '+esc(c.number)+' · ':'')+ui(done.has(c.id)?'gennemgået':'ikke gennemgået'));
  if(this.boundary().length)L.polygon(this.boundary().map(p=>[p[1],p[0]]),{color:'#b83b35',weight:3,fill:false,dashArray:'8 5',interactive:false}).addTo(this.layer);
  const labels=this.labels(this.labelCards(cards.map(c=>({...c,points:c.geo_polygon.map(to)}))),size.x,size.y);
  for(const label of labels.filter(l=>!l.overflow)){const at=this.map.containerPointToLatLng([label.x,label.y]);if(label.leader)L.polyline([this.map.containerPointToLatLng([label.anchorX,label.anchorY]),at],{color:'#263f4d',weight:2,opacity:1,interactive:false}).addTo(this.layer);L.marker(at,{interactive:false,icon:L.divIcon({className:'reportMapLabel',html:`<span style="font-size:${label.size.toFixed(1)}px">${esc(label.number)}</span>`,iconSize:[0,0]})}).addTo(this.layer);}
  const notice=el('reportMapLabelNotice'),overflow=labels.filter(l=>l.overflow).map(l=>l.number);if(notice){notice.hidden=!overflow.length;notice.textContent=this.overflowText(overflow);}
 },
 overflowText(numbers,localized=true){const key=this.showAreas()?'Områdenavne uden plads på kortet:':'Kortnumre uden plads på kortet:';return numbers.length?(localized?I18n.text(key):key)+' '+numbers.join(', '):'';},
 printFrame(){
  // Match the map area left by the A4 margins, heading and attribution.
  return this.aspectRatio()>1.25?{width:1068,height:600}:{width:720,height:940};
 },
 printCrop(map,size,frame){
  // Crop the loaded tiles to the district and retain the page ratio where it fits.
  const points=this.points().map(([lng,lat])=>map.latLngToContainerPoint([lat,lng]));
  const xs=points.map(p=>p.x),ys=points.map(p=>p.y);
  const padding=Math.max(8,Math.round(Math.min(size.x,size.y)*.025));
  const left=Math.max(0,Math.floor(Math.min(...xs))-padding),right=Math.min(size.x,Math.ceil(Math.max(...xs))+padding);
  const top=Math.max(0,Math.floor(Math.min(...ys))-padding),bottom=Math.min(size.y,Math.ceil(Math.max(...ys))+padding);
  const ratio=frame.width/frame.height,baseHeight=Math.max(bottom-top,(right-left)/ratio);
  const width=Math.min(size.x,Math.ceil(baseHeight*ratio)),height=Math.min(size.y,Math.ceil(baseHeight));
  const x=Math.max(0,Math.min(size.x-width,Math.floor((left+right-width)/2)));
  const y=Math.max(0,Math.min(size.y-height,Math.floor((top+bottom-height)/2)));
  return {x,y,width,height};
 },
 blankSnapshot(mode){
  const points=this.points(),{width,height}=this.printFrame(),padding=28;
  if(!points.length)return '<p class="hint">Ingen geografiske distriktsgrænser er registreret.</p>';
  const project=p=>[p[0]*Math.PI/180,Math.log(Math.tan(Math.PI/4+Math.max(-85,Math.min(85,p[1]))*Math.PI/360))],coords=points.map(project);
  const xs=coords.map(p=>p[0]),ys=coords.map(p=>p[1]),west=Math.min(...xs),east=Math.max(...xs),south=Math.min(...ys),north=Math.max(...ys);
  const scale=Math.min((width-2*padding)/Math.max(east-west,1e-8),(height-2*padding)/Math.max(north-south,1e-8));
  const to=p=>{const [x,y]=project(p);return [width/2+(x-(west+east)/2)*scale,height/2-(y-(south+north)/2)*scale];};
  const overlays=this.overlays(to,width,height,this.completedIds(mode),12,true),language=I18n.language();
  const local=this.offline()?[...(GeoUI.data.roads||[]),...(GeoUI.data.dividers||[]),...(GeoUI.data.buildings||[])].filter(r=>r.points?.length>=2).map(r=>{const p=r.points.map(to);if(Math.max(...p.map(v=>v[0]))<0||Math.min(...p.map(v=>v[0]))>width||Math.max(...p.map(v=>v[1]))<0||Math.min(...p.map(v=>v[1]))>height)return '';const points=p.map(v=>v.join(',')).join(' ');return r.entity==='building'?`<polygon points="${points}" fill="#d5ddd4" stroke="#a6b6ac" stroke-width=".5"/>`:`<polyline points="${points}" fill="none" stroke="#bcc6c7" stroke-width="2"/>`;}).join(''):'';
  return '<div class="reportMapSnapshot"><svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 '+width+' '+height+'" role="img" aria-label="Distriktsgrænser uden baggrundskort"><rect width="'+width+'" height="'+height+'" fill="#edf1ed"/>'+local+overlays.markup+'</svg></div><p class="hint">'+(this.showNumbers()?(language==='en'?'No basemap: territory boundaries and numbers are preserved.':'Uden baggrundskort: distriktsgrænser og numre er bevaret.'):(language==='en'?'No basemap: territory boundaries are preserved.':'Uden baggrundskort: distriktsgrænser er bevaret.'))+(local?' © OpenStreetMap-bidragsydere · openstreetmap.org/copyright.':'')+' '+this.legend(true)+' '+this.missingCount()+' '+(language==='en'?'territories lack geographic boundaries.':'kort mangler geografisk grænse.')+'</p>'+(overlays.overflow.length?'<p class="hint">'+esc(this.overflowText(overlays.overflow,false))+'</p>':'');
 },
 async printable({withoutBackground=false,mode}={}){if(!this.points().length)return '<p class="hint"><span data-ui="Ingen distriktskort har en geografisk grænse endnu.">Ingen distriktskort har en geografisk grænse endnu.</span></p>';if(withoutBackground||this.offline()&&!state.offline_basemap?.available)return this.blankSnapshot(mode);const map=this.map,tiles=this.tiles;if(!map||!tiles||this.tileFailed)throw Error('OpenStreetMap-kortet er ikke klar til rapporten.');this.fit();await new Promise(r=>setTimeout(r,200));const deadline=Date.now()+this.tileTimeoutMs;while(tiles.isLoading()||map._animatingZoom||map._panAnim?._inProgress){if(this.map!==map||this.tileFailed||Date.now()>deadline)throw Error('Rapportkortet kunne ikke indlæses inden tidsgrænsen.');await new Promise(r=>setTimeout(r,100));}if(this.map!==map||this.tileFailed)throw Error('Rapportkortet er ændret eller kan ikke indlæses.');const frame=this.printFrame(),crop=this.printCrop(map,map.getSize(),frame),capture=MapExport.captureMap(map,tiles,crop),width=frame.width,height=width*crop.height/crop.width,done=this.completedIds(mode),project=p=>[p[0]*Math.PI/180,Math.log(Math.tan(Math.PI/4+p[1]*Math.PI/360))];const [w,s]=project(capture.viewBounds.slice(0,2)),[e,n]=project(capture.viewBounds.slice(2)),to=p=>{const a=project(p);return [(a[0]-w)/(e-w)*width,(n-a[1])/(n-s)*height];};
  const overlays=this.overlays(to,width,height,done,12/Math.min(frame.width/width,frame.height/height),true);return `<div class="reportMapSnapshot"><svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 ${width} ${height}" role="img" aria-label="Gennemgåede distrikter på OpenStreetMap"><image href="${capture.backgroundImage}" width="${width}" height="${height}"/>${overlays.markup}</svg></div><p class="hint">Kort: © OpenStreetMap-bidragsydere · openstreetmap.org/copyright · ${this.legend()} ${this.missingCount()} kort mangler geografisk grænse.</p>${overlays.overflow.length?`<p class="hint">${esc(this.overflowText(overlays.overflow,false))}</p>`:''}`;
 }
};
