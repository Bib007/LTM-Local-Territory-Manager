"""B02 limited bootstrap only. No ordinary login, sender or proxy trust."""
import hashlib
import hmac
import ipaddress
import json
import re
import secrets
from dataclasses import dataclass, replace
from datetime import datetime, timezone

from .access_policy import AccessDenied, require
from .account_recovery import RecoveryDecision
from .invitations import Decision, PURPOSE, charge_account
from .session_security import Context

RECOVER = "auth.recover"
TTL = 300
WINDOW = 600
ACCOUNT_LIMIT, SOURCE_LIMIT, GLOBAL_LIMIT = 5, 10, 60


@dataclass(frozen=True, repr=False)
class _Peer:
    network: bytes


def direct_peer(client, headers):
    """Only on a direct socket listener with all proxy rewriting disabled."""
    require(type(client) is tuple and len(client) == 2 and type(client[0]) is str
            and type(client[1]) is int and 0 < client[1] <= 65535 and "%" not in client[0])
    for name, _ in headers:
        require(type(name) is bytes and re.fullmatch(rb"[A-Za-z0-9-]+", name))
        name = name.lower()
        require(b"forward" not in name and not name.startswith((b"x-",b"cf-",b"true-",b"fastly-"))
                and name not in (b"via", b"client-ip", b"real-ip", b"cdn-loop"))
    try:
        ip = ipaddress.ip_address(client[0])
    except ValueError:
        raise AccessDenied() from None
    if ip.version == 6 and ip.ipv4_mapped:
        ip = ip.ipv4_mapped
    require(not ip.is_unspecified and not ip.is_multicast)
    return _Peer(ip.packed[:8])  # IPv4 host or IPv6 /64, never source port.


def _handle(body):
    if type(body) is dict and type(body.get("otp_id")) is str and re.fullmatch(
            "[0-9a-f]{64}", body["otp_id"]):
        return hashlib.sha256(body["otp_id"].encode("ascii")).digest()
    return None


class LimitedOTP:
    def __init__(self, recovery, *, secret):
        require(type(secret) is bytes and len(secret) == 32)
        self._secret = secret
        self.db = recovery.db
        self.recovery = recovery
        self.invites = recovery.invitations
        require(self.invites is not None and self.invites.authority is recovery.authority)

    def _mac(self, label, *fields):
        data = json.dumps(["ltm2/c15/v1", label, *fields], sort_keys=True,
                          separators=(",",":")).encode("ascii")
        return hmac.digest(self._secret, data, "sha256")

    def _parent(self, operation, account):
        if operation == PURPOSE:
            row = self.db.execute("""SELECT account_id,publisher_id,installation_id,epoch_id,
                revision,purpose,sequence,issued,expires,token_hash FROM c13_invitations
                WHERE account_id=? AND token_hash IS NOT NULL""", (account,)).fetchone()
            require(row is not None)
            return Decision(*row[:-1]), row[-1]
        require(operation == RECOVER)
        row = self.db.execute("""SELECT account_id,publisher_id,installation_id,epoch_id,
            expected_revision,auth_revision,recovery_id,admin_verification_id,purpose,
            issued_at,expires_at,token_hash FROM c14_grants JOIN c14_decisions USING(recovery_id)
            WHERE account_id=? AND token_hash IS NOT NULL""", (account,)).fetchone()
        require(row is not None)
        return RecoveryDecision(*row[:-1]), row[-1]

    def _verifier(self, d, operation, handle, issued, expires, code, delivery):
        return self._mac("code", vars(d), operation, handle.hex(), issued, expires, code, delivery.hex())

    def issue(self, transport, decision):
        """Trusted Desktop adapter only. Requires an existing unconsumed grant."""
        require(transport._otp is self and type(decision) in (Decision,RecoveryDecision))
        with transport._b11._transaction(None,transport._origin):
            return self._issue_locked(transport,decision)

    def _issue_locked(self, transport, decision, *, delivery=b""):
        """Caller commits before exposing either value or performing I/O."""
        require(self.db.in_transaction and transport._otp is self
                and type(decision) in (Decision,RecoveryDecision))
        require(type(delivery) is bytes and len(delivery) in (0,32))
        op = PURPOSE if type(decision) is Decision else RECOVER
        d, previous = self._parent(op,decision.account_id)
        require(d == decision)
        if op == PURPOSE:
            deadline = self.invites._authorize(d)
        else:
            proof = self.recovery._check(d,issuing=False)
            deadline = self.recovery._deadline(d,proof)
        now = transport._time()
        expires = min(now+TTL, int(deadline.timestamp()))
        require(now < expires)
        old = self.db.execute("""SELECT handle_hash,issued,expires,verifier,delivery_hash FROM c15_codes
            WHERE account_id=?""",(d.account_id,)).fetchone()
        # Rotate both factors. Exclude an accidental repeat on resend.
        code = f"{secrets.randbelow(10**8):08d}"
        while old and old[4] is not None and hmac.compare_digest(
                old[3],self._verifier(d,op,*old[:3],code,old[4])):
            code = f"{secrets.randbelow(10**8):08d}"
        handle_id = secrets.token_hex(32)
        handle = _handle({"otp_id":handle_id})
        tag = self._verifier(d,op,handle,now,expires,code,delivery)
        # Replace the bearer digest so even a legacy adapter cannot redeem it.
        sql = ("UPDATE c13_invitations SET token_hash=? WHERE account_id=? AND token_hash=?"
               if op == PURPOSE else
               "UPDATE c14_grants SET token_hash=? WHERE account_id=? AND token_hash=?")
        require(self.db.execute(sql,(self._mac("parent",handle.hex()),d.account_id,previous)).rowcount == 1)
        self.db.execute("""INSERT INTO c15_codes VALUES(?,?,?,?,?,?,?)
            ON CONFLICT(account_id) DO UPDATE SET operation=excluded.operation,
            handle_hash=excluded.handle_hash,verifier=excluded.verifier,
            issued=excluded.issued,expires=excluded.expires,delivery_hash=excluded.delivery_hash""",
            (d.account_id,op,handle,tag,now,expires,delivery))
        require(transport._time() < expires)
        return {"otp_id":handle_id, "otp":code}

    def _confirmed(self, account, handle, delivery):
        # NULL is a pre-011 code of unknown provenance. Only an explicit,
        # MAC-bound empty value identifies standalone C15 issuance.
        if delivery == b"":
            return True
        return delivery is not None and self.db.execute("""SELECT 1 FROM c63_delivery
            WHERE request_hash=? AND account_id=? AND handle_hash=? AND status='accepted'""",
            (delivery,account,handle)).fetchone() is not None

    def charge(self, peer, evidence, body, now):
        """Called only after B62 confirmation. False still commits ingress work."""
        require(self.db.in_transaction and type(peer) is _Peer)
        key = self._mac("request",evidence.request_hash).hex()
        source = self._mac("source",peer.network.hex())
        self.db.execute("DELETE FROM c15_attempts WHERE attempted<=?",(now-WINDOW,))
        total, local, last = self.db.execute("""SELECT count(*),count(*) FILTER
            (WHERE source_mac=?),max(attempted) FROM c15_attempts""",(source,)).fetchone()
        if total >= GLOBAL_LIMIT or local >= SOURCE_LIMIT or (last and now < last):
            return False
        row = self.db.execute("""SELECT account_id,handle_hash,delivery_hash FROM c15_codes
            WHERE handle_hash=? AND operation=?""",(_handle(body),evidence.operation)).fetchone()
        account = row[0] if row else None
        count = self.db.execute("SELECT count(*) FROM c15_attempts WHERE account_id=?",
                                (account,)).fetchone()[0]
        if count >= ACCOUNT_LIMIT:
            account = None  # Blocked retries cannot extend the account window.
        if not self.db.execute("""INSERT INTO c15_attempts VALUES(?,?,?,?)
            ON CONFLICT(request_mac) DO NOTHING""",(key,source,account,now)).rowcount:
            return False
        if not account:
            return False
        try:
            charge_account(self.db,account,key,now,recovery=evidence.operation == RECOVER)
        except AccessDenied:
            return False
        return self._confirmed(account,row[1],row[2])

    def verify_grant(self, ctx, evidence):
        from . import content_profile as p
        from .content_transport import VerifiedEnvelope
        require(self.db.in_transaction and type(ctx) is Context and ctx.kind == "pre_auth"
                and type(evidence) is VerifiedEnvelope and evidence.operation in (PURPOSE,RECOVER))
        body = p.loads(evidence.body)
        handle = _handle(body)
        require(handle and set(body) == {"otp_id","otp"} and type(body["otp"]) is str
                and re.fullmatch("[0-9]{8}",body["otp"]))
        key = self._mac("request",evidence.request_hash).hex()
        row = self.db.execute("""SELECT account_id,issued,expires,verifier,delivery_hash FROM c15_codes
            JOIN c15_attempts USING(account_id) WHERE handle_hash=? AND operation=?
            AND request_mac=?""",(handle,evidence.operation,key)).fetchone()
        require(row is not None)
        account,issued,expires,tag,delivery = row
        require(self._confirmed(account,handle,delivery))
        d, digest = self._parent(evidence.operation,account)
        require(hmac.compare_digest(digest,self._mac("parent",handle.hex())))
        require(hmac.compare_digest(tag,self._verifier(d,evidence.operation,handle,issued,expires,body["otp"],delivery)))
        service = self.invites if evidence.operation == PURPOSE else self.recovery
        require(issued <= service.clock().timestamp() < expires)
        binding = service._consume(ctx,replace(evidence,request_hash=key),digest)
        require(self.db.execute("DELETE FROM c15_codes WHERE handle_hash=?",(handle,)).rowcount == 1)
        require(issued <= service.clock().timestamp() < expires)
        return replace(binding,expires_at=min(binding.expires_at,datetime.fromtimestamp(expires,timezone.utc)))
