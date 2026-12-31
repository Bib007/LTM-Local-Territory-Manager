'use strict';
/* Read-only, on-demand statistics; the server returns aggregates, not raw events. */
const UsageStatsUI={
 data:null,busy:false,selected:'all',
 hours(minutes){return (Number(minutes||0)/60).toLocaleString(I18n.language()==='en'?'en-GB':'da-DK',{minimumFractionDigits:1,maximumFractionDigits:1})+' '+I18n.text('timer');},
 count(n){return Number(n||0).toLocaleString(I18n.language()==='en'?'en-GB':'da-DK');},
 date(value){return value?new Date(value).toLocaleDateString(I18n.language()==='en'?'en-GB':'da-DK'):I18n.text('Ingen registrering');},
 key(user){return user.actor_id===null?'_shared_':user.actor_id;},
 name(user){return user.actor_id===null?I18n.text('Fælles login / ukendt bruger'):user.actor_name||I18n.text('Tidligere bruger');},
 allowAnalytics(){return !state?.profile||(typeof ProfilesUI!=='undefined'&&ProfilesUI.has('settings.manage','activity.view'));},
 html(){
  const heading='<section class="panel" id="settings-usage"><h2>'+ui('Brugsstatistik')+'</h2>'+(typeof PresenceUI!=='undefined'?PresenceUI.details():'');
  if(!this.allowAnalytics())return heading+'</section>';
  return heading
   +'<p>'+ui('Se estimeret redigeringstid for hele systemet og for hver bruger, også ud fra tidligere gemte ændringer.')+'</p>'
   +'<p class="hint">'+ui('To gemte redigeringer med højst 15 minutters mellemrum tæller som en aktiv periode. Enkeltstående handlinger og længere pauser giver ingen minutter. Læsetid, ikke-gemte ændringer og tiden før første eller efter sidste handling kan ikke genskabes.')+'</p>'
   +'<div class="actions"><button type="button" data-usage="load" '+(this.busy?'disabled':'')+'>'+ui(this.data?'Opdater statistik':'Beregn statistik')+'</button><button type="button" data-work="activity">'+ui('Ændringshistorik')+'</button>'+(state.profile?.journey_available?'<button type="button" data-usage="journey">'+ui('Brugeres forløb')+'</button>':'')+'</div>'
   +'<div id="usageStatsResult" aria-live="polite">'+(this.data?this.results():'<p class="hint">'+ui('Tryk Beregn statistik for at analysere den gemte aktivitetslog. Ingen data ændres.')+'</p>')+'</div></section>';
 },
 results(){
  const d=this.data;
  if(!d||!d.actions)return '<p class="hint">'+ui('Ingen registrerede redigeringer endnu. Historisk aktivitet før loggen blev indført kan ikke beregnes.')+'</p>';
  const all=d.users||[],mine=state?.profile?.user?.id&&all.find(u=>u.actor_id===state.profile.user.id);
  const picked=all.find(u=>this.key(u)===this.selected),months=picked?picked.months:d.months;
  const max=Math.max(1,...months.map(m=>Number(m.minutes)||0));
  const metric=(label,value)=>'<div><small>'+ui(label)+'</small><strong>'+value+'</strong></div>';
  const userRows=all.map(u=>'<tr><td>'+esc(this.name(u))+(u.actor_id&&u.actor_id===state?.profile?.user?.id?' <small>('+ui('dig')+')</small>':'')+'</td><td>'+this.hours(u.minutes)+'</td><td>'+this.count(u.actions)+'</td><td>'+this.count(u.active_days)+'</td><td>'+this.date(u.last_at)+'</td></tr>').join('');
  const options=all.map(u=>'<option value="'+esc(this.key(u))+'" '+(this.selected===this.key(u)?'selected':'')+'>'+esc(this.name(u))+'</option>').join('');
  const monthly=months.map(m=>'<tr><td>'+esc(m.month)+'</td><td>'+this.hours(m.minutes)+'</td><td>'+this.count(m.actions)+'</td><td style="min-width:110px"><div style="height:8px;background:var(--line);border-radius:5px;overflow:hidden" aria-hidden="true"><span style="display:block;height:100%;width:'+Math.max(0,Math.min(100,Number(m.minutes||0)/max*100))+'%;background:var(--accent,#3984b3)"></span></div></td></tr>').join('');
  return '<div class="metrics">'
   +metric('Estimeret samlet arbejdstid',this.hours(d.person_minutes))
   +metric('Systemet med registreret aktivitet',this.hours(d.system_minutes))
   +metric('Gemte redigeringer',this.count(d.actions))
   +metric('Dage med redigeringer',this.count(d.active_days))
   +(mine?metric('Din estimerede tid',this.hours(mine.minutes)):'')+'</div>'
   +'<p class="hint">'+ui('Registreret fra')+' '+this.date(d.first_at)+' '+ui('til')+' '+this.date(d.last_at)+'. '+ui('Arbejdstid summerer brugernes estimerede tid. Systemtid tæller samtidige perioder kun én gang. Tallene er ikke serverens oppetid eller dokumentation for faktisk arbejdstid.')+'</p>'
   +'<h3>'+ui('Fordelt på brugere')+'</h3>'
   +'<div class="tablewrap"><table><thead><tr><th>'+ui('Bruger')+'</th><th>'+ui('Estimerede timer')+'</th><th>'+ui('Redigeringer')+'</th><th>'+ui('Aktive dage')+'</th><th>'+ui('Seneste redigering')+'</th></tr></thead><tbody>'+userRows+'</tbody></table></div>'
   +'<p class="hint">'+ui('Fælles login og handlinger uden sikker brugeridentifikation vises samlet som ukendt. Historiske brugeridentiteter bliver aldrig gættet.')+'</p>'
   +'<h3>'+ui('Udvikling pr. måned')+'</h3><label for="usageStatsFilter">'+ui('Vis udvikling for')+'</label>'
   +'<select id="usageStatsFilter"><option value="all" '+(this.selected==='all'?'selected':'')+'>'+ui('Alle brugere')+'</option>'+options+'</select>'
   +'<div class="tablewrap"><table><thead><tr><th>'+ui('Måned')+'</th><th>'+ui('Estimerede timer')+'</th><th>'+ui('Redigeringer')+'</th><th>'+ui('Aktivitet')+'</th></tr></thead><tbody>'
   +(monthly||'<tr><td colspan="4">'+ui('Ingen aktivitet i perioden.')+'</td></tr>')+'</tbody></table></div>'
   +'<p class="hint">'+ui('Månedstal for arbejdstid summerer brugernes intervaller. Et interval over månedsskiftet tilskrives måneden for den sidste redigering.')+'</p>';
 },
 async load(button){
  if(this.busy||!this.allowAnalytics())return;
  this.busy=true;button.disabled=true;
  const root=document.getElementById('settings-usage');
  const result=document.getElementById('usageStatsResult');
  if(result)result.textContent=I18n.text('Beregner statistik…');
  try{
   const response=await(await api('/api/usage-statistics')).json();
   if(!response||!Array.isArray(response.users)||!Array.isArray(response.months))throw new Error(I18n.text('Statistikken kunne ikke læses.'));
   if(!this.allowAnalytics())return;
   this.data=response;
   if(root?.isConnected){const node=root.querySelector('#usageStatsResult');if(node)node.innerHTML=this.results();}
  }catch(error){
   if(root?.isConnected){const node=root.querySelector('#usageStatsResult');if(node)node.textContent=error.message||I18n.text('Statistikken kunne ikke læses.');}
  }finally{
   this.busy=false;
   if(button.isConnected){button.disabled=false;button.textContent=I18n.text('Opdater statistik');}
  }
 }
};
document.addEventListener('click',e=>{const b=e.target.closest('[data-usage="load"]');if(!b||b.disabled)return;e.preventDefault();UsageStatsUI.load(b);});
document.addEventListener('change',e=>{if(e.target.id!=='usageStatsFilter')return;UsageStatsUI.selected=e.target.value;const node=document.getElementById('usageStatsResult');if(node&&UsageStatsUI.data)node.innerHTML=UsageStatsUI.results();});

const UserJourney={
 lastView:null,
 labels:{
  login:'Loggede ind',
  daily:'Åbnede Daglig brug',territories:'Åbnede Distriktskort',map:'Åbnede Kortoversigt',
  card:'Åbnede et distriktskort',card_history:'Så historik for et distriktskort',
  reports:'Åbnede Rapporter og historik',report_history:'Så rapporthistorik',
  report_preview:'Viste en rapport',report_print:'Klargjorde en rapport til print',
  recap:'Åbnede Sket siden sidst',recap_changes:'Så ændringer i Sket siden sidst',
  recap_detail:'Åbnede en ændring i Sket siden sidst',recap_loan:'Så en udlånsændring i Sket siden sidst',
  recap_card:'Så en kortændring i Sket siden sidst',recap_ib:'Så en IB-ændring i Sket siden sidst',
  'loan.issue':'Udleverede kort','loan.finish':'Afleverede kort','loan.keep':'Registrerede gennemgang og beholdt kortet',
 },
 appearance(event){
  if(event==='login')return ['login','↪'];
  if(event.startsWith('loan.'))return ['loan','⇄'];
  if(event.startsWith('report'))return ['report','▥'];
  if(event.startsWith('recap'))return ['recap','◷'];
  return ['view','▤'];
 },
 loginGroups(items){
  const recent=new Map(),groups=[];
  for(const item of [...items].reverse()){
   let group=recent.get(item.actor_id);
   if(!group||item.event==='login'){
    group={actor:item.actor_id,login:item.event==='login'?item:null,items:[],last:item.at};
    recent.set(item.actor_id,group);
    groups.push(group);
   }
   if(item.event!=='login')group.items.unshift(item);
   group.last=item.at;
  }
  return groups.sort((a,b)=>b.last.localeCompare(a.last));
 },
 record(event,targetId){
  if(!state?.profile?.journey_available)return;
  void fetch('/api/profiles/journey',{
   method:'POST',keepalive:true,headers:{'X-Distrikt-Token':token,'Content-Type':'application/json'},
   body:JSON.stringify({event,...(targetId?{target_id:targetId}:{})}),
  }).catch(()=>{});
 },
 view(page,tab){
  const events={Udlevering:'daily',Distrikter:'territories',Kortoversigt:'map',Rapporter:tab==='Historik'||tab==='Besøg'?'report_history':'reports'};
  const key=page==='Rapporter'?page+':'+tab:page;
  if(this.lastView===key)return;
  this.lastView=key;
  if(events[page])this.record(events[page]);
 },
 name(actor){return actor?.actor_name||I18n.text('Tidligere bruger');},
 async show(){
  openDialog(`<h2>${ui('Brugeres forløb')}</h2>
   <p class="hint">${ui('Viser op til 200 handlinger fra de seneste 30 dage. Forløbet gemmes lokalt og registrerer åbning af udvalgte visninger, kort og rapporter.')}</p>
   <label for="journeyActor">${ui('Bruger')}</label><select id="journeyActor"><option value="">${esc(I18n.text('Alle brugere'))}</option></select>
   <div id="journeyResults" aria-live="polite"></div>`,I18n.language());
  await this.load();
 },
 async load(){
  const select=el('journeyActor'),out=el('journeyResults');
  if(!select||!out)return;
  const actor=select.value,user=state.profile?.user?.id;
  const request=(this.request??0)+1;this.request=request;
  const current=()=>out.isConnected&&request===this.request&&state.profile?.user?.id===user&&UsageStatsUI.allowAnalytics();
  try{
   const data=await(await api('/api/profiles/journey'+(actor?'?actor='+encodeURIComponent(actor):''))).json();
   if(!current())return;
   const names=new Map(data.actors.map(person=>[person.actor_id,this.name(person)]));
   const actors=[...names].sort((a,b)=>a[1].localeCompare(b[1],I18n.language()));
   select.innerHTML='<option value="">'+esc(I18n.text('Alle brugere'))+'</option>'+actors.map(([id,name])=>`<option value="${esc(id)}">${esc(name)}</option>`).join('');
   select.value=actor;
   const time=new Intl.DateTimeFormat(I18n.language()==='en'?'en-GB':'da-DK',{dateStyle:'medium',timeStyle:'short'});
   const row=item=>{
    const [style,icon]=this.appearance(item.event);
    return `<li data-journey-kind="${style}"><time datetime="${esc(item.at)}">${esc(time.format(new Date(item.at)))}</time><div class="journeyEvent"><span class="journeyIcon" aria-hidden="true">${icon}</span><div><strong>${esc(names.get(item.actor_id)||I18n.text('Tidligere bruger'))}</strong><br>${ui(this.labels[item.event])}${item.cards?.length?' · '+esc(item.cards.join(', ')):''}${item.detail_at?`<small class="journeyDetail">${ui('Ændring fra {date}',{date:time.format(new Date(item.detail_at))})}</small>`:''}</div></div></li>`;
   };
   out.innerHTML=data.items.length?this.loginGroups(data.items).map(group=>`<ol class="journeyTimeline" aria-label="${esc(names.get(group.actor)||I18n.text('Tidligere bruger'))}">${group.items.map(row).join('')}${group.login?row(group.login):''}</ol>`).join(''):`<p>${ui('Ingen handlinger i perioden.')}</p>`;
  }catch(error){if(current())I18n.errorContent(out,error);}
 },
};
document.addEventListener('change',e=>{if(e.target.id==='journeyActor')void UserJourney.load();});
document.addEventListener('click',e=>{if(e.target.closest('[data-usage="journey"]')&&state?.profile?.journey_available&&UsageStatsUI.allowAnalytics())void UserJourney.show();});
document.addEventListener('toggle',e=>{
 const detail=e.target;
 if(!detail.open||!detail.closest?.('[data-recap-modal]'))return;
 if(detail.matches('.recapTimeline'))UserJourney.record('recap_changes');
 else if(detail.parentElement?.matches('.activityEventCompact')){
  const id=detail.parentElement.dataset.activityEvent;
  if(id)UserJourney.record('recap_detail',id);
 }
},true);
