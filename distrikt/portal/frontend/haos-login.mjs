import * as deviceContent from '/device-content.mjs';
const {createContentClient,clearPortalReload} = deviceContent;
import {mountPortalLogin,mountReviewedTransferRecovery} from '/portal-login.mjs';
import {renderS12Front} from '/s12-front.mjs';

const root = document.querySelector('#portal-login');
const help = document.querySelector('#login-help');
const message = document.querySelector('#login-message');
const welcome = document.querySelector('.haos-welcome');
const shortcut = document.querySelector('#login-shortcut');
const language = document.querySelector('#language');
const forget = document.querySelector('#login-forget');
const hint = document.querySelector('#login-entry-hint');
// Store only the visual choice, independently of browser/account linkage.
const themeKey = 'ltm-portal-appearance-v1';
const themeValues = ['system','light','dark'];
const theme = document.createElement('select');
const themeLabel = document.createElement('label'), themeCaption = document.createElement('span');
themeLabel.className = 'portal-theme';
for (const value of themeValues) theme.add(new Option('',value));
themeLabel.append(themeCaption,theme);
language.closest('label').after(themeLabel);
let themePreference = 'system';
try {
  const savedTheme = localStorage.getItem(themeKey);
  if (themeValues.includes(savedTheme)) themePreference = savedTheme;
} catch {}
function applyTheme() {
  document.body.dataset.theme = theme.value = themePreference;
}
function translateTheme() {
  const en = language.value === 'en';
  themeCaption.textContent = en ? 'Theme' : 'Tema';
  const labels = en ? ['System','Light','Dark'] : ['System','Lys','Mørk'];
  for (const [i, label] of labels.entries()) theme.options[i].textContent = label;
}
theme.addEventListener('change', () => {
  themePreference = themeValues.includes(theme.value) ? theme.value : 'system';
  applyTheme();
  try { localStorage.setItem(themeKey,themePreference); } catch {}
});
language.addEventListener('change', translateTheme);
applyTheme();
translateTheme();
const BROWSER_LINK = 'ltm-haos-beta-browser-link-v1';
const uuid = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/;
const valid = (accountId,fingerprint) => typeof accountId==='string' && uuid.test(accountId)
  && typeof fingerprint==='string' && /^[a-f0-9]{64}$/.test(fingerprint);
const hasInvitation = location.hash.length > 1;
let saved = null;
try {
  const raw = localStorage.getItem(BROWSER_LINK);
  if (raw && raw.length < 180) {
    const value = JSON.parse(raw);
    if (value?.length === 2 && Array.isArray(value) && valid(...value)) saved = value;
  }
} catch {}
const params = new URLSearchParams(location.hash.slice(1));
const extraDevice = [...params.keys()].length===3 && params.get('setup')==='extra-device'
  && root.hasAttribute('data-reviewed-device-invitations');
const managePasskeys = root.hasAttribute('data-reviewed-device-invitations');
const fromLink = [...params.keys()].length === (extraDevice ? 3 : 2) && params.has('account') && params.has('device-key')
  ? [params.get('account'),params.get('device-key')] : [];
// A broken invitation never silently opens a different saved account.
const [accountId, fingerprint] = hasInvitation ? fromLink : saved ?? [];
let entryState = valid(accountId,fingerprint) ? 'checking' : (hasInvitation ? 'invalid' : 'missing');
let mounted = false;
// Standalone presentation never supplies account linkage or changes access.
const homeScreenWindow = matchMedia('(display-mode: standalone)').matches || navigator.standalone === true;

function ordinaryStartLink(account, pin) {
  const url = new URL('/', location.origin);
  url.hash = new URLSearchParams({account, 'device-key':pin}).toString();
  return url.href;
}
function checkedPastedStartLink(value) {
  if (typeof value !== 'string' || value.length > 512) return null;
  try {
    const url = new URL(value.trim());
    if (url.protocol !== 'https:' || url.origin !== location.origin ||
        url.username || url.password || url.pathname !== '/' || url.search) return null;
    const items = new URLSearchParams(url.hash.slice(1));
    if ([...items].length !== 2 || !valid(items.get('account'),items.get('device-key'))) return null;
    return ordinaryStartLink(items.get('account'),items.get('device-key'));
  } catch { return null; }
}

const recovery = document.createElement('form');
const recoveryLabel = document.createElement('label');
const recoveryCaption = document.createElement('span');
const recoveryInput = document.createElement('input');
const recoverySubmit = document.createElement('button');
const recoveryStatus = document.createElement('p');
recovery.className = 'haos-home-recovery';
recoveryInput.type = 'text';
recoveryInput.inputMode = 'url';
recoveryInput.autocomplete = 'off';
recoveryInput.autocapitalize = 'none';
recoveryInput.spellcheck = false;
recoveryInput.required = true;
recoveryInput.maxLength = 512;
recoverySubmit.type = 'submit';
recoveryStatus.setAttribute('role','status');
recoveryLabel.append(recoveryCaption,recoveryInput);
recovery.append(recoveryLabel,recoverySubmit,recoveryStatus);
message.after(recovery);
recovery.addEventListener('submit',event=>{
  event.preventDefault();
  if (recovery.hidden || root.dataset.authState==='confirmed') return;
  const next = checkedPastedStartLink(recoveryInput.value);
  recoveryInput.value = '';
  if (!next) {
    recoveryStatus.textContent = entryCopy[language.value==='en'?'en':'da'].invalidStart;
    return;
  }
  // Load a new page in this standalone context. It still verifies the
  // pinned descriptor and asks for the existing passkey. No session is moved.
  history.replaceState(null, "", next);
  location.reload();
});

const share = document.createElement('details');
const shareSummary = document.createElement('summary');
const shareCopy = document.createElement('p');
const shareField = document.createElement('input');
const shareButton = document.createElement('button');
const shareStatus = document.createElement('p');
share.className = 'haos-shortcut haos-home-recovery';
shareField.type = 'text';
shareField.readOnly = true;
shareButton.type = 'button';
shareStatus.setAttribute('role','status');
share.append(shareSummary,shareCopy,shareField,shareButton,shareStatus);
shortcut.after(share);
share.addEventListener('toggle',()=>{
  const ready = share.open && root.dataset.authState==='confirmed' && valid(accountId,fingerprint);
  shareField.value = ready ? ordinaryStartLink(accountId,fingerprint) : '';
  shareStatus.textContent = '';
});
shareButton.addEventListener('click',async ()=>{
  if (!share.open || root.dataset.authState!=='confirmed' || !shareField.value) return;
  const text = shareField.value;
  try {
    await navigator.clipboard.writeText(text);
    if (share.open && root.dataset.authState==='confirmed' && shareField.value===text)
      shareStatus.textContent = entryCopy[language.value==='en'?'en':'da'].copiedStart;
  } catch {
    if (!share.open || root.dataset.authState!=='confirmed' || shareField.value!==text) return;
    shareField.focus();
    shareField.select();
    shareStatus.textContent = entryCopy[language.value==='en'?'en':'da'].manualCopyStart;
  }
});
const entryCopy = {
  da:{language:'Sprog', access:'ADGANG TIL PORTALEN', eyebrow:'DIT DISTRIKTSOVERBLIK', welcome:'Velkommen til LTM Portal',
    intro:'Find dine distrikter, åbn kortet, og meld distriktet gennemgået, når du er klar.',
    footer:'LTM Portal Beta · Kun fiktive testdata', forget:'Glem denne browser',
    missingTitle:'Du har ikke adgang',
    missing:'Prøv at åbne dit personlige startlink fra invitationen i den browser, du brugte, da du satte Portal op.',
    standaloneMissing:'Denne hjemmeskærmsapp kan ikke se den Portal-opsætning, du allerede har i browseren. Åbn dit personlige startlink i den browser, hvor Portal virker. På iPhone kan du vælge en browsergenvej ved at slå Åbn som webapp fra, hvis valget vises.',
    pasteStart:'Indsæt dit personlige startlink', openStart:'Åbn startlink',
    invalidStart:'Brug det almindelige startlink til denne Portal. Indsæt ikke en engangskode.',
    shareStart:'Brug Portal fra hjemmeskærmen',
    shareSteps:'Kopiér startlinket her. Åbn Portal fra hjemmeskærmen, indsæt linket, og log ind med din eksisterende adgangsnøgle.',
    copyStart:'Kopiér startlink', copiedStart:'Startlinket er kopieret.', manualCopyStart:'Markér og kopiér startlinket.',
    missingHelpTitle:'Har du stadig brug for hjælp?',
    missingHelp:'Spørg gerne din menigheds distriktstjener om hjælp.',
    checkingTitle:'Gør login klar', checking:'Kontrollerer den gemte Portal-forbindelse…',
    unavailableTitle:'Portal kunne ikke åbne login', unavailable:'Prøv at opdatere siden. Hvis det ikke hjælper, så åbn dit startlink igen eller kontakt en distriktstjener.',
    hint:'Du logger ind med din adgangsnøgle. Brug Glem denne browser, hvis du deler enheden.'},
  en:{language:'Language', access:'PORTAL ACCESS', eyebrow:'YOUR TERRITORIES', welcome:'Welcome to LTM Portal',
    intro:'Find your territories, open the map and report a territory as completed when you’re ready.',
    footer:'LTM Portal Beta · Fictional test data only', forget:'Forget this browser',
    missingTitle:'You don’t have access',
    missing:'Try opening the personal start link from your invitation in the browser you used to set up Portal.',
    standaloneMissing:'This home screen app cannot see the Portal setup in your browser. Open your personal start link in the browser where Portal works. On iPhone, if the option is shown, turn off Open as Web App when adding a browser shortcut.',
    pasteStart:'Paste your personal start link', openStart:'Open start link',
    invalidStart:'Use the regular start link for this Portal. Do not paste a one-time code.',
    shareStart:'Use Portal from your home screen',
    shareSteps:'Copy the start link here. Open Portal from your home screen, paste the link, and sign in with your existing passkey.',
    copyStart:'Copy start link', copiedStart:'The start link was copied.', manualCopyStart:'Select and copy the start link.',
    missingHelpTitle:'Still need a hand?',
    missingHelp:'Please ask your congregation’s territory servant for help.',
    checkingTitle:'Preparing sign-in', checking:'Checking the saved Portal connection…',
    unavailableTitle:'Portal could not open sign-in', unavailable:'Reload the page. If that does not help, open your start link again or contact a territory servant.',
    hint:'Use your passkey to sign in. Use Forget this browser on a shared device.'}
};
function paint(notify = true) {
  const en = language.value === 'en';
  document.documentElement.lang = en ? 'en' : 'da';
  const t = entryCopy[document.documentElement.lang];
  for (const node of document.querySelectorAll('[data-entry-copy]')) node.textContent = t[node.dataset.entryCopy];
  language.setAttribute('aria-label', t.language);
  const copyState = entryState === 'invalid' ? 'missing' : entryState;
  document.querySelector('#entry-title').textContent = t[copyState+'Title'];
  message.textContent = homeScreenWindow && entryState === 'missing' ? t.standaloneMissing : t[copyState];
  document.querySelector('#login-next-help').hidden = copyState !== 'missing';
  forget.textContent = t.forget;
  const signedIn = root.dataset.authState === 'confirmed';
  recovery.hidden = !homeScreenWindow || !['missing','invalid'].includes(entryState) || !isSecureContext || signedIn;
  recoveryCaption.textContent = t.pasteStart;
  recoverySubmit.textContent = t.openStart;
  recoveryStatus.textContent = '';
  share.hidden = !signedIn || !valid(accountId,fingerprint);
  if (share.hidden) { share.open = false; shareField.value = ''; shareStatus.textContent = ''; }
  shareSummary.textContent = t.shareStart;
  shareCopy.textContent = t.shareSteps;
  shareField.setAttribute('aria-label',t.pasteStart);
  shareButton.textContent = t.copyStart;
  forget.hidden = !saved || signedIn;
  hint.hidden = !mounted || signedIn || !saved;
  hint.textContent = t.hint;
  shortcut.textContent = en
    ? 'Next time, open the Portal start address in this browser and sign in with your passkey.'
    : 'Næste gang kan du åbne Portalens startadresse i denne browser og logge ind med din adgangsnøgle.';
  if (notify) document.dispatchEvent(new Event('portal-language-change'));
}
forget.addEventListener('click', () => {
  if (root.dataset.authState === 'confirmed') return;
  void clearPortalReload?.();
  try { localStorage.removeItem(BROWSER_LINK); } catch { return; }
  location.replace(location.pathname);
});
language.addEventListener('change', paint);
paint();

// Keep the transfer code out of regular sign-in. The recovery form does not
// exist until someone deliberately opens help, and it never opens a session.
function mountTransferHelp({transfer,language,login,mount}) {
  const support=document.createElement('details');
  support.className='portal-transfer-support';
  const summary=document.createElement('summary');
  const copy=document.createElement('p');
  copy.className='hint';
  const paintHelp=()=>{
    const en=language.value==='en';
    summary.textContent=en?'Help with group transfer':'Hjælp til gruppeflytning';
    copy.textContent=en
      ? 'Only use this if your territory servant gave you a code to move groups. For ordinary sign-in, use your existing passkey.'
      : 'Brug kun dette, hvis din distriktstjener har givet dig en kode til at skifte gruppe. Til almindeligt login bruger du din eksisterende adgangsnøgle.';
  };
  paintHelp();
  language.addEventListener('change',paintHelp);
  transfer.before(support);
  support.append(summary,copy,transfer);
  let stop=null;
  support.addEventListener('toggle',()=>{
    if(support.open&&login.dataset.authState!=='confirmed'&&!stop)stop=mount();
    else if(!support.open){
      const input=transfer.querySelector('input');
      if(input)input.value='';
    }
  });
  const observer=new MutationObserver(()=>{
    if(login.dataset.authState!=='confirmed')return;
    stop?.();
    support.remove();
    language.removeEventListener('change',paintHelp);
    observer.disconnect();
  });
  observer.observe(login,{attributes:true,attributeFilter:['data-auth-state']});
}

if (globalThis.isSecureContext && valid(accountId,fingerprint)) {
  try {
    const response = await fetch('/haos-sign-in', {cache:'no-store', credentials:'omit', redirect:'error'});
    if (!response.ok) throw new Error('Unavailable');
    const {descriptor} = await response.json();
    const reloadAccount = !extraDevice && root.hasAttribute('data-primary-haos-sign-in') ? accountId : null;
    const makeClient = () => createContentClient(descriptor,fingerprint,{reviewedDeviceInvitation:extraDevice,reloadAccount});
    // Never use a pin reported by the endpoint itself.
    (await makeClient()).discard();
    const reviewedCards = root.hasAttribute('data-reviewed-card-reads');
    const protectedCards = reviewedCards || root.hasAttribute('data-owned-card-reads');
    const testActions = protectedCards && root.hasAttribute('data-owned-card-actions');
    const reviewedActions = reviewedCards && root.hasAttribute('data-reviewed-card-actions');
    const cardActions = testActions || reviewedActions;
    const directory = reviewedCards && root.hasAttribute('data-reviewed-directory')
      ? await import('/haos-congregation-view.mjs') : null;
    const ib = reviewedCards && root.hasAttribute('data-reviewed-ib-display')
      ? await import('/protected-ib-list.mjs') : null;
    const mountCongregation = directory ? (panel, options) => directory.mountHAOSCongregationView(
      panel, {...options, group:root.hasAttribute('data-reviewed-group'), statistics:true,
              proposals:root.hasAttribute('data-reviewed-proposals')}) : null;
    const editableIb = !!ib && root.hasAttribute('data-reviewed-ib-cases');
    const caseSummary = editableIb ? await import('/ib-case-summary.mjs') : null;
    const fixtureData = editableIb && root.hasAttribute('data-reviewed-ib-fixtures')
      ? JSON.parse(root.getAttribute('data-reviewed-ib-fixtures')) : null;
    const ibEntry = fixtureData ? await import('/ib-note.mjs') : null;
    const mountIbNote = ibEntry ? (panel, options) => ibEntry.mountIbNote(panel,{
      ...options,fixtureAddress:fixtureData.address,fixtureNote:fixtureData.note
    }) : null;
    const mountIbList = ib ? (panel, options) => ib.mountProtectedIbList(panel,{
      ...options,allowDelete:editableIb,allowReadOnly:!!fixtureData,
      // Normal HAOS refs expire after 120 seconds on the server. Prompt for
      // refresh just before then; the server remains the source of authority.
      editAgeLimitMs:editableIb ? 115_000 : null,
    }) : null;
    const readS12Back = ib ? response => {
      const current = ib.readIbDisplay(response,editableIb,!!fixtureData);
      if (current.state !== 'ready') throw new Error('Unconfirmed S-12 back');
      return current.entries;
    } : null;
    let restoredClient = null;
    if (reloadAccount && typeof clearPortalReload==='function' &&
        performance.getEntriesByType('navigation')[0]?.type==='reload') {
      try { restoredClient = await createContentClient(descriptor,fingerprint,{reloadAccount,restore:true}); }
      catch { void clearPortalReload(); }
    }
    mountPortalLogin(root, {accountId,managePasskeys,restoredClient,
      onForgetSession:()=>{void clearPortalReload?.();},deviceInvitation:extraDevice,onDeviceAdded:()=>{
      params.delete('setup');
      history.replaceState(null,'','#'+params.toString());
    },showMine:protectedCards,showAvailable:protectedCards,
      autoLoadAvailable:reviewedActions,shellLanguage:language,activatePasskeyOnSignIn:reviewedCards||root.hasAttribute('data-primary-haos-sign-in'),
      mountCongregation, mountIbList, mountIbNote, readS12Back, editIb:editableIb,
      mountIbCases:caseSummary?.mountIbCaseSummary ?? null,
      showMap:protectedCards,mapBrowserBack:reviewedCards,showClaim:cardActions,showActions:cardActions,returnOnly:testActions&&!reviewedActions,reviewOnReturn:reviewedActions,
      renderS12:reviewedCards ? renderS12Front : null,createReadyClient: async () => {
      const client = await makeClient();
      await client.bootstrap();
      return client;
    }});
    if (root.hasAttribute('data-reviewed-transfer-recovery')) {
      const transfer=document.querySelector('#portal-transfer-recovery');
      mountTransferHelp({transfer,language,login:root,mount:()=>{
        return mountReviewedTransferRecovery(transfer,{onBusy:busy=>{root.inert=busy;},createReadyClient:async()=>{
          const client=await createContentClient(descriptor,fingerprint,{reviewedTransfer:true});
          await client.bootstrap();
          return client;
        }});
      }});
    }
    mounted = true;
    help.hidden = true;
    const showShortcut = () => {
      const confirmed = root.dataset.authState === 'confirmed';
      if (confirmed && (saved?.[0] !== accountId || saved?.[1] !== fingerprint)) {
        // Remember only the original public trust pin and opaque account
        // locator after successful passkey authentication. No code, session,
        // credential, card data or key material is persisted here.
        try {
          localStorage.setItem(BROWSER_LINK,JSON.stringify([accountId,fingerprint]));
          saved = [accountId,fingerprint];
        } catch { /* blocked storage leaves the personal start link usable */ }
      }
      shortcut.hidden = !confirmed || !saved;
      welcome.hidden = confirmed;
      paint(false);
    };
    new MutationObserver(showShortcut).observe(root, {attributes:true, attributeFilter:['data-auth-state']});
    showShortcut();
  } catch {
    // Never adopt the descriptor from the server or fall back to another account.
    entryState = 'unavailable';
    paint();
  }
} else if (entryState === 'checking') {
  entryState = 'unavailable';
  paint();
}
