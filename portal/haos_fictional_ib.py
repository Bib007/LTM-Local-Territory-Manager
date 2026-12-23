"""One fixed synthetic IB display row for the opt-in paired HAOS rehearsal."""
from base64 import b64encode

from .access_policy import require, uuid
from .fixtures import fixture_id
from .s12_pdf import static_pdf

ADDRESS_ID = fixture_id("haos-ib-address", 1)
ADDRESS_LABEL = "Fiktiv Testvej 1"
IB_DATE = "2026-12-01"
FRONT = static_pdf(b"BT /F1 14 Tf 30 40 Td (TEST-D66 HAOS) Tj ET\n")


def check_projection(projection):
    """No other address, note or back page is authorized by this fixture."""
    card = projection["card"]
    require(projection.get("ib_count") == 1
            and type(projection.get("ib_entries")) is list
            and len(projection["ib_entries"]) == 1
            and "s12_ib_back" not in projection
            and card["addresses"] == [{"address_id": ADDRESS_ID, "address_revision": 1,
                                       "label": ADDRESS_LABEL}]
            and card["street_lines"] == []
            and card["s12_front"]["content_b64"] == b64encode(FRONT).decode())
    entry, = projection["ib_entries"]
    require(type(entry) is dict and entry.keys() == {"ib_id","ib_revision","ib_date","address_id"}
            and entry["ib_revision"] == 1 and entry["ib_date"] == IB_DATE and entry["address_id"] == ADDRESS_ID)
    uuid(entry["ib_id"])
