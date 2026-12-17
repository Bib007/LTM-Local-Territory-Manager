const copy = {
  da: {
    title: 'Portalens udviklingsmiljø', skip: 'Gå til indhold', language: 'Sprog',
    navigation: 'Portalnavigation', overview: 'Overblik', help: 'Hjælp', eyebrow: 'LTM 2.0.0 · TESTMILJØ',
    intro: 'Her kan du afprøve portalens ramme med fiktive testdata. Testlogin kræver en særskilt, godkendt lokal opsætning.',
    service: 'Servicestatus', loading: 'Kontrollerer lokal service…',
    ready: 'Lokal testservice klar · IB deaktiveret',
    unavailable: 'Testservicen er ikke klar. Ingen data er ændret.', retry: 'Prøv igen',
    helpTitle: 'Hjælp til testmiljøet',
    helpBody: 'Brug en lokal testinstallation. Indtast ikke rigtige navne eller adresser. Hvis servicen ikke svarer, kan du prøve igen, når den er startet.',
    footer: 'Lokal udvikling · Ikke til drift'
  },
  en: {
    title: 'Portal development environment', skip: 'Skip to content', language: 'Language',
    navigation: 'Portal navigation', overview: 'Overview', help: 'Help', eyebrow: 'LTM 2.0.0 · TEST ENVIRONMENT',
    intro: 'Try the portal layout with fictional data. Test sign-in requires a separate, approved local setup.',
    service: 'Service status', loading: 'Checking the local service…',
    ready: 'Local test service ready · Do-not-call records disabled',
    unavailable: 'The test service is not ready. No data has been changed.', retry: 'Try again',
    helpTitle: 'Help with the test environment',
    helpBody: 'Use a local test installation. Do not enter real names or addresses. If the service is not responding, try again after it has started.',
    footer: 'Local development · Not for production use'
  }
};
const status = document.querySelector('#status');
const selector = document.querySelector('#language');
const retry = document.querySelector('#retry');
const preference = 'ltm-portal-language';
let language = navigator.language.toLowerCase().startsWith('da') ? 'da' : 'en';
try {
  const saved = localStorage.getItem(preference);
  if (saved === 'da' || saved === 'en') language = saved;
} catch { /* The shell remains usable if storage is unavailable. */ }
let state = 'loading';

function paint() {
  const words = copy[language];
  document.documentElement.lang = language;
  document.title = 'LTM Portal · ' + words.title;
  selector.value = language;
  document.querySelectorAll('[data-copy]').forEach(node => { node.textContent = words[node.dataset.copy]; });
  document.querySelectorAll('[data-aria]').forEach(node => { node.setAttribute('aria-label', words[node.dataset.aria]); });
  status.textContent = words[state];
  status.dataset.state = state;
  retry.hidden = state !== 'unavailable';
}

async function check() {
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), 5000);
  state = 'loading';
  paint();
  try {
    const response = await fetch('/health', {cache: 'no-store', credentials: 'omit', signal: controller.signal});
    const result = await response.json();
    state = response.ok && result.status === 'ok' && result.synthetic_only === true && result.ib_enabled === false
      ? 'ready' : 'unavailable';
  } catch {
    state = 'unavailable';
  } finally {
    clearTimeout(timer);
    paint();
  }
}

selector.addEventListener('change', () => {
  if (selector.value !== 'da' && selector.value !== 'en') return;
  language = selector.value;
  try { localStorage.setItem(preference, language); } catch { /* Language remains set for this page. */ }
  paint();
  document.dispatchEvent(new Event('portal-language-change'));
});
retry.addEventListener('click', () => {
  status.tabIndex = -1;
  status.focus({preventScroll: true});
  check();
});
check();
