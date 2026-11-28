import collections
import importlib.util
import sys
import threading
import json
import math
from pathlib import Path
import re
import subprocess
import tempfile

MAX_BYTES = 32 * 1024 * 1024
MAX_RECORDS = 20000


def bbox_value(raw):
    values = [float(x) for x in raw.split(',')]
    if len(values) != 4 or not all(math.isfinite(x) for x in values):
        raise ValueError('Expected west,south,east,north.')
    w,s,e,n = values
    if not (-180 <= w < e <= 180 and -90 <= s < n <= 90):
        raise ValueError('Invalid or antimeridian-crossing WGS84 bbox.')
    if e-w > .1 or n-s > .1 or (e-w)*(n-s)*111.32**2 > 25:
        raise ValueError('Probe limited to a small public area (at most 25 km²).')
    return values


def field(props, name, limit=250):
    value = props.get(name)
    if value is None:
        return ''
    if not isinstance(value,str) or len(value)>limit or any(ord(c)<32 or ord(c)==127 for c in value):
        raise ValueError('Invalid address field: '+name)
    return value.strip()


def normalize(feature, bbox):
    if not isinstance(feature,dict) or feature.get('type')!='Feature':
        raise ValueError('Expected a GeoJSON feature.')
    props = feature.get('properties')
    geom = feature.get('geometry')
    if not isinstance(props,dict) or not isinstance(geom,dict) or geom.get('type')!='Point':
        raise ValueError('Expected an address Point.')
    if props.get('theme','addresses')!='addresses' or props.get('type','address')!='address':
        raise ValueError('Not an Overture address.')
    point=geom.get('coordinates')
    if not isinstance(point,list) or len(point)!=2 or any(type(v) not in (int,float) or not math.isfinite(v) for v in point):
        raise ValueError('Invalid WGS84 point.')
    lng,lat=point
    w,s,e,n=bbox
    if not (w<=lng<=e and s<=lat<=n):
        raise ValueError('Point outside requested bounds.')
    ident=feature.get('id') or props.get('id')
    if not isinstance(ident,str) or not ident.strip() or len(ident)>160 or any(ord(c)<32 for c in ident):
        raise ValueError('Missing source identifier.')
    country=field(props,'country',2).upper()
    if not re.fullmatch(r'[A-Z]{2}',country):
        raise ValueError('Missing country code.')
    street,number=field(props,'street'),field(props,'number',100)
    if not street or not number:
        raise ValueError('Missing street or house number; no address is invented.')
    sources=props.get('sources') or []
    if not isinstance(sources,list) or any(not isinstance(v,dict) for v in sources):
        raise ValueError('Invalid source metadata.')
    provenance=[{k:field(v,k,1000) for k in ('dataset','license','record_id','update_time') if v.get(k) is not None}
                for v in sources]
    return dict(source='Overture Maps',source_id=ident,country=country,road=street,number=number,
                postcode=field(props,'postcode',40),city=field(props,'postal_city'),
                unit=field(props,'unit',100),address_levels=props.get('address_levels') or [],
                lng=lng,lat=lat,provenance=provenance,version=props.get('version'))


# First preview deliberately supports only explicitly CC0-licensed records.
LOCK=threading.Lock()

def licensed(row):
    sources=row['provenance']
    return bool(sources) and all(p.get('dataset') and p.get('license')=='CC0-1.0' for p in sources)

def parse_preview(path,bbox):
    path=Path(path)
    if path.stat().st_size>MAX_BYTES:
        raise ValueError('Overture-resultatet er for stort. Vælg et mindre område.')
    with path.open(encoding='utf-8-sig') as stream:
        data=json.load(stream)
    if not isinstance(data,dict) or data.get('type')!='FeatureCollection' or not isinstance(data.get('features'),list):
        raise ValueError('Ugyldigt Overture-svar.')
    features=data['features']
    if len(features)>MAX_RECORDS:raise ValueError('For mange adresser. Vælg et mindre område.')
    rows={};conflicts=set();rejected=0;restricted=0;licenses=collections.Counter()
    for feature in features:
        try:row=normalize(feature,bbox)
        except (ValueError,TypeError,OverflowError):
            rejected+=1;continue
        ident=row['source_id']
        if not licensed(row):
            restricted+=1
            for label in {p.get('license') or 'unknown' for p in row['provenance']} or {'unknown'}:licenses[label]+=1
            # If the same identity has mixed licenses, do not export it.
            conflicts.add(ident);rows.pop(ident,None);continue
        if ident in conflicts:continue
        if ident in rows and rows[ident]!=row:
            conflicts.add(ident);rows.pop(ident);continue
        rows[ident]=row
    values=list(rows.values())
    keys=collections.Counter(tuple(row[k].casefold() for k in ('country','city','postcode','road','number','unit')) for row in values)
    return {'received':len(features),'accepted':len(values),'rejected':rejected,
            'restricted':restricted,'restricted_licenses':dict(licenses),
            'possible_duplicates':sum(v-1 for v in keys.values() if v>1),
            'sources':sorted({p['dataset'] for row in values for p in row['provenance']}),
            'database_writes':0,'complete':False,'sample':values[:20],
            'geojson':{'type':'FeatureCollection','features':[
              {'type':'Feature','id':row['source_id'],'geometry':{'type':'Point','coordinates':[row['lng'],row['lat']]},
               'properties':{k:v for k,v in row.items() if k not in ('lng','lat')}} for row in values]}}

def worker(args):
    if len(args)!=2:raise ValueError('Invalid Overture worker arguments.')
    bbox=bbox_value(args[0])
    path=Path(args[1])
    # The parent provides a private temporary output file path.
    from overturemaps.cli import cli
    cli.main(args=['download','--bbox='+','.join(map(str,bbox)),'-f','geojson','--type=address','-o',str(path)],standalone_mode=False)

def available():
    try:return importlib.util.find_spec('overturemaps') is not None
    except (ImportError,ValueError):return False

def download_preview(raw_bbox):
    if not isinstance(raw_bbox,str) or len(raw_bbox)>160:
        raise ValueError('Angiv vest,syd,øst,nord i WGS84.')
    try:bbox=bbox_value(raw_bbox)
    except (ValueError,OverflowError):raise ValueError('Vælg et lille gyldigt WGS84-udsnit (maks. 25 km²).') from None
    if not available():raise ValueError('Overture-klienten er ikke installeret i denne version.')
    if not LOCK.acquire(blocking=False):raise ValueError('En Overture-hentning kører allerede.')
    try:
        with tempfile.TemporaryDirectory(prefix='ltm-overture-') as tmp:
            path=Path(tmp)/'addresses.geojson'
            cmd=[sys.executable,'--ltm-overture-download'] if getattr(sys,'frozen',False) else [sys.executable,str(Path(__file__).resolve()),'--worker']
            try:subprocess.run(cmd+[','.join(map(str,bbox)),str(path)],check=True,timeout=120,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
            except (subprocess.SubprocessError,OSError):raise ValueError('Overture-hentningen mislykkedes eller tog for lang tid. Ingen lokale data er ændret.') from None
            return parse_preview(path,bbox)
    finally:LOCK.release()

if __name__=='__main__' and len(sys.argv)>1 and sys.argv[1]=='--worker':
    worker(sys.argv[2:])
