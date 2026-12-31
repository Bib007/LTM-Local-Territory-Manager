'use strict';
// Overdue loans stay on the local device. Generating a reminder never changes a loan.
const OverdueLoans={
 tab:'all',
 sort:'publisher',
 defaultTemplate(){
  return I18n.language()==='en'
   ?'Hi {fornavn}\n\nI hope you are well. I am writing about these territory cards that you have had for a while:\n{kort}\n\nCould you please return them when you have an opportunity? If you have completed them and would like to keep them for another round, please let me know so we can record the completion and the new assignment.\n\nThank you very much for your help!\n\nKind regards, {initialer}'
   :'Hej {fornavn}\n\nJeg håber, du har det godt. Jeg skriver lige om de distriktskort, du har haft udleveret i noget tid:\n{kort}\n\nVil du være sød at aflevere dem, når du har mulighed for det? Hvis de er gennemgået, og du gerne vil beholde dem til en ny omgang, må du også meget gerne sige til, så vi kan registrere gennemgangen og den nye udlevering.\n\nPå forhånd mange tak for hjælpen!\n\nKh {initialer}';
 },
 allowed(){return !!state&&(!state.profile||typeof ProfilesUI==='undefined'||ProfilesUI.has('publishers.view','loans.view'));},
 items(){
  if(!this.allowed())return [];
  const cards=new Map((state.cards||[]).map(c=>[c.id,c]));
  return (state.loans||[]).filter(l=>!l.returned&&l.cycle_start&&cards.has(l.card_id)&&fourMonths(l.cycle_start)<state.today)
   .map(loan=>({loan,card:cards.get(loan.card_id),name:publisherName(loan.publisher_id)}));
 },
 upcomingItems(){
  if(!this.allowed())return [];
  const cards=new Map((state.cards||[]).filter(c=>!c.archived).map(c=>[c.id,c]));
  return (state.loans||[]).filter(l=>!l.returned&&l.cycle_start&&l.cycle_start<=state.today&&cards.has(l.card_id))
   .map(loan=>({loan,card:cards.get(loan.card_id),due:fourMonths(loan.cycle_start)}))
   .filter(r=>/^\d{4}-\d{2}-\d{2}$/.test(r.due)&&r.due>=state.today)
   .sort((a,b)=>cmp(a.due,b.due)||cmp(a.loan.cycle_start,b.loan.cycle_start)||cmp(a.card.number,b.card.number)||cmp(a.loan.id,b.loan.id))
   .slice(0,25).map(row=>({...row,name:publisherName(row.loan.publisher_id)}));
 },
 openUpcoming(){
  if(!this.allowed())return;
  const rows=this.upcomingItems(),canOpenCard=!state.profile||(typeof ProfilesUI!=='undefined'&&ProfilesUI.has('cards.view'));
  const detail=({card})=>canOpenCard?'<button type="button" class="link" data-action="detail" data-id="'+esc(card.id)+'">'+ui('Kort')+' '+esc(card.number)+'</button>':esc(card.number);
  const table=rows.length?'<div class="tablewrap"><table><thead><tr>'+['Kort','Forkynder','Hvor længe','Opfølgning fra'].map(key=>'<th scope="col">'+ui(key)+'</th>').join('')+'</tr></thead><tbody>'+rows.map(r=>'<tr><td>'+detail(r)+'</td><td>'+esc(r.name)+'</td><td>'+esc(this.loanAge(r.loan))+'</td><td>'+esc(fmt(r.due))+'</td></tr>').join('')+'</tbody></table></div>':'<p class="hint">'+ui('Ingen aktive udlån før opfølgningsgrænsen.')+'</p>';
  openDialog('<h2 data-upcoming-loans>'+ui('Næste kort til opfølgning')+'</h2><p class="hint">'+ui('Op til 25 aktive udlån, der endnu ikke er for gamle. Nærmeste opfølgningsdato står først.')+'</p>'+table+'<div class="actions"><button type="button" data-action="close">'+ui('Luk')+'</button></div>',I18n.language());
 },
 count(){return this.items().length;},
 badge(){const n=this.count();return n?'<span class="navFollowupCount navOverdueCount" '+I18n.attribute('aria','{count} distrikter udleveret for længe',{count:n})+'>'+n+'</span>':'';},
 groups(rows){
  const groups=new Map();
  for(const row of rows){const id=row.loan.publisher_id;if(!groups.has(id))groups.set(id,{id,name:row.name,rows:[]});groups.get(id).rows.push(row);}
  return [...groups.values()].sort((a,b)=>cmp(a.name,b.name)||cmp(a.id,b.id));
 },
 loanAge(loan){
  const parts=elapsedParts(loan.assigned||loan.cycle_start);
  if(!parts)return I18n.text('Ingen dato registreret');
  return I18n.format('{months} måned'+(parts.months===1?'':'er')+' og {days} dag'+(parts.days===1?'':'e')+' siden',parts);
 },
 reminderPending:new Set(),
 canCountReminders(){return this.allowed()&&!state.profile?.desk_only&&(!state.profile||(typeof ProfilesUI!=='undefined'&&ProfilesUI.canAction('loan.reminder.add')));},
 reminderCount(loan){return Number.isSafeInteger(loan.reminder_count)&&loan.reminder_count>=0?loan.reminder_count:0;},
 async addReminder(id,cycle,publisher,button){
  if(!this.canCountReminders()||this.reminderPending.has(id)||!this.items().some(r=>r.loan.id===id&&r.loan.cycle_start===cycle&&r.loan.publisher_id===publisher))return;
  this.reminderPending.add(id);button.disabled=true;
  try{await mutate('loan.reminder.add',{id,cycle_start:cycle,publisher_id:publisher},{close:false});}
  catch(_){/* mutate presents its own error and does not retry automatically */}
  finally{this.reminderPending.delete(id);button.disabled=false;if(typeof document.querySelectorAll==='function')for(const node of document.querySelectorAll('[data-overdue="reminder-add"]'))if(node.dataset.id===id)node.disabled=false;}
 },
 cardDetails(card){
  const area=card.area_id?areaName(card.area_id):'';
  const lines=frontRows(card,(card.form_language||I18n.language())==='en').map(row=>row.label);
  return {name:card.name||'',area,lines};
 },
 cardDetailsMarkup(card){
  const {name,area,lines}=this.cardDetails(card);
  return '<div class="overdueCardDetails" style="white-space:normal;overflow-wrap:anywhere;line-height:1.45;min-width:0">'+(name?'<div style="font-weight:600">'+esc(name)+'</div>':'')+(area?'<small style="display:block">'+esc(area)+'</small>':'')+lines.map(line=>'<small style="display:block">'+esc(line)+'</small>').join('')+'</div>';
 },
 row(row,showPublisher=false){
  const {loan,card:c}=row;
  return '<tr>'+(showPublisher?'<td>'+esc(row.name)+'</td>':'')+'<td><button class="link" data-action="detail" data-id="'+esc(c.id)+'">'+ui('Kort')+' '+esc(c.number)+'</button>'+this.cardDetailsMarkup(c)+'</td><td>'+fmt(loan.assigned)+'</td><td>'+this.loanAge(loan)+'</td><td><span class="overdueReminderCount"><span class="overdueReminderBadge">'+this.reminderCount(loan)+'</span> '+(this.canCountReminders()?'<button type="button" data-overdue="reminder-add" data-id="'+esc(loan.id)+'" data-cycle="'+esc(loan.cycle_start)+'" data-publisher="'+esc(loan.publisher_id)+'" '+I18n.attribute('aria','Registrér en sendt påmindelse')+' '+(this.reminderPending.has(loan.id)?'disabled':'')+'>+1</button>':'')+'</span></td><td><div class="actions"><button type="button" data-overdue="message-one" data-id="'+esc(loan.publisher_id)+'" data-loan="'+esc(loan.id)+'">'+ui('Besked om dette kort')+'</button>'+(showPublisher?'<button type="button" data-overdue="message" data-id="'+esc(loan.publisher_id)+'">'+ui('Besked om alle for gamle kort')+'</button>':'')+'</div></td></tr>';
 },
 filteredRows(){
  const search=query.toLocaleLowerCase('da-DK').trim();
  return this.items().filter(r=>{const details=this.cardDetails(r.card);return [r.name,r.card.number,r.card.internal_number,details.name,details.area,...details.lines,...(r.card.addresses||[]).flatMap(a=>[a.road,a.numbers]),...(r.card.geo_addresses||[]).map(a=>a.label||[a.road,a.number].join(' '))].join(' ').toLocaleLowerCase('da-DK').includes(search);});
 },
 printRows(sort){
  const byDate=(a,b)=>cmp(a.loan.assigned||a.loan.cycle_start,b.loan.assigned||b.loan.cycle_start)||cmp(a.card.number,b.card.number)||cmp(a.loan.id,b.loan.id);
  return this.filteredRows().sort((a,b)=>sort==='oldest'?byDate(a,b):cmp(a.name,b.name)||cmp(a.loan.publisher_id,b.loan.publisher_id)||byDate(a,b));
 },
 printOptions(){
  if(!this.allowed()||!this.filteredRows().length)return;
  openDialog('<h2>'+ui('Print liste')+'</h2><p class="hint">'+ui('Distrikter udleveret for længe')+'</p><label for="overduePrintSort">'+ui('Sortér efter')+'</label><select id="overduePrintSort"><option value="oldest" '+(this.sort==='oldest'?'selected':'')+'>'+ui('Ældste udlevering først')+'</option><option value="publisher" '+(this.sort==='oldest'?'':'selected')+'>'+ui('Forkynder (alfabetisk)')+'</option></select><div class="actions"><button class="primary" data-overdue="print-confirm">'+ui('Fremvis og print')+'</button><button data-action="close">'+ui('Luk')+'</button></div>',I18n.language());
 },
 printDocument(sort){
  const rows=this.printRows(sort),t=key=>esc(I18n.text(key));
  const title=t('Distrikter udleveret for længe'),byPublisher=sort!=='oldest';
  const printCardDetails=card=>{const d=this.cardDetails(card);return d.name||d.area||d.lines.length?this.cardDetailsMarkup(card):'';};
  const table=(items,withPublisher)=>'<table class="'+(withPublisher?'overduePrintByDate':'overduePrintByPublisher')+'"><thead><tr>'+[...(withPublisher?['Forkynder']:[]),'Kort','Udleveret','Hvor længe'].map(key=>'<th scope="col">'+t(key)+'</th>').join('')+'</tr></thead><tbody>'+items.map(r=>'<tr>'+(withPublisher?'<td>'+esc(r.name)+'</td>':'')+'<td>'+esc(r.card.number)+printCardDetails(r.card)+'</td><td>'+esc(fmt(r.loan.assigned))+'</td><td>'+esc(this.loanAge(r.loan))+'</td></tr>').join('')+'</tbody></table>';
  const content=byPublisher?this.groups(rows).map(g=>'<section class="printPublisherGroup"><div class="printPublisherHeading"><h2>'+esc(g.name)+'</h2><span>'+esc(I18n.format('{count} kort',{count:g.rows.length}))+'</span></div>'+table(g.rows,false)+'</section>').join(''):table(rows,true);
  return '<!doctype html><html lang="'+esc(I18n.language())+'"><head><meta charset="utf-8"><title>'+title+'</title><style>body{margin:0;background:#eee;color:#182b38;font:12px Arial,sans-serif}.bar{position:sticky;top:0;background:white;padding:15px}.bar button{padding:10px 18px;font:inherit}.page{max-width:180mm;margin:20px auto;background:white;padding:12mm;box-sizing:border-box}h1{font-size:20px;margin:0 0 3mm}p{margin:0 0 4mm}table{width:100%;border-collapse:collapse}th,td{text-align:left;vertical-align:top;border-bottom:1px solid #ccd8df;padding:2.5mm 2mm;overflow-wrap:anywhere}th{background:#edf3f6}.printPublisherGroup{border:1px solid #9aabb5;border-radius:4px;margin:0 0 5mm;break-inside:avoid-page}.printPublisherHeading{display:flex;justify-content:space-between;align-items:baseline;gap:3mm;padding:2.5mm 3mm;border-bottom:1px solid #9aabb5;background:#edf3f6;break-after:avoid-page}.printPublisherHeading h2{font-size:14px;margin:0;overflow-wrap:anywhere}.printPublisherHeading span{white-space:nowrap}.overduePrintByDate,.overduePrintByPublisher{table-layout:fixed}.overduePrintByPublisher th:first-child{width:53%}.overduePrintByDate th:first-child{width:20%}.overduePrintByDate th:nth-child(2){width:43%}.overdueCardDetails small{font-size:11px;line-height:1.35}.printPublisherGroup tbody tr:last-child td{border-bottom:0}.printPublisherGroup thead{break-after:avoid-page}@page{size:A4 portrait;margin:15mm}@media print{body{background:white;color:black}.bar{display:none}.page{max-width:none;margin:0;padding:0}thead{display:table-header-group}tr{break-inside:avoid}}</style></head><body><div class="bar"><button id="printOverdueList" type="button">'+t('Udskriv / gem PDF')+'</button></div><main class="page"><h1>'+title+'</h1><p>'+esc(I18n.format('{count} distrikter udleveret for længe',{count:rows.length}))+' · '+esc(fmt(state.today))+' · '+t(sort==='oldest'?'Ældste udlevering først':'Forkynder (alfabetisk)')+'</p>'+content+'</main></body></html>';
 },
 print(){
  if(!this.allowed()||!this.filteredRows().length)return;
  const sort=el('overduePrintSort')?.value==='oldest'?'oldest':'publisher';
  const markup=this.printDocument(sort);
  closeDialog();
  let win;
  try{
   win=PrintPreview.open();
   if(!win)throw Error(I18n.text('Tillad et nyt vindue til print.'));
   win.document.open();win.document.write(markup);win.document.close();
   win.document.getElementById('printOverdueList').addEventListener('click',()=>win.print());
  }catch(error){win?.close();toast(error.message);}
 },
 render(){
  if(!this.allowed())return '<section class="panel"><p class="hint">'+ui('Du har ikke adgang til udleveringsoplysninger.')+'</p></section>';
  const rows=this.filteredRows();
  const table=(items,withPublisher)=>{
   const headings=(withPublisher?'<thead><tr><th>'+ui('Forkynder')+'</th>':'<thead><tr>')+'<th>'+ui('Kort')+'</th><th>'+ui('Udleveret')+'</th><th>'+ui('Hvor længe')+'</th><th>'+ui('Sendte påmindelser')+'</th>';
   return '<div class="tablewrap"><table>'+headings+'<th>'+ui('Handling')+'</th>'+'</tr></thead><tbody>'+items.map(r=>this.row(r,withPublisher)).join('')+'</tbody></table></div>';
  };
  const ordered=rows.slice().sort((a,b)=>cmp(a.loan.assigned||a.loan.cycle_start,b.loan.assigned||b.loan.cycle_start)||cmp(a.card.number,b.card.number));
  const groups=this.groups(rows),sorted=this.sort==='oldest';
  return '<section class="panel overdueLoans"><div class="between"><div><h2>'+ui('Distrikter udleveret for længe')+'</h2><p class="hint">'+ui('Opfølgning efter fire kalendermåneder uden registreret gennemgang. Ingen ændringer sker automatisk.')+'</p></div><div style="display:flex;align-items:flex-end;flex-direction:column;gap:8px"><div class="overdueHeaderButtons"><button type="button" class="primary" style="min-height:44px;padding:12px 24px;font-size:1.05rem" data-overdue="print-options" '+(rows.length?'':'disabled')+'>'+ui('Print liste')+'</button><button type="button" class="primary" style="min-height:44px;padding:12px 24px;font-size:1.05rem" data-overdue="upcoming">'+ui('Næste kort til opfølgning')+'</button></div><strong class="publisherGroupCount">'+ui('{count} distrikter udleveret for længe',{count:rows.length})+'</strong></div></div>'
   +(this.canEditTemplates()?'<div class="actions"><button type="button" data-overdue="edit-templates"><span aria-hidden="true">✎</span> '+ui('Redigér beskedskabeloner')+'</button></div>':'')
   +'<div class="toolbar"><label for="search">'+ui('Søg forkynder, kort, område eller vej')+'</label><input id="search" aria-label="'+esc(I18n.text('Søg forkynder, kort, område eller vej'))+'" '+I18n.attribute('placeholder','Søg forkynder, kort, område eller vej')+' value="'+esc(query)+'">'
   +'<label for="overdueSort">'+ui('Vis efter')+'</label><select id="overdueSort" data-overdue="sort"><option value="publisher" '+(sorted?'':'selected')+'>'+ui('Forkynder')+'</option><option value="oldest" '+(sorted?'selected':'')+'>'+ui('Ældste udlevering først')+'</option></select></div>'
   +(sorted?(ordered.length?table(ordered,true):'<p class="hint">'+ui('Ingen distrikter udleveret for længe.')+'</p>')
    :(groups.length?'<div class="publisherGroups">'+groups.map(g=>'<section class="publisherGroup"><div class="publisherGroupHeading"><h3>'+esc(g.name)+'</h3><span>'+ui('{count} kort',{count:g.rows.length})+'</span><button data-overdue="message" data-id="'+esc(g.id)+'">'+ui('Besked om alle for gamle kort')+'</button></div>'+table(g.rows.slice().sort((a,b)=>cmp(a.loan.assigned,b.loan.assigned)),false)+'</section>').join('')+'</div>':'<p class="hint">'+ui('Ingen distrikter udleveret for længe.')+'</p>'))
   +'<p class="hint">'+ui('Tryk +1, når en påmindelse er sendt. Tælleren nulstilles ved en ny gennemgang.')+'</p>'
   +'<p class="hint">'+ui('Beskeden oprettes lokalt og sendes ikke automatisk. Kontrollér oplysningerne, før du sender en SMS.')+'</p></section>';
 },
 canEditTemplates(){return !state.profile||(typeof ProfilesUI!=='undefined'&&ProfilesUI.has('settings.manage'));},
 defaultRowTemplate(){return '• '+I18n.text('Kort')+' {kortnummer} – {tid_siden_udlevering} ('+I18n.text('udleveret')+' {udleveringsdato})';},
 templates(){
  return [{name:I18n.text('Standard'),body:state.settings?.overdue_message_template||this.defaultTemplate(),row:state.settings?.overdue_message_row_template||this.defaultRowTemplate()},...(Array.isArray(state.settings?.overdue_message_templates)?state.settings.overdue_message_templates:[])];
 },
 replaceVariables(template,values){return template.replace(/\{([^{}]+)\}/g,(match,key)=>Object.prototype.hasOwnProperty.call(values,key)?String(values[key]??''):match);},
 variableButtons(kind){
  const values=kind==='body'?[['fornavn','Fornavn'],['navn','Navn'],['kort','Alle kort'],['brugernavn','Brugernavn'],['initialer','Initialer']]:[['kortnummer','Kortnummer'],['kortnavn','Kortnavn'],['område','Område'],['vejlinjer','Vejlinjer'],['tid_siden_udlevering','Hvor længe'],['udleveringsdato','Udleveret']];
  return '<div class="actions" style="flex-wrap:wrap">'+values.map(([key,label])=>'<button type="button" data-overdue="insert-variable" data-variable="'+esc(key)+'" data-field="'+kind+'">'+ui(label)+'</button>').join('')+'</div>';
 },
 templateFields(template,isDefault=false){
  return '<fieldset data-overdue-template class="settingsSection" style="margin-bottom:14px"><legend>'+ui(isDefault?'Standard':'Ekstra skabelon')+'</legend>'+(isDefault?'':'<label>'+ui('Skabelonnavn')+'<input name="template_name" maxlength="80" required value="'+esc(template.name)+'"></label>')+'<label>'+ui('Beskedskabelon')+'<textarea name="body" rows="9" maxlength="3000" required>'+esc(template.body)+'</textarea></label>'+this.variableButtons('body')+'<label>'+ui('Skabelon for hvert kort')+'<textarea name="row" rows="4" maxlength="1000" required>'+esc(template.row)+'</textarea></label>'+this.variableButtons('row')+(isDefault?'':'<button type="button" data-overdue="remove-template">'+ui('Fjern skabelon')+'</button>')+'</fieldset>';
 },
 editTemplates(){
  if(!this.canEditTemplates())return;
  openDialog('<h2>'+ui('Redigér beskedskabeloner')+'</h2><p class="hint">'+ui('Indsæt felter med knapperne. {kort} gentager kortskabelonen for hvert for gammelt kort.')+'</p><form id="overdueTemplatesForm" data-id="config"><div id="overdueTemplateFields">'+this.templates().map((t,i)=>this.templateFields(t,i===0)).join('')+'</div><button type="button" data-overdue="add-template">'+ui('Tilføj skabelon')+'</button>'+formEnd('Gem')+'</form>',I18n.language());
 },
 insertVariable(button){
  const field=button.closest('[data-overdue-template]')?.querySelector('textarea[name="'+button.dataset.field+'"]');
  if(!field)return;
  const token='{'+button.dataset.variable+'}',start=field.selectionStart??field.value.length,end=field.selectionEnd??start;
  if(field.value.length-(end-start)+token.length>field.maxLength)return;
  field.setRangeText(token,start,end,'end');field.focus();field.dispatchEvent(new Event('input',{bubbles:true}));
 },
 async saveTemplates(form){
  if(!this.canEditTemplates())return;
  const rows=[...form.querySelectorAll('[data-overdue-template]')].map(f=>({name:f.querySelector('[name=template_name]')?.value.trim()||'',body:f.querySelector('[name=body]').value,row:f.querySelector('[name=row]').value}));
  if(!rows.length)return;
  await mutate('settings.save',{overdue_message_template:rows[0].body,overdue_message_row_template:rows[0].row,overdue_message_templates:rows.slice(1)});
 },
 message(id,index=0,loanId=''){
  const person=state.publishers.find(p=>p.id===id),rows=this.items().filter(r=>r.loan.publisher_id===id&&(!loanId||r.loan.id===loanId)).sort((a,b)=>cmp(a.loan.assigned,b.loan.assigned));
  if(!person||!rows.length)return null;
  const first=person.name.trim().split(/\s+/)[0]||person.name,template=this.templates()[index]||this.templates()[0];
  const username=state.profile?.user?.name||'';
  const initials=username.trim().split(/[\s-]+/u).map(part=>Array.from(part).find(char=>/\p{L}/u.test(char))||'').join('').toLocaleUpperCase(I18n.language()==='en'?'en-GB':'da-DK');
  const list=rows.map(r=>{const details=this.cardDetails(r.card);return this.replaceVariables(template.row,{kortnummer:r.card.number,kortnavn:details.name,område:details.area,vejlinjer:details.lines.join(', '),tid_siden_udlevering:this.loanAge(r.loan),udleveringsdato:fmt(r.loan.assigned)});}).join('\n');
  return this.replaceVariables(template.body,{fornavn:first,navn:person.name,kort:list,brugernavn:username,initialer:initials});
 },
 canAddPhone(){return this.allowed()&&!state.profile?.desk_only&&(!state.profile||(typeof ProfilesUI!=='undefined'&&ProfilesUI.canAction('publisher.phone.add')));},
 phoneIcon(){return '<svg aria-hidden="true" focusable="false" width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="M20.5 11.5a8.5 8.5 0 0 1-12.6 7.4L3 20l1.2-4.7A8.5 8.5 0 1 1 20.5 11.5Z"/><path d="m8 7 2 3-1.1 1.1a7 7 0 0 0 4 4L14 14l3 2c-.2 1.5-1.4 2-2.7 1.6A12 12 0 0 1 6.4 9.7C6 8.4 6.5 7.2 8 7Z"/></svg>';},
 phoneActions(person,loanId=''){
  const id=esc(person.id),loan=esc(loanId),icon=this.phoneIcon();
  if(this.whatsappURL(person.contact_phone,''))return '<p class="hint">'+ui('WhatsApp er en ekstern tjeneste. Telefonnummer og besked overføres først, når du vælger at åbne WhatsApp.')+'</p><button class="overdueWhatsAppButton" type="button" data-overdue="whatsapp" data-id="'+id+'" data-phone="'+esc(person.contact_phone)+'" data-loan="'+loan+'">'+icon+ui('Åbn WhatsApp')+' · '+esc(person.contact_phone)+'</button>';
  if(!this.canAddPhone())return '';
  return '<button class="overdueWhatsAppButton" type="button" data-overdue="phone-reveal" aria-controls="overduePhoneFields" aria-expanded="false">'+icon+ui('Tilføj telefonnummer')+'</button><div id="overduePhoneFields" hidden><label for="overduePhoneInput">'+ui('Telefonnummer (valgfrit)')+'</label><input id="overduePhoneInput" type="tel" inputmode="tel" autocomplete="tel" maxlength="32" placeholder="+45 …"><p class="hint">'+ui('Brug landekode, fx +45. Telefonnummeret gemmes lokalt.')+'</p><div class="actions"><button type="button" class="overdueWhatsAppButton" data-overdue="phone-save" data-id="'+id+'" data-loan="'+loan+'">'+ui('Gem telefonnummer')+'</button><button type="button" data-overdue="phone-cancel">'+ui('Annuller')+'</button></div><p id="overduePhoneError" role="alert" class="hint"></p></div>';
 },
 revealPhone(button){
  if(!this.canAddPhone())return;
  const fields=el('overduePhoneFields');if(!fields)return;
  fields.hidden=false;button.hidden=true;button.setAttribute('aria-expanded','true');el('overduePhoneInput')?.focus();
 },
 cancelPhone(button){
  const host=el('overduePhoneActions'),fields=el('overduePhoneFields');if(!host||!fields)return;
  fields.hidden=true;const reveal=host.querySelector('[data-overdue="phone-reveal"]');if(reveal){reveal.hidden=false;reveal.setAttribute('aria-expanded','false');reveal.focus();}
 },
 async savePhone(id,loanId,button){
  const host=el('overduePhoneActions'),field=el('overduePhoneInput'),error=el('overduePhoneError'),generation=openDialog.generation;
  if(!host||!field||!error||!this.canAddPhone()||button.disabled||!this.items().some(r=>r.loan.publisher_id===id&&(!loanId||r.loan.id===loanId)))return;
  const person=state.publishers.find(p=>p.id===id);if(!person)return;
  const phone=field.value.replace(/[\s()\-]/g,'');
  if(!this.whatsappURL(phone,'')){error.textContent=I18n.text('Angiv et gyldigt telefonnummer med landekode.');field.focus();return;}
  if(person.contact_phone){error.textContent=I18n.text('Telefonnummeret er allerede gemt. Åbn beskeden igen.');return;}
  button.disabled=true;field.disabled=true;error.textContent='';
  try{
   await mutate('publisher.phone.add',{id,contact_phone:phone},{close:false});
   if(generation!==openDialog.generation||host!==el('overduePhoneActions')||!el('dialog').open||!this.allowed())return;
   const updated=state.publishers.find(p=>p.id===id);
   if(updated&&this.whatsappURL(updated.contact_phone,'')){host.innerHTML=this.phoneActions(updated,loanId);host.querySelector('[data-overdue="whatsapp"]')?.focus();}
  }catch(_){if(generation===openDialog.generation&&host===el('overduePhoneActions'))error.textContent=I18n.text('Telefonnummeret kunne ikke gemmes. Kontrollér oplysningerne og prøv igen.');}
  finally{button.disabled=false;field.disabled=false;}
 },
 showMessage(id,loanId=''){
  if(!this.allowed())return;
  const message=this.message(id,0,loanId);if(message===null)return;
  const p=state.publishers.find(person=>person.id===id);
  const templates=this.templates();
  const chooser=templates.length>1?'<label for="overdueMessageTemplate">'+ui('Beskedskabelon')+'</label><select id="overdueMessageTemplate">'+templates.map((t,i)=>'<option value="'+i+'">'+esc(t.name)+'</option>').join('')+'</select><button type="button" data-overdue="use-template" data-id="'+esc(id)+'" data-loan="'+esc(loanId)+'">'+ui('Brug skabelon')+'</button>':'';
  const whatsapp='<div id="overduePhoneActions">'+this.phoneActions(p,loanId)+'</div>';
  const scope=loanId?I18n.text('Besked om dette kort')+' · '+this.items().find(r=>r.loan.id===loanId)?.card.number:I18n.text('Besked om alle for gamle kort');
  openDialog('<h2>'+ui('Besked til')+' '+esc(p.name)+'</h2><p class="hint">'+esc(scope)+'</p>'+chooser+'<p class="hint">'+ui('Du kan rette beskeden her, skrive dine initialer efter Kh og kopiere den til en SMS.')+'</p><label for="overdueMessage">'+ui('SMS-besked')+'</label><textarea id="overdueMessage" rows="13" spellcheck="true">'+esc(message)+'</textarea>'+whatsapp+'<div class="actions"><button class="primary" data-overdue="copy">'+ui('Kopiér besked')+'</button><button data-action="close">'+ui('Luk')+'</button></div>',I18n.language());
 },
 whatsappURL(phone,message){
  if(typeof phone!=='string'||!/^\+[1-9]\d{6,14}$/.test(phone))return null;
  return 'https://wa.me/'+phone.slice(1)+'?text='+encodeURIComponent(message);
 },
 openWhatsApp(id,expectedPhone,loanId=''){
  if(!this.allowed())return;
  const person=state.publishers.find(p=>p.id===id),field=el('overdueMessage');
  if(!person||!field||person.contact_phone!==expectedPhone||!this.items().some(r=>r.loan.publisher_id===id&&(!loanId||r.loan.id===loanId)))return;
  const url=this.whatsappURL(person.contact_phone,field.value);
  if(url)window.open(url,'_blank','noopener,noreferrer');
 },
 async copy(){
  if(!this.allowed())return;
  const field=el('overdueMessage');if(!field)return;
  const value=field.value;
  try{
   if(navigator.clipboard?.writeText){await navigator.clipboard.writeText(value);}
   else{field.focus();field.select();if(!document.execCommand('copy'))throw Error('Clipboard unavailable');}
   toast(I18n.text('Beskeden er kopieret'));
  }catch(_){field.focus();field.select();toast(I18n.text('Markér og kopiér teksten manuelt.'));}
 }
};
document.addEventListener('click',e=>{
 const target=e.target.closest('[data-overdue]');if(!target||target.dataset.overdue==='sort')return;
 e.preventDefault();
 switch(target.dataset.overdue){
  case 'tab':OverdueLoans.tab=target.dataset.tab;query='';render();break;
  case 'message':OverdueLoans.showMessage(target.dataset.id);break;
  case 'message-one':OverdueLoans.showMessage(target.dataset.id,target.dataset.loan);break;
  case 'reminder-add':OverdueLoans.addReminder(target.dataset.id,target.dataset.cycle,target.dataset.publisher,target);break;
  case 'copy':OverdueLoans.copy();break;
  case 'edit-templates':OverdueLoans.editTemplates();break;
  case 'insert-variable':OverdueLoans.insertVariable(target);break;
  case 'add-template':{
   if(!OverdueLoans.canEditTemplates())break;
   const box=el('overdueTemplateFields');if(box&&box.children.length<10)box.insertAdjacentHTML('beforeend',OverdueLoans.templateFields({name:'',body:OverdueLoans.defaultTemplate(),row:OverdueLoans.defaultRowTemplate()}));break;
  }
  case 'remove-template':if(OverdueLoans.canEditTemplates())target.closest('[data-overdue-template]')?.remove();break;
  case 'use-template':{
   const message=OverdueLoans.allowed()?OverdueLoans.message(target.dataset.id,Number(el('overdueMessageTemplate')?.value||0),target.dataset.loan||''):null;
   if(message!==null&&el('overdueMessage'))el('overdueMessage').value=message;break;
  }
  case 'phone-reveal':OverdueLoans.revealPhone(target);break;
  case 'phone-cancel':OverdueLoans.cancelPhone(target);break;
  case 'phone-save':OverdueLoans.savePhone(target.dataset.id,target.dataset.loan||'',target);break;
  case 'whatsapp':OverdueLoans.openWhatsApp(target.dataset.id,target.dataset.phone,target.dataset.loan||'');break;
  case 'upcoming':OverdueLoans.openUpcoming();break;
  case 'print-options':OverdueLoans.printOptions();break;
  case 'print-confirm':OverdueLoans.print();break;
 }
});
document.addEventListener('change',e=>{if(e.target.dataset?.overdue==='sort'){OverdueLoans.sort=e.target.value==='oldest'?'oldest':'publisher';render();}});
