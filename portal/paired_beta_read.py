"""Read-only view of a guarded fictional card through the existing beta login."""
from dataclasses import dataclass

from .access_policy import Session, require
from .assignment_inbox import SyntheticInbox
from .content_transport import ProtectedResult, Route
from .contract_version import V2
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
            result["cards.mine"] = route("mine")
        return result
