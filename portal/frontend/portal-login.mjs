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
    closed:'Testlogin er afsluttet.'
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
    closed:'Test sign-in ended.'
  }
};
const uuid = /^[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12}$/;
const token = /^[0-9a-f]{64}$/;
const digits = /^[0-9]{8}$/;

export function mountPortalLogin(root, {accountId, createReadyClient, otpId=null}={}) {
  if (!root || root.children.length || typeof createReadyClient !== 'function'
      || !uuid.test(String(accountId)) || (otpId !== null && !token.test(String(otpId))))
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
    <p data-auth-status role="status" tabindex="-1"></p>`;
  const q = key => root.querySelector(key);
  const login = q('[data-auth-login]'), invite = q('[data-auth-invite]'), form = q('form');
  const input = q('input'), next = q('[data-auth-continue]'), logout = q('[data-auth-logout]');
  const status = q('[data-auth-status]');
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
  }
  function drop() {
    clearTimeout(timer);
    options = null;
    expires = 0;
    try { client?.discard(); } catch { /* A busy verified client closes at completion. */ }
    client = null;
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
      stage = 'confirmed'; note = 'confirmed'; paint(); logout.focus();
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
    stage = 'checking'; note = ''; paint();
    try {
      const result = await current.send('session.logout');
      if (!disposed) reset(result.closed === true ? 'closed' : 'uncertain');
    } catch { if (!disposed) reset('uncertain'); }
  });
  document.addEventListener('portal-language-change', paint);
  root.hidden = false;
  paint();
  return () => {
    disposed = true; showForm(false); drop();
    document.removeEventListener('portal-language-change', paint);
    root.replaceChildren(); root.hidden = true;
  };
}
