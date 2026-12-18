// E68 synthetic composition only. The caller must supply a live, already
// serialized B62 read for the exact authorized card and clear on scope loss.
const text = {
  da: {title:'Administrér IB', load:'Vis godkendte adresser', hide:'Skjul IB',
       loading:'Henter godkendte IB-adresser…', empty:'Ingen godkendte IB-adresser.',
       unavailable:'IB-listen er ikke tilgængelig. Prøv igen efter synkronisering.',
       error:'IB-listen kunne ikke hentes sikkert.', retry:'Prøv igen'},
  en: {title:'Manage IB', load:'Show approved addresses', hide:'Hide IB',
       loading:'Loading approved IB addresses…', empty:'No approved IB addresses.',
       unavailable:'The IB list is unavailable. Try again after synchronization.',
       error:'The IB list could not be loaded securely.', retry:'Try again'}
};

function hasOnly(value, ...keys) {
  return !!value && typeof value === 'object' && !Array.isArray(value) &&
    Object.keys(value).length === keys.length && keys.every(key => Object.hasOwn(value,key));
}

export function readIbDisplay(result) {
  if (hasOnly(result,'state') && result.state === 'unavailable') return {state:'unavailable'};
  const invalid = () => { throw new Error('Unconfirmed IB list'); };
  if (!hasOnly(result,'state','entries') || result.state !== 'ready' ||
      !Array.isArray(result.entries) || result.entries.length > 10000) invalid();
  return {state:'ready',entries:result.entries.map(entry => {
    if (!hasOnly(entry,'address','date') || typeof entry.address !== 'string' ||
        !entry.address.trim() || Array.from(entry.address).length > 300 ||
        typeof entry.date !== 'string' || !/^\d{4}-\d{2}-\d{2}$/.test(entry.date) ||
        !Number.isFinite(Date.parse(entry.date)) ||
        new Date(entry.date).toISOString().slice(0,10) !== entry.date) invalid();
    return {address:entry.address,date:entry.date};
  })};
}

export function mountProtectedIbList(root, {read, language='da'}={}) {
  if (!root?.ownerDocument || typeof read !== 'function') throw new TypeError('Trusted IB reader required');
  const doc = root.ownerDocument;
  const title = doc.createElement('h3');
  const load = doc.createElement('button'), hide = doc.createElement('button');
  const status = doc.createElement('p'), list = doc.createElement('ul');
  load.type = hide.type = 'button';
  status.setAttribute('role','status');
  root.replaceChildren(title,load,hide,status,list);
  let generation = 0, pending = null, binding = null, state = '', rows = [], disposed = false;

  function paint() {
    const t = text[language === 'en' ? 'en' : 'da'];
    root.hidden = !binding || disposed;
    title.textContent = t.title;
    load.textContent = ['unavailable','error'].includes(state) ? t.retry : t.load;
    load.hidden = state === 'ready' || state === 'empty';
    load.disabled = !binding || state === 'loading';
    hide.textContent = t.hide;
    hide.hidden = !state;
    status.textContent = t[state] || '';
    list.setAttribute('aria-busy',String(state === 'loading'));
    list.hidden = state !== 'ready';
    list.replaceChildren(...rows.map(entry => {
      const row = doc.createElement('li'), date = doc.createElement('time');
      date.dateTime = entry.date;
      date.textContent = entry.date;
      row.append(doc.createTextNode(entry.address + ' · '),date);
      return row;
    }));
  }
  function clearList() {
    generation++;
    pending?.abort();
    pending = null;
    rows = [];
    state = '';
    paint();
  }
  async function loadList() {
    if (disposed || !binding || pending) return;
    const expected = binding, generationAtStart = ++generation, controller = new AbortController();
    const live = () => !disposed && binding === expected && generation === generationAtStart;
    pending = controller;
    rows = [];
    state = 'loading';
    paint();
    const timeout = setTimeout(() => controller.abort(),10000);
    try {
      const payload = await read(expected,controller.signal);
      if (!live()) return;
      if (controller.signal.aborted) throw new Error('Unconfirmed IB list');
      const result = readIbDisplay(payload);
      if (result.state === 'unavailable') state = 'unavailable';
      else {
        rows = result.entries;
        state = rows.length ? 'ready' : 'empty';
      }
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
