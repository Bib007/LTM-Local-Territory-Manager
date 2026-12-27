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


def extra_device_link(link,account):
    suffix="&setup=extra-device"
    require(type(link) is str and link.endswith(suffix) and len(link)<=300)
    invitation_link(link[:-len(suffix)],account)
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


def _ordinary_invitation_parts(link, code, congregation, contacts, *, extra_device=False):
    da_place = f" i {congregation}" if congregation else ""
    en_place = f" in {congregation}" if congregation else ""
    da_intro = f"Du er hermed inviteret til at bruge LTM Portal Beta{da_place}. Her kan du se dine distrikter."
    en_intro = f"You’re invited to use LTM Portal Beta{en_place}. You can use it to see your territories."
    da_copy = "Markér hele koden nedenfor, og vælg Kopiér. På mobilen kan du holde fingeren på koden for at markere den."
    en_copy = "Select the full code below and choose Copy. On a phone, press and hold the code to select it."
    da_steps = ("Vælg Jeg har en invitation, indsæt hele koden, og vælg Næste. "
                "Vælg derefter Videre, og opret din adgangsnøgle.")
    en_steps = ("Choose I have an invitation, paste the full code, and select Next. "
                "Then select Continue and set up your passkey.")
    da_next = "Gem dit personlige startlink. Næste gang logger du ind med adgangsnøglen, ikke med koden."
    en_next = "Save your personal start link. Next time, sign in with your passkey, not the code."
    title = "Velkommen til LTM Portal"
    if extra_device:
        title = "Tilføj en ekstra adgangsnøgle"
        da_intro = "Du har fået en kode til at tilføje en adgangsnøgle på en anden enhed."
        en_intro = "You have a code to add a passkey on another device."
        da_steps = "Åbn linket på den nye enhed. Indsæt hele koden, vælg Næste og derefter Videre."
        en_steps = "Open the link on the new device. Enter the full code, select Next, then Continue."
        da_next = "Din gamle nøgle virker stadig. Log ind med den nye nøgle på den nye enhed."
        en_next = "Your old passkey still works. Use the new passkey to sign in on your new device."
    da_safety = "Invitationen udløber. Videresend den ikke. Forventede du ikke mailen? Du kan se bort fra den."
    en_safety = "This invitation expires. Please don’t forward it. If you weren’t expecting it, you can ignore this email."
    role_en = {"Gruppetilsynsmand": "Group overseer", "Distriktstjener": "Territory servant"}
    contact_lines = [f"{role} / {role_en[role]}: {name}" + (f" · {phone}" if phone else "")
                     for role,name,phone in contacts]
    help_lines = contact_lines or ["Kontakt din administrator. / Please contact your administrator."]
    text = "\n".join((
        "Kære bror eller søster,", da_intro, "", "Dear brother or sister,", en_intro, "",
        "1. Kopiér hele engangskoden / Copy the full one-time code", da_copy, en_copy, "", code, "",
        "2. Åbn LTM Portal / Open LTM Portal", link, "",
        "3. Opret din adgangsnøgle / Set up your passkey", da_steps, en_steps, "",
        da_next, en_next, "", da_safety, en_safety, "",
        "Har du brug for hjælp? / Need a hand?", *help_lines,
    ))
    brand_line = (f'<p style="margin:5px 0 0;color:#e3f1ff;font-size:15px">{escape(congregation)}</p>'
                  if congregation else "")
    help_html = "".join(f'<p style="margin:4px 0">{escape(line)}</p>' for line in help_lines)
    html = f"""<!doctype html><html lang="da"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1"></head>
<body style="margin:0;background:#eef4fa;color:#182e42;font:16px Arial,sans-serif">
<table role="presentation" width="100%" cellpadding="0" cellspacing="0"><tr><td align="center" style="padding:20px 10px">
<table role="presentation" width="100%" cellpadding="0" cellspacing="0" style="max-width:560px;background:#ffffff;border:1px solid #d8e5f1;border-radius:16px">
<tr><td bgcolor="#123554" style="padding:18px 20px;color:#ffffff;border-radius:15px 15px 0 0">
<strong style="font-size:20px">LTM Portal</strong> <span style="font-size:12px;letter-spacing:1px">BETA</span>{brand_line}</td></tr>
<tr><td style="padding:20px;line-height:1.5">
<h1 style="margin:0 0 10px;font-size:25px;line-height:1.2">{escape(title)}</h1>
<p style="margin:0 0 12px"><strong>Kære bror eller søster,</strong><br>{escape(da_intro)}</p>
<p lang="en" style="margin:0 0 20px"><strong>Dear brother or sister,</strong><br>{escape(en_intro)}</p>
<p style="margin:0 0 8px"><strong>1. Kopiér hele engangskoden</strong><br><span lang="en">Copy the full one-time code</span></p>
<p style="margin:0 0 9px;font-size:14px">{escape(da_copy)}<br><span lang="en">{escape(en_copy)}</span></p>
<p dir="ltr" style="margin:0 0 18px;padding:12px;background:#edf5ff;color:#102f50;border:1px solid #b9cfe4;border-radius:8px;overflow-wrap:anywhere;word-break:break-all"><code style="font:16px/1.65 monospace;-webkit-user-select:all;user-select:all">{escape(code)}</code></p>
<p style="margin:0 0 8px"><strong>2. Åbn Portal</strong><br><span lang="en">Open Portal</span></p>
<table role="presentation" cellpadding="0" cellspacing="0"><tr><td bgcolor="#045bb0" style="border-radius:8px">
<a href="{escape(link, quote=True)}" style="display:inline-block;padding:12px 18px;background:#045bb0;color:#ffffff;border-radius:8px;font-weight:bold;text-decoration:none">Åbn LTM Portal</a></td></tr></table>
<p lang="en" style="margin:5px 0 16px;font-size:14px">Open LTM Portal with the button above.</p>
<p style="margin:0 0 6px"><strong>3. Opret din adgangsnøgle</strong><br>{escape(da_steps)}</p>
<p lang="en" style="margin:0 0 14px"><strong>Set up your passkey</strong><br>{escape(en_steps)}</p>
<p style="margin:0 0 6px">{escape(da_next)}</p><p lang="en" style="margin:0">{escape(en_next)}</p>
</td></tr>
<tr><td bgcolor="#f3f7fb" style="padding:15px 20px;border-top:1px solid #d8e5f1;font-size:14px;line-height:1.5">
<p style="margin:0 0 7px"><strong>Har du brug for hjælp? / <span lang="en">Need a hand?</span></strong></p>{help_html}</td></tr>
<tr><td style="padding:14px 20px;color:#384f64;font-size:13px;line-height:1.5">
<p style="margin:0 0 5px">{escape(da_safety)}</p><p lang="en" style="margin:0">{escape(en_safety)}</p></td></tr>
</table></td></tr></table></body></html>"""
    return html,text


def invitation_presentation(value):
    """Validate the final operator-selected wording without changing authorization."""
    require(type(value) is dict and value.keys() == {"language", "greeting"}
            and type(value["language"]) is str and value["language"] in ("da", "en")
            and type(value["greeting"]) is str and value["greeting"] in ("neutral", "brother", "sister"))
    return value["language"], value["greeting"]


def _localized_invitation_parts(link, code, congregation, contacts, presentation):
    language, greeting = invitation_presentation(presentation)
    da = language == "da"
    title = "Invitation til LTM Portal Beta" if da else "Invitation to LTM Portal Beta"
    if congregation:
        title += " · " + congregation
    suffix = ((" i " if da else " in ") + congregation) if congregation else ""
    hello = ({"neutral": "Kære bror eller søster,", "brother": "Kære bror,", "sister": "Kære søster,"}
             if da else {"neutral": "Dear brother or sister,", "brother": "Dear brother,", "sister": "Dear sister,"})[greeting]
    intro = (f"Du er inviteret til LTM Portal Beta{suffix}. Her kan du se dine distrikter." if da else
             f"You’re invited to LTM Portal Beta{suffix}. Here you can see your territories.")
    button = "Åbn LTM Portal" if da else "Open LTM Portal"
    code_label = "Kopiér hele engangskoden:" if da else "Copy the full one-time code:"
    steps = ("Vælg Jeg har en invitation, indsæt koden, og vælg Næste. Vælg derefter Videre, og opret din adgangsnøgle."
             if da else "Choose I have an invitation, paste the code, and select Next. Select Continue, then set up your passkey.")
    save = ("Gem dit personlige startlink. Brug adgangsnøglen næste gang, ikke engangskoden." if da else
            "Save your personal start link. Next time, sign in with your passkey, not the one-time code.")
    safety = ("Koden udløber. Videresend ikke mailen." if da else "The code expires. Please don’t forward this email.")
    roles = {"Gruppetilsynsmand": "Group overseer", "Distriktstjener": "Territory servant"}
    help_lines = [f"{role if da else roles[role]}: {name}" + (f" · {phone}" if phone else "")
                  for role, name, phone in contacts]
    if not help_lines:
        help_lines = ["Kontakt din administrator, hvis du har brug for hjælp." if da else
                      "Contact your administrator if you need help."]
    text = "\n\n".join((hello, intro, code_label + "\n" + code, button + ": " + link,
                        steps, save, safety, "\n".join(help_lines)))
    help_html = "".join(f"<p>{escape(line)}</p>" for line in help_lines)
    html = f"""<!doctype html><html lang="{language}"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1"></head>
<body style="background:#eef4fa;color:#182e42;font:16px Arial,sans-serif;line-height:1.55">
<table role="presentation" width="100%"><tr><td align="center">
<table role="presentation" width="100%" style="max-width:560px;background:#fff;border-radius:16px">
<tr><td style="background:#123554;color:#fff;padding:18px;border-radius:16px 16px 0 0">
<strong>LTM Portal · BETA</strong><br>{escape(congregation)}</td></tr>
<tr><td style="padding:20px"><h1 style="font-size:23px">{escape(title)}</h1>
<p><strong>{escape(hello)}</strong><br>{escape(intro)}</p><p>{escape(code_label)}</p>
<p style="padding:12px;background:#edf5ff;border:1px solid #b9cfe4;border-radius:8px;overflow-wrap:anywhere;word-break:break-all">
<code style="-webkit-user-select:all;user-select:all">{escape(code)}</code></p>
<p><a href="{escape(link, quote=True)}" style="display:inline-block;padding:11px 16px;background:#045bb0;color:#fff;border-radius:8px;text-decoration:none">{escape(button)}</a></p>
<p>{escape(steps)}</p><p>{escape(save)}</p><p>{escape(safety)}</p>{help_html}
</td></tr></table></td></tr></table></body></html>"""
    return title, html, text


def mail_payload(link, account, recipient, code, *, context=InviteMailContext(), group_transfer=False, extra_device=False, presentation=None):
    require(type(group_transfer) is bool and type(extra_device) is bool and not (group_transfer and extra_device))
    link = (extra_device_link if extra_device else invitation_link)(link, account)
    require(type(recipient) is str and len(recipient) <= 254 and MAILBOX.fullmatch(recipient))
    require(type(code) is str and HEX.fullmatch(code) is not None)
    contacts = _mail_contacts(context)
    congregation = _mail_label(context.congregation)
    require(presentation is None or not (group_transfer or extra_device))
    if not group_transfer:
        require(code not in link)
        if presentation is not None:
            subject,html,text = _localized_invitation_parts(link,code,congregation,contacts,presentation)
        else:
            html,text = _ordinary_invitation_parts(link,code,congregation,contacts,extra_device=extra_device)
            subject = "Ekstra adgangsnøgle til LTM Portal Beta" if extra_device else "Invitation til LTM Portal Beta"
            subject += f" · {congregation}" if congregation else ""
        return {"sender": {"name": "LTM Portal Beta", "email": SENDER},
                "to": [{"email": recipient}],
                "subject": subject,
                "htmlContent": html, "textContent": text}

    heading = "Ny adgangsnøgle til LTM Portal Beta"
    title = "Opret en ny adgangsnøgle"
    intro = "Din administrator har godkendt en gruppeflytning i LTM Portal Beta."
    step_three = ("Åbn Hjælp til gruppeflytning. Indsæt koden under Engangskode til gruppeflytning, og opret din nye adgangsnøgle. "
                  "Vent på administratorens bekræftelse, før du logger ind.")
    after = "Brug koden med det samme. Den udløber hurtigt. Videresend den ikke."
    unexpected = "Forventede du ikke gruppeflytningen? Kontakt din administrator."
    contact_text = "\n".join(f"{role}: {name}" + (f" · {phone}" if phone else "")
                               for role,name,phone in contacts)
    help_text = ("Har du brug for hjælp?\n" + contact_text if contacts
                 else "Har du brug for hjælp? Kontakt din administrator.")
    text = (
        intro + "\n\n"
        "1. Kopiér din engangskode: " + code + "\n"
        "2. Åbn LTM Portal: " + link + "\n"
        "3. " + step_three + "\n\n" + after + "\n\n" + help_text + "\n\n" + unexpected
    )
    lines = "".join(f'<p style="margin:5px 0"><strong>{escape(role)}</strong>: {escape(name)}'
                    + (f' · {escape(phone)}' if phone else "") + "</p>"
                    for role,name,phone in contacts)
    help_html = (f'<p style="margin:0 0 7px;font-weight:bold">Har du brug for hjælp?</p>{lines}'
                 if contacts else '<p style="margin:0">Har du brug for hjælp? Kontakt din administrator.</p>')
    html_step = escape(step_three)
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

    def send(self, handoff, account, recipient, *, context=InviteMailContext(), group_transfer=False, extra_device=False, presentation=None):
        try:
            self.authorize(recipient)
            key = self._key
            code = handoff.get("code")
            require(type(code) is str and HEX.fullmatch(code) is not None)
            require(type(handoff["expires_at"]) is int and self.clock() + 15 < handoff["expires_at"])
            data = mail_payload(handoff["link"], account, recipient, code, context=context, group_transfer=group_transfer, extra_device=extra_device, presentation=presentation)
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
