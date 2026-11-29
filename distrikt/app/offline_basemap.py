"""Prepare a regional Protomaps archive without downloading public OSM raster tiles.

The CLI path is supplied by trusted installation code, never by an HTTP request.
No address, territory name, publisher, note or other private data is sent.
This module is deliberately independent of the renderer and server endpoints.
"""
import math
import os
from datetime import date, datetime
from pathlib import Path
import struct
import subprocess
import tempfile

MAX_LAT = 85.05112878
MAX_ZOOM = 15
MAX_DETAIL_TILES = 25000
MAX_BYTES = 1024 * 1024 * 1024
ARCHIVE = 'offline-basemap.pmtiles'


def regional_bounds(points):
    """Return west,south,east,north with modest context around the boundary."""
    if not isinstance(points, (tuple, list)) or not 3 <= len(points) <= 5000:
        raise ValueError('Gem den samlede distriktsgrænse først.')
    for p in points:
        if (not isinstance(p, (tuple, list)) or len(p) != 2
                or any(type(v) not in (int, float) or not math.isfinite(v) for v in p)
                or not -180 <= p[0] <= 180 or not -MAX_LAT <= p[1] <= MAX_LAT):
            raise ValueError('Ugyldig distriktsgrænse.')
    xs, ys = zip(*points)
    west, east, south, north = min(xs), max(xs), min(ys), max(ys)
    if west >= east or south >= north or east-west >= 180:
        raise ValueError('Distriktsgrænsen kan ikke bruges til kortpakken.')
    # Roughly 500 metres of context, including at high latitudes.
    pad = .005
    pad_x = pad / max(.08, math.cos(math.radians(max(abs(south), abs(north)))))
    bbox = (max(-180, west-pad_x), max(-MAX_LAT, south-pad),
            min(180, east+pad_x), min(MAX_LAT, north+pad))
    def tile_y(lat):
        return (1-math.asinh(math.tan(math.radians(lat)))/math.pi)/2 * (2**MAX_ZOOM)
    def tile_x(lon):
        return (lon+180)/360 * (2**MAX_ZOOM)
    w,s,e,n = bbox
    count = (math.floor(tile_x(e))-math.floor(tile_x(w))+1) * (
        math.floor(tile_y(s))-math.floor(tile_y(n))+1)
    if count > MAX_DETAIL_TILES:
        raise ValueError('Området er for stort til én kortpakke. Vælg et mindre område.')
    return bbox


def build_url(build_date):
    if not isinstance(build_date, str) or len(build_date) != 8 or not build_date.isascii() or not build_date.isdigit():
        raise ValueError('Vælg en gyldig Protomaps-builddato (ÅÅÅÅMMDD).')
    try:
        parsed = datetime.strptime(build_date, '%Y%m%d').date()
    except ValueError:
        raise ValueError('Vælg en gyldig Protomaps-builddato (ÅÅÅÅMMDD).') from None
    if parsed > date.today():
        raise ValueError('Kortpakkens dato ligger i fremtiden.')
    return 'https://build.protomaps.com/' + build_date + '.pmtiles'


def archive_info(path):
    """Read the fixed v3 header without loading the archive or untrusted metadata."""
    path = Path(path)
    with path.open('rb') as f:
        header = f.read(127)
        size = os.fstat(f.fileno()).st_size
    if (len(header) != 127 or header[:8] != b'PMTiles\x03'
            or size > MAX_BYTES or header[99] != 1 or header[100] != 0
            or header[101] != MAX_ZOOM):
        raise ValueError('Ugyldig eller ikke understøttet Protomaps-kortpakke.')
    # PMTiles v3: root, metadata, leaves and tile data offsets/lengths.
    for start, length in struct.iter_unpack('<QQ', header[8:72]):
        if start < 127 or start > size or length > size-start:
            raise ValueError('Kortpakken er ufuldstændig.')
    if not struct.unpack_from('<Q', header, 16)[0] or not struct.unpack_from('<Q', header, 64)[0]:
        raise ValueError('Kortpakken indeholder ingen kortdata.')
    bounds = tuple(v/1e7 for v in struct.unpack_from('<iiii', header, 102))
    w,s,e,n = bounds
    if not (-180 <= w < e <= 180 and -90 <= s < n <= 90):
        raise ValueError('Kortpakken har ugyldige grænser.')
    return {'bytes':size, 'bounds':bounds, 'maxzoom':header[101]}


def contains_bounds(bounds, requested, tolerance=1e-6):
    w,s,e,n = bounds
    rw,rs,re,rn = requested
    return w <= rw+tolerance and s <= rs+tolerance and e >= re-tolerance and n >= rn-tolerance


def status(root, points):
    """Report archive bounds, not a guarantee that every individual tile exists."""
    requested = regional_bounds(points)
    try:
        info = archive_info(Path(root)/ARCHIVE)
    except (OSError, ValueError):
        return {'available':False,'bounds_cover_area':False}
    return {**info,'available':True,'bounds_cover_area':contains_bounds(info['bounds'],requested)}


def extract(root, points, build_date, cli, *, runner=subprocess.run, progress=lambda **kw:None):
    """Extract and verify a regional archive, then replace only on success.

    Only one caller may invoke this per store at a time. The production caller
    must also enforce the external-data switch and reserve sufficient disk space.
    A fixed executable path must be supplied by the installer.
    """
    bbox = regional_bounds(points)
    url = build_url(build_date)
    cli = Path(cli)
    if not cli.is_absolute() or not cli.is_file():
        raise ValueError('Protomaps-værktøjet er ikke installeret.')
    root = Path(root)
    target = root / ARCHIVE
    with tempfile.TemporaryDirectory(prefix='.offline-basemap-', dir=root) as work:
        staged = Path(work)/ARCHIVE
        def run(args, timeout):
            try:
                runner([str(cli), *args], check=True, timeout=timeout,
                       stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            except (OSError, subprocess.SubprocessError):
                raise ValueError('Kortpakken kunne ikke hentes eller kontrolleres. Tidligere kortdata er bevaret.') from None
        progress(message='Henter Protomaps-kortpakke…', completed=0, total=2)
        run(['extract',url,str(staged),'--bbox='+','.join(f'{v:.8f}' for v in bbox),
             '--maxzoom=15','--download-threads=2'], 1800)
        try:
            info = archive_info(staged)
        except OSError:
            raise ValueError('Kortpakken blev ikke hentet.') from None
        if not contains_bounds(info['bounds'], bbox):
            raise ValueError('Kortpakken dækker ikke hele det ønskede område.')
        progress(message='Kontrollerer kortpakken…', completed=1, total=2)
        run(['verify',str(staged)], 120)
        os.replace(staged,target)
    progress(message='Kortpakken er gemt lokalt.', completed=2, total=2)
    return {**info,'bounds_cover_area':True}
