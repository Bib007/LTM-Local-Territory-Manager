// Fixed private V2 fixture entry, separate from the ordinary Portal app.
import {createFixtureV2ContentClient} from '/crypto.mjs';
import {mountPortalLogin} from '/login.mjs';

const root = document.querySelector('#login');
const pin = new URLSearchParams(location.hash.slice(1)).get('fixture-key');
if (root && /^[a-f0-9]{64}$/.test(pin ?? '')) {
  try {
    const response = await fetch('/fixture-v2-sign-in', {cache:'no-store', credentials:'omit', redirect:'error'});
    if (!response.ok) throw new Error('Unconfirmed fixture');
    const {descriptor, account_id, synthetic_ib_display, auth_only} = await response.json();
    // The local launcher delivered the pin independently of this HTTP response.
    const makeClient = () => createFixtureV2ContentClient(descriptor,pin);
    (await makeClient()).discard();
    let display = {};
    if (auth_only !== true) {
      const {renderS12Front} = await import('/s12-front.mjs');
      display = {showMine:true, showAvailable:true, showMap:true, showActions:true, mapBrowserBack:true,
        renderS12:renderS12Front};
    }
    if (synthetic_ib_display === true) {
      const ib = await import('/protected-ib-list.mjs');
      display = {...display, mountIbList:ib.mountProtectedIbList,
        readS12Back:(result) => {
          const checked = ib.readIbDisplay(result);
          if (checked.state !== 'ready') throw new Error('Unconfirmed fictional IB');
          return checked.entries;
        }};
    }
    mountPortalLogin(root, {
      accountId:account_id, ...display,
      createReadyClient:async () => { const client = await makeClient(); await client.bootstrap(); return client; },
    });
    const status = document.querySelector('#fixture-state');
    if (status) status.hidden = true;
  } catch {
    // The sealed profile stays inert on wrong pin, origin or unavailable test.
  }
}
