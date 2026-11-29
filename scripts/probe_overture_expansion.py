"""Inspect candidate source metadata on fixed public samples, without enabling any source."""
import json
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import subprocess
import tempfile

from review_overture_release import REVIEWED_RELEASE, MAX_BYTES, MAX_RECORDS, normalize, sample_bounds

# Fixed, small public samples: country/region and approximate city centre.
SAMPLES = {
    'US Chicago':(-87.63,41.88), 'US Dallas':(-96.80,32.78), 'US Houston':(-95.37,29.76),
    'US San Francisco':(-122.42,37.77), 'US Los Angeles':(-118.25,34.05),
    'US San Diego':(-117.16,32.72), 'US Sacramento':(-121.49,38.58),
    'US Denver':(-104.99,39.74), 'US Phoenix':(-112.07,33.45),
    'US Atlanta':(-84.39,33.75), 'US Miami':(-80.19,25.76),
    'US Philadelphia':(-75.16,39.95), 'US Detroit':(-83.05,42.33),
    'US Minneapolis':(-93.27,44.98), 'US Portland':(-122.68,45.52),
    'US Salt Lake City':(-111.89,40.76), 'US Honolulu':(-157.86,21.31),
    'US Anchorage':(-149.90,61.22), 'US Nashville':(-86.78,36.16),
    'US St Louis':(-90.20,38.63), 'US Baltimore':(-76.61,39.29),
    'US Charlotte':(-80.84,35.23), 'US Indianapolis':(-86.16,39.77),
    'US Columbus':(-83.00,39.96),

    'FR Paris':(2.35,48.86), 'FR Lyon':(4.84,45.76), 'ES Madrid':(-3.70,40.42),
    'ES Barcelona':(2.17,41.39), 'PT Lisbon':(-9.14,38.72), 'PT Porto':(-8.61,41.15),
    'PL Warsaw':(21.01,52.23), 'PL Krakow':(19.94,50.06), 'LT Vilnius':(25.28,54.69),
    'CL Santiago':(-70.65,-33.45), 'CO Bogota':(-74.08,4.65),
    'AT Vienna':(16.37,48.21), 'SI Ljubljana':(14.51,46.05),
    'DE Hamburg':(10.00,53.55), 'DE Munich':(11.58,48.14), 'DE Stuttgart':(9.18,48.78),
    'DE Dresden':(13.74,51.05), 'DE Hannover':(9.74,52.37), 'DE Bremen':(8.80,53.08),
    'DE Kiel':(10.14,54.32), 'DE Rostock':(12.14,54.09), 'DE Magdeburg':(11.63,52.13),
    'DE Erfurt':(11.03,50.98), 'DE Mainz':(8.27,50.00), 'DE Saarbrucken':(6.99,49.24),
    'US Boston':(-71.06,42.36), 'US New York':(-74.00,40.72),
    'US Seattle':(-122.33,47.61), 'CA Toronto':(-79.38,43.65), 'CA Montreal':(-73.57,45.50),
    'CA Vancouver':(-123.12,49.28), 'EE Tallinn':(24.75,59.44),
    'BR Sao Paulo':(-46.63,-23.55), 'IS Reykjavik':(-21.94,64.14),
    'JP Tokyo':(139.76,35.68), 'NC Noumea':(166.45,-22.27),
}


# Next batch only; keep previous samples for reproducible historical probes.
NEXT_SAMPLES = {
    'PL Gdansk':(18.646,54.351),'PL Wroclaw':(17.033,51.110),'PL Poznan':(16.932,52.408),
    'PL Lodz':(19.457,51.760),'PL Katowice':(19.022,50.259),'PL Lublin':(22.567,51.247),
    'PL Bialystok':(23.159,53.132),'PL Szczecin':(14.552,53.428),'PL Kielce':(20.628,50.872),
    'PL Rzeszow':(22.004,50.041),'PL Opole':(17.925,50.668),'PL Olsztyn':(20.486,53.779),
    'PL Zielona Gora':(15.505,51.939),'PL Bydgoszcz':(18.006,53.123),
    'TW New Taipei':(121.465,25.012),'TW Taoyuan':(121.309,24.992),'TW Hsinchu':(120.969,24.804),
    'TW Tainan':(120.204,22.995),'TW Kaohsiung':(120.302,22.630),'TW Taichung':(120.684,24.143),
    'TW Keelung':(121.744,25.129),'TW Changhua':(120.542,24.079),'TW Hualien':(121.606,23.976),
    'TW Chiayi':(120.450,23.480),'TW Nantou':(120.685,23.910),'TW Pingtung':(120.488,22.676),
    'TW Yilan':(121.753,24.756),'TW Miaoli':(120.821,24.560),
    'CA Whitehorse':(-135.057,60.721),'HR Zagreb':(15.977,45.813),'CH Bern':(7.447,46.948),
    'HK Kowloon':(114.169,22.319),'SG Singapore':(103.851,1.290),
    'FO Torshavn':(-6.771,62.011),'GL Nuuk':(-51.740,64.176),'AU Sydney':(151.208,-33.868),
    'RS Belgrade':(20.457,44.815),'UY Montevideo':(-56.164,-34.901),'MX Mexico City':(-99.133,19.432),
    'LI Vaduz':(9.522,47.142),
}

# Further candidates: retry previously empty regions and identify explicit
# open source IDs. This does not change the production licence registry.
FOLLOWUP_SAMPLES = {
    'TW Chiayi east':(120.462,23.483), 'TW Nantou north':(120.676,23.919),
    'TW Yilan east':(121.767,24.756), 'TW Hsinchu county Zhubei':(121.013,24.828),
    'TW Yunlin Douliu':(120.542,23.711), 'TW Taitung':(121.146,22.755),
    'TW Kinmen Jincheng':(118.317,24.431), 'TW Penghu Magong':(119.574,23.570),
    'CL Valparaiso':(-71.616,-33.047), 'CL Concepcion':(-73.049,-36.827),
    'SI Maribor':(15.646,46.558), 'SI Koper':(13.730,45.545),
    'FR Marseille':(5.381,43.299), 'FR Lille':(3.063,50.634),
    'FR Bordeaux':(-0.580,44.837), 'FR Nantes':(-1.553,47.218),
    'JP Tokyo residential':(139.687,35.705), 'JP Osaka':(135.502,34.693),
    'JP Sapporo':(141.354,43.061), 'JP Fukuoka':(130.401,33.590),
    'DE Augsburg':(10.898,48.365), 'DE Nuremberg':(11.081,49.453),
    'US Austin':(-97.743,30.267), 'US Raleigh':(-78.639,35.780),
    'US Kansas City':(-94.578,39.100), 'US Pittsburgh':(-79.996,40.441),
    'US Boise':(-116.203,43.615), 'US Las Vegas':(-115.137,36.170),
    'US Jacksonville':(-81.655,30.332), 'US Tampa':(-82.457,27.950),
    'CA Calgary':(-114.071,51.044), 'CA Ottawa':(-75.697,45.421),
    'BR Rio de Janeiro':(-43.209,-22.903), 'BR Brasilia':(-47.882,-15.794),
    'EE Tartu':(26.729,58.377), 'IS Akureyri':(-18.091,65.683),
}


def probe(item):
    label,center=item
    bbox=sample_bounds(center)
    result={'sample':label,'center':center,'release':REVIEWED_RELEASE}
    try:
        with tempfile.TemporaryDirectory(prefix='ltm-overture-expansion-') as tmp:
            path=Path(tmp)/'sample.geojson'
            subprocess.run(['overturemaps','download','--release',REVIEWED_RELEASE,
                '--bbox='+','.join(map(str,bbox)),'-f','geojson','--type=address','-o',str(path)],
                check=True,timeout=120,stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
            if path.stat().st_size>MAX_BYTES:raise ValueError('Size')
            data=json.loads(path.read_text(encoding='utf-8-sig'))
            features=data['features']
            if len(features)>MAX_RECORDS:raise ValueError('Count')
            sources=Counter();valid=0;rejected=0
            for feature in features:
                try:row=normalize(feature,bbox)
                except (ValueError,TypeError,OverflowError):rejected+=1;continue
                valid+=1
                for key in {(row['country'],s.get('dataset',''),s.get('license','')) for s in row['provenance']}:
                    sources[key]+=1
            result.update(received=len(features),valid=valid,rejected=rejected,
                sources=[dict(country=k[0],dataset=k[1],license=k[2],count=v) for k,v in sorted(sources.items())])
    except (OSError,ValueError,TypeError,KeyError,subprocess.SubprocessError):
        result['error']='Sample unavailable or invalid'
    return result


if __name__=='__main__':
    with ThreadPoolExecutor(max_workers=3) as pool:
        reports=list(pool.map(probe,FOLLOWUP_SAMPLES.items()))
    print(json.dumps({'release':REVIEWED_RELEASE,'samples':reports,'database_writes':0,'activation_allowed':False},ensure_ascii=False,indent=2))
