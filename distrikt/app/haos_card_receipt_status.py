"""Read the last durable normal card receipt from the isolated Desktop slot."""
import json
from contextlib import closing
from pathlib import Path
import re

from desktop_outbox import delivery_config, require
from store import Store


def read_fictional_card_receipt(number, *, retained=False):
    """Report durable local facts, never infer success from Portal or LAN health."""
    from portal.contract_version import V2
    from portal.haos_card_provision import read_card_slot
    from portal.haos_deployment import isolated_owned_login_image
    from portal.haos_pair_cli import desktop_module
    from portal.haos_pair_setup import DESKTOP
    from portal.peer_pairing import Binding
    from portal.storage import _private

    require(type(retained) is bool and type(number) is str and re.fullmatch(r"TEST-[A-Z0-9-]{1,32}", number)
            and not isolated_owned_login_image())
    registry = desktop_module("haos_peer_registry").HAOSDesktopCardPeerRegistry()
    owner = registry.binding(registry.transport_credential())
    binding = Binding(*(getattr(owner, name) for name in Binding.__dataclass_fields__)).checked()
    require(binding.contract_version == V2 and binding.desktop_id == registry.deployment.installation)
    folder = DESKTOP / "card-journal"
    slot = read_card_slot(folder, role="desktop", binding=binding)
    workspace = folder / "workspace"
    _private(workspace, directory=True)
    contracts = Path(__file__).resolve().parents[2] / "shared/contracts/v2"
    candidate = Store.__new__(Store)
    candidate._initialize(workspace)
    candidate._open_sealed_d20(contracts, None)
    with closing(candidate), candidate.lock, candidate._desktop_outbox.lock:
        state = candidate._desktop_outbox.verify()
        require(state["stream_id"] == slot["desktop_stream"]
                and delivery_config(candidate.db) == (slot["portal_stream"], slot["witness_key_sha256"]))
        cards = [card for card in candidate.all("cards") if card.get("number") == number]
        require(len(cards) == 1)
        local_id = cards[0]["id"]
        mapping = candidate.db.execute("SELECT card_id FROM main.d20_cards WHERE local_id=?",
                                       (local_id,)).fetchall()
        require(len(mapping) == 1)
        card_id = mapping[0][0]
        if retained:
            rows = candidate.db.execute("""SELECT local_loan_id,completion_id FROM main.d23_inbox
                WHERE json_extract(envelope,'$.event_type')='digital.retain'
                AND json_extract(envelope,'$.payload.card_id')=?""",(card_id,)).fetchall()
            active = candidate.active_loan(local_id)
            require(all(completion and active and active["id"] == loan for loan,completion in rows)
                    and candidate._desktop_outbox.verify() == state and registry.binding(owner.credential_id) == owner)
            return {"card":number,"retains":len(rows),"active":active is not None}
        rows = [r for r in candidate.db.execute("""SELECT envelope, local_loan_id, completion_id
            FROM main.d23_inbox WHERE json_extract(envelope,'$.event_type')='digital.return'
            AND json_extract(envelope,'$.payload.card_id')=?""", (card_id,))]
        require(len(rows) <= 1)
        if rows:
            raw, loan_id, completion = rows[0]
            result = json.loads(raw)["payload"]
            loan = candidate.get("loans", loan_id)
            require(loan is not None and loan["card_id"] == local_id and loan["returned"]
                    and (completion is not None) == (result["complete"] is True)
                    and candidate.active_loan(local_id) is None)
        require(candidate._desktop_outbox.verify() == state and registry.binding(owner.credential_id) == owner)
        return {"card": number, "receipts": len(rows),
                "completions": int(bool(rows and rows[0][2] is not None))}
