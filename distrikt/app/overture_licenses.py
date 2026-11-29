"""Reviewed Overture address sources and output permissions."""
from dataclasses import dataclass

REGISTRY_VERSION = 1
REVIEWED_RELEASE = "2026-11-18.0"
OUTPUT_ERROR = "Kortet indeholder Overture-adresser, hvis vilkår for dette format endnu ikke er afklaret."


@dataclass(frozen=True)
class SourcePolicy:
    license_id: str
    publisher: str
    dataset_url: str
    license_url: str
    clean_print: bool
    digital_notice: str


BRANDENBURG_URL = 'https://geobasis-bb.de/lgb/de/geodaten/liegenschaftskataster/georeferenzierte-adresse/'
BRANDENBURG_LICENSE = 'https://www.govdata.de/dl-de/by-2-0'
BRANDENBURG_NOTICE = (
    f'© GeoBasis-DE/LGB · dl-de/by-2-0 · {BRANDENBURG_LICENSE} · '
    f'{BRANDENBURG_URL} · Daten bearbeitet / data adapted by LTM · Overture Maps'
)

SOURCES = {
    ('NL', 'BAG Light'): SourcePolicy(
        'CC0-1.0', 'Kadaster',
        'https://data.overheid.nl/dataset/basisregistratie-adressen-en-gebouwen--bag-',
        'https://creativecommons.org/publicdomain/zero/1.0/', True,
        'Adresser: Kadaster (BAG Light) · Overture Maps · CC0 1.0',
    ),
    ('DE', 'de/bb/statewide'): SourcePolicy(
        'DL-DE-BY-2.0', 'GeoBasis-DE/LGB', BRANDENBURG_URL, BRANDENBURG_LICENSE,
        False, BRANDENBURG_NOTICE,
    ),
}


def policies(provenance, country):
    if not isinstance(provenance, list) or not provenance or not isinstance(country, str):
        return None
    result = set()
    for entry in provenance:
        if not isinstance(entry, dict) or not isinstance(entry.get('dataset'), str):
            return None
        policy = SOURCES.get((country, entry['dataset']))
        if not policy or entry.get('license') != policy.license_id:
            return None
        result.add(policy)
    return result


def notices(provenance, country):
    approved = policies(provenance, country)
    return None if approved is None else sorted(policy.digital_notice for policy in approved)


def address_permissions(address):
    if address.get('source') != 'Overture Maps':
        return {}
    approved = policies(address.get('provenance'), address.get('country_code'))
    return {
        'source_notices': sorted(policy.digital_notice for policy in approved or ()),
        'clean_print': bool(approved and all(policy.clean_print for policy in approved)),
        'digital_map_allowed': bool(approved),
    }


def card_notices(card, geo=()):
    selected = set(card.get('address_ids', []))
    addresses = card.get('geo_addresses') or (a for a in geo if a.get('id') in selected)
    return sorted({notice for address in addresses
                   for notice in address_permissions(address).get('source_notices', [])})


def check_output(cards, geo=()):
    """Gate formats that do not yet carry a source notice with the output."""
    selected = {ident for card in cards for ident in card.get('address_ids', [])}
    addresses = [address for card in cards for address in card.get('geo_addresses', [])]
    addresses.extend(address for address in geo if address.get('id') in selected)
    if any(address_permissions(address).get('clean_print') is False for address in addresses):
        raise ValueError(OUTPUT_ERROR)
