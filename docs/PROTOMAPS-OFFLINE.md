# Offline basemap — implementation checkpoint

The official Protomaps regional extraction workflow downloads part of a PMTiles
archive, not tiles from the public OpenStreetMap raster tile service.
See https://docs.protomaps.com/basemaps/downloads and
https://docs.protomaps.com/pmtiles/cli#extract.

Implemented foundation: `distrikt/app/offline_basemap.py`. The helper computes a
bounded regional rectangle from the congregation boundary, uses a fixed dated
Protomaps build URL, verifies a temporary PMTiles v3 archive using the official
CLI, and atomically replaces the previous archive only after validation.
The reported bounds are not proof that every tile in the region exists.
The 1 GiB limit validates the result, not the space consumed while extracting.
All regression tests use fake files and a fake subprocess.

Not yet a user-facing feature: the application must not show a completed
offline-download switch until the following work is done.

- Package a pinned, checksum-verified official go-pmtiles CLI for Windows,
  both Mac architectures and each supported HA architecture. Reserve disk
  space, enforce download limits while extracting, and use the existing
  authenticated download job/permissions and persistent external-data switch.
- Bundle and license the Protomaps Leaflet renderer locally (5.x compatible
  with the v4 basemap) and all required local fonts/assets. No CDN at runtime.
  Leaflet support is in maintenance mode; isolate the integration so the
  renderer can be replaced later.
- Serve the fixed archive through an authenticated same-origin Range endpoint.
  Test permissions, HA proxy behaviour, bounded reads, cache invalidation and
  cancellation. Do not expose arbitrary files or remote URLs.
- Integrate map rendering, report/PDF capture and offline map export, then test
  missing coverage, interrupted downloads, restart and multi-client setting
  changes with fictional data. Preserve existing map data as fallback.
- Display OpenStreetMap attribution whenever its map background is displayed,
  including printed/PDF maps containing that background. Purely user-edited
  text lists are a distinct case.

Protomaps basemap data is an ODbL Produced Work. A full planet archive is
unnecessary. Download a local regional extract; do not hotlink daily builds for
normal map display. The source URLs rotate, so a production build selector
must use the provider's actual published build inventory, not guess a date.

Anonymization is not part of beta.8.
