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
from .haos_deployment import BETA_ORIGIN, DESKTOP_APP, PORTAL_APP, _unique, beta_app_ids, isolated_owned_login_image
from .haos_first_publisher import _MAX_HANDOFF_BYTES, decode_publisher_enrollment
from .haos_version_gate import HAOSVersionGate, VersionPointer
from .invitations import DEVICE_INVITATION, Decision, PURPOSE, TTL
from .peer_pairing import Binding
from .peer_tls import server_context
from .storage import _private

PORT = 9245
NETWORK = ip_network("172.30.32.0/23")
REQUEST = b"GET /internal/peer-transport HTTP/1.0\r\n\r\n"
VERSION_REQUEST = b"GET /internal/data-version-1 HTTP/1.0\r\n\r\n"
ENROLLMENT_REQUEST = b"PUT /internal/enrollments-v1 HTTP/1.0\r\n\r\n"
ENROLLMENT_MAIL_REQUEST = b"PUT /internal/invite-mail-v1 HTTP/1.0\r\n\r\n"
DEVICE_ENROLLMENT_REQUEST = b"PUT /internal/dev-invites-v1 HTTP/1.0\r\n\r\n"
_ENROLL = (ENROLLMENT_REQUEST, ENROLLMENT_MAIL_REQUEST, DEVICE_ENROLLMENT_REQUEST)
ENROLLMENT_STATUS_REQUEST = b"GET /internal/invite-ready-1 HTTP/1.0\r\n\r\n"
DEVICE_STATUS_REQUEST = b"GET /internal/devkey-ready-1 HTTP/1.0\r\n\r\n"
_ENROLL_STATUS = (ENROLLMENT_STATUS_REQUEST,DEVICE_STATUS_REQUEST)
ACCOUNT_SCOPE_REQUEST = b"GET /internal/member-scope-1 HTTP/1.0\r\n\r\n"
ORIGIN_POLICY_REQUEST = b"PUT /internal/origin-mode-v1 HTTP/1.0\r\n\r\n"
_ORIGIN_READY = b"LTM-ORIGIN-V1-READY\n"
_ORIGIN_CHECK = b"LTM-ORIGIN-V1-CHECK\n"
CATALOG_OWNER_REQUEST = b"PUT /internal/catalog-own-v1 HTTP/1.0\r\n\r\n"
_CATALOG_OWNER_READY = b"LTM-CATALOG-OWNER-V1-READY\n"
_CATALOG_OWNER_CHECK = b"LTM-CATALOG-OWNER-V1-CHECK\n"
GROUP_IB_SCOPE_REQUEST = b"GET /internal/move-ibsco--v1 HTTP/1.0\r\n\r\n"
GROUP_IB_FENCE_REQUEST = b"PUT /internal/move-iblock-v1 HTTP/1.0\r\n\r\n"
GROUP_INTENT_WAKE_REQUEST = b"PUT /internal/move-intent-v1 HTTP/1.0\r\n\r\n"
GROUP_RETIRE_ADOPT = b"PUT /internal/move-adopt--v1 HTTP/1.0\r\n\r\n"
GROUP_TARGET_PREPARE = b"PUT /internal/move-ready--v1 HTTP/1.0\r\n\r\n"
GROUP_TARGET_HANDOFF = b"PUT /internal/move-ticket-v1 HTTP/1.0\r\n\r\n"
GROUP_TARGET_MAIL = b"PUT /internal/move-mail---v1 HTTP/1.0\r\n\r\n"
GROUP_KEY_OFFER = b"PUT /internal/move-keyoff-v1 HTTP/1.0\r\n\r\n"
GROUP_KEY_ACK = b"PUT /internal/move-keyack-v1 HTTP/1.0\r\n\r\n"
GROUP_RETIRED_SCOPE = b"GET /internal/move-retsco-v1 HTTP/1.0\r\n\r\n"
_GROUP_POST_RETIRE = {GROUP_RETIRE_ADOPT:"adopt_retirement",GROUP_TARGET_PREPARE:"prepare_target",
                      GROUP_TARGET_HANDOFF:"issue_handoff",GROUP_TARGET_MAIL:"issue_mail_handoff",
                      GROUP_KEY_OFFER:"key_offer",GROUP_KEY_ACK:"key_ack"}
_GROUP_POST_STATUS = {"adopt_retirement":"old_scope_quarantined","prepare_target":"target_recovery_prepared",
                      "issue_handoff":"reviewed_transfer_handoff_issued",
                      "issue_mail_handoff":"reviewed_transfer_mail_handoff_issued","key_offer":"reviewed_staged_key_transferred",
                      "key_ack":"pending_remap_confirmed"}
_GROUP_POST_OPCODE = {stage:opcode for opcode,stage in _GROUP_POST_RETIRE.items()}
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


def _group_transfer_label(value):
    """Bounded, exact label only; a label never authorizes or resolves a group."""
    from unicodedata import category, normalize

    return (type(value) is str and 0 < len(value) <= 64
            and value == value.strip() == normalize("NFC",value)
            and all(category(char)[0] in "LN" or char in " -_'’." for char in value)
            and any(category(char)[0] in "LN" for char in value))


@dataclass(frozen=True)
class GroupIntentQuery:
    publisher_id: str
    old_group_id: str
    access_revision: int
    target_group: str

    def checked(self):
        require(all(uuid(value) == value for value in (self.publisher_id,self.old_group_id))
                and type(self.access_revision) is int and 0 < self.access_revision < 2**53
                and _group_transfer_label(self.target_group))
        return self


@dataclass(frozen=True)
class VerifiedGroupIntent:
    """Paired observation of a staged change, never membership or a login grant."""
    scope: VerifiedDesktopScope
    query: GroupIntentQuery
    committed_revision: int
    portal_pointer: VersionPointer


@dataclass(frozen=True)
class GroupRetirementQuery:
    old: GroupIntentQuery
    with_reviewed_target: bool = False
    with_pending_remap: bool = False


@dataclass(frozen=True)
class VerifiedGroupRetirement:
    scope: VerifiedDesktopScope
    query: GroupIntentQuery
    retired_at_desktop_revision: int
    portal_pointer: VersionPointer
    target_group_id: str | None = None
    pending_credential_digest: str | None = None


@dataclass(frozen=True)
class StagedTargetCredential:
    """Only prospective role-owner evidence; never a login or active key."""
    retirement: VerifiedGroupRetirement
    digest: str

    def checked(self):
        from re import fullmatch
        require(type(self.retirement) is VerifiedGroupRetirement
                and uuid(self.retirement.target_group_id)==self.retirement.target_group_id
                and type(self.digest) is str and fullmatch(r"[0-9a-f]{64}",self.digest))
        return self


@dataclass(frozen=True)
class CommittedGroupRemap:
    """Exact prospective scope agreed by both V1 roles, never an active grant."""
    retired: VerifiedGroupRetirement
    credential_digest: str

    def side_row(self,binding):
        from dataclasses import replace
        require(type(binding) is Binding and binding.checked().contract_version == "2.0.0"
                and type(self.retired) is VerifiedGroupRetirement
                and self.retired.pending_credential_digest==self.credential_digest)
        StagedTargetCredential(self.retired,self.credential_digest).checked()
        scope,query=self.retired.scope,self.retired.query
        require(type(scope) is VerifiedDesktopScope and scope.enabled is False and scope.role=="publisher"
                and type(query) is GroupIntentQuery and query.checked()==query
                and (scope.publisher_id,scope.group_id,scope.revision)
                     ==(query.publisher_id,query.old_group_id,query.access_revision+1)
                and replace(scope.binding,contract_version="2.0.0")==binding)
        scope.desktop_pointer.request_value()
        self.retired.portal_pointer.request_value()
        return (scope.account_id,scope.publisher_id,scope.epoch_id,scope.group_id,self.retired.target_group_id,
                query.target_group,scope.revision,self.credential_digest)


@dataclass(frozen=True)
class GroupSideReceipt:
    """A current read of a pending side stage; never confers target access."""
    plan: CommittedGroupRemap
    channel: str
    role: str
    desktop: VersionPointer
    portal: VersionPointer
    old_card_revision: int | None = None

    def checked(self):
        require(type(self.plan) is CommittedGroupRemap and self.channel in ("cards","directory")
                and self.role in ("desktop","portal") and type(self.desktop) is VersionPointer
                and type(self.portal) is VersionPointer and (self.desktop.role,self.portal.role)==("desktop","portal"))
        if self.old_card_revision is not None:
            require((self.channel,self.role)==("cards","portal") and type(self.old_card_revision) is int
                    and 0 < self.old_card_revision < 2**53-1)
        self.desktop.request_value()
        self.portal.request_value()
        return self


def checked_group_side_agreement(plan, receipts):
    """Require exactly four, mutually current role observations of one plan."""
    require(type(plan) is CommittedGroupRemap and type(receipts) is tuple and len(receipts)==4)
    indexed={}
    for receipt in receipts:
        require(type(receipt) is GroupSideReceipt and receipt.checked()==receipt and receipt.plan==plan)
        key=receipt.channel,receipt.role
        require(key not in indexed)
        indexed[key]=(receipt.desktop,receipt.portal)
    for channel in ("cards","directory"):
        require(indexed[(channel,"desktop")]==indexed[(channel,"portal")])
    return {"status":"side_stages_agree_not_active", "cards":indexed[("cards","desktop")],
            "directory":indexed[("directory","desktop")]}


@dataclass(frozen=True)
class AcknowledgedDisabledTarget:
    """Paired D20/D21 evidence; not permission to release quarantine."""
    side: GroupSideReceipt
    sequence: int
    event_id: str
    event_sha256: str
    commit_id: str


@dataclass(frozen=True)
class AcknowledgedActiveTarget(AcknowledgedDisabledTarget):
    """Current card-side activation only; not an ordinary credential grant."""
    predecessor: AcknowledgedDisabledTarget
    card_revision: int


def checked_active_target_agreement(plan, desktop, portal, directory, *, read_current):
    """Require current active-role ACKs plus the same durable disabled predecessor."""
    require(type(desktop) is type(portal) is AcknowledgedActiveTarget
            and type(desktop.card_revision) is int and desktop.card_revision == portal.card_revision
            and desktop.card_revision > 2)
    prior=_disabled_target_agreement(plan,desktop.predecessor,portal.predecessor,directory)
    def current(proof):
        require(proof.sequence==proof.predecessor.sequence+1 and proof.commit_id!=proof.predecessor.commit_id
                and proof.event_id!=proof.predecessor.event_id)
        return AcknowledgedDisabledTarget(proof.side,proof.sequence,proof.event_id,proof.event_sha256,proof.commit_id)
    checked=_disabled_target_agreement(plan,current(desktop),current(portal),directory)
    require(callable(read_current) and read_current()==(desktop,portal,directory)
            and checked["cards"]!=prior["cards"])
    return {**checked,"status":"active_target_cards_agree_no_ordinary_credential"}


def _disabled_target_agreement(plan, desktop, portal, directory):
    """Check immutable receipt correspondence, not proof of freshness."""
    require(type(desktop) is type(portal) is AcknowledgedDisabledTarget
            and type(directory) is tuple and len(directory)==2)
    require((desktop.side.channel,desktop.side.role,portal.side.channel,portal.side.role)
            ==("cards","desktop","cards","portal"))
    left=(desktop.sequence,desktop.event_id,desktop.event_sha256,desktop.commit_id)
    right=(portal.sequence,portal.event_id,portal.event_sha256,portal.commit_id)
    require(left==right and type(desktop.sequence) is int and desktop.sequence>0
            and type(desktop.event_sha256) is str and len(desktop.event_sha256)==64
            and all(c in "0123456789abcdef" for c in desktop.event_sha256)
            and all(type(x) is str and x for x in (desktop.event_id,desktop.commit_id))
            and desktop.side.old_card_revision is None and portal.side.old_card_revision is None)
    observed=checked_group_side_agreement(plan,(desktop.side,portal.side,*directory))
    return {**observed,"status":"disabled_target_acknowledged_not_active"}


def checked_disabled_target_agreement(plan, desktop, portal, directory, *, read_current):
    """Require two matching ACK observations and fresh independent role reads."""
    observed=_disabled_target_agreement(plan,desktop,portal,directory)
    require(callable(read_current) and read_current()==(desktop,portal,directory))
    return observed


@dataclass(frozen=True)
class WitnessedGroupDrain:
    """Two owner-journal observations, not proof of Desktop-side settlement."""
    intent: VerifiedGroupIntent
    directory_pointer: VersionPointer
    card_pointer: VersionPointer
    ib_pending: bool
    cards_pending: bool

    def body(self):
        require(type(self.directory_pointer) is VersionPointer and self.directory_pointer.role == "portal"
                and type(self.card_pointer) is VersionPointer and self.card_pointer.role == "portal"
                and type(self.ib_pending) is bool and type(self.cards_pending) is bool)
        return {"directory":self.directory_pointer.request_value(),"cards":self.card_pointer.request_value(),
                "ib_pending":self.ib_pending,"cards_pending":self.cards_pending}

    @classmethod
    def from_body(cls, intent, body):
        require(type(body) is dict and body.keys() == {"directory","cards","ib_pending","cards_pending"})
        for key in ("directory","cards"):
            require(type(body[key]) is dict and body[key].keys() == {"revision","digest"})
        result = cls(intent,VersionPointer("portal",**body["directory"]),VersionPointer("portal",**body["cards"]),
                     body["ib_pending"],body["cards_pending"])
        require(result.body() == body)
        return result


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


def _query_desktop_scope(link, task, *, authorize, portal_pointer, current, peer, identity, deadline, staged_provider=None):
    account, accept, *extra = task
    require(len(extra) <= 1)
    purpose = extra[0] if extra else None
    observation = purpose if type(purpose) is WitnessedGroupDrain else None
    staged = purpose.checked() if type(purpose) is StagedTargetCredential else None
    if staged is not None:
        purpose = GroupRetirementQuery(staged.retirement.query,with_reviewed_target=True,
                                      with_pending_remap=staged.retirement.pending_credential_digest is not None)
    require(staged_provider is None or (callable(staged_provider) and staged is None
            and type(purpose) is GroupRetirementQuery and purpose.with_reviewed_target and not purpose.with_pending_remap))
    retirement = type(purpose) is GroupRetirementQuery
    inquiry = purpose.old if retirement else (observation.intent.query if observation is not None else purpose)
    inquiry = inquiry.checked() if type(inquiry) is GroupIntentQuery else None
    invitation = None if inquiry is not None else purpose
    require(uuid(account) == account and callable(accept))
    installation,epoch = identity
    paired_binding = authorize()
    require(type(paired_binding) is Binding and paired_binding.identity()[1:3] == identity
            and portal_pointer() == current)
    challenge = token_hex(16)
    request = {"account":account,"challenge":challenge,"installation":installation,"epoch":epoch}
    if invitation is not None:
        request["invitation"] = vars(invitation)
    if inquiry is not None:
        request["group_intent"] = vars(inquiry)
    if retirement:
        require(type(purpose.with_reviewed_target) is bool and type(purpose.with_pending_remap) is bool
                and (not purpose.with_pending_remap or purpose.with_reviewed_target))
        request["group_retirement"] = True
        if purpose.with_reviewed_target:
            request["group_target_review"] = True
        if purpose.with_pending_remap:
            request["group_remap_proof"] = True
        if staged is not None or staged_provider is not None:
            request["group_staged_credential"] = True
    if observation is not None:
        require(observation.intent.portal_pointer == current and observation.intent.scope.desktop_pointer == peer)
        request["drain_observation"] = True
    _send_scope_frame(link,request,deadline)
    reply = _read_scope_frame(link,deadline)
    extra_key = {"group_retirement_revision"} if retirement else {"group_intent_revision"} if inquiry is not None else set()
    if retirement and purpose.with_reviewed_target:
        extra_key.add("target_group_id")
        if purpose.with_pending_remap:
            extra_key.add("pending_credential_digest")
    require(reply.keys() == {"challenge","scope"} | extra_key and reply["challenge"] == challenge)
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
    verified = None if scope is None else VerifiedDesktopScope(**scope,installation_id=installation,
        epoch_id=epoch,desktop_pointer=peer,invitation=invitation,binding=paired_binding)
    if retirement:
        revision = reply["group_retirement_revision"]
        require(type(revision) is int and 1 < revision <= peer.revision and verified is not None
                and verified.enabled is False and verified.role == "publisher"
                and (verified.publisher_id,verified.group_id,verified.revision)
                    == (inquiry.publisher_id,inquiry.old_group_id,inquiry.access_revision+1))
        target=reply.get("target_group_id")
        if purpose.with_reviewed_target:
            require(uuid(target)==target and target!=verified.group_id)
        pending = reply.get("pending_credential_digest")
        result = VerifiedGroupRetirement(verified,inquiry,revision,current,target,pending)
        if purpose.with_pending_remap:
            StagedTargetCredential(result,pending).checked()
        if staged_provider is not None:
            staged=staged_provider(result,deadline)
            require(type(staged) is StagedTargetCredential and staged.checked()==staged)
        if staged is not None:
            require(result == staged.retirement)
            _send_scope_frame(link,{"challenge":challenge,"staged_credential_digest":staged.digest},deadline)
            require(_read_scope_frame(link,deadline)=={"challenge":challenge,"staged_credential_received":True})
            require(authorize()==paired_binding and portal_pointer()==current)
        accept(result)
    elif inquiry is not None:
        revision = reply["group_intent_revision"]
        require(type(revision) is int and 1 < revision <= peer.revision
                and verified is not None and verified.enabled is True and verified.role == "publisher"
                and (verified.publisher_id,verified.group_id,verified.revision)
                    == (inquiry.publisher_id,inquiry.old_group_id,inquiry.access_revision))
        intent = VerifiedGroupIntent(verified,inquiry,revision,current)
        if observation is not None:
            require(intent == observation.intent)
            _send_scope_frame(link,{"challenge":challenge,"drain":observation.body()},deadline)
            require(_read_scope_frame(link,deadline) == {"challenge":challenge,"observation_received":True})
            require(authorize() == paired_binding and portal_pointer() == current)
        accept(intent)
    else:
        accept(verified)


@dataclass(frozen=True)
class ReviewedGroupWake:
    """Request only, never an approval or a capability to mutate."""
    account: str
    query: GroupIntentQuery
    intent_revision: int

    def body(self):
        require(uuid(self.account)==self.account and type(self.query) is GroupIntentQuery
                and self.query.checked()==self.query and type(self.intent_revision) is int
                and 1<self.intent_revision<2**53)
        return {"account":self.account,"intent":vars(self.query),"intent_revision":self.intent_revision}

    @classmethod
    def parse(cls,body):
        require(type(body) is dict and body.keys()=={"account","intent","intent_revision"}
                and type(body["intent"]) is dict and body["intent"].keys()==set(GroupIntentQuery.__dataclass_fields__))
        value=cls(body["account"],GroupIntentQuery(**body["intent"]),body["intent_revision"])
        require(value.body()==body)
        return value


def _reviewed_group_mail_handoff(frame, *, wake, now):
    """Validate the bounded secret subframe from the original authenticated peer.

    Do not log, persist, or return this frame to the HTTP caller. Pair / owner
    checks and durable pointer validation are the caller's responsibility.
    """
    from .haos_invite_mail import HEX, invitation_link

    require(type(wake) is ReviewedGroupWake and type(frame) is dict
            and frame.keys()=={"move","link","code","expires_at"}
            and ReviewedGroupWake.parse(frame["move"])==wake
            and type(frame["code"]) is str and HEX.fullmatch(frame["code"]) is not None
            and type(frame["expires_at"]) is int and now < frame["expires_at"] <= now+60)
    invite = invitation_link(frame["link"],wake.account)
    require(frame["code"] not in invite)
    return {key:frame[key] for key in ("link","code","expires_at")}


def _answer_desktop_scope(link, *, authorize, journal, store, binding, gate, current, portal, deadline, expected_wake=None, expected_retirement=None, expected_target=None):
    request = _read_scope_frame(link,deadline)
    require(request.keys()-{"invitation","group_intent","drain_observation","group_retirement","group_target_review","group_staged_credential","group_remap_proof"} == {"account","challenge","installation","epoch"}
            and ("drain_observation" not in request or (request["drain_observation"] is True and "group_intent" in request))
            and ("group_retirement" not in request or (request["group_retirement"] is True
                 and "group_intent" in request and "drain_observation" not in request))
            and ("group_target_review" not in request or (request["group_target_review"] is True
                 and request.get("group_retirement") is True))
            and ("group_staged_credential" not in request or (request["group_staged_credential"] is True
                 and request.get("group_target_review") is True))
            and ("group_remap_proof" not in request or (request["group_remap_proof"] is True
                 and request.get("group_target_review") is True))
            and not {"invitation","group_intent"} <= request.keys()
            and uuid(request["account"]) == request["account"]
            and (request["installation"],request["epoch"]) == (binding.portal_id,binding.epoch_id)
            and type(request["challenge"]) is str and len(request["challenge"]) == 32
            and all(c in "0123456789abcdef" for c in request["challenge"]))

    if expected_target is not None:
        require(type(expected_target) is tuple and len(expected_target)==4
                and request["account"]==expected_target[0]
                and request.keys()=={"account","challenge","installation","epoch"})

    invitation = None
    if "invitation" in request:
        raw = request["invitation"]
        require(type(raw) is dict and raw.keys() == set(Decision.__dataclass_fields__))
        invitation = Decision(**raw)
        require((invitation.account_id,invitation.installation_id,invitation.epoch_id)
                == (request["account"],binding.portal_id,binding.epoch_id)
                and invitation.purpose in (PURPOSE, DEVICE_INVITATION)
                and uuid(invitation.publisher_id) == invitation.publisher_id
                and all(type(value) is int and 0 < value < 2**53 for value in
                        (invitation.revision,invitation.sequence,invitation.issued,invitation.expires))
                and 0 < invitation.expires-invitation.issued <= TTL)

    inquiry = None
    if "group_intent" in request:
        raw = request["group_intent"]
        require(type(raw) is dict and raw.keys() == set(GroupIntentQuery.__dataclass_fields__))
        inquiry = GroupIntentQuery(**raw).checked()

    if expected_wake is not None:
        keys={"account","challenge","installation","epoch","group_intent"}
        if expected_retirement is not None:
            require(expected_retirement in (*_GROUP_POST_OPCODE,"side_plan"))
            keys.add("group_retirement")
            if expected_retirement!="adopt_retirement":
                keys.add("group_target_review")
            if expected_retirement=="key_offer":
                keys.add("group_staged_credential")
            if expected_retirement in ("key_ack","side_plan"):
                keys.add("group_remap_proof")
        require(type(expected_wake) is ReviewedGroupWake and expected_wake.query==inquiry
                and request["account"]==expected_wake.account and request.keys()==keys)

    def answer():
        authorize()
        require(journal.pointer() == current)
        member = journal.read_portal_access(store,account_id=request["account"],gate=gate,
                                             read_portal=lambda:portal,deadline=deadline,invitation=invitation)
        if expected_target is not None:
            require(member is not None and member.enabled is True and member.role=="publisher"
                    and (member.account_id,member.publisher_id,member.group_id,member.revision)==expected_target)
        require(journal.pointer() == current)
        authorize()
        reply = {"challenge":request["challenge"],"scope":_scope_body(member)}
        if request.get("group_retirement") is True:
            reply["group_retirement_revision"] = journal.verified_group_retirement(account=request["account"],
                query=inquiry,member=member,current=current)
            require(expected_wake is None or reply["group_retirement_revision"]>=expected_wake.intent_revision)
            if request.get("group_target_review") is True:
                reply["target_group_id"] = journal.verified_reviewed_group_target(store,account=request["account"],
                    query=inquiry,member=member,current=current)
            if request.get("group_remap_proof") is True:
                reply["pending_credential_digest"]=journal.verified_pending_group_remap(
                    account=request["account"],target=reply["target_group_id"],
                    revision=member.revision,current=current)
        elif inquiry is not None:
            revision = journal.verified_group_intent_revision(store, account=request["account"],
                query=inquiry, member=member, current=current)
            authorize()
            require(journal.pointer() == current)
            require(expected_wake is None or revision==expected_wake.intent_revision)
            reply["group_intent_revision"] = revision
        return reply

    initial = answer()
    _send_scope_frame(link,initial,deadline)
    require(_read_scope_frame(link,deadline) == {"recheck":request["challenge"]})
    require(answer() == initial)
    _send_scope_frame(link,initial,deadline)
    if request.get("group_staged_credential") is True:
        frame=_read_scope_frame(link,deadline)
        require(frame.keys()=={"challenge","staged_credential_digest"} and frame["challenge"]==request["challenge"]
                and answer()==initial)
        checked=Binding(binding.desktop_id,binding.portal_id,binding.epoch_id,binding.desktop_pin,
                        binding.portal_pin,binding.contract_version).checked()
        scope=VerifiedDesktopScope(**initial["scope"],installation_id=binding.portal_id,epoch_id=binding.epoch_id,
                                  desktop_pointer=current,binding=checked)
        retired=VerifiedGroupRetirement(scope,inquiry,initial["group_retirement_revision"],portal,
                                        initial["target_group_id"],initial.get("pending_credential_digest"))
        staged=StagedTargetCredential(retired,frame["staged_credential_digest"]).checked()
        _send_scope_frame(link,{"challenge":request["challenge"],"staged_credential_received":True},deadline)
        return staged
    if request.get("drain_observation") is True:
        frame = _read_scope_frame(link,deadline)
        require(frame.keys() == {"challenge","drain"} and frame["challenge"] == request["challenge"]
                and answer() == initial)
        checked = Binding(binding.desktop_id,binding.portal_id,binding.epoch_id,
                          binding.desktop_pin,binding.portal_pin,binding.contract_version).checked()
        scope = VerifiedDesktopScope(**initial["scope"],installation_id=binding.portal_id,epoch_id=binding.epoch_id,
                                     desktop_pointer=current,binding=checked)
        intent = VerifiedGroupIntent(scope,inquiry,initial["group_intent_revision"],portal)
        observation = WitnessedGroupDrain.from_body(intent,frame["drain"])
        _send_scope_frame(link,{"challenge":request["challenge"],"observation_received":True},deadline)
        return observation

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
            request = bytes(_read(link, len(REQUEST), deadline))
            require(request in (REQUEST, VERSION_REQUEST, *_ENROLL, *_ENROLL_STATUS, ACCOUNT_SCOPE_REQUEST, ORIGIN_POLICY_REQUEST, CATALOG_OWNER_REQUEST, ACCOUNT_ACTIVITY_REQUEST,GROUP_INTENT_WAKE_REQUEST,GROUP_IB_FENCE_REQUEST,GROUP_IB_SCOPE_REQUEST,GROUP_RETIRED_SCOPE,*_GROUP_POST_RETIRE))

            if getattr(self.server, "stop_review_only", False):
                require(request in (REQUEST, VERSION_REQUEST))

            def authorize():
                return self.server.registry.authorize_transport_status(link, local_pin=self.server.local_pin)

            authorize()
            receiver = self.server.enrollment_received
            if request in (DEVICE_ENROLLMENT_REQUEST,DEVICE_STATUS_REQUEST):
                require(callable(self.server.device_enrollment_rechecked) and callable(self.server.device_enrollment_handoff)
                        and callable(self.server.account_pointer))
            elif request in _ENROLL:
                # Not enabled by default; readiness is not domain authorization.
                require(callable(receiver) or callable(self.server.enrollment_rechecked))
            if request == ENROLLMENT_MAIL_REQUEST:
                require(callable(self.server.enrollment_rechecked) and callable(self.server.enrollment_handoff))
            if request == ENROLLMENT_STATUS_REQUEST:
                # A fixture-only listener is not the installed account receiver.
                require(callable(self.server.enrollment_rechecked)
                        and callable(self.server.account_pointer))
            task = None
            if request in (ACCOUNT_SCOPE_REQUEST,GROUP_IB_SCOPE_REQUEST,GROUP_RETIRED_SCOPE):
                require(request!=GROUP_IB_SCOPE_REQUEST or callable(self.server.group_ib_fence_receipt))
                require(request!=GROUP_RETIRED_SCOPE or callable(self.server.post_retirement_receipt))
                require(callable(self.server.account_scope_requested) and callable(self.server.account_pointer))
                task = tasks.enter_context(self.server.account_scope_requested())
                require(type(task) is tuple and len(task) in (2,3))
            if request in (ORIGIN_POLICY_REQUEST,CATALOG_OWNER_REQUEST):
                controller = (self.server.origin_policy_control if request==ORIGIN_POLICY_REQUEST
                              else self.server.catalog_owner_control)
                require(callable(controller) and callable(self.server.account_pointer))
            if request in (GROUP_INTENT_WAKE_REQUEST,GROUP_IB_FENCE_REQUEST):
                schedule=self.server.group_intent_wake if request==GROUP_INTENT_WAKE_REQUEST else self.server.group_ib_fence
                require(callable(schedule) and callable(self.server.account_pointer))
            if request in (VERSION_REQUEST, *_ENROLL, *_ENROLL_STATUS, ACCOUNT_SCOPE_REQUEST,
                           ORIGIN_POLICY_REQUEST, CATALOG_OWNER_REQUEST, ACCOUNT_ACTIVITY_REQUEST,GROUP_INTENT_WAKE_REQUEST,GROUP_IB_FENCE_REQUEST,GROUP_IB_SCOPE_REQUEST,GROUP_RETIRED_SCOPE,*_GROUP_POST_RETIRE):
                from .haos_account_store import HAOSAccountStore
                from .haos_account_version import portal_account_pointer
                registry = self.server.registry
                gate = HAOSVersionGate.load(registry.path.parent.parent, role="portal")
                accounts = HAOSAccountStore(registry)

                def portal_pointer():
                    if request in (ACCOUNT_SCOPE_REQUEST,GROUP_IB_SCOPE_REQUEST,GROUP_RETIRED_SCOPE) and self.server.account_scope_pointer is not None:
                        return self.server.account_scope_pointer()
                    return self.server.account_pointer() if self.server.account_pointer else portal_account_pointer(accounts)

                current, desktop_pointer = _version_check(link, gate=gate, read_local=portal_pointer,
                    role="portal", authorize=authorize, deadline=deadline)
            if request in _GROUP_POST_RETIRE:
                require(callable(self.server.post_retirement) and callable(self.server.account_pointer))
                wake=ReviewedGroupWake.parse(_read_scope_frame(link,deadline))
                authorize()
                require(portal_pointer()==current)
                self.server.post_retirement(wake,current,desktop_pointer,deadline,stage=_GROUP_POST_RETIRE[request])
                authorize()
                link.sendall(SUCCESS)
                return
            if request in (GROUP_INTENT_WAKE_REQUEST,GROUP_IB_FENCE_REQUEST):
                wake=ReviewedGroupWake.parse(_read_scope_frame(link,deadline))
                authorize()
                require(portal_pointer()==current)
                schedule(wake,current,desktop_pointer,deadline)
                authorize()
                link.sendall(SUCCESS)
                return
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
                shared_review = not origin_mode and body.get("proposal",{}).get("kind")=="haos-desktop-shared-catalog-review-v1"
                _send_scope_frame(link,result,deadline,maximum=4096 if shared_review else _SCOPE_LIMIT)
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
            if request in (ACCOUNT_SCOPE_REQUEST,GROUP_IB_SCOPE_REQUEST,GROUP_RETIRED_SCOPE):
                link.sendall(_SCOPE_READY)
                staged_provider=None
                if request==GROUP_RETIRED_SCOPE and self.server.staged_key_offer is not None:
                    staged_provider=self.server.staged_key_offer(task,current)
                _query_desktop_scope(link,task,authorize=authorize,portal_pointer=portal_pointer,
                    current=current,peer=desktop_pointer,identity=registry.installation_identity(),deadline=deadline,
                    staged_provider=staged_provider)
                if request in (GROUP_IB_SCOPE_REQUEST,GROUP_RETIRED_SCOPE):
                    tasks.close()
                    receipt=(self.server.group_ib_fence_receipt if request==GROUP_IB_SCOPE_REQUEST
                             else self.server.post_retirement_receipt)(task,current,deadline)
                    authorize()
                    _send_scope_frame(link,receipt,deadline)
                link.sendall(SUCCESS)
                return
            if request in _ENROLL:
                link.sendall(ENROLLMENT_READY)
                length = int.from_bytes(_read(link, 2, deadline), "big")
                require(0 < length <= _MAX_HANDOFF_BYTES)
                raw=bytes(_read(link,length,deadline))
                device=request==DEVICE_ENROLLMENT_REQUEST
                if device:
                    from .haos_first_publisher import decode_device_enrollment
                    enrollment=decode_device_enrollment(raw)
                else:
                    enrollment=decode_publisher_enrollment(raw)
                    require(enrollment.for_mail==(request==ENROLLMENT_MAIL_REQUEST))
                registry = self.server.registry
                decision = enrollment.decision
                authorize()
                require(enrollment.desktop_id == registry.deployment.installation
                        and registry.installation_identity() == (decision.installation_id, decision.epoch_id)
                        and enrollment.transport_current(time())
                        and portal_pointer() == current)
                guarded = self.server.device_enrollment_rechecked if device else self.server.enrollment_rechecked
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

                    result=guarded(enrollment,desktop_pointer,recheck,deadline)
                    require(checks>0)
                    if device:
                        from .haos_invite_mail import HEX,extra_device_link
                        from .haos_publisher_invitation import PublisherInvitation

                        require(type(result) is PublisherInvitation and result.origin==BETA_ORIGIN
                                and result.account_id==decision.account_id and not result.reset and not result.reissued
                                and type(result.code) is str and HEX.fullmatch(result.code) is not None
                                and type(result.expires_at) is int and time()<result.expires_at<=decision.expires)
                        handoff_link=extra_device_link(self.server.device_enrollment_handoff(result),decision.account_id)
                        require(result.code not in handoff_link)
                    else:
                        require(result is True)
                else:
                    require(receiver(enrollment) is True)
                authorize()
                require(enrollment.transport_current(time()) and monotonic() < deadline)
                link.sendall(_enrollment_receipt(decision))
                if device:
                    _send_scope_frame(link,{"link":handoff_link,"code":result.code,"expires_at":result.expires_at},deadline)
                elif request == ENROLLMENT_MAIL_REQUEST:
                    handoff = self.server.enrollment_handoff(decision.account_id)
                    authorize()
                    require(enrollment.transport_current(time()) and monotonic() < deadline)
                    _send_scope_frame(link, handoff, deadline)
            else:
                link.sendall(SUCCESS)


@contextmanager
def portal_transport_service(*, enrollment_received=None, enrollment_rechecked=None, account_pointer=None,
                             account_scope_requested=None, account_scope_pointer=None,
                             enrollment_handoff=None, origin_policy_control=None, account_activity=None, catalog_owner_control=None, group_intent_wake=None, group_ib_fence=None, group_ib_fence_receipt=None,post_retirement=None,post_retirement_receipt=None,staged_key_offer=None,device_enrollment_rechecked=None,device_enrollment_handoff=None,stop_review_only=False):
    """Optional private receiver must still use its own guarded transaction."""
    require(type(stop_review_only) is bool)
    if stop_review_only:
        require(all(callback is None for callback in (
            enrollment_received,enrollment_rechecked,account_pointer,account_scope_requested,account_scope_pointer,
            enrollment_handoff,origin_policy_control,account_activity,catalog_owner_control,group_intent_wake,
            group_ib_fence,group_ib_fence_receipt,post_retirement,post_retirement_receipt,staged_key_offer,
            device_enrollment_rechecked,device_enrollment_handoff)))
    require(account_pointer is None or callable(account_pointer))
    require((device_enrollment_rechecked is None and device_enrollment_handoff is None)
            or (callable(device_enrollment_rechecked) and callable(device_enrollment_handoff)
                and callable(account_pointer) and not isolated_owned_login_image()))
    require(staged_key_offer is None or (callable(staged_key_offer) and callable(post_retirement)))
    require((post_retirement is None and post_retirement_receipt is None)
            or (callable(post_retirement) and callable(post_retirement_receipt) and callable(group_intent_wake)))
    require((group_ib_fence is None and group_ib_fence_receipt is None)
            or (callable(group_ib_fence) and callable(group_ib_fence_receipt) and callable(group_intent_wake)))
    require(group_intent_wake is None or (callable(group_intent_wake) and callable(account_pointer)
            and callable(account_scope_requested) and not isolated_owned_login_image()))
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
        server.stop_review_only = stop_review_only
        server.enrollment_received = enrollment_received
        server.enrollment_rechecked = enrollment_rechecked
        server.device_enrollment_rechecked=device_enrollment_rechecked
        server.device_enrollment_handoff=device_enrollment_handoff
        server.enrollment_handoff = enrollment_handoff
        server.account_pointer = account_pointer
        server.origin_policy_control = origin_policy_control
        server.catalog_owner_control = catalog_owner_control
        server.account_activity = account_activity
        server.group_intent_wake = group_intent_wake
        server.post_retirement = post_retirement
        server.post_retirement_receipt = post_retirement_receipt
        server.staged_key_offer = staged_key_offer
        server.group_ib_fence = group_ib_fence
        server.group_ib_fence_receipt = group_ib_fence_receipt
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


def read_verified_device_invitation_receiver():
    """Identify the exact peer only after the opt-in additional receiver answers."""
    return _desktop_exchange(verify_version=True,read_pointer=True,check_device_enrollment=True)


def transfer_device_enrollment(export,*,revalidate):
    require(callable(export) and callable(revalidate) and not isolated_owned_login_image())
    return _desktop_exchange(export=export,revalidate=revalidate,device_handoff=True)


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
    from .haos_origin_policy import ADOPTION_STATUS, checked_intent

    require(type(body) is dict and callable(revalidate))
    if body == ADOPTION_STATUS:
        require(body["include_local_adoption"] is True)
    elif body != {"action":"status"}:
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


def wake_reviewed_group_intent(store,wake,*,revalidate):
    """Use two sequential authenticated streams. Never retry an uncertain wake."""
    require(type(wake) is ReviewedGroupWake and callable(revalidate))
    pair=_desktop_exchange(verify_version=True,group_wake=(wake,revalidate))
    if type(pair) is not tuple:
        return False
    return _desktop_exchange(verify_version=True,access_store=store,expected_wake=(wake,pair))=="verified"


def request_reviewed_group_ib_fence(store,wake,*,revalidate):
    """Explicit pilot-IB request followed by its separately guarded readback."""
    require(type(wake) is ReviewedGroupWake and callable(revalidate))
    pair=_desktop_exchange(verify_version=True,group_wake=(wake,revalidate),_request_ib_fence=True)
    if type(pair) is not tuple:
        return None
    result=_desktop_exchange(verify_version=True,access_store=store,expected_wake=(wake,pair),_request_ib_fence=True)
    return result if type(result) is dict else None


def _request_reviewed_retired_stage(store,wake,*,stage,revalidate):
    require(type(wake) is ReviewedGroupWake and stage in _GROUP_POST_OPCODE and callable(revalidate))
    pair=_desktop_exchange(verify_version=True,group_wake=(wake,revalidate),_post_retirement=stage)
    if type(pair) is not tuple:
        return None
    result=_desktop_exchange(verify_version=True,access_store=store,expected_wake=(wake,pair),_post_retirement=stage)
    return result if type(result) is dict else None


def _desktop_exchange(*, verify_version=False, read_pointer=False, export=None, revalidate=None,
                      check_enrollment=False, check_device_enrollment=False, access_store=None, owned_membership=None, mail_handoff=False, device_handoff=False,
                      origin_policy=None, activity_request=None, catalog_owner=None, group_wake=None, expected_wake=None, _request_ib_fence=False,_post_retirement=None,
                      _expected_side_plan=False,_expected_target=None):
    from .haos_pair_cli import desktop_module
    enrollment_started = False
    try:
        require(type(verify_version) is bool and type(read_pointer) is bool
                and (not read_pointer or verify_version and export is None)
                and type(check_enrollment) is bool and (not check_enrollment or read_pointer)
                and type(check_device_enrollment) is bool and (not check_device_enrollment or read_pointer and not check_enrollment)
                and (access_store is None or verify_version and not read_pointer and export is None)
                and (owned_membership is None or verify_version and not (read_pointer or check_enrollment)
                     and access_store is None and export is None and isolated_owned_login_image()
                     and type(owned_membership) is tuple and len(owned_membership) == 2)
                and type(mail_handoff) is bool and (not mail_handoff or export is not None)
                and type(device_handoff) is bool and (not device_handoff or
                    (export is not None and not mail_handoff and callable(revalidate)))
                and (origin_policy is None or verify_version and not (read_pointer or check_enrollment or
                     mail_handoff) and access_store is None and owned_membership is None and export is None
                     and not isolated_owned_login_image())
                and (activity_request is None or verify_version and not (read_pointer or check_enrollment)
                     and access_store is None and owned_membership is None and export is None)
                and (catalog_owner is None or verify_version and not (read_pointer or check_enrollment or mail_handoff)
                     and access_store is None and owned_membership is None and export is None
                     and origin_policy is None and activity_request is None and group_wake is None
                     and expected_wake is None and not _request_ib_fence and _post_retirement is None
                     and not _expected_side_plan and _expected_target is None and not isolated_owned_login_image())
                and (origin_policy is None or activity_request is None)
                and (expected_wake is None or (type(expected_wake) is tuple and len(expected_wake)==2
                     and type(expected_wake[0]) is ReviewedGroupWake and access_store is not None))
                and (_expected_target is None or (type(_expected_target) is tuple and len(_expected_target)==4
                     and access_store is not None and expected_wake is None and _post_retirement is None))
                and type(_expected_side_plan) is bool and (not _expected_side_plan or (expected_wake is not None and _post_retirement is None))
                and (_post_retirement is None or (type(_post_retirement) is str and _post_retirement in _GROUP_POST_OPCODE
                     and not _request_ib_fence and (group_wake is not None or expected_wake is not None)
                     and all(len(op)==len(REQUEST) for op in (*_GROUP_POST_RETIRE,GROUP_RETIRED_SCOPE))))
                and type(_request_ib_fence) is bool and (not _request_ib_fence or group_wake is not None or expected_wake is not None)
                and (group_wake is None or (verify_version and not read_pointer and export is None
                     and access_store is None and activity_request is None and origin_policy is None and owned_membership is None
                     and not isolated_owned_login_image() and len(GROUP_INTENT_WAKE_REQUEST)==len(GROUP_IB_FENCE_REQUEST)==len(GROUP_IB_SCOPE_REQUEST)==len(REQUEST)))
                and len(CATALOG_OWNER_REQUEST) == len(ORIGIN_POLICY_REQUEST) == len(VERSION_REQUEST) == len(ENROLLMENT_MAIL_REQUEST) == len(ENROLLMENT_REQUEST) == len(ENROLLMENT_STATUS_REQUEST)
                == len(ACCOUNT_SCOPE_REQUEST) == len(ACCOUNT_ACTIVITY_REQUEST) == len(DEVICE_ENROLLMENT_REQUEST) == len(DEVICE_STATUS_REQUEST) == len(REQUEST))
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
                    if device_handoff:
                        kind = DEVICE_ENROLLMENT_REQUEST
                    if check_enrollment or check_device_enrollment:
                        kind = DEVICE_STATUS_REQUEST if check_device_enrollment else ENROLLMENT_STATUS_REQUEST
                    if access_store is not None:
                        kind = (GROUP_RETIRED_SCOPE if _post_retirement is not None else
                                GROUP_IB_SCOPE_REQUEST if _request_ib_fence else ACCOUNT_SCOPE_REQUEST)
                    if origin_policy is not None:
                        kind = ORIGIN_POLICY_REQUEST
                    if catalog_owner is not None:
                        kind = CATALOG_OWNER_REQUEST
                    if activity_request is not None:
                        kind = ACCOUNT_ACTIVITY_REQUEST
                    if group_wake is not None:
                        kind=(_GROUP_POST_OPCODE[_post_retirement] if _post_retirement is not None else
                              GROUP_IB_FENCE_REQUEST if _request_ib_fence else GROUP_INTENT_WAKE_REQUEST)
                    link.sendall(kind)
                    if kind in (VERSION_REQUEST,*_ENROLL,*_ENROLL_STATUS,ACCOUNT_SCOPE_REQUEST,
                                ORIGIN_POLICY_REQUEST, CATALOG_OWNER_REQUEST, ACCOUNT_ACTIVITY_REQUEST,GROUP_INTENT_WAKE_REQUEST,GROUP_IB_FENCE_REQUEST,GROUP_IB_SCOPE_REQUEST,GROUP_RETIRED_SCOPE,*_GROUP_POST_RETIRE):
                        current, peer_pointer = _version_check(link, gate=gate, read_local=journal.pointer, role="desktop",
                            authorize=lambda: registry.authorize_transport(link, credential), deadline=deadline)
                    if expected_wake is not None:
                        require(expected_wake[1]==(current,peer_pointer))
                    if kind in (GROUP_INTENT_WAKE_REQUEST,GROUP_IB_FENCE_REQUEST,*_GROUP_POST_RETIRE):
                        wake,check=group_wake
                        require(type(wake) is ReviewedGroupWake and check(current,peer_pointer,deadline) is True)
                        registry.authorize_transport(link,credential)
                        _send_scope_frame(link,wake.body(),deadline)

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
                        shared_review = not origin_mode and body.get("proposal",{}).get("kind")=="haos-desktop-shared-catalog-review-v1"
                        result = _read_scope_frame(link,deadline,maximum=4096 if shared_review else _SCOPE_LIMIT)
                        registry.authorize_transport(link,credential)
                        if not origin_mode:
                            from hashlib import sha256

                            keys = {"status","proposal_sha256"}
                            if body["proposal"].get("kind")=="haos-desktop-shared-catalog-review-v1":
                                keys.update(("shared_review_receipt","portal_admin_public"))
                            require(result.keys()==keys and result["status"]=="recorded"
                                    and result["proposal_sha256"]==sha256(_pack_catalog_owner_proposal(body)).hexdigest())
                            return result
                        from .haos_origin_policy import ADOPTION_STATUS, MODES, _MAX_GENERATION
                        fields = {"mode","generation","eligible","active"}
                        if body == ADOPTION_STATUS:
                            fields.add("local_adopted")
                            require(type(result.get("local_adopted")) is bool)
                        require(result.keys() == fields
                                and type(result["mode"]) is str and result["mode"] in MODES
                                and type(result["active"]) is str and result["active"] in (*MODES,"unavailable")
                                and type(result["generation"]) is int and 0 <= result["generation"] <= _MAX_GENERATION
                                and type(result["eligible"]) is list and all(type(mode) is str and mode in MODES
                                                                            for mode in result["eligible"])
                                and "off" in result["eligible"]
                                and (result.get("local_adopted") is not True
                                     or set(result["eligible"]) == {"off","local"}))
                        return result
                    observation = None
                    if kind in (ACCOUNT_SCOPE_REQUEST,GROUP_IB_SCOPE_REQUEST,GROUP_RETIRED_SCOPE):
                        require(_read(link,len(_SCOPE_READY),deadline) == _SCOPE_READY)
                        observation = _answer_desktop_scope(link,authorize=lambda:registry.authorize_transport(link,credential),
                            journal=journal,store=access_store,binding=binding,gate=gate,current=current,
                            portal=peer_pointer,deadline=deadline,expected_wake=expected_wake[0] if expected_wake is not None else None,expected_retirement="side_plan" if _expected_side_plan else _post_retirement,expected_target=_expected_target)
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
                        if device_handoff:
                            from .haos_first_publisher import decode_device_enrollment
                            enrollment=decode_device_enrollment(message)
                        else:
                            enrollment=decode_publisher_enrollment(message)
                            require(enrollment.for_mail==mail_handoff)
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
                    if kind == GROUP_IB_SCOPE_REQUEST:
                        fence_receipt=_read_scope_frame(link,deadline)
                        require(fence_receipt.keys()=={"status","directory_pointer"}
                                and fence_receipt["status"]=="pilot_ib_admission_fenced"
                                and type(fence_receipt["directory_pointer"]) is dict
                                and fence_receipt["directory_pointer"].keys()=={"revision","digest"})
                        VersionPointer("portal",**fence_receipt["directory_pointer"]).request_value()
                    if kind == GROUP_RETIRED_SCOPE:
                        post_receipt=_read_scope_frame(link,deadline)
                        expected_fields = {"status","portal"}
                        if _post_retirement=="issue_mail_handoff":
                            expected_fields.add("private_handoff")
                        require(post_receipt.keys()==expected_fields and post_receipt["status"]==_GROUP_POST_STATUS[_post_retirement]
                                and type(post_receipt["portal"]) is dict and post_receipt["portal"].keys()=={"revision","digest"})
                        after=VersionPointer("portal",**post_receipt["portal"])
                        if _post_retirement=="key_offer":
                            require(after==peer_pointer and type(observation) is StagedTargetCredential)
                        elif _post_retirement=="key_ack":
                            require(after==peer_pointer or after.revision==peer_pointer.revision+1)
                        else:
                            require(after.revision==peer_pointer.revision+1)
                        gate.verify_current(lambda:(journal.pointer(),after),deadline=deadline)
                        if _post_retirement=="issue_mail_handoff":
                            require(expected_wake is not None and journal.pointer()==current)
                            registry.authorize_transport(link,credential)
                            post_receipt["private_handoff"]=_reviewed_group_mail_handoff(
                                post_receipt["private_handoff"],wake=expected_wake[0],now=time())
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
                    if type(observation) is StagedTargetCredential:
                        journal.record_pending_group_remap(access_store,staged=observation,gate=gate,
                            read_portal=lambda:peer_pointer,deadline=deadline,
                            authorize=lambda:registry.authorize_transport(link,credential))
                    if type(observation) is WitnessedGroupDrain and not (observation.ib_pending or observation.cards_pending):
                        journal.record_portal_group_drain_observation(access_store,observation=observation,
                            gate=gate,read_portal=lambda:peer_pointer,deadline=deadline,
                            authorize=lambda:registry.authorize_transport(link,credential))
                    if mail_handoff or device_handoff:
                        from .haos_invite_mail import HEX, extra_device_link, invitation_link

                        handoff = _read_scope_frame(link, deadline)
                        require(handoff.keys() == {"link","code","expires_at"}
                                and type(handoff["code"]) is str and HEX.fullmatch(handoff["code"]) is not None
                                and type(handoff["expires_at"]) is int and time() < handoff["expires_at"] <= d.expires)
                        (extra_device_link if device_handoff else invitation_link)(handoff["link"],d.account_id)
                        if device_handoff:
                            require(handoff["code"] not in handoff["link"] and journal.pointer()==current)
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
        if group_wake is not None:
            return current,peer_pointer
        if _request_ib_fence:
            return fence_receipt
        if _post_retirement is not None:
            return post_receipt
        if activity_request is not None:
            return stamp
        if owned_membership is not None:
            return membership
        if read_pointer:
            return ((binding.portal_id,binding.epoch_id),peer_pointer) if check_device_enrollment else peer_pointer
        if mail_handoff or device_handoff:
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
