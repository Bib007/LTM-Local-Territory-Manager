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

    def routes(self, *, login_instance, login_epoch):
        inbox, connection, source = self._checked_inbox(), self.connection, self.source

        def view(_policy, session, _evidence):
            # Existing beta passkey/session stays the authority for browser
            # identity. A caller cannot select its paired fixture account.
            paired = self._paired_session(session, login_instance=login_instance, login_epoch=login_epoch)

            def read():
                value = inbox.domain("available", connection=connection, source=source, session=paired)
                cards = value["cards"]
                # This adapter only widens visibility for the explicitly
                # labelled one-card fixture. No IB, account or write routes.
                require(len(cards) <= 1 and all(row["name"].startswith("TEST-D21-") and row["area"] == ""
                                                for row in cards))
                return value

            result = read()

            def final():
                require(read() == result)
                return source.check()

            return ProtectedResult(result, final)

        return {"cards.available": Route(lambda raw: raw == b"{}", view, view)}
