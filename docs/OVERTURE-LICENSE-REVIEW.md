# Overture address licensing review — 2026-11-29

Scope: Overture Addresses release 2026-11-18.0; source-level licensing, not country-level authorization. This review is a development decision register, not legal advice or a blanket permission to use all records. User confirmed coordinate matching and Auto houses in the experimental Apple Silicon build at c69081d. Do not change released DAR behavior.

Primary references:
- https://docs.overturemaps.org/guides/addresses/ (41 countries/territories, >175 sources; Alpha; unstable address IDs; monthly releases)
- https://docs.overturemaps.org/attribution/ (source-specific credits and license links)
- https://creativecommons.org/licenses/by/4.0/legalcode.en
- https://creativecommons.org/publicdomain/zero/1.0/
- https://www.govdata.de/informationen/faq
- https://www.govdata.de/dl-de/by-2-0
- https://www.data.gouv.fr/pages/legal/licences/etalab-2-0
- https://docs.geoscape.com.au/projects/gnafcore_info/en/stable/

## Coverage and review groups (all 41 country codes)
The following are the documented license families, NOT an approved dataset-ID list. Match actual source identifiers, recorded license, country, and required credit against official source terms before enabling additional records.

| Countries | Published license family | LTM action |
|---|---|---|
| BR EE LU NL SK | CC0 | Existing explicit CC0 gate; retain source metadata; validate actual coverage |
| AT BE CL CO CZ FI IT JP LV LT NZ NO SI ES TW | CC BY 4.0 or source-specific CC BY variant | Verify exact source identifiers and terms; render creator credit, applicable license URL, copyright notices and modification notice in outputs |
| FR NC PF | Etalab 2.0 | Verify actual dataset identifiers and original last-update date, include source and update date |
| DE | DL-DE Zero 2.0, DL-DE BY 2.0, CC BY 4.0 depending on state | Berlin/Hesse/NRW are documented Zero candidates; Brandenburg already approved for local use only; verify all remaining exact source IDs and credits |
| CA | Statistics Canada Open Licence, Yukon OGL, Quebec CC BY | Separate policies per dataset |
| US | NAD license/disclaimer; state/county public-domain, CC0, PDDL, CC BY and bespoke terms | Verify per source; no universal US rule; Massachusetts metadata previously reported LicenseRef-Proprietary despite official public-domain description |
| AU | G-NAF EULA | Separate policy; addresses for sending mail require secondary deliverability verification; keep disabled until output/use restrictions evaluated |
| DK | Danish free geodata terms | Retain existing DAR provider, no Overture duplication |
| FO GL HK HR IS LI MX PL PT RS SG CH UY | Local open-data terms, some unclear or not expressly specified in Overture's attribution listing | Review original terms, attribution and redistribution/use limitations individually; no blanket approval |

## Engineering acceptance criteria
1. Pin or identify the actual Overture data release in each import. Retain source IDs, all provenance, exact license identifiers, source record IDs, source dates and dataset-level last-update dates where required. Never treat a download timestamp as the source's update date.
2. Build a versioned source registry with country + dataset ID + expected license + publisher/credit + original dataset URL + license URL + any special use limitations. Verify actual public sample records against this registry. Unknown, contradictory and mixed unapproved provenance remain excluded and visible in diagnostics; no broad override.
3. Owner decision (2026-11-29): show source attribution in digital maps and views only; preserve the original clean printed S-12 front/back and other physical print layouts without added source text. Retain provenance in stored data and digital exports/metadata where required. Separate local use, digital display/distribution, and clean-print permission per source. CC BY 4.0 permits reasonable attribution based on medium/context, but a digital-only notice is not automatically sufficient for independently distributed paper outputs; DL-DE BY 2.0 expressly requires source credit in use. Verify whether each printed output actually triggers the applicable license obligations (including database rights and extraction) and whether the proposed attribution arrangement is sufficient. If not verified, keep clean printing for that source blocked; seek written permission or an alternative print-compatible address source rather than adding text to the print template or bypassing the license. Do not unlock output until tested.
4. CC0 and verified Zero/public-domain sources generally do not require attribution under those licenses, but preserve provenance. CC BY 4.0 allows sharing/adaptation subject to required attribution and indications of modification. German BY additionally requires provider, license reference, dataset link where supplied, and an adaptation indication. Etalab requires source and last update. Special terms must be individually supported.
5. License compliance does not substitute for privacy compliance. Keep private IB, names, loans and history local; only geographic public-data query bounds go to the source. Never publish private records as open data merely because address data is open.
6. No automated retirement from absence. Overture IDs can change with any attribute/coordinate modification; compare conservative local identity candidates across releases, retain existing card assignment/history and require manual review of ambiguity, new IDs and changes.
7. Complete street/postcode retrieval must use a verified geographic index and state actual coverage. Never claim completeness from a viewport, or download the world dataset. Do not query external services with private IB or TH location lists.
8. International IB/postcodes and literal house/unit formats, street-note suggestions, native Windows/Intel and HA packaging, and official beta integration remain separate development milestones. Run focused regression tests then full release gates on the integrated candidate.

## Current outcome
Research grouped all published coverage countries, not every individual source license independently verified. No new source permissions are enabled by this document. Next implementation milestone: reusable attribution rendering and verified source registry, then safe refresh/scheduling, complete geographic lookup, international IB/street notes and cross-platform tests. Preserve experimental output restrictions in the meantime.
## Implemented source decisions

The registry uses exact country, dataset ID and license combinations. The IDs
below come from the public Amsterdam and Biesenthal probes recorded in
[the experiment notes](INTERNATIONAL-ADDRESSES.md). Incoming downloads request
`2026-11-18.0` explicitly. Changing that release requires checking its source
metadata. Existing rows keep their original provenance. Rows with no recorded
release remain legacy rows until re-observed.

| Dataset | Source terms | Digital | Clean physical S-12 |
|---|---|---|---|
| NL / `BAG Light` | [Kadaster BAG, CC0](https://data.overheid.nl/dataset/basisregistratie-adressen-en-gebouwen--bag-) | Source shown in local views, digital map PNG, shared PDF and address list, readable KML and CSV, and preview GeoJSON | Allowed under CC0 |
| DE / `de/bb/statewide` | [LGB dataset metadata](https://geoportal.brandenburg.de/detailansichtdienst/render?url=https%3A%2F%2Fgeoportal.brandenburg.de%2Fgs-json%2Fxml%3Ffileid%3D51600a1d-c7a3-4211-aff8-e94fb7dc166d&view=gdibb), [DL-DE BY 2.0](https://docs.fitko.de/govdata/docs/terms/dl-de-by-20/) | Publisher, license, dataset link and change indication in local views, map PNG and preview GeoJSON. Shared maps and bulk exports are gated pending end-to-end notice handling. | Gated pending written permission or a verified alternative |
| All other IDs or conflicting metadata | No source-specific approval | Excluded from new imports | Gated for legacy rows |

### S-12 and database extraction

- [EU Database Directive, Article 7](https://eur-lex.europa.eu/eli/dir/1996/9/art_7/oj/eng)
  treats transfers to another medium as potential extraction. The relevant
  question is what protected contents are taken, including the cumulative effect
  of systematic repeated extracts. The size of one printed sheet is insufficient
  to assess this. A user-edited interval may reproduce less source material, but
  the preceding download, cache and combined outputs are separate acts.
- [CC0 §§ 1–3](https://creativecommons.org/publicdomain/zero/1.0/legalcode.en)
  covers database rights to the extent held by the person applying CC0. The
  recorded BAG source therefore supports the plain S-12 layout. This decision
  does not extend to mixed records containing any unreviewed source.
- [DL-DE BY 2.0 §§ 1–3](https://docs.fitko.de/govdata/docs/terms/dl-de-by-20/)
  explicitly permits printing, processing and combining data. It requires
  a source notice and an indication of changes. Deliberately shortening a
  source-derived address list into ranges does not establish an exemption.
- [CC BY 4.0 §§ 3–4](https://creativecommons.org/licenses/by/4.0/legalcode.en)
  permits reasonable attribution for the medium and context and applies
  attribution when sharing all or a substantial part of licensed database
  contents. A detached paper card with a credit shown only in the app still
  needs a source- and output-specific assessment.
- [Etalab 2.0](https://www.data.gouv.fr/pages/legal/licences/etalab-2-0)
  covers extracted and transformed information and calls for the source and
  original update date. [ODbL 1.0 §§ 4.3–4.6](https://opendatacommons.org/licenses/odbl/1-0/)
  separately addresses Produced Works and Derivative Databases. An address
  approval does not approve an Overture transportation or map layer.

### Beta integration

GitHub's current comparison of `beta` and `codex/international-overture-probe`
reports no common ancestor. The comparison with `develop` finds common
ancestor `81ce5ea6b6ef2b3b93da9f513f5013bc7f97c3d7` (the compared
`develop` head) and reports the remote experiment 27 commits ahead. The local
history contains those commits and subsequent changes. Use a candidate from
the official development history and review the full patch against this
ancestor. The experimental history also contains Territory Helper migration
and native startup changes, so review their dependencies individually. Run the version policy and release checks on the resulting candidate.
The experimental history must not be joined wholesale to official Beta.

## Registry version 2 — expanded country coverage

The following IDs and license strings were observed in small predefined public
areas by looking up overlapping address files in the release's STAC index and
aggregating only the country and source metadata. All observations use
`2026-11-18.0`. They establish the presence of a particular source, rather
than coverage of a whole country or the completeness of any street.

| Country / sample | Verified Overture dataset ID | Recorded license | Publisher evidence |
|---|---|---|---|
| Slovakia / Bratislava | `sk/countrywide` | `CC0-1.0` | [Ministry address extracts](https://data.slovensko.sk/datasety/b27f57f1-7e76-45e0-8968-631f9176b2e9) |
| Luxembourg / Luxembourg | `lu/countrywide` | `CC0-1.0` | [ACT BD-Adresses](https://data.public.lu/en/datasets/adresses-georeferencees-bd-adresses/) and [publisher's OpenAddresses record](https://data.public.lu/fr/reuses/openaddresses-io/) |
| Germany / Berlin | `de/berlin` | `DL-DE-ZERO-2.0` | [Berlin house coordinates](https://daten.berlin.de/datensaetze/hauskoordinaten-als-teildatenbestand-adressen-berlin-796582aa) |
| Germany / Frankfurt | `de/he/statewide` | `DL-DE-ZERO-2.0` | [Hesse house coordinate register](https://registry.gdi-de.org/id/de.he.0462/d1d26664-c8c5-488d-991c-1f26ca61d2b1) |
| Germany / Cologne | `de/nw/statewide` | `DL-DE-ZERO-2.0` | [Geobasis NRW open-data terms](https://www.bezreg-koeln.nrw.de/system/files/media/document/file/lizenzbedingungen_geobasis_nrw.pdf) |
| Finland / Helsinki | `fi/countrywide-fi` | `CC-BY-4.0` | [Syke Ryhti dataset and named credit](https://ckan.ymparisto.fi/dataset/rakennetun-ympariston-tietojarjestelman-rakennusten-osoitetiedot) |
| Belgium / Brussels, Ghent, Liège | `be/bru/bosa-region-brussels-fr`, `be/vlg/bosa-region-flanders-nl`, `be/wal/bosa-region-wallonia-fr` | `CC-BY-4.0` | [BOSA distribution and regional terms](https://opendata.bosa.be/download/best/bestinabox/bestinabox_conditionsdutilisation.pdf) |
| Norway / Oslo | `no/countrywide` | `CC-BY-4.0` | [Kartverket terms and credit](https://www.kartverket.no/en/api-and-data/terms-of-use) |
| New Zealand / Wellington | `nz/countrywide` | `CC-BY-4.0` | [LINZ NZ Addresses](https://data.linz.govt.nz/layer/123113-nz-addresses/) |
| Czechia / Prague | `ČÚZK` | `CC-BY-4.0` | [ČÚZK RÚIAN terms](https://www.cuzk.gov.cz/English/Practical-Information/Conditions-of-Provision-for-Spatial-Data-and-Netwo/Conditions-for-CUZK-Spatial-Data-Provision.aspx) |
| Latvia / Riga | `lv/countrywide` | `CC-BY-4.0` | [State Address Register](https://data.gov.lv/dati/dataset/varis-atvertie-dati) |
| Italy / Rome | `it/countrywide` | `CC-BY-4.0` | [Italian data catalogue for ANNCSU](https://www.dati.gov.it/node/view-dataset/dataset?id=c069fc68-1d79-4eb4-a01f-c78da6bd053f) |
| Taiwan / Taipei | `tw/tpe/regionwide` | `CC-BY-4.0` | [Municipal doorplate dataset](https://data.taipei/dataset/detail?id=b7c8e724-1e98-45ee-a0bd-f3840623ed97) and [Taiwan government licence § 4(2) on CC BY compatibility](https://data.gov.tw/license) |

The five new CC0 and [DL-DE Zero](https://docs.fitko.de/govdata/docs/terms/dl-de-0-20/)
entries permit clean physical print. The ten new CC BY entries permit the
credited digital map, preview GeoJSON, and shared digital PDF and address
list. The shared PDF derives its credits from stored metadata at generation
time, with notices on each page. The physical S-12 and mixed-format bulk
export gates remain in place for the attributed sources.

### Open issues from the wider public check

- Estonia (`ee/countrywide`) and São Paulo (`br/sp/statewide`) say
  `LicenseRef-Proprietary` in the release despite the CC0 documentation.
  [The Estonian publisher explicitly licenses address-point attributes under CC0](https://aks.geoportaal.ee/aks-ogc).
  Direct publisher ingestion or a corrected Overture record are viable routes,
  but the conflicting Overture records remain excluded.
- The same runtime label appeared in the sampled sources for Australia, Canada,
  Croatia, the Faroes, Greenland, Hong Kong, Iceland, Liechtenstein, Mexico,
  Serbia, Singapore, Switzerland, Uruguay and Massachusetts. Each requires
  source-specific reconciliation or direct ingestion.
- Paris (`fr/75/statewide`) and Nouméa (`nc/countrywide`) report `etalab-2.0`.
  Ljubljana reports GURS under CC BY 4.0. These publishers require a source
  data date. The Overture record update fields were observed, but their
  equivalence to the publisher's source edition has not been established.
- Positive license signals in Chile, Colombia, Lithuania, Portugal, Spain and
  Poland require precise source and attribution checks before enabling them.
  Japan also needs a check that the sampled block-level points are suitable for
  a house-address workflow. The Papeete sample contained no address records.
- Denmark stays with DAR. A public area without an approved match continues to
  show limited coverage. Unknown countries, unknown dataset IDs and mismatched
  or mixed provenance stay gated.


### Independent manual S-12 fronts

Attribution-required address memberships remain intact for digital use. A
separate `manual_print_rows` field may hold independently obtained street
names, numbers and optional visit counts; the editor does not prefill these
from source data and requires an explicit independent-source confirmation.
Only the physical front print path may substitute these rows, including its
visit total; the original S-12 layout and print revision checks stay intact.
Removing the rows restores the source-based print gate. This is not a license
exception for transcription or transformation of protected datasets. The
existing restrictions on mixed-format exports remain pending separate provenance
review. Physical IB backs and the local physical IB overview may use separately
confirmed, independently obtained street/house-number fields for restricted IB
entries, without changing the digital address, link or private recorded date.
An empty IB back does not reproduce address data. A missing independent address
blocks the entire physical output rather than omitting an IB. Changes to the
underlying address invalidate a prior print override unless independently
confirmed again. No new source licenses are approved by this change.

## Registry version 3 — 29 November 2026

The [36 public sample audit](https://github.com/Bib007/LTM-Local-Territory-Manager/actions/runs/46302326372) requested the pinned 2026-11-18.0 release and observed exact source IDs and CC-BY-4.0 values. The following four additional sources are enabled for attributed digital use and shared PDFs only. Clean physical print and uncredited exports remain gated. No countrywide completeness is inferred.

| Source | Valid observed in first public sample | Publisher evidence |
|---|---:|---|
| AT / `at/countrywide` | 1086 | [© Österreichisches Adressregister; Datenquelle: BEV](https://www.bev.gv.at/Services/Downloads/Produktbezogene-Downloads/Unentgeltliche-Produkte/Adressregister.html) |
| LT / `lt/countrywide` | 269 | [Valstybės įmonė Registrų centras](https://www.registrucentras.lt/atviri-duomenys-ir-statistika/adresu-registro-pirminiai-duomenys-raw-data) |
| PT / `pt/countrywide` | 7033 | [Instituto Nacional de Estatística (INE)](https://dados.gov.pt/en/datasets/base-nacional-de-moradas) |
| CO / `co/countrywide` | 2058 | [Departamento Administrativo Nacional de Estadística - DANE: www.dane.gov.co](https://geoportal.dane.gov.co/acerca-del-geoportal/licencia-y-condiciones-de-uso/) |

Portugal's publisher describes mainland coverage; the website must not imply that island addresses are verified. Lithuania's [national open data catalogue](https://data.gov.lt/datasets/?selected_facets=category_exact%3A244&selected_facets=organization_exact%3A9) and Overture's [attribution list](https://docs.overturemaps.org/attribution/) corroborate its publisher and licence. Portugal also returned 4,317 valid addresses in Porto. Chile's general publisher terms mention CC BY-SA while the sample reports CC BY; keep it excluded until dataset-specific terms are reconciled. Spain's IGN attribution policy needs product-specific credit and date assessment; France and New Caledonia need the verified source date for Etalab. Poland's public-domain marker needs source-specific legal review. Quebec, the US NAD and German states have positive observations but are not enabled in this batch pending region-specific source/credit and coverage review. No changes to existing stored data.

## Registry version 4 — German states and Québec

Source IDs and license strings were observed in the [same pinned public sample audit](https://github.com/Bib007/LTM-Local-Territory-Manager/actions/runs/46302326372). Overture's [attribution register](https://docs.overturemaps.org/attribution/) confirms the providers and license families. The following are source-level approvals, not complete coverage claims. All require visible attribution and keep clean physical output blocked. CC BY rows use the existing attributed digital/shared-PDF path; German BY rows use the more restrictive Brandenburg-equivalent local digital policy (shared PDF remains gated).

| Source | License | Valid sample records | Publisher evidence |
|---|---|---:|---|
| DE / `de/hb/statewide` | CC-BY-4.0 | 870 | [Landesamt GeoInformation Bremen](https://www.geo.bremen.de/produkte/katasterprodukte/hausumringe-und-hauskoordinaten-12289) |
| DE / `de/ni/statewide` | CC-BY-4.0 | 482 | [Landesamt für Geoinformation und Landesvermessung Niedersachsen (LGLN)](https://ni-lgln-opengeodata.hub.arcgis.com/) |
| DE / `de/sh/statewide` | CC-BY-4.0 | 357 | [©GeoBasis-DE/LVermGeo SH/CC BY 4.0 (Quelle verändert)](https://geodaten.schleswig-holstein.de/gaialight-sh/_apps/dladownload/lizenz.html) |
| DE / `de/mv/statewide` | CC-BY-4.0 | 755 | [© GeoBasis-DE/M-V; Landesamt für innere Verwaltung Mecklenburg-Vorpommern](https://laiv.geodaten-mv.de/afgvk/Liegenschaftskataster/Beschreibung?produkt=HK) |
| DE / `de/hh/statewide` | DL-DE-BY-2.0 | 515 | [Freie und Hansestadt Hamburg, Landesbetrieb Geoinformation und Vermessung (LGV)](https://archiv.transparenz.hamburg.de/hmbtgarchive/HMDK/trefferanzeige_48868_snap_23.HTML) |
| DE / `de/bw/statewide` | DL-DE-BY-2.0 | 303 | [LGL Baden-Württemberg (2026, Jahr des Datenbezugs durch Overture)](https://www.daten-bw.de/suche/daten/alkis-hauskoordinaten?ids=3a4ac012-1b25-4145-b81a-dc508da6a534) |
| DE / `de/sn/statewide` | DL-DE-BY-2.0 | 276 | [Landesamt für Geobasisinformation Sachsen (GeoSN)](https://www.geodaten.sachsen.de/downloadbereich-hauskoordinaten-4172.html) |
| DE / `de/th/statewide` | DL-DE-BY-2.0 | 1220 | [© GDI-Th; Freistaat Thüringen](https://geoportal.thueringen.de/gdi-th/download-offene-geodaten) |
| DE / `de/rp/statewide` | DL-DE-BY-2.0 | 1179 | [© GeoBasis-DE / LVermGeoRP (2026, Jahr des Datenbezugs durch Overture); www.lvermgeo.rlp.de](https://lvermgeo.rlp.de/geodaten-geoshop/open-data) |
| DE / `de/st/statewide` | DL-DE-BY-2.0 | 261 | [© GeoBasis-DE / LVermGeo ST (2026, Jahr des Datenbezugs durch Overture)](https://www.geodatenportal.sachsen-anhalt.de/) |
| CA / `ca/qc/province` | CC-BY-4.0 | 15991 | [Gouvernement du Québec – Ministère des Ressources naturelles et des Forêts](https://www.donneesquebec.ca/recherche/dataset/adresses-quebec) |

German BY notices follow the provider names, license and adaptation notice, including 2026 where the publisher requests the year of data acquisition (Overture's listed access is 2026-11-17). Recheck on release changes. Supplementary official terms: [Bremen open data](https://www.geo.bremen.de/open-data-landingpage-15613), [Mecklenburg-Vorpommern terms](https://laiv.geodaten-mv.de/afgvk/Sonstiges/Nutzungsbedingungen), [Saxony terms](https://www.geodaten.sachsen.de/rechtsgrundlagen-und-nutzungsbedingungen-4509.html), [Rheinland-Pfalz credit](https://www.geoportal.rlp.de/mapbender/php/mod_getWmcDisclaimer.php?hostName=&id=24893&languageCode=de&withHeader=true). No approval for remaining Canada, Bavaria, Saarland, Spain, Poland or Etalab sources in this batch. Spain requires verified product/date credit; Poland's law requires further exact data-source assessment. Bavaria returned no addresses in the public sample; Saarland's prescribed current credit/date still needs reconciliation.

## Registry version 5 — United States and two Polish regions

The same [public sample audit](https://github.com/Bib007/LTM-Local-Territory-Manager/actions/runs/46302326372) observed 457 valid Seattle records with the exact dataset name `National Address Database` and license `LicenseRef-Public-Domain-US`. The [USDOT NAD disclaimer](https://www.transportation.gov/mission/open/gis/national-address-database/national-address-database-nad-disclaimer), updated January 9 2026, explicitly states that the NAD is a federal-government work under 17 U.S.C. § 105 and available for reuse without copyright restrictions; it disclaims accuracy/completeness and notes state restrictions on mailing-list use. LTM uses the approved NAD source for geographical visit planning, not postal mailing lists. Keep the disclaimer in digital source notices and preserve exact provenance. Clean S-12 print and credited digital PDF are permitted for this exact NAD combination; other US sources and mixed unapproved provenance remain blocked. National scope is partial, not verified nationwide coverage. Boston and NYC sampled proprietary-marked records; no blanket US approval.

Poland: Overture's [address attribution](https://docs.overturemaps.org/attribution/) identifies the Polish Geodesy and Cartography Law and no conditions on access/use. The [law](https://eli.gov.pl/api/acts/DU/2024/1151/text.html), arts. 40a(2), 40c(5), and the [GUGiK public address download](https://www.gov.pl/web/gugik/adres-uniwersalny-dostepny-w-serwisie-wwwgeoportalgovpl) support use of PRG address records. The exact observed identifiers `pl/mazowieckie` (Warsaw, 233) and `pl/malopolskie` (Kraków, 738) are approved for attributed digital maps and shared PDF. Clean physical outputs remain conservatively gated until the dataset-specific print review is completed. Other Polish regional identifiers remain excluded.

## Registry v6 — additional California counties and Saarland

[US public sample run](https://github.com/Bib007/LTM-Local-Territory-Manager/actions/runs/46304227535): 6,040 San Francisco records (PDDL-1.0), 2,400 San Diego records (LicenseRef-Public-Domain-US-CA-Law). [Official San Francisco dataset](https://data.sf.gov/d/ramy-di5m) explicitly uses PDDL; [Overture attribution](https://docs.overturemaps.org/attribution/) matches. Clean print and credited digital sharing allowed. San Diego's [situs address dataset](https://data.sandiego.gov/datasets/gis-address-points-apn/) and Overture's explicit public-domain classification under [County of Santa Clara v. Superior Court](https://law.justia.com/cases/california/court-of-appeal/2009/h031658/) support reuse. Conservative credited digital-only policy; clean print remains gated. Sacramento stays excluded: Overture's attribution lists CC BY 4.0 but the actual sample reports California-law public domain. No approval for proprietary-marked records.

NAD was observed in Seattle, Chicago, Dallas, Houston, Atlanta, Salt Lake City, Anchorage, Nashville, Baltimore, Charlotte, Indianapolis and Columbus. These samples establish presence, not state or national completeness.

Saarland: 471 valid records in [original sample](https://github.com/Bib007/LTM-Local-Territory-Manager/actions/runs/46302326372), matching DL-DE-BY-2.0. [Official metadata](https://www.distributions.informationgrid.eu/freitextsuche?maintain=Niedersachsen%3BSaarland&productgroup=at3%3Bat14&q=name) prescribes © GeoBasis DE/LVGL-SL (year). Overture records access on 2026-11-17; use the year 2026 and keep the required notice. Local digital maps only, as with Brandenburg; shared PDF and clean print blocked. Bavaria remains unverified. Spain, Slovenia and Etalab sources still require exact source-edition date evidence. No automatic permission expansion.

## Registry v7 — Spain

The [public sample audit](https://github.com/Bib007/LTM-Local-Territory-Manager/actions/runs/46302326372) observed 2,256 Madrid and 1,503 Barcelona records from the exact es/countrywide dataset, CC-BY-4.0. [Overture's attribution](https://docs.overturemaps.org/attribution/) and [OpenAddresses source configuration](https://github.com/openaddresses/openaddresses/blob/master/sources/es/countrywide.json) identify SCNE/CNIG, 52 regional packages, and CC BY 4.0. The official [SCNE product table](https://www.scne.es/tablaProductos.php) specifies "CartoCiudad Continua CC-BY 4.0 scne.es" as the attribution, with "Continua" in the date field. Section 4 of the [IGN license](https://www.ign.es/resources/licencia/Condiciones_licenciaUso_IGN.pdf) requires the derived-work prefix. Use that specific notice, retain exact provenance and gate clean physical print; digital map and attributed PDF allowed. No guessed source-edition date. Declared national source scope, not verified address completeness. Slovenia and Etalab remain gated until actual publisher date evidence is established.

## Registry v8 — Poland and Taiwan regional expansion

[40 public-area sample audit](https://github.com/Bib007/LTM-Local-Territory-Manager/actions/runs/46305735802) confirms exact source IDs for all 14 remaining Polish voivodeships, with the same Polish Geodesy Law marker as v5. [GUGiK national PRG address data](https://www.gov.pl/web/gugik/dane-adresowe-dostepne-do-pobrania-w-nowej-strukturze), [the law](https://eli.gov.pl/api/acts/DU/2024/1151/text.html) and [Overture source attribution](https://docs.overturemaps.org/attribution/) support the same credited digital/shared-PDF policy. All 16 Polish regions now have at least one reviewed source, not a guarantee of every address. Taiwan: exact source metadata and the listed regional publisher in Overture's attribution register corroborate each row. [Taiwan Government Open Data License §4(2)](https://data.gov.tw/license) confirms CC BY 4.0 compatibility. Some publisher links could not be fetched during this review; their URLs and licence come from Overture's official source list. Keep physical clean print gated for all newly approved sources. Chiayi, Nantou and Yilan returned no valid addresses, so remain unapproved. Other country candidates had proprietary markers and remain gated. No user data touched.

| Source | Valid sample records | Publisher |
|---|---:|---|
| PL / `pl/pomorskie` | 313 | [Główny Urząd Geodezji i Kartografii (GUGiK) / Pomorskie](https://www.gov.pl/web/gugik/dane-adresowe-dostepne-do-pobrania-w-nowej-strukturze) |
| PL / `pl/dolnoslaskie` | 755 | [Główny Urząd Geodezji i Kartografii (GUGiK) / Dolnośląskie](https://www.gov.pl/web/gugik/dane-adresowe-dostepne-do-pobrania-w-nowej-strukturze) |
| PL / `pl/wielkopolskie` | 721 | [Główny Urząd Geodezji i Kartografii (GUGiK) / Wielkopolskie](https://www.gov.pl/web/gugik/dane-adresowe-dostepne-do-pobrania-w-nowej-strukturze) |
| PL / `pl/lodzkie` | 341 | [Główny Urząd Geodezji i Kartografii (GUGiK) / Łódzkie](https://www.gov.pl/web/gugik/dane-adresowe-dostepne-do-pobrania-w-nowej-strukturze) |
| PL / `pl/slaskie` | 532 | [Główny Urząd Geodezji i Kartografii (GUGiK) / Śląskie](https://www.gov.pl/web/gugik/dane-adresowe-dostepne-do-pobrania-w-nowej-strukturze) |
| PL / `pl/lubelskie` | 407 | [Główny Urząd Geodezji i Kartografii (GUGiK) / Lubelskie](https://www.gov.pl/web/gugik/dane-adresowe-dostepne-do-pobrania-w-nowej-strukturze) |
| PL / `pl/podlaskie` | 235 | [Główny Urząd Geodezji i Kartografii (GUGiK) / Podlaskie](https://www.gov.pl/web/gugik/dane-adresowe-dostepne-do-pobrania-w-nowej-strukturze) |
| PL / `pl/zachodniopomorskie` | 543 | [Główny Urząd Geodezji i Kartografii (GUGiK) / Zachodniopomorskie](https://www.gov.pl/web/gugik/dane-adresowe-dostepne-do-pobrania-w-nowej-strukturze) |
| PL / `pl/swietokrzyskie` | 377 | [Główny Urząd Geodezji i Kartografii (GUGiK) / Świętokrzyskie](https://www.gov.pl/web/gugik/dane-adresowe-dostepne-do-pobrania-w-nowej-strukturze) |
| PL / `pl/podkarpackie` | 429 | [Główny Urząd Geodezji i Kartografii (GUGiK) / Podkarpackie](https://www.gov.pl/web/gugik/dane-adresowe-dostepne-do-pobrania-w-nowej-strukturze) |
| PL / `pl/opolskie` | 638 | [Główny Urząd Geodezji i Kartografii (GUGiK) / Opolskie](https://www.gov.pl/web/gugik/dane-adresowe-dostepne-do-pobrania-w-nowej-strukturze) |
| PL / `pl/warminsko-mazurskie` | 371 | [Główny Urząd Geodezji i Kartografii (GUGiK) / Warmińsko-Mazurskie](https://www.gov.pl/web/gugik/dane-adresowe-dostepne-do-pobrania-w-nowej-strukturze) |
| PL / `pl/lubuskie` | 899 | [Główny Urząd Geodezji i Kartografii (GUGiK) / Lubuskie](https://www.gov.pl/web/gugik/dane-adresowe-dostepne-do-pobrania-w-nowej-strukturze) |
| PL / `pl/kujawsko-pomorskie` | 361 | [Główny Urząd Geodezji i Kartografii (GUGiK) / Kujawsko-Pomorskie](https://www.gov.pl/web/gugik/dane-adresowe-dostepne-do-pobrania-w-nowej-strukturze) |
| TW / `tw/nwt/regionwide` | 14585 | [New Taipei City Government Civil Affairs Bureau](https://data.gov.tw/dataset/168887) |
| TW / `tw/tao/regionwide` | 14681 | [Taoyuan City Government Civil Affairs Bureau](https://data.gov.tw/dataset/157689) |
| TW / `tw/hsz/regionwide` | 9758 | [Hsinchu City Civil Affairs Office](https://data.gov.tw/dataset/157547) |
| TW / `tw/tnn/regionwide` | 9605 | [Tainan City Government Civil Affairs Bureau](https://data.gov.tw/dataset/120044) |
| TW / `tw/khh/regionwide` | 15201 | [Kaohsiung City Government Civil Affairs Bureau](https://data.gov.tw/dataset/172400) |
| TW / `tw/txg/regionwide` | 12171 | [Taichung City Government Civil Affairs Bureau](https://data.gov.tw/dataset/172808) |
| TW / `tw/kee/regionwide` | 12383 | [Keelung City Government Civil Affairs Bureau](https://www.klcg.gov.tw/tw/civil/2209-292163.html) |
| TW / `tw/cha/regionwide` | 7851 | [Changhua County Government Civil Affairs Office](https://data.gov.tw/dataset/170727) |
| TW / `tw/hua/regionwide` | 7004 | [Hualien County Government](https://data.gov.tw/dataset/175221) |
| TW / `tw/pif/regionwide` | 5233 | [Pingtung County Government](https://data.gov.tw/dataset/170847) |
| TW / `tw/mia/regionwide-zh` | 6612 | [Miaoli Civil Affairs Office](https://data.gov.tw/dataset/178083) |

## Registry v9 — five additional Taiwan regions

[Public sample audit](https://github.com/Bib007/LTM-Local-Territory-Manager/actions/runs/46307099655) observed exact CC-BY-4.0 metadata for these sources in release 2026-11-18.0. [Overture attribution](https://docs.overturemaps.org/attribution/) and [Taiwan government licence](https://data.gov.tw/license) corroborate publisher and CC BY compatibility. Digital maps and credited shared PDFs permitted; clean physical print remains gated. Samples do not establish regional completeness.

| Source | Valid records | Publisher |
|---|---:|---|
| TW / `tw/hsq/regionwide` | 6274 | [Hsinchu County Civil Affairs Office](https://data.gov.tw/dataset/172380) |
| TW / `tw/yun/regionwide` | 6989 | [Yunlin County Government](https://data.gov.tw/dataset/166201) |
| TW / `tw/ttt/regionwide` | 3535 | [Taitung County Government](https://data.gov.tw/dataset/165619) |
| TW / `tw/kin/regionwide` | 3710 | [Kinmen County Civil Affairs Office](https://data.gov.tw/dataset/171571) |
| TW / `tw/pen/regionwide` | 4118 | [Penghu County Government](https://data.gov.tw/dataset/170852) |
