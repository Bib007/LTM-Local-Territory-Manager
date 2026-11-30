# International address source — experimental Overture probe

Status: development only. No database imports, no LTM UI change, no automatic external downloads in the released application. Keep the user-tested Territory Helper migration and DAR implementation unchanged.

## Public data probe

Official source: https://docs.overturemaps.org/guides/addresses/
Client: https://docs.overturemaps.org/getting-data/overturemaps-py/
Schema: https://docs.overturemaps.org/schema/reference/addresses/address/
Attribution: https://docs.overturemaps.org/attribution/

Use a separate Python 3.11+ development environment. The official client has native dependencies; do not add these to current Mac/HA/Windows packages yet.

    python3 -m venv .venv-overture
    source .venv-overture/bin/activate
    python -m pip install overturemaps==2.1.1
    python scripts/probe_overture_addresses.py --bbox=-71.068,42.353,-71.058,42.363

This is a small public Boston example from the Overture documentation, not a congregation boundary. Repeat with a public European test area. The script can also inspect a file downloaded using Overture Explorer. It reports counts, missing postcodes, units, duplicates and source licenses; it does not write address records or modify application settings.

## Integration milestones

1. Confirm live downloads, duration, memory and transfer sizes for representative public locations. Check Mac arm64, Intel, Windows and HA supported architectures before selecting the production packaging. Pin and audit dependencies. Avoid downloading whole-country or world datasets.
2. Separate WGS84 validation from DAR-specific validation. Support country, locality, optional postal code, international house numbers and secondary units in the storage model. Preserve every existing DAR ID and card membership. Do not merge identities across providers based on street and postcode.
3. Inspect all Danish assumptions in range parsing, filters, map initialization, boundary import, address identity, printable street grouping, Territory Helper export, backup and restore. Keep old settings and data compatible.
4. Implement an isolated downloader that queries a bounded area, filters locally to the saved polygon, previews counts and incomplete records, then saves public data after explicit confirmation. Keep original provider ID, release, provenance and license. Never upload IB, people, assignment history or names of territories. Preserve source-specific attribution.
5. Reuse geographic selection after validation. Suggest new/changed addresses conservatively; absence from an Overture release is not evidence of retirement. Never retire DAR records or alter an existing card assignment by changing providers.
6. Verify on fictional datasets covering US ZIP+4, British alphanumeric postcodes, German/French house numbers, missing postcodes, duplicate streets in multiple towns, distinct countries, non-Danish coordinates, units, imported boundaries, IB and loan history. Require a real native build and end-to-end tests before marking Overture available in settings.

The data is freely accessible without an API key, not a guaranteed service-level agreement. Source-specific licensing and attribution must be observed. Coverage varies; missing fields must never be fabricated.

## License gate and first Mac preview (2026-11-28)
Amsterdam BAG Light rows report CC0-1.0; Massachusetts `us/ma/statewide` rows report LicenseRef-Proprietary even though https://docs.overturemaps.org/attribution/ lists MassGIS as public domain. Do not assume a blanket license. Initial preview accepts only records whose every source has a known dataset and explicit CC0-1.0; missing, mixed or other licenses are excluded. Preserve all source metadata in the downloadable GeoJSON. Do not infer retirement from absence. This build is intentionally read-only: Settings → Connections → Overture preview, public bounding box, counts/sample and downloadable CC0 GeoJSON. The Danish database schema is unchanged. The bundled experimental client is Mac arm64 only for this preview; normal release workflows are unchanged. No private data sent.

## First integration
Live Overture address download by visible viewport or saved main boundary, using the existing download jobs and local geographic store. Each completed tile is persisted; reruns revisit tiles and keep existing addresses. Changed existing rows enter the address-change review; absence is not retirement. CC0 only, non-Danish addresses only for now to avoid cross-provider duplicate assignments. International numbers remain literal and locality/country/source ID are retained. Danish coordinate transforms keep explicit Danish validation. Road/postcode downloads, international range matching and scheduled update parity are not yet enabled. Further tests are needed for IB, import/export, duplicate resolution, and all international formats before general release.

## Brandenburg follow-up
Public Biesenthal probe on 2026-11-28: 495 valid records from de/bb/statewide, all DL-DE-BY-2.0, no format rejections. Permit only this reviewed dataset/country/license combination in addition to CC0. Persist a source notice and show it in the local UI and GeoJSON. Gate card print, shared publishing, PNG and card/archive exports for affected cards pending full attribution-layout audit. Other license records remain excluded. A warning about rejected licenses is not a failed tile. See https://docs.overturemaps.org/attribution/ and https://www.govdata.de/dl-de/by-2-0.

## Street list layout and bounded street/postcode downloads
Settings allow locality or postcode grouping and auto/parity/exact numbering. Missing locality retains postcode separation rather than assuming same street. Auto compresses adjacent explicit numbers on a side only for supported countries; unknown or unusual numbers remain literal. Existing saved Overture cards recompute street rows when preferences change; address IDs and history are not altered. Viewport road/postcode download filters actual records from a user-selected area; it is not proof of a complete street or postcode. Whole-area search would require a reliable geographic index or bounded geocoder and coverage verification. Coordinate matching should use local cached addresses with exact number/unit and unique spatial match; scheduled refresh must never infer retirement from absence.

## Experimental follow-up

Home Assistant can schedule a scan of the saved overall boundary for the
reviewed Overture release. A paused scan resumes with the first unfinished
tile. Once it finishes, the same release and boundary are skipped on later
scheduled runs. New and changed rows require review. An address missing from
a scan stays active. A new source ID at the same normalized local address
is counted for manual review and never inherits a card assignment or IB.

Street and postcode downloads still cover the selected map area. A complete
lookup would need a verified index that maps the selected country, locality
and street or postcode to all relevant spatial partitions for the reviewed
release. Overture's spatial file index identifies Parquet files overlapping
known bounds. It does not establish the full extent of a street or postcode
from its name or code.

Candidate national index sources are [PDOK BAG Features](https://api.pdok.nl/kadaster/bag/ogc/v2/collections/adres/schema?f=html&lang=en)
for the Netherlands and the [LGB Gazetteer WFS](https://geoportal.brandenburg.de/detailansichtdienst/render?url=https%3A%2F%2Fgeoportal.brandenburg.de%2Fgs-json%2Fxml%3Ffileid%3Df847f01b-0c2e-4e84-9e51-4534e064ced6)
for Brandenburg. These have useful street, locality and postcode fields or
layers. They are separately updated products. Before using either as an index,
verify pagination, geographic and historical coverage against the pinned
Overture release, and the source terms for the index itself.

The experimental platform workflow prepares a portable Windows bundle, an
Intel Mac DMG and Home Assistant images for amd64 and aarch64. Its smoke tests
run without private records. These packages need successful runs on their
target platforms before they can be considered verified.
