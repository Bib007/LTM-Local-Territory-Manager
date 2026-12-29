"""Normal Portal: execute one committed B62 claim/return, never a forged V2 message."""
from datetime import datetime, timezone

from .access_policy import require
from .card_delivery import ProtectedCardDelivery
from .content_transport import Route, VerifiedEnvelope
from .contract_version import V1
from .haos_reviewed_browser_read import _ReviewedBrowserRead
from .paired_beta_intent import PairedBetaIntentAdmission, _TABLE
from .reservations import Reservations
from .session_security import Request

OPERATIONS = frozenset(("cards.claim","loans.return","loans.retain"))


class ReviewedHAOSIntentAdmission(PairedBetaIntentAdmission):
    """Reuse the TEMP intent ledger, but admit only the normal reviewed reader."""
    def __init__(self, login):
        from .haos_login import _VersionedLogin
        from .haos_reviewed_browser_lease import HAOSReviewedBrowserLease
        from .haos_deployment import isolated_owned_login_image

        require(type(login) is _VersionedLogin and not login._fictional_session
                and not isolated_owned_login_image() and type(login._reviewed_card_lease) is HAOSReviewedBrowserLease)
        self._owner,self._db,self._clock,self._origin = login,login._db,login._checked_utc,login._origin
        self._transport = None
        self._attach(login)

    def _valid_transport(self, transport):
        return transport is not None and transport is self._owner and not transport._fictional_session

    def _reader(self):
        from .haos_congregation_browser_read import _CongregationBrowserRead
        from .haos_offer_ack_browser import _ReviewedAckCatalogRead, _ReviewedV3MemberRehearsal, _ReviewedOwnedV3Claim

        reader = self._owner._reviewed_card_reader
        # Only the exact sealed ACK reader; never arbitrary subclasses or
        # the separate child/activation rehearsal adapters.
        require(type(reader) is _ReviewedBrowserRead
                or type(reader) is _CongregationBrowserRead and reader.can_claim
                or type(reader) is _ReviewedAckCatalogRead and reader.writable is True
                or type(reader) in (_ReviewedV3MemberRehearsal,_ReviewedOwnedV3Claim))
        return reader

    def routes(self):
        def validate_claim(raw):
            Reservations._claim_body(raw)
            return True

        def validate_return(raw):
            ProtectedCardDelivery._return_body(raw)
            return True

        def validate_retain(raw):
            ProtectedCardDelivery._retain_body(raw,physical=False)
            return True

        def offer(_policy,session,evidence):
            return self.stage(session,evidence)

        def retry(_policy,session,evidence):
            return self.stage(session,evidence,retry=True)

        return {"cards.claim":Route(validate_claim,offer,retry),
                "loans.return":Route(validate_return,offer,retry),
                "loans.retain":Route(validate_retain,offer,retry)}

    def _candidate(self, session, evidence):
        require(self._db.in_transaction and type(evidence) is VerifiedEnvelope
                and evidence.issued_at <= self._clock().timestamp() < evidence.expires_at <= evidence.issued_at+60
                and type(evidence.body) is bytes and 0 < len(evidence.body) <= 4096)
        _,fields,_,check = self._reader()._claim_or_return(session,evidence)
        return fields["idempotency_key"],check()

    def execute(self, request):
        require(self._valid_transport(self._transport) and not self._db.in_transaction
                and type(request) is Request and request.origin == self._origin)
        evidence = request.evidence
        require(type(evidence) is VerifiedEnvelope and evidence.contract_version == V1
                and evidence.operation in OPERATIONS)
        transport = self._transport
        b11 = transport._b11
        with b11._transaction(None,request.origin,request.token) as now:
            _,ctx,_ = b11._load(request,now,("authenticated",))
            _,actor,_ = b11._policy(ctx)
            binding = transport._binding(ctx.session_id)
            require(binding.confirmed == 1 and transport._verify_client(
                ctx,evidence.operation,evidence.body,evidence))
            stored = self._db.execute(f"SELECT * FROM {_TABLE} WHERE operation_id=?",
                                      (evidence.operation_id,)).fetchone()
            idem,_ = self._candidate(actor,evidence)
            require(stored is not None and stored[:-2] == (evidence.operation_id,evidence.request_id,
                    idem,evidence.session_id,actor.account_id,evidence.operation,evidence.body,
                    evidence.payload_sha256,evidence.expires_at) and stored[-1] is not None)
            original = datetime.fromtimestamp(stored[-2],timezone.utc)

            def recheck():
                _,_,fresh = b11._policy(ctx)
                b11._recheck(request,("authenticated",),ctx,deadlines=(fresh,),caps=(stored[-1],))
                require(transport._binding(ctx.session_id) == binding)
                limit = min(original,fresh)
                require(self._clock() < limit)
                return limit

            return self._reader()._apply_committed_browser_action(actor,evidence,reauthorize=recheck)
