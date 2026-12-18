// Display-only: the host must supply an authorized, congregation-wide Desktop
// summary. No source records, filter inputs, URLs, or requests belong here.
const labels = {
  da: {title:'Menighedens statistik', unavailable:'Menighedens statistik er ikke tilgængelig.',
    coveragePercent:'Dækning', visits:'Besøg', queued:'I kø', stock:'På lager'},
  en: {title:'Congregation statistics', unavailable:'Congregation statistics are unavailable.',
    coveragePercent:'Coverage', visits:'Visits', queued:'Queued', stock:'In stock'},
};
const fields = ['coveragePercent','visits','queued','stock'];

export function mountCongregationStats(root) {
  if (!root || root.children.length) throw new TypeError('Expected an empty statistics root');
  const make = tag => root.ownerDocument.createElement(tag);
  const title = make('h2'), status = make('p'), totals = make('dl');
  status.setAttribute('role','status');
  totals.className = 'group-roster-totals';
  root.classList.add('group-roster');
  root.append(title,status,totals);

  function clear() {
    root.hidden = true;
    status.textContent = '';
    totals.replaceChildren();
    totals.hidden = true;
  }
  function paint(summary, language) {
    clear();
    const locale = language === 'en' ? 'en' : 'da', copy = labels[locale];
    title.textContent = copy.title;
    root.hidden = false;
    const valid = summary && typeof summary === 'object' && !Array.isArray(summary) &&
      Object.keys(summary).length === fields.length && fields.every(key =>
        Object.hasOwn(summary,key) && (summary[key] === null ||
          (Number.isSafeInteger(summary[key]) && summary[key] >= 0 &&
          (key !== 'coveragePercent' || summary[key] <= 100))));
    if (!valid || fields.every(key => summary[key] === null)) {
      status.textContent = copy.unavailable;
      return;
    }
    const number = new Intl.NumberFormat(locale);
    const percent = new Intl.NumberFormat(locale,{style:'percent'});
    for (const key of fields) {
      if (summary[key] === null) continue;
      const item = make('div'), label = make('dt'), value = make('dd');
      label.textContent = copy[key];
      value.textContent = key === 'coveragePercent' ? percent.format(summary[key]/100) : number.format(summary[key]);
      item.append(label,value);
      totals.append(item);
    }
    totals.hidden = false;
  }
  clear();
  return {paint,clear,destroy() { clear(); root.replaceChildren(); }};
}
