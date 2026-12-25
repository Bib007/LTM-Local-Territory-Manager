"""Opt-in mail for fictional HAOS Beta accounts and allowlisted inboxes."""
from contextlib import closing
from hashlib import sha256
from html import escape
import json
import os
import re
import ssl
import stat
from time import time
from urllib.parse import parse_qs, urlsplit

from .access_policy import require, uuid
from .haos_deployment import BETA_ORIGIN
from .secure_mail import BrevoMail, MAILBOX, SENDER, _json
from .storage import _private_directory, _slot_lock

HEX = re.compile(r"[0-9a-f]{64}")
MID = re.compile(r"<[A-Za-z0-9._+-]{1,200}@[A-Za-z0-9.-]{1,253}>")
MAX_PER_DAY = 10


def invitation_link(link, account):
    require(type(link) is str and 0 < len(link) <= 300 and uuid(account) == account)
    url = urlsplit(link)
    fields = parse_qs(url.fragment, strict_parsing=True)
    require(f"{url.scheme}://{url.netloc}" == BETA_ORIGIN and url.path == "/" and not url.query
            and fields.keys() == {"account", "device-key"} and fields["account"] == [account]
            and len(fields["device-key"]) == 1 and HEX.fullmatch(fields["device-key"][0]) is not None
            and link == f"{BETA_ORIGIN}/#account={account}&device-key={fields['device-key'][0]}")
    return link


def mail_payload(link, account, recipient, code):
    link = invitation_link(link, account)
    require(type(recipient) is str and len(recipient) <= 254 and MAILBOX.fullmatch(recipient))
    require(type(code) is str and HEX.fullmatch(code) is not None)
    text = (
        "Du er inviteret til LTM Portal Beta.\n\n"
        "Åbn LTM Portal: " + link + "\n\n"
        "Engangskode: " + code + "\n\n"
        "Kopiér koden, åbn LTM Portal, og vælg Jeg har en invitation. Opret så din adgangsnøgle. "
        "Invitationen udløber. Kontakt din administrator, hvis du ikke kan komme ind.\n\n"
        "Forventede du ikke invitationen? Du kan bare se bort fra mailen. Videresend ikke invitationen."
    )
    html = f"""<!doctype html><html lang="da"><meta charset="utf-8">
<body style="margin:0;background:#eef3f8;color:#182a3a;font:16px Arial,sans-serif">
<table role="presentation" width="100%" cellpadding="0" cellspacing="0"><tr><td align="center" style="padding:28px 12px">
<table role="presentation" width="100%" cellpadding="0" cellspacing="0" style="max-width:560px;background:#fff;border:1px solid #dce5ef;border-radius:20px">
<tr><td style="padding:28px 30px;background:#10293e;color:#fff;border-radius:19px 19px 0 0">
<strong style="font-size:21px">LTM Portal</strong> <span style="font-size:12px;color:#b9eaff;letter-spacing:1px">BETA</span></td></tr>
<tr><td style="padding:28px 30px;line-height:1.55">
<h1 style="margin:0 0 12px;font-size:26px;line-height:1.2">Du er inviteret</h1>
<p style="margin:0 0 22px">Kopiér engangskoden, åbn LTM Portal, og vælg <strong>Jeg har en invitation</strong>. Opret så din adgangsnøgle.</p>
<p style="margin:0 0 6px;font-weight:bold">Din engangskode</p>
<p style="margin:0 0 22px;padding:12px;background:#e8eff5;border-radius:8px;overflow-wrap:anywhere;word-break:break-all"><code style="font:15px monospace">{escape(code)}</code></p>
<table role="presentation" cellpadding="0" cellspacing="0"><tr><td bgcolor="#045bb0" style="border-radius:8px">
<a href="{escape(link, quote=True)}" style="display:inline-block;padding:13px 22px;background:#045bb0;color:#fff;border-radius:8px;font-weight:bold;text-decoration:none">Åbn LTM Portal</a></td></tr></table>
<p style="margin:22px 0 0;color:#43566a;font-size:14px">Invitationen udløber. Kontakt din administrator, hvis du ikke kan komme ind.</p>
</td></tr><tr><td style="padding:16px 30px;border-top:1px solid #dce5ef;color:#53687d;font-size:13px">Videresend ikke invitationen. Forventede du den ikke, kan du se bort fra mailen.</td></tr>
</table></td></tr></table></body></html>"""
    return {"sender": {"name": "LTM Portal Beta", "email": SENDER},
            "to": [{"email": recipient}], "subject": "Din invitation til LTM Portal Beta",
            "htmlContent": html, "textContent": text}


def _open_private(path, flags=os.O_RDONLY):
    fd = os.open(path, flags | os.O_NOFOLLOW | os.O_NONBLOCK, 0o600)
    try:
        info = os.fstat(fd)
        require(stat.S_ISREG(info.st_mode) and info.st_uid == os.geteuid()
                and info.st_nlink == 1 and not info.st_mode & 0o077)
        return fd
    except BaseException:
        os.close(fd)
        raise


class BetaInviteMail:
    """One explicit Beta send to an operator-allowlisted mailbox, with no retry."""

    def __init__(self, path, *, recipients, key, connect=BrevoMail._connection, clock=time):
        require(type(recipients) is tuple and 1 <= len(recipients) <= 10
                and all(type(x) is str and len(x) <= 254 and MAILBOX.fullmatch(x) for x in recipients)
                and len(recipients) == len(set(recipients)))
        require(type(key) is str and re.fullmatch(r"[A-Za-z0-9_.-]{20,512}", key) is not None)
        self.path, self.connect, self.clock = path, connect, clock
        self._recipient_choices, self._key = recipients, key

    @classmethod
    def from_options(cls, path, options):
        if options.get("beta_invitation_mail") is not True:
            return None
        try:
            addresses = options.get("beta_invitation_mailboxes")
            require(type(addresses) is str and len(addresses) <= 2550)
            return cls(path, recipients=tuple(x.strip() for x in addresses.split(",")),
                       key=options.get("beta_invitation_brevo_key"))
        except (OSError, ValueError):
            return None

    def choices(self):
        return list(self._recipient_choices)

    def authorize(self, recipient):
        require(type(recipient) is str and recipient in self._recipient_choices)

    def _reserve(self, now, digest):
        # Append is durable before POST. Never replay a possibly accepted POST.
        _private_directory(self.path)
        target = self.path / "send-budget"
        with _slot_lock(self.path):
            fd = _open_private(target, os.O_CREAT | os.O_RDWR | os.O_APPEND)
            with os.fdopen(fd, "r+b") as stream:
                raw = stream.read(65537)
                require(len(raw) <= 65536 and (not raw or raw.endswith(b"\n")))
                rows = [line.split(b" ") for line in raw.splitlines()]
                require(all(len(row) == 2 and row[0].isdigit() and re.fullmatch(rb"[0-9a-f]{64}",row[1])
                            for row in rows))
                timestamps = [int(row[0]) for row in rows]
                require(timestamps == sorted(timestamps) and (not timestamps or timestamps[-1] <= now)
                        and sum(stamp > now - 86400 for stamp in timestamps) < MAX_PER_DAY
                        and not any(row[1] == digest.encode("ascii") for row in rows))
                stream.write(f"{now} {digest}\n".encode("ascii"))
                stream.flush()
                os.fsync(stream.fileno())
            fd = os.open(self.path, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
            try:
                os.fsync(fd)
            finally:
                os.close(fd)

    def send(self, handoff, account, recipient):
        try:
            self.authorize(recipient)
            key = self._key
            code = handoff.get("code")
            require(type(code) is str and HEX.fullmatch(code) is not None)
            require(type(handoff["expires_at"]) is int and self.clock() + 15 < handoff["expires_at"])
            data = mail_payload(handoff["link"], account, recipient, code)
            self._reserve(int(self.clock()), sha256(code.encode("ascii")).hexdigest())
        except (OSError, ValueError):
            return "mail_not_sent"
        ctx = ssl.create_default_context()
        ctx.minimum_version = ssl.TLSVersion.TLSv1_2
        try:
            with closing(self.connect(ctx)) as conn:
                conn.connect()
                if self.clock() + 10 >= handoff["expires_at"]:
                    return "mail_not_sent"
                conn.request("POST", "/v3/smtp/email", json.dumps(data).encode("ascii"),
                             {"api-key": key, "Content-Type": "application/json", "Accept": "application/json"})
                result = conn.getresponse()
                if result.status == 201:
                    body = _json(result)
                    mid = body.get("messageId") if type(body) is dict else None
                    if type(mid) is str and MID.fullmatch(mid) and "messageIds" not in body:
                        return "mail_accepted"
                if 400 <= result.status < 500:
                    return "mail_rejected"
        except (OSError, ValueError, ssl.SSLError):
            pass
        return "mail_unknown"
