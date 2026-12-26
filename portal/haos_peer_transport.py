"""HAOS internal Desktop–Portal transport, not a sync server."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack, contextmanager
from dataclasses import dataclass
from enum import Enum
from ipaddress import ip_address, ip_network
import json
from secrets import token_hex
from select import select
import socket
import socketserver
from threading import Thread
from time import monotonic, sleep, time

from cryptography import x509
from cryptography.hazmat.primitives import hashes

from .access_policy import require, uuid
from .haos_deployment import DESKTOP_APP, PORTAL_APP, _unique, beta_app_ids, isolated_owned_login_image
from .haos_first_publisher import _MAX_HANDOFF_BYTES, decode_publisher_enrollment
from .haos_version_gate import HAOSVersionGate, VersionPointer
from .invitations import Decision, PURPOSE, TTL
from .peer_pairing import Binding
from .peer_tls import server_context
from .storage import _private

PORT = 9245
NETWORK = ip_network("172.30.32.0/23")
REQUEST = b"GET /internal/peer-transport HTTP/1.0\r\n\r\n"
VERSION_REQUEST = b"GET /internal/data-version-1 HTTP/1.0\r\n\r\n"
ENROLLMENT_REQUEST = b"PUT /internal/enrollments-v1 HTTP/1.0\r\n\r\n"
ENROLLMENT_MAIL_REQUEST = b"PUT /internal/invite-mail-v1 HTTP/1.0\r\n\r\n"
_ENROLL = (ENROLLMENT_REQUEST, ENROLLMENT_MAIL_REQUEST)
ENROLLMENT_STATUS_REQUEST = b"GET /internal/invite-ready-1 HTTP/1.0\r\n\r\n"
ACCOUNT_SCOPE_REQUEST = b"GET /internal/member-scope-1 HTTP/1.0\r\n\r\n"
ORIGIN_POLICY_REQUEST = b"PUT /internal/origin-mode-v1 HTTP/1.0\r\n\r\n"
_ORIGIN_READY = b"LTM-ORIGIN-V1-READY\n"
_ORIGIN_CHECK = b"LTM-ORIGIN-V1-CHECK\n"
CATALOG_OWNER_REQUEST = b"PUT /internal/catalog-own-v1 HTTP/1.0\r\n\r\n"
_CATALOG_OWNER_READY = b"LTM-CATALOG-OWNER-V1-READY\n"
_CATALOG_OWNER_CHECK = b"LTM-CATALOG-OWNER-V1-CHECK\n"
ACCOUNT_ACTIVITY_REQUEST = b"GET /internal/account-meta-1 HTTP/1.0\r\n\r\n"
_SCOPE_READY = b"LTM-SCOPE-V1-READY\n"
_SCOPE_LIMIT = 1024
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



@dataclass(frozen=True)
class VerifiedDesktopScope:
    """One current, authenticated account decision. Not a reusable grant."""
    account_id: str
    publisher_id: str
    group_id: str
    revision: int
    enabled: bool
    installation_id: str
    epoch_id: str
    desktop_pointer: VersionPointer
    invitation: Decision | None = None
    binding: Binding | None = None
    role: str = "publisher"


def _send_scope_frame(link, data, deadline, *, maximum=_SCOPE_LIMIT):
    from .card_assignments import _pack

    raw = _pack(data)
    require(0 < len(raw) <= maximum and monotonic() < deadline)
    link.settimeout(deadline-monotonic())
    link.sendall(len(raw).to_bytes(2,"big")+raw)


def _read_scope_frame(link, deadline, *, maximum=_SCOPE_LIMIT):
    from .card_assignments import _pack

    size = int.from_bytes(_read(link,2,deadline),"big")
    require(0 < size <= maximum)
    raw = _read(link,size,deadline)
    value = json.loads(raw,object_pairs_hook=_unique)
    require(type(value) is dict and _pack(value) == raw)
    return value


def _scope_body(result):
    if result is None:
        return None
    from .access_policy import GROUP_ROLES
    body = {key:getattr(result,key) for key in ("account_id","publisher_id","group_id","revision","enabled")}
    role = getattr(result, "role", "publisher")
    require(role in (GROUP_ROLES | {"publisher"}))
    if role != "publisher":
        body["role"] = role
    return body


def _query_desktop_scope(link, task, *, authorize, portal_pointer, current, peer, identity, deadline):
    account, accept, *extra = task
    require(len(extra) <= 1)
    invitation = extra[0] if extra else None
    require(uuid(account) == account and callable(accept))
    installation,epoch = identity
    paired_binding = authorize()
    require(type(paired_binding) is Binding and paired_binding.identity()[1:3] == identity
            and portal_pointer() == current)
    challenge = token_hex(16)
    request = {"account":account,"challenge":challenge,"installation":installation,"epoch":epoch}
    if invitation is not None:
        request["invitation"] = vars(invitation)
    _send_scope_frame(link,request,deadline)
    reply = _read_scope_frame(link,deadline)
    require(reply.keys() == {"challenge","scope"} and reply["challenge"] == challenge)
    scope = reply["scope"]
    if scope is not None:
        from .access_policy import GROUP_ROLES
        require(type(scope) is dict and scope.keys()-{"role"} == {"account_id","publisher_id","group_id","revision","enabled"}
                and ("role" not in scope or type(scope["role"]) is str and scope["role"] in GROUP_ROLES)
                and scope["account_id"] == account and uuid(scope["publisher_id"]) == scope["publisher_id"]
                and uuid(scope["group_id"]) == scope["group_id"] and type(scope["revision"]) is int
                and 0 < scope["revision"] < 2**53 and type(scope["enabled"]) is bool)
    if invitation is not None and scope is not None:
        require(scope["enabled"] and (scope["publisher_id"],scope["revision"])
                == (invitation.publisher_id,invitation.revision))
    require(authorize() == paired_binding and portal_pointer() == current)
    # Request a second read on the same connection before releasing even a
    # positive result to the local account task. Do not retry on ambiguity.
    _send_scope_frame(link,{"recheck":challenge},deadline)
    require(_read_scope_frame(link,deadline) == reply)
    require(authorize() == paired_binding and portal_pointer() == current and monotonic() < deadline)
    accept(None if scope is None else VerifiedDesktopScope(**scope,installation_id=installation,
                                                           epoch_id=epoch,desktop_pointer=peer,invitation=invitation,
                                                           binding=paired_binding))


def _answer_desktop_scope(link, *, authorize, journal, store, binding, gate, current, portal, deadline):
    request = _read_scope_frame(link,deadline)
    require(request.keys()-{"invitation"} == {"account","challenge","installation","epoch"}
            and uuid(request["account"]) == request["account"]
            and (request["installation"],request["epoch"]) == (binding.portal_id,binding.epoch_id)
            and type(request["challenge"]) is str and len(request["challenge"]) == 32
            and all(c in "0123456789abcdef" for c in request["challenge"]))

    invitation = None
    if "invitation" in request:
        raw = request["invitation"]
        require(type(raw) is dict and raw.keys() == set(Decision.__dataclass_fields__))
        invitation = Decision(**raw)
        require((invitation.account_id,invitation.installation_id,invitation.epoch_id,invitation.purpose)
                == (request["account"],binding.portal_id,binding.epoch_id,PURPOSE)
                and uuid(invitation.publisher_id) == invitation.publisher_id
                and all(type(value) is int and 0 < value < 2**53 for value in
                        (invitation.revision,invitation.sequence,invitation.issued,invitation.expires))
                and 0 < invitation.expires-invitation.issued <= TTL)

    def answer():
        authorize()
        require(journal.pointer() == current)
        member = journal.read_portal_access(store,account_id=request["account"],gate=gate,
                                             read_portal=lambda:portal,deadline=deadline,invitation=invitation)
        require(journal.pointer() == current)
        authorize()
        return {"challenge":request["challenge"],"scope":_scope_body(member)}

    initial = answer()
    _send_scope_frame(link,initial,deadline)
    require(_read_scope_frame(link,deadline) == {"recheck":request["challenge"]})
    require(answer() == initial)
    _send_scope_frame(link,initial,deadline)

def _enrollment_receipt(decision):
    # The receipt is bound to the exact approval sequence on this TLS session.
    # No account data, invitation code or generic connectivity response.
    return ENROLLMENT_ACK + decision.sequence.to_bytes(8, "big")


def _addresses():
    result = []
    apps = beta_app_ids()
    for app in apps:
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
        with self.server.tls.wrap_socket(self.request,server_side=True) as link, ExitStack() as tasks:
            deadline = monotonic() + 5
            request = _read(link, len(REQUEST), deadline)
            require(request in (REQUEST, VERSION_REQUEST, *_ENROLL, ENROLLMENT_STATUS_REQUEST, ACCOUNT_SCOPE_REQUEST, ORIGIN_POLICY_REQUEST, CATALOG_OWNER_REQUEST, ACCOUNT_ACTIVITY_REQUEST))

            def authorize():
                return self.server.registry.authorize_transport_status(link, local_pin=self.server.local_pin)

            authorize()
            receiver = self.server.enrollment_received
            if request in _ENROLL:
                # Not enabled by default; readiness is not domain authorization.
                require(callable(receiver) or callable(self.server.enrollment_rechecked))
            if request == ENROLLMENT_MAIL_REQUEST:
                require(callable(self.server.enrollment_rechecked) and callable(self.server.enrollment_handoff))
            if request == ENROLLMENT_STATUS_REQUEST:
                # A fixture-only listener is not the installed account receiver.
                require(callable(self.server.enrollment_rechecked)
                        and callable(self.server.account_pointer))
            task = None
            if request == ACCOUNT_SCOPE_REQUEST:
                require(callable(self.server.account_scope_requested) and callable(self.server.account_pointer))
                task = tasks.enter_context(self.server.account_scope_requested())
                require(type(task) is tuple and len(task) in (2,3))
            if request in (ORIGIN_POLICY_REQUEST,CATALOG_OWNER_REQUEST):
                controller = (self.server.origin_policy_control if request==ORIGIN_POLICY_REQUEST
                              else self.server.catalog_owner_control)
                require(callable(controller) and callable(self.server.account_pointer))
            if request in (VERSION_REQUEST, *_ENROLL, ENROLLMENT_STATUS_REQUEST, ACCOUNT_SCOPE_REQUEST,
                           ORIGIN_POLICY_REQUEST, CATALOG_OWNER_REQUEST, ACCOUNT_ACTIVITY_REQUEST):
                from .haos_account_store import HAOSAccountStore
                from .haos_account_version import portal_account_pointer
                registry = self.server.registry
                gate = HAOSVersionGate.load(registry.path.parent.parent, role="portal")
                accounts = HAOSAccountStore(registry)

                def portal_pointer():
                    if request == ACCOUNT_SCOPE_REQUEST and self.server.account_scope_pointer is not None:
                        return self.server.account_scope_pointer()
                    return self.server.account_pointer() if self.server.account_pointer else portal_account_pointer(accounts)

                current, desktop_pointer = _version_check(link, gate=gate, read_local=portal_pointer,
                    role="portal", authorize=authorize, deadline=deadline)
            if request in (ORIGIN_POLICY_REQUEST,CATALOG_OWNER_REQUEST):
                origin_mode = request==ORIGIN_POLICY_REQUEST
                link.sendall(_ORIGIN_READY if origin_mode else _CATALOG_OWNER_READY)
                body = _read_scope_frame(link,deadline,maximum=_SCOPE_LIMIT if origin_mode else 4096)
                checks = 0

                def recheck():
                    nonlocal checks
                    require(checks == 0 and monotonic() < deadline and portal_pointer() == current)
                    authorize()
                    link.sendall(_ORIGIN_CHECK if origin_mode else _CATALOG_OWNER_CHECK)
                    require(_read(link,1,deadline) == b"\x01")
                    authorize()
                    require(monotonic() < deadline and portal_pointer() == current)
                    checks += 1
                    return True

                result = controller(body,recheck) if origin_mode else controller(body,recheck,current,deadline)
                require(checks == 1)
                _send_scope_frame(link,result,deadline)
                return
            if request == ACCOUNT_ACTIVITY_REQUEST:
                from .access_policy import GROUP_ROLES
                require(callable(self.server.account_activity) and callable(self.server.account_pointer))
                scope = _read_scope_frame(link,deadline)
                require(scope.keys()-{"role"} == {"account_id","publisher_id","group_id","revision","enabled"}
                        and all(uuid(scope[key]) == scope[key] for key in ("account_id","publisher_id","group_id"))
                        and type(scope["revision"]) is int and 0 < scope["revision"] < 2**53
                        and scope["enabled"] is True and ("role" not in scope or scope["role"] in GROUP_ROLES))
                stamp = self.server.account_activity(scope,current)
                authorize()
                require(portal_pointer() == current)
                gate.verify_current(lambda:(desktop_pointer,current),deadline=deadline)
                require(portal_pointer() == current and monotonic() < deadline)
                _send_scope_frame(link,{"last_sign_in_at":stamp},deadline)
                link.sendall(SUCCESS)
                return
            if request == ACCOUNT_SCOPE_REQUEST:
                link.sendall(_SCOPE_READY)
                _query_desktop_scope(link,task,authorize=authorize,portal_pointer=portal_pointer,
                    current=current,peer=desktop_pointer,identity=registry.installation_identity(),deadline=deadline)
                link.sendall(SUCCESS)
                return
            if request in _ENROLL:
                link.sendall(ENROLLMENT_READY)
                length = int.from_bytes(_read(link, 2, deadline), "big")
                require(0 < length <= _MAX_HANDOFF_BYTES)
                enrollment = decode_publisher_enrollment(bytes(_read(link, length, deadline)))
                registry = self.server.registry
                decision = enrollment.decision
                require(enrollment.for_mail == (request == ENROLLMENT_MAIL_REQUEST))
                authorize()
                require(enrollment.desktop_id == registry.deployment.installation
                        and registry.installation_identity() == (decision.installation_id, decision.epoch_id)
                        and enrollment.transport_current(time())
                        and portal_pointer() == current)
                guarded = self.server.enrollment_rechecked
                if guarded is not None:
                    checks = 0

                    def recheck():
                        nonlocal checks
                        require(checks < _MAX_RECHECKS and monotonic() < deadline
                                and enrollment.transport_current(time()))
                        authorize()
                        link.sendall(ENROLLMENT_CHECK + decision.sequence.to_bytes(8, "big"))
                        require(_read(link, 1, deadline) == b"\x01")
                        authorize()
                        require(enrollment.transport_current(time()) and monotonic() < deadline)
                        checks += 1
                        return True

                    require(guarded(enrollment, desktop_pointer, recheck, deadline) is True and checks > 0)
                else:
                    require(receiver(enrollment) is True)
                authorize()
                require(enrollment.transport_current(time()) and monotonic() < deadline)
                link.sendall(_enrollment_receipt(decision))
                if request == ENROLLMENT_MAIL_REQUEST:
                    handoff = self.server.enrollment_handoff(decision.account_id)
                    authorize()
                    require(enrollment.transport_current(time()) and monotonic() < deadline)
                    _send_scope_frame(link, handoff, deadline)
            else:
                link.sendall(SUCCESS)


@contextmanager
def portal_transport_service(*, enrollment_received=None, enrollment_rechecked=None, account_pointer=None,
                             account_scope_requested=None, account_scope_pointer=None,
                             enrollment_handoff=None, origin_policy_control=None, account_activity=None,catalog_owner_control=None):
    """Optional private receiver must still use its own guarded transaction."""
    require(account_pointer is None or callable(account_pointer))
    require(enrollment_received is None or callable(enrollment_received))
    require(account_scope_requested is None or (callable(account_scope_requested) and callable(account_pointer)))
    require(account_scope_pointer is None or (callable(account_scope_pointer) and callable(account_scope_requested)))
    require(account_activity is None or (callable(account_activity) and callable(account_pointer)
                                         and callable(account_scope_requested)))
    require(enrollment_rechecked is None or callable(enrollment_rechecked) and enrollment_received is None)
    require(enrollment_handoff is None or (callable(enrollment_handoff) and callable(enrollment_rechecked)))
    require(origin_policy_control is None or
            (callable(origin_policy_control) and callable(account_pointer) and not isolated_owned_login_image()))
    require(catalog_owner_control is None or
            (callable(catalog_owner_control) and callable(account_pointer) and not isolated_owned_login_image()))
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
        server.enrollment_handoff = enrollment_handoff
        server.account_pointer = account_pointer
        server.origin_policy_control = origin_policy_control
        server.catalog_owner_control = catalog_owner_control
        server.account_activity = account_activity
        server.account_scope_requested = account_scope_requested
        server.account_scope_pointer = account_scope_pointer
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


def _relay(listener, desktop, portal, deadline, *, port=None, byte_budget=128 * 1024):
    require(type(byte_budget) is int and 0 < byte_budget <= 40 * 1024 * 1024)
    port = PORT if port is None else port
    listener.settimeout(3)
    accepted, _ = listener.accept()
    with accepted, socket.create_connection((portal, port), timeout=3,
                                             source_address=(desktop, 0)) as remote:
        peers = {accepted: remote, remote: accepted}
        budget = byte_budget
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


def read_verified_enrollment_pointer():
    """Confirm the guarded account receiver, without sending or reserving anything."""
    return _desktop_exchange(verify_version=True, read_pointer=True, check_enrollment=True)


def transfer_publisher_enrollment(export, *, revalidate=None, mail_handoff=False):
    """Pass the pinned peer identity to a trusted local Desktop journal exporter.

    The exporter also receives the current independently verified Portal
    pointer from this socket. A matching receipt confirms delivery only,
    not account activation.
    If anything fails after the payload starts, delivery is uncertain;
    callers must not automatically send it again or claim success.
    """
    require(callable(export) and (revalidate is None or callable(revalidate)))
    return _desktop_exchange(export=export, revalidate=revalidate, mail_handoff=mail_handoff)


def answer_portal_access_once(store):
    """Offer one authenticated, read-only membership check to the paired Portal."""
    require(store is not None)
    return _desktop_exchange(verify_version=True,access_store=store)



def read_verified_owned_desktop_scope(store, account_id):
    """Read the real checked membership from the installed fictional admin workspace."""
    require(isolated_owned_login_image() and store is not None and uuid(account_id) == account_id)
    return _desktop_exchange(verify_version=True,owned_membership=(store,account_id))

def configure_paired_origin(body, *, revalidate):
    from .haos_origin_policy import checked_intent

    require(type(body) is dict and callable(revalidate))
    if body != {"action":"status"}:
        require(body.keys() == {"action","intent"} and body["action"] == "configure")
        checked_intent(body["intent"])
    return _desktop_exchange(verify_version=True, origin_policy=(body,revalidate))


def confirm_paired_catalog_owner(proposal, *, revalidate):
    require(type(proposal) is dict and callable(revalidate))
    return _desktop_exchange(verify_version=True,catalog_owner=(dict(proposal=proposal),revalidate))


def read_portal_last_sign_in(member, revalidate):
    """On-demand private administrative metadata; never polled."""
    require(member.enabled is True and callable(revalidate))
    return _desktop_exchange(verify_version=True, activity_request=(member,revalidate))


def _desktop_exchange(*, verify_version=False, read_pointer=False, export=None, revalidate=None,
                      check_enrollment=False, access_store=None, owned_membership=None, mail_handoff=False,
                      origin_policy=None, activity_request=None,catalog_owner=None):
    from .haos_pair_cli import desktop_module
    enrollment_started = False
    try:
        require(type(verify_version) is bool and type(read_pointer) is bool
                and (not read_pointer or verify_version and export is None)
                and type(check_enrollment) is bool and (not check_enrollment or read_pointer)
                and (access_store is None or verify_version and not read_pointer and export is None)
                and (owned_membership is None or verify_version and not (read_pointer or check_enrollment)
                     and access_store is None and export is None and isolated_owned_login_image()
                     and type(owned_membership) is tuple and len(owned_membership) == 2)
                and type(mail_handoff) is bool and (not mail_handoff or export is not None)
                and (origin_policy is None or verify_version and not (read_pointer or check_enrollment or
                     mail_handoff) and access_store is None and owned_membership is None and export is None
                     and not isolated_owned_login_image())
                and (activity_request is None or verify_version and not (read_pointer or check_enrollment)
                     and access_store is None and owned_membership is None and export is None)
                and (catalog_owner is None or verify_version and not (read_pointer or check_enrollment or mail_handoff)
                     and access_store is None and owned_membership is None and export is None
                     and origin_policy is None and activity_request is None and not isolated_owned_login_image())
                and (origin_policy is None or activity_request is None)
                and len(CATALOG_OWNER_REQUEST)==len(ORIGIN_POLICY_REQUEST) == len(VERSION_REQUEST) == len(ENROLLMENT_MAIL_REQUEST) == len(ENROLLMENT_REQUEST) == len(ENROLLMENT_STATUS_REQUEST)
                == len(ACCOUNT_SCOPE_REQUEST) == len(ACCOUNT_ACTIVITY_REQUEST) == len(REQUEST))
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
                    if mail_handoff:
                        kind = ENROLLMENT_MAIL_REQUEST
                    if check_enrollment:
                        kind = ENROLLMENT_STATUS_REQUEST
                    if access_store is not None:
                        kind = ACCOUNT_SCOPE_REQUEST
                    if origin_policy is not None:
                        kind = ORIGIN_POLICY_REQUEST
                    if catalog_owner is not None:
                        kind = CATALOG_OWNER_REQUEST
                    if activity_request is not None:
                        kind = ACCOUNT_ACTIVITY_REQUEST
                    link.sendall(kind)
                    if kind in (VERSION_REQUEST,*_ENROLL,ENROLLMENT_STATUS_REQUEST,ACCOUNT_SCOPE_REQUEST,
                                ORIGIN_POLICY_REQUEST, CATALOG_OWNER_REQUEST, ACCOUNT_ACTIVITY_REQUEST):
                        current, peer_pointer = _version_check(link, gate=gate, read_local=journal.pointer, role="desktop",
                            authorize=lambda: registry.authorize_transport(link, credential), deadline=deadline)
                    if kind in (ORIGIN_POLICY_REQUEST,CATALOG_OWNER_REQUEST):
                        origin_mode = kind==ORIGIN_POLICY_REQUEST
                        ready,challenge = (_ORIGIN_READY,_ORIGIN_CHECK) if origin_mode else (
                                                    _CATALOG_OWNER_READY,_CATALOG_OWNER_CHECK)
                        require(_read(link,len(ready),deadline)==ready)
                        body,check = origin_policy if origin_mode else catalog_owner
                        _send_scope_frame(link,body,deadline,maximum=_SCOPE_LIMIT if origin_mode else 4096)
                        require(_read(link,len(challenge),deadline)==challenge)
                        registry.authorize_transport(link,credential)
                        require(journal.pointer() == current and check() is True and monotonic() < deadline)
                        link.sendall(b"\x01")
                        result = _read_scope_frame(link,deadline)
                        registry.authorize_transport(link,credential)
                        if not origin_mode:
                            from hashlib import sha256

                            require(result.keys()=={"status","proposal_sha256"} and result["status"]=="recorded"
                                    and result["proposal_sha256"]==sha256(_pack_catalog_owner_proposal(body)).hexdigest())
                            return result
                        from .haos_origin_policy import MODES, _MAX_GENERATION
                        require(result.keys() == {"mode","generation","eligible","active"}
                                and type(result["mode"]) is str and result["mode"] in MODES
                                and type(result["active"]) is str and result["active"] in (*MODES,"unavailable")
                                and type(result["generation"]) is int and 0 <= result["generation"] <= _MAX_GENERATION
                                and type(result["eligible"]) is list and all(type(mode) is str and mode in MODES
                                                                            for mode in result["eligible"])
                                and "off" in result["eligible"])
                        return result
                    if kind == ACCOUNT_SCOPE_REQUEST:
                        require(_read(link,len(_SCOPE_READY),deadline) == _SCOPE_READY)
                        _answer_desktop_scope(link,authorize=lambda:registry.authorize_transport(link,credential),
                            journal=journal,store=access_store,binding=binding,gate=gate,current=current,
                            portal=peer_pointer,deadline=deadline)
                    if kind == ACCOUNT_ACTIVITY_REQUEST:
                        member, recheck_activity = activity_request
                        require(recheck_activity(peer_pointer,deadline) == member and journal.pointer() == current)
                        registry.authorize_transport(link,credential)
                        _send_scope_frame(link,_scope_body(member),deadline)
                        metadata = _read_scope_frame(link,deadline)
                        require(metadata.keys() == {"last_sign_in_at"})
                        stamp = metadata["last_sign_in_at"]
                        require(stamp is None or (type(stamp) is int and 0 < stamp <= min(time(),253402300799)))
                        require(recheck_activity(peer_pointer,deadline) == member and journal.pointer() == current)
                    expected_response = SUCCESS
                    if kind in _ENROLL:
                        require(_read(link, len(ENROLLMENT_READY), deadline) == ENROLLMENT_READY)
                        registry.authorize_transport(link, credential)
                        require(journal.pointer() == current)
                        message = export((binding.portal_id, binding.epoch_id), peer_pointer, deadline)
                        enrollment = decode_publisher_enrollment(message)
                        d = enrollment.decision
                        require(enrollment.for_mail == mail_handoff)
                        require(enrollment.desktop_id == binding.desktop_id
                                and (d.installation_id, d.epoch_id) == (binding.portal_id, binding.epoch_id)
                                and enrollment.transport_current(time()) and monotonic() < deadline
                                and journal.pointer() == current)
                        registry.authorize_transport(link, credential)
                        expected_response = _enrollment_receipt(d)
                        enrollment_started = True
                        link.sendall(len(message).to_bytes(2, "big") + message)
                    response = _read(link, len(expected_response), deadline)
                    if kind in _ENROLL:
                        check_frame = ENROLLMENT_CHECK + d.sequence.to_bytes(8, "big")
                        for _ in range(_MAX_RECHECKS):
                            if response != check_frame:
                                break
                            registry.authorize_transport(link, credential)
                            require(revalidate is not None and enrollment.transport_current(time())
                                    and revalidate(current, deadline) is True)
                            registry.authorize_transport(link, credential)
                            require(monotonic() < deadline)
                            link.sendall(b"\x01")
                            response = _read(link, len(expected_response), deadline)
                    require(response == expected_response)
                    registry.authorize_transport(link, credential)
                    if mail_handoff:
                        from .haos_invite_mail import HEX, invitation_link

                        handoff = _read_scope_frame(link, deadline)
                        require(handoff.keys() == {"link","code","expires_at"}
                                and type(handoff["code"]) is str and HEX.fullmatch(handoff["code"]) is not None
                                and type(handoff["expires_at"]) is int and time() < handoff["expires_at"] <= d.expires)
                        invitation_link(handoff["link"], d.account_id)
                        registry.authorize_transport(link, credential)
                    if owned_membership is not None:
                        owner, account_id = owned_membership
                        result = journal.read_portal_access(owner,account_id=account_id,gate=gate,
                            read_portal=lambda:peer_pointer,deadline=deadline)
                        require(result is not None and result.enabled is True and result.account_id == account_id
                                and journal.pointer() == current and monotonic() < deadline)
                        registry.authorize_transport(link, credential)
                        checked = Binding(binding.desktop_id,binding.portal_id,binding.epoch_id,
                                          binding.desktop_pin,binding.portal_pin,binding.contract_version).checked()
                        membership = VerifiedDesktopScope(**_scope_body(result),installation_id=binding.portal_id,
                            epoch_id=binding.epoch_id,desktop_pointer=current,binding=checked)
                relay.result()
        if activity_request is not None:
            return stamp
        if owned_membership is not None:
            return membership
        if read_pointer:
            return peer_pointer
        if mail_handoff:
            return d.account_id, handoff
        return "verified" if export is None else EnrollmentDelivery.RECEIVED
    except (OSError, ValueError):
        if read_pointer or owned_membership is not None or activity_request is not None:
            return None
        if export is None:
            return "unverified"
        return EnrollmentDelivery.RECEIPT_UNKNOWN if enrollment_started else EnrollmentDelivery.NOT_SENT


def _pack_catalog_owner_proposal(body):
    from .card_assignments import _pack

    require(type(body) is dict and set(body)=={"proposal"} and type(body["proposal"]) is dict)
    return _pack(body["proposal"])
