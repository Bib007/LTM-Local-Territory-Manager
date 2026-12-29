"""Private, explicitly provisioned workerd marker for the guided V2 runtime."""
from contextlib import contextmanager
import fcntl
from hashlib import sha256
import json
import os
from pathlib import Path
import selectors
import subprocess
from threading import RLock
from time import monotonic
from uuid import UUID

from portal.access_policy import require
from portal.card_assignments import _pack
from portal.storage import _private, _safe_ancestors

BRIDGE = Path(__file__).with_name("g41-fictional-marker") / "fixture-bridge.mjs"
OUTCOMES = {"provision": (201, "provisioned"), "verify": (200, "verified"),
            "prepare": (200, "held"), "finish": (200, "committed")}


def _pointer(side, state):
    revision = state["guard_revision"] if side == "desktop" else state["state"]["revision"]
    return {"revision": revision, "digest": sha256(_pack(state)).hexdigest()}


@contextmanager
def _open_pair_marker_rpc(directory, *, independent_of):
    """Start a local process against a separate, app-unmounted witness directory."""
    directory = Path(directory).absolute()
    _safe_ancestors(directory.parent)
    _private(directory, directory=True)
    require(not directory.is_symlink())
    directory = directory.resolve(strict=True)
    for path in independent_of:
        path = Path(path).resolve()
        require(not directory.is_relative_to(path) and not path.is_relative_to(directory))

    lock = os.open(directory / ".ltm-marker.lock",
                   os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
    try:
        _private(directory / ".ltm-marker.lock")
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        with subprocess.Popen(["node", str(BRIDGE), "--persist", str(directory)],
                              stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                              stderr=subprocess.DEVNULL, text=True) as process, selectors.DefaultSelector() as selector:
            selector.register(process.stdout, selectors.EVENT_READ)

            def rpc(request):
                process.stdin.write(json.dumps(request, separators=(",", ":")) + "\n")
                process.stdin.flush()
                if not selector.select(7 if request["op"] in ("provision", "verify") else 2):
                    return False
                reply = process.stdout.readline(256)
                if not reply.endswith("\n"):
                    return False
                status, state = OUTCOMES[request["op"]]
                return json.loads(reply) == {"status": status, "state": state}

            try:
                yield rpc
            finally:
                process.stdin.close()
                try:
                    process.wait(timeout=3)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait(timeout=3)
    finally:
        os.close(lock)


@contextmanager
def open_pair_marker(directory, *, independent_of):
    with _open_pair_marker_rpc(directory, independent_of=independent_of) as rpc:
        yield PairMarker(rpc)


def resume_haos_beta_marker(client, *, desktop, portal):
    """Use the role's fixed HTTPS client after acquiring both observed journals.

    The caller must obtain the peer state through the existing authenticated
    exchange and hold its writer guard. This only reopens a current marker;
    it cannot provision a pair or turn contact into pairing authority.
    """
    from portal.beta_data_version import BetaDataVersion

    require(type(client) is BetaDataVersion)
    marker = PairMarker(client, writer_role=client.role)
    marker.resume(desktop, portal)
    return marker


_HAOS_ROLE_PRIVATE_CONFIG = {
    "desktop": Path("/data/ltm2-data-version-desktop"),
    "portal": Path("/config/ltm2-data-version-portal"),
}


def resume_configured_haos_beta_marker(role, *, desktop, portal):
    """Compose the version guard for an already authenticated fictional pair.

    Runtime code must supply the actual locked journal snapshots, not fields
    from a request or HELLO. This is intentionally not called at app startup:
    contact alone never warrants trusting a backup or enabling writes.
    """
    from portal.beta_data_version import BetaDataVersion

    require(os.environ.get("LTM_PRIVATE_PAIR_CANDIDATE") == "1"
            and role in _HAOS_ROLE_PRIVATE_CONFIG)
    client = BetaDataVersion.from_haos_file(_HAOS_ROLE_PRIVATE_CONFIG[role], role=role)
    require(client is not None)
    return resume_haos_beta_marker(client, desktop=desktop, portal=portal)


def negotiate_haos_beta_marker(role, connection, *, local_journal, authorize):
    """Compare two live private app journals on the existing authenticated channel.

    Run immediately before an A05 operation, under the calling app's writer
    guard. The peer sends only its revision and digest, not a document,
    credential, file, card, or approval. Both apps must independently verify
    the exact pair; a matched marker never authorizes other operations.
    """
    from portal.beta_data_version import BetaDataVersion

    require(os.environ.get("LTM_PRIVATE_PAIR_CANDIDATE") == "1"
            and role in _HAOS_ROLE_PRIVATE_CONFIG)
    client = BetaDataVersion.from_haos_file(_HAOS_ROLE_PRIVATE_CONFIG[role], role=role)
    require(client is not None and client.channel == "account")
    return _negotiate_pointers(client, connection, local_journal=local_journal, authorize=authorize)


def negotiate_congregation_card_marker(role, connection, *, local_journal=None, local_pointer=None,
                                      authorize, deadline):
    """Check the card journals only, over an already authorized normal HAOS peer.

    The caller owns the locked journal and must recheck the same authenticated
    V2 connection on every invocation of authorize. This never provisions,
    adopts a journal, or authorizes a card operation.
    """
    return _negotiate_normal_marker("cards", role, connection, local_journal=local_journal,
                                    local_pointer=local_pointer, authorize=authorize, deadline=deadline)


def negotiate_congregation_directory_marker(role, connection, *, local_pointer, authorize, deadline):
    """Check only the separately provisioned D66 journal on its private V2 link."""
    return _negotiate_normal_marker("directory", role, connection, local_journal=None,
                                    local_pointer=local_pointer, authorize=authorize, deadline=deadline)


def _negotiate_normal_marker(channel, role, connection, *, local_journal, local_pointer, authorize, deadline):
    from portal.beta_data_version import BetaDataVersion
    from portal.contract_version import V2
    from portal.haos_deployment import HAOSDeployment, isolated_owned_login_image
    from portal.haos_pair_setup import DESKTOP, PORTAL
    from portal.peer_pairing import Binding

    roots = {"desktop": DESKTOP, "portal": PORTAL}
    require(type(role) is str and role in roots and not isolated_owned_login_image()
            and channel in ("cards","directory")
            and type(deadline) in (float, int) and monotonic() < deadline)
    settings = HAOSDeployment.load(roots[role], role=role)
    client = BetaDataVersion.from_haos_file(roots[role], role=role, channel=channel)
    require(settings is not None and client is not None and client.channel == channel
            and client.role == role and settings.data_version_origin == client.origin)
    binding = authorize()
    require(type(binding) is Binding and binding.checked().contract_version == V2
            and binding.desktop_id == settings.installation)

    def recheck():
        require(monotonic() < deadline and authorize() == binding)

    return _negotiate_pointers(client, connection, local_journal=local_journal,
                               local_pointer=local_pointer, authorize=recheck, deadline=deadline)


def _negotiate_pointers(client, connection, *, local_journal, authorize, deadline=None, local_pointer=None):
    from portal.beta_data_version import _pointer as valid_pointer

    role = client.role
    other = "portal" if role == "desktop" else "desktop"
    require((callable(local_journal) and local_pointer is None) or
            (client.channel in ("cards","directory") and local_journal is None and callable(local_pointer)))
    if local_pointer is None:
        local_pointer = lambda: _pointer(role, local_journal())
    authorize()
    own = local_pointer()
    require(valid_pointer(own))
    purpose, prefix = {
        "account": ("haos-beta-data-version", b"LTMG41\x01"),
        "cards": ("haos-beta-card-version", b"LTMG41\x02"),
        "directory": ("haos-beta-directory-version", b"LTMG41\x03"),
    }[client.channel]
    payload = _pack({"purpose": purpose, "side": role, "pointer": own})
    transport_deadline = monotonic() + 2
    if deadline is not None:
        transport_deadline = min(transport_deadline, deadline)

    def read_exact(count):
        result = bytearray()
        while len(result) < count:
            remaining = transport_deadline - monotonic()
            require(remaining > 0)
            connection.settimeout(remaining)
            part = connection.recv(count - len(result))
            require(part)
            result.extend(part)
        return bytes(result)

    remaining = transport_deadline - monotonic()
    require(remaining > 0)
    connection.settimeout(remaining)
    connection.sendall(prefix + len(payload).to_bytes(2, "big") + payload)
    require(read_exact(len(prefix)) == prefix)
    size = int.from_bytes(read_exact(2), "big")
    require(0 < size <= 256)
    frame = read_exact(size)
    peer = json.loads(frame)
    require(type(peer) is dict and _pack(peer) == frame
            and peer.keys() == {"purpose", "side", "pointer"}
            and peer["purpose"] == purpose and peer["side"] == other
            and valid_pointer(peer["pointer"]))
    authorize()
    require(local_pointer() == own)
    marker = PairMarker(client, writer_role=role)
    marker.resume_observed_pointers({role: own, other: peer["pointer"]})
    # Cloud verification must not extend or replace the live paired session.
    authorize()
    require(local_pointer() == own)
    return marker

class DesktopPipeMarker:
    """Desktop-only participant using an inherited fictional supervisor pipe."""
    def __init__(self, channel):
        from multiprocessing.connection import Connection
        require(type(channel) is Connection and channel.readable and channel.writable)
        self._channel = channel

    def participant(self, side):
        require(side == "desktop")
        def call(op, commit_id, state):
            require(op in ("verify", "prepare", "finish"))
            raw = _pack({"op": op, "commit_id": commit_id, "state": state})
            require(len(raw) <= 8192)
            self._channel.send_bytes(raw)
            require(self._channel.poll(5) and self._channel.recv_bytes(2) == b"ok")
            return True

        return call


class PairMarker:
    def __init__(self, send, *, writer_role=None):
        require(writer_role in (None, "desktop", "portal"))
        self._send = send
        self._writer_role = writer_role
        self._lock = RLock()
        self._pair = None
        self._held = None
        self._desktop_offer = None
        self._denied = False
        self._participants = {side: self._participant(side) for side in ("desktop", "portal")}

    def _checked(self, operation, pair, **fields):
        # A lost or ambiguous response closes this coordinator permanently.
        self._denied = True
        require(self._send({"op": operation, "pair": pair, **fields}) is True)
        self._denied = False

    def _bind(self, operation, desktop, portal):
        with self._lock:
            require(self._pair is None and not self._denied)
            pair = {"desktop": _pointer("desktop", desktop), "portal": _pointer("portal", portal)}
            self._checked(operation, pair)
            self._pair = pair

    def provision(self, desktop, portal):
        self._bind("provision", desktop, portal)

    def resume(self, desktop, portal):
        """Reopen only a witnessed exact pair. Never reset or recover a held write."""
        self._bind("verify", desktop, portal)

    def resume_observed_pointers(self, pair):
        """Verify pointers obtained on the authenticated internal HAOS transport."""
        from portal.beta_data_version import _pointer as valid_pointer

        with self._lock:
            require(self._writer_role is not None and self._pair is None and not self._denied)
            require(type(pair) is dict and pair.keys() == frozenset(("desktop", "portal"))
                    and all(valid_pointer(v) for v in pair.values()))
            pair = {side: value.copy() for side, value in pair.items()}
            self._checked("verify", pair)
            self._pair = pair

    @contextmanager
    def desktop_offer(self, state):
        """Freeze Desktop writes, without trapping the Portal HTTP worker on our lock."""
        with self._lock:
            require(self._desktop_offer is None)
            self.participant("desktop")("verify", None, state)
            offer = self._pair["desktop"]
            self._desktop_offer = offer
        try:
            yield
        finally:
            with self._lock:
                require(self._desktop_offer is offer and self._pair["desktop"] == offer)
                self._desktop_offer = None

    def participant(self, side):
        require(side in self._participants)
        return self._participants[side]

    def _participant(self, side):
        def call(op, commit_id, state):
            with self._lock:
                require(self._pair is not None and not self._denied)
                # Each cloud credential belongs to one app. Reject another
                # app's writes before touching the local marker or the network.
                require(op == "verify" or self._writer_role in (None, side))
                # The offer owns the Desktop generation until the browser /
                # Portal worker is finished. Only that side's mutations are barred.
                require(self._desktop_offer is None or side != "desktop" or op == "verify")
                pointer = _pointer(side, state)
                pair = {**self._pair, side: pointer}
                if op == "verify":
                    require(commit_id is None and self._held is None and pair == self._pair)
                    self._checked(op, pair)
                elif op == "prepare":
                    require(self._held is None and pair == self._pair)
                    ticket = UUID(commit_id).hex
                    self._checked(op, pair, side=side, ticket=ticket)
                    self._held = (side, ticket)
                elif op == "finish":
                    ticket = UUID(commit_id).hex
                    require(self._held == (side, ticket))
                    self._checked(op, pair, side=side, ticket=ticket)
                    self._pair = pair
                    self._held = None
                else:
                    require(False)
                return True

        return call


def negotiate_isolated_catalog_v3_predecessor(role, connection, *, binding, verified_floor,
        prepared_index_sha256, local_journal, authorize, deadline, opt_in):
    """Two-role opt-in to one prepared expansion at ACK8; not a write permit.

    Each caller obtains its own verified predecessor from its actual role
    journal. No claimed future guard value can satisfy this handshake.
    """
    from portal.haos_card_delivery_transport import _frame
    from portal.haos_offer_expand import PortalCatalogExpansionPredecessor, _OPT
    from portal.peer_pairing import Binding

    require(opt_in==_OPT and role in ("desktop","portal") and type(binding) is Binding
            and binding.checked().contract_version=="2.0.0" and callable(local_journal)
            and callable(authorize) and type(prepared_index_sha256) is str and len(prepared_index_sha256)==64
            and all(c in "0123456789abcdef" for c in prepared_index_sha256))
    if role=="desktop":
        from haos_normal_catalog_issue import DesktopCatalogExpansionFloor, _EXPANSION_FLOOR_SEAL

        require(type(verified_floor) is DesktopCatalogExpansionFloor and verified_floor.seal is _EXPANSION_FLOOR_SEAL)
    else:
        require(type(verified_floor) is PortalCatalogExpansionPredecessor and
                verified_floor.prepared_index_sha256==prepared_index_sha256)
    require(verified_floor.proposed_span==(9,11))
    checkpoint = verified_floor.checkpoint
    require(tuple(row[0] for row in checkpoint)==("desktop","portal"))
    pinned = {side:dict(revision=revision,digest=digest) for side,revision,digest in checkpoint}

    def current():
        require(monotonic()<deadline and authorize()==binding)
        observed = local_journal()
        require(_pointer(role,observed)==pinned[role] and
                (observed["stream_sequence"]==8 if role=="desktop" else
                 observed["status"]=="committed" and observed["state"]["watermark"]==8))
        return observed

    current()
    marker = negotiate_congregation_card_marker(role,connection,local_journal=current,authorize=authorize,deadline=deadline)
    require(marker._pair==pinned and marker._writer_role==role)
    other = "portal" if role=="desktop" else "desktop"
    common = dict(purpose="haos-isolated-v3-predecessor",pair=list(binding.identity()),
                  checkpoint=checkpoint,index_sha256=prepared_index_sha256,planned_span=[9,11])
    _frame(connection,b"3",1024,deadline,_pack(dict(common,role=role)))
    require(_frame(connection,b"3",1024,deadline)==_pack(dict(common,role=other)))
    observed = current()
    require(marker.participant(role)("verify",None,observed) is True and marker._pair==pinned)
    current()
    marker._catalog_v3_predecessor = (role,binding,checkpoint,prepared_index_sha256)
    return marker
