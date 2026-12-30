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

def _report_reviewed_card_failure(error):
    """Emit only known source labels, never peer requests or credentials."""
    from pathlib import Path
    from traceback import extract_tb

    known={"haos_card_startup.py","haos_card_delivery_transport.py","haos_card_journal.py",
           "haos_peer_transport.py","haos_account_runtime.py","haos_targeted_intake.py",
           "ltm2_fictional_pair_marker.py","storage.py","assignment_inbox.py",
           "account_administration.py"}
    sites=[f"{Path(entry.filename).name}:{entry.lineno}"
           for entry in extract_tb(error.__traceback__) if Path(entry.filename).name in known]
    if sites:
        print(f"LTM-PORTAL-GROUP-CARD-CHECKPOINT {' '.join(sites[-3:])}",flush=True)


_CARD_PORT = 9247
_REQUEST, _VERIFIED = b"LTM-CARD-BASELINE-1", b"LTM-CARD-COMPARED-1"
_ACCOUNT = b"LTM-CARD-ACCOUNT--1"
_RENEW_OPENING_REVIEW = b"LTM-CARD-NEWCHECK-1"
_RENEW_OPENING_COMMIT = b"LTM-CARD-NEWAPPLY-1"
_RENEW_OPENING_CARD = b"LTM-CARD-NEWISSUE-1"
_RENEW_COMMON_CARD = b"LTM-CARD-NEWCOMN--1"
_RENEW_RETURN_POLL = b"LTM-CARD-NEWRET---1"
_RENEW_RETURN_ACK = b"LTM-CARD-NEWACK---1"
_RENEW_RETURN_SURRENDER = b"LTM-CARD-NEWSURR--1"
_RENEW_RETURN_RELEASE = b"LTM-CARD-NEWFREE--1"
_RENEW_RETURN_OPS = (_RENEW_RETURN_POLL,_RENEW_RETURN_ACK,_RENEW_RETURN_SURRENDER,_RENEW_RETURN_RELEASE)
assert len(set(_RENEW_RETURN_OPS))==4 and all(len(op)==len(_REQUEST) for op in _RENEW_RETURN_OPS)

_TRANSFER_FINAL_STAGE = b"LTM-CARD-MOVEFIN--1"
_TRANSFER_ACTIVE_STAGE = b"LTM-CARD-MOVEACT--1"
_TRANSFER_DISABLED_STAGE = b"LTM-CARD-MOVEDIS--1"
_TRANSFER_SIDE_STAGE = b"LTM-CARD-MOVESID--1"
_TRANSFER_JOINED_DRAIN = b"LTM-CARD-MOVEDRN--1"
_TRANSFER_CARD_FENCE = b"LTM-CARD-MOVEBLK--1"
_REVIEWED_CARD = b"LTM-CARD-REVIEWED-1"
_REVIEWED_GROUP = b"LTM-CARD-GROUP----1"
_GROUP_CAPABILITY = b"LTM-CARD-GCHECK---1"
_SHARED_MEMBER = b"LTM-CARD-MEMBER---1"
_COMMON_MEMBER = b"LTM-CARD-CMEMBER--1"
_COMMON_CLAIM = b"LTM-CARD-CCLAIM---1"
_SHARED_RETURN = b"LTM-CARD-GRETURN--1"
_REVIEWED_RETURN = b"LTM-CARD-RETURN---1"
_REVIEWED_ACTIVE_CLAIM = b"LTM-CARD-OLDCLAIM-1"
_REVIEWED_CLAIM_ACK = b"LTM-CARD-CLAIMACK-1"
_REVIEWED_CLOSING_ACK = b"LTM-CARD-CLOSEACK-1"
_REVIEWED_SURRENDER = b"LTM-CARD-SURREND--1"
_REVIEWED_RELEASE = b"LTM-CARD-RELSE----1"
_BROWSER_READ = b"LTM-CARD-BROWSER--1"
_EMPTY_BROWSER_OFFER = b'{"empty_baseline":true}'
_FIRST_ACCOUNT_EMPTY_OFFER = b'{"empty_first_account":true}'
_BASELINE_POINTERS = b"LTM-CARD-POINTERS-1"
_CURRENT_POINTERS = b"LTM-CARD-CURRENT--1"
_DIRECTORY_POINTERS = b"LTM-D66--POINTERS-1"
_DIRECTORY_DELIVER = b"LTM-D66--DELIVER--1"
_DIRECTORY_PUBLISH = b"LTM-D66--PUBLISH--1"
_DIRECTORY_PROPOSAL = b"LTM-D66--PROPOSAL-1"
_DIRECTORY_IB = b"LTM-D66--IB-CASE--1"
_TRANSFER_REQUESTS=(_TRANSFER_FINAL_STAGE,_TRANSFER_ACTIVE_STAGE,_TRANSFER_DISABLED_STAGE,
    _TRANSFER_SIDE_STAGE,_TRANSFER_JOINED_DRAIN,_TRANSFER_CARD_FENCE)
assert len(set(_TRANSFER_REQUESTS))==len(_TRANSFER_REQUESTS) and all(len(op)==len(_REQUEST) for op in _TRANSFER_REQUESTS)
_ADMITTED = "verified_baseline"


@contextmanager
def _browser_card_checkpoint(phase):
    require(phase in ("peer-and-key", "version-comparison", "offer-read",
                      "empty-scope-validation", "catalog-reader-validation",
                      "card-snapshot-read", "reader-validation", "reader-publication"))
    try:
        yield
    except (OSError, ValueError, TypeError, RuntimeError, sqlite3.Error):
        print(f"LTM-CARD-BROWSER-READ {phase}", flush=True)
        raise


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


def _dispatch_catalog_reader_probe(request, link, *, server, inputs, authorize, deadline):
    from .haos_offer_startup_trial import _CATALOG_READER_PROBE, FictionalCatalogStartupTrial
    from .haos_pair_setup import PORTAL

    if request != _CATALOG_READER_PROBE:
        return False
    trial = getattr(server,"_fictional_catalog_startup_trial",None)
    require(type(trial) is FictionalCatalogStartupTrial)
    trial.serve(link,root=PORTAL,runtime=server.runtime,authorize=authorize,deadline=deadline,**inputs)
    return True


def _dispatch_child_browser_read(link, *, server, inputs, authorize, deadline):
    trial = getattr(server,"_fictional_child_browser_trial",None)
    if trial is None:
        return False
    from .haos_offer_child_browser import FictionalChildBrowserTrial
    from .haos_pair_setup import PORTAL

    require(type(trial) is FictionalChildBrowserTrial)
    trial.serve(link,root=PORTAL,runtime=server.runtime,authorize=authorize,deadline=deadline,**inputs)
    return True


def _dispatch_catalog_publication(request,link,*,server,inputs,authorize,deadline):
    from .haos_offer_publish_trial import (
        CATALOG_GROUP_PROBE,CATALOG_GROUP_PUBLISH,FictionalCatalogPublishTrial,serve_catalog_publication_probe)

    if request not in (CATALOG_GROUP_PROBE,CATALOG_GROUP_PUBLISH):
        return False
    trial = getattr(server,"_fictional_catalog_publish_trial",None)
    try:
        require(type(trial) is FictionalCatalogPublishTrial)
        if request==CATALOG_GROUP_PROBE:
            serve_catalog_publication_probe(link,trial,authorize=authorize,deadline=deadline,**inputs)
        else:
            trial.serve(link,authorize=authorize,deadline=deadline,**inputs)
    except (OSError,ValueError,TypeError,RuntimeError) as exc:
        # Only code coordinates, never the request, reply or exception text.
        from pathlib import Path
        from traceback import extract_tb

        sites = [f"{Path(entry.filename).name}:{entry.lineno}"
                 for entry in extract_tb(exc.__traceback__)
                 if Path(entry.filename).name.startswith(("haos_","ltm2_","beta_data_version"))]
        print(f"LTM-NORMAL-CARD-CHECKPOINT portal catalog-publication {' '.join(sites[-4:])}",flush=True)
        raise
    return True


def _serve_ack_catalog_reader(link,*,scope,serve,marker,witness_key,authorize,deadline,registry,binding,credential_id,tls,writable=False):
    from .card_delivery import MAX_SYNC
    from .haos_card_delivery_transport import _frame
    from .haos_card_provision import read_card_slot
    from .haos_offer_ack_browser import _ReviewedAckCatalogRead
    from .haos_pair_setup import PORTAL
    from .haos_shared_card_intake import SharedCardIntake
    from scripts.ltm2_fictional_next_group import open_fictional_acknowledged_group

    slot = read_card_slot(PORTAL/"card-journal",role="portal",binding=binding)
    first = _frame(link,b"T",MAX_SYNC,deadline)
    second = _frame(link,b"T",MAX_SYNC,deadline)
    snapshot = _frame(link,b"O",MAX_SYNC,deadline)
    inbox = SharedCardIntake(registry=registry,binding=binding,credential_id=credential_id,
        slot=slot,tls=tls,witness_key=witness_key,marker=marker,fixture_followup=True,
        allow_browser_return=writable)
    readers = tuple(open_fictional_acknowledged_group(snapshot,first,second,inbox=inbox,
        live_scope=scope,connection=link,deadline=deadline,second=select) for select in (False,True))
    browser = _ReviewedAckCatalogRead(readers,writable=writable)
    serve(browser)
    authorize()
    if browser.progress_account is not None:
        from .access_policy import uuid

        require(writable)
        link.sendall(b"5")
        _frame(link,b"U",36,deadline,uuid(browser.progress_account).encode("ascii"))
        return
    link.sendall(b"1")


def _serve_v3_ack_catalog_reader(link, *, server, scope, serve, marker, witness_key, authorize,
                                 deadline, registry, binding, credential_id, tls, scoped_progress=False):
    from .card_delivery import MAX_SYNC
    from .haos_card_delivery_transport import _frame
    from .haos_card_provision import read_card_slot
    from .haos_offer_ack_browser import _ReviewedV3CatalogRead, _ReviewedV3MemberRehearsal
    from .haos_offer_expand import _OPT
    from .haos_shared_card_intake import SharedCardIntake
    from scripts.ltm2_fictional_pair_marker import PairMarker

    # There is deliberately no launcher/production setter for the V3 rehearsal arm.
    require(getattr(server, "_fictional_catalog_ack_read_only", False) is True
            and getattr(server, "_fictional_catalog_v3_browser_rehearsal", None) == _OPT)
    require(type(marker) is PairMarker and marker._pair is not None)
    authorize()
    slot = read_card_slot(registry.path.parent, role="portal", binding=binding)
    raw = _frame(link, b"O", MAX_SYNC, deadline)
    member = (os.environ.get("LTM_CATALOG_SUPERVISOR_REHEARSAL")=="1"
             and getattr(server,"_fictional_catalog_v3_member_rehearsal",None)==_OPT)
    kwargs = {}
    if scoped_progress:
        import json
        from .haos_shared_reservation import decode_shared_group_offer

        require(member and os.environ.get("LTM_CATALOG_V3_SUPERVISOR_REHEARSAL")=="1"
                and getattr(server,"_fictional_catalog_v3_progress_rehearsal",None)==_OPT)
        offers = json.loads(raw)["offers"]
        require(type(offers) is list and 1<=len(offers)<=20)
        third, = [(group.card_id,group.generation) for offer in offers
                  for group,batch in (decode_shared_group_offer(offer.encode(),card_pair=binding),)
                  if (batch["from_sequence"],batch["to_sequence"])==(9,11)]
        kwargs["target_key"] = third
    inbox = SharedCardIntake(registry=registry, binding=binding, credential_id=credential_id,
        slot=slot, tls=tls, witness_key=witness_key, marker=marker, fixture_followup=True,
        allow_browser_return=member)
    reader_type = _ReviewedV3MemberRehearsal if member else _ReviewedV3CatalogRead
    reader = reader_type(inbox=inbox,raw=raw,connection=link,scope=scope,authorize=authorize,deadline=deadline,**kwargs)
    serve(reader)
    authorize()
    # A Portal write may have happened. The disposable caller observes only
    # that a member action was attempted; this never stands in for Desktop progress.
    link.sendall(b"6" if member and reader.attempted else b"1")
    if scoped_progress and reader.attempted:
        from .access_policy import uuid

        _frame(link,b"U",36,deadline,uuid(reader.attempt_account).encode("ascii"))


class _CardCheck(socketserver.BaseRequestHandler):
    def handle(self):
        server = self.server
        binding, credential = server.pair()
        self.request.settimeout(2)
        with server.tls.wrap(self.request,binding=binding,credential_id=credential) as link:
            self._handle_authenticated_link(link,binding,credential)

    def _handle_authenticated_link(self,link,binding,credential):
        from scripts.ltm2_fictional_pair_marker import negotiate_congregation_card_marker

        server = self.server
        server.tls.local_pin(link,binding=binding,credential_id=credential)
        deadline = monotonic()+6
        # The framed reader accumulates into a bytearray. Normalize
        # this fixed-size opcode before using it as a dispatch key.
        request = bytes(_read(link,len(_REQUEST),deadline))

        def authorize():
            require(monotonic() < deadline and server.pair() == (binding,credential))
            server.tls.local_pin(link,binding=binding,credential_id=credential)
            return binding

        inputs = dict(tls=server.tls,registry=server.registry,binding=binding,credential_id=credential)
        from .haos_offer_ack_reconcile import (ACK_CATALOG_PROGRESS,receive_ack_catalog_progress,
            V3_CATALOG_PROGRESS,receive_isolated_v3_catalog_progress)

        from .haos_offer_expand import V3_CATALOG_ISSUE, V3_CATALOG_PROBE, _OPT, receive_isolated_catalog_issue

        from .haos_offer_expand import CATALOG_REVIEW_PUBLIC_PIN, send_local_issuance_review_public_pin

        from .haos_offer_expand import (CATALOG_ADOPT_REVIEW, CATALOG_REVIEW_RECEIPT,
                                          send_confirmed_catalog_review)

        if request == CATALOG_BOOT_RECOVERY:
            from .haos_account_runtime import HAOSAccountRuntime

            require(type(server.runtime) is HAOSAccountRuntime and authorize()==binding)
            _send_catalog_boot_recovery_guard(link,deadline=deadline,**inputs)
            require(authorize()==binding)
            return

        if request in (CATALOG_REVIEW_RECEIPT,CATALOG_ADOPT_REVIEW):
            require(authorize()==binding)
            from .haos_offer_expand import current_paired_desktop_catalog_owner

            owner = getattr(server,"catalog_owner_review",None)
            if owner is None:
                owner = current_paired_desktop_catalog_owner()
            reviewed = send_confirmed_catalog_review(link,runtime=server.runtime,deadline=deadline,
                                                     owner=owner,**inputs)
            if request == CATALOG_ADOPT_REVIEW and reviewed is not None:
                from .haos_card_journal import _negotiate_portal_card_journal

                _negotiate_portal_card_journal(link,deadline=deadline,**inputs)
            require(authorize()==binding)
            return

        if request == CATALOG_REVIEW_PUBLIC_PIN:
            from .haos_account_runtime import HAOSAccountRuntime

            require(type(server.runtime) is HAOSAccountRuntime and authorize()==binding)
            send_local_issuance_review_public_pin(link,deadline=deadline,**inputs)
            require(authorize()==binding)
            return

        from .haos_offer_expand import (OWNED_CATALOG_ISSUE,OWNED_CATALOG_PREVIEW,
            SHARED_CATALOG_ISSUE,SHARED_CATALOG_PREVIEW,ReviewedCatalogIssueListener)

        if request in (OWNED_CATALOG_ISSUE,OWNED_CATALOG_PREVIEW,SHARED_CATALOG_ISSUE,SHARED_CATALOG_PREVIEW):
            worker = getattr(server,"_reviewed_catalog_issue_listener",None)
            require(type(worker) is ReviewedCatalogIssueListener)
            worker.serve(link,runtime=server.runtime,authorize=authorize,deadline=deadline,
                         preview=request in (OWNED_CATALOG_PREVIEW,SHARED_CATALOG_PREVIEW),
                         shared=request in (SHARED_CATALOG_ISSUE,SHARED_CATALOG_PREVIEW),**inputs)
            return

        if request in (V3_CATALOG_ISSUE,V3_CATALOG_PROBE):
            from .haos_account_runtime import HAOSAccountRuntime

            try:
                require(os.environ.get("LTM_CATALOG_SUPERVISOR_REHEARSAL")=="1"
                        and os.environ.get("LTM_CATALOG_V3_SUPERVISOR_REHEARSAL")=="1"
                        and getattr(server,"_fictional_catalog_v3_issue_rehearsal",None)==_OPT
                        and type(server.runtime) is HAOSAccountRuntime and authorize()==binding)
                path = private_key_path(server.registry.path.parent.parent / "card-startup-receipt.key")
                with open(path,"rb") as file:
                    key = file.read(33)
                require(len(key)==32)
                receive_isolated_catalog_issue(link,scope_for=lambda account,deadline:
                    server.runtime.normal_directory_subject(account,deadline=deadline,publisher_ib=True),
                    authorize=authorize,deadline=deadline,witness_key=key,opt_in=_OPT,probe=request==V3_CATALOG_PROBE,**inputs)
            except (OSError,ValueError,TypeError,RuntimeError) as error:
                # Checked disposable diagnostics only; no customer, key,
                # request/response, receipt, or exception text.
                if (os.environ.get("LTM_CATALOG_SUPERVISOR_REHEARSAL")=="1" and
                        os.environ.get("LTM_CATALOG_V3_SUPERVISOR_REHEARSAL")=="1"):
                    from pathlib import Path
                    from traceback import extract_tb

                    sites = [f"{Path(frame.filename).name}:{frame.lineno}"
                             for frame in extract_tb(error.__traceback__)
                             if Path(frame.filename).name.startswith(("haos_","desktop_","ltm2_","beta_data_version"))]
                    phase = "v3-probe" if request==V3_CATALOG_PROBE else "v3-issue"
                    print(f"LTM-NORMAL-CARD-CHECKPOINT portal {phase} {' '.join(sites[-6:])}",flush=True)
                raise
            return
        from .haos_offer_ack_reconcile import (OWNED_CATALOG_CLAIM_RECEIPT,SHARED_CATALOG_CLAIM_RECEIPT,
                                               SHARED_CATALOG_WINNER_STATUS,send_shared_catalog_winner_status)

        if request==SHARED_CATALOG_WINNER_STATUS:
            send_shared_catalog_winner_status(link,authorize=authorize,deadline=deadline,**inputs)
            return

        if request in (OWNED_CATALOG_CLAIM_RECEIPT,SHARED_CATALOG_CLAIM_RECEIPT):
            from .haos_account_runtime import HAOSAccountRuntime

            require(type(server.runtime) is HAOSAccountRuntime and authorize()==binding)
            from .haos_offer_expand import _OPT

            path = server.registry.path.parent.parent/"card-startup-receipt.key"
            with open(private_key_path(path),"rb") as file:
                key = file.read(33)
            require(len(key)==32)
            receive_isolated_v3_catalog_progress(link,scope_for=lambda account,deadline:
                server.runtime.normal_directory_subject(account,deadline=deadline,publisher_ib=True),
                witness_key=key,authorize=authorize,deadline=deadline,opt_in=_OPT,owned_claim=True,
                shared_claim=request==SHARED_CATALOG_CLAIM_RECEIPT,**inputs)
            return

        if request == V3_CATALOG_PROGRESS:
            from .haos_account_runtime import HAOSAccountRuntime

            require(os.environ.get("LTM_CATALOG_SUPERVISOR_REHEARSAL")=="1"
                    and os.environ.get("LTM_CATALOG_V3_SUPERVISOR_REHEARSAL")=="1"
                    and getattr(server,"_fictional_catalog_v3_progress_rehearsal",None)==_OPT
                    and type(server.runtime) is HAOSAccountRuntime and authorize()==binding)
            path = private_key_path(server.registry.path.parent.parent / "card-startup-receipt.key")
            with open(path,"rb") as file:
                key = file.read(33)
            require(len(key)==32)
            receive_isolated_v3_catalog_progress(link,scope_for=lambda account,deadline:
                server.runtime.normal_directory_subject(account,deadline=deadline,publisher_ib=True),
                authorize=authorize,deadline=deadline,witness_key=key,opt_in=_OPT,**inputs)
            return
        if request == ACK_CATALOG_PROGRESS:
            from .haos_account_runtime import HAOSAccountRuntime

            require(getattr(server,"_fictional_catalog_ack_read_only",False) is True
                    and type(server.runtime) is HAOSAccountRuntime and authorize()==binding)
            path = private_key_path(server.registry.path.parent.parent / "card-startup-receipt.key")
            with open(path,"rb") as file:
                key = file.read(33)
            require(len(key)==32)
            receive_ack_catalog_progress(link,scope_for=lambda account,deadline:
                server.runtime.normal_directory_subject(account,deadline=deadline,publisher_ib=True),
                authorize=authorize,deadline=deadline,witness_key=key,**inputs)
            return
        if _dispatch_catalog_publication(request,link,server=server,inputs=inputs,
                                         authorize=authorize,deadline=deadline):
            return
        if _dispatch_catalog_reader_probe(request,link,server=server,inputs=inputs,
                                           authorize=authorize,deadline=deadline):
            return
        if request == _DIRECTORY_POINTERS:
            from .card_assignments import _pack
            from .haos_card_delivery_transport import _frame
            from .haos_directory_portal import initial_portal_directory_pointer
            from .haos_pair_setup import PORTAL

            phase="settings"
            try:
                require(BetaDataVersion.from_haos_file(PORTAL,role="portal",channel="directory") is not None)
                phase="pair-before"
                authorize()
                phase="local-revision"
                pointer = initial_portal_directory_pointer(PORTAL/"directory-journal",binding).request_value()
                phase="pair-after"
                authorize()
                phase="send-frame"
                _frame(link,b"P",256,deadline,_pack(pointer))
            except (OSError,ValueError,TypeError,RuntimeError):
                if os.environ.get("LTM_CI_F71_TRANSFER_OVERLAY")=="1":
                    print("LTM-F71-DIRECTORY-BASELINE portal "+phase,flush=True)
                raise
            return
        if request in (_DIRECTORY_DELIVER,_DIRECTORY_PUBLISH,_DIRECTORY_PROPOSAL,_DIRECTORY_IB):
            from .access_policy import uuid
            from .haos_card_delivery_transport import _frame
            from .haos_directory_portal import (PortalDirectoryProjectionJournal,
                approved_fictional_disclosure, current_portal_directory_pointer)
            from .haos_directory_transport import portal_ib_poll,portal_proposal_poll,receive_directory_publication
            from .haos_pair_setup import PORTAL
            from .haos_version_gate import HAOSVersionGate, VersionPointer
            from scripts.ltm2_fictional_pair_marker import negotiate_congregation_directory_marker

            phase = "open-request"
            try:
                require(server.runtime is not None)
                gate = HAOSVersionGate.load(PORTAL,role="portal",channel="directory")
                account = uuid(_frame(link,b"S",36,deadline).decode("ascii"))
                phase = "live-subject"
                current_subject = server.runtime.normal_directory_subject(account,deadline=deadline,
                                                                           publisher_ib=request == _DIRECTORY_IB)
                # Start the short marker frame window only after the
                # separate account exchange completes. This readiness
                # byte does not replace any scope or marker proof.
                authorize()
                _frame(link,b"Y",1,deadline,b"1")
                if request == _DIRECTORY_IB:
                    from .haos_card_journal import _negotiate_portal_card_journal
                    card_marker,_ = _negotiate_portal_card_journal(link,deadline=deadline,**inputs)

                def compare():
                    return negotiate_congregation_directory_marker(
                        "portal",link,authorize=authorize,deadline=deadline,
                        local_pointer=lambda:current_portal_directory_pointer(PORTAL/"directory-journal",
                                                                              binding,authorize=authorize))._pair

                if request == _DIRECTORY_PUBLISH:
                    phase = "initial-witness"
                    before = compare()
                    phase = "publication-ack"
                    require(_frame(link,b"W",1,deadline) == b"1")
                    after = compare()
                    require(after["portal"] == before["portal"]
                            and after["desktop"]["revision"] == before["desktop"]["revision"]+1)
                    current_subject()
                    authorize()
                    _frame(link,b"A",1,deadline,b"1")
                    return

                def open_journal(pointer):
                    require(type(pointer) is VersionPointer and pointer.role == "desktop")
                    return PortalDirectoryProjectionJournal(gate=gate,binding=binding,read_desktop=lambda:pointer,
                                                            authorize=authorize,deadline=deadline)

                if request == _DIRECTORY_IB:
                    from .haos_ib_anchor import verify_active_portal_anchor

                    def verify_case(anchor):
                        return verify_active_portal_anchor(anchor,registry=server.registry,binding=binding,
                            scope=current_subject(),card_marker=card_marker,authorize=authorize)

                    phase = "fictional-ib-review"
                    portal_ib_poll(link,compare=compare,open_journal=open_journal,read_current_scope=current_subject,
                                   verify_active_anchor=verify_case,authorize=authorize,deadline=deadline)
                elif request == _DIRECTORY_PROPOSAL:
                    portal_proposal_poll(link,compare=compare,open_journal=open_journal,
                        read_current_scope=current_subject,authorize=authorize,deadline=deadline)
                else:
                    phase = "receive-projection"
                    receive_directory_publication(link,binding=binding,authorize=authorize,open_journal=open_journal,
                        compare=compare,read_current_scope=current_subject,deadline=deadline,
                        verify_disclosure=lambda raw:approved_fictional_disclosure(PORTAL,binding,raw))
            except (OSError, ValueError, TypeError, RuntimeError) as error:
                # No account, payload, peer address or traceback leaves this worker.
                print(f"LTM-DIRECTORY-PORTAL {phase}",flush=True)
                if request == _DIRECTORY_IB:
                    from pathlib import Path
                    from traceback import extract_tb

                    sites = [f"{Path(entry.filename).name}:{entry.lineno}"
                             for entry in extract_tb(error.__traceback__)
                             if Path(entry.filename).name.startswith(("haos_", "ltm2_"))]
                    print(f"LTM-PORTAL-IB-CHECKPOINT {phase} {' '.join(sites[-3:])}",flush=True)
                raise
            return
        if request == _BROWSER_READ:
            if _dispatch_child_browser_read(link,server=server,inputs=inputs,
                                            authorize=authorize,deadline=deadline):
                return
            from .card_delivery import MAX_SYNC
            from .haos_card_delivery_transport import _frame
            from .haos_card_journal import _negotiate_portal_card_journal
            from .haos_reviewed_browser_lease import HAOSReviewedBrowserLease
            from .haos_reviewed_browser_read import open_empty_browser_read, open_reviewed_browser_read

            lease = getattr(getattr(server.runtime,"_login",None),"_reviewed_card_lease",None)
            if type(lease) is not HAOSReviewedBrowserLease:
                link.sendall(b"0")
                return
            with lease.claim(deadline) as approved:
                if approved is None:
                    link.sendall(b"0")
                    return
                scope,serve,deadline = approved
                with _browser_card_checkpoint("peer-and-key"):
                    authorize()
                    key_file = server.registry.path.parent.parent / "card-startup-receipt.key"
                    with open(private_key_path(key_file),"rb") as file:
                        key = file.read(33)
                    require(len(key) == 32)
                    link.sendall(b"1")
                catalog_read = getattr(server,"_fictional_catalog_ack_read_only",False) is True
                with _browser_card_checkpoint("version-comparison"):
                    marker,_ = _negotiate_portal_card_journal(link,deadline=deadline,**inputs)
                with _browser_card_checkpoint("offer-read"):
                    offer = _frame(link,b"T",MAX_SYNC,deadline)
                from .haos_offer_ack_browser import CATALOG_ACK_BROWSER, CATALOG_V3_ACK_BROWSER, CATALOG_V3_PROGRESS_BROWSER

                if offer in (CATALOG_OWNED_V3_BROWSER_READ,CATALOG_OWNED_V3_BROWSER_CLAIM):
                    claim = offer == CATALOG_OWNED_V3_BROWSER_CLAIM
                    with _browser_card_checkpoint("catalog-reader-validation"):
                        _serve_owned_v3_browser_read(link,server=server,scope=scope,serve=serve,marker=marker,
                            witness_key=key,authorize=authorize,deadline=deadline,claim=claim,**inputs)
                    return
                if offer in (CATALOG_SHARED_V3_BROWSER_READ,CATALOG_SHARED_V3_BROWSER_CLAIM):
                    with _browser_card_checkpoint("catalog-reader-validation"):
                        _serve_owned_v3_browser_read(link,server=server,scope=scope,serve=serve,marker=marker,
                            witness_key=key,authorize=authorize,deadline=deadline,shared=True,
                        claim=offer==CATALOG_SHARED_V3_BROWSER_CLAIM,**inputs)
                    return
                if offer in (CATALOG_V3_ACK_BROWSER,CATALOG_V3_PROGRESS_BROWSER):
                    with _browser_card_checkpoint("catalog-reader-validation"):
                        _serve_v3_ack_catalog_reader(link, server=server, scope=scope, serve=serve, marker=marker,
                            witness_key=key, authorize=authorize, deadline=deadline,
                        scoped_progress=offer==CATALOG_V3_PROGRESS_BROWSER, **inputs)
                    return
                if offer==CATALOG_ACK_BROWSER:
                    require(catalog_read)
                    with _browser_card_checkpoint("catalog-reader-validation"):
                        _serve_ack_catalog_reader(link,scope=scope,serve=serve,marker=marker,witness_key=key,
                            authorize=authorize,deadline=deadline,
                        writable=getattr(server,"_fictional_catalog_ack_member_write",False) is True,**inputs)
                    return
                if offer in (_EMPTY_BROWSER_OFFER,_FIRST_ACCOUNT_EMPTY_OFFER):
                    with _browser_card_checkpoint("empty-scope-validation"):
                        reader = open_empty_browser_read(marker, connection=link,
                            first_account=offer==_FIRST_ACCOUNT_EMPTY_OFFER,
                            read_live_scope=scope, deadline=deadline, **inputs)
                    with _browser_card_checkpoint("reader-publication"):
                        serve(reader)
                    authorize()
                    link.sendall(b"1")
                    return
                with _browser_card_checkpoint("card-snapshot-read"):
                    snapshot = _frame(link,b"O",MAX_SYNC,deadline)
                import json
                from .haos_shared_browser_read import open_shared_browser_read

                with _browser_card_checkpoint("reader-validation"):
                    kind = json.loads(offer).get("kind")
                    if kind == "haos-beta-congregation-offer-1":
                        from .haos_congregation_browser_read import open_congregation_browser_read

                        require(getattr(server,"_fictional_congregation_card_rehearsal",False) is True)
                        with open_congregation_browser_read(snapshot,offer,connection=link,witness_key=key,
                                read_live_scope=scope,deadline=deadline,**inputs) as reader:
                            serve(reader)
                        authorize()
                        if reader._claim_ready:
                            from .access_policy import uuid

                            link.sendall(b"7")
                            _frame(link,b"U",36,deadline,uuid(reader._scope.account_id).encode("ascii"))
                        else:
                            link.sendall(b"1")
                        return
                    shared = kind == "haos-beta-shared-group-offer-1"
                    opener = open_shared_browser_read if shared else open_reviewed_browser_read
                    extras = {"allow_return":True} if shared else {}
                    if not shared:
                        from .haos_targeted_reservation import decode_targeted_offer

                        target,span=decode_targeted_offer(offer)
                        if (span["from_sequence"],span["to_sequence"])==(3,5):
                            require(os.environ.get("LTM_OPENING_RENEWAL_REHEARSAL")=="1"
                                    and target.authorization_revision==3)
                            extras={"renewed_personal":True}
                    reader = opener(snapshot,offer,connection=link,witness_key=key,
                        read_live_scope=scope,deadline=deadline,**inputs,**extras)
                    return_actor = scope().account_id if shared else None
                with _browser_card_checkpoint("reader-publication"):
                    serve(reader)
                authorize()
                # A hint over the already matched private link is not
                # the receipt; Desktop independently fetches that proof.
                if shared and reader._return_ready:
                    from .access_policy import uuid
                    account = uuid(return_actor).encode("ascii")
                    cycle = reader._retained_cycle_hint
                    if cycle is None:
                        link.sendall(b"3")
                        _frame(link,b"U",36,deadline,account)
                    else:
                        from .card_delivery import NORMAL_CARD_HISTORY_LIMIT
                        require(type(cycle) is int and 1 < cycle < NORMAL_CARD_HISTORY_LIMIT)
                        # A read only reoffers an existing retained cycle.
                        # Desktop still decides locally if it needs a poll.
                        link.sendall(b"4")
                        _frame(link,b"U",37,deadline,account+bytes([cycle]))
                else:
                    # A hint schedules a private fetch; it never releases paper.
                    link.sendall((b"8" if extras.get("renewed_personal") else b"2")
                                 if reader._return_ready else b"1")
            return
        if request in (_TRANSFER_SIDE_STAGE,_TRANSFER_DISABLED_STAGE,_TRANSFER_ACTIVE_STAGE,_TRANSFER_FINAL_STAGE):
            from .haos_card_delivery_transport import receive_reviewed_transfer_side_stage

            require(server.runtime is not None and authorize()==binding)
            keyfile=private_key_path(server.registry.path.parent.parent/"card-startup-receipt.key")
            with open(keyfile,"rb") as file:
                key=file.read(33)
            require(len(key)==32)
            try:
                receive_reviewed_transfer_side_stage(link,runtime=server.runtime,witness_key=key,
                    authorize=authorize,deadline=deadline,_disabled_append=request==_TRANSFER_DISABLED_STAGE,
                    _active_append=request in (_TRANSFER_ACTIVE_STAGE,_TRANSFER_FINAL_STAGE),_terminal=request==_TRANSFER_FINAL_STAGE,**inputs)
            except (OSError,ValueError,TypeError,RuntimeError) as error:
                _report_reviewed_card_failure(error)
                raise
            return
        if request in (_TRANSFER_CARD_FENCE,_TRANSFER_JOINED_DRAIN):
            from .haos_card_delivery_transport import receive_reviewed_transfer_card_fence

            require(server.runtime is not None and authorize()==binding)
            keyfile=private_key_path(server.registry.path.parent.parent/"card-startup-receipt.key")
            with open(keyfile,"rb") as file:
                key=file.read(33)
            require(len(key)==32)
            try:
                receive_reviewed_transfer_card_fence(link,runtime=server.runtime,witness_key=key,
                    authorize=authorize,deadline=deadline,
                    _joined_read_only=request==_TRANSFER_JOINED_DRAIN,**inputs)
            except (OSError,ValueError,TypeError,RuntimeError) as error:
                _report_reviewed_card_failure(error)
                raise
            return
        from .haos_congregation_card_transport import (CONGREGATION_CAPABILITY, CONGREGATION_APPEND_CAPABILITY,
                                                       CONGREGATION_CARD,
                                                       receive_congregation_frames)

        if request in (CONGREGATION_CAPABILITY,CONGREGATION_APPEND_CAPABILITY,CONGREGATION_CARD,_COMMON_MEMBER,_COMMON_CLAIM):
            # Unavailable to ordinary installations until both member reads
            # and the full card lifecycle are wired and exercised.
            from .card_diagnostics import observe_common_preflight

            with observe_common_preflight("portal","LTM-CARD-324"):
                require(getattr(server,"_fictional_congregation_card_rehearsal",False) is True
                        and server.runtime is not None)
            from .haos_card_activation import _authorize_portal
            from .haos_card_journal import _negotiate_portal_card_journal, _open_portal_card_snapshot

            authorize()
            secret = server.registry.path.parent.parent / "card-startup-receipt.key"
            with open(private_key_path(secret),"rb") as file:
                key = file.read(33)
            require(len(key) == 32)
            with observe_common_preflight("portal","LTM-CARD-325"):
                readiness,_ = _negotiate_portal_card_journal(link,deadline=deadline,**inputs)
            with observe_common_preflight("portal","LTM-CARD-326"), _open_portal_card_snapshot(
                    server.registry,binding) as (db,current):
                observed = current()
                from .haos_congregation_member import MAX_COMMON_SEQUENCE

                allowed = ((0,1) if request == CONGREGATION_CAPABILITY else
                           (4,) if request == CONGREGATION_APPEND_CAPABILITY else
                           range(4,MAX_COMMON_SEQUENCE+1) if request in (_COMMON_MEMBER,_COMMON_CLAIM) else (1,4,7))
                _check_common_card_history(db,binding,observed["state"],allowed,
                    appending=request == CONGREGATION_APPEND_CAPABILITY,
                    allow_legacy=request in (CONGREGATION_CAPABILITY,
                                             CONGREGATION_APPEND_CAPABILITY,CONGREGATION_CARD))
                with observe_common_preflight("portal","LTM-CARD-331"):
                    _authorize_portal(db,link,**inputs)
                with observe_common_preflight("portal","LTM-CARD-327"):
                    require(readiness.participant("portal")("verify",None,observed) is True)
                _authorize_portal(db,link,**inputs)
            if request == CONGREGATION_CAPABILITY:
                link.sendall(b"1" if observed["state"]["watermark"] == 0 else b"2")
                return
            link.sendall(b"1")
            if request == CONGREGATION_APPEND_CAPABILITY:
                return
            if request == _COMMON_CLAIM:
                from .haos_congregation_claim_progress import receive_congregation_claim_poll

                receive_congregation_claim_poll(link,runtime=server.runtime,witness_key=key,
                                               deadline=deadline,**inputs)
            elif request == _COMMON_MEMBER:
                from .haos_card_delivery_transport import receive_congregation_member_frames

                ready = _read(link,1,deadline)
                require(ready in (b"0",b"1"))
                if ready == b"0":
                    return
                receive_congregation_member_frames(link,runtime=server.runtime,witness_key=key,
                                                   deadline=deadline,**inputs)
            else:
                receive_congregation_frames(link,runtime=server.runtime,witness_key=key,
                                            deadline=deadline,**inputs)
            authorize()
            return
        if request in _RENEW_RETURN_OPS:
            from .haos_card_delivery_transport import _receive_reviewed_ack_frames,_receive_reviewed_card_frames
            from .haos_card_journal import _negotiate_portal_card_journal
            from .haos_card_scope import pin_reviewed_card_scope

            require(os.environ.get("LTM_OPENING_RENEWAL_REHEARSAL")=="1" and server.runtime is not None
                    and authorize()==binding)
            secret=server.registry.path.parent.parent/"card-startup-receipt.key"
            with open(private_key_path(secret),"rb") as file:
                key=file.read(33)
            require(len(key)==32)
            _negotiate_portal_card_journal(link,deadline=deadline,**inputs)
            framing=dict(inputs,deadline=deadline,witness_key=key,renewed_personal=True,
                pin_scope=lambda target:pin_reviewed_card_scope(server.runtime,target,card_pair=binding,deadline=deadline))
            if request in (_RENEW_RETURN_POLL,_RENEW_RETURN_SURRENDER):
                _receive_reviewed_card_frames(link,terminal_return=True,
                    surrender_only=request==_RENEW_RETURN_SURRENDER,**framing)
            else:
                _receive_reviewed_ack_frames(link,release=request==_RENEW_RETURN_RELEASE,**framing)
            authorize()
            return
        if request in (_RENEW_OPENING_REVIEW,_RENEW_OPENING_COMMIT,_RENEW_OPENING_CARD,_RENEW_COMMON_CARD):
            from .haos_card_delivery_transport import _receive_reviewed_card_frames
            from .haos_card_journal import _negotiate_portal_card_journal
            from .haos_card_scope import pin_card_account_scope,pin_reviewed_card_scope
            from .haos_opening_renewal_intake import receive_opening_renewal_frames
            from .haos_opening_renewal_receipt import decode_opening_review_intent,receive_paired_opening_review
            from .haos_peer_transport import _read_scope_frame
            from .access_policy import uuid

            require(os.environ.get("LTM_OPENING_RENEWAL_REHEARSAL")=="1" and server.runtime is not None
                    and authorize()==binding)
            if request==_RENEW_OPENING_REVIEW:
                receive_paired_opening_review(link,runtime=server.runtime,authorize=authorize,deadline=deadline,**inputs)
                return
            secret=server.registry.path.parent.parent/"card-startup-receipt.key"
            with open(private_key_path(secret),"rb") as file:
                key=file.read(33)
            require(len(key)==32)
            _negotiate_portal_card_journal(link,deadline=deadline,**inputs)
            if request==_RENEW_OPENING_COMMIT:
                request_body=_read_scope_frame(link,deadline,maximum=2048)
                require(request_body.keys()=={"operation_id","intent"})
                intent=decode_opening_review_intent(request_body["intent"])
                require(intent.audience in ("personal","congregation"))
                receive_opening_renewal_frames(link,intent=intent,operation_id=uuid(request_body["operation_id"]),
                    pin_scope=lambda target:pin_card_account_scope(server.runtime,target,card_pair=binding,deadline=deadline),
                    deadline=deadline,witness_key=key,**inputs)
                return
            if request==_RENEW_COMMON_CARD:
                from .haos_card_journal import _open_portal_card_snapshot
                from .haos_congregation_card_transport import _receive_congregation_frames

                require(getattr(server,"_fictional_congregation_card_rehearsal",False) is True)
                with _open_portal_card_snapshot(server.registry,binding) as (_,current):
                    require(current()["state"]["watermark"] in (2,5))
                    authorize()
                link.sendall(b"1")
                _receive_congregation_frames(link,deadline=deadline,witness_key=key,renewed_sponsor=True,
                    pin_scope=lambda target:pin_card_account_scope(server.runtime,target,card_pair=binding,deadline=deadline),
                    **inputs)
                authorize()
                return
            _receive_reviewed_card_frames(link,deadline=deadline,witness_key=key,renewed_personal=True,
                pin_scope=lambda target:pin_reviewed_card_scope(server.runtime,target,card_pair=binding,deadline=deadline),
                **inputs)
            return
        if request in (_ACCOUNT,_REVIEWED_CARD,_REVIEWED_RETURN,_REVIEWED_ACTIVE_CLAIM,_REVIEWED_CLAIM_ACK,_REVIEWED_CLOSING_ACK,_REVIEWED_SURRENDER,_REVIEWED_RELEASE,_REVIEWED_GROUP,_SHARED_MEMBER,_SHARED_RETURN,_GROUP_CAPABILITY):
            from .haos_card_delivery_transport import (receive_first_account_frames, receive_reviewed_card_frames,
                                                        receive_reviewed_return_frames, receive_reviewed_closing_ack_frames,
                                                        receive_reviewed_surrender_frames,receive_reviewed_release_frames,
                                                        receive_reviewed_active_claim_frames,
                                                        receive_shared_group_reservation_frames,
                                                        receive_shared_member_frames,
                                                        receive_shared_group_return_frames)
            from .haos_card_journal import _negotiate_portal_card_journal

            phase = "version-marker"
            try:
                require(server.runtime is not None)
                if request in (_REVIEWED_ACTIVE_CLAIM,_REVIEWED_CLAIM_ACK):
                    require(os.environ.get("LTM_CONGREGATION_CARD_REHEARSAL")=="1")
                authorize()
                secret = server.registry.path.parent.parent / "card-startup-receipt.key"
                with open(private_key_path(secret),"rb") as file:
                    key = file.read(33)
                require(len(key) == 32)
                # Compare the version before the Desktop transmits any
                # account material. This also rejects restored journals.
                readiness,_ = _negotiate_portal_card_journal(link,deadline=deadline,**inputs)
                if request in (_REVIEWED_GROUP,_GROUP_CAPABILITY):
                    from .haos_card_activation import _authorize_portal
                    from .haos_card_journal import _open_portal_card_snapshot

                    with _open_portal_card_snapshot(server.registry,binding) as (db,current):
                        observed = current()
                        allowed = (0,) if request == _GROUP_CAPABILITY else (1,4)
                        require(db.execute("PRAGMA user_version").fetchone()[0] >= 27
                                and observed["state"]["watermark"] in allowed)
                        _authorize_portal(db,link,**inputs)
                        require(readiness.participant("portal")("verify",None,observed) is True)
                        _authorize_portal(db,link,**inputs)
                    link.sendall(b"1")
                    if request == _GROUP_CAPABILITY:
                        return
                receive = {_ACCOUNT:receive_first_account_frames,_REVIEWED_CARD:receive_reviewed_card_frames,
                           _REVIEWED_RETURN:receive_reviewed_return_frames,
                           _REVIEWED_ACTIVE_CLAIM:receive_reviewed_active_claim_frames,
                           _REVIEWED_CLAIM_ACK:lambda link,**kwargs:receive_reviewed_closing_ack_frames(
                               link,active_claim=True,**kwargs),
                           _REVIEWED_CLOSING_ACK:receive_reviewed_closing_ack_frames,
                           _REVIEWED_SURRENDER:receive_reviewed_surrender_frames,
                           _REVIEWED_RELEASE:receive_reviewed_release_frames,
                           _REVIEWED_GROUP:receive_shared_group_reservation_frames,
                           _SHARED_MEMBER:receive_shared_member_frames,
                           _SHARED_RETURN:receive_shared_group_return_frames}[request]
                phase = "receive-and-recheck"
                receive(link,runtime=server.runtime,witness_key=key,deadline=deadline,**inputs)
                authorize()
            except (OSError,ValueError,TypeError,RuntimeError) as exc:
                from pathlib import Path
                from traceback import extract_tb

                sites = [f"{Path(entry.filename).name}:{entry.lineno}"
                         for entry in extract_tb(exc.__traceback__)
                         if Path(entry.filename).name.startswith(("haos_", "ltm2_"))]
                print(f"LTM-NORMAL-CARD-CHECKPOINT portal {phase} {' '.join(sites[-3:])}",flush=True)
                raise
            return
        if request == _CURRENT_POINTERS:
            from .haos_card_journal import verify_portal_card_journal

            authorize()
            verify_portal_card_journal(link, deadline=deadline, **inputs)
            authorize()
            link.sendall(_VERIFIED)
            return
        require(request in (_REQUEST, _BASELINE_POINTERS))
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
        if request == _BASELINE_POINTERS:
            # A local operator needs the two exact blank pointers before
            # initializing the independent witness for the first time.
            # This authenticated exchange publishes no data and grants
            # no account, card, or write access.
            from .card_assignments import _pack
            from .haos_card_delivery_transport import _frame

            pointer = read_portal_card_baseline(link,**inputs)
            authorize()
            _frame(link,b"P",256,deadline,_pack(pointer))
            return
        negotiate_congregation_card_marker("portal",link,authorize=authorize,deadline=deadline,
            local_pointer=lambda:read_portal_card_baseline(link,**inputs))
        authorize()
        link.sendall(_VERIFIED)


def _arm_disposable_v3_browser(server):
    """No file/config activation; invoked only for the explicit disposable controller."""
    from .haos_offer_expand import _OPT
    from .haos_reviewed_browser_lease import HAOSReviewedBrowserLease

    require(os.environ.get("LTM_CATALOG_SUPERVISOR_REHEARSAL")=="1"
            and getattr(server,"_fictional_catalog_ack_read_only",False) is True
            and type(getattr(getattr(server.runtime,"_login",None),"_reviewed_card_lease",None))
                is HAOSReviewedBrowserLease)
    server._fictional_catalog_v3_browser_rehearsal = _OPT


@contextmanager
def serve_portal_card_startup(*, runtime=None, catalog_followup_opt_in=False, catalog_v3_rehearsal=False,
                              congregation_card_rehearsal=False):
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
        require(type(congregation_card_rehearsal) is bool
                and (not congregation_card_rehearsal or os.environ.get("LTM_CONGREGATION_CARD_REHEARSAL") == "1"))
        server._fictional_congregation_card_rehearsal = congregation_card_rehearsal
        server.tls = BoundPortalTLS(**_paths(PORTAL/"portal-peer"))
        require(type(catalog_followup_opt_in) is bool)
        if catalog_followup_opt_in:
            # Publication must not strand a second card that the ordinary
            # member route cannot yet claim, retain and return. The isolated
            # integration provisions both trial arms together. An installed
            # option alone is not that proof.
            server._fictional_catalog_startup_status = "member_routes_unverified"
            server._fictional_catalog_ack_read_only = True
            server._fictional_catalog_ack_member_write = True
            from .haos_account_runtime import HAOSAccountRuntime
            from .haos_offer_expand import ReviewedCatalogIssueListener

            if type(runtime) is HAOSAccountRuntime:
                # The listener remains inert until the current paired owner
                # and independently witnessed reviewed card both match.
                server._reviewed_catalog_issue_listener = ReviewedCatalogIssueListener(runtime,registry)
            if os.environ.get("LTM_CATALOG_SUPERVISOR_REHEARSAL")=="1":
                # Set only when CI stages a disposable image variant.
                # No release Dockerfile or Supervisor option sets this gate.
                from .haos_account_runtime import HAOSAccountRuntime
                from .haos_offer_publish_trial import FictionalCatalogPublishTrial

                require(type(runtime) is HAOSAccountRuntime)
                key_file = private_key_path(PORTAL/"card-startup-receipt.key")
                with open(key_file,"rb") as file:
                    key = file.read(33)
                require(len(key)==32)

                @contextmanager
                def owned_scope(account,deadline):
                    yield runtime.normal_directory_subject(account,deadline=deadline,publisher_ib=True)

                server._fictional_catalog_publish_trial = FictionalCatalogPublishTrial(owned_scope,key)
        require(type(catalog_v3_rehearsal) is bool)
        if catalog_v3_rehearsal:
            from .haos_account_runtime import HAOSAccountRuntime
            from .haos_offer_expand import _OPT

            require(type(runtime) is HAOSAccountRuntime and catalog_followup_opt_in is True
                    and os.environ.get("LTM_CATALOG_V3_SUPERVISOR_REHEARSAL")=="1")
            _arm_disposable_v3_browser(server)
            # Only the disposable paired scenario opens all three together.
            server._fictional_catalog_v3_issue_rehearsal = _OPT
            server._fictional_catalog_v3_member_rehearsal = _OPT
            server._fictional_catalog_v3_progress_rehearsal = _OPT
        thread = Thread(target=server.serve_forever,kwargs={"poll_interval":0.1},
                        name="ltm-haos-card-startup",daemon=True)
        thread.start()
        try:
            yield "listening"
        finally:
            server.shutdown()
            thread.join(timeout=3)


def probe_desktop_card_startup(*, existing_journal=False):
    """Ordinary restart checks the sealed current journals, not the creation baseline."""
    require(type(existing_journal) is bool)
    if existing_journal:
        return probe_current_desktop_card_versions()
    return _desktop_card_check(_REQUEST)


def probe_current_desktop_card_versions():
    """Verify already sealed card journals, including active loans."""
    return _desktop_card_check(_CURRENT_POINTERS)


def collect_initial_card_pointers():
    """Explicit local operation; return only revision-one witness inputs."""
    return _desktop_card_check(_BASELINE_POINTERS)


def _desktop_card_check(request):
    from .haos_pair_setup import DESKTOP
    from scripts.ltm2_fictional_pair_marker import negotiate_congregation_card_marker

    if not _card_marker_configured(DESKTOP,"desktop"):
        require(request != _BASELINE_POINTERS)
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
                link.sendall(request)
                if request == _CURRENT_POINTERS:
                    from distrikt.app.haos_card_workspace import _open_haos_desktop_card_store

                    with _open_haos_desktop_card_store(link, peers=peers, credential_id=credential,
                                                       deadline=deadline):
                        require(_read(link,len(_VERIFIED),deadline) == _VERIFIED)
                    result = "verified_read_only"
                else:
                    def local_pointer():
                        return read_desktop_card_baseline(link,peers=peers,binding=binding,credential_id=credential)

                    if request == _BASELINE_POINTERS:
                        import json
                        from .beta_data_version import _pointer
                        from .card_assignments import _pack
                        from .haos_card_delivery_transport import _frame
                        from .haos_deployment import _unique

                        own = local_pointer()
                        raw = _frame(link,b"P",256,deadline)
                        remote = json.loads(raw,object_pairs_hook=_unique)
                        require(_pack(remote) == raw and _pointer(remote) and remote["revision"] == 1
                                and local_pointer() == own)
                        result = {"desktop":own,"portal":remote}
                    else:
                        negotiate_congregation_card_marker("desktop",link,authorize=authorize,deadline=deadline,
                                                            local_pointer=local_pointer)
                        require(_read(link,len(_VERIFIED),deadline) == _VERIFIED)
                        result = _ADMITTED
                authorize()
            relay.result(timeout=max(.1,deadline-monotonic()))
    return result


def _check_common_card_history(db, binding, state, allowed, *, appending, allow_legacy=False):
    """Distinguish existing-store failures without changing readiness rules."""
    from .card_diagnostics import observe_common_preflight

    with observe_common_preflight("portal","LTM-CARD-328"):
        version = db.execute("PRAGMA user_version").fetchone()[0]
        require(version >= 27 or (allow_legacy and version == 26))
    with observe_common_preflight("portal","LTM-CARD-329"):
        require(state["watermark"] in allowed)
    if appending:
        from .assignment_inbox import portal_outbox_high

        with observe_common_preflight("portal","LTM-CARD-330"):
            require(portal_outbox_high(db,binding,state["portal_stream"])==1)
            require(db.execute("""SELECT count(*) FROM c64_loans l JOIN c64_reservation_recipients r
                 USING(card_id,generation) WHERE l.active=1 AND l.account_id=r.account_id
                   AND l.publisher_id=r.publisher_id""").fetchone() == (1,))


CATALOG_BOOT_RECOVERY = b"LTM-CARD-RECOV----1"


def _send_catalog_boot_recovery_guard(link, *, registry, binding, credential_id, tls, deadline):
    """Private paired committed-state comparison only; no browser scope."""
    from .card_assignments import _pack
    from .haos_card_delivery_transport import _frame
    from .haos_card_journal import _negotiate_portal_card_journal, _open_portal_card_snapshot
    from scripts.ltm2_fictional_pair_marker import _pointer

    marker,_ = _negotiate_portal_card_journal(link,registry=registry,binding=binding,
                                     credential_id=credential_id,tls=tls,deadline=deadline)
    with _open_portal_card_snapshot(registry,binding) as (_,current):
        guard = current()
        require(guard["status"]=="committed" and guard["state"]["watermark"]==11
                and marker._pair["portal"]==_pointer("portal",guard)
               )
    require(_current_portal_binding(registry)==(binding,credential_id))
    _frame(link,b"P",16384,deadline,_pack(guard))


CATALOG_OWNED_V3_BROWSER_READ = b"LTM-CARD-V3-OWNED-READ-1"
CATALOG_SHARED_V3_BROWSER_READ = b"LTM-CARD-V3-SHARED-READ-1"
CATALOG_SHARED_V3_BROWSER_CLAIM = b"LTM-CARD-V3-SHARED-ACTION-1"
CATALOG_OWNED_V3_BROWSER_CLAIM = b"LTM-CARD-V3-OWNED-CLAIM-1"


def _serve_owned_v3_browser_read(link, *, server, scope, serve, marker, witness_key, authorize,
                                   deadline, registry, binding, credential_id, tls, claim=False,shared=False):
    """Existing protected member lease, backed by the reviewed actual recipient only."""
    import json
    from .card_assignments import _pack
    from .card_delivery import MAX_SYNC
    from .haos_account_runtime import HAOSAccountRuntime
    from .haos_card_delivery_transport import _frame
    from .haos_card_journal import _open_portal_card_snapshot
    from .haos_card_provision import read_card_slot
    from .haos_offer_ack_browser import _ReviewedV3CatalogRead,_ReviewedOwnedV3Claim
    from .haos_offer_expand import owned_catalog_offer_ids, check_shared_group_publication_scope
    from .haos_pair_setup import PORTAL
    from .haos_shared_card_intake import SharedCardIntake
    from .haos_shared_reservation import decode_shared_group_offer
    from scripts.ltm2_fictional_pair_marker import _pointer

    require(type(server.runtime) is HAOSAccountRuntime and authorize()==binding and type(claim) is bool
            and type(shared) is bool)
    if shared:
        receipt,trust,draft,members,digest = _read_shared_portal_catalog_review(binding,credential_id)
        body = dict(portal_ack8=draft["portal_ack8"],group_id=draft["group_id"],desktop_proposal_sha256=digest)
    else:
        body = _read_owned_portal_catalog_review(binding,credential_id)
    with _open_portal_card_snapshot(registry,binding) as (_,current):
        guard = current()
        require(guard["status"]=="committed" and guard["state"]["watermark"]==11
                and guard["state"]["revision"]>body["portal_ack8"]["revision"]
                and marker._pair["portal"]==_pointer("portal",guard))
    _frame(link,b"P",16384,deadline,_pack(guard))
    raw = _frame(link,b"O",MAX_SYNC,deadline)
    offers = json.loads(raw)["offers"]
    require(type(offers) is list and len(offers)==3)
    third, = [group for offer in offers
               for group,batch in (decode_shared_group_offer(offer.encode(),card_pair=binding),)
               if (batch["from_sequence"],batch["to_sequence"])==(9,11)]
    require((third.card_id,third.handover_id)==owned_catalog_offer_ids(body["desktop_proposal_sha256"])
            and third.group_id==body["group_id"] and authorize()==binding)
    inbox = SharedCardIntake(registry=registry,binding=binding,credential_id=credential_id,
        slot=read_card_slot(PORTAL/"card-journal",role="portal",binding=binding),tls=tls,witness_key=witness_key,
        marker=marker,fixture_followup=True,allow_browser_return=claim)
    read_scope = scope
    if shared:
        actor = scope()

        def scoped_actor():
            require(scope()==actor)
            return actor

        read_scope = scoped_actor
        key = (third.card_id,third.generation)
        if ((actor.account_id,actor.publisher_id,actor.revision) in members and actor.group_id==third.group_id
                and actor.role=="publisher" and actor.enabled is True):
            check_shared_group_publication_scope(receipt,portal_admin=trust,binding=binding,
                                                audience=third,actual_scope=actor)
            visibility = (key,actor.account_id,actor.publisher_id) if claim else None
        else:
            require(not claim)
            # The underlying witnessed catalog still filters all other groups.
            # Never render this exact third card for an unreviewed actor.
            visibility = (key,None,None)
    else:
        visibility = ((third.card_id,third.generation),body["account_id"],body["publisher_id"])
    params = dict(inbox=inbox,raw=raw,connection=link,scope=read_scope,authorize=authorize,deadline=deadline,
        owned_read_scope=visibility)
    reader = (_ReviewedOwnedV3Claim(target_key=(third.card_id,third.generation),require_ready_claim=shared,**params)
              if claim else _ReviewedV3CatalogRead(**params))
    serve(reader)
    require(authorize()==binding)
    link.sendall(b"6" if claim and reader.attempted else b"1")


def _read_shared_portal_catalog_review(binding, credential_id):
    """Read the exact independently owned signed shared review, never private V1 fallback."""
    import json,os
    from .card_assignments import _pack
    from .haos_deployment import _unique
    from .haos_offer_expand import _SHARED_GROUP_REVIEW_FILE,verify_shared_group_review_receipt
    from .haos_pair_setup import PORTAL
    from .haos_peer_registry import HAOSPortalPeerRegistry

    account = HAOSPortalPeerRegistry.from_owned_admin_key()
    account_binding,account_id = _current_portal_binding(account)
    _same_pair(account_binding,binding)
    require(account_id!=credential_id)
    path = PORTAL/_SHARED_GROUP_REVIEW_FILE
    _private(path)
    with os.fdopen(os.open(path,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK),"rb") as source:
        raw = source.read(4097)
    require(0<len(raw)<=4096)
    receipt = json.loads(raw,object_pairs_hook=_unique)
    require(_pack(receipt)==raw)
    draft,members,digest = verify_shared_group_review_receipt(receipt,portal_admin=account.admin,binding=binding)
    return receipt,account.admin,draft,members,digest


def _read_owned_portal_catalog_review(binding,credential_id):
    import json,os
    from cryptography.exceptions import InvalidSignature
    from .card_assignments import _pack
    from .haos_deployment import _unique
    from .haos_offer_expand import _ISSUE_REVIEW_FILE,_ISSUE_REVIEW_KIND
    from .haos_pair_setup import PORTAL
    from .haos_peer_registry import HAOSPortalPeerRegistry

    account = HAOSPortalPeerRegistry.from_owned_admin_key()
    account_binding, account_id = _current_portal_binding(account)
    _same_pair(account_binding,binding)
    require(account_id!=credential_id)
    path = PORTAL/_ISSUE_REVIEW_FILE
    _private(path)
    with os.fdopen(os.open(path,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK),"rb") as source:
        receipt = source.read(4097)
    require(0<len(receipt)<=4096)
    signed = json.loads(receipt,object_pairs_hook=_unique)
    require(type(signed) is dict and set(signed)=={"body","signature"} and _pack(signed)==receipt
            and type(signed["signature"]) is str and len(signed["signature"])==128)
    body = signed["body"]
    try:
        account.admin.verify(bytes.fromhex(signed["signature"]),_pack(body))
    except (InvalidSignature,ValueError,TypeError):
        require(False)
    require(body["kind"]==_ISSUE_REVIEW_KIND and body["role"]=="portal" and body["phase"]=="local-review-only"
            and body["binding"]==vars(binding))
    return body
