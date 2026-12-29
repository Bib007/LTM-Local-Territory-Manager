"""Role-owned Portal account commit coordination at the HAOS data boundary."""
from contextlib import nullcontext
from dataclasses import dataclass
import hmac
import json

from .access_policy import require
from .haos_account_store import HAOSAccountStore, APPLICATION_ID, SCHEMA_VERSION, _LAST_SIGN_IN, last_sign_in_table, _GROUP_QUARANTINE, group_quarantine_table, _GROUP_TARGET_READY, group_target_ready_table, _GROUP_RECOVERY_TICKET, group_recovery_ticket_table, _GROUP_REGISTRATION, group_registration_table, _GROUP_PENDING_REMAP, group_pending_remap_table
from .storage import _slot_owned
from .haos_version_gate import HAOSVersionGate, VersionPointer

# Protected account state only. TEMP sessions and authentication rate counters
# are not authority. The digest never leaves a field value outside this app.
_TABLES = ("instance", "haos_installation", "groups", "publishers", "accounts",
           "account_authorization", "b12_credentials", "c13_invitations", "c18_emergency_stop")


def _digest(db, key):
    from .invitations import device_invitation_table
    from .haos_account_store import passkey_labels_table

    value = hmac.new(key, b"ltm-haos-account-version-v1\0", "sha256")
    for name in (_TABLES + (("haos_last_sign_in",) if last_sign_in_table(db) else ())
                 + (("haos_group_quarantine",) if group_quarantine_table(db) else ())
                 + (("haos_group_target_ready",) if group_target_ready_table(db) else ())
                 + (("haos_group_recovery_ticket",) if group_recovery_ticket_table(db) else ())
                 + (("haos_group_registration",) if group_registration_table(db) else ())
                  + (("haos_group_pending_remap",) if group_pending_remap_table(db) else ())
                 + (("device_invitations",) if device_invitation_table(db) else ())
                 + (("haos_passkey_labels",) if passkey_labels_table(db) else ())):
        value.update(name.encode("ascii") + b"\0")
        # Additive invitations share an account, so order by their full key.
        order="account_id,sequence" if name=="device_invitations" else "1"
        for row in db.execute("SELECT * FROM " + name + " ORDER BY " + order):
            value.update(json.dumps(row, ensure_ascii=True, separators=(",", ":"),
                default=lambda data: {"sqlite_blob":bytes(data).hex()}).encode("ascii") + b"\n")
    return value.hexdigest()


def record_committed_sign_in(db, account_id, revision, stamp):
    """Called only inside the guarded auth success writer, not a browser route."""
    require(db.in_transaction and type(stamp) is int and 0 < stamp <= 253402300799)
    require(db.execute("SELECT auth_revision,enabled FROM accounts WHERE account_id=?",
                       (account_id,)).fetchone() == (revision,1))
    if not last_sign_in_table(db):
        db.execute(_LAST_SIGN_IN)
    db.execute("""INSERT INTO haos_last_sign_in VALUES(?,?,?)
        ON CONFLICT(account_id) DO UPDATE SET revision=excluded.revision,utc_stamp=excluded.utc_stamp
        WHERE excluded.revision>revision OR (excluded.revision=revision AND excluded.utc_stamp>=utc_stamp)""",
        (account_id,revision,stamp))


def forget_sign_in_on_reset(db, account_id):
    require(db.in_transaction)
    if last_sign_in_table(db):
        db.execute("DELETE FROM haos_last_sign_in WHERE account_id=?",(account_id,))


def read_current_sign_in(db, account_id, revision):
    if not last_sign_in_table(db):
        return None
    row = db.execute("SELECT utc_stamp FROM haos_last_sign_in WHERE account_id=? AND revision=?",
                     (account_id,revision)).fetchone()
    return row[0] if row is not None else None


def _pointer(db):
    row = db.execute("SELECT revision,digest_key FROM haos_account_version WHERE singleton=1").fetchone()
    require(row is not None and type(row[1]) is bytes and len(row[1]) == 32)
    value = VersionPointer("portal", row[0], _digest(db, row[1]))
    value.request_value()
    return value


def portal_account_pointer(store):
    require(type(store) is HAOSAccountStore)
    with store.open() as db:
        return _pointer(db)


def guarded_account_change(store, gate, *, read_desktop, action, deadline, preflight=None, _owned_db=None):
    """Serialize a single account change; no success before the external commit.

    read_desktop is the existing trusted peer-journal observation, not an
    account/browser value. action is a local service operation written to
    this exact transaction; it must not return a result before this returns.
    A crashed or ambiguous write leaves the independent marker held. There
    is deliberately no automatic release, repair, or retry.
    """
    require(type(store) is HAOSAccountStore and type(gate) is HAOSVersionGate
            and callable(read_desktop) and callable(action)
            and (preflight is None or callable(preflight)))
    gate.require_role("portal")

    def snapshot(db):
        peer = read_desktop()
        require(type(peer) is VersionPointer and peer.role == "desktop")
        return (peer, _pointer(db))

    if _owned_db is not None:
        # The account runtime already holds this exact slot on this thread.
        # Do not relax the interprocess lock or accept a secondary connection.
        require(_slot_owned(store.folder) and not _owned_db.in_transaction
                and _owned_db.execute("PRAGMA database_list").fetchone()[2] == str(store.path)
                and _owned_db.execute("PRAGMA application_id").fetchone()[0] == APPLICATION_ID
                and _owned_db.execute("PRAGMA user_version").fetchone()[0] == SCHEMA_VERSION)
    with (store.open() if _owned_db is None else nullcontext(_owned_db)) as db:
        if preflight is not None:
            # Expected denials must not leave the independent marker held.
            # The action revalidates the same authority after acquiring it.
            db.execute("BEGIN IMMEDIATE")
            try:
                changes = db.total_changes
                preflight(db)
                require(db.in_transaction and db.total_changes == changes)
            finally:
                db.rollback()
        before = snapshot(db)
        gate.verify_current(lambda: snapshot(db), deadline=deadline)
        ticket = gate.begin_write(before, deadline=deadline)
        require(snapshot(db) == before)
        db.execute("BEGIN IMMEDIATE")
        try:
            require(_pointer(db) == before[1])
            result = action(db)
            require(db.in_transaction)
            db.execute("UPDATE haos_account_version SET revision=revision+1 WHERE singleton=1")
            committed = _pointer(db)
            require(committed.revision == before[1].revision+1)
            gate._live(deadline)
            db.commit()
        except BaseException:
            if db.in_transaction:
                db.rollback()
            raise
        after = snapshot(db)
        require(after == (before[0], committed))
        gate.finish_write(ticket, after, deadline=deadline)
        return result


def adopt_verified_group_retirement(store, gate, *, witnessed, read_desktop, deadline, _owned_db=None):
    """Only a current paired F71 retirement may close the matching old Portal generation."""
    from .account_administration import AccountAdministration,AccountCommand
    from .haos_peer_transport import GroupIntentQuery,VerifiedDesktopScope,VerifiedGroupRetirement

    require(type(witnessed) is VerifiedGroupRetirement and callable(read_desktop))
    scope,query=witnessed.scope,witnessed.query
    require(type(scope) is VerifiedDesktopScope and type(query) is GroupIntentQuery and query.checked()==query
            and scope.enabled is False and scope.role=="publisher"
            and (scope.publisher_id,scope.group_id,scope.revision)
                ==(query.publisher_id,query.old_group_id,query.access_revision+1)
            and (scope.installation_id,scope.epoch_id)==store.peers.installation_identity()
            and 1 < witnessed.retired_at_desktop_revision <= scope.desktop_pointer.revision
            and read_desktop()==scope.desktop_pointer)
    command=AccountCommand("disable",scope.account_id,scope.publisher_id,query.access_revision,scope.revision)

    def verify(db):
        require(_pointer(db)==witnessed.portal_pointer and read_desktop()==scope.desktop_pointer)
        previous=AccountAdministration(db).state(scope.account_id)
        require(previous is not None and previous.enabled is True and previous.local_deny is False
                and (previous.publisher_id,previous.group_id,previous.revision,previous.role)
                    ==(scope.publisher_id,scope.group_id,query.access_revision,"publisher")
                and (not group_quarantine_table(db) or db.execute(
                    "SELECT 1 FROM haos_group_quarantine WHERE account_id=?",(scope.account_id,)).fetchone() is None))

    def apply(db):
        verify(db)
        after=AccountAdministration(db,verify_desktop=lambda c,i,e:
            c==command and (i,e)==(scope.installation_id,scope.epoch_id)).apply(command)
        require(after.enabled is False and after.revision==scope.revision and after.group_id==scope.group_id)
        forget_sign_in_on_reset(db,scope.account_id)
        if not group_quarantine_table(db):
            db.execute(_GROUP_QUARANTINE)
        db.execute("INSERT INTO haos_group_quarantine VALUES (?,?,?,?,?,?)",
            (scope.account_id,scope.publisher_id,scope.group_id,query.target_group,
             scope.revision,witnessed.retired_at_desktop_revision))
        return {"status":"old_scope_quarantined"}

    return guarded_account_change(store,gate,read_desktop=read_desktop,action=apply,
                                  preflight=verify,deadline=deadline,_owned_db=_owned_db)


def stage_verified_group_target(store, gate, *, witnessed, read_desktop, deadline, _owned_db=None):
    """Stage recovery scope only. This cannot issue an invite or enable login."""
    from .access_policy import uuid
    from .account_administration import AccountAdministration
    from .haos_peer_transport import GroupIntentQuery,VerifiedDesktopScope,VerifiedGroupRetirement

    require(type(witnessed) is VerifiedGroupRetirement and callable(read_desktop))
    scope,query,target=witnessed.scope,witnessed.query,witnessed.target_group_id
    require(type(scope) is VerifiedDesktopScope and type(query) is GroupIntentQuery and query.checked()==query
            and uuid(target)==target and target!=scope.group_id and scope.enabled is False and scope.role=="publisher"
            and (scope.publisher_id,scope.group_id,scope.revision)
                ==(query.publisher_id,query.old_group_id,query.access_revision+1)
            and (scope.installation_id,scope.epoch_id)==store.peers.installation_identity()
            and 1 < witnessed.retired_at_desktop_revision < scope.desktop_pointer.revision)

    def verify(db):
        require(_pointer(db)==witnessed.portal_pointer and read_desktop()==scope.desktop_pointer
                and group_quarantine_table(db))
        state=AccountAdministration(db).state(scope.account_id)
        require(state is not None and state.enabled is False and state.state=="disabled" and state.local_deny is False
                and (state.publisher_id,state.group_id,state.revision,state.role)
                    ==(scope.publisher_id,scope.group_id,scope.revision,"publisher"))
        quarantine=db.execute("""SELECT publisher_id,old_group_id,target_group,access_revision,desktop_revision
            FROM haos_group_quarantine WHERE account_id=?""",(scope.account_id,)).fetchone()
        require(quarantine==(scope.publisher_id,scope.group_id,query.target_group,scope.revision,
                            witnessed.retired_at_desktop_revision))
        label=db.execute("SELECT label FROM groups WHERE group_id=?",(target,)).fetchone()
        aliases=db.execute("SELECT group_id FROM groups WHERE label=?",(query.target_group,)).fetchall()
        require(label in (("",),(query.target_group,))
                and (aliases==[(target,)] if label==(query.target_group,) else aliases==[]))
        if label==("",):
            # Stock enrollment leaves the label blank. Bind it only to the
            # independently reviewed exact UUID of an existing enabled member.
            require(db.execute("""SELECT 1 FROM accounts a JOIN account_authorization b USING(account_id)
                WHERE b.group_id=? AND a.enabled=1 AND b.local_deny=0 LIMIT 1""",(target,)).fetchone() is not None)
        require(not db.execute("SELECT 1 FROM b12_credentials WHERE account_id=? AND revoked=0",
                                   (scope.account_id,)).fetchall()
                and (not group_target_ready_table(db) or db.execute("SELECT 1 FROM haos_group_target_ready WHERE account_id=?",
                     (scope.account_id,)).fetchone() is None))
        return label[0]

    def record(db):
        label=verify(db)
        if not label:
            require(db.execute("UPDATE groups SET label=? WHERE group_id=? AND label=''",
                               (query.target_group,target)).rowcount==1)
        if not group_target_ready_table(db):
            db.execute(_GROUP_TARGET_READY)
        db.execute("INSERT INTO haos_group_target_ready VALUES (?,?,?,?,?)",
            (scope.account_id,target,query.target_group,scope.revision,scope.desktop_pointer.revision))
        return {"status":"target_recovery_prepared"}

    return guarded_account_change(store,gate,read_desktop=read_desktop,action=record,
                                  preflight=verify,deadline=deadline,_owned_db=_owned_db)


def _check_transfer_recovery_scope(store, witnessed, read_desktop):
    from .access_policy import uuid
    from .haos_peer_transport import GroupIntentQuery,VerifiedDesktopScope,VerifiedGroupRetirement
    require(type(witnessed) is VerifiedGroupRetirement and callable(read_desktop))
    scope,query,target=witnessed.scope,witnessed.query,witnessed.target_group_id
    require(type(scope) is VerifiedDesktopScope and type(query) is GroupIntentQuery and query.checked()==query
            and uuid(target)==target and target!=scope.group_id and scope.enabled is False and scope.role=="publisher"
            and (scope.publisher_id,scope.group_id,scope.revision)
                ==(query.publisher_id,query.old_group_id,query.access_revision+1)
            and (scope.installation_id,scope.epoch_id)==store.peers.installation_identity()
            and 1 < witnessed.retired_at_desktop_revision < scope.desktop_pointer.revision)
    return scope,query,target


def _require_closed_transfer_scope(db, witnessed, read_desktop):
    from .account_administration import AccountAdministration
    from .invitations import invitation_credentials_clear
    scope,query,target=witnessed.scope,witnessed.query,witnessed.target_group_id
    require(_pointer(db)==witnessed.portal_pointer and read_desktop()==scope.desktop_pointer
            and group_quarantine_table(db) and group_target_ready_table(db))
    state=AccountAdministration(db).state(scope.account_id)
    require(state is not None and state.state=="disabled" and state.enabled is False and not state.local_deny
            and (state.publisher_id,state.group_id,state.revision,state.role)
                ==(scope.publisher_id,scope.group_id,scope.revision,"publisher"))
    require(db.execute("""SELECT publisher_id,old_group_id,target_group,access_revision,desktop_revision
        FROM haos_group_quarantine WHERE account_id=?""",(scope.account_id,)).fetchone()
        ==(scope.publisher_id,scope.group_id,query.target_group,scope.revision,witnessed.retired_at_desktop_revision))
    require(db.execute("""SELECT target_group_id,target_label,access_revision,desktop_revision
        FROM haos_group_target_ready WHERE account_id=?""",(scope.account_id,)).fetchone()
        ==(target,query.target_group,scope.revision,scope.desktop_pointer.revision)
        or (witnessed.pending_credential_digest is not None and db.execute("""SELECT 1 FROM haos_group_target_ready
            WHERE account_id=? AND target_group_id=? AND target_label=? AND access_revision=? AND desktop_revision<?""",
            (scope.account_id,target,query.target_group,scope.revision,scope.desktop_pointer.revision)).fetchone() is not None))
    require(db.execute("SELECT group_id FROM groups WHERE label=?",(query.target_group,)).fetchall()==[(target,)]
            and invitation_credentials_clear(db,scope.account_id,scope.revision,allow_revoked_replacement=True))


def _registration_context(evidence):
    from . import content_profile as p
    return p.digest({name:getattr(evidence,name) for name in ("client_id","signing_kid","encryption_kid",
        "server_signing_kid","server_encryption_kid","installation_id","epoch_id","session_id","origin",
        "contract_version")})


@dataclass(frozen=True, repr=False)
class CommittedGroupRecoveryHandoff:
    """In-memory result for the trusted owner after an exact guarded commit."""
    code: str
    expires_at: int


def transfer_recovery_invitation(store, gate, *, witnessed, read_desktop, deadline, redemption=None,
                                 clock=None, _owned_db=None, _browser_db=None, _include_expiry=False,
                                 _replace_expired_unused=False):
    """Private C13 issuance or redemption; the browser never receives an issued code."""
    from datetime import datetime, timezone
    from . import content_profile as p
    from .account_administration import AccountAdministration
    from .content_transport import VerifiedEnvelope
    from .haos_deployment import BETA_ORIGIN, isolated_owned_login_image
    from .haos_peer_transport import VerifiedGroupRetirement
    from .invitations import Decision,Invitations,PURPOSE,_token_digest,charge_invitation
    from .session_security import Context

    require(not isolated_owned_login_image() and type(witnessed) is VerifiedGroupRetirement and callable(read_desktop)
            and type(_include_expiry) is bool and type(_replace_expired_unused) is bool
            and (not _replace_expired_unused or _include_expiry and redemption is None)
            and (redemption is None or (not _include_expiry and type(redemption) is tuple and len(redemption)==2)))
    scope,query,target=_check_transfer_recovery_scope(store,witnessed,read_desktop)
    clock=clock or (lambda:datetime.now(timezone.utc))
    issued=int(clock().timestamp())

    def closed_scope(db):
        _require_closed_transfer_scope(db,witnessed,read_desktop)

    def prepare(db):
        closed_scope(db)
        row=db.execute("""SELECT target_group_id,revision,sequence,issued,expires,state FROM haos_group_recovery_ticket
            WHERE account_id=?""",(scope.account_id,)).fetchone() if group_recovery_ticket_table(db) else None
        if redemption is None:
            existing=db.execute("""SELECT sequence,issued,revision,redemption_hash,expires,
                publisher_id,installation_id,epoch_id,purpose,token_hash FROM c13_invitations WHERE account_id=?""",
                (scope.account_id,)).fetchone()
            if row is not None:
                # A separately reviewed send may replace precisely the expired
                # unused code for this same closed transfer. It is not a reset
                # of the account, its access revision, or the attempt journal.
                require(_replace_expired_unused and row[:2]==(target,scope.revision)
                        and row[5]=="issued" and row[3]<row[4]<=issued
                        and existing is not None and existing[:9]==(
                            row[2],row[3],scope.revision,None,row[4],scope.publisher_id,
                            scope.installation_id,scope.epoch_id,PURPOSE)
                        and existing[9] is not None
                        and (not group_registration_table(db) or db.execute(
                            "SELECT 1 FROM haos_group_registration WHERE account_id=?",
                            (scope.account_id,)).fetchone() is None))
            elif existing is not None:
                require(issued>=existing[1] and scope.revision>existing[2])
            return Decision(scope.account_id,scope.publisher_id,scope.installation_id,scope.epoch_id,
                scope.revision,PURPOSE,1 if existing is None else existing[0]+1,issued,issued+60)
        ctx,evidence=redemption
        require(type(ctx) is Context and type(evidence) is VerifiedEnvelope and ctx.kind=="pre_auth"
                and (ctx.account_id,ctx.publisher_id,ctx.revision)==(None,None,None) and evidence.operation==PURPOSE
                and (evidence.installation_id,evidence.epoch_id,evidence.session_id,evidence.auth_revision)
                    ==(scope.installation_id,scope.epoch_id,ctx.session_id,None)
                and (ctx.installation_id,ctx.epoch_id)==(scope.installation_id,scope.epoch_id)
                and evidence.origin==BETA_ORIGIN and evidence.contract_version=="1.0.0"
                and evidence.issued_at<=issued<evidence.expires_at
                and row is not None and row[:2]==(target,scope.revision) and row[5]=="issued"
                and row[3]<=issued<row[4])
        body=p.loads(evidence.body)
        require(p.canonical(body)==evidence.body and p.digest(body)==evidence.payload_sha256)
        found=db.execute("""SELECT account_id,publisher_id,installation_id,epoch_id,revision,purpose,sequence,issued,expires
              FROM c13_invitations WHERE token_hash=? AND redemption_hash IS NULL""",(_token_digest(body),)).fetchone()
        require(found==(scope.account_id,scope.publisher_id,scope.installation_id,scope.epoch_id,
                        scope.revision,PURPOSE,*row[2:5]))
        active=db.execute("""SELECT count(*),max(attempted_at) FROM c13_attempts
            WHERE account_id=? AND attempted_at>?""",(scope.account_id,issued-600)).fetchone()
        require(active[0]<5 and (active[1] is None or active[1]<=issued)
                and not db.execute("SELECT 1 FROM c13_attempts WHERE account_id=? AND request_hash=?",
                                   (scope.account_id,evidence.request_hash)).fetchone())
        return Decision(*found)

    def apply(db):
        decision=prepare(db)
        class RecoveryOnlyC13(Invitations):
            def _authorize(self,candidate):
                # This private adapter replaces enabled-account authorization
                # with the exact quarantined target proof, only here.
                require(candidate==decision and self.authority._instance()==(scope.installation_id,scope.epoch_id))
                closed_scope(self.db)
                now=self.clock()
                require(now.tzinfo is timezone.utc and candidate.issued<=now.timestamp()<candidate.expires)
                rate=self.db.execute("SELECT last_utc_ms FROM b12_rate_state WHERE singleton=1").fetchone()
                require(rate is None or int(now.timestamp()*1000)>=rate[0])
                return datetime.fromtimestamp(candidate.expires,timezone.utc)

        issuer=RecoveryOnlyC13(db,AccountAdministration(db),clock=clock,allow_revoked_replacement=True)
        if redemption is None:
            token,_=issuer._issue_locked(decision,replace_revoked=True)
            if not group_recovery_ticket_table(db):
                db.execute(_GROUP_RECOVERY_TICKET)
            changed=db.execute("""INSERT INTO haos_group_recovery_ticket
                VALUES (:account,:target,:revision,:sequence,:issue,:expiry,'issued')
                ON CONFLICT(account_id) DO UPDATE SET sequence=excluded.sequence,issued=excluded.issued,
                    expires=excluded.expires
                WHERE :replace=1 AND target_group_id=excluded.target_group_id AND revision=excluded.revision
                    AND state='issued' AND sequence+1=excluded.sequence AND expires<=excluded.issued""",
                dict(account=scope.account_id,target=target,revision=scope.revision,sequence=decision.sequence,
                     issue=decision.issued,expiry=decision.expires,replace=int(_replace_expired_unused))).rowcount
            require(changed==1)
            if _include_expiry:
                return CommittedGroupRecoveryHandoff(token,decision.expires)
            return token
        ctx,evidence=redemption
        charge_invitation(db,p.loads(evidence.body),evidence.request_hash,issued)
        binding=issuer.verify_grant(ctx,evidence)
        require(db.execute("""UPDATE haos_group_recovery_ticket SET state='redeemed'
            WHERE account_id=? AND state='issued'""",(scope.account_id,)).rowcount==1)
        from secrets import token_bytes
        from urllib.parse import urlsplit
        from uuid import UUID
        from .passkey_auth import MAX_CREDENTIALS,MAX_TOTAL
        require(db.execute("SELECT count(*) FROM b12_credentials WHERE account_id=?",
                           (scope.account_id,)).fetchone()[0]<MAX_CREDENTIALS
                and db.execute("SELECT count(*) FROM b12_credentials").fetchone()[0]<MAX_TOTAL)
        if not group_registration_table(db):
            db.execute(_GROUP_REGISTRATION)
        challenge=token_bytes(32)
        expiry=min(decision.expires,evidence.expires_at)
        require(issued<expiry)
        db.execute("INSERT INTO haos_group_registration VALUES (?,?,?,?,NULL,NULL,NULL)",
                   (scope.account_id,challenge,_registration_context(evidence),expiry))
        return binding,{"kind":"registration","publicKey":{
            "challenge":p.b64(challenge),"rp":{"id":urlsplit(BETA_ORIGIN).hostname,"name":"LTM Portal"},
            "user":{"id":p.b64(UUID(scope.account_id).bytes),"name":scope.account_id,"displayName":"LTM account"},
            "pubKeyCredParams":[{"type":"public-key","alg":-7}],
            "authenticatorSelection":{"residentKey":"required","userVerification":"required"},
            # The closed-scope check above permits only revoked prior keys.
            # The browser converts this descriptor list before calling WebAuthn.
            "excludeCredentials":[],"attestation":"none","timeout":(expiry-issued)*1000}}

    if _browser_db is not None:
        require(redemption is not None and _owned_db is None and _slot_owned(store.folder)
                and _browser_db.in_transaction and _browser_db.execute("PRAGMA database_list").fetchone()[2]==str(store.path))
        return apply(_browser_db)
    return guarded_account_change(store,gate,read_desktop=read_desktop,action=apply,preflight=prepare,
                                  deadline=deadline,_owned_db=_owned_db)


def complete_staged_transfer_registration(store,gate,*,witnessed,read_desktop,evidence,deadline,clock=None,_owned_db=None,_browser_db=None):
    """Verify a fresh B12 authenticator into quarantine; return no session or credential."""
    from datetime import datetime,timezone
    from urllib.parse import urlsplit
    from . import content_profile as p
    from .content_transport import VerifiedEnvelope
    from .haos_deployment import BETA_ORIGIN,isolated_owned_login_image
    from .passkey_auth import verify_registration_material,MAX_CREDENTIALS,MAX_TOTAL

    require(not isolated_owned_login_image() and type(evidence) is VerifiedEnvelope
            and evidence.operation=="auth.complete" and evidence.origin==BETA_ORIGIN
            and evidence.contract_version=="1.0.0" and evidence.auth_revision is None)
    scope,_,_=_check_transfer_recovery_scope(store,witnessed,read_desktop)
    require((evidence.installation_id,evidence.epoch_id)==(scope.installation_id,scope.epoch_id))
    clock=clock or (lambda:datetime.now(timezone.utc))
    body=p.loads(evidence.body)
    require(type(body) is dict and body.keys()=={"credential"} and p.canonical(body)==evidence.body
            and p.digest(body)==evidence.payload_sha256)
    context=_registration_context(evidence)
    verified=None

    def check(db):
        _require_closed_transfer_scope(db,witnessed,read_desktop)
        require(group_registration_table(db) and group_recovery_ticket_table(db))
        row=db.execute("""SELECT s.challenge,s.client_context,s.expiry,s.credential_id
            FROM haos_group_registration s JOIN haos_group_recovery_ticket r USING(account_id)
            WHERE s.account_id=? AND r.state='redeemed'""",(scope.account_id,)).fetchone()
        now=clock()
        require(now.tzinfo is timezone.utc and row is not None and row[1]==context and row[3] is None
                and evidence.issued_at<=now.timestamp()<min(evidence.expires_at,row[2]))
        return row[0]

    def verify(db):
        nonlocal verified
        verified=verify_registration_material(body["credential"],challenge=check(db),origin=BETA_ORIGIN,
                                              rp_id=urlsplit(BETA_ORIGIN).hostname)
        require(not db.execute("SELECT 1 FROM b12_credentials WHERE credential_id=?",(verified.credential_id,)).fetchall()
                and not db.execute("SELECT 1 FROM haos_group_registration WHERE credential_id=?",
                                   (verified.credential_id,)).fetchall()
                and db.execute("SELECT count(*) FROM b12_credentials WHERE account_id=?",
                               (scope.account_id,)).fetchone()[0]<MAX_CREDENTIALS
                and db.execute("""SELECT (SELECT count(*) FROM b12_credentials)+
                    (SELECT count(*) FROM haos_group_registration WHERE credential_id IS NOT NULL)""").fetchone()[0]<MAX_TOTAL)

    def persist(db):
        check(db)
        require(verified is not None and db.execute("""UPDATE haos_group_registration
            SET credential_id=?,public_key=?,sign_count=? WHERE account_id=? AND credential_id IS NULL""",
            (verified.credential_id,verified.credential_public_key,verified.sign_count,scope.account_id)).rowcount==1)
        return {"status":"credential_staged"}

    if _browser_db is not None:
        require(_owned_db is None and _slot_owned(store.folder) and _browser_db.in_transaction
                and _browser_db.execute("PRAGMA database_list").fetchone()[2]==str(store.path))
        verify(_browser_db)
        return persist(_browser_db)
    return guarded_account_change(store,gate,read_desktop=read_desktop,action=persist,preflight=verify,
                                  deadline=deadline,_owned_db=_owned_db)


def _pending_credential_digest(db,scope,target):
    from . import content_profile as p
    require(group_registration_table(db) and group_recovery_ticket_table(db))
    row=db.execute("""SELECT s.credential_id,s.public_key,s.sign_count,r.sequence FROM haos_group_registration s
        JOIN haos_group_recovery_ticket r USING(account_id) WHERE s.account_id=?
        AND r.state='redeemed' AND r.target_group_id=? AND r.revision=?""",
        (scope.account_id,target,scope.revision)).fetchone()
    require(row is not None and type(row[0]) is bytes and type(row[1]) is bytes and type(row[2]) is int
            and not db.execute("SELECT 1 FROM b12_credentials WHERE credential_id=?",(row[0],)).fetchall())
    return p.digest({"account":scope.account_id,"publisher":scope.publisher_id,"old":scope.group_id,
                    "target":target,"revision":scope.revision,"epoch":scope.epoch_id,"sequence":row[3],
                    "credential_id":p.b64(row[0]),"public_key":p.b64(row[1]),"sign_count":row[2]})


def read_staged_target_credential(store, gate, *, witnessed, read_desktop, deadline, _owned_db=None):
    from .haos_peer_transport import StagedTargetCredential
    scope,_,target=_check_transfer_recovery_scope(store,witnessed,read_desktop)
    gate.require_role("portal")
    if _owned_db is not None:
        require(_slot_owned(store.folder) and not _owned_db.in_transaction
                and _owned_db.execute("PRAGMA database_list").fetchone()[2]==str(store.path))
    with (store.open() if _owned_db is None else nullcontext(_owned_db)) as db:
        db.execute("BEGIN")
        try:
            _require_closed_transfer_scope(db,witnessed,read_desktop)
            gate.verify_current(lambda:(read_desktop(),_pointer(db)),deadline=deadline)
            return StagedTargetCredential(witnessed,_pending_credential_digest(db,scope,target)).checked()
        finally:
            db.rollback()


def accept_pending_target_remap(store,gate,*,witnessed,read_desktop,deadline,_owned_db=None):
    """Commit both owner observations while still quarantined and unmapped."""
    from .haos_peer_transport import StagedTargetCredential
    scope,_,target=_check_transfer_recovery_scope(store,witnessed,read_desktop)
    digest=StagedTargetCredential(witnessed,witnessed.pending_credential_digest).checked().digest
    value=(scope.account_id,target,digest,scope.revision)
    result={"status":"pending_remap_confirmed"}

    def current(db):
        _require_closed_transfer_scope(db,witnessed,read_desktop)
        require(_pending_credential_digest(db,scope,target)==digest)
        return db.execute("SELECT * FROM haos_group_pending_remap WHERE account_id=?",
                          (scope.account_id,)).fetchone() if group_pending_remap_table(db) else None

    if _owned_db is not None:
        require(_slot_owned(store.folder) and not _owned_db.in_transaction
                and _owned_db.execute("PRAGMA database_list").fetchone()[2]==str(store.path))
    with (store.open() if _owned_db is None else nullcontext(_owned_db)) as db:
        db.execute("BEGIN")
        try:
            prior=current(db)
            if prior is not None:
                require(prior==value)
                gate.verify_current(lambda:(read_desktop(),_pointer(db)),deadline=deadline)
                return result
        finally:
            db.rollback()

    def verify(db):
        require(current(db) is None)

    def record(db):
        verify(db)
        if not group_pending_remap_table(db):
            db.execute(_GROUP_PENDING_REMAP)
        db.execute("INSERT INTO haos_group_pending_remap VALUES (?,?,?,?)",value)
        return result

    return guarded_account_change(store,gate,read_desktop=read_desktop,action=record,preflight=verify,
                                  deadline=deadline,_owned_db=_owned_db)


def read_committed_group_side_plan(store,gate,*,witnessed,read_desktop,deadline,_owned_db=None):
    """A fresh private side-worker capability, never committed authority."""
    from .haos_peer_transport import CommittedGroupRemap,StagedTargetCredential
    scope,_,target=_check_transfer_recovery_scope(store,witnessed,read_desktop)
    value=StagedTargetCredential(witnessed,witnessed.pending_credential_digest).checked()
    gate.require_role("portal")
    if _owned_db is not None:
        require(_slot_owned(store.folder) and not _owned_db.in_transaction
                and _owned_db.execute("PRAGMA database_list").fetchone()[2]==str(store.path))
    with (store.open() if _owned_db is None else nullcontext(_owned_db)) as db:
        db.execute("BEGIN")
        try:
            _require_closed_transfer_scope(db,witnessed,read_desktop)
            require(group_pending_remap_table(db)
                    and db.execute("SELECT * FROM haos_group_pending_remap WHERE account_id=?",(scope.account_id,)).fetchone()
                        ==(scope.account_id,target,value.digest,scope.revision)
                    and _pending_credential_digest(db,scope,target)==value.digest)
            gate.verify_current(lambda:(read_desktop(),_pointer(db)),deadline=deadline)
            return CommittedGroupRemap(witnessed,value.digest)
        finally:
            db.rollback()


def publish_reviewed_transfer_credential(store, gate, *, plan, target_scope, active_receipts, read_active,
                                         read_desktop, deadline, _owned_db=None):
    """Publish one staged key and target authorization in the same witnessed V1 commit."""
    from urllib.parse import urlsplit

    from . import content_profile as p
    from .account_administration import AccountAdministration
    from .haos_deployment import BETA_ORIGIN
    from .haos_peer_transport import CommittedGroupRemap, VerifiedDesktopScope, checked_active_target_agreement
    from .passkey_auth import MAX_CREDENTIALS, MAX_TOTAL

    require(type(plan) is CommittedGroupRemap and type(target_scope) is VerifiedDesktopScope
            and type(active_receipts) is tuple and len(active_receipts)==3 and callable(read_active))
    witnessed=plan.retired
    scope,_,target=_check_transfer_recovery_scope(store,witnessed,read_desktop)
    revision=scope.revision+1
    require(target_scope.enabled is True and target_scope.invitation is None
            and (target_scope.binding,target_scope.account_id,target_scope.publisher_id,target_scope.group_id,
                 target_scope.role,target_scope.revision)
                ==(scope.binding,scope.account_id,scope.publisher_id,target,"publisher",revision)
            and target_scope.desktop_pointer.revision==scope.desktop_pointer.revision+1
            and read_desktop()==target_scope.desktop_pointer)
    checked_active_target_agreement(plan,*active_receipts,read_current=read_active)

    def verify(db):
        require(read_desktop()==target_scope.desktop_pointer)
        # Verify the old scope locally against the original retirement snapshot.
        # The actual peer pointer above must now be the new committed target.
        _require_closed_transfer_scope(db,witnessed,lambda:scope.desktop_pointer)
        require(group_pending_remap_table(db)
                and db.execute("SELECT * FROM haos_group_pending_remap WHERE account_id=?",(scope.account_id,)).fetchone()
                    ==(scope.account_id,target,plan.credential_digest,scope.revision)
                and _pending_credential_digest(db,scope,target)==plan.credential_digest)
        require(db.execute("SELECT count(*) FROM b12_credentials WHERE account_id=?",(scope.account_id,)).fetchone()[0]
                <MAX_CREDENTIALS and db.execute("SELECT count(*) FROM b12_credentials").fetchone()[0]<MAX_TOTAL
                and not db.execute("SELECT 1 FROM b12_credentials WHERE account_id=? AND revoked=0",
                                   (scope.account_id,)).fetchall())
        return db.execute("""SELECT credential_id,public_key,sign_count,client_context
            FROM haos_group_registration WHERE account_id=?""",(scope.account_id,)).fetchone()

    def publish(db):
        credential,key,count,context=verify(db)
        require(db.execute("UPDATE publishers SET group_id=? WHERE publisher_id=? AND group_id=?",
                           (target,scope.publisher_id,scope.group_id)).rowcount==1)
        require(db.execute("""UPDATE account_authorization SET group_id=?,state='active' WHERE account_id=?
            AND group_id=? AND state='disabled' AND role='publisher' AND local_deny=0""",
            (target,scope.account_id,scope.group_id)).rowcount==1)
        require(db.execute("""UPDATE accounts SET enabled=1,auth_revision=?
            WHERE account_id=? AND publisher_id=? AND enabled=0 AND auth_revision=?""",
            (revision,scope.account_id,scope.publisher_id,scope.revision)).rowcount==1)
        # Keep every old revoked credential and every quarantine/receipt row.
        # Only this verified key is introduced at the new V1 revision.
        left,right,_=active_receipts
        binding=p.digest({"context":context,"target":target,"revision":revision,
                          "adopted":left.event_sha256,"ack":right.commit_id})
        db.execute("""INSERT INTO b12_credentials
            (credential_id,public_key,sign_count,account_id,publisher_id,installation_id,epoch_id,revision,
             origin,rp_id,registration_binding_hash,revoked) VALUES(?,?,?,?,?,?,?,?,?,?,?,0)""",
            (credential,key,count,scope.account_id,scope.publisher_id,scope.installation_id,scope.epoch_id,
             revision,BETA_ORIGIN,urlsplit(BETA_ORIGIN).hostname,binding))
        state=AccountAdministration(db).state(scope.account_id)
        require(state is not None and state.enabled and state.group_id==target and state.revision==revision)
        return {"status":"reviewed_target_credential_published"}

    return guarded_account_change(store,gate,read_desktop=read_desktop,action=publish,deadline=deadline,
                                  preflight=verify,_owned_db=_owned_db)
