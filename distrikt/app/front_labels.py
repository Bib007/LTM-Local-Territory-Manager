"""Local S-12 text supplements for authoritative DAR/geographic rows."""
import hashlib
import json
import unicodedata


def token(card):
    """Optimistic concurrency token for one card's source and manual front labels."""
    raw={'geo_addresses':card.get('geo_addresses') or [],
         'front_line_overrides':card.get('front_line_overrides') or []}
    if card.get('manual_print_rows'):raw['manual_print_rows']=card['manual_print_rows']
    return hashlib.sha256(json.dumps(raw,ensure_ascii=False,sort_keys=True).encode('utf-8')).hexdigest()


def _match(rows, overrides):
    """Only attach a saved override when its address membership has one unique match.

    DAR can rename a road or extend an interval without changing the selected
    addresses. Ambiguous splits/merges retain the saved override for manual
    review instead of applying it to the wrong street.
    """
    candidates={}
    for idx,item in enumerate(overrides):
        if not isinstance(item,dict):continue
        ids=set(item.get('source_ids') or [])
        targets=[j for j,row in enumerate(rows) if ids.intersection(row.get('source_ids') or [])]
        if len(targets)==1:candidates.setdefault(targets[0],[]).append(idx)
    matched={j:entries[0] for j,entries in candidates.items() if len(entries)==1}
    pending=[item for idx,item in enumerate(overrides) if idx not in matched.values()]
    return matched,pending


def apply_overrides(card, rows):
    """Add per-line display choices without changing selected DAR memberships."""
    from geography import number_key
    saved=card.get('front_line_overrides') or []
    if not isinstance(saved,list):saved=[]
    matched,pending=_match(rows,saved)
    members={str(a.get('id')):a for a in card.get('geo_addresses',[]) if isinstance(a,dict) and a.get('id')}
    street_sides={}
    for row in rows:
        key=(row['road'].strip().casefold(),row.get('postcode') or '')
        sides=street_sides.setdefault(key,set())
        for ident in row.get('source_ids',[]):
            if ident in members and members[ident].get('number'):
                try:sides.add(number_key(members[ident]['number'])[0]%2)
                except (ValueError,TypeError):pass
    for j,row in enumerate(rows):
        item=saved[matched[j]] if j in matched else {}
        row['extra_road']=item.get('road') or ''
        row['extra_numbers']=item.get('numbers') or ''
        values={str(members[ident]['number']).strip().upper() for ident in row.get('source_ids',[])
                if ident in members and members[ident].get('number')}
        try:
            ordered=sorted(values,key=number_key)
            short=(ordered[0]+'–'+ordered[-1]) if len(ordered)>1 else ''
        except (ValueError,TypeError):
            short=''
        row['short_numbers']=short
        row['number_style']='range' if item.get('number_style')=='range' and short else 'exact'
        if row['number_style']=='range':
            parity='ulige' if number_key(ordered[0])[0]%2 else 'lige'
            mixed=len(street_sides[(row['road'].strip().casefold(),row.get('postcode') or '')])>1
            row['display_numbers']=short if mixed else f'{short} ({parity})'
        else:
            row['display_numbers']=row['numbers']
    card['front_label_unmatched']=len(pending)


def _custom(value, limit):
    if value is None:return None
    if not isinstance(value,str) or not value.strip() or len(value.strip())>limit:
        raise ValueError('Kontrollér den manuelle tekst og dens længde.')
    value=value.strip()
    # Control/bidi formatting, newlines and hidden characters are unsafe in
    # printed labels and make SVG/PDF line breaks inconsistent.
    if any(unicodedata.category(c) in ('Cc','Cf','Cs') for c in value):
        raise ValueError('Manuel tekst må ikke indeholde linjeskift eller skjulte styretegn.')
    return value


def print_blocked(store,card):
    """Fail closed for restricted or unresolved Overture membership."""
    from overture_licenses import address_permissions
    embedded=card.get('geo_addresses') or []
    if any(a.get('source')=='Overture Maps' and address_permissions(a).get('clean_print') is not True for a in embedded):
        return True
    reviewed={a.get('id') for a in embedded if a.get('source')=='Overture Maps'}
    for ident in card.get('address_ids') or []:
        if not isinstance(ident,str) or not ident.startswith('overture:') or ident in reviewed:continue
        if address_permissions(store.get('geo',ident) or {}).get('clean_print') is not True:return True
    return False


def manual_print_rows(rows):
    """Validate independently sourced physical-only text, never geo-derived counts."""
    if not isinstance(rows,list) or len(rows)>300:
        raise ValueError('Kontrollér de manuelle printvejlinjer.')
    result=[]
    for row in rows:
        if not isinstance(row,dict) or set(row)!={'road','numbers','count'}:
            raise ValueError('Kontrollér de manuelle printvejlinjer.')
        road=_custom(row['road'],120);numbers=_custom(row['numbers'],100)
        count=row['count']
        if not road or not numbers or '|' in road or '|' in numbers or len(road)+len(numbers)>180 or (count is not None and (type(count) is not int or not 1<=count<=10000)):
            raise ValueError('Kontrollér de manuelle printvejlinjer.')
        result.append({'road':road,'numbers':numbers,'count':count or 0,'count_unknown':count is None})
    return result


def save_manual_print(store,card,data):
    if not print_blocked(store,card) and not card.get('manual_print_rows'):
        raise ValueError('Manuelle printvejlinjer er kun nødvendige ved kildepligtige kort.')
    rows=manual_print_rows(data['manual_print_rows'])
    if rows and data.get('independent') is not True:
        raise ValueError('Bekræft, at vejlinjerne kommer fra en uafhængig kilde med tilladelse til print uden kildeangivelse.')
    if rows!=(card.get('manual_print_rows') or []):
        card['manual_print_rows']=rows
        card['front_revision']=True
        store.put('cards',card)
    return {'id':card['id'],'manual_print':bool(rows)}

def save(store,data):
    card=store.require('cards',data['card_id'])
    if not isinstance(data.get('expected_token'),str) or data['expected_token']!=token(card):
        raise ValueError('DAR-grundlaget eller en anden redigering er ændret. Genåbn vejlinjerne før du gemmer.')
    if 'manual_print_rows' in data:return save_manual_print(store,card,data)
    if not card.get('geo_addresses'):
        raise ValueError('DAR-overstyring kræver et kort med valgte geografiske adresser.')
    from geography import front_summaries
    working={'geo_addresses':card['geo_addresses']}
    front_summaries([working],store.get('settings','config'))
    source_rows=[row for row in working.get('front_addresses',[]) if row['source_ids']]
    submitted=data.get('rows')
    if not isinstance(submitted,list) or len(submitted)!=len(source_rows) or len(submitted)>300:
        raise ValueError('Vejlinjerne er ændret. Genåbn redigeringen.')
    previous=card.get('front_line_overrides') or []
    if not isinstance(previous,list):raise ValueError('Gemte forsidetekster har et ugyldigt format.')
    matched,pending=_match(source_rows,previous)
    clear_unmatched=data.get('clear_unmatched',False)
    if not isinstance(clear_unmatched,bool):raise ValueError('Ugyldigt valg for nulstilling til DAR.')
    if clear_unmatched:pending=[]
    updated=[]
    for source,entry in zip(source_rows,submitted):
        if not isinstance(entry,dict) or entry.get('source_ids')!=source.get('source_ids'):
            raise ValueError('DAR-adresserne er ændret. Genåbn redigeringen.')
        road=_custom(entry.get('road'),120)
        numbers=_custom(entry.get('numbers'),100)
        style=entry.get('number_style','exact')
        if style not in ('exact','range') or style=='range' and not source.get('short_numbers'):
            raise ValueError('Vælg de valgte husnumre eller et gyldigt første–sidste-interval.')
        if road and numbers and len(road)+len(numbers)>180:
            raise ValueError('Den samlede vejlinje er for lang.')
        if road or numbers or style=='range':
            updated.append({'source_ids':source['source_ids'],'dar_road':source['road'],
                'dar_numbers':source['numbers'],'road':road,'numbers':numbers,
                **({'number_style':'range'} if style=='range' else {})})
    # Preserve unresolved deliberate edits across DAR sync/split/merge.
    updated.extend(pending)
    if updated!=previous:
        card['front_line_overrides']=updated
        card['front_revision']=True
        store.put('cards',card)
    return {'id':card['id'],'unmatched':len(pending)}
