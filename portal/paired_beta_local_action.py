"""Private in-process domain command; never an authenticated V2 wire envelope."""
from dataclasses import dataclass

from .access_policy import Session, require


@dataclass(frozen=True, repr=False)
class PairedBetaLocalAction:
    """One exact previously verified browser intention, locally reauthorized."""

    original: object
    session: Session
    peer: tuple
    stream_id: str
    expires_at: int
    check_live: object
    owned_login_revision: int | None = None
    reviewed_login_revision: int | None = None

    @property
    def request_id(self):
        return self.original.request_id

    @property
    def operation_id(self):
        return self.original.operation_id

    @property
    def body(self):
        return self.original.body

    @property
    def payload_sha256(self):
        return self.original.payload_sha256

    @property
    def epoch_id(self):
        return self.session.epoch_id

    def verify(self, session, operation, *, peer, stream_id):
        require(type(session) is Session and session == self.session and peer == self.peer
                and stream_id == self.stream_id and operation == self.original.operation)
        return self.check_live()
