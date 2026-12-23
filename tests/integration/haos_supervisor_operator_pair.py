"""Private hosted Supervisor proof of the existing operator pairing, using fake data."""
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import time

from portal.haos_pair_cli import line_input

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from scripts import haos_pair_operator as operator
from scripts.prepare_haos_deployment import prepare
from test_portal_d19_pairing import material

PORT = "portal"
DESK = "desktop"
SLUGS = {PORT: "ltm_portal_fixture_preview", DESK: "distrikt_beta"}
UIDS = {PORT: 10001, DESK: 10002}
ROOTS = {PORT: "/config/ltm-deployment", DESK: "/data/ltm-deployment"}


def run(args, *, data=None, check=True):
    return subprocess.run(args, input=data, capture_output=True, timeout=20, check=check)


def run_phase(outer, state, phase):
    if (os.environ.get("GITHUB_ACTIONS") != "true" or os.environ.get("RUNNER_ENVIRONMENT") != "github-hosted"
            or os.environ.get("GITHUB_HEAD_REF") != "feature/ltm2-haos-congregation-beta"
            or not re.fullmatch(r"ltm-supervisor-" + re.escape(os.environ["GITHUB_RUN_ID"]) + r"-[0-9]+", outer)):
        raise ValueError("This test requires the isolated Supervisor runner.")
    base = ["docker", "exec", "-i", outer, "docker"]
    aliases = {}
    for role, slug in SLUGS.items():
        names = [name for name in (f"app_local_{slug}", f"addon_local_{slug}")
                 if run([*base, "container", "inspect", name], check=False).returncode == 0]
        if len(names) != 1:
            raise ValueError("Expected exactly one installed app identity.")
        aliases[role] = names[0]

    def command(role, uid, *args):
        return [*base, "exec", "-i", "--user", f"{uid}:{uid}", aliases[role], *args]

    def call(role, *args, data=None, uid=None):
        completed = run(command(role, UIDS[role] if uid is None else uid, *args), data=data)
        return completed.stdout

    def setup(role, action, *args):
        print(f"Configuring synthetic {role}: {action}", flush=True)
        return call(role, "python3", "-m", "portal.haos_setup", action, *args)

    def private_file(role, dest, material_bytes):
        call(role, "sh", "-ceu", 'umask 077; set -C; cat > "$1"', "sh", dest, data=material_bytes)

    def registrations():
        desktop = call(DESK, "python3", "-c", """
from distrikt.app.haos_peer_registry import HAOSDesktopPeerRegistry
r=HAOSDesktopPeerRegistry()
print(r.transport_credential())
""").strip()
        portal = call(PORT, "python3", "-c", """
from portal.haos_peer_registry import HAOSPortalPeerRegistry
r=HAOSPortalPeerRegistry.from_owned_admin_key()
with r._transaction() as db:
    live=r._active(db,r._now())
    assert len(live)==1
    print(live[0][0])
""").strip()
        if desktop != portal or not re.fullmatch(rb"[0-9a-f-]{36}", desktop):
            raise ValueError("The apps do not hold the same paired credential.")
        return desktop

    def invitation_readiness():
        """Read only the private, empty invitation slots in the installed apps."""
        desktop = call(DESK, "python3", "-c", """
import json
from haos_publisher_approvals import DesktopPublisherApprovals
from haos_peer_registry import DEPLOYMENT_ROOT
p=DesktopPublisherApprovals(DEPLOYMENT_ROOT).pointer()
assert p.revision == 1
print(json.dumps(p.request_value(), sort_keys=True))
""").strip()
        portal = call(PORT, "python3", "-c", """
import json
from hashlib import sha256
from portal.haos_account_store import HAOSAccountStore
from portal.haos_account_version import portal_account_pointer
from portal.haos_login_keys import load_keys
from portal.haos_peer_registry import HAOSPortalPeerRegistry
s=HAOSAccountStore(HAOSPortalPeerRegistry.from_owned_admin_key())
with s.open() as db:
    for name in ('accounts', 'b12_credentials', 'c13_invitations'):
        assert db.execute('SELECT COUNT(*) FROM ' + name).fetchone() == (0,)
pointer=portal_account_pointer(s)
assert pointer.revision == 1
keys=json.dumps(load_keys(s).public(), sort_keys=True).encode()
print(json.dumps([pointer.request_value(),sha256(keys).hexdigest()], sort_keys=True))
""").strip()
        return desktop + b"\n" + portal

    def check_transport():
        # This test uses the local Store DNS names. Production keeps its
        # fixed Store aliases. The installed transport still resolves and
        # validates both internal addresses and checks the actual app certs.
        aliases_code = """
from portal import haos_peer_transport as transport
transport.DESKTOP_APP = 'local_distrikt_beta'
transport.PORTAL_APP = 'local_ltm_portal_fixture_preview'
"""
        listen = aliases_code + """
import select
import sys
with transport.portal_transport_service():
    print('{"ready":true}', flush=True)
    if select.select([sys.stdin], [], [], 20)[0]:
        sys.stdin.buffer.read(1)
"""
        portal_cmd = command(PORT, UIDS[PORT], "python3", "-c", listen)
        with subprocess.Popen(portal_cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                              stderr=subprocess.DEVNULL) as child:
            try:
                if line_input(child.stdout, time.time()+10) != {"ready": True}:
                    raise ValueError("The installed Portal listener was not ready.")
                result = call(DESK, "python3", "-c", aliases_code +
                    "\nprint(transport.probe_portal_transport())")
                if result.strip() != b"verified":
                    raise ValueError("The installed paired apps did not confirm the private connection.")
            finally:
                child.stdin.close()
                try:
                    child.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    child.kill()
                    child.wait()
        print("Installed Desktop and Portal confirmed the private paired connection after restart.", flush=True)

    if phase == "enroll":
        with tempfile.TemporaryDirectory(dir=state) as directory:
            tmp = Path(directory)
            pins = material(tmp)
            export = prepare(tmp / "roles", "https://version.example.test")
            operator_key = Ed25519PrivateKey.generate()
            pub = operator_key.public_key().public_bytes(serialization.Encoding.PEM,
                                                          serialization.PublicFormat.SubjectPublicKeyInfo)
            prv = operator_key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                              serialization.NoEncryption())
            for role, dest in ROOTS.items():
                uid = str(UIDS[role])
                call(role, "sh", "-ceu", 'mkdir -m 700 "$1"; chown "$2:$2" "$1"',
                     "sh", dest, uid, uid=0)
                for file in (export / role).iterdir():
                    private_file(role, f"{dest}/{file.name}", file.read_bytes())
            setup(DESK, "initialize-desktop")
            portal_dir = ROOTS[PORT] + "/portal-peer"
            call(PORT, "mkdir", "-m", "700", portal_dir)
            for role in (PORT, DESK):
                folder = ROOTS[role] + f"/{role}-peer"
                for src, dst in ((role + ".key", "app.key"), (role + ".pem", "app.pem"), ("ca.pem", "ca.pem")):
                    private_file(role, f"{folder}/{dst}", (tmp / src).read_bytes())
            private_file(PORT, portal_dir + "/admin.pub", pub)
            admin = ROOTS[PORT] + "/operator.pem"
            copied_certificate = ROOTS[PORT] + "/desktop.pem"
            private_file(PORT, admin, prv)
            private_file(PORT, copied_certificate, (tmp / "desktop.pem").read_bytes())
            try:
                setup(PORT, "initialize-peer", "--admin-key", admin)
                operator.pair_operator(desktop_pin=pins[DESK], portal_pin=pins[PORT],
                    admin_key=admin, desktop_certificate=copied_certificate,
                    command=lambda container, action, opts: command(
                        role := PORT if container == operator.PORTAL else DESK, UIDS[role],
                        "python3", "-m", "portal.haos_setup", action, *opts))
            finally:
                call(PORT, "rm", "-f", admin, copied_certificate)
            with (state / "supervisor-pair-confirmation").open("xb") as file:
                file.write(registrations())
        setup(DESK, "initialize-desktop-approvals")
        setup(PORT, "prepare-first-login")
        original = invitation_readiness()
        setup(PORT, "prepare-first-login")
        if invitation_readiness() != original:
            raise ValueError("Repeated Portal preparation changed a journal or key.")
        with (state / "supervisor-invitation-start").open("xb") as file:
            file.write(original)
        print("Both installed apps prepared their empty invitation stores without exposing a login route.",
              flush=True)
        print("One operator command paired the two installed fictional apps.", flush=True)
    elif phase == "verify-restart":
        if registrations() != (state / "supervisor-pair-confirmation").read_bytes():
            raise ValueError("The existing pairing did not survive restart.")
        print("Both installed app registries retained the exact same pairing after restart.", flush=True)
        if invitation_readiness() != (state / "supervisor-invitation-start").read_bytes():
            raise ValueError("An invitation journal or Portal service key changed after restart.")
        print("Both installed invitation stores and Portal service keys persisted after restart.", flush=True)
        check_transport()
        from haos_installed_invitation import run_invitation
        def restart():
            import json
            for role in (PORT, DESK):
                subprocess.run(["docker", "exec", outer, "ha", "apps", "restart", "local_" + SLUGS[role]],
                               check=True, timeout=160, capture_output=True)
            until = time.monotonic() + 45
            for role, endpoint in ((PORT, "8099/health"), (DESK, "8788/api/ping")):
                while run(command(role, UIDS[role], "python3", "-c",
                        "import urllib.request; urllib.request.urlopen('http://127.0.0.1:" + endpoint +
                        "', timeout=2).close()"), check=False).returncode:
                    if time.monotonic() > until:
                        raise ValueError("Installed app did not return after login restart.")
                    time.sleep(2)
            if registrations() != (state / "supervisor-pair-confirmation").read_bytes():
                raise ValueError("Pairing changed after invitation.")
            check_transport()
            return json.loads(call(DESK, "python3", "-c", """
import json
from haos_publisher_approvals import DesktopPublisherApprovals
from haos_peer_registry import DEPLOYMENT_ROOT
print(json.dumps(DesktopPublisherApprovals(DEPLOYMENT_ROOT).pointer().request_value()))
"""))

        run_invitation(command, UIDS, ROOTS, private_file, invitation_readiness(), restart)
    else:
        raise ValueError("Unknown pairing test phase.")


if __name__ == "__main__":
    try:
        run_phase(sys.argv[1], Path(sys.argv[2]), sys.argv[3])
    except subprocess.SubprocessError as error:
        # Arguments and subprocess output may contain transient credentials.
        raise SystemExit(f"Installed app pairing check failed: {type(error).__name__}.") from None
