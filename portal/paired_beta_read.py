"""Read-only view of a guarded fictional card through the existing beta login."""
from copy import deepcopy
from dataclasses import dataclass
from datetime import datetime, timezone

from .access_policy import Session, require
from .assignment_inbox import SyntheticInbox
from .card_delivery import ProtectedCardDelivery
from .content_transport import ProtectedResult, Route, VerifiedEnvelope
from .contract_version import V1, V2
from .fixtures import fixture_id


@dataclass(frozen=True, repr=False)
class PairedBetaRead:
    inbox: SyntheticInbox
    connection: object
    source: object

    def _checked_inbox(self):
        inbox, connection = self.inbox, self.connection
        require(type(inbox) is SyntheticInbox and inbox.binding.contract_version == V2
                and inbox._fixture_marker is not None and not inbox._synthetic_ib_enabled)
        inbox._live_transport(connection)
        return inbox

    def _paired_session(self, session, *, login_instance, login_epoch):
        account, publisher = (fixture_id(k, 1) for k in ("account", "publisher"))
        require(type(session) is Session and (session.account_id, session.publisher_id,
                session.installation_id, session.epoch_id, session.auth_revision, session.kind) ==
                (account, publisher, login_instance, login_epoch, 1, "authenticated"))
        return Session(account, publisher, self.inbox.binding.portal_id, self.inbox.binding.epoch_id,
                       1, "authenticated")

    def routes(self, *, login_instance, login_epoch, include_mine=False):
        inbox, connection, source = self._checked_inbox(), self.connection, self.source
        require(type(include_mine) is bool)

        def route(operation):
            def view(_policy, session, _evidence):
                paired = self._paired_session(session, login_instance=login_instance, login_epoch=login_epoch)

                def read():
                    value = inbox.domain(operation, connection=connection, source=source, session=paired)
                    key = "cards" if operation == "available" else "assignments"
                    cards = value[key]
                    require(len(cards) <= 1 and all(row["name"].startswith("TEST-D21-") and row["area"] == ""
                                                   for row in cards))
                    if operation == "mine" and cards:
                        row, = cards
                        matches = [event["payload"] for event in source.snapshot["events"]
                                   if event["event_type"] == "card.projection.upsert"
                                   and all(event["payload"].get(k) == row[k] for k in
                                           ("card_id", "card_revision", "projection_revision"))]
                        require(len(matches) == 1 and row["loan_type"] == "digital")
                        return {"assignments": [dict(row, generation=matches[0]["generation"],
                                                      auth_revision=paired.auth_revision)]}
                    return value

                result = read()

                def final():
                    require(read() == result)
                    return source.check()

                return ProtectedResult(result, final)
            return Route(lambda raw: raw == b"{}", view, view)

        result = {"cards.available": route("available")}
        if include_mine:
            own_route = result["cards.mine"] = route("mine")

            def validate_detail(raw):
                ProtectedCardDelivery._body(raw)
                return True

            def detail(_policy, session, evidence):
                require(type(evidence) is VerifiedEnvelope and evidence.operation == "cards.detail"
                        and evidence.contract_version == V1
                        and (evidence.installation_id, evidence.epoch_id, evidence.auth_revision)
                            == (session.installation_id, session.epoch_id, session.auth_revision))
                binding = ProtectedCardDelivery._body(evidence.body)
                expires_at = datetime.fromtimestamp(evidence.expires_at, timezone.utc)

                def read():
                    # Check the immediately current guarded assignment, then
                    # read only geometry from the very same witnessed projection.
                    # Never open IB, address data or a PDF through this adapter.
                    active = own_route.handler(None, session, None).result["assignments"]
                    mine = [item for item in active if all(item.get(key) == value for key, value in binding.items())]
                    require(len(mine) == 1 and mine[0]["loan_type"] == "digital")
                    projections = [event["payload"] for event in source.snapshot["events"]
                                   if event["event_type"] == "card.projection.upsert"
                                   and all(event["payload"].get(key) == binding[key] for key in
                                           ("card_id", "card_revision", "projection_revision", "generation"))]
                    require(len(projections) == 1 and not ({"ib_entries", "ib_count"} & projections[0].keys()))
                    material = projections[0]["card"]
                    base = material["base"]
                    require(base["name"].startswith("TEST-D21-") and base["area"] == ""
                            and material["addresses"] == material["street_lines"] == []
                            and base["boundary_simplified"] and mine[0]["number"] == base["number"])
                    return {**binding, **{key: mine[0][key] for key in
                                         ("number", "name", "area", "visit_count", "last_completed_date",
                                          "issued_date", "cycle_start", "loan_type")},
                            "boundary_simplified": deepcopy(base["boundary_simplified"]),
                            "addresses": [], "street_lines": []}

                data = read()

                def final():
                    require(read() == data)
                    return min(source.check(), expires_at)

                return ProtectedResult(data, final)

            result["cards.detail"] = Route(validate_detail, detail, detail)
        return result
