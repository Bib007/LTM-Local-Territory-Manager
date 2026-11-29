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
