import {createContentClient} from '/fixture-content.mjs';
import {mountPortalLogin} from '/portal-login.mjs';

const root = document.querySelector('#portal-login');
const fingerprint = new URLSearchParams(location.hash.slice(1)).get('fixture-key');
if (root && location.protocol === 'https:' && location.hostname === 'localhost'
    && /^[a-f0-9]{64}$/.test(fingerprint ?? '')) {
  try {
    const response = await fetch('/fixture-sign-in', {cache:'no-store', credentials:'omit'});
    if (!response.ok) throw new Error('fixture unavailable');
    const {account_id, descriptor} = await response.json();
    // The fingerprint comes from the launcher, never from this response.
    const makeClient = () => createContentClient(descriptor, fingerprint);
    (await makeClient()).discard(); // Reject a wrong pin before exposing sign-in controls.
    mountPortalLogin(root, {accountId:account_id, createReadyClient:async () => {
      const client = await makeClient();
      await client.bootstrap();
      return client;
    }});
  } catch {
    // Default page retains its normal instruction that sign-in requires setup.
  }
}
