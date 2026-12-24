import collections
import importlib.util
import os
import sys
import threading
import time
import json
import math
from pathlib import Path
import re
import subprocess
import tempfile
import urllib.parse
import urllib.request

from overture_licenses import REGISTRY_VERSION, REVIEWED_RELEASE, notices
from postcode import SourceTransient
from ui_errors import UIError

MAX_BYTES = 32 * 1024 * 1024
MAX_RECORDS = 20000
WORKER_BUDGET = 120
WORKER_BACKOFF = (2, 8)
TRANSIENT_FAILURES = {'OV-NET', 'OV-TIMEOUT', 'OV-SOURCE-TEMP'}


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


def locality(props):
    levels=props.get('address_levels') or []
    if not isinstance(levels,list):return ''
    # Overture levels are ordered from broad to narrow. Preserve the full
    # sub-country path, rather than guessing that the last level is a city.
    names=[field(level,'value',120) for level in levels if isinstance(level,dict)]
    return ' / '.join(v for v in names if v)[:120]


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
                postcode=field(props,'postcode',40),city=field(props,'postal_city') or locality(props),
                unit=field(props,'unit',100),address_levels=props.get('address_levels') or [],
                lng=lng,lat=lat,provenance=provenance,version=props.get('version'),
                overture_release=REVIEWED_RELEASE)


LOCK=threading.Lock()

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
    restricted_sources=collections.Counter()
    for feature in features:
        try:row=normalize(feature,bbox)
        except (ValueError,TypeError,OverflowError):
            rejected+=1;continue
        ident=row['source_id']
        source_notices = notices(row['provenance'], row['country'])
        if source_notices is None:
            restricted+=1
            provenance={(p.get('dataset') or '',p.get('license') or '') for p in row['provenance']}
            for dataset,license_id in provenance or {('','')}:
                restricted_sources[row['country'],dataset,license_id]+=1
            for label in {p.get('license') or 'unknown' for p in row['provenance']} or {'unknown'}:licenses[label]+=1
            # If the same identity has mixed licenses, do not export it.
            conflicts.add(ident);rows.pop(ident,None);continue
        row['source_notices'] = source_notices
        if ident in conflicts:continue
        if ident in rows and rows[ident]!=row:
            conflicts.add(ident);rows.pop(ident);continue
        rows[ident]=row
    values=list(rows.values())
    keys=collections.Counter(tuple(row[k].casefold() for k in ('country','city','postcode','road','number','unit')) for row in values)
    source_summary=[{'country':key[0],'dataset':key[1],'license':key[2],'count':count}
                    for key,count in restricted_sources.most_common(20)]
    return {'overture_release':REVIEWED_RELEASE,'registry_version':REGISTRY_VERSION,
            'restricted_sources':source_summary,'received':len(features),'accepted':len(values),'rejected':rejected,
            'restricted':restricted,'restricted_licenses':dict(licenses),
            'possible_duplicates':sum(v-1 for v in keys.values() if v>1),
            'sources':sorted({p['dataset'] for row in values for p in row['provenance']}),
            'database_writes':0,'complete':False,'sample':values[:20],
            'source_notices':sorted({note for row in values for note in row['source_notices']}),
            'geojson':{'type':'FeatureCollection','features':[
              {'type':'Feature','id':row['source_id'],'geometry':{'type':'Point','coordinates':[row['lng'],row['lat']]},
               'properties':{k:v for k,v in row.items() if k not in ('lng','lat')}} for row in values]}}

def check_client():
    import ssl

    import certifi
    from overturemaps import core
    from overturemaps.cli import download

    context = ssl.create_default_context(cafile=certifi.where())
    if not context.cert_store_stats()['x509_ca'] or not any(
        option.name == 'release' for option in download.params
    ) or not callable(core.fs.S3FileSystem):
        raise RuntimeError('Incomplete Overture client bundle.')
    print('Overture client and CA bundle available.')


def s3_proxy():
    # The Arrow native client does not inherit urllib's HTTPS proxy. Use the
    # same configured HTTPS proxy as the STAC request, but honor NO_PROXY.
    host='overturemaps-us-west-2.s3.us-west-2.amazonaws.com'
    if urllib.request.proxy_bypass(host):return None
    proxy=urllib.request.getproxies().get('https')
    if not proxy:return None
    try:parts=urllib.parse.urlsplit(proxy)
    except ValueError:return None
    return proxy if parts.scheme in ('http','https') and parts.hostname else None


def worker(args):
    if len(args)!=2:raise ValueError('Invalid Overture worker arguments.')
    bbox=bbox_value(args[0])
    path=Path(args[1])
    # Finder-launched frozen apps cannot rely on build-host CA paths.
    # Trust the bundled CA store explicitly, including Arrow's native S3 client.
    import certifi
    import ssl
    ca=certifi.where()
    context=ssl.create_default_context(cafile=ca)
    if context.cert_store_stats()['x509_ca']<1 or context.verify_mode!=ssl.CERT_REQUIRED:
        raise RuntimeError('OVERTURE-CA')
    os.environ['SSL_CERT_FILE']=ca
    os.environ['AWS_CA_BUNDLE']=ca
    os.environ['REQUESTS_CA_BUNDLE']=ca
    from overturemaps import core
    from overturemaps.cli import cli
    native_fs=core.fs
    proxy=s3_proxy()
    class TrustedFilesystem:
        def __getattr__(self,name):
            return getattr(native_fs,name)
        def S3FileSystem(self,*args,**kwargs):
            kwargs['tls_ca_file_path']=ca
            if proxy and kwargs.get('proxy_options') is None:kwargs['proxy_options']=proxy
            return native_fs.S3FileSystem(*args,**kwargs)
    # Scope the adapter to this dedicated worker and Overture's filesystem usage.
    core.fs=TrustedFilesystem()
    try:
        cli.main(args=['download','--bbox='+','.join(map(str,bbox)),'-f','geojson','--type=address','--release',REVIEWED_RELEASE,'-o',str(path)],standalone_mode=False)
    finally:
        core.fs=native_fs

def available():
    try:return importlib.util.find_spec('overturemaps') is not None
    except (ImportError,ValueError):return False

def failure_code(returncode,diagnostic):
    message=diagnostic.casefold()
    if 'overture-ca' in message or any(word in message for word in ('certificate','ssl peer','ssl connect','tls handshake','curlcode: 60','curlcode: 77')):
        return 'OV-TLS'
    if any(word in message for word in ('modulenotfounderror','importerror','library not loaded','symbol not found','dlopen','no module named')):
        return 'OV-PACKAGE'
    if any(word in message for word in ('could not resolve','name resolution','nodename nor servname','network is unreachable','failed to connect','connection refused','connection reset','curlcode: 6','curlcode: 7')):
        return 'OV-NET'
    if any(word in message for word in ('timed out','timeout','curlcode: 28')):
        return 'OV-TIMEOUT'
    if any(word in message for word in ('accessdenied','access_denied','access denied','403 forbidden')):
        return 'OV-SOURCE'
    if (re.search(r'\bhttp(?: error| status(?: code)?| response code)?[ :=]+(?:429|500|502|503|504)\b',message)
            or any(word in message for word in ('throttling','slowdown','slow_down','slow down','service unavailable',
                                                'service_unavailable','internal_failure'))):
        return 'OV-SOURCE-TEMP'
    if returncode is not None and returncode<0:return 'OV-WORKER-SIGNAL'
    return 'OV-WORKER'

class OvertureTransient(UIError,SourceTransient):
    def __init__(self,key,**params):
        super().__init__(key,**params)
        self.retry_after=15


def worker_failure(code):
    # Preserve the structured UI error and tell a boundary job that source
    # trouble can be retried later, rather than mislabeling it as invalid data.
    error_type=OvertureTransient if code in TRANSIENT_FAILURES else UIError
    return error_type('Overture-hentningen mislykkedes ({code}). Ingen lokale data er ændret.',code=code)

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
            env=os.environ.copy()
            if getattr(sys,'frozen',False):env['PYINSTALLER_RESET_ENVIRONMENT']='1'
            args=cmd+[','.join(map(str,bbox)),str(path)]
            deadline=time.monotonic()+WORKER_BUDGET
            for attempt in range(len(WORKER_BACKOFF)+1):
                path.unlink(missing_ok=True)
                # Diagnostics are private; only controlled reason codes leave the worker.
                with tempfile.TemporaryFile() as diagnostic:
                    try:
                        result=subprocess.run(args,check=False,timeout=max(0.1,deadline-time.monotonic()),
                                              stdin=subprocess.DEVNULL,stdout=diagnostic,stderr=diagnostic,env=env)
                    except subprocess.TimeoutExpired:raise worker_failure('OV-TIMEOUT') from None
                    except OSError:raise worker_failure('OV-START') from None
                    if not result.returncode:
                        if not path.is_file():raise worker_failure('OV-NO-RESULT')
                        return parse_preview(path,bbox)
                    diagnostic.seek(max(0,diagnostic.tell()-16384))
                    code=failure_code(result.returncode,diagnostic.read(16384).decode('utf-8','replace'))
                # Retry only temporary read failures and allow the public source
                # time to recover. Keep the original overall deadline.
                if attempt>=len(WORKER_BACKOFF) or code not in TRANSIENT_FAILURES:
                    raise worker_failure(code) from None
                delay=WORKER_BACKOFF[attempt]
                if deadline-time.monotonic()<delay+3:raise worker_failure(code) from None
                time.sleep(delay)
    finally:LOCK.release()

if __name__=='__main__':
    if sys.argv[1:] == ['--check-client']:
        check_client()
    elif len(sys.argv)>1 and sys.argv[1]=='--worker':
        worker(sys.argv[2:])
