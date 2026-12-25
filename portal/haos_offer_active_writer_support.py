"""Exact provisioning and wire equality for one already approved retain."""
from hashlib import sha256

from .access_policy import require,uuid
from .card_delivery import ProtectedCardDelivery
from .content_transport import VerifiedEnvelope


def guarded_action_identity(action):
    envelope,account,publisher = action
    require(type(envelope) is VerifiedEnvelope and envelope.operation in ("loans.retain","loans.return")
            and sha256(envelope.body).hexdigest()==envelope.payload_sha256)
    if envelope.operation=="loans.retain":
        _,fields = ProtectedCardDelivery._retain_body(envelope.body,physical=False)
    else:
        _,fields,complete = ProtectedCardDelivery._return_body(envelope.body)
        require(not complete)
    require(fields["auth_revision"]==envelope.auth_revision)
    return dict(operation=envelope.operation,account_id=uuid(account),publisher_id=uuid(publisher),auth_revision=envelope.auth_revision,
                request_id=uuid(envelope.request_id),operation_id=uuid(envelope.operation_id),
                body_sha256=envelope.payload_sha256,**{k:fields[k] for k in (
                    "card_id","generation","card_revision","projection_revision","loan_id","loan_revision","cycle_revision")})
