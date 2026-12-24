"""Private HAOS card baseline setup and checks after normal account pairing."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing, contextmanager
import os
import socket
import socketserver
import sqlite3
from threading import Thread
from time import monotonic

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

from .access_policy import emergency_stopped, require
from .beta_data_version import BetaDataVersion
from .contract_version import V2
from .haos_card_activation import (initialize_portal_card_baseline, read_desktop_card_baseline,
                                   read_portal_card_baseline)
from .haos_deployment import isolated_owned_login_image
from .haos_pair_cli import desktop_module
from .haos_peer_transport import _addresses, _paths, _read, _relay
from .peer_pairing import Binding, PairingRegistry
from .peer_tls import BoundPortalTLS, private_key_path
from .storage import DB_NAME, _private, _safe_ancestors, _slot_lock

_CARD_PORT = 9247
_REQUEST, _VERIFIED = b"LTM-CARD-BASELINE-1", b"LTM-CARD-COMPARED-1"
_ACCOUNT = b"LTM-CARD-ACCOUNT--1"
_REVIEWED_CARD = b"LTM-CARD-REVIEWED-1"
_REVIEWED_RETURN = b"LTM-CARD-RETURN---1"
_BROWSER_READ = b"LTM-CARD-BROWSER--1"
_ADMITTED = "verified_baseline"


def _card_marker_configured(root, role):
    return not isolated_owned_login_image() and (
        BetaDataVersion.from_haos_file(root,role=role,channel="cards") is not None)


def _current_portal_binding(registry):
    _safe_ancestors(registry.path.parent)
    _private(registry.path.parent,directory=True)
    with _slot_lock(registry.path.parent):
        registry._check_registry_file()
        with closing(sqlite3.connect(registry.path.as_uri()+"?mode=ro",uri=True,isolation_level=None)) as db:
            db.execute("BEGIN")
            try:
                registry._check_registry_identity(db)
                registry._require_root(db)
                require(not emergency_stopped(db))
                identity = registry._peer(db)
                now = registry._now()
                require(identity is not None and now >= registry._time(db))
                candidates = [row for row in registry._active(db,now) if row[3] is None]
                require(len(candidates) == 1)
                credential, desktop_pin, portal_pin, _ = candidates[0]
                return Binding(*identity[:3],desktop_pin,portal_pin,identity[3]).checked(), credential
            finally:
                db.rollback()


def _same_pair(account, cards):
    require(account.contract_version == "1.0.0" and cards.contract_version == V2
            and account.identity()[:3] == cards.identity()[:3]
            and (account.desktop_pin,account.portal_pin) == (cards.desktop_pin,cards.portal_pin))


def _open_portal_card_registry(root):
    path = root / "portal-card-admin.pub"
    _private(path)
    with path.open("rb") as source:
        public = serialization.load_pem_public_key(source.read(2049))
    require(isinstance(public,Ed25519PublicKey))
    return PairingRegistry(root/"card-journal"/DB_NAME,admin_public_key=public)


class _CardServer(socketserver.TCPServer):
    allow_reuse_address = True

    def verify_request(self, request, client_address):
        return client_address[0] == self.desktop_ip

    def handle_error(self, request, client_address):
        pass


class _CardCheck(socketserver.BaseRequestHandler):
    def handle(self):
        from scripts.ltm2_fictional_pair_marker import negotiate_congregation_card_marker

        server = self.server
        binding, credential = server.pair()
        self.request.settimeout(2)
        with server.tls.wrap(self.request,binding=binding,credential_id=credential) as link:
            deadline = monotonic()+6
            request = _read(link,len(_REQUEST),deadline)

            def authorize():
                require(monotonic() < deadline and server.pair() == (binding,credential))
                server.tls.local_pin(link,binding=binding,credential_id=credential)
                return binding

            inputs = dict(tls=server.tls,registry=server.registry,binding=binding,credential_id=credential)
            if request == _BROWSER_READ:
                from .card_delivery import MAX_SYNC
                from .haos_card_delivery_transport import _frame
                from .haos_card_journal import _negotiate_portal_card_journal
                from .haos_reviewed_browser_lease import HAOSReviewedBrowserLease
                from .haos_reviewed_browser_read import open_reviewed_browser_read

                lease = getattr(getattr(server.runtime,"_login",None),"_reviewed_card_lease",None)
                if type(lease) is not HAOSReviewedBrowserLease:
                    link.sendall(b"0")
                    return
                with lease.claim(deadline) as approved:
                    if approved is None:
                        link.sendall(b"0")
                        return
                    scope,serve,deadline = approved
                    authorize()
                    key_file = server.registry.path.parent.parent / "card-startup-receipt.key"
                    with open(private_key_path(key_file),"rb") as file:
                        key = file.read(33)
                    require(len(key) == 32)
                    link.sendall(b"1")
                    _negotiate_portal_card_journal(link,deadline=deadline,**inputs)
                    offer = _frame(link,b"T",MAX_SYNC,deadline)
                    snapshot = _frame(link,b"O",MAX_SYNC,deadline)
                    reader = open_reviewed_browser_read(snapshot,offer,connection=link,witness_key=key,
                        read_live_scope=scope,deadline=deadline,**inputs)
                    serve(reader)
                    authorize()
                    # This only signals a terminal return may be fetched.
                    # Desktop must still import the separately witnessed proof.
                    link.sendall(b"2" if reader._return_ready else b"1")
                return
            if request in (_ACCOUNT,_REVIEWED_CARD,_REVIEWED_RETURN):
                from .haos_card_delivery_transport import (receive_first_account_frames, receive_reviewed_card_frames,
                                                            receive_reviewed_return_frames)
                from .haos_card_journal import _negotiate_portal_card_journal

                require(server.runtime is not None)
                authorize()
                secret = server.registry.path.parent.parent / "card-startup-receipt.key"
                with open(private_key_path(secret),"rb") as file:
                    key = file.read(33)
                require(len(key) == 32)
                # Compare the version before the Desktop transmits any
                # account material. This also rejects restored journals.
                _negotiate_portal_card_journal(link,deadline=deadline,**inputs)
                receive = {_ACCOUNT:receive_first_account_frames,_REVIEWED_CARD:receive_reviewed_card_frames,
                           _REVIEWED_RETURN:receive_reviewed_return_frames}[request]
                receive(link,runtime=server.runtime,witness_key=key,deadline=deadline,**inputs)
                authorize()
                return
            require(request == _REQUEST)
            if not os.path.lexists(server.registry.path.with_name(".d21-guard.json")):
                # The operator installs this technical key locally alongside
                # the card configuration. It is not a browser access key.
                # Seal only an unused V2 journal on the already signed pair;
                # missing/restored history is never rebuilt by startup.
                authorize()
                secret = server.registry.path.parent.parent / "card-startup-receipt.key"
                with open(private_key_path(secret),"rb") as file:
                    initialize_portal_card_baseline(link,receipt_key=file.read(33),**inputs)
                authorize()
            negotiate_congregation_card_marker("portal",link,authorize=authorize,deadline=deadline,
                local_pointer=lambda:read_portal_card_baseline(link,**inputs))
            authorize()
            link.sendall(_VERIFIED)


@contextmanager
def serve_portal_card_startup(*, runtime=None):
    """Expose baseline checks and the bounded private first-account exchange."""
    from .haos_pair_setup import PORTAL
    from .haos_peer_registry import HAOSPortalPeerRegistry

    if not _card_marker_configured(PORTAL,"portal"):
        yield "not_configured"
        return
    registry = _open_portal_card_registry(PORTAL)
    account = HAOSPortalPeerRegistry.from_owned_admin_key()
    require(account.admin.public_bytes_raw() != registry.admin.public_bytes_raw())

    def pair():
        current, account_credential = _current_portal_binding(account)
        binding, credential = _current_portal_binding(registry)
        _same_pair(current,binding)
        require(credential != account_credential)
        return binding, credential

    pair()
    desktop, portal = _addresses()
    with _CardServer((portal,_CARD_PORT),_CardCheck) as server:
        server.desktop_ip, server.registry, server.pair = desktop, registry, pair
        server.runtime = runtime
        server.tls = BoundPortalTLS(**_paths(PORTAL/"portal-peer"))
        thread = Thread(target=server.serve_forever,kwargs={"poll_interval":0.1},
                        name="ltm-haos-card-startup",daemon=True)
        thread.start()
        try:
            yield "listening"
        finally:
            server.shutdown()
            thread.join(timeout=3)


def probe_desktop_card_startup():
    """Only report verified when both signed baselines and the witness agree."""
    from .haos_pair_setup import DESKTOP
    from scripts.ltm2_fictional_pair_marker import negotiate_congregation_card_marker

    if not _card_marker_configured(DESKTOP,"desktop"):
        return "not_configured"
    module = desktop_module("haos_peer_registry")
    peers, account = module.HAOSDesktopCardPeerRegistry(), module.HAOSDesktopPeerRegistry()
    credential = peers.transport_credential()
    initial = peers.binding(credential)
    binding = Binding(*(getattr(initial,k) for k in Binding.__dataclass_fields__)).checked()
    require(credential != account.transport_credential())
    _same_pair(account.binding(account.transport_credential()),binding)
    desktop, portal = _addresses()
    deadline = monotonic()+7
    with socket.socket() as listener:
        listener.setsockopt(socket.SOL_SOCKET,socket.SO_REUSEADDR,1)
        listener.bind(("127.0.0.1",initial.port))
        listener.listen(1)
        with ThreadPoolExecutor(max_workers=1) as pool:
            relay = pool.submit(_relay,listener,desktop,portal,deadline,port=_CARD_PORT)
            with peers.open_transport(credential,**_paths(DESKTOP/"desktop-peer")) as link:
                def authorize():
                    require(monotonic() < deadline and peers.authorize_transport(link,credential) == initial)
                    return binding

                authorize()
                link.settimeout(2)
                link.sendall(_REQUEST)
                negotiate_congregation_card_marker("desktop",link,authorize=authorize,deadline=deadline,
                    local_pointer=lambda:read_desktop_card_baseline(link,peers=peers,binding=binding,
                                                                    credential_id=credential))
                require(_read(link,len(_VERIFIED),deadline) == _VERIFIED)
                authorize()
            relay.result(timeout=max(.1,deadline-monotonic()))
    return _ADMITTED
