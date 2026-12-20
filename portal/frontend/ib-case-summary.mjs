// Synthetic own-card status counts only; no receipt IDs or notes are stored.
const copy={
  da:{title:'Mine IB-sager',load:'Hent mine sagers status',refresh:'Opdatér sagsstatus',
      retry:'Prøv at hente sagsstatus igen',loading:'Henter…',loaded:'Sagsstatus er opdateret.',
      empty:'Ingen sager for dette kort.',error:'Status kunne ikke hentes.',
      labels:{pending_admin:'Afventer administrator',pending_desktop:'Afventer Desktop',
        approved:'Godkendt',rejected:'Afvist',conflict:'Kræver afklaring',new_in_desktop:'Oprettet i Desktop'}},
  en:{title:'My IB cases',load:'Load my case status',refresh:'Refresh my case status',
      retry:'Try loading case status again',loading:'Loading…',loaded:'Case status updated.',
      empty:'No cases for this territory.',error:'Case status unavailable.',
      labels:{pending_admin:'Awaiting administrator',pending_desktop:'Waiting for Desktop',
        approved:'Approved',rejected:'Rejected',conflict:'Needs review',new_in_desktop:'Created in Desktop'}}
};
function exact(row,keys) {
  return row && typeof row==='object' && !Array.isArray(row) &&
    Object.keys(row).length===keys.length && keys.every(k=>Object.hasOwn(row,k));
}
export function readIbCaseCounts(payload) {
  const keys=new Set();
  if(!exact(payload,['statuses'])||!Array.isArray(payload.statuses)||payload.statuses.length>6)
    throw new Error('Unconfirmed case status');
  return payload.statuses.map(row=>{
    if(!exact(row,['status','count'])||typeof row.status!=='string'||!Object.hasOwn(copy.en.labels,row.status)||keys.has(row.status)||
      !Number.isSafeInteger(row.count)||row.count<1) throw new Error('Unconfirmed case status');
    keys.add(row.status);
    return {status:row.status,count:row.count};
  });
}
export function mountIbCaseSummary(root,{read}) {
  const doc=root.ownerDocument;
  const title=doc.createElement('h3'), button=doc.createElement('button'),
    feedback=doc.createElement('p'), list=doc.createElement('ul');
  button.type='button';
  feedback.setAttribute('role','status');
  root.replaceChildren(title,button,feedback,list);
  let binding=null,pending=null,state='',language='da',rows=[],disposed=false;
  function paint() {
    const t=copy[language==='en'?'en':'da'];
    root.hidden=!binding||disposed;
    title.textContent=t.title;
    button.textContent=state==='error'?t.retry:state==='loaded'||state==='empty'?t.refresh:t.load;
    button.disabled=!!pending;feedback.textContent=t[state]||'';
    list.replaceChildren(...rows.map(row=>{
      const li=doc.createElement('li');
      li.textContent=t.labels[row.status]+': '+row.count;
      return li;
    }));
  }
  function setCard(next) {
    pending?.abort();
    pending=null;state='';rows=[];
    binding=disposed||!next ? null : Object.freeze({...next});
    paint();
  }
  async function load() {
    if(!binding||pending||disposed) return;
    const controller=new AbortController(), expected=binding;
    const live=()=>pending===controller&&binding===expected&&!disposed;
    const timer=setTimeout(()=>controller.abort(),10000);
    pending=controller;rows=[];state='loading';paint();
    try {
      const result=await read(expected,controller.signal);
      if(!live()) return;
      if(controller.signal.aborted) throw new Error('Unconfirmed case status');
      rows=readIbCaseCounts(result);state=rows.length?'loaded':'empty';
    } catch { if(live()) state='error'; }
    finally {
      clearTimeout(timer);
      if(live()){pending=null;paint();}
    }
  }
  button.addEventListener('click',load);
  paint();
  return {setCard,clear:()=>setCard(null),
    setLanguage(next){if(language!==next){language=next;paint();}},
    dispose(){disposed=true;setCard(null);button.removeEventListener('click',load);root.replaceChildren();}};
}
