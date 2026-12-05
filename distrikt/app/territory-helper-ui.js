'use strict';

const TerritoryHelperUI = {
  allowed() {
    return !!state && (!state.profile || (!state.profile.desk_only &&
      ProfilesUI.canAction('setup.territory-helper.preview')));
  },
  button(fromGuide = false) {
    const icon = fromGuide ? '<img src="/territory-helper-icon.webp" width="24" height="24" alt="" style="vertical-align:middle;margin-inline-end:8px">' : '';
    return this.allowed()
      ? '<button type="button" data-th-import="open"' + (fromGuide ? ' data-guide="yes"' : '') + '>' + icon + ui('Importér fra Territory Helper') + '</button>'
      : '';
  },
  fields: [
    ['cards', 'Distrikter · CSV', '.csv'],
    ['locations', 'Lokationer · CSV', '.csv'],
    ['ib', 'IB · CSV', '.csv'],
    ['publishers', 'Forkyndere · CSV', '.csv'],
    ['assignments', 'Tildelinger → Altid · CSV', '.csv'],
    ['geometry', 'Distrikter · JSON', '.json,.geojson'],
    ['kml', 'Distrikter · KML', '.kml'],
    ['main_boundary', 'Samlet distriktsgrænse · KML / GeoJSON', '.kml,.json,.geojson']
  ],
  open(fromGuide) {
    if (!this.allowed()) return;
    this.session = null;
    this.guideStep = fromGuide ? Onboarding.step : null;
    this.uploads = [];
    openDialog(`<h2>${ui('Importér fra Territory Helper')}</h2>
      <ol><li>${ui('Åbn Importér / Eksportér i Territory Helper.')}</li>
        <li>${ui('Hent distrikter, lokationer, IB, forkyndere og Tildelinger → Altid som CSV.')}</li>
        <li>${ui('Hent også distrikter som JSON eller KML, hvis du vil have kortgrænserne med.')}</li>
        <li>${ui('Slip alle filerne i feltet. LTM sorterer dem efter type.')}</li></ol>
      <form id="thFilesForm">
        <div id="thDropZone" class="panel" style="border-style:dashed">
          <label for="thFiles">${ui('Træk eksportfiler hertil, eller vælg filer')}</label>
          <input id="thFiles" type="file" accept=".csv,.json,.geojson,.kml" multiple>
          <ul id="thFileList" aria-live="polite"></ul>
        </div>
        <label for="thMainBoundary">${ui('Samlet distriktsgrænse (valgfri) · KML / GeoJSON')}</label>
        <input id="thMainBoundary" type="file" accept=".kml,.json,.geojson">
        <p class="hint">${ui('Vælg ydergrænsen separat fra de enkelte distriktskort.')}</p>
        <p class="hint">${ui('Vælg mindst distrikternes CSV eller JSON. Tilføj de øvrige filer, hvis du vil have deres data med.')}</p>
        <p id="formError" role="alert"></p>
        <div class="actions"><button class="primary">${ui('Forhåndsvis kort')}</button><button type="button" data-action="close">${ui('Annuller')}</button></div>
      </form>`);
  },
  addFiles(files) {
    for (const file of files) {
      if (!this.uploads.some(old => old.name === file.name && old.size === file.size && old.lastModified === file.lastModified))
        this.uploads.push(file);
    }
    this.showFiles();
  },
  showFiles() {
    const list = el('thFileList');
    list.innerHTML = this.uploads.map((file, index) =>
      `<li>${esc(file.name)} <button type="button" data-th-import="remove" data-index="${index}">${ui('Fjern')}</button></li>`).join('');
  },
  async preview(form) {
    if (!this.allowed()) return;
    const button = form.querySelector('button.primary');
    if (button.disabled) return;
    button.disabled = true;
    const active = () => form.isConnected && el('dialog').open;
    try {
      const mainFile = el('thMainBoundary')?.files?.[0];
      const selected = this.uploads.map(file=>({file,main_boundary:false}));
      if(mainFile)selected.push({file:mainFile,main_boundary:true});
      if (!selected.length || selected.length > this.fields.length)
        throw Error('Vælg én eksportfil på højst 2 MB pr. filtype.');
      const uploads = [];
      for (const {file,main_boundary} of selected) {
        if (file.size > 2000000) throw Error('Vælg én eksportfil på højst 2 MB pr. filtype.');
        const bytes = new Uint8Array(await file.arrayBuffer());
        let content;
        if (bytes[0] === 255 && bytes[1] === 254 || bytes[0] === 254 && bytes[1] === 255)
          content = new TextDecoder(bytes[0] === 255 ? 'utf-16le' : 'utf-16be').decode(bytes);
        else {
          try { content = new TextDecoder('utf-8', {fatal: true}).decode(bytes); }
          catch { content = new TextDecoder('windows-1252').decode(bytes); }
        }
        uploads.push({name: file.name, content, ...(main_boundary?{main_boundary:true}:{})});
      }
      if (!active()) return;
      const response = await api('/api/mutate', {action: 'setup.territory-helper.preview', data: {uploads}});
      const {result} = await response.json();
      if (!active()) return;
      this.session = {...result, saved: new Map(), index: 0};
      this.show();
    } catch (error) {
      if (active()) I18n.errorContent(el('formError'), error.status === 404
        ? 'Denne server har ikke filimporten. Opdatér LTM til den nyeste version, og prøv igen.' : error);
    } finally {
      if (active()) button.disabled = false;
    }
  },
  outline(polygon, locations) {
    const locationsWithPoints = locations.filter(a => Number.isFinite(a.lng) && Number.isFinite(a.lat));
    const raw = [...polygon, ...locationsWithPoints.map(a => [a.lng, a.lat])];
    if (!raw.length) return '<p class="hint">' + ui('Ingen geografisk grænse i importen.') + '</p>';
    const cos = Math.cos(raw[0][1] * Math.PI / 180);
    const west = Math.min(...raw.map(p => p[0])), east = Math.max(...raw.map(p => p[0]));
    const south = Math.min(...raw.map(p => p[1])), north = Math.max(...raw.map(p => p[1]));
    const width = (east - west) * cos, height = north - south;
    const scale = Math.min(300 / (width || 0.00001), 156 / (height || 0.00001));
    const xy = ([lng, lat]) => [((lng - west) * cos * scale + (320 - width * scale) / 2).toFixed(2),
      ((north - lat) * scale + (176 - height * scale) / 2).toFixed(2)];
    const dots = locationsWithPoints.map(p => {
      const [x, y] = xy([p.lng, p.lat]);
      return `<circle cx="${x}" cy="${y}" r="2.5" fill="#477596"/>`;
    }).join('');
    return `<svg width="320" height="176" viewBox="0 0 320 176" style="max-width:100%" role="img" ${I18n.attribute('aria', 'Distriktsgrænse')}>
      <polygon points="${polygon.map(p => xy(p).join(',')).join(' ')}" fill="#477596" fill-opacity=".16" stroke="#477596" stroke-width="2"/>${dots}</svg>`;
  },
  list(label, rows, renderer) {
    return `<details><summary>${ui(label)} · ${rows.length}</summary>
      ${rows.length ? '<ul>' + rows.map(row => '<li>' + renderer(row) + '</li>').join('') + '</ul>' : ''}</details>`;
  },
  diagnostic(row) {
    const c = row.context || {};
    const types = {locations: 'Lokationer', ib: 'IB', assignments: 'Tildelinger', number: 'Kortnummer',
      name: 'Kortnavn', note: 'Importeret kortnotat', boundary: 'Distriktsgrænse'};
    const parts = [
      row.file && esc(I18n.text(row.file)),
      c.row && ui('CSV-række {row}', {row: c.row}),
      c.kml_index && ui('KML-element {number}', {number: c.kml_index}),
      c.folder && ui('KML-mappe: {name}', {name: c.folder}),
      c.kml_name && ui('KML-navn: {name}', {name: c.kml_name}),
      c.card_number && ui('Kortnummer i eksporten: {number}', {number: c.card_number}),
      c.card_id && ui('Kort-id i eksporten: {id}', {id: c.card_id})
    ].filter(Boolean);
    const address = [c.address, [c.road, c.post].filter(Boolean).join(' · '),
      [c.floor, c.door].filter(Boolean).join(' '), c.lat && c.lng && `${c.lat}, ${c.lng}`].filter(Boolean).join(' · ');
    if (address) parts.push(esc(address));
    if (Object.hasOwn(c, 'house')) parts.push(c.house
      ? ui('Husnummer i eksporten: “{value}”', {value: c.house})
      : ui('Husnummer i eksporten: tomt'));
    if (c.publisher) parts.push(esc([c.publisher, c.assigned, c.returned].filter(Boolean).join(' · ')));
    if (c.number || c.name) parts.push(esc(c.number || c.name));
    const prior = {
      'Rækker uden entydigt kort': 'LTM fandt ikke ét sikkert distriktskort til denne række. Sammenlign kortnummer eller KML-navn med distriktslisten.',
      'Kontrollér kortets grænse i eksportfilerne.': 'LTM kunne ikke bruge grænsen direkte. En ny forhåndsvisning af eksportfilerne viser den konkrete årsag.',
      'Brug et husnummer som 42 eller 42B.': 'Husnummerfeltet skal indeholde ét husnummer, fx 42 eller 42B. Et interval eller flere numre kræver separate adresser.'
    };
    return `<strong>${ui(types[row.kind] || 'Import')} · ${ui(prior[row.message] || row.message, row.params)}</strong>
      ${parts.length ? `<div>${parts.join(' · ')}</div>` : ''}
      ${row.detail ? `<p>${esc(I18n.text(row.detail))}</p>` : ''}`;
  },
  taskDiagnostics(note) {
    const details = note.territory_helper_diagnostics;
    if (!details?.rows.length) return '';
    const remaining = details.total - details.rows.length;
    return `<ul>${details.rows.map(row => `<li>${this.diagnostic(row)}</li>`).join('')}</ul>
      ${remaining ? `<p class="hint">${ui('{count} flere rækker under Ret importerede rækker.', {count: remaining})}</p>` : ''}`;
  },
  overlappingLoans(entry) {
    if (!entry.overlapping_loans?.length) return '';
    return `<section class="notice">
      <h3>${ui('Udlån, der overlapper denne række')}</h3><ul>
      ${entry.overlapping_loans.map(loan => `<li><strong>${esc(loan.publisher || I18n.text('Ukendt'))}</strong> ·
        ${ui('Udleveret')} ${esc(fmt(loan.assigned))} ·
        ${loan.returned ? ui('Afleveret') + ' ' + esc(fmt(loan.returned)) : ui('Stadig udleveret')}
        ${loan.deleted ? ' · ' + ui('I gendannelse') : ''}</li>`).join('')}
      </ul></section>`;
  },
  show() {
    const session = this.session, card = session.cards[session.index];
    const finished = session.bulkDone || session.saved.size === session.cards.length;
    const outcome = session.saved.get(session.index);
    const labels = {created: 'Oprettet', updated: 'Opdateret', unchanged: 'Uændret'};
    const address = row => esc([row.road, row.number, row.floor, row.door, row.postcode, row.date, row.note].filter(Boolean).join(' · '));
    const warnings = this.fields.filter(([name]) => session.unmatched[name]).map(([name, label]) =>
      `<li>${ui(label)} · ${session.unmatched[name]}</li>`).join('');
    const sources = this.fields.filter(([name]) => session.sources?.[name]).map(([name, label]) =>
      `<li>${ui(label)} · ${esc(session.sources[name])}</li>`).join('');
    openDialog(`<h2>${ui('Gennemgå importen kort for kort')}</h2>
      <p>${ui('Godkendte kort')} · ${session.saved.size} / ${session.cards.length}</p>
      ${session.skipped?.length ? `<p class="hint">${ui('Kort sprunget over: {count}', {count: session.skipped.length})}</p>` : ''}
      ${session.main_boundary?`<section class="panel"><h3>${ui('Samlet distriktsgrænse')}</h3>${this.outline(session.main_boundary.points,[])}<label><input id="thSaveMainBoundary" type="checkbox" ${session.boundarySaved?'checked disabled':(session.saveBoundary??!session.main_boundary.existing)?'checked':''}> ${ui(session.main_boundary.existing?'Erstat eksisterende samlet distriktsgrænse':'Gem samlet distriktsgrænse sammen med importen')}</label></section>`:''}
      ${sources ? `<details><summary>${ui('Genkendte eksportfiler')}</summary><ul>${sources}</ul></details>` : ''}
      ${warnings ? `<details><summary>${ui('Rækker og KML-grænser, som LTM ikke kunne knytte til et kort')}</summary>
        <p>${ui('Se den konkrete række nedenfor. Når du godkender importen, kan du vælge kortet under Opfølgninger.')}</p><ul>${warnings}</ul>
        ${session.unmatched_details?.length ? `<ol>${session.unmatched_details.map(row => `<li>${this.diagnostic(row)}</li>`).join('')}</ol>` : ''}
        ${Object.values(session.unmatched).reduce((sum, count) => sum + count, 0) > 100 ? `<p>${ui('Forhåndsvisningen viser de første 100. Alle rækker gemmes under Opfølgninger.')}</p>` : ''}</details>` : ''}
      <label for="thReviewCard">${ui('Distriktskort')}</label>
      <select id="thReviewCard">${session.cards.map((item, i) => {
        const saved = session.saved.get(i);
        const status = saved ? labels[saved.status] || 'Godkendt' : session.skipped?.some(row => row.index === i) ? 'Sprunget over' : '';
        return `<option value="${i}"${i === session.index ? ' selected' : ''}>${esc(saved?.number || item.number)} ${esc(item.name)}${status ? ' · ' + esc(I18n.text(status)) : ''}</option>`;
      }).join('')}</select>
      <h3>${esc(outcome?.number || card.number)} ${esc(card.name)}</h3>
      ${outcome ? `<p role="status">${ui(labels[outcome.status] || 'Godkendt')}${outcome.number !== card.number ? ' · ' + ui('Kortnummer i importfilen: {number}', {number: card.number || '—'}) : ''}</p>` : ''}
      ${this.outline(card.polygon, card.locations)}
      ${card.note ? `<details><summary>${ui('Importeret kortnotat')}</summary><p style="white-space:pre-wrap;overflow-wrap:anywhere">${esc(card.note)}</p></details>` : ''}
      ${this.list('Lokationer', card.locations, address)}
      ${this.list('IB', card.ib, address)}
      ${this.list('Tildelinger', card.assignments, row => esc([row.publisher, row.assigned, row.returned].filter(Boolean).join(' · ')) +
        (row.completed ? ' · ' + ui('Gennemgået') : ''))}
      ${card.loan_review.some(row => row.status === 'outside') ? `<p class="hint">${ui('Tildelinger uden for LTM’s historikperiode springes over.')}</p>` : ''}
      ${card.diagnostics?.length ? `<details open><summary>${ui('Rækker med fejl på dette kort')}</summary><ol>${card.diagnostics.map(row => `<li>${this.diagnostic(row)}</li>`).join('')}</ol></details>` : ''}
      ${card.errors.some(error => !card.diagnostics?.some(row => row.message === error)) ? `<ul>${card.errors.filter(error => !card.diagnostics?.some(row => row.message === error)).map(error => `<li>${esc(I18n.text(error))}</li>`).join('')}</ul>` : ''}
      <p id="formError" role="alert"></p>
      <div class="actions"><button type="button" data-th-import="previous" ${session.index === 0 ? 'disabled' : ''}>${ui('Forrige')}</button>
        <button type="button" data-th-import="next" ${session.index === session.cards.length - 1 ? 'disabled' : ''}>${ui('Næste')}</button>
        <button type="button" class="primary" data-th-import="save" ${session.saved.has(session.index) ? 'disabled' : ''}>${ui('Godkend og gem dette kort')}</button>
        <button type="button" class="primary" data-th-import="save-all" ${finished ? 'disabled' : ''}>${ui('Godkend alle kort')}</button>
        ${(this.guideStep !== null || !Onboarding.completed()) && ProfilesUI.has('settings.manage') ? `<button type="button" data-th-import="continue">${ui('Fortsæt opsætningsguiden')}</button>` : ''}
        ${this.boundaryButton()}
        <button type="button" data-action="close">${ui('Luk')}</button></div>`);
  },
  async save(button) {
    const session = this.session, index = session.index;
    session.saveBoundary=!!el('thSaveMainBoundary')?.checked;
    if (button.disabled || session.saved.has(index)) return;
    const generation = openDialog.generation;
    button.disabled = true;
    try {
      const result = await mutate('setup.territory-helper.apply', {token: session.token, index, save_main_boundary:session.saveBoundary}, {close: false});
      if(session.saveBoundary)session.boundarySaved=true;
      session.saved.set(index, result);
      if (this.session !== session || openDialog.generation !== generation || !el('dialog').open) return;
      if (index < session.cards.length - 1) session.index++;
      this.show();
    } catch {
      if (button.isConnected) button.disabled = false;
    }
  },
  async saveAll(button) {
    if (button.disabled) return;
    const session = this.session, generation = openDialog.generation;
    session.saveBoundary=!!el('thSaveMainBoundary')?.checked;
    el('dialog').querySelectorAll('[data-th-import],#thReviewCard').forEach(control => { control.disabled = true; });
    try {
      const result = await mutate('setup.territory-helper.apply', {token: session.token, all: true, save_main_boundary:session.saveBoundary}, {close: false});
      if(session.saveBoundary)session.boundarySaved=true;
      for (const row of result.saved) {
        const prior = session.saved.get(row.index);
        session.saved.set(row.index, row.status === 'unchanged' && prior ? {...row, status: prior.status} : row);
      }
      session.skipped = result.skipped.filter(row => !session.saved.has(row.index));
      session.bulkDone = true;
      if (this.session === session && openDialog.generation === generation && el('dialog').open) this.show();
    } catch {
      if (this.session === session && openDialog.generation === generation && el('dialog').open) {
        const error = el('formError')?.textContent;
        this.show();
        if (error) el('formError').textContent = error;
      }
    }
  },
  continueGuide() {
    if (!Onboarding.answers || !this.session.saved.size) {
      Onboarding.open(this.guideStep ?? 0);
      return;
    }
    Onboarding.answers.mode = 'map';
    Onboarding.answers.cards = 'manual';
    Onboarding.remember();
    Onboarding.open(Math.max(1, this.guideStep ?? 1));
  },
  reviewButton(id) {
    return this.allowed() && ProfilesUI.canAction('setup.territory-helper.review')
      ? `<button type="button" data-th-import="review" data-id="${esc(id)}">${ui('Ret importerede rækker')}</button>` : '';
  },
  async openReview(button) {
    const id = button.dataset.id, origin = page, generation = openDialog.generation;
    button.disabled = true;
    try {
      const response = await api('/api/mutate', {action: 'setup.territory-helper.review', data: {id}});
      const {result} = await response.json();
      if (page !== origin || generation !== openDialog.generation || !button.isConnected) return;
      this.review = {...result, id};
      this.showReview();
    } catch (error) {
      toast(error);
    } finally {
      button.disabled = false;
    }
  },
  showReview(entry) {
    const review = this.review;
    const labels = {road: 'Vejnavn', house: 'Husnummer', address: 'Adresse', post: 'Postnummer',
      floor: 'Etage', door: 'Dør', lat: 'Breddegrad', lng: 'Længdegrad', notes: 'Notat',
      date: 'Dato', publisher: 'Forkynder', assigned: 'Udleveringsdato', returned: 'Afleveringsdato',
      complete_date: 'Gennemgangsdato', completed: 'Gennemgået', number: 'Kortnummer',
      name: 'Kortnavn', boundary: 'Distriktsgrænse (GeoJSON)'};
    const inputs = entry ? Object.entries(entry.fields).map(([key, value]) => {
      const input = key==='completed'
        ? `<select name="${key}"><option value="">${ui('Nej')}</option><option value="1" ${value ? 'selected' : ''}>${ui('Ja')}</option></select>`
        : ['boundary', 'notes'].includes(key)
          ? `<textarea name="${key}" rows="4">${esc(value)}</textarea>`
          : `<input name="${key}" value="${esc(value)}">`;
      return `<label>${ui(labels[key])}${input}</label>`;
    }).join('') : '';
    const cards = !review.card_id && entry
      ? `<label>${ui('Distriktskort')}<select name="card_id" required><option value="">${ui('Vælg et kort')}</option>${state.cards.filter(card => !card.archived).map(card =>
        `<option value="${esc(card.id)}">${esc(card.number)} ${esc(card.name)}</option>`).join('')}</select></label>` : '';
    openDialog(`<h2>${ui('Ret importerede rækker')}</h2>${entry
      ? `<div class="notice">${this.diagnostic(entry)}</div>${this.overlappingLoans(entry)}<form id="thRepairForm" data-issue="${esc(entry.id)}">${cards}${inputs}
        <p id="formError" role="alert"></p><div class="actions"><button class="primary">${ui('Gem rettelse')}</button>
        <button type="button" data-th-import="review-list">${ui('Tilbage')}</button></div></form>`
      : review.issues.length ? `<ul>${review.issues.map(row => `<li>${this.diagnostic(row)}
        <button type="button" data-th-import="review-edit" data-id="${esc(row.id)}">${ui('Redigér')}</button></li>`).join('')}</ul>`
        : `<p>${ui('Ingen ugyldige importrækker tilbage.')}</p>`}
      <button type="button" data-action="close">${ui('Luk')}</button>`);
  },
  async repair(form) {
    const review = this.review, generation = openDialog.generation, button = form.querySelector('.primary');
    if (button.disabled) return;
    const {card_id, ...fields} = Object.fromEntries(new FormData(form));
    button.disabled = true;
    try {
      const result = await mutate('setup.territory-helper.repair', {id: review.id, issue_id: form.dataset.issue, card_id, fields}, {close: false});
      review.issues = result.issues;
      if (generation === openDialog.generation && form.isConnected && el('dialog').open) this.showReview();
    } catch {
      // mutate displays the validation error in the open form.
    } finally {
      button.disabled = false;
    }
  },
  boundaryButton() {
    return this.allowed() && ProfilesUI.canAction('geo.main.suggest.preview')
      && state.cards.some(card => !card.archived && card.geo_polygon?.length >= 3)
      ? `<button type="button" data-th-import="boundary">${ui('Foreslå ydergrænse ud fra distriktskort')}</button>` : '';
  },
  async openBoundary(button) {
    const generation = openDialog.generation;
    button.disabled = true;
    try {
      if (!GeoUI.loaded) await GeoUI.load();
      if (generation !== openDialog.generation || !button.isConnected || !el('dialog').open || !GeoUI.canLeave()) return;
      closeDialog();
      MainBoundaryUI.open();
      await MainBoundaryUI.suggest();
    } catch (error) {
      toast(error);
    } finally {
      if (button.isConnected) button.disabled = false;
    }
  },
  noteButton(card) {
    return this.allowed() && card.temporary && !card.imported_addresses?.length
      ? `<button type="button" data-th-import="note-roads" data-card="${esc(card.id)}">${ui('Find vejlinjer i notatet')}</button>`
      : '';
  },
  async showNoteRoads(button) {
    const generation = openDialog.generation;
    button.disabled = true;
    try {
      const response = await api('/api/mutate', {action: 'setup.territory-helper.preview', data: {note_card_id: button.dataset.card}});
      const {result} = await response.json();
      if (generation !== openDialog.generation || !button.isConnected) return;
      const content = result.roads.length
        ? '<ul>' + result.roads.map(row => `<li>${esc([row.road+' '+row.numbers,row.postcode,row.city,row.country].filter(Boolean).join(' · '))}</li>`).join('') + '</ul>'
        : `<p>${ui('Ingen entydige vejlinjer fundet. Hent adresser for området, og kontrollér vejnavne og husnumre i notatet.')}</p>`;
      openDialog(`<h2>${ui('Vejlinjer fra notatet')}</h2>
        ${content}<p class="hint">${ui('Kontrollér forslagene, og tilføj de rigtige vejlinjer på kortet.')}</p>
        <div class="actions"><button type="button" data-action="detail" data-id="${esc(button.dataset.card)}">${ui('Åbn kort')}</button>
        <button type="button" data-action="close">${ui('Luk')}</button></div>`);
    } catch (error) {
      if (button.isConnected) toast(error);
    } finally {
      if (button.isConnected) button.disabled = false;
    }
  }
};

document.addEventListener('submit', event => {
  if (event.target.id === 'thRepairForm') {
    event.preventDefault();
    TerritoryHelperUI.repair(event.target);
    return;
  }
  if (event.target.id !== 'thFilesForm') return;
  event.preventDefault();
  TerritoryHelperUI.preview(event.target);
});
document.addEventListener('change', event => {
  if (event.target.id === 'thFiles') {
    TerritoryHelperUI.addFiles(event.target.files);
    event.target.value = '';
    return;
  }
  if (event.target.id !== 'thReviewCard') return;
  TerritoryHelperUI.session.index = Number(event.target.value);
  TerritoryHelperUI.show();
});
document.addEventListener('dragover', event => {
  if (event.target.closest?.('#thDropZone')) event.preventDefault();
});
document.addEventListener('drop', event => {
  if (!event.target.closest?.('#thDropZone')) return;
  event.preventDefault();
  if (event.dataTransfer?.files.length) TerritoryHelperUI.addFiles(event.dataTransfer.files);
});
document.addEventListener('click', event => {
  const button = event.target.closest('[data-th-import]');
  if (!button || button.disabled) return;
  const action = button.dataset.thImport;
  if (action === 'open') return TerritoryHelperUI.open(button.dataset.guide === 'yes');
  if (action === 'remove') {
    TerritoryHelperUI.uploads.splice(Number(button.dataset.index), 1);
    return TerritoryHelperUI.showFiles();
  }
  if (action === 'save') return TerritoryHelperUI.save(button);
  if (action === 'save-all') return TerritoryHelperUI.saveAll(button);
  if (action === 'continue') return TerritoryHelperUI.continueGuide();
  if (action === 'review') return TerritoryHelperUI.openReview(button);
  if (action === 'review-list') return TerritoryHelperUI.showReview();
  if (action === 'review-edit') return TerritoryHelperUI.showReview(TerritoryHelperUI.review.issues.find(row => row.id === button.dataset.id));
  if (action === 'boundary') return TerritoryHelperUI.openBoundary(button);
  if (action === 'note-roads') return TerritoryHelperUI.showNoteRoads(button);
  TerritoryHelperUI.session.index += action === 'next' ? 1 : -1;
  TerritoryHelperUI.show();
});
