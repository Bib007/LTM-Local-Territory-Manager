"""Install only the pinned official PMTiles executable on explicit download."""
import hashlib
import io
import os
from pathlib import Path
import platform
import sys
import tarfile
import tempfile
import urllib.request
import urllib.error
import ssl
import zipfile

VERSION='1.31.2'
ASSETS={
 ('darwin','arm64'):('go-pmtiles-1.31.2_Darwin_arm64.zip','40528f7f616fcbf91207cd48c8fc023d213f6d86c0cbf1f748732803d1880f3d'),
 ('darwin','x86_64'):('go-pmtiles-1.31.2_Darwin_x86_64.zip','1f0dc02eee6c58312dd6c509faee1b5c32f0596568af1bf51f1b034e7a88a65b'),
 ('linux','arm64'):('go-pmtiles_1.31.2_Linux_arm64.tar.gz','f8bd47e7ea866863489cad588fbaf2f31f42e5821f7a03f009b3769f05801cb1'),
 ('linux','x86_64'):('go-pmtiles_1.31.2_Linux_x86_64.tar.gz','3ed7dbf4ec2e6dfe5e25b6f70d1ffc932729f93c86db353bf514dd71010a312f'),
 ('win32','arm64'):('go-pmtiles_1.31.2_Windows_arm64.zip','8780a17453c63af757917a694cbbb50b943db89cc3f1b07e6fd62c1ff8e6963b'),
 ('win32','x86_64'):('go-pmtiles_1.31.2_Windows_x86_64.zip','a658baa4d7e55020aef6ca17bd9ff9faa1582671266b36f58c52db0ac8e785a1'),
}
LIMIT=96*1024*1024


def asset():
    machine=platform.machine().lower()
    machine={'amd64':'x86_64','aarch64':'arm64'}.get(machine,machine)
    return ASSETS.get((sys.platform,machine))


def tls_context():
    context=ssl.create_default_context()
    try:
        import certifi
        context.load_verify_locations(cafile=certifi.where())
    except ImportError:pass
    return context


def open_https(request,timeout):
    return urllib.request.urlopen(request,timeout=timeout,context=tls_context())


def install(root, *, check=lambda:None, opener=open_https):
    selected=asset()
    if not selected:raise ValueError('Offlinekort understøttes ikke på denne platform.')
    name,digest=selected
    executable='pmtiles.exe' if sys.platform=='win32' else 'pmtiles'
    folder=Path(root)/'offline-tools'
    folder.mkdir(mode=0o700,exist_ok=True)
    cached=folder/name
    check()
    if cached.is_file() and cached.stat().st_size<=LIMIT:
        raw=cached.read_bytes()
    else:raw=b''
    if hashlib.sha256(raw).hexdigest()!=digest:
        request=urllib.request.Request('https://github.com/protomaps/go-pmtiles/releases/download/v'+VERSION+'/'+name,headers={'User-Agent':'LTM offline maps'})
        import time
        deadline=time.monotonic()+180
        chunks=[];size=0
        try:response=opener(request,timeout=30)
        except (OSError,urllib.error.URLError):raise ValueError('Protomaps: kortværktøjet kunne ikke hentes fra GitHub. Kontrollér internetforbindelsen.') from None
        with response:
            while True:
                check()
                if time.monotonic()>deadline:raise ValueError('Tidsgrænsen for kortværktøjet er overskredet.')
                chunk=response.read(256*1024)
                if not chunk:break
                size+=len(chunk)
                if size>LIMIT:raise ValueError('Kortværktøjet er for stort.')
                chunks.append(chunk)
        raw=b''.join(chunks)
        if hashlib.sha256(raw).hexdigest()!=digest:raise ValueError('Kortværktøjets kontrolsum er forkert.')
        with tempfile.NamedTemporaryFile(dir=folder,delete=False) as f:
            f.write(raw);tmp=f.name
        os.replace(tmp,cached)
    # Never extract arbitrary paths. Recreate executable from the verified archive.
    if name.endswith('.zip'):
        with zipfile.ZipFile(io.BytesIO(raw)) as z:
            entries=[i for i in z.infolist() if Path(i.filename).name==executable and not i.is_dir()]
            if len(entries)!=1 or not 0<entries[0].file_size<=LIMIT:raise ValueError('Ugyldig kortværktøjspakke.')
            binary=z.read(entries[0])
    else:
        with tarfile.open(fileobj=io.BytesIO(raw),mode='r:gz') as t:
            entries=[i for i in t if Path(i.name).name==executable and i.isfile()]
            if len(entries)!=1 or not 0<entries[0].size<=LIMIT:raise ValueError('Ugyldig kortværktøjspakke.')
            binary=t.extractfile(entries[0]).read()
    path=folder/executable
    check()
    with tempfile.NamedTemporaryFile(dir=folder,delete=False) as f:
        f.write(binary);tmp=f.name
    try:
        os.chmod(tmp,0o700);os.replace(tmp,path)
    finally:
        if os.path.exists(tmp):os.unlink(tmp)
    return path.resolve()
