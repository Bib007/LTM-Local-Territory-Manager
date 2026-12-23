"""HAOS internal Desktop–Portal transport, not a sync server."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from enum import Enum
from ipaddress import ip_address, ip_network
import json
from select import select
import socket
import socketserver
from threading import Thread
from time import monotonic, sleep, time

from cryptography import x509
from cryptography.hazmat.primitives import hashes

from .access_policy import require
from .haos_deployment import DESKTOP_APP, PORTAL_APP, _unique
from .haos_first_publisher import _MAX_HANDOFF_BYTES, decode_publisher_enrollment
from .haos_version_gate import HAOSVersionGate, VersionPointer
from .peer_tls import server_context
from .storage import _private

PORT = 9245
NETWORK = ip_network("172.30.32.0/23")
REQUEST = b"GET /internal/peer-transport HTTP/1.0\r\n\r\n"
VERSION_REQUEST = b"GET /internal/data-version-1 HTTP/1.0\r\n\r\n"
ENROLLMENT_REQUEST = b"PUT /internal/enrollments-v1 HTTP/1.0\r\n\r\n"
VERSION_PREFIX = b"LTMG41\x01"
ENROLLMENT_READY = b"LTM-ENROLLMENT-V1-READY\n"
ENROLLMENT_ACK = b"LTMENR1R"
ENROLLMENT_CHECK = b"LTMENR1C"
_MAX_RECHECKS = 16
SUCCESS = b"HTTP/1.0 204 No Content\r\nCache-Control: no-store\r\n\r\n"


class EnrollmentDelivery(Enum):
    """Transport outcome; none of these states confirms an active account."""
    NOT_SENT = "not_sent"
    RECEIPT_UNKNOWN = "receipt_unknown"
    RECEIVED = "received"


def _enrollment_receipt(decision):
    # The receipt is bound to the exact approval sequence on this TLS session.
    # No account data, invitation code or generic connectivity response.
    return ENROLLMENT_ACK + decision.sequence.to_bytes(8, "big")


def _addresses():
    result = []
    for app in (DESKTOP_APP, PORTAL_APP):
        entries = socket.getaddrinfo(app.replace("_", "-"), PORT, socket.AF_INET, socket.SOCK_STREAM)
        values = {row[4][0] for row in entries}
        require(len(values) == 1)
        address = ip_address(values.pop())
        require(address in NETWORK and int(address) > int(NETWORK.network_address) + 3
                and address != NETWORK.broadcast_address)
        result.append(str(address))
    require(result[0] != result[1])
    return tuple(result)


def _paths(folder):
    paths = dict(ca_file=folder / "ca.pem", cert_file=folder / "app.pem", key_file=folder / "app.key")
    for path in paths.values():
        _private(path)
    return paths


def _read(sock, size, deadline):
    out = bytearray()
    while len(out) < size:
        remaining = deadline - monotonic()
        require(remaining > 0)
        sock.settimeout(remaining)
        block = sock.recv(size - len(out))
        require(block)
        out.extend(block)
    return out


def _version_frame(pointer):
    return json.dumps({"purpose":"haos-beta-data-version", "side":pointer.role,
                       "pointer":pointer.request_value()}, sort_keys=True,
                      separators=(",", ":"), ensure_ascii=True).encode("ascii")


def _version_check(link, *, gate, read_local, role, authorize, deadline):
    """Only transport metadata. Both peers verify using their own service credential."""
    authorize()
    own = read_local()
    require(type(own) is VersionPointer and own.role == role)
    frame = _version_frame(own)
    remaining = deadline - monotonic()
    require(remaining > 0)
    link.settimeout(remaining)
    link.sendall(VERSION_PREFIX + len(frame).to_bytes(2, "big") + frame)
    require(_read(link, len(VERSION_PREFIX), deadline) == VERSION_PREFIX)
    length = int.from_bytes(_read(link, 2, deadline), "big")
    require(0 < length <= 256)
    raw = _read(link, length, deadline)
    incoming = json.loads(raw, object_pairs_hook=_unique)
    other_role = "portal" if role == "desktop" else "desktop"
    require(type(incoming) is dict and incoming.keys() == {"purpose","side","pointer"}
            and incoming["side"] == other_role and incoming["purpose"] == "haos-beta-data-version"
            and type(incoming["pointer"]) is dict and incoming["pointer"].keys() == {"revision","digest"})
    peer = VersionPointer(other_role, **incoming["pointer"])
    require(_version_frame(peer) == raw)
    gate.require_role(role)

    def current():
        authorize()
        require(read_local() == own)
        return own, peer

    gate.verify_current(current, deadline=deadline)
    authorize()
    require(read_local() == own and monotonic() < deadline)
    return own, peer


class _TransportServer(socketserver.TCPServer):
    allow_reuse_address = True

    def verify_request(self, request, client_address):
        return client_address[0] == self.desktop_ip

    def handle_error(self, request, client_address):
        # Do not log addresses, certificates, or request data.
        pass


class _TransportHandler(socketserver.BaseRequestHandler):
    def handle(self):
        self.request.settimeout(2)
        with self.server.tls.wrap_socket(self.request, server_side=True) as link:
            deadline = monotonic() + 5
            request = _read(link, len(REQUEST), deadline)
            require(request in (REQUEST, VERSION_REQUEST, ENROLLMENT_REQUEST))

            def authorize():
                self.server.registry.authorize_transport_status(link, local_pin=self.server.local_pin)

            authorize()
            receiver = self.server.enrollment_received
            if request == ENROLLMENT_REQUEST:
                # Not enabled by default; readiness is not domain authorization.
                require(callable(receiver) or callable(self.server.enrollment_rechecked))
            if request in (VERSION_REQUEST, ENROLLMENT_REQUEST):
                from .haos_account_store import HAOSAccountStore
                from .haos_account_version import portal_account_pointer
                registry = self.server.registry
                gate = HAOSVersionGate.load(registry.path.parent.parent, role="portal")
                accounts = HAOSAccountStore(registry)

                def portal_pointer():
                    return self.server.account_pointer() if self.server.account_pointer else portal_account_pointer(accounts)

                current, desktop_pointer = _version_check(link, gate=gate, read_local=portal_pointer,
                    role="portal", authorize=authorize, deadline=deadline)
            if request == ENROLLMENT_REQUEST:
                link.sendall(ENROLLMENT_READY)
                length = int.from_bytes(_read(link, 2, deadline), "big")
                require(0 < length <= _MAX_HANDOFF_BYTES)
                enrollment = decode_publisher_enrollment(bytes(_read(link, length, deadline)))
                registry = self.server.registry
                decision = enrollment.decision
                authorize()
                require(enrollment.desktop_id == registry.deployment.installation
                        and registry.installation_identity() == (decision.installation_id, decision.epoch_id)
                        and decision.issued <= time() < decision.expires
                        and portal_pointer() == current)
                guarded = self.server.enrollment_rechecked
                if guarded is not None:
                    checks = 0

                    def recheck():
                        nonlocal checks
                        require(checks < _MAX_RECHECKS and monotonic() < deadline
                                and decision.issued <= time() < decision.expires)
                        authorize()
                        link.sendall(ENROLLMENT_CHECK + decision.sequence.to_bytes(8, "big"))
                        require(_read(link, 1, deadline) == b"\x01")
                        authorize()
                        require(time() < decision.expires and monotonic() < deadline)
                        checks += 1
                        return True

                    require(guarded(enrollment, desktop_pointer, recheck, deadline) is True and checks > 0)
                else:
                    require(receiver(enrollment) is True)
                authorize()
                require(time() < decision.expires and monotonic() < deadline)
                link.sendall(_enrollment_receipt(decision))
            else:
                link.sendall(SUCCESS)


@contextmanager
def portal_transport_service(*, enrollment_received=None, enrollment_rechecked=None, account_pointer=None):
    """Optional private receiver must still use its own guarded transaction."""
    require(account_pointer is None or callable(account_pointer))
    require(enrollment_received is None or callable(enrollment_received))
    require(enrollment_rechecked is None or callable(enrollment_rechecked) and enrollment_received is None)
    from . import haos_peer_registry
    desktop, portal = _addresses()
    folder = haos_peer_registry.DEPLOYMENT_ROOT / "portal-peer"
    registry = haos_peer_registry.HAOSPortalPeerRegistry.from_owned_admin_key()
    # Check that a locally provisioned registry is available before binding.
    with registry._transaction():
        pass
    paths = _paths(folder)
    leaf = x509.load_pem_x509_certificate(paths["cert_file"].read_bytes())
    with _TransportServer((portal, PORT), _TransportHandler) as server:
        server.desktop_ip, server.registry = desktop, registry
        server.enrollment_received = enrollment_received
        server.enrollment_rechecked = enrollment_rechecked
        server.account_pointer = account_pointer
        server.tls = server_context(**paths)
        server.local_pin = leaf.fingerprint(hashes.SHA256()).hex()
        thread = Thread(target=server.serve_forever, kwargs={"poll_interval": 0.1},
                        name="ltm-haos-peer-transport", daemon=True)
        thread.start()
        try:
            yield
        finally:
            server.shutdown()
            thread.join()


def _relay(listener, desktop, portal, deadline):
    listener.settimeout(3)
    accepted, _ = listener.accept()
    with accepted, socket.create_connection((portal, PORT), timeout=3,
                                             source_address=(desktop, 0)) as remote:
        peers = {accepted: remote, remote: accepted}
        budget = 128 * 1024
        while peers:
            remaining = deadline - monotonic()
            require(remaining > 0)
            ready, _, _ = select(list(peers), [], [], remaining)
            require(ready)
            for source in ready:
                target = peers[source]
                block = source.recv(8192)
                if not block:
                    target.shutdown(socket.SHUT_WR)
                    del peers[source]
                    continue
                budget -= len(block)
                require(budget >= 0)
                target.settimeout(max(0.001, deadline - monotonic()))
                target.sendall(block)


def probe_portal_transport(*, verify_version=False):
    return _desktop_exchange(verify_version=verify_version)


def confirm_startup_connection(*, check_data_version):
    """Allow Portal to start slightly later; never retry a version check or a write.

    Run in the Desktop's startup worker, not in the browser or main app thread.
    The finite waits apply only to the non-mutating connection probe.
    """
    require(type(check_data_version) is bool)
    for delay in (0, 1, 2, 4):
        if delay:
            sleep(delay)
        if probe_portal_transport() == "verified":
            version = probe_portal_transport(verify_version=True) if check_data_version else "not_configured"
            return "verified", version
    return "unverified", "waiting_for_portal" if check_data_version else "not_configured"


def read_verified_portal_pointer():
    """Read Portal's current version over its installed private connection."""
    return _desktop_exchange(verify_version=True, read_pointer=True)


def transfer_publisher_enrollment(export, *, revalidate=None):
    """Pass the pinned peer identity to a trusted local Desktop journal exporter.

    The exporter also receives the current independently verified Portal
    pointer from this socket. A matching receipt confirms delivery only,
    not account activation.
    If anything fails after the payload starts, delivery is uncertain;
    callers must not automatically send it again or claim success.
    """
    require(callable(export) and (revalidate is None or callable(revalidate)))
    return _desktop_exchange(export=export, revalidate=revalidate)


def _desktop_exchange(*, verify_version=False, read_pointer=False, export=None, revalidate=None):
    from .haos_pair_cli import desktop_module
    enrollment_started = False
    try:
        require(type(verify_version) is bool and type(read_pointer) is bool
                and (not read_pointer or verify_version and export is None)
                and len(VERSION_REQUEST) == len(ENROLLMENT_REQUEST) == len(REQUEST))
        desktop, portal = _addresses()
        registry = desktop_module("haos_peer_registry").HAOSDesktopPeerRegistry()
        if verify_version or export is not None:
            gate = HAOSVersionGate.load(registry.root.parent, role="desktop")
            journal = desktop_module("haos_publisher_approvals").DesktopPublisherApprovals(registry.root.parent)
        credential = registry.transport_credential()
        binding = registry.binding(credential)
        paths = _paths(registry.root)
        deadline = monotonic() + 6
        with socket.socket() as listener:
            # Release the exact local endpoint for a later probe after TIME_WAIT.
            # Do not use SO_REUSEPORT: simultaneous listeners are forbidden.
            listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            listener.bind(("127.0.0.1", binding.port))
            listener.listen(1)
            with ThreadPoolExecutor(max_workers=1) as pool:
                relay = pool.submit(_relay, listener, desktop, portal, deadline)
                with registry.open_transport(credential, **paths) as link:
                    link.settimeout(2)
                    kind = ENROLLMENT_REQUEST if export is not None else VERSION_REQUEST if verify_version else REQUEST
                    link.sendall(kind)
                    if kind in (VERSION_REQUEST, ENROLLMENT_REQUEST):
                        current, peer_pointer = _version_check(link, gate=gate, read_local=journal.pointer, role="desktop",
                            authorize=lambda: registry.authorize_transport(link, credential), deadline=deadline)
                    expected_response = SUCCESS
                    if kind == ENROLLMENT_REQUEST:
                        require(_read(link, len(ENROLLMENT_READY), deadline) == ENROLLMENT_READY)
                        registry.authorize_transport(link, credential)
                        require(journal.pointer() == current)
                        message = export((binding.portal_id, binding.epoch_id), peer_pointer, deadline)
                        enrollment = decode_publisher_enrollment(message)
                        d = enrollment.decision
                        require(enrollment.desktop_id == binding.desktop_id
                                and (d.installation_id, d.epoch_id) == (binding.portal_id, binding.epoch_id)
                                and d.issued <= time() < d.expires and monotonic() < deadline
                                and journal.pointer() == current)
                        registry.authorize_transport(link, credential)
                        expected_response = _enrollment_receipt(d)
                        enrollment_started = True
                        link.sendall(len(message).to_bytes(2, "big") + message)
                    response = _read(link, len(expected_response), deadline)
                    if kind == ENROLLMENT_REQUEST:
                        check_frame = ENROLLMENT_CHECK + d.sequence.to_bytes(8, "big")
                        for _ in range(_MAX_RECHECKS):
                            if response != check_frame:
                                break
                            registry.authorize_transport(link, credential)
                            require(revalidate is not None and d.issued <= time() < d.expires
                                    and revalidate(current, deadline) is True)
                            registry.authorize_transport(link, credential)
                            require(monotonic() < deadline)
                            link.sendall(b"\x01")
                            response = _read(link, len(expected_response), deadline)
                    require(response == expected_response)
                    registry.authorize_transport(link, credential)
                relay.result()
        if read_pointer:
            return peer_pointer
        return "verified" if export is None else EnrollmentDelivery.RECEIVED
    except (OSError, ValueError):
        if read_pointer:
            return None
        if export is None:
            return "unverified"
        return EnrollmentDelivery.RECEIPT_UNKNOWN if enrollment_started else EnrollmentDelivery.NOT_SENT
