// Explicit synthetic composition only. No local persistence or automatic retries.
const copy={
  da:{addressTitle:'Indberet IB-adresse',address:'Søg på kortets adresser',report:'Indberet valgt adresse',
    noMatch:'Ingen entydig adresse fundet.',choose:'Vælg en adresse fra listen.',
    title:'Indberet IB-note',note:'Note til administrator',date:'Dato',submit:'Send til godkendelse',
    refresh:'Opdatér sagsstatus',sending:'Sender…',checking:'Henter status…',received:'Modtaget i Portal.',
    pending_admin:'Afventer administrator.',pending_desktop:'Afventer Desktop.',approved:'Godkendt.',
    rejected:'Afvist.',conflict:'Kræver afklaring.',new_in_desktop:'Oprettet i Desktop.',
    unknown:'Afsendelsen kunne ikke bekræftes. Kontakt administratoren, før du prøver igen.',
    error:'Sagsstatus kunne ikke hentes.',invalid:'Angiv en note og en gyldig dato.'},
  en:{addressTitle:'Report an IB address',address:'Search this territory’s addresses',report:'Report selected address',
    noMatch:'No unique address found.',choose:'Select an address from the list.',
    title:'Report an IB note',note:'Note to administrator',date:'Date',submit:'Submit for approval',
    refresh:'Refresh case status',sending:'Sending…',checking:'Loading status…',received:'Received by Portal.',
    pending_admin:'Awaiting administrator.',pending_desktop:'Waiting for Desktop.',approved:'Approved.',
    rejected:'Rejected.',conflict:'Needs review.',new_in_desktop:'Created in Desktop.',
    unknown:'Submission was not confirmed. Contact the administrator before retrying.',
    error:'Case status unavailable.',invalid:'Enter a note and a valid date.'}
};

// Retain no coordinates. Ambiguous address labels cannot identify a safe choice.
export function addressChoices(rows) {
  if(!Array.isArray(rows)||rows.length>10000) return [];
  const ids=new Set(), choices=new Map();
  for(const row of rows) {
    if(!row||typeof row.label!=='string'||!row.label.trim()||Array.from(row.label).length>300||
       typeof row.address_id!=='string'||!/^[a-f0-9]{8}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{12}$/.test(row.address_id)||ids.has(row.address_id)||
       !Number.isSafeInteger(row.address_revision)||row.address_revision<1) return [];
    ids.add(row.address_id);
    const key=row.label.trim().normalize('NFC').toLowerCase().replace(/\s+/gu,' ');
    choices.set(key,choices.has(key)?null:{key,label:row.label,address_id:row.address_id,address_revision:row.address_revision});
  }
  return [...choices.values()].filter(Boolean);
}

export function mountIbNote(root,{send,addressMode=false,fixtureAddress=null,fixtureNote=null}) {
  const doc=root.ownerDocument, make=tag=>doc.createElement(tag);
  const title=make('h3'),form=make('form'),note=make(addressMode?'input':fixtureNote?'select':'textarea'),date=make('input');
  const label=make('label'),caption=make('span'),when=make('label'),day=make('span');
  const submit=make('button'),refresh=make('button'),status=make('p');
  const results=make('div');
  let choices=[],selected=null;
  if(addressMode){
    note.type='search';
    note.addEventListener('input',()=>{
      selected=null;results.replaceChildren();state='';
      const query=note.value.trim().normalize('NFC').toLowerCase().replace(/\s+/gu,' ');
      if(query) {
        const matches=choices.filter(item=>item.key.includes(query)).slice(0,12);
        state=matches.length?'choose':'noMatch';
        const version=generation;
        for(const item of matches) {
          const button=make('button');
          button.type='button';button.textContent=item.label;
          button.addEventListener('click',()=>{
            if(!active||version!==generation||busy||!results.contains(button)) return;
            selected=item;note.value=item.label;state='';results.replaceChildren();paint();
            date.focus({preventScroll:true});
          });
          results.append(button);
        }
      }
      paint();
    });
  }
  if(fixtureNote && !addressMode){
    const placeholder=make('option'),sample=make('option');
    placeholder.value='';placeholder.textContent='—';
    sample.value=sample.textContent=fixtureNote;
    note.append(placeholder,sample);
  }else note.maxLength=addressMode?300:2000;
  note.required=true;note.spellcheck=false;
  form.autocomplete=note.autocomplete=date.autocomplete='off';
  date.type='date';date.required=true;
  submit.type='submit';refresh.type='button';status.setAttribute('role','status');
  label.append(caption,note);when.append(day,date);form.append(label,results,when,submit);
  root.replaceChildren(title,form,refresh,status);
  let generation=0,active=false,busy=false,blocked=false,id=null,revision=0,state='',language='da';
  function paint() {
    const t=copy[language==='en'?'en':'da'];
    root.hidden=!active;title.textContent=addressMode?t.addressTitle:t.title;caption.textContent=addressMode?t.address:t.note;day.textContent=t.date;
    submit.textContent=addressMode?t.report:t.submit;refresh.textContent=t.refresh;status.textContent=t[state]||'';
    form.hidden=!active||!!id||state==='unknown';
    note.disabled=date.disabled=submit.disabled=refresh.disabled=busy||blocked;
    refresh.hidden=!id;
    if(addressMode && !selected) submit.disabled=true;
  }
  function clear(){
    choices=[];selected=null;results.replaceChildren();
    generation++;active=busy=false;id=null;revision=0;note.value=date.value=state='';paint();
  }
  async function run(event) {
    event.preventDefault();
    if(!active||busy||blocked||state==='unknown') return;
    const checking=event.currentTarget===refresh;
    if(checking!==!!id) return;
    if(!checking && addressMode && (!selected||note.value!==selected.label)) return;
    if(!checking && (!note.value.trim()||!form.checkValidity())){state='invalid';paint();return;}
    const current=generation;
    busy=true;state=checking?'checking':'sending';paint();
    try {
      const result=checking?await send('ib.cases',{case_id:id}):
        addressMode?await send('ib.address.reports',{address_id:selected.address_id,address_revision:selected.address_revision,
          ib_date:date.value,idempotency_key:crypto.randomUUID()}):
        await send('ib.note.requests',{note:note.value.trim(),ib_date:date.value,idempotency_key:crypto.randomUUID()});
      if(generation!==current) return;
      if(!checking) {
        if(result?.accepted!==true||Object.keys(result).length!==3||result.case_revision!==1||typeof result.case_id!=='string'||
           !/^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/.test(result.case_id))
          throw new Error();
        id=result.case_id;revision=1;state='received';
      } else {
        const next=result?.pending_desktop===true?'pending_desktop':result?.status;
        if(result?.case_id!==id||Object.keys(result).some(k=>!['case_id','case_revision','status','pending_desktop','ib_id'].includes(k))
           ||('pending_desktop' in result && (result.pending_desktop!==true||'status' in result))||!Number.isSafeInteger(result.case_revision)||result.case_revision<revision||
           !['pending_admin','pending_desktop','approved','rejected','conflict','new_in_desktop'].includes(next))
          throw new Error();
        revision=result.case_revision;state=next;
      }
    } catch { if(generation===current) state=checking?'error':'unknown'; }
    finally {
      if(generation===current){busy=false;note.value='';choices=[];selected=null;results.replaceChildren();paint();if(id) refresh.focus({preventScroll:true});}
    }
  }
  form.addEventListener('submit',run);refresh.addEventListener('click',run);
  clear();
  return {clear,setBlocked(value){blocked=value;paint();},setLanguage(lang){language=lang;paint();},open(rows){
    clear();active=true;
    if(addressMode) choices=addressChoices(fixtureAddress?[fixtureAddress]:rows);
    const today=new Intl.DateTimeFormat('sv-SE',{timeZone:'Europe/Copenhagen'}).format(new Date());
    date.value=date.max=today;paint();
  },dispose(){clear();form.removeEventListener('submit',run);refresh.removeEventListener('click',run);root.replaceChildren();}};
}
