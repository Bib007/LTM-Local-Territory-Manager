const status = document.querySelector('#status');
try {
  const response = await fetch('/health', {cache: 'no-store', credentials: 'omit'});
  const data = await response.json();
  status.textContent = response.ok && data.synthetic_only === true && data.ib_enabled === false
    ? 'Lokal testservice klar · IB deaktiveret'
    : 'Testservice ikke klar';
} catch {
  status.textContent = 'Testservice ikke klar';
}
