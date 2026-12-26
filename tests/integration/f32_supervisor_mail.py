"""Disposable Supervisor Desktop-only mail transport. Never release this module."""
from io import BytesIO
from pathlib import Path
import json
import os
import runpy
import ssl
import sys

KEY = "f32-fictional-no-network-provider-key"
ORIGINAL = "f32-original@example.test"
REPLACEMENT = "f32-replacement@example.test"
RECIPIENTS = frozenset((ORIGINAL, REPLACEMENT))
LEGACY_OPTIONS = {"beta_invitation_mail": True,
                  "beta_invitation_mailboxes": ORIGINAL,
                  "beta_invitation_brevo_key": KEY}
_RECEIPT = b'{"messageId":"<f32-fictional-accepted@example.test>"}'


def need(condition):
    if not condition:
        # Do not put address, payload, credential or invitation details in logs.
        raise ValueError("F32 fictional mail transport rejected a request")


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
             and recipients[0]["email"] in RECIPIENTS
             and not (data.keys() & {"cc", "bcc", "replyTo"}))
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
    need(len(sys.argv) == 1 and Path(__file__).resolve() == root / "f32_supervisor_mail.py"
         and os.getuid() == 0 and os.environ.get("LTM_CI_F32_MAIL_OVERLAY") == "1"
         and os.environ.get("LTM_PRIVATE_PAIR_CANDIDATE") == "1"
         and os.environ.get("LTM_CHANNEL") == "beta" and Path("/data").is_dir())
    sys.path.insert(0, str(root))
    install_test_connector()
    print("LTM-F32-MAIL-NO-NETWORK READY", flush=True)
    runpy.run_path(str(root / "normal_private_beta.py"), run_name="__main__")


if __name__ == "__main__":
    main()
