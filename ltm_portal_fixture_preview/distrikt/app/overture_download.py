"""Bounded public address downloads for the existing geographic store.

No automatic retirement; approved licenses only. Keep DAR and Overture identities separate.
"""
import math
import uuid
from collections import Counter
from geography import valid_coordinate, valid_polygon, point_in_polygon
from overture_preview import download_preview
from overture_licenses import REVIEWED_RELEASE

CHECKPOINT_ID = "overture-address-check"

def tiles(bbox):
    if not isinstance(bbox,list) or len(bbox)!=4:raise ValueError('Vælg et kortudsnit.')
    w,s=valid_coordinate(bbox[:2]);e,n=valid_coordinate(bbox[2:])
    if w>=e or s>=n or e-w>180:raise ValueError('Vælg et mindre kortudsnit.')
    nx=max(1,math.ceil((e-w)/.01));ny=max(1,math.ceil((n-s)/.01))
    if nx*ny>500:raise ValueError('Området kræver mere end 500 udsnit. Vælg et mindre område.')
    return [[w+(e-w)*i/nx,s+(n-s)*j/ny,w+(e-w)*(i+1)/nx,s+(n-s)*(j+1)/ny]
            for j in range(ny) for i in range(nx)]

def convert(result,polygon=None):
    candidates=[];skipped=0
    for feature in result['geojson']['features']:
        p=feature['properties'];lng,lat=valid_coordinate(feature['geometry']['coordinates'])
        if polygon and not point_in_polygon([lng,lat],polygon):continue
        if p['country']=='DK' or len(p['road'])>120 or len(p['number'])>30 or len(p['unit'])>30 or len(p['city'])>120:
            skipped+=1;continue
        label=' '.join(v for v in (p['road'],p['number'],p['unit'],p['postcode'],p['city'],p['country']) if v)
        if len(label)>250:skipped+=1;continue
        house=uuid.uuid5(uuid.NAMESPACE_URL,'|'.join(p[k].casefold() for k in ('country','city','postcode','road','number'))).hex
        row=dict(id='overture:'+uuid.uuid5(uuid.NAMESPACE_URL,p['source_id']).hex,
                 entity='address',source='Overture Maps',road=p['road'],number=p['number'],postcode=p['postcode'],
                 floor='',door=p['unit'],city=p['city'],country_code=p['country'],source_id=p['source_id'],
                 provenance=p['provenance'],overture_release=p['overture_release'],lng=lng,lat=lat,label=label,house_id='overture-house:'+house,
                 count=1,type='Lejlighed' if p['unit'] else 'Hus',verified=False)
        candidates.append(row)
    from geo_store import address_key
    counts=Counter(address_key(row) for row in candidates)
    safe=[row for row in candidates if counts[address_key(row)]==1]
    return safe,skipped+len(candidates)-len(safe)

def download(downloads,kind,data,progress):
    store=downloads.store
    polygon=None
    if kind=='boundary':
        with store.lock:
            boundary=store.main_boundary()
        if not boundary:raise ValueError('Kontrollér og gem den samlede grænse først.')
        polygon=valid_polygon(boundary['points'],limit=5000)
        bbox=[min(p[0] for p in polygon),min(p[1] for p in polygon),max(p[0] for p in polygon),max(p[1] for p in polygon)]
    else:bbox=data.get('bbox')
    road=str(data.get('road') or '').strip().casefold() if kind=='road' else ''
    post=str(data.get('postcode') or '').strip().replace(' ','').casefold() if kind in ('road','postcode') else ''
    if kind=='road' and (not road or len(road)>120):raise ValueError('Angiv et vejnavn.')
    if kind=='postcode' and (not post or len(post)>40):raise ValueError('Angiv et postnummer.')
    areas=tiles(bbox)
    check_run=data.get('check_run') if kind=='boundary' else None
    checkpoint=None
    if check_run:
        with store.lock:
            schedule=store.get('settings','address-check-task') or {}
            if (schedule.get('provider')!='overture' or (schedule.get('run') or {}).get('id')!=check_run):
                raise ValueError('Adressekontrollen tilhører ikke den aktive tidsplan.')
            checkpoint=store.get('geo',CHECKPOINT_ID) or {}
            if (checkpoint.get('check_run'),checkpoint.get('release'),checkpoint.get('bbox'))!=(check_run,REVIEWED_RELEASE,bbox):
                checkpoint={'id':CHECKPOINT_ID,'entity':'overture_check','check_run':check_run,
                            'release':REVIEWED_RELEASE,'bbox':bbox,'completed':0}
    received=set();saved=0;restricted=0;skipped=0;raw_count=0;source_notices=set();licenses=Counter()
    start=checkpoint['completed'] if checkpoint else 0
    identity_conflicts=checkpoint.get('identity_conflicts',0) if checkpoint else 0
    for index in range(start,len(areas)):
        area=areas[index]
        downloads.check_cancel()
        progress(completed=index,total=len(areas),message=f'Overture · udsnit {index+1}/{len(areas)}')
        result=download_preview(','.join(map(str,area)))
        downloads.check_cancel()
        rows,missed=convert(result,polygon)
        if road:rows=[a for a in rows if a['road'].casefold()==road]
        if post:rows=[a for a in rows if a['postcode'].replace(' ','').casefold()==post]
        skipped+=missed;restricted+=result['restricted'];raw_count+=result['received'];source_notices.update(result.get('source_notices',[]));licenses.update(result.get('restricted_licenses',{}))
        # Adjacent tiles can include the same edge address.
        rows=[row for row in rows if row['id'] not in received]
        received.update(row['id'] for row in rows)
        downloads.received_addresses(row['id'] for row in rows)
        if rows or checkpoint:
            with store.lock:
                if polygon and (store.main_boundary() or {}).get('points')!=polygon:
                    raise ValueError('Grænsen er ændret. Start en ny hentning til den gemte grænse.')
                if rows:
                    value=store.mutate('geo.import',{'records':rows,'source':'Overture Maps',
                      'label':'Overture · approved licenses','bbox':area,'review_changes':True,
                      **({'review_all':True,'check_run':check_run} if check_run else {})})
                    saved+=value['count']
                    identity_conflicts+=value['identity_conflicts']
                if checkpoint:
                    checkpoint.update(completed=index+1,identity_conflicts=identity_conflicts)
                    with store.transaction():
                        store.put('geo',checkpoint)
        progress(completed=index+1,total=len(areas))
    warnings=[]
    if restricted:warnings.append(f'Overture: {restricted} poster med ikke-godkendt licens blev udeladt ({", ".join(sorted(licenses))}).')
    if identity_conflicts:warnings.append(f'Overture: {identity_conflicts} mulige ID-skift kræver manuel kontrol. Eksisterende adresser er bevaret.')
    if skipped:warnings.append(f'Overture: {skipped} poster blev udeladt (Danmark, tvetydige dubletter eller adresseformat).')
    note=f'Overture: {raw_count} modtaget fra kilden, {saved} behandlet i LTM.'
    if kind in ('road','postcode'):note+=' Kun adresser i det valgte kortudsnit er omfattet.'
    if warnings:note+=' '+' '.join(warnings)
    if not saved:note+=' Ingen adresser gemt. Kontrollér dækning, licens og grænse.'
    return dict(count=saved,received_count=len(received),raw_count=raw_count,warnings=warnings,complete=False,
                provider='overture',scan_finished=bool(checkpoint),identity_conflicts=identity_conflicts,source_notices=sorted(source_notices),note=note)
