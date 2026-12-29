"""B12 synthetic WebAuthn adapter; no ordinary OTP login or public route.

Only the B62 verified-envelope callback boundary is supported. Live challenges
and final deadline checks are TEMP MEMORY. Public credentials, irreversible
revocation and ingress budgets persist in the B08 database. The grant verifier
is trusted server code (future B13/B14), never a client boolean or grant ID.
"""
import hashlib
import ipaddress
import re
import secrets
import sqlite3
import time
from datetime import datetime, timezone
from math import isfinite
from urllib.parse import urlsplit
from uuid import UUID

from webauthn import verify_authentication_response, verify_registration_response
from webauthn.helpers import parse_authentication_credential_json, parse_registration_credential_json
from webauthn.helpers.exceptions import WebAuthnException
from webauthn.helpers.cose import COSEAlgorithmIdentifier

from . import content_profile as p
from .account_administration import AccountAdministration
from .content_transport import ContentTransport, VerifiedEnvelope
from .session_security import Context, VerifiedBinding, TOKEN, _origin

CHALLENGE_TTL = 90
MAX_CREDENTIALS = 16  # Includes revoked tombstones; no automatic reuse/purge.
MAX_TOTAL = 100000
MINUTE_LIMIT = 180
HOUR_LIMIT = 1800
TOKEN_LIMIT = 20


def verify_registration_material(raw, *, challenge, origin, rp_id):
    """Shared real WebAuthn registration verifier; no account or session effects."""
    p.require(type(raw) is dict and raw.get("type")=="public-key" and raw.get("id")==raw.get("rawId")
              and type(raw.get("response")) is dict)
    identity=p.unb64(raw.get("rawId"))
    p.require(1<=len(identity)<=1023)
    client=p.loads(p.unb64(raw["response"].get("clientDataJSON")))
    p.require(type(client) is dict and client.get("crossOrigin",False) is False and "topOrigin" not in client)
    try:
        result=verify_registration_response(credential=parse_registration_credential_json(p.canonical(raw).decode()),
            expected_challenge=challenge,expected_rp_id=rp_id,expected_origin=origin,
            require_user_verification=True,supported_pub_key_algs=[COSEAlgorithmIdentifier.ECDSA_SHA_256])
    except (WebAuthnException,ValueError,TypeError,KeyError):
        raise p.Denied() from None
    p.require(result.credential_id==identity)
    return result


class PasskeyAuth:
    """Trusted callbacks; no connection creation, transaction control or wire API."""

    def __init__(self, db, *, origin, rp_id, verify_grant=None, clock=None, monotonic=None, allow_reviewed_invitation_reset=False):
        self.db = db
        self.origin = _origin(origin)
        # Synthetic profile deliberately permits only the exact HTTPS host,
        # not a parent-domain RP, arbitrary Host header or supplied browser RP.
        p.require(type(rp_id) is str and rp_id == urlsplit(self.origin).hostname
                  and len(rp_id) <= 253 and not rp_id.endswith("."))
        p.require(all(re.fullmatch(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?",label)
                      for label in rp_id.split(".")))
        try:
            ipaddress.ip_address(rp_id)
        except ValueError:
            pass
        else:
            raise p.Denied()
        p.require(rp_id=="localhost" or "." in rp_id)
        self.rp_id = rp_id
        self.verify_grant = verify_grant
        p.require(type(allow_reviewed_invitation_reset) is bool)
        self._allow_reviewed_invitation_reset = allow_reviewed_invitation_reset
        self.clock = clock or (lambda: datetime.now(timezone.utc))
        self.monotonic = monotonic or time.monotonic
        self.last_mono = self.last_utc = -1
        p.require(not db.in_transaction and db.execute("PRAGMA foreign_keys").fetchone()[0] == 1)
        db.execute("PRAGMA temp_store=MEMORY")
        p.require(db.execute("PRAGMA temp_store").fetchone()[0] == 2)
        db.execute("""CREATE TEMP TABLE b12_challenges (
            session_id TEXT PRIMARY KEY NOT NULL, account_id TEXT NOT NULL,
            publisher_id TEXT NOT NULL, revision INTEGER NOT NULL,
            purpose TEXT NOT NULL CHECK(purpose IN ('registration','authentication','invited_registration')),
            binding_hash TEXT NOT NULL, challenge BLOB NOT NULL UNIQUE,
            mono_until REAL NOT NULL, utc_until REAL NOT NULL
        ) STRICT""")
        db.execute("""CREATE TEMP TABLE b12_final_deadlines (
            request_id TEXT PRIMARY KEY NOT NULL, mono_until REAL NOT NULL,
            utc_until REAL NOT NULL
        ) STRICT""")

    def _times(self):
        mono, utc = self.monotonic(), self.clock()
        p.require(type(mono) in (float, int) and isfinite(mono)
                  and isinstance(utc, datetime) and utc.tzinfo is timezone.utc)
        now = utc.timestamp()
        p.require(isfinite(now) and now > 0 and mono >= self.last_mono and now >= self.last_utc)
        self.last_mono, self.last_utc = mono, now
        return mono, now

    def _transaction(self):
        p.require(self.db.in_transaction)

    def charge(self, token):
        """One committed ingress charge per B62 exchange, including failed proof.

        Global minute/hour and opaque high-entropy token buckets survive a
        normal restart. Never treat a rate token digest as a session credential.
        No IP, email, account name or raw token is stored.
        """
        self._transaction()
        _, utc = self._times()
        ms = int(utc * 1000)
        minute, hour = ms // 60000, ms // 3600000
        row = self.db.execute("""SELECT last_utc_ms,minute_window,minute_count,
            hour_window,hour_count FROM b12_rate_state WHERE singleton=1""").fetchone()
        if row is not None:
            p.require(ms >= row[0])
        mc = row[2] if row and row[1] == minute else 0
        hc = row[4] if row and row[3] == hour else 0
        allowed = mc < MINUTE_LIMIT and hc < HOUR_LIMIT
        self.db.execute("""INSERT INTO b12_rate_state VALUES(1,?,?,?,?,?)
            ON CONFLICT(singleton) DO UPDATE SET last_utc_ms=excluded.last_utc_ms,
            minute_window=excluded.minute_window,minute_count=excluded.minute_count,
            hour_window=excluded.hour_window,hour_count=excluded.hour_count""",
            (ms, minute, min(mc+1, MINUTE_LIMIT), hour, min(hc+1, HOUR_LIMIT)))
        self.db.execute("DELETE FROM b12_rate_tokens WHERE minute_window<>?", (minute,))
        if allowed and type(token) is str and TOKEN.fullmatch(token):
            digest = hashlib.sha256(token.encode("ascii")).digest()
            row = self.db.execute("SELECT attempts FROM b12_rate_tokens WHERE token_hash=?",
                                  (digest,)).fetchone()
            count = row[0] if row else 0
            allowed = count < TOKEN_LIMIT
            if allowed:
                self.db.execute("""INSERT INTO b12_rate_tokens VALUES(?,?,1)
                    ON CONFLICT(token_hash) DO UPDATE SET attempts=attempts+1""",
                    (digest, minute))
        return allowed

    def _context(self, ctx, evidence, operation, *, kinds=("pre_auth","recovery_only")):
        self._transaction()
        p.require(type(ctx) is Context and type(evidence) is VerifiedEnvelope
                  and evidence.operation == operation
                  and ctx.kind in kinds
                  and (ctx.session_id, ctx.installation_id, ctx.epoch_id, ctx.revision, self.origin)
                  == (evidence.session_id, evidence.installation_id, evidence.epoch_id,
                      evidence.auth_revision, evidence.origin))
        # Confirm actual B62 key ownership; direct B11 test APIs cannot mint an
        # options/complete proof. B62 already verified signature and nonce.
        row = self.db.execute("""SELECT client_id,signing,encryption,server_kid,confirmed
            FROM temp.b62_bindings WHERE session_id=?""", (ctx.session_id,)).fetchone()
        p.require(row is not None and row[4] == 1 and
                  (row[0], p.kid(p.loads(row[1])), p.kid(p.loads(row[2])), row[3])
                  == (evidence.client_id, evidence.signing_kid, evidence.encryption_kid,
                      evidence.server_encryption_kid))
        body = p.loads(evidence.body)
        p.require(type(body) is dict and p.canonical(body) == evidence.body
                  and p.digest(body) == evidence.payload_sha256)
        _, now = self._times()
        p.require(evidence.issued_at <= now < evidence.expires_at)
        return body

    def _state(self, ctx, account_id):
        p.uuid(account_id)
        state = AccountAdministration(self.db).state(account_id)
        p.require(state is not None and state.enabled and not state.local_deny)
        if ctx.kind == "recovery_only":
            p.require((ctx.account_id, ctx.publisher_id, ctx.revision) ==
                      (state.account_id, state.publisher_id, state.revision))
        return state

    def _binding_hash(self, ctx, evidence, state, purpose):
        return p.digest(dict(session_id=ctx.session_id, kind=ctx.kind,
            account_id=state.account_id, publisher_id=state.publisher_id,
            revision=state.revision, installation_id=ctx.installation_id,
            epoch_id=ctx.epoch_id, origin=self.origin, rp_id=self.rp_id, purpose=purpose,
            client_id=evidence.client_id, signing_kid=evidence.signing_kid,
            encryption_kid=evidence.encryption_kid,
            server_signing_kid=evidence.server_signing_kid,
            server_encryption_kid=evidence.server_encryption_kid))

    def _live(self, mono_until, utc_until):
        mono, utc = self._times()
        p.require(mono < mono_until and utc < utc_until)

    def _deadline(self, evidence, mono_until, utc_until):
        self._live(mono_until, utc_until)
        self.db.execute("INSERT INTO temp.b12_final_deadlines VALUES(?,?,?)",
                        (evidence.request_id, mono_until, utc_until))

    def finalize(self, evidence):
        self._transaction()
        row = self.db.execute("""SELECT mono_until,utc_until FROM temp.b12_final_deadlines
            WHERE request_id=?""", (evidence.request_id,)).fetchone()
        p.require(row is not None)
        self._live(*row)
        self.db.execute("DELETE FROM temp.b12_final_deadlines WHERE request_id=?",
                        (evidence.request_id,))

    def revoke_locked(self, account_id):
        """Trusted local lifecycle hook only; caller must authenticate authority."""
        self._transaction()
        p.uuid(account_id)
        self.db.execute("UPDATE b12_credentials SET revoked=1 WHERE account_id=?", (account_id,))
        self.db.execute("DELETE FROM temp.b12_challenges WHERE account_id=?", (account_id,))
        self.db.execute("""DELETE FROM temp.b62_bindings WHERE session_id IN
            (SELECT session_id FROM temp.b11_sessions WHERE account_id=?)""", (account_id,))
        self.db.execute("DELETE FROM temp.b11_sessions WHERE account_id=?", (account_id,))

    def recover(self, ctx, evidence):
        p.require(type(evidence) is VerifiedEnvelope and evidence.operation in
                  ("auth.recover", "auth.invitation.verify") and ctx.kind == "pre_auth")
        self._context(ctx, evidence, evidence.operation)
        # B13/B14 must verify exact signed purpose, current admin authorization,
        # OTP, expiry, attempt budget and one-use grant in this SAME transaction.
        # Missing adapter is a denial, not a synthetic bypass.
        p.require(callable(self.verify_grant))
        result = self.verify_grant(ctx, evidence)
        p.require(type(result) is VerifiedBinding and result.client_id is None
                  and (result.installation_id, result.epoch_id) ==
                  (ctx.installation_id, ctx.epoch_id)
                  and isinstance(result.expires_at, datetime)
                  and result.expires_at.tzinfo is timezone.utc)
        state = self._state(ctx, result.account_id)
        p.require((state.publisher_id, state.revision) == (result.publisher_id, result.revision))
        if evidence.operation == "auth.invitation.verify":
            # The normal HAOS peer may issue a distinct reset only after
            # revocation; an invitation never revokes a current passkey.
            from .invitations import invitation_credentials_clear
            p.require(invitation_credentials_clear(self.db,state.account_id,state.revision,
                allow_revoked_replacement=self._allow_reviewed_invitation_reset))
        self.revoke_locked(state.account_id)
        mono, utc = self._times()
        until = min(utc+600, result.expires_at.timestamp())
        self._deadline(evidence, mono+(until-utc), until)
        return result

    def _credentials(self, ctx, state):
        return self.db.execute("""SELECT credential_id,public_key,sign_count
            FROM b12_credentials WHERE account_id=? AND publisher_id=? AND installation_id=?
            AND epoch_id=? AND revision=? AND origin=? AND rp_id=? AND revoked=0
            ORDER BY credential_id LIMIT ?""",
            (state.account_id, state.publisher_id, ctx.installation_id, ctx.epoch_id,
             state.revision, self.origin, self.rp_id, MAX_CREDENTIALS+1)).fetchall()

    def _own_passkey_rows(self, ctx, state):
        from .haos_account_store import passkey_labels_table
        import hmac

        keys = self._credentials(ctx,state)
        p.require(0 < len(keys) <= MAX_CREDENTIALS)
        key, = self.db.execute("SELECT digest_key FROM haos_account_version WHERE singleton=1").fetchone()
        p.require(type(key) is bytes and len(key)==32)
        labels = passkey_labels_table(self.db)
        rows = []
        for credential,_,_ in keys:
            label = (self.db.execute("SELECT label FROM haos_passkey_labels WHERE credential_id=?",
                                     (credential,)).fetchone() if labels else None)
            label = label[0] if label is not None else ""
            metadata = p.canonical([ctx.session_id,state.account_id,state.revision,label])
            # This handle is useful only in the same authenticated session
            # and with the observed label. Never return WebAuthn identifiers.
            ref = hmac.new(key,b"ltm-haos-own-passkey-label-v1\0"+metadata+b"\0"+credential,"sha256").hexdigest()
            rows.append((credential,ref,label))
        return rows

    def manage_own_passkeys(self,ctx,evidence,operation):
        from unicodedata import category, normalize
        from .haos_account_store import _PASSKEY_LABELS, passkey_labels_table

        p.require(operation in ("passkeys.mine","passkeys.rename","passkeys.remove"))
        body = self._context(ctx,evidence,operation,kinds=("authenticated",))
        state = self._state(ctx,ctx.account_id)
        p.require((ctx.publisher_id,ctx.revision)==(state.publisher_id,state.revision))
        if operation=="passkeys.mine":
            p.require(body=={})
        elif operation=="passkeys.remove":
            p.require(body.keys()=={"ref"} and type(body["ref"]) is str
                      and re.fullmatch(r"[a-f0-9]{64}",body["ref"]) is not None)
            rows = self._own_passkey_rows(ctx,state)
            matches = [key for key,ref,_ in rows if secrets.compare_digest(ref,body["ref"])]
            p.require(len(rows)>1 and len(matches)==1)
            key = matches[0]
            p.require(self.db.execute("""UPDATE b12_credentials SET revoked=1
                WHERE credential_id=? AND account_id=? AND revision=? AND revoked=0""",
                (key,state.account_id,state.revision)).rowcount==1)
            if passkey_labels_table(self.db):
                self.db.execute("DELETE FROM haos_passkey_labels WHERE credential_id=?",(key,))
            # Existing sessions do not identify their authenticating credential.
            # Close only this account's sessions in the same commit, rather
            # than letting a session authenticated with the revoked key persist.
            self.db.execute("DELETE FROM temp.b11_sessions WHERE account_id=?",(state.account_id,))
            self.db.execute("DELETE FROM temp.b12_challenges WHERE account_id=?",(state.account_id,))
            return {"removed":True,"closed":True}
        else:
            p.require(body.keys()=={"ref","label"} and type(body["ref"]) is str
                      and re.fullmatch(r"[a-f0-9]{64}",body["ref"]) is not None
                      and type(body["label"]) is str and len(body["label"])<=96)
            label = normalize("NFC",body["label"]).strip()
            p.require(1<=len(label)<=48 and all(category(ch)[0]!="C" for ch in label))
            matches = [(key,old) for key,ref,old in self._own_passkey_rows(ctx,state)
                       if secrets.compare_digest(ref,body["ref"])]
            p.require(len(matches)==1)
            key,old=matches[0]
            if old!=label:
                if not passkey_labels_table(self.db):
                    self.db.execute(_PASSKEY_LABELS)
                self.db.execute("""INSERT INTO haos_passkey_labels VALUES(?,?)
                    ON CONFLICT(credential_id) DO UPDATE SET label=excluded.label""",(key,label))
        return {"passkeys":[{"ref":ref,"label":label} for _,ref,label in self._own_passkey_rows(ctx,state)]}

    def _device_invitation_binding(self,ctx,evidence):
        return bytes.fromhex(p.digest(dict(purpose="ltm-device-invitation-browser-v1",origin=self.origin,
            installation_id=ctx.installation_id,epoch_id=ctx.epoch_id,session_id=ctx.session_id,
            client_id=evidence.client_id,signing_kid=evidence.signing_kid,encryption_kid=evidence.encryption_kid,
            server_signing_kid=evidence.server_signing_kid,server_encryption_kid=evidence.server_encryption_kid)))

    def start_invited_device(self,ctx,evidence,ledger):
        """Additive registration only; do not call ordinary B11 recovery."""
        from .invitations import DEVICE_INVITATION, DeviceInvitations

        p.require(type(ledger) is DeviceInvitations and ledger.db is self.db)
        body=self._context(ctx,evidence,DEVICE_INVITATION,kinds=("pre_auth",))
        p.require(body.keys()=={"account_id","invitation_token"})
        binding=self._device_invitation_binding(ctx,evidence)
        decision,until=ledger.claim_locked(body["invitation_token"],account_id=body["account_id"],binding=binding,
                                           installation_id=ctx.installation_id,epoch_id=ctx.epoch_id)
        state=self._state(ctx,decision.account_id)
        p.require((state.publisher_id,state.revision)==(decision.publisher_id,decision.revision))
        mono,utc=self._times()
        return self._options(ctx,evidence,state,"invited_registration",cap=(mono+(until-utc),until))

    def complete_invited_device(self,ctx,evidence,ledger):
        """Add a key without replacing keys or returning an authenticated session."""
        from .invitations import DEVICE_INVITATION_COMPLETE, DeviceInvitations

        p.require(type(ledger) is DeviceInvitations and ledger.db is self.db)
        body=self._context(ctx,evidence,DEVICE_INVITATION_COMPLETE,kinds=("pre_auth",))
        binding=self._device_invitation_binding(ctx,evidence)
        decision,_=ledger.pending_locked(binding=binding)
        proof=self._complete(ctx,evidence,body,"invited_registration")
        p.require((proof.account_id,proof.publisher_id,proof.revision)==(
                  decision.account_id,decision.publisher_id,decision.revision))
        ledger.complete_locked(decision,binding=binding)
        return {"added":True}

    def options(self, ctx, evidence):
        body = self._context(ctx, evidence, "auth.options")
        p.require(set(body) == {"account_id"})
        state = self._state(ctx, body["account_id"])
        purpose = "registration" if ctx.kind == "recovery_only" else "authentication"
        return self._options(ctx,evidence,state,purpose)

    def _options(self,ctx,evidence,state,purpose,*,cap=None):
        registration = purpose in ("registration","invited_registration")
        challenge = secrets.token_bytes(32)
        mono, utc = self._times()
        until = mono+CHALLENGE_TTL, utc+CHALLENGE_TTL
        if cap is not None:
            until=min(until[0],cap[0]),min(until[1],cap[1])
        self._live(*until)
        self.db.execute("""DELETE FROM temp.b12_challenges WHERE
            mono_until<=? OR utc_until<=? OR session_id NOT IN
            (SELECT session_id FROM temp.b11_sessions)""", (mono, utc))
        self.db.execute("DELETE FROM temp.b12_challenges WHERE session_id=?", (ctx.session_id,))
        if registration:
            ids = self.db.execute("""SELECT credential_id,revoked FROM b12_credentials
                WHERE account_id=? LIMIT ?""", (state.account_id, MAX_CREDENTIALS)).fetchall()
            p.require(len(ids)<MAX_CREDENTIALS and self.db.execute(
                "SELECT count(*) FROM b12_credentials").fetchone()[0]<MAX_TOTAL)
            public = dict(challenge=p.b64(challenge), rp=dict(id=self.rp_id, name="LTM Portal"),
                user=dict(id=p.b64(UUID(state.account_id).bytes), name=state.account_id,
                          displayName="LTM account"),
                pubKeyCredParams=[dict(type="public-key", alg=-7)],
                authenticatorSelection=dict(residentKey="required", userVerification="required"),
                attestation="none", timeout=int((until[0]-mono)*1000),
                # Exclude only live credentials. A revoked credential on the
                # same authenticator must not block enrollment of a fresh ID.
                # All historical IDs remain unique tombstones in SQLite.
                excludeCredentials=[dict(type="public-key", id=p.b64(r[0])) for r in ids if not r[1]])
        else:
            ids = self._credentials(ctx, state)
            p.require(0<len(ids)<=MAX_CREDENTIALS)
            public = dict(challenge=p.b64(challenge), rpId=self.rp_id,
                userVerification="required", timeout=CHALLENGE_TTL*1000,
                allowCredentials=[dict(type="public-key", id=p.b64(r[0])) for r in ids])
        self.db.execute("INSERT INTO temp.b12_challenges VALUES(?,?,?,?,?,?,?,?,?)",
            (ctx.session_id,state.account_id,state.publisher_id,state.revision,purpose,
             self._binding_hash(ctx,evidence,state,purpose),challenge,*until))
        self._deadline(evidence,*until)
        return dict(kind="registration" if registration else "authentication", publicKey=public)

    def complete(self, ctx, evidence):
        body = self._context(ctx,evidence,"auth.complete")
        return self._complete(ctx,evidence,body,"registration" if ctx.kind=="recovery_only" else "authentication")

    def _complete(self,ctx,evidence,body,expected_purpose):
        p.require(set(body)=={"credential"} and type(body["credential"]) is dict)
        raw = body["credential"]
        p.require(raw.get("type")=="public-key" and raw.get("id")==raw.get("rawId")
                  and type(raw.get("response")) is dict)
        credential_id = p.unb64(raw.get("rawId"))
        p.require(1<=len(credential_id)<=1023)
        response = raw["response"]
        client_data = p.loads(p.unb64(response.get("clientDataJSON")))
        p.require(type(client_data) is dict and client_data.get("crossOrigin",False) is False
                  and "topOrigin" not in client_data)
        row = self.db.execute("""SELECT account_id,publisher_id,revision,purpose,binding_hash,
            challenge,mono_until,utc_until FROM temp.b12_challenges WHERE session_id=?""",
            (ctx.session_id,)).fetchone()
        p.require(row is not None)
        account,publisher,revision,purpose,binding,challenge,mono_until,utc_until=row
        self._live(mono_until,utc_until)
        state = self._state(ctx,account)
        p.require((state.publisher_id,state.revision)==(publisher,revision)
                  and binding==self._binding_hash(ctx,evidence,state,purpose)
                  and purpose==expected_purpose)
        try:
            if purpose in ("registration","invited_registration"):
                verified = verify_registration_material(raw,challenge=challenge,origin=self.origin,rp_id=self.rp_id)
                self._live(mono_until,utc_until)
                p.require(self.db.execute("SELECT count(*) FROM b12_credentials WHERE account_id=?",
                    (account,)).fetchone()[0]<MAX_CREDENTIALS and self.db.execute(
                    "SELECT count(*) FROM b12_credentials").fetchone()[0]<MAX_TOTAL)
                self.db.execute("""INSERT INTO b12_credentials
                    (credential_id,public_key,sign_count,account_id,publisher_id,installation_id,
                     epoch_id,revision,origin,rp_id,registration_binding_hash,revoked)
                    VALUES(?,?,?,?,?,?,?,?,?,?,?,0)""",
                    (credential_id,verified.credential_public_key,verified.sign_count,account,publisher,
                     ctx.installation_id,ctx.epoch_id,revision,self.origin,self.rp_id,binding))
            else:
                stored = next((r for r in self._credentials(ctx,state) if r[0]==credential_id),None)
                p.require(stored is not None)
                handle = response.get("userHandle")
                p.require(handle is None or p.unb64(handle)==UUID(account).bytes)
                verified = verify_authentication_response(
                    credential=parse_authentication_credential_json(p.canonical(raw).decode()),
                    expected_challenge=challenge,expected_rp_id=self.rp_id,expected_origin=self.origin,
                    credential_public_key=stored[1],credential_current_sign_count=stored[2],
                    require_user_verification=True)
                p.require(verified.credential_id==credential_id)
                self._live(mono_until,utc_until)
                p.require(self.db.execute("""UPDATE b12_credentials SET sign_count=?
                    WHERE credential_id=? AND sign_count=? AND revoked=0""",
                    (verified.new_sign_count,credential_id,stored[2])).rowcount==1)
        except (WebAuthnException, ValueError, TypeError, KeyError, sqlite3.IntegrityError):
            raise p.Denied() from None
        # The same writer transaction consumes proof and changes credential,
        # B11 rotates the session, B62 seals the response, or all roll back.
        p.require(self.db.execute("DELETE FROM temp.b12_challenges WHERE session_id=? AND challenge=?",
                                  (ctx.session_id,challenge)).rowcount==1)
        self._deadline(evidence,mono_until,utc_until)
        return VerifiedBinding(account,publisher,ctx.installation_id,ctx.epoch_id,revision,evidence.client_id)


def create_passkey_transport(db, authority, *, origin, rp_id, keys, verify_grant=None,
                             routes=None, clock=None, monotonic=None, otp=None, publisher_proposals=None,
                             fixture_audit=None):
    """Explicit synthetic composition; no change to default app/listener."""
    if otp is not None:
        from .limited_otp import LimitedOTP
        p.require(type(otp) is LimitedOTP and otp.db is db and otp.recovery.authority is authority
                  and verify_grant is None)
        verify_grant = otp.verify_grant
    auth = PasskeyAuth(db,origin=origin,rp_id=rp_id,verify_grant=verify_grant,
                       clock=clock,monotonic=monotonic)
    return ContentTransport(db,authority,origin=origin,keys=keys,routes=routes,
        verify_passkey=auth.complete,verify_recovery=auth.recover,challenge=auth.options,
        clock=clock,monotonic=monotonic,auth_rate=auth.charge,
        auth_finalize=auth.finalize,auth_revoke=auth.revoke_locked,otp=otp,
        publisher_proposals=publisher_proposals,fixture_audit=fixture_audit)
