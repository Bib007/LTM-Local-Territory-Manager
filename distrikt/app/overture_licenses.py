"""Conservative allowlist: exact recorded license, dataset and country.
Local Brandenburg integration is experimental; public outputs are gated.
"""
BRANDENBURG_NOTICE="© GeoBasis-DE/LGB · dl-de/by-2-0 · https://www.govdata.de/dl-de/by-2-0 · Overture Maps / OpenAddresses: de/bb/statewide · https://geobasis-bb.de/lgb/de/geodaten/liegenschaftskataster/georeferenzierte-adresse/ · Daten bearbeitet / data adapted by LTM"
OUTPUT_ERROR="Print og deling af kort med Brandenburg-adresser er endnu ikke aktiveret i denne beta. Kildeangivelsen skal med i alle udgående formater."

def notices(provenance,country):
    if not isinstance(provenance,list) or not provenance:return None
    result=set()
    for p in provenance:
        if not isinstance(p,dict) or not p.get('dataset'):return None
        if p.get('license')=='CC0-1.0':continue
        if country=='DE' and p.get('dataset')=='de/bb/statewide' and p.get('license')=='DL-DE-BY-2.0':
            result.add(BRANDENBURG_NOTICE)
        else:return None
    return sorted(result)

def needs_attribution(address):
    return address.get('source')=='Overture Maps' and bool(notices(address.get('provenance'),address.get('country_code')))

def check_output(cards,geo=()):
    selected={a for c in cards for a in c.get('address_ids',[])}
    if any(needs_attribution(a) for c in cards for a in c.get('geo_addresses',[])) or any(a.get('id') in selected and needs_attribution(a) for a in geo):
        raise ValueError(OUTPUT_ERROR)
