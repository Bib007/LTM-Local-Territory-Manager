"""Validate a user-edited partition, with shared-edge coverage and exact ownership.

No independent envelopes, network requests or client-supplied address assignments.
The original boundary remains fixed; all internal edges must cancel in pairs.
"""
from collections import Counter
import math
from geography import valid_polygon
from territory_partition import area, contained, overlaps, segment_distance, split_contains

MAX_EDIT_VERTICES=1200
INVALID='De redigerede grænser skal dække det oprindelige kort uden overlap eller huller.'
OWNERSHIP='Hver adresse skal ligge på præcis ét kort, og alle adresser i samme hus skal blive samlet.'


def _positive(ring):
    return ring if area(ring)>0 else list(reversed(ring))


def _edge_balance(parent,rings):
    """Split collinear/T-junction edges at all matching vertices, then cancel.

    The stored coordinates have 7 decimal places; projected boundary intersections
    can be rounded by up to one grid unit. Keep that tolerance only for inserting
    existing vertices onto an edge, not for ignoring unmatched edges.
    """
    cycles=[list(reversed(_positive(parent)))]+[_positive(ring) for ring in rings]
    vertices=sorted({tuple(p) for ring in cycles for p in ring})
    counts=Counter()
    for ring in cycles:
        for a,b in zip(ring,ring[1:]+ring[:1]):
            a,b=tuple(a),tuple(b)
            dx,dy=b[0]-a[0],b[1]-a[1]
            den=dx*dx+dy*dy
            if den==0:return False
            lo_x,hi_x=sorted((a[0],b[0]));lo_y,hi_y=sorted((a[1],b[1]))
            mid=[]
            for p in vertices:
                if p in (a,b) or not(lo_x-1e-7<=p[0]<=hi_x+1e-7 and lo_y-1e-7<=p[1]<=hi_y+1e-7):continue
                t=((p[0]-a[0])*dx+(p[1]-a[1])*dy)/den
                if 0<t<1 and segment_distance(p,a,b)<=1e-7:mid.append((t,p))
            sequence=[a]+[p for _,p in sorted(mid)]+[b]
            for u,v in zip(sequence,sequence[1:]):
                if u==v:return False
                counts[(u,v)]+=1
    return all(n==counts[(v,u)] for (u,v),n in counts.items())


def edited_partition(parent, members, raw, wanted, neighbors=()):
    if (not isinstance(raw,list) or len(raw)!=wanted or not all(isinstance(r,list) and len(r)>=3 for r in raw)
            or sum(map(len,raw))+len(parent)>MAX_EDIT_VERTICES):
        raise ValueError('For mange hjørner til manuel opdeling, eller ugyldigt antal kort.')
    parent=valid_polygon(parent,limit=MAX_EDIT_VERTICES)
    rings=[valid_polygon(r,limit=MAX_EDIT_VERTICES) for r in raw]
    if any(len({tuple(p) for p in ring})!=len(ring) for ring in rings):
        raise ValueError(INVALID)
    # Strictly reject all proper overlaps. Balance of the oriented edge graph
    # then rejects holes, unmatched edges and edits to the exterior boundary.
    for i,ring in enumerate(rings):
        if not contained(ring,parent) or any(overlaps(ring,r) for r in rings[:i]) or any(overlaps(ring,n) for n in neighbors):
            raise ValueError(INVALID)
    if not _edge_balance(parent,rings):
        raise ValueError(INVALID)
    def local_area(ring):
        x,y=parent[0];return abs(area([[p[0]-x,p[1]-y] for p in ring]))
    # Only rounding error from the stored exterior edges is tolerated.
    perimeter=sum(math.dist(a,b) for a,b in zip(parent,parent[1:]+parent[:1]))
    if abs(sum(local_area(r) for r in rings)-local_area(parent))>max(1e-12,perimeter*1e-7):
        raise ValueError(INVALID)
    groups=[[] for _ in rings];houses={};coords={}
    for a in members:
        point=(a['lng'],a['lat'])
        owners=[i for i,ring in enumerate(rings) if split_contains(point,ring,parent)]
        if len(owners)!=1:raise ValueError(OWNERSHIP)
        i=owners[0]
        key=(a.get('country_code',''),a.get('postcode',''),a['road'].casefold(),a['number'].upper())
        if houses.get(key,i)!=i or coords.get(point,i)!=i:raise ValueError(OWNERSHIP)
        houses[key]=coords[point]=i;groups[i].append(a)
    result=[]
    for ring,rows in zip(rings,groups):
        visits=sum(a.get('count',1) for a in rows)
        if not rows or visits<=0:raise ValueError('Et kort har ingen adresser. Flyt grænsen tilbage eller lav et nyt forslag.')
        result.append({'polygon':ring,'members':rows,'visits':visits})
    return result
