'use strict';
const ProfilesUI={
 admin:null,dialogBase:'',polling:false,timer:null,authVersion:0,
 labels:{'publishers.phone_view':'Se forkynderes telefonnumre','roles.manage':'Redigere roller','areas.manage':'Administrere områder og områdenumre','print.profiles':'Ændre printindstillinger','views.manage':'Gemme og fjerne listevisninger','activity.recap':'Se Sket siden sidst','loans.reminders':'Registrere påmindelser','loans.delete':'Slette udleveringer','cards.bulk':'Oprette og redigere kort samlet','cards.numbering':'Ændre kortnummerering samlet','cards.import':'Importere distriktskort','publishers.import':'Importere forkyndere','publishers.phone':'Redigere forkynderes telefonnumre','notes.complete':'Afslutte og genåbne opgaver','notes.delete':'Slette opgaver','notes.reply_delete':'Slette opgavesvar','notes.assign':'Tildele opgaver til brugere','ib.import':'Importere IB','ib.bulk':'Godkende IB-adresseforslag samlet','ib.delete':'Slette IB-poster','history.record_completion':'Registrere gennemgange','history.delete':'Slette besøg og gennemgange','dashboard.view':'Se tjenesteårets status på forsiden','dashboard.statistics':'Se alle statistikker på forsiden','reports.view':'Se rapportoversigt','cards.view':'Se kort','cards.edit':'Redigere kort','loans.view':'Se udlån','loans.manage':'Rette udlån og historiske udleveringer','loans.issue':'Udlevere kort','loans.return':'Aflevere kort','folder.manage':'Flytte kort mellem mappe og kasse','cards.front_text':'Rediger forsidens vejlinjer','print.approve':'Bekræfte printede sider','publishers.delete':'Slette forkyndere','history.cleanup':'Rydde op i gammel historik','publishers.view':'Se forkyndere','publishers.manage':'Administrere forkyndere','ib.view':'Se IB','ib.edit':'Redigere IB','notes.view':'Se opgaver','notes.edit':'Redigere opgaver','history.view':'Se historik','history.edit':'Redigere historik','settings.manage':'Administrere indstillinger','users.manage':'Administrere brugere','activity.view':'Se aktivitet','presence.view':'Se nylig aktivitet','geo.view':'Se kortdata og adresser','geo.edit':'Redigere kortdata og adresser','backup.notify':'Se påmindelse om databackup','backup.export':'Oprette og hente fuld databackup','backup.restore':'Gendanne databackup','connections.manage':'Administrere forbindelser','sharing.manage':'Administrere deling'},
 has(...rights){return !state?.profile||rights.every(p=>state.profile.permissions.includes(p));},
 pageAllowed(name){if(name==='Vagtplan')return !!state?.desk_schedule?.enabled;if(state?.profile?.desk_only)return ['Forside','Udlevering','Forkyndere'].includes(name);if(name==='Indstillinger'&&state?.profile)return ['general','areas','printing','import','usage','users','connections','sharing','data'].some(k=>this.settingsAllowed(k));return !state?.profile||this.has(...({Forside:[],Udlevering:['cards.view','loans.view'],Distrikter:['cards.view'],Kortoversigt:['cards.view','geo.view'],Forkyndere:['publishers.view'],Opgaver:['notes.view'],Opfølgninger:['cards.view',...(this.has('geo.view')||this.has('ib.view')?[]:['geo.view'])],Rapporter:['reports.view'],Adresser:['cards.view','geo.view'],Kortopsætning:['cards.view','geo.view','cards.edit','geo.edit'],Indstillinger:['settings.manage'],Opstart:['settings.manage'],Brugere:['users.manage']}[name]||['unknown']));},
 settingsAllowed(key){
  if(!state?.profile)return true;
  if(key==='usage')return this.has('settings.manage','activity.view')||PresenceUI.allowed();
  if(key==='users')return this.has('users.manage')||this.has('roles.manage');
  if(key==='areas')return this.has('areas.manage');
  if(key==='printing')return this.has('print.profiles');
  if(key==='import')return this.has('settings.manage')||['setup.card-import.preview','setup.publisher-import.preview','setup.ib.preview','setup.history-import.preview'].some(action=>this.canAction(action));
  if(key==='connections')return this.has('connections.manage')||this.settingsAllowed('sharing');
  if(key==='sharing')return state.settings?.drive_sharing_enabled===true&&this.has('sharing.manage','cards.view');
  if(key==='data')return this.has('users.manage')||this.has('settings.manage')||this.has('backup.export')||this.has('backup.restore');
  return this.has('settings.manage');
 },
 settings(){return this.settingsAllowed('users')?`<section class="panel" id="settings-users"><h2>${ui("Brugere og roller")}</h2>${state?.profiles_available?`<p>${ui("Opret en administrator, og vælg derefter selv brugere, roller og rettigheder. Eksisterende distriktsdata bevares.")}</p><button data-profile="activate">${ui("Aktivér brugerprofiler")}</button>`:this.admin?this.adminPage():`<button data-profile="admin">${ui("Åbn brugeradministration")}</button>`}</section>`:'';},
 welcome(){
  if(!state?.profile||page!=='Forside')return '';
  // A heartbeat may know about another user's assignment before this tab's
  // full state is refreshed. Preserve that confirmed count across rerenders.
  // A new state revision or another login invalidates the cached projection.
  const cached=this.myOpenTaskAccount===state.profile.user.id&&this.myOpenTaskRevision===state.revision&&Number.isInteger(this.myOpenTaskCount);
  return `<section class="profileWelcome"><span>${ui("DIT OVERBLIK")}</span><h2>${ui("Velkommen, {name}",{name:state.profile.user.name})}</h2><div id="myTasksWelcomeSlot" aria-live="polite">${cached?Workspace.myTasksWelcome(this.myOpenTaskCount):Workspace.myTasksWelcome()}</div></section>`+Workspace.replyNotifications();
 },
 notice(){if(!state?.profile)return '';return `<div id="profileConflictNotice">`+(state.profile.conflicts?`<section class="panel notice warning"><h2>${ui("Rettelser skal gennemgås")}</h2><p>${ui("{count} modstridende rettelser er bevaret med deres udgangspunkt.",{count:state.profile.conflicts})}</p><button data-profile="conflicts">${ui("Gennemgå rettelser")}</button></section>`:'')+`</div>`;},
 home(){return `${Workspace.backupReminder()}<section class="panel"><h2>${ui("Dine genveje")}</h2><p>${ui("Din administrator styrer din adgang. Vælg en af de tilgængelige sider i menuen.")}</p></section>`;},
 choices(rows,selected){return rows.map(r=>`<label class="check"><input type="checkbox" value="${esc(r.id)}" ${selected.includes(r.id)?'checked':''}> ${r.translate?ui(r.name):esc(r.name)}</label>`).join('');},
 adminPage(){if(!this.admin)return `<section class="panel">${ui("Henter brugere og roller…")}</section>`;const a=this.admin;return `<div class="profileGrid">${this.has('users.manage')?`<section class="panel"><h2>${ui("Brugere")}</h2><form id="profileUser" method="post" action="/api/profiles/users/save"><label>${ui("Vælg bruger")}<select name="entityId"><option value="" data-ui="Ny bruger">${esc(I18n.text("Ny bruger"))}</option>${a.users.map(r=>`<option value="${esc(r.id)}" data-profile-user="${esc(r.id)}">${esc(r.name)}${r.disabled?' · '+esc(I18n.text('deaktiveret')):''}</option>`).join('')}</select></label><label>${ui("Brugernavn")}<input name="name" maxlength="100" autocomplete="off" required></label><label>${ui("Adgangskode")}<input name="password" type="password" autocomplete="new-password" minlength="12" maxlength="1024"></label><p class="hint">${ui("Mindst 12 tegn. Lad feltet være tomt for at bevare en eksisterende adgangskode.")}</p><fieldset id="profileRoles"><legend>${ui("Roller")}</legend>${this.choices(a.roles.filter(r=>(a.assignable_roles??a.roles.map(role=>role.id)).includes(r.id)),[])}</fieldset><label class="check"><input name="disabled" type="checkbox"> ${ui("Deaktiveret")}</label><div id="profileEffectiveRights"></div><button type="button" id="profileRecapReset" data-profile="reset-recap" hidden>${ui("Nulstil Sket siden sidst")}</button><button type="submit" class="primary">${ui("Gem bruger")}</button><p role="alert" class="formError"></p></form></section>`:''}${this.has('roles.manage')?`<section class="panel"><h2>${ui("Egne roller")}</h2><form id="profileRole" method="post" action="/api/profiles/roles/save"><label>${ui("Vælg rolle")}<select name="entityId"><option value="" data-ui="Ny rolle">${esc(I18n.text("Ny rolle"))}</option>${a.roles.filter(r=>(a.editable_roles??a.roles.map(role=>role.id)).includes(r.id)).map(r=>`<option value="${esc(r.id)}">${esc(r.name)}</option>`).join('')}</select></label><label>${ui("Navn")}<input name="name" required maxlength="100"></label><label>${ui('Fast sprog')}<select name="language"><option value="" data-ui="Brugeren vælger selv">${esc(I18n.text('Brugeren vælger selv'))}</option><option value="da">Dansk</option><option value="en">English</option></select></label><label class="check"><input type="checkbox" name="desk_only" ${this.has('users.manage')?'':'disabled'}> ${ui(state.desk_schedule?.enabled?'Kun Forside, Ind/udlevering, Forkyndere og en aktiv vagtplan':'Kun Forside, Ind/udlevering og Forkyndere')}</label><p class="hint">${ui('Begrænsningen gælder også, hvis brugeren har andre roller.')}</p><label class="check" ${state.desk_schedule?.enabled?'':'hidden'}><input type="checkbox" name="schedule_edit"> ${ui('Redigere distriktsbordets vagtplan')}</label><label class="check" id="deskRecapOption" hidden><input type="checkbox" name="desk_recap" checked> ${ui("Se Sket siden sidst")}</label><label class="check" id="deskStatisticsOption" hidden><input type="checkbox" name="desk_statistics"> ${ui('Se alle statistikker på forsiden')}</label><fieldset id="profilePermissions"><legend>${ui("Rettigheder")}</legend>${this.permissionChoices([])}</fieldset><button class="primary">${ui("Gem rolle")}</button><p role="alert" class="formError"></p></form></section>`:''}</div>`;},
 edit(kind){const f=el(kind==='user'?'profileUser':'profileRole'),r=this.admin[kind==='user'?'users':'roles'].find(x=>x.id===f.elements.entityId.value);f.elements.name.value=r?.name||'';if(kind==='user'){f.elements.password.value='';f.elements.disabled.checked=!!r?.disabled;el('profileRecapReset').hidden=!r;el('profileRoles').innerHTML=`<legend>${ui("Roller")}</legend>`+this.choices(this.admin.roles.filter(role=>(this.admin.assignable_roles??this.admin.roles.map(item=>item.id)).includes(role.id)),r?.roles||[]);this.userExtras();}else{f.elements.language.value=r?.language||'';f.elements.desk_only.checked=!!r?.desk_only;f.elements.desk_recap.checked=r?.permissions?.includes('activity.recap')??true;el('deskRecapOption').hidden=!f.elements.desk_only.checked;f.elements.desk_statistics.checked=!!r?.permissions?.includes('dashboard.statistics');el('deskStatisticsOption').hidden=!f.elements.desk_only.checked;f.elements.schedule_edit.checked=!!r?.permissions?.includes('desk_schedule.edit');el('profilePermissions').hidden=f.elements.desk_only.checked;el('profilePermissions').innerHTML=`<legend>${ui("Rettigheder")}</legend>`+this.permissionChoices(r?.permissions||[]);}},
 permissionChoices(selected){
  const groups={
   'Overblik':['dashboard.view','dashboard.statistics','reports.view','activity.recap','activity.view','presence.view'],
   'Distriktskort':['cards.view','cards.edit','cards.bulk','cards.numbering','cards.import','cards.front_text','print.approve'],
   'Udlevering':['loans.view','loans.issue','loans.return','folder.manage','loans.reminders','loans.manage','loans.delete'],
   'Forkyndere':['publishers.view','publishers.manage','publishers.phone_view','publishers.phone','publishers.import','publishers.delete'],
   'Opgaver':['notes.view','notes.edit','notes.assign','notes.complete','notes.reply_delete','notes.delete'],
   'IB':['ib.view','ib.edit','ib.bulk','ib.import','ib.delete'],
   'Historik':['history.view','history.edit','history.record_completion','history.delete','history.cleanup'],
   'Kort og adresser':['geo.view','geo.edit'],
   'Administration':['users.manage','roles.manage','settings.manage','areas.manage','print.profiles','views.manage'],
   'Backup og forbindelser':['backup.notify','backup.export','backup.restore','connections.manage','sharing.manage']
  };
  const deps={'dashboard.statistics':['dashboard.view'],'cards.edit':['cards.view'],'loans.manage':['loans.view'],'loans.issue':['cards.view','loans.view','publishers.view'],'loans.return':['cards.view','loans.view'],'folder.manage':['cards.view','loans.view'],'print.approve':['cards.view'],'cards.front_text':['cards.view'],'publishers.delete':['publishers.view','loans.view'],'history.cleanup':['history.view','loans.view','loans.manage'],'publishers.manage':['publishers.view'],'ib.edit':['cards.view','ib.view'],'notes.edit':['notes.view'],'history.edit':['history.view'],'geo.edit':['geo.view'],'sharing.manage':['cards.view']};
  Object.assign(deps,{'cards.bulk':['cards.view'],'cards.numbering':['cards.view'],'cards.import':['cards.view','geo.view'],
   'loans.reminders':['cards.view','loans.view','publishers.view'],'loans.delete':['cards.view','history.view','publishers.view','loans.view'],
   'publishers.phone':['publishers.view'],'publishers.phone_view':['publishers.view'],'publishers.import':['publishers.view'],
   'notes.assign':['notes.view','notes.edit'],'notes.complete':['notes.view'],'notes.delete':['notes.view'],'notes.reply_delete':['notes.view'],
   'ib.bulk':['cards.view','ib.view'],'ib.import':['cards.view','ib.view'],'ib.delete':['cards.view','ib.view'],
   'history.record_completion':['cards.view','history.view'],'history.delete':['history.view']});
  const backupRights=state.profile?.capabilities?.get?.['/api/export/backup']||[];
  const restoreRights=state.profile?.capabilities?.post?.['/api/restore/apply']||[];
  deps['backup.export']=backupRights.filter(right=>right!=='backup.export');
  deps['backup.restore']=restoreRights.filter(right=>right!=='backup.restore');
  return `<p>${ui('Eksisterende adgang er bevaret i synlige roller. Oversigtsrettigheder giver kun summer. Redigering kræver også de viste læserettigheder; særlige handlinger kan kræve flere moduler.')}</p>
   <label for="profilePermissionSearch">${ui('Søg i rettigheder')}</label><input id="profilePermissionSearch" type="search" autocomplete="off">
   ${Object.entries(groups).map(([name,ids])=>`<fieldset class="permissionGroup"><legend>${ui(name)}</legend>${ids.map(id=>`<div class="permissionChoice"><label class="check"><input type="checkbox" value="${id}" ${selected.includes(id)?'checked':''} ${this.has('users.manage')||this.has(id)?'':'disabled'}>${ui(this.labels[id])}</label>${id==='backup.export'?`<small>${ui('Giver adgang til en ZIP med alle databaser. Tildel kun retten til brugere, der må opbevare en fuld sikkerhedskopi.')}</small>`:''}${deps[id]?.length?`<small>${ui('Kræver også')} ${deps[id].map(p=>ui(this.labels[p]||p)).join(', ')}</small>`:''}${id==='cards.view'?`<small>${ui('Omfatter kortets adresser og grænser.')}</small>`:''}${id==='backup.export'||id==='backup.restore'?`<small>${ui('Databackup kræver alle relevante datalæserettigheder; gendannelse kræver også redigeringsrettigheder.')}</small>`:''}</div>`).join('')}</fieldset>`).join('')}`+this.policyDetails();
 },
 policyDetails(){const catalog=state.profile?.capabilities?.actions||{};return `<details><summary>${ui('Rettigheder pr. handling')}</summary>${Object.entries(catalog).map(([action,rights])=>`<p><b>${esc(action.split('.').map(word=>I18n.text(({card:'Kort',geo:'Kortdata',publisher:'Forkynder',loan:'Udlån',note:'Opgave',ib:'IB',history:'Historik',settings:'Indstillinger',print:'Print',area:'Område',filter:'Visning',setup:'Opsætning',backup:'Backup',completion:'Gennemgang',visit:'Besøg',revision:'Genprint',address:'Adresse',map:'Kort',save:'Gem',delete:'Slet',edit:'Rediger',view:'Vis',bulk:'Flere',preview:'Forhåndsvisning',apply:'Anvend',create:'Opret',issue:'Udlever',finish:'Aflever',correct:'Ret',approve:'Godkend',restructure:'Opdel eller sammenlæg',onboarding:'Opsætningsplan',task:'Opgave',record:'Registrer',snooze:'Udsæt',token:'Forbindelse',boundary:'Grænse',assign:'Gem kortets indhold',manual:'Manuel',type:'Type',import:'Importér',import_file:'Importér fil',postcode:'Postnummer',road:'Vej',main:'Samlet grænse',prune:'Ryd udenfor grænsen',download:'Hent',tile:'Kortudsnit',ignore:'Se bort fra',change:'Ændring',review:'Gennemgå',set:'Placering',resolve:'Markér løst',complete:'Udfør',cleanup:'Ryd op',defaults:'Standarder',configure:'Indstil',color:'Farve',outline:'Grænse','card-import':'Kortimport','history-import':'Historikimport','publisher-import':'Forkynderimport',profile:'Profil',ib:'IB'})[word]||word)).join(' · '))}</b>: ${rights.map(p=>ui(this.labels[p]||p)).join(', ')}</p>`).join('')}</details>`;},
 userExtras(){const f=el('profileUser');if(!f)return;const selected=[...el('profileRoles').querySelectorAll('input:checked')].map(n=>n.value),roles=this.admin.roles.filter(r=>selected.includes(r.id)),rights=roles.some(r=>r.desk_only)?['cards.view','loans.view','loans.manage','publishers.view','dashboard.view']:[...new Set(roles.flatMap(r=>r.permissions))];el('profileEffectiveRights').innerHTML=`<p>${ui('Samlet adgang fra valgte roller')}: ${rights.map(p=>ui(this.labels[p]||p)).join(', ')||ui('Ingen dataadgang')}</p>`;},
 canAction(action,data={}){
  if(!state.profile)return true;if(state.profile.desk_only&&(!['loan.issue','loan.finish'].includes(action)||data.retain))return false;const catalog=state.profile.capabilities;if(!catalog)return false;
  let needed=action==='delete'?catalog.delete[data.module]:catalog.actions[action];if(!needed)return false;needed=[...needed];
  if(action==='loan.issue'){if(!data.publisher_id&&!state.publishers.some(p=>p.name.normalize('NFKC').trim().toLowerCase()===String(data.publisher_name||'').normalize('NFKC').trim().toLowerCase()))needed.push('publishers.manage');}
  if(action==='loan.finish'&&data.complete&&!state.profile.desk_only)needed.push('history.view','history.edit');
  if(action==='revision.approve'&&data.side==='back'||action==='revision.approve_many'&&data.entries?.some(e=>e.side==='back'))needed.push('ib.view');
  if(['loan.finish','completion.record'].includes(action)&&data.note)needed.push('notes.view','notes.edit');
  return this.has(...needed);
 },
 canRoute(method,path){if(!state.profile)return true;const needed=state.profile.capabilities?.[method]?.[path];return !!needed&&this.has(...needed);},
 printSummary(){if(!this.has('reports.view')||!state.report_summary)return;const selected=el('reportPrintPeriod')?.value||Workspace.reportPeriod;if(!['calendar','service','rolling','all'].includes(selected))throw Error('Ugyldigt rapportperiodevalg.');const win=window.open('','_blank');if(!win)throw Error('Tillad et nyt vindue til rapportprint.');win.document.write(`<!doctype html><html lang="${I18n.language()}"><head><meta charset="utf-8"><title>${esc(I18n.text('Samlet rapportoversigt'))}</title><link rel="stylesheet" href="${location.origin}/style.css"></head><body><button id="summaryPrint">${ui('Udskriv / gem PDF')}</button>${reportCover()}${Workspace.boundaryReport(true)}${this.summaryHTML(state.report_summary,true,selected==='all'?'':selected)}</body></html>`);win.document.close();win.document.getElementById('summaryPrint').onclick=()=>win.print();if(typeof UserJourney!=='undefined')UserJourney.record('report_print');},
 summaryHTML(summary,all=false,selected=''){if(!summary)return '';if(all)return KtmReportUI.aggregate(summary,selected);const periods=all&&!selected?Object.entries(summary.periods):[[selected||'service',summary.periods[selected||'service']]];return `<section class="report reportOverview"><h2>${ui(all?'Samlet rapportoversigt':'Forsidestatus')}</h2><p>${ui('Status den')} ${fmt(summary.as_of)}</p>${periods.map(([kind,v])=>`<article class="reportPeriod"><h3>${ui({calendar:'Kalenderår',service:'Tjenesteår',rolling:'Seneste 12 måneder'}[kind])}</h3><p>${fmt(v.start)} – ${fmt(v.end)}</p>${all?Workspace.reportRings({total:v.territories,covered:v.completed_territories,missing:v.missing,assigned:v.assigned,home:v.home},true):''}<div class="metrics">${[['Gennemgange',v.completions],['Aktuelle distrikter',v.territories],...(all?[]:[['Gennemgåede aktuelle distrikter',v.completed_territories],['Ikke registreret gennemgået i perioden',v.missing],['Udleveret nu',v.assigned],['Hjemme nu',v.home]]),['Heraf udleveret nu',v.missing_assigned],['Heraf hjemme nu',v.missing_home]].map(([label,value])=>`<div><small>${ui(label)}</small><strong>${Number(value)}</strong></div>`).join('')}</div></article>`).join('')}<p class="hint">${Workspace.reportExplanation(true)}</p></section>`;},
 async openAdmin(){await closeRequested();if(el('dialog').open)return;this.admin=await(await api('/api/profiles/admin')).json();page='Indstillinger';Navigation.settingsSection='users';render();},
 activate(){openDialog(`<h2>${ui("Aktivér brugerprofiler")}</h2><p>${ui("Den første konto får alle rettigheder og kan oprette egne roller. Herefter bruges individuelle konti i stedet for det fælles login, også på denne computer. Distriktsdata ændres ikke.")}</p><p>${ui("Konti skal sikkerhedskopieres særskilt lokalt. Mistet administratoradgang kan gendannes fra serverens lokale konsol.")}</p><form id="profileActivate" data-profile-language method="post" action="/api/profiles/activate"><label>${ui("Administratorens brugernavn")}<input name="name" autocomplete="username" maxlength="100" required></label><label>${ui("Ny adgangskode")}<input name="password" type="password" autocomplete="new-password" minlength="12" maxlength="1024" required></label><label>${ui("Gentag adgangskoden")}<input name="repeat" type="password" autocomplete="new-password" required></label><label>${ui("Skriv AKTIVÉR PROFILER")}<input name="confirmation" required></label><button class="primary">${ui("Aktivér og gå til login")}</button><p role="alert" class="formError"></p></form>`);},
 async conflicts(){
  const rows=await(await api('/api/profiles/conflicts')).json();
  const modules={cards:'Kort',notes:'Opgave',publishers:'Forkynder',ib:'IB',loans:'Udlån',visits:'Besøg',settings:'Indstillinger',users:'Bruger',roles:'Rolle'};
  const fields={permissions:'Rettigheder',roles:'Roller',disabled:'Deaktiveret',credential:'Adgangskode',name:'Navn',group:'Tjenestegruppe',group_role:'Gruppefunktion',pioneer:'Pioner',number:'Kortnummer',kind:'Distriktstype',area_id:'Område',map_color:'Farve',temporary:'Midlertidigt kort',addresses:'Vejliste',text:'Tekst',date:'Dato',resolved:'Udført',recurrence:'Gentagelse',geo_polygon:'Grænse',polygon:'Grænse',in_folder:'Placering',road:'Vej',postcode:'Postnummer',address_id:'Adresse',card_id:'Kort',image:'Kortbillede'};

  openDialog(`<div class="profileReviewIntro"><span>${ui("BEVAREDE RETTELSER")}</span><h2>${ui("Gennemgå rettelser")}</h2><p>${ui("Sammenlign de to forslag, og vælg det, der skal bruges. Du kan også beholde den aktuelle værdi. Udgangspunktet og begge rettelser bevares i historikken.")}</p></div>${rows.map(r=>`<section class="profileConflict"><div class="profileConflictHeading"><span>${ui(modules[r.module]||'Oplysning')}</span><h3>${r.record_display?ui(r.record_display.key,{name:r.record_display.name}):r.record_label?esc(r.record_label):ui(modules[r.module]||'Oplysning')}</h3><p>${ui(fields[r.field]||'Oplysning')} · <time data-profile-date="${esc(r.at)}">${esc(new Date(r.at).toLocaleString(I18n.language()==='en'?'en-GB':'da-DK'))}</time></p></div><div class="profileCurrent"><strong>${ui("Aktuelt gemt")}</strong><div class="profileReviewValues">${ProfileReview.shown(r.current,r.field)}</div></div><div class="profileAlternatives">${[['saved','Tidligere rettelse',r.saved],['incoming','Senere rettelse',r.incoming]].map(([choice,title,v])=>`<article><h4>${ui(title)}</h4><div class="profileReviewValues">${ProfileReview.shown(v,r.field)}</div>${r.can_choose&&v?.present?`<button class="primary" data-profile="resolve" data-id="${esc(r.id)}" data-choice="${choice}" data-review="${esc(r.review_snapshot)}" ${I18n.attribute("aria",choice==='saved'?'Brug tidligere rettelse':'Brug senere rettelse')}>${ui("Brug denne rettelse")}</button>`:''}</article>`).join('')}</div><details class="profileBase"><summary>${ui("Se udgangspunktet")}</summary><div class="profileReviewValues">${ProfileReview.shown(r.base,r.field)}</div></details>${r.can_ack?`<button data-profile="acknowledge" data-id="${esc(r.id)}">${ui("Behold aktuel · markér gennemgået")}</button>`:`<p class="hint">${ui("Din rolle giver læseadgang. En bruger med redigeringsret kan vælge og markere gennemgået.")}</p>`}${r.can_ack&&!r.can_choose?`<p class="hint">${ui("Denne oplysning ændres i sin almindelige formular, så historik og følgevirkninger bliver kontrolleret.")}</p>`:''}</section>`).join('')||`<p class="profileReviewEmpty">${ui("Alle rettelser er gennemgået.")}</p>`}`);
 },
 async reviewAction(button){
  if(this.reviewBusy)return;this.reviewBusy=true;this.reviewVersion=(this.reviewVersion||0)+1;
  document.querySelectorAll('.profileConflict button').forEach(n=>n.disabled=true);
  try{
   const path=button.dataset.profile==='resolve'?'resolve':'acknowledge';
   const result=await confirmedWrite('/api/profiles/conflicts/'+path,{id:button.dataset.id,choice:button.dataset.choice,review_snapshot:button.dataset.review});
   this.reviewVersion++;
   if(result.login_required){location.replace('/');return;}
   await refresh();await this.conflicts();
  }finally{this.reviewBusy=false;document.querySelectorAll('.profileConflict button').forEach(n=>n.disabled=false);}
 },
 afterRender(){
  PresenceUI.sync();
  if(!state?.profile)return;document.body.classList.add('profileMode');
  // Buttons reflect rights for convenience; every request is checked again by
  // the server. Never use DOM visibility as the data access boundary.
  document.querySelectorAll('[data-share=prepare],[data-share=update],[data-share=publish]').forEach(n=>{if(!this.has('sharing.manage','cards.view','geo.view','loans.view','history.view')){n.disabled=true;n.dataset.uiTitle='Deling med datoer kræver læseadgang til kort, adresser, udlån og historik samt delingsret.';n.title=I18n.text(n.dataset.uiTitle);}});
  const mutations={'edit-card': 'card.save', 'add-card': 'card.save', 'new-card': 'card.save', 'issue': 'loan.issue', 'return': 'loan.finish', 'complete': 'completion.record', 'folder': 'folder.set', 'folder-selection': 'folder.set', 'folder-card-picker': 'folder.set', 'folder-card-choice': 'folder.set', 'folder-card-confirm': 'folder.set', 'edit-publisher': 'publisher.save', 'publisher': 'publisher.save', 'publisher-merge': 'publisher.merge.preview', 'publisher-merge-apply': 'publisher.merge', 'add-publisher': 'publisher.save', 'note-resolve': 'note.resolve', 'edit-ib': 'ib.save', 'add-ib': 'ib.save', 'approve': 'revision.approve', 'cleanup': 'history.cleanup', 'visit': 'visit.save', 'folder-selection-box': 'folder.set', 'replenish': 'folder.set', 'approve-printed': 'revision.approve_many', 'confirm-printed': 'revision.approve_many', 'ib': 'ib.save', 'confirm-cleanup': 'history.cleanup'};
  document.querySelectorAll('[data-action]').forEach(n=>{const action=n.dataset.action,op=mutations[action];let allowed=true;if(state.profile.desk_only&&(action==='complete'||action==='replenish'||action==='stock'||(action==='go'&&!this.pageAllowed(n.dataset.page)))){n.hidden=true;return;}if(op){if(state.profile.desk_only&&!['loan.issue','loan.finish'].includes(op)){n.hidden=true;return;}const needed=state.profile.capabilities?.actions?.[op];allowed=!!needed&&this.has(...needed);if(op==='loan.issue')allowed=allowed&&this.has('publishers.view');}if(action==='delete')allowed=this.canAction('delete',{module:n.dataset.module});if(action==='s13')allowed=this.canRoute('get','/api/export/s13');if(['backup','backup-download','backup-visible'].includes(action))allowed=this.canRoute('get','/api/export/backup');if(action==='readable-export')allowed=this.canRoute('post','/api/export/readable/prepare');if(action==='territory-helper-export')allowed=this.canRoute('post','/api/export/territory-helper')&&!state.profile.desk_only;if(!allowed){n.disabled=true;n.title=I18n.text('Din rolle giver ikke adgang til denne handling.');}});
  if(!this.pageAllowed('Kortoversigt'))document.querySelectorAll('[data-action="show-map"],[data-action="view"][data-view="Kort"]').forEach(n=>{
   n.hidden=true;
   const menu=n.closest('.cardActionItems');
   if(menu&&[...menu.children].every(item=>item.hidden))menu.closest('.cardActionMenu').hidden=true;
  });
  const geoActions={'auto-all':'geo.assign','imported-points-all':'geo.assign','street-lines':'geo.preview','imported-points':'geo.preview','suggest-outline':'geo.preview',save:'geo.assign','confirm-save':'geo.assign',boundary:'geo.boundary',manual:'geo.manual',type:'geo.type',ignore:'ignore.save','refresh-postcode':'geo.postcode.save','resume-postcode':'geo.postcode.save',remove:'geo.assign'};document.querySelectorAll('[data-geo]').forEach(n=>{const op=geoActions[n.dataset.geo];if(op&&!this.canAction(op))n.disabled=true;});
  for(const [selector,action] of [['resolve','note.complete'],['delete-task-reply','note.reply.delete']]){
   document.querySelectorAll('[data-work="'+selector+'"]').forEach(node=>{if(!this.canAction(action))node.disabled=true;});
  }
  const forms={cardForm:'card.save',publisherForm:'publisher.save',publisherMergeForm:'publisher.merge.preview',noteForm:'note.save',finishForm:'loan.finish',ibForm:'ib.save',ibLinkForm:'ib.save',ibBulkForm:'ib.bulk.apply',ibGlobalForm:'ib.global.apply',visitForm:'visit.save',settingsForm:'settings.save',completionForm:'completion.record'};for(const [id,op]of Object.entries(forms)){const form=el(id);if(form&&!this.canAction(op))form.querySelectorAll('button[type=submit],button.primary').forEach(n=>n.disabled=true);}
  document.querySelectorAll('[data-publisher-import]').forEach(n=>{if(!this.canAction('setup.publisher-import.preview'))n.disabled=true;});

 },
 dialog(){if(el('profileActivate')||el('profileAccountApply')||document.querySelector('.profileReviewIntro'))el('dialog').lang=I18n.language();if(!state?.profile)return;this.afterRender();for(const [tab,right] of Object.entries({'IB-bagside':'ib.view',Historik:'history.view',Noter:'notes.view',Adresser:'geo.view'})){if(!this.has(right))document.querySelectorAll('#dialog [data-tab="'+tab+'"]').forEach(n=>n.hidden=true);}document.querySelectorAll('#dialog [data-side=back]').forEach(n=>{if(!this.has('ib.view'))n.hidden=true;});},
 async poll(){if(!state?.profile||this.polling||(document.hidden&&!EditorBases.current&&!EditorBases.page?.form))return;this.polling=true;const reviewVersion=this.reviewVersion||0,deskCover=state.desk_cover;try{const status=await(await api('/api/profiles/heartbeat',{edit_bases:[state.profile.snapshot,EditorBases.current?.base,EditorBases.page?.form?EditorBases.page.base:null].filter(Boolean)})).json();if((status.language||'')!==(state.profile.language||'')||!!status.desk_only!==!!state.profile.desk_only||JSON.stringify(status.permissions)!==JSON.stringify(state.profile.permissions)){clearTimeout(autosaveTimer);if(typeof GuidedTour!=='undefined'&&GuidedTour.index>=0)GuidedTour.stop();closeDialog();this.admin=null;GeoUI.loadSequence++;GeoUI.session++;GeoUI.previewSequence++;clearTimeout(GeoUI.jobTimer);GeoUI.job=null;GeoUI.busy=false;GeoUI.dirty=false;GeoUI.ids=new Set();GeoUI.polygon=[];GeoUI.focus=[];GeoUI.data={addresses:[],buildings:[],roads:[],dividers:[],info:{}};GeoUI.loaded=false;ShareUI.pending=null;ShareUI.data=null;ShareUI.connection=null;ShareUI.loadSequence++;ShareUI.connectionSequence=(ShareUI.connectionSequence||0)+1;mapImage='';page='Forside';await refresh();toast('Dine rettigheder er ændret. Oversigten er opdateret.');}if(reviewVersion===(this.reviewVersion||0)&&Number.isInteger(status.conflicts)&&state.profile.conflicts!==status.conflicts){state.profile.conflicts=status.conflicts;const notice=el('profileConflictNotice');if(notice)notice.outerHTML=this.notice();}if(Number.isInteger(status.my_open_tasks)&&this.has('notes.view')){this.myOpenTaskCount=status.my_open_tasks;this.myOpenTaskRevision=state.revision;this.myOpenTaskAccount=state.profile.user.id;if(page==='Forside'){const slot=el('myTasksWelcomeSlot');if(slot)slot.innerHTML=Workspace.myTasksWelcome(status.my_open_tasks);}}if(typeof DeskScheduleUI!=='undefined'&&state.desk_cover===deskCover&&Object.hasOwn(status,'desk_cover'))DeskScheduleUI.updateCover(status.desk_cover);}catch(e){PresenceUI.invalidate();}finally{this.polling=false;}},
 intro(){openDialog(`<h2>${ui("Velkommen, {name}",{name:state.profile.user.name})}</h2><p>${ui("Menuen viser de sider, din administrator har givet dig adgang til. Administratoren kan ændre dine rettigheder.")}</p><p>${ui("Flere kan arbejde samtidig. Hvis I retter samme oplysning forskelligt, bevares forslagene til gennemgang, og forsiden viser en påmindelse.")}</p><p>${ui("Nylig aktivitet viser brug af appen inden for 90 sekunder. Den fortæller ikke med sikkerhed, hvem der er til stede lige nu.")}</p><p>${ui("Hvis en gemning ikke bliver bekræftet, skal du bruge Opdater og kontrollere resultatet før et nyt forsøg.")}</p><button class="primary" data-profile="welcome-done">${ui("Forstået · åbn min oversigt")}</button>`);},
 localize(){document.querySelectorAll('[data-profile-number]').forEach(n=>n.textContent=Number(n.dataset.profileNumber).toLocaleString(I18n.language()==='en'?'en-GB':'da-DK'));document.querySelectorAll('[data-profile-user]').forEach(n=>{const r=this.admin?.users.find(x=>x.id===n.dataset.profileUser);if(r)n.textContent=r.disabled?I18n.format('{name} · deaktiveret',{name:r.name}):r.name;});document.querySelectorAll('[data-profile-date]').forEach(n=>n.textContent=new Date(n.dataset.profileDate).toLocaleString(I18n.language()==='en'?'en-GB':'da-DK'));},
 boot(){if(state?.profile&&!this.timer){this.poll();this.timer=setInterval(()=>this.poll(),30000);void PresenceUI.pulse().then(()=>PresenceUI.poll());setInterval(()=>{PresenceUI.pulse();PresenceUI.poll();},5000);window.addEventListener('pagehide',()=>PresenceUI.closeTab());window.addEventListener('pageshow',e=>{if(e.persisted){PresenceUI.closing=false;PresenceUI.pulse();}});document.addEventListener('visibilitychange',()=>{PresenceUI.pulse();PresenceUI.poll();});}},
};
// Presence snapshots do not say why someone became active or inactive.
// Never infer logout after a failed poll, a permission change or an old snapshot.
const PresenceUI={
 account:null,generation:0,rows:null,snapshotAt:0,unavailable:false,epoch:null,cursor:null,signedIn:null,history:[],busy:false,statuses:null,onlineCount:null,tab:null,pulsing:false,pulseAgain:false,
 allowed(){return !!state?.profile?.user?.id&&!state.profile.desk_only&&ProfilesUI.has('presence.view');},
 sync(){
  const account=this.allowed()?state.profile.user.id:null;
  if(account===this.account)return;
  this.account=account;this.generation++;this.rows=null;this.snapshotAt=0;this.unavailable=false;this.epoch=null;this.cursor=null;this.signedIn=null;this.history=[];this.statuses=null;this.onlineCount=null;
  this.paintBadge();
  el('presenceNotices')?.remove();
 },
 details(){
  return this.allowed()?'<div class="actions"><button type="button" data-presence-history>'+ui('Vis login- og aktivitetshistorik')+'</button></div>':'';
 },
 async openHistory(){
  if(!this.allowed())return;
  await closeRequested();
  if(!this.allowed()||el('dialog').open)return;
  this.sync();
  openDialog('<section aria-labelledby="usagePresenceHeading"><h2 id="usagePresenceHeading">'+ui('Login- og aktivitetshistorik')+'</h2>'
   +'<p class="hint">'+ui('Online betyder, at en synlig fane svarer. Baggrundsfaner tæller særskilt. Uden svar vises brugeren som offline efter cirka 15 sekunder i forgrunden eller 2 minutter i baggrunden.')+'</p>'
   +'<div id="usagePresenceResult">'+this.content()+'</div></section>',I18n.language());
  void this.poll();
 },
 paintBadge(){
  const status=el('saveState');if(!status?.querySelector)return;
  const badge=status.querySelector('[data-presence-online]');
  if(!this.allowed()||this.onlineCount===null||!['saved','unchanged'].includes(status.dataset.saveKind)){badge?.remove();return;}
  if(badge?.dataset.count===String(this.onlineCount))return;
  const node=badge||document.createElement('span');
  node.dataset.presenceOnline='';node.dataset.count=String(this.onlineCount);
  node.title=I18n.text('Online: {count}',{count:this.onlineCount});
  node.innerHTML='<span aria-hidden="true">'+this.onlineCount+'</span><span class="presenceVisuallyHidden">'+ui('Online: {count}',{count:this.onlineCount})+'</span>';
  if(!badge)status.prepend(node);
 },
 names(){
  if(!this.rows)return '<p class="hint">'+ui(this.unavailable?'Aktivitet kunne ikke kontrolleres':'Kontrollerer nylig aktivitet…')+'</p>';
  if(!this.rows.size)return '<p class="hint">'+ui('Ingen nyligt aktive brugere.')+'</p>';
  return '<ul class="presenceNames">'+[...this.rows.values()].map(name=>'<li>'+esc(name)+'</li>').join('')+'</ul>';
 },
 content(){
  const count=this.signedIn===null?'':'<p>'+ui('Brugere med gyldig session: {count}',{count:this.signedIn})+'</p>';
  const items=this.history.map(({name,key,at})=>'<li><span class="presenceHistoryIcon" data-kind="'+(['Loggede på LTM','Tilbage i LTM'].includes(key)?'arrival':'departure')+'" aria-hidden="true">'+(['Loggede på LTM','Tilbage i LTM'].includes(key)?'↗':'↘')+'</span><strong>'+esc(name)+'</strong> · '+ui(key)+' <time datetime="'+new Date(at).toISOString()+'">'+esc(new Date(at).toLocaleString(I18n.language()==='en'?'en-GB':'da-DK',{dateStyle:'short',timeStyle:'medium'}))+'</time></li>').join('');
  const labels={online:'Online',background:'I baggrunden',offline:'Offline'};
  const persons=this.statuses?.length?'<ul class="presenceNames">'+this.statuses.map(p=>'<li><strong>'+esc(p.name)+'</strong> · '+ui(labels[p.status])+'</li>').join('')+'</ul>':this.names();
  const online=this.onlineCount===null?'':'<p>'+ui('Online: {count}',{count:this.onlineCount})+'</p>';
  return online+count+persons+'<h4>'+ui('Seneste login- og aktivitetshændelser')+'</h4>'+(items?'<ul class="presenceNames presenceTimeline">'+items+'</ul>':'<p class="hint">'+ui('Ingen login- eller aktivitetshændelser endnu.')+'</p>');
 },
 updateList(){const node=el('usagePresenceResult');if(node)node.innerHTML=this.allowed()?this.content():'';},
 invalidate(){
  this.sync();
  this.rows=null;this.snapshotAt=0;this.unavailable=true;this.signedIn=null;this.history=[];this.statuses=null;this.epoch=null;this.cursor=null;this.onlineCount=null;this.paintBadge();
  el('presenceNotices')?.remove();
  this.updateList();
 },
 accept(payload,now=Date.now()){
  const structured=!Array.isArray(payload),rows=structured?payload?.users:payload;
  this.sync();
  if(!this.account)return;
  if(!Array.isArray(rows)||rows.some(row=>!row||typeof row.id!=='string'||!row.id||typeof row.name!=='string'||!row.name)){
   this.invalidate();return;
  }
  if(structured&&(typeof payload.epoch!=='string'||!Number.isSafeInteger(payload.cursor)||!Array.isArray(payload.events))){this.invalidate();return;}
  const next=new Map(rows.map(row=>[row.id,row.name])),explicit=new Set();
  const fresh=this.rows&&now>=this.snapshotAt&&now-this.snapshotAt<=75000&&(!structured||this.epoch===payload.epoch);
  const validEvent=e=>!!e&&Number.isSafeInteger(e.seq)&&e.seq>0&&e.seq<=payload.cursor&&typeof e.id==='string'&&typeof e.name==='string'&&['login','logout','left','returned'].includes(e.kind);
  const eventRow=e=>({seq:e.seq,key:({login:'Loggede på LTM',logout:'Loggede af en LTM-session',left:'Forlod LTM',returned:'Tilbage i LTM'})[e.kind],name:e.name,at:Number.isSafeInteger(e.at)&&e.at>=0&&e.at<=8640000000000000?e.at:now});
  this.statuses=structured&&Array.isArray(payload.presence)?payload.presence.filter(p=>p&&typeof p.name==='string'&&['online','background','offline'].includes(p.status)):null;
  const baseline=structured&&Array.isArray(payload.history);
  if(baseline){
   this.history=[...new Map(payload.history.filter(validEvent).map(e=>[e.seq,eventRow(e)])).values()];
  }else if(structured&&this.epoch!==payload.epoch)this.history=[];
  else if(structured&&this.cursor!==null)for(const e of payload.events){
   if(!validEvent(e)||e.seq<=this.cursor||this.history.some(row=>row.seq===e.seq))continue;
   const event=eventRow(e);
   this.history.push(event);
   if(fresh&&e.recent!==false&&e.id!==this.account){explicit.add(e.id);this.notice(event.key,e.name);}
  }
  this.history.sort((a,b)=>b.at-a.at||b.seq-a.seq);
  this.history.length=Math.min(200,this.history.length);
  if(fresh&&!baseline&&!this.statuses){
   for(const [id,name] of next)if(id!==this.account&&!explicit.has(id)&&!this.rows.has(id))this.notice('{name} er nu aktiv i LTM.',name);
   for(const [id,name] of this.rows)if(id!==this.account&&!explicit.has(id)&&!next.has(id))this.notice('{name} er ikke længere blandt de nyligt aktive.',name);
  }
  this.onlineCount=structured&&Number.isSafeInteger(payload.online_count)&&payload.online_count>=0?payload.online_count:null;
  this.epoch=structured?payload.epoch:null;this.cursor=structured?payload.cursor:null;
  this.signedIn=structured&&Number.isSafeInteger(payload.signed_in)&&payload.signed_in>=0?payload.signed_in:null;
  this.rows=next;this.snapshotAt=now;this.unavailable=false;this.paintBadge();this.updateList();
 },
 notice(key,name){
  let stack=el('presenceNotices');
  if(!stack){stack=document.createElement('div');stack.id='presenceNotices';document.body.append(stack);}
  const row=document.createElement('div');row.className='presenceNotice';row.dataset.kind=(key.startsWith('Loggede af')||key==='Forlod LTM')?'signout':(key.startsWith('Loggede på')||key==='Tilbage i LTM')?'signin':key.startsWith('{name} er ikke')?'inactive':'active';
  const label=document.createElement('div');label.setAttribute('role','status');
  const person=document.createElement('strong');person.textContent=name;
  const action=document.createElement('span');
  if(key.includes('{name}')){const shortKey=key.startsWith('{name} er nu')?'Er nu aktiv i LTM':'Ikke længere nyligt aktiv';I18n.content(action,shortKey);}
  else I18n.content(action,key);
  label.append(person,action);
  const dismiss=document.createElement('button');dismiss.type='button';dismiss.textContent='×';dismiss.dataset.uiAria='Luk aktivitetsbesked';dismiss.setAttribute('aria-label',I18n.text('Luk aktivitetsbesked'));
  dismiss.addEventListener('click',()=>row.remove());
  row.append(label,dismiss);stack.append(row);
  if(['Loggede på LTM','Loggede af en LTM-session','Forlod LTM','Tilbage i LTM'].includes(key)){
   const countdown=document.createElement('span');
   countdown.className='presenceCountdown';countdown.setAttribute('aria-hidden','true');
   row.insertBefore(countdown,dismiss);
   const expires=Date.now()+10000;
   const tick=()=>{
    if(!row.isConnected)return;
    const remaining=expires-Date.now();
    if(remaining<=0){row.remove();return;}
    countdown.textContent=Math.ceil(remaining/1000)+' s';
    setTimeout(tick,(remaining-1)%1000+1);
   };
   tick();
  }
  while(stack.children.length>3)stack.firstElementChild.remove();
 },
 async pulse(){
  if(!state?.profile||this.closing)return;
  if(this.pulsing){this.pulseAgain=true;return;}
  if(!this.tab)this.tab=[...crypto.getRandomValues(new Uint8Array(16))].map(b=>b.toString(16).padStart(2,'0')).join('');
  this.pulsing=true;
  const authUser=state.profile.user.id;
  try{
   const result=await(await api('/api/profiles/heartbeat',{presence_tab:this.tab,presence_visible:!document.hidden})).json();
   if(state?.profile?.user?.id===authUser&&typeof SinceLogin!=='undefined'&&typeof result.recap_visit_at==='string'&&this.recapVisit!==result.recap_visit_at){
    this.recapVisit=result.recap_visit_at;
    if(SinceLogin.current()?.login_at!==this.recapVisit)SinceLogin.visitChanged();
   }
  }
  catch(e){} // The next pulse retries naturally; never signal a speculative logout.
  finally{this.pulsing=false;if(this.pulseAgain){this.pulseAgain=false;void this.pulse();}}
 },
 closeTab(){
  this.closing=true;
  const tab=this.tab;this.tab=null;
  if(!tab||!state?.profile)return;
  // Same-origin authenticated keepalive: best effort only. Silence still expires.
  void fetch('/api/profiles/heartbeat',{method:'POST',keepalive:true,headers:{'Content-Type':'application/json','X-Distrikt-Token':token},
   body:JSON.stringify({presence_tab:tab,presence_visible:false,presence_closed:true})}).catch(()=>{});
 },
 async poll(){
  this.sync();
  const account=this.account,generation=this.generation;
  if(!account||document.hidden||this.busy)return;
  this.busy=true;
  try{
   const cursor=this.epoch&&this.cursor!==null&&Date.now()-this.snapshotAt<=75000?'&epoch='+encodeURIComponent(this.epoch)+'&after='+this.cursor:'';
   const rows=await(await api('/api/profiles/online?events=1'+cursor)).json();
   this.sync();
   if(this.account===account&&this.generation===generation)this.accept(rows);
  }catch(e){this.sync();if(this.account===account&&this.generation===generation)this.invalidate();}
  finally{this.busy=false;}
 }
};
document.addEventListener('click',async e=>{const b=e.target.closest('[data-profile]');if(!b)return;e.preventDefault();try{switch(b.dataset.profile){case 'reset-recap':{
 const id=b.form?.elements.entityId.value;
 if(!id||b.disabled)break;
 b.disabled=true;
 try{
  await confirmedWrite('/api/profiles/since-login/reset',{user_id:id});
  toast(I18n.text('Sket siden sidst er klar til at blive vist igen.'));
  if(id===state.profile.user.id){await SinceLogin.load(true);}
 }finally{b.disabled=false;}
 break;
}case 'print-summary':ProfilesUI.printSummary();break;case 'welcome-done':await confirmedWrite('/api/profiles/intro/complete',{});state.profile.user.onboarded=true;closeDialog();break;case 'activate':ProfilesUI.activate();break;case 'admin':await ProfilesUI.openAdmin();break;case 'conflicts':await ProfilesUI.conflicts();break;case 'acknowledge':case 'resolve':await ProfilesUI.reviewAction(b);break;}}catch(error){toast(error);}});
document.addEventListener('change',e=>{if(e.target.name==='desk_only'&&e.target.form?.id==='profileRole'){el('profilePermissions').hidden=e.target.checked;el('deskRecapOption').hidden=!e.target.checked;el('deskStatisticsOption').hidden=!e.target.checked;}if(e.target.closest?.('#profileRoles'))ProfilesUI.userExtras();if(e.target.name==='entityId'&&e.target.form?.getAttribute('id')==='profileUser')ProfilesUI.edit('user');if(e.target.name==='entityId'&&e.target.form?.getAttribute('id')==='profileRole')ProfilesUI.edit('role');});
document.addEventListener('submit',async e=>{const f=e.target,formId=f.getAttribute('id');if(!['profileUser','profileRole','profileActivate'].includes(formId))return;e.preventDefault();if(f.dataset.busy||!f.reportValidity())return;f.dataset.busy='yes';const button=f.querySelector('button:not([type=button])');button.disabled=true;const error=f.querySelector('[role=alert]');error.textContent='';delete error.dataset.ui;delete error.dataset.uiParams;try{const data=Object.fromEntries(new FormData(f));if(formId==='profileActivate'){if(data.password!==data.repeat)throw Error('Adgangskoderne er forskellige.');delete data.repeat;await confirmedWrite('/api/profiles/activate',data);location.replace('/');return;}data.id=data.entityId||null;delete data.entityId;data.edit_snapshot=ProfilesUI.admin.edit_snapshot;if(formId==='profileUser'){data.roles=[...el('profileRoles').querySelectorAll('input:checked')].map(x=>x.value);data.disabled=f.elements.disabled.checked;if(!data.password)delete data.password;}else{data.permissions=[...el('profilePermissions').querySelectorAll('input:checked')].map(x=>x.value);data.desk_only=f.elements.desk_only.checked;if(data.desk_only){data.permissions=f.elements.desk_recap.checked?['activity.recap']:[];if(f.elements.desk_statistics.checked)data.permissions.push('dashboard.statistics');}delete data.desk_recap;delete data.desk_statistics;if(f.elements.schedule_edit.checked)data.permissions.push('desk_schedule.edit');delete data.schedule_edit;}await confirmedWrite('/api/profiles/'+(formId==='profileUser'?'users':'roles')+'/save',data);if(f.elements.password)f.elements.password.value='';await ProfilesUI.openAdmin();}catch(err){I18n.errorContent(error,err);}finally{delete f.dataset.busy;button.disabled=false;}});

document.addEventListener('input',event=>{
 if(event.target.id!=='profilePermissionSearch')return;
 const query=event.target.value.trim().toLocaleLowerCase(I18n.language());
 for(const group of event.target.closest('fieldset').querySelectorAll('.permissionGroup')){
  const heading=group.querySelector('legend').textContent.toLocaleLowerCase(I18n.language());
  let matches=0;
  for(const choice of group.querySelectorAll('.permissionChoice')){
   choice.hidden=!(heading+' '+choice.textContent).toLocaleLowerCase(I18n.language()).includes(query);
   if(!choice.hidden)matches++;
  }
  group.hidden=matches===0;
 }
});

document.addEventListener('click',e=>{
 const button=e.target.closest('[data-presence-history]');
 if(button){e.preventDefault();void PresenceUI.openHistory();}
});
