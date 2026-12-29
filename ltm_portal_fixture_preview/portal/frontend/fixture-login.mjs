import {createContentClient} from '/fixture-content.mjs';
import {renderS12Front} from '/s12-front.mjs';
import {mountPortalLogin} from '/portal-login.mjs';

const root = document.querySelector('#portal-login');
const fingerprint = new URLSearchParams(location.hash.slice(1)).get('fixture-key');
if (root && location.protocol === 'https:' && ['localhost', 'ltm-portal-fixture.test'].includes(location.hostname)
    && /^[a-f0-9]{64}$/.test(fingerprint ?? '')) {
  try {
    const response = await fetch('/fixture-sign-in', {cache:'no-store', credentials:'omit'});
    if (!response.ok) throw new Error('fixture unavailable');
    const {account_id, descriptor, has_card, has_ib, has_proposals, has_statistics, has_proposal_delivery} = await response.json();
    if (descriptor.origin !== location.origin) throw new Error('fixture origin mismatch');
    // The fingerprint comes from the launcher, never from this response.
    const makeClient = () => createContentClient(descriptor, fingerprint);
    (await makeClient()).discard(); // Reject a wrong pin before exposing sign-in controls.
    const show = has_card === true;
    const ib = show && has_ib === true;
    const ibModule = ib ? await import('/protected-ib-list.mjs') : null;
    const ibCases = ib ? (await import('/ib-case-summary.mjs')).mountIbCaseSummary : null;
    const ibNote = ib ? (await import('/ib-note.mjs')).mountIbNote : null;
    const groupModule = has_proposals === true && !show ? await import('/fixture-group.mjs') : null;
    const proposal = groupModule ? (target, options)=>groupModule.mountFixtureGroup(target,
      {...options, delivery:has_proposal_delivery===true}) : null;
    const stats = has_statistics === true && !proposal
      ? (await import('/fixture-statistics.mjs')).mountFixtureStatistics : null;
    mountPortalLogin(root, {accountId:account_id, showMine:show, showAvailable:show,
      showMap:show, showActions:show, renderS12:show ? renderS12Front : null,
      mountProposal:proposal, mountStatistics:stats, mountIbList:ibModule?.mountProtectedIbList ?? null, readS12Back:ibModule ? response=>{
        const result=ibModule.readIbDisplay(response,true);
        if(result.state!=='ready')throw new Error('Unconfirmed S-12 back');
        return result.entries.map(({address,date})=>({address,date}));
      } : null, mountIbNote:ibNote, mountIbCases:ibCases, editIb:ib, createReadyClient:async () => {
      const client = await makeClient();
      await client.bootstrap();
      return client;
    }});
    // A Portal receipt in this disposable environment is never a Desktop
    // acknowledgement. Keep the distinction visible in every signed-in view.
    const notice = document.createElement('p');
    notice.dataset.fixtureSyncNotice = '';
    const paintNotice = () => {
      const en = document.documentElement.lang === 'en';
      notice.textContent = has_proposal_delivery === true
        ? (en ? 'Fictional proposals only. The Desktop test inbox confirms receipt, not approval.'
              : 'Kun fiktive forslag. Desktop-prøvens indbakke viser modtagelse, ikke godkendelse.')
        : (en ? 'Fictional test data only. Changes stay in this Portal test. Nothing is sent to Desktop.'
              : 'Kun fiktive testdata. Ændringer bliver i denne Portalprøve. Intet sendes til Desktop.');
    };
    paintNotice();
    root.prepend(notice);
    document.addEventListener('portal-language-change', paintNotice);
  } catch {
    // Default page retains its normal instruction that sign-in requires setup.
  }
}
