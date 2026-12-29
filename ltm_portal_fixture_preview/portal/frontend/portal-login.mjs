import {collectPasskey} from './passkey.mjs';

// This view is inert until a trusted local composition supplies an account
// and a fresh, independently pinned and bootstrapped B62 client factory.
// It does not discover trust, enable a route, or store credentials.
const words = {
  da: {
    title:'Log ind på Portal', login:'Log ind med adgangsnøgle', invite:'Jeg har en invitation',
    inviteHelp:'Indsæt hele koden fra invitationen, og vælg Næste. Du bruger kun koden, når du opretter din adgangsnøgle.',
    deviceTitle:'Tilføj en adgangsnøgle', deviceHelp:'Indsæt engangskoden fra mailen. Din gamle nøgle forbliver aktiv.',
    deviceAdded:'Adgangsnøglen er tilføjet. Du kan nu logge ind.',
    inviteStep:'1. Indtast engangskoden', setupStep:'2. Opret din adgangsnøgle',
    token:'Invitationskode', otp:'Engangskode', verify:'Næste',
    ready:'Videre', logout:'Log ud af testen',
    preparing:'Forbereder sikker forbindelse…', checking:'Kontrollerer adgangsnøgle…',
    prepared:'Klar til at åbne enhedens dialog for adgangsnøgler.',
    setupHelp:'Vælg Videre. Din enhed kan bede dig bruge skærmlåsen. Næste gang logger du ind med adgangsnøglen, ikke med koden.',
    readyEnroll:'Invitation bekræftet. Du skal nu oprette en adgangsnøgle.',
    invalid:'Kontrollér, at hele koden er indtastet.',
    denied:'Du har ikke adgang. Brug dit personlige startlink, eller kontakt din gruppetilsynsmand eller en distriktstjener for hjælp.',
    expired:'Adgangsnøglens tidsfrist er udløbet. Begynd igen.',
    cancelled:'Dialogen blev lukket. Begynd igen. Hvis invitationen var indløst, skal du bede om en ny.',
    unavailable:'Denne enhed kan ikke bruge adgangsnøgler i denne visning.',
    uncertain:'Forbindelsen kunne ikke bekræftes. Tjek den lokale forbindelse, og begynd igen.',
    confirmed:'Login er bekræftet. Denne test viser ikke distriktsdata.',
    closed:'Testlogin er afsluttet.',
    keyRemoved:'Adgangsnøglen er fjernet. Log ind med en af dine andre nøgler.',
    verified:'Login er bekræftet.', mine:'Mine distrikter', mineLoading:'Henter dine aktive distrikter…',
    mineEmpty:'Du har ingen aktive distrikter.', mineError:'Dine distrikter kunne ikke hentes sikkert.',
    cardListWaiting:'Venter på, at den anden kortliste bliver hentet…', mineRetry:'Prøv igen', mineRefresh:'Opdatér Mine distrikter', territory:'Distrikt', digital:'Aktivt · Digitalt', physical:'Aktivt · Papir'
  },
  en: {
    title:'Sign in to Portal', login:'Sign in with a passkey', invite:'I have an invitation',
    inviteHelp:'Enter the full code from your invitation and select Next. You only need the code to set up your passkey.',
    deviceTitle:'Add a passkey', deviceHelp:'Enter the one-time code from the email. Your old passkey stays active.',
    deviceAdded:'Passkey added. You can now sign in.',
    inviteStep:'1. Enter the one-time code', setupStep:'2. Create your passkey',
    token:'Invitation code', otp:'One-time code', verify:'Next',
    ready:'Continue', logout:'Sign out of the test',
    preparing:'Preparing a secure connection…', checking:'Checking the passkey…',
    prepared:'Ready to open the passkey prompt on this device.',
    setupHelp:'Select Continue. Your device may ask you to use its screen lock. Next time, sign in with your passkey, not the code.',
    readyEnroll:'Invitation verified. Now create a passkey.',
    invalid:'Check that you entered the full code.',
    denied:'You don’t have access. Use your personal start link, or contact your group overseer or a territory servant for help.',
    expired:'The passkey request expired. Start again.',
    cancelled:'The prompt was closed. Start again. If you redeemed the invitation, ask for a new one.',
    unavailable:'This device cannot use passkeys in this view.',
    uncertain:'The connection could not be confirmed. Check the local connection and start again.',
    confirmed:'Sign-in confirmed. This test does not display territory data.',
    closed:'Test sign-in ended.',
    keyRemoved:'The passkey was removed. Sign in with one of your other passkeys.',
    verified:'Sign-in confirmed.', mine:'My territories', mineLoading:'Loading your active territories…',
    mineEmpty:'You have no active territories.', mineError:'Your territories could not be loaded securely.',
    cardListWaiting:'Waiting for the other card list to finish loading…', mineRetry:'Try again', mineRefresh:'Refresh My territories', territory:'Territory', digital:'Active · Digital', physical:'Active · Paper'
  }
};
const navCopy = {
  da:{label:'Portal-navigation',mine:'Mine kort',available:'Ledige kort',account:'Min konto',openAccount:'Åbn Min konto',
      keyHelp:'Brug enhedens skærmlås, når Portal beder om din adgangsnøgle.',state:'Du er logget ind med din adgangsnøgle.',display:'Visning',language:'Sprog i Portal',back:'Tilbage til Mine distrikter',mineIntro:'Her er dine aktuelle distriktskort.',availableIntro:'Tag et ledigt digitalt distriktskort, når du har brug for det.',seeAvailable:'Se ledige digitale distrikter →',accessTitle:'Adgangsnøgle',shortcutTitle:'Føj Portal til hjemmeskærmen',shortcut:'På iPhone: Åbn Del i Safari og vælg Føj til hjemmeskærm. Slå Åbn som webapp fra, hvis valget vises, for at beholde genvejen i din browser. På Android: Åbn menuen i Chrome og vælg Føj til startskærm.'},
  en:{label:'Portal navigation',mine:'My cards',available:'Available cards',account:'My account',openAccount:'Open my account',
      keyHelp:'Use your device screen lock when Portal asks for your passkey.',state:'You are signed in with your passkey.',display:'Display',language:'Portal language',back:'Back to My territories',mineIntro:'Here are your current territories.',availableIntro:'Take an available digital territory when you need one.',seeAvailable:'See available digital territories →',accessTitle:'Passkey',shortcutTitle:'Add Portal to your home screen',shortcut:'On iPhone, use Share in Safari and choose Add to Home Screen. If offered, turn off Open as Web App to keep the shortcut in your browser. On Android, open the Chrome menu and choose Add to Home screen.'}
};
const navIcons = {
  mine:'<path d="M5 5h14v14H5zM8 8h8v8H8z"/>',
  available:'<path d="M5 5h5v5H5zM14 5h5v5h-5zM5 14h5v5H5zM14 14h5v5h-5z"/>',
  account:'<circle cx="12" cy="8" r="3"/><path d="M5 20a7 7 0 0 1 14 0z"/>'
};
const uuid = /^[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12}$/;
const token = /^[0-9a-f]{64}$/;
const digits = /^[0-9]{8}$/;
const mapKeys = ['card_id','loan_id','card_revision','loan_revision','cycle_revision',
  'projection_revision','auth_revision','generation'];
const mapCopies = {
  da:{open:'Vis kort',title:'Distriktskort',close:'Tilbage til Mine distrikter',loading:'Henter distriktskortet…',
    error:'Kortet kunne ikke hentes sikkert.',retry:'Prøv igen',shape:'Distriktets geografiske afgrænsning',
    front:'Vis S-12-forside',hideFront:'Skjul S-12-forside',frontTitle:'S-12-forside',
    frontLoading:'Henter S-12-forsiden…',frontError:'S-12-forsiden kunne ikke hentes sikkert.',
    back:'Vis S-12-bagside',backLoading:'Henter S-12-bagsiden…',
    hideBack:'Skjul S-12-bagside',backTitle:'S-12-bagside · IB',
    backAddress:'Godkendt adresse',backDate:'Dato',backEmpty:'Ingen godkendte IB-adresser.',
    backError:'S-12-bagsiden kunne ikke hentes sikkert.',maps:'Åbn i Google Maps',confirmMaps:'Google Maps modtager distriktets midtpunkt. Der sendes ingen adresser, kortnumre eller IB-oplysninger. Vil du fortsætte?',
    large:'Stor visning',small:'Luk stor visning',rotateHint:'Drej telefonen for et bredere kort.',
    zoomHint:'Du ser kun en del af kortet. Nulstil visningen for at se hele distriktet.',
    lock:'Lås kort',unlock:'Lås kort op',locked:'Kortet er låst. Stryg for at rulle på siden.',
    instructions:'Træk for at flytte kortet. Zoom med to fingre eller brug knapperne. Lås kortet for at rulle på siden.',
    cover:'Distriktskort',beta:'Portal Beta',documents:'Distriktsformular · S-12',tools:'Kortbetjening',plus:'Zoom ind',minus:'Zoom ud',turn:'Rotér 45°',reset:'Nulstil visning'},
  en:{open:'View map',title:'Territory map',close:'Back to My territories',loading:'Loading the territory map…',
    error:'The map could not be loaded securely.',retry:'Try again',shape:'Geographical territory boundary',
    front:'Show S-12 front',hideFront:'Hide S-12 front',frontTitle:'S-12 front',
    frontLoading:'Loading the S-12 front…',frontError:'The S-12 front could not be loaded securely.',
    back:'Show S-12 back',backLoading:'Loading the S-12 back…',
    hideBack:'Hide S-12 back',backTitle:'S-12 back · Do-not-call',
    backAddress:'Approved address',backDate:'Date',backEmpty:'No approved addresses.',
    backError:'The S-12 back could not be loaded securely.',maps:'Open in Google Maps',confirmMaps:'Google Maps will receive the territory center. No addresses, territory numbers or IB details will be shared. Continue?',
    large:'Large map',small:'Close large map',rotateHint:'Turn your phone for a wider map.',
    zoomHint:'Only part of the map may be visible. Reset the view to see the whole territory.',
    lock:'Lock map',unlock:'Unlock map',locked:'Map locked. Swipe to scroll the page.',
    instructions:'Drag to pan. Pinch or use the controls to zoom. Lock the map to scroll the page.',
    cover:'Territory card',beta:'Portal Beta',documents:'Territory record · S-12',tools:'Map controls',plus:'Zoom in',minus:'Zoom out',turn:'Rotate 45°',reset:'Reset view'}
};
const actionCopies = {
  da:{return:'Aflever kort',retain:'Meld gennemgået og behold kort',complete:'Markér som gennemgået',
    confirmReturn:'Bekræft aflevering',confirmRetain:'Bekræft gennemgang',cancel:'Tilbage til Mine distrikter',
    returnIntro:'Kortet afleveres direkte, og du mister adgangen til kortet.',
    returnWithoutReview:'Kortet afleveres uden at registrere en gennemgang. Derefter har du ikke længere adgang til kortet.',
    returnWithReview:'Kortet afleveres, og dagens dato registreres som gennemgang. Derefter har du ikke længere adgang til kortet.',
    detailTitle:'Hvad vil du gøre med kortet?',retainIntro:'Du melder distriktet gennemgået og beholder kortet.',
    saving:'Afventer sikker kvittering fra Portal…',
    returned:'Afleveringen er gemt i Portal. Synkronisering med Desktop sker særskilt.',
    retained:'Gennemgangen er gemt i Portal, og du beholder kortet. Synkronisering med Desktop sker særskilt.',
    problem:'Der kom ingen kvittering. Opdatér Mine distrikter for at se, om ændringen blev gemt, før du prøver igen.',
    refresh:'Opdatér Mine distrikter'},
  en:{return:'Return territory',retain:'Report completed and keep territory',complete:'Mark as completed',
    confirmReturn:'Confirm return',confirmRetain:'Confirm completion',cancel:'Back to My territories',
    returnIntro:'The territory is returned directly and you lose access to it.',
    returnWithoutReview:'The territory will be returned without recording a completion. Afterward you can no longer open it.',
    returnWithReview:'The territory will be returned and today will be recorded as its completion date. Afterward you can no longer open it.',
    detailTitle:'What would you like to do with this territory?',retainIntro:'You report the territory completed and keep it assigned.',
    saving:'Waiting for a secure Portal receipt…',
    returned:'The return is saved in Portal. Desktop sync happens separately.',
    retained:'The completion is saved in Portal, and you keep the territory. Desktop sync happens separately.',
    problem:'No receipt came back. Refresh My territories to see whether the change was saved before trying again.',
    refresh:'Refresh My territories'}
};
const availableCopies = {
  da:{territory:'Distrikt',available:'Ledige kort',availableLoad:'Hent ledige kort',availableRefresh:'Opdater ledige kort',
    availableLoading:'Henter ledige kort…',availableEmpty:'Der er ingen ledige digitale kort.',
    availableError:'Ledige kort kunne ikke hentes sikkert.',
    cardReadDenied:'Du er logget ind, men Portal kunne ikke bekræfte kortlisten. Hvis det fortsætter, så bed administratoren tjekke status under Portal i Desktop.',availableVisits:'Besøgspunkter',
    coverIllustration:'Illustration',availableCompleted:'Sidst gennemgået', issued:'Udleveret', claim:'Tag kort', claimConfirm:'Bekræft udlevering',
    claimCancel:'Annuller', claimPending:'Afventer kvittering…', claimDone:'Kortet er gemt i Portal. Desktop synkroniserer særskilt.',
    claimUnknown:'Udleveringen kunne ikke bekræftes. Log ind igen, og se Mine distrikter før et nyt forsøg.'},
  en:{territory:'Territory',available:'Available territories',availableLoad:'Load available territories',availableRefresh:'Refresh available territories',
    availableLoading:'Loading available territories…',availableEmpty:'No digital territories are available.',
    availableError:'Available territories could not be loaded securely.',
    cardReadDenied:'You are signed in, but Portal could not verify the territory list. If this continues, ask the administrator to check Portal status in Desktop.',availableVisits:'Visit points',
    coverIllustration:'Illustration',availableCompleted:'Last completed', issued:'Assigned', claim:'Take territory', claimConfirm:'Confirm assignment',
    claimCancel:'Cancel', claimPending:'Waiting for a receipt…', claimDone:'The territory is saved in Portal. Desktop syncs separately.',
    claimUnknown:'Assignment could not be confirmed. Sign in again and check My territories before trying again.'}
};
const availableKeys = ['area','boundary_simplified','card_id','card_revision','generation',
                       'last_completed_date','name','number','projection_revision','visit_count'];

// Classify only the fixed, public denial code from a resolved protected read.
export function isProtectedListDenial(result) {
  return result?.status==='rejected' && result.error?.code==='DENIED';
}

export function availableTerritoryRows(result, includeBinding=false) {
  const invalid=()=>{throw new Error('Unconfirmed available territories');};
  if (!result || Object.keys(result).length!==1 || !Array.isArray(result.cards) || result.cards.length>1024) invalid();
  const ids=new Set();
  return result.cards.map(row=>{
    if (!row || Object.keys(row).length!==availableKeys.length ||
        !availableKeys.every(key=>Object.hasOwn(row,key))) invalid();
    const text=(value,max)=>typeof value==='string' && Array.from(value).length<=max;
    const count=value=>Number.isSafeInteger(value) && value>=0;
    const date=row.last_completed_date;
    if (typeof row.card_id!=='string' || !uuid.test(row.card_id) || ids.has(row.card_id) ||
        !text(row.number,40) || !row.number.trim() || !text(row.name,200) || !text(row.area,200) ||
        !Array.isArray(row.boundary_simplified) ||
        !['card_revision','projection_revision','generation'].every(key=>count(row[key])&&row[key]>0) ||
        (row.visit_count!==null&&!count(row.visit_count)) ||
        (date!==null&&(typeof date!=='string'||!/^\d{4}-\d{2}-\d{2}$/.test(date)||
          !Number.isFinite(Date.parse(date))||new Date(date).toISOString().slice(0,10)!==date))) invalid();
    ids.add(row.card_id);
    // Never retain the boundary. An opt-in claim view keeps only the opaque
    // binding in memory, never as a data attribute, name or URL.
    const item={number:row.number,name:row.name,area:row.area,visits:row.visit_count,completed:date};
    if (includeBinding) item.binding=Object.fromEntries(
      ['card_id','card_revision','projection_revision','generation'].map(key=>[key,row[key]]));
    return item;
  });
}
// These optional facts are already supplied by the protected Mine response.
export function mineCardFacts(row) {
  const clean = (value, limit) => typeof value === 'string' &&
    Array.from(value).length <= limit && !/[\u0000-\u001f\u007f]/u.test(value) ? value.trim() : '';
  const day = value => typeof value === 'string' && /^\d{4}-\d{2}-\d{2}$/.test(value) &&
    Number.isFinite(Date.parse(value)) && new Date(value).toISOString().slice(0,10) === value ? value : '';
  return {name:clean(row.name,160), area:clean(row.area,160),
    visits:Number.isSafeInteger(row.visit_count) && row.visit_count>=0 ? row.visit_count : null,
    completed:day(row.last_completed_date), issued:day(row.issued_date)};
}
// Only reviewed list facts reach the visual card. A generic illustration is
// deliberate: the list view never requests addresses or real map geometry.
function cardNode(tag, className='', text='') {
  const node=document.createElement(tag);
  if(className) node.className=className;
  if(text) node.textContent=text;
  return node;
}
function cardFact(label,value) {
  const fact=cardNode('div','territory-card-fact');
  fact.append(cardNode('dt','',label),cardNode('dd','',String(value)));
  return fact;
}
function cardFacts(facts,t,{includeIssued=false}={}) {
  const list=cardNode('dl','territory-card-facts');
  if(facts.visits!==null) list.append(cardFact(t.availableVisits,facts.visits));
  if(facts.completed) list.append(cardFact(t.availableCompleted,facts.completed));
  if(includeIssued&&facts.issued) list.append(cardFact(t.issued,facts.issued));
  return list;
}
function reviewedListCard(number,facts,tag,t) {
  const row=cardNode('li','territory-list-card');
  const cover=cardNode('div','territory-list-cover');
  cover.setAttribute('aria-hidden','true');
  // The reference demo has a full-width map at this position. In Portal
  // this list never fetches a real map; no data is used in the illustration.
  cover.append(cardNode('span','territory-cover-outline'),
    cardNode('span','territory-cover-label',t.coverIllustration));
  const body=cardNode('div','territory-list-body');
  const heading=cardNode('div','territory-list-heading');
  const title=cardNode('strong','',facts.name ? number+' · '+facts.name : t.territory+' '+number);
  heading.append(title,cardNode('span','territory-badge',tag));
  body.append(heading);
  if(facts.area&&facts.area!==facts.name) body.append(cardNode('p','territory-list-area',facts.area));
  const metrics=cardFacts(facts,t,{includeIssued:true});
  if(metrics.childElementCount) body.append(metrics);
  row.append(cover,body);
  return {row,body};
}
export function claimReceiptMatches(receipt, binding) {
  return !!receipt && Object.keys(receipt).length===5 &&
    typeof receipt.loan_id==='string' && uuid.test(receipt.loan_id) &&
    receipt.card_id===binding.card_id && receipt.generation===binding.generation &&
    receipt.loan_revision===1 && receipt.cycle_revision===1;
}
function cardMapBinding(row) {
  const out = Object.fromEntries(mapKeys.map(key=>[key,row[key]]));
  for(const key of ['card_id','loan_id']) if(typeof out[key]!=='string'||!uuid.test(out[key])) return null;
  for(const key of mapKeys.slice(2,-1)) if(!Number.isSafeInteger(out[key])||out[key]<1) return null;
  if(row.loan_type==='physical' ? out.generation!==null : !Number.isSafeInteger(out.generation)||out.generation<1) return null;
  return out;
}

export function projectMapOutline(rings) {
  return projectTerritory(rings)?.outline ?? null;
}

// Fit the rotated boundary at the default zoom without recentering a user's
// deliberate pan. Keep the same margins as the initial projected view.
export function fitTerritoryRotation(width,height,degrees) {
  if(degrees===0) return 1;
  const radians=degrees*Math.PI/180;
  const cos=Math.abs(Math.cos(radians)),sin=Math.abs(Math.sin(radians));
  return Math.min(1,306/(width*cos+height*sin),206/(width*sin+height*cos));
}

export function projectTerritory(rings) {
  if(!Array.isArray(rings)||rings.length<1||rings.length>64) return null;
  let total=0,minX=Infinity,maxX=-Infinity,minY=Infinity,maxY=-Infinity,anchor;
  const projected=[];
  for(const ring of rings) {
    if(!Array.isArray(ring)||ring.length<4||ring.length>10000||(total+=ring.length)>40000) return null;
    const points=[];
    for(const point of ring) {
      if(!Array.isArray(point)||point.length!==2||!point.every(Number.isFinite)) return null;
      const [lon,lat]=point;
      if(Math.abs(lon)>180||Math.abs(lat)>90) return null;
      anchor??=lon;
      const x=anchor+((lon-anchor+540)%360)-180;
      minX=Math.min(minX,x);maxX=Math.max(maxX,x);minY=Math.min(minY,lat);maxY=Math.max(maxY,lat);
      points.push([x,lat]);
    }
    if(points[0][0]!==points.at(-1)[0]||points[0][1]!==points.at(-1)[1]) return null;
    projected.push(points);
  }
  if(maxX===minX||maxY===minY) return null;
  const cosine=Math.max(.05,Math.cos((minY+maxY)*Math.PI/360)),
    scale=Math.min(306/((maxX-minX)*cosine),206/(maxY-minY)),cx=(minX+maxX)/2,cy=(minY+maxY)/2;
  const outline=projected.map(ring=>ring.map(([x,y],i)=>(i?'L':'M')
    +(180+(x-cx)*cosine*scale).toFixed(2)+' '+(130-(y-cy)*scale).toFixed(2)).join(' ')+' Z').join(' ');
  // Midpoint of the unwrapped bounds, independent of pan and zoom.
  const longitude=((cx+540)%360)-180;
  return {outline,center:cy.toFixed(5)+','+longitude.toFixed(5),width:(maxX-minX)*cosine*scale,height:(maxY-minY)*scale};
}

// A visually wrapped code may arrive from mobile mail with ASCII whitespace.
// Use only clipboard data from the ordinary paste gesture and never submit it.
function pasteInvitationCode(event,input,otpId){
 if(otpId!==null||event.defaultPrevented)return false;
 const copied=event.clipboardData?.getData('text/plain');
 if(typeof copied!=='string'||copied.length>256)return false;
 const code=copied.replace(/[ \t\r\n]+/g,'');
 if(!token.test(code))return false;
 event.preventDefault();
 input.value=code;
 return true;
}

export function mountPortalLogin(root, {accountId, createReadyClient, otpId=null, showMine=false, showMap=false, showActions=false, returnOnly=false, reviewOnReturn=false, showAvailable=false, autoLoadAvailable=false, showClaim=showAvailable, mapBrowserBack=false, localOnly=false, mountIbList=null, mountIbNote=null, mountIbCases=null, editIb=false, mountProposal=null, mountStatistics=null, mountCongregation=null, renderS12=null, readS12Back=null, shellLanguage=null, activatePasskeyOnSignIn=false,deviceInvitation=false,managePasskeys=false,onDeviceAdded=()=>{},restoredClient=null,onForgetSession=()=>{}}={}) {
  if (!root || root.children.length || typeof createReadyClient !== 'function'
      || (shellLanguage!==null && (!(shellLanguage instanceof HTMLSelectElement) || shellLanguage.ownerDocument!==root.ownerDocument))
      || (mountProposal !== null && (typeof mountProposal!=='function' || showMine || showAvailable))
      || (mountStatistics !== null && (typeof mountStatistics!=='function' || mountProposal))
      || (mountCongregation !== null && (typeof mountCongregation!=='function' || mountProposal || mountStatistics || !showMine))
      || typeof editIb!=='boolean' || (editIb&&!mountIbList)
      || (mountIbNote !== null && (typeof mountIbNote !== 'function' || !mountIbList))
      || (readS12Back !== null && (typeof readS12Back !== 'function' || !renderS12 || !mountIbList))
      || (renderS12 !== null && (typeof renderS12 !== 'function' || !showMap))
      || (mountIbCases !== null && (typeof mountIbCases !== 'function' || !mountIbList))
      || (mountIbList !== null && (typeof mountIbList !== 'function' || !showMap))
      || typeof showMine !== 'boolean' || typeof showMap !== 'boolean' || typeof showActions !== 'boolean' || typeof returnOnly !== 'boolean' || typeof reviewOnReturn !== 'boolean' || (reviewOnReturn && !showActions) || typeof showAvailable !== 'boolean' || typeof autoLoadAvailable !== 'boolean' || (autoLoadAvailable && !showAvailable) || typeof showClaim !== 'boolean' || (showClaim && !showAvailable) || typeof localOnly !== 'boolean' || ((showMap || showActions) && !showMine) || !uuid.test(String(accountId)) || (otpId !== null && !token.test(String(otpId))))
    throw new TypeError('Trusted Portal login composition required');
  if(typeof deviceInvitation!=='boolean'||(deviceInvitation&&otpId!==null)||typeof onDeviceAdded!=='function')
    throw new TypeError('Invalid additional passkey setup');
  if(typeof managePasskeys!=='boolean') throw new TypeError('Invalid passkey management composition');
  const passkeyPanel=managePasskeys ? '<section class="territory-account-card" data-own-passkeys hidden><h3></h3><button type="button" data-load-passkeys></button><p data-passkey-count></p><p role="status"></p><div data-passkey-rows></div></section>' : '';
  let deviceMode=deviceInvitation;
  // Constant markup. No account IDs, codes, server errors or receipts enter HTML.
  root.innerHTML = `<h2 data-auth-copy="title"></h2>
    <div class="auth-actions">
      <button type="button" data-auth-login data-auth-copy="login"></button>
      <button type="button" data-auth-invite aria-expanded="false" aria-controls="portal-invitation-form" data-auth-copy="invite"></button>
    </div>
    <form id="portal-invitation-form" autocomplete="off" hidden>
      <h3 data-auth-copy="inviteStep"></h3>
      <p id="portal-invitation-help" data-auth-copy="inviteHelp"></p>
      <label for="portal-invitation-code" data-auth-copy="${otpId ? 'otp' : 'token'}"></label>
      <input id="portal-invitation-code" aria-describedby="portal-invitation-help" type="password" autocapitalize="none" spellcheck="false" maxlength="${otpId ? '8' : '64'}" ${otpId ? 'inputmode="numeric"' : ''} required>
      <button type="submit" data-auth-copy="verify"></button>
    </form>
    <div id="portal-invitation-setup" hidden>
      <h3 data-auth-copy="setupStep"></h3>
      <p id="portal-invitation-setup-help" data-auth-copy="setupHelp"></p>
    </div>
    <button type="button" data-auth-continue data-auth-copy="ready" hidden></button>
    ${autoLoadAvailable ? '' : '<button type="button" data-auth-logout data-auth-copy="logout" hidden></button>'}
    ${autoLoadAvailable ? `<nav class="haos-territory-nav" hidden>
      ${Object.entries(navIcons).map(([key,path])=>`<button type="button" data-territory-tab="${key}">
        <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" aria-hidden="true">${path}</svg><span></span>
      </button>`).join('')}
    </nav><section class="mine-territories" data-portal-account aria-labelledby="portal-account-title" hidden>
      <button type="button" class="territory-nav-back" data-list-return></button>
      <h2 id="portal-account-title"></h2>
      <p class="territory-section-intro" data-account-state></p>
      <section class="territory-account-card"><h3 data-account-access></h3><p data-account-key-help></p></section>
      ${passkeyPanel}
      ${shellLanguage ? `<section class="territory-account-card territory-account-display"><h3 data-account-display></h3>
        <label><span data-account-language-label></span><select data-account-language>
          <option value="da" lang="da">Dansk</option><option value="en" lang="en">English</option>
        </select></label></section>` : ''}
      <section class="territory-account-card territory-account-guidance"><h3 data-account-shortcut-title></h3><p data-account-shortcut></p></section>
      <button type="button" data-auth-logout data-auth-copy="logout" hidden></button>
    </section><p data-claim-navigation-result role="status" hidden></p>` : ''}
    ${autoLoadAvailable ? '' : passkeyPanel}
    ${mountProposal ? '<section class="mine-territories" data-proposal hidden></section>' : ''}
    ${mountStatistics && showMine ? '<button type="button" data-stats-toggle aria-expanded="false" aria-controls="portal-fixture-statistics" hidden></button>' : ''}
    ${mountCongregation ? '<button type="button" data-stats-toggle aria-expanded="false" aria-controls="portal-congregation" hidden></button><section id="portal-congregation" class="mine-territories" data-congregation hidden></section>' : ''}
    ${mountStatistics ? '<section id="portal-fixture-statistics" class="mine-territories" data-fixture-stats hidden></section>' : ''}
    <p data-auth-status role="status" tabindex="-1"></p>
    ${showMine ? `<section class="mine-territories" aria-labelledby="mine-territories-title" hidden>
      <h2 id="mine-territories-title" data-auth-copy="mine"></h2>
      ${autoLoadAvailable ? '<p class="territory-section-intro" data-mine-intro></p>' : ''}
      <p data-mine-status role="status"></p>
      ${autoLoadAvailable ? '<p data-mine-help hidden></p>' : ''}
      <ul data-mine-list hidden></ul>
      <button type="button" data-mine-retry data-auth-copy="mineRetry" hidden></button>
      ${autoLoadAvailable ? '<button type="button" data-see-available></button>' : ''}
    </section>` : ''}
    ${showAvailable ? `<section class="mine-territories" data-available aria-labelledby="available-territories-title" hidden>
      ${autoLoadAvailable ? '<button type="button" class="territory-nav-back" data-list-return></button>' : ''}
      <h2 id="available-territories-title" data-auth-copy="available"></h2>
      ${autoLoadAvailable ? '<p class="territory-section-intro" data-available-intro></p>' : ''}
      <p data-available-status role="status"></p>
      <p data-available-help class="hint" hidden></p>
      <ul data-available-list hidden></ul>
      <button type="button" data-available-load></button>
      ${showMine?`<fieldset data-claim hidden>
        <legend data-claim-target></legend>
        <button type="button" data-claim-confirm data-auth-copy="claimConfirm"></button>
        <button type="button" data-claim-cancel data-auth-copy="claimCancel"></button>
      </fieldset>
      <p data-claim-result role="status" tabindex="-1"></p>`:''}
    </section>` : ''}
    ${showMap ? `<section class="territory-map" aria-labelledby="territory-map-title" hidden>
      <button type="button" data-map-close data-map-copy="close"></button>
      ${autoLoadAvailable ? '<div class="territory-detail-cover"><div class="territory-detail-mast"><span data-map-copy="cover"></span><span data-map-copy="beta"></span></div>' : ''}
      <div class="territory-detail-heading">
        ${autoLoadAvailable ? '<span class="territory-detail-number" aria-hidden="true"></span>' : ''}
        <div><h2 id="territory-map-title" tabindex="-1"></h2>${autoLoadAvailable ? '<p class="territory-detail-area"></p>' : ''}</div>
      </div>
      ${autoLoadAvailable ? '<div data-map-facts></div>' : ''}
      <p data-map-status role="status"></p>
      <button type="button" data-map-retry data-map-copy="retry" hidden></button>
      <dialog data-map-dialog aria-labelledby="territory-map-title"></dialog>
      <div data-map-body hidden>
        <svg data-map-viewport viewBox="0 0 360 260" role="img" tabindex="0" aria-describedby="territory-map-help">
          <g data-map-transform><path data-map-outline vector-effect="non-scaling-stroke"/></g>
        </svg>
        ${autoLoadAvailable ? '<div class="territory-map-openers">' : ''}
        <button type="button" data-map-size></button>
        ${autoLoadAvailable ? '<button type="button" data-map-google data-map-copy="maps"></button></div>' : ''}
        <p data-map-rotate data-map-copy="rotateHint"></p>
        <p data-map-zoom data-map-copy="zoomHint" role="status" hidden></p>
        <p id="territory-map-help" data-map-copy="instructions"></p>
        <div class="territory-map-tools" role="group">
          ${autoLoadAvailable ? '' : '<button type="button" data-map-google data-map-copy="maps"></button>'}
          <button type="button" data-map-lock></button>
          <button type="button" data-map-command="plus" data-map-copy="plus"></button>
          <button type="button" data-map-command="minus" data-map-copy="minus"></button>
          <button type="button" data-map-command="turn" data-map-copy="turn"></button>
          <button type="button" data-map-command="reset" data-map-copy="reset"></button>
        </div>
      </div>
      ${autoLoadAvailable ? '</div>' : ''}
      ${renderS12 ? `
        ${autoLoadAvailable ? '<section class="territory-document-section" data-map-documents aria-labelledby="portal-front-title" hidden><h3 id="portal-front-title" data-map-copy="frontTitle"></h3>' : ''}
        <button type="button" data-front hidden aria-controls="portal-s12-front"></button>
        <p data-s12-status role="status"></p>
        <div id="portal-s12-front" data-front-view></div>
        ${autoLoadAvailable ? '</section>' : ''}
        ${readS12Back ? `
          ${autoLoadAvailable ? '<section class="territory-document-section" data-map-back-panel aria-labelledby="portal-back-title" hidden><h3 id="portal-back-title" data-map-copy="backTitle"></h3>' : ''}
          <button type="button" data-back hidden aria-controls="portal-s12-back"></button>
          <p data-back-status role="status"></p>
          <div id="portal-s12-back" data-back-view></div>
          ${autoLoadAvailable ? '</section>' : ''}` : ''}` : ''}
      ${mountIbNote ? '<section data-map-address hidden></section><section data-map-note hidden></section>' : ''}
      ${mountIbList ? '<div data-map-ib hidden></div>' : ''}
      ${mountIbCases ? '<section data-map-ib-cases hidden></section>' : ''}
      ${autoLoadAvailable&&showActions ? `<section class="territory-document-section territory-detail-actions"
          data-map-loan-actions aria-labelledby="territory-detail-actions-title" hidden>
        <h3 id="territory-detail-actions-title"></h3>
        <div class="territory-loan-choices">
          <button type="button" data-map-loan="return"></button>
          ${returnOnly ? '' : '<button type="button" data-map-loan="retain"></button>'}
        </div>
      </section>` : ''}
    </section>` : ''}
    ${showActions ? `<section class="territory-actions" aria-labelledby="territory-action-title" hidden>
      <h2 id="territory-action-title" tabindex="-1"></h2>
      <p id="portal-loan-description" data-loan-description></p>
      <label><input type="checkbox" data-loan-complete checked> <span data-loan-copy="complete"></span></label>
      <p data-loan-progress role="status"></p>
      <button type="button" data-loan-confirm aria-describedby="portal-loan-description"></button>
      <button type="button" data-loan-cancel data-loan-copy="cancel"></button>
    </section>
    <p data-loan-result role="status" tabindex="-1" hidden></p>
    <button type="button" data-loan-refresh hidden></button>` : ''}`;
  if(autoLoadAvailable) root.classList.add('reviewed-portal-cards');
  const q = key => root.querySelector(key);
  const accountLanguage=q('[data-account-language]');
  accountLanguage?.addEventListener('change',()=>{
    if(stage!=='confirmed'||disposed||territoryTab!=='account'||!['da','en'].includes(accountLanguage.value)) return;
    if(shellLanguage.value!==accountLanguage.value){
      shellLanguage.value=accountLanguage.value;
      shellLanguage.dispatchEvent(new Event('change'));
    }
  });
  const login = q('[data-auth-login]'), invite = q('[data-auth-invite]'), form = q('form');
  const input = q('input'), next = q('[data-auth-continue]'), logout = q('[data-auth-logout]');
  const status = q('[data-auth-status]');
  const proposalRoot=q('[data-proposal],[data-fixture-stats],[data-congregation]');
  const mountAuxPanel=mountProposal??mountStatistics??mountCongregation;
  const statsToggle=q('[data-stats-toggle]');
  const mobileNav=q('.haos-territory-nav'), accountView=q('[data-portal-account]');
  const header = mobileNav && root.ownerDocument.querySelector('.haos-portal .haos-header');
  const accountShortcut = header ? document.createElement('button') : null;
  if(accountShortcut){
    accountShortcut.type='button';
    accountShortcut.className='portal-account-shortcut';
    accountShortcut.hidden=true;
    accountShortcut.innerHTML='<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" aria-hidden="true"><circle cx="12" cy="8" r="4"/><path d="M4 21v-2a8 6 0 0 1 16 0v2"/></svg>';
    accountShortcut.addEventListener('click',()=>{
      if(mobileNav.hidden || root.inert || disposed) return;
      mobileNav.querySelector('[data-territory-tab="account"]').click();
      if(!accountView.hidden){
        const title=accountView.querySelector('h2');
        title.tabIndex=-1;
        title.focus();
      }
    });
    header.append(accountShortcut);
  }
  const navigationResult=q('[data-claim-navigation-result]');
  let territoryTab='mine',statsOpen=false;
  const reconnectReads=new Set();
  function retryVisibleCardListOnReconnect(){
    // Retry an offline read, not a protected denial or any mutation.
    if(stage!=='confirmed'||disposed||statsOpen||passkeyPending||mapRow||actionDraft||claimRow||
       mineRead||availableRead||mapRead||actionRead) return;
    if(!reconnectReads.delete(territoryTab))return;
    if(territoryTab==='mine'&&mineState==='mineError')void loadMine();
    if(territoryTab==='available'&&availableState==='availableError')void loadAvailable();
  }

  function waitingForSelectedCardList(tab){
    return !!(mobileNav && territoryTab===tab && stage==='confirmed' && !statsOpen &&
      (tab==='mine' ? !mineState&&availableRead : tab==='available'&&!availableState&&mineRead));
  }

  async function loadSelectedCardList(tab){
    if(tab!=='mine'&&tab!=='available')return;
    const owner=client, pending=mineRead||availableRead;
    // Keep the shared authenticated request single-flight. Never abort a
    // request just because a tab changed; only the current tab may queue next.
    if(pending)try{await pending;}catch{}
    if(!owner || client!==owner || stage!=='confirmed' || disposed || territoryTab!==tab ||
       statsOpen || mapRow || actionDraft || claimRow || passkeyPending) return;
    if(tab==='mine'&&!mineState)await loadMine();
    if(tab==='available'&&!availableState)await loadAvailable();
  }
  mobileNav?.addEventListener('click', event=>{
    const button=event.target.closest('button[data-territory-tab]');
    if(!button||stage!=='confirmed'||disposed||mapRow||actionDraft||claimRow||statsOpen||passkeyPending) return;
    if(territoryTab==='account' && button.dataset.territoryTab!=='account') clearPasskeyLabels();
    territoryTab=button.dataset.territoryTab;
    if(!Object.hasOwn(navIcons,territoryTab))return;
    if(navigationResult){navigationResult.hidden=true;navigationResult.textContent='';}
    paint();
    void loadSelectedCardList(territoryTab);
  });
  for(const back of root.querySelectorAll('[data-list-return]')){
    back.addEventListener('click',()=>{
      mobileNav.querySelector('[data-territory-tab="mine"]').click();
      const title=q('#mine-territories-title');
      if(mine&&!mine.hidden&&title){title.tabIndex=-1;title.focus();}
    });
  }
  q('[data-see-available]')?.addEventListener('click',()=>{
    mobileNav.querySelector('[data-territory-tab="available"]').click();
    const title=q('#available-territories-title');
    if(!available.hidden) {title.tabIndex=-1;title.focus();}
  });
  const auxiliaryOps=mountCongregation?['groups.mine','statistics.congregation','groups.publisher.propose','groups.publisher.receipt']:
    mountStatistics?['statistics.congregation']:['groups.mine','groups.publisher.propose','groups.publisher.fixture.receipt'];
  let proposalPanel=null,proposalPending=null;
  const passkeySection=q('[data-own-passkeys]'), loadPasskeys=q('[data-load-passkeys]');
  const passkeyList=q('[data-passkey-rows]'), passkeyStatus=passkeySection?.querySelector('[role=status]');
  let passkeyRows=[],passkeyPending=null,passkeyMessage='',passkeyGeneration=0;
  function clearPasskeyLabels() {
    passkeyGeneration++;
    passkeyRows=[];passkeyMessage='';
    passkeyList?.replaceChildren();
  }
  function paintPasskeyLabels(lang,rebuild=false) {
    if(!passkeySection) return;
    const en=lang==='en';
    passkeySection.hidden=stage!=='confirmed'||(mobileNav&&(territoryTab!=='account'||statsOpen));
    passkeySection.querySelector('h3').textContent=en?'Your passkeys':'Dine adgangsnøgler';
    loadPasskeys.textContent=passkeyRows.length?(en?'Refresh passkeys':'Opdatér adgangsnøgler'):(en?'Show passkeys':'Vis adgangsnøgler');
    loadPasskeys.disabled=!!(passkeyPending||mineRead||availableRead||mapRead||actionRead||proposalPending);
    passkeySection.querySelector('[data-passkey-count]').textContent=passkeyRows.length ? (en?`Active passkeys: ${passkeyRows.length}`:`Aktive adgangsnøgler: ${passkeyRows.length}`) : '';
    passkeyStatus.textContent=({
      loading:en?'Checking passkeys…':'Kontrollerer adgangsnøgler…',
      saved:en?'Name saved.':'Navnet er gemt.',
      failed:en?'Could not confirm the change. Reload the passkey list before trying again.':'Ændringen kunne ikke bekræftes. Hent nøglerne igen, før du prøver igen.',
      unavailable:en?'Passkeys could not be loaded.':'Adgangsnøglerne kunne ikke hentes.'
    })[passkeyMessage] || '';
    if(!rebuild && passkeyList.dataset.language===lang) {
      for(const field of passkeyList.querySelectorAll('input,button')) field.disabled=loadPasskeys.disabled||(field.hasAttribute('data-remove-passkey')&&passkeyRows.length<2);
      return;
    }
    passkeyList.dataset.language=lang;
    passkeyList.replaceChildren(...passkeyRows.map((row,index)=>{
      const editor=document.createElement('form'), label=document.createElement('label');
      const field=document.createElement('input'), save=document.createElement('button'), remove=document.createElement('button');
      const fallback=en?`Passkey ${index+1}`:`Adgangsnøgle ${index+1}`;
      label.textContent=fallback;
      field.type='text';field.maxLength=48;field.required=true;field.autocomplete='off';
      field.placeholder=fallback;field.value=row.label;
      label.append(field);
      save.type='submit';save.textContent=en?'Save name':'Gem navn';
      field.disabled=save.disabled=loadPasskeys.disabled;
      remove.type='button';remove.dataset.removePasskey='';
      remove.textContent=en?'Remove passkey':'Fjern adgangsnøgle';
      remove.disabled=loadPasskeys.disabled||passkeyRows.length<2;
      if(passkeyRows.length<2) remove.title=en?'Your last passkey must be kept.':'Din sidste adgangsnøgle skal bevares.';
      remove.addEventListener('click',()=>{
        if(remove.disabled||!passkeyRows.includes(row))return;
        if(!window.confirm(en?`Remove “${row.label||fallback}”? Portal signs out on all devices. Make sure you can use another passkey.`
          :`Fjern “${row.label||fallback}”? Portal logger ud på alle enheder. Vær sikker på, at du kan bruge en anden nøgle.`)) return;
        void requestPasskeys(row,'',true);
      });
      editor.append(label,save,remove);
      editor.addEventListener('submit',event=>{
        event.preventDefault();
        if(field.value.trim() && field.value.trim()!==row.label) void requestPasskeys(row,field.value);
      });
      return editor;
    }));
  }
  async function requestPasskeys(row=null,label='',remove=false) {
    if(!passkeySection||passkeySection.hidden||stage!=='confirmed'||!client||disposed
       ||passkeyPending||mineRead||availableRead||mapRead||actionRead||proposalPending
       ||(row&&!passkeyRows.includes(row))) return;
    const current=client,generation=passkeyGeneration;
    const live=()=>!disposed&&current===client&&stage==='confirmed'&&generation===passkeyGeneration;
    if(remove&&(!row||passkeyRows.length<2)) return;
    const pending=Promise.resolve().then(()=>current.send(remove?'passkeys.remove':row?'passkeys.rename':'passkeys.mine',
      remove?{ref:row.ref}:row?{ref:row.ref,label}:{}));
    passkeyPending=pending;passkeyMessage='loading';paint();
    try {
      const result=await pending;
      if(!live()) return;
      if(remove) {
        if(result?.removed!==true||result?.closed!==true)throw new Error('Unconfirmed passkey removal');
        reset('keyRemoved');
        return;
      }
      if(!Array.isArray(result?.passkeys)||result.passkeys.length<1||result.passkeys.length>16
        ||result.passkeys.some(item=>!item||Object.keys(item).length!==2
          ||typeof item.ref!=='string'||!/^[a-f0-9]{64}$/.test(item.ref)
          ||typeof item.label!=='string'||[...item.label].length>48)
        ||new Set(result.passkeys.map(x=>x.ref)).size!==result.passkeys.length) throw new Error('Unconfirmed passkeys');
      passkeyRows=result.passkeys;passkeyMessage=row?'saved':'';
    } catch {
      if(live()) {passkeyRows=[];passkeyMessage=row?'failed':'unavailable';}
    } finally {
      if(passkeyPending===pending)passkeyPending=null;
      if(live()){paintPasskeyLabels(document.documentElement.lang,true);paint();}
    }
  }
  loadPasskeys?.addEventListener('click',()=>void requestPasskeys());

  const mine = q('[aria-labelledby="mine-territories-title"]'), mineStatus = q('[data-mine-status]');
  const mineList = q('[data-mine-list]'), mineRetry = q('[data-mine-retry]'), mineHelp = q('[data-mine-help]');
  let mineState = '', mineRows = [], mineRead = null, mineAbort = null, mineVersion = 0;
  const available=q('[data-available]'), availableStatus=q('[data-available-status]');
  const availableHelp=q('[data-available-help]');
  const availableList=q('[data-available-list]'), availableLoad=q('[data-available-load]');
  const claim=q('[data-claim]'), claimTarget=q('[data-claim-target]'), claimResult=q('[data-claim-result]');
  const claimConfirm=q('[data-claim-confirm]'), claimCancel=q('[data-claim-cancel]');
  let availableRead=null, availableAbort=null, availableVersion=0, availableState='', availableRows=[];
  let claimRow=null, claimMessage='', claimBlocked=false;
  const map=q('.territory-map'), mapTitle=q('#territory-map-title'), mapPath=q('[data-map-outline]');
  const mapStatus=q('[data-map-status]'), mapView=q('[data-map-viewport]'), mapTransform=q('[data-map-transform]');
  let mapRow=null,mapState='',path='',mapRead=null,mapAbort=null,mapVersion=0,mapPosition={x:0,y:0,z:1,a:0},mapLocked=false,mapCenter=null,mapFit=null;
  const pointers=new Map();
  // The reviewed HAOS view and the fictional trial opt in. History stores an opaque
  // view marker, never a card identifier, geometry, address or credential.
  const mapHistoryKey=map&&mapBrowserBack&&typeof globalThis.crypto?.randomUUID==='function'
    ? globalThis.crypto.randomUUID() : null;
  let mapBackTimer=null;
  let mapReturnScroll=null;
  const ownsMapEntry=()=>!!mapHistoryKey&&window.history.state?.ltmFictionalMap===mapHistoryKey;
  function forgetMapEntry() {
    if (ownsMapEntry()) {
      try { window.history.replaceState(null,''); } catch {}
    }
  }
  function mapPopped() {
    clearTimeout(mapBackTimer);mapBackTimer=null;
    if (mapRow&&!ownsMapEntry()) closeMap();
    else if (!mapRow) forgetMapEntry(); // Forward never reopens protected content.
  }
  function closeMapFromUI() {
    const traverse=ownsMapEntry();
    closeMap();
    if (!traverse) return;
    try {
      mapBackTimer=setTimeout(()=>{mapBackTimer=null;},500);
      window.history.back();
    } catch { clearTimeout(mapBackTimer);mapBackTimer=null; }
  }
  const frontButton=q('[data-front]'), frontView=q('[data-front-view]');
  const backButton=q('[data-back]'), backView=q('[data-back-view]');
  const s12Status=q('[data-s12-status]');
  let frontState='',backState='',backRows=[];
  function clearS12() {
    frontState='';backState='';backRows=[];
    const canvas=frontView?.querySelector('canvas');
    if(canvas) canvas.width=0;
    frontView?.replaceChildren();backView?.replaceChildren();
  }
  function paintBack(t) {
    if(!backButton)return;
    backButton.hidden=mapState!=='ready'||mapRow?.type!=='digital'||mapDialog.open;
    const panel=map.querySelector('[data-map-back-panel]');
    if(panel) panel.hidden=backButton.hidden;
    const status=q('[data-back-status]');
    const message=backState==='loading'?t.backLoading:backState==='backError'?t.backError:'';
    if(status.textContent!==message) status.textContent=message;
    backButton.disabled=!!mapRead;
    backButton.textContent=backState==='visible'?t.hideBack:t.back;
    backButton.setAttribute('aria-expanded',String(backState==='visible'));
    if(backState!=='visible'){backView.replaceChildren();return;}
    const doc=backView.ownerDocument,table=doc.createElement('table');
    const caption=table.createCaption();caption.textContent=t.backTitle;
    const heading=table.createTHead().insertRow();
    for(const text of [t.backAddress,t.backDate]){
      const cell=doc.createElement('th');cell.scope='col';cell.textContent=text;heading.append(cell);
    }
    const body=table.createTBody();
    for(const {address,date} of backRows){
      const row=body.insertRow(),time=doc.createElement('time');
      row.insertCell().textContent=address;time.dateTime=time.textContent=date;
      row.insertCell().append(time);
    }
    if(!backRows.length){const cell=body.insertRow().insertCell();cell.colSpan=2;cell.textContent=t.backEmpty;}
    backView.replaceChildren(table);
  }
  const mapDialog=q('[data-map-dialog]'), mapBody=q('[data-map-body]'), mapSize=q('[data-map-size]');
  function resizeMap(large) {
    pointers.clear();
    if(large) {
      if(frontState==='loading'||backState==='loading') mapAbort?.abort();
      clearS12();ibPanel?.clear();ibCases?.clear();
      mapDialog.append(mapBody);
      mapDialog.showModal();
    } else {
      mapDialog.close();
      mapDialog.after(mapBody);
      if(mapState==='ready' && mapRow?.type==='digital') {ibPanel?.setCard(mapRow.binding);ibCases?.setCard(mapRow.binding);}
    }
    paintMap();
    mapSize.focus({preventScroll:true});
  }
  const actions=q('.territory-actions'), actionQuestion=q('#territory-action-title');
  const actionDescription=q('[data-loan-description]'), actionComplete=q('[data-loan-complete]');
  const actionProgress=q('[data-loan-progress]'), actionResult=q('[data-loan-result]');
  const actionConfirm=q('[data-loan-confirm]'), actionCancel=q('[data-loan-cancel]');
  const actionRefresh=q('[data-loan-refresh]');
  let actionDraft=null,actionMessage='',actionRead=null,actionVersion=0;
  let client = null, options = null, expires = 0, timer = null, stage = 'idle', note = '', disposed = false;

  // The host may install this only alongside its explicitly enabled synthetic
  // IB composition. Neither a URL flag nor card payload can activate it.
  const ibPanel=mountIbList ? mountIbList(q('[data-map-ib]'),{read:readMapIb,edit:editIb?sendMapNote:null}) : null;
  const ibNote=mountIbNote ? mountIbNote(q('[data-map-note]'),{send:sendMapNote}) : null;
  const ibAddress=mountIbNote ? mountIbNote(q('[data-map-address]'),{send:sendMapNote,addressMode:true}) : null;
  const ibCases=mountIbCases ? mountIbCases(q('[data-map-ib-cases]'),
    {read:(binding,signal)=>readMapIb(binding,signal,'ib.cases.mine')}) : null;
  async function sendMapNote(operation,fields) {
    const allowed=['ib.note.requests','ib.address.reports','ib.cases'];
    if(editIb) allowed.push('ib.date.requests','ib.delete.requests');
    if(!allowed.includes(operation)||disposed||stage!=='confirmed'||
       !client||mapState!=='ready'||mapRow?.type!=='digital'||!mapRow.binding||
       mapDialog.open||mapRead||mineRead||availableRead||actionRead) throw new Error('Unavailable');
    const current=client,row=mapRow,version=mapVersion;
    const request=Promise.resolve().then(()=>current.send(operation,{...fields,...row.binding}));
    mapRead=request;paintMap();
    try {
      const result=await request;
      if(disposed||stage!=='confirmed'||client!==current||mapRow!==row||mapVersion!==version)
        throw new Error('Unconfirmed IB context');
      return result;
    } finally { if(mapRead===request){mapRead=null;if(!disposed) paintMap();} }
  }
  async function readMapIb(binding, signal, operation='ib.entries') {
    if (disposed || stage!=='confirmed' || !client || mapState!=='ready' ||
        mapRow?.type!=='digital' || !mapRow.binding || mineRead || mapRead || availableRead || actionRead || mapDialog.open ||
        actionDraft || signal.aborted || !mapKeys.every(key=>binding[key]===mapRow.binding[key]))
      throw new Error('Unconfirmed IB context');
    const current=client, row=mapRow, version=mapVersion;
    const read=Promise.resolve().then(()=>current.send(operation,row.binding,undefined,signal));
    mapRead=read;paintMap();
    try {
      const result=await read;
      if(disposed||stage!=='confirmed'||client!==current||mapRow!==row||mapVersion!==version||signal.aborted)
        throw new Error('Unconfirmed IB context');
      return result;
    } finally { if(mapRead===read){mapRead=null;if(!disposed) paintMap();} }
  }

  function paint() {
    const lang = document.documentElement.lang === 'en' ? 'en' : 'da';
    const t = {...words[lang], ...availableCopies[lang]};
    if(deviceMode){t.title=t.deviceTitle;t.inviteHelp=t.deviceHelp;}
    login.hidden=deviceMode;
    if(localOnly) t.claimDone=lang==='en'
      ? 'Test card saved here. Nothing was sent to Desktop.'
      : 'Testkortet er gemt her. Intet er sendt til Desktop.';
    root.querySelectorAll('[data-auth-copy]').forEach(node => { node.textContent=t[node.dataset.authCopy]; });
    if (root.closest('.haos-portal')) logout.textContent = lang==='en'?'Sign out':'Log ud';
    status.textContent = t[note] || '';
    root.dataset.authState = stage;
    login.disabled = invite.disabled = stage !== 'idle';
    form.querySelector('button').disabled = input.disabled = stage !== 'idle';
    next.hidden = stage !== 'ready';
    const settingUp = stage === 'ready' && note === 'readyEnroll';
    root.querySelector('#portal-invitation-setup').hidden = !settingUp;
    if (settingUp) next.setAttribute('aria-describedby','portal-invitation-setup-help');
    else next.removeAttribute('aria-describedby');
    paintPasskeyLabels(lang);
    logout.hidden = stage !== 'confirmed' || (mobileNav && territoryTab!=='account');
    if (mobileNav) {
      const nav=navCopy[lang];
      mobileNav.hidden=stage!=='confirmed'||!!mapRow||!!actionDraft||!!claimRow||statsOpen;
      if(accountShortcut){
        accountShortcut.hidden=mobileNav.hidden||territoryTab==='account';
        accountShortcut.setAttribute('aria-label',nav.openAccount);
        accountShortcut.title=nav.openAccount;
      }
      mobileNav.setAttribute('aria-label',nav.label);
      for(const button of mobileNav.querySelectorAll('button')){
        button.querySelector('span').textContent=nav[button.dataset.territoryTab];
        if(button.dataset.territoryTab===territoryTab) button.setAttribute('aria-current','page');
        else button.removeAttribute('aria-current');
      }
      accountView.hidden=stage!=='confirmed'||territoryTab!=='account'||statsOpen||!!mapRow||!!actionDraft;
      accountView.querySelector('h2').textContent=nav.account;
      for(const back of root.querySelectorAll('[data-list-return]')) back.textContent='‹ '+nav.back;
      accountView.querySelector('[data-account-access]').textContent=nav.accessTitle;
      accountView.querySelector('[data-account-state]').textContent=nav.state;
      accountView.querySelector('[data-account-key-help]').textContent=nav.keyHelp;
      if(accountLanguage){
        q('[data-account-display]').textContent=nav.display;
        q('[data-account-language-label]').textContent=nav.language;
        accountLanguage.value=lang;
      }
      accountView.querySelector('[data-account-shortcut-title]').textContent=nav.shortcutTitle;
      accountView.querySelector('[data-account-shortcut]').textContent=nav.shortcut;
      const mineIntro=q('[data-mine-intro]'),seeAvailable=q('[data-see-available]');
      if(mineIntro) mineIntro.textContent=nav.mineIntro;
      if(seeAvailable) seeAvailable.textContent=nav.seeAvailable;
      q('[data-available-intro]').textContent=nav.availableIntro;
    }
    if (statsToggle) {
      statsToggle.hidden=stage!=='confirmed' || !!mapRow || !!actionDraft || !!claimRow;
      statsToggle.disabled=!!(mineRead||mapRead||actionRead||availableRead||proposalPending);
      statsToggle.setAttribute('aria-expanded',String(statsOpen));
      statsToggle.textContent=statsOpen
        ? (lang==='en'?'Back to territories':'Tilbage til distrikter')
        : mountCongregation ? (lang==='en'?'Group and statistics':'Gruppe og statistik')
          : (lang==='en'?'Show congregation statistics':'Vis menighedens statistik');
    }
    const panelVisible=stage==='confirmed' && (!statsToggle || statsOpen);
    if (proposalRoot) {
      if (panelVisible && !proposalPanel) {
        proposalPanel=mountAuxPanel(proposalRoot,{language:lang, send(operation,payload){
          if (stage!=='confirmed' || !client || proposalPending || (mountCongregation && !statsOpen)
              || !auxiliaryOps.includes(operation))
            throw new Error('No current panel session');
          const pending=client.send(operation,payload);
          proposalPending=pending;
          const settle=()=>{if(proposalPending===pending){proposalPending=null;if(statsToggle) paint();}};
          void pending.then(settle,settle);
          return pending;
        }});
      }
      if (panelVisible) proposalPanel?.setLanguage(lang);
      else clearProposal();
    }
    paintAvailable(t);
    if ((statsOpen || (mobileNav && territoryTab!=='available')) && available) available.hidden=true;
    if (!mine) return;
    const mineWaiting=waitingForSelectedCardList('mine');
    mine.hidden = stage !== 'confirmed' || (!mineState&&!mineWaiting) || !!mapRow || !!actionDraft || statsOpen || (mobileNav && territoryTab!=='mine');
    mineList.setAttribute('aria-busy', String(mineWaiting||mineState === 'mineLoading'));
    mineStatus.textContent = mineWaiting?t.cardListWaiting:t[mineState] || '';
    const cardsBusy = !!(mineRead||availableRead||mapRead||actionRead);
    mineRetry.hidden = !mineState || actionMessage==='problem';
    mineRetry.textContent = t[mineState==='mineError' ? 'mineRetry' : 'mineRefresh'];
    mineRetry.disabled = cardsBusy || !!claimRow;
    if (mineHelp) {
      mineHelp.hidden = !['mineEmpty','mineError'].includes(mineState);
      mineHelp.textContent = mineState==='mineError'
        ? (mineStatus.dataset.readFailure==='protected-rejected'?t.cardReadDenied:lang==='en'?'The list was not loaded. Try again before asking for another assignment.':'Listen blev ikke hentet. Prøv igen, før du beder om en ny udlevering.')
        : (lang==='en'?'Only digital assignments appear here. Paper assignments stay in Desktop.':'Kun digitale udleveringer vises her. Papirudleveringer bliver i Desktop.');
    }
    mineList.hidden = !mineRows.length;
    mineList.replaceChildren(...mineRows.map((item,index) => {
      const {number,type,binding}=item;
      const row=document.createElement('li'), label=document.createElement('strong');
      const badge=document.createElement('span'); badge.className='territory-badge';
      label.textContent = `${t.territory} ${number}`; badge.textContent=t[type];
      row.append(label,badge);
      const {facts}=item, ft=availableCopies[lang];
      const layout=autoLoadAvailable
        ? reviewedListCard(number,facts,type==='physical'?t.physical:lang==='en'?'Assigned':'Udleveret',ft) : null;
      const content=layout?.body??row;
      const metadata=document.createElement('div');
      metadata.className='mine-card-facts';
      for (const value of [facts.name,facts.area === facts.name ? '' : facts.area,
        facts.visits === null ? '' : `${ft.availableVisits}: ${facts.visits}`,
        facts.completed ? `${ft.availableCompleted}: ${facts.completed}` : '',
        facts.issued ? `${ft.issued}: ${facts.issued}` : '']) {
        if (!value) continue;
        const detail=document.createElement('span');
        detail.textContent=value; metadata.append(detail);
      }
      if(!layout&&metadata.childElementCount) row.append(metadata);
      if(binding&&showMap){
        const button=document.createElement('button'), mt=mapCopies[document.documentElement.lang==='en'?'en':'da'];
        button.type='button';button.className='territory-primary';button.dataset.mapIndex=String(index);button.textContent=mt.open;
        // A cancelled read can still be settling when focus returns here.
        // Keep the button focusable but let the read guard block activation.
        button.setAttribute('aria-disabled',String(cardsBusy));
        button.setAttribute('aria-label',mt.open+' · '+label.textContent);content.append(button);
      }
      if(binding&&showActions&&type==='digital'){
        const group=document.createElement('div'), at=actionLanguage();
        group.className='territory-loan-choices';
        for(const kind of returnOnly ? ['return'] : ['return','retain']){
          const button=document.createElement('button');button.type='button';button.dataset.loanChoice=kind;
          button.dataset.loanIndex=String(index);button.textContent=at[kind];
          button.disabled=!!(actionRead||mapRead||mineRead||availableRead||actionMessage==='problem');
          button.setAttribute('aria-label',at[kind]+' · '+label.textContent);group.append(button);
        }
        content.append(group);
      }
      return layout?.row??row;
    }));
    paintMap();paintActions();
  }
  function paintMap() {
    if (!map) return;
    const t=mapCopies[document.documentElement.lang==='en'?'en':'da'];
    ibAddress?.setBlocked(!!mapRead);
    ibAddress?.setLanguage(document.documentElement.lang);
    ibNote?.setBlocked(!!mapRead);
    ibNote?.setLanguage(document.documentElement.lang);
    ibPanel?.setBlocked?.(!!mapRead);
    ibPanel?.setLanguage(document.documentElement.lang);
    ibCases?.setLanguage(document.documentElement.lang);
    map.querySelectorAll('[data-map-copy]').forEach(el=>{el.textContent=t[el.dataset.mapCopy];});
    map.hidden=!mapRow||stage!=='confirmed';
    mapTitle.textContent=mapRow?t.title+' · '+mapRow.number:t.title;
    if(autoLoadAvailable) {
      map.querySelector('.territory-detail-number').textContent=mapRow?.number??'';
      const facts=mapRow?.facts;
      if(facts?.name) mapTitle.textContent=facts.name;
      map.querySelector('.territory-detail-area').textContent=facts?.area!==facts?.name ? facts?.area??'' : '';
      const card=map.querySelector('[data-map-facts]');
      card.replaceChildren();
      if(facts) {
        const lang=document.documentElement.lang==='en'?'en':'da';
        const metrics=cardFacts(facts,availableCopies[lang],{includeIssued:true});
        if(metrics.childElementCount) card.append(metrics);
      }
    }
    const mapLoanActions=map.querySelector('[data-map-loan-actions]');
    if(mapLoanActions){
      const copy=actionLanguage();
      mapLoanActions.hidden=mapState!=='ready'||mapRow?.type!=='digital'||!mapRow.binding;
      mapLoanActions.querySelector('h3').textContent=copy.detailTitle;
      mapLoanActions.querySelectorAll('[data-map-loan]').forEach(button=>{
        button.textContent=copy[button.dataset.mapLoan];
        button.disabled=!!(mineRead||mapRead||actionRead||availableRead||mapDialog.open||
          frontState==='loading'||backState==='loading'||proposalPending||actionMessage==='problem');
      });
    }
    mapStatus.textContent=t[mapState]||'';
    map.querySelector('[data-map-retry]').hidden=mapState!=='error';
    map.querySelector('[data-map-retry]').disabled=!!mapRead;
    map.querySelector('[data-map-body]').hidden=mapState!=='ready';
    const lockButton=map.querySelector('[data-map-lock]');
    lockButton.textContent=mapLocked?t.unlock:t.lock;
    lockButton.setAttribute('aria-describedby','territory-map-help');
    map.querySelector('[data-map-copy="instructions"]').textContent=mapLocked?t.locked:t.instructions;
    map.querySelectorAll('[data-map-command]').forEach(button=>{button.disabled=mapLocked;});
    if(frontButton) {
      const documents=map.querySelector('[data-map-documents]');
      if(documents) documents.hidden=mapState!=='ready';
      frontButton.hidden=mapState!=='ready';
      frontButton.disabled=!!mapRead;
      frontButton.textContent=frontState==='visible'?t.hideFront:t.front;
      frontButton.setAttribute('aria-expanded',String(frontState==='visible'));
      if(frontState==='visible') frontView.firstChild.setAttribute('aria-label',t.frontTitle);
      const message=frontState==='loading'?t.frontLoading:frontState==='error'?t.frontError:'';
      if(s12Status.textContent!==message) s12Status.textContent=message;
    }
    paintBack(t);
    mapSize.textContent=mapDialog.open?t.small:t.large;
    mapView.classList.toggle('locked',mapLocked);
    mapView.setAttribute('aria-label',t.shape);
    map.querySelector('.territory-map-tools').setAttribute('aria-label',t.tools);
    if(mapPath.getAttribute('d')!==path) mapPath.setAttribute('d',path);
    paintMapTransform();
  }
  function paintMapTransform() {
    const {x,y,z,a}=mapPosition;
    const scale=z*(mapFit ? fitTerritoryRotation(mapFit.width,mapFit.height,a) : 1);
    map.querySelector('[data-map-zoom]').hidden=z<=1 && x===0 && y===0;
    mapTransform.setAttribute('transform','translate('+x+' '+y+') translate(180 130) rotate('+a+') scale('+scale+') translate(-180 -130)');
  }
  function closeMap(refocus=true) {
    if (!map) return;
    const idx=mineRows.indexOf(mapRow), returnScroll=mapReturnScroll;
    mapReturnScroll=null;
    forgetMapEntry();
    if(mapDialog.open){mapDialog.close();mapDialog.after(mapBody);}
    ibAddress?.clear();ibNote?.clear();clearS12();mapVersion++; mapAbort?.abort();ibPanel?.clear();ibCases?.clear();
    mapRow=null;mapState='';path='';mapCenter=null;mapFit=null;pointers.clear();mapLocked=false;mapPosition={x:0,y:0,z:1,a:0};
    paintMap();
    if (refocus) {
      paint();mineList.querySelector('[data-map-index="'+idx+'"]')?.focus({preventScroll:true});
      if(returnScroll) window.scrollTo({...returnScroll,behavior:'instant'});
    }
  }
  async function loadMap(row) {
    if (statsOpen||!map||!row?.binding||stage!=='confirmed'||disposed||mineRead||mapRead||actionRead||availableRead||actionDraft||mapBackTimer) return;
    const opening=!mapRow;
    if (opening) {
      if(autoLoadAvailable) mapLocked=true;
      // Keep the list position only in this mounted view, not in history or storage.
      mapReturnScroll={left:window.scrollX,top:window.scrollY};
      if (mapHistoryKey&&!ownsMapEntry()) {
        try { window.history.pushState({ltmFictionalMap:mapHistoryKey},''); } catch {}
      }
    }
    const current=client,version=++mapVersion,controller=new AbortController();
    const live=()=>!disposed&&client===current&&stage==='confirmed'&&mapVersion===version;
    mapAbort=controller;mapRow=row;mapState='loading';path='';mapCenter=null;mapFit=null;paint();mapTitle.focus({preventScroll:!opening});
    const read=Promise.resolve().then(()=>current.send('cards.detail',row.binding,undefined,controller.signal));
    mapRead=read;
    const limit=setTimeout(()=>controller.abort(),10000);
    try {
      const detail=await read;
      if(!live()) return;
      if(controller.signal.aborted||detail?.number!==row.number||
        mapKeys.some(key=>detail[key]!==row.binding[key])) throw new Error('Unconfirmed map');
      const geometry=projectTerritory(detail.boundary_simplified);
      if(!geometry) throw new Error('Unavailable map');
      path=geometry.outline;mapCenter=geometry.center;mapFit={width:geometry.width,height:geometry.height};mapState='ready';
      if(row.type==='digital'){ibPanel?.setCard(row.binding);ibCases?.setCard(row.binding);ibNote?.open();ibAddress?.open(detail.addresses);}
    } catch { if(live()) mapState='error'; }
    finally {
      clearTimeout(limit);
      if(mapRead===read){mapRead=null;mapAbort=null;}
      if(!disposed&&client===current&&stage==='confirmed') {
        // A cancelled read still repaints to re-enable actions. Preserve the
        // focus that closeMap just restored rather than replacing it with body.
        const index=!mapRow ? mineRows.indexOf(row) : -1;
        const selector=index<0 ? null : '[data-map-index="'+index+'"]';
        const keepFocus=selector&&mineList.querySelector(selector)===document.activeElement;
        paint();
        if(keepFocus) mineList.querySelector(selector)?.focus({preventScroll:true});
      }
    }
  }
  function moveMap(dx,dy) {
    const clamp=n=>Math.max(-480,Math.min(480,n));
    mapPosition.x=clamp(mapPosition.x+dx);mapPosition.y=clamp(mapPosition.y+dy);
    paintMapTransform();
  }
  function commandMap(action) {
    if (mapLocked||mapState!=='ready') return;
    if(action==='plus') mapPosition.z=Math.min(6,mapPosition.z*1.25);
    if(action==='minus') mapPosition.z=Math.max(.55,mapPosition.z/1.25);
    if(action==='turn') mapPosition.a=(mapPosition.a+45)%360;
    if(action==='reset') mapPosition={x:0,y:0,z:1,a:0};
    paintMapTransform();
  }
  function paintAvailable(t) {
    if (!available) return;
    available.hidden=stage!=='confirmed'||!!mapRow||!!actionDraft;
    const availableWaiting=waitingForSelectedCardList('available');
    availableStatus.textContent=availableWaiting?t.cardListWaiting:t[availableState]||'';
    if(availableHelp){
      const denied=availableState==='availableError'&&availableStatus.dataset.readFailure==='protected-rejected';
      availableHelp.hidden=!denied;
      availableHelp.textContent=denied?t.cardReadDenied:'';
    }
    availableList.hidden=!availableRows.length;
    availableList.setAttribute('aria-busy',String(availableWaiting||availableState==='availableLoading'));
    availableLoad.textContent=t[availableState==='availableError'?'mineRetry':availableState?'availableRefresh':'availableLoad'];
    const busy=!!(availableRead||mineRead||mapRead||actionRead);
    availableLoad.disabled=busy||!!claimRow;
    if (claim) {
      claim.hidden=!claimRow;
      claimTarget.textContent=claimRow?`${t.claim}: ${t.territory} ${claimRow.number}`:'';
      claimConfirm.disabled=busy||claimBlocked;
      claimCancel.disabled=busy;
      const movedReceipt=navigationResult&&claimMessage==='claimDone';
      claimResult.textContent=movedReceipt?'':t[claimMessage||(claimBlocked?'claimUnknown':'')]||'';
    }
    availableList.replaceChildren(...availableRows.map((item,index)=>{
      const row=document.createElement('li'), label=document.createElement('strong');
      label.textContent=[`${t.territory} ${item.number}`,item.name].filter(Boolean).join(' · ');
      row.append(label);
      const layout=autoLoadAvailable
        ? reviewedListCard(item.number,item,document.documentElement.lang==='en'?'Available':'Ledigt',t) : null;
      const content=layout?.body??row;
      if(!layout) for (const value of [item.area,item.visits===null?'':`${t.availableVisits}: ${item.visits}`,
                           item.completed?`${t.availableCompleted}: ${item.completed}`:'']) {
        if (!value) continue;
        const detail=document.createElement('span');
        detail.textContent=value; row.append(detail);
      }
      if (showClaim && claim && item.binding) {
        const button=document.createElement('button');
        button.type='button';button.dataset.claimIndex=String(index);
        button.textContent=t.claim;button.disabled=busy||claimBlocked||!!claimRow;
        button.setAttribute('aria-label',`${t.claim} · ${t.territory} ${item.number}`);
        content.append(button);
      }
      return layout?.row??row;
    }));
  }
  function clearAvailable() {
    reconnectReads.delete('available');
    if (availableStatus) delete availableStatus.dataset.readFailure;
    availableVersion++;
    availableAbort?.abort();
    availableRows=[];availableState='';claimRow=null;claimMessage='';
    if (available) {
      available.hidden=true;
      availableStatus.textContent='';
      availableList.replaceChildren();
      availableList.hidden=true;
      if(claim){claim.hidden=true;claimTarget.textContent='';claimResult.textContent='';}
    }
  }
  async function loadAvailable() {
    if (statsOpen||!available || stage!=='confirmed' || !client || disposed || availableRead ||
        mineRead || mapRead || actionRead || mapRow || actionDraft) return;
    const current=client, version=++availableVersion, controller=new AbortController();
    const live=()=>!disposed&&client===current&&version===availableVersion&&stage==='confirmed';
    availableAbort=controller;
    reconnectReads.delete('available');
    delete availableStatus.dataset.readFailure;
    availableRows=[];availableState='availableLoading';
    const read=Promise.resolve().then(()=>current.send('cards.available',{},undefined,controller.signal));
    availableRead=read;paint();
    let timedOut=false, responseArrived=false, protectedRejected=false;
    const limit=setTimeout(()=>{timedOut=true;controller.abort();},10000);
    try {
      const result=await read;
      responseArrived=true;
      if (!live()) return;
      if (controller.signal.aborted) throw new Error('Unconfirmed list');
      protectedRejected=isProtectedListDenial(result);
      availableRows=availableTerritoryRows(result,!!claim);
      availableState=availableRows.length?'availableReady':'availableEmpty';
    } catch {
      if (live()) {
        // Deliberately coarse: a rejection before a payload reaches this
        // view does not establish an HTTP failure or a network outage.
        availableStatus.dataset.readFailure=timedOut?'timeout':protectedRejected?'protected-rejected':responseArrived?'response-validation':'request-rejected';
        if (!responseArrived && navigator.onLine===false) reconnectReads.add('available');
        availableState='availableError';
      }
    }
    finally {
      clearTimeout(limit);
      if (availableRead===read) {availableRead=null;availableAbort=null;}
      if (!disposed&&client===current&&stage==='confirmed') paint();
    }
  }
  availableLoad?.addEventListener('click',loadAvailable);
  availableList?.addEventListener('click',event=>{
    const button=event.target.closest('button[data-claim-index]');
    const row=availableRows[Number(button?.dataset.claimIndex)];
    if (!claim || !row?.binding || claimRow || claimBlocked || stage!=='confirmed' ||
        disposed || availableRead || mineRead || mapRead || actionRead || mapRow || actionDraft) return;
    claimRow=row;claimMessage='';paint();claimConfirm.focus({preventScroll:true});
  });
  claimCancel?.addEventListener('click',()=>{
    if (availableRead || !claimRow) return;
    const index=availableRows.indexOf(claimRow);
    claimRow=null;paint();
    availableList.querySelector(`[data-claim-index="${index}"]`)?.focus({preventScroll:true});
  });
  claimConfirm?.addEventListener('click',async ()=>{
    if (!claimRow || claimBlocked || disposed || stage!=='confirmed' || !client ||
        availableRead || mineRead || mapRead || actionRead || mapRow || actionDraft) return;
    const current=client,row=claimRow,version=++availableVersion,controller=new AbortController();
    const live=()=>!disposed&&client===current&&version===availableVersion&&stage==='confirmed';
    const body={...row.binding,idempotency_key:crypto.randomUUID()};
    const ids={request_id:crypto.randomUUID(),operation_id:crypto.randomUUID()};
    claimBlocked=true;claimMessage='claimPending';availableAbort=controller;
    // Leave the assignment uncertain on transport failure; never resend an
    // unconfirmed mutation or manufacture a new attempt in this session.
    const request=Promise.resolve().then(()=>current.send('cards.claim',body,ids));
    availableRead=request;paint();
    const limit=setTimeout(()=>{
      controller.abort();
      if(live()) {claimMessage='claimUnknown';paint();}
    },10000);
    let refresh=false;
    try {
      const receipt=await request;
      if (!live()) return;
      if (controller.signal.aborted || !claimReceiptMatches(receipt,row.binding))
        throw new Error('Unconfirmed claim receipt');
      claimBlocked=false;claimMessage='claimDone';refresh=true;
      availableRows=availableRows.filter(item=>item!==row);
      availableState=availableRows.length?'availableReady':'availableEmpty';
    } catch { if(live()) claimMessage='claimUnknown'; }
    finally {
      clearTimeout(limit);
      if (availableRead===request) {availableRead=null;availableAbort=null;}
      if (live()) {
        claimRow=null;
        if(refresh&&mobileNav){
          territoryTab='mine';
          navigationResult.textContent=availableCopies[document.documentElement.lang === 'en' ? 'en' : 'da'].claimDone;
          navigationResult.hidden=false;
        }
        paint();
        if(refresh&&mobileNav) mobileNav.querySelector('[data-territory-tab="mine"]').focus({preventScroll:true});
        else claimResult.focus({preventScroll:true});
        if(refresh) void loadMine();
      }
    }
  });
  function clearMine() {
    reconnectReads.delete('mine');
    if (mineStatus) delete mineStatus.dataset.readFailure;
    closeMap(false);clearActions();
    mineVersion++;
    mineAbort?.abort();
    mineRows = []; mineState = '';
    if (mine) {
      mine.hidden = true;
      mineList.replaceChildren();
      mineList.hidden = true;
      mineStatus.textContent = '';
    }
  }
  async function loadMine() {
    if (passkeyPending||statsOpen||!mine || stage !== 'confirmed' || !client || disposed || mineRead || mapRead || actionRead || availableRead || mapRow || actionDraft || claimRow) return;
    const current = client, version = ++mineVersion;
    const live = () => !disposed && client === current && version === mineVersion && stage === 'confirmed';
    reconnectReads.delete('mine');
    delete mineStatus.dataset.readFailure;
    mineRows = []; mineState = 'mineLoading';
    const controller = new AbortController();
    mineAbort = controller;
    const read = Promise.resolve().then(() => current.send('cards.mine', {}, undefined, controller.signal));
    // Expose loading controls only after the shared B62 connection is
    // reserved. In combined mode an early statistics click must wait,
    // not look enabled and then get silently ignored by the read guard.
    mineRead = read;
    paint();
    let timedOut=false, responseArrived=false, protectedRejected=false;
    const limit = setTimeout(()=>{timedOut=true;controller.abort();}, 10000);
    try {
      const out = await read;
      responseArrived=true;
      if (!live()) return;
      if (controller.signal.aborted) throw new Error('Unconfirmed list');
      protectedRejected=isProtectedListDenial(out);
      if (!Array.isArray(out?.assignments) || Object.keys(out).length !== 1)
        throw new Error('Unconfirmed list');
      // B62/C17 authenticate and select the current actor server-side.
      // Keep only the display fields, not identifiers, revisions or material.
      mineRows = out.assignments.map(row => {
        if (row?.status !== 'active' || typeof row.number !== 'string' ||
            !row.number.trim() || Array.from(row.number).length > 40 ||
            !['digital', 'physical'].includes(row.loan_type)) throw new Error('Unconfirmed assignment');
        return {number:row.number,type:row.loan_type,facts:mineCardFacts(row),binding:(showMap||showActions)?cardMapBinding(row):null};
      });
      mineState = mineRows.length ? 'mineReady' : 'mineEmpty';
      if(actionMessage==='problem') actionMessage='';
    } catch {
      if (live()) {
        // Deliberately coarse: a rejection before a payload reaches this
        // view does not establish an HTTP failure or a network outage.
        mineStatus.dataset.readFailure=timedOut?'timeout':protectedRejected?'protected-rejected':responseArrived?'response-validation':'request-rejected';
        if (!responseArrived && navigator.onLine===false) reconnectReads.add('mine');
        mineState='mineError';
      }
    }
    finally {
      clearTimeout(limit);
      if (mineRead === read) { mineRead = null; mineAbort = null; }
      if (!disposed && client === current && stage === 'confirmed') paint();
    }
  }
  async function refreshAfterAction(current, version, kind) {
    const expected=mineVersion+1;
    await loadMine();
    if (mineVersion!==expected || mineState!=='mineError') return;
    // The witnessed receipt is already final on Portal, but Desktop may
    // still be adopting it on the single-flight card peer. Try one fresh
    // read, never rerun a mutation and never display stale card bindings.
    await new Promise(resolve=>setTimeout(resolve,850));
    if (!disposed && client===current && stage==='confirmed' && actionVersion===version
        && mineVersion===expected && mineState==='mineError'
        && actionMessage===(kind==='return'?'returned':'retained'))
      await loadMine();
  }
  function clearProposal() {
    proposalPanel?.dispose(); proposalPanel=null;
    if (proposalRoot) proposalRoot.hidden=true;
  }
  statsToggle?.addEventListener('click', ()=>{
    if(stage!=='confirmed'||disposed||mineRead||mapRead||actionRead||availableRead||
       proposalPending||mapRow||actionDraft||claimRow) return;
    statsOpen=!statsOpen;
    paint();
  });
  function leaving() {
    clearMine(); clearAvailable(); clearPasskeyLabels();
    if (proposalRoot && stage==='confirmed') reset('closed');
  }
  function returned(event) {
    if (!event.persisted || disposed || stage !== 'confirmed') return;
    const current = client;
    const read=mineRead??mapRead??actionRead??availableRead??passkeyPending;
    if (read) read.catch(() => {}).finally(() => {
      if (client === current) {paint();void loadMine();}
    });
    else {paint();void loadMine();}
  }
  function drop() {
    clearTimeout(timer);
    statsOpen=false;
    clearPasskeyLabels();
    territoryTab='mine';
    if(navigationResult){navigationResult.hidden=true;navigationResult.textContent='';}
    options = null;
    expires = 0;
    clearMine(); clearAvailable();clearProposal();claimBlocked=false;
    const current = client, read = mineRead ?? mapRead ?? actionRead ?? availableRead ?? proposalPending ?? passkeyPending;
    client = null; mineRead = null; mineAbort = null; mapRead=null;mapAbort=null;actionRead=null; proposalPending=null;
    const discard = () => { try { current?.discard(); } catch {} };
    if (read) read.catch(() => {}).finally(discard);
    else discard();
  }
  function reset(reason) {
    drop();
    stage = 'idle';
    note = reason;
    if (!disposed) { paint(); status.focus({preventScroll:true}); }
  }
  function showForm(open) {
    form.hidden = !open;
    invite.setAttribute('aria-expanded', String(open));
    if (open) input.focus(); else input.value = '';
  }
  async function prepare(invitation=null, fromSignInGesture=false) {
    if (stage !== 'idle' || disposed || (deviceMode&&!invitation)) return;
    if (!globalThis.isSecureContext || !globalThis.PublicKeyCredential || !navigator.credentials) {
      reset('unavailable'); return;
    }
    showForm(false);
    stage = 'preparing'; note = 'preparing'; paint();
    try {
      const current = await createReadyClient();
      if (disposed) { try { current.discard(); } catch {} return; }
      client = current;
      if (invitation && !deviceMode) {
        const grant = await current.send('auth.invitation.verify', invitation);
        if (disposed) { try { current.discard(); } catch {} return; }
        if (grant.kind !== 'recovery_only') { reset('denied'); return; }
      }
      const started = performance.now();
      const challenge = deviceMode
        ? await current.send('auth.device.invitation.verify',{...invitation,account_id:accountId})
        : await current.send('auth.options',{account_id:accountId});
      if (disposed) { try { current.discard(); } catch {} return; }
      const kind = invitation ? 'registration' : 'authentication';
      if (challenge.kind !== kind || !Number.isSafeInteger(challenge.publicKey?.timeout)
          || challenge.publicKey.timeout <= 0) { reset('denied'); return; }
      options = challenge;
      expires = started + Math.min(challenge.publicKey.timeout, 90000);
      if (performance.now() >= expires) { reset('expired'); return; }
      timer = setTimeout(() => { if (stage === 'ready') reset('expired'); }, expires - performance.now());
      stage = 'ready'; note = invitation ? 'readyEnroll' : 'prepared';
      // An explicit sign-in click may still carry activation when the
      // existing challenge arrives. Otherwise preserve the original step.
      if (!invitation && fromSignInGesture && navigator.userActivation?.isActive === true) {
        void complete();
      } else {
        paint(); next.focus();
      }
    } catch { if (!disposed) reset('uncertain'); }
  }
  function showConfirmed(current,focus){
    stage = 'confirmed'; note = showMine ? 'verified' : 'confirmed'; paint();
    if(focus)(mobileNav?.querySelector('[data-territory-tab="mine"]')??logout).focus();
    if (mobileNav) void loadSelectedCardList(territoryTab);
    else void loadMine();
  }
  async function complete() {
    if (stage !== 'ready' || disposed) return;
    if (performance.now() >= expires) { reset('expired'); return; }
    const current = client, challenge = options;
    clearTimeout(timer);
    options = null; stage = 'checking'; note = 'checking'; paint(); status.focus({preventScroll:true});
    try {
      // The WebAuthn call is initiated directly in the button's activation.
      const credential = await collectPasskey(challenge);
      if (disposed) { try { current.discard(); } catch {} return; }
      if (performance.now() >= expires) { reset('expired'); return; }
      const result = await current.send(deviceMode?'auth.device.invitation.complete':'auth.complete',{credential});
      if (disposed) { try { current.discard(); } catch {} return; }
      if(deviceMode){
        if(result?.added!==true){reset('denied');return;}
        deviceMode=false;
        try{onDeviceAdded();}catch{}
        reset('deviceAdded');
        return;
      }
      if (result.kind !== 'authenticated') { reset('denied'); return; }
      showConfirmed(current,true);
    } catch (error) {
      if (!disposed) reset(error?.name === 'NotAllowedError' ? 'cancelled'
        : error?.message === 'WEBAUTHN_UNAVAILABLE' ? 'unavailable' : 'uncertain');
    }
  }
  login.addEventListener('click', event => prepare(null,
    activatePasskeyOnSignIn === true && event.isTrusted && navigator.userActivation?.isActive === true));
  invite.addEventListener('click', () => {
    if (stage === 'idle') showForm(form.hidden);
  });
  input.addEventListener('paste',event=>{
    if(stage==='idle'&&!disposed&&!form.hidden&&pasteInvitationCode(event,input,otpId)){
      note='';paint();
    }
  });
  form.addEventListener('submit', event => {
    event.preventDefault();
    if (stage !== 'idle') return;
    const value = input.value.trim();
    if (!(otpId ? digits : token).test(value)) { note = 'invalid'; paint(); input.focus(); return; }
    input.value = '';
    prepare(otpId ? {otp_id:otpId, otp:value} : {invitation_token:value});
  });
  next.addEventListener('click', complete);
  logout.addEventListener('click', async () => {
    if (stage !== 'confirmed') return;
    const current = client;
    onForgetSession();
    stage = 'checking'; note = ''; clearMine(); clearAvailable(); clearPasskeyLabels(); paint();
    let wait;
    try {
      // The B62 client handles one request at a time. Hide rows immediately
      // and try to close the authenticated transport after the read finishes.
      const pending=mineRead??mapRead??actionRead??availableRead??proposalPending??passkeyPending;
      if (pending) await Promise.race([
        pending.catch(() => {}),
        new Promise((_,reject) => { wait=setTimeout(() => reject(new Error('Pending read')), 5000); })
      ]);
      if (disposed || current !== client) return;
      const result = await current.send('session.logout');
      if (!disposed) reset(result.closed === true ? 'closed' : 'uncertain');
    } catch { if (!disposed) reset('uncertain'); }
    finally { clearTimeout(wait); }
  });
  function actionLanguage() {
    return actionCopies[document.documentElement.lang==='en'?'en':'da'];
  }
  function paintActions() {
    if(!actions) return;
    const t=actionLanguage();
    actions.querySelectorAll('[data-loan-copy]').forEach(node=>{node.textContent=t[node.dataset.loanCopy];});
    actions.hidden=!actionDraft||stage!=='confirmed';
    actionResult.hidden=!actionMessage||stage!=='confirmed';
    actionResult.textContent=t[actionMessage]||'';
    actionRefresh.hidden=actionMessage!=='problem'||stage!=='confirmed';
    actionRefresh.textContent=t.refresh;
    actionRefresh.disabled=!!(mineRead||mapRead||actionRead||availableRead);
    actionQuestion.textContent=actionDraft?(t[actionDraft.kind]+' · '+actionDraft.row.number):'';
    const reviewCopy=actionDraft?.kind==='return'&&reviewOnReturn
      ? (actionComplete.checked?'returnWithReview':'returnWithoutReview') : null;
    actionDescription.textContent=actionDraft?t[reviewCopy||actionDraft.kind+'Intro']:'';
    actionComplete.parentElement.hidden=(returnOnly && !reviewOnReturn) || actionDraft?.kind!=='return';
    actionComplete.disabled=!!actionRead;
    actionConfirm.textContent=t[actionDraft?.kind==='return'?'confirmReturn':'confirmRetain'];
    actionConfirm.disabled=actionCancel.disabled=!!actionRead;
    actionProgress.textContent=actionRead?t.saving:'';
  }
  function clearActions() {
    actionVersion++;
    actionDraft=null;actionMessage='';
    if(actions) {actionComplete.checked=!returnOnly&&!reviewOnReturn;paintActions();}
  }
  function prepareAction(row,kind,{fromDetail=false}={}) {
    if(!actions||!row?.binding||row.type!=='digital'||!['return','retain'].includes(kind)||
      stage!=='confirmed'||disposed||mineRead||mapRead||actionRead||availableRead||actionMessage==='problem') return;
    actionDraft={row,kind};actionMessage='';actionComplete.checked=!returnOnly&&!reviewOnReturn;paint();
    actionQuestion.focus({preventScroll:!fromDetail});
  }
  async function submitAction() {
    if(!actionDraft||disposed||stage!=='confirmed'||mineRead||mapRead||actionRead||availableRead) return;
    const current=client,version=++actionVersion,{row,kind}=actionDraft;
    const live=()=>!disposed&&client===current&&version===actionVersion&&stage==='confirmed';
    const body={...row.binding,idempotency_key:crypto.randomUUID()};
    if(kind==='return') body.complete=(!returnOnly || reviewOnReturn) && actionComplete.checked;
    const request=Promise.resolve().then(()=>current.send(kind==='return'?'loans.return':'loans.retain',body));
    actionRead=request;paintActions();
    let refresh=false;
    try {
      const receipt=await request;
      if(!live()) return;
      if(!receipt||receipt.loan_id!==row.binding.loan_id||receipt.card_id!==row.binding.card_id||
        receipt.generation!==row.binding.generation||receipt.loan_revision!==row.binding.loan_revision+1||
        receipt.cycle_revision!==row.binding.cycle_revision+(kind==='retain'?1:0)||
        (kind==='return'?receipt.closed!==true:receipt.retained!==true))
        throw new Error('Unconfirmed action receipt');
      actionMessage=kind==='return'?'returned':'retained';refresh=true;
      if(kind==='return') mineRows=mineRows.filter(item=>item!==row);
    } catch {
      if(live()) actionMessage='problem';
    } finally {
      if(actionRead===request) actionRead=null;
      if(live()) {
        actionDraft=null;paint();
        actionResult.focus(); // Bring the receipt into view on a narrow screen.
        if(refresh) {
          if(autoLoadAvailable) void refreshAfterAction(current,version,kind);
          else void loadMine();
        }
      }
    }
  }
  mineRetry?.addEventListener('click', loadMine);
  if(actions){
    mineList.addEventListener('click',event=>{
      const button=event.target.closest('[data-loan-choice]');
      if(button) prepareAction(mineRows[Number(button.dataset.loanIndex)],button.dataset.loanChoice);
    });
    actionCancel.addEventListener('click',()=>{
      if(actionRead) return;
      const idx=mineRows.indexOf(actionDraft?.row);clearActions();paint();
      mineList.querySelector('[data-loan-index="'+idx+'"]')?.focus({preventScroll:true});
    });
    actionComplete.addEventListener('change',paintActions);
    actionConfirm.addEventListener('click',submitAction);
    actionRefresh.addEventListener('click',()=>{
      if(actionRead) return;
      void loadMine();
    });
  }
  if (map) {
    mineList.addEventListener('click',event=>{
      const button=event.target.closest('[data-map-index]');
      if(button&&button.getAttribute('aria-disabled')!=='true') void loadMap(mineRows[Number(button.dataset.mapIndex)]);
    });
    map.addEventListener('click',event=>{
      const loan=event.target.closest('button[data-map-loan]');
      if(loan){
        if(!loan.disabled&&!actionDraft&&mapState==='ready'&&mapRow?.type==='digital'&&mapRow.binding&&
           stage==='confirmed'&&!disposed&&!mineRead&&!mapRead&&!actionRead&&!availableRead&&!mapDialog.open&&
           frontState!=='loading'&&backState!=='loading'&&!proposalPending&&actionMessage!=='problem'){
          const row=mapRow;
          closeMapFromUI();
          prepareAction(row,loan.dataset.mapLoan,{fromDetail:true});
        }
        return;
      }
      if(event.target.closest('[data-map-close]')) closeMapFromUI();
      if(event.target.closest('[data-map-retry]')) void loadMap(mapRow);
      if(event.target.closest('[data-map-lock]')) {
        pointers.clear();
        mapLocked=!mapLocked;
        paintMap();
      }
      const button=event.target.closest('[data-map-command]');
      if(button) commandMap(button.dataset.mapCommand);
    });
    async function toggleS12(back) {
      if((back?backState:frontState)==='visible'){clearS12();paintMap();return;}
      if(disposed||stage!=='confirmed'||!client||mapRead||mapState!=='ready'||mapDialog.open||
        (back&&mapRow?.type!=='digital')) return;
      clearS12();
      const version=mapVersion,current=client,row=mapRow,controller=new AbortController();
      const live=()=>!disposed&&stage==='confirmed'&&client===current&&mapVersion===version&&mapRow===row;
      mapAbort=controller;
      const waiting=()=>live()&&!mapDialog.open&&(back?backState:frontState)==='loading';
      let onAbort;
      const aborted=new Promise((_,reject)=>{
        onAbort=()=>reject(new Error('Unconfirmed S-12'));
        controller.signal.addEventListener('abort',onAbort,{once:true});
      });
      const work=async()=>{
        if(!waiting()||controller.signal.aborted) return;
        const response=await current.send(back?'ib.entries':'cards.s12',row.binding,undefined,controller.signal);
        if(!waiting()||controller.signal.aborted) return;
        if(back){
          const rows=readS12Back(response);
          if(waiting()&&!controller.signal.aborted){backRows=rows;backState='visible';}
        }else{
          if(Object.keys(response).length!==mapKeys.length+1 ||
             mapKeys.some(k=>response[k]!==row.binding[k]))throw new Error('Unconfirmed S-12');
          const canvas=await renderS12(response.s12_front);
          if(!waiting()||controller.signal.aborted){canvas.width=0;return;}
          canvas.setAttribute('role','img');
          frontView.replaceChildren(canvas);frontState='visible';
        }
      };
      if(back)backState='loading';else frontState='loading';
      const read=Promise.race([Promise.resolve().then(work),aborted]);
      mapRead=read;paintMap();
      const timeout=setTimeout(()=>controller.abort(),10000);
      try {
        await read;
      } catch {
        if(waiting()){if(back)backState='backError';else frontState='error';}
      } finally {
        clearTimeout(timeout);
        controller.signal.removeEventListener('abort',onAbort);
        if(mapRead===read){mapRead=null;mapAbort=null;}
        if(!disposed)paintMap();
      }
    }
    frontButton?.addEventListener('click',()=>toggleS12(false));
    backButton?.addEventListener('click',()=>toggleS12(true));
    map.querySelector('[data-map-google]').addEventListener('click',event=>{
      if(!event.isTrusted || disposed || stage!=='confirmed' || !mapCenter || mapState!=='ready') return;
      const version=mapVersion, t=mapCopies[document.documentElement.lang==='en'?'en':'da'];
      if(!window.confirm(t.confirmMaps) || version!==mapVersion || !mapCenter || disposed) return;
      window.open('https://www.google.com/maps/search/?api=1&query='+encodeURIComponent(mapCenter),
                  '_blank','noopener,noreferrer');
    });
    mapSize.addEventListener('click',()=>resizeMap(!mapDialog.open));
    mapDialog.addEventListener('cancel',event=>{event.preventDefault();resizeMap(false);});
    map.addEventListener('keydown',event=>{
      if(mapDialog.open) return;
      if(event.key==='Escape'){event.preventDefault();closeMapFromUI();}
    });
    mapView.addEventListener('keydown',event=>{
      // Leave browser navigation, reload and zoom shortcuts to the browser.
      if(mapLocked||mapState!=='ready'||event.defaultPrevented||event.isComposing||
        event.ctrlKey||event.metaKey||event.altKey) return;
      const deltas={ArrowLeft:[-18,0],ArrowRight:[18,0],ArrowUp:[0,-18],ArrowDown:[0,18]};
      const action={'+':'plus','=':'plus','-':'minus',r:'turn',R:'turn',Home:'reset'}[event.key];
      if(deltas[event.key]){event.preventDefault();moveMap(...deltas[event.key]);}
      else if(action){event.preventDefault();commandMap(action);}
    });
    mapView.addEventListener('pointerdown',event=>{
      if(mapLocked||event.button!==0||mapState!=='ready'||pointers.size>=2) return;
      mapView.setPointerCapture(event.pointerId);
      pointers.set(event.pointerId,{x:event.clientX,y:event.clientY});
      mapView.focus({preventScroll:true});
    });
    function gesture() {
      const [a,b=a]=pointers.values();
      return {x:(a.x+b.x)/2,y:(a.y+b.y)/2,distance:Math.hypot(a.x-b.x,a.y-b.y)};
    }
    mapView.addEventListener('pointermove',event=>{
      if(!pointers.has(event.pointerId)) return;
      const before=gesture();
      pointers.set(event.pointerId,{x:event.clientX,y:event.clientY});
      const after=gesture(), bounds=mapView.getBoundingClientRect();
      const scale=Math.min(bounds.width/360,bounds.height/260);
      if(!scale) return;
      // Keep the map point under the midpoint of both fingers while zooming.
      const old=mapPosition.z;
      if(before.distance>1 && after.distance>1)
        mapPosition.z=Math.max(.55,Math.min(6,old*after.distance/before.distance));
      const change=1-mapPosition.z/old;
      moveMap((after.x-before.x)/scale+change*((before.x-bounds.left-bounds.width/2)/scale-mapPosition.x),
              (after.y-before.y)/scale+change*((before.y-bounds.top-bounds.height/2)/scale-mapPosition.y));
    });
    for(const name of ['pointerup','pointercancel','lostpointercapture']) mapView.addEventListener(name,event=>{
      pointers.delete(event.pointerId);
    });
  }
  if (mine || available || proposalRoot) {
    window.addEventListener('online',retryVisibleCardListOnReconnect);
  window.addEventListener('pagehide', leaving);
    window.addEventListener('pageshow', returned);
  }
  if (mapHistoryKey) window.addEventListener('popstate',mapPopped);
  document.addEventListener('portal-language-change', paint);
  root.hidden = false;
  paint();
  if(deviceMode) showForm(true);
  else if(restoredClient){
    client=restoredClient;
    showConfirmed(client,false);
  }
  return () => {
    accountShortcut?.remove();
    disposed = true; showForm(false); drop();ibPanel?.dispose();ibCases?.dispose();ibNote?.dispose();ibAddress?.dispose();
    document.removeEventListener('portal-language-change', paint);
    window.removeEventListener('online',retryVisibleCardListOnReconnect);
    window.removeEventListener('pagehide', leaving);
    window.removeEventListener('pageshow', returned);
    if (mapHistoryKey) window.removeEventListener('popstate',mapPopped);
    clearTimeout(mapBackTimer);
    root.replaceChildren(); root.hidden = true;
  };
}

// Only the owned HAOS composition advertises this independently gated lane.
export function mountReviewedTransferRecovery(root,{createReadyClient,onBusy=()=>{}}={}) {
  if(!root||typeof createReadyClient!=='function')throw new TypeError('Invalid transfer panel');
  const doc=root.ownerDocument;
  const text=(da,en)=>doc.documentElement.lang==='en'?en:da;
  const node=(tag,label='')=>{
    const result=doc.createElement(tag);
    result.textContent=label;
    return result;
  };
  const form=node('form');
  const label=node('label',text('Engangskode til gruppeflytning','One-time group transfer code'));
  const input=node('input');
  input.type='password';input.autocomplete='off';input.spellcheck=false;input.maxLength=64;
  const labelCopy=node('span',label.textContent);
  label.textContent='';label.append(labelCopy,input);
  const prepare=node('button',text('Næste','Next'));
  prepare.type='submit';
  const create=node('button',text('Opret ny adgangsnøgle','Create new passkey'));
  create.type='button';create.hidden=true;
  const status=node('p');
  status.setAttribute('role','status');
  form.append(label,prepare,create,status);
  root.replaceChildren(form);
  root.hidden=false;
  const copy={
    invalid:['Ugyldig kode.','Invalid code.'],
    ready:['Bekræft på din enhed for at oprette nøglen.','Confirm on your device to create the passkey.'],
    uncertain:['Kunne ikke bekræfte handlingen. Bed ejeren kontrollere status før et nyt forsøg.',
      'The action could not be confirmed. Ask the owner to check its status before trying again.'],
    staged:['Adgangsnøglen er registreret. Afvent ejerens godkendelse, før du logger ind.',
      'The passkey is registered. Wait for the owner’s approval before signing in.']
  };
  let stage='idle', client, options, expires=0, timer, message;
  function paint() {
    labelCopy.textContent=text('Engangskode til gruppeflytning','One-time group transfer code');
    prepare.textContent=text('Næste','Next');
    create.textContent=text('Opret ny adgangsnøgle','Create new passkey');
    status.textContent=message?text(...copy[message]):'';
  }
  doc.addEventListener('portal-language-change',paint);
  paint();
  function clear() {
    clearTimeout(timer);options=null;
    try{client?.discard();}catch{}
    client=null;input.value='';create.hidden=true;onBusy(false);
  }
  function finish(message) {
    if(stage==='closed')return;
    stage='finished';
    clear();
    input.disabled=true;prepare.disabled=true;
    setMessage(message);
  }
  function setMessage(next) {message=next;paint();}
  function uncertain() {finish('uncertain');}
  form.addEventListener('submit', async event=>{
    event.preventDefault();
    if(stage!=='idle')return;
    const token=input.value.trim();
    input.value='';
    if(!/^[a-f0-9]{64}$/.test(token)){setMessage('invalid');return;}
    stage='redeeming';input.disabled=true;prepare.disabled=true;onBusy(true);
    try {
      const transport=await createReadyClient();
      if(stage==='closed'){transport.discard();return;}
      client=transport;
      const started=performance.now();
      const reply=await transport.send('auth.transfer.redeem',{invitation_token:token});
      if(stage==='closed')return;
      if(reply?.kind!=='registration'||!Number.isSafeInteger(reply.publicKey?.timeout)||reply.publicKey.timeout<=0){
        uncertain();return;
      }
      expires=started+Math.min(60000,reply.publicKey.timeout);
      if(performance.now()>=expires){uncertain();return;}
      stage='ready';options=reply;create.hidden=false;
      timer=setTimeout(uncertain,expires-performance.now());
      setMessage('ready');
      create.focus();
    } catch {uncertain();}
  });
  create.addEventListener('click',async()=>{
    if(stage!=='ready'||performance.now()>=expires)return;
    const requested=options,transport=client;
    stage='registering';options=null;create.hidden=true;
    try {
      const credential=await collectPasskey(requested);
      if(stage!=='registering'||performance.now()>=expires)return;
      const result=await transport.send('auth.transfer.register',{credential});
      if(result?.status!=='credential_staged'){uncertain();return;}
      finish('staged');
    } catch {uncertain();}
  });
  return ()=>{
    stage='closed';doc.removeEventListener('portal-language-change',paint);clear();root.hidden=true;root.replaceChildren();
  };
}
