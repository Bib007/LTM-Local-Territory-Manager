"""Protected fictional S-12 back display for the normal paired card surface.

An installed C65 provider must deliver the exact witnessed projection and a
guarded current-own-card read. Merely loading this adapter exposes no route,
address, result, or browser capability.
"""
from datetime import datetime, timezone
from hashlib import sha256
from time import monotonic

from .access_policy import Session, require
from .card_assignments import DesktopEvidence, _pack
from .card_delivery import ProtectedCardDelivery
from .content_transport import ProtectedResult, Route, VerifiedEnvelope
from .contract_version import V1
from .haos_card_front import pack_front
from .haos_deployment import BETA_ORIGIN, isolated_owned_login_image
from .haos_fictional_ib import ADDRESS_ID, ADDRESS_LABEL, IB_DATE


def fictional_back_rows(projection, guarded):
    """Match only the fixed fictional row, never use a real address from a PDF."""
    from .access_policy import uuid

    require(type(projection) is dict and "s12_ib_back" not in projection
            and projection.get("ib_count") == 1
            and type(projection.get("ib_entries")) is list and len(projection["ib_entries"]) == 1)
    card = projection["card"]
    require(type(card) is dict and card.keys() == {"base","addresses","street_lines","s12_front"}
            and card["addresses"] == [{"address_id":ADDRESS_ID,"address_revision":1,"label":ADDRESS_LABEL}]
            and card["street_lines"] == [])
    front = card["s12_front"]
    # Preserve the normal deterministic front; no attached PDF becomes a source.
    require(type(front) is dict and front == pack_front(card["base"],
                asset_id=front["asset_id"],asset_revision=front["asset_revision"]))
    row, = projection["ib_entries"]
    require(type(row) is dict and row.keys() == {"ib_id","ib_revision","ib_date","address_id"}
            and uuid(row["ib_id"]) == row["ib_id"] and row["ib_revision"] == 1
            and row["ib_date"] == IB_DATE and row["address_id"] == ADDRESS_ID)
    expected = {"state":"ready","entries":[{"address":ADDRESS_LABEL,"date":IB_DATE}]}
    require(type(guarded) is dict and guarded == expected)
    return expected


def read_reviewed_fictional_back(*, reader, session, evidence, read_current_projection,
                                  read_guarded_ib, deadline):
    """Render a read-only back from an exact active digital claim and C65 receipt.

    The provider must already authenticate its current C65 journal and approved
    fixture projection. No production IB, request-selected provider, PDF upload,
    edit reference, or unconfirmed status is admitted here.
    """
    from .haos_reviewed_browser_read import _ReviewedBrowserRead

    require(type(reader) is _ReviewedBrowserRead and not isolated_owned_login_image()
            and type(session) is Session and session.kind == "authenticated"
            and type(evidence) is VerifiedEnvelope and evidence.contract_version == V1
            and evidence.operation == "ib.entries" and evidence.origin == BETA_ORIGIN
            and sha256(evidence.body).hexdigest() == evidence.payload_sha256
            and type(deadline) in (float,int) and monotonic() < deadline
            and callable(read_current_projection) and callable(read_guarded_ib))
    request = ProtectedCardDelivery._body(evidence.body)
    paired,check_live = reader._authorize_browser(session,evidence,operations=("ib.entries",))
    expires = datetime.fromtimestamp(evidence.expires_at,timezone.utc)

    def verify():
        require(monotonic() < deadline and datetime.now(timezone.utc) < expires)
        cutoff = check_live()
        own = reader._inbox.publisher_card_action("mine",connection=reader._connection,
                source=reader._source,session=paired,evidence=None,recheck=check_live)["assignments"]
        matched = [item for item in own if item.get("loan_type") == "digital"
                   and all((session.auth_revision if field == "auth_revision" else item.get(field)) == value
                           for field,value in request.items())]
        require(len(matched) == 1 and matched[0]["auth_revision"] == paired.auth_revision)
        projection = read_current_projection(paired,request)
        # A provider cannot attach a different address list to a matching
        # card ID/revision. Use the exact independently witnessed event.
        witnessed = [event for event in reader._source.snapshot["events"]
                     if event["event_type"] == "card.projection.upsert"]
        require(type(projection) is dict and len(witnessed) == 1
                and witnessed[0]["payload"] == projection
                and type(reader._source.verify_desktop(_pack(witnessed[0]))) is DesktopEvidence)
        target = reader._target
        require(all(projection.get(field) == getattr(target,field) for field in
                    ("card_id","generation","handover_id","card_revision","projection_revision")))
        guarded = read_guarded_ib(paired,request)
        require(type(guarded) is ProtectedResult)
        rows = fictional_back_rows(projection,guarded.result)
        return rows,min(cutoff,guarded.final_check(),check_live(),expires)

    result,first_until = verify()

    def before_publication():
        current,until = verify()
        require(current == result)
        return min(first_until,until)

    return ProtectedResult(result,before_publication)


class ReviewedIBDisplay:
    """One read-only capability, composed only with an installed C65 provider."""

    def __init__(self, owner, *, read_current_projection, read_guarded_ib):
        from .haos_login import _VersionedLogin

        require(type(owner) is _VersionedLogin and owner._reviewed_card_lease is not None
                and not owner._fictional_session and not isolated_owned_login_image()
                and callable(read_current_projection) and callable(read_guarded_ib))
        self.owner = owner

        def validate(raw):
            ProtectedCardDelivery._body(raw)
            return True

        def read(policy, session, evidence):
            require(owner._reviewed_ib_display is self
                    and owner._routes.get("ib.entries") is self.route)
            return read_reviewed_fictional_back(reader=owner._reviewed_card_reader,
                    session=session,evidence=evidence,read_current_projection=read_current_projection,
                    read_guarded_ib=read_guarded_ib,deadline=owner._deadline)

        self.route = Route(validate, read, read)
