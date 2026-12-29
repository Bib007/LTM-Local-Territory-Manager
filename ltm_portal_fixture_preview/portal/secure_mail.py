"""C63 internal one-recipient pilot. No app routes, persistent queue or default sender."""
import hashlib
import http.client
import json
import os
import stat
import re
import ssl
import time
from datetime import datetime
from urllib.parse import urlencode
from contextlib import closing

from .access_policy import require, uuid
from .account_recovery import RecoveryDecision
from .invitations import Decision, PURPOSE
from .limited_otp import RECOVER, _handle

MAILBOX = re.compile(r"[A-Za-z0-9_+-]+(?:\.[A-Za-z0-9_+-]+)*@[a-z0-9-]+(?:\.[a-z0-9-]+)+")
WINDOW = 600
COOLDOWN = 30


def local_token(path):
    """POSIX service-owned secret file outside the repo, synced folders and DB."""
    def read():
        require(os.name == "posix" and os.path.isabs(path))
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        with os.fdopen(fd,"rb") as stream:
            info = os.fstat(fd)
            require(stat.S_ISREG(info.st_mode) and info.st_uid == os.geteuid()
                    and info.st_nlink == 1 and not info.st_mode & 0o077)
            raw = stream.read(514)
            require(len(raw) <= 513)
            return raw.removesuffix(b"\n").decode("ascii")
    return read


SENDER = "noreply@auth.localterritorymanager.com"
# Free: five event reads/minute, including one pilot preflight.
POLL_OFFSETS = (0, 15, 35, 59)
POLL_SECONDS = 60
MAX_RESPONSE = 65536


def _json(response):
    raw = response.read(MAX_RESPONSE+1)
    if len(raw) > MAX_RESPONSE:
        raise ValueError("Oversized response")
    return json.loads(raw)


class BrevoMail:
    """Fixed HTTPS destination. Only an explicitly approved pilot mailbox."""

    def __init__(self, *, account=None, sender=None, destination=None, local_secret=None,
                 approved=False, daily_limit=2):
        self._limit = daily_limit
        self._account = account
        self._sender = sender
        self._destination = destination
        self._secret = local_secret
        self._approved = approved

    def _key(self):
        require(self._approved is True and callable(self._secret))
        require(type(self._account) is str and re.fullmatch("[a-z0-9_-]{1,48}",self._account))
        require(type(self._limit) is int and 1 <= self._limit <= 300)
        for address in (self._sender,self._destination):
            require(type(address) is str and len(address)<=254 and MAILBOX.fullmatch(address))
        require(self._sender == SENDER)
        key = self._secret()
        require(type(key) is str and re.fullmatch("[A-Za-z0-9_.-]{20,512}",key))
        return key

    def _reserve(self, db, now):
        # Count even ambiguous submissions. The default two-message pilot
        # never resets itself, including across restart or day boundaries.
        if self._limit > 2:
            db.execute("DELETE FROM c63_brevo_budget WHERE reserved_at<=?",(now-86400,))
        count, last = db.execute("SELECT count(*),max(reserved_at) FROM c63_brevo_budget").fetchone()
        require(count < self._limit and (last is None or now >= last))
        db.execute("INSERT INTO c63_brevo_budget VALUES(?)",(now,))

    @staticmethod
    def _connection(ctx):
        conn = http.client.HTTPSConnection("api.brevo.com",timeout=4,context=ctx)
        conn.set_debuglevel(0)
        return conn

    def _events(self, ctx, key, mid, start, check):
        # No recipient, API key, code or handle in the query.
        path = "/v3/smtp/statistics/events?" + urlencode(
            {"messageId":mid,"limit":50,"sort":"desc","days":2})
        # Absolute offsets keep network latency from accumulating across polls.
        began = time.monotonic()
        end = began + POLL_SECONDS
        for offset in POLL_OFFSETS:
            now, expires = check()
            delay = began + offset - time.monotonic()
            if offset and delay <= 0:
                continue
            if now + max(0,delay) >= expires or time.monotonic() >= end:
                return "uncertain"
            if delay > 0:
                time.sleep(delay)
            check()
            if time.monotonic() >= end:
                return "uncertain"
            with closing(self._connection(ctx)) as conn:
                conn.connect()
                check()
                if time.monotonic() >= end:
                    return "uncertain"
                conn.request("GET",path,None,{"api-key":key,"Accept":"application/json"})
                response = conn.getresponse()
                if response.status != 200:
                    return "uncertain"
                events = _json(response).get("events",[])
            now, expires = check()
            if type(events) is not list or len(events) >= 50 or time.monotonic() >= end:
                return "uncertain"
            delivered = False
            for event in events:
                if event.get("messageId") != mid or event.get("email") != self._destination:
                    continue
                if event.get("from",self._sender) != self._sender:
                    return "uncertain"
                kind = event.get("event")
                if not isinstance(kind,str):
                    return "uncertain"
                if kind.lower().replace("_","") in (
                        "hardbounce","softbounce","blocked","invalid","invalidemail","error",
                        "spam","unsubscribed","bounces","hardbounces","softbounces","rejected"):
                    return "failed"
                if kind == "delivered":
                    stamp = datetime.fromisoformat(event["date"])
                    if stamp.tzinfo is None or not start <= stamp.timestamp() < min(now+1,expires):
                        return "uncertain"
                    delivered = True
            if delivered:
                return "accepted"
        return "uncertain"

    def _submit(self, code, check):
        ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        ctx.load_default_certs()
        ctx.minimum_version = ssl.TLSVersion.TLSv1_2
        for attempt in range(2):
            with closing(self._connection(ctx)) as conn:
                try:
                    conn.connect()
                except ssl.SSLError:
                    return "failed"
                except OSError:
                    if attempt == 0:
                        continue
                    return "failed"
                key = self._key()
                start, _ = check()
                data = {"sender":{"email":self._sender},"to":[{"email":self._destination}],
                        "subject":"Engangskode",
                        "textContent":f"Din engangskode er {code}. Del den ikke med andre. "
                                      "Ignorer denne mail, hvis du ikke har bedt om en kode."}
                conn.request("POST","/v3/smtp/email",json.dumps(data).encode("ascii"),
                             {"api-key":key,"Content-Type":"application/json","Accept":"application/json"})
                response = conn.getresponse()
                if response.status != 201:
                    return "failed" if 400 <= response.status < 500 else "uncertain"
                result = _json(response)
                mid = result.get("messageId")
                if ("messageIds" in result or type(mid) is not str
                        or not re.fullmatch(r"<[A-Za-z0-9._+-]{1,200}@[A-Za-z0-9.-]{1,253}>",mid)):
                    return "uncertain"
            # POST has completed. Only GET is allowed from this point.
            return self._events(ctx,key,mid,start,check)


class MailDelivery:
    """One trusted Desktop command. Return only a neutral status to the caller."""

    def __init__(self, transport, *, provider=None, authorize=None, handoff=None):
        self.transport = transport
        self.provider = provider
        self.authorize = authorize
        self.handoff = handoff

    def _permission(self, d, request_id):
        p = self.provider
        require(type(p) is BrevoMail and callable(self.authorize) and callable(self.handoff))
        require(type(d) in (Decision,RecoveryDecision))
        require(self.authorize(d,request_id,p._account,p._sender,p._destination) is True)

    def deliver(self, d, request_id):
        """No caller-controlled To, From, endpoint, body, retry or secret."""
        t = self.transport
        try:
            otp = t._otp
            db = otp.db
            rid = hashlib.sha256(uuid(request_id).encode("ascii")).digest()
            require(type(self.provider) is BrevoMail)
            self.provider._key()
            with t._b11._transaction(None,t._origin):
                self._permission(d,request_id)
                now = t._time()
                # Both C13 and C14 grants live at most 600s. Never reopen an
                # active decision by pruning its delivery record.
                db.execute("DELETE FROM c63_delivery WHERE created<?",(now-WINDOW,))
                if db.execute("SELECT 1 FROM c63_delivery WHERE request_hash=?",(rid,)).fetchone():
                    return "duplicate"
                total, count, last = db.execute("""SELECT count(*),
                    count(*) FILTER(WHERE account_id=?),max(created) FILTER(WHERE account_id=?)
                    FROM c63_delivery""",(d.account_id,d.account_id)).fetchone()
                require(total < 30 and count < 3 and (last is None or now-last >= COOLDOWN))
                self.provider._reserve(db,now)
                pair = otp._issue_locked(t,d,delivery=rid)
                handle = _handle(pair)
                db.execute("""INSERT INTO c63_delivery
                    (request_hash,account_id,created,status,handle_hash)
                    VALUES(?,?,?,'reserved',?)""",(rid,d.account_id,now,handle))
        except Exception:
            return "denied"

        def current():
            self._permission(d,request_id)
            operation = PURPOSE if type(d) is Decision else RECOVER
            parent, digest = otp._parent(operation,d.account_id)
            require(parent == d and digest == otp._mac("parent",handle.hex()))
            if operation == PURPOSE:
                otp.invites._authorize(d)
            else:
                otp.recovery._check(d,issuing=False)
            row = db.execute("""SELECT issued,expires FROM c15_codes c
                JOIN c63_delivery m USING(account_id,handle_hash)
                WHERE c.account_id=? AND c.operation=? AND c.handle_hash=?
                AND c.delivery_hash=m.request_hash AND m.request_hash=? AND m.status='reserved'""",
                (d.account_id,operation,handle,rid)).fetchone()
            now = t._time()
            require(row is not None and row[0] <= now < row[1])
            return now, row[1]

        def check():
            with t._b11._transaction(None,t._origin):
                return current()

        # No network work in a writer transaction. The handle never reaches
        # the provider, even if delivery races a revocation or a newer code.
        try:
            check()
            status = self.provider._submit(pair["otp"],check)
            if status == "accepted":
                check()
                # Neither external action holds the B11 writer lock. Until
                # final COMMIT even a client with both factors is denied.
                try:
                    acknowledged = self.handoff(d,request_id,pair["otp_id"]) is True
                except Exception:
                    acknowledged = False
                if not acknowledged:
                    status = "uncertain"
        except PermissionError:
            status = "expired"
        except Exception:
            status = "uncertain"

        try:
            with t._b11._transaction(None,t._origin):
                if status == "accepted":
                    # Authorization, parent, handle and deadlines may have
                    # changed while the protected channel was in flight.
                    try:
                        current()
                    except PermissionError:
                        status = "expired"
                if status != "accepted":
                    db.execute("""DELETE FROM c15_codes WHERE account_id=?
                        AND delivery_hash=? AND handle_hash=?""",(d.account_id,rid,handle))
                require(db.execute("""UPDATE c63_delivery SET status=?
                    WHERE request_hash=? AND account_id=? AND handle_hash=? AND status='reserved'""",
                    (status,rid,d.account_id,handle)).rowcount == 1)
            return status
        except Exception:
            # Unknown commit outcome. Never retry a submission or report
            # success. A rolled-back reservation remains non-redeemable.
            return "uncertain"
