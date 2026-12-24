"""C17 restricted, single-page, static S-12 PDF profile.

This deliberately accepts only a canonical, uncompressed vector/text PDF.
It is NOT a general PDF sanitizer. Desktop must render a front-only approved
projection into this subset; arbitrary PDFs, including otherwise valid PDFs,
fail closed. No PDF engine, external resources, object/stream decompression,
JavaScript, annotations, attachments, incremental updates or hidden objects.
The trusted Desktop approval is separate: syntax cannot establish absence
of IB or other semantically disallowed information.
"""
import base64
import binascii
import hashlib
import re

from .access_policy import require, uuid, positive

MAX_PDF = 2 * 1024 * 1024
MAX_B64 = 2796204
KEYS = frozenset(("asset_id", "asset_revision", "media_type", "content_sha256",
                  "content_b64", "byte_length"))

# Exact ASCII grammar, no PDF escape sequences or arbitrary names/operators.
# Each content line is one whitelisted static drawing instruction.
_NUM = rb"-?(?:0|[1-9][0-9]{0,3})(?:\.[0-9]{1,3})?"
_POS = rb"(?:0|[1-9][0-9]{0,3})(?:\.[0-9]{1,3})?"
_POINT = _NUM + b" " + _NUM
_COLOR = rb"(?:0(?:\.[0-9]{1,3})?|1(?:\.0{1,3})?)"
_TEXT = rb"[A-Za-z0-9 !\"#$%&'*+,\-./:;=?@[\]^_~]{1,240}"
_LINE = re.compile(rb"(?:" + _POINT + rb" [ml]|" + _POINT + b" " + _POINT +
                   rb" re|" + _POS + rb" w|" + _COLOR + b" " + _COLOR + b" " +
                   _COLOR + rb" (?:rg|RG)|[Sfh]|BT /F1 " + _POS + rb" Tf " +
                   _POINT + rb" Td \(" + _TEXT + rb"\) Tj ET)\Z")
_HEADER = b"%PDF-1.4\n"
_PAGE = re.compile(rb"/MediaBox \[0 0 ([1-9][0-9]{0,3}) ([1-9][0-9]{0,3})\]")
_STREAM = re.compile(rb"5 0 obj\n<< /Length ([1-9][0-9]{0,6}) >>\nstream\n")


def static_pdf(content, width=595, height=842):
    """Trusted canonical renderer/validator helper, never an HTTP endpoint."""
    require(type(content) is bytes and 0 < len(content) <= MAX_PDF
            and type(width) is int and type(height) is int
            and 1 <= width <= 2000 and 1 <= height <= 2000
            and content.endswith(b"\n"))
    lines = content[:-1].split(b"\n")
    require(0 < len(lines) <= 10000 and all(len(line) <= 512 and
            _LINE.fullmatch(line) is not None for line in lines))
    # No nested graphics/text state; require each path to be painted and
    # permit only finite bounded coordinates, widths and standard font size.
    path = False
    for line in lines:
        if line.startswith(b"BT "):
            require(not path and 1 <= float(line.split()[2]) <= 96)
        elif line.endswith((b" m", b" re")):
            path = True
        elif line.endswith(b" l") or line == b"h":
            require(path)
        elif line in (b"S", b"f"):
            require(path)
            path = False
        else:
            require(not path)
            if line.endswith(b" w"):
                require(0 < float(line.split()[0]) <= 20)
    require(not path)
    page = (b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 %d %d] "
            b"/Resources << /Font << /F1 4 0 R >> >> /Contents 5 0 R >>") % (width, height)
    objects = (
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        page,
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>",
        b"<< /Length %d >>\nstream\n" % len(content) + content + b"endstream",
    )
    pdf = bytearray(_HEADER)
    offsets = []
    for index, obj in enumerate(objects, 1):
        offsets.append(len(pdf))
        pdf.extend(b"%d 0 obj\n" % index + obj + b"\nendobj\n")
    xref = len(pdf)
    pdf.extend(b"xref\n0 6\n0000000000 65535 f \n")
    for offset in offsets:
        pdf.extend(b"%010d 00000 n \n" % offset)
    pdf.extend(b"trailer\n<< /Size 6 /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % xref)
    require(len(pdf) <= MAX_PDF)
    return bytes(pdf)


def validate_pdf(raw):
    require(type(raw) is bytes and 0 < len(raw) <= MAX_PDF and raw.startswith(_HEADER))
    # Extract only bounded locations from the canonical prefix. Full byte
    # equality to the regenerated PDF checks all objects, stream length, xref,
    # trailer, EOF and forbids any appended/polyglot/incremental content.
    prefix = raw[:1024]
    page, stream = _PAGE.search(prefix), _STREAM.search(prefix)
    require(page is not None and stream is not None)
    length = int(stream[1])
    require(length <= MAX_PDF and stream.end() + length < len(raw))
    content = raw[stream.end():stream.end() + length]
    require(static_pdf(content, int(page[1]), int(page[2])) == raw)


def validate_asset(asset):
    require(type(asset) is dict and asset.keys() == KEYS)
    uuid(asset["asset_id"])
    require(positive(asset["asset_revision"]) <= 2**53 - 1
            and asset["media_type"] == "application/pdf")
    length = positive(asset["byte_length"])
    encoded = asset["content_b64"]
    digest = asset["content_sha256"]
    require(length <= MAX_PDF and type(encoded) is str and 0 < len(encoded) <= MAX_B64
            and type(digest) is str and re.fullmatch(r"[a-f0-9]{64}", digest) is not None
            and len(encoded) == 4 * ((length + 2) // 3))
    try:
        raw = base64.b64decode(encoded, validate=True)
    except (ValueError, binascii.Error):
        require(False)
    require(len(raw) == length and base64.b64encode(raw).decode("ascii") == encoded
            and hashlib.sha256(raw).hexdigest() == digest)
    validate_pdf(raw)
    return dict(asset)
