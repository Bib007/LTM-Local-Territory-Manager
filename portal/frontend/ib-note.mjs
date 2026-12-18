// Explicit synthetic composition only. No local persistence or automatic retries.
const copy={
  da:{title:'Indberet IB-note',note:'Note til administrator',date:'Dato',submit:'Send til godkendelse',
    refresh:'Opdatér sagsstatus',sending:'Sender…',checking:'Henter status…',received:'Modtaget i Portal.',
    pending_admin:'Afventer administrator.',pending_desktop:'Afventer Desktop.',approved:'Godkendt.',
    rejected:'Afvist.',conflict:'Kræver afklaring.',new_in_desktop:'Oprettet i Desktop.',
    unknown:'Afsendelsen kunne ikke bekræftes. Kontakt administratoren, før du prøver igen.',
    error:'Sagsstatus kunne ikke hentes.',invalid:'Angiv en note og en gyldig dato.'},
  en:{title:'Report an IB note',note:'Note to administrator',date:'Date',submit:'Submit for approval',
    refresh:'Refresh case status',sending:'Sending…',checking:'Loading status…',received:'Received by Portal.',
    pending_admin:'Awaiting administrator.',pending_desktop:'Waiting for Desktop.',approved:'Approved.',
    rejected:'Rejected.',conflict:'Needs review.',new_in_desktop:'Created in Desktop.',
    unknown:'Submission was not confirmed. Contact the administrator before retrying.',
    error:'Case status unavailable.',invalid:'Enter a note and a valid date.'}
};

export function mountIbNote(root,{send}) {
  const doc=root.ownerDocument, make=tag=>doc.createElement(tag);
  const title=make('h3'),form=make('form'),note=make('textarea'),date=make('input');
  const label=make('label'),caption=make('span'),when=make('label'),day=make('span');
  const submit=make('button'),refresh=make('button'),status=make('p');
  note.maxLength=2000;note.required=true;note.spellcheck=false;
  form.autocomplete=note.autocomplete=date.autocomplete='off';
  date.type='date';date.required=true;
  submit.type='submit';refresh.type='button';status.setAttribute('role','status');
  label.append(caption,note);when.append(day,date);form.append(label,when,submit);
  root.replaceChildren(title,form,refresh,status);
  let generation=0,active=false,busy=false,blocked=false,id=null,revision=0,state='',language='da';
  function paint() {
    const t=copy[language==='en'?'en':'da'];
    root.hidden=!active;title.textContent=t.title;caption.textContent=t.note;day.textContent=t.date;
    submit.textContent=t.submit;refresh.textContent=t.refresh;status.textContent=t[state]||'';
    form.hidden=!active||!!id||state==='unknown';
    note.disabled=date.disabled=submit.disabled=refresh.disabled=busy||blocked;
    refresh.hidden=!id;
  }
  function clear(){
    generation++;active=busy=false;id=null;revision=0;note.value=date.value=state='';paint();
  }
  async function run(event) {
    event.preventDefault();
    if(!active||busy||blocked||state==='unknown') return;
    const checking=event.currentTarget===refresh;
    if(checking!==!!id) return;
    if(!checking && (!note.value.trim()||!form.checkValidity())){state='invalid';paint();return;}
    const current=generation;
    busy=true;state=checking?'checking':'sending';paint();
    try {
      const result=checking?await send('ib.cases',{case_id:id}):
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
      if(generation===current){busy=false;note.value='';paint();if(id) refresh.focus({preventScroll:true});}
    }
  }
  form.addEventListener('submit',run);refresh.addEventListener('click',run);
  clear();
  return {clear,setBlocked(value){blocked=value;paint();},setLanguage(lang){language=lang;paint();},open(){
    clear();active=true;
    const today=new Intl.DateTimeFormat('sv-SE',{timeZone:'Europe/Copenhagen'}).format(new Date());
    date.value=date.max=today;paint();
  },dispose(){clear();form.removeEventListener('submit',run);refresh.removeEventListener('click',run);root.replaceChildren();}};
}
