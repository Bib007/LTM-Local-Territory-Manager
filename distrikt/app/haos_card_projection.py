"""Build the normal private HAOS card front from the exact selected Desktop card."""
import json
from uuid import uuid4

from geography import valid_polygon
from portal.access_policy import require
from portal.haos_card_front import pack_front


def read_reviewed_front(db, card_id, *, revision):
    """Read only one already-reviewed Desktop record; do not assume there is no IB."""
    require(db.in_transaction)
    match = db.execute("""SELECT c.payload FROM cards.records c JOIN main.d20_cards j ON j.local_id=c.id
         WHERE c.id=? AND c.deleted_at IS NULL AND j.ownership='desktop' AND j.card_revision=?""",
        (card_id,revision)).fetchone()
    require(match is not None)
    # This first delivery cannot carry IB yet: do not hand out a card if that
    # would silently hide an existing restriction. Look up existence only.
    require(db.execute("""SELECT 1 FROM ib.records WHERE deleted_at IS NULL
        AND json_extract(payload,'$.card_id')=? LIMIT 1""",(card_id,)).fetchone() is None)
    record = json.loads(match[0])
    require(type(record) is dict and record["id"] == card_id
            and not any(record.get(k) for k in ("archived","planned","in_folder")))
    saved = record.get("geo_polygon")
    require(type(saved) is list and all(type(p) in (list,tuple) and len(p) == 2
                and all(type(v) in (int,float) for v in p) for p in saved))
    if saved and saved[0] == saved[-1]:
        saved = saved[:-1]
    outline = valid_polygon(saved,limit=5000)
    if outline[0] != outline[-1]:
        outline.append(outline[0][:])
    base = dict(number=record["number"], name=record.get("name") or "", area="",
                boundary_simplified=[outline],visit_count=None,last_completed_date=record.get("last_completed") or None)
    asset = pack_front(base,asset_id=str(uuid4()),asset_revision=revision)
    return {"base":base,"addresses":[],"street_lines":[],"s12_front":asset}
