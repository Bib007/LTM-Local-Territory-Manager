"""Validate and apply one verified Desktop approval; no network endpoint."""
from dataclasses import dataclass
import json
from datetime import datetime, timezone

from .access_policy import GROUP_ROLES, emergency_stopped, require, uuid
from .account_administration import MAX_REVISION, AccountAdministration, AccountCommand
from .haos_account_store import HAOSAccountStore
from .haos_account_version import forget_sign_in_on_reset, guarded_account_change
from .haos_deployment import BETA_ORIGIN, _unique
from .haos_publisher_invitation import HAOSPublisherInvitations, PublisherInvitation
from .haos_version_gate import HAOSVersionGate, VersionPointer
from .invitations import Decision, PURPOSE, TTL


ENROLLMENT_SECONDS = 60


@dataclass(frozen=True)
class PublisherEnrollment:
    desktop_id: str
    group_id: str
    decision: Decision
    role: str = "publisher"
    for_mail: bool = False
    reset: bool = False

    def checked(self):
        uuid(self.desktop_id)
        uuid(self.group_id)
        require(type(self.role) is str and self.role in (GROUP_ROLES | {"publisher"}))
        require(type(self.for_mail) is bool and type(self.reset) is bool
                and (not self.reset or self.for_mail)
                and (not self.for_mail or self.role == "publisher" or self.reset))
        d = self.decision
        require(type(d) is Decision and d.purpose == PURPOSE and type(d.revision) is int
                and (1 < d.revision <= MAX_REVISION if self.reset else d.revision == 1)
                and all(type(value) is int and 0 < value < 2**53
                        for value in (d.sequence, d.issued, d.expires))
                and 0 < d.expires - d.issued <= (TTL if self.for_mail else ENROLLMENT_SECONDS))
        for value in (d.account_id, d.publisher_id, d.installation_id, d.epoch_id):
            uuid(value)
        return self

    def transport_current(self, stamp):
        """Keep the live transport proof short, even for an emailed invitation."""
        d = self.decision
        return d.issued <= stamp < min(d.expires, d.issued + ENROLLMENT_SECONDS)


_MAX_HANDOFF_BYTES = 640
_HANDOFF_KIND = "haos-beta-publisher-enrollment-1"
_MAIL_KIND = "haos-beta-publisher-mail-enrollment-1"
_RESET_KIND = "haos-beta-publisher-mail-reset-1"


def encode_publisher_enrollment(enrollment):
    """Serialize only the opaque IDs and the original approval window."""
    require(type(enrollment) is PublisherEnrollment)
    d = enrollment.checked().decision
    payload = {
        "kind": _RESET_KIND if enrollment.reset else (_MAIL_KIND if enrollment.for_mail else _HANDOFF_KIND), "desktop_id": enrollment.desktop_id,
        "group_id": enrollment.group_id, "account_id": d.account_id,
        "publisher_id": d.publisher_id, "installation_id": d.installation_id,
        "epoch_id": d.epoch_id, "sequence": d.sequence, "issued": d.issued,
        "expires": d.expires,
    }
    if enrollment.reset:
        payload["revision"] = d.revision
    if enrollment.role != "publisher":
        payload["role"] = enrollment.role
    return json.dumps(payload, ensure_ascii=True, sort_keys=True, separators=(",", ":")).encode("ascii")


def decode_publisher_enrollment(raw):
    """Parse a bounded message. Parsing is not authorization or freshness."""
    require(type(raw) is bytes and 0 < len(raw) <= _MAX_HANDOFF_BYTES)
    payload = json.loads(raw.decode("ascii"), object_pairs_hook=_unique)
    require(type(payload) is dict and payload.get("kind") in (_HANDOFF_KIND, _MAIL_KIND, _RESET_KIND))
    reset = payload["kind"] == _RESET_KIND
    require(payload.keys()-{"role"} == ({
        "kind", "desktop_id", "group_id", "account_id", "publisher_id",
        "installation_id", "epoch_id", "sequence", "issued", "expires",
    } | ({"revision"} if reset else set())))
    value = PublisherEnrollment(payload["desktop_id"], payload["group_id"], Decision(
        payload["account_id"], payload["publisher_id"], payload["installation_id"],
        payload["epoch_id"], payload["revision"] if reset else 1, PURPOSE, payload["sequence"], payload["issued"], payload["expires"],
    ), role=payload.get("role", "publisher"), for_mail=payload["kind"] != _HANDOFF_KIND, reset=reset)
    require(encode_publisher_enrollment(value) == raw)
    return value


def enroll_and_issue(store, gate, enrollment, *, read_desktop, verify_enrollment,
                     freshness_for, deadline, clock=None, _owned_db=None, _allow_fictional_staff=False):
    """Create an account or reissue an expired, unused fictional mail invitation.

    Reissuance requires the same publisher, group and active account revision.
    It cannot change access, replace a passkey or overlap another invitation.
    Publication of the code waits for the independent commit.
    """
    now = clock or (lambda: datetime.now(timezone.utc))
    require(type(store) is HAOSAccountStore and type(enrollment) is PublisherEnrollment
            and callable(verify_enrollment) and callable(freshness_for))
    enrollment.checked()
    require(type(_allow_fictional_staff) is bool
            and (enrollment.role == "publisher" or _allow_fictional_staff))
    d = enrollment.decision
    require(enrollment.desktop_id == store.peers.deployment.installation
            and store.peers.installation_identity() == (d.installation_id, d.epoch_id))
    create = AccountCommand("create",d.account_id,d.publisher_id,0,1)
    activate = AccountCommand("snapshot",d.account_id,d.publisher_id,1,1,
                              role=enrollment.role,group_id=enrollment.group_id,enabled=True)

    def verify():
        stamp = now()
        require(type(stamp) is datetime and stamp.tzinfo is timezone.utc
                and enrollment.transport_current(stamp.timestamp())
                and verify_enrollment(enrollment) is True)

    def preflight(db):
        verify()
        require(not emergency_stopped(db))
        existing = db.execute(
            "SELECT a.account_id,a.publisher_id,a.auth_revision,a.enabled,"
            "s.group_id,s.role,s.state,s.local_deny,p.group_id "
            "FROM accounts a LEFT JOIN account_authorization s USING(account_id) "
            "JOIN publishers p USING(publisher_id) WHERE a.account_id=? OR a.publisher_id=?",
            (d.account_id, d.publisher_id)).fetchall()
        if enrollment.reset:
            require(len(existing) == 1)
            account, publisher, revision, enabled, group, role, state, deny, publisher_group = existing[0]
            require((account,publisher,group,role,deny,publisher_group) ==
                    (d.account_id,d.publisher_id,enrollment.group_id,enrollment.role,0,enrollment.group_id)
                    and type(revision) is int and revision < d.revision
                    and (state,enabled) in (("active",1),("disabled",0)))
            prior = db.execute("""SELECT revision,sequence,issued FROM c13_invitations
                WHERE account_id=?""",(d.account_id,)).fetchone()
            require(prior is None or (prior[0] <= revision and prior[1] < d.sequence and prior[2] <= d.issued))
            require(db.execute("SELECT 1 FROM c14_grants WHERE account_id=? AND expires_at>?",
                               (d.account_id,d.issued)).fetchone() is None)
            from .passkey_auth import MAX_CREDENTIALS, MAX_TOTAL
            require(db.execute("SELECT count(*) FROM b12_credentials WHERE account_id=?",
                (d.account_id,)).fetchone()[0] < MAX_CREDENTIALS
                and db.execute("SELECT count(*) FROM b12_credentials").fetchone()[0] < MAX_TOTAL)
            return AccountCommand("reactivate" if state == "disabled" else "snapshot",
                account,publisher,revision,d.revision,role=role,group_id=group,enabled=True)
        if not existing:
            require(db.execute("SELECT 1 FROM publishers WHERE publisher_id=?",
                               (d.publisher_id,)).fetchone() is None)
            return False
        # The mail transport is issued only for reviewed fictional publishers.
        # Neither the mail branch nor this retry can alter an account snapshot.
        require(enrollment.for_mail and existing == [(
            d.account_id, d.publisher_id, d.revision, 1, enrollment.group_id,
            "publisher", "active", 0, enrollment.group_id)])
        prior = db.execute(
            "SELECT publisher_id,installation_id,epoch_id,revision,purpose,sequence,expires,redemption_hash "
            "FROM c13_invitations WHERE account_id=?", (d.account_id,)).fetchone()
        require(prior is not None and prior[:5] == (
            d.publisher_id, d.installation_id, d.epoch_id, d.revision, d.purpose)
            and prior[5] < d.sequence and prior[6] <= d.issued and prior[7] is None)
        require(db.execute("SELECT 1 FROM b12_credentials WHERE account_id=? LIMIT 1",
                           (d.account_id,)).fetchone() is None)
        return True

    def action(db):
        prior_state = preflight(db)
        reissued = prior_state is True or enrollment.reset

        def verify_account(command, installation, epoch):
            verify()
            expected = (prior_state,) if enrollment.reset else (create, activate)
            return command in expected and (installation, epoch) == (d.installation_id, d.epoch_id)

        def verify_invitation(decision):
            verify()
            return decision == d

        authority = AccountAdministration(db, verify_desktop=verify_account, freshness_for=freshness_for)
        if enrollment.reset:
            authority.apply(prior_state)
            forget_sign_in_on_reset(db,d.account_id)
        elif not reissued:
            db.execute("INSERT INTO groups(group_id,label) VALUES (?,'') ON CONFLICT(group_id) DO NOTHING",
                       (enrollment.group_id,))
            db.execute("INSERT INTO publishers(publisher_id,group_id,label) VALUES (?,?,'')",
                       (d.publisher_id, enrollment.group_id))
            authority.apply(create)
            authority.apply(activate)
        invitations = HAOSPublisherInvitations(store.peers.deployment, authority, clock=now,
                                                verify_desktop_decision=verify_invitation,
                                                _enrollment_role=enrollment.role,
                                                _allow_revoked_replacement=enrollment.reset)._issuer
        token, cutoff = invitations._issue_locked(d, replace_revoked=enrollment.reset)
        verify()
        require(now() < cutoff)
        return token, cutoff, reissued

    code, cutoff, reissued = guarded_account_change(store, gate, read_desktop=read_desktop,
                                           action=action, deadline=deadline, preflight=preflight, _owned_db=_owned_db)
    require(now() < cutoff)
    return PublisherInvitation(BETA_ORIGIN, code, d.account_id, int(cutoff.timestamp()), reissued, enrollment.reset)



def _issued_scope(enrollment, recheck, clock):
    """The exact C13 delivery permits this issuance, not later login or sync."""
    from .access_policy import Freshness

    d = enrollment.decision
    start = datetime.fromtimestamp(d.issued,timezone.utc)
    end = datetime.fromtimestamp(d.expires,timezone.utc)

    def issue_only(state, installation, epoch):
        if ((state.account_id,state.publisher_id,state.group_id,state.revision,state.role,
                state.enabled,state.local_deny,installation,epoch) != (
                    d.account_id,d.publisher_id,enrollment.group_id,d.revision,enrollment.role,True,False,
                    d.installation_id,d.epoch_id)
                or not enrollment.transport_current(clock().timestamp()) or recheck() is not True):
            return None
        return Freshness(installation,epoch,start,end,True)

    return issue_only

def guarded_publisher_receiver(store, gate, *, freshness_for, on_committed, clock=None, _owned_db=None,
                               issuance_scope_only=False, _allow_fictional_staff=False):
    """Connect the private transport to the one-account guarded write.

    The transport supplies the independently checked Desktop version and
    its same-connection revalidation callback. Neither is browser input.
    Account access freshness remains a *separate* trusted provider under
    A04: never derive reusable login/card authority from this enrollment.
    Only the local, trusted caller receives the invitation code, once the
    independent marker has acknowledged the commit. The socket gets a
    boolean receipt and never the code. No route is enabled by this factory.
    """
    require(type(store) is HAOSAccountStore and type(gate) is HAOSVersionGate
            and callable(freshness_for) and callable(on_committed))
    gate.require_role("portal")
    require(type(issuance_scope_only) is bool and type(_allow_fictional_staff) is bool
            and (not _allow_fictional_staff or issuance_scope_only and _owned_db is not None))

    def receive(enrollment, desktop_pointer, recheck, deadline):
        require(type(desktop_pointer) is VersionPointer and desktop_pointer.role == "desktop"
                and callable(recheck))
        enrollment.checked()
        now = clock or (lambda:datetime.now(timezone.utc))
        issue = _issued_scope(enrollment,recheck,now) if issuance_scope_only else freshness_for
        invitation = enroll_and_issue(store, gate, enrollment,
            read_desktop=lambda: desktop_pointer,
            verify_enrollment=lambda candidate: candidate == enrollment and recheck() is True,
            freshness_for=issue, deadline=deadline, clock=now, _owned_db=_owned_db,
            _allow_fictional_staff=_allow_fictional_staff)
        on_committed(invitation)
        return True

    return receive


_DEVICE_ENROLLMENT_KIND = "haos-beta-additional-device-1"


@dataclass(frozen=True)
class DeviceEnrollment:
    """Existing member's additive receipt, never first-login recovery."""
    desktop_id: str
    group_id: str
    role: str
    decision: Decision

    def checked(self):
        from .invitations import DEVICE_INVITATION

        d=self.decision
        uuid(self.desktop_id)
        uuid(self.group_id)
        require(type(self.role) is str and self.role in (GROUP_ROLES|{"publisher"})
                and type(d) is Decision and d.purpose==DEVICE_INVITATION
                and all(type(value) is int and 0<value<2**53 for value in (d.sequence,d.issued,d.expires))
                and type(d.revision) is int and 0<d.revision<=MAX_REVISION
                and 0<d.expires-d.issued<=TTL)
        for value in (d.account_id,d.publisher_id,d.installation_id,d.epoch_id):
            uuid(value)
        return self

    def transport_current(self, stamp):
        d=self.decision
        return d.issued<=stamp<min(d.expires,d.issued+ENROLLMENT_SECONDS)


def encode_device_enrollment(enrollment):
    require(type(enrollment) is DeviceEnrollment)
    d=enrollment.checked().decision
    packet=dict(vars(d),kind=_DEVICE_ENROLLMENT_KIND,desktop_id=enrollment.desktop_id,
                group_id=enrollment.group_id,role=enrollment.role)
    raw=json.dumps(packet,ensure_ascii=True,sort_keys=True,separators=(",",":")).encode("ascii")
    require(len(raw)<=_MAX_HANDOFF_BYTES)
    return raw


def decode_device_enrollment(raw):
    require(type(raw) is bytes and 0<len(raw)<=_MAX_HANDOFF_BYTES)
    data=json.loads(raw.decode("ascii"),object_pairs_hook=_unique)
    require(type(data) is dict and data.keys()==set(Decision.__dataclass_fields__)|
            {"kind","desktop_id","group_id","role"} and data.pop("kind")==_DEVICE_ENROLLMENT_KIND)
    desktop,group,role=(data.pop(key) for key in ("desktop_id","group_id","role"))
    value=DeviceEnrollment(desktop,group,role,Decision(**data))
    require(encode_device_enrollment(value)==raw)
    return value


def issue_guarded_device_enrollment(store,gate,enrollment,*,read_desktop,verify_enrollment,
                                    deadline,clock=None,_owned_db=None):
    """Issue only against the exact paired decision and committed witness."""
    from .invitations import (DEVICE_ATTEMPTS_SCHEMA,DEVICE_INVITATION_SCHEMA,DeviceInvitations,
                              device_attempt_table,device_invitation_table)

    now=clock or (lambda:datetime.now(timezone.utc))
    require(type(store) is HAOSAccountStore and type(enrollment) is DeviceEnrollment
            and callable(verify_enrollment))
    d=enrollment.checked().decision
    require(enrollment.desktop_id==store.peers.deployment.installation
            and store.peers.installation_identity()==(d.installation_id,d.epoch_id))

    def verify():
        stamp=now()
        require(type(stamp) is datetime and stamp.tzinfo is timezone.utc
                and enrollment.transport_current(stamp.timestamp())
                and verify_enrollment(enrollment) is True)
        return True

    def make_ledger(db):
        verify()
        require(not emergency_stopped(db))
        authority=AccountAdministration(db,freshness_for=_issued_scope(enrollment,verify,now))
        return DeviceInvitations(db,authority,clock=now,verify_decision=lambda decision:decision==d and verify())

    def preflight(db):
        make_ledger(db).preflight_issue(d)

    def apply(db):
        ledger=make_ledger(db)
        if not device_invitation_table(db):
            db.execute(DEVICE_INVITATION_SCHEMA)
        if not device_attempt_table(db):
            db.execute(DEVICE_ATTEMPTS_SCHEMA)
        code=ledger.issue_locked(d)
        verify()
        return code

    code=guarded_account_change(store,gate,read_desktop=read_desktop,
                                action=apply,deadline=deadline,preflight=preflight,_owned_db=_owned_db)
    verify()
    return PublisherInvitation(BETA_ORIGIN,code,d.account_id,d.expires)
