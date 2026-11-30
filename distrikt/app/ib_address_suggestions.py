"""Review and apply precise, local DAR suggestions for one card's IB entries."""
import re
import unicodedata
from collections import Counter, defaultdict

from admin_store import signature
from card_import import norm
from ui_errors import UIError


DAR_SOURCES = {'DAR / Adressevælger', 'DAR / Datafordeleren'}


def card_addresses(store, card):
    return card.get('geo_addresses') or card.get('imported_addresses') or [
        store.get('geo', ident) for ident in card.get('address_ids', [])
    ]


def ib_print_blocked(store, card, item, card_blocked=None):
    """Keep unresolved or attributed IB address text out of clean physical print."""
    from front_labels import print_blocked
    from overture_licenses import address_permissions
    if item.get('ib_source_restricted') or (print_blocked(store, card) if card_blocked is None else card_blocked):
        return True
    ident = item.get('address_id') or ''
    if not ident.startswith('overture:'):
        return False
    address = next((a for a in card_addresses(store, card) if a and a.get('id') == ident), None)
    return address_permissions(address or store.get('geo', ident) or {}).get('clean_print') is not True


def independent_ib_print(store, card, old, item, data):
    from front_labels import _custom
    restricted = ib_print_blocked(store, card, item) or bool(old and ib_print_blocked(store, card, old))
    if restricted:
        item['ib_source_restricted'] = True
    changed = bool(old and any(old.get(k) != item.get(k) for k in ('road', 'number', 'address_id', 'postcode')))
    if 'manual_print_road' not in data and 'manual_print_number' not in data:
        if changed: item.pop('manual_ib_print', None)
        return
    road = _custom(data.get('manual_print_road') or None, 120)
    number = _custom(data.get('manual_print_number') or None, 80)
    if bool(road) != bool(number):
        raise ValueError('Udfyld både vejnavn og husnummer til fysisk IB-print.')
    manual = {'road': road, 'number': number} if road else None
    previous = (old or {}).get('manual_ib_print')
    if manual == previous and not changed:
        return
    if data.get('manual_print_expected') != store.print_token(card, 'back'):
        raise ValueError('Printgrundlaget er ændret. Åbn print igen.')
    if manual:
        if not restricted or data.get('manual_print_independent') != 'yes':
            raise ValueError('Bekræft uafhængig kilde til fysisk IB-print.')
        item['manual_ib_print'] = manual
    else:
        item.pop('manual_ib_print', None)


def international_address(address):
    country = address.get('country_code')
    return address.get('source') == 'Overture Maps' or bool(country and country != 'DK')


def international_ib(store, addresses):
    from address_provider import selected
    known = [address for address in addresses if address]
    return any(map(international_address, known)) if known else selected(store) == 'overture'


def ib_postcode(value, international):
    postcode = str(value or '').strip()
    if international:
        if len(postcode) > 40 or any(not ch.isprintable() for ch in postcode):
            raise ValueError('Postnummer må højst være 40 synlige tegn.')
    elif postcode and not re.fullmatch(r'\d{4}', postcode):
        raise ValueError('Postnummer skal være fire cifre eller stå tomt.')
    return postcode


def postal_key(value):
    return ''.join(value.split()).casefold()


def address_fields(address):
    unit = ' '.join(str(address[key]) for key in ('floor', 'door') if address.get(key))
    return {'road': address['road'], 'number': address['number'] + (', ' + unit if unit else ''),
            'postcode': str(address.get('postcode') or '')}


def road_key(value):
    """Ignore presentation differences, not house or flat identifiers."""
    value = unicodedata.normalize('NFC', str(value or '')).lower()
    return ''.join(ch for ch in value if not ch.isspace() and ch not in ".,'-’").replace('aa', 'å')


def road_score(first, second):
    """Normalized Damerau-Levenshtein similarity (not a probability)."""
    a, b = road_key(first), road_key(second)
    if not a or not b:
        return 0
    if a == b:
        return 100
    size = max(len(a), len(b))
    if min(len(a), len(b)) < 5 or abs(len(a)-len(b))*5 > size:
        return 0
    previous = list(range(len(b)+1))
    older = None
    for i, x in enumerate(a, 1):
        row = [i]
        for j, y in enumerate(b, 1):
            value = min(row[-1]+1, previous[j]+1, previous[j-1]+(x != y))
            if i > 1 and j > 1 and x == b[j-2] and a[i-2] == y:
                value = min(value, older[j-2]+1)
            row.append(value)
        older, previous = previous, row
    return round((size-previous[-1])*100/size, 2)


def address_match(address):
    number = address['number'].casefold().strip()
    house = re.match(r'^(\d+)(\s*[a-zæøå])?(?=[\s,.]|$)', number)
    unit = re.sub(r'[\s.,]+', ' ', number[house.end():]).strip() if house else ''
    return (road_key(address['road']),
            (house[1], (house[2] or '').strip(), unit) if house else (number, '', ''))


SPLIT_IB_UNRESOLVED = 'En eller flere IB-adresser kan ikke placeres entydigt. Kontrollér de umatchede IB-adresser på kortet før opdeling.'
SPLIT_IB_AMBIGUOUS = 'En IB-adresse passer til flere af de nye kort. Tilpas grænsen eller kontrollér IB-adressen før opdeling.'


def split_ib_matches(items, card_id, members):
    """Match text-only IB to the existing card's exact local address data.

    Never use fuzzy spelling, outside addresses or an assumed postcode. Missing
    unit information may refer to a whole house. Even when a unit is given,
    retain every exact house candidate and require that all candidates remain
    on one new card; this accommodates building-only address sources.
    Do not rewrite the IB text, its address link or independent print source.
    """
    def match_key(fields):
        # For an automatic move, use the actual road spelling, not the
        # looser spelling normalization used in human-reviewed suggestions.
        road = ' '.join(unicodedata.normalize('NFC', str(fields['road'])).casefold().split())
        return road, address_match(fields)[1]

    by_id = {a['id']: a for a in members}
    exact = defaultdict(list)
    houses = defaultdict(list)
    for a in members:
        if a.get('retired'):
            continue
        fields = address_fields(a)
        road, unit = match_key(fields)
        postal = postal_key(fields['postcode'])
        exact[(road, unit)].append((a['id'], postal))
        if unit[0].isdigit():
            houses[(road, unit[:2])].append((a['id'], postal))
    matches = {}
    unresolved = []
    for item in items:
        if item['card_id'] != card_id:
            continue
        linked = item.get('address_id')
        if linked:
            candidates = [linked] if linked in by_id else []
        else:
            road, unit = match_key(item)
            postal = postal_key(str(item.get('postcode') or ''))
            def compatible(entries):
                return [ident for ident, code in entries if not postal or postal == code]
            if unit[0].isdigit():
                # Apartment details do not change which geographic territory
                # owns the house. This also handles building-level Overture
                # addresses when the manually registered IB specifies a unit.
                # Consider every same-house candidate if the postcode is absent.
                candidates = compatible(houses.get((road, unit[:2]), ()))
            else:
                candidates = compatible(exact.get((road, unit), ()))
        if candidates:
            matches[item['id']] = sorted(set(candidates))
        else:
            unresolved.append(item['id'])
    return matches, unresolved


def split_ib_owners(matches, owner):
    """Resolve the destination for each IB without modifying any records."""
    destinations = {}
    for ident, candidates in matches.items():
        regions = {owner.get(a) for a in candidates}
        if len(regions) != 1 or None in regions:
            raise ValueError(SPLIT_IB_AMBIGUOUS)
        destinations[ident] = next(iter(regions))
    return destinations


def label(address):
    return ' '.join([address['road'], address['number']]) + (
        ' · ' + address['postcode'] if address.get('postcode') else ''
    )


def auto_threshold(store):
    value = store.require('settings','config').get('ib_auto_match_threshold',95)
    return value if type(value) is int and 80<=value<=99 else 95


def preview(store, card_id):
    threshold = auto_threshold(store)
    card = store.require('cards', card_id)
    if card.get('archived'):
        raise UIError('Vælg et aktivt kort.')
    items = sorted((item for item in store.all('ib') if item['card_id'] == card_id),
                   key=lambda item: (norm(item['road']), item['number'], item['id']))
    ignored = {item['address_id'] for item in store.all('ignored')}
    owners = defaultdict(set)
    text_owners = defaultdict(set)
    for item in items:
        if item.get('address_id'):
            owners[item['address_id']].add(item['id'])
        text_owners[item['road'].casefold(), item['number'].casefold()].add(item['id'])

    details, by_unit = {}, defaultdict(list)
    for address in card_addresses(store, card):
        if not address:
            continue
        ident = address['id']
        current = store.get('geo', ident)
        if not current or current.get('entity') != 'address':
            continue
        fields = address_fields(address)
        if (current.get('source') not in DAR_SOURCES or current.get('retired')
                or address.get('retired') or ident in ignored or address_fields(current) != fields):
            continue
        details[ident] = fields
        by_unit[address_match(fields)[1]].append(ident)

    candidates = []
    scores = []
    ambiguous = set()
    for item in items:
        linked = item.get('address_id')
        ranked = [(100, linked)] if linked in details else []
        if not linked:
            ranked = sorted(((road_score(item['road'], details[ident]['road']), ident)
                             for ident in by_unit[address_match(item)[1]]
                             if not item.get('postcode') or
                             postal_key(item['postcode']) == postal_key(details[ident]['postcode'])),
                            reverse=True)
        best = ranked[0][0] if ranked else 0
        near = [ident for score, ident in ranked if score >= 80 and
                (score == best if best == 100 else best-score < 10)]
        ident = near[0] if len(near) == 1 else None
        if len(near) > 1:
            ambiguous.update(near)
        if ident:
            fields = details[ident]
            peers = text_owners[fields['road'].casefold(), fields['number'].casefold()]
            if (owners[ident] | peers) - {item['id']}:
                ambiguous.add(ident)
        candidates.append(ident)
        scores.append(best if ident else 0)

    counts = Counter(candidates)
    rows, changes = [], {}
    for item, ident, score in zip(items, candidates, scores):
        fields = details.get(ident) if counts[ident] == 1 and ident not in ambiguous else None
        eligible = fields and (item.get('address_id') != ident
                               or any((item.get(key) or '') != value for key, value in fields.items()))
        if eligible:
            changes[item['id']] = ident
        rows.append({'id': item['id'], 'before': label(item), 'after': label(fields) if fields else '',
                     'selectable': bool(eligible), 'match_score': score if fields else 0,
                     'auto_selected': bool(eligible and score >= threshold)})
    return {'rows': rows, 'threshold': threshold, 'expected': signature([card_id, threshold, items, rows, changes])}, changes


def mutate(store, action, data):
    card_id = data.get('card_id')
    plan, changes = preview(store, card_id)
    if action == 'ib.bulk.preview':
        return plan
    if data.get('expected') != plan['expected']:
        raise UIError('Adresseforslagene er ændret. Åbn listen igen.')
    selected = data.get('selected')
    if (not isinstance(selected, list) or not selected or len(selected) > len(changes)
            or any(not isinstance(ident, str) or ident not in changes for ident in selected)
            or len(set(selected)) != len(selected)):
        raise UIError('Markér mindst ét gyldigt DAR-forslag.')
    for ident in selected:
        store._mutate('ib.save', {'id': ident, 'card_id': card_id, 'address_id': changes[ident]},
                      ib_address_only=True)
    return {'count': len(selected)}
