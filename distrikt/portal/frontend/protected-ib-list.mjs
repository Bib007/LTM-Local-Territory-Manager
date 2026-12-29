// E68 synthetic composition only. The caller must supply a live, already
// serialized B62 read for the exact authorized card and clear on scope loss.
const text = {
  da: {change:'Anmod om datoændring',remove:'Anmod om sletning',date:'Ny dato',current:'Registreret dato:',
       confirm:'Send anmodning om sletning af denne IB-adresse?',pending:'Sender…',
       sent:'Anmodning modtaget. Afventer afgørelse.',expired:'Redigeringsvalget er udløbet. Hent adresserne igen, og kontrollér datoen før du sender.',failed:'Anmodningen kunne ikke bekræftes. Hent listen igen.',
       title:'Administrér IB', load:'Vis godkendte adresser', reload:'Hent adresser igen', hide:'Skjul IB',
       loading:'Henter godkendte IB-adresser…', empty:'Ingen godkendte IB-adresser.',
       unavailable:'IB-listen er ikke tilgængelig. Prøv igen efter synkronisering.',
       error:'IB-listen kunne ikke hentes sikkert.', retry:'Prøv igen'},
  en: {change:'Request date change',remove:'Request deletion',date:'New date',current:'Recorded date:',
       confirm:'Request deletion of this IB address?',pending:'Submitting…',
       sent:'Request received. Awaiting decision.',expired:'This edit option has expired. Reload approved addresses and check the date before submitting.',failed:'Request not confirmed. Reload the list.',
       title:'Manage IB', load:'Show approved addresses', reload:'Reload approved addresses', hide:'Hide IB',
       loading:'Loading approved IB addresses…', empty:'No approved IB addresses.',
       unavailable:'The IB list is unavailable. Try again after synchronization.',
       error:'The IB list could not be loaded securely.', retry:'Try again'}
};

function hasOnly(value, ...keys) {
  return !!value && typeof value === 'object' && !Array.isArray(value) &&
    Object.keys(value).length === keys.length && keys.every(key => Object.hasOwn(value,key));
}

export function readIbDisplay(result,editable=false,allowReadOnly=false) {
  if (hasOnly(result,'state') && result.state === 'unavailable') return {state:'unavailable'};
  const invalid = () => { throw new Error('Unconfirmed IB list'); };
  if (!hasOnly(result,'state','entries') || result.state !== 'ready' ||
      !Array.isArray(result.entries) || result.entries.length > 10000) invalid();
  return {state:'ready',entries:result.entries.map(entry => {
    const readOnly=allowReadOnly && editable && entry?.editable===false;
    if (!hasOnly(entry,'address','date',...(readOnly?['editable']:editable?['entry_ref']:[])) ||
        (editable && !readOnly && (typeof entry.entry_ref!=='string'||!/^\d{10}\.[a-f0-9]{64}$/.test(entry.entry_ref))) || typeof entry.address !== 'string' ||
        !entry.address.trim() || Array.from(entry.address).length > 300 ||
        typeof entry.date !== 'string' || !/^\d{4}-\d{2}-\d{2}$/.test(entry.date) ||
        !Number.isFinite(Date.parse(entry.date)) ||
        new Date(entry.date).toISOString().slice(0,10) !== entry.date) invalid();
    return editable&&!readOnly?{address:entry.address,date:entry.date,ref:entry.entry_ref}:{address:entry.address,date:entry.date};
  })};
}

let listSerial=0;

export function mountProtectedIbList(root, {read, edit=null, language='da', allowDelete=true, allowReadOnly=false, editAgeLimitMs=null, clock=()=>performance.now()}={}) {
  if (!root?.ownerDocument || typeof read !== 'function') throw new TypeError('Trusted IB reader required');
  const doc = root.ownerDocument, listId='portal-ib-address-'+(++listSerial);
  const title = doc.createElement('h3');
  const load = doc.createElement('button'), hide = doc.createElement('button');
  const status = doc.createElement('p'), list = doc.createElement('ul');
  list.id=listId;
  for(const control of [load,hide]) control.setAttribute('aria-controls',listId);
  load.type = hide.type = 'button';
  status.setAttribute('role','status');
  root.replaceChildren(title,load,hide,status,list);
  let generation = 0, pending = null, binding = null, state = '', rows = [], disposed = false;

  let blocked = false, updateRows = [], editUntil = null, expired = false;
  let expiredDrafts = new Map();

  function updateControls() {
    load.disabled = !binding || state === 'loading' || blocked;
    updateRows.forEach(update => update());
  }

  function paint() {
    const t = text[language === 'en' ? 'en' : 'da'];
    root.hidden = !binding || disposed;
    title.textContent = t.title;
    const shown = state === 'ready' || state === 'empty';
    load.textContent = ['unavailable','error'].includes(state) ? t.retry : shown ? t.reload : t.load;
    load.hidden = shown && !edit;
    updateRows = [];
    hide.textContent = t.hide;
    hide.hidden = !state;
    for(const control of [load,hide]) control.setAttribute('aria-expanded',String(shown));
    status.textContent = expired ? t.expired : t[state] || '';
    list.setAttribute('aria-busy',String(state === 'loading'));
    list.hidden = state !== 'ready';
    list.replaceChildren(...rows.map((entry,index) => {
      const row = doc.createElement('li'), date = doc.createElement('time');
      date.dateTime = entry.date;
      date.textContent = entry.date;
      if(edit && entry.ref) {
        const address=doc.createElement('span'), current=doc.createElement('p');
        address.className='portalIbAddress';
        address.textContent=entry.address;
        current.className='portalIbRecorded';
        current.append(doc.createTextNode(t.current+' '),date);
        row.append(address,current);
        const input=doc.createElement('input'),change=doc.createElement('button'),remove=doc.createElement('button');
        const editor=doc.createElement('div'), label=doc.createElement('label');
        const feedback=doc.createElement('p');
        feedback.setAttribute('role','status');
        feedback.tabIndex=-1;
        feedback.className='portalIbFeedback';
        editor.className='portalIbEdit';
        input.type='date';input.autocomplete='off';input.setAttribute('aria-label',t.date);
        input.id=listId+'-date-'+index;
        label.htmlFor=input.id;label.append(doc.createTextNode(t.date),input);
        input.max=new Intl.DateTimeFormat('sv-SE',{timeZone:'Europe/Copenhagen'}).format(new Date());
        input.value=entry.draft??entry.date;
        change.type=remove.type='button';change.textContent=t.change;remove.textContent=t.remove;
        address.id=listId+'-'+index;
        for(const control of [input,change,remove]) control.setAttribute('aria-describedby',address.id);
        const update=()=>{
          input.disabled=remove.disabled=blocked||expired||!!entry.state;
          change.disabled=blocked||expired||!!entry.state||!input.value||input.value===entry.date||!input.checkValidity();
          feedback.textContent=t[entry.state]||'';
        };
        input.addEventListener('input',()=>{entry.draft=input.value;update();});
        async function request(deleting) {
          if(blocked||expired||entry.state||!binding||disposed||!rows.includes(entry)||(deleting&&!allowDelete)) return;
          function stale() {
            if(editUntil===null || clock()<editUntil) return false;
            expired=true;paint();load.focus({preventScroll:true});return true;
          }
          if(stale()) return;
          const version=generation;
          if(deleting?!window.confirm(t.confirm):change.disabled) return;
          if(version!==generation || blocked || stale()) return;
          const focused=doc.activeElement===(deleting?remove:change);
          entry.state='pending';update();
          // The submitting button becomes disabled. Keep keyboard context
          // in the current row, without stealing focus once the request settles.
          if(focused) feedback.focus({preventScroll:true});
          try {
            const result=await edit(deleting?'ib.delete.requests':'ib.date.requests',{
              entry_ref:entry.ref,idempotency_key:crypto.randomUUID(),...(deleting?{}:{new_date:input.value})});
            if(version!==generation) return;
            if(result?.accepted!==true||result.case_revision!==1||typeof result.case_id!=='string'||
               !/^[a-f0-9]{8}-[a-f0-9]{4}-4[a-f0-9]{3}-[89ab][a-f0-9]{3}-[a-f0-9]{12}$/.test(result.case_id))
              throw new Error();
            entry.state='sent';
          } catch { if(version===generation) entry.state='failed'; }
          if(version===generation) update(); // Preserve other open editors and their focus.
        }
        change.addEventListener('click',()=>request(false));
        remove.addEventListener('click',()=>request(true));
        updateRows.push(update);editor.append(label,change);
        if(allowDelete)editor.append(remove);
        row.append(editor,feedback);
      } else {
        row.append(doc.createTextNode(entry.address + ' · '),date);
      }
      return row;
    }));
    updateControls();
  }
  function clearList() {
    generation++;
    pending?.abort();
    pending = null;
    rows = [];
    editUntil=null;expired=false;
    expiredDrafts.clear();
    state = '';
    paint();
  }
  async function loadList() {
    if (disposed || !binding || pending || blocked) return;
    const expected = binding, generationAtStart = ++generation, controller = new AbortController();
    const live = () => !disposed && binding === expected && generation === generationAtStart;
    pending = controller;
    // A refresh after expiry may renew a choice, but must never copy the
    // old reference, submit a request, or restore a draft on another card.
    const draftKey = entry => JSON.stringify([entry.address,entry.date]);
    if (expired) for (const entry of rows) {
      const key = draftKey(entry);
      expiredDrafts.set(key,expiredDrafts.has(key)||!entry.ref||entry.state ? null : entry.draft);
    }
    // Use elapsed time since the read started, without trusting the device’s wall clock.
    editUntil=edit && editAgeLimitMs!==null ? clock()+editAgeLimitMs : null;
    expired=false;
    rows = [];
    state = 'loading';
    paint();
    const timeout = setTimeout(() => controller.abort(),10000);
    try {
      const payload = await read(expected,controller.signal);
      if (!live()) return;
      if (controller.signal.aborted) throw new Error('Unconfirmed IB list');
      const result = readIbDisplay(payload,!!edit,allowReadOnly);
      if (result.state === 'unavailable') state = 'unavailable';
      else {
        rows = result.entries;
        if(expiredDrafts.size) {
          const counts = new Map();
          for(const row of rows) counts.set(draftKey(row),(counts.get(draftKey(row))??0)+1);
          for(const row of rows) {
            const key=draftKey(row),draft=expiredDrafts.get(key);
            if(row.ref&&counts.get(key)===1&&/^\d{4}-\d{2}-\d{2}$/.test(draft??'')) row.draft=draft;
          }
        }
        state = rows.length ? 'ready' : 'empty';
      }
      expiredDrafts.clear();
    } catch { if (live()) state = 'error'; }
    finally {
      clearTimeout(timeout);
      if (pending === controller) pending = null;
      if (live()) {
        paint();
        if (load.hidden && doc.activeElement === load) hide.focus({preventScroll:true});
      }
    }
  }
  function hideList() {
    clearList();
    load.focus({preventScroll:true});
  }
  load.addEventListener('click',loadList);
  hide.addEventListener('click',hideList);
  paint();
  return {
    setCard(next) {
      binding = disposed || !next ? null : Object.freeze({...next});
      clearList();
    },
    setBlocked(value) { if (blocked !== value) { blocked = value; updateControls(); } },
    setLanguage(next) { if(next!==language){language=next;paint();} },
    clear() { binding=null;clearList(); },
    dispose() {
      disposed=true; binding=null; clearList();
      load.removeEventListener('click',loadList);
      hide.removeEventListener('click',hideList);
      root.replaceChildren();
    }
  };
}
