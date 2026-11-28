"""Developer-only probe for Overture public address data. Never touches the LTM DB.

For a live probe, use a separate environment with the official overturemaps CLI.
Only a public WGS84 bounding box is passed to the provider.
"""
import argparse
import collections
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


def inspect_geojson(path,bbox):
    path=Path(path)
    if path.stat().st_size>MAX_BYTES:
        raise ValueError('Probe response exceeds 32 MiB; select a smaller area.')
    with path.open(encoding='utf-8-sig') as stream:
        data=json.load(stream)
    if not isinstance(data,dict) or data.get('type')!='FeatureCollection' or not isinstance(data.get('features'),list):
        raise ValueError('Expected GeoJSON FeatureCollection.')
    features=data['features']
    if len(features)>MAX_RECORDS:
        raise ValueError('Too many features; select a smaller area.')
    records={}; conflicts=set(); rejected=collections.Counter()
    for feature in features:
        try:
            row=normalize(feature,bbox)
        except (ValueError,TypeError,OverflowError) as e:
            rejected[str(e)]+=1
            continue
        ident=row['source_id']
        if ident in conflicts:
            continue
        if ident in records and records[ident]!=row:
            conflicts.add(ident)
            records.pop(ident)
        else:
            records[ident]=row
    values=list(records.values())
    # Keep different Overture IDs separate; possible address duplicates are
    # counted, not merged on a guessed street/postcode identity.
    keys=collections.Counter(tuple(row[k].casefold() for k in ('country','city','postcode','road','number','unit')) for row in values)
    return {
        'received':len(features),'accepted':len(values),'rejected':dict(rejected),
        'conflicting_source_ids':len(conflicts),
        'possible_duplicate_addresses':sum(v-1 for v in keys.values() if v>1),
        'countries':dict(collections.Counter(r['country'] for r in values)),
        'without_postcode':sum(not r['postcode'] for r in values),
        'with_units':sum(bool(r['unit']) for r in values),
        'source_datasets':sorted({p['dataset'] for r in values for p in r['provenance'] if p.get('dataset')}),
        'license_values':sorted({p['license'] for r in values for p in r['provenance'] if p.get('license')}),
        'complete':False,  # Never establish completeness/retirement from a probe.
        'database_writes':0,
    }


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--bbox',required=True,type=bbox_value)
    parser.add_argument('--file',type=Path,help='Inspect an existing Overture GeoJSON instead of fetching.')
    args=parser.parse_args()
    if args.file:
        report=inspect_geojson(args.file,args.bbox)
    else:
        with tempfile.TemporaryDirectory(prefix='ltm-overture-probe-') as tmp:
            path=Path(tmp)/'addresses.geojson'
            bbox=','.join(map(str,args.bbox))
            subprocess.run(['overturemaps','download','--bbox='+bbox,'-f','geojson','--type=address','-o',str(path)],
                           check=True,timeout=180)
            report=inspect_geojson(path,args.bbox)
    print(json.dumps(report,ensure_ascii=False,indent=2))
    if not report['accepted']:
        raise SystemExit(2)


if __name__=='__main__':
    main()
