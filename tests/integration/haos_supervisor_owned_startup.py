"""Verify boot and pairing through the installed apps, never a second listener."""
import json
import os
from pathlib import Path
import re
import selectors
import subprocess
import sys
import time

from haos_supervisor_operator_pair import PORT, DESK, ROOTS, SLUGS, UIDS
from haos_supervisor_portal_passkey import HOST, REQUEST

PINS = """
from cryptography import x509
from cryptography.hazmat.primitives import hashes
from pathlib import Path
import sys
identity = Path(sys.argv[1]) / "pairing-identity" / "app.pem"
cert = x509.load_pem_x509_certificate(identity.read_bytes())
print(cert.fingerprint(hashes.SHA256()).hex())
"""
SETUP_READY = """
# Connecting would consume the one pairing connection. Observe LISTEN only.
from pathlib import Path
port = f"{9246:04X}"
assert any(row.split()[1].endswith(":"+port) and row.split()[3] == "0A"
           for row in Path("/proc/net/tcp").read_text().splitlines()[1:])
"""
ORIGIN = """
from pathlib import Path
import stat
paths = [p for p in Path("/tmp").glob("ltm-paired-login-*")
         if (p/"beta-origin.sock").exists()]
assert len(paths) == 1
assert stat.S_ISSOCK((paths[0]/"beta-origin.sock").lstat().st_mode)
assert not (paths[0]/"portal-device-login.json").exists()
print(paths[0])
"""
VERSION_READY = """
from portal.haos_peer_transport import read_verified_portal_pointer
assert read_verified_portal_pointer() is not None
"""

DESKTOP_HTTP_READY = """
import json
from urllib.request import build_opener, ProxyHandler
with build_opener(ProxyHandler({})).open("http://127.0.0.1:8788/api/ping", timeout=2) as reply:
    assert reply.status == 200 and json.load(reply)["version"] == "2.0.0-beta.1"
"""
REGISTRY = {
    DESK: """
from distrikt.app.haos_peer_registry import HAOSDesktopPeerRegistry
print(HAOSDesktopPeerRegistry().transport_credential())
""",
    PORT: """
from portal.haos_peer_registry import HAOSPortalPeerRegistry
r=HAOSPortalPeerRegistry.from_owned_admin_key()
with r._transaction() as db:
    live=r._active(db,r._now())
    assert len(live)==1
    print(live[0][0])
""",
}



DESKTOP_LOOPBACK = r"""
from http.cookiejar import CookieJar
import json
import re
import sys
from secrets import token_urlsafe
from urllib.error import HTTPError, URLError
from urllib.request import build_opener, HTTPCookieProcessor, ProxyHandler, Request

port = int(sys.argv[1]) if len(sys.argv) > 1 else 8788
assert 1 <= port <= 65535
base = f"http://127.0.0.1:{port}"
client = build_opener(ProxyHandler({}),HTTPCookieProcessor(CookieJar()))
csrf = None

class PublisherProbeBusy(Exception):
    pass

def call(path, body=None, raw=False, *, identify_publisher_probe_busy=False):
    headers = {"origin":base}
    if csrf:
        headers["X-Distrikt-Token"] = csrf
    if body is not None:
        headers["Content-Type"] = "application/json"
    req = Request(base+path,data=None if body is None else json.dumps(body).encode(),headers=headers)
    try:
        with client.open(req,timeout=18) as response:
            assert response.status == 200 and response.url == base+path
            payload = response.read(2_000_001)
            assert len(payload) <= 2_000_000
            return payload if raw else json.loads(payload)
    except HTTPError as error:
        probe_shape = type(body) is dict and (
            (path == "/api/portal/publisher-confirm" and set(body) == {"confirmation"})
            or (path == "/api/portal/publisher-access" and set(body) == {"publisher_id","enabled"}
                and body["enabled"] is True))
        if identify_publisher_probe_busy and probe_shape and error.code == 400:
            try:
                refusal = json.loads(error.read(513))
            except (OSError, ValueError, UnicodeError):
                refusal = None
            if refusal == {"error":"En forbindelsestest kører allerede."}:
                # This response is produced before the permit is consumed.
                raise PublisherProbeBusy from None
        raise SystemExit(f"LTM-DESKTOP-CI {path} http-{error.code}") from None
    except (URLError, TimeoutError, ValueError, AssertionError):
        raise SystemExit(f"LTM-DESKTOP-CI {path} request-failed") from None

def expect(value, label):
    if not value:
        raise SystemExit(f"LTM-DESKTOP-CI {label} unexpected-result")

def csrf_token():
    doc = call("/",raw=True)
    token = re.search(rb'<meta name="app-token" content="([a-zA-Z0-9_-]+)">',doc)
    expect(token,"csrf")
    return token[1].decode()

"""

DESKTOP_INVITATION = DESKTOP_LOOPBACK + r"""
name, password = "TEST HAOS Admin", "Test!" + token_urlsafe(24) + "7"
mode = sys.argv[2] if len(sys.argv) > 2 else "invitation"
if mode in ("card-scope", "read-scope"):
    raw = sys.stdin.buffer.read(512)
    data = json.loads(raw)
    assert set(data) == ({"password"} if mode == "card-scope" else {"password","publisher"})
    password = data["password"]
    assert re.fullmatch(r"Test![a-zA-Z0-9_-]{32}7",password)
if mode == "read-scope":
    assert isinstance(data["publisher"],str) and re.fullmatch(r"[a-zA-Z0-9_-]{1,64}",data["publisher"])
    expect(call("/api/login",{"name":name,"password":password}).get("ok") is True,"profile-login")
    csrf = csrf_token()
    print(json.dumps(call("/api/portal/fixture-owned-card-scope",{"publisher_id":data["publisher"]}),
                     separators=(",",":")))
    sys.exit(0)
assert mode in ("invitation","card-scope")
expect(call("/api/login",{"password":"ci-fictional-candidate-only"}).get("ok") is True,"initial-login")
csrf = csrf_token()
expect(call("/api/profiles/activate",{"confirmation":"AKTIVÉR PROFILER","name":name,"password":password}).get("ok") is True,
       "activate-profile")
expect(call("/api/login",{"name":name,"password":password}).get("ok") is True,"profile-login")
csrf = csrf_token()

def change(action,data):
    snapshot = call("/api/state")["profile"]["snapshot"]
    receipt = call("/api/mutate",{"action":action,"data":data,"profile_snapshot":snapshot})
    expect(receipt.get("ok") is True,action)
    return receipt["result"]

change("portal.setup.enable",{})
change("portal.setup.address",{"origin":"https://betaportal.localterritorymanager.com"})
publisher = change("publisher.save",{"name":"TEST HAOS Helene","group":"TEST NORD"})["id"]
review = call("/api/portal/publisher-preview",{"publisher_id":publisher})
expect(review.get("publisher_id") == publisher and review.get("delivery") is True
       and review.get("access_action") is True,"invitation-preview")
expect(call("/api/portal/publisher-confirm",{"confirmation":review["confirmation"]}) == {"status":"received"},
       "invitation-confirm")
expect(call("/api/portal/publisher-access",{"publisher_id":publisher,"enabled":True}) == {"status":"enabled"},
       "publisher-access")
if len(sys.argv) > 2 and sys.argv[2] == "card-scope":
    scope = call("/api/portal/fixture-owned-card-scope",{"publisher_id":publisher})
    print(json.dumps({"scope":scope,"publisher":publisher},separators=(",",":")))
else:
    print("Installed Desktop approved one fictional invitation and enabled that publisher separately.")
"""

DESKTOP_CARD_STEP = DESKTOP_LOOPBACK + r"""
from portal.haos_peer_transport import VerifiedDesktopScope
from portal.haos_version_gate import VersionPointer
from portal.peer_pairing import Binding
from scripts.ltm2_haos_desktop_sync import do_installed_owned_card_step
from portal.haos_deployment import isolated_owned_cards_image

assert isolated_owned_cards_image()
data = json.loads(sys.stdin.buffer.read(4097))
assert data.keys() == {"password","publisher","scope","card","person","operation"}
assert re.fullmatch(r"Test![a-zA-Z0-9_-]{32}7",data["password"])
assert call("/api/login",{"name":"TEST HAOS Admin","password":data["password"]}).get("ok") is True
csrf = csrf_token()

def parse(value):
    return VerifiedDesktopScope(**{**value,"binding":Binding(**value["binding"]).checked(),
        "desktop_pointer":VersionPointer(**value["desktop_pointer"])})

def read_scope():
    return parse(call("/api/portal/fixture-owned-card-scope",{"publisher_id":data["publisher"]}))

import time
scope = parse(data["scope"])
# The Portal exchange may admit this operation at any point in its
# five-second request window, after checking the live account and version
# pair. The driver previously stopped seeking the lease before that window
# closed. Retry only an explicit "no pending lease", never a mutation.
deadline = time.monotonic()+6
while True:
    result = do_installed_owned_card_step(scope=scope,read_current_scope=read_scope,
                                         card=data["card"],person=data["person"],operation=data["operation"])
    # A false read did not claim anything. Never retry a failed or ambiguous operation.
    if data["operation"] != "read" or result is not False or time.monotonic() >= deadline:
        break
    time.sleep(.075)
print(json.dumps({"result":result},separators=(",",":")))
"""


INVITATION = """
import os
from pathlib import Path
import stat
paths = [p/"invitation.json" for p in Path("/tmp").glob("ltm-owned-invites-*")
         if (p/"invitation.json").is_file()]
assert len(paths) == 1
path = paths[0]
fd = os.open(path,os.O_RDONLY|os.O_NOFOLLOW)
with os.fdopen(fd,"rb") as stream:
    info = os.fstat(stream.fileno())
    assert stat.S_ISREG(info.st_mode) and info.st_uid == os.getuid()
    assert info.st_nlink == 1 and (info.st_mode & 0o077) == 0 and 1 <= info.st_size <= 256
    raw = stream.read(257)
    path.unlink()
    print(raw.decode("ascii"))
"""


CARD_PEER_CERTIFICATE = r"""
from portal.haos_deployment import isolated_owned_login_image
from portal.storage import _private
from pathlib import Path
from base64 import b64encode
from ssl import PEM_cert_to_DER_cert
import sys
role = sys.argv[1]
assert isolated_owned_login_image() and role in ("desktop","portal")
parent = "/data" if role == "desktop" else "/config"
path = Path(parent)/"ltm-deployment"/(role+"-peer")/"app.pem"
_private(path)
with path.open("rb") as stream:
    pem = stream.read(16385)
assert 1 <= len(pem) <= 16384
print(b64encode(PEM_cert_to_DER_cert(pem.decode("ascii"))).decode("ascii"))
"""

CARD_CHALLENGE_SIGN = r"""
from base64 import b64encode
import json
import sys
from scripts.ltm2_owned_card_fixture import sign_installed_card_challenge
from portal.peer_pairing import Binding
raw = sys.stdin.buffer.read(2049)
assert 1 <= len(raw) <= 2048
value = json.loads(raw)
assert type(value) is dict and value.keys() == {"challenge","code","binding"}
signature = sign_installed_card_challenge(sys.argv[1],value["challenge"],value["code"],Binding(**value["binding"]))
print(b64encode(signature).decode("ascii"))
"""


CARD_INSTALL = r"""
from base64 import b64decode
from dataclasses import asdict
import json
import sys
from portal.haos_peer_transport import VerifiedDesktopScope
from portal.haos_version_gate import VersionPointer
from portal.peer_pairing import Binding
from scripts.ltm2_owned_card_fixture import (
    activate_installed_card_store, install_owned_desktop_store,
    install_owned_portal_store, sign_installed_card_challenge,
)

def receive():
    raw = sys.stdin.buffer.readline(65537)
    assert raw.endswith(b"\n") and 0 < len(raw) <= 65536
    return json.loads(raw)

def send(data):
    print(json.dumps(data,separators=(",",":")),flush=True)

def parse_scope(data):
    return VerifiedDesktopScope(**{
        **data, "binding":Binding(**data["binding"]).checked(),
        "desktop_pointer":VersionPointer(**data["desktop_pointer"]),
    })

action, role = sys.argv[1:]
data = receive()
if action == "activate":
    activate_installed_card_store(role,data)
    send({"ready":True})
    sys.exit(0)
assert action == "install"
scope = parse_scope(data["scope"])
shared = dict(scope=scope,streams=tuple(data["streams"]),receipt_key=bytes.fromhex(data["receipt"]),
              marker_token=data["token"])
if role == "desktop":
    assert data.keys() == {"scope","streams","receipt","token","credential"}
    pointer, card, person = install_owned_desktop_store(**shared,credential=data["credential"])
    send(dict(pointer=pointer,card=card,person=person))
elif role == "portal":
    from portal.contract_version import V2
    from dataclasses import replace
    assert data.keys() == {"scope","streams","receipt","token","certificates"}
    assert tuple(sorted(data["certificates"])) == ("desktop","portal")
    binding = replace(scope.binding,contract_version=V2)

    def desktop_sign(challenge,code,b):
        assert b == binding
        send(dict(op="sign",challenge=challenge,code=code))
        response = receive()
        assert response.keys() == {"signature"}
        return b64decode(response["signature"],validate=True)

    def portal_sign(challenge,code,b):
        assert b == binding
        return sign_installed_card_challenge("portal",challenge,code,b)

    def live_scope():
        send(dict(op="scope"))
        response = receive()
        assert response.keys() == {"scope"}
        return parse_scope(response["scope"])

    pointer, credential = install_owned_portal_store(**shared,
        desktop_certificate=b64decode(data["certificates"]["desktop"],validate=True),
        portal_certificate=b64decode(data["certificates"]["portal"],validate=True),
        sign_desktop=desktop_sign,sign_portal=portal_sign,read_current_scope=live_scope)
    send(dict(op="done",pointer=pointer,credential=credential))
else:
    raise ValueError("Wrong app role")
"""


CARD_WITNESS_PROVISION = r"""
const https = require("node:https"), fs = require("node:fs");
(async () => {
  const {token,ca,pair} = JSON.parse(fs.readFileSync(0,"utf8"));
  const host = "ltm-beta-cards-version.test";
  if (!/^[A-Za-z0-9_-]{43}$/.test(token) || typeof ca !== "string"
      || Object.keys(pair).sort().join(",") !== "desktop,portal"
      || !Object.values(pair).every(p => p.revision === 1 && /^[0-9a-f]{64}$/.test(p.digest))) throw Error();
  const body = JSON.stringify({op:"provision",pair});
  await new Promise((resolve,reject) => {
    const req = https.request({host:"127.0.0.1",port:443,servername:host,ca,path:"/v1/marker",
        method:"POST",headers:{host,authorization:"Bearer "+token,
        "content-type":"application/json","content-length":Buffer.byteLength(body)}},res => {
      let response = "";
      res.on("data",chunk => { response += chunk; if (response.length > 128) req.destroy(Error()); });
      res.on("end",() => res.statusCode === 201 && response === '{"state":"provisioned"}'
                        ? resolve() : reject(Error()));
    });
    req.setTimeout(3000,() => req.destroy(Error()));
    req.on("error",reject);
    req.end(body);
  });
  console.log("The isolated card witness accepted the initial pair.");
})().catch(() => { console.error("The isolated card witness did not accept initial state."); process.exitCode = 1; });
"""


def approved_card_scope(raw, *, account, pins):
    """Match only the just-activated fixture account and approved pair pins."""
    from portal.access_policy import uuid
    from portal.haos_peer_transport import VerifiedDesktopScope
    from portal.haos_version_gate import VersionPointer
    from portal.peer_pairing import Binding

    if type(raw) is not bytes or not 1 <= len(raw) <= 2048:
        raise ValueError("Invalid fictional Desktop scope")
    record = json.loads(raw)
    if type(record) is not dict or record.keys() != set(VerifiedDesktopScope.__dataclass_fields__):
        raise ValueError("Invalid fictional Desktop scope fields")
    if record["account_id"] != account or record["enabled"] is not True or record["invitation"] is not None:
        raise ValueError("Desktop did not confirm the same active fictional account")
    if type(record["revision"]) is not int or record["revision"] != 1:
        raise ValueError("Expected the first fictional permission revision")
    binding = Binding(**record.pop("binding")).checked()
    pointer = VersionPointer(**record.pop("desktop_pointer"))
    pointer.request_value()
    if pointer.role != "desktop" or (binding.desktop_pin,binding.portal_pin) != pins or (
            record["installation_id"],record["epoch_id"]) != (binding.portal_id,binding.epoch_id):
        raise ValueError("Fictional scope does not match the paired apps")
    for value in (record["account_id"],record["publisher_id"],record["group_id"]):
        uuid(value)
    return VerifiedDesktopScope(**record,binding=binding,desktop_pointer=pointer)


def safe_desktop_ci_report(stderr):
    """Report only fixed route/phase names and response classes; never raw stderr."""
    if type(stderr) is not bytes:
        return None
    fixed = {"csrf","initial-login","activate-profile","profile-login","portal.setup.enable",
             "portal.setup.address","publisher.save","invitation-preview","invitation-confirm","publisher-access",
             "/", "/api/login","/api/profiles/activate","/api/state","/api/mutate",
             "/api/portal/publisher-preview","/api/portal/publisher-confirm",
             "/api/portal/publisher-access","/api/portal/fixture-owned-card-scope"}
    for line in stderr.decode("ascii",errors="replace").splitlines():
        parts = line.split(" ")
        if (len(parts) == 3 and parts[0] == "LTM-DESKTOP-CI" and parts[1] in fixed
                and re.fullmatch(r"http-[1-5][0-9]{2}|request-failed|unexpected-result",parts[2])):
            return line
    return None


class InstalledOwnedPair:
    def _is_beta7_synthetic_upgrade(self):
        return False

    def _is_beta7_synthetic_first_pair(self):
        return False

    def __init__(self,outer):
        if ((os.environ.get("GITHUB_ACTIONS"),os.environ.get("RUNNER_ENVIRONMENT"),
                os.environ.get("GITHUB_HEAD_REF")) != ("true","github-hosted","feature/ltm2-haos-congregation-beta")
                and not (self._is_beta7_synthetic_upgrade() or self._is_beta7_synthetic_first_pair())):
            raise ValueError("This runner is available only in the isolated Supervisor job")
        if not re.fullmatch(r"ltm-supervisor-"+re.escape(os.environ["GITHUB_RUN_ID"])+r"-[0-9]+",outer):
            raise ValueError("Unexpected disposable Supervisor identity")
        self.base = ["docker","exec","-i",outer]
        host = subprocess.check_output(["docker","info","--format","{{.ID}}"]).strip()
        nested = self.run("docker","info","--format","{{.ID}}").stdout.strip()
        if not nested or host == nested:
            raise ValueError("A separate nested Docker daemon is required")

    def run(self,*args,data=None,check=True,timeout=18):
        return subprocess.run([*self.base,*args],input=data,capture_output=True,check=check,timeout=timeout)

    def app(self,role):
        slug = SLUGS[role]
        matches = [f"{prefix}_local_{slug}" for prefix in ("app","addon")
                   if not self.run("docker","container","inspect",f"{prefix}_local_{slug}",check=False).returncode]
        if len(matches) != 1:
            raise ValueError("Expected one installed app with its unchanged slug")
        return matches[0]

    def command(self,role,*args,data=None,check=True,timeout=18):
        uid = UIDS[role]
        try:
            return self.run("docker","exec","-i","--user",f"{uid}:{uid}",self.app(role),*args,
                            data=data,check=check,timeout=timeout)
        except subprocess.CalledProcessError as error:
            report = safe_desktop_ci_report(error.stderr)
            if role == DESK and report is not None:
                print(report,file=sys.stderr,flush=True)
            raise

    def options(self,role,options):
        result = self.run("docker","exec","-i","hassio_cli","sh","-ec",'''
test -n "$SUPERVISOR_TOKEN"
wget -qO- --header "Authorization: Bearer $SUPERVISOR_TOKEN" \
  --header "Content-Type: application/json" --post-data "$(cat)" \
  "http://supervisor/addons/$1/options"
''',"sh","local_"+SLUGS[role],data=json.dumps({"options":options}).encode())
        if json.loads(result.stdout).get("result") != "ok":
            raise ValueError("Supervisor declined test pairing options")

    def restart(self,role):
        self.run("ha","apps","restart","local_"+SLUGS[role],timeout=150)

    def await_result(self,role,program,*args,seconds=50):
        until = time.monotonic()+seconds
        while time.monotonic() < until:
            reply = self.command(role,"python3","-c",program,*args,check=False)
            if not reply.returncode:
                return reply.stdout.decode().strip()
            time.sleep(.5)
        raise TimeoutError("The installed "+role+" did not reach the expected stage")

    def runtime(self):
        path = self.await_result(PORT,ORIGIN)
        if not re.fullmatch(r"/tmp/ltm-paired-login-[a-zA-Z0-9_]{8}",path):
            raise ValueError("Unexpected local origin socket directory")
        return path

    def request(self,runtime,method,path,headers=(),body=""):
        payload = json.dumps([method,path,list(headers),body]).encode()
        raw = self.command(PORT,"python3","-c",REQUEST,runtime,HOST,data=payload)
        return json.loads(raw.stdout)

    def read_descriptor(self,runtime):
        from base64 import b64decode
        status,headers,wire = self.request(runtime,"GET","/haos-sign-in")
        if status != 200 or headers.get("cache-control",headers.get("Cache-Control")) != "no-store":
            raise ValueError("The installed private login descriptor is unavailable")
        return json.loads(b64decode(wire,validate=True))["descriptor"]

    def paired_credential(self):
        desktop = self.await_result(DESK,REGISTRY[DESK])
        portal = self.await_result(PORT,REGISTRY[PORT])
        if portal != desktop or not re.fullmatch(r"[a-f0-9-]{36}",portal):
            raise ValueError("Both installed apps must agree on the paired credential")
        return portal

    def pair(self,tokens):
        role_names = {"desktop","portal","provisioner"}
        if (tokens.keys() != role_names or len(set(tokens.values())) != 3
                or not all(re.fullmatch(r"[A-Za-z0-9_-]{43}",value) for value in tokens.values())):
            raise ValueError("Expected three separate test witness credentials")
        pins = {role:self.await_result(role,PINS,ROOTS[role]) for role in (PORT,DESK)}
        if len(set(pins.values())) != 2 or not all(re.fullmatch(r"[a-f0-9]{64}",v) for v in pins.values()):
            raise ValueError("Expected two different public pairing pins")

        def options(role,other):
            all_ = dict(congregation_peer_transport=True,peer_fingerprint=pins[other],
                        version_origin="https://ltm-beta-version.test",version_token=tokens[role])
            if role == DESK:
                all_.update(password="ci-fictional-candidate-only",access_host="homeassistant.local",
                            drift_status=False,private_pc_browser=False)
            else:
                all_.update(private_device_login=False,public_beta_login=False)
            return all_

        self.options(PORT,options(PORT,DESK))
        self.restart(PORT)
        self.await_result(PORT,SETUP_READY,seconds=25)
        desktop = options(DESK,PORT)
        self.options(DESK,dict(desktop,version_setup_key=tokens["provisioner"]))
        self.restart(DESK)
        confirmed = self.paired_credential()
        self.await_result(DESK,VERSION_READY)
        self.options(DESK,desktop)
        self.await_result(DESK,DESKTOP_HTTP_READY,seconds=25)
        return confirmed

    def approved_invitation_and_card_scope(self):
        from secrets import token_urlsafe

        pins = tuple(self.await_result(role,PINS,ROOTS[role]) for role in (DESK,PORT))
        password = "Test!"+token_urlsafe(24)+"7"
        result = self.command(DESK,"python3","-c",DESKTOP_INVITATION,"8788","card-scope",timeout=75,
                              data=json.dumps(dict(password=password)).encode())
        initial = json.loads(result.stdout)
        invitation = json.loads(self.await_result(PORT,INVITATION,seconds=12))
        if invitation.keys() != {"account","code"} or initial.keys() != {"scope","publisher"}:
            raise ValueError("Invalid fictional invitation handoff")
        scope = approved_card_scope(json.dumps(initial["scope"]).encode(),account=invitation["account"],pins=pins)

        def read_scope():
            packet = json.dumps(dict(password=password,publisher=initial["publisher"])).encode()
            reread = self.command(DESK,"python3","-c",DESKTOP_INVITATION,"8788","read-scope",data=packet)
            return approved_card_scope(reread.stdout,account=invitation["account"],pins=pins)

        self._card_admin = dict(password=password,publisher=initial["publisher"])
        return invitation,scope,read_scope


    def card_pair_public_inputs(self, scope):
        """Only each live peer's public DER certificate leaves its container."""
        from base64 import b64decode
        from hashlib import sha256

        certificates = {}
        for role in (DESK,PORT):
            result = self.command(role,"python3","-c",CARD_PEER_CERTIFICATE,role)
            certificate = b64decode(result.stdout.strip(),validate=True)
            if not 1 <= len(certificate) <= 16384 or sha256(certificate).hexdigest() != getattr(scope.binding,role+"_pin"):
                raise ValueError("A card peer changed its approved certificate")
            certificates[role] = certificate
        return certificates

    def sign_card_challenge(self, role, challenge, code, binding):
        """Run the already paired app's role-specific signer; never copy keys."""
        from base64 import b64decode
        from dataclasses import asdict
        from portal.access_policy import uuid
        from portal.contract_version import V2

        if (role not in (DESK,PORT) or binding.checked().contract_version != V2
                or uuid(challenge) != challenge or not re.fullmatch(r"[A-Za-z0-9_-]{43}",code)):
            raise ValueError("Invalid fictional pairing challenge")
        request = json.dumps(dict(challenge=challenge,code=code,binding=asdict(binding)),
                              separators=(",",":")).encode()
        response = self.command(role,"python3","-c",CARD_CHALLENGE_SIGN,role,data=request)
        signature = b64decode(response.stdout.strip(),validate=True)
        if not 1 <= len(signature) <= 256:
            raise ValueError("Invalid installed card peer signature")
        return signature


    def provision_cards_witness(self, *, desktop, portal, token, ca):
        """One first-time, exact pointer pair on the separate nested service."""
        from portal.beta_data_version import _pointer

        if (not all(_pointer(value) and value["revision"] == 1 for value in (desktop,portal))
                or type(token) is not str or not re.fullmatch(r"[A-Za-z0-9_-]{43}",token)
                or type(ca) is not str or not ca.startswith("-----BEGIN CERTIFICATE-----")
                or len(ca) > 4096):
            raise ValueError("Invalid isolated card witness input")
        request = json.dumps(dict(token=token,ca=ca,pair=dict(desktop=desktop,portal=portal)),
                              separators=(",",":")).encode()
        response = self.run("docker","exec","-i","--user","1000:1000","ltm-paired-cards-witness",
                            "node","-e",CARD_WITNESS_PROVISION,data=request)
        if response.stdout.strip() != b"The isolated card witness accepted the initial pair.":
            raise ValueError("The isolated card witness did not confirm the exact pair")


    def _portal_card_install(self, packet, scope, read_scope):
        from base64 import b64encode
        from dataclasses import asdict, replace
        from portal.contract_version import V2

        command = [*self.base,"docker","exec","-i","--user",f"{UIDS[PORT]}:{UIDS[PORT]}",
                   self.app(PORT),"python3","-c",CARD_INSTALL,"install",PORT]
        enqueue = lambda record: json.dumps(record,separators=(",",":")).encode()+b"\n"
        with subprocess.Popen(command,stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL) as process, selectors.DefaultSelector() as selector:
            buffer = b""
            deadline = time.monotonic()+100
            selector.register(process.stdout,selectors.EVENT_READ)

            def send(record):
                process.stdin.write(enqueue(record))
                process.stdin.flush()

            def receive():
                nonlocal buffer
                while b"\n" not in buffer:
                    delay = deadline-time.monotonic()
                    if delay <= 0 or not selector.select(delay):
                        raise TimeoutError("The installed card provisioner did not respond")
                    chunk = os.read(process.stdout.fileno(),4096)
                    if not chunk or len(buffer)+len(chunk) > 65536:
                        raise ValueError("Invalid card provisioner frame")
                    buffer += chunk
                line, buffer = buffer.split(b"\n",1)
                result = json.loads(line)
                if type(result) is not dict:
                    raise ValueError("Invalid proof response")
                return result

            try:
                send(packet)
                signed = False
                for _ in range(10):
                    request = receive()
                    if request == {"op":"scope"}:
                        current = read_scope()
                        if current != scope:
                            raise ValueError("The approved fictional account changed during setup")
                        send(dict(scope=asdict(current)))
                    elif request.keys() == {"op","challenge","code"} and request["op"] == "sign" and not signed:
                        signature = self.sign_card_challenge(DESK,request["challenge"],request["code"],
                            replace(scope.binding,contract_version=V2))
                        send(dict(signature=b64encode(signature).decode("ascii")))
                        signed = True
                    elif request.keys() == {"op","pointer","credential"} and request["op"] == "done" and signed:
                        process.stdin.close()
                        if buffer or process.wait(timeout=5) != 0:
                            raise ValueError("Portal did not complete cleanly")
                        return request["pointer"],request["credential"]
                    else:
                        raise ValueError("Unexpected card provisioner response")
                raise ValueError("The card provisioner exceeded the callback limit")
            finally:
                if process.poll() is None:
                    process.kill()


    def install_card_stores(self, *, scope, read_scope, card_tokens, ca):
        from base64 import b64encode
        from dataclasses import asdict
        from secrets import token_hex
        from uuid import uuid4
        from portal.access_policy import uuid

        if (card_tokens.keys() != {DESK,PORT,"provisioner"} or len(set(card_tokens.values())) != 3
                or not all(re.fullmatch(r"[A-Za-z0-9_-]{43}",value) for value in card_tokens.values())):
            raise ValueError("Expected three separate card witness tokens")

        def command(role,action,value):
            blob = json.dumps(value,separators=(",",":")).encode()+b"\n"
            return json.loads(self.command(role,"python3","-c",CARD_INSTALL,action,role,data=blob,timeout=50).stdout)

        if read_scope() != scope:
            raise ValueError("The approved fictional account changed before setup")
        certificates = {role:b64encode(der).decode("ascii") for role,der in self.card_pair_public_inputs(scope).items()}
        shared = dict(scope=asdict(scope),streams=[str(uuid4()),str(uuid4())],receipt=token_hex(32))
        pp, credential = self._portal_card_install(dict(shared, token=card_tokens[PORT], certificates=certificates),
                                                   scope,read_scope)
        uuid(credential)
        if read_scope() != scope:
            raise ValueError("The approved fictional account changed after Portal setup")
        desk = command(DESK,"install",dict(shared,token=card_tokens[DESK],credential=credential))
        if desk.keys() != {"pointer","card","person"} or not all(
                type(desk[k]) is str and re.fullmatch(r"[a-zA-Z0-9_-]{1,64}",desk[k]) for k in ("card","person")):
            raise ValueError("Desktop did not confirm the exact isolated profile")
        pointers = dict(desktop=desk["pointer"],portal=pp)
        self.provision_cards_witness(**pointers,token=card_tokens["provisioner"],ca=ca)
        if read_scope() != scope:
            raise ValueError("The approved fictional account changed before activation")
        for role in (PORT,DESK):
            if command(role,"activate",pointers) != {"ready":True}:
                raise ValueError("The app did not activate its own witnessed profile")
        return {"card":desk["card"],"person":desk["person"]}


    def desktop_card_step(self, *, scope, card, person, operation):
        from dataclasses import asdict

        if operation not in ("account","reservation","read","sync-return","return-status"):
            raise ValueError("Invalid fictional Desktop operation")
        packet = {**self._card_admin,"scope":asdict(scope),"card":card,"person":person,"operation":operation}
        response = self.command(DESK,"python3","-c",DESKTOP_CARD_STEP,"8788",
                                data=json.dumps(packet).encode(),timeout=60)
        result = json.loads(response.stdout)["result"]
        if operation == "read":
            if type(result) is not bool:
                raise ValueError("Missing card read outcome")
        elif operation in ("sync-return","return-status"):
            from portal.access_policy import uuid

            if (type(result) is not dict or result.keys() != {"commit_id","sequence","epoch_id"}
                    or uuid(result["commit_id"]) != result["commit_id"]
                    or result["sequence"] != 2 or result["epoch_id"] != scope.epoch_id):
                raise ValueError("Missing or unrelated Desktop return receipt")
        elif type(result) is not int or result != (1 if operation == "account" else 4):
            raise ValueError("Missing Desktop delivery receipt")
        return result


class OwnedCardBrowserProbe:
    """Supply one witnessed Desktop read for the explicitly expected browser POST."""

    PHASES = {"mine-after-login", "available", "claim", "mine-after-restart", "return"}

    def __init__(self, desktop_read=None):
        self.desktop_read = desktop_read
        self._remaining = 0
        self._reads = 0
        self._phase = None

    def arm(self, *, phase, post_number, reads=1):
        if (not callable(self.desktop_read) or self._remaining or self._reads
                or phase not in self.PHASES or post_number not in (1,2) or reads not in (1,2)):
            raise ValueError("Unexpected browser card-read schedule")
        self._phase = phase
        self._remaining, self._reads = post_number, reads

    def request(self, method, path, send):
        if self._remaining and method == "POST" and path == "/v1/content":
            self._remaining -= 1
            if self._remaining == 0:
                from concurrent.futures import ThreadPoolExecutor

                with ThreadPoolExecutor(max_workers=1) as pool:
                    response = pool.submit(self.desktop_read)
                    browser = send()
                    try:
                        witnessed = response.result()
                    except (subprocess.CalledProcessError,subprocess.TimeoutExpired):
                        raise ValueError("Desktop did not complete the witnessed browser card request") from None
                    if witnessed is not True:
                        raise ValueError(
                            f"No Desktop lease for {self._phase}, {self._reads} reads left, Portal HTTP {browser[0]}")
                    self._reads -= 1
                    self._remaining = 1 if self._reads else 0
                    return browser
        return send()

    def check_used(self):
        if self._remaining or self._reads:
            raise ValueError("The expected browser card request was not made")


def verify_owned_browser(pair, runtime, descriptor, restart, *, invitation=None, desktop_read=None):
    """Drive the staged UI and actual Unix TLS origin with a Chromium test passkey."""
    from base64 import b64decode,b64encode
    from urllib.parse import urlencode,urlsplit
    from playwright.sync_api import TimeoutError as BrowserTimeout, sync_playwright
    from portal.content_profile import digest

    if invitation is None:
        invitation = json.loads(pair.await_result(PORT,INVITATION,seconds=12))
    if (invitation.keys() != {"account","code"}
            or not re.fullmatch(r"[a-f0-9-]{36}",invitation["account"])
            or not re.fullmatch(r"[a-f0-9]{64}",invitation["code"])):
        raise ValueError("Invalid one-time fictional invitation")
    start = "https://"+HOST+"/#" + urlencode({"account":invitation["account"],"device-key":digest(descriptor)})
    assets = {"/","/haos-sign-in","/device-content.mjs","/haos-login.mjs",
              "/portal-login.mjs","/passkey.mjs","/portal.css","/v1/content"}

    probe = OwnedCardBrowserProbe(desktop_read)
    restart_posts = []
    after_reboot = False

    def route_request(route):
        req = route.request
        address = urlsplit(req.url)
        path = address.path or "/"
        if ((address.scheme,address.netloc) != ("https",HOST) or address.query
                or path not in assets or req.method != ("POST" if path == "/v1/content" else "GET")):
            route.abort()
            return
        headers = req.all_headers().items()
        payload = b64encode(req.post_data_buffer or b"").decode()
        try:
            status,headers,body = probe.request(req.method,path,lambda:pair.request(runtime,req.method,path,headers,payload))
        except ValueError as error:
            # Print only the fixed phase and status added by this driver,
            # never Playwright request details or encrypted bodies.
            if after_reboot and req.method == "POST" and len(restart_posts) < 16:
                restart_posts.append("aborted")
            if re.fullmatch(r"No Desktop lease for [a-z-]+, [12] reads left, Portal HTTP [1-5][0-9]{2}",str(error)):
                print(str(error),flush=True)
            route.abort()
            return
        if after_reboot and req.method == "POST" and len(restart_posts) < 16:
            restart_posts.append(str(status) if type(status) is int and 100 <= status <= 599 else "invalid")
        route.fulfill(status=status,headers=headers,body=b64decode(body,validate=True))

    def english(page):
        page.goto(start)
        page.locator("#language").select_option("en")

    def confirm_and_close(page, *, after_restart=False):
        continue_button = page.get_by_role("button",name="Continue on this device",exact=True)
        if desktop_read is not None:
            # Let the login preparation finish before counting POSTs. On re-login
            # the preceding click can still be fetching auth.options. The button
            # is only visible after the challenge is ready.
            continue_button.wait_for(state="visible")
            # First POST completes WebAuthn. Second loads My territories using that key.
            probe.arm(phase="mine-after-restart" if after_restart else "mine-after-login",post_number=2)
        continue_button.click()
        if desktop_read is None:
            page.get_by_text("Sign-in confirmed. This test does not display territory data.",exact=True).wait_for()
        else:
            from portal.haos_owned_card_material import OWNED_CARD_NAME, OWNED_CARD_NUMBER

            territory = f"Territory {OWNED_CARD_NUMBER}"
            return_button = page.get_by_role("button",name=f"Return territory · {territory}",exact=True)
            empty = page.get_by_text("You have no active territories.",exact=True)
            if not after_restart:
                empty.wait_for()
                probe.check_used()
                probe.arm(phase="available",post_number=1)
                page.get_by_role("button",name="Load available territories",exact=True).click()
                page.locator("[data-available-list]").get_by_text(f"{territory} · {OWNED_CARD_NAME}",exact=True).wait_for()
                probe.check_used()
                page.get_by_role("button",name=f"Take territory · {territory}",exact=True).click()
                probe.arm(phase="claim",post_number=1,reads=2)  # Mutation followed by the automatic refresh.
                page.get_by_role("button",name="Confirm assignment",exact=True).click()
                page.get_by_text("The territory is saved in Portal. Desktop syncs separately.",exact=True).wait_for()
                return_button.wait_for()
                probe.check_used()
            else:
                try:
                    return_button.wait_for()
                except BrowserTimeout:
                    # Emit only fixed observations. Never include a DOM dump,
                    # account identifiers, card contents, or response bodies.
                    markers = (
                        ("signed-in", page.get_by_text("Sign-in confirmed.", exact=True)),
                        ("login-denied", page.get_by_text(
                            "Access could not be verified.", exact=False)),
                        ("login-uncertain", page.get_by_text(
                            "The connection could not be confirmed.", exact=False)),
                        ("login-checking", page.get_by_text("Checking the passkey…", exact=True)),
                        ("list-loading", page.get_by_text("Loading your active territories…", exact=True)),
                        ("list-error", page.get_by_text(
                            "Your territories could not be loaded securely.", exact=True)),
                        ("list-empty", empty),
                        ("expected-row", page.get_by_text(territory, exact=True)),
                    )
                    seen = ",".join(key for key, locator in markers if locator.first.is_visible()) or "none"
                    print(f"Installed post-restart browser: states={seen}; "
                          f"HTTP={','.join(restart_posts) or 'none'}; "
                          f"card-reads-left={probe._reads}", flush=True)
                    raise
                probe.check_used()
                print("Installed Chromium found the claimed territory after restart.",flush=True)
                return_button.click()
                probe.arm(phase="return",post_number=1,reads=2)
                page.get_by_role("button",name="Confirm return",exact=True).click()
                page.get_by_text("The return is saved in Portal. Desktop sync happens separately.",exact=True).wait_for()
                empty.wait_for()
                probe.check_used()
        page.get_by_role("button",name="Sign out of the test",exact=True).click()
        page.get_by_text("Test sign-in ended.",exact=True).wait_for()

    with sync_playwright() as pw:
        browser = pw.chromium.launch(executable_path=os.environ.get("PORTAL_SHELL_CHROMIUM"),
            args=["--disable-background-networking","--host-resolver-rules=MAP * ~NOTFOUND"])
        context = browser.new_context(service_workers="block")
        page = context.new_page()
        page.set_default_timeout(15_000)
        page.route("**/*",route_request)
        cdp = context.new_cdp_session(page)
        cdp.send("WebAuthn.enable")
        authenticator = cdp.send("WebAuthn.addVirtualAuthenticator",{"options":{
            "protocol":"ctap2","transport":"internal","hasResidentKey":True,
            "hasUserVerification":True,"isUserVerified":True,"automaticPresenceSimulation":True}})["authenticatorId"]

        def key_ids():
            # Do not log or persist the virtual authenticator payload.
            return [entry["credentialId"] for entry in cdp.send("WebAuthn.getCredentials",
                    {"authenticatorId":authenticator})["credentials"]]

        english(page)
        page.get_by_role("button",name="I have an invitation",exact=True).click()
        page.get_by_label("Invitation code",exact=True).fill(invitation.pop("code"))
        page.get_by_role("button",name="Verify invitation",exact=True).click()
        page.get_by_text("Invitation verified. Now create a passkey.",exact=True).wait_for()
        confirm_and_close(page)
        print("Installed Chromium finished the first sign-in and pre-restart checks.",flush=True)
        registered = key_ids()
        if len(registered) != 1:
            raise ValueError("Expected exactly one registered credential")
        page.goto("about:blank")
        context.clear_cookies()
        runtime = restart()
        if pair.read_descriptor(runtime) != descriptor:
            raise ValueError("Installed Portal changed service identity across restart")
        print("Both installed apps restarted with the same pairing and Portal identity.",flush=True)
        after_reboot = True
        english(page)
        page.get_by_role("button",name="Sign in with a passkey",exact=True).click()
        confirm_and_close(page,after_restart=True)
        if key_ids() != registered:
            raise ValueError("The installed login did not keep the same credential")
        context.close()
    print("Chromium used the same fictional passkey after the paired Supervisor app restart.")
    if desktop_read is not None:
        print("Chromium claimed and then returned the same fictional card after reusing its passkey. Desktop return receipt is a separate check.")


def main():
    pair = InstalledOwnedPair(sys.argv[1])
    setup = Path(sys.argv[2])
    if setup.name != "operator-setup.json" or setup.is_symlink() or setup.stat().st_mode & 0o077:
        raise ValueError("Use only the private setup credentials created for this run")
    tokens = json.loads(setup.read_bytes())
    credential = pair.pair(tokens)
    descriptor = pair.read_descriptor(pair.runtime())
    invitation = desktop_read = None
    if len(sys.argv) == 4 and sys.argv[3] == "--owned-cards":
        card_setup, ca = setup.with_name("operator-cards-setup.json"), setup.with_name("ca.crt")
        if (card_setup.is_symlink() or card_setup.stat().st_mode & 0o077
                or ca.is_symlink() or not ca.is_file() or ca.stat().st_size > 4096):
            raise ValueError("Use only private witness files for this run")
        card_tokens = json.loads(card_setup.read_bytes())
        if set(tokens.values()) & set(card_tokens.values()):
            raise ValueError("The login and card witness roles must have separate tokens")
        invitation, scope, read_scope = pair.approved_invitation_and_card_scope()
        card = pair.install_card_stores(scope=scope,read_scope=read_scope,card_tokens=card_tokens,ca=ca.read_text())
        pair.restart(PORT)
        pair.runtime()
        for stage in ("account","reservation"):
            pair.desktop_card_step(scope=scope,**card,operation=stage)
        desktop_read = lambda: pair.desktop_card_step(scope=scope,**card,operation="read")
    elif len(sys.argv) == 3:
        pair.command(DESK,"python3","-c",DESKTOP_INVITATION,timeout=65)
    else:
        raise ValueError("Unknown isolated Supervisor mode")

    def restart():
        for role in (PORT,DESK):
            pair.restart(role)
        pair.await_result(DESK,VERSION_READY)
        if pair.paired_credential() != credential:
            raise ValueError("Restart changed the pairing")
        return pair.runtime()

    verify_owned_browser(pair,pair.runtime(),descriptor,restart,invitation=invitation,desktop_read=desktop_read)
    if desktop_read is not None:
        returned = pair.desktop_card_step(scope=scope,**card,operation="sync-return")
        restart()
        if pair.desktop_card_step(scope=scope,**card,operation="return-status") != returned:
            raise ValueError("Desktop did not keep its exact return receipt after restart")
        print("Desktop reconciled the two verified events and retained the same return receipt after restart.")


if __name__ == "__main__":
    try:
        main()
    except Exception as error:
        # Keep test setup values and subprocess bodies out of the workflow logs.
        import traceback
        # Report our own driver call sites, not just the Playwright internals.
        frames = traceback.extract_tb(error.__traceback__)
        driver_frames = [frame for frame in frames if frame.filename == __file__]
        where = " ".join(f"{frame.name}:{frame.lineno}" for frame in driver_frames[-8:])
        raise SystemExit(f"Installed owned startup failed: {type(error).__name__} {where}") from None
