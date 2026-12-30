'use strict';

const DeskScheduleUI={
 settings(){
  const plan=state.desk_schedule;
  if(!plan?.can_configure)return '';
  return `<section class="panel"><h2 id="settings-schedule">${ui('Vagtplan')}</h2>
   <form id="deskScheduleToggle" data-desk-form="toggle" class="settingsSection">
   <label class="check"><input type="checkbox" name="enabled" ${plan.enabled?'checked':''}> ${ui('Vis vagtplan for distriktsbordet')}</label>
   <button class="primary">${ui('Gem')}</button></form></section>`;
 },
 page(){
  const plan=state.desk_schedule;
  if(!plan?.enabled)return '';
  return `<section class="panel deskSchedulePage">
   <div class="between"><p class="hint">${ui('Foreslåede datoer vises for de næste 12 uger.')}</p>
   <div class="actions">${plan.can_edit?`<button data-desk-action="settings">${ui('Indstillinger')}</button>`:''}<button data-desk-action="refresh">${ui('Opdater')}</button></div></div>
   ${this.table(plan)}
   </section>`;
 },
 table(plan,editing=false){
  if(!plan.rows.length)return `<p>${ui('Ingen møder i vagtplanen endnu.')}</p>`;
  return `<div class="tablewrap"><table class="deskScheduleTable"><thead><tr>
   <th scope="col">${ui('Dato')}</th><th scope="col">${ui('Ansvarshavende')}</th><th scope="col">${ui('Vagt')}</th>
   </tr></thead><tbody>${plan.rows.map(row=>`<tr class="${row.requested?'deskCoverRequested':''}">
   <th scope="row"><time datetime="${esc(row.date)}">${fmt(row.date)}</time></th>
   <td>${row.name?esc(row.name):ui('Ingen ansvarlig valgt')}${row.requested?`<strong class="deskCoverFlag">${ui('Afløser søges')}</strong>`:''}</td>
   <td>${editing?this.assignment(row,plan):row.can_request&&!row.requested?this.requestButton(row):''}</td>
   </tr>`).join('')}</tbody></table></div>`;
 },
 assignment(row,plan){
  if(!plan.people.length&&!row.assignee)return '';
  const choices=plan.people.map(person=>`<option value="${esc(person.id)}" ${person.id===row.assignee?'selected':''}>${esc(person.name)}</option>`);
  if(row.assignee&&!plan.people.some(person=>person.id===row.assignee)){
   choices.unshift(`<option value="${esc(row.assignee)}" selected>${esc(row.name||I18n.text('Inaktiv eller fjernet bruger'))}</option>`);
  }
  return `<select name="${esc(row.key)}" data-assigned-to="${esc(row.assignee||'')}" ${I18n.attribute('aria','Ansvarshavende den {date}',{date:fmt(row.date)})}><option value="" data-ui="Ingen ansvarlig valgt">${esc(I18n.text('Ingen ansvarlig valgt'))}</option>${choices.join('')}</select>`;
 },
 requestButton(row){
  return `<button data-desk-action="request" data-key="${esc(row.key)}">${ui('Søg afløser')}</button>`;
 },
 acceptButton(row){
  const label=row.name?ui('Afløs {name}',{name:row.name}):ui('Jeg tager vagten');
  return `<button class="primary" data-desk-action="accept" data-key="${esc(row.key)}" data-date="${esc(row.date)}">${label}</button>`;
 },
 upcomingPanel(){
  const plan=state.desk_schedule;
  if(!plan?.enabled||!plan.rows.length)return '';
  const relative=new Intl.RelativeTimeFormat(I18n.language(),{numeric:'auto'});
  return `<section class="panel deskUpcoming"><h3>${ui('Hvem har vagten til næste møde?')}</h3>
   <ul>${plan.rows.slice(0,2).map(row=>`<li><strong>${row.name?esc(row.name):ui('Ingen ansvarlig valgt')}</strong>
    <time datetime="${esc(row.date)}">${fmt(row.date)}</time> <span>${esc(relative.format(dayDiff(row.date,state.today),'day'))}</span>
    ${row.requested?`<span class="deskCoverFlag">${ui('Afløser søges')}</span>`:row.can_request?this.requestButton(row):''}</li>`).join('')}</ul></section>`;
 },
 coverPanel(){
  const rows=state.desk_cover?.rows||[];
  if(!rows.length)return '';
  return `<section class="panel deskCoverPanel"><h3>${ui('Vagter ved distriktsbordet')}</h3>
   ${rows.map(row=>`<div class="deskCoverLine ${row.requested?'deskCoverRequested':''}">
    <div><strong>${row.requested?ui('Afløser søges'):ui('Din vagt')}</strong> ${row.name?esc(row.name):''}
     <a href="#desk-cover-detail" data-desk-action="details" data-key="${esc(row.key)}">${ui('Se vagt den {date}',{date:fmt(row.date)})}</a>
    </div>${row.can_accept?this.acceptButton(row):row.can_request?this.requestButton(row):''}
   </div>`).join('')}</section>`;
 },
 updateCover(cover){
  if(JSON.stringify(state.desk_cover)===JSON.stringify(cover))return;
  state.desk_cover=cover;
  const slot=el('deskCoverSlot');
  if(slot)slot.innerHTML=this.coverPanel();
 },
 showDetails(key){
  const row=state.desk_cover?.rows.find(item=>item.key===key);
  if(!row)return;
  openDialog(`<div id="desk-cover-detail"><h2>${ui('Vagt ved distriktsbordet')}</h2><p>${fmt(row.date)}${row.name?' · '+esc(row.name):''}</p>
   <div class="actions">${row.can_accept?this.acceptButton(row):row.can_request?this.requestButton(row):''}<button data-action="close">${ui('Luk')}</button></div></div>`,I18n.language());
 },
 setup(){
  const plan=state.desk_schedule;
  if(!plan?.can_edit)return '';
  const weekdays=(typeof Workspace!=='undefined'?Workspace.weekdays:[]);
  const regular=plan.can_edit?`<details class="panel"><summary>${ui('Faste mødedage')}</summary>
   <form id="deskScheduleWeekdays" data-desk-form="weekdays">
   ${weekdays.map((day,index)=>`<label class="check"><input type="checkbox" name="days" value="${index}" ${plan.weekdays.includes(index)?'checked':''}> ${ui(day)}</label>`).join('')}
   <button>${ui('Gem')}</button></form></details>`:'';
  const exceptions=plan.can_edit?`<details class="panel"><summary>${ui('Flyt, aflys eller tilføj et møde')}</summary>
   <p class="hint">${ui('Udfyld begge datoer for at flytte et møde. Udfyld kun den oprindelige for at aflyse eller kun den nye for at tilføje et ekstra møde.')}</p>
   <form id="deskScheduleException" data-desk-form="exception"><div class="twocol">
   <label>${ui('Oprindelig mødedato')}<input type="date" name="original"></label><label>${ui('Ny mødedato')}<input type="date" name="moved"></label></div>
   <button>${ui('Gem undtagelse')}</button></form>
   ${[...Object.entries(plan.moves),...plan.extras.map(day=>['',day])].map(([original,moved])=>`<div class="line"><span>${original?fmt(original):ui('Ekstra møde')} · ${moved?fmt(moved):ui('Aflyst')}</span><button data-desk-action="remove_exception" data-original="${esc(original)}" data-moved="${esc(moved||'')}">${ui('Fjern undtagelse')}</button></div>`).join('')}</details>`:'';
  const assignments=state.profile&&plan.rows.length&&(plan.people.length||plan.rows.some(row=>row.assignee));
  return `<div id="deskScheduleSetup"><div class="deskScheduleHeading"><h2 tabindex="-1">${ui('Indstillinger for vagtplanen')}</h2>
   ${assignments?`<button type="submit" class="primary" form="deskScheduleAssignments" disabled>${ui('Gem vagter')}</button>`:''}</div>
   ${regular}${exceptions}
   <h3>${ui('Tildel vagter')}</h3>
   ${!state.profile?`<p>${ui('Aktivér brugerprofiler for at tildele og bytte vagter.')}</p>`:
    assignments?`<form id="deskScheduleAssignments" data-desk-form="assign_many" data-revision="${esc(plan.revision||'')}">${this.table(plan,true)}</form>`:this.table(plan)}
   </div>`;
 },
 assignmentChanges(form=el('deskScheduleAssignments')){
  if(!form)return {};
  return Object.fromEntries([...form.querySelectorAll('select[data-assigned-to]')]
   .filter(field=>field.value!==field.dataset.assignedTo).map(field=>[field.name,field.value]));
 },
 async refresh(){
  state.desk_schedule=await(await api('/api/desk-schedule')).json();
 },
 async write(action,fields){
  const view=page,setup=el('deskScheduleSetup'),detail=el('desk-cover-detail');
  if(action!=='assign_many'&&setup&&Object.keys(this.assignmentChanges()).length)
   throw Error(I18n.text('Gem vagterne, før du ændrer mødeplanen.'));
  const revision=action==='assign_many'?el('deskScheduleAssignments')?.dataset.revision:
   view==='Forside'?(state.desk_cover?.revision??state.desk_schedule?.revision):state.desk_schedule?.revision;
  await confirmedWrite('/api/desk-schedule',{...fields,action,revision},async response=>{
   const {cover,...plan}=await response.json();
   state.desk_schedule=Object.keys(plan).length?plan:null;
   this.updateCover(cover);
   if(detail&&el('desk-cover-detail')===detail)closeDialog();
   if(page==='Vagtplan'){
    render();
    if(setup&&el('deskScheduleSetup')===setup){
     const open=[...setup.querySelectorAll('details')].map(section=>section.open);
     setup.outerHTML=this.setup();
     el('deskScheduleSetup')?.querySelectorAll('details').forEach((section,i)=>section.open=open[i]);
     FormDrafts.capture();
     el('deskScheduleSetup')?.querySelector('h2')?.focus();
    }
   }
   else if(page==='Forside'&&state.desk_schedule?.enabled){render();}
   else if(page==='Indstillinger'&&action==='toggle'){
    el('nav').innerHTML=Navigation.html();
    const setting=el('deskScheduleToggle');
    if(setting?.elements.enabled.checked===fields.enabled)SettingsViewDrafts.baselines.set(setting,SettingsViewDrafts.signature(setting));
   }
   return true;
  });
 }
};

document.addEventListener('submit',async event=>{
 const form=event.target,action=form.dataset?.deskForm;
 if(!action)return;
 event.preventDefault();
 if(form.dataset.busy)return;
 form.dataset.busy='yes';
 const data=new FormData(form),fields=Object.fromEntries(data);
 if(action==='toggle')fields.enabled=data.has('enabled');
 if(action==='weekdays')fields.days=data.getAll('days').map(Number);
 if(action==='assign_many')fields.assignments=DeskScheduleUI.assignmentChanges(form);
 if(action==='assign_many'&&!Object.keys(fields.assignments).length){delete form.dataset.busy;return;}
 const button=event.submitter||form.querySelector('button');
 const fieldsToLock=action==='assign_many'?[...form.querySelectorAll('select')]:[];
 for(const field of fieldsToLock)field.disabled=true;
 if(button)button.disabled=true;
 try{await DeskScheduleUI.write(action,fields);}
 catch(error){toast(error);}
 finally{delete form.dataset.busy;for(const field of fieldsToLock)field.disabled=false;if(button)button.disabled=false;}
});

document.addEventListener('change',event=>{
 const form=event.target.form;
 if(form?.id!=='deskScheduleAssignments')return;
 const save=el('deskScheduleSetup')?.querySelector('[form="deskScheduleAssignments"]');
 if(save)save.disabled=!Object.keys(DeskScheduleUI.assignmentChanges(form)).length;
});

document.addEventListener('click',async event=>{
 const button=event.target.closest('[data-desk-action]');
 if(!button||button.disabled)return;
 const {deskAction:action,key,original,moved,date}=button.dataset;
 event.preventDefault();
 if(action==='settings'){openDialog(DeskScheduleUI.setup(),I18n.language());return;}
 if(action==='details'){DeskScheduleUI.showDetails(key);return;}
 if(action==='accept'&&!window.confirm(I18n.format('Vil du overtage vagten den {date}?',{date:fmt(date)})))return;
 button.disabled=true;
 try{
  if(action==='refresh'){await DeskScheduleUI.refresh();render();}
  else await DeskScheduleUI.write(action,{key,original,moved});
 }catch(error){toast(error);}
 finally{button.disabled=false;}
});
