'use strict';
const M=DemoModel,KEY='ltm-fictional-demo-v1',LANG='ltm-demo-language';
let mobileMenuOpen=false,showAssignedPublishers=false;
function setMenu(open,returnFocus=false){mobileMenuOpen=!!open;document.body.classList.toggle('menuOpen',mobileMenuOpen);const button=el('menu');button.setAttribute('aria-expanded',String(mobileMenuOpen));button.setAttribute('aria-label',mobileMenuOpen?t('Luk menu','Close menu'):t('Åbn menu','Open menu'));if(returnFocus)button.focus();}
let demoRole='admin',lang='en',data,screen='home',search='',filter='all',area='',color='status',selected='',reportMode='service',historyQuery='',reportYear,calendarYear,maps=[],toastTimer,dirty=false,memoryOnly=false;
try{lang=localStorage.getItem(LANG)==='da'?'da':'en';const raw=localStorage.getItem(KEY);if(raw){const s=JSON.parse(raw);if(s.schema===1&&s.fictional===true&&['cards','areas','publishers','loans','completions','notes','visits'].every(k=>Array.isArray(s[k])))data=s;}}catch{memoryOnly=true;}
if(!data)data=M.seed();
data.today=M.day(new Date());
M.linkLegacyCompletions(data);
function resetReport(){
 reportMode='service';historyQuery='';reportYear=M.year(data.today);calendarYear=Number(data.today.slice(0,4));
}
resetReport();
const el=id=>document.getElementById(id),t=(da,en)=>lang==='en'?en:da,e=v=>String(v??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c])),fmt=s=>s?new Date(s+'T12:00:00').toLocaleDateString(lang==='en'?'en-GB':'da-DK'):'—';
// Shared labels/colours keep the map and its legend in agreement.
const mapColours={assigned:'#4e95cc',folder:'#49a076',box:'#a48b6b',recent:'#499c77',middle:'#ba9a5a',older:'#b67562'};
function mapLegend(){const items=color==='age'?[['recent',t('Under 90 dage','Under 90 days')],['middle',t('90–179 dage','90–179 days')],['older',t('180+ dage eller ukendt','180+ days or unknown')]]:[['assigned',t('Udleveret','Assigned')],['folder',t('I mappen','In the carry folder')],['box',t('I kassen','In the storage box')]];return items.map(([key,text])=>`<span><i class="dot" style="background:${mapColours[key]}"></i>${text}</span>`).join('');}
function errorMessage(error){const message=String(error?.message||error);if(lang==='en')return message;return ({
 'Choose a card and publisher.':'Vælg et kort og en forkynder.',
 'This card is already assigned.':'Kortet er allerede udleveret.',
 'Choose a valid assignment date.':'Vælg en gyldig udleveringsdato, senest i dag.',
 'This card is not assigned.':'Kortet er ikke udleveret.',
 'Choose a return date after assignment and no later than today.':'Vælg en indleveringsdato fra udleveringsdatoen til i dag.',
 'The note is too long.':'Noten er for lang.',
 'Only available cards can be moved.':'Kun ledige kort kan flyttes.',
 'Check the number and name.':'Kontrollér kortnummer og navn.',
 'The card number already exists.':'Kortnummeret findes allerede.',
 'Choose an area and type.':'Vælg et område og en type.',
 'Choose where the physical card is kept.':'Vælg, hvor det fysiske kort ligger.',
 'This assignment is no longer available.':'Udleveringen findes ikke længere.',
 'The date overlaps another assignment for this card.':'Datoen overlapper en anden udlevering af samme kort.'
 })[message]||message;}
const card=id=>data.cards.find(c=>c.id===id),areaName=id=>data.areas.find(a=>a.id===id)?.name||'—',person=id=>data.publishers.find(p=>p.id===id)?.name||'—',byNumber=(a,b)=>a.number.localeCompare(b.number,undefined,{numeric:true});
const label=s=>({assigned:t('Udleverede distriktskort','Assigned territories'),folder:t('Kort i mappen','Cards in the carry folder'),box:t('Kort i kassen','Cards in the storage box')}[s]||s),badge=c=>`<span class="badge ${M.position(data,c)}">${label(M.position(data,c))}</span>`;
function toast(s){el('toast').textContent=s;el('toast').hidden=false;clearTimeout(toastTimer);toastTimer=setTimeout(()=>el('toast').hidden=true,4000);}
function save(){try{localStorage.setItem(KEY,JSON.stringify(data));memoryOnly=false;}catch{memoryOnly=true;toast(t('Kun gemt i denne åbne fane · browserlagring er ikke tilgængelig.','Kept in this tab only · browser storage is unavailable.'));}return !memoryOnly;}
function dispose(){maps.forEach(m=>m.remove());maps=[];}
function close(force=false){if(dirty&&!force&&!confirm(t('Luk formularen uden at gemme?','Close this form without saving?')))return false;dirty=false;el('dialog').close();document.body.classList.remove('printingCard');render();return true;}
function dialog(html){if(el('dialog').open&&!close())return;dirty=false;el('dialog').innerHTML='<button class="dialogClose" data-do="close" aria-label="'+t('Luk','Close')+'">×</button><p class="eyebrow">DEMO · '+t('OPDIGTEDE DATA','FICTIONAL DATA')+'</p>'+html+'<p class="dialogError" id="error" role="alert"></p>';el('dialog').showModal();el('dialog').scrollTop=0;}
function title(name,sub,action=''){return `<div class="top pageTitle"><div><h1>${name}</h1><p>${sub}</p></div>${action}</div>`;}
function yearLabel(y){return `${y-1}/${y}`;}
function yearSelect(mode){
 const calendar=mode==='calendar',readYear=calendar?date=>Number(date.slice(0,4)):M.year;
 const chosen=calendar?calendarYear:reportYear,id=calendar?'calendarYear':'reportYear';
 const years=[...new Set([readYear(data.today),chosen,...data.completions.map(c=>readYear(c.date))])].sort((a,b)=>b-a);
 return `<label class="demoYear">${calendar?t('Kalenderår','Calendar year'):t('Tjenesteår','Service year')}
  <select id="${id}">${years.map(y=>`<option value="${y}" ${chosen===y?'selected':''}>${calendar?y:yearLabel(y)}</option>`).join('')}</select></label>`;
}
function visible(){const q=search.toLocaleLowerCase();return data.cards.filter(c=>(filter==='all'||M.position(data,c)===filter)&&(!area||c.area_id===area)&&(!q||[c.number,c.name,areaName(c.area_id),...c.addresses.map(a=>a.road+' '+a.number)].join(' ').toLocaleLowerCase().includes(q))).sort(byNumber);}
function filters(withColor=false){return `<div class="toolbar noPrint"><input id="search" type="search" placeholder="${t('Søg nummer, navn eller vej…','Search number, name or road…')}" value="${e(search)}" aria-label="${t('Søg distrikter','Search territories')}"><select id="filter" aria-label="${t('Placering','Location')}"><option value="all">${t('Alle distriktskort','All territory cards')}</option>${['assigned','folder','box'].map(s=>`<option value="${s}" ${filter===s?'selected':''}>${label(s)}</option>`).join('')}</select><select id="area" aria-label="${t('Område','Area')}"><option value="">${t('Alle områder','All areas')}</option>${data.areas.map(a=>`<option value="${a.id}" ${a.id===area?'selected':''}>${e(a.name)}</option>`).join('')}</select>${withColor?`<select id="color" aria-label="${t('Farver','Colours')}"><option value="status" ${color==='status'?'selected':''}>${t('Farve efter placering','Colour by location')}</option><option value="age" ${color==='age'?'selected':''}>${t('Farve efter gennemgang','Colour by completion')}</option></select>`:''}</div>`;}
function table(cards,desk=false){return `<div class="tablewrap tableWrap"><table><thead><tr><th>${t('Kort','Card')}</th><th>${t('Område','Area')}</th><th>${t('Senest gennemgået','Last completed')}</th><th>${t('Status','Status')}</th><th></th></tr></thead><tbody>${cards.map(c=>`<tr class="cardRow" tabindex="0" data-card="${e(c.id)}" aria-label="${t('Åbn kort','Open card')} ${e(c.number)}"><td><b class="number">${e(c.number)}</b><small>${e(c.name||t('Midlertidigt kort','Temporary card'))}</small></td><td>${e(areaName(c.area_id))}<small>${c.kind==='Land'?t('Land','Rural'):c.kind==='By'?t('By','Urban'):t('Ukendt','Unknown')}</small></td><td>${fmt(c.last_completed)}<small>${M.count(c)} ${t('besøg','visits')}</small></td><td>${badge(c)}</td><td><div class="toolbar" style="margin:0">${desk?`<button data-do="${M.active(data,c.id)?'return':'assign'}" data-id="${e(c.id)}" class="${M.active(data,c.id)?'':'primary'}">${M.active(data,c.id)?t('Indlever','Return'):t('Udlever','Assign')}</button>`:''}${demoRole==='admin'?`<button data-do="map-card" data-id="${e(c.id)}">${t('Se på kort','Show on map')}</button>`:''}</div></td></tr>`).join('')}</tbody></table></div>${cards.length?'':`<p class="empty">${t('Ingen kort matcher filtrene.','No cards match these filters.')}</p>`}`;}
function chart(period){
 const date=new Date(period.start+'T12:00:00'),months=[];
 date.setDate(1);
 for(;M.day(date)<period.end;date.setMonth(date.getMonth()+1)){
  const key=M.day(date).slice(0,7);
  const label=date.toLocaleDateString(lang==='en'?'en-GB':'da-DK',{month:'short',year:'2-digit'});
  const n=data.completions.filter(x=>x.date.startsWith(key)&&M.inPeriod(x.date,period)).length;
  months.push({key,label,n});
 }
 const max=Math.max(1,...months.map(m=>m.n));
 const co=data.visits.map(v=>v.date).filter(date=>M.inPeriod(date,period)).sort().at(-1);
 return `<div class="chart">${months.map(m=>`<div class="barItem" title="${e(m.key)} · ${m.n}"><b>${m.n}</b><span class="bar" style="height:${Math.max(2,m.n/max*110)}px"></span><small>${e(m.label)}</small>
 ${co?.startsWith(m.key)?'<span class="coLine" aria-hidden="true"></span>':''}</div>`).join('')}</div>
 ${co?`<p class="hint">↑ ${t('Sidste KTM-besøg','Last CO visit')} · ${fmt(co)}</p>`:''}`;
}
function followupItems(){const rows=[];for(const c of data.cards){if(c.temporary)rows.push({card:c,text:t('Midlertidigt kort · vejliste mangler','Temporary card · address list missing')});if(!c.area_id)rows.push({card:c,text:t('Mangler område','Missing area')});const l=M.active(data,c.id);if(l&&(Date.parse(data.today)-Date.parse(l.assigned))/86400000>123)rows.push({card:c,text:t('Langvarig udlevering · følg op','Long-running assignment · follow up')});}return rows;}
function followups(){const rows=followupItems();return title(t('Opfølgninger','Follow-ups'),t('Opdigtede eksempler på kortkontrol og udleveringer.','Fictional examples of card checks and assignments.'))+`<section class="panel"><p>${t('Til opfølgning:','Follow-up items:')} ${rows.length}</p>${rows.map(r=>`<article class="line followupRow"><div><strong>${t('Kort','Card')} ${e(r.card.number)}</strong><p>${e(r.text)}</p></div><button data-do="open" data-id="${e(r.card.id)}">${t('Åbn kort','Open card')}</button></article>`).join('')||`<p>${t('Ingen punkter i dette eksempel.','No items in this example.')}</p>`}<p class="hint">${t('Den installerede app viser også hver ændret printside og adresseændringer. Import og ægte printgodkendelser er ikke en del af demoen.','The installed app also lists each changed print side and address change. Import and real print approvals are not part of the demo.')}</p></section>`;}
function addresses(){return title(t('Kort og adresser','Cards and addresses'),t('Kun opdigtede adresser · ingen privat import.','Fictional addresses only · no private import.'))+`<section class="panel"><div class="tablewrap"><table><thead><tr><th>${t('Kort','Card')}</th><th>${t('Adresse','Address')}</th><th>${t('Besøg','Visits')}</th></tr></thead><tbody>${data.cards.flatMap(c=>c.addresses.map(a=>`<tr><td><button class="link" data-do="open" data-id="${e(c.id)}">${e(c.number)}</button></td><td>${e(a.road)} ${e(a.number)}</td><td>${Number(a.count||1)}</td></tr>`)).slice(0,100).join('')}</tbody></table></div></section>`;}
function home(){
 const p=M.period(data.today),s=M.stats(data,p),facts=M.dashboardFacts(data,p),total=data.cards.length;
 const pct=total?Math.round(facts.covered/total*100):0;
 const fullYear=Date.parse(M.year(data.today)+'-09-01')-Date.parse(p.start);
 const goal=Math.round((Date.parse(p.end)-Date.parse(p.start))/fullYear*100);
 const pending=data.notes.filter(n=>!n.resolved&&n.task).length,items=followupItems();
 const days=value=>value===null?'—':value+' '+t('dage','days');
 const stock=[['folder',s.folder],['box',s.box]];
 return `<section class="dashboardHero demoWelcome"><div><h1>${t('Dit overblik','Your overview')}</h1><p>${t('Velkommen, demobruger','Welcome, demo user')}</p></div><button class="primary" data-go="desk">${t('Gå til daglig brug','Open the territory desk')}</button></section>
 <div class="demoDashboardPrimary">
  <section class="panel demoCoverage"><div class="demoCoverageHeading"><div><h2>${t('Dækning i tjenesteåret','Coverage in the service year')}</h2><p class="hint">${yearLabel(M.year(data.today))}</p></div><strong>${pct}%</strong></div>
   <progress max="100" value="${pct}" aria-label="${t('Dækning i tjenesteåret','Coverage in the service year')}"></progress>
   <div class="demoCoverageDetails"><span>${facts.covered} ${t('af','of')} ${total} ${t('forskellige kort gennemgået','different cards completed')}</span><span>${t('Mål i dag','Target today')} · ${goal}%</span></div>
   <p class="demoCoverageVisits"><strong>${facts.visits}</strong> ${t('anslåede besøg på gennemgåede kort','estimated visits on completed cards')}</p>
  </section>
  <section class="panel demoSpotlight"><h2>${t('Ældste kort i rækken','Oldest card in the queue')}</h2>
   ${facts.oldest?`<button class="link" data-do="open" data-id="${e(facts.oldest.id)}">${days(facts.oldestDays)}</button>`:'<strong>—</strong>'}
   <p>${t('Tid siden sidste gennemgang af det ældste ledige kort med kendt dato.','Time since the oldest available card with a known date was completed.')}</p>
  </section>
  <section class="panel demoSpotlight"><h2>${t('Gennemsnitlig gennemgangstid','Average completion time')}</h2>
   <strong>${days(facts.average)}</strong><p>${t('Fra udlevering til aflevering med gennemgang i de seneste 12 måneder.','From assignment to confirmed completion within the last 12 months.')}</p>
  </section>
 </div>
 <div class="demoFactsHeader"><h2>${t('Kortenes placering','Card locations')}</h2><div class="actions">
  <button class="primary" data-do="dashboard-stats" aria-haspopup="dialog">${t('Flere statistikker','More statistics')}</button>
  <button data-do="dashboard-popularity" aria-haspopup="dialog">${t('Popularitet','Popularity')}</button>
 </div></div>
 <div class="dashboardShortcuts demoFacts"><button data-go="territories" data-preset="assigned"><span>${t('Udleveret nu','Currently assigned')}</span><strong>${s.assigned}</strong></button>
  ${stock.map(([key,n])=>`<button data-go="territories" data-preset="${key}"><span>${label(key)}</span><strong>${n}</strong></button>`).join('')}
  <button data-go="tasks"><span>${t('Åbne opgaver','Open tasks')}</span><strong>${pending}</strong></button>
 </div>
 <div class="dashboardLower"><section class="panel dashboardTrend"><h3>${t('Gennemgange pr. måned','Monthly completions')}</h3>${chart(p)}</section>
 <section class="panel dashboardAttention"><h3>${t('Opfølgninger','Follow-ups')}</h3><p>${t('Til opfølgning','Follow-up items')} · ${items.length}</p>
  ${items.slice(0,3).map(r=>`<button class="attentionCard" data-do="open" data-id="${e(r.card.id)}"><span>${t('Kort','Card')} ${e(r.card.number)}<small>${e(r.text)}</small></span></button>`).join('')}
  <button class="attentionLink" data-go="followups">${t('Åbn opfølgninger','Open follow-ups')}</button>
 </section></div>`;
}
function dashboardStatistics(){
 const options=[['service',t('Tjenesteår','Service year')],['calendar',t('Kalenderår','Calendar year')],['rolling',t('Seneste 12 måneder','Last 12 months')]];
 dialog(`<h2>${t('Flere statistikker','More statistics')}</h2><div class="demoStatistics">${options.map(([key,label])=>{
  const p=M.period(data.today,key),s=M.stats(data,p),facts=M.dashboardFacts(data,p);
  return `<section class="panel"><h3>${label}</h3><p class="hint">${fmt(p.start)} – ${fmt(M.offset(p.end,-1))}</p>
   <dl><dt>${t('Registrerede gennemgange','Recorded completions')}</dt><dd>${s.events}</dd><dt>${t('Forskellige gennemgåede kort','Different cards completed')}</dt><dd>${facts.covered}</dd><dt>${t('Anslåede besøg på gennemgåede kort','Estimated visits on completed cards')}</dt><dd>${facts.visits}</dd></dl></section>`;
 }).join('')}</div>`);
}
function popularityResults(){
 const period=M.period(data.today,el('popularityPeriod').value),metric=el('popularityMetric').value;
 const direction=el('popularityOrder').value==='least'?1:-1;
 const rows=M.popularity(data,period,metric,direction).map(({card,assignments,completions})=>
  `<tr><th scope="row">${e(card.number)} · ${e(card.name)}</th><td>${assignments}</td><td>${completions}</td></tr>`).join('');
 el('popularityResults').innerHTML=`<p class="hint">${fmt(period.start)} – ${fmt(M.offset(period.end,-1))}</p>
 <div class="tablewrap"><table><thead><tr><th scope="col">${t('Kort','Territory')}</th><th scope="col">${t('Udleveringer','Assignments')}</th><th scope="col">${t('Gennemgange','Completions')}</th></tr></thead><tbody>${rows}</tbody></table></div>`;
}
function dashboardPopularity(){
 dialog(`<h2>${t('Popularitet af distriktskort','Territory popularity')}</h2><p>${t('Udleveringer og gennemgange tælles hver for sig.','Assignments and completions are counted separately.')}</p>
 <div class="demoPopularityFilters">
 <label>${t('Periode','Period')}<select id="popularityPeriod"><option value="rolling">${t('Seneste 12 måneder','Last 12 months')}</option><option value="service">${t('Tjenesteår','Service year')}</option><option value="calendar">${t('Kalenderår','Calendar year')}</option></select></label>
 <label>${t('Sortér efter','Sort by')}<select id="popularityMetric"><option value="completions">${t('Gennemgange','Completions')}</option><option value="assignments">${t('Udleveringer','Assignments')}</option></select></label>
 <label>${t('Rækkefølge','Order')}<select id="popularityOrder"><option value="most">${t('Flest først','Most first')}</option><option value="least">${t('Færrest først','Fewest first')}</option></select></label>
 </div><div id="popularityResults" aria-live="polite"></div>`);
 if(el('popularityResults'))popularityResults();
}
function desk(){
 return title(t('Daglig brug','Territory desk'),t('Find kortet, udlever det eller registrer en aflevering.','Find a card, assign it or record a return.'),
  `<div class="actions"><button class="primary" data-do="assign-many">${t('Udlever flere kort','Assign several cards')}</button><button data-do="return-publisher">${t('Aflever pr. forkynder','Return by publisher')}</button></div>`)+
  `<section class="panel">${filters()}${table(visible(),true)}</section>`;
}
function assignmentBatch(){
 const options=data.cards.filter(c=>!M.active(data,c.id)).sort(byNumber);
 const cards=options.map(c=>`<label class="demoBatchChoice"><input type="checkbox" name="card" value="${e(c.id)}"> <span>${e(c.number)} · ${e(c.name)}</span></label>`).join('');
 const publishers=data.publishers.map(p=>`<option value="${e(p.id)}">${e(p.name)}</option>`).join('');
 dialog(`<h2>${t('Udlever flere kort','Assign several cards')}</h2><form data-form="assign-many">
  <label>${t('Forkynder','Publisher')}<select name="publisher" required>${publishers}</select></label>
  <label>${t('Udleveringsdato','Assignment date')}<input type="date" name="date" value="${data.today}" max="${data.today}" required></label>
  <fieldset class="demoBatchOptions"><legend>${t('Vælg op til fem ledige kort','Select up to five available cards')}</legend>${cards}</fieldset>
  <p id="error" role="alert"></p><button class="primary">${t('Udlever valgte kort','Assign selected cards')}</button></form>`);
}
function returnPublisher(){
 const people=data.publishers.filter(p=>data.loans.some(loan=>loan.publisher_id===p.id&&!loan.returned));
 dialog(`<h2>${t('Aflever pr. forkynder','Return by publisher')}</h2>${people.length?
  `<label>${t('Forkynder','Publisher')}<select id="returnPublisher"><option value="">${t('Vælg forkynder','Select publisher')}</option>${people.map(p=>`<option value="${e(p.id)}">${e(p.name)}</option>`).join('')}</select></label><div id="returnCards"></div>`:
  `<p>${t('Ingen aktive udleveringer.','No active assignments.')}</p>`}`);
}
function returnPublisherCards(publisher){
 const loans=data.loans.filter(loan=>!loan.returned&&loan.publisher_id===publisher);
 el('returnCards').innerHTML=loans.length?`<form data-form="return-publisher">
  <label>${t('Afleveringsdato','Return date')}<input type="date" name="date" value="${data.today}" max="${data.today}" required></label>
  <fieldset class="demoBatchOptions"><legend>${t('Vælg kort til aflevering','Select cards to return')}</legend>
  ${loans.map(loan=>`<div class="demoReturnChoice"><label><input type="checkbox" name="card" value="${e(loan.card_id)}"> ${e(card(loan.card_id).number)} · ${e(card(loan.card_id).name)}</label><label><input type="checkbox" name="completed" value="${e(loan.card_id)}"> ${t('Fuldt gennemgået','Fully completed')}</label></div>`).join('')}
  </fieldset><p id="error" role="alert"></p><button class="primary">${t('Aflever valgte kort','Return selected cards')}</button></form>`:'';
}
function applyBatch(form, values){
 const fields=new FormData(form),cards=fields.getAll('card'),completed=new Set(fields.getAll('completed'));
 if(!cards.length)throw Error(t('Vælg mindst ét kort.','Select at least one card.'));
 if(form.dataset.form==='assign-many'&&cards.length>5)throw Error(t('Vælg højst fem kort.','Select no more than five cards.'));
 const next=JSON.parse(JSON.stringify(data));
 for(const id of cards){
  if(form.dataset.form==='assign-many')M.assign(next,id,values.publisher,values.date);
  else M.finish(next,id,values.date,completed.has(id));
 }
 data=next;
}
function territories(){return title(t('Distriktskort','Territory cards'),t('Søg i kortene, og klik på hele linjen for at åbne.','Search the cards and click anywhere on a row to open.'),`<button class="primary" data-do="new-card">＋ ${t('Tilføj midlertidigt kort','Add temporary card')}</button>`)+`<section class="panel">${filters()}${table(visible())}</section>`;}
function overview(){return title(t('Kortoversigt','Territory map'),t('Se placering og gennemgang med enkle filtre.','Explore location and completion using simple filters.'))+`<section class="panel">${filters(true)}<div id="overviewMap" class="map"></div><div class="mapLegend">${mapLegend()}</div><p class="mapCaption">${t('Alle grænser og besøg her er opdigtede eksempler. Kortbaggrund: OpenStreetMap.','All boundaries and visit locations here are invented examples. Map background: OpenStreetMap.')}</p><p>${visible().length} ${t('kort matcher filtrene. Klik på en flade for at åbne.','cards match these filters. Click a territory to open it.')}</p></section>`;}
function publishers(){return title(t('Forkyndere','Publishers'),t('Se hvem der har hvilke distriktskort.','See who has which territory cards.'),`<button data-do="new-publisher">＋ ${t('Tilføj demoforkynder','Add demo publisher')}</button>`)+`<section class="panel"><label class="demoPublisherFilter"><input type="checkbox" id="assignedPublishers" ${showAssignedPublishers?'checked':''}> ${t('Vis kun forkyndere med udleverede kort','Show only publishers with assigned cards')}</label>${data.publishers.filter(p=>!showAssignedPublishers||data.loans.some(l=>l.publisher_id===p.id&&!l.returned)).map(p=>{const loans=data.loans.filter(l=>l.publisher_id===p.id&&!l.returned);return `<div class="listLine"><div><b>${e(p.name)}</b><p class="hint">${loans.length} ${t('udleverede distriktskort','assigned territory cards')}</p></div><div class="toolbar" style="margin:0">${loans.map(l=>`<button data-do="open" data-id="${e(l.card_id)}">${e(card(l.card_id)?.number)}</button>`).join('')||'—'}</div></div>`;}).join('')}</section>`;}
function tasks(){return title(t('Opgaver og noter','Tasks and notes'),t('Et samlet sted til opfølgning.','One place for follow-up.'),`<button data-do="new-note">＋ ${t('Tilføj note','Add note')}</button>`)+`<section class="panel">${data.notes.slice().sort((a,b)=>Number(a.resolved)-Number(b.resolved)||b.date.localeCompare(a.date)).map(n=>`<div class="listLine ${n.resolved?'taskDone':''}"><div><p class="detailNotes">${e(n.text)}</p><small class="hint">${fmt(n.date)}${n.card_id?' · '+t('Kort','Card')+' '+e(card(n.card_id)?.number):''} · ${n.task?t('Opgave','Task'):t('Note','Note')}</small></div><button data-do="resolve" data-id="${e(n.id)}">${n.resolved?t('Genåbn','Reopen'):t('Afslut','Complete')}</button></div>`).join('')||`<p class="empty">${t('Ingen noter endnu.','No notes yet.')}</p>`}</section>`;}
const reportTabs=[
 ['calendar','Kalenderår','Calendar year'],['service','Tjenesteår','Service year'],
 ['rolling','Seneste 12 måneder','Last 12 months'],['history','Korthistorik','Card history'],['visits','KTM-besøg','CO visits']
];
function reportPeriod(mode=reportMode){return M.period(data.today,mode,mode==='calendar'?calendarYear:reportYear);}
function reportDates(p){return `${fmt(p.start)} – ${fmt(M.offset(p.end,-1))}`;}
function reportHeading(mode){
 const [,da,en]=reportTabs.find(([key])=>key===mode);
 const year=mode==='calendar'?calendarYear:mode==='service'?yearLabel(reportYear):'';
 return [t(da,en),year].filter(Boolean).join(' ');
}
const reportLabels=()=>({
 events:t('Gennemgange','Completions'),total:t('Aktuelle distrikter','Current territories'),
 covered:t('Gennemgåede aktuelle distrikter','Current territories completed'),
 missing:t('Ikke registreret gennemgået i perioden','No completion recorded in the period'),
 missingAssigned:t('Heraf udleveret nu','Of these, currently assigned'),
 missingHome:t('Heraf hjemme nu','Of these, currently available')
});
function reportMetrics(stats){
 return `<div class="metrics">${Object.entries(reportLabels()).map(([key,label])=>
  `<div><small>${label}</small><strong>${stats[key]}</strong></div>`).join('')}</div>`;
}
const reportMark=()=>`<div class="eyebrow reportMark">DEMO · ${t('OPDIGTEDE DATA','FICTIONAL DATA')}</div>`;
function printableReportMap(cards,covered){
 const polygons=cards.filter(c=>c.polygon.length>=3).map(c=>({id:c.id,points:c.polygon.map(([lng,lat])=>
  [lng*Math.PI/180,Math.log(Math.tan(Math.PI/4+lat*Math.PI/360))])}));
 if(!polygons.length)return '';
 const points=polygons.flatMap(c=>c.points),xs=points.map(p=>p[0]),ys=points.map(p=>p[1]);
 const left=Math.min(...xs),right=Math.max(...xs),bottom=Math.min(...ys),top=Math.max(...ys);
 const scale=Math.min(660/(right-left),355/(top-bottom));
 if(!Number.isFinite(scale))return '';
 const width=(right-left)*scale,height=(top-bottom)*scale,x=(700-width)/2,y=(395-height)/2;
 return `<svg class="printOnly reportPrintMap" viewBox="0 0 700 395" role="img" aria-label="${t('Opdigtede distriktsgrænser','Fictional territory boundaries')}">
 <rect width="700" height="395" fill="#edf1ef"/>
 <rect x="${x-8}" y="${y-8}" width="${width+16}" height="${height+16}" fill="none" stroke="#b74337" stroke-width="2" stroke-dasharray="6 4"/>
 ${polygons.map(c=>`<polygon points="${c.points.map(([lng,lat])=>[(x+(lng-left)*scale).toFixed(2),(y+(top-lat)*scale).toFixed(2)].join(',')).join(' ')}"
  fill="${covered.has(c.id)?'#81bd9b':'#d6dfe4'}" stroke="${covered.has(c.id)?'#257648':'#657887'}" stroke-width="1.5"/>`).join('')}</svg>`;
}
function reportDetails(period,s){
 const labels=reportLabels(),rows=[['total','assigned','home'],['missing','missingAssigned','missingHome']];
 return `<section class="report">${reportMark()}<h2>${t('Aktuelle distrikter og udlevering','Current territories and assignments')}</h2>
 <p>${t('Status den','Status as of')} ${fmt(data.today)}</p><div class="tablewrap"><table>
 <thead><tr><th scope="col">${t('Distrikter','Territories')}</th><th scope="col">${t('I alt','Total')}</th>
 <th scope="col">${t('Udleveret nu','Currently assigned')}</th><th scope="col">${t('Hjemme nu','Currently available')}</th></tr></thead>
 <tbody>${rows.map(([label,...values])=>`<tr><th scope="row">${labels[label]}</th><td>${s[label]}</td>${values.map(k=>`<td>${s[k]}</td>`).join('')}</tr>`).join('')}</tbody>
 </table></div><p>${t('Periode','Period')} · ${reportDates(period)}</p></section>`;
}
function reports(){
 const tabs=`<div class="tabs noPrint" role="group" aria-label="${t('Rapportvisning','Report view')}">${reportTabs.map(([mode,da,en])=>
  `<button data-do="report-mode" data-mode="${mode}" aria-pressed="${mode===reportMode}" class="${mode===reportMode?'active':''}">${t(da,en)}</button>`).join('')}</div>`;
 const header=title(t('Rapporter og historik','Reports and history'),t('Perioder, korthistorik og KTM-besøg','Periods, card history and CO visits'),
  reportMode==='service'?yearSelect('service'):'');
 if(reportMode==='history')return header+tabs+history();
 if(reportMode==='visits')return header+tabs+visitList();
 const period=reportPeriod(),s=M.inventory(data,period);
 return header+tabs+`<div class="toolbar noPrint">
 ${reportMode==='calendar'?yearSelect('calendar'):''}
 <button class="primary" data-do="print-report">${t('Print demorapport / PDF','Print demo report / PDF')}</button></div>
 <section class="report reportSummary">${reportMark()}
 <h2>${reportHeading(reportMode)}</h2><small>${reportDates(period)} · ${t('Rapport udarbejdet den','Report prepared on')} ${fmt(data.today)}</small>
 ${reportMetrics(s)}<p class="hint">${t('Gentagne gennemgange tæller hver gang. Aktuelle distrikter tæller én gang. Udleveret og hjemme beskriver status nu.','Repeated completions count each time. Current territories count once. Assigned and available describe the current status.')}</p>
 <div class="reportchart"><h3>${t('Gennemgange pr. måned','Monthly completions')}</h3>${chart(period)}</div></section>
 <section class="report reportScreenMap">${reportMark()}<h2>${t('Gennemgåede distrikter','Completed territories')} · ${reportHeading(reportMode)}</h2><p>${reportDates(period)}</p>
 <div id="reportMap" class="map reportMap noPrint"></div>${printableReportMap(data.cards,s.coveredIds)}<p class="mapCaption">${t('Grøn: gennemgang registreret i perioden. Grå: ingen gennemgang registreret i perioden. Rød stiplet linje: samlet demogrænse.','Green: a completion was recorded in the period. Grey: no completion recorded in the period. Red dashed line: overall fictional boundary.')}</p></section>
 ${reportDetails(period,s)}<section class="panel noPrint"><h2>S-13</h2><p>${t('Original udfyldt S-13 og samlet rapport med alle perioder findes i den installerede app. Demoen udskriver den viste periode med opdigtede data.','The installed app provides the original filled-in S-13 and a combined report for all periods. The demo prints the displayed period with fictional data.')}</p></section>`;
}
function history(){
 const query=historyQuery.trim().toLocaleLowerCase();
 const cards=data.cards.filter(c=>[c.number,c.name,areaName(c.area_id),...c.addresses.map(a=>a.road+' '+a.number)].join(' ').toLocaleLowerCase().includes(query)).sort(byNumber);
 const rows=cards.map(c=>{
  const loans=data.loans.filter(l=>l.card_id===c.id).sort((a,b)=>b.assigned.localeCompare(a.assigned));
  const completions=data.completions.filter(x=>x.card_id===c.id).sort((a,b)=>b.date.localeCompare(a.date));
  const earlier=loans.length-3;
  const loanLine=l=>{
   const dates=completions.filter(x=>x.loan_id===l.id).map(x=>fmt(x.date));
   return `<div class="historyLoan"><span>${fmt(l.assigned)} → <b>${l.returned?fmt(l.returned):t('Stadig udleveret','Still assigned')}</b></span>
    <small>${e(person(l.publisher_id))} · ${dates.length?t('gennemgået','completed')+' '+dates.join(', '):t('ingen gennemgang registreret','no completion recorded')}</small>
    <div class="actions"><button data-do="correct-loan" data-id="${e(l.id)}">${t('Ret udlevering','Correct assignment')}</button><button data-do="delete-loan" data-id="${e(l.id)}">${t('Slet udlevering','Delete assignment')}</button></div></div>`;
  };
  return `<tr><td><b>${e(c.number)} ${e(c.name)}</b><small>${e(areaName(c.area_id))}</small><small>${t('Senest gennemgået','Last completed')} ${fmt(c.last_completed)}</small>
  <button data-do="open" data-id="${e(c.id)}">${t('Åbn kort','Open card')}</button></td>
  <td>${loans.slice(0,3).map(loanLine).join('')||t('Ingen udleveringer','No assignments')}
  ${earlier>0?`<details><summary>${earlier} ${t('tidligere udleveringer','earlier assignments')}</summary>${loans.slice(3).map(loanLine).join('')}</details>`:''}
  <details><summary>${t('Alle registrerede gennemgange','All recorded completions')}</summary>
  ${completions.map(x=>`<p>${fmt(x.date)} · ${x.loan_id?t('tilknyttet udlevering','linked to an assignment'):t('kendt gennemgang','known completion')}
    <button data-do="delete-completion" data-id="${e(x.id)}">${t('Slet gennemgang','Delete completion')}</button></p>`).join('')||t('Ingen gennemgange registreret.','No completions recorded.')}</details></td></tr>`;
 }).join('');
 return `<div class="toolbar"><input type="search" id="historySearch" value="${e(historyQuery)}" placeholder="${t('Søg kort, område eller vej','Search card, area or road')}" aria-label="${t('Søg i korthistorik','Search card history')}"></div>
 <section class="panel"><h2>${t('Udleveringer og gennemgange','Assignments and completions')}</h2>
 <p class="hint">${t('Ét kort pr. række. Udlevering, aflevering og gennemgang er forskellige registreringer.','One card per row. Assignment, return and completion are separate records.')}</p>
 ${rows?`<div class="tablewrap"><table class="historyTable"><thead><tr><th scope="col">${t('Kort / seneste gennemgang','Card / latest completion')}</th>
 <th scope="col">${t('Udlevering → aflevering · nyeste først','Assignment → return · newest first')}</th></tr></thead><tbody>${rows}</tbody></table></div>`:
 `<p class="empty">${t('Ingen kort matcher søgningen.','No cards match the search.')}</p>`}</section>`;
}
function correctLoanForm(id){
 const loan=data.loans.find(l=>l.id===id);
 if(!loan)return;
 dialog(`<h2>${t('Ret udlevering · kort','Correct assignment · card')} ${e(card(loan.card_id)?.number)}</h2>
 <p class="hint">${t('Ret den oprindelige registrering. Afleveringsdato og gennemgangsdatoer ændres ikke.','Correct the original entry. The return and completion dates stay the same.')}</p>
 <form data-form="preview-correction" data-id="${e(id)}"><label>${t('Forkynder','Publisher')}<select name="publisher" required>
 ${data.publishers.map(p=>`<option value="${e(p.id)}" ${p.id===loan.publisher_id?'selected':''}>${e(p.name)}</option>`).join('')}</select></label>
 <label>${t('Udleveret','Assigned')}<input type="date" name="date" value="${e(loan.assigned)}" max="${e(loan.returned||data.today)}" required></label>
 <div class="actions"><button class="primary">${t('Vis rettelse','Preview correction')}</button><button type="button" data-do="close">${t('Annuller','Cancel')}</button></div></form>`);
}
function previewCorrection(id,publisher,date){
 const loan=M.checkCorrection(data,id,publisher,date);
 dirty=false;
 dialog(`<h2>${t('Kontrollér rettelsen · kort','Review correction · card')} ${e(card(loan.card_id)?.number)}</h2>
 <p>${t('Før','Before')} · ${e(person(loan.publisher_id))} · ${fmt(loan.assigned)}</p>
 <p>${t('Efter','After')} · ${e(person(publisher))} · ${fmt(date)}</p>
 <form data-form="correct-loan" data-id="${e(id)}"><input type="hidden" name="publisher" value="${e(publisher)}"><input type="hidden" name="date" value="${e(date)}">
 <div class="actions"><button class="primary">${t('Bekræft og gem','Confirm and save')}</button><button type="button" data-do="close">${t('Annuller','Cancel')}</button></div></form>`);
}
function deleteLoanForm(id){
 const loan=data.loans.find(l=>l.id===id);
 if(!loan)return;
 const c=card(loan.card_id),status=loan.returned?`${t('Afleveret','Returned')} ${fmt(loan.returned)}`:t('Stadig udleveret','Still assigned');
 dialog(`<h2>${t('Slet fejlagtig udlevering?','Delete erroneous assignment?')}</h2>
 <p><b>${t('Kort','Card')} ${e(c.number)}</b> · ${e(c.name)}<br>${t('Forkynder','Publisher')} · ${e(person(loan.publisher_id))}
 <br>${t('Udleveret','Assigned')} ${fmt(loan.assigned)} · ${status}</p>
 <p>${t('Udleveringen fjernes. Registrerede gennemgange og noter bevares.','The assignment will be removed. Recorded completions and notes will be kept.')}</p>
 <form data-form="delete-loan" data-id="${e(id)}">${loan.returned?'':`<label>${t('Hvor ligger det fysiske kort?','Where is the physical card kept?')}
 <select name="location" required><option value="">${t('Vælg placering','Choose a location')}</option><option value="folder">${label('folder')}</option><option value="box">${label('box')}</option></select></label>`}
 <p class="hint">${t('Denne handling ændrer kun de opdigtede data i denne browser.','This action changes only the fictional records in this browser.')}</p>
 <div class="actions"><button class="danger">${t('Slet udlevering','Delete assignment')}</button>
 <button type="button" data-do="close">${t('Annuller','Cancel')}</button></div></form>`);
}
function visitList(){
 const rows=data.visits.slice().sort((a,b)=>b.date.localeCompare(a.date)).map(v=>`<div class="listLine"><span><b>${fmt(v.date)}</b><br><small>${e(v.note)}</small></span>
 <div class="toolbar"><button data-do="visit" data-id="${e(v.id)}">${t('Rediger','Edit')}</button>
 <button class="danger" data-do="delete-visit" data-id="${e(v.id)}">${t('Slet','Delete')}</button></div></div>`).join('');
 return `<section class="panel"><div class="between"><h2>${t('KTM-besøg','CO visits')}</h2>
 <button class="primary" data-do="visit">${t('Tilføj KTM-besøg','Add CO visit')}</button></div>
 ${rows||`<p class="empty">${t('Ingen besøg registreret.','No visits recorded.')}</p>`}</section>`;
}
function visitForm(id){
 const visit=data.visits.find(v=>v.id===id);
 dialog(`<h2>${t('KTM-besøg','CO visits')}</h2><form data-form="visit" data-id="${e(id)}">
 <label>${t('Besøgsdato','Visit date')}<input type="date" name="date" value="${e(visit?.date||data.today)}" max="${data.today}" required></label>
 <label>${t('Bemærkning · valgfri','Note · optional')}<input name="note" maxlength="200" value="${e(visit?.note)}"></label>
 <div class="actions"><button class="primary">${t('Gem','Save')}</button><button type="button" data-do="close">${t('Annuller','Cancel')}</button></div></form>`);
}
function settings(){return title(t('Om demoen','About the demo'),t('Prøv arbejdsgangene, før du installerer.','Try the workflows before installing.'))+`<section class="panel aboutGrid"><div><h2>${t('Hvad kan jeg prøve?','What can I try?')}</h2><ul><li>${t('Find, udlever og indlever distriktskort.','Find, assign and return territory cards.')}</li><li>${t('Tilføj note/opgave ved aflevering.','Add a note/task when returning a card.')}</li><li>${t('Flyt ledige kort mellem mappe og kasse.','Move available cards between the carry folder and storage box.')}</li><li>${t('Se forkyndere, kortgrænser, besøg og gennemgange.','Explore publishers, boundaries, visits and completions.')}</li><li>${t('Opret et midlertidigt kort og tilføj en demoforkynder.','Create a temporary card and add a demo publisher.')}</li></ul></div><div><h2>${t('Kun opdigtede oplysninger','Fictional records only')}</h2><p>${t('Bornholm er inspiration til eksemplerne. Dette er ingen virkelig menigheds kort, adresser, grænser eller forkyndere. Skriv også kun opdigtede oplysninger i demoen.','Bornholm inspires these examples. These are not a real congregation’s cards, addresses, boundaries or publishers. Only enter fictional information in the demo.')}</p><p>${t('Dine demoændringer ligger kun i denne browsers lokale lagring. Andre besøgende ser dem ikke. Ingen rigtig app eller Google-konto forbindes.','Your demo changes stay in this browser’s local storage. Other visitors cannot see them. No real application or Google account is connected.')}</p></div><div><h3>${t('Når du installerer','When you install')}</h3><p>${t('Du får Python/SQLite-appen på Mac, Windows eller Home Assistant. Den har også KML, adressehentning, tegnede grænser, lokal IB-import, original S-13 og valgfri godkendt PNG-deling til Drive. Disse funktioner udføres ikke i denne browserdemo.','The Python/SQLite app runs on Mac, Windows or Home Assistant. It also includes KML, address downloads, boundary drawing, local DNC import, original S-13 and optional approved PNG sharing to Drive. Those features do not run in this browser demo.')}</p><p>${t('Med HA kan du forbinde telefonen til din egen router-VPN og åbne den private app-adresse udefra.','With HA, connect your phone to your own router VPN to open the private app address while away.')}</p><a href="https://localterritorymanager.com/${lang}/install/" target="_blank" rel="noopener">${t('Se installationsguiden','View the installation guide')}</a>
 <p><a href="https://localterritorymanager.com/${lang}/#territory-helper" target="_blank" rel="noopener">${t('Guides til Territory Helper','Territory Helper guides')}</a></p></div><div><h3>${t('Start demoen forfra','Start the demo again')}</h3><p>${t('Nulstilling sletter kun denne browsers demoændringer og gendanner de opdigtede eksempler.','Reset removes only this browser’s demo changes and restores the fictional examples.')}</p><button class="danger" data-do="reset">${t('Nulstil demo','Reset demo')}</button><p class="hint">${t('Kortfliser hentes fra OpenStreetMap. Der bruges ingen adresse-/Google-API, og ingen private filer kan importeres.','Map tiles come from OpenStreetMap. No address/Google API is used, and private files cannot be imported.')}</p></div></section>`;}
function render(){if(demoRole==='assistant'&&!['desk','settings'].includes(screen))screen='desk';dispose();document.documentElement.lang=lang;setMenu(mobileMenuOpen);el('language').value=lang;const pages=[['home','⌂',t('Forside','Home')],['desk','⇄',t('Daglig brug','Territory desk')],['territories','▤',t('Distriktskort','Territory cards')],['map','◇',t('Kortoversigt','Territory map')],['publishers','♙',t('Forkyndere','Publishers')],['tasks','☑',t('Opgaver og noter','Tasks and notes')],['followups','◉',t('Opfølgninger','Follow-ups')],['reports','▥',t('Rapporter og historik','Reports and history')],['addresses','⌖',t('Kort og adresser','Cards and addresses')],['settings','⚙',t('Indstillinger','Settings')]];
 el('nav').innerHTML=`<label>${t('Prøv en rolle','Try a role')}<select id="demoRole"><option value="admin" ${demoRole==='admin'?'selected':''}>${t('Administrator','Administrator')}</option><option value="assistant" ${demoRole==='assistant'?'selected':''}>${t('Udleveringsassistent','Assignment assistant')}</option></select></label>`+pages.filter(([id])=>demoRole==='admin'||['desk','settings'].includes(id)).map(([id,icon,name])=>`${id==='territories'?'<div class="navcaption">'+t('OVERBLIK','OVERVIEW')+'</div>':id==='reports'?'<div class="navcaption">'+t('ADMINISTRATION','ADMINISTRATION')+'</div>':''}<button data-go="${id}" ${id===screen?'aria-current="page"':''}><span class="navIcon" aria-hidden="true">${icon}</span>${name}</button>`).join('');el('notice').textContent=t('DEMO · Kun opdigtede Bornholm-data. Ændringer gælder kun i din browser. Brug ikke virkelige oplysninger.','DEMO · Entirely fictional Bornholm data. Changes apply only in your browser. Do not enter real information.');el('asideNote').textContent=t('Et uofficielt værktøj. Den installerede app kører lokalt på dit eget system.','An unofficial tool. The installed app runs locally on your own system.');el('footer').textContent='Local Territory Manager – JW · '+t('Demo · kun opdigtede oplysninger','Demo · fictional records only')+(memoryOnly?' · '+t('Kun hukommelse i denne fane','Memory in this tab only'):'');
 if(typeof Theme!=='undefined')el('appearance').innerHTML=Theme.html(lang);el('content').innerHTML=({home,desk,territories,map:overview,publishers,tasks,followups,addresses,reports,settings}[screen]||home)();if(screen==='map')mountMap('overviewMap',visible());if(screen==='reports'&&!['history','visits'].includes(reportMode))mountMap('reportMap',data.cards,{report:true});
}
function mountMap(nodeId,cards,{report=false,detail=false}={}){if(typeof L==='undefined'){el(nodeId).textContent=t('Kortbiblioteket kunne ikke indlæses.','The map library could not be loaded.');return;}const node=el(nodeId);if(!node)return;const map=L.map(node,{preferCanvas:false,zoomAnimation:false,zoomControl:!report,dragging:!report,scrollWheelZoom:!report,doubleClickZoom:!report,touchZoom:!report,boxZoom:!report,keyboard:!report}).setView([55.14,14.93],10);maps.push(map);map.attributionControl.setPrefix(false);const tile=L.tileLayer('https://tile.openstreetmap.org/{z}/{x}/{y}.png',{maxZoom:19,attribution:'© <a href="https://www.openstreetmap.org/copyright" target="_blank" rel="noopener">OpenStreetMap</a>'}).addTo(map);let failed=false;tile.on('tileerror',()=>{if(!failed){failed=true;node.setAttribute('aria-label',t('Kortbaggrund kan ikke hentes. De opdigtede grænser vises stadig.','Map background unavailable. Fictional boundaries remain visible.'));}});
 const done=report?M.inventory(data,reportPeriod()).coveredIds:null,all=[];
 for(const c of cards){if(c.polygon.length<3)continue;const pts=c.polygon.map(p=>[p[1],p[0]]);all.push(...pts);const age=c.last_completed?(Date.parse(data.today)-Date.parse(c.last_completed))/86400000:Infinity,col=report?(done.has(c.id)?'#2a995b':'#8b98a2'):color==='age'?mapColours[age<90?'recent':age<180?'middle':'older']:mapColours[M.position(data,c)];const shape=L.polygon(pts,{color:col,weight:2,fillOpacity:report?(done.has(c.id) ? .5 : .08):.3,interactive:!report}).addTo(map);if(!report){shape.bindTooltip(e(c.number)+' · '+e(c.name));shape.on('click',()=>openCard(c.id));}if(detail)for(const a of M.members(c))L.circleMarker([a.lat,a.lng],{radius:5,color:'white',weight:1,fillColor:'#c5473c',fillOpacity:1}).bindTooltip(e(a.road)+' '+e(a.number)).addTo(map);}
 if(all.length)map.fitBounds(all,{padding:[24,24],maxZoom:detail?18:15});if(report){const bounds=L.latLngBounds(all);if(bounds.isValid())L.rectangle(bounds.pad(.03),{color:'#b74337',weight:2,dashArray:'6 4',fill:false,interactive:false}).addTo(map);}
 setTimeout(()=>{if(maps.includes(map))map.invalidateSize();},30);return map;
}
function openCard(id){if(demoRole==='assistant')return;const c=card(id);if(!c)return;selected=id;const l=M.active(data,id);dialog(`<div class="detailHeader"><div><h2>${t('Kort','Card')} ${e(c.number)} · ${e(c.name)}</h2><p>${e(areaName(c.area_id))}</p></div>${badge(c)}</div><div class="facts"><div><small>${t('Besøg i alt','Total visits')}</small><b>${M.count(c)}</b></div><div><small>${t('Senest gennemgået','Last completed')}</small><b>${fmt(c.last_completed)}</b></div><div><small>${t('Udleveret til','Assigned to')}</small><b>${l?e(person(l.publisher_id)):'—'}</b></div></div>${c.polygon.length?'<div class="map detailMap" id="detailMap"></div>':`<div class="empty">${t('Midlertidigt kort · geografi kan tilføjes i den installerede app.','Temporary card · add geography in the installed app.')}</div>`}<p class="mapCaption">${t('Kun besøg, som ikke er markeret IB, har en rød prik. Alt er opdigtet.','Only visits without a DNC flag have a red dot. Everything is fictional.')}</p><div class="actions noPrint"><button class="primary" data-do="${l?'return':'assign'}" data-id="${e(c.id)}">${l?t('Indlever kort','Return card'):t('Udlever kort','Assign card')}</button>${!l?`<button data-do="move" data-id="${e(c.id)}">${c.in_folder?t('Tilbage i kassen','Back to the storage box'):t('Læg i mappen','Put in the carry folder')}</button>`:''}<button data-do="new-note" data-id="${e(c.id)}">${t('Tilføj note','Add note')}</button><button data-do="print-card">${t('Print demo-visning','Print demo view')}</button></div><details style="margin-top:20px"><summary>${t('Adresser og IB · opdigtede eksempler','Addresses and DNC · fictional examples')}</summary><div class="addressList">${c.addresses.map(a=>`<div class="listLine"><span>${e(a.road)} ${e(a.number)} ${a.dnc?'<span class="badge warn">'+t('IB','DNC')+'</span>':''}</span><button data-do="dnc" data-id="${e(a.id)}">${a.dnc?t('Fjern IB','Remove DNC'):t('Markér IB','Mark DNC')}</button></div>`).join('')||'—'}</div></details><details style="margin-top:15px"><summary>${t('Udleveringshistorik','Assignment history')}</summary><div class="tablewrap tableWrap"><table><thead><tr><th>${t('Forkynder','Publisher')}</th><th>${t('Udleveret','Assigned')}</th><th>${t('Indleveret','Returned')}</th></tr></thead><tbody>${data.loans.filter(x=>x.card_id===id).slice().sort((a,b)=>b.assigned.localeCompare(a.assigned)).map(x=>`<tr><td>${e(person(x.publisher_id))}</td><td>${fmt(x.assigned)}</td><td>${fmt(x.returned)}</td></tr>`).join('')}</tbody></table></div></details>${data.notes.some(n=>n.card_id===id)?`<h3>${t('Noter','Notes')}</h3>${data.notes.filter(n=>n.card_id===id).map(n=>`<p class="detailNotes">${e(n.text)}</p>`).join('')}`:''}<p class="printOnly">DEMO · ${t('Opdigtede data · dette er ikke et rigtigt distriktskort','Fictional data · this is not a real territory card')}</p>`);if(c.polygon.length)mountMap('detailMap',[c],{detail:true});}
function assignForm(id){const c=card(id);if(!c||M.active(data,id))return;dialog(`<h2>${t('Udlever kort','Assign card')} ${e(c.number)}</h2><form data-form="assign" data-id="${e(id)}"><label>${t('Forkynder','Publisher')}<select name="publisher" required>${data.publishers.map(p=>`<option value="${e(p.id)}">${e(p.name)}</option>`).join('')}</select></label><label>${t('Dato','Date')}<input name="date" type="date" max="${data.today}" value="${data.today}" required></label><p>${t('Kortet fjernes fra mappen og står som udleveret.','The card leaves the carry folder and becomes assigned.')}</p><div class="actions"><button class="primary">${t('Bekræft udlevering','Confirm assignment')}</button><button type="button" data-do="close">${t('Annuller','Cancel')}</button></div></form>`);}
function returnForm(id){const c=card(id),l=M.active(data,id);if(!c||!l)return;dialog(`<h2>${t('Indlever kort','Return card')} ${e(c.number)}</h2><p>${e(person(l.publisher_id))} · ${t('udleveret','assigned')} ${fmt(l.assigned)}</p><form data-form="return" data-id="${e(id)}"><label>${t('Indleveringsdato','Return date')}<input name="date" type="date" min="${l.assigned}" max="${data.today}" value="${data.today}" required></label>${demoRole==='admin'?`<label class="check"><input name="completed" type="checkbox" checked>${t('Distriktet er gennemgået','The territory is completed')}</label><label>${t('Note · kan tilføjes uden at rette IB nu','Note · update DNC later if needed')}<textarea name="note" maxlength="1000" placeholder="${t('Demo: Tilføj IB ved nr. 4','Demo: Add DNC at no. 4')}"></textarea></label><label class="check"><input name="task" type="checkbox">${t('Vis noten som en opgave','Show this note as a task')}</label>`:''}<p class="hint">${t('Kortet går tilbage i kassen. Hver registreret gennemgang tæller, også på samme kort.','The card returns to the storage box. Each recorded completion counts, including the same card again.')}</p><div class="actions"><button class="primary">${t('Gem aflevering','Save return')}</button><button type="button" data-do="close">${t('Annuller','Cancel')}</button></div></form>`);}
function noteForm(id=''){dialog(`<h2>${t('Tilføj note','Add note')}</h2><form data-form="note"><label>${t('Kort · valgfrit','Card · optional')}<select name="card_id"><option value="">${t('Generel note','General note')}</option>${data.cards.slice().sort(byNumber).map(c=>`<option value="${e(c.id)}" ${id===c.id?'selected':''}>${e(c.number)} · ${e(c.name)}</option>`).join('')}</select></label><label>${t('Note · brug kun opdigtede oplysninger','Note · use fictional information only')}<textarea name="text" maxlength="1000" required></textarea></label><label class="check"><input type="checkbox" name="task" checked>${t('Vis som opgave','Show as task')}</label><div class="actions"><button class="primary">${t('Gem note','Save note')}</button></div></form>`);}
function createForm(){dialog(`<h2>${t('Opret midlertidigt kort','Create temporary card')}</h2><form data-form="create"><label>${t('Kortnummer','Card number')}<input name="number" maxlength="20" required></label><label>${t('Navn','Name')}<input name="name" maxlength="100"></label><label>${t('Område','Area')}<select name="area_id">${data.areas.map(a=>`<option value="${a.id}">${e(a.name)}</option>`).join('')}</select></label><label>${t('Type','Type')}<select name="kind"><option value="By">${t('By','Urban')}</option><option value="Land">${t('Land','Rural')}</option><option value="Ukendt">${t('Ukendt','Unknown')}</option></select></label><p class="hint">${t('Nummerregister først; adresser og print kan tilføjes i den installerede app.','Start with the number register; add addresses and printing in the installed app.')}</p><button class="primary">${t('Opret kort','Create card')}</button></form>`);}
document.addEventListener('click',ev=>{const go=ev.target.closest('[data-go]');if(go){if(demoRole==='assistant'&&!['desk','settings'].includes(go.dataset.go))return;if(el('dialog').open&&!close())return;screen=go.dataset.go;if(go.dataset.preset){filter=go.dataset.preset;area='';search='';}setMenu(false,mobileMenuOpen);render();return;}const b=ev.target.closest('[data-do]');if(b){ev.preventDefault();try{const a=b.dataset.do,id=b.dataset.id;if(demoRole==='assistant'&&!['close','assign','return','assign-many','return-publisher'].includes(a))return;switch(a){case 'close':close();break;case 'dashboard-stats':dashboardStatistics();break;case 'dashboard-popularity':dashboardPopularity();break;
case 'assign-many':assignmentBatch();break;case 'return-publisher':returnPublisher();break;case 'open':case 'map-card':openCard(id);break;case 'assign':assignForm(id);break;case 'return':returnForm(id);break;case 'new-card':createForm();break;case 'new-note':noteForm(id);break;case 'new-publisher':dialog(`<h2>${t('Tilføj demoforkynder','Add demo publisher')}</h2><form data-form="publisher"><label>${t('Opdigtet navn','Fictional name')}<input name="name" maxlength="80" required></label><button class="primary">${t('Tilføj','Add')}</button></form>`);break;case 'move':M.move(data,id,!card(id).in_folder);save();openCard(id);break;case 'dnc':{const c=card(selected),address=c.addresses.find(x=>x.id===id);address.dnc=!address.dnc;address.dnc_date=data.today;save();openCard(c.id);break;}case 'resolve':{const n=data.notes.find(n=>n.id===id);n.resolved=!n.resolved;save();render();break;}case 'report-mode':reportMode=b.dataset.mode;render();document.querySelector('[data-mode="'+reportMode+'"]')?.focus();break;
case 'correct-loan':correctLoanForm(id);break;
case 'delete-loan':deleteLoanForm(id);break;
case 'delete-completion':if(confirm(t('Slet den valgte gennemgang fra demoen?','Delete the selected completion from the demo?'))){M.deleteCompletion(data,id);save();render();}break;
case 'visit':visitForm(id);break;
case 'delete-visit':if(confirm(t('Slet det valgte KTM-besøg fra demoen?','Delete the selected CO visit from the demo?'))){data.visits=data.visits.filter(v=>v.id!==id);save();render();}break;case 'print-report':window.print();break;case 'print-card':document.body.classList.add('printingCard');window.print();break;case 'reset':if(confirm(t('Slet alle demoændringer i denne browser og begynd forfra?','Delete all demo changes in this browser and start again?'))){data=M.seed();resetReport();save();filter='all';search='';area='';selected='';showAssignedPublishers=false;screen='home';render();toast(t('Demoen er nulstillet.','The demo has been reset.'));}break;}}catch(err){const n=el('error');if(n)n.textContent=errorMessage(err);else toast(errorMessage(err));}return;}const row=ev.target.closest('[data-card]');if(row&&!ev.target.closest('button,a,input,select'))openCard(row.dataset.card);});
document.addEventListener('keydown',ev=>{if(ev.key==='Escape'&&mobileMenuOpen&&!el('dialog').open){ev.preventDefault();setMenu(false,true);return;}const row=ev.target.closest('[data-card]');if(row&&ev.target===row&&['Enter',' '].includes(ev.key)){ev.preventDefault();openCard(row.dataset.card);}});
document.addEventListener('input',ev=>{if(ev.target.closest('dialog form'))dirty=true;const {id,value,selectionStart,selectionEnd}=ev.target;
 if(id==='search'||id==='historySearch'){
  if(id==='search')search=value;else historyQuery=value;
  render();el(id).focus();el(id).setSelectionRange(selectionStart,selectionEnd);
 }});
document.addEventListener('change',ev=>{
 if(['popularityPeriod','popularityMetric','popularityOrder'].includes(ev.target.id)){popularityResults();return;}
 if(ev.target.id==='assignedPublishers'){showAssignedPublishers=ev.target.checked;render();el('assignedPublishers').focus();return;}
 if(ev.target.id==='returnPublisher'){returnPublisherCards(ev.target.value);return;}
 if(ev.target.id==='demoRole'){if(el('dialog').open&&!close())return;demoRole=ev.target.value;screen=demoRole==='assistant'?'desk':'home';render();return;}if(ev.target.id==='language'){if(el('dialog').open&&!close()){el('language').value=lang;return;}lang=ev.target.value;try{localStorage.setItem(LANG,lang);}catch{}render();return;}if(['filter','area','color','reportYear','calendarYear'].includes(ev.target.id)){if(ev.target.id==='filter')filter=ev.target.value;if(ev.target.id==='area')area=ev.target.value;if(ev.target.id==='color')color=ev.target.value;if(ev.target.id==='reportYear')reportYear=Number(ev.target.value);if(ev.target.id==='calendarYear')calendarYear=Number(ev.target.value);render();}});
document.addEventListener('submit',ev=>{const f=ev.target;if(!f.dataset.form)return;ev.preventDefault();if(demoRole==='assistant'&&!['assign','return','assign-many','return-publisher'].includes(f.dataset.form))return;if(!f.reportValidity())return;const values=Object.fromEntries(new FormData(f));try{switch(f.dataset.form){
case 'assign-many':case 'return-publisher':applyBatch(f,values);break;
case 'preview-correction':previewCorrection(f.dataset.id,values.publisher,values.date);return;
case 'correct-loan':M.correctAssignment(data,f.dataset.id,values.publisher,values.date);break;
case 'delete-loan':M.deleteAssignment(data,f.dataset.id,values.location);break;
case 'visit':{const visit=data.visits.find(v=>v.id===f.dataset.id),fields={date:values.date,note:values.note.trim()};if(visit)Object.assign(visit,fields);else data.visits.push({id:M.id(),...fields});break;}
case 'assign':M.assign(data,f.dataset.id,values.publisher,values.date);break;case 'return':M.finish(data,f.dataset.id,values.date,!!values.completed,values.note,!!values.task);break;case 'create':M.create(data,values.number,values.name,values.area_id,values.kind);break;case 'publisher':{const name=values.name.trim();if(!name)throw Error(t('Skriv et opdigtet navn.','Enter a fictional name.'));data.publishers.push({id:M.id(),name:'Demo · '+name});break;}case 'note':if(!values.text.trim())throw Error(t('Skriv en note.','Enter a note.'));data.notes.push({id:M.id(),card_id:values.card_id||null,text:values.text.trim(),task:!!values.task,resolved:false,date:data.today});break;}const persisted=save();close(true);toast(persisted?t('Demoændringen er gemt i din browser.','The demo change is saved in your browser.'):t('Ændringen findes kun i denne åbne fane.','The change is kept in this tab only.'));}catch(err){el('error').textContent=errorMessage(err);}});
el('dialog').addEventListener('cancel',ev=>{ev.preventDefault();close();});el('menu').addEventListener('click',()=>setMenu(!mobileMenuOpen));
try{render();}catch(err){el('content').innerHTML='<section class="panel"><h1>LTM Demo</h1><p>'+e(t('Demodata kunne ikke læses. Nulstil for at starte forfra.','Demo data could not be read. Reset to start again.'))+'</p><button data-do="reset">'+t('Nulstil demo','Reset demo')+'</button></section>';}

window.addEventListener('afterprint',()=>document.body.classList.remove('printingCard'));
