"""Additive geographic storage/actions; existing v1 files retain their format."""
import csv
import io
import json
import re
import uuid
from datetime import datetime, timezone
from collections import defaultdict
from math import asin, cos, hypot, radians, sin, sqrt
from geography import valid_coordinate, valid_polygon, point_in_polygon, enclosing_outline, street_rows, in_number_range
from main_boundary import MainBoundaryStore
from territory_outline import suggest_outline
from admin_store import signature


def stamp():return datetime.now(timezone.utc).isoformat(timespec='seconds')
def text(value,limit=120,required=False):
    value=str(value or '').strip()
    if len(value)>limit or required and not value:raise ValueError('Udfyld feltet med en passende tekst.')
    return value

def address_key(a):
    fields=('postcode','road','number','floor','door')
    if a.get('source')=='Overture Maps':
        return ('overture',)+tuple(str(a.get(k,'')).casefold().strip() for k in ('country_code','city')+fields)
    return tuple(str(a.get(k,'')).casefold().strip() for k in fields)

def imported_point_matches(card, addresses, details=False):
    # Keep the existing DAR rules; international matches require the exact street,
    # number and unit, plus a unique nearby cached address. No network lookup.
    cells = defaultdict(list)
    international = defaultdict(list)
    scale = 1000
    def normalized(value):
        return str(value or '').casefold().strip()
    def postcode(value):
        return ''.join(normalized(value).split())
    for address in addresses:
        if address.get('retired'):
            continue
        source = address.get('source', '')
        if source == 'Overture Maps' and address.get('country_code') not in ('', None, 'DK'):
            international[tuple(normalized(address.get(f)) for f in ('road', 'number', 'floor', 'door'))].append(address)
        elif source.startswith('DAR'):
            cells[int(address['lng'] * scale), int(address['lat'] * scale)].append(address)
    matches, missed, pairs = [], 0, []
    for point in card.get('imported_addresses', []):
        if point.get('lng') is None or point.get('lat') is None:
            missed += 1
            pairs.append((point, None, 'Mangler koordinater'))
            continue
        x, y = point['lng'], point['lat']
        i, j = int(x * scale), int(y * scale)
        same = lambda field, candidate: str(point.get(field, '')).casefold().strip() == str(candidate.get(field, '')).casefold().strip()
        candidates = {}
        for dx in (-1, 0, 1):
            for dy in (-1, 0, 1):
                for a in cells.get((i + dx, j + dy), ()):
                    metres = 111_320 * hypot((a['lng'] - x) * cos(radians(y)), a['lat'] - y)
                    if (metres <= 25 and same('number', a)
                            and all(not point.get(f) or same(f, a) for f in ('postcode', 'floor', 'door'))):
                        candidates.setdefault(address_key(a), a)
        if len(candidates) > 1:
            candidates = {key: a for key, a in candidates.items() if same('road', a)}
        # Never use proximity to choose among international units or duplicate IDs.
        # A postcode, if present in the export, must match even across formatting.
        key = tuple(normalized(point.get(f)) for f in ('road', 'number', 'floor', 'door'))
        overture = {}
        if key[0] and key[1]:
            for a in international.get(key, ()):
                if point.get('postcode') and postcode(point['postcode']) != postcode(a.get('postcode')):
                    continue
                if point.get('country_code') and not same('country_code', a):
                    continue
                dlat = radians(a['lat'] - y)
                dlng = radians(a['lng'] - x)
                h = sin(dlat / 2)**2 + cos(radians(y)) * cos(radians(a['lat'])) * sin(dlng / 2)**2
                metres = 12_742_000 * asin(sqrt(max(0, min(1, h))))
                if metres <= 25:
                    overture[a['id']] = a
        # Do not silently select a provider when both could match.
        if len(candidates) + len(overture) == 1:
            match=next(iter(candidates.values() if candidates else overture.values()))
            matches.append(match)
            pairs.append((point, match, ''))
        else:
            missed += 1
            pairs.append((point, None, 'Flere mulige lokale adresser' if candidates or overture else 'Intet lokalt adressematch'))
    return (matches, missed, pairs) if details else (matches, missed)


class GeoStore(MainBoundaryStore):
    @staticmethod
    def address_change_token(change):
        proposed={key:value for key,value in change['after'].items() if key!='downloaded_at'}
        return signature([change['id'],change['kind'],change.get('before'),proposed])

    def geo_info(self, rows=None):
        if getattr(self, '_desktop_outbox', None) or getattr(self, '_d20_failed', False):
            self._assert_access()
        if self._info_cache is not None:return self._info_cache
        # geo_state already decoded this immutable snapshot under the Store lock.
        # Reusing it avoids a second full SQLite read/JSON decode on cold loads.
        if rows is None:rows=self.all('geo')
        from overture_licenses import address_permissions
        self._info_cache={'addresses':sum(r.get('entity')=='address' for r in rows),'buildings':sum(r.get('entity')=='building' for r in rows),
            'roads':sum(r.get('entity')=='road' for r in rows),'dividers':sum(r.get('entity')=='divider' for r in rows),'changes':sum(r.get('entity')=='address_change' for r in rows),'downloads':[r for r in rows if r.get('entity')=='download'],
            'postcodes':[r for r in rows if r.get('entity')=='postcode_download'],
            'source_notices':sorted({notice for r in rows if r.get('entity')=='address' for notice in address_permissions(r).get('source_notices', [])}),
            'token_custom':bool((self.get('geo','config') or {}).get('token'))}
        return self._info_cache
    def geo_state(self):
        with self.lock:
            self._assert_access()
            if self._geo_cache is not None:return self._geo_cache
            rows=self.all('geo');addresses=[r for r in rows if r.get('entity')=='address']
            owners={};polygons=[]
            for c in self.all('cards'):
                if c.get('archived'):continue
                owner={'card_id':c['id'],'card_number':c['number'],'reserved':bool(c.get('_deleted_at'))}
                for ident in c.get('address_ids',[]):owners[ident]=owner
                for old in c.get('geo_addresses',[]):owners[address_key(old)]=owner
                poly=c.get('geo_polygon') or []
                if len(poly)>=3 and not c.get('_deleted_at'):
                    polygons.append((c,poly,(min(p[0] for p in poly),min(p[1] for p in poly),max(p[0] for p in poly),max(p[1] for p in poly))))
            ignored={i['address_id']:i for i in self.all('ignored')};statuses={}
            tracking={r['address_id']:r['status'] for r in rows if r.get('entity')=='address_tracking' and r.get('status') in ('construction','other')}
            from overture_licenses import address_permissions
            for a in addresses:
                a.update(address_permissions(a))
                owner=owners.get(a['id']) or owners.get(address_key(a));item=dict(owner or {})
                if a['id'] in ignored:item['ignored_id']=ignored[a['id']]['id']
                if a['id'] in tracking:item['tracking']=tracking[a['id']]
                item['within']=[]
                if not owner and not item.get('ignored_id') and not a.get('retired'):
                    x,y=a['lng'],a['lat']
                    for c,poly,(w,s,e,n) in polygons:
                        if w<=x<=e and s<=y<=n and point_in_polygon([x,y],poly):item['within'].append({'card_id':c['id'],'card_number':c['number']})
                statuses[a['id']]=item
            self._geo_cache={'addresses':addresses,'status':statuses,'buildings':[r for r in rows if r.get('entity')=='building'],
                'roads':[r for r in rows if r.get('entity')=='road'],'dividers':[r for r in rows if r.get('entity')=='divider'],'info':self.geo_info(rows),'main_boundary':self.main_boundary(),'main_boundary_download':self.get('geo','main-boundary-download'),
                'changes':[dict(r,review_token=self.address_change_token(r)) for r in rows if r.get('entity')=='address_change']}
            return self._geo_cache
    def geo_mutate(self,action,data):
        if action.startswith('geo.main.'):return self.main_boundary_mutate(action,data)
        if action in ('geo.postcode.save','geo.postcode.road'):
            manifest=dict(data['manifest']);post=text(manifest.get('postcode'),4,True)
            if not re.fullmatch(r'\d{4}',post) or manifest.get('id')!='postcode:'+post or manifest.get('entity')!='postcode_download':raise ValueError('Ugyldig postnummerhentning.')
            if not isinstance(manifest.get('roads'),list) or len(manifest['roads'])>5000:raise ValueError('Ugyldig vejliste.')
            if action=='geo.postcode.road':
                records=data.get('records',[]);road=text(data.get('road'),120,True)
                if records:self.geo_mutate('geo.import',{'records':records,'source':'DAR / Datafordeleren','label':road+' · '+post,'complete_road':{'road':road,'postcode':post},'review_changes':True})
                else:self.geo_retire(road,post,set(),review=True)
            elif data.get('lines'):
                self.geo_mutate('geo.import',{'records':data['lines'],'source':'DAR / Datafordeleren','label':'Officielle veje · '+post})
            manifest['updated_at']=stamp();self.put('geo',manifest);return {}
        if action=='geo.token':
            value=text(data.get('token'),300)
            self.put('geo',{'id':'config','token':value});return {}
        if action=='geo.import_file':
            raw=data.get('content','')
            if not isinstance(raw,str) or len(raw)>12000000:raise ValueError('Importfilen er for stor.')
            if raw.lstrip().startswith(('{','[')):
                parsed=json.loads(raw)
                if isinstance(parsed,dict) and parsed.get('type')=='FeatureCollection':
                    records=[]
                    for f in parsed.get('features',[]):
                        props=f.get('properties') or {};geom=f.get('geometry') or {}
                        if geom.get('type')!='Point':raise ValueError('Adresse-GeoJSON skal have punkter i WGS84, ét pr. adresse/lejlighed.')
                        records.append(dict(props,lng=geom['coordinates'][0],lat=geom['coordinates'][1],entity='address'))
                elif isinstance(parsed,list):records=parsed
                else:raise ValueError('Brug en GeoJSON FeatureCollection eller en liste af adresser.')
            else:
                sample=raw[:4000]
                delimiter=';' if sample.split('\n',1)[0].count(';')>sample.split('\n',1)[0].count(',') else ','
                records=list(csv.DictReader(io.StringIO(raw.lstrip('\ufeff')),delimiter=delimiter))
                records=[dict(r,entity='address',road=r.get('road') or r.get('vejnavn'),number=r.get('number') or r.get('husnr'),postcode=r.get('postcode') or r.get('postnr'),
                    lat=r.get('lat') or r.get('latitude'),lng=r.get('lng') or r.get('longitude'),floor=r.get('floor') or r.get('etage',''),door=r.get('door') or r.get('doer','')) for r in records]
            return self.geo_mutate('geo.import',{'records':records,'label':data.get('name') or 'Lokal import','source':'Lokal import'})
        if action=='geo.import':
            records=data.get('records')
            if not isinstance(records,list) or not 1<=len(records)<=20000:raise ValueError('Importen skal indeholde 1–20.000 objekter.')
            source=text(data.get('source'),80,True);count=0;imported_ids=set();known_addresses={address_key(a):a for a in self.all('geo',deleted=True)+self.all('geo') if a.get('entity')=='address'}
            review=bool(data.get('review_changes'));identity_conflicts=0
            known_roads={(a.get('road'),a.get('postcode')) for a in known_addresses.values()}
            for raw in records:
                if not isinstance(raw,dict):raise ValueError('Ugyldig importpost.')
                entity=raw.get('entity','address');item={'entity':entity,'source':source}
                if entity=='address':
                    point=valid_coordinate([raw.get('lng'),raw.get('lat')]);road=text(raw.get('road'),120,True);number=text(raw.get('number'),30,True)
                    from geography import number_key
                    international=source=='Overture Maps'
                    if international:
                        country=text(raw.get('country_code'),2,True)
                        if not re.fullmatch(r'[A-Z]{2}',country) or country=='DK':raise ValueError('Overture-betaen understøtter foreløbig kun adresser udenfor Danmark.')
                        provenance=raw.get('provenance')
                        from overture_licenses import REVIEWED_RELEASE, notices
                        if raw.get('overture_release') != REVIEWED_RELEASE:
                            raise ValueError('Overture-adressen mangler den gennemgåede udgivelsesversion.')
                        source_notices=notices(provenance,country)
                        if source_notices is None:raise ValueError('Overture-adressen mangler godkendt licens.')
                        source_id=text(raw.get('source_id'),160,True)
                        identifier='overture:'+uuid.uuid5(uuid.NAMESPACE_URL,source_id).hex
                        if raw.get('id')!=identifier:raise ValueError('Ugyldigt Overture-adresse-ID.')
                        post=text(raw.get('postcode'),40)
                        item.update(country_code=country,city=text(raw.get('city'),120),provenance=provenance,source_id=source_id,source_notices=source_notices,
                                    overture_release=REVIEWED_RELEASE)
                    else:
                        number_key(number)
                        post=text(raw.get('postcode'),4,True)
                        if not re.fullmatch(r'\d{4}',post):raise ValueError('Hver adresse skal have et postnummer.')
                        from geography import valid_danish_coordinate
                        valid_danish_coordinate(point)
                    floor=text(raw.get('floor'),20);door=text(raw.get('door'),30)
                    identifier=raw.get('id') or 'local:'+uuid.uuid5(uuid.NAMESPACE_URL,'|'.join([post,road.casefold(),number.casefold(),floor.casefold(),door.casefold()])).hex
                    raw_count=raw.get('count')
                    if raw_count in (None,''):
                        visits=1
                    elif type(raw_count) is int:
                        visits=raw_count
                    elif isinstance(raw_count,str) and re.fullmatch(r'[0-9]{1,5}',raw_count.strip()):
                        visits=int(raw_count)
                    elif type(raw_count) is float and raw_count.is_integer():
                        visits=int(raw_count)
                    else:
                        raise ValueError('Kontrollér adressetype og besøgsantal.')
                    item.update(id=text(identifier,160,True),road=road,number=number.upper(),postcode=post,floor=floor,door=door,lng=point[0],lat=point[1],
                        label=text(raw.get('label'),250) or f'{road} {number}'+(f', {floor} {door}'.rstrip() if floor or door else '')+f', {post}',
                        house_id=text(raw.get('house_id'),160) or '|'.join([post,road.casefold(),number.casefold()]),count=visits,
                        type=raw.get('type') or ('Lejlighed' if floor or door else 'Hus'),verified=bool(raw.get('verified',False)))
                    if item['type'] not in ('Hus','Lejlighed','Lejlighedskompleks','Butik','Kontor','Virksomhed','Andet') or not 1<=item['count']<=10000:raise ValueError('Kontrollér adressetype og besøgsantal.')
                    old=self.get('geo',item['id']) or known_addresses.get(address_key(item))
                    if old and old['id']!=item['id']:
                        if international:
                            # A matching address with a new source ID is not proof of identity.
                            identity_conflicts+=1
                            continue
                        item['source_id']=item['id'];item['id']=old['id']
                    if international and old and old.get('_deleted_at'):continue
                    known_addresses[address_key(item)]=item
                    if old and old.get('type_override'):item['type']=old['type'];item['type_override']=True
                elif entity in ('road','building','divider'):
                    points=raw.get('points')
                    if not isinstance(points,list) or not 2<=len(points)<=15000:raise ValueError('Ugyldig vej- eller bygningsgeometri.')
                    points=[valid_coordinate(p) for p in points]
                    if entity=='building' and len(points)<4:raise ValueError('Ugyldig bygning.')
                    item.update(id=text(raw.get('id'),160,True),points=points,name=text(raw.get('name'),160),building_type=text(raw.get('building_type'),80),road_type=text(raw.get('road_type'),80))
                    if entity=='divider':
                        kind=raw.get('divider_type')
                        if kind not in ('river','stream','canal','rail'):raise ValueError('Ugyldig type for vandløb eller jernbane.')
                        item.update(divider_type=kind,layer=text(raw.get('layer') or '0',20),bridge=text(raw.get('bridge'),40),tunnel=text(raw.get('tunnel'),40))
                else:raise ValueError('Importen indeholder en ukendt objekttype.')
                item['downloaded_at']=stamp()
                # Even a first DAR download cannot replace a matching manual entry silently.
                manual_match=(entity=='address' and source.startswith('DAR / ') and old
                              and old.get('source')=='Manuelt indtastet')
                if entity=='address' and (review or manual_match):
                    if data.get('review_all') and self.get('geo',item['id']) is None:old=None
                    fields=('road','number','postcode','floor','door','lng','lat','count','type','retired')+ (('city','country_code','provenance') if international else ())
                    differs=old and (bool(old.get('_deleted_at')) or any(old.get(k)!=item.get(k) for k in fields))
                    if differs or (not old and (data.get('review_all') or (not international and (road,post) in known_roads))):
                        before=self.get('geo',item['id'])
                        self.put('geo',{'id':'change:'+item['id'],'entity':'address_change','kind':'changed' if before else 'new','before':before,'after':item,'at':stamp(),**({'check_run':data['check_run']} if data.get('check_run') else {})})
                        imported_ids.add(item['id']);count+=1;continue
                    if old:
                        if international and old.get('overture_release') != item['overture_release']:
                            old = dict(old, overture_release=item['overture_release'],
                                       source_notices=item['source_notices'])
                        item=old
                        pending=self.get('geo','change:'+item['id'])
                        if pending and (pending.get('after',{}).get('source')==source
                                        or data.get('review_all') and pending.get('check_run')):
                            # The source reports the existing address again, superseding its old proposal.
                            self.workflow_track('geo',pending['id'])
                            self.db.execute('DELETE FROM geo.records WHERE id=?',(pending['id'],))
                self.put('geo',item)
                if entity=='address' and old and old.get('_deleted_at'):
                    self.db.execute('UPDATE geo.records SET deleted_at=NULL,batch=NULL WHERE id=?',(item['id'],))
                imported_ids.add(item['id']);count+=1
            complete=data.get('complete_road')
            if source=='Overture Maps' and complete:raise ValueError('Overture kan ikke bekræfte nedlagte adresser.')
            if complete:
                self.geo_retire(complete['road'],complete['postcode'],imported_ids,review=review)
            download={'id':'download:'+uuid.uuid4().hex,'entity':'download','label':text(data.get('label'),160),'source':source,'date':stamp(),'count':count}
            if data.get('complete_road'):download['complete_road']=data['complete_road']
            if data.get('bbox'):download['bbox']=data['bbox']
            self.put('geo',download);return {'count':count, **({'identity_conflicts':identity_conflicts} if source=='Overture Maps' else {})}
        if action=='geo.manual':
            record=dict(data,entity='address',source='Manuelt indtastet',verified=False)
            record['id']=data.get('id') or 'manual:'+uuid.uuid4().hex
            return self.geo_mutate('geo.import',{'records':[record],'label':'Manuel adresse','source':'Manuelt indtastet'})
        if action=='geo.address_tracking':
            address=self.require('geo',data['address_id'])
            status=data.get('status')
            if address.get('entity')!='address' or status not in ('','construction','other'):
                raise ValueError('Ugyldig adressemarkering.')
            # Manual tracking survives source updates and approved address changes.
            self.put('geo',{'id':'tracking:'+address['id'],'entity':'address_tracking',
                            'address_id':address['id'],'status':status})
            return {}
        if action=='geo.type':
            item=self.require('geo',data['id']);typ=data.get('type')
            if item.get('entity')!='address' or typ not in ('Hus','Lejlighed','Lejlighedskompleks','Butik','Kontor','Virksomhed','Andet'):raise ValueError('Ugyldig adressetype.')
            item['type']=typ;item['type_override']=True;self.put('geo',item)
            return {}
        if action=='geo.preview':
            return self.geo_preview(data)
        if action=='geo.assign':
            if 'auto_expected' in data:
                current=self.require('cards',data.get('card_id'))
                expected=data['auto_expected']
                actual={'polygon':current.get('geo_polygon') or [],'address_ids':current.get('address_ids') or [],'addresses':current.get('addresses') or []}
                if isinstance(expected,dict) and 'imported_addresses' in expected:
                    actual['imported_addresses']=current.get('imported_addresses') or []
                if expected!=actual or current.get('archived') or (data.get('polygon') or [])!=actual['polygon'] or not isinstance(data.get('address_ids'),list) or not set(actual['address_ids']).issubset(data['address_ids']):
                    raise ValueError('Kortet er ændret. Opdater oversigten og prøv igen.')
            if 'planned' in data and type(data['planned']) is not bool:
                raise ValueError('Ugyldig status for distriktskort.')
            if not data.get('card_id') and data.get('planned') is True and data.get('address_ids')==[]:
                polygon=valid_polygon(data.get('polygon'),limit=5000)
                values={key:data[key] for key in ('number','name','area_id','kind','map_color') if key in data}
                result=self._mutate('card.save',dict(values,temporary=True,planned=True))
                card=self.require('cards',result['id'])
                card.update(address_ids=[],geo_addresses=[],geo_polygon=polygon,geo_outline_source='manual',geo_updated=stamp())
                self.put('cards',card)
                return {'id':card['id'],'count':0,'visits':0,'rows':[]}
            if data.get('street_expected'):
                from street_suggestions import suggest
                current=suggest(self,data)
                if current['street_expected']!=data['street_expected']:
                    raise ValueError('Adressegrundlaget er ændret. Hent et nyt vejlinjeforslag.')
            automatic=bool(data.get('outline_expected') or data.get('approve_neighbors') or data.get('street_expected') and not data.get('polygon'))
            preview=self.geo_preview(dict(data,suggest_outline=automatic))
            if preview['conflicts']:raise ValueError('Nogle adresser findes på et andet kort eller i 48-timers gendannelse. Fjern dem fra valget først.')
            if preview['retired']:raise ValueError('Nogle adresser er ikke længere gældende hos DAR. Fjern dem fra valget først.')
            if preview['ignored']:raise ValueError('Nogle valgte adresser er markeret Se bort fra. Ophæv markeringen eller fjern dem fra valget.')
            members=preview['addresses']
            coordinate_bulk=data.get('coordinate_bulk') is True
            if coordinate_bulk and ('auto_expected' not in data or 'imported_addresses' not in data['auto_expected'] or automatic):
                raise ValueError('Hent et nyt koordinatforslag.')
            original=self.require('cards',data['card_id']) if data.get('card_id') else {}
            pending=original.get('coordinate_review', [])
            if coordinate_bulk or pending:
                _,_,pairs=imported_point_matches(original,[a for a in self.all('geo') if a.get('entity')=='address'],details=True)
                chosen={a['id'] for a in members}
                pending=[]
                for point,match,reason in pairs:
                    if match and match['id'] in chosen:continue
                    pending.append({'id':point['id'],'reason':reason or 'Adressematch ikke valgt (konflikt eller overlap)'})
            if not members:
                if not coordinate_bulk:raise ValueError('Vælg mindst én adresse.')
                self.put('cards',dict(original,coordinate_review=pending))
                return {'id':original['id'],'count':0,'visits':0,'rows':original.get('addresses',[])}
            polygon=data.get('polygon')
            if automatic:
                expected=data.get('outline_expected')
                if expected and (expected!=preview['outline_expected'] or (polygon or [])!=preview['outline']):
                    raise ValueError('Grænseforslaget er ændret. Vælg Foreslå grænse, og kontrollér det nye forslag.')
                polygon=preview['outline']
                if not polygon:raise ValueError('Der kunne ikke tegnes en sikker automatisk grænse. Tegn grænsen manuelt.')
                changes=preview.get('outline_changes',[])
                if changes and (not expected or data.get('approve_neighbors') is not True):
                    raise ValueError('Godkend ændringerne af nabokortenes grænser, før du gemmer.')
                for change in changes:
                    neighbor=dict(self.require('cards',change['id']))
                    neighbor['geo_polygon']=change['polygon'];neighbor['geo_outline_source']='suggestion';neighbor['geo_updated']=stamp()
                    neighbor['front_revision']=True
                    self.put('cards',neighbor)
            ident=data.get('card_id')
            if ident:c=self.require('cards',ident)
            else:
                result=self._mutate('card.save',{'number':data.get('number'),'name':data.get('name',''),'area_id':data.get('area_id',''),'kind':data.get('kind','Ukendt'),'temporary':True,**({'planned':True} if data.get('planned') else {})})
                c=self.require('cards',result['id'])
            from geography import card_street_rows
            rows=card_street_rows(dict(c,geo_addresses=members,coordinate_review=pending),self.get('settings','config'))
            self._mutate('card.save',dict(c,temporary=False,addresses=rows,map_color=data.get('map_color',c.get('map_color','#477596'))),geographic=True)
            c=self.require('cards',c['id']);c['address_ids']=[a['id'] for a in members];c['geo_addresses']=members
            if 'auto_expected' not in data:
                c['geo_polygon']=valid_polygon(polygon,limit=5000) if polygon else enclosing_outline([[a['lng'],a['lat']] for a in members])
                c['geo_outline_source']='suggestion' if automatic or not polygon else 'manual'
            else:
                c['geo_polygon']=data['auto_expected']['polygon']
                # The imported export coordinates are provenance, not disposable
                # street-list rows; a DAR road-name correction must not erase them.
                if 'imported_addresses' in current:c['imported_addresses']=current['imported_addresses']
                if current.get('geo_outline_source') is not None:c['geo_outline_source']=current['geo_outline_source']
            if coordinate_bulk or original.get('coordinate_review'):
                c['coordinate_review']=pending
                c['imported_addresses']=original.get('imported_addresses',[])
            c['geo_updated']=stamp()
            if data.get('street_expected'):c['front_revision']=True
            self.put('cards',c)
            return {'id':c['id'],'count':len(members),'visits':sum(a['count'] for a in members),'rows':rows}
        if action=='geo.boundary':
            c=self.require('cards',data['card_id']);c['geo_polygon']=valid_polygon(data['polygon'],limit=5000);c['geo_outline_source']='manual';self.put('cards',c);return {}
        if action=='ignore.save':
            reason=text(data.get('reason'),200,True)
            bulk='address_ids' in data
            ids=data.get('address_ids') if bulk else [data.get('address_id')]
            if not isinstance(ids,list) or not 1<=len(ids)<=5000 or any(not isinstance(i,str) or not i for i in ids) or len(set(ids))!=len(ids):
                raise ValueError('Vælg mellem 1 og 5.000 forskellige adresser.')
            cards=self.all('cards')
            occupied_ids={ident for c in cards for ident in c.get('address_ids',[])}
            occupied_keys={address_key(a) for c in cards for a in c.get('geo_addresses',[])}
            ignored={i['address_id']:i for i in self.all('ignored')}
            addresses=[]
            for ident in ids:
                a=self.require('geo',ident)
                if a.get('entity')!='address' or a.get('retired'):raise ValueError('Vælg en aktiv adresse.')
                if ident in occupied_ids or address_key(a) in occupied_keys:
                    raise ValueError('Adressen ligger allerede på et kort. Fjern den fra kortets valg først.')
                if bulk and ident in ignored:raise ValueError('En adresse er allerede markeret Se bort fra. Opdatér valget.')
                addresses.append(a)
            now=stamp()
            for a in addresses:
                existing=ignored.get(a['id'])
                self.put('ignored',{'id':existing['id'] if existing else uuid.uuid4().hex,'address_id':a['id'],'label':a['label'],'reason':reason,'date':now})
            return {'count':len(addresses)} if bulk else {}
        raise ValueError('Ukendt geografisk handling.')
    def geo_retire(self,road,postcode,imported_ids,review=False):
        for old in self.all('geo'):
            if old.get('entity')=='address' and old.get('source') in ('DAR / Adressevælger','DAR / Datafordeleren') and old.get('road')==road and old.get('postcode')==postcode and old['id'] not in imported_ids:
                if review and not old.get('retired'):
                    self.put('geo',{'id':'change:'+old['id'],'entity':'address_change','kind':'retired','before':old,'after':dict(old,retired=True),'at':stamp()})
                elif not review:old['retired']=True;self.put('geo',old)
    def geo_preview_snapshot(self):
        # SQLite decodes private rows; retain unknown fields but exclude unrelated
        # modules and provider configuration/credentials from the calculation.
        with self.lock:
            rows={name:self.all(name) for name in ('geo','cards','ignored')}
            rows['geo']=[r for r in rows['geo'] if r.get('entity') in ('address','download')]
            revision=self.revision
        return GeoPreviewSnapshot(rows),revision

    def geo_preview(self,data):
        records=self.all('geo')
        all_addresses=[a for a in records if a.get('entity')=='address']
        mode=data.get('mode','ids')
        if mode=='polygon':
            polygon=valid_polygon(data.get('polygon'),limit=5000)
            selected=[a for a in all_addresses if not a.get('retired') and point_in_polygon([a['lng'],a['lat']],polygon)]
        elif mode=='range':
            road=text(data.get('road'),120,True);post=text(data.get('postcode'),4,True)
            in_number_range(data.get('from'),data.get('from'),data.get('to'),data.get('parity','all'))
            selected=[a for a in all_addresses if not a.get('retired') and a['road'].casefold()==road.casefold() and a['postcode']==post and in_number_range(a['number'],data.get('from'),data.get('to'),data.get('parity','all'))]
        elif mode=='street_lines':
            from street_suggestions import suggest
            result=suggest(self,data)
            if data.get('planning_only'):return result
            preview=self.geo_preview({'card_id':data.get('card_id'),'address_ids':result['address_ids'],'suggest_outline':True})
            return dict(preview,**{k:v for k,v in result.items() if k!='address_ids'})
        elif mode=='imported_points':
            card = self.require('cards', data.get('card_id'))
            selected, unmatched_points = imported_point_matches(card, all_addresses)
        elif mode=='ids':
            ids=data.get('address_ids',[])
            if not isinstance(ids,list) or len(ids)>10000:raise ValueError('For mange adresser.')
            lookup={a['id']:a for a in all_addresses}
            if any(i not in lookup for i in ids):raise ValueError('En valgt adresse findes ikke længere. Opdater kortdata.')
            selected=[lookup[i] for i in dict.fromkeys(ids)]
        else:raise ValueError('Ukendt adressevalg.')
        # Different import IDs for the same physical unit must never inflate counts.
        unique={}
        for a in sorted(selected,key=lambda a:not a.get('verified')):unique.setdefault(address_key(a),a)
        selected=list(unique.values());reserved=self.all('cards');owners={}
        for c in reserved:
            if c.get('archived'):continue
            if c['id']==data.get('card_id'):continue
            for a in c.get('geo_addresses',[]):owners[address_key(a)]=c
            for ident in c.get('address_ids',[]):owners[ident]=c
        ignored={i['address_id'] for i in self.all('ignored')};ignored_keys={address_key(a) for a in all_addresses if a['id'] in ignored};conflicts=[];excluded=[]
        for a in selected:
            c=owners.get(a['id']) or owners.get(address_key(a))
            if c:conflicts.append({'id':a['id'],'card_number':c['number'],'deleted':bool(c.get('_deleted_at'))})
            if a['id'] in ignored or address_key(a) in ignored_keys:excluded.append(a['id'])
        retired=[a['id'] for a in selected if a.get('retired')]
        result={'addresses':selected,'conflicts':conflicts,'ignored':excluded,'retired':retired,
                'visits':sum(a['count'] for a in selected),'rows':street_rows(selected)}
        if mode=='imported_points':
            result['unmatched_points'] = unmatched_points
        if mode=='range' or data.get('suggest_outline') is True:
            blocked={c['id'] for c in conflicts}|set(excluded)|set(retired)
            eligible=[a for a in selected if a['id'] not in blocked]
            neighbors=[c['geo_polygon'] for c in reserved if c['id']!=data.get('card_id')
                       and not c.get('archived') and len(c.get('geo_polygon') or [])>=3]
            outline,status=suggest_outline(eligible,all_addresses,neighbors)
            from outline_review import propose, expected
            review=propose(eligible,all_addresses,reserved,data.get('card_id'),outline,status)
            result.update(review,outline_expected=expected(eligible,all_addresses,reserved,review))
        else:
            result['outline']=enclosing_outline([[a['lng'],a['lat']] for a in selected]) if selected else []
        return result


class GeoPreviewSnapshot:
    """Private read-only input to the existing geometry and street-list code."""
    geo_preview=GeoStore.geo_preview

    def __init__(self,rows):
        self.__rows=rows

    def all(self,module):
        from copy import deepcopy
        return deepcopy(self.__rows[module])

    def require(self,module,ident):
        item=next((r for r in self.all(module) if r['id']==ident and not r.get('_deleted_at')),None)
        if item is None:raise ValueError('Posten findes ikke længere. Opdater siden.')
        return item
