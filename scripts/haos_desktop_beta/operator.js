'use strict';

const $ = id => document.getElementById(id);
let session, state, busy = false;
function message(value) { $('feedback').textContent = value; }
async function api(path, body) {
    const headers = {};
    if (session?.csrf) headers['X-Distrikt-Token'] = session.csrf;
    if (body !== undefined) {
        headers['Content-Type'] = 'application/json';
        headers['X-LTM-HAOS-Desktop'] = '1';
    }
    const response = await fetch(path, {
        method: body === undefined ? 'GET' : 'POST',
        headers, body: body === undefined ? undefined : JSON.stringify(body),
        credentials: 'same-origin', cache: 'no-store'
    });
    const data = await response.json();
    if (!response.ok) throw Error(data.error || 'Desktop har ikke bekræftet anmodningen.');
    return data;
}
async function refresh() {
    session = await api('api/bootstrap');
    $('login').hidden = session.signed_in;
    $('workspace').hidden = !session.signed_in;
    if (!session.signed_in) {
        state = undefined;
        $('districts').replaceChildren();
        $('login-title').textContent = session.profiles ? 'Log ind på Desktop' : 'Opret den fiktive Desktop-administrator';
        $('submit-account').textContent = session.profiles ? 'Log ind' : 'Opret administrator';
        $('login').elements.password.autocomplete = session.profiles ? 'current-password' : 'new-password';
        return;
    }
    state = await api('api/state');
    $('districts').replaceChildren(...(state.cards || []).map(card => {
        const node = document.createElement('li');
        node.textContent = [card.number, card.name].filter(Boolean).join(' · ');
        return node;
    }));
    const setup = state.settings?.portal_setup;
    const enabled = setup && setup.state !== 'disabled';
    $('settings').textContent = setup
        ? (enabled ? 'Portal er slået til på Desktop. ' : 'Portal er slået fra. ')
            + (setup.origin || 'Ingen Portal-adresse gemt.')
        : 'Portal-opsætningen kræver lokal administratoradgang.';
    $('origin-form').hidden = !enabled;
    $('origin-form').elements.origin.value = setup?.origin || '';
    $('toggle').hidden = !setup;
    $('probe').hidden = !enabled;
    $('toggle').textContent = enabled ? 'Slå Portal fra' : 'Slå Portal til';
}
async function work(fn) {
    if (busy) return;
    busy = true;
    try { message(''); await fn(); }
    catch (error) { message(error.message || 'Anmodningen blev ikke bekræftet.'); }
    finally { busy = false; }
}
async function mutate(action, data = {}) {
    await api('api/mutate', {action, data, profile_snapshot: state?.profile?.snapshot});
    await refresh();
}
$('login').addEventListener('submit', event => {
    event.preventDefault();
    work(async () => {
        const input = Object.fromEntries(new FormData(event.currentTarget));
        try {
            if (!session?.profiles) {
                await api('api/profiles/activate', {...input, confirmation: 'AKTIVÉR PROFILER'});
                await refresh();
            }
            await api('api/login', input);
            await refresh();
            if (!session.signed_in) message('Desktop-sessionen blev ikke gemt. Åbn HA via HTTPS.');
        } finally {
            $('login').elements.password.value = '';
        }
    });
});
$('origin-form').addEventListener('submit', event => {
    event.preventDefault();
    work(() => mutate('portal.setup.address', {origin: event.currentTarget.elements.origin.value}));
});
$('toggle').addEventListener('click', () =>
    work(() => mutate(state?.settings?.portal_setup?.state !== 'disabled' ? 'portal.setup.disable' : 'portal.setup.enable')));
$('probe').addEventListener('click', () => work(async () => {
    const result = await api('api/portal/connection-test', {});
    const transport = result.result?.transport;
    message(transport === 'fixture_quarantined'
        ? 'Den fiktive Portal svarede med sin bekræftede identitet. Synkronisering er stadig låst.'
        : transport === 'busy'
        ? 'En forbindelsesprøve kører allerede.'
        : 'Ingen Desktop–Portal-forbindelse er bekræftet i denne prøve.');
}));
$('logout').addEventListener('click', () => work(async () => { await api('api/logout', {}); await refresh(); }));
work(refresh);
