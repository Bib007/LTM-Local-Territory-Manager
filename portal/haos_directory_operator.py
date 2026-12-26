"""One-time directory setup over the already authenticated local HAOS V2 peer."""
from concurrent.futures import ThreadPoolExecutor
import errno
import json
import os
import socket
import sqlite3
import sys
from time import monotonic

from .access_policy import require
from .beta_data_version import BetaDataVersion, _pointer
from .card_assignments import _pack
from .haos_card_delivery_transport import _frame
from .haos_card_provision import configured_card_binding
from .haos_card_startup import (_CARD_PORT, _DIRECTORY_POINTERS, _current_portal_binding,
                                _open_portal_card_registry, _same_pair)
from .haos_deployment import _unique
from .haos_pair_cli import desktop_module
from .haos_pair_setup import DESKTOP, PORTAL
from .haos_peer_transport import _addresses, _paths, _relay
from .peer_pairing import Binding


def _desktop_pair():
    module = desktop_module("haos_peer_registry")
    peers = module.HAOSDesktopCardPeerRegistry()
    credential = peers.transport_credential()
    initial = peers.binding(credential)
    binding = Binding(*(getattr(initial,k) for k in Binding.__dataclass_fields__)).checked()
    expected, account_credential = configured_card_binding("desktop")
    require(binding == expected and credential != account_credential)
    return peers, credential, initial, binding


def prepare_directory_slot(role, *, approve_fictional):
    """One explicit unused local slot per app; no reset and no witness write."""
    require(role in ("desktop","portal") and approve_fictional is True)
    root = DESKTOP if role == "desktop" else PORTAL
    require(BetaDataVersion.from_haos_file(root,role=role,channel="directory") is not None)
    if role == "desktop":
        from .haos_directory_receipts import prepare_desktop_directory_receipts

        _,_,_,binding = _desktop_pair()
        prepare_desktop_directory_receipts(directory=root/"directory-journal",binding=binding,
                                            approve_fictional=True)
    else:
        from .haos_directory_portal import prepare_portal_directory
        from .haos_peer_registry import HAOSPortalPeerRegistry

        account, account_credential = _current_portal_binding(HAOSPortalPeerRegistry.from_owned_admin_key())
        binding, credential = _current_portal_binding(_open_portal_card_registry(root))
        _same_pair(account,binding)
        require(credential != account_credential)
        prepare_portal_directory(root/"directory-journal",binding,approve_fictional=True)


def collect_directory_baselines():
    """Return two revision-one digests only; do not provision the remote marker."""
    from .haos_directory_receipts import initial_desktop_directory_pointer

    phase="settings"
    try:
        require(BetaDataVersion.from_haos_file(DESKTOP,role="desktop",channel="directory") is not None)
        phase="paired-binding"
        peers, credential, initial, binding = _desktop_pair()
        desktop, portal = _addresses()
        deadline = monotonic()+7
        phase="listener-bind"
        with socket.socket() as listener:
            listener.setsockopt(socket.SOL_SOCKET,socket.SO_REUSEADDR,1)
            listener.bind(("127.0.0.1",initial.port))
            listener.listen(1)
            with ThreadPoolExecutor(max_workers=1) as pool:
                relay = pool.submit(_relay,listener,desktop,portal,deadline,port=_CARD_PORT)
                phase="tls"
                with peers.open_transport(credential,**_paths(DESKTOP/"desktop-peer")) as link:
                    def check():
                        require(monotonic() < deadline and peers.authorize_transport(link,credential) == initial)

                    check()
                    phase="local-revision"
                    own = initial_desktop_directory_pointer(DESKTOP/"directory-journal",binding).request_value()
                    require(len(_DIRECTORY_POINTERS) == len(b"LTM-CARD-BASELINE-1"))
                    link.settimeout(deadline-monotonic())
                    link.sendall(_DIRECTORY_POINTERS)
                    phase="remote-frame"
                    raw = _frame(link,b"P",256,deadline)
                    phase="receipt-check"
                    remote = json.loads(raw,object_pairs_hook=_unique)
                    require(_pack(remote) == raw and _pointer(remote) and remote["revision"] == 1
                            and initial_desktop_directory_pointer(DESKTOP/"directory-journal",binding).request_value() == own)
                    check()
                phase="relay-finish"
                relay.result(timeout=max(.1,deadline-monotonic()))
        return {"desktop":own,"portal":remote}
    except (OSError,ValueError,sqlite3.Error) as failure:
        if os.environ.get("LTM_CI_F71_DIRECTORY_DIAG")=="1":
            kind="address-in-use" if getattr(failure,"errno",None)==errno.EADDRINUSE else (
                "eof-or-denied" if isinstance(failure,PermissionError) else
                "timeout" if isinstance(failure,TimeoutError) else
                "sqlite" if isinstance(failure,sqlite3.Error) else "invalid-or-io")
            print("LTM-F71-DIRECTORY-BASELINE desktop "+phase+" "+kind,file=sys.stderr,flush=True)
        raise
