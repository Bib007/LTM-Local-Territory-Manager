"""Desktop operator selection for the explicitly isolated catalog sender."""
from time import monotonic

from desktop_outbox import require
from portal.haos_peer_transport import VerifiedDesktopScope
from portal.peer_pairing import Binding
from scripts.ltm2_fictional_pair_marker import PairMarker


def stage_operator_catalog_group(card_store,profile,accounts,journal,token,*,marker,binding,peers,
                                 connection,credential_id,expected,publisher_id,gate,portal_pointer,
                                 deadline,paper_removed,peer_scope,publication_opt_in=None):
    """Select and hold only; never represent a draft or TLS reachability as ACK."""
    from portal.haos_card_provision import read_card_slot
    from portal.haos_pair_setup import DESKTOP
    from scripts.ltm2_fictional_next_group import stage_fictional_next_group

    require(publication_opt_in=="isolated-catalog-offer-v2" and paper_removed is True
            and type(marker) is PairMarker and marker._writer_role=="desktop"
            and type(binding) is Binding and binding.checked().contract_version=="2.0.0"
            and type(peer_scope) is VerifiedDesktopScope and peer_scope.binding is not None
            and peer_scope.binding.identity()==(*binding.identity()[:3],"1.0.0")
            and (peer_scope.binding.desktop_pin,peer_scope.binding.portal_pin)==(binding.desktop_pin,binding.portal_pin)
            and peer_scope.enabled is True and peer_scope.invitation is None
            and (peer_scope.account_id,peer_scope.publisher_id,peer_scope.group_id)==
                (expected.account_id,expected.publisher_id,expected.group_id)
            and monotonic()<deadline)
    slot = read_card_slot(DESKTOP/"card-journal",role="desktop",binding=binding)
    actual = peers.authorize_transport(connection,credential_id)
    require(actual.identity()[:4]==binding.identity() and actual.desktop_pin==binding.desktop_pin
            and actual.portal_pin==binding.portal_pin)
    before = card_store._desktop_outbox.verify()
    require(before["stream_id"]==slot["desktop_stream"] and marker._pair is not None
            and marker.participant("desktop")("verify",None,before) is True)
    offer = stage_fictional_next_group(card_store,profile,accounts,journal,token,marker=marker,binding=binding,
        expected=expected,publisher_id=publisher_id,gate=gate,portal_pointer=portal_pointer,deadline=deadline)
    require(peers.authorize_transport(connection,credential_id)==actual and monotonic()<deadline)
    return offer


def send_operator_catalog_draft(store,*, peers,connection,credential_id,witness_key,marker,
                                old_offer,offer,actor,authorize,deadline,publication_opt_in=None):
    """Send only the pre-held draft. A missing reply leaves it unconfirmed."""
    import json
    from portal.card_delivery import MAX_SYNC
    from portal.haos_card_delivery_transport import _frame
    from portal.haos_offer_publish_trial import CATALOG_GROUP_PUBLISH
    from portal.haos_shared_reservation import decode_shared_group_offer
    from scripts.ltm2_fictional_next_group import capture_fictional_followup_snapshot
    from scripts.ltm2_fictional_pair_marker import negotiate_congregation_card_marker
    from distrikt.app.haos_shared_group_sender import shared_group_request
    from desktop_outbox import delivery_config

    require(publication_opt_in=="isolated-catalog-offer-v2" and callable(authorize)
            and type(actor) is VerifiedDesktopScope and actor.enabled is True and actor.invitation is None
            and type(witness_key) is bytes and len(witness_key)==32 and monotonic()<deadline)
    binding = authorize()
    require(actor.binding is not None and actor.binding.identity()==(*binding.identity()[:3],"1.0.0"))
    _,batch = decode_shared_group_offer(offer,card_pair=binding)
    outbox = store._desktop_outbox
    request = shared_group_request(batch,delivery_config(outbox.db)[0])
    snapshot = capture_fictional_followup_snapshot(store,peers,connection,credential_id,marker=marker)
    connection.sendall(CATALOG_GROUP_PUBLISH)
    _frame(connection,b"U",36,deadline,actor.account_id.encode("ascii"))
    negotiate_congregation_card_marker("desktop",connection,authorize=authorize,deadline=deadline,
                                       local_journal=outbox.verify)
    for code,raw in ((b"T",old_offer),(b"G",offer),(b"O",snapshot),(b"Q",request)):
        _frame(connection,code,MAX_SYNC,deadline,raw)
    response = _frame(connection,b"E",MAX_SYNC,deadline)
    committed = json.loads(_frame(connection,b"P",16384,deadline))
    receipt = json.loads(_frame(connection,b"R",16384,deadline))
    require(authorize()==binding)
    return request,response,committed,receipt


def adopt_operator_catalog_receipt(store,*, peers,connection,credential_id,witness_key,portal_guard,
                                    request,response,offer,receipt,marker,authorize,publication_opt_in=None):
    """Require a fresh independent role observation of the exact Portal receipt."""
    from distrikt.app.assignment_sync import _prepare_committed_exchange
    from distrikt.app.haos_shared_group_sender import adopt_shared_group_receipt
    from scripts.ltm2_fictional_pair_marker import _pointer
    from desktop_outbox import delivery_high

    require(publication_opt_in=="isolated-catalog-offer-v2"
            and type(marker) is PairMarker and marker._writer_role=="desktop"
            and callable(authorize) and marker._pair is not None
            and portal_guard["status"]=="committed"
            and marker._pair["portal"]==_pointer("portal",portal_guard)
            and receipt["proof"]["guard_db_sha256"]==portal_guard["db_sha256"]
            and receipt["proof"]["guard_revision"]==portal_guard["state"]["revision"])
    outbox = store._desktop_outbox
    with outbox.lock:
        current = outbox.verify()
        require(current["stream_sequence"]==portal_guard["state"]["watermark"]==8 and delivery_high(outbox.db)==5
                and marker.participant("desktop")("verify",None,current) is True)
        attempt = _prepare_committed_exchange(store,peers,connection,credential_id,request,
            witness_key=witness_key,shared=offer,shared_followup=True)
        if getattr(outbox,"_haos_card_marker_observation",None) != (marker,outbox._fixture_marker):
            outbox._fixture_marker = marker.participant("desktop")
        ack = adopt_shared_group_receipt(attempt,response,receipt,marker=marker,recheck=authorize)
        require(ack["contiguous_sequence"]==delivery_high(outbox.db)==8)
        return ack


from dataclasses import dataclass

_READY_SEAL = object()


@dataclass(frozen=True, repr=False)
class _CatalogIssueReady:
    seal: object
    workspace: object
    group: str
    checkpoint: tuple


def observe_catalog_issue_ready(store,*, marker,binding,portal_guard,authorize,deadline):
    """No paper permission or issue; exact two-role readiness at the first floor."""
    from hashlib import sha256
    from portal.haos_card_provision import read_card_slot
    from portal.haos_offer_catalog import OfferEntry,read_catalog_entry
    from portal.haos_pair_setup import DESKTOP
    from portal.haos_shared_reservation import decode_shared_group_offer,encode_shared_reservation
    from scripts.ltm2_fictional_pair_marker import _pointer
    from desktop_outbox import delivery_high,shared_group_offer

    require(type(marker) is PairMarker and marker._writer_role=="desktop" and callable(authorize)
            and authorize()==binding and monotonic()<deadline and store.root==DESKTOP/"card-journal"/"workspace")
    slot = read_card_slot(store.root.parent,role="desktop",binding=binding)
    outbox = store._desktop_outbox
    with outbox.lock:
        current = outbox.verify()
        require(current["stream_sequence"]==delivery_high(outbox.db)==portal_guard["state"]["watermark"]==5
                and portal_guard["status"]=="committed"
                and current["stream_id"]==slot["desktop_stream"]
                and portal_guard["state"]["desktop_stream"]==slot["desktop_stream"]
                and portal_guard["state"]["portal_stream"]==slot["portal_stream"]
                and marker._pair is not None and marker._pair["portal"]==_pointer("portal",portal_guard)
                and marker.participant("desktop")("verify",None,current) is True)
        scope,batch = decode_shared_group_offer(shared_group_offer(outbox.db,current,2),card_pair=binding)
        entry = OfferEntry(scope.card_id,scope.generation,batch["from_sequence"],batch["to_sequence"],
                           sha256(encode_shared_reservation(scope)).hexdigest())
        require("card_offer_catalog" in current)
        manifest = current["card_offer_catalog"]
        require(manifest["watermark"]==5 and manifest["format"]=="haos-card-offer-catalog-readonly-v1"
                and read_catalog_entry((entry,),stream_id=current["stream_id"],watermark=5,
                    witnessed_digest=manifest["sha256"],card_id=entry.card_id,generation=entry.generation)==entry
                and authorize()==binding and outbox.verify()==current and monotonic()<deadline)
        pointers = tuple((name,part["revision"],part["digest"]) for name,part in sorted(marker._pair.items()))
        return _CatalogIssueReady(_READY_SEAL,store.root,scope.group_id,pointers)


@dataclass(frozen=True, repr=False)
class DesktopCatalogIssueArm:
    """Trusted local startup composition; never construct from HTTP data."""
    observe: object
    issue_receipted: object

    def ready(self):
        require(callable(self.observe) and callable(self.issue_receipted))
        ready = self.observe()
        require(type(ready) is _CatalogIssueReady and ready.seal is _READY_SEAL)
        return ready

    def issue(self,ready,*,token,publisher_id,expected):
        require(self.ready()==ready and expected.group_id==ready.group)
        result = self.issue_receipted(ready,token=token,publisher_id=publisher_id,expected=expected)
        require(type(result) is dict and result.get("contiguous_sequence")==8)
        return result


def _catalog_view_name(card_id):
    from haos_normal_desktop_issue import _card_hold_name
    return "catalog-publication-"+_card_hold_name(card_id)


def record_catalog_publication(root,card_id):
    """Display-only acknowledgment; it cannot unblock or create a paper fence."""
    from haos_normal_desktop_issue import _PAPER_HOLDS_V1,_card_hold_name,_read_card_sidecar,_write_card_sidecar

    held = _read_card_sidecar(root/_PAPER_HOLDS_V1,_card_hold_name(card_id),{"card_id","handoff_id"})
    require(held is not None and held["card_id"]==card_id)
    receipt = dict(held,audience="group")
    try:
        _write_card_sidecar(root,_catalog_view_name(card_id),receipt)
    except FileExistsError:
        require(_read_card_sidecar(root,_catalog_view_name(card_id),set(receipt))==receipt)


def catalog_publication_state(root,card_id):
    from haos_normal_desktop_issue import _PAPER_HOLDS_V1,_card_hold_name,_read_card_sidecar

    held = _read_card_sidecar(root/_PAPER_HOLDS_V1,_card_hold_name(card_id),{"card_id","handoff_id"})
    if held is None or held["card_id"]!=card_id:
        return None
    record = _read_card_sidecar(root,_catalog_view_name(card_id),set(held)|{"audience"})
    return "group" if record==dict(held,audience="group") else None


def bind_provisioned_catalog_issue_arm(server,root,*, opted_in=False):
    """Normal private launcher composition; absent outside explicit fictional profile."""
    import json
    from portal.haos_offer_publish_trial import CATALOG_GROUP_PROBE
    from portal.haos_card_delivery_transport import _frame
    from portal.haos_peer_transport import read_verified_portal_pointer
    from portal.haos_version_gate import HAOSVersionGate
    from distrikt.app.haos_card_workspace import _open_haos_desktop_card_store
    from distrikt.app.haos_peer_registry import HAOSDesktopPeerRegistry
    from distrikt.app.haos_reviewed_card_sender import _run_pending_exchange
    from haos_publisher_approvals import DesktopPublisherApprovals
    from desktop_outbox import shared_group_offer

    profile,accounts = server.store,server.accounts
    from haos_normal_desktop_issue import _fictional_source

    require(type(opted_in) is bool)
    if not opted_in or not _fictional_source(profile,root):
        return
    journal = DesktopPublisherApprovals(root)
    opt = "isolated-catalog-offer-v2"

    def run(*, ready=None,token=None,publisher_id=None,expected=None,provision=False):
        issue = ready is not None
        if issue:
            gate = HAOSVersionGate.load(root,role="desktop")
            with server.portal_probe_lock:
                portal_pointer = read_verified_portal_pointer()
            account_pointer = journal.pointer()

        def guarded(connection,*,peers,credential_id,witness_key,deadline):
            connection.sendall(CATALOG_GROUP_PROBE)
            _frame(connection,b"M",1,deadline,b"2" if provision else (b"1" if issue else b"0"))
            with _open_haos_desktop_card_store(connection,peers=peers,credential_id=credential_id,
                                               deadline=deadline) as store:
                link,registry,cid,authorize,compare,marker = store._haos_card_exchange
                require((link,registry,cid)==(connection,peers,credential_id))
                binding = authorize()
                portal_guard = json.loads(_frame(connection,b"P",16384,deadline))
                if provision:
                    from haos_normal_desktop_issue import _PAPER_HOLDS_V1,_mirror_legacy_paper_fence
                    from haos_offer_catalog_state import CATALOG_V1,migrate_group_offer_catalog

                    migrate_group_offer_catalog(store,marker=marker,opt_in=CATALOG_V1,deadline=deadline)
                    _mirror_legacy_paper_fence(root,opt_in=_PAPER_HOLDS_V1)
                    _frame(connection,b"A",1,deadline,b"1")
                    marker = compare()
                observed = observe_catalog_issue_ready(store,marker=marker,binding=binding,
                    portal_guard=portal_guard,authorize=authorize,deadline=deadline)
                if not issue:
                    return observed
                require(observed==ready and expected.group_id==observed.group)
                paired = HAOSDesktopPeerRegistry()
                account_binding = paired.binding(paired.transport_credential())
                account_binding = Binding(*(getattr(account_binding,k) for k in Binding.__dataclass_fields__)).checked()
                with journal.checked_live_card_target(profile,accounts,token,publisher_id=publisher_id,
                        gate=gate,portal_pointer=portal_pointer,deadline=deadline) as (access,recheck):
                    actor = VerifiedDesktopScope(access.account_id,access.publisher_id,access.group_id,
                        access.revision,access.enabled,binding.portal_id,binding.epoch_id,account_pointer,
                        binding=account_binding)
                    recheck()
                require(journal.pointer()==account_pointer)
                old_offer = shared_group_offer(store.db,store._desktop_outbox.verify(),2)
                offer = stage_operator_catalog_group(store,profile,accounts,journal,token,marker=marker,
                    binding=binding,peers=peers,connection=connection,credential_id=credential_id,
                    expected=expected,publisher_id=publisher_id,gate=gate,portal_pointer=portal_pointer,
                    deadline=deadline,paper_removed=True,peer_scope=actor,publication_opt_in=opt)
                request,response,committed,receipt = send_operator_catalog_draft(store,peers=peers,
                    connection=connection,credential_id=credential_id,witness_key=witness_key,marker=marker,
                    old_offer=old_offer,offer=offer,actor=actor,authorize=authorize,deadline=deadline,
                    publication_opt_in=opt)
                return adopt_operator_catalog_receipt(store,peers=peers,connection=connection,
                    credential_id=credential_id,witness_key=witness_key,portal_guard=committed,
                    request=request,response=response,offer=offer,receipt=receipt,marker=compare(),
                    authorize=authorize,publication_opt_in=opt)
        return _run_pending_exchange(guarded,deadline=monotonic()+7)

    server.haos_catalog_issue_arm = DesktopCatalogIssueArm(
        lambda:run(), lambda ready,**args:run(ready=ready,**args))

    def prepare_catalog_without_new_hold():
        try:
            return run(provision=True)
        except (OSError,ValueError,TypeError,RuntimeError):
            return None

    server.haos_catalog_prepare = prepare_catalog_without_new_hold
