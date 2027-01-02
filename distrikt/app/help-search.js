'use strict';

(() => {
 const labels={
  da:{title:'Brug for hjælp?', search:'Søg i hjælpen', example:'Fx: ændr tiderne på forsiden', close:'Luk', empty:'Ingen vejledning fandt et match. Prøv fx statistik, opdeling, sikkerhedskopi eller rapport.', shortcut:'Åbn Redigér forside', more:'Se hele LTM-guiden (åbner en ny fane)', count:n=>n===1?'1 vejledning':n+' vejledninger'},
  en:{title:'Need help?', search:'Search help', example:'E.g. change the home page period', close:'Close', empty:'No matching guide. Try statistics, splitting, backup or reports.', shortcut:'Open Edit home page', more:'View the full LTM guide (opens a new tab)', count:n=>n===1?'1 guide':n+' guides'}
 };
 const guides=[
  {id:'statistics',da:{title:'Skift statistikperiode på forsiden',aliases:'ændr tiderne på forsiden|sidste 30 dage|statistikperiode|tidsinterval|månedsgraf|gennemgange pr måned|periode for forsidens statistik|seneste måned|skift fra tjenesteår til kalenderår',steps:['Åbn Forside, og vælg Redigér forside nederst. Du skal have adgang til at redigere indstillinger.','Under Gennemgange pr. måned vælger du Tjenesteår (sep.–aug.) eller Kalenderår (jan.–dec.). Tryk Gem.','Valget gælder grafen. Du kan ikke vælge et rullende interval som sidste 30 dage for grafen. Vælg Flere statistikker på forsiden for de nøgletal og perioder, der findes der.']},en:{title:'Change the statistics period on the home page',aliases:'edit home page chart|last 30 days|statistics period|monthly chart|service year calendar year|change the home page period',steps:['Open Home and choose Edit home page at the bottom. You need permission to edit settings.','Under Completions per month, choose Service year (Sep–Aug) or Calendar year (Jan–Dec), then save.','This changes the chart only. A rolling interval such as the last 30 days is not available for the chart. Choose More statistics on Home for the available figures and periods.']}},
  {id:'split',da:{title:'Find forslag til at opdele et kort',aliases:'opdelingsforslag|del distrikt|distrikt er for stort|opdele et stort kort|dele kortet i to|store kort i kassen',steps:['Åbn Distriktskort, og vælg Opdelingsforslag.','Justér det omtrentlige antal besøg pr. kort. Slå Kun kort i kassen til, hvis du vil afgrænse listen.','Gennemse adresserne i forslaget. At se et forslag ændrer ikke kortene. Nye kort skal kontrolleres og printes igen.']},en:{title:'Find suggestions for splitting a card',aliases:'split district|territory too big|split a big card|divide a territory into two|split suggestions',steps:['Open Territory cards and choose Split suggestions.','Adjust the approximate number of visits per card. Select Only cards in the box to narrow the list.','Review the suggested addresses. Viewing a suggestion makes no changes. New cards need checking and printing again.']}},
  {id:'backup',da:{title:'Gem en lokal sikkerhedskopi',aliases:'backup|sikkerhedskopi|gem mine data|hent kopi af databasen|kopi af alle kort|sikkerhedskopiering',steps:['Åbn Indstillinger → Backup, eksport og historik → Sikkerhedskopi.','Vælg Hent lokal sikkerhedskopi eller Gem sikkerhedskopi som…, afhængigt af browseren og din adgang.','Gem filen et sikkert sted. Hvis du kun får tilbudt en delvis sikkerhedskopi, er private opgaver, du ikke har adgang til, udeladt.']},en:{title:'Save a local backup',aliases:'backup|export a copy|save my data|download a copy of the database|safety copy',steps:['Open Settings → Backup, export and history → Backup.','Choose Download local backup or Save backup as…, depending on your browser and access.','Keep the file somewhere safe. If only a partial backup is available, private tasks you cannot access are omitted.']}},
  {id:'report',da:{title:'Vælg periode og print en rapport',aliases:'udskriv statistik|print rapport|tjenesteår rapport|kalenderår s13|rapportperiode|rapport pdf|seneste 12 måneder',steps:['Åbn Rapporter og historik.','Under Udskriv periode vælger du Seneste 12 måneder, Tjenesteår, Kalenderår eller Alle tre perioder.','Vælg Print rapportoversigt / PDF, og gennemgå forhåndsvisningen inden udskrift.']},en:{title:'Choose a report period and print a report',aliases:'print statistics|print report pdf|calendar year report|rolling 12 months|report period',steps:['Open Reports and history.','Under Print period, select Last 12 months, Service year, Calendar year or All three periods.','Choose Print report overview / PDF and check the preview before printing.']}},
  {id:'tasks',da:{title:'Find en opgave eller se, hvem der har den',aliases:'find opgave|opgaver mine tildelte|hvem har opgaven|marker udført|afslut opgave|søg opgave på kortnummer',steps:['Åbn Opgaver, og søg efter opgaven eller kortnummeret.','Vælg Åbne opgaver, Planlagte opgaver, Udførte eller Alle. Hvis du har et ansvarshavende-filter, kan du også vælge Mine opgaver.','På en åben opgave kan du vælge Marker udført, hvis du har adgang til at afslutte den.']},en:{title:'Find a task or check who owns it',aliases:'find task by card number|my assigned tasks|mark done|complete task|find task owner',steps:['Open Tasks and search for the task or card number.','Choose Open tasks, Scheduled tasks, Completed or All. If an owner filter is available, you can also choose My tasks.','Use Mark done on an open task if you have permission to close it.']}}
 ];
 const normalize=value=>value.toLowerCase().replace(/æ/g,'ae').replace(/ø/g,'o').normalize('NFD').replace(/\p{M}/gu,'').replace(/[^a-z0-9]+/g,' ').trim();
 const fillers=new Set('hvordan kan jeg man du og en et de paa pa for det til om den of a the to is do i and or change from on how'.split(' '));
 function closeWord(a,b){
  if(a.length<4||b.length<4||Math.abs(a.length-b.length)>1)return false;
  let i=0,j=0,mismatch=0;
  while(i<a.length&&j<b.length){
   if(a[i]===b[j]){i++;j++;continue;}
   if(++mismatch>1)return false;
   if(a.length>=b.length)i++;
   if(a.length<=b.length)j++;
  }
  return mismatch+a.length-i+b.length-j<=1;
 }
 function results(raw,language){
  const q=normalize(raw);
  if(!q)return guides;
  const tokens=q.split(' ').filter(x=>!fillers.has(x));
  if(!tokens.length)return [];
  return guides.map(guide=>{
   const title=normalize(guide[language].title),phrases=guide[language].aliases.split('|').map(normalize);
   const words=new Set([title,...phrases].join(' ').split(' '));
   let score=0,matched=0;
   for(const token of new Set(tokens)){
    let weight=words.has(token)?4:0;
    if(!weight&&token.length>=3&&[...words].some(w=>w.startsWith(token)))weight=3;
    if(!weight&&[...words].some(w=>closeWord(token,w)))weight=2;
    if(weight){score+=weight;matched++;}
   }
   if(title.includes(q)||phrases.some(p=>p.includes(q)))score+=20;
   return {guide,score,matched};
  }).filter(x=>x.matched>0&&x.matched>=Math.ceil(new Set(tokens).size/2))
    .sort((a,b)=>b.score-a.score).map(x=>x.guide);
 }

 const button=document.getElementById('helpSearchOpen'),dialog=document.getElementById('helpSearchDialog');
 if(!button||!dialog)return;
 function canEditHome(){
  return typeof state!=='undefined'&&state&&(!state.profile||
   ProfilesUI.pageAllowed('Forside')&&ProfilesUI.canAction('settings.save')&&
   (!state.dashboard_summary||Workspace.canSeeDashboardStatistics()&&ProfilesUI.has('cards.view','history.view','loans.view','publishers.view','notes.view','geo.view')));
 }
 let moving=false;
 dialog.addEventListener('keydown',event=>{
  if(event.key!=='Escape')return;
  event.preventDefault();
  event.stopPropagation();
  dialog.close();
 });
 dialog.addEventListener('close',()=>{if(!moving&&!dialog.open)button.focus({preventScroll:true});});
 button.addEventListener('click',()=>{
  if(dialog.open)return;
  moving=false;
  const language=I18n.language()==='en'?'en':'da',t=labels[language];
  dialog.lang=language;
  dialog.innerHTML=`<div class="between"><h2 id="helpSearchTitle">${t.title}</h2><form method="dialog"><button>${t.close}</button></form></div>
   <label for="helpSearchQuery">${t.search}</label><input id="helpSearchQuery" type="search" maxlength="160" placeholder="${t.example}" autocomplete="off">
   <p role="status" id="helpSearchStatus" class="hint"></p><div id="helpSearchResults"></div>
   <p><a href="https://localterritorymanager.com/${language}/guide/" target="_blank" rel="noopener noreferrer">${t.more}</a></p>`;
  const input=dialog.querySelector('input'),container=dialog.querySelector('#helpSearchResults'),status=dialog.querySelector('#helpSearchStatus');
  const paint=()=>{
   const matches=results(input.value,language);
   status.textContent=matches.length?t.count(matches.length):t.empty;
   container.innerHTML=matches.map((guide,i)=>`<details data-help-topic="${guide.id}" ${i===0&&input.value.trim()?'open':''}><summary>${guide[language].title}</summary><ol>${guide[language].steps.map(step=>`<li>${step}</li>`).join('')}</ol>${guide.id==='statistics'&&canEditHome()?`<button type="button" data-help-edit-home>${t.shortcut}</button>`:''}</details>`).join('');
  };
  input.addEventListener('input',paint);
  container.addEventListener('click',async event=>{
   if(!event.target.closest('[data-help-edit-home]')||!canEditHome())return;
   moving=true;
   dialog.close();
   try{
    if(page!=='Forside')await Navigation.go('0:0');
    const edit=page==='Forside'&&!document.getElementById('dialog').open&&document.querySelector('[data-work="dashboard-goals"]');
    if(edit){edit.focus({preventScroll:true});edit.click();}
    else if(!document.getElementById('dialog').open)button.focus({preventScroll:true});
   }catch(error){toast(error);}
  });
  paint();
  dialog.showModal();
  input.focus();
 });
})();
