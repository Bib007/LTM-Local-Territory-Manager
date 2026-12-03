'use strict';

const DeskScheduleUI={
 settings(){
  const plan=state.desk_schedule;
  if(!plan?.can_configure)return '';
  return `<form id="deskScheduleToggle" data-desk-form="toggle" class="settingsSection">
   <label class="check"><input type="checkbox" name="enabled" ${plan.enabled?'checked':''}> ${ui('Vis vagtplan for distriktsbordet')}</label>
   <button>${ui('Gem')}</button></form>`;
 },
 page(){
  const plan=state.desk_schedule;
  if(!plan?.enabled)return '';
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
  return `${regular}${exceptions}<section class="panel">
   <div class="between"><p class="hint">${ui('Foreslåede datoer vises for de næste 12 uger.')}</p><button data-desk-action="refresh">${ui('Opdater')}</button></div>
   ${plan.can_edit&&!state.profile?`<p>${ui('Aktivér brugerprofiler for at tildele og bytte vagter.')}</p>`:''}
   ${plan.rows.map(row=>`<article class="taskRow"><div><strong>${fmt(row.date)}</strong><p>${row.name?esc(row.name):ui('Ingen ansvarlig valgt')}${row.requested?' · '+ui('Afløser søges'):''}</p></div><div class="actions">
   ${plan.can_edit&&plan.people.length?`<form class="deskScheduleAssignment" data-desk-form="assign" data-key="${esc(row.key)}"><label>${ui('Ansvarshavende')}<select name="assignee"><option value="" data-ui="Ingen ansvarlig valgt">${esc(I18n.text('Ingen ansvarlig valgt'))}</option>${plan.people.map(person=>`<option value="${esc(person.id)}" ${person.id===row.assignee?'selected':''}>${esc(person.name)}</option>`).join('')}</select></label><button>${ui('Gem')}</button></form>`:''}
   ${row.can_request&&!row.requested?`<button data-desk-action="request" data-key="${esc(row.key)}">${ui('Bed om afløser')}</button>`:''}
   ${row.can_accept?`<button class="primary" data-desk-action="accept" data-key="${esc(row.key)}" data-date="${esc(row.date)}">${ui('Jeg tager vagten')}</button>`:''}
   </div></article>`).join('')||`<p>${ui('Ingen møder i vagtplanen endnu.')}</p>`}
   </section>`;
 },
 async refresh(){
  state.desk_schedule=await(await api('/api/desk-schedule')).json();
 },
 async write(action,fields){
  await confirmedWrite('/api/desk-schedule',{...fields,action,revision:state.desk_schedule.revision},async response=>{
   state.desk_schedule=await response.json();
   if(page==='Vagtplan')render();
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
 if(action==='assign')fields.key=form.dataset.key;
 const button=form.querySelector('button');
 if(button)button.disabled=true;
 try{await DeskScheduleUI.write(action,fields);}
 catch(error){toast(error);}
 finally{delete form.dataset.busy;if(button)button.disabled=false;}
});

document.addEventListener('click',async event=>{
 const button=event.target.closest('[data-desk-action]');
 if(!button||button.disabled)return;
 const {deskAction:action,key,original,moved,date}=button.dataset;
 if(action==='accept'&&!window.confirm(I18n.format('Vil du overtage vagten den {date}?',{date:fmt(date)})))return;
 button.disabled=true;
 try{
  if(action==='refresh'){await DeskScheduleUI.refresh();render();}
  else await DeskScheduleUI.write(action,{key,original,moved});
 }catch(error){toast(error);}
 finally{button.disabled=false;}
});
