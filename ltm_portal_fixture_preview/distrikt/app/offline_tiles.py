"""Local PMTiles v3 / MVT reader and lightweight SVG basemap.

Only numeric geometry and escaped plain-text names enter the SVG. No remote
resources, scripts, user addresses or externally supplied styles are embedded.
"""
import bisect
import html
import io
import gzip
import struct
from pathlib import Path
from functools import lru_cache

MAX_CHUNK=8*1024*1024


def varint(data,pos):
    n=0
    for shift in range(0,70,7):
        if pos>=len(data):raise ValueError('Truncated varint')
        b=data[pos];pos+=1;n|=(b&127)<<shift
        if b<128:return n,pos
    raise ValueError('Invalid varint')


def varints(data):
    p=0
    while p<len(data):
        v,p=varint(data,p);yield v


def fields(data):
    p=0
    while p<len(data):
        tag,p=varint(data,p)
        if tag>>3==0:raise ValueError('Invalid field')
        wire=tag&7
        if wire==0:value,p=varint(data,p)
        elif wire in (1,5):
            size=8 if wire==1 else 4
            if p+size>len(data):raise ValueError('Truncated field')
            value=data[p:p+size];p+=size
        elif wire==2:
            size,p=varint(data,p)
            if size>len(data)-p:raise ValueError('Truncated field')
            value=data[p:p+size];p+=size
        else:raise ValueError('Invalid wire type')
        yield tag>>3,wire,value


def decompress(data,compression):
    if compression==1:return data
    if compression!=2:raise ValueError('Unsupported PMTiles compression')
    with gzip.GzipFile(fileobj=io.BytesIO(data)) as f:
        out=f.read(MAX_CHUNK+1)
    if len(out)>MAX_CHUNK:raise ValueError('Tile too large')
    return out


def tile_id(z,x,y):
    if not 0<=z<=15 or not 0<=x<2**z or not 0<=y<2**z:raise ValueError('Invalid tile')
    n=2**z;d=0;s=n//2
    while s:
        rx=int(bool(x&s));ry=int(bool(y&s));d+=s*s*((3*rx)^ry)
        if not ry:
            if rx:x=n-1-x;y=n-1-y
            x,y=y,x
        s//=2
    return (4**z-1)//3+d


def directory(raw):
    n,p=varint(raw,0)
    if n>250000:raise ValueError('Directory too large')
    ids=[];prior=0
    for _ in range(n):
        d,p=varint(raw,p);prior+=d;ids.append(prior)
    runs=[];lengths=[];offsets=[]
    for target in (runs,lengths,offsets):
        for i in range(n):
            v,p=varint(raw,p)
            if target is offsets:
                if v==0 and not i:raise ValueError('Invalid offset')
                v=(offsets[-1]+lengths[i-1]) if v==0 else v-1
            target.append(v)
    if p!=len(raw):raise ValueError('Invalid directory')
    return ids,list(zip(runs,lengths,offsets))


def tile_data(f,z,x,y):
    header=f.read(127)
    if len(header)!=127 or header[:8]!=b'PMTiles\x03':raise ValueError('Invalid archive')
    sections=list(struct.iter_unpack('<QQ',header[8:72]))
    size=f.seek(0,2)
    def read(section,offset=0,length=None):
        start,limit=sections[section]
        length=limit if length is None else length
        if offset<0 or length<0 or length>MAX_CHUNK or offset+length>limit or start+offset+length>size:raise ValueError('Invalid range')
        f.seek(start+offset)
        raw=f.read(length)
        if len(raw)!=length:raise ValueError('Incomplete range')
        return raw
    ident=tile_id(z,x,y);raw=read(0)
    for _ in range(4):
        ids,entries=directory(decompress(raw,header[97]))
        i=bisect.bisect_right(ids,ident)-1
        if i<0:return None
        run,length,offset=entries[i]
        if run:
            return decompress(read(3,offset,length),header[98]) if ident<ids[i]+run else None
        raw=read(2,offset,length)
    raise ValueError('Invalid leaf directory')


def geometry(data,extent):
    if not 1<=extent<=65536:raise ValueError('Invalid extent')
    nums=iter(varints(data));x=y=0;paths=[];current=None;count=0
    def signed(v):return (v>>1)^-(v&1)
    try:
        for cmd in nums:
            op=cmd&7;n=cmd>>3
            count+=n
            if not n or count>100000:raise ValueError('Invalid geometry')
            if op==7:
                if current is not None and current:current.append(current[0])
                continue
            if op not in (1,2):raise ValueError('Invalid geometry')
            for _ in range(n):
                x+=signed(next(nums));y+=signed(next(nums))
                if abs(x)>extent*8 or abs(y)>extent*8:raise ValueError('Invalid coordinate')
                if op==1:current=[];paths.append(current)
                if current is None:raise ValueError('Invalid path')
                current.append((round(x*256/extent,2),round(y*256/extent,2)))
    except StopIteration:raise ValueError('Incomplete geometry') from None
    return paths


def label_anchor(paths, crop):
    # Clip road segments to the requested child tile before positioning names.
    left,top,span=crop;right=left+span;bottom=top+span
    best=None;length=-1
    for path in paths:
        for (x,y),(a,b) in zip(path,path[1:]):
            dx=a-x;dy=b-y;lo=0;hi=1
            for p,q in ((-dx,x-left),(dx,right-x),(-dy,y-top),(dy,bottom-y)):
                if not p:
                    if q<0:lo=2;break
                elif p<0:lo=max(lo,q/p)
                else:hi=min(hi,q/p)
            if lo<=hi:
                score=(hi-lo)**2*(dx*dx+dy*dy)
                if score>length:
                    t=(lo+hi)/2;best=(x+dx*t,y+dy*t);length=score
        if best is None and len(path)==1 and left<path[0][0]<right and top<path[0][1]<bottom:best=path[0]
    return best


def render(data,z,crop=(0,0,256)):
    left,top,span=crop;unit=span/256
    parts=[];labels=[];used=[]
    def add(order,markup):parts.append((order,markup))
    for field,wire,layer in fields(data):
        if field!=3 or wire!=2:continue
        name='';extent=4096;features=[];keys=[];values=[]
        for k,w,v in fields(layer):
            if k==1 and w==2:name=v.decode('utf8','replace')
            elif k==2 and w==2:features.append(v)
            elif k==3 and w==2:keys.append(v.decode('utf8','replace'))
            elif k==4 and w==2:
                values.append(next((a.decode('utf8','replace') for b,c,a in fields(v) if b==1 and c==2),''))
            elif k==5 and w==0:extent=v
        if name not in ('earth','landcover','landuse','water','roads','buildings','places','transit','boundaries'):continue
        for raw in features:
            typ=0;tags=[];geom=b''
            for k,w,v in fields(raw):
                if k==2 and w==2:tags=list(varints(v))
                elif k==3 and w==0:typ=v
                elif k==4 and w==2:geom=v
            attrs={keys[a]:values[b] for a,b in zip(tags[::2],tags[1::2]) if a<len(keys) and b<len(values)}
            paths=geometry(geom,extent)
            path=' '.join('M'+' L'.join(f'{x},{y}' for x,y in p)+(' Z' if typ==3 else '') for p in paths if p)
            if typ==3:
                colors={'earth':(0,'#f5f3ed'),'landcover':(1,'#dce8d5'),'landuse':(2,'#e5e9df'),'water':(3,'#acd5e6'),'buildings':(6,'#d7cfc5')}
                if name in colors:
                    order,color=colors[name];add(order,f'<path d="{path}" fill="{color}" fill-rule="evenodd" stroke="none"/>')
            elif typ==2 and name in ('roads','water','transit','boundaries'):
                kind=attrs.get('kind','')
                color,width,order=('#e0b575',2.4,8) if kind in ('highway','major_road') else ('#fff',1.6,8) if name=='roads' else ('#9bcddd',1.2,4) if name=='water' else ('#aab2b1',.8,7)
                if name=='roads':add(7,f'<path d="{path}" fill="none" stroke="#c9c5bc" stroke-width="{width+.8}" stroke-linejoin="round" stroke-linecap="round"/>')
                add(order,f'<path d="{path}" fill="none" stroke="{color}" stroke-width="{width}" stroke-linejoin="round" stroke-linecap="round"/>')
            title=attrs.get('name','')[:60]
            if title and paths and paths[0] and (name=='places' or name=='roads' and z>=13 or name=='water' and z>=10):
                at=label_anchor(paths,crop)
                if at is not None:
                    x,y=at
                    # Keep labels legible in screen pixels, even six levels above the archive.
                    margin=min(90,max(14,len(title)*3))*unit
                    if left+margin<x<left+span-margin and top+10*unit<y<top+span-10*unit:labels.append((0 if name=='places' else 1,x,y,title))
            if len(parts)>30000:raise ValueError('Tile too complex')
    for priority,x,y,title in sorted(labels,key=lambda l:l[0]):
        if any(abs(x-a)<45*unit and abs(y-b)<12*unit for a,b in used):continue
        used.append((x,y))
        title=html.escape(''.join(c for c in title if ord(c)>=32 and not 0xd800<=ord(c)<=0xdfff),quote=True)
        add(10,f'<text x="{x}" y="{y}" font-size="{(12 if priority==0 else 10)*unit}" font-family="sans-serif" text-anchor="middle" fill="#354650" stroke="#fff" stroke-width="{1.8*unit}" paint-order="stroke">{title}</text>')
        if len(used)>=80:break
    return (f'<svg xmlns="http://www.w3.org/2000/svg" width="256" height="256" viewBox="{left} {top} {span} {span}"><rect x="{left}" y="{top}" width="{span}" height="{span}" fill="#f5f3ed"/>'+ ''.join(p for _,p in sorted(parts,key=lambda p:p[0]))+'</svg>').encode()


@lru_cache(maxsize=64)
def cached(path,mtime,size,z,x,y):
    if not 0<=z<=21 or not 0<=x<2**z or not 0<=y<2**z:raise ValueError('Invalid tile')
    native=min(z,15);factor=2**(z-native);span=256/factor
    with open(path,'rb') as f:data=tile_data(f,native,x//factor,y//factor)
    if data is None:return None
    return render(data,z,((x%factor)*span,(y%factor)*span,span))


def local_tile(root,z,x,y):
    from offline_basemap import ARCHIVE
    path=Path(root)/ARCHIVE
    stat=path.stat()
    return cached(str(path),stat.st_mtime_ns,stat.st_size,z,x,y)
