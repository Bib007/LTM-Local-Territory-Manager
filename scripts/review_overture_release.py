"""Developer-only release discovery and public sample audit; never opens LTM data.

A report is evidence for human review, not permission to activate a release.
Only the exact approved source registry and REVIEWED_RELEASE in application
code control real address downloads.
"""
import argparse
from collections import Counter
from datetime import date
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import urllib.request

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'distrikt/app'))
from overture_licenses import REVIEWED_RELEASE, REGISTRY_VERSION, SOURCES, policies
from overture_preview import normalize, bbox_value, MAX_BYTES, MAX_RECORDS

CATALOG='https://stac.overturemaps.org/catalog.json'
# Small fixed public city samples; never a user's district or address list.
# Coordinates deliberately cover only a small area around each city.
SAMPLES={
 ("TW","tw/hsq/regionwide"):(121.013,24.828),
 ("TW","tw/yun/regionwide"):(120.542,23.711),
 ("TW","tw/ttt/regionwide"):(121.146,22.755),
 ("TW","tw/kin/regionwide"):(118.317,24.431),
 ("TW","tw/pen/regionwide"):(119.574,23.57),
 ("PL","pl/pomorskie"):(18.646,54.351),
 ("PL","pl/dolnoslaskie"):(17.033,51.11),
 ("PL","pl/wielkopolskie"):(16.932,52.408),
 ("PL","pl/lodzkie"):(19.457,51.76),
 ("PL","pl/slaskie"):(19.022,50.259),
 ("PL","pl/lubelskie"):(22.567,51.247),
 ("PL","pl/podlaskie"):(23.159,53.132),
 ("PL","pl/zachodniopomorskie"):(14.552,53.428),
 ("PL","pl/swietokrzyskie"):(20.628,50.872),
 ("PL","pl/podkarpackie"):(22.004,50.041),
 ("PL","pl/opolskie"):(17.925,50.668),
 ("PL","pl/warminsko-mazurskie"):(20.486,53.779),
 ("PL","pl/lubuskie"):(15.505,51.939),
 ("PL","pl/kujawsko-pomorskie"):(18.006,53.123),
 ("TW","tw/nwt/regionwide"):(121.465,25.012),
 ("TW","tw/tao/regionwide"):(121.309,24.992),
 ("TW","tw/hsz/regionwide"):(120.969,24.804),
 ("TW","tw/tnn/regionwide"):(120.204,22.995),
 ("TW","tw/khh/regionwide"):(120.302,22.63),
 ("TW","tw/txg/regionwide"):(120.684,24.143),
 ("TW","tw/kee/regionwide"):(121.744,25.129),
 ("TW","tw/cha/regionwide"):(120.542,24.079),
 ("TW","tw/hua/regionwide"):(121.606,23.976),
 ("TW","tw/pif/regionwide"):(120.488,22.676),
 ("TW","tw/mia/regionwide-zh"):(120.821,24.56),
 ("ES","es/countrywide"):(-3.70,40.42),
 ("US","us/ca/san_francisco"):(-122.42,37.77),
 ("US","us/ca/san_diego"):(-117.16,32.72),
 ("DE","de/sl/statewide"):(6.99,49.24),
 ("US","National Address Database"):(-122.33,47.61),
 ("PL","pl/mazowieckie"):(21.01,52.23),
 ("PL","pl/malopolskie"):(19.94,50.06),
 ("DE","de/hb/statewide"):(8.8,53.08),
 ("DE","de/ni/statewide"):(9.74,52.37),
 ("DE","de/sh/statewide"):(10.14,54.32),
 ("DE","de/mv/statewide"):(12.14,54.09),
 ("DE","de/hh/statewide"):(10,53.55),
 ("DE","de/bw/statewide"):(9.18,48.78),
 ("DE","de/sn/statewide"):(13.74,51.05),
 ("DE","de/th/statewide"):(11.03,50.98),
 ("DE","de/rp/statewide"):(8.27,50),
 ("DE","de/st/statewide"):(11.63,52.13),
 ("CA","ca/qc/province"):(-73.57,45.5),
 ("AT","at/countrywide"):(16.37,48.21),
 ("LT","lt/countrywide"):(25.28,54.69),
 ("PT","pt/countrywide"):(-9.14,38.72),
 ("CO","co/countrywide"):(-74.08,4.65),
 ('NL','BAG Light'):(4.890,52.370),
 ('SK','sk/countrywide'):(17.108,48.148),
 ('LU','lu/countrywide'):(6.131,49.611),
 ('DE','de/berlin'):(13.405,52.520),
 ('DE','de/he/statewide'):(8.682,50.111),
 ('DE','de/nw/statewide'):(6.960,50.938),
 ('DE','de/bb/statewide'):(13.635,52.770),
 ('FI','fi/countrywide-fi'):(24.938,60.170),
 ('BE','be/bru/bosa-region-brussels-fr'):(4.352,50.847),
 ('BE','be/vlg/bosa-region-flanders-nl'):(3.722,51.054),
 ('BE','be/wal/bosa-region-wallonia-fr'):(5.575,50.633),
 ('IT','it/countrywide'):(12.485,41.893),
 ('TW','tw/tpe/regionwide'):(121.550,25.042),
 ('NZ','nz/countrywide'):(174.776,-41.290),
 ('CZ','ČÚZK'):(14.421,50.087),
 ('LV','lv/countrywide'):(24.108,56.950),
 ('NO','no/countrywide'):(10.752,59.913),
}


def release_key(value):
    if not isinstance(value,str) or not re.fullmatch(r'[0-9]{4}-[0-9]{2}-[0-9]{2}\.[0-9]{1,3}',value):
        raise ValueError('Invalid Overture release identifier')
    day,revision=value.split('.')
    return date.fromisoformat(day),int(revision)


def latest_release(opener=urllib.request.urlopen):
    request=urllib.request.Request(CATALOG,headers={'Accept':'application/json','User-Agent':'LTM release review'})
    with opener(request,timeout=30) as response:
        raw=response.read(2*1024*1024+1)
    if len(raw)>2*1024*1024:raise ValueError('STAC catalog exceeds limit')
    catalog=json.loads(raw)
    if not isinstance(catalog,dict):raise ValueError('Invalid STAC catalog')
    latest=catalog.get('latest')
    release_key(latest)
    return latest


def discovery(latest, approved=REVIEWED_RELEASE):
    return {'latest':latest,'approved':approved,'registry_version':REGISTRY_VERSION,
            'new_release':release_key(latest)>release_key(approved),
            'catalog_older':release_key(latest)<release_key(approved)}


def sample_bounds(center):
    x,y=center
    return bbox_value(','.join(str(round(v,6)) for v in (x-.005,y-.005,x+.005,y+.005)))


def summarize(features,bbox,expected):
    if not isinstance(features,list) or len(features)>MAX_RECORDS:raise ValueError('Invalid sample feature count')
    counts=Counter();unknown=Counter();valid=0;rejected=0;approved=0;expected_count=0
    for feature in features:
        try:row=normalize(feature,bbox)
        except (ValueError,TypeError,OverflowError):
            rejected+=1;continue
        valid+=1
        country=row['country'];provenance=row['provenance']
        observed={(country,p.get('dataset',''),p.get('license','')) for p in provenance}
        if not observed:observed={(country,'','')}
        for key in observed:
            counts[key]+=1
            source=SOURCES.get(key[:2])
            if not source or source.license_id!=key[2]:unknown[key]+=1
        accepted=policies(provenance,country)
        if accepted:
            approved+=1
            if (expected[0],expected[1],SOURCES[expected].license_id) in observed:expected_count+=1
    def rows(counter):
        return [{'country':k[0],'dataset':k[1],'license':k[2],'count':v} for k,v in sorted(counter.items())]
    return {'received':len(features),'valid':valid,'rejected':rejected,'approved_records':approved,
            'expected_source_records':expected_count,'source_metadata':rows(counts),'unknown_metadata':rows(unknown),
            'needs_review':not expected_count or bool(unknown) or bool(rejected)}


def audit(release,runner=subprocess.run):
    release_key(release)
    if set(SOURCES)!=set(SAMPLES):raise ValueError('Every approved source needs a public sample')
    samples=[]
    for expected,center in sorted(SAMPLES.items()):
        bbox=sample_bounds(center)
        result={'country':expected[0],'dataset':expected[1],'expected_license':SOURCES[expected].license_id}
        try:
            with tempfile.TemporaryDirectory(prefix='ltm-overture-review-') as work:
                path=Path(work)/'addresses.geojson'
                runner(['overturemaps','download','--release',release,'--bbox='+','.join(map(str,bbox)),
                        '-f','geojson','--type=address','-o',str(path)],check=True,timeout=90,
                       stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
                if path.stat().st_size>MAX_BYTES:raise ValueError('Sample exceeds limit')
                data=json.loads(path.read_text(encoding='utf-8-sig'))
                if not isinstance(data,dict) or data.get('type')!='FeatureCollection':raise ValueError('Invalid sample format')
                result.update(summarize(data.get('features'),bbox,expected))
        except (OSError,ValueError,TypeError,subprocess.SubprocessError):
            result.update(error='Sample unavailable or invalid',needs_review=True)
        samples.append(result)
        print(f'{expected[0]} / {expected[1]}: '+('review needed' if result['needs_review'] else 'expected source observed'),file=sys.stderr)
    return {'candidate':release,'approved_release':REVIEWED_RELEASE,'registry_version':REGISTRY_VERSION,
            'sample_count':len(samples),'flagged_samples':sum(s['needs_review'] for s in samples),
            'samples':samples,'activation_allowed':False,'database_writes':0}


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--candidate',help='Audit this explicitly named release, without activating it')
    p.add_argument('--output',type=Path)
    args=p.parse_args()
    if args.candidate:report=audit(args.candidate)
    else:
        report=discovery(latest_release())
        output=os.environ.get('GITHUB_OUTPUT')
        if output:
            with open(output,'a',encoding='utf-8') as f:
                f.write('latest='+report['latest']+'\nnew_release='+str(report['new_release']).lower()+'\n')
    raw=json.dumps(report,ensure_ascii=False,indent=2)
    if args.output:args.output.write_text(raw+'\n',encoding='utf-8')
    print(raw)
    if report.get('catalog_older'):raise SystemExit('Official catalog is older than the approved release; review required')


if __name__=='__main__':main()
