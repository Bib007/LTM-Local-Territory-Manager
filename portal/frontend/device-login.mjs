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
    const {account_id, descriptor, fictional_cards} = await response.json();
    if (descriptor.origin !== location.origin) throw new Error('Unexpected Portal origin');
    const cards = fictional_cards === true;
    const makeClient = () => createContentClient(descriptor, fingerprint);
    // Verify the out-of-band pin before showing any controls.
    (await makeClient()).discard();
    const renderS12 = cards ? (await import('/s12-front.mjs')).renderS12Front : null;
    mountPortalLogin(root, {accountId: account_id, showMine:cards, showAvailable:cards,
      showMap:cards, mapBrowserBack:cards, localOnly:cards, renderS12, createReadyClient: async () => {
      const client = await makeClient();
      await client.bootstrap();
      return client;
    }});
    if (cards) {
      const notice = document.createElement('p');
      notice.dataset.fixtureSyncNotice = '';
      const paint = () => {
        notice.textContent = document.documentElement.lang === 'en'
          ? 'Fictional test card. Changes stay here and are not sent to Desktop.'
          : 'Fiktivt testkort. Ændringer bliver her og sendes ikke til Desktop.';
      };
      paint();
      root.prepend(notice);
      document.addEventListener('portal-language-change', paint);
    }
  } catch {
    // Invalid or absent launch details leave the normal setup instruction.
  }
}
