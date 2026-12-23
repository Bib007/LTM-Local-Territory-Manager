// The private device sign-in surface is standalone; never a V2 fallback.
import {createContentClient} from '/device-content.mjs';
import {mountPortalLogin} from '/portal-login.mjs';

const root = document.querySelector('#portal-login');
const fingerprint = new URLSearchParams(location.hash.slice(1)).get('device-key');
if (root && globalThis.isSecureContext && /^[a-f0-9]{64}$/.test(fingerprint ?? '')) {
  try {
    const response = await fetch('/device-sign-in', {
      cache: 'no-store', credentials: 'omit', redirect: 'error',
    });
    if (!response.ok) throw new Error('Unavailable');
    const {account_id, descriptor, fictional_cards, paired_fictional_read_only, paired_fictional_actions, paired_fictional_ib_display} = await response.json();
    if (descriptor.origin !== location.origin) throw new Error('Unexpected Portal origin');
    const cards = fictional_cards === true;
    const pairedRead = paired_fictional_read_only === true;
    const pairedActions = paired_fictional_actions === true;
    const paired = pairedRead || pairedActions;
    const makeClient = () => createContentClient(descriptor, fingerprint);
    // Verify the out-of-band pin before showing any controls.
    (await makeClient()).discard();
    const renderS12 = cards && !paired ? (await import('/s12-front.mjs')).renderS12Front : null;
    const mountIbList = pairedActions && paired_fictional_ib_display === true
      ? (await import('/protected-ib-list.mjs')).mountProtectedIbList : null;
    mountPortalLogin(root, {mountIbList, accountId: account_id, showMine:cards && !pairedRead, showAvailable:cards, showClaim:cards && !pairedRead,
      showMap:cards && !pairedRead, showActions:pairedActions, returnOnly:pairedActions,
      mapBrowserBack:cards && !pairedRead, localOnly:cards && !paired, renderS12, createReadyClient: async () => {
      const client = await makeClient();
      await client.bootstrap();
      return client;
    }});
    if (cards) {
      const notice = document.createElement('p');
      notice.dataset.fixtureSyncNotice = '';
      const shortcut = document.createElement('details');
      shortcut.className = 'portal-shortcut';
      shortcut.dataset.betaStartShortcut = '';
      const title = document.createElement('summary');
      const instructions = document.createElement('p');
      const link = document.createElement('a');
      const start = new URL('/', location.origin);
      start.hash = new URLSearchParams({'device-key': fingerprint}).toString();
      link.href = start.href;
      link.textContent = start.href;
      shortcut.append(title, instructions, link);
      const showShortcut = () => {
        shortcut.hidden = root.dataset.authState !== 'confirmed';
        if (shortcut.hidden) shortcut.open = false;
      };
      const paint = () => {
        const en = document.documentElement.lang === 'en';
        notice.textContent = pairedRead
          ? (en ? 'Fictional card from Desktop. Read only.' : 'Fiktivt kort fra Desktop. Kun visning.')
          : pairedActions
            ? (en ? 'Fictional card from Desktop. Changes are saved in Portal before Desktop syncs.'
              : 'Fiktivt kort fra Desktop. Ændringer gemmes i Portal, før Desktop synkroniserer.')
            : (en ? 'Fictional test card. Changes stay here and are not sent to Desktop.'
              : 'Fiktivt testkort. Ændringer bliver her og sendes ikke til Desktop.');
        title.textContent = en ? 'Save this Beta start link' : 'Gem dette startlink til Beta';
        instructions.textContent = en
          ? 'Save the full link below. On iPhone or Android, use the browser’s home screen shortcut. On a computer, bookmark it. You still sign in with your passkey.'
          : 'Gem hele linket herunder. Brug browserens genvej til hjemmeskærmen på iPhone eller Android. På computeren kan du gemme et bogmærke. Du logger stadig ind med din adgangsnøgle.';
      };
      paint();
      showShortcut();
      root.prepend(notice, shortcut);
      const observer = new MutationObserver(showShortcut);
      observer.observe(root, {attributes:true, attributeFilter:['data-auth-state']});
      document.addEventListener('portal-language-change', paint);
    }
  } catch {
    // Invalid or absent launch details leave the normal setup instruction.
  }
}
