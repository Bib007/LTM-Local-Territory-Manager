"""Disposable Supervisor Desktop-only mail transport. Never release this module."""
from io import BytesIO
from pathlib import Path
import json
import os
import runpy
import re
import stat
from urllib.parse import urlsplit, parse_qs
import ssl
import sys
from tempfile import NamedTemporaryFile

KEY = "f32-fictional-no-network-provider-key"
ORIGINAL = "f32-original@example.test"
REPLACEMENT = "f32-replacement@example.test"
GROUP = "f71-group@example.test"
_CAPTURE = Path("/data/ltm-deployment/ci-f71-mail-capture.json")
_F32_CAPTURE = _CAPTURE.with_name("ci-f32-latest-mail.json")
RECIPIENTS = frozenset((ORIGINAL, REPLACEMENT))
LEGACY_OPTIONS = {"beta_invitation_mail": True,
                  "beta_invitation_mailboxes": ORIGINAL,
                  "beta_invitation_brevo_key": KEY}
_RECEIPT = b'{"messageId":"<f32-fictional-accepted@example.test>"}'


def need(condition):
    if not condition:
        # Do not put address, payload, credential or invitation details in logs.
        raise ValueError("F32 fictional mail transport rejected a request")


def _group_capture(data):
    """Retain only the one fictional envelope needed by the browser rehearsal."""
    text = data.get("textContent")
    need(type(text) is str and data.get("to")==[{"email":GROUP}]
         and "Engangskode til gruppeflytning" in text)
    code = re.search(r"(?m)^1\. Kopiér din engangskode: ([a-f0-9]{64})$",text)
    link = re.search(r"(?m)^2\. Åbn LTM Portal: (https://[^\s]+)$",text)
    need(code is not None and link is not None and code[1] not in link[1])
    fields=parse_qs(urlsplit(link[1]).fragment,strict_parsing=True)
    account=fields.get("account",[])
    need(len(account)==1 and re.fullmatch(r"[a-f0-9-]{36}",account[0]) is not None)
    from portal.haos_invite_mail import invitation_link
    invitation_link(link[1],account[0])
    record={"account":account[0],"code":code[1],"recipient":GROUP,"link":link[1]}
    with os.fdopen(os.open(_CAPTURE,os.O_CREAT|os.O_EXCL|os.O_WRONLY|os.O_NOFOLLOW,0o600),"w") as out:
        json.dump(record,out,separators=(",",":"));out.flush();os.fsync(out.fileno())


def _take_group_capture(account):
    need(not sys.stdout.isatty() and re.fullmatch(r"[a-f0-9-]{36}",account) is not None)
    with os.fdopen(os.open(_CAPTURE,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK),"rb") as source:
        info=os.fstat(source.fileno())
        need(stat.S_ISREG(info.st_mode) and info.st_nlink==1 and not info.st_mode&0o077
             and info.st_uid in (0,10002) and info.st_size<=700)
        raw=source.read(701)
    value=json.loads(raw)
    need(type(value) is dict and value.keys()=={"account","code","recipient","link"}
         and value["account"]==account and value["recipient"]==GROUP
         and re.fullmatch(r"[a-f0-9]{64}",value["code"]) is not None)
    _CAPTURE.unlink()
    sys.stdout.buffer.write(raw)


def _f32_capture(data):
    """Keep only the latest accepted envelope from this no-network fixture."""
    text = data.get("textContent")
    recipient = data["to"][0]["email"]
    need(recipient in RECIPIENTS and type(text) is str)
    code = re.search(r"(?m)^1\. Kopiér din engangskode: ([a-f0-9]{64})$", text)
    link = re.search(r"(?m)^2\. Åbn LTM Portal: (https://[^\s]+)$", text)
    need(code is not None and link is not None and code[1] not in link[1])
    account = parse_qs(urlsplit(link[1]).fragment, strict_parsing=True).get("account", [])
    need(len(account) == 1 and re.fullmatch(r"[a-f0-9-]{36}", account[0]) is not None)
    from portal.haos_invite_mail import invitation_link
    invitation_link(link[1], account[0])
    record = {"account": account[0], "code": code[1], "recipient": recipient, "link": link[1]}
    with NamedTemporaryFile(mode="w", dir=_F32_CAPTURE.parent, prefix=".ci-f32-", delete=False) as out:
        staged = Path(out.name)
        try:
            json.dump(record, out, separators=(",", ":"))
            out.flush()
            os.fsync(out.fileno())
            os.replace(staged, _F32_CAPTURE)
        finally:
            staged.unlink(missing_ok=True)


def _take_f32_capture(account):
    need(not sys.stdout.isatty() and re.fullmatch(r"[a-f0-9-]{36}", account) is not None)
    with os.fdopen(os.open(_F32_CAPTURE, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), "rb") as source:
        info = os.fstat(source.fileno())
        need(stat.S_ISREG(info.st_mode) and info.st_nlink == 1 and not info.st_mode & 0o077
             and info.st_uid == os.getuid() and 0 < info.st_size <= 700)
        raw = source.read(701)
    value = json.loads(raw)
    need(type(value) is dict and value.keys() == {"account", "code", "recipient", "link"}
         and value["account"] == account and value["recipient"] in RECIPIENTS
         and re.fullmatch(r"[a-f0-9]{64}", value["code"]) is not None)
    _F32_CAPTURE.unlink()
    sys.stdout.buffer.write(raw)


class Connection:
    """Minimal HTTPSConnection-compatible sink with no socket, DNS or fallback."""
    def __init__(self, context):
        need(type(context) is ssl.SSLContext and context.verify_mode == ssl.CERT_REQUIRED
             and context.check_hostname and context.minimum_version >= ssl.TLSVersion.TLSv1_2)
        self.state = "new"

    def connect(self):
        need(self.state == "new")
        self.state = "connected"

    def request(self, method, path, body, headers):
        need(self.state == "connected" and method == "POST" and path == "/v3/smtp/email")
        need(headers == {"api-key": KEY, "Content-Type": "application/json", "Accept": "application/json"}
             and type(body) is bytes and 0 < len(body) <= 16000)
        data = json.loads(body)
        recipients = data.get("to") if type(data) is dict else None
        need(type(recipients) is list and len(recipients) == 1 and type(recipients[0]) is dict
             and recipients[0].keys() == {"email"} and type(recipients[0]["email"]) is str
             and recipients[0]["email"] in (frozenset((GROUP,)) if os.environ.get("LTM_CI_F71_MAIL_CAPTURE")=="1"
                                              else RECIPIENTS)
             and not (data.keys() & {"cc", "bcc", "replyTo"}))
        if os.environ.get("LTM_CI_F71_MAIL_CAPTURE")=="1":
            _group_capture(data)
        elif os.environ.get("LTM_CI_F32_MAIL_OVERLAY") == "1":
            _f32_capture(data)
        self.state = "accepted"

    def getresponse(self):
        need(self.state == "accepted")
        self.state = "responded"
        reply = BytesIO(_RECEIPT)
        reply.status = 201
        return reply

    def close(self):
        self.state = "closed"


def install_test_connector():
    from portal.haos_invite_mail import BetaInviteMail
    from portal.secure_mail import BrevoMail

    defaults = BetaInviteMail.__init__.__kwdefaults__
    need(defaults.get("connect") is BrevoMail._connection)
    # Keep normal approval, role, journal, rate/URL checks and payload generation.
    # Replace only the captured constructor default at the last outbound seam.
    BetaInviteMail.__init__.__kwdefaults__ = {**defaults, "connect": Connection}


def main():
    root = Path("/opt/distrikt")
    need(Path(__file__).resolve() == root / "f32_supervisor_mail.py"
         and os.environ.get("LTM_CI_F32_MAIL_OVERLAY") == "1"
         and os.environ.get("LTM_PRIVATE_PAIR_CANDIDATE") == "1" and Path("/data").is_dir())
    if len(sys.argv)==3 and sys.argv[1]=="--take-group" and os.environ.get("LTM_CI_F71_MAIL_CAPTURE")=="1":
        need(os.getuid()==10002)
        _take_group_capture(sys.argv[2])
        return
    if len(sys.argv) == 3 and sys.argv[1] == "--take-f32" and os.environ.get("LTM_CI_F71_MAIL_CAPTURE") != "1":
        need(os.getuid() == 10002)
        _take_f32_capture(sys.argv[2])
        return
    need(len(sys.argv) == 1 and os.getuid()==0 and os.environ.get("LTM_CHANNEL") == "beta")
    sys.path.insert(0, str(root))
    install_test_connector()
    print("LTM-F32-MAIL-NO-NETWORK READY", flush=True)
    runpy.run_path(str(root / "normal_private_beta.py"), run_name="__main__")


if __name__ == "__main__":
    main()
