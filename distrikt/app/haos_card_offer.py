"""Desktop preflight and reviewed reservation for the private beta card path."""
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timezone
import json
from uuid import UUID

from haos_publisher_approvals import DesktopPublisherApprovals
from portal.access_policy import require


@dataclass(frozen=True)
class CardOfferCandidate:
    card_id: str
    account_id: str
    publisher_id: str
    group_id: str
    workspace_revision: str


def _eligible_card(store, card_id):
    require(type(card_id) is str and len(card_id) in (32, 36))
    try:
        internal_id = UUID(card_id)
    except ValueError:
        require(False)
    require(card_id in (internal_id.hex, str(internal_id)))
    card = store.get("cards", card_id)
    require(card is not None and not card.get("planned") and not card.get("archived")
            and card.get("in_folder") is not True and store.active_loan(card_id) is None)
    outbox = store._desktop_outbox
    if outbox is None:
        return None
    outbox.assert_readable()
    row = outbox.db.execute("SELECT ownership, card_revision FROM main.d20_cards WHERE local_id=?",
                            (card_id,)).fetchone()
    require(row is not None and row[0] == "desktop")
    return row[1]


def inspect_card_offer(store, accounts, journal, token, *, card_id, publisher_id):
    """Refuse invalid cards or unapproved recipients before starting transfer."""
    require(type(journal) is DesktopPublisherApprovals)
    with journal.checked_card_target(store, accounts, token, publisher_id=publisher_id) as target:
        _eligible_card(store, card_id)
        return CardOfferCandidate(card_id, *target, store.revision)


@dataclass(frozen=True, repr=False)
class PlannedPortalCardObservation:
    """Local read evidence only; never accepted by an issue route."""
    candidate: CardOfferCandidate
    account_revision: int


def observe_live_planned_card(store, accounts, journal, token, *, card_id, publisher_id,
                              gate, portal_pointer, deadline):
    """Inspect an existing planned card and independently witnessed member.

    The caller supplies the authenticated server-side V1 pointer, not a
    browser value. No reservation, UI permit, paper hold or V2 publication
    right follows from this observation.
    """
    from haos_normal_desktop_issue import _paper_fence, _planned_portal_cards

    require(type(journal) is DesktopPublisherApprovals)
    with journal.checked_live_card_target(store, accounts, token, publisher_id=publisher_id,
            gate=gate, portal_pointer=portal_pointer, deadline=deadline) as (recipient, recheck):
        _eligible_card(store, card_id)
        card = store.require("cards", card_id)
        config = store.require("settings", "config")
        require(card_id in _planned_portal_cards(config)
                and not card.get("haos_portal_hold")
                and not _paper_fence(journal.root, card_id))
        candidate = CardOfferCandidate(card_id, recipient.account_id, recipient.publisher_id,
                                       recipient.group_id, store.revision)
        recheck()
        return PlannedPortalCardObservation(candidate, recipient.revision)


@contextmanager
def checked_card_offer_writer(store, accounts, journal, token, *, publisher_id, expected, paper_removed):
    """Hold the selected card/recipient stable inside the existing D20 writer.

    The caller must implement a recipient-bound reservation under this
    transaction. Do not send the ordinary shared-pool V2 grant for this
    operation; it has no recipient. No reservation or network call here.
    """
    require(type(journal) is DesktopPublisherApprovals and type(expected) is CardOfferCandidate
            and paper_removed is True)
    with journal.checked_card_target(store, accounts, token, publisher_id=publisher_id) as target:
        require(expected == CardOfferCandidate(expected.card_id, *target, store.revision))
        # Perform expected denials before preparing the independent writer.
        require(_eligible_card(store, expected.card_id) is not None)
        with store.transaction():
            card_revision = _eligible_card(store, expected.card_id)
            require(type(card_revision) is int and card_revision > 0)
            yield card_revision


def reserve_reviewed_card_offer(store, accounts, journal, token, *, publisher_id, expected, paper_removed,
                                gate, portal_pointer, deadline, _normal_haos=False):
    """Freeze a current, acknowledged recipient and one explicitly reviewed card.

    This is the local Desktop write, not delivery. It is not a browser route.
    Never accept an authorization revision or peer identity from a UI request.
    """
    from desktop_directory import read_delivered_account_scope
    from desktop_outbox import targeted_enabled

    require(type(journal) is DesktopPublisherApprovals and type(expected) is CardOfferCandidate
            and paper_removed is True)
    with journal.checked_live_card_target(store,accounts,token,publisher_id=publisher_id,
            gate=gate,portal_pointer=portal_pointer,deadline=deadline) as (recipient,recheck):
        target = (recipient.account_id,recipient.publisher_id,recipient.group_id)
        require(expected == CardOfferCandidate(expected.card_id,*target,store.revision))
        outbox = store._desktop_outbox
        require(outbox is not None and targeted_enabled(store.db))
        card_revision = _eligible_card(store,expected.card_id)
        require(type(card_revision) is int and card_revision > 0)
        # Card journal grants have their own revisions; compare the exact
        # acknowledged grant, not the revision counter of Portal login.
        scope = read_delivered_account_scope(store,account_id=target[0],publisher_id=target[1],
            group_id=target[2],role="publisher",revision=None if _normal_haos else recipient.revision,
            _normal_haos=_normal_haos)
        document = json.loads(scope.event)["payload"]
        expires = datetime.fromisoformat(document["expires_at"].replace("Z","+00:00"))
        recheck()
        with store.transaction():
            require(_eligible_card(store,expected.card_id) == card_revision
                    and datetime.now(timezone.utc) < expires)
            reserve = (outbox.stage_reviewed_haos_assignment if _normal_haos
                       else outbox.stage_targeted_assignment)
            reserve(store,expected,expected_revision=card_revision,
                    paper_removed=True,authorization_revision=document["auth_revision"])
            recheck()
            require(datetime.now(timezone.utc) < expires)
    return "awaiting_receipt"


def reserve_normal_haos_card_offer(store, accounts, journal, token, *, publisher_id, expected, paper_removed,
                                   gate, portal_pointer, deadline):
    """Apply the existing reviewed action using actual Desktop card material."""
    return reserve_reviewed_card_offer(store,accounts,journal,token,publisher_id=publisher_id,
        expected=expected,paper_removed=paper_removed,gate=gate,portal_pointer=portal_pointer,
        deadline=deadline,_normal_haos=True)


def _desktop_issuance_proposal(observation, *, binding, desktop_floor, portal_floor,
                                reviewed_portal_admin_sha256):
    """Canonical proposal only; it is not proof of a Desktop review."""
    import re
    from portal.beta_data_version import _pointer
    from portal.card_assignments import _pack
    from portal.peer_pairing import Binding

    require(type(observation) is PlannedPortalCardObservation and type(binding) is Binding
            and binding.checked().contract_version=="2.0.0"
            and _pointer(desktop_floor) and _pointer(portal_floor)
            and type(reviewed_portal_admin_sha256) is str
            and re.fullmatch(r"[0-9a-f]{64}",reviewed_portal_admin_sha256) is not None)
    return _pack(dict(kind="haos-desktop-catalog-issuance-proposal-v1",
                 binding=vars(binding),candidate=vars(observation.candidate),
                 approval_revision=observation.account_revision,desktop_ack8=desktop_floor,
                 portal_ack8=portal_floor,portal_admin_sha256=reviewed_portal_admin_sha256))


def _verify_reciprocal_issuance_review(proposal, receipt, public_key):
    """Check byte-exact proposal/scope and the separately reviewed public pin."""
    from hashlib import sha256
    from cryptography.exceptions import InvalidSignature
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
    from portal.card_assignments import _pack
    from portal.haos_deployment import _unique
    from portal.haos_offer_expand import _ISSUE_REVIEW_KIND

    require(type(proposal) is bytes and 0<len(proposal)<=4096
            and type(receipt) is bytes and 0<len(receipt)<=4096
            and type(public_key) is bytes and len(public_key)==32)
    draft = json.loads(proposal,object_pairs_hook=_unique)
    require(type(draft) is dict and _pack(draft)==proposal
            and set(draft)=={"kind","binding","candidate","approval_revision",
                             "desktop_ack8","portal_ack8","portal_admin_sha256"}
            and draft["kind"]=="haos-desktop-catalog-issuance-proposal-v1"
            and sha256(public_key).hexdigest()==draft["portal_admin_sha256"])
    portal = json.loads(receipt,object_pairs_hook=_unique)
    selected = draft["candidate"]
    expected = dict(kind=_ISSUE_REVIEW_KIND,role="portal",phase="local-review-only",
                     binding=draft["binding"],approval_revision=draft["approval_revision"],
                     desktop_proposal_sha256=sha256(proposal).hexdigest(),
                     portal_ack8=draft["portal_ack8"],
                     **{name:selected[name] for name in ("account_id","publisher_id","group_id")})
    require(type(portal) is dict and set(portal)=={"body","signature"} and _pack(portal)==receipt
            and type(portal["signature"]) is str and len(portal["signature"])==128
            and _pack(portal["body"])==_pack(expected))
    try:
        Ed25519PublicKey.from_public_bytes(public_key).verify(bytes.fromhex(portal["signature"]),_pack(expected))
    except (InvalidSignature,ValueError):
        require(False)
    return dict(kind="haos-desktop-catalog-issuance-review-v1",role="desktop",
                phase="paired-review-only",proposal=draft,portal_review=portal,
                portal_admin_public=public_key.hex())


def review_reciprocal_catalog_issuance(store, accounts, journal, token, *, card_store, card_id,
        publisher_id, gate, portal_pointer, deadline, reviewed_proposal, portal_review,
        portal_admin_public, reviewed_portal_admin_sha256, confirm_local_review=False):
    """Explicit Desktop operator review only; do not mount as a member route.

    The OS-local controller must show/confirm the trusted Portal admin
    fingerprint separately before calling. The public key is not a login or
    pairing credential. Neither the review nor these inputs can issue a card.
    """
    from hashlib import sha256
    from time import monotonic
    from desktop_outbox import delivery_high
    from portal.card_assignments import _pack
    from portal.haos_pair_setup import DESKTOP, _save
    from portal.storage import _private
    from scripts.ltm2_fictional_pair_marker import PairMarker, _pointer
    from distrikt.app.store import Store

    require(confirm_local_review is True and type(card_store) is Store
            and type(journal) is DesktopPublisherApprovals and journal.root==DESKTOP
            and card_store.root==DESKTOP/"card-journal"/"workspace" and monotonic()<deadline)
    exchange = getattr(card_store,"_haos_card_exchange",None)
    require(type(exchange) is tuple and len(exchange)==6)
    _,_,_,authorize,compare,previous = exchange
    require(type(previous) is PairMarker)
    binding = authorize()
    marker = compare()
    observed = observe_live_planned_card(store,accounts,journal,token,card_id=card_id,
                              publisher_id=publisher_id,gate=gate,portal_pointer=portal_pointer,deadline=deadline)
    current = card_store._desktop_outbox.verify()
    require(type(marker) is PairMarker and marker._pair==previous._pair
            and marker._pair["desktop"]==_pointer("desktop",current)
            and (current["installation_id"],current["peer_id"],current["security_epoch_id"])
                ==binding.identity()[:3]
            and current["stream_sequence"]==delivery_high(card_store.db)==8)
    proposal = _desktop_issuance_proposal(observed,binding=binding,desktop_floor=marker._pair["desktop"],
                 portal_floor=marker._pair["portal"],reviewed_portal_admin_sha256=reviewed_portal_admin_sha256)
    require(type(reviewed_proposal) is bytes and reviewed_proposal==proposal)
    result = _verify_reciprocal_issuance_review(proposal,portal_review,portal_admin_public)
    require(authorize()==binding and card_store._desktop_outbox.verify()==current and monotonic()<deadline)
    path = DESKTOP/"catalog-issuance-paired-review-v1.json"
    raw = _pack(result)
    _save(path,raw)
    _private(path)
    with path.open("rb") as source:
        require(source.read(len(raw)+1)==raw)
    return sha256(raw).hexdigest()


def receive_paired_issuance_review_public_pin(card_store, *, deadline):
    """Display material only from the exact authenticated paired setup link."""
    from hashlib import sha256
    from desktop_outbox import delivery_high
    from distrikt.app.store import Store
    from portal.card_assignments import _pack
    from portal.haos_card_delivery_transport import _frame
    from portal.haos_deployment import _unique
    from scripts.ltm2_fictional_pair_marker import PairMarker, _pointer

    require(type(card_store) is Store)
    exchange = getattr(card_store,"_haos_card_exchange",None)
    require(type(exchange) is tuple and len(exchange)==6)
    link,_,_,authorize,_,marker = exchange
    require(type(marker) is PairMarker)
    binding = authorize()
    state = card_store._desktop_outbox.verify()
    require(state["stream_sequence"]==delivery_high(card_store.db)==8
            and _pointer("desktop",state)==marker._pair["desktop"])
    raw = _frame(link,b"J",1024,deadline)
    value = json.loads(raw,object_pairs_hook=_unique)
    require(type(value) is dict and set(value)=={"kind","binding","portal_ack8","admin_public","fingerprint"}
            and _pack(value)==raw and value["kind"]=="haos-catalog-review-public-pin-v1"
            and value["binding"]==vars(binding) and value["portal_ack8"]==marker._pair["portal"]
            and type(value["admin_public"]) is str and len(value["admin_public"])==64)
    public = bytes.fromhex(value["admin_public"])
    require(len(public)==32 and value["fingerprint"]==sha256(public).hexdigest()
            and authorize()==binding and card_store._desktop_outbox.verify()==state)
    return public,value["fingerprint"]


_SETUP_REVIEW_SEAL = object()


@dataclass(frozen=True, repr=False)
class CatalogSetupOperatorPreview:
    seal: object
    candidate: CardOfferCandidate
    fingerprint: str
    proposal: bytes
    expires: float


def capture_catalog_setup_operator_preview(card_store, profile, accounts, journal, token, *,
                                          card_id, publisher_id, gate, portal_pointer, deadline):
    """Bind one read-only display to a current trusted normal peer exchange."""
    from time import monotonic

    _,pin = receive_paired_issuance_review_public_pin(card_store,deadline=deadline)
    _,_,_,authorize,_,marker = card_store._haos_card_exchange
    binding = authorize()
    observed = observe_live_planned_card(profile,accounts,journal,token,card_id=card_id,
                       publisher_id=publisher_id,gate=gate,portal_pointer=portal_pointer,deadline=deadline)
    proposal = _desktop_issuance_proposal(observed,binding=binding,
                   desktop_floor=marker._pair["desktop"],portal_floor=marker._pair["portal"],
                   reviewed_portal_admin_sha256=pin)
    require(authorize()==binding and monotonic()<deadline)
    return CatalogSetupOperatorPreview(_SETUP_REVIEW_SEAL,observed.candidate,pin,proposal,deadline)


def catalog_setup_preview_for_operator(server, journal, token, request, *, _capture=None):
    """Dispatch from card-preview without minting any confirmation/issue token."""
    from hashlib import sha256
    from time import monotonic
    from haos_normal_desktop_issue import _CARD_PLAN_RIGHTS, _paper_fence, _planned_portal_cards

    require(type(request) is dict and set(request)=={"card_id","publisher_id","catalog_review"}
            and request["catalog_review"] is True)
    probe = getattr(server,"haos_catalog_setup_review_probe",None)
    require(callable(probe) and type(journal) is DesktopPublisherApprovals)
    profile,accounts = server.store,server.accounts
    selection = dict(card_id=request["card_id"],publisher_id=request["publisher_id"])
    with accounts.authorized_session(token) as operator:
        require(not operator["desk_only"] and set(_CARD_PLAN_RIGHTS)<=operator["permissions"])
        selected = inspect_card_offer(profile,accounts,journal,token,**selection)
    preview = probe(token,**selection)
    require(type(preview) is CatalogSetupOperatorPreview and preview.seal is _SETUP_REVIEW_SEAL
            and preview.candidate==selected and monotonic()<preview.expires)
    with accounts.authorized_session(token) as operator:
        require(not operator["desk_only"] and set(_CARD_PLAN_RIGHTS)<=operator["permissions"])
        require(inspect_card_offer(profile,accounts,journal,token,**selection)==selected)
        with profile.lock:
            require(profile.revision==selected.workspace_revision and monotonic()<preview.expires
                    and selected.card_id in _planned_portal_cards(profile.require("settings","config"))
                    and not _paper_fence(journal.root,selected.card_id))
            card = profile.require("cards",selected.card_id)
            publisher = profile.require("publishers",request["publisher_id"])
            require(not card.get("haos_portal_hold"))
            if _capture is not None:
                _capture(preview,operator["id"])
            return dict(status="review_only",card=card["number"],publisher=publisher["name"],
                        group=publisher["group"],portal_admin_fingerprint=preview.fingerprint,
                        proposal_sha256=sha256(preview.proposal).hexdigest())


def bind_shared_catalog_group_review(previews):
    """A new Desktop-local review, never a private issuance grant."""
    from time import monotonic

    require(type(previews) is tuple and len(previews)==2 and all(
        type(item) is CatalogSetupOperatorPreview and item.seal is _SETUP_REVIEW_SEAL
        and monotonic()<item.expires for item in previews))
    first,second = previews
    a,b = first.candidate,second.candidate
    left,right = (json.loads(item.proposal) for item in previews)
    common = ("binding","desktop_ack8","portal_ack8","portal_admin_sha256")
    require(all(left[k]==right[k] for k in common)
            and first.fingerprint==second.fingerprint==left["portal_admin_sha256"]
            and left["candidate"]==vars(a) and right["candidate"]==vars(b)
            and (a.card_id,a.group_id,a.workspace_revision)==(b.card_id,b.group_id,b.workspace_revision)
            and a.account_id!=b.account_id and a.publisher_id!=b.publisher_id)
    return dict(kind="haos-desktop-shared-catalog-review-v1",phase="review-only",
                card_id=a.card_id,group_id=a.group_id,workspace_revision=a.workspace_revision,
                checked_members=sorted((dict(candidate=row["candidate"],approval_revision=row["approval_revision"])
                                        for row in (left,right)),key=lambda row:row["candidate"]["account_id"]),
                **{k:left[k] for k in common})


def verify_paired_shared_catalog_group_review(proposal, result):
    """Verify the exact signed review receipt before claiming paired success."""
    import re
    from hashlib import sha256
    from cryptography.exceptions import InvalidSignature
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
    from portal.card_assignments import _pack
    from portal.haos_offer_expand import _shared_group_review_members

    _shared_group_review_members(proposal)
    digest = sha256(_pack(proposal)).hexdigest()
    require(type(result) is dict and set(result)=={"status","proposal_sha256","shared_review_receipt","portal_admin_public"}
            and result["status"]=="recorded" and result["proposal_sha256"]==digest)
    key = result["portal_admin_public"]
    receipt = result["shared_review_receipt"]
    require(type(key) is str and re.fullmatch("[0-9a-f]{64}",key) is not None
            and sha256(bytes.fromhex(key)).hexdigest()==proposal["portal_admin_sha256"]
            and type(receipt) is dict and set(receipt)=={"body","signature"}
            and type(receipt["signature"]) is str and re.fullmatch("[0-9a-f]{128}",receipt["signature"]) is not None)
    body = dict(kind="haos-portal-shared-catalog-review-v1",role="portal",phase="review-only",
                desktop_proposal_sha256=digest,proposal=proposal)
    require(_pack(receipt["body"])==_pack(body))
    try:
        Ed25519PublicKey.from_public_bytes(bytes.fromhex(key)).verify(bytes.fromhex(receipt["signature"]),_pack(body))
    except InvalidSignature:
        require(False)
    return dict(kind="haos-desktop-paired-shared-catalog-review-v1",role="desktop",phase="review-only",
                receipt=receipt,portal_admin_public=key)


def probe_normal_catalog_setup_preview(server, journal, token, *, card_id, publisher_id):
    """Read-only preview over the installed pair; no rehearsal mode or new key."""
    from time import monotonic
    from distrikt.app.haos_card_workspace import _authorize_haos_desktop_card_peer, _open_authorized_card_slot
    from distrikt.app.haos_reviewed_card_sender import _run_pending_exchange
    from portal.haos_offer_expand import CATALOG_REVIEW_PUBLIC_PIN
    from portal.haos_pair_setup import DESKTOP
    from portal.haos_peer_transport import read_verified_portal_pointer
    from portal.haos_version_gate import HAOSVersionGate, VersionPointer

    require(type(journal) is DesktopPublisherApprovals and journal.root==DESKTOP)
    gate = HAOSVersionGate.load(journal.root,role="desktop")
    with server.portal_probe_lock:
        portal_pointer = read_verified_portal_pointer()
    require(type(portal_pointer) is VersionPointer and portal_pointer.role=="portal")

    def exchange(link,*,peers,credential_id,witness_key,deadline):
        binding,authorize,deadline = _authorize_haos_desktop_card_peer(link,peers=peers,
                                                    credential_id=credential_id,deadline=deadline)
        link.settimeout(deadline-monotonic())
        link.sendall(CATALOG_REVIEW_PUBLIC_PIN)
        with _open_authorized_card_slot(link,peers=peers,credential_id=credential_id,binding=binding,
                   authorize=authorize,deadline=deadline,v3_issue_account=None) as guarded:
            return capture_catalog_setup_operator_preview(guarded,server.store,server.accounts,journal,
                   token,card_id=card_id,publisher_id=publisher_id,gate=gate,
                   portal_pointer=portal_pointer,deadline=deadline)

    return _run_pending_exchange(exchange,deadline=monotonic()+7)


def adopt_normal_catalog_setup_review(server, journal, token, *, selection, preview, actor):
    """Import only the signed review of the exact locally confirmed proposal."""
    import os
    from time import monotonic
    from distrikt.app.haos_card_workspace import _authorize_haos_desktop_card_peer, _open_authorized_card_slot
    from distrikt.app.haos_reviewed_card_sender import _run_pending_exchange
    from haos_normal_desktop_issue import _CARD_PLAN_RIGHTS
    from portal.card_assignments import _pack
    from portal.haos_offer_expand import CATALOG_ADOPT_REVIEW
    from portal.haos_pair_setup import DESKTOP
    from portal.haos_peer_transport import read_verified_portal_pointer
    from portal.haos_version_gate import HAOSVersionGate, VersionPointer
    from portal.storage import _private

    require(type(journal) is DesktopPublisherApprovals and journal.root==DESKTOP
            and type(preview) is CatalogSetupOperatorPreview and preview.seal is _SETUP_REVIEW_SEAL)
    expected = _pack(dict(kind="haos-desktop-catalog-local-consent-v1",role="desktop",
                         phase="local-review-only",operator_id=actor,proposal=json.loads(preview.proposal)))
    path = DESKTOP/"catalog-issuance-local-consent-v1.json"
    gate = HAOSVersionGate.load(DESKTOP,role="desktop")
    with server.portal_probe_lock:
        pointer = read_verified_portal_pointer()
    require(type(pointer) is VersionPointer and pointer.role=="portal")
    picked = dict(card_id=selection["card_id"],publisher_id=selection["publisher_id"])

    def exchange(link,*,peers,credential_id,witness_key,deadline):
        binding,authorize,deadline = _authorize_haos_desktop_card_peer(
            link,peers=peers,credential_id=credential_id,deadline=deadline)
        link.settimeout(deadline-monotonic())
        link.sendall(CATALOG_ADOPT_REVIEW)
        with _open_authorized_card_slot(link,peers=peers,credential_id=credential_id,binding=binding,
                   authorize=authorize,deadline=deadline,v3_issue_account=None) as guarded:
            review = read_confirmed_catalog_review(guarded,reviewed_proposal=preview.proposal,
                            reviewed_public_pin=preview.fingerprint,deadline=deadline)
            require(review is not None)
            with server.accounts.authorized_session(token) as operator:
                require(operator["id"]==actor and not operator["desk_only"]
                        and set(_CARD_PLAN_RIGHTS)<=operator["permissions"])
                _private(path)
                with os.fdopen(os.open(path,os.O_RDONLY|os.O_NOFOLLOW),"rb") as source:
                    require(source.read(len(expected)+1)==expected)
            return review_reciprocal_catalog_issuance(server.store,server.accounts,journal,token,
                      card_store=guarded,gate=gate,portal_pointer=pointer,deadline=deadline,
                      reviewed_proposal=preview.proposal,portal_review=review[0],portal_admin_public=review[1],
                      reviewed_portal_admin_sha256=preview.fingerprint,confirm_local_review=True,**picked)

    return _run_pending_exchange(exchange,deadline=monotonic()+7)


def read_confirmed_catalog_review(card_store, *, reviewed_proposal, reviewed_public_pin, deadline):
    """Read an existing peer receipt; no sign/create/issue authority is returned."""
    from hashlib import sha256
    from portal.haos_card_delivery_transport import _frame

    require(type(reviewed_proposal) is bytes and 0<len(reviewed_proposal)<=4096)
    public,pin = receive_paired_issuance_review_public_pin(card_store,deadline=deadline)
    require(pin==reviewed_public_pin)
    link,_,_,authorize,_,_ = card_store._haos_card_exchange
    binding = authorize()
    _frame(link,b"D",64,deadline,sha256(reviewed_proposal).hexdigest().encode("ascii"))
    raw = _frame(link,b"R",4096,deadline)
    require(authorize()==binding)
    if raw==b"0":
        return None
    _verify_reciprocal_issuance_review(reviewed_proposal,raw,public)
    return raw,public


_REVIEWED_CATALOG_STAGE_SEAL = object()


@dataclass(frozen=True, repr=False)
class ReviewedCatalogStagePreflight:
    """Fresh same-link evidence for the one selected pending offer."""
    candidate: CardOfferCandidate
    proposal_sha256: str
    portal_receipt_sha256: str
    _seal: object
    _card_store: object
    _profile: object
    _token: str
    _draft: bytes
    _expires: float
    _attempt: object


def _check_reviewed_stage(value, *, store, profile, token, expected, deadline):
    from time import monotonic

    require(type(value) is ReviewedCatalogStagePreflight and value._seal is _REVIEWED_CATALOG_STAGE_SEAL
            and value._card_store is store and value._profile is profile and value._token==token
            and value.candidate==expected and monotonic()<deadline<=value._expires)
    return value


def _read_owned_catalog_review(root, name, *, limit=8192):
    import os
    from portal.card_assignments import _pack
    from portal.haos_deployment import _unique
    from portal.storage import _private, _safe_ancestors

    _safe_ancestors(root)
    _private(root,directory=True)
    path = root/name
    require(os.path.lexists(path))
    _private(path)
    with os.fdopen(os.open(path,os.O_RDONLY|os.O_NOFOLLOW),"rb") as source:
        raw = source.read(limit+1)
    require(0<len(raw)<=limit)
    value = json.loads(raw,object_pairs_hook=_unique)
    require(type(value) is dict and _pack(value)==raw)
    return value


def observe_reviewed_catalog_stage(card_store, profile, accounts, journal, token, *,
        card_id, publisher_id, gate, portal_pointer, deadline, paper_removed=False):
    """Fail-closed normal stage prerequisite; no mutation or retry.

    The caller must have opened the exact authorized card slot on the current
    receipt-only peer command. The required next phase must independently
    recover ACK11 before this preflight can ever be used to admit a write.
    """
    from threading import Lock

    require(paper_removed is True)
    observed,draft,proposal_sha,receipt_sha = _check_reviewed_catalog_selection(card_store,
        profile,accounts,journal,token,card_id=card_id,publisher_id=publisher_id,gate=gate,
        portal_pointer=portal_pointer,deadline=deadline)
    return ReviewedCatalogStagePreflight(observed.candidate,proposal_sha,receipt_sha,
        _REVIEWED_CATALOG_STAGE_SEAL,card_store,profile,token,draft,deadline,Lock())


@dataclass(frozen=True, repr=False)
class ReviewedCatalogSelection:
    """A read-only reviewed selection, never accepted by the issue writer."""
    candidate: CardOfferCandidate
    proposal_sha256: str
    portal_receipt_sha256: str


def inspect_reviewed_catalog_selection(card_store, profile, accounts, journal, token, *,
        card_id, publisher_id, gate, portal_pointer, deadline):
    """Re-read both owner reviews for an exact selected card without arming paper."""
    observed,_,proposal_sha,receipt_sha = _check_reviewed_catalog_selection(card_store,
        profile,accounts,journal,token,card_id=card_id,publisher_id=publisher_id,gate=gate,
        portal_pointer=portal_pointer,deadline=deadline)
    return ReviewedCatalogSelection(observed.candidate,proposal_sha,receipt_sha)


def observe_shared_reviewed_catalog_stage(card_store,profile,accounts,journal,token,*, card_id,
                 local_publishers, gate, portal_pointer, deadline, paper_removed, readonly=False):
    """Seal exact two-member review for the already authenticated shared writer."""
    from hashlib import sha256
    from threading import Lock
    from time import monotonic
    from distrikt.app.store import Store
    from desktop_outbox import delivery_high
    from haos_normal_desktop_issue import _CARD_PLAN_RIGHTS
    from portal.card_assignments import _pack
    from portal.haos_card_delivery_transport import _frame
    from portal.haos_pair_setup import DESKTOP
    from scripts.ltm2_fictional_pair_marker import PairMarker,_pointer

    require(type(readonly) is bool and (paper_removed is False if readonly else paper_removed is True)
            and type(card_store) is Store
            and card_store.root==DESKTOP/"card-journal"/"workspace"
            and type(journal) is DesktopPublisherApprovals and journal.root==DESKTOP
            and type(local_publishers) is tuple and len(local_publishers)==2 and len(set(local_publishers))==2)
    consent = _read_owned_catalog_review(DESKTOP,"catalog-shared-group-review-v1.json")
    paired = _read_owned_catalog_review(DESKTOP,"catalog-shared-group-paired-review-v1.json")
    link,_,_,authorize,_,marker = card_store._haos_card_exchange
    binding = authorize()
    state = card_store._desktop_outbox.verify()
    require(type(marker) is PairMarker and monotonic()<deadline and card_id==consent["card_id"]
            and state["stream_sequence"]==delivery_high(card_store.db)==8
            and marker._pair["desktop"]==_pointer("desktop",state)
            and consent["role"]=="desktop" and consent["phase"]=="review-only")
    draft = {k:v for k,v in consent.items() if k not in {"role","operator_id"}}
    require(draft["binding"]==vars(binding)
            and (draft["desktop_ack8"],draft["portal_ack8"])==(marker._pair["desktop"],marker._pair["portal"]))

    def recheck():
        with accounts.authorized_session(token) as user:
            require(user["id"]==consent["operator_id"] and not user["desk_only"]
                    and set(_CARD_PLAN_RIGHTS)<=user["permissions"])
        current = tuple(observe_live_planned_card(profile,accounts,journal,token,card_id=card_id,
                        publisher_id=local_publisher,gate=gate,portal_pointer=portal_pointer,deadline=deadline)
                        for local_publisher in local_publishers)
        members = [dict(candidate=vars(row.candidate),approval_revision=row.account_revision) for row in current]
        require(sorted(members,key=lambda row:row["candidate"]["account_id"])==draft["checked_members"]
                and authorize()==binding and card_store._desktop_outbox.verify()==state and monotonic()<deadline)
        return current[0].candidate

    chosen = recheck()
    wire = _frame(link,b"H",8192,deadline)
    require(wire==_pack(paired["receipt"]))
    raw = _pack(draft)
    digest = sha256(raw).hexdigest()
    result = dict(status="recorded",proposal_sha256=digest,shared_review_receipt=paired["receipt"],
                  portal_admin_public=paired["portal_admin_public"])
    require(verify_paired_shared_catalog_group_review(draft,result)==paired and chosen==recheck())
    if readonly:
        return ReviewedCatalogSelection(chosen,digest,sha256(wire).hexdigest())
    return ReviewedCatalogStagePreflight(chosen,digest,sha256(wire).hexdigest(),
        _REVIEWED_CATALOG_STAGE_SEAL,card_store,profile,token,raw,deadline,Lock())


def _check_reviewed_catalog_selection(card_store, profile, accounts, journal, token, *,
        card_id, publisher_id, gate, portal_pointer, deadline):
    from hashlib import sha256
    from time import monotonic
    from desktop_outbox import delivery_high
    from distrikt.app.store import Store
    from haos_normal_desktop_issue import _CARD_PLAN_RIGHTS
    from portal.card_assignments import _pack
    from portal.haos_pair_setup import DESKTOP
    from scripts.ltm2_fictional_pair_marker import PairMarker, _pointer

    require(type(card_store) is Store
            and card_store.root==DESKTOP/"card-journal"/"workspace"
            and type(journal) is DesktopPublisherApprovals and journal.root==DESKTOP
            and monotonic()<deadline)
    consent_name = "catalog-issuance-local-consent-v1.json"
    review_name = "catalog-issuance-paired-review-v1.json"
    consent = _read_owned_catalog_review(DESKTOP,consent_name)
    saved = _read_owned_catalog_review(DESKTOP,review_name)
    require(set(consent)=={"kind","role","phase","operator_id","proposal"}
            and consent["kind"]=="haos-desktop-catalog-local-consent-v1"
            and consent["role"]=="desktop" and consent["phase"]=="local-review-only"
            and saved.get("proposal")==consent["proposal"])
    exchange = getattr(card_store,"_haos_card_exchange",None)
    require(type(exchange) is tuple and len(exchange)==6)
    _,_,_,authorize,_,marker = exchange
    require(type(marker) is PairMarker)
    binding = authorize()
    current = card_store._desktop_outbox.verify()
    require(current["stream_sequence"]==delivery_high(card_store.db)==8
            and marker._pair["desktop"]==_pointer("desktop",current))
    selection = dict(card_id=card_id,publisher_id=publisher_id,gate=gate,
                     portal_pointer=portal_pointer,deadline=deadline)
    with accounts.authorized_session(token) as operator:
        require(operator["id"]==consent["operator_id"] and not operator["desk_only"]
                and set(_CARD_PLAN_RIGHTS)<=operator["permissions"])
        observed = observe_live_planned_card(profile,accounts,journal,token,**selection)
    draft = _desktop_issuance_proposal(observed,binding=binding,desktop_floor=marker._pair["desktop"],
                portal_floor=marker._pair["portal"],
                reviewed_portal_admin_sha256=consent["proposal"].get("portal_admin_sha256"))
    require(_pack(consent["proposal"])==draft)
    peer = read_confirmed_catalog_review(card_store,reviewed_proposal=draft,
            reviewed_public_pin=consent["proposal"]["portal_admin_sha256"],deadline=deadline)
    require(peer is not None)  # A removed Portal owner option must not use local copies.
    receipt,public = peer
    require(_pack(_verify_reciprocal_issuance_review(draft,receipt,public))==_pack(saved))
    with accounts.authorized_session(token) as operator:
        require(operator["id"]==consent["operator_id"] and not operator["desk_only"]
                and set(_CARD_PLAN_RIGHTS)<=operator["permissions"]
                and observe_live_planned_card(profile,accounts,journal,token,**selection)==observed
                and authorize()==binding and card_store._desktop_outbox.verify()==current
                and _read_owned_catalog_review(DESKTOP,consent_name)==consent
                and _read_owned_catalog_review(DESKTOP,review_name)==saved and monotonic()<deadline)
    return observed,draft,sha256(draft).hexdigest(),sha256(receipt).hexdigest()
