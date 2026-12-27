"""Match actual destination territories by their geometry, never by export order."""
import re
from collections import defaultdict
from boundary_import import preview_boundary, _points
from territory_helper_import import geometry_rows, polygon, polygon_key, key, get

def ring_key(points):
    return polygon_key(_points(points,5000))

def match_destination(cards, content, target_type):
    if not isinstance(content,str) or not content.strip() or len(content.encode('utf-8'))>2000000:
        raise ValueError('Vælg en distriktsfil fra Territory Helper (maks. 2 MB).')
    content=content.lstrip('\ufeff \t\r\n')
    source=defaultdict(list)
    for card in cards:
        if not card.get('geo_polygon'):
            raise ValueError('Et LTM-kort mangler grænse. Kontrollér kortene før eksport af tilknyttede data.')
        source[ring_key(card['geo_polygon'])].append(card)
    if any(len(items)!=1 for items in source.values()):
        raise ValueError('Flere LTM-kort har samme grænse. Entydigt kortmatch er ikke muligt.')
    if content.startswith('<'):
        entries=[]
        for row in preview_boundary(content,'card',max_boundaries=2000,include_source=True)['boundaries']:
            if row.get('error'):continue
            props={key(k):v for k,v in row['metadata'].items()}
            entries.append((props,row['points'],row['placemark'],row['folder']))
    else:
        entries=[]
        for props,geom in geometry_rows(content):
            if isinstance(geom,dict) and geom.get('type')!='Polygon':continue
            if geom:entries.append((props,polygon(geom),'',''))
        if len(entries)>2000:raise ValueError('For mange distrikter i kontrolfilen (maks. 2.000).')
    result={}; used=set()
    for props,points,name,folder in entries:
        candidates=source.get(ring_key(points),[])
        if not candidates:continue
        number=get(props,'number'); kind=get(props,'type')
        # A real TH KML often uses "(Imported) 42" as the placemark name.
        # Only parse a complete, explicit type/number name, never position
        # in the file, nearby addresses, or a substring of a label.
        prefix=target_type+' '
        parsed=name[len(prefix):].strip() if name.startswith(prefix) else ''
        if not number and re.fullmatch(r'[0-9]+[A-Za-z]?',parsed):
            number=parsed
        if not kind and parsed and number==parsed:kind=target_type
        if not kind and folder==target_type:kind=target_type
        if not number and folder==target_type and re.fullmatch(r'[0-9]+[A-Za-z]?',name):
            number=name
        if not number or not kind or kind!=target_type:
            raise ValueError('Kontrolfilen mangler entydig distriktstype eller kortnummer. Eksporter de faktiske distrikter fra Territory Helper.')
        if not re.fullmatch(r'[0-9]+[A-Za-z]?',number) or len(number)>30:
            raise ValueError('Kontrolfilen indeholder et kortnummer, der ikke kan overføres sikkert.')
        # A numeric TH number cannot distinguish leading-zero variants.
        identity=(kind.casefold(),str(int(re.match(r'\d+',number)[0]))+re.sub(r'^\d+','',number).casefold())
        card=candidates[0]
        if card['id'] in result or identity in used:
            raise ValueError('Kontrolfilen indeholder dubletter eller flere mulige kortmatch.')
        used.add(identity);result[card['id']]=(kind,number)
    missing=[c['number'] for c in cards if c['id'] not in result]
    if missing:
        raise ValueError('Kortmatch mangler for '+str(len(missing))+' kort: '+', '.join(missing[:12])+'. Ingen tilknyttede data er eksporteret.')
    return result
