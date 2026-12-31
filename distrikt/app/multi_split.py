"""Atomic, read-only-preview-first split of one existing territory into 3–20.

The original card keeps its identity and history. Each additional card needs an
explicit number and settings. Existing polygon geometry is partitioned once;
infeasible requests are rejected rather than approximated with independent hulls.
"""
import re
import uuid
from admin_store import signature
from geography import valid_polygon, street_rows
from territory_partition import MAX_EXACT_PARTS, partition_exact, area, contained, overlaps, split_map_context, split_contains
from territory_numbers import split_retained_number


def restructure_many(store, action, data):
    from store import clean_text, now
    ids=data.get('ids')
    raw=data.get('new_cards')
    plan_only=data.get('plan_only') is True and action=='card.restructure.preview'
    if not isinstance(ids,list) or len(ids)!=1 or not isinstance(raw,list) or not 2<=len(raw)<MAX_EXACT_PARTS or not all(isinstance(r,dict) for r in raw):
        raise ValueError('Vælg 3–20 kort i alt.')
    source=store.require('cards',ids[0])
    cards=store.all('cards')
    if store.active_loan(source['id']) or source.get('in_folder'):
        raise ValueError('Aflever kortene før opdeling eller sammenlægning.')
    if source.get('archived') or source.get('temporary'):
        raise ValueError('Vælg færdige aktive kort med adresser.')
    if source.get('interim_transfer') or any((c.get('interim_transfer') or {}).get('status')=='pending' and c['interim_transfer'].get('target_id')==source['id'] for c in cards):
        raise ValueError('Afslut den midlertidige flytning først.')
    poly=valid_polygon(source.get('geo_polygon') or [],limit=5000)
    members=source.get('geo_addresses') or []
    member_ids={a['id'] for a in members}
    if not members or len(members)!=len(member_ids) or member_ids!=set(source.get('address_ids') or []) or any(a.get('retired') or a.get('count_unknown') or type(a.get('count')) is not int or a['count']<0 for a in members):
        raise ValueError('Kortet skal have geografisk valgte adresser før opdeling/sammenlægning.')
    if len(members)>10000:raise ValueError('For mange adresser. Vælg et mindre område.')
    neighbors=[c for c in cards if c['id']!=source['id'] and not c.get('archived')]
    if any(member_ids.intersection(c.get('address_ids') or []) for c in neighbors):
        raise ValueError('Kortene indeholder dublerede adresser. Ret kortkontrollen først.')
    ib=store.all('ib');notes=[n for n in store.all('notes') if n.get('card_id')==source['id']]
    from ib_address_suggestions import split_ib_matches,split_ib_owners,SPLIT_IB_UNRESOLVED
    ib_matches,ib_unresolved=split_ib_matches(ib,source['id'],members)
    if ib_unresolved:raise ValueError(SPLIT_IB_UNRESOLVED)
    reserved=cards+store.all('cards',deleted=True)
    numbers={c['number'].casefold() for c in reserved}
    retained_number=split_retained_number(source,reserved,data.get('retained_number'))
    numbers.add(retained_number.casefold())
    internal_numbers={c.get('internal_number','').casefold() for c in reserved if c.get('internal_number')}
    options=[]
    for r in raw:
        number=clean_text(r.get('number'),30,not plan_only);internal=clean_text(r.get('internal_number'),30)
        if number and number.casefold() in numbers:raise ValueError('Det nye kortnummer findes allerede.')
        if number:numbers.add(number.casefold())
        if internal:
            if not re.fullmatch(r'[A-Za-z0-9]+',internal) or internal.casefold() in internal_numbers:raise ValueError('Det interne nummer er ugyldigt eller findes allerede.')
            internal_numbers.add(internal.casefold())
        area_id=r.get('area_id',source.get('area_id','')) or ''
        area_record=store.get('settings',area_id) if area_id else None
        if area_id and not area_record:raise ValueError('Området findes ikke.')
        kind=r.get('kind',source.get('kind','Ukendt'));planned=r.get('planned',False)
        if kind not in ('By','Land','Ukendt') or type(planned) is not bool:raise ValueError('Ugyldige kortindstillinger.')
        color=r.get('map_color',(area_record or {}).get('map_color','#477596'))
        if not isinstance(color,str) or not re.fullmatch(r'#[0-9a-fA-F]{6}',color):raise ValueError('Vælg en gyldig kortfarve.')
        options.append(dict(number=number,name=clean_text(r.get('name'),100),internal_number=internal,
                            internal_name=clean_text(r.get('internal_name'),160),area_id=area_id,kind=kind,map_color=color.lower(),planned=planned))
    wanted=len(options)+1
    total=sum(a['count'] for a in members)
    if total<wanted:raise ValueError('Der er for få besøg til det valgte antal kort.')
    if any(not split_contains([a['lng'],a['lat']],poly) for a in members):
        raise ValueError('Ret den eksisterende kortgrænse, så alle adresser ligger indenfor.')
    context=split_map_context(poly,store.all('geo'))
    if 'edited_polygons' in data:
        from partition_edit import edited_partition
        parts=edited_partition(poly,members,data['edited_polygons'],wanted,[c['geo_polygon'] for c in neighbors if len(c.get('geo_polygon') or [])>=3])
    else:
        parts=partition_exact(poly,members,wanted,roads=[r for r in context if r['entity']=='road'],dividers=[r for r in context if r['entity']=='divider'],neighbors=[c['geo_polygon'] for c in neighbors if len(c.get('geo_polygon') or [])>=3])
        # Default only: users can choose the original region in the editor.
        parts.sort(key=lambda p:(-p['visits'],min(a['id'] for a in p['members'])))
    rings=[p['polygon'] for p in parts]
    if abs(sum(abs(area(r)) for r in rings)-abs(area(poly)))>max(1e-9,abs(area(poly))*1e-5):
        raise ValueError('Det valgte antal sammenhængende kort kunne ikke dannes. Prøv et andet antal.')
    seen=set();houses={};coords={}
    for i,part in enumerate(parts):
        ring=rings[i];rows=part['members']
        if not rows or part['visits']<=0 or not contained(ring,poly) or any(overlaps(ring,r) for r in rings[:i]) or any(overlaps(ring,c['geo_polygon']) for c in neighbors if len(c.get('geo_polygon') or [])>=3):
            raise ValueError('Det valgte antal sammenhængende kort kunne ikke dannes. Prøv et andet antal.')
        for a in rows:
            point=(a['lng'],a['lat']);key=(a.get('country_code',''),a.get('postcode',''),a['road'].casefold(),a['number'].upper())
            if a['id'] in seen or sum(split_contains(point,r,poly) for r in rings)!=1 or not split_contains(point,ring,poly) or houses.get(key,i)!=i or coords.get(point,i)!=i:
                raise ValueError('Alle adresser i samme hus skal blive på samme kort.')
            seen.add(a['id']);houses[key]=i;coords[point]=i
    if seen!=member_ids:raise ValueError('Adressevalget er ikke på kortet.')
    ib_destinations=split_ib_owners(ib_matches,{a['id']:i for i,part in enumerate(parts) for a in part['members']})
    preview_parts=[{'number':opt['number'],'name':opt.get('name',''),'polygon':part['polygon'],'address_ids':sorted(a['id'] for a in part['members']),'visits':part['visits']} for opt,part in zip([{**source,'number':retained_number}]+options,parts)]
    completions=sorted((e for e in store.all('completions') if e['card_id']==source['id']),key=lambda e:(e['date'],e['id']))
    expected=signature([source,ib,notes,completions,[(c['id'],c.get('geo_polygon'),c.get('address_ids')) for c in neighbors],options,preview_parts])
    result={'expected':expected,'mode':'multi_split','retained_number':retained_number,'numbers':[source['number']],'number':options[0]['number'],'moving':len(members)-len(parts[0]['members']),'remaining':len(parts[0]['members']),'parts':preview_parts,'map_context':context,
            'warning':'Gennemgangsdatoer kopieres til de nye kort. Udleveringer og noter bevares på det oprindelige kort. Kontrollér grænserne og genprint for- og bagsider.'}
    if action.endswith('preview'):return result
    if data.get('expected')!=expected or data.get('confirm')!='ÆNDR KORT':
        raise ValueError('Kontrollér forhåndsvisningen og skriv ÆNDR KORT for at bekræfte.')
    card_ids=[]
    stamp=now()
    created=[]
    for i,part in enumerate(parts):
        if i:
            ident=store._mutate('card.save',dict(temporary=True,**options[i-1]))['id']
            card=store.require('cards',ident);created.append(ident)
        else:
            card={**source,'number':retained_number}
        rows=part['members']
        card.update(address_ids=[a['id'] for a in rows],geo_addresses=rows,addresses=street_rows(rows),geo_polygon=part['polygon'],geo_outline_source='suggestion',temporary=False,front_revision=True,back_revision=True)
        store.put('cards',card)
        if i:store.copy_split_completions(source,card['id'],completions)
        card_ids.append(card['id'])
        store.put('notes',{'id':uuid.uuid4().hex,'card_id':card['id'],'date':stamp[:10],'created':stamp,'text':'Kontrollér den foreslåede grænse og genprint efter opdeling. Historik: kort '+source['number']+'.','task':True,'resolved':False})
    for item in ib:
        region=ib_destinations.get(item['id'])
        if item.get('card_id')==source['id'] and region is not None and region!=0:
            item['card_id']=card_ids[region];store.put('ib',item)
    return {'id':created[0],'ids':created,'count':len(created)}
