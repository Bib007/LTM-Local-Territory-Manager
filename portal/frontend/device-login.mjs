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
    const {account_id, descriptor} = await response.json();
    const makeClient = () => createContentClient(descriptor, fingerprint);
    // Verify the out-of-band pin before showing any controls.
    (await makeClient()).discard();
    mountPortalLogin(root, {accountId: account_id, createReadyClient: async () => {
      const client = await makeClient();
      await client.bootstrap();
      return client;
    }});
  } catch {
    // Invalid or absent launch details leave the normal setup instruction.
  }
}
