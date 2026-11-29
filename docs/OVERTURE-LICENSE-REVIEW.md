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