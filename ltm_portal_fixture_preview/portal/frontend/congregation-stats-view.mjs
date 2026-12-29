// Display-only: the host must supply an authorized, congregation-wide Desktop
// summary. No source records, filter inputs, URLs, or requests belong here.
const labels = {
  da: {title:'Menighedens statistik', unavailable:'Menighedens statistik er ikke tilgængelig.',
    coveragePercent:'Dækning i tjenesteåret', covered:(n,total)=>`${n} af ${total} kort gennemgået`, visits:'Kendte besøgspunkter', completions:'Gennemgange i tjenesteåret', stock:'Kort hjemme',
    partialVisits:n=>`Antal besøgspunkter mangler for ${n} kort. Tallet viser kun kendte besøgspunkter.`,
    outstanding:'Kort der mangler gennemgang i tjenesteåret', outstandingHome:'Heraf kort hjemme',
    trend:'Gennemgange pr. måned', average:'Tid fra udlevering til gennemført aflevering',
    month:'Måned', recorded:'Registrerede gennemgange', approximate:n=>`Ca. ${n} dage`,
    hiddenCount:'Ikke vist', hiddenDuration:'Ikke nok historik til visning'},
  en: {title:'Congregation statistics', unavailable:'Congregation statistics are unavailable.',
    coveragePercent:'Service-year coverage', covered:(n,total)=>`${n} of ${total} cards completed`, visits:'Known visit points', completions:'Service-year completions', stock:'Cards at home',
    partialVisits:n=>`Visit-point counts are missing for ${n} ${n==='1'?'card':'cards'}. Only known visit points are included.`,
    outstanding:'Cards still due this service year', outstandingHome:'Of those, cards at home',
    trend:'Completions by month', average:'Time from assignment to completed return',
    month:'Month', recorded:'Recorded completions', approximate:n=>`About ${n} days`,
    hiddenCount:'Not shown', hiddenDuration:'Not enough history to display'},
};
const fields = ['coveragePercent','visits','completions','stock','outstanding','outstandingHome'];
const PERIOD_KEYS = ['start','end','completions','territories','completed_territories',
  'missing','assigned','home','missing_assigned','missing_home'];
const TOTAL_KEYS = ['visit_points','unknown_visit_cards','complete_visit_points','temporary_cards'];
const exact = (obj,keys) => obj && typeof obj === 'object' && !Array.isArray(obj) &&
  Object.keys(obj).length === keys.length && keys.every(key => Object.hasOwn(obj,key));
const count = n => Number.isSafeInteger(n) && n >= 0;
const day = s => {
  if (typeof s !== 'string' || !/^\d{4}-\d{2}-\d{2}$/.test(s)) return false;
  const instant = new Date(s + 'T00:00:00Z');
  return !Number.isNaN(+instant) && instant.toISOString().slice(0,10) === s;
};

// Only the minimized AccessPolicy result is accepted; never a sync event.
// All periods are fixed, with no user-selectable scope.
export function readCongregationStats(result) {
  const baseKeys = ['statistics_revision','as_of','periods','territory_totals'];
  const hasDetail = !!result && Object.hasOwn(result,'reviewed_detail');
  if (!exact(result,hasDetail ? [...baseKeys,'reviewed_detail'] : baseKeys) ||
      !count(result.statistics_revision) || !result.statistics_revision || !day(result.as_of) ||
      !exact(result.periods,['calendar','service','rolling']) ||
      !exact(result.territory_totals,TOTAL_KEYS) ||
      !TOTAL_KEYS.every(key => count(result.territory_totals[key]))) return null;
  for (const period of Object.values(result.periods)) {
    if (!exact(period,PERIOD_KEYS) || !day(period.start) || period.start > period.end ||
        period.end !== result.as_of || !PERIOD_KEYS.slice(2).every(key => count(period[key])) ||
        period.completed_territories !== period.territories-period.missing ||
        period.assigned !== period.territories-period.home ||
        period.missing_assigned !== period.missing-period.missing_home ||
        period.missing_assigned > period.assigned || period.missing_home > period.home) return null;
  }
  const service = result.periods.service;
  let detail = null;
  if (hasDetail) {
    const value = result.reviewed_detail;
    if (!exact(value,['monthly_completions','rounded_completed_return_days']) ||
        !Array.isArray(value.monthly_completions)) return null;
    const duration = value.rounded_completed_return_days;
    if (duration !== null && (!count(duration) || duration > 3650 || duration % 5)) return null;
    const asOf = new Date(result.as_of + 'T00:00:00Z');
    const end = asOf.getUTCFullYear()*12 + asOf.getUTCMonth();
    const start = (asOf.getUTCFullYear() - (asOf.getUTCMonth() < 8 ? 1 : 0))*12 + 8;
    if (value.monthly_completions.length !== end-start+1) return null;
    const months = [];
    for (const [i,row] of value.monthly_completions.entries()) {
      if (!exact(row,['month','recorded'])) return null;
      const index = start+i;
      const month = `${String(Math.floor(index/12)).padStart(4,'0')}-${String(index%12+1).padStart(2,'0')}`;
      const n = row.recorded;
      if (row.month !== month || n !== null && (!count(n) || n > 100000 || (n > 0 && n < 5))) return null;
      months.push({month, recorded:n});
    }
    detail = {months,duration};
  }
  return {
    ...(detail ? {detail} : {}),
    coveragePercent: service.territories ? Math.round(service.completed_territories/service.territories*100) : null,
    serviceStart: service.start,
    serviceEnd: service.end,
    serviceCompleted: service.completed_territories,
    serviceTotal: service.territories,
    visits: result.territory_totals.visit_points,
    unknownVisitCards: result.territory_totals.unknown_visit_cards,
    completions: service.completions,
    stock: service.home,
    outstanding: service.missing,
    outstandingHome: service.missing_home,
  };
}

export function mountCongregationStats(root) {
  if (!root || root.children.length) throw new TypeError('Expected an empty statistics root');
  const make = tag => root.ownerDocument.createElement(tag);
  const title = make('h2'), status = make('p'), totals = make('dl'), detailSection = make('section');
  status.setAttribute('role','status');
  totals.className = 'group-roster-totals';
  root.classList.add('group-roster');
  root.append(title,status,totals,detailSection);

  function clear() {
    root.hidden = true;
    status.textContent = '';
    totals.replaceChildren();
    totals.hidden = true;
    detailSection.replaceChildren();
    detailSection.hidden = true;
  }
  function paint(summary, language) {
    clear();
    const locale = language === 'en' ? 'en' : 'da', copy = labels[locale];
    title.textContent = copy.title;
    root.hidden = false;
    summary = readCongregationStats(summary);
    if (!summary) {
      status.textContent = copy.unavailable;
      return;
    }
    const number = new Intl.NumberFormat(locale);
    const percent = new Intl.NumberFormat(locale,{style:'percent'});
    if (summary.unknownVisitCards) status.textContent = copy.partialVisits(number.format(summary.unknownVisitCards));
    for (const key of fields) {
      if (summary[key] === null) continue;
      const item = make('div'), label = make('dt'), value = make('dd');
      label.textContent = copy[key];
      value.textContent = key === 'coveragePercent' ? percent.format(summary[key]/100) : number.format(summary[key]);
      item.append(label,value);
      if (key === 'coveragePercent') {
        item.className = 'congregation-coverage';
        const meter = make('meter'), detail = make('p'), dates = make('p');
        meter.setAttribute('min','0');
        meter.setAttribute('max',String(summary.serviceTotal));
        meter.setAttribute('value',String(summary.serviceCompleted));
        detail.textContent = copy.covered(number.format(summary.serviceCompleted),number.format(summary.serviceTotal));
        meter.setAttribute('aria-label',`${copy.coveragePercent}: ${detail.textContent}`);
        const date = new Intl.DateTimeFormat(locale,{dateStyle:'medium',timeZone:'UTC'});
        dates.textContent = `${date.format(new Date(summary.serviceStart))} – ${date.format(new Date(summary.serviceEnd))}`;
        value.append(meter,detail,dates);
      }
      totals.append(item);
    }
    totals.hidden = false;
    if (summary.detail) {
      const {months,duration} = summary.detail;
      const average = make('dl'), label = make('dt'), value = make('dd');
      label.textContent = copy.average;
      value.textContent = duration === null ? copy.hiddenDuration : copy.approximate(number.format(duration));
      average.append(label,value);
      const table = make('table'), caption = make('caption'), head = make('thead'), body = make('tbody');
      caption.textContent = copy.trend;
      const headings = make('tr');
      for (const titleText of [copy.month,copy.recorded]) {
        const heading = make('th');
        heading.scope = 'col';
        heading.textContent = titleText;
        headings.append(heading);
      }
      head.append(headings);
      const monthLabel = new Intl.DateTimeFormat(locale,{month:'short',year:'numeric',timeZone:'UTC'});
      for (const {month,recorded} of months) {
        const row = make('tr'), date = make('th'), total = make('td');
        date.scope = 'row';
        date.textContent = monthLabel.format(new Date(month + '-01T00:00:00Z'));
        total.textContent = recorded === null ? copy.hiddenCount : number.format(recorded);
        row.append(date,total);
        body.append(row);
      }
      table.append(caption,head,body);
      detailSection.append(average,table);
      detailSection.hidden = false;
    }
  }
  clear();
  return {paint,clear,destroy() { clear(); root.replaceChildren(); }};
}
