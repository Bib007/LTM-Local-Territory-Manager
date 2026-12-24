"""Read-only view of a guarded fictional card through the existing beta login."""
from contextlib import contextmanager
from contextvars import ContextVar
from copy import deepcopy
from dataclasses import dataclass, replace
from datetime import datetime, timezone

from .access_policy import Session, require
from .assignment_inbox import SyntheticInbox
from .card_delivery import ProtectedCardDelivery
from .content_transport import ProtectedResult, Route, VerifiedEnvelope
from .contract_version import V1, V2
from .fixtures import fixture_id


@dataclass(frozen=True, repr=False)
class OwnedPairedCardSubject:
    """Bridge the exact current login to card storage, not a second account."""
    scope: object
    recheck: object

    def session(self, session, *, login_instance, login_epoch, card_binding):
        from .haos_peer_transport import VerifiedDesktopScope
        from .peer_pairing import Binding

        live = self.scope
        require(type(card_binding) is Binding and card_binding.contract_version == V2
                and type(live) is VerifiedDesktopScope and live.enabled is True and live.invitation is None
                and type(live.binding) is Binding
                # A05 V2 is separately required by the card path; the
                # login proof cannot change any D19 identity or pin.
                and (card_binding.identity()[:3],card_binding.desktop_pin,card_binding.portal_pin) ==
                    (live.binding.checked().identity()[:3],live.binding.desktop_pin,live.binding.portal_pin)
                and type(session) is Session and session.kind == "authenticated"
                and card_binding.checked().identity()[1:3] == (login_instance,login_epoch)
                and (session.account_id,session.publisher_id,session.installation_id,
                     session.epoch_id,session.auth_revision) ==
                    (live.account_id,live.publisher_id,live.installation_id,live.epoch_id,live.revision)
                and (live.installation_id,live.epoch_id) == (login_instance,login_epoch)
                and callable(self.recheck) and self.recheck() == live)
        # No cross-account, epoch or version translation. D21 independently
        # validates its committed account/source, targeted recipient and key.
        return session


@dataclass(frozen=True, repr=False)
class PairedBetaRead:
    inbox: SyntheticInbox
    connection: object
    source: object
    owned_subject: OwnedPairedCardSubject | None = None

    def _checked_inbox(self):
        inbox, connection = self.inbox, self.connection
        require(type(inbox) is SyntheticInbox and inbox.binding.contract_version == V2
                and inbox._fixture_marker is not None
                and (not inbox._synthetic_ib_enabled or inbox._haos_fictional_slot))
        inbox._live_transport(connection)
        return inbox

    def _paired_session(self, session, *, login_instance, login_epoch):
        if self.owned_subject is not None:
            require(type(self.owned_subject) is OwnedPairedCardSubject
                    and self.inbox._haos_fictional_slot and not self.inbox._synthetic_ib_enabled
                    and callable(self.inbox._trusted_recipient))
            current = self.owned_subject.session(session,login_instance=login_instance,login_epoch=login_epoch,
                                                 card_binding=self.inbox.binding)
            return self._owned_journal_session(current)
        account, publisher = (fixture_id(k, 1) for k in ("account", "publisher"))
        require(type(session) is Session and (session.account_id, session.publisher_id,
                session.installation_id, session.epoch_id, session.auth_revision, session.kind) ==
                (account, publisher, login_instance, login_epoch, 1, "authenticated"))
        return Session(account, publisher, self.inbox.binding.portal_id, self.inbox.binding.epoch_id,
                       1, "authenticated")

    def _owned_journal_session(self, current):
        # The independent Portal journal and both receipts have already
        # been verified by the owned listener. Rebind only the revision
        # for this internal read, not the browser session or key.
        from .haos_owned_card_revision import first_card_authorization_revision

        scope = self.owned_subject.scope
        expected = first_card_authorization_revision(current.auth_revision)
        event = self.source.snapshot["events"][0]
        body = event["payload"]
        require(event["event_type"] == "authorization.snapshot" and body["enabled"] is True
                and body["role"] == "publisher"
                and (body["account_id"],body["publisher_id"],body["group_id"],body["auth_revision"])
                    == (current.account_id,current.publisher_id,scope.group_id,expected))
        return replace(current,auth_revision=expected)

    def routes(self, *, login_instance, login_epoch, include_mine=False):
        inbox, connection, source = self._checked_inbox(), self.connection, self.source
        require(type(include_mine) is bool)

        def route(operation):
            def view(_policy, session, _evidence):
                def read():
                    paired = self._paired_session(session, login_instance=login_instance, login_epoch=login_epoch)
                    if self.owned_subject is None:
                        value = inbox.domain(operation,connection=connection,source=source,session=paired)
                    else:
                        value = inbox.owned_card_read(operation,connection=connection,source=source,
                                                      session=paired,group=self.owned_subject.scope.group_id)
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
                                                      auth_revision=session.auth_revision)]}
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
                    require(len(projections) == 1)
                    if inbox._synthetic_ib_enabled:
                        from .haos_fictional_ib import check_projection
                        check_projection(projections[0])
                    else:
                        require(not ({"ib_entries", "ib_count"} & projections[0].keys()))
                    material = projections[0]["card"]
                    base = material["base"]
                    require(base["name"].startswith("TEST-D21-") and base["area"] == ""
                            and (inbox._synthetic_ib_enabled or material["addresses"] == [])
                            and material["street_lines"] == []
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
            if inbox._synthetic_ib_enabled:
                def ib_display(_policy, session, evidence):
                    require(type(evidence) is VerifiedEnvelope and evidence.operation == "ib.entries"
                            and evidence.contract_version == V1
                            and (evidence.installation_id, evidence.epoch_id, evidence.auth_revision)
                                == (session.installation_id, session.epoch_id, session.auth_revision))
                    binding = ProtectedCardDelivery._body(evidence.body)
                    paired = self._paired_session(session, login_instance=login_instance, login_epoch=login_epoch)
                    expires = datetime.fromtimestamp(evidence.expires_at, timezone.utc)

                    def read():
                        return inbox.domain("ib_display", connection=connection, source=source,
                                            session=paired, evidence=binding)

                    data = read()

                    def final():
                        require(read() == data)
                        return min(source.check(), expires)

                    return ProtectedResult(data, final)

                result["ib.entries"] = Route(validate_detail, ib_display, ib_display)
        return result


class PairedBetaRequestView:
    """A fresh internal lease per authenticated operation, never per browser session."""

    def __init__(self, provider, *, fictional_ib_display=False):
        require(callable(provider) and type(fictional_ib_display) is bool)
        self._provider = provider
        self.fictional_ib_display = fictional_ib_display
        self._ib_route = None
        self._current = ContextVar("ltm_paired_beta_request_view", default=None)

    @contextmanager
    def scope(self, operation):
        require(operation in {"cards.available", "cards.mine", "cards.detail", "cards.claim", "loans.return", "ib.entries"}
                and self._current.get() is None)
        require(operation != "ib.entries" or self.fictional_ib_display)
        with self._provider(operation) as view:
            require(type(view) is PairedBetaRead)
            view._checked_inbox()
            view.source.check()
            token = self._current.set(view)
            try:
                yield
            finally:
                self._current.reset(token)

    def current(self):
        view = self._current.get()
        require(type(view) is PairedBetaRead)
        return view

    def routes(self, *, login_instance, login_epoch, include_mine=False):
        names = ("cards.available", "cards.mine", "cards.detail") if include_mine else ("cards.available",)
        if include_mine and self.fictional_ib_display:
            names += ("ib.entries",)

        def route(name):
            def validate(raw):
                if name not in ("cards.detail", "ib.entries"):
                    return raw == b"{}"
                ProtectedCardDelivery._body(raw)
                return True

            def dispatch(policy, session, evidence):
                view = self.current()
                selected = view.routes(login_instance=login_instance, login_epoch=login_epoch,
                                       include_mine=include_mine)[name]
                return selected.handler(policy, session, evidence)

            return Route(validate, dispatch, dispatch)

        result = {name: route(name) for name in names}
        self._ib_route = result.get("ib.entries")
        return result

    def owns_ib_display(self, route):
        return (self.fictional_ib_display and self._ib_route is not None and route is self._ib_route
                and self.current()._checked_inbox()._synthetic_ib_enabled)
