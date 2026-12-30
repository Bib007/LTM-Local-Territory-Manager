"""Private hosted Supervisor proof of the existing operator pairing, using fake data."""
import os
from pathlib import Path
import re
import subprocess
import sys
import time

from portal.haos_pair_cli import line_input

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
        import json
        # First boot creates each app's own private identity via the real
        # Supervisor option. Supply only the other public pin back to each app.
        pins = {}
        for role, root in ROOTS.items():
            pins[role] = call(role, "python3", "-c", """
from cryptography import x509
from cryptography.hazmat.primitives import hashes
from pathlib import Path
import sys
cert = x509.load_pem_x509_certificate(Path(sys.argv[1]).read_bytes())
print(cert.fingerprint(hashes.SHA256()).hex())
""", root + "/pairing-identity/app.pem").decode().strip()
            assert re.fullmatch("[0-9a-f]{64}", pins[role])
        assert pins[DESK] != pins[PORT]

        def worker(role, other):
            # Only local Store aliases differ. No trust root, private key,
            # signed challenge or pairing receipt passes through this driver.
            options = {"congregation_peer_transport":True, "peer_fingerprint":pins[other],
                       "version_origin":"https://version.example.test"}
            return command(role, UIDS[role], "python3", "-u", "-c", """
import json, sys, traceback
from portal import haos_peer_transport as transport
from portal.haos_pair_setup import pair_from_options
transport.DESKTOP_APP = 'local_distrikt_beta'
transport.PORTAL_APP = 'local_ltm_portal_fixture_preview'
role, body = sys.argv[1:]
def ready():
    print(json.dumps({"ready":True}), flush=True)
try:
    opts = json.loads(body)
    assert pair_from_options(role, opts, listening=ready) == "paired"
    assert pair_from_options(role, opts) == "existing"
    print(json.dumps({"stored": True}), flush=True)
except Exception as error:
    print(json.dumps({"failed":type(error).__name__, "frames":[
        [f.name,f.lineno] for f in traceback.extract_tb(error.__traceback__)[-5:]]}), flush=True)
    sys.exit(1)
""", role, json.dumps(options))

        def expect(child, field):
            result = line_input(child.stdout, time.time()+20)
            if result != {field:True}:
                raise ValueError(f"Installed options worker: {result.get('failed')} {result.get('frames')}")

        with subprocess.Popen(worker(PORT, DESK), stdout=subprocess.PIPE, bufsize=0,
                              stderr=subprocess.DEVNULL) as listener:
            try:
                # The first line is the app's public fingerprint.
                assert pins[PORT].encode() in listener.stdout.readline(256)
                expect(listener, "ready")
                with subprocess.Popen(worker(DESK, PORT), stdout=subprocess.PIPE, bufsize=0,
                                      stderr=subprocess.DEVNULL) as sender:
                    assert pins[DESK].encode() in sender.stdout.readline(256)
                    expect(sender, "stored")
                    assert sender.wait(timeout=10) == 0
                expect(listener, "stored")
                assert listener.wait(timeout=10) == 0
            finally:
                if listener.poll() is None:
                    listener.kill()
        with (state / "supervisor-pair-confirmation").open("xb") as file:
            file.write(registrations())
        original = invitation_readiness()
        setup(PORT, "prepare-first-login")
        if invitation_readiness() != original:
            raise ValueError("Repeated Portal preparation changed a journal or key.")
        with (state / "supervisor-invitation-start").open("xb") as file:
            file.write(original)
        print("Both installed apps prepared their empty invitation stores without exposing a login route.",
              flush=True)
        print("The two installed apps paired using only approved public pins and the version origin.", flush=True)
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
