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


def read_restart_signature(fd, *, deadline):
    """Read one bounded ASCII signature without blocking on a partial line."""
    import os
    import selectors

    data = bytearray()
    with selectors.DefaultSelector() as selector:
        selector.register(fd, selectors.EVENT_READ)
        while len(data) < 129:
            remaining = deadline - monotonic()
            if remaining <= 0 or not selector.select(remaining):
                return None
            chunk = os.read(fd, 130 - len(data))
            if not chunk:
                return None
            data.extend(chunk)
            if b"\n" in data:
                if not re.fullmatch(rb"[0-9a-f]{128}\n", data):
                    return None
                return bytes.fromhex(data[:-1].decode("ascii"))
    return None


def witness_boot(challenge, *, marker, signer, desktop_state, portal_state):
    """Sign only a stopped profile verified by the independently opened witness."""
    stopped = deepcopy(desktop_state)
    payload = challenge.message()
    require(challenge._profile == _pack(stopped))
    marker.resume(stopped, deepcopy(portal_state))
    return signer.sign(payload)


def cold_restart_worker():
    """Observe a stopped fictional copy in a fresh process, without opening Store."""
    import sys
    from pathlib import Path
    from cryptography.exceptions import InvalidSignature
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
    from haos_supervisor_desktop_rollback import inventory
    from portal.access_policy import AccessDenied

    profile, candidate, run, public_key = sys.argv[1:]
    profile = Path(profile)
    require(profile.is_absolute())
    verifier = Ed25519PublicKey.from_public_bytes(bytes.fromhex(public_key))

    def observe():
        return {"guard_revision": 2, "profile": "fictional-cold-restart", "files": inventory(profile)}

    boot = BootChallenge(candidate, run, observe())
    print(boot.message().hex(), flush=True)
    response = read_restart_signature(sys.stdin.fileno(), deadline=boot._deadline)
    if response is None:
        return 2
    try:
        boot.authorize(verifier, response, current_state=observe())
    except (AccessDenied, InvalidSignature):
        return 2
    print("verified stopped fictional profile", flush=True)
    return 0


def exercise_worker(command, *, expected, key, marker_open, portal_state, available=True, **process):
    """Drive local or container stdio; never sign a worker-supplied inventory."""
    import json
    import selectors
    import subprocess

    with subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True,
                          **process) as worker, selectors.DefaultSelector() as selector:
        try:
            selector.register(worker.stdout, selectors.EVENT_READ)
            if not selector.select(12):
                raise TimeoutError("No challenge from the cold restart worker")
            line = worker.stdout.readline(2048)
            if not line.endswith("\n"):
                raise RuntimeError("The cold restart worker exited or did not return a bounded challenge")
            raw = bytes.fromhex(line)
            require(raw.startswith(DOMAIN))
            message = json.loads(raw[len(DOMAIN):])
            expected.nonce = message["nonce"]
            reply = ""
            if available and raw == expected.message():
                with marker_open() as marker:
                    marker.resume(expected.state, portal_state)
                    reply = key.sign(expected.message()).hex() + "\n"
            out, _ = worker.communicate(input=reply, timeout=8)
            return worker.returncode, out
        finally:
            if worker.poll() is None:
                worker.kill()
                worker.wait(timeout=5)


if __name__ == "__main__":
    raise SystemExit(cold_restart_worker())
