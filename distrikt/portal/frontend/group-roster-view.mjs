import {mountPublisherProposal} from './group-publisher-proposal.mjs';

const COPY = {
  da: {
    clearFilters: 'Ryd søgning og filter', title: 'Min gruppe', search: 'Søg efter navn eller kortnummer', filter: 'Vis',
    all: 'Alle', overdue: 'Overskredet', physical: 'Papir', digital: 'Digitalt',
    'no-loans': 'Uden kort', members: 'Medlemmer', empty: 'Der er ingen medlemmer i gruppen.',
    'no-results': 'Ingen passer til søgningen eller filteret.', unavailable: 'Gruppeoversigten er ikke tilgængelig.',
    loading: 'Henter gruppeoversigten…', current: 'Gruppeoversigten er indlæst.',
    matches: (n, count) => n === 1 ? 'Viser 1 medlem.' : 'Viser ' + count + ' medlemmer.',
    days: n => n === 1 ? '1 dag' : n + ' dage',
  },
  en: {
    clearFilters: 'Clear search and filter', title: 'My group', search: 'Search by name or card number', filter: 'Show',
    all: 'All', overdue: 'Overdue', physical: 'Paper', digital: 'Digital',
    'no-loans': 'No cards', members: 'Members', empty: 'There are no members in this group.',
    'no-results': 'No matches for this search or filter.', unavailable: 'The group overview is unavailable.',
    loading: 'Loading the group overview…', current: 'The group overview is loaded.',
    matches: (n, count) => n === 1 ? 'Showing 1 member.' : 'Showing ' + count + ' members.',
    days: n => n === 1 ? '1 day' : n + ' days',
  },
};
const FILTERS = ['all', 'overdue', 'physical', 'digital', 'no-loans'];

export function mountGroupRoster(root, onFilter, {syntheticProposalSender=null, syntheticProposalDelivery=false}={}) {
  if (!root || root.children.length || typeof onFilter !== 'function' ||
      (syntheticProposalSender!==null && typeof syntheticProposalSender!=='function')) {
    throw new TypeError('Group roster composition requires an empty root and a filter callback');
  }
  const doc = root.ownerDocument;
  const make = (tag, text) => {
    const node = doc.createElement(tag);
    if (text !== undefined) node.textContent = text;
    return node;
  };
  const title = make('h2'), toolbar = make('div'), status = make('p');
  const search = make('input'), filter = make('select'), clearFilters = make('button');
  const searchLabel = make('label'), filterLabel = make('label');
  const searchText = make('span'), filterText = make('span');
  const totals = make('dl'), list = make('ul');
  toolbar.className = 'group-roster-controls';
  totals.className = 'group-roster-totals';
  list.className = 'group-roster-members';
  search.type = 'search';
  search.autocomplete = 'off';
  search.maxLength = 200;
  status.setAttribute('role', 'status');
  searchLabel.append(searchText, search);
  filterLabel.append(filterText, filter);
  clearFilters.type = 'button';
  clearFilters.hidden = true;
  toolbar.append(searchLabel, filterLabel, clearFilters);
  for (const key of FILTERS) {
    const option = make('option');
    option.value = key;
    filter.append(option);
  }
  root.classList.add('group-roster');
  root.append(title, toolbar, status, totals, list);
  // The host passes a sender only for the explicit authenticated synthetic
  // composition. A roster row or client-side role does not grant access.
  const proposal = syntheticProposalSender ? make('section') : null;
  let proposalView = null, proposalScopeClosed = false;
  if (proposal) {
    proposal.className='group-publisher-proposal';
    root.append(proposal);
  }
  function paintProposal(available, locale) {
    if (!proposal) return;
    if (!available) {
      if (proposalView) proposalScopeClosed=true;
      proposalView?.dispose();proposalView=null;proposal.hidden=true;return;
    }
    // A cleared group scope must be re-composed by the authenticated host.
    // Mere repaint after a transient fault must not allow a second submit.
    if (proposalScopeClosed) return;
    if (!proposalView) proposalView=mountPublisherProposal(proposal,{send:syntheticProposalSender,language:locale,delivery:syntheticProposalDelivery});
    else proposalView.setLanguage(locale);
  }

  const changed = () => onFilter({query: search.value, filter: filter.value});
  search.addEventListener('input', changed);
  filter.addEventListener('change', changed);
  const reset = () => {
    if (clearFilters.hidden) return;
    search.value = '';
    filter.value = 'all';
    changed();
    search.focus?.();
  };
  clearFilters.addEventListener('click', reset);

  // The host supplies only the minimized display model. Clearing also drops
  // search input (which may itself include a member name) and the DOM subtree.
  function clear() {
    root.hidden = true;
    search.value = '';
    filter.value = 'all';
    toolbar.hidden = true;
    clearFilters.hidden = true;
    status.textContent = '';
    totals.replaceChildren();
    list.replaceChildren();
    paintProposal(false);
  }
  function paint(view, language) {
    if (!view) { clear(); return; }
    const locale = language === 'en' ? 'en' : 'da';
    const copy = COPY[locale], format = new Intl.NumberFormat(locale);
    title.textContent = copy.title;
    searchText.textContent = copy.search;
    filterText.textContent = copy.filter;
    search.setAttribute("aria-label", copy.search);
    filter.setAttribute("aria-label", copy.filter);
    for (const option of filter.options) option.textContent = copy[option.value];
    totals.replaceChildren();
    list.replaceChildren();
    const available = ['ready', 'no-results', 'empty'].includes(view.status);
    paintProposal(available,locale);
    toolbar.hidden = !available || view.status === 'empty';
    totals.hidden = !available;
    list.hidden = view.status !== 'ready';
    const filtered = search.value.trim() !== '' || filter.value !== 'all';
    clearFilters.textContent = copy.clearFilters;
    clearFilters.hidden = !available || !filtered;
    const message = view.status === 'ready' && filtered
      ? copy.matches(view.rows.length, format.format(view.rows.length))
      : copy[view.status === 'ready' ? 'current' : view.status] || copy.unavailable;
    // Keep the live region mounted and don't repeat an identical announcement.
    if (status.textContent !== message) status.textContent = message;
    if (available) {
      for (const key of ['members', 'physical', 'digital', 'overdue']) {
        const cell = make('div');
        cell.append(make('dt', copy[key]), make('dd', format.format(view.counts[key])));
        totals.append(cell);
      }
      for (const row of view.rows) {
        const person = make('li');
        person.append(make('strong', row.name));
        if (!row.loans.length) person.append(make('p', copy['no-loans']));
        else {
          const cards = make('ul');
          for (const loan of row.loans) {
            const item = make('li');
            item.append(make('span', loan.number),
              make('span', [copy[loan.type], copy.days(loan.ageDays),
                ...(loan.overdue ? [copy.overdue] : [])].join(' · ')));
            cards.append(item);
          }
          person.append(cards);
        }
        list.append(person);
      }
    }
    root.hidden = false;
  }
  clear();
  return {paint, clear, destroy() {
    clear();
    search.removeEventListener('input', changed);
    filter.removeEventListener('change', changed);
    clearFilters.removeEventListener('click', reset);
    root.replaceChildren();
  }};
}
