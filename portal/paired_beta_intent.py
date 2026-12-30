"""Private admission for fictional card actions, not a V2 grant or dispatcher."""
import hashlib
from datetime import datetime, timezone

from . import content_profile as profile
from .access_policy import Session, require, uuid
from .card_delivery import ProtectedCardDelivery
from .content_transport import ContentTransport, ProtectedResult, Route, VerifiedEnvelope
from .contract_version import V1
from .paired_beta_read import PairedBetaRead, PairedBetaRequestView
from .reservations import Reservations
from .session_security import Request

_TABLE = "temp.ltm_paired_beta_intent"
_OPERATIONS = {"cards.claim": "available", "loans.return": "mine"}


class OwnedCardIntentView:
    """Only the live request view from the exact isolated HAOS login transport."""

    def __init__(self, login):
        from .haos_deployment import isolated_owned_cards_image
        from .haos_login import _VersionedLogin

        require(type(login) is _VersionedLogin and login._fictional_session
                and login._owned_card_lease is not None and isolated_owned_cards_image())
        self.login = login

    def current(self):
        view = self.login._owned_card_view
        from .paired_beta_read import OwnedPairedCardSubject

        require(type(view) is PairedBetaRead and type(view.owned_subject) is OwnedPairedCardSubject)
        require(view.owned_subject.scope == self.login._require_live_scope()[0])
        return view


class PairedBetaIntentAdmission:
    """Stage an exact V1 action in the owned login transaction.

    A row is neither permission to invoke the D21 writer nor proof of a
    Desktop change. Its in-memory lifetime deliberately cannot survive a
    login process restart. A separate verified dispatcher is still needed.
    """
    def __init__(self, view, db, *, login_instance, login_epoch, origin, clock):
        require(type(view) in (PairedBetaRead, PairedBetaRequestView, OwnedCardIntentView) and not db.in_transaction)
        self._view_binding, self._db = view, db
        self._login_instance, self._login_epoch = uuid(login_instance), uuid(login_epoch)
        self._origin, self._clock = origin, clock
        self._transport = None

    @property
    def _view(self):
        binding = self._view_binding
        return binding.current() if type(binding) in (PairedBetaRequestView, OwnedCardIntentView) else binding

    def _prepare(self):
        # Passkey setup configures SQLite TEMP storage and can clear earlier
        # TEMP objects. Create the intent table only after that setup.
        require(not self._db.in_transaction and self._db.execute("PRAGMA temp_store").fetchone()[0] == 2)
        self._db.execute(f"""CREATE TABLE {_TABLE} (
            operation_id TEXT PRIMARY KEY NOT NULL,
            request_id TEXT NOT NULL UNIQUE,
            idempotency_key TEXT NOT NULL UNIQUE,
            session_id TEXT NOT NULL,
            account_id TEXT NOT NULL,
            operation TEXT NOT NULL,
            body BLOB NOT NULL,
            digest TEXT NOT NULL,
            expires_at INTEGER NOT NULL,
            eligible_until REAL NOT NULL,
            idle_cap REAL
        ) STRICT""")

    def _valid_transport(self, transport):
        if type(self._view_binding) is OwnedCardIntentView:
            from .haos_deployment import isolated_owned_cards_image

            return self._view_binding.login is transport and isolated_owned_cards_image()
        return type(transport) is ContentTransport

    def _attach(self, transport):
        require(self._transport is None and self._valid_transport(transport)
                and transport._db is self._db and transport._origin == self._origin
                and not self._db.in_transaction)
        self._prepare()
        self._transport = transport

    def routes(self):
        def validate_claim(raw):
            Reservations._claim_body(raw)
            return True

        def validate_return(raw):
            _, _, complete = ProtectedCardDelivery._return_body(raw)
            return complete is False

        def offer(_policy, session, evidence):
            return self.stage(session, evidence)

        def retry(_policy, session, evidence):
            return self.stage(session, evidence, retry=True)

        return {"cards.claim": Route(validate_claim, offer, retry),
                "loans.return": Route(validate_return, offer, retry)}

    def _candidate(self, session, evidence):
        require(self._db.in_transaction and type(evidence) is VerifiedEnvelope
                and type(session) is Session and evidence.contract_version == V1
                and evidence.origin == self._origin and evidence.operation in _OPERATIONS
                and type(evidence.body) is bytes and 0 < len(evidence.body) <= 4096
                and hashlib.sha256(evidence.body).hexdigest() == evidence.payload_sha256
                and (evidence.installation_id, evidence.epoch_id, evidence.auth_revision)
                    == (session.installation_id, session.epoch_id, session.auth_revision))
        now = self._clock()
        require(type(now) is datetime and now.tzinfo is timezone.utc and evidence.issued_at <= now.timestamp()
                < evidence.expires_at <= evidence.issued_at + 60)
        require(profile.canonical(profile.loads(evidence.body)) == evidence.body)
        if evidence.operation == "cards.claim":
            fields = Reservations._claim_body(evidence.body)
            keys = ("card_id", "card_revision", "projection_revision", "generation")
        else:
            binding, fields, complete = ProtectedCardDelivery._return_body(evidence.body)
            require(binding["auth_revision"] == session.auth_revision and not complete)
            keys = ("card_id", "loan_id", "card_revision", "projection_revision", "loan_revision", "cycle_revision")
        parent = self._view._paired_session(session, login_instance=self._login_instance,
                                           login_epoch=self._login_epoch)
        inbox = self._view._checked_inbox()
        source = self._view.source
        original = min(source.check(), datetime.fromtimestamp(evidence.expires_at, timezone.utc))
        require(now < original)
        if type(self._view_binding) is OwnedCardIntentView:
            result = inbox.owned_card_read(_OPERATIONS[evidence.operation], connection=self._view.connection,
                    source=source, session=parent, group=self._view.owned_subject.scope.group_id)
        else:
            result = inbox.domain(_OPERATIONS[evidence.operation], connection=self._view.connection,
                                  source=source, session=parent)
        rows = result["cards"] if evidence.operation == "cards.claim" else result["assignments"]
        if evidence.operation == "loans.return":
            require(all(row["loan_type"] == "digital" for row in rows))
        require(len(rows) == 1 and rows[0]["name"].startswith("TEST-D21-") and rows[0]["area"] == "")
        require(tuple(rows[0][key] for key in keys) == tuple(fields[key] for key in keys))
        require(self._clock() < original)
        return fields["idempotency_key"], original

    def stage(self, session, evidence, *, retry=False):
        """Called only beneath the original authenticated B62/B11 guard."""
        idem, original = self._candidate(session, evidence)
        values = (uuid(evidence.operation_id), uuid(evidence.request_id), idem, uuid(evidence.session_id),
                  session.account_id, evidence.operation, evidence.body, evidence.payload_sha256,
                  evidence.expires_at)
        self._db.execute(f"DELETE FROM {_TABLE} WHERE eligible_until<=?", (self._clock().timestamp(),))
        prior = self._db.execute(f"""SELECT * FROM {_TABLE}
            WHERE operation_id=? OR request_id=? OR idempotency_key=?""", values[:3]).fetchall()
        if prior:
            require(len(prior) == 1 and prior[0][:-2] == values)
            original = min(original, datetime.fromtimestamp(prior[0][-2], timezone.utc))
            stored = prior[0]
        else:
            require(not retry and self._db.execute(f"SELECT count(*) FROM {_TABLE}").fetchone()[0] < 16)
            idle_cap = None
            if self._transport is not None:
                rows = self._db.execute("""SELECT min(absolute_until,idle_until) FROM temp.b11_sessions
                    WHERE session_id=? AND account_id=?""", (evidence.session_id, session.account_id)).fetchall()
                require(len(rows) == 1 and self._transport._b11._now() < rows[0][0])
                idle_cap = rows[0][0]
            stored = (*values, original.timestamp(), idle_cap)
            self._db.execute(f"INSERT INTO {_TABLE} VALUES (?,?,?,?,?,?,?,?,?,?,?)", stored)

        def final():
            require(self._db.in_transaction and self._db.execute(
                f"SELECT * FROM {_TABLE} WHERE operation_id=?", values[:1]).fetchone() == stored)
            _, fresh = self._candidate(session, evidence)
            cutoff = min(original, fresh)
            require(self._clock() < cutoff)
            return cutoff

        return ProtectedResult({"status": "awaiting_verification", "operation_id": evidence.operation_id}, final)


    def execute(self, request):
        """Apply one committed intention with live authorization, not a V2 re-sign."""
        from .paired_beta_local_action import PairedBetaLocalAction

        transport = self._transport
        require(self._valid_transport(transport) and not self._db.in_transaction
                and type(request) is Request and request.origin == self._origin)
        evidence = request.evidence
        require(type(evidence) is VerifiedEnvelope and evidence.operation in _OPERATIONS
                and evidence.contract_version == V1)
        b11 = transport._b11
        with b11._transaction(None, request.origin, request.token) as now:
            _, ctx, _ = b11._load(request, now, ("authenticated",))
            _, actor, _ = b11._policy(ctx)
            binding = transport._binding(ctx.session_id)
            require(binding.confirmed == 1 and transport._verify_client(
                ctx, evidence.operation, evidence.body, evidence))
            stored = self._db.execute(f"SELECT * FROM {_TABLE} WHERE operation_id=?",
                                      (evidence.operation_id,)).fetchone()
            if evidence.operation == "cards.claim":
                operation, data = "claim", Reservations._claim_body(evidence.body)
            else:
                operation = "return"
                _, data, complete = ProtectedCardDelivery._return_body(evidence.body)
                require(not complete)
            idem = data["idempotency_key"]
            require(stored is not None and stored[:-2] == (evidence.operation_id, evidence.request_id,
                    idem, evidence.session_id, actor.account_id, evidence.operation, evidence.body,
                    evidence.payload_sha256, evidence.expires_at) and stored[-1] is not None)
            original = datetime.fromtimestamp(stored[-2], timezone.utc)
            paired = self._view._paired_session(actor, login_instance=self._login_instance, login_epoch=self._login_epoch)
            inbox = self._view._checked_inbox()
            peer = (inbox.binding.desktop_id, inbox.binding.portal_id, inbox.binding.epoch_id)

            def recheck():
                _, _, fresh = b11._policy(ctx)
                b11._recheck(request, ("authenticated",), ctx, deadlines=(fresh,), caps=(stored[-1],))
                require(transport._binding(ctx.session_id) == binding)
                limit = min(original, fresh, self._view.source.check())
                require(self._clock() < limit)
                return limit

            cutoff = recheck()
            owned = type(self._view_binding) is OwnedCardIntentView
            action = PairedBetaLocalAction(evidence, paired, peer, inbox.portal_stream,
                                           int(cutoff.timestamp()), recheck,
                                           owned_login_revision=actor.auth_revision if owned else None)
            if owned:
                return inbox.owned_card_action(operation, connection=self._view.connection,
                    source=self._view.source, session=paired, evidence=action,
                    group=self._view.owned_subject.scope.group_id)
            return inbox.domain(operation, connection=self._view.connection, source=self._view.source,
                                session=paired, evidence=action)
