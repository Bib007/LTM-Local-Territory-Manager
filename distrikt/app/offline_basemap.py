"""Prepare a regional Protomaps archive without downloading public OSM raster tiles.

The CLI path is supplied by trusted installation code, never by an HTTP request.
No address, territory name, publisher, note or other private data is sent.
This module is deliberately independent of the renderer and server endpoints.
"""
import math
import json
import re
import urllib.request
import urllib.error
import os
from datetime import date, datetime
from pathlib import Path
import struct
import subprocess
import shutil
import time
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


def latest_build(*, opener=None):
    if opener is None:
        from offline_tools import open_https
        opener=open_https
    request=urllib.request.Request('https://build-metadata.protomaps.dev/builds.json',headers={'User-Agent':'LTM offline maps','Accept':'application/json'})
    try:
        with opener(request,timeout=30) as response:raw=response.read(2*1024*1024+1)
        if len(raw)>2*1024*1024:raise ValueError()
        rows=json.loads(raw)
        if not isinstance(rows,list):raise ValueError()
        dates=[]
        for row in rows:
            key=row.get('key','') if isinstance(row,dict) else ''
            if isinstance(key,str) and re.fullmatch(r'[0-9]{8}\.pmtiles',key):
                try:build_url(key[:8]);dates.append(key[:8])
                except ValueError:pass
        if not dates:raise ValueError()
        return max(dates)
    except (OSError,ValueError,TypeError,urllib.error.URLError):
        raise ValueError('Protomaps: listen over tilgængelige kortpakker kunne ikke hentes.') from None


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
    try:
        path=Path(root)/ARCHIVE
        info=archive_info(path)
        version=str(path.stat().st_mtime_ns)
    except (OSError, ValueError):
        return {'available':False,'bounds_cover_area':False}
    try:covered=contains_bounds(info['bounds'],regional_bounds(points))
    except ValueError:covered=False
    return {**info,'available':True,'bounds_cover_area':covered,'version':version}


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
    if runner is subprocess.run and shutil.disk_usage(root).free<MAX_BYTES+128*1024*1024:
        raise ValueError('Der er ikke tilstrækkelig ledig plads til offlinekortet.')
    with tempfile.TemporaryDirectory(prefix='.offline-basemap-', dir=root) as work:
        staged = Path(work)/ARCHIVE
        def run(args, timeout):
            try:
                kwargs=dict(stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
                if runner is subprocess.run:
                    env=os.environ.copy()
                    try:
                        import certifi
                        env['SSL_CERT_FILE']=certifi.where()
                    except ImportError:pass
                    kwargs['env']=env
                if runner is not subprocess.run:runner([str(cli), *args],check=True,timeout=timeout,**kwargs)
                else:
                    with subprocess.Popen([str(cli), *args],**kwargs) as child:
                        deadline=time.monotonic()+timeout
                        try:
                            while child.poll() is None:
                                if time.monotonic()>deadline or (staged.exists() and staged.stat().st_size>MAX_BYTES) or shutil.disk_usage(root).free<64*1024*1024:
                                    raise ValueError('Kortpakken overskrider tids- eller pladsgrænsen.')
                                time.sleep(.5)
                            if child.returncode:raise subprocess.CalledProcessError(child.returncode,args)
                        finally:
                            if child.poll() is None:child.kill();child.wait()
            except (OSError, subprocess.SubprocessError):
                raise ValueError('Protomaps: kortudsnittet kunne ikke hentes eller verificeres. Tidligere kortdata er bevaret.') from None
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
