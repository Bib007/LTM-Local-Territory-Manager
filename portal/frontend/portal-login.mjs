import {collectPasskey} from './passkey.mjs';

// This view is inert until a trusted local composition supplies an account
// and a fresh, independently pinned and bootstrapped B62 client factory.
// It does not discover trust, enable a route, or store credentials.
const words = {
  da: {
    title:'Log ind på Portal', login:'Log ind med adgangsnøgle', invite:'Jeg har en invitation',
    inviteHelp:'Brug koden fra din invitation. Du vælger derefter en adgangsnøgle på enheden.',
    token:'Invitationskode', otp:'Engangskode', verify:'Kontrollér invitation',
    ready:'Fortsæt på denne enhed', logout:'Log ud af testen',
    preparing:'Forbereder sikker forbindelse…', checking:'Kontrollerer adgangsnøgle…',
    prepared:'Klar til at åbne enhedens dialog for adgangsnøgler.',
    readyEnroll:'Invitation bekræftet. Du skal nu oprette en adgangsnøgle.',
    invalid:'Kontrollér, at hele koden er indtastet.',
    denied:'Adgangen kunne ikke bekræftes. Koden kan være forkert eller udløbet. Bed om en ny invitation.',
    expired:'Adgangsnøglens tidsfrist er udløbet. Begynd igen.',
    cancelled:'Dialogen blev lukket. Begynd igen. Hvis invitationen var indløst, skal du bede om en ny.',
    unavailable:'Denne enhed kan ikke bruge adgangsnøgler i denne visning.',
    uncertain:'Forbindelsen kunne ikke bekræftes. Tjek den lokale forbindelse, og begynd igen.',
    confirmed:'Login er bekræftet. Denne test viser ikke distriktsdata.',
    closed:'Testlogin er afsluttet.',
    verified:'Login er bekræftet.', mine:'Mine distrikter', mineLoading:'Henter dine aktive distrikter…',
    mineEmpty:'Du har ingen aktive distrikter.', mineError:'Dine distrikter kunne ikke hentes sikkert.',
    mineRetry:'Prøv igen', territory:'Distrikt', digital:'Aktivt · Digitalt', physical:'Aktivt · Papir'
  },
  en: {
    title:'Sign in to Portal', login:'Sign in with a passkey', invite:'I have an invitation',
    inviteHelp:'Enter the code from your invitation. You will then choose a passkey on this device.',
    token:'Invitation code', otp:'One-time code', verify:'Verify invitation',
    ready:'Continue on this device', logout:'Sign out of the test',
    preparing:'Preparing a secure connection…', checking:'Checking the passkey…',
    prepared:'Ready to open the passkey prompt on this device.',
    readyEnroll:'Invitation verified. Now create a passkey.',
    invalid:'Check that you entered the full code.',
    denied:'Access could not be verified. The code may be incorrect or expired. Ask for a new invitation.',
    expired:'The passkey request expired. Start again.',
    cancelled:'The prompt was closed. Start again. If you redeemed the invitation, ask for a new one.',
    unavailable:'This device cannot use passkeys in this view.',
    uncertain:'The connection could not be confirmed. Check the local connection and start again.',
    confirmed:'Sign-in confirmed. This test does not display territory data.',
    closed:'Test sign-in ended.',
    verified:'Sign-in confirmed.', mine:'My territories', mineLoading:'Loading your active territories…',
    mineEmpty:'You have no active territories.', mineError:'Your territories could not be loaded securely.',
    mineRetry:'Try again', territory:'Territory', digital:'Active · Digital', physical:'Active · Paper'
  }
};
const uuid = /^[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12}$/;
const token = /^[0-9a-f]{64}$/;
const digits = /^[0-9]{8}$/;

export function mountPortalLogin(root, {accountId, createReadyClient, otpId=null, showMine=false}={}) {
  if (!root || root.children.length || typeof createReadyClient !== 'function'
      || typeof showMine !== 'boolean' || !uuid.test(String(accountId)) || (otpId !== null && !token.test(String(otpId))))
    throw new TypeError('Trusted Portal login composition required');
  // Constant markup. No account IDs, codes, server errors or receipts enter HTML.
  root.innerHTML = `<h2 data-auth-copy="title"></h2>
    <div class="auth-actions">
      <button type="button" data-auth-login data-auth-copy="login"></button>
      <button type="button" data-auth-invite aria-expanded="false" aria-controls="portal-invitation-form" data-auth-copy="invite"></button>
    </div>
    <form id="portal-invitation-form" autocomplete="off" hidden>
      <p data-auth-copy="inviteHelp"></p>
      <label for="portal-invitation-code" data-auth-copy="${otpId ? 'otp' : 'token'}"></label>
      <input id="portal-invitation-code" type="password" maxlength="${otpId ? '8' : '64'}" ${otpId ? 'inputmode="numeric"' : ''} required>
      <button type="submit" data-auth-copy="verify"></button>
    </form>
    <button type="button" data-auth-continue data-auth-copy="ready" hidden></button>
    <button type="button" data-auth-logout data-auth-copy="logout" hidden></button>
    <p data-auth-status role="status" tabindex="-1"></p>
    ${showMine ? `<section class="mine-territories" aria-labelledby="mine-territories-title" hidden>
      <h2 id="mine-territories-title" data-auth-copy="mine"></h2>
      <p data-mine-status role="status"></p>
      <ul data-mine-list hidden></ul>
      <button type="button" data-mine-retry data-auth-copy="mineRetry" hidden></button>
    </section>` : ''}`;
  const q = key => root.querySelector(key);
  const login = q('[data-auth-login]'), invite = q('[data-auth-invite]'), form = q('form');
  const input = q('input'), next = q('[data-auth-continue]'), logout = q('[data-auth-logout]');
  const status = q('[data-auth-status]');
  const mine = q('.mine-territories'), mineStatus = q('[data-mine-status]');
  const mineList = q('[data-mine-list]'), mineRetry = q('[data-mine-retry]');
  let mineState = '', mineRows = [], mineRead = null, mineAbort = null, mineVersion = 0;
  let client = null, options = null, expires = 0, timer = null, stage = 'idle', note = '', disposed = false;

  function paint() {
    const t = document.documentElement.lang === 'en' ? words.en : words.da;
    root.querySelectorAll('[data-auth-copy]').forEach(node => { node.textContent=t[node.dataset.authCopy]; });
    status.textContent = t[note] || '';
    root.dataset.authState = stage;
    login.disabled = invite.disabled = stage !== 'idle';
    form.querySelector('button').disabled = input.disabled = stage !== 'idle';
    next.hidden = stage !== 'ready';
    logout.hidden = stage !== 'confirmed';
    if (!mine) return;
    mine.hidden = stage !== 'confirmed' || !mineState;
    mineList.setAttribute('aria-busy', String(mineState === 'mineLoading'));
    mineStatus.textContent = t[mineState] || '';
    mineRetry.hidden = mineState !== 'mineError';
    mineRetry.disabled = !!mineRead;
    mineList.hidden = !mineRows.length;
    mineList.replaceChildren(...mineRows.map(({number,type}) => {
      const row=document.createElement('li'), label=document.createElement('strong');
      const badge=document.createElement('span');
      label.textContent = `${t.territory} ${number}`; badge.textContent=t[type];
      row.append(label,badge);
      return row;
    }));
  }
  function clearMine() {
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
    if (!mine || stage !== 'confirmed' || disposed || mineRead) return;
    const current = client, version = ++mineVersion;
    const live = () => !disposed && client === current && version === mineVersion && stage === 'confirmed';
    mineRows = []; mineState = 'mineLoading'; paint();
    const controller = new AbortController();
    mineAbort = controller;
    const read = Promise.resolve().then(() => current.send('cards.mine', {}, undefined, controller.signal));
    mineRead = read;
    const limit = setTimeout(() => controller.abort(), 10000);
    try {
      const out = await read;
      if (!live()) return;
      if (controller.signal.aborted) throw new Error('Unconfirmed list');
      if (!Array.isArray(out?.assignments) || Object.keys(out).length !== 1)
        throw new Error('Unconfirmed list');
      // B62/C17 authenticate and select the current actor server-side.
      // Keep only the display fields, not identifiers, revisions or material.
      mineRows = out.assignments.map(row => {
        if (row?.status !== 'active' || typeof row.number !== 'string' ||
            !row.number.trim() || Array.from(row.number).length > 40 ||
            !['digital', 'physical'].includes(row.loan_type)) throw new Error('Unconfirmed assignment');
        return {number:row.number,type:row.loan_type};
      });
      mineState = mineRows.length ? 'mineReady' : 'mineEmpty';
    } catch { if (live()) mineState = 'mineError'; }
    finally {
      clearTimeout(limit);
      if (mineRead === read) { mineRead = null; mineAbort = null; }
      if (!disposed && client === current && stage === 'confirmed') paint();
    }
  }
  function leaving() { clearMine(); }
  function returned(event) {
    if (!event.persisted || disposed || stage !== 'confirmed') return;
    const current = client;
    if (mineRead) mineRead.catch(() => {}).finally(() => {
      if (client === current) loadMine();
    });
    else loadMine();
  }
  function drop() {
    clearTimeout(timer);
    options = null;
    expires = 0;
    clearMine();
    const current = client, read = mineRead;
    client = null; mineRead = null; mineAbort = null;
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
  async function prepare(invitation=null) {
    if (stage !== 'idle' || disposed) return;
    if (!globalThis.isSecureContext || !globalThis.PublicKeyCredential || !navigator.credentials) {
      reset('unavailable'); return;
    }
    showForm(false);
    stage = 'preparing'; note = 'preparing'; paint();
    try {
      const current = await createReadyClient();
      if (disposed) { try { current.discard(); } catch {} return; }
      client = current;
      if (invitation) {
        const grant = await current.send('auth.invitation.verify', invitation);
        if (disposed) { try { current.discard(); } catch {} return; }
        if (grant.kind !== 'recovery_only') { reset('denied'); return; }
      }
      const started = performance.now();
      const challenge = await current.send('auth.options', {account_id: accountId});
      if (disposed) { try { current.discard(); } catch {} return; }
      const kind = invitation ? 'registration' : 'authentication';
      if (challenge.kind !== kind || !Number.isSafeInteger(challenge.publicKey?.timeout)
          || challenge.publicKey.timeout <= 0) { reset('denied'); return; }
      options = challenge;
      expires = started + Math.min(challenge.publicKey.timeout, 90000);
      if (performance.now() >= expires) { reset('expired'); return; }
      timer = setTimeout(() => { if (stage === 'ready') reset('expired'); }, expires - performance.now());
      stage = 'ready'; note = invitation ? 'readyEnroll' : 'prepared'; paint(); next.focus();
    } catch { if (!disposed) reset('uncertain'); }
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
      const result = await current.send('auth.complete', {credential});
      if (disposed) { try { current.discard(); } catch {} return; }
      if (result.kind !== 'authenticated') { reset('denied'); return; }
      stage = 'confirmed'; note = showMine ? 'verified' : 'confirmed'; paint(); logout.focus();
      void loadMine();
    } catch (error) {
      if (!disposed) reset(error?.name === 'NotAllowedError' ? 'cancelled'
        : error?.message === 'WEBAUTHN_UNAVAILABLE' ? 'unavailable' : 'uncertain');
    }
  }
  login.addEventListener('click', () => prepare());
  invite.addEventListener('click', () => {
    if (stage === 'idle') showForm(form.hidden);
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
    stage = 'checking'; note = ''; clearMine(); paint();
    let wait;
    try {
      // The B62 client handles one request at a time. Hide rows immediately
      // and try to close the authenticated transport after the read finishes.
      if (mineRead) await Promise.race([
        mineRead.catch(() => {}),
        new Promise((_,reject) => { wait=setTimeout(() => reject(new Error('Pending read')), 5000); })
      ]);
      if (disposed || current !== client) return;
      const result = await current.send('session.logout');
      if (!disposed) reset(result.closed === true ? 'closed' : 'uncertain');
    } catch { if (!disposed) reset('uncertain'); }
    finally { clearTimeout(wait); }
  });
  mineRetry?.addEventListener('click', loadMine);
  if (mine) {
    window.addEventListener('pagehide', leaving);
    window.addEventListener('pageshow', returned);
  }
  document.addEventListener('portal-language-change', paint);
  root.hidden = false;
  paint();
  return () => {
    disposed = true; showForm(false); drop();
    document.removeEventListener('portal-language-change', paint);
    window.removeEventListener('pagehide', leaving);
    window.removeEventListener('pageshow', returned);
    root.replaceChildren(); root.hidden = true;
  };
}
