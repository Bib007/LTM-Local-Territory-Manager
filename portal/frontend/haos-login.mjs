import {createContentClient} from '/device-content.mjs';
import {mountPortalLogin} from '/portal-login.mjs';
import {renderS12Front} from '/s12-front.mjs';

const root = document.querySelector('#portal-login');
const help = document.querySelector('#login-help');
const message = document.querySelector('#login-message');
const welcome = document.querySelector('.haos-welcome');
const shortcut = document.querySelector('#login-shortcut');
const language = document.querySelector('#language');
const params = new URLSearchParams(location.hash.slice(1));
const fingerprint = params.get('device-key');
const accountId = params.get('account');
const uuid = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/;
const entryCopy = {
  da:{language:'Sprog', eyebrow:'DIT DISTRIKTSOVERBLIK', welcome:'Velkommen til LTM Portal',
    intro:'Find dine distrikter, åbn kortet, og meld distriktet gennemgået, når du er klar.',
    entryTitle:'Åbn din invitation', footer:'LTM Portal Beta · Kun fiktive testdata',
    help:'Brug startlinket fra din invitation. Har du allerede en adgangsnøgle, bruger du det samme startlink til at logge ind.'},
  en:{language:'Language', eyebrow:'YOUR TERRITORIES', welcome:'Welcome to LTM Portal',
    intro:'Find your territories, open the map and report a territory as completed when you’re ready.',
    entryTitle:'Open your invitation', footer:'LTM Portal Beta · Fictional test data only',
    help:'Use the start link from your invitation. If you already have a passkey, use the same start link to sign in.'}
};
function paint() {
  const en = language.value === 'en';
  document.documentElement.lang = en ? 'en' : 'da';
  const t = entryCopy[document.documentElement.lang];
  for (const node of document.querySelectorAll('[data-entry-copy]')) node.textContent = t[node.dataset.entryCopy];
  language.setAttribute('aria-label', t.language);
  message.textContent = t.help;
  shortcut.textContent = en
    ? 'Save this page as a home-screen shortcut on your phone or a bookmark on your computer. You still sign in with your passkey.'
    : 'Gem siden som genvej på telefonens hjemmeskærm eller bogmærke på computeren. Du logger stadig ind med din adgangsnøgle.';
  document.dispatchEvent(new Event('portal-language-change'));
}
language.addEventListener('change', paint);
paint();

if (globalThis.isSecureContext && [...params.keys()].length === 2
    && /^[a-f0-9]{64}$/.test(fingerprint ?? '') && uuid.test(accountId ?? '')) {
  try {
    const response = await fetch('/haos-sign-in', {cache:'no-store', credentials:'omit', redirect:'error'});
    if (!response.ok) throw new Error('Unavailable');
    const {descriptor} = await response.json();
    const makeClient = () => createContentClient(descriptor, fingerprint);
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
    const mountIbList = ib ? (panel, options) => ib.mountProtectedIbList(panel,{
      ...options,allowDelete:!editableIb,
      // Normal HAOS refs expire after 120 seconds on the server. Prompt for
      // refresh just before then; the server remains the source of authority.
      editAgeLimitMs:editableIb ? 115_000 : null,
    }) : null;
    const readS12Back = ib ? response => {
      const current = ib.readIbDisplay(response,editableIb);
      if (current.state !== 'ready') throw new Error('Unconfirmed S-12 back');
      return current.entries;
    } : null;
    mountPortalLogin(root, {accountId, showMine:protectedCards,showAvailable:protectedCards,
      mountCongregation, mountIbList, readS12Back, editIb:editableIb,
      mountIbCases:caseSummary?.mountIbCaseSummary ?? null,
      showMap:protectedCards,mapBrowserBack:reviewedCards,showClaim:cardActions,showActions:cardActions,returnOnly:cardActions,reviewOnReturn:reviewedActions,
      renderS12:reviewedCards ? renderS12Front : null,createReadyClient: async () => {
      const client = await makeClient();
      await client.bootstrap();
      return client;
    }});
    help.hidden = true;
    const showShortcut = () => {
      const confirmed = root.dataset.authState === 'confirmed';
      shortcut.hidden = !confirmed;
      welcome.hidden = confirmed;
    };
    new MutationObserver(showShortcut).observe(root, {attributes:true, attributeFilter:['data-auth-state']});
    showShortcut();
  } catch {
    // Stay on the invite-link instruction; never fall back to a test account.
  }
}
