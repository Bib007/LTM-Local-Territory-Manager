// Fixed, invented examples for the Home Assistant preview, never data from another app.
const cards = [
  {number: 'T01', da: 'Testområde nord', en: 'North test area',
    shape: 'M 53 33 L 173 24 L 204 91 L 149 148 L 69 132 Z'},
  {number: 'T02', da: 'Testområde syd', en: 'South test area',
    shape: 'M 41 72 L 101 26 L 198 47 L 183 122 L 130 153 L 57 133 Z'},
  {number: 'T03', da: 'Testområde vest', en: 'West test area',
    shape: 'M 37 40 L 159 32 L 182 65 L 209 128 L 107 148 L 55 115 Z'}
];
const copy = {
  da: {title: 'Prøv tre fiktive distrikter', intro: 'Kortene er kun eksempler. Intet kan udleveres eller synkroniseres.',
    label: 'Vælg et testkort', outline: 'Skitse af testområdet', none: 'Vælg et kort for at se skitsen.', close: 'Luk kort'},
  en: {title: 'Try three fictional territories', intro: 'These cards are examples only. Nothing can be assigned or synced.',
    label: 'Choose a test card', outline: 'Sketch of the test area', none: 'Choose a card to view the sketch.', close: 'Close card'}
};
const section = document.querySelector('#haos-test-cards');
if (section) {
  const title = section.querySelector('h2');
  const list = section.querySelector('fieldset');
  const detail = section.querySelector('figure');
  const caption = detail.querySelector('figcaption');
  const svg = detail.querySelector('svg');
  const close = section.querySelector('[data-close]');
  let selected = null;
  let previous = null;
  function paint() {
    const lang = document.documentElement.lang === 'en' ? 'en' : 'da';
    const words = copy[lang];
    title.textContent = words.title;
    section.querySelector('[data-intro]').textContent = words.intro;
    section.querySelector('legend').textContent = words.label;
    section.querySelector('[data-empty]').textContent = words.none;
    section.querySelector('[data-empty]').hidden = selected !== null;
    close.textContent = words.close;
    close.hidden = selected === null;
    detail.hidden = selected === null;
    for (const [index, button] of [...list.querySelectorAll('button')].entries()) {
      const row = cards[index];
      button.textContent = row.number + ' · ' + row[lang];
      button.setAttribute('aria-pressed', String(row === selected));
    }
    caption.textContent = selected ? selected.number + ' · ' + selected[lang] : '';
    svg.setAttribute('aria-label', words.outline);
    svg.querySelector('path').setAttribute('d', selected?.shape ?? '');
  }
  for (const row of cards) {
    const button = document.createElement('button');
    button.type = 'button';
    button.setAttribute('aria-controls', detail.id);
    button.addEventListener('click', () => {
      selected = row;
      previous = button;
      paint();
    });
    list.append(button);
  }
  close.addEventListener('click', () => {
    selected = null;
    paint();
    previous?.focus();
  });
  document.addEventListener('portal-language-change', paint);
  paint();
  section.hidden = false;
}
