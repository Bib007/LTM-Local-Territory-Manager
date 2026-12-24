"""Deterministic C17 front-only map for the normal HAOS card projection.

The agreed front fields are rendered from scratch. No saved PDF, map image,
manual street notes, address list, IB, or history may become an input.
"""
import base64
from hashlib import sha256
import math
import re
import textwrap
import unicodedata

from .access_policy import day, position, require, uuid
from .s12_pdf import static_pdf, validate_asset

_BASE = {"number","name","area","boundary_simplified","visit_count","last_completed_date"}
_ASCII_TEXT = re.compile(r"[^a-zA-Z0-9 !\"#$%&'*+,\-./:;=?@\[\]^_~]")
_DANISH = str.maketrans({"æ":"ae","Æ":"AE","ø":"oe","Ø":"OE","å":"aa","Å":"AA"})


def _label(value, limit, *, empty=False):
    require(type(value) is str and (empty or bool(value.strip())) and len(value) <= limit
            and not any(ord(c) < 32 or ord(c) == 127 for c in value))
    return value


def _ring(points):
    require(type(points) is list and 4 <= len(points) <= 5001)
    ring = [position(p) for p in points]
    require(ring[0] == ring[-1] and len(set(map(tuple,ring[:-1]))) >= 3)
    west, east = min(p[0] for p in ring), max(p[0] for p in ring)
    south, north = min(p[1] for p in ring), max(p[1] for p in ring)
    require(0 < east-west <= 180 and -85 <= south < north <= 85)
    area = math.fsum((a[0]-west)*(b[1]-south)-(a[1]-south)*(b[0]-west)
                    for a,b in zip(ring,ring[1:]))
    require(abs(area) > 1e-12)
    return ring, (west,east,south,north)


def _ascii(value):
    out = unicodedata.normalize("NFKD",value.translate(_DANISH))
    return _ASCII_TEXT.sub(" ",out.encode("ascii","ignore").decode("ascii"))


def render_front(base):
    """Render one static page; the same projected fields must reproduce it."""
    require(type(base) is dict and base.keys() == _BASE)
    name = _label(base["name"],200,empty=True)
    number = _label(base["number"],40)
    area = _label(base["area"],200,empty=True)
    require(base["visit_count"] is None or
            type(base["visit_count"]) is int and 0 <= base["visit_count"] < 2**53)
    if base["last_completed_date"] is not None:
        day(base["last_completed_date"])
    rings = base["boundary_simplified"]
    require(type(rings) is list and len(rings) == 1)
    ring, (west,east,south,north) = _ring(rings[0])
    metric = math.cos(math.radians((south+north)/2))
    width,height = (east-west)*metric,north-south
    scale = min(493/width,475/height)
    ox,oy = (595-width*scale)/2,155+(475-height*scale)/2
    pts = [(ox+(longitude-west)*metric*scale,oy+(latitude-south)*scale)
           for longitude,latitude in ring[:-1]]
    lines = ["0.086 0.188 0.298 rg"]
    def textline(value,y,size):
        lines.append(f"BT /F1 {size} Tf 51 {y} Td ({value}) Tj ET")

    textline("S-12 Forside",787,24)
    shown_number = _ascii(number)
    textline("Distrikt " + (shown_number if len(shown_number) <= 27 else shown_number[:24]+"..."),750,16)
    wrapped = textwrap.wrap(_ascii(name),52,break_long_words=True)
    if len(wrapped) > 5:
        wrapped = wrapped[:4] + [wrapped[4][:49]+"..."]
    for row,text in enumerate(wrapped):
        textline(text,727-row*13,10)
    if area:
        textline(_ascii(area)[:51],653,9)
    lines += ["0.188 0.376 0.545 RG","1.5 w",f"{pts[0][0]:.3f} {pts[0][1]:.3f} m"]
    lines.extend(f"{x:.3f} {y:.3f} l" for x,y in pts[1:])
    lines += ["h","S","0.086 0.188 0.298 rg"]
    textline("Kortgraense fra Desktop - nord opad",111,10)
    if base["last_completed_date"] is not None:
        textline("Sidst gennemgaaet: " + base["last_completed_date"],90,10)
    return static_pdf(("\n".join(lines)+"\n").encode("ascii"))


def pack_front(base, *, asset_id, asset_revision):
    raw = render_front(base)
    return validate_asset({"asset_id":uuid(asset_id),"asset_revision":asset_revision,
        "media_type":"application/pdf","content_sha256":sha256(raw).hexdigest(),
        "content_b64":base64.b64encode(raw).decode("ascii"),"byte_length":len(raw)})


def verify_front_only(detail):
    """Reject any projection which did not use this exact front-only profile."""
    require(type(detail) is dict and detail.keys() == {"base","addresses","street_lines","s12_front"}
            and detail["addresses"] == detail["street_lines"] == [])
    asset = validate_asset(detail["s12_front"])
    require(asset == pack_front(detail["base"],asset_id=asset["asset_id"],
                                asset_revision=asset["asset_revision"]))
    return asset
