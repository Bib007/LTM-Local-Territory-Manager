"""One-boot authorization for an isolated Supervisor rehearsal, not a live launcher."""

from copy import deepcopy
from dataclasses import dataclass, field
from hashlib import sha256
import re
from secrets import token_hex
from time import monotonic

from portal.access_policy import require
from portal.card_assignments import _pack

DOMAIN = b"LTM fictional Supervisor cold restart v1\0"
HEX40 = re.compile(r"[a-f0-9]{40}")
HEX64 = re.compile(r"[a-f0-9]{64}")


@dataclass
class BootChallenge:
    """Create in the new process before asking the independent fixture witness."""

    candidate: str
    run: str
    state: dict
    nonce: str = field(init=False, default_factory=lambda: token_hex(32))
    _deadline: float = field(init=False, default_factory=lambda: monotonic() + 15)
    _used: bool = field(init=False, default=False)
    _profile: bytes = field(init=False, repr=False)

    def __post_init__(self):
        self._profile = _pack(self.state)

    def message(self):
        require(bool(HEX40.fullmatch(self.candidate) and HEX64.fullmatch(self.nonce)
                     and re.fullmatch(r"[a-z0-9-]{1,64}", self.run)))
        return DOMAIN + _pack({"candidate": self.candidate, "run": self.run, "nonce": self.nonce,
                              "profile_sha256": sha256(self._profile).hexdigest()})

    def authorize(self, verifier, signature, *, current_state):
        """One signature per boot, using a verifier supplied by the harness, not app data."""
        require(not self._used)
        self._used = True
        require(monotonic() < self._deadline and _pack(current_state) == self._profile)
        verifier.verify(signature, self.message())


def witness_boot(challenge, *, marker, signer, desktop_state, portal_state):
    """Sign only a stopped profile verified by the independently opened witness."""
    stopped = deepcopy(desktop_state)
    payload = challenge.message()
    require(challenge._profile == _pack(stopped))
    marker.resume(stopped, deepcopy(portal_state))
    return signer.sign(payload)
