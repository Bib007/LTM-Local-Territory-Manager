"""Role-bound check of the independent beta data version, not authorization."""
from dataclasses import dataclass
import time

from .access_policy import require
from .beta_data_version import BetaDataVersion, _pointer
from .haos_deployment import HAOSDeployment


@dataclass(frozen=True)
class VersionPointer:
    role: str
    revision: int
    digest: str

    def request_value(self):
        value = {"revision": self.revision, "digest": self.digest}
        require(self.role in ("desktop", "portal") and _pointer(value))
        return value


class HAOSVersionGate:
    """Check only the owner-derived version pointers at the fixed marker origin.

    Neither these pointers nor a positive marker response authorizes any user,
    card or mutation. Only a trusted, already guarded local writer should
    supply the current pair (never a browser or request body).
    """

    def __init__(self, settings, marker, *, monotonic=time.monotonic):
        require(type(settings) is HAOSDeployment and type(marker) is BetaDataVersion
                and settings.role == marker.role and settings.data_version_origin == marker.origin)
        self._settings = settings
        self._marker = marker
        self._ticks = monotonic

    @property
    def settings(self):
        """The validated, immutable installation settings for this marker."""
        return self._settings

    @classmethod
    def load(cls, root, *, role, channel="account"):
        settings = HAOSDeployment.load(root, role=role)
        marker = BetaDataVersion.from_haos_file(root, role=role, channel=channel)
        require(settings is not None and marker is not None)
        return cls(settings, marker)

    @staticmethod
    def _pair(read_current_pair):
        pointers = read_current_pair()
        require(type(pointers) is tuple and len(pointers) == 2
                and all(type(value) is VersionPointer for value in pointers)
                and {value.role for value in pointers} == {"desktop", "portal"})
        return {value.role: value.request_value() for value in pointers}

    def _live(self, deadline):
        require(type(deadline) in (float, int))
        now = self._ticks()
        require(now < deadline)
        return now

    def begin_write(self, pair, *, deadline):
        """Hold exactly one role's next commit at the independent service."""
        from uuid import uuid4
        start = self._live(deadline)
        ticket = uuid4().hex
        require(self._marker({"op":"prepare", "pair":self._pair(lambda: pair),
                              "side":self._marker.role, "ticket":ticket}) is True)
        require(start <= self._live(deadline))
        return ticket

    def finish_write(self, ticket, pair, *, deadline):
        """A missing response is not a successful commit and is never retried."""
        start = self._live(deadline)
        require(self._marker({"op":"finish", "pair":self._pair(lambda: pair),
                              "side":self._marker.role, "ticket":ticket}) is True)
        require(start <= self._live(deadline))

    def require_role(self, role):
        require(self._marker.role == role)

    def verify_current(self, read_current_pair, *, deadline):
        """Check exact pair, unchanged local snapshot, and caller's original window.

        This performs I/O outside SQLite transactions. A caller must still
        serialize the corresponding local final commit with its domain guard.
        Never retry an outage or assume the version service is available.
        """
        require(callable(read_current_pair) and type(deadline) in (float, int))
        start = self._ticks()
        require(start < deadline)
        offer = self._pair(read_current_pair)
        preflight = self._ticks()
        require(start <= preflight < deadline)
        require(self._marker({"op":"verify", "pair":offer}) is True)
        after = self._ticks()
        require(preflight <= after < deadline and self._pair(read_current_pair) == offer)
        require(after <= self._ticks() < deadline)
