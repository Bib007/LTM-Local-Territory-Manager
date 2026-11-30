"""Reviewed Overture address sources and output permissions."""
from dataclasses import dataclass

REGISTRY_VERSION = 9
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
    share_pdf: bool = False


CC0_URL = 'https://creativecommons.org/publicdomain/zero/1.0/'
CC_BY_URL = 'https://creativecommons.org/licenses/by/4.0/'
ZERO_URL = 'https://docs.fitko.de/govdata/docs/terms/dl-de-0-20/'


def open_source(license_id, publisher, title, dataset_url, license_url):
    return SourcePolicy(
        license_id, publisher, dataset_url, license_url, True,
        f'Adresser: {publisher} ({title}) · Overture Maps · {license_id}', True,
    )


def attributed_source(publisher, title, dataset_url):
    return SourcePolicy(
        'CC-BY-4.0', publisher, dataset_url, CC_BY_URL, False,
        f'{publisher} ({title}) · {dataset_url} · CC BY 4.0 · {CC_BY_URL} · '
        'Data adapted by Overture Maps and LTM', True,
    )


BRANDENBURG_URL = 'https://geobasis-bb.de/lgb/de/geodaten/liegenschaftskataster/georeferenzierte-adresse/'
BRANDENBURG_LICENSE = 'https://www.govdata.de/dl-de/by-2-0'
BRANDENBURG_NOTICE = (
    f'© GeoBasis-DE/LGB · dl-de/by-2-0 · {BRANDENBURG_LICENSE} · '
    f'{BRANDENBURG_URL} · Daten bearbeitet / data adapted by LTM · Overture Maps'
)

def german_attributed_source(publisher, title, dataset_url):
    # Like Brandenburg: local digital maps with source credit; no clean print
    # or shared PDF until the complete output path has been separately reviewed.
    url = 'https://www.govdata.de/dl-de/by-2-0'
    return SourcePolicy(
        'DL-DE-BY-2.0', publisher, dataset_url, url, False,
        f'{publisher} ({title}) · {dataset_url} · dl-de/by-2-0 · {url} · '
        'Daten bearbeitet / data adapted by LTM · Overture Maps',
    )


SOURCES = {
    ("TW", "tw/hsq/regionwide"): attributed_source(
        "Hsinchu County Civil Affairs Office", "doorplate locations",
        "https://data.gov.tw/dataset/172380",
    ),
    ("TW", "tw/yun/regionwide"): attributed_source(
        "Yunlin County Government", "doorplate locations",
        "https://data.gov.tw/dataset/166201",
    ),
    ("TW", "tw/ttt/regionwide"): attributed_source(
        "Taitung County Government", "doorplate locations",
        "https://data.gov.tw/dataset/165619",
    ),
    ("TW", "tw/kin/regionwide"): attributed_source(
        "Kinmen County Civil Affairs Office", "doorplate locations",
        "https://data.gov.tw/dataset/171571",
    ),
    ("TW", "tw/pen/regionwide"): attributed_source(
        "Penghu County Government", "doorplate locations",
        "https://data.gov.tw/dataset/170852",
    ),
    ("PL", "pl/pomorskie"): SourcePolicy(
        "LicenseRef-Public-Domain-PL-Geodesy-Law", "Główny Urząd Geodezji i Kartografii (GUGiK) / Pomorskie",
        "https://www.gov.pl/web/gugik/dane-adresowe-dostepne-do-pobrania-w-nowej-strukturze",
        "https://eli.gov.pl/api/acts/DU/2024/1151/text.html", False,
        "GUGiK / Pomorskie · PRG address points · Overture Maps · Polish Geodesy and Cartography Law, art. 40a(2) and 40c(5); source data adapted · https://eli.gov.pl/api/acts/DU/2024/1151/text.html", True,
    ),
    ("PL", "pl/dolnoslaskie"): SourcePolicy(
        "LicenseRef-Public-Domain-PL-Geodesy-Law", "Główny Urząd Geodezji i Kartografii (GUGiK) / Dolnośląskie",
        "https://www.gov.pl/web/gugik/dane-adresowe-dostepne-do-pobrania-w-nowej-strukturze",
        "https://eli.gov.pl/api/acts/DU/2024/1151/text.html", False,
        "GUGiK / Dolnośląskie · PRG address points · Overture Maps · Polish Geodesy and Cartography Law, art. 40a(2) and 40c(5); source data adapted · https://eli.gov.pl/api/acts/DU/2024/1151/text.html", True,
    ),
    ("PL", "pl/wielkopolskie"): SourcePolicy(
        "LicenseRef-Public-Domain-PL-Geodesy-Law", "Główny Urząd Geodezji i Kartografii (GUGiK) / Wielkopolskie",
        "https://www.gov.pl/web/gugik/dane-adresowe-dostepne-do-pobrania-w-nowej-strukturze",
        "https://eli.gov.pl/api/acts/DU/2024/1151/text.html", False,
        "GUGiK / Wielkopolskie · PRG address points · Overture Maps · Polish Geodesy and Cartography Law, art. 40a(2) and 40c(5); source data adapted · https://eli.gov.pl/api/acts/DU/2024/1151/text.html", True,
    ),
    ("PL", "pl/lodzkie"): SourcePolicy(
        "LicenseRef-Public-Domain-PL-Geodesy-Law", "Główny Urząd Geodezji i Kartografii (GUGiK) / Łódzkie",
        "https://www.gov.pl/web/gugik/dane-adresowe-dostepne-do-pobrania-w-nowej-strukturze",
        "https://eli.gov.pl/api/acts/DU/2024/1151/text.html", False,
        "GUGiK / Łódzkie · PRG address points · Overture Maps · Polish Geodesy and Cartography Law, art. 40a(2) and 40c(5); source data adapted · https://eli.gov.pl/api/acts/DU/2024/1151/text.html", True,
    ),
    ("PL", "pl/slaskie"): SourcePolicy(
        "LicenseRef-Public-Domain-PL-Geodesy-Law", "Główny Urząd Geodezji i Kartografii (GUGiK) / Śląskie",
        "https://www.gov.pl/web/gugik/dane-adresowe-dostepne-do-pobrania-w-nowej-strukturze",
        "https://eli.gov.pl/api/acts/DU/2024/1151/text.html", False,
        "GUGiK / Śląskie · PRG address points · Overture Maps · Polish Geodesy and Cartography Law, art. 40a(2) and 40c(5); source data adapted · https://eli.gov.pl/api/acts/DU/2024/1151/text.html", True,
    ),
    ("PL", "pl/lubelskie"): SourcePolicy(
        "LicenseRef-Public-Domain-PL-Geodesy-Law", "Główny Urząd Geodezji i Kartografii (GUGiK) / Lubelskie",
        "https://www.gov.pl/web/gugik/dane-adresowe-dostepne-do-pobrania-w-nowej-strukturze",
        "https://eli.gov.pl/api/acts/DU/2024/1151/text.html", False,
        "GUGiK / Lubelskie · PRG address points · Overture Maps · Polish Geodesy and Cartography Law, art. 40a(2) and 40c(5); source data adapted · https://eli.gov.pl/api/acts/DU/2024/1151/text.html", True,
    ),
    ("PL", "pl/podlaskie"): SourcePolicy(
        "LicenseRef-Public-Domain-PL-Geodesy-Law", "Główny Urząd Geodezji i Kartografii (GUGiK) / Podlaskie",
        "https://www.gov.pl/web/gugik/dane-adresowe-dostepne-do-pobrania-w-nowej-strukturze",
        "https://eli.gov.pl/api/acts/DU/2024/1151/text.html", False,
        "GUGiK / Podlaskie · PRG address points · Overture Maps · Polish Geodesy and Cartography Law, art. 40a(2) and 40c(5); source data adapted · https://eli.gov.pl/api/acts/DU/2024/1151/text.html", True,
    ),
    ("PL", "pl/zachodniopomorskie"): SourcePolicy(
        "LicenseRef-Public-Domain-PL-Geodesy-Law", "Główny Urząd Geodezji i Kartografii (GUGiK) / Zachodniopomorskie",
        "https://www.gov.pl/web/gugik/dane-adresowe-dostepne-do-pobrania-w-nowej-strukturze",
        "https://eli.gov.pl/api/acts/DU/2024/1151/text.html", False,
        "GUGiK / Zachodniopomorskie · PRG address points · Overture Maps · Polish Geodesy and Cartography Law, art. 40a(2) and 40c(5); source data adapted · https://eli.gov.pl/api/acts/DU/2024/1151/text.html", True,
    ),
    ("PL", "pl/swietokrzyskie"): SourcePolicy(
        "LicenseRef-Public-Domain-PL-Geodesy-Law", "Główny Urząd Geodezji i Kartografii (GUGiK) / Świętokrzyskie",
        "https://www.gov.pl/web/gugik/dane-adresowe-dostepne-do-pobrania-w-nowej-strukturze",
        "https://eli.gov.pl/api/acts/DU/2024/1151/text.html", False,
        "GUGiK / Świętokrzyskie · PRG address points · Overture Maps · Polish Geodesy and Cartography Law, art. 40a(2) and 40c(5); source data adapted · https://eli.gov.pl/api/acts/DU/2024/1151/text.html", True,
    ),
    ("PL", "pl/podkarpackie"): SourcePolicy(
        "LicenseRef-Public-Domain-PL-Geodesy-Law", "Główny Urząd Geodezji i Kartografii (GUGiK) / Podkarpackie",
        "https://www.gov.pl/web/gugik/dane-adresowe-dostepne-do-pobrania-w-nowej-strukturze",
        "https://eli.gov.pl/api/acts/DU/2024/1151/text.html", False,
        "GUGiK / Podkarpackie · PRG address points · Overture Maps · Polish Geodesy and Cartography Law, art. 40a(2) and 40c(5); source data adapted · https://eli.gov.pl/api/acts/DU/2024/1151/text.html", True,
    ),
    ("PL", "pl/opolskie"): SourcePolicy(
        "LicenseRef-Public-Domain-PL-Geodesy-Law", "Główny Urząd Geodezji i Kartografii (GUGiK) / Opolskie",
        "https://www.gov.pl/web/gugik/dane-adresowe-dostepne-do-pobrania-w-nowej-strukturze",
        "https://eli.gov.pl/api/acts/DU/2024/1151/text.html", False,
        "GUGiK / Opolskie · PRG address points · Overture Maps · Polish Geodesy and Cartography Law, art. 40a(2) and 40c(5); source data adapted · https://eli.gov.pl/api/acts/DU/2024/1151/text.html", True,
    ),
    ("PL", "pl/warminsko-mazurskie"): SourcePolicy(
        "LicenseRef-Public-Domain-PL-Geodesy-Law", "Główny Urząd Geodezji i Kartografii (GUGiK) / Warmińsko-Mazurskie",
        "https://www.gov.pl/web/gugik/dane-adresowe-dostepne-do-pobrania-w-nowej-strukturze",
        "https://eli.gov.pl/api/acts/DU/2024/1151/text.html", False,
        "GUGiK / Warmińsko-Mazurskie · PRG address points · Overture Maps · Polish Geodesy and Cartography Law, art. 40a(2) and 40c(5); source data adapted · https://eli.gov.pl/api/acts/DU/2024/1151/text.html", True,
    ),
    ("PL", "pl/lubuskie"): SourcePolicy(
        "LicenseRef-Public-Domain-PL-Geodesy-Law", "Główny Urząd Geodezji i Kartografii (GUGiK) / Lubuskie",
        "https://www.gov.pl/web/gugik/dane-adresowe-dostepne-do-pobrania-w-nowej-strukturze",
        "https://eli.gov.pl/api/acts/DU/2024/1151/text.html", False,
        "GUGiK / Lubuskie · PRG address points · Overture Maps · Polish Geodesy and Cartography Law, art. 40a(2) and 40c(5); source data adapted · https://eli.gov.pl/api/acts/DU/2024/1151/text.html", True,
    ),
    ("PL", "pl/kujawsko-pomorskie"): SourcePolicy(
        "LicenseRef-Public-Domain-PL-Geodesy-Law", "Główny Urząd Geodezji i Kartografii (GUGiK) / Kujawsko-Pomorskie",
        "https://www.gov.pl/web/gugik/dane-adresowe-dostepne-do-pobrania-w-nowej-strukturze",
        "https://eli.gov.pl/api/acts/DU/2024/1151/text.html", False,
        "GUGiK / Kujawsko-Pomorskie · PRG address points · Overture Maps · Polish Geodesy and Cartography Law, art. 40a(2) and 40c(5); source data adapted · https://eli.gov.pl/api/acts/DU/2024/1151/text.html", True,
    ),
    ("TW", "tw/nwt/regionwide"): SourcePolicy(
        "CC-BY-4.0", "New Taipei City Government Civil Affairs Bureau",
        "https://data.gov.tw/dataset/168887",
        "https://creativecommons.org/licenses/by/4.0/", False,
        "New Taipei City Government Civil Affairs Bureau (doorplate locations) · https://data.gov.tw/dataset/168887 · CC BY 4.0 · https://creativecommons.org/licenses/by/4.0/ · Data adapted by Overture Maps and LTM", True,
    ),
    ("TW", "tw/tao/regionwide"): SourcePolicy(
        "CC-BY-4.0", "Taoyuan City Government Civil Affairs Bureau",
        "https://data.gov.tw/dataset/157689",
        "https://creativecommons.org/licenses/by/4.0/", False,
        "Taoyuan City Government Civil Affairs Bureau (doorplate locations) · https://data.gov.tw/dataset/157689 · CC BY 4.0 · https://creativecommons.org/licenses/by/4.0/ · Data adapted by Overture Maps and LTM", True,
    ),
    ("TW", "tw/hsz/regionwide"): SourcePolicy(
        "CC-BY-4.0", "Hsinchu City Civil Affairs Office",
        "https://data.gov.tw/dataset/157547",
        "https://creativecommons.org/licenses/by/4.0/", False,
        "Hsinchu City Civil Affairs Office (doorplate locations) · https://data.gov.tw/dataset/157547 · CC BY 4.0 · https://creativecommons.org/licenses/by/4.0/ · Data adapted by Overture Maps and LTM", True,
    ),
    ("TW", "tw/tnn/regionwide"): SourcePolicy(
        "CC-BY-4.0", "Tainan City Government Civil Affairs Bureau",
        "https://data.gov.tw/dataset/120044",
        "https://creativecommons.org/licenses/by/4.0/", False,
        "Tainan City Government Civil Affairs Bureau (doorplate locations) · https://data.gov.tw/dataset/120044 · CC BY 4.0 · https://creativecommons.org/licenses/by/4.0/ · Data adapted by Overture Maps and LTM", True,
    ),
    ("TW", "tw/khh/regionwide"): SourcePolicy(
        "CC-BY-4.0", "Kaohsiung City Government Civil Affairs Bureau",
        "https://data.gov.tw/dataset/172400",
        "https://creativecommons.org/licenses/by/4.0/", False,
        "Kaohsiung City Government Civil Affairs Bureau (doorplate locations) · https://data.gov.tw/dataset/172400 · CC BY 4.0 · https://creativecommons.org/licenses/by/4.0/ · Data adapted by Overture Maps and LTM", True,
    ),
    ("TW", "tw/txg/regionwide"): SourcePolicy(
        "CC-BY-4.0", "Taichung City Government Civil Affairs Bureau",
        "https://data.gov.tw/dataset/172808",
        "https://creativecommons.org/licenses/by/4.0/", False,
        "Taichung City Government Civil Affairs Bureau (doorplate locations) · https://data.gov.tw/dataset/172808 · CC BY 4.0 · https://creativecommons.org/licenses/by/4.0/ · Data adapted by Overture Maps and LTM", True,
    ),
    ("TW", "tw/kee/regionwide"): SourcePolicy(
        "CC-BY-4.0", "Keelung City Government Civil Affairs Bureau",
        "https://www.klcg.gov.tw/tw/civil/2209-292163.html",
        "https://creativecommons.org/licenses/by/4.0/", False,
        "Keelung City Government Civil Affairs Bureau (doorplate locations) · https://www.klcg.gov.tw/tw/civil/2209-292163.html · CC BY 4.0 · https://creativecommons.org/licenses/by/4.0/ · Data adapted by Overture Maps and LTM", True,
    ),
    ("TW", "tw/cha/regionwide"): SourcePolicy(
        "CC-BY-4.0", "Changhua County Government Civil Affairs Office",
        "https://data.gov.tw/dataset/170727",
        "https://creativecommons.org/licenses/by/4.0/", False,
        "Changhua County Government Civil Affairs Office (doorplate locations) · https://data.gov.tw/dataset/170727 · CC BY 4.0 · https://creativecommons.org/licenses/by/4.0/ · Data adapted by Overture Maps and LTM", True,
    ),
    ("TW", "tw/hua/regionwide"): SourcePolicy(
        "CC-BY-4.0", "Hualien County Government",
        "https://data.gov.tw/dataset/175221",
        "https://creativecommons.org/licenses/by/4.0/", False,
        "Hualien County Government (doorplate locations) · https://data.gov.tw/dataset/175221 · CC BY 4.0 · https://creativecommons.org/licenses/by/4.0/ · Data adapted by Overture Maps and LTM", True,
    ),
    ("TW", "tw/pif/regionwide"): SourcePolicy(
        "CC-BY-4.0", "Pingtung County Government",
        "https://data.gov.tw/dataset/170847",
        "https://creativecommons.org/licenses/by/4.0/", False,
        "Pingtung County Government (doorplate locations) · https://data.gov.tw/dataset/170847 · CC BY 4.0 · https://creativecommons.org/licenses/by/4.0/ · Data adapted by Overture Maps and LTM", True,
    ),
    ("TW", "tw/mia/regionwide-zh"): SourcePolicy(
        "CC-BY-4.0", "Miaoli Civil Affairs Office",
        "https://data.gov.tw/dataset/178083",
        "https://creativecommons.org/licenses/by/4.0/", False,
        "Miaoli Civil Affairs Office (doorplate locations) · https://data.gov.tw/dataset/178083 · CC BY 4.0 · https://creativecommons.org/licenses/by/4.0/ · Data adapted by Overture Maps and LTM", True,
    ),
    ("ES", "es/countrywide"): SourcePolicy(
        "CC-BY-4.0", "Sistema Cartográfico Nacional (SCNE)",
        "https://centrodedescargas.cnig.es/CentroDescargas/cartociudad",
        "https://www.ign.es/resources/licencia/Condiciones_licenciaUso_IGN.pdf", False,
        "Obra derivada de CartoCiudad Continua CC-BY 4.0 scne.es · https://www.scne.es/tablaProductos.php · https://creativecommons.org/licenses/by/4.0/ · Overture Maps / LTM", True,
    ),
    ("US", "us/ca/san_francisco"): SourcePolicy(
        "PDDL-1.0", "City and County of San Francisco",
        "https://data.sf.gov/d/ramy-di5m",
        "https://opendatacommons.org/licenses/pddl/1-0/", True,
        "City and County of San Francisco · Enterprise Addressing System · Overture Maps · PDDL 1.0 · https://opendatacommons.org/licenses/pddl/1-0/", True,
    ),
    ("US", "us/ca/san_diego"): SourcePolicy(
        "LicenseRef-Public-Domain-US-CA-Law", "San Diego Geographic Information Source (SanGIS) / SANDAG",
        "https://data.sandiego.gov/datasets/gis-address-points-apn/",
        "https://law.justia.com/cases/california/court-of-appeal/2009/h031658/", False,
        "SanGIS / SANDAG · San Diego County situs address points · Overture Maps · California Public Records Act (County of Santa Clara v. Superior Court, 2009) · data adapted; no warranty of accuracy or completeness · https://data.sandiego.gov/datasets/gis-address-points-apn/", True,
    ),
    ("DE", "de/sl/statewide"): SourcePolicy(
        "DL-DE-BY-2.0", "© GeoBasis DE/LVGL-SL (2026)",
        "https://www.shop.lvgl.saarland.de/cloud/index.php/s/hauskoordinaten/download",
        "https://www.govdata.de/dl-de/by-2-0", False,
        "© GeoBasis DE/LVGL-SL (2026) · Hauskoordinaten Saarland · https://www.shop.lvgl.saarland.de/cloud/index.php/s/hauskoordinaten/download · dl-de/by-2-0 · https://www.govdata.de/dl-de/by-2-0 · Daten bearbeitet / data adapted by LTM · Overture Maps", False,
    ),
    ("US", "National Address Database"): SourcePolicy(
        "LicenseRef-Public-Domain-US", "U.S. Department of Transportation (USDOT) and contributing state, local and tribal governments",
        "https://www.transportation.gov/gis/national-address-database",
        "https://www.transportation.gov/mission/open/gis/national-address-database/national-address-database-nad-disclaimer", True,
        "National Address Database (NAD) · USDOT and contributing governments · Overture Maps · US public domain (17 U.S.C. § 105). Data as is; incomplete coverage; not intended for mailing lists. https://www.transportation.gov/mission/open/gis/national-address-database/national-address-database-nad-disclaimer", True,
    ),
    ("PL", "pl/mazowieckie"): SourcePolicy(
        "LicenseRef-Public-Domain-PL-Geodesy-Law", "Główny Urząd Geodezji i Kartografii (GUGiK) / Mazowieckie",
        "https://www.gov.pl/web/gugik/adres-uniwersalny-dostepny-w-serwisie-wwwgeoportalgovpl",
        "https://eli.gov.pl/api/acts/DU/2024/1151/text.html", False,
        "GUGiK / Mazowieckie · PRG address points · Overture Maps · Polish Geodesy and Cartography Law, art. 40a(2) and 40c(5); source data adapted · https://eli.gov.pl/api/acts/DU/2024/1151/text.html", True,
    ),
    ("PL", "pl/malopolskie"): SourcePolicy(
        "LicenseRef-Public-Domain-PL-Geodesy-Law", "Główny Urząd Geodezji i Kartografii (GUGiK) / Małopolskie",
        "https://www.gov.pl/web/gugik/adres-uniwersalny-dostepny-w-serwisie-wwwgeoportalgovpl",
        "https://eli.gov.pl/api/acts/DU/2024/1151/text.html", False,
        "GUGiK / Małopolskie · PRG address points · Overture Maps · Polish Geodesy and Cartography Law, art. 40a(2) and 40c(5); source data adapted · https://eli.gov.pl/api/acts/DU/2024/1151/text.html", True,
    ),
    ("DE", "de/hb/statewide"): attributed_source(
        "Landesamt GeoInformation Bremen", "Amtliche Hauskoordinaten",
        "https://www.geo.bremen.de/produkte/katasterprodukte/hausumringe-und-hauskoordinaten-12289",
    ),
    ("DE", "de/ni/statewide"): attributed_source(
        "Landesamt für Geoinformation und Landesvermessung Niedersachsen (LGLN)", "INSPIRE Adressen / Hauskoordinaten",
        "https://ni-lgln-opengeodata.hub.arcgis.com/",
    ),
    ("DE", "de/sh/statewide"): attributed_source(
        "©GeoBasis-DE/LVermGeo SH/CC BY 4.0 (Quelle verändert)", "Amtliche Hauskoordinaten",
        "https://geodaten.schleswig-holstein.de/gaialight-sh/_apps/dladownload/lizenz.html",
    ),
    ("DE", "de/mv/statewide"): attributed_source(
        "© GeoBasis-DE/M-V; Landesamt für innere Verwaltung Mecklenburg-Vorpommern", "Amtliche Hauskoordinaten",
        "https://laiv.geodaten-mv.de/afgvk/Liegenschaftskataster/Beschreibung?produkt=HK",
    ),
    ("DE", "de/hh/statewide"): german_attributed_source(
        "Freie und Hansestadt Hamburg, Landesbetrieb Geoinformation und Vermessung (LGV)", "INSPIRE Adressen Hauskoordinaten",
        "https://archiv.transparenz.hamburg.de/hmbtgarchive/HMDK/trefferanzeige_48868_snap_23.HTML",
    ),
    ("DE", "de/bw/statewide"): german_attributed_source(
        "LGL Baden-Württemberg (2026, Jahr des Datenbezugs durch Overture)", "ALKIS-Hauskoordinaten",
        "https://www.daten-bw.de/suche/daten/alkis-hauskoordinaten?ids=3a4ac012-1b25-4145-b81a-dc508da6a534",
    ),
    ("DE", "de/sn/statewide"): german_attributed_source(
        "Landesamt für Geobasisinformation Sachsen (GeoSN)", "Amtliche Hauskoordinaten",
        "https://www.geodaten.sachsen.de/downloadbereich-hauskoordinaten-4172.html",
    ),
    ("DE", "de/th/statewide"): german_attributed_source(
        "© GDI-Th; Freistaat Thüringen", "Hauskoordinaten",
        "https://geoportal.thueringen.de/gdi-th/download-offene-geodaten",
    ),
    ("DE", "de/rp/statewide"): german_attributed_source(
        "© GeoBasis-DE / LVermGeoRP (2026, Jahr des Datenbezugs durch Overture); www.lvermgeo.rlp.de", "Hauskoordinaten",
        "https://lvermgeo.rlp.de/geodaten-geoshop/open-data",
    ),
    ("DE", "de/st/statewide"): german_attributed_source(
        "© GeoBasis-DE / LVermGeo ST (2026, Jahr des Datenbezugs durch Overture)", "Hauskoordinaten",
        "https://www.geodatenportal.sachsen-anhalt.de/",
    ),
    ("CA", "ca/qc/province"): attributed_source(
        "Gouvernement du Québec – Ministère des Ressources naturelles et des Forêts", "Adresses Québec",
        "https://www.donneesquebec.ca/recherche/dataset/adresses-quebec",
    ),
    ("AT", "at/countrywide"): attributed_source(
        "© Österreichisches Adressregister; Datenquelle: BEV", "Adressregister",
        "https://www.bev.gv.at/Services/Downloads/Produktbezogene-Downloads/Unentgeltliche-Produkte/Adressregister.html",
    ),
    ("LT", "lt/countrywide"): attributed_source(
        "Valstybės įmonė Registrų centras", "Lietuvos Respublikos adresų registras",
        "https://www.registrucentras.lt/atviri-duomenys-ir-statistika/adresu-registro-pirminiai-duomenys-raw-data",
    ),
    ("PT", "pt/countrywide"): attributed_source(
        "Instituto Nacional de Estatística (INE)", "Base Nacional de Moradas",
        "https://dados.gov.pt/en/datasets/base-nacional-de-moradas",
    ),
    ("CO", "co/countrywide"): attributed_source(
        "Departamento Administrativo Nacional de Estadística - DANE: www.dane.gov.co", "Direcciones",
        "https://geoportal.dane.gov.co/acerca-del-geoportal/licencia-y-condiciones-de-uso/",
    ),
    ('NL', 'BAG Light'): SourcePolicy(
        'CC0-1.0', 'Kadaster',
        'https://data.overheid.nl/dataset/basisregistratie-adressen-en-gebouwen--bag-',
        'https://creativecommons.org/publicdomain/zero/1.0/', True,
        'Adresser: Kadaster (BAG Light) · Overture Maps · CC0 1.0', True,
    ),
    ('SK', 'sk/countrywide'): open_source(
        'CC0-1.0', 'Ministerstvo vnútra SR', 'Register adries',
        'https://data.slovensko.sk/datasety/b27f57f1-7e76-45e0-8968-631f9176b2e9', CC0_URL,
    ),
    ('LU', 'lu/countrywide'): open_source(
        'CC0-1.0', 'Administration du cadastre et de la topographie', 'BD-Adresses',
        'https://data.public.lu/en/datasets/adresses-georeferencees-bd-adresses/', CC0_URL,
    ),
    ('DE', 'de/berlin'): open_source(
        'DL-DE-ZERO-2.0', 'Geoportal Berlin', 'Amtliche Hauskoordinaten',
        'https://daten.berlin.de/datensaetze/hauskoordinaten-als-teildatenbestand-adressen-berlin-796582aa', ZERO_URL,
    ),
    ('DE', 'de/he/statewide'): open_source(
        'DL-DE-ZERO-2.0', 'Hessisches Landesamt für Bodenmanagement und Geoinformation',
        'Hauskoordinaten Hessen', 'https://registry.gdi-de.org/id/de.he.0462/d1d26664-c8c5-488d-991c-1f26ca61d2b1', ZERO_URL,
    ),
    ('DE', 'de/nw/statewide'): open_source(
        'DL-DE-ZERO-2.0', 'Bezirksregierung Köln, Geobasis NRW', 'Hauskoordinaten NRW',
        'https://www.opengeodata.nrw.de/produkte/geobasis/lika/akt/hk/', ZERO_URL,
    ),
    ('FI', 'fi/countrywide-fi'): attributed_source(
        'Syke Ryhti', 'Rakennusten osoitetiedot',
        'https://ckan.ymparisto.fi/dataset/rakennetun-ympariston-tietojarjestelman-rakennusten-osoitetiedot',
    ),
    ('BE', 'be/bru/bosa-region-brussels-fr'): attributed_source(
        'Région de Bruxelles-Capitale / SPF BOSA', 'BeSt Address',
        'https://opendata.bosa.be/',
    ),
    ('BE', 'be/vlg/bosa-region-flanders-nl'): attributed_source(
        'Digitaal Vlaanderen / FOD BOSA', 'BeSt Address',
        'https://opendata.bosa.be/',
    ),
    ('BE', 'be/wal/bosa-region-wallonia-fr'): attributed_source(
        'Service public de Wallonie / SPF BOSA', 'BeSt Address',
        'https://opendata.bosa.be/',
    ),
    ('IT', 'it/countrywide'): attributed_source(
        'Agenzia delle Entrate / Istat', 'ANNCSU',
        'https://www.anncsu.gov.it/it/consultazione-dellarchivio/open-data/',
    ),
    ('TW', 'tw/tpe/regionwide'): attributed_source(
        'Taipei City Government Civil Affairs Bureau', 'Taipei doorplate locations',
        'https://data.taipei/dataset/detail?id=b7c8e724-1e98-45ee-a0bd-f3840623ed97',
    ),
    ('NZ', 'nz/countrywide'): attributed_source(
        'Land Information New Zealand', 'NZ Addresses',
        'https://data.linz.govt.nz/layer/123113-nz-addresses/',
    ),
    ('CZ', 'ČÚZK'): attributed_source(
        'Czech Office for Surveying, Mapping and Cadastre', 'RUIAN address points',
        'https://vdp.cuzk.cz/',
    ),
    ('LV', 'lv/countrywide'): attributed_source(
        'Valsts zemes dienests', 'State Address Register',
        'https://data.gov.lv/dati/dataset/varis-atvertie-dati',
    ),
    ('NO', 'no/countrywide'): attributed_source(
        '©Kartverket', 'Matrikkelen – Adresse',
        'https://kartkatalog.geonorge.no/metadata/kartverket/matrikkelen-adresse/f7df7a18-b30f-4745-bd64-d0863812350c',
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
        'share_pdf_allowed': bool(approved and all(policy.share_pdf for policy in approved)),
    }


def card_notices(card, geo=()):
    selected = set(card.get('address_ids', []))
    addresses = card.get('geo_addresses') or (a for a in geo if a.get('id') in selected)
    return sorted({notice for address in addresses
                   for notice in address_permissions(address).get('source_notices', [])})


def check_shared_pdf(card, geo=()):
    selected = set(card.get('address_ids', []))
    addresses = [*card.get('geo_addresses', []), *(a for a in geo if a.get('id') in selected)]
    if any(address_permissions(address).get('share_pdf_allowed') is False for address in addresses):
        raise ValueError(OUTPUT_ERROR)


def check_output(cards, geo=()):
    """Gate formats that do not yet carry a source notice with the output."""
    selected = {ident for card in cards for ident in card.get('address_ids', [])}
    addresses = [address for card in cards for address in card.get('geo_addresses', [])]
    addresses.extend(address for address in geo if address.get('id') in selected)
    if any(address_permissions(address).get('clean_print') is False for address in addresses):
        raise ValueError(OUTPUT_ERROR)
