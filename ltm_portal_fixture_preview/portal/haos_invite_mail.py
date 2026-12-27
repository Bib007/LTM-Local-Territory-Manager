"""Opt-in mail for fictional HAOS Beta accounts and allowlisted inboxes."""
from contextlib import closing
from dataclasses import dataclass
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


@dataclass(frozen=True)
class InviteContact:
    name: str
    phone: str = ""


@dataclass(frozen=True)
class InviteMailContext:
    congregation: str = ""
    overseer: InviteContact | None = None
    territory_servants: tuple[InviteContact, ...] = ()


def _mail_label(value):
    # No multiline display/header values, markup, or hidden control characters.
    from unicodedata import category
    if type(value) is not str:
        return ""
    return " ".join("".join(c for c in value if not category(c).startswith("C")).split())[:100]


def _mail_contacts(context):
    require(type(context) is InviteMailContext and type(context.territory_servants) is tuple
            and len(context.territory_servants) <= 2)
    entries = ([("Gruppetilsynsmand",context.overseer)] if context.overseer is not None else [])
    entries += [("Distriktstjener",contact) for contact in context.territory_servants]
    people = []
    for role,contact in entries:
        require(type(contact) is InviteContact)
        name = _mail_label(contact.name)
        if name:
            phone = contact.phone if type(contact.phone) is str and re.fullmatch(r"\+[1-9][0-9]{6,14}",contact.phone) else ""
            people.append((role,name,phone))
    return people


def mail_payload(link, account, recipient, code, *, context=InviteMailContext(), group_transfer=False):
    require(type(group_transfer) is bool)
    link = invitation_link(link, account)
    require(type(recipient) is str and len(recipient) <= 254 and MAILBOX.fullmatch(recipient))
    require(type(code) is str and HEX.fullmatch(code) is not None)
    contacts = _mail_contacts(context)
    congregation = _mail_label(context.congregation)
    heading = "Invitation til LTM Portal Beta"
    intro = (f"Du er inviteret til at bruge LTM Portal Beta i {congregation}."
             if congregation else "Du er inviteret til at bruge LTM Portal Beta.")
    title = "Du er inviteret"
    step_three = ("Vælg Jeg har en invitation, indsæt hele koden, og vælg Næste. "
                  "Vælg derefter Videre, og opret din adgangsnøgle.")
    next_time = "Gem dit personlige startlink. Næste gang logger du ind med adgangsnøglen, ikke med koden."
    after = "Invitationen udløber. Videresend den ikke."
    unexpected = "Forventede du ikke invitationen? Du kan se bort fra mailen."
    if group_transfer:
        heading = "Ny adgangsnøgle til LTM Portal Beta"
        title = "Opret en ny adgangsnøgle"
        intro = "Din administrator har godkendt en gruppeflytning i LTM Portal Beta."
        step_three = ("Indsæt koden under Engangskode til gruppeflytning, og opret din nye adgangsnøgle. "
                      "Vent på administratorens bekræftelse, før du logger ind.")
        after = "Brug koden med det samme. Den udløber hurtigt. Videresend den ikke."
        next_time = ""
        unexpected = "Forventede du ikke gruppeflytningen? Kontakt din administrator."
    contact_text = "\n".join(f"{role}: {name}" + (f" · {phone}" if phone else "")
                               for role,name,phone in contacts)
    help_text = ("Har du brug for hjælp?\n" + contact_text if contacts
                 else "Har du brug for hjælp? Kontakt din administrator.")
    text = (
        intro + "\n\n"
        "1. Kopiér din engangskode: " + code + "\n"
        "2. Åbn LTM Portal: " + link + "\n"
        "3. " + step_three + "\n\n" + (next_time + "\n\n" if next_time else "") + after + "\n\n" + help_text + "\n\n" + unexpected
    )
    lines = "".join(f'<p style="margin:5px 0"><strong>{escape(role)}</strong>: {escape(name)}'
                    + (f' · {escape(phone)}' if phone else "") + "</p>"
                    for role,name,phone in contacts)
    help_html = (f'<p style="margin:0 0 7px;font-weight:bold">Har du brug for hjælp?</p>{lines}'
                 if contacts else '<p style="margin:0">Har du brug for hjælp? Kontakt din administrator.</p>')
    html_step = escape(step_three)
    next_time_html = (f'<p style="margin:11px 0 0">{escape(next_time)}</p>' if next_time else "")
    html = f"""<!doctype html><html lang="da"><meta charset="utf-8">
<body style="margin:0;background:#f0f6fc;color:#15304a;font:16px Arial,sans-serif">
<table role="presentation" width="100%" cellpadding="0" cellspacing="0"><tr><td align="center" style="padding:24px 12px">
<table role="presentation" width="100%" cellpadding="0" cellspacing="0" style="max-width:560px;background:#fff;border:1px solid #d6e5f4;border-radius:20px">
<tr><td style="padding:22px 26px;background:#e6f2ff;color:#133b5e;border-radius:19px 19px 0 0">
<strong style="font-size:21px">LTM Portal</strong> <span style="font-size:12px;color:#245986;letter-spacing:1px">BETA</span></td></tr>
<tr><td style="padding:26px;line-height:1.55">
<h1 style="margin:0 0 9px;font-size:26px;line-height:1.2">{escape(title)}</h1>
<p style="margin:0 0 19px">{escape(intro)}</p>
<p style="margin:0 0 6px;font-weight:bold">1. Kopiér din engangskode</p>
<p style="margin:0 0 18px;padding:12px;background:#edf5ff;border:1px solid #d6e5f4;border-radius:8px;overflow-wrap:anywhere;word-break:break-all"><code style="font:15px monospace">{escape(code)}</code></p>
<p style="margin:0 0 9px;font-weight:bold">2. Åbn LTM Portal</p>
<table role="presentation" cellpadding="0" cellspacing="0"><tr><td bgcolor="#045bb0" style="border-radius:8px">
<a href="{escape(link, quote=True)}" style="display:inline-block;padding:13px 22px;background:#045bb0;color:#fff;border-radius:8px;font-weight:bold;text-decoration:none">Åbn LTM Portal</a></td></tr></table>
<p style="margin:11px 0 0">3. {html_step}</p>
{next_time_html}
<p style="margin:14px 0 0;color:#43566a;font-size:14px">{escape(after)}</p>
</td></tr><tr><td style="padding:17px 26px;background:#f5f9fe;border-top:1px solid #dce5ef;font-size:14px">{help_html}</td></tr>
<tr><td style="padding:13px 26px;color:#53687d;font-size:13px">{escape(unexpected)}</td></tr>
</table></td></tr></table></body></html>"""
    return {"sender": {"name": "LTM Portal Beta", "email": SENDER},
            "to": [{"email": recipient}], "subject": heading + (f" · {congregation}" if congregation else ""),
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
    """One explicitly reviewed Beta send, with no automatic retry."""

    def __init__(self, path, *, recipients, key, reviewed_address=False, connect=BrevoMail._connection, clock=time):
        require(type(reviewed_address) is bool)
        require(type(recipients) is tuple and (0 if reviewed_address else 1) <= len(recipients) <= 10
                and all(type(x) is str and len(x) <= 254 and MAILBOX.fullmatch(x) for x in recipients)
                and len(recipients) == len(set(recipients)))
        require(type(key) is str and re.fullmatch(r"[A-Za-z0-9_.-]{20,512}", key) is not None)
        self.path, self.connect, self.clock = path, connect, clock
        self._recipient_choices, self._key = recipients, key
        self.reviewed_address = reviewed_address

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
        require(type(recipient) is str and len(recipient) <= 254 and MAILBOX.fullmatch(recipient)
                and (self.reviewed_address or recipient in self._recipient_choices))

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

    def send(self, handoff, account, recipient, *, context=InviteMailContext(), group_transfer=False):
        try:
            self.authorize(recipient)
            key = self._key
            code = handoff.get("code")
            require(type(code) is str and HEX.fullmatch(code) is not None)
            require(type(handoff["expires_at"]) is int and self.clock() + 15 < handoff["expires_at"])
            data = mail_payload(handoff["link"], account, recipient, code, context=context, group_transfer=group_transfer)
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
