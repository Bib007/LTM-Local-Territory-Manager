"""Local, read-only migration archive. CSV headers match TH import samples."""
import csv
import io
import json
import math
import zipfile
from datetime import date
from xml.etree.ElementTree import Element, SubElement, tostring

PUBLISHERS = ('First name', 'Last name', 'Email', 'Phone')
ASSIGNMENTS = ('Territory type', 'Territory number', 'Territory label', 'Territory notes',
               'Name', 'Email', 'Phone', 'Assigned', 'Returned', 'Notes')
LOCATIONS = ('Territory type', 'Territory number', 'Location type', 'Status', 'Latitude',
             'Longitude', 'Address', 'Number', 'Street', 'Unit', 'Floor', 'City',
             'County', 'Postal code', 'State', 'Country code')
TYPES = {'By': 'City', 'Land': 'Rural', 'Ukendt': 'Unknown'}
LOCATION_TYPES = {'Hus': 'House', 'Lejlighed': 'Apartment', 'Erhverv': 'Business'}
# Territory Helper import dialogs cap records per file. For assignments,
# conservatively cap rows, not only distinct territories, to protect history.
IMPORT_LIMITS = {'Distrikter.kml': 500, 'Forkyndere.csv': 200,
                 'Tildelinger.csv': 500, 'Lokationer.csv': 1000}

def key(value):
    return str(value or '').strip().casefold()

def unit_key(a):
    return tuple(key(a.get(k)) for k in ('road', 'number', 'floor', 'door', 'postcode'))

def coordinate(a):
    try:
        lng, lat = float(a['lng']), float(a['lat'])
        return math.isfinite(lng) and math.isfinite(lat) and -180 <= lng <= 180 and -90 <= lat <= 90
    except (KeyError, ValueError, TypeError, OverflowError):
        return False

def csv_bytes(headers, rows, issues, name):
    def cell(value):
        # Spreadsheet formula injection protection; original value is retained
        # in the private review report, not silently converted.
        value = '' if value is None else str(value)
        if value.lstrip().startswith(('=', '+', '-', '@')) and not _numeric(value):
            issues.append({'reason': 'Spreadsheet formula-like text escaped', 'file': name, 'value': value})
            return "'" + value
        return value
    out = io.StringIO(newline='')
    writer = csv.writer(out)
    writer.writerow(headers)
    writer.writerows([cell(v) for v in row] for row in rows)
    return out.getvalue().encode('utf-8-sig')

def _numeric(value):
    try:
        return math.isfinite(float(value))
    except (TypeError, ValueError, OverflowError):
        return False

def us_date(value):
    if not value:
        return ''
    d = date.fromisoformat(value)
    return f'{d.month}/{d.day}/{d.year}'

def kml(cards, title, target_type=None):
    root = Element('kml', {'xmlns': 'http://www.opengis.net/kml/2.2'})
    doc = SubElement(root, 'Document')
    SubElement(doc, 'name').text = title
    folders = {}
    for card in cards:
        polygon = card.get('geo_polygon') or []
        if len(polygon) < 3:
            continue
        kind = target_type if target_type is not None else TYPES.get(card.get('kind'), 'Unknown')
        if kind not in folders:
            folders[kind] = SubElement(doc, 'Folder')
            SubElement(folders[kind], 'name').text = kind
        mark = SubElement(folders[kind], 'Placemark')
        SubElement(mark, 'name').text = card['number']
        SubElement(mark, 'description').text = card.get('name', '')
        ext = SubElement(mark, 'ExtendedData')
        # Use the destination type consistently; include both the conventional
        # column names and canonical property names used by TH export readers.
        for name, value in (('Territory number', card['number']), ('Territory type', kind),
                            ('Territory label', card.get('name', '')),
                            ('TerritoryNumber', card['number']), ('Number', card['number']),
                            ('TerritoryType', kind), ('Label', card.get('name', ''))):
            SubElement(SubElement(ext, 'Data', {'name': name}), 'value').text = value
        ring = SubElement(SubElement(SubElement(mark, 'Polygon'), 'outerBoundaryIs'), 'LinearRing')
        points = polygon if polygon[0] == polygon[-1] else [*polygon, polygon[0]]
        SubElement(ring, 'coordinates').text = ' '.join(f'{lng},{lat},0' for lng, lat in points)
    return tostring(root, encoding='utf-8', xml_declaration=True)

def split_import(name, rows):
    """Stable, non-overlapping chunks; keep the old name for a single file."""
    limit = IMPORT_LIMITS[name]
    total = max(1, (len(rows) + limit - 1) // limit)
    stem, extension = name.rsplit('.', 1)
    width = max(3, len(str(total)))
    for index in range(total):
        filename = name if total == 1 else f'{stem}-{index+1:0{width}d}-af-{total:0{width}d}.{extension}'
        yield filename, rows[index*limit:(index+1)*limit]


DEFAULT_TARGET_TYPE = '(Imported)'


def build_files(snapshot, target_type=DEFAULT_TARGET_TYPE, include_boundaries=True, *, phase=None, destination=None):
    from overture_licenses import check_output
    check_output(snapshot['cards'],snapshot['geo'])
    if not isinstance(target_type,str) or not target_type.strip() or len(target_type.strip())>100 or any(ord(c)<32 for c in target_type) or target_type.strip().startswith(('=', '+', '-', '@')):
        raise ValueError('Angiv den præcise distriktstype i Territory Helper (1–100 tegn).')
    target_type=target_type.strip()
    if type(include_boundaries) is not bool:raise ValueError('Ugyldigt valg af kortgrænser.')
    cards = sorted(snapshot['cards'], key=lambda c: (c['number'].casefold(), c['id']))
    # A single destination type must never collapse two distinct cards.
    normalized_numbers=[key(c['number']) for c in cards]
    if len(set(normalized_numbers)) != len(normalized_numbers):
        raise ValueError('Flere kort har samme nummer. De kan ikke eksporteres sikkert til én distriktstype.')
    if phase not in (None,'boundaries','matched'):raise ValueError('Vælg et eksporttrin.')
    if phase=='boundaries':
        # Step 1 contains geometry only: no personal records or review sidecars.
        polygons=[c for c in cards if len(c.get('geo_polygon') or [])>=3]
        return {filename:kml(part,'LTM territories',target_type)
                for filename,part in split_import('Distrikter.kml',polygons)}
    mapping=None
    if phase=='matched':
        from territory_helper_match import match_destination
        mapping=match_destination(cards,destination,target_type)
        include_boundaries=False
    people = {p['id']: p for p in snapshot['publishers']}
    by_card = {c['id']: c for c in cards}
    geo = {a['id']: a for a in snapshot['geo'] if a.get('entity') == 'address'}
    issues = []
    def review(reason, **fields):
        issues.append({'reason': reason, **fields})
    def card_ref(c):
        return mapping[c['id']] if mapping is not None else (target_type, c['number'])
    publisher_rows, assignment_rows, location_rows = [], [], []
    for p in sorted(people.values(), key=lambda p: p['name'].casefold()):
        first, sep, last = p['name'].rpartition(' ')
        if not sep:
            first, last = p['name'], ''
        publisher_rows.append((first, last, p.get('email', ''), p.get('phone', '')))
        if not last or first.count(' '):
            review('Publisher surname not stored separately; check name split', name=p['name'])
        if p.get('group') or p.get('group_role') or p.get('pioneer'):
            review('Service group/function not supported by publisher template',
                   name=p['name'], group=p.get('group'), group_role=p.get('group_role'), pioneer=p.get('pioneer'))
    for c in cards:
        if len(c.get('geo_polygon') or []) < 3:
            review('Territory has no polygon; create it before importing assignments/locations',
                   number=c['number'], label=c.get('name',''), type=card_ref(c)[0])
        if c.get('archived'):
            review('Archived status must be set manually after import', number=c['number'])
        if c.get('import_note'):
            review('Territory note retained for manual import if no assignment carries it',
                   number=c['number'], note=c['import_note'])
        members = {}
        # Prefer selected DAR data; unresolved/import-only locations remain exportable.
        for a in c.get('geo_addresses', []) or [geo[i] for i in c.get('address_ids', []) if i in geo]:
            if not a.get('retired'):
                members[unit_key(a)] = a
            else:
                review('Retired address', number=c['number'], address=a)
        pending = {r['id'] for r in c.get('coordinate_review', [])}
        imported = c.get('imported_addresses', [])
        for a in imported:
            if not c.get('geo_addresses') and not c.get('address_ids') or a.get('id') in pending:
                members.setdefault(unit_key(a), a)
            elif unit_key(a) not in members:
                review('Original imported location differs from current DAR membership; check before import', number=c['number'], address=a)
        if not members or not c.get('geo_addresses') and not imported and not c.get('address_ids'):
            for row in c.get('addresses', []):
                review('Manual street line; no exact geocoded location', number=c['number'], address=row)
        ib = [r for r in snapshot['ib'] if r.get('card_id') == c['id']]
        dnc = set()
        for row in ib:
            number = key(row.get('number'))
            if row.get('address_id'):
                # Linked DNC records identify exactly one address. Never fall
                # back to a different unit when a linked address is absent.
                candidates = [k for k,a in members.items() if row['address_id'] == a.get('id')]
            else:
                candidates = []
                for k,a in members.items():
                    if key(a.get('road')) != key(row.get('road')) or (row.get('postcode') and key(a.get('postcode')) != key(row['postcode'])):
                        continue
                    unit = ' '.join(str(a.get(x) or '').strip() for x in ('floor','door')).strip()
                    full = key(str(a.get('number','')) + (', '+unit if unit else ''))
                    if number == full:
                        candidates.append(k)
            if len(candidates) == 1:
                dnc.add(candidates[0])
            else:
                review('IB could not be matched to exactly one location; retain manually',
                       number=c['number'], ib=row)
            if row.get('date') or row.get('date_text') or row.get('import_note'):
                review('IB date/note not supported in location template', number=c['number'], ib=row)
        for k,a in members.items():
            if not coordinate(a) or not a.get('road') or not a.get('number'):
                review('Location lacks required coordinates/street/number', number=c['number'],
                       status='Do not call' if k in dnc else 'Unknown', address=a)
                continue
            formatted = a.get('label') or ' '.join(str(a.get(x) or '') for x in ('road','number','floor','door','postcode','city')).strip()
            loc_type = LOCATION_TYPES.get(a.get('type'), 'Apartment' if a.get('floor') or a.get('door') else 'House')
            if a.get('type') and a['type'] not in LOCATION_TYPES:
                review('Check translated location type', number=c['number'], address=a)
            country = a.get('country_code') or ('DK' if 7 <= float(a['lng']) <= 16 and 54 <= float(a['lat']) <= 58.5 else '')
            location_rows.append((*card_ref(c),loc_type,'Do not call' if k in dnc else 'Unknown',
                                  a['lat'],a['lng'],formatted,a['number'],a['road'],a.get('door',''),
                                  a.get('floor',''),a.get('city',''),a.get('county',''),a.get('postcode',''),
                                  a.get('state',''),country))
    for loan in sorted(snapshot['loans'], key=lambda l:(l.get('assigned',''),l['id'])):
        c, p = by_card.get(loan.get('card_id')), people.get(loan.get('publisher_id'))
        if not c or not p:
            review('Assignment references missing territory or publisher', assignment=loan)
            continue
        try:
            assigned, returned = us_date(loan['assigned']), us_date(loan.get('returned'))
        except (KeyError, ValueError, TypeError):
            review('Assignment date invalid', number=c['number'], assignment=loan)
            continue
        assignment_rows.append((*card_ref(c),c.get('name',''),c.get('import_note',''),p['name'],
                                p.get('email',''),p.get('phone',''),assigned,returned,loan.get('note','')))
    for event in snapshot['completions']:
        review('Completion/visit count has no dedicated import column', completion=event,
               number=by_card.get(event.get('card_id'),{}).get('number',''))
    files = {}
    import_parts = []
    polygons = [c for c in cards if len(c.get('geo_polygon') or []) >= 3]
    if include_boundaries:
        for filename, part in split_import('Distrikter.kml', polygons):
            files[filename] = kml(part, 'LTM territories', target_type)
            import_parts.append((filename, len(part)))
    for name, headers, rows in [('Forkyndere.csv',PUBLISHERS,publisher_rows),
                                ('Tildelinger.csv',ASSIGNMENTS,assignment_rows),
                                ('Lokationer.csv',LOCATIONS,location_rows)]:
        if phase=='boundaries' and name!='Forkyndere.csv':continue
        for filename, part in split_import(name, rows):
            files[filename] = csv_bytes(headers, part, issues, filename)
            import_parts.append((filename, len(part)))
    # A readable manifest gives the exact import order and counts.
    # The header is not counted as a data record.
    import_order = '\n'.join(f'{index}. {filename} ({count} rows / poster)'
                             for index, (filename, count) in enumerate(import_parts, 1))
    if include_boundaries and snapshot.get('boundary'):
        files['Samlet-distriktsgraense.kml'] = kml([{'number':'Samlet distriktsgrænse',
                                                    'geo_polygon':snapshot['boundary']['points']}],
                                                 'Overall boundary')
    files['Distriktsmatch.json'] = json.dumps([{'number':c['number'], 'label':c.get('name',''), 'original_type':c.get('kind',''), 'territory_helper_type':card_ref(c)[0], 'territory_helper_number':card_ref(c)[1]} for c in cards],ensure_ascii=False,indent=2).encode('utf-8')
    files['Eksportkontrol.json'] = json.dumps(issues, ensure_ascii=False, indent=2).encode('utf-8')
    files['Eksportkontrol.txt'] = (
        f"Territories: {len(cards)} (with polygon: {sum(len(c.get('geo_polygon') or [])>=3 for c in cards)})\n"
        f"Destination territory type / Distriktstype: {target_type}\n"
        f"Include boundaries / Med kortgrænser: {'yes' if include_boundaries else 'no'}\n"
        "See Distriktsmatch.json for the expected type and number of every territory.\n"
        f"Publishers: {len(publisher_rows)}\nAssignments: {len(assignment_rows)}\n"
        f"Locations: {len(location_rows)}\nManual review entries: {len(issues)}\n"
        "Read Eksportkontrol.json before import. It contains the specific records requiring manual review.\n"
        "\nImport files / Importfiler:\n" + import_order + "\n"
    ).encode('utf-8')
    files['Importvejledning.txt'] = (
        "LTM -> Territory Helper (CSV and KML)\n\n"
        "1. Unzip privately. The archive contains personal data. Do not share publicly.\n"
        "Files are automatically split at Territory Helper's limits: 500 territory polygons, "
        "200 publishers, 500 assignment rows and 1000 locations per file. "
        "Import every numbered part once, in the order below. Do not combine the parts. "
        "Skip files with zero records. CSV headers are repeated in every part.\n\n"
        f"2. Expected destination territory type: {target_type}. "
        "If KML files are included, import them only once. Territory Helper can create an '(Imported)' type "
        "or rename territories. Verify the actual type and number against Distriktsmatch.json before proceeding. "
        "If the type differs, regenerate the data-only export with the actual type; if numbers differ, correct them first. "
        "If there are no KML files, use the already existing territories; do not re-import boundaries. "
        "Create missing territories manually before importing related data.\n"
        "3. Import all Forkyndere CSV files using the CSV publisher importer. Check the first/last name split.\n"
        "4. Import all Tildelinger CSV files in numbered order using CSV assignments. Dates follow the supplied M/D/YYYY template. "
        "An empty Returned means active assignment. Verify completed history separately.\n"
        "5. Import all Lokationer CSV files using CSV locations. IB is represented as Do not call when uniquely matched. "
        "Verify all IB and location counts before using the destination system. "
        "If the review says 'No change', do not assume the existing location belongs to the expected territory. "
        "Check its actual territory and IB status; correct mismatches manually before using the destination system.\n"
        "6. Samlet-distriktsgraense.kml is separate reference geometry; do not import it as an ordinary territory. "
        "Use the destination's map drawing tools if applicable.\n"
        "7. Review Eksportkontrol.txt and Eksportkontrol.json for unresolved locations, manual street lines, "
        "archived status, IB dates/notes, completions and other unsupported fields. "
        "No API keys, account credentials or local application settings are exported. "
        "This migration is not a full backup. Keep your original LTM backup until everything is verified.\n\n"
        f"Dansk: Alle tildelinger og lokationer refererer til distriktstypen {target_type}. "
        "Kontrollér kortenes faktiske type og nummer mod Distriktsmatch.json. "
        "Hvis kortene allerede findes, skal du ikke importere grænserne igen. "
        "Hvis typen er en anden, dan en ny eksport med den faktiske type og uden kortgrænser. "
        "Importér derefter forkyndere, tildelinger og lokationer. "
        "Ved Ingen ændring: kontrollér korttilknytningen og IB i Territory Helper, før du fortsætter. "
        "Gennemgå eksportkontrollen og IB før brug. Den samlede grænse er en separat referencefil. "
        "Behold din oprindelige LTM-backup. Ingen data sendes automatisk til Territory Helper.\n"
        "Filerne er automatisk opdelt: 500 distrikter, 200 forkyndere, 500 tildelingsrækker og 1000 lokationer pr. fil. "
        "Importér alle nummererede delfiler én gang i rækkefølgen nedenfor. "
        "Spring filer med 0 poster over; sæt ikke delfilerne sammen igen.\n\n"
        "Import order / Importrækkefølge:\n" + import_order + "\n"
    ).encode('utf-8')
    if phase=='boundaries':
        files['Importvejledning.txt']=("TRIN 1 / STEP 1\nImportér kun kortgrænserne og eventuelt forkynderne. "
            "Territory Helper kan omnummerere kort ved import. Eksportér derefter de importerede distrikter som KML eller GeoJSON fra Territory Helper. "
            "I LTM: vælg trin 2 og upload denne kontrolfil. LTM matcher grænser og bruger de faktiske kortnumre. "
            "Ingen lokationer, IB eller tildelinger følger med i trin 1.\n\n"
            "Import boundaries and optionally publishers only. Export the resulting territories from Territory Helper, then use step 2 in LTM. "
            "No dependent location or assignment files are included until the destination geometry is matched.\n\n"+import_order).encode('utf-8')
    elif phase=='matched':
        files['Importvejledning.txt']=("TRIN 2 / STEP 2\nKortnumrene er matchet efter de faktiske grænser fra Territory Helper. "
            "Kontrollér Distriktsmatch.json, før du importerer. Importér IKKE grænser igen. "
            "Hvis forkynderne allerede er importeret, spring deres fil over. Kontrollér de enkelte kort, historik og IB. "
            "Matched using the actual destination boundary geometry. Review Distriktsmatch.json; do not import boundaries again. "
            "Skip publisher files if already imported. Review territories, history and DNC status.\n\n"+import_order).encode('utf-8')
    return files

def write_export(store, out, target_type=DEFAULT_TARGET_TYPE, include_boundaries=True, *, phase=None,destination=None):
    # Capture one coherent committed snapshot, then generate the archive without
    # holding the store lock. No network calls or data changes.
    with store.lock:
        snapshot = {name: store.all(name) for name in
                    ('cards','publishers','loans','ib','geo','completions')}
        snapshot['boundary'] = store.main_boundary()
    with zipfile.ZipFile(out,'w',compression=zipfile.ZIP_DEFLATED) as archive:
        for name, content in build_files(snapshot,target_type,include_boundaries,phase=phase,destination=destination).items():
            archive.writestr(name,content)
