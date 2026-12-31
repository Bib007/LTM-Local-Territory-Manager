"""Deterministic local spatial partitioning of simple WGS84 polygons, no dependencies."""
import math
from collections import defaultdict
from geography import valid_polygon, point_in_polygon


def area(poly):return sum(a[0]*b[1]-b[0]*a[1] for a,b in zip(poly,poly[1:]+poly[:1]))/2

def cross(a,b,c):return (b[0]-a[0])*(c[1]-a[1])-(b[1]-a[1])*(c[0]-a[0])

def strict_inside(p,poly):
    for a,b in zip(poly,poly[1:]+poly[:1]):
        if abs(cross(a,b,p))<1e-12 and min(a[0],b[0])-1e-10<=p[0]<=max(a[0],b[0])+1e-10 and min(a[1],b[1])-1e-10<=p[1]<=max(a[1],b[1])+1e-10:return False
    return point_in_polygon(p,poly)


def edge_crosses(first,second,tolerance=0):
    edges=sorted((min(a[0],b[0]),max(a[0],b[0]),min(a[1],b[1]),max(a[1],b[1]),which,a,b) for which,poly in enumerate((first,second)) for a,b in zip(poly,poly[1:]+poly[:1]))
    active=[]
    for left,right,bottom,top,which,a,b in edges:
        active=[e for e in active if e[1]>=left]
        for _,_,low,high,other,c,d in active:
            if other==which or high<bottom or top<low:continue
            if cross(a,b,c)*cross(a,b,d)<-1e-24 and cross(c,d,a)*cross(c,d,b)<-1e-24:
                if tolerance:
                    inner_a,inner_b=(a,b) if which==0 else (c,d)
                    outer_a,outer_b=(c,d) if which==0 else (a,b)
                    if min(segment_distance(inner_a,outer_a,outer_b),segment_distance(inner_b,outer_a,outer_b))<=tolerance:continue
                return True
        active.append((left,right,bottom,top,which,a,b))
    return False


def segment_distance(p,a,b):
    dx=b[0]-a[0];dy=b[1]-a[1];t=max(0,min(1,((p[0]-a[0])*dx+(p[1]-a[1])*dy)/(dx*dx+dy*dy or 1)))
    return math.hypot(p[0]-a[0]-t*dx,p[1]-a[1]-t*dy)


def split_contains(point, ring, exterior=None):
    """Treat a rounded exterior point as covered without relaxing shared cuts."""
    if point_in_polygon(point,ring):return True
    def near_edge(poly):
        return any(segment_distance(point,a,b)<=1e-7+1e-12 for a,b in zip(poly,poly[1:]+poly[:1]))
    return (exterior is None or near_edge(exterior)) and near_edge(ring)


def contained(inner,outer):
    if inner==outer:return True
    # Store coordinates are rounded to seven decimals (about one centimetre).
    tolerance=1e-7
    def inside(p):return point_in_polygon(p,outer) or any(segment_distance(p,a,b)<=tolerance for a,b in zip(outer,outer[1:]+outer[:1]))
    return all(inside(p) for p in inner) and not edge_crosses(inner,outer,tolerance) and all(inside([(a[0]+b[0])/2,(a[1]+b[1])/2]) for a,b in zip(inner,inner[1:]+inner[:1]))


def overlaps(a,b):
    if max(p[0] for p in a)<=min(p[0] for p in b) or max(p[0] for p in b)<=min(p[0] for p in a) or max(p[1] for p in a)<=min(p[1] for p in b) or max(p[1] for p in b)<=min(p[1] for p in a):return False
    if edge_crosses(a,b) or any(strict_inside(p,b) for p in a) or any(strict_inside(p,a) for p in b):return True
    # A short inward sample handles coincident polygons and collinear overlap.
    for poly,other in ((a,b),(b,a)):
        direction=1 if area(poly)>0 else -1
        for p,q in zip(poly,poly[1:]+poly[:1]):
            dx=q[0]-p[0];dy=q[1]-p[1];length=math.hypot(dx,dy)
            if length:
                m=[(p[0]+q[0])/2-dy/length*1e-8*direction,(p[1]+q[1])/2+dx/length*1e-8*direction]
                if strict_inside(m,poly) and strict_inside(m,other):return True
    return False


def split_polygon(poly,axis,cut):
    """Compatibility entry point for existing horizontal/vertical proposals."""
    if axis not in (0,1):raise ValueError('Ugyldig skæreakse.')
    return split_polygon_line(poly,(1,0) if axis==0 else (0,1),cut)


def split_polygon_line(poly,normal,cut):
    """Cut along dot(point, normal) == cut; preserve separate components.
    Build original clipped edges plus oriented intervals on the cutting line.
    Cut positions must avoid vertices. Ambiguous/degenerate cuts are rejected.
    """
    length=math.hypot(*normal)
    if not math.isfinite(length) or not length or not math.isfinite(cut):raise ValueError('Ugyldig skærelinje.')
    nx,ny=(v/length for v in normal);cut/=length
    project=lambda p:p[0]*nx+p[1]*ny
    tangent=lambda p:-p[0]*ny+p[1]*nx
    if any(abs(project(p)-cut)<.000000049 for p in poly):raise ValueError('Skærelinjen rammer et hjørne.')
    if area(poly)<0:poly=list(reversed(poly))
    edges=[[],[]];hits=[]
    for p,q in zip(poly,poly[1:]+poly[:1]):
        side_p=int(project(p)>cut);side_q=int(project(q)>cut)
        if side_p==side_q:edges[side_p].append((tuple(p),tuple(q)));continue
        fraction=(cut-project(p))/(project(q)-project(p));hit=tuple(round(p[i]+fraction*(q[i]-p[i]),7) for i in (0,1))
        if hit==tuple(p) or hit==tuple(q):raise ValueError('Skæringen ligger for tæt på et hjørne.')
        edges[side_p].append((tuple(p),hit));edges[side_q].append((hit,tuple(q)));hits.append(hit)
    hits=sorted(set(hits),key=tangent)
    for p,q in zip(hits,hits[1:]):
        mid=[(p[i]+q[i])/2 for i in (0,1)]
        # Rounded intersections may be a fraction outside the original edge;
        # use the exact cut coordinate for the interior interval test.
        offset=cut-project(mid);mid=[mid[0]+offset*nx,mid[1]+offset*ny]
        if not strict_inside(mid,poly):continue
        forward=(p,q)
        edges[0].append(forward);edges[1].append(tuple(reversed(forward)))
    output=[]
    for side in edges:
        following={}
        for p,q in side:
            if p==q:continue
            if p in following:raise ValueError('Tvetydig skæring.')
            following[p]=q
        while following:
            start=min(following);point=start;ring=[]
            while True:
                ring.append(list(point))
                if point not in following:raise ValueError('Grænsen kunne ikke lukkes.')
                point=following.pop(point)
                if point==start:break
                if len(ring)>5000:raise ValueError('For mange hjørner i det nye kort.')
            if len(ring)>=3 and abs(area(ring))>1e-12:output.append(valid_polygon(ring,limit=5000))
    if len(output)<2:raise ValueError('Grænsen kunne ikke deles.')
    if abs(sum(abs(area(p)) for p in output)-abs(area(poly)))>max(1e-9,abs(area(poly))*1e-5):raise ValueError('Skæringen ændrede grænsens areal.')
    return output


def allocate_groups(parts,groups,exterior=None):
    contains_unit=point_in_polygon if exterior is None else lambda point,ring:split_contains(point,ring,exterior)
    allocated=[[] for _ in parts]
    for g in groups:
        owners=[i for i,p in enumerate(parts) if contains_unit(g['point'],p)]
        if len(owners)!=1:return None
        allocated[owners[0]].append(g)
    if any(not rows for rows in allocated):return None
    # Check every unit, not only the shared house centre.
    if any(not contains_unit([a['lng'],a['lat']],p) for p,gs in zip(parts,allocated) for g in gs for a in g['members']):return None
    return allocated


def road_segments(roads,poly):
    """Bounded candidates from actual local segments; never extrapolate a road."""
    w,e=min(p[0] for p in poly),max(p[0] for p in poly)
    s,n=min(p[1] for p in poly),max(p[1] for p in poly)
    candidates=[]
    for road in roads:
        points=road.get('points',[])
        for a,b in zip(points,points[1:]):
            if max(a[0],b[0])<w or min(a[0],b[0])>e or max(a[1],b[1])<s or min(a[1],b[1])>n:continue
            dx,dy=b[0]-a[0],b[1]-a[1];length=math.hypot(dx,dy)
            if length<.00001:continue
            # Stable sign/deduplication also covers reversed source geometry.
            a,b=sorted((tuple(a),tuple(b)))
            candidates.append((a,b,road.get('name') or 'Unavngiven vej'))
    return sorted(set(candidates),key=lambda row:(-math.dist(row[0],row[1]),row))[:256]


def road_partition(ring,groups,target,segments):
    weight=sum(g['weight'] for g in groups);wanted=max(2,int(weight/target+.5));aim=weight*(wanted//2)/wanted
    candidates=[]
    for a,b,name in segments:
        dx,dy=b[0]-a[0],b[1]-a[1];length=math.hypot(dx,dy);normal=(-dy/length,dx/length)
        cut=a[0]*normal[0]+a[1]*normal[1]
        side=sum(g['weight'] for g in groups if g['point'][0]*normal[0]+g['point'][1]*normal[1]<cut)
        if min(side,weight-side)<min(target*.5,weight*.2):continue
        candidates.append((min(abs(side-aim),abs(weight-side-aim)),a,b,name,normal,cut))
    for _,a,b,name,normal,cut in sorted(candidates)[:32]:
        try:parts=split_polygon_line(ring,normal,cut)
        except ValueError:continue
        # Every generated interior cutting interval must be covered by this
        # actual straight segment. A short/bending road cannot become a long line.
        tangent=lambda p:-normal[1]*p[0]+normal[0]*p[1]
        low,high=sorted((tangent(a),tangent(b)))
        hits=[p for part in parts for p in part if abs(p[0]*normal[0]+p[1]*normal[1]-cut)<1e-7]
        if not hits or any(not low-1e-7<=tangent(p)<=high+1e-7 for p in hits):continue
        allocated=allocate_groups(parts,groups,ring)
        if allocated is not None:return parts,allocated,name
    return None


def partition(poly,addresses,target,roads=(),dividers=()):
    labels={}
    def warning_fields(messages):
        messages=list(dict.fromkeys(messages))
        return {'warning':' '.join(messages),'warning_ui':[labels.get(m,{'key':m,'params':{}}) for m in messages]}
    houses=defaultdict(list)
    for a in addresses:houses[(a['postcode'],a['road'].casefold(),a['number'].upper())].append(a)
    clusters=defaultdict(list)
    for members in houses.values():
        # Units at a shared physical point stay together even if house labels differ.
        point=(round(sum(a['lng'] for a in members)/len(members),7),round(sum(a['lat'] for a in members)/len(members),7))
        clusters[point].extend(members)
    groups=[{'point':point,'members':sorted(members,key=lambda a:a['id']),'weight':sum(a.get('count',1) for a in members)} for point,members in sorted(clusters.items())]
    from territory_paths import road_paths,network_paths,divider_paths,path_partition
    paths=road_paths(roads,poly)
    networks=network_paths(roads,poly)
    natural=divider_paths(dividers,poly)
    segments=road_segments(roads,poly)
    result=[];pending=[(poly,groups,0,())]
    while pending:
        ring,groups,depth,basis=pending.pop();weight=sum(g['weight'] for g in groups)
        wanted=max(1,int(weight/target+.5))
        if wanted<=1 or len(groups)<=1 or depth>=24:
            result.append({'polygon':ring,'members':[a for g in groups for a in g['members']],'visits':weight,**warning_fields(basis+(('Besøgstallet afviger fra ønsket; kontrollér grænsen manuelt.',) if weight>target*1.5 else ()))});continue
        boundary=path_partition(ring,groups,target,natural)
        road=boundary or path_partition(ring,groups,target,paths) or path_partition(ring,groups,target,networks) or road_partition(ring,groups,target,segments)
        if road:
            parts,allocated,name=road
            note=('Skel følger '+name+'. Kontrollér passage og lokale forhold.') if boundary else ('Skel følger vejforløbet '+name+'. Kontrollér adgang og lokale forhold.')
            if boundary:
                rail=name.startswith('Jernbane')
                key='Skel følger jernbanen{suffix}. Kontrollér passage og lokale forhold.' if rail else 'Skel følger vandløbet{suffix}. Kontrollér passage og lokale forhold.'
                labels[note]={'key':key,'params':{'suffix':name[len('Jernbane' if rail else 'Vandløb'):]}}
            else:labels[note]={'key':'Skel følger vejforløbet {name}. Kontrollér adgang og lokale forhold.','params':{'name':name}}
            pending.extend((p,gs,depth+1,basis+(note,)) for p,gs in reversed(list(zip(parts,allocated))))
            if len(result)+len(pending)>500:raise ValueError('Forslaget giver over 500 kort. Vælg flere besøg pr. kort eller færre områder ad gangen.')
            continue
        spread=[(max(g['point'][i] for g in groups)-min(g['point'][i] for g in groups))*(math.cos(math.radians(groups[0]['point'][1])) if i==0 else 1) for i in (0,1)]
        success=False
        for axis in sorted((0,1),key=lambda i:-spread[i]):
            ordered=sorted(groups,key=lambda g:(g['point'][axis],g['point'][1-axis]));running=0;candidates=[];aim=weight*(wanted//2)/wanted
            for i in range(len(ordered)-1):
                running+=ordered[i]['weight'];left=ordered[i]['point'][axis];right=ordered[i+1]['point'][axis]
                if right-left<.0000003:continue
                candidates.append((abs(running-aim),left,right))
            for _,left,right in sorted(candidates)[:10]:
                for fraction in (.5,.47,.53):
                    cut=round(left+(right-left)*fraction,7)
                    try:parts=split_polygon(ring,axis,cut)
                    except ValueError:continue
                    allocated=allocate_groups(parts,groups,ring)
                    if allocated is None:continue
                    note='Geometrisk deling uden egnet gennemgående vejforløb. Kontrollér og ret skel manuelt.'
                    pending.extend((p,gs,depth+1,basis+(note,)) for p,gs in reversed(list(zip(parts,allocated))))
                    success=True;break
                if success:break
            if success:break
        if not success:result.append({'polygon':ring,'members':[a for g in groups for a in g['members']],'visits':weight,**warning_fields(('Området kunne ikke deles yderligere uden at dele et hus eller skabe en tom/usammenhængende grænse. Ret kortet manuelt.',))})
        if len(result)+len(pending)>500:raise ValueError('Forslaget giver over 500 kort. Vælg flere besøg pr. kort eller færre områder ad gangen.')
    return result


MAX_EXACT_PARTS = 20


def partition_exact(poly, members, wanted, roads=(), dividers=(), neighbors=()):
    """Try the road-aware proposal first; then allocate an exact quota of cards.

    The visit target is a preference, not the stopping condition. Keep every
    connected physical-house/coordinate group together, even across labels.
    All returned rings must pass the same validator as a hand-edited partition.
    Search is bounded and deterministic; an infeasible quota is never published.
    """
    from partition_edit import edited_partition, MAX_EDIT_VERTICES
    from territory_paths import MAX_OWNERSHIP_WORK
    if not 2<=wanted<=MAX_EXACT_PARTS:raise ValueError('Vælg 3–20 kort i alt.')
    error='Det valgte antal sammenhængende kort kunne ikke dannes. Prøv et andet antal.'
    poly=valid_polygon(poly,limit=MAX_EDIT_VERTICES)
    if any(overlaps(poly,r) for r in neighbors):
        raise ValueError('Det oprindelige kort overlapper et andet kort. Ret grænsen før opdeling.')
    # Preserve the existing road/divider-aware result when it is already valid.
    total=sum(a['count'] for a in members)
    try:
        initial=partition(poly,members,total/wanted,roads=roads,dividers=dividers)
        if len(initial)==wanted:
            return edited_partition(poly,members,[p['polygon'] for p in initial],wanted,neighbors)
    except ValueError:
        pass

    roots=list(range(len(members)))
    def find(i):
        while roots[i]!=i:
            roots[i]=roots[roots[i]]
            i=roots[i]
        return i
    seen={}
    for i,a in enumerate(members):
        keys=(('house',a.get('country_code',''),a.get('postcode',''),a['road'].casefold(),a['number'].upper()),('point',a['lng'],a['lat']))
        for key in keys:
            if key in seen:roots[find(i)]=find(seen[key])
            else:seen[key]=i
    buckets=defaultdict(list)
    for i,a in enumerate(members):buckets[find(i)].append(a)
    groups=[(tuple((a['lng'],a['lat']) for a in rows),sum(a['count'] for a in rows),rows) for rows in buckets.values()]
    if sum(g[1]>0 for g in groups)<wanted:
        raise ValueError('Der er for få adskilte huse med besøg til det valgte antal kort.')
    scale=max(.01,math.cos(math.radians(sum(a['lat'] for a in members)/len(members))))
    attempts=0
    work=0
    MAX_SEARCH_ATTEMPTS=240
    MAX_SEARCH_WORK=16*MAX_OWNERSHIP_WORK
    def search(ring, gs, quota):
        nonlocal attempts,work
        weight=sum(g[1] for g in gs)
        if quota==1:return [ring] if weight>0 else None
        if sum(g[1]>0 for g in gs)<quota or attempts>=MAX_SEARCH_ATTEMPTS or work>=MAX_SEARCH_WORK:return None
        candidates=[]
        # Axis-aligned cuts minimize rounding and keep shared endpoints exact.
        # Oblique cuts are alternatives for rotated streets and concave outlines.
        for angle in (0,90,45,135,30,60,120,150):
            t=math.radians(angle);normal=(math.cos(t)*scale,math.sin(t))
            if angle==0:normal=(1,0)
            elif angle==90:normal=(0,1)
            spans=[]
            for g in gs:
                ps=[p[0]*normal[0]+p[1]*normal[1] for p in g[0]]
                spans.append((min(ps),max(ps),g))
            spans.sort(key=lambda s:(s[0],s[1],s[2][2][0]['id']))
            # A cut must lie between entire group spans, not just their centroids.
            upper=-math.inf
            lower_weight=lower_positive=0
            positive=sum(g[1]>0 for g in gs)
            local=[]
            for i,(lo,hi,g) in enumerate(spans[:-1]):
                upper=max(upper,hi);lower_weight+=g[1];lower_positive+=int(g[1]>0)
                right=spans[i+1][0]
                if right-upper<3e-7:continue
                for left_quota in range(max(1,quota-(positive-lower_positive)),min(quota-1,lower_positive)+1):
                    score=abs(lower_weight/weight-left_quota/quota)+.035*abs(2*left_quota-quota)/quota
                    local.append((score,angle,i,left_quota,upper,right))
            for score,angle,i,left_quota,lo,hi in sorted(local)[:6]:
                candidates.append((score,angle,i,left_quota,lo,hi,normal,spans))
        for _,angle,i,left_quota,lo,hi,normal,spans in sorted(candidates,key=lambda x:x[:6]):
            left=[s[2] for s in spans[:i+1]];right=[s[2] for s in spans[i+1:]]
            for fraction in (.5,.4,.6):
                if attempts>=MAX_SEARCH_ATTEMPTS or work>=MAX_SEARCH_WORK:return None
                attempts+=1
                try:parts=split_polygon_line(ring,normal,lo+(hi-lo)*fraction)
                except ValueError:continue
                if len(parts)!=2 or overlaps(*parts) or any(not contained(p,ring) for p in parts):continue
                cost=sum(len(g[0]) for g in gs)*sum(map(len,parts))
                work+=cost
                if cost>MAX_OWNERSHIP_WORK or work>MAX_SEARCH_WORK:continue
                if not split_contains(left[0][0][0],parts[0],ring):parts.reverse()
                if any(not split_contains(p,r,ring) or split_contains(p,other,ring)
                       for side,r,other in ((left,parts[0],parts[1]),(right,parts[1],parts[0]))
                       for g in side for p in g[0]):continue
                a=search(parts[0],left,left_quota)
                if a is None:continue
                b=search(parts[1],right,quota-left_quota)
                if b is not None:return a+b
        return None
    rings=search(poly,groups,wanted)
    if rings is None:raise ValueError(error)
    return edited_partition(poly,members,rings,wanted,neighbors)


def split_selected(poly, chosen, remaining, neighbors=(), roads=(), dividers=(), *, with_basis=False, manual_line=None):
    """Split the existing polygon once; never create two independent hulls."""
    poly=valid_polygon(poly,limit=5000)
    if not chosen or not remaining:raise ValueError('Vælg adresser på begge kort.')
    def points(rows):return [(a['lng'],a['lat']) for a in rows]
    def houses(rows):
        return {(a.get('country_code',''),a.get('postcode',''),a['road'].casefold(),a['number'].upper()) for a in rows}
    left,right=points(chosen),points(remaining)
    if houses(chosen)&houses(remaining) or set(left)&set(right):
        raise ValueError('Alle adresser i samme hus skal blive på samme kort.')
    if not all(split_contains(p,poly) for p in left+right):
        raise ValueError('Ret den eksisterende kortgrænse, så alle adresser ligger indenfor.')
    scale=max(.01,math.cos(math.radians(sum(p[1] for p in left+right)/(len(left)+len(right)))))
    def exact_pair(parts):
        if len(parts)!=2:return None
        for first,second in (parts,parts[::-1]):
            if not all(split_contains(q,first,poly) and not split_contains(q,second,poly) for q in left):continue
            if not all(split_contains(q,second,poly) and not split_contains(q,first,poly) for q in right):continue
            if overlaps(first,second) or not contained(first,poly) or not contained(second,poly):continue
            if any(overlaps(part,neighbor) for part in (first,second) for neighbor in neighbors):continue
            return first,second
        return None
    def output(pair,kind,name=''):
        return (pair,{'kind':kind,'name':name}) if with_basis else pair
    from territory_paths import divider_paths,road_paths,network_paths,split_polygon_path,MAX_ATTEMPTS,MAX_OWNERSHIP_WORK
    if manual_line is not None:
        if (not isinstance(manual_line,dict) or set(manual_line)!= {'angle','position'}
                or type(manual_line['angle']) is not int or not 0<=manual_line['angle']<360
                or type(manual_line['position']) is not int or not 0<=manual_line['position']<=1000):
            raise ValueError('Ugyldig skillelinje.')
        t=math.radians(manual_line['angle']);normal=(math.cos(t)*scale,math.sin(t))
        project=lambda q:q[0]*normal[0]+q[1]*normal[1]
        bounds=[project(q) for q in poly]
        cut=min(bounds)+(max(bounds)-min(bounds))*manual_line['position']/1000
        # The new card is always the low-projection side. Server checks the
        # exact address set rather than trusting browser-supplied membership.
        if any(project(q)>=cut-1e-10 for q in left) or any(project(q)<=cut+1e-10 for q in right):
            raise ValueError('Skillelinjen passer ikke med adressevalget. Flyt den lidt og kontrollér igen.')
        try:parts=split_polygon_line(poly,normal,cut)
        except ValueError:raise ValueError('Skillelinjen giver ikke to sammenhængende kort. Flyt eller drej den.')
        if (len(left)+len(right))*sum(map(len,parts))>MAX_OWNERSHIP_WORK:
            raise ValueError('Skillelinjen giver ikke to sammenhængende kort. Flyt eller drej den.')
        pair=exact_pair(parts)
        if pair is None:raise ValueError('Skillelinjen giver ikke to sammenhængende kort. Flyt eller drej den.')
        return output(pair,'manual')
    # Prefer actual continuous features when they separate the exact selected
    # houses. Never extend a dead end or change the address assignment.
    for kind,paths in (('divider',divider_paths(dividers,poly)),('road',road_paths(roads,poly)),('road',network_paths(roads,poly))):
        for points,name in paths[:MAX_ATTEMPTS]:
            try:parts=split_polygon_path(poly,points)
            except ValueError:continue
            if (len(left)+len(right))*sum(map(len,parts))>MAX_OWNERSHIP_WORK:continue
            pair=exact_pair(parts)
            if pair:return output(pair,kind,name)
    candidates=[]
    for angle in range(0,180,5):
        t=math.radians(angle);normal=(math.cos(t)*scale,math.sin(t))
        a=[x*normal[0]+y*normal[1] for x,y in left]
        b=[x*normal[0]+y*normal[1] for x,y in right]
        if max(a)<min(b):low,high=max(a),min(b)
        elif max(b)<min(a):low,high=max(b),min(a)
        else:continue
        for fraction in (.5,.4,.6):
            try:parts=split_polygon_line(poly,normal,low+(high-low)*fraction)
            except ValueError:continue
            if (len(left)+len(right))*sum(map(len,parts))>MAX_OWNERSHIP_WORK:continue
            pair=exact_pair(parts)
            if pair is None:continue
            first,second=pair
            shared=set(map(tuple,first))&set(map(tuple,second))
            if len(shared)<2:continue
            length=max(math.hypot((a[0]-b[0])*scale,a[1]-b[1]) for a in shared for b in shared)
            candidates.append((length,angle,fraction,first,second))
    if not candidates:
        raise ValueError('Adresserne kan ikke deles med en fælles grænse uden overlap. Ret adressevalget eller kortgrænsen.')
    return output(min(candidates,key=lambda row:row[:3])[3:],'geometric')


def split_editor_plan(poly, members, selected, roads=(), dividers=()):
    """Read-only starting geometry. Final preview still checks exact ownership."""
    from territory_paths import MAX_OWNERSHIP_WORK
    from partition_edit import MAX_EDIT_VERTICES
    poly=valid_polygon(poly,limit=MAX_EDIT_VERTICES)
    selected=set(selected)
    points=[(a['lng'],a['lat']) for a in members]
    if len(points)<2:raise ValueError('Vælg adresser på begge kort.')
    chosen=[a for a in members if a['id'] in selected]
    remaining=[a for a in members if a['id'] not in selected]
    if chosen and remaining:
        try:
            pair,basis=split_selected(poly,chosen,remaining,roads=roads,dividers=dividers,with_basis=True)
            if len(poly)+sum(map(len,pair))<=MAX_EDIT_VERTICES:
                return list(pair),[a['id'] for a in chosen],basis,[]
        except ValueError:
            pass
    # The suggested membership can be impossible for a concave outline,
    # disconnected road layout, or houses sharing a coordinate. Offer a
    # connected geometric starting point instead of returning to a form.
    # This is not a confirmation token and never changes card ownership.
    scale=max(.01,math.cos(math.radians(sum(p[1] for p in points)/len(points))))
    total=sum(a.get('count',1) for a in members)
    target=sum(a.get('count',1) for a in chosen) if chosen and remaining else total/2
    best=None
    for angle in range(0,180,15):
        t=math.radians(angle);normal=(math.cos(t)*scale,math.sin(t))
        project=lambda p:p[0]*normal[0]+p[1]*normal[1]
        bounds=[project(p) for p in poly];lo,hi=min(bounds),max(bounds)
        projected=sorted(project(p) for p in points)
        middle=len(projected)//2
        cuts=[(lo+hi)/2,lo+(hi-lo)*.4,lo+(hi-lo)*.6,
              (projected[middle-1]+projected[middle])/2]
        for cut in dict.fromkeys(cuts):
            try:parts=split_polygon_line(poly,normal,cut)
            except ValueError:continue
            if len(parts)!=2 or len(poly)+sum(map(len,parts))>MAX_EDIT_VERTICES or len(points)*sum(map(len,parts))>MAX_OWNERSHIP_WORK:continue
            if overlaps(*parts) or any(not contained(p,poly) for p in parts):continue
            owners=[[],[]];invalid=0
            houses={};coords={}
            for a,p in zip(members,points):
                hits=[i for i,r in enumerate(parts) if split_contains(p,r,poly)]
                if len(hits)!=1:invalid+=1;continue
                i=hits[0];owners[i].append(a)
                house=(a.get('country_code',''),a.get('postcode',''),a['road'].casefold(),a['number'].upper())
                if houses.get(house,i)!=i or coords.get(p,i)!=i:invalid+=1
                houses[house]=coords[p]=i
            for first in (0,1):
                ids={a['id'] for a in owners[first]}
                counts=[sum(a.get('count',1) for a in rows) for rows in owners]
                score=(invalid,sum(n<=0 for n in counts),len(ids^selected) if selected else 0,abs(counts[first]-target))
                if best is None or score<best[0]:best=(score,[parts[first],parts[1-first]],sorted(ids))
            if best and best[0]==(0,0,0,0):break
        if best and best[0]==(0,0,0,0):break
    if best is None:raise ValueError('Adresserne kan ikke deles med en fælles grænse uden overlap. Ret adressevalget eller kortgrænsen.')
    return best[1],best[2],{'kind':'geometric','name':''},['Det første forslag kunne ikke bruges. En alternativ skillelinje er vist; kontrollér adresser og grænser.']


def split_map_context(poly, records):
    """Bounded local map context; no network and no private metadata."""
    west,south,east,north=(min(p[0] for p in poly),min(p[1] for p in poly),max(p[0] for p in poly),max(p[1] for p in poly))
    rows=[];budget=12000
    for r in records:
        kind=r.get('entity')
        if kind not in ('road','divider','building') or r.get('retired'):continue
        points=r.get('points') or []
        if not 2<=len(points)<=512:continue
        if max(p[0] for p in points)<west or min(p[0] for p in points)>east or max(p[1] for p in points)<south or min(p[1] for p in points)>north:continue
        rows.append(r)
    result=[]
    for r in sorted(rows,key=lambda r:(r.get('entity')=='building',r.get('entity',''),str(r.get('id','')))):
        if len(result)>=500:break
        points=r['points']
        if len(points)>budget:continue
        budget-=len(points)
        result.append({k:r[k] for k in ('entity','points','name','divider_type','layer','bridge','tunnel','road_type') if k in r})
    return result
