"""Private bridge for the exact normal paired apps in disposable Supervisor."""
import base64
import json
import re
import os
import subprocess

from haos_supervisor_owned_startup import (
    DESK, PORT, SLUGS, ROOTS, PINS, REGISTRY, SETUP_READY, VERSION_READY,
    DESKTOP_LOOPBACK, InstalledOwnedPair,
)
from haos_supervisor_portal_passkey import HOST, REQUEST
from scripts.assemble_haos_beta1_manifest import PACKAGES

_START = "/config/ltm-deployment/paired-origin"
_VERSIONS = {DESK: PACKAGES["desktop"][3], PORT: PACKAGES["portal"][3]}
_BETA4_VERSIONS = {DESK: "2.0.0-beta.4", PORT: "0.1.9"}
_BETA4_REVISION = "5c3568664b0e42702cfe2740499088c17b1b95d7"

from haos_normal_browser_journey import _GET

_DESKTOP_ACCOUNT_READINESS = """
from pathlib import Path
import sqlite3
from portal.haos_pair_cli import desktop_module
from portal.beta_data_version import BetaDataVersion
root=Path("/data/ltm-deployment")
journal=desktop_module("haos_publisher_approvals").DesktopPublisherApprovals(root)
try:
    pointer=journal.pointer()
    marker=BetaDataVersion.from_haos_file(root,role="desktop")
    print("ready" if pointer.request_value()["revision"]>=1 and marker is not None else "unconfigured")
except FileNotFoundError:
    print("missing")
except PermissionError:
    print("denied")
except sqlite3.Error:
    print("sqlite")
except (ValueError,OSError):
    print("invalid-or-locked")
"""

_PORTAL_PEER_HEALTH = """
import json
from urllib.request import build_opener, ProxyHandler
with build_opener(ProxyHandler({})).open("http://127.0.0.1:8099/health",timeout=2) as reply:
    value=json.load(reply)
    assert (reply.status==200 and value.get("synthetic_only") is True
            and value.get("peer_listener_started") is True), "owned-peer-not-ready"
"""


_DESKTOP_HTTP_READY = """
import json, sys
from urllib.request import build_opener, ProxyHandler
with build_opener(ProxyHandler({})).open("http://127.0.0.1:8788/api/ping", timeout=2) as reply:
    assert reply.status == 200 and json.load(reply)["version"] == sys.argv[1]
"""
_ORIGIN = """
import errno, os, re, socket, stat
from pathlib import Path
from scripts.ltm2_public_beta_login import SOCKET_NAME

base = Path('/config/ltm-deployment/paired-origin')
uid = os.getuid()
def owned(path, kind, label):
    item = path.lstat()
    assert kind(item.st_mode) and item.st_uid == uid and item.st_mode & 0o077 == 0, label

owned(base, stat.S_ISDIR, "origin-parent-mode")
live = []
for child in base.glob('paired-run-*'):
    if not re.fullmatch(r'paired-run-[a-zA-Z0-9_]{8}', child.name):
        continue
    owned(child, stat.S_ISDIR, "origin-directory-mode")
    endpoint = child / SOCKET_NAME
    try:
        info = endpoint.lstat()
    except FileNotFoundError:
        continue
    assert stat.S_ISSOCK(info.st_mode) and info.st_uid == uid, "origin-socket-identity"
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as peer:
        peer.settimeout(.75)
        try:
            peer.connect(str(endpoint))
        except OSError as error:
            # An interrupted teardown can leave its old socket inode in
            # the volume. It is not a running Portal and is not removed.
            if error.errno in (errno.ENOENT, errno.ECONNREFUSED):
                continue
            raise
    live.append(child)
assert len(live) == 1, "origin-live-count"
path = live[0]
# The real normal origin creates an immutable TLS identity in its own
# runtime directory. Never read or copy keys, credentials or profile data.
owned(path/'origin-ca.pem', stat.S_ISREG, "origin-ca-mode")
sock = (path/SOCKET_NAME).lstat()
assert stat.S_ISSOCK(sock.st_mode) and sock.st_uid == uid
assert not os.path.lexists(path/'portal-device-login.json'), "origin-fixture-marker"
print(path)
"""
_NO_FIXTURE = """
import os, sys
from pathlib import Path
root = Path(sys.argv[1])
assert all(not os.path.lexists(root/name) for name in (
    'ci-owned-login', 'ci-owned-cards', 'ci-local-peer', 'ci-restart.json',
    'fresh-fictional-profile', 'paired-existing-fictional-profile',
    'supervisor-loopback-only',
))
"""


class NormalInstalledTransport(InstalledOwnedPair):
    """Reuse the nested-host fence; never use its fixture runtime discovery."""

    def _is_beta7_synthetic_upgrade(self):
        if self.active_upgrade is None or self.expected_revision != _BETA4_REVISION:
            return False
        return subprocess.run(
            ["bash", "-c", "source tests/integration/haos_beta7_sandbox_context.sh && beta7_synthetic_upgrade_context"],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=5, check=False,
        ).returncode == 0

    def _is_beta7_synthetic_first_pair(self):
        if (not self.first_pairing or self.active_upgrade is not None
                or self.expected_revision != os.environ.get("GITHUB_SHA")):
            return False
        return subprocess.run(
            ["bash", "-c", "source tests/integration/haos_beta7_sandbox_context.sh && beta7_synthetic_first_pair_context"],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=5, check=False,
        ).returncode == 0

    def __init__(self, outer, *, expected_revision, operator_backup_sha256, active_upgrade=None, first_pairing=False):
        if not re.fullmatch(r"[a-f0-9]{40}", expected_revision):
            raise ValueError("An exact candidate revision is required")
        if not re.fullmatch(r"[a-f0-9]{64}", operator_backup_sha256):
            raise ValueError("The exact disposable operator backup checksum is required")
        self.operator_backup_sha256 = operator_backup_sha256
        self.expected_revision = expected_revision
        if active_upgrade is not None and (expected_revision != _BETA4_REVISION or not callable(active_upgrade)):
            raise ValueError("An active upgrade must start from the exact published Beta 4")
        self.active_upgrade = active_upgrade
        self.first_pairing = first_pairing
        self.versions = _BETA4_VERSIONS if active_upgrade is not None else _VERSIONS
        self.checkpoint = 'verify-installed-apps'
        super().__init__(outer)

    def run(self, *args, **kwargs):
        try:
            return super().run(*args, **kwargs)
        except subprocess.CalledProcessError as error:
            # Never log commands, option bodies, stdout, or raw stderr.
            stderr = error.stderr or b""
            prefix = re.findall(
                rb"(?m)^LTM-NORMAL-STAGE (card-saved|boundary-saved|preview-start|"
                rb"preview-verified|invite-acknowledged|access-enabled)$",stderr,
            )
            if prefix:
                print("Normal installed Desktop reached: "+prefix[-1].decode("ascii")+".",flush=True)
            names = re.findall(
                rb"(?m)^(ModuleNotFoundError|ImportError|FileNotFoundError|PermissionError|"
                rb"AssertionError|ValueError|TypeError|OSError|RuntimeError|KeyError|IndexError|"
                rb"NameError|AttributeError|JSONDecodeError|BrokenPipeError|ConnectionResetError|"
                rb"SSLError|SSLCertVerificationError)(?::|$)", stderr,
            )
            if names:
                kind = names[-1].decode("ascii")
            elif b"Ops\xc3\xa6tningen stoppede." in stderr:
                kind = "SetupRefused"
            elif (step := re.search(rb"(?m)^LTM-NORMAL-MUTATION (enable-portal|save-portal-origin|"
                                    rb"create-publisher|create-staff|create-card|save-card-boundary) "
                                    rb"(http-[1-5][0-9]{2}|request-failed)$",stderr)):
                kind = "/".join(value.decode("ascii") for value in step.groups())
            elif (step := re.search(
                    rb"(?m)^(?:LTM-DESKTOP-CI (invitation-preview|invitation-receipt|publisher-access) unexpected-result|"
                    rb"LTM-NORMAL-INVITATION (saved_locally|not_sent|receipt_unknown|unexpected))$",stderr)):
                kind = next(value.decode("ascii") for value in step.groups() if value is not None)
            elif (status := re.search(
                    rb"(?m)^LTM-DESKTOP-CI (/api/portal/(?:directory-publish|directory-proposal|fictional-ib-review|card-preview|card-issue)|normal-directory-delivery|card-receipt) "
                    rb"(http-[1-5][0-9]{2}|request-failed|unexpected-result)\r?$", stderr)):
                kind = "/".join(value.decode("ascii") for value in status.groups())
            elif (issue := re.search(rb"(?m)^LTM-NORMAL-CARD-ISSUE (not_sent|receipt_unknown|unexpected)$",stderr)):
                kind = issue[1].decode("ascii")
            elif b"Invitation handoff unavailable" in stderr:
                kind = "InvitationHandoffUnavailable"
            elif b"Lageret findes allerede." in stderr:
                kind = "ExistingStore"
            else:
                kind = "NonzeroCommand"
            print(f"Normal installed command failed: {self.checkpoint}, {kind}.", flush=True)
            raise

    def await_result(self, role, program, *args, seconds=50):
        # Report only fixed phase names and whitelisted Python error classes.
        # Do not emit command stdout or raw stderr: either can contain CI credentials.
        from time import monotonic, sleep

        until = monotonic() + seconds
        last_kind = "NoProbeResult"
        while monotonic() < until:
            reply = self.command(role, "python3", "-c", program, *args, check=False)
            if not reply.returncode:
                return reply.stdout.decode().strip()
            kinds = re.findall(
                rb"(?m)^(ModuleNotFoundError|ImportError|FileNotFoundError|PermissionError|"
                rb"AssertionError|ValueError|OSError|RuntimeError)(?::|$)", reply.stderr,
            )
            stages = re.findall(rb"(?m)^AssertionError: (origin-live-count|origin-socket-identity|origin-parent-mode|origin-directory-mode|origin-ca-mode|origin-fixture-marker)$",reply.stderr)
            last_kind = (stages[-1].decode("ascii") if stages else
                         kinds[-1].decode("ascii") if kinds else "NonzeroProbe")
            sleep(.5)
        print(f"Normal installed check checkpoint: {self.checkpoint}, {role}, {last_kind}.", flush=True)
        raise TimeoutError("The installed normal application did not reach its expected checkpoint")

    def verify_installed(self):
        for role, version in self.versions.items():
            slug = "local_" + SLUGS[role]
            self.checkpoint = "verify-installed-" + role + "-metadata"
            info = json.loads(self.run("ha", "apps", "info", slug, "--raw-json").stdout)
            data = info.get("data") or {}
            if (info.get("result") != "ok" or data.get("slug") != slug
                    or data.get("version") != version or data.get("state") != "started"):
                print("Installed metadata checks (result, slug, version, started):",info.get("result")=="ok",
                      data.get("slug")==slug,data.get("version")==version,data.get("state")=="started",flush=True)
                raise ValueError("Wrong installed app identity, version or state")
            self.checkpoint = "verify-installed-" + role + "-container"
            container = self.app(role)
            self.checkpoint = "verify-installed-" + role + "-image"
            actual = json.loads(self.run("docker", "inspect", container,
                                         "--format", "{{json .Config.Labels}}").stdout)
            if actual.get("org.opencontainers.image.revision") != self.expected_revision:
                # A Docker container can also receive Supervisor labels. Read
                # only the immutable image ID for diagnostics, never the full
                # inspect output, and keep the original container-label gate.
                image = self.run("docker","inspect",container,"--format","{{.Image}}").stdout.decode().strip()
                if re.fullmatch(r"sha256:[a-f0-9]{64}",image):
                    labels = json.loads(self.run("docker","image","inspect",image,
                                  "--format","{{json .Config.Labels}}").stdout) or {}
                    print("Installed immutable image revision matches candidate:",
                          labels.get("org.opencontainers.image.revision")==self.expected_revision,flush=True)
                raise ValueError("Wrong installed image revision")
            self.checkpoint = "verify-installed-" + role + "-ports"
            bindings = json.loads(self.run("docker", "inspect", container,
                                           "--format", "{{json .HostConfig.PortBindings}}").stdout)
            if any(bindings.values() if bindings else ()):
                raise ValueError("Unexpected host port")
            self.checkpoint = "verify-installed-" + role + "-fixture-boundary"
            self.command(role, "python3", "-c", _NO_FIXTURE,
                         "/opt/ltm" if role == PORT else "/opt/distrikt")

    def runtime(self):
        path = self.await_result(PORT, _ORIGIN)
        if not re.fullmatch(re.escape(_START) + r"/paired-run-[a-zA-Z0-9_]{8}", path):
            raise ValueError("The normal private Portal origin was not found")
        return path

    def _checked_origin(self):
        self.verify_installed()
        runtime = self.runtime()
        status, _, span = self.private_request(runtime, "GET", "/", {}, b"")
        if (status != 200 or b"data-reviewed-card-actions" not in span
                or b"data-owned-card-actions" in span
                or b"/haos-login.mjs" not in span):
            raise ValueError("The installed origin did not expose the normal guarded card UI")
        return runtime

    def _save_setup_input(self, role, name, data):
        if name not in ("marker-ca.pem", "operator-card-input.key", "directory-statistics-review.json"):
            raise ValueError("Unexpected disposable setup input")
        program = """
import os, sys
from pathlib import Path
from portal.storage import _private, _safe_ancestors
root=Path(sys.argv[1])
_private(root,directory=True)
_safe_ancestors(root)
name=sys.argv[2]
assert name in ("marker-ca.pem","operator-card-input.key","directory-statistics-review.json")
with os.fdopen(os.open(root/name,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600),"wb") as target:
    raw=sys.stdin.buffer.read(4097)
    assert (name=="marker-ca.pem" and len(raw)<=4096 and raw.startswith(b"-----BEGIN CERTIFICATE-----")
            or name=="operator-card-input.key" and len(raw)==32
            or name=="directory-statistics-review.json" and 0<len(raw)<=1024)
    target.write(raw)
    target.flush()
    os.fsync(target.fileno())
"""
        self.command(role,"python3","-c",program,ROOTS[role],name,data=data)

    def account_marker_observations(self):
        # The Portal account worker owns its SQLite slot for its lifetime.
        # Observe availability through its supported health route, never open
        # that live journal from another process or replace any version proof.
        fixed = {
            "Private Desktop Beta needs its approved fictional profile and backup.":"desktop-approved-profile-refused",
            "Desktop har gemt parringen. Forbindelsen kontrolleres nu.":"desktop-pair-registered",
            "Første dataversion er gemt. Fjern version_setup_key fra HAOS-indstillingerne.":"initial-marker-committed",
            "Parringen er gemt, men Portalens login eller invitationsmodtager kunne ikke starte. Ingen invitationer er åbnet.":"portal-owned-runtime-unavailable",
            "Parring ikke bekræftet. Kontrollér begge fingeraftryk, versionsadressen og appenes status. En eksisterende parring skal bevares.":"portal-pair-refused",
            "Parring ikke bekræftet. Kontrollér fingeraftryk, versionsadresse og Portalens status. Bevar eksisterende opsætning.":"desktop-pair-refused",
        }
        for role in (DESK,PORT):
            inspected = self.run("docker","inspect",self.app(role),"--format","{{.State.Status}}:{{.State.ExitCode}}",check=False)
            status = inspected.stdout.strip()
            if re.fullmatch(rb"(?:created|running|exited|restarting|dead|paused):[0-9]{1,3}",status):
                print(f"Account witness: {role} app process {status.decode('ascii')}.",flush=True)
            result = self.command(role,"python3","-c",
                                  _DESKTOP_ACCOUNT_READINESS if role==DESK else _PORTAL_PEER_HEALTH,check=False)
            if role==DESK:
                word = result.stdout.strip()
                kind=word.decode("ascii") if word in (b"ready",b"unconfigured",b"missing",
                            b"denied",b"sqlite",b"invalid-or-locked") else "unavailable"
            else:
                kind="ready" if result.returncode==0 else "unavailable"
            print(f"Account witness: {role} guarded local runtime {kind}.",flush=True)
            logs=self.run("docker","logs","--tail","45",self.app(role),check=False)
            known={fixed[line] for line in (logs.stdout+b"\n"+logs.stderr).decode("utf-8","replace").splitlines()
                   if line in fixed}
            for outcome in sorted(known):
                print(f"Account witness: {role} startup {outcome}.",flush=True)

    def configure_pair(self, account_tokens, card_tokens, directory_tokens, ca, *,
                       catalog=False, legacy_mail=False, first_pairing=False):
        """Pair only the two installed normal apps with distinct disposable credentials."""
        roles = {DESK, PORT, "provisioner"}
        if (set(account_tokens) != roles or set(card_tokens) != roles
                or len(set(account_tokens.values()) | set(card_tokens.values())) != 6
                or not all(re.fullmatch(r"[A-Za-z0-9_-]{43}",v)
                           for v in [*account_tokens.values(),*card_tokens.values()])):
            raise ValueError("The two isolated witness channels must use different role tokens")
        self.verify_installed()
        for role in (DESK, PORT):
            self._save_setup_input(role,"marker-ca.pem",ca)
        self.checkpoint = 'read-local-pairing-identity'
        pins = {role:self.await_result(role,PINS,ROOTS[role]) for role in (DESK,PORT)}
        if len(set(pins.values())) != 2 or not all(re.fullmatch(r"[a-f0-9]{64}",v) for v in pins.values()):
            raise ValueError("Normal installed peers must have different public fingerprints")

        shared = dict(congregation_peer_transport=True,version_origin="https://ltm-beta-version.test")
        portal = dict(shared, peer_fingerprint=pins[DESK], version_token=account_tokens[PORT],
                      card_version_token=card_tokens[PORT], directory_version_token=directory_tokens[PORT],
                      paired_local_origin=True,
                      private_device_login=False, public_beta_login=False)
        desktop = dict(shared, peer_fingerprint=pins[PORT], version_token=account_tokens[DESK],
                       card_version_token=card_tokens[DESK], directory_version_token=directory_tokens[DESK],
                       access_host="homeassistant.local",
                       password="ci-fictional-beta10-only", private_pc_browser=False, drift_status=False,
                       operator_fictional_beta10_import=True,
                       operator_beta10_record_sha256=self.operator_backup_sha256)
        if legacy_mail:
            from f32_supervisor_mail import LEGACY_OPTIONS
            desktop.update(LEGACY_OPTIONS)
            self._legacy_mail_desktop_options = desktop.copy()
        if catalog:
            desktop["fictional_catalog_followup"] = True
            portal["fictional_catalog_followup"] = True
        local_witness_setup = first_pairing and os.environ.get("LTM_CI_F31_DESKTOP_WITNESS") == "1"
        portal_import = local_witness_setup and os.environ.get("LTM_CI_F31_PORTAL_WITNESS") == "1"
        if portal_import:
            portal = {"congregation_peer_transport":True,"peer_fingerprint":pins[DESK],
                      "accept_desktop_witness_setup":True,"private_device_login":False,"public_beta_login":False}
        desktop_startup = None
        if first_pairing:
            del desktop["peer_fingerprint"]
            from secrets import token_urlsafe
            administrator = "Test!" + token_urlsafe(24) + "7"
            self.checkpoint = "f31-desktop-without-peer-pin"
            desktop_startup = dict(desktop, version_setup_key=account_tokens["provisioner"])
            witness = {}
            if local_witness_setup:
                fields = {"version_token", "version_setup_key", "card_version_token", "directory_version_token"}
                witness = {"witness": {key: desktop_startup[key] for key in fields}}
                if portal_import:
                    witness["witness"]["portal_review"] = {
                        "portal_pin":pins[PORT],
                        "tokens":{"version_token":account_tokens[PORT],
                                  "card_version_token":card_tokens[PORT],
                                  "directory_version_token":directory_tokens[PORT]},
                    }
                desktop_startup = {key:value for key,value in desktop_startup.items()
                                   if key not in fields | {"version_origin"}}
                desktop = dict(desktop_startup)
            self.options(DESK, desktop_startup)
            self.restart(DESK)
            self.await_result(DESK, _DESKTOP_HTTP_READY, self.versions[DESK], seconds=45)
            baseline = self.f31_stage("prepare", administrator, desktop_pin=pins[DESK],
                                      portal_pin=pins[PORT], **witness)
            print("F31 installed Desktop saved the reviewed public Portal identity without pairing.", flush=True)
            if local_witness_setup:
                print("Desktop privately staged and cleared fictional witness inputs without showing their values.", flush=True)
        self.options(PORT,portal)
        if os.environ.get("LTM_CI_ORIGIN_ADOPTION")=="1":
            # Pair setup stores these role-specific inputs under the installed
            # applications' own identities. The migration must not need a
            # second copy in Supervisor configuration after successful pairing.
            self._retired_pairing_options = frozenset({
                "peer_fingerprint", "version_origin", "version_token",
                "card_version_token", "directory_version_token",
            })
            self._fictional_adoption_options = {
                role:{key:value for key,value in options.items()
                      if key not in self._retired_pairing_options | {"paired_local_origin"}}
                for role, options in ((PORT,portal), (DESK,desktop))
            }
        self.restart(PORT)
        self.checkpoint = 'portal-pairing-listener'
        self.await_result(PORT,SETUP_READY,seconds=25)
        if not local_witness_setup:
            self.options(DESK,desktop_startup or dict(desktop,version_setup_key=account_tokens["provisioner"]))
        self.restart(DESK)
        self.checkpoint = 'normal-account-pair'
        initial = self.paired_credential()
        try:
            # Registry entries are written during the ceremony, before both
            # application workers have announced readiness.
            self.checkpoint = 'desktop-http-after-pairing'
            self.await_result(DESK,_DESKTOP_HTTP_READY,self.versions[DESK],seconds=30)
            self.checkpoint = 'portal-owned-peer-after-pairing'
            self.await_result(PORT,_PORTAL_PEER_HEALTH,seconds=25)
            self.checkpoint = 'independent-account-marker'
            self.await_result(DESK,VERSION_READY,seconds=30)
        except TimeoutError:
            self.account_marker_observations()
            raise
        self.checkpoint = 'remove-one-time-desktop-setup-key'
        self.options(DESK,desktop)
        if first_pairing:
            self.checkpoint = "f31-check-first-pair"
            self.f31_stage("paired", administrator, baseline=baseline)
            if local_witness_setup:
                self.checkpoint = "f31-check-private-witness-stage-retired"
                code = ("import os,sys; from pathlib import Path; "
                        "sys.exit(int(os.path.lexists(Path(sys.argv[1])/'first-pairing-witness.json')))")
                self.command(DESK, "python3", "-c", code, ROOTS[DESK])
                self.checkpoint = "f31-supervisor-witness-keys-absent"
                self.run("docker","exec","--user","0:0",self.app(DESK),"python3","-c",
                         "import json,sys; from pathlib import Path;"
                         "options=json.loads(Path('/data/options.json').read_bytes());"
                         "assert not set(sys.argv[1:])&options.keys()",
                         "version_origin","version_token","version_setup_key","card_version_token",
                         "directory_version_token","peer_fingerprint")
                print("Desktop paired without Supervisor witness credentials and retired its temporary inputs.", flush=True)
            if portal_import:
                self.checkpoint = "f31-portal-retire-bootstrap-inputs"
                self.options(PORT,dict(congregation_peer_transport=True,private_device_login=False,public_beta_login=False))
            self.restart(PORT)
            self.await_result(PORT, _PORTAL_PEER_HEALTH, seconds=40)
            if portal_import:
                self.checkpoint = "f31-portal-bootstrap-options-absent"
                self.run("docker","exec","--user","0:0",self.app(PORT),"python3","-c",
                         "import json,sys; from pathlib import Path;"
                         "options=json.loads(Path('/data/options.json').read_bytes());"
                         "assert not set(sys.argv[1:])&options.keys() and options.get('public_beta_login') is not True",
                         "accept_desktop_witness_setup","version_origin","version_token",
                         "card_version_token","directory_version_token","peer_fingerprint","paired_local_origin")
                self.checkpoint = "f31-portal-witness-mode-stayed-off"
                # The deployment and registry deliberately have different identities.
                # Compare each durable record against its own authority after restart.
                self.await_result(PORT,
                         "import sys; from pathlib import Path;"
                         "from portal.haos_pair_setup import _portal_received_witness;"
                         "from portal.haos_peer_registry import HAOSPortalPeerRegistry;"
                         "from portal.haos_origin_policy import PortalOriginPolicy;"
                         "assert _portal_received_witness({'congregation_peer_transport':True});"
                         "installation,epoch=HAOSPortalPeerRegistry.from_owned_admin_key().installation_identity();"
                         "policy=PortalOriginPolicy(Path(sys.argv[1])/'origin-policy',installation=installation,"
                         "epoch=epoch,eligible=frozenset({'off','local'}),initial='off');"
                         "assert (policy.path/'origin-policy.json').is_file() and policy._read()['mode']=='off'",
                         ROOTS[PORT],seconds=12)
                print("Installed Portal retained its own imported witness and stayed off after restart without bootstrap options.",flush=True)
            self.restart(DESK)
            self.await_result(DESK, _DESKTOP_HTTP_READY, self.versions[DESK], seconds=45)
            self.checkpoint = "f31-check-same-pair-after-restart"
            if self.paired_credential() != initial:
                raise ValueError("Maintenance changed the installed first pairing")
            self.f31_stage("paired", administrator, baseline=baseline)
            self.checkpoint = "f31-disconnect-disposable-portal"
            self.run("ha", "apps", "stop", "local_" + SLUGS[PORT], timeout=150)
            info = json.loads(self.run("ha", "apps", "info", "local_" + SLUGS[PORT],
                                       "--raw-json").stdout)
            if info.get("data", {}).get("state") != "stopped":
                raise ValueError("F31 did not stop the disposable Portal")
            self.f31_stage("offline", administrator, baseline=baseline)
            self.checkpoint = "f31-restart-while-paused-and-portal-stopped"
            self.restart(DESK)
            self.await_result(DESK, _DESKTOP_HTTP_READY, self.versions[DESK], seconds=45)
            self.f31_stage("paused", administrator, baseline=baseline)
            logs = self.run("docker", "logs", "--tail", "60", self.app(DESK))
            if b"LTM-PORTAL-STARTUP paused" not in (logs.stdout + logs.stderr).splitlines():
                raise ValueError("Desktop did not confirm skipping the startup probe")
            if self.await_result(DESK, REGISTRY[DESK], seconds=15) != initial:
                raise ValueError("Pausing changed the installed Desktop credential")
            print("F31 installed first pairing, restart, offline and restart while paused preserved ordinary paper.", flush=True)
            return
        self.checkpoint = 'normal-card-pair-or-origin'
        self._prepare_v2_cards()
        self._provision_private_witness("cards",card_tokens["provisioner"])
        for role in (DESK,PORT):
            self.checkpoint = f'prepare-normal-directory-journal-{role}'
            self.command(role,"python3","-m","portal.haos_setup","prepare-directory-journal",
                         "--role",role,"--fictional-beta-only")
        self._provision_private_witness("directory",directory_tokens["provisioner"])
        self.checkpoint = 'normal-origin-after-directory-witness'
        self.restart(PORT)
        self.runtime()
        if self.paired_credential() != initial:
            raise ValueError("Card setup unexpectedly changed the independent account pairing")
        self._verified_account_pair = initial

    def f31_stage(self, action, administrator, **fields):
        result = self.command(DESK, "python3", "-c", _F31_FIRST_PAIRING, "8788",
                              data=json.dumps(dict(action=action, administrator=administrator,
                                                   **fields)).encode(), timeout=55, check=False)
        if result.returncode:
            for log in (result.stdout or b"", result.stderr or b""):
                allowed = re.findall(rb"(?m)^LTM-DESKTOP-CI "
                    rb"(?:(?:/api/[a-z0-9/-]+ (?:http-[1-5][0-9]{2}|request-failed))|"
                    rb"(?:f31-[a-z0-9-]+ unexpected-result))\r?$", log)
                if allowed:
                    print(allowed[-1].decode("ascii"), flush=True)
            raise RuntimeError("The installed F31 protected local operation stopped")
        data = json.loads(result.stdout)
        if not (type(data) is dict and data.keys() == {"card"}
                and type(data["card"]) is str and re.fullmatch(r"[a-z0-9-]{8,64}", data["card"])):
            raise ValueError("Unexpected F31 paper check response")
        return data["card"]

    def verify_legacy_mail_fixture(self, *, expected, legacy):
        from f32_supervisor_mail import LEGACY_OPTIONS

        options = dict(self._legacy_mail_desktop_options)
        if not legacy:
            for name in LEGACY_OPTIONS:
                del options[name]
            options["beta_invitation_mail"] = False
        # Inspect in the disposable container. Do not export options, invite
        # codes, recipient addresses or send-budget fingerprints into CI logs.
        checked = self.run("docker","exec","-i","--user","0:0",self.app(DESK),"python3","-c", """
import json, sys
from pathlib import Path
from re import fullmatch
from portal.haos_invite_mail import BetaInviteMail
expected = json.load(sys.stdin)
try:
    options = json.loads(Path("/data/options.json").read_bytes())
except (OSError, ValueError):
    print("options-unreadable"); raise SystemExit(1)
legacy_fields = {"beta_invitation_mail", "beta_invitation_mailboxes", "beta_invitation_brevo_key"}
if not all(name in options and options[name] == value for name,value in expected["options"].items()
           if name in legacy_fields) or options.keys() & set(expected["absent"]):
    print("legacy-options-differ"); raise SystemExit(1)
if not all(name in options and options[name] == value for name,value in expected["options"].items()
           if name not in legacy_fields):
    print("pair-options-differ"); raise SystemExit(1)
root = Path("/data/ltm-deployment/invite-mail")
if (BetaInviteMail.from_options(root, options) is not None) != expected["legacy"]:
    print("legacy-options-not-accepted"); raise SystemExit(1)
try:
    budget = (root/"send-budget").read_bytes().splitlines()
except FileNotFoundError:
    budget = []
if len(budget) != expected["budget"] or not all(fullmatch(rb"[0-9]+ [0-9a-f]{64}", row) for row in budget):
    print("send-budget-differs"); raise SystemExit(1)
""", data=json.dumps({
            "options": options, "budget": expected, "legacy": legacy,
            "absent": sorted(set(LEGACY_OPTIONS) - set(options)),
        }).encode(), check=False)
        if checked.returncode:
            outcome = checked.stdout.strip()
            allowed = {b"options-unreadable", b"legacy-options-differ", b"pair-options-differ",
                       b"legacy-options-not-accepted", b"send-budget-differs"}
            print("Legacy mounted fixture: " +
                  (outcome.decode("ascii") if outcome in allowed else "unclassified") + ".", flush=True)
            raise ValueError("Legacy mounted fixture verification stopped")

    def restart_without_legacy_mail(self):
        from f32_supervisor_mail import LEGACY_OPTIONS

        self.verify_legacy_mail_fixture(expected=0, legacy=True)
        portal_id = self.app(PORT)

        def identity(container):
            return self.run("docker","inspect","--format","{{.Id}} {{.State.StartedAt}}",container).stdout

        portal_before = identity(portal_id)
        desktop_before = identity(self.app(DESK))
        # Use the same complete allowlisted Desktop option packet as pairing;
        # retain the peer fingerprint, all role tokens and operator options.
        options = self._legacy_mail_desktop_options.copy()
        for name in LEGACY_OPTIONS:
            del options[name]
        options["beta_invitation_mail"] = False
        self.options(DESK,options)
        self.restart(DESK)
        self.await_result(DESK,_DESKTOP_HTTP_READY,self.versions[DESK],seconds=30)
        desktop = self.app(DESK)
        if identity(desktop) == desktop_before or identity(portal_id) != portal_before:
            raise ValueError("Legacy mail scenario must restart only Desktop")
        since = self.run("docker","inspect","--format","{{.State.StartedAt}}",desktop).stdout.decode().strip()
        logs = self.run("docker","logs","--since",since,desktop)
        if b"LTM-F32-MAIL-NO-NETWORK READY" not in (logs.stdout+b"\n"+logs.stderr).splitlines():
            raise ValueError("No-network mail was not active after Desktop restart")
        if self.paired_credential() != self._verified_account_pair:
            raise ValueError("Migration restarted Desktop without preserving the Portal pair")

    def _prepare_v2_cards(self):
        import time
        from secrets import token_bytes
        from uuid import uuid4
        from portal.haos_pair_cli import line_input
        from haos_supervisor_owned_startup import UIDS

        streams = (str(uuid4()),str(uuid4()))
        receipt_key = token_bytes(32)
        for role in (DESK,PORT):
            name = "operator-card-input.key"
            self.checkpoint = f'prepare-card-operator-input-{role}'
            self._save_setup_input(role,name,receipt_key)
            path = ROOTS[role]+"/"+name
            try:
                self.checkpoint = f'prepare-normal-card-journal-{role}'
                self.command(role,"python3","-m","portal.haos_setup","prepare-card-journal",
                             "--role",role,"--desktop-stream",streams[0],"--portal-stream",streams[1],
                             "--receipt-key-file",path)
            finally:
                self.command(role,"rm","-f","--",path)
        with subprocess.Popen([*self.base,"docker","exec","-i","--user",f"{UIDS[PORT]}:{UIDS[PORT]}",
                               self.app(PORT),"python3","-m","portal.haos_setup","pair-card-portal"],
                              stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,
                              bufsize=0) as signer:
            try:
                self.checkpoint = 'read-normal-portal-card-challenge'
                challenge = line_input(signer.stdout,time.time()+25)
                self.checkpoint = 'prove-normal-desktop-card-pair'
                response = self.command(DESK,"python3","-m","portal.haos_setup","prove-card-desktop",
                                         data=json.dumps(challenge).encode()+b"\n").stdout
                signer.stdin.write(response)
                signer.stdin.flush()
                receipt = line_input(signer.stdout,time.time()+25)
                if signer.wait(timeout=10) != 0:
                    raise ValueError("Normal Portal did not commit the independent card pairing")
                self.checkpoint = 'finish-normal-desktop-card-pair'
                self.command(DESK,"python3","-m","portal.haos_setup","finish-card-desktop",
                             data=json.dumps(receipt).encode()+b"\n")
            finally:
                if signer.poll() is None:
                    signer.kill()
        self.restart(PORT)
        self.runtime()

    def _provision_private_witness(self, channel, token):
        commands = {"cards":("card-witness-pointers","/v1/card-marker"),
                    "directory":("directory-witness-pointers","/v1/directory-marker")}
        command, path = commands[channel]
        program = """
from http.client import HTTPSConnection
import json,sys
from portal.beta_data_version import LOCAL_TEST_WITNESS, marker_tls, _pointer, _TOKEN
from portal.haos_deployment import local_beta_store_identity
from portal.haos_pair_setup import DESKTOP
assert local_beta_store_identity()
data=json.loads(sys.stdin.buffer.read(1025))
pair,token,path=data["pair"],data["token"],data["path"]
assert path in ("/v1/card-marker","/v1/directory-marker")
assert set(pair)=={"portal","desktop"} and all(_pointer(v) and v["revision"]==1 for v in pair.values())
assert _TOKEN.fullmatch(token)
body=json.dumps({"op":"provision","pair":pair},separators=(",",":")).encode()
conn=HTTPSConnection(LOCAL_TEST_WITNESS,443,timeout=5,context=marker_tls(DESKTOP,LOCAL_TEST_WITNESS))
try:
    conn.request("POST",path,body,{"Authorization":"Bearer "+token,"Content-Type":"application/json"})
    with conn.getresponse() as result:
        assert result.status==201 and json.loads(result.read(129))=={"state":"provisioned"}
finally:
    conn.close()
"""
        self.checkpoint = f'read-normal-{channel}-witness-pointers'
        diagnostic=channel=="directory" and os.environ.get("LTM_CI_F71_REVIEWED_TRANSFER")=="1"
        prefix=("env","LTM_CI_F71_DIRECTORY_DIAG=1") if diagnostic else ()
        from time import monotonic, sleep
        retry_by=monotonic()+9
        busy=b"LTM-F71-DIRECTORY-BASELINE desktop listener-bind address-in-use"
        while True:
            try:
                raw=self.command(DESK,*prefix,"python3","-m","portal.haos_setup",command,timeout=12)
                break
            except subprocess.CalledProcessError as failure:
                error=failure.stderr or b""
                # Only a failure to acquire the loopback socket can be retried:
                # no handshake, pointer exchange or witness mutation has occurred.
                if diagnostic and busy in error.splitlines() and monotonic()<retry_by:
                    sleep(.4)
                    continue
                if diagnostic:
                    record=re.findall(rb"(?m)^LTM-F71-DIRECTORY-BASELINE desktop "
                        rb"(?:settings|paired-binding|listener-bind|tls|local-revision|remote-frame|receipt-check|relay-finish) "
                        rb"(?:address-in-use|eof-or-denied|timeout|sqlite|invalid-or-io)$",error)
                    portal=self.run("docker","logs","--tail","45",self.app(PORT),check=False)
                    record+=re.findall(rb"(?m)^LTM-F71-DIRECTORY-BASELINE portal "
                        rb"(?:settings|pair-before|local-revision|pair-after|send-frame)$",
                        (portal.stdout or b"")+b"\n"+(portal.stderr or b""))[-1:]
                    for row in record:
                        print(row.decode("ascii"),flush=True)
                raise
        pair=json.loads(raw.stdout)
        self.checkpoint = f'provision-normal-{channel}-witness'
        self.command(DESK,"python3","-c",program,data=json.dumps(
            {"pair":pair,"token":token,"path":path}).encode())
        if channel == "cards":
            self.restart(DESK)

    def browser_bridge(self):
        self.checkpoint = 'normal-browser-origin'
        self._browser_runtime = self._checked_origin()

        def request(method, path, headers, body):
            return self.private_request(self._browser_runtime, method, path, headers, body)

        return request

    def upgraded_desktop_card_startup(self):
        """Read only fixed, redacted messages from the verified successor process."""
        if self.active_upgrade is None or self.expected_revision == _BETA4_REVISION:
            raise ValueError("No active upgrade to observe")
        result = self.run("docker", "logs", self.app(DESK), check=False)
        status = _card_startup_observation(result)
        print(f"Installed upgraded Desktop card startup: {status}.", flush=True)
        return status

    def restart_pair(self):
        self.checkpoint = 'paired-restart'
        if self.active_upgrade is None:
            self.restart(PORT)
            self.restart(DESK)
        else:
            self.checkpoint = "active-beta4-cutover"
            self.verify_installed()
            revision = self.active_upgrade()
            if not re.fullmatch(r"[a-f0-9]{40}", revision) or revision == self.expected_revision:
                raise ValueError("No exact successor revision after the active upgrade")
            self.expected_revision = revision
            self.versions = _VERSIONS
            from os import environ

            expected = environ.get("LTM_ACTIVE_BETA4_EXPECTED_VERSIONS", "2.0.0-beta.6/0.1.11")
            if (expected not in ("2.0.0-beta.6/0.1.11", "2.0.0-beta.7/2.0.0-beta.7")
                    or expected != f"{self.versions[DESK]}/{self.versions[PORT]}"):
                raise ValueError("Unexpected successor package versions")
        self._browser_runtime = self._checked_origin()
        if self.paired_credential() != self._verified_account_pair:
            raise ValueError("Maintenance changed the installed account pairing")

    def private_request(self, runtime, method, path, headers, body):
        if not ((method == "GET" and path in _GET and body == b"")
                or (method == "POST" and path == "/v1/content" and type(body) is bytes
                    and 0 < len(body) <= 8 * 1024 * 1024)):
            raise ValueError("Unexpected normal Portal request")
        # No proxy-supplied identity headers. The nested process pins the
        # exact origin with its private CA and requires ordinary TLS verification.
        allowed = {"cookie", "content-type", "origin", "sec-fetch-site", "sec-fetch-mode"}
        safe = [(key, value) for key, value in headers.items()
                if key.lower() in allowed and not any(ch in value for ch in "\r\n")]
        payload = json.dumps([method, path, safe, base64.b64encode(body).decode()]).encode()
        raw = self.command(PORT, "python3", "-c", REQUEST, runtime, HOST, data=payload)
        status, header, response = json.loads(raw.stdout)
        return status, header, base64.b64decode(response, validate=True)


_F31_FIRST_PAIRING = DESKTOP_LOOPBACK + r"""
packet=json.load(sys.stdin)
assert type(packet) is dict and re.fullmatch(r"Test![a-zA-Z0-9_-]{32}7", packet["administrator"])
action=packet["action"]

def change(verb,data):
    profile=call("/api/state")["profile"]
    result=call("/api/mutate", {"action":verb,"data":data,"profile_snapshot":profile["snapshot"]})
    expect(result.get("ok") is True,"f31-local-mutation")
    return result["result"]

def login():
    expect(call("/api/login",{"name":"TEST HAOS Admin","password":packet["administrator"]})
           .get("ok") is True,"f31-profile-login")

if action=="prepare":
    private_setup = "witness" in packet
    expect(set(packet)=={"action","administrator","desktop_pin","portal_pin"} |
           ({"witness"} if private_setup else set()),"f31-prepare-input")
    expect(call("/api/login",{"password":"ci-fictional-beta10-only"}).get("ok") is True,"f31-bootstrap-login")
    csrf=csrf_token()
    expect(call("/api/profiles/activate",{"confirmation":"AKTIVÉR PROFILER","name":"TEST HAOS Admin",
           "password":packet["administrator"]}).get("ok") is True,"f31-activate")
    login()
    csrf=csrf_token()
    state=call("/api/state")
    expect(state["settings"]["portal_setup"]["state"]=="disabled","f31-initial-off")
    baseline=change("card.save",{"number":"TEST-F31-01","name":"Fiktivt papirkort F31","temporary":True})["id"]
    change("portal.setup.enable",{})
    change("portal.setup.address",{"origin":"https://betaportal.localterritorymanager.com"})
    state=call("/api/state")
    setup=state["settings"]["portal_setup"]
    expect(state["haos_pairing_state"]=="setup" and setup["desktop_setup_fingerprint"]==packet["desktop_pin"],
           "f31-initial-setup-and-own-identity")
    if private_setup:
        expect(setup.get("can_stage_first_pairing_witness") is True
               and setup.get("first_pairing_witness_ready") is False
               and "can_stage_first_pairing" not in setup,"f31-witness-absent")
        route = "/api/portal/first-pairing"
        witness = packet["witness"]
        fields = {"version_token","version_setup_key","card_version_token","directory_version_token"}
        expect(type(witness) is dict and set(witness) in (fields, fields | {"portal_review"})
               and all(re.fullmatch(r"[a-zA-Z0-9_-]{43}",witness[key]) for key in fields),
               "f31-witness-fixture")
        tokens = [witness[key] for key in fields]
        if "portal_review" in witness:
            review = witness["portal_review"]
            expect(type(review) is dict and set(review)=={"portal_pin","tokens"}
                   and review["portal_pin"]==packet["portal_pin"]
                   and type(review["tokens"]) is dict and set(review["tokens"])==fields-{"version_setup_key"}
                   and all(re.fullmatch(r"[a-zA-Z0-9_-]{43}",value) for value in review["tokens"].values()),
                   "f31-portal-witness-fixture")
            tokens.extend(review["tokens"].values())
            expect(len(set(tokens))==7,"f31-witness-separate-roles")
        payload = dict(witness,action="stage_witness",confirmed=True)
        expect(call(route,payload)=={"state":"staged"},"f31-witness-stage")
        after = call("/api/state")
        expect(after["haos_pairing_state"]=="setup"
               and after["settings"]["portal_setup"].get("first_pairing_witness_ready") is True
               and all(value not in json.dumps(after) for value in tokens),"f31-witness-not-exposed")
        expect(call(route,{"action":"discard_witness","confirmed":True})=={"state":"not_staged"},
               "f31-witness-clear")
        expect(call("/api/state")["settings"]["portal_setup"].get("first_pairing_witness_ready") is False,
               "f31-witness-reset-not-ready")
        expect(call(route,payload)=={"state":"staged"},"f31-witness-stage-after-clear")
        setup = call("/api/state")["settings"]["portal_setup"]
    expect(setup.get("can_stage_first_pairing") is True,"f31-peer-review-enabled")
    expect(call("/api/portal/first-pairing",{"portal_pin":packet["portal_pin"],"confirmed":True})
           =={"state":"staged"},"f31-explicit-review")
    saved=call("/api/state")
    expect(saved["haos_pairing_state"]=="setup","f31-save-is-not-pairing")
    status=saved["settings"]["portal_setup"]
    expect(setup.get("first_pairing_reviewed") is False
           and status.get("first_pairing_reviewed") is True
           and packet["portal_pin"] not in json.dumps(status),"f31-review-reload-is-not-pairing")
else:
    import time
    expect(action in ("paired","offline","paused") and set(packet)=={"action","administrator","baseline"},"f31-check-input")
    login()
    csrf=csrf_token()
    baseline=packet["baseline"]
    state=call("/api/state")
    if action=="paused":
        # Off intentionally hides internal pairing/runtime metadata from
        # the ordinary browser. Verify continuity separately at the registry.
        expect("haos_pairing_state" not in state and "haos_transport_at_startup" not in state,
               "f31-paused-state-is-local-only")
    else:
        expect(state.get("haos_pairing_state")=="paired","f31-saved-pair")
        deadline=time.monotonic()+15
        response=call("/api/portal/connection-test",{})
        # Busy explicitly means no probe was run. Never retry a failed or
        # ambiguous verification, only another worker holding the probe lock.
        while response=={"ok":True,"result":{"transport":"busy"}} and time.monotonic()<deadline:
            time.sleep(.3)
            response=call("/api/portal/connection-test",{})
        transport=response.get("result",{}).get("transport")
        outcome=transport if transport in ("verified","unverified","unreachable","busy","unavailable","fixture_quarantined") else "other"
        expect(response.get("ok") is True
               and outcome in (("verified",) if action=="paired" else ("unreachable","unverified")),
               "f31-live-connection-"+action+"-"+outcome)
    if action=="offline":
        change("portal.setup.disable",{})
    if action in ("offline","paused"):
        expect(call("/api/state")["settings"]["portal_setup"]["state"]=="disabled","f31-operator-off")
        expect(call("/api/portal/connection-test",{})=={"ok":True,"result":{"transport":"unavailable"}},
               "f31-off-probe-denied")
state=call("/api/state")
expect(any(row["id"]==baseline and row["number"]=="TEST-F31-01" for row in state["cards"]),"f31-paper-preserved")
print(json.dumps({"card":baseline}))
"""


_DESKTOP_OPERATOR = DESKTOP_LOOPBACK + r"""
packet=json.load(sys.stdin)
catalog_packet_fields={
    "prepare-catalog-card":{"action","administrator","number"},
    "check-catalog-fences":{"action","administrator","publisher","cards"},
    "check-expansion-fences":{"action","administrator","publisher","cards"},
    "origin-close":{"action","administrator","card"},
    "origin-still-closed":{"action","administrator","card","generation"},
    "origin-adopt":{"action","administrator","card"},
    "origin-reopen":{"action","administrator","card","generation"},
}
if type(packet) is dict and packet.get("action") in catalog_packet_fields:
    assert packet.keys() == catalog_packet_fields[packet["action"]]
assert type(packet) is dict and packet.keys() in (
    {"action","administrator","bootstrap","number"},
    {"action","administrator","card","publisher"},
    {"action","administrator","card","publisher","second_publisher"},
    {"action","administrator","publisher"},
    {"action","administrator","publisher","decision"}, *catalog_packet_fields.values())
assert re.fullmatch(r"Test![a-zA-Z0-9_-]{32}7",packet["administrator"])
name="TEST HAOS Admin"

def login():
    return call("/api/login",{"name":name,"password":packet["administrator"]})

def change(action,data):
    snapshot=call("/api/state")["profile"]["snapshot"]
    try:
        receipt=call("/api/mutate",{"action":action,"data":data,"profile_snapshot":snapshot})
    except SystemExit as error:
        stages={"portal.setup.enable":"enable-portal","portal.setup.address":"save-portal-origin",
                "publisher.save":"create-staff" if data.get("group_role")=="overseer" else "create-publisher",
                "card.save":"create-card","geo.boundary":"save-card-boundary"}
        result=re.fullmatch(r"LTM-DESKTOP-CI /api/mutate (http-[1-5][0-9]{2}|request-failed)",str(error))
        if result and action in stages:
            raise SystemExit(f"LTM-NORMAL-MUTATION {stages[action]} {result[1]}") from None
        raise
    expect(receipt.get("ok") is True,action)
    return receipt["result"]

def stage(name):
    print("LTM-NORMAL-STAGE "+name,file=sys.stderr,flush=True)

def invite(publisher):
    stage("preview-start")
    review=call("/api/portal/publisher-preview",{"publisher_id":publisher})
    expect(review.get("publisher_id")==publisher and review.get("access_action") is True,"invitation-preview")
    stage("preview-verified")
    from time import monotonic, sleep
    deadline=monotonic()+3
    request={"confirmation":review["confirmation"]}
    for attempt in range(7):
        try:
            answer=call("/api/portal/publisher-confirm",request,identify_publisher_probe_busy=True)
            break
        except PublisherProbeBusy:
            # Retry only a documented refusal before commit, with the same
            # permit; expiry, lost receipts, and other errors remain terminal.
            if attempt == 6 or monotonic()+0.5 >= deadline:
                raise SystemExit("LTM-DESKTOP-CI /api/portal/publisher-confirm http-400") from None
            sleep(0.5)
    if answer != {"status":"received"}:
        state=answer.get("status")
        if state not in ("saved_locally","not_sent","receipt_unknown"):
            state="unexpected"
        raise SystemExit(f"LTM-NORMAL-INVITATION {state}")
    stage("invite-acknowledged")
    request={"publisher_id":publisher,"enabled":True}
    deadline=monotonic()+3
    for attempt in range(7):
        try:
            access=call("/api/portal/publisher-access",request,identify_publisher_probe_busy=True)
            break
        except PublisherProbeBusy:
            # The stock access endpoint refuses before the gate/read/write
            # while the lock is held. Do not retry any other result.
            if attempt == 6 or monotonic()+0.5 >= deadline:
                raise SystemExit("LTM-DESKTOP-CI /api/portal/publisher-access precommit-probe-busy") from None
            sleep(0.5)
    expect(access=={"status":"enabled"},"publisher-access")
    stage("access-enabled")

if packet["action"] in ("prepare","prepare-shared","prepare-reset","prepare-owned-catalog"):
    expect(re.fullmatch(r"TEST-[A-Z0-9-]{1,24}",packet["number"]),"normal-test-card")
    expect(packet["bootstrap"] in ("ci-fictional-beta10-only","ci-fictional-candidate-only"),
           "fictional-bootstrap-only")
    stage("prepare-entered")
    expect(call("/api/login",{"password":packet["bootstrap"]}).get("ok") is True,"initial-login")
    stage("bootstrap-login")
    csrf=csrf_token()
    expect(call("/api/profiles/activate",{"confirmation":"AKTIVÉR PROFILER","name":name,
                 "password":packet["administrator"]}).get("ok") is True,"profile-activation")
    expect(login().get("ok") is True,"profile-login")
    csrf=csrf_token()
    stage("profiles-active")
    change("portal.setup.enable",{})
    change("portal.setup.address",{"origin":"https://betaportal.localterritorymanager.com"})
    state = call("/api/state")
    if state.get("settings",{}).get("portal_setup",{}).get("can_manage_origin") is True:
        from time import monotonic,sleep
        def read_origin(mode, phase):
            stage(phase)
            deadline=monotonic()+12
            transient=None
            while monotonic()<deadline:
                try:
                    observed=call("/api/portal/origin-policy",{"action":"status"})
                except SystemExit as error:
                    # Approved reads may be temporarily unverifiable while the
                    # origin is reopening. Never retry a configure request, or
                    # treat HTTP 400 as evidence of any desired/active state.
                    if str(error)!="LTM-DESKTOP-CI /api/portal/origin-policy http-400":
                        raise
                    transient=error
                else:
                    transient=None
                    if observed.get("mode")==observed.get("active")==mode:
                        return observed
                sleep(.25)
            if transient is not None:
                raise transient
            expect(False,"origin-policy-mode")
        original=read_origin("local","origin-read-initial")
        expect(original.get("eligible")==["local","off"],"origin-policy-eligible")
        # The owned third-card scenario uses the already verified normal
        # local origin. Toggling it off/on is a separate origin-policy test
        # and must not interrupt this scoped catalog run.
        if packet["action"] != "prepare-owned-catalog":
            for mode, generation in (("off",original["generation"]),("local",original["generation"]+1)):
                stage("origin-write-"+mode)
                changed=call("/api/portal/origin-policy",{"action":"configure","mode":mode,"generation":generation})
                expect(changed.get("mode")==mode and changed.get("generation")==generation+1,"origin-policy-receipt")
                read_origin(mode,"origin-read-"+mode)
        stage("origin-control-verified")
    else:
        expect(state.get("version")=="2.0.0-beta.4","origin-policy-availability")
    publisher=change("publisher.save",{"name":"TEST-HAOS Helene","group":"TEST-NORD"})["id"]
    shared=packet["action"] in ("prepare-shared","prepare-owned-catalog")
    staff=change("publisher.save",{"name":"TEST-HAOS Anden" if shared else "TEST-HAOS Leder",
                  "group":"TEST-NORD","group_role":"" if shared else "overseer"})["id"]
    stage("publishers-saved")
    card=change("card.save",{"number":packet["number"],"name":"TEST-HAOS normal card",
                 "kind":"By","temporary":False,
                 "addresses":[{"road":"TEST-HAOS Vej","numbers":"1","count":1,"type":"Hus"}]})["id"]
    stage("card-saved")
    change("geo.boundary",{"card_id":card,
        "polygon":[[9.75,55.55],[9.755,55.55],[9.755,55.555],[9.75,55.555],[9.75,55.55]]})
    stage("boundary-saved")
    if packet["action"] == "prepare-reset":
        stage("f32-paper-seed")
        today=call("/api/state")["today"]
        for i in range(2):
            physical=change("card.save",{"number":"TEST-F32-PAPER-"+str(i),"name":"Test paper F32"})["id"]
            row=change("loan.issue",{"card_id":physical,"publisher_id":publisher,"date":today,"initial":True})
            if i == 0:
                change("loan.finish",{"id":row["id"],"date":today,"complete":True})
        stage("f32-paper-seed-confirmed")
    else:
        invite(staff)
    print(json.dumps({"card":card,"publisher":publisher,"staff":staff},separators=(",",":")))
else:
    expect(login().get("ok") is True,"profile-login")
    csrf=csrf_token()
    action=packet["action"]
    if action in ("origin-close","origin-adopt","origin-still-closed","origin-reopen"):
        from time import monotonic,sleep
        state=call("/api/state")
        expect(state.get("settings",{}).get("portal_setup",{}).get("can_manage_origin") is True,
               "origin-restart-owner-controls")
        expect(any(row["id"]==packet["card"] and str(row["number"]).startswith("TEST-")
                   for row in state["cards"]),"origin-restart-card-retained")
        # Duplex peer management remains available when the browser listener
        # is stopped. Only read until the worker confirms its active state.
        def read_mode(mode):
            end=monotonic()+14
            while monotonic()<end:
                observed=call("/api/portal/origin-policy",{"action":"status"})
                expect(observed.get("eligible")==["local","off"],"origin-restart-no-public-mode")
                if observed.get("mode")==observed.get("active")==mode:
                    return observed["generation"]
                sleep(.25)
            raise SystemExit("LTM-DESKTOP-CI origin-restart-status-not-confirmed")
        if action in ("origin-close","origin-adopt"):
            previous=read_mode("local")
            change_origin={"action":"configure","mode":"off","generation":previous}
            if action=="origin-adopt":
                change_origin["adopt_local"]=True
            result=call("/api/portal/origin-policy",change_origin)
            expect(result.get("mode")=="off" and result.get("generation")==previous+1,
                   "origin-restart-close-receipt")
            expect(read_mode("off")==previous+1,"origin-restart-off-confirmed")
            print(json.dumps({"closed_generation":previous+1}))
        else:
            expect(type(packet["generation"]) is int and read_mode("off")==packet["generation"],
                   "origin-restart-closed-generation-unchanged")
            if action=="origin-reopen":
                generation=packet["generation"]
                resumed=call("/api/portal/origin-policy",{"action":"configure","mode":"local","generation":generation})
                expect(resumed.get("mode")=="local" and resumed.get("generation")==generation+1
                       and read_mode("local")==generation+1,"origin-restart-explicit-private-reopen")
                print(json.dumps({"local_only":True}))
            else:
                print(json.dumps({"still_off":True}))
        raise SystemExit(0)
    if action=="reset-paper-snapshot":
        state=call("/api/state")
        identities={c["id"] for c in state["cards"] if c["number"] in ("TEST-F32-PAPER-0","TEST-F32-PAPER-1")}
        paper=[row for row in state["loans"] if row["card_id"] in identities
               and row["publisher_id"]==packet["publisher"]]
        person=[row for row in state["publishers"] if row["id"]==packet["publisher"]]
        expect(len(person)==1 and len(paper)==2 and
               sum(bool(row.get("returned")) for row in paper)==1,"f32-desktop-paper-pair")
        print(json.dumps({"publisher":person[0],"paper":sorted(paper,key=lambda row:row["id"])}))
        raise SystemExit(0)
    if action in ("seed-transfer-history","read-transfer-history"):
        state=call("/api/state")
        matching=[c for c in state["cards"] if c.get("number")=="TEST-F71-PAPER-HISTORY"]
        if action=="seed-transfer-history":
            expect(not matching,"transfer-history-fresh")
            card=change("card.save",{"number":"TEST-F71-PAPER-HISTORY","name":"Fictional closed history"})["id"]
            today=state["today"]
            loan=change("loan.issue",{"card_id":card,"publisher_id":packet["publisher"],"date":today,"initial":True})
            change("loan.finish",{"id":loan["id"],"date":today,"complete":True})
            print(json.dumps({"f71_closed_history_seeded":True}))
        else:
            expect(len(matching)==1,"transfer-history-one-card")
            loans=[row for row in state["loans"] if row["card_id"]==matching[0]["id"]
                   and row["publisher_id"]==packet["publisher"]]
            expect(len(loans)==1 and bool(loans[0].get("returned")),"transfer-history-exactly-one-closed-loan")
            print(json.dumps({"f71_closed_loan":loans[0]},sort_keys=True))
        raise SystemExit(0)
    if action=="preview-transfer-target":
        selection=call("/api/portal/publisher-preview",{"publisher_id":packet["publisher"]})
        expect(selection.get("group")=="TEST-NORD" and selection.get("access_stage")=="enabled",
               "preview-transfer-original-identity")
        result=call("/api/portal/publisher-group-intent",{"publisher_id":packet["publisher"],
                                                        "target_group":"TEST-SYD"})
        expect(result.get("status")=="review_only" and result.get("source_group")=="TEST-NORD"
               and result.get("target_group")=="TEST-SYD","preview-transfer-read-only")
        print(json.dumps({"f71_direct_read_only":True}))
        raise SystemExit(0)
    if action=="prepare-transfer-target":
        expect(not any(p.get("group")=="TEST-SYD" for p in call("/api/state")["publishers"]),
               "fresh-fictional-target-group")
        target=change("publisher.save",{"name":"TEST-HAOS Transfer target","group":"TEST-SYD"})["id"]
        invite(target)
        print(json.dumps({"status":"fictional_target_membership_ready"}))
        raise SystemExit(0)
    if action=="invite-foreign-shared":
        foreign=change("publisher.save",{"name":"TEST HAOS Foreign","group":"TEST-SYD"})["id"]
        invite(foreign)
        print(json.dumps({"status":"invited"}))
        raise SystemExit(0)
    if action=="invite":
        invite(packet["publisher"])
        print(json.dumps({"status":"invited"}))
        raise SystemExit(0)
    if action=="statistics-detail-seed":
        from datetime import date,timedelta
        today=date.fromisoformat(call("/api/state")["today"])
        issued=(today-timedelta(days=15)).isoformat()
        for index in range(5):
            person=change("publisher.save",{"name":f"TEST-HAOS E69 person {index}",
                          "group":f"TEST-E69 group {index}"})["id"]
            card=change("card.save",{"number":f"TEST-E69-{index}","name":f"TEST-HAOS E69 card {index}"})["id"]
            loan=change("loan.issue",{"card_id":card,"publisher_id":person,"date":issued,"initial":True})
            change("loan.finish",{"id":loan["id"],"date":today.isoformat(),"complete":True})
        print(json.dumps({"fictional_detail_seeded":True}))
        raise SystemExit(0)
    if action in ("statistics-review","statistics-detail-review"):
        from datetime import datetime,timedelta,timezone
        from hashlib import sha256
        from pathlib import Path
        from zoneinfo import ZoneInfo
        sys.path.insert(0,"/opt/distrikt/app")
        from profile_features import summaries
        from portal.content_profile import canonical
        from portal.haos_card_provision import configured_card_binding
        state=call("/api/state")
        assert all(str(card["number"]).startswith("TEST-") for card in state["cards"]+state["archived_cards"])
        assert all(person["name"].startswith(("TEST-","TEST ","Fiktiv ")) for person in state["publishers"])
        now=datetime.now(timezone.utc)
        today=now.astimezone(ZoneInfo("Europe/Copenhagen")).date().isoformat()
        if action=="statistics-detail-review":
            from datetime import date
            from threading import RLock
            from portal_statistics import congregation_projection
            class FictionalSnapshot:
                lock=RLock()
                def all(self, key):
                    if key=="cards":
                        return state["cards"]+[dict(card,archived=True) for card in state["archived_cards"]]
                    return state[key]
            payload=congregation_projection(FictionalSnapshot(),statistics_revision=1,
                                           as_of=date.fromisoformat(today),projection_version="1.1.0")
        else:
            result=summaries({**state,"revision":1,"today":today},exclude_planned=True)
            payload={"projection_version":"1.0.0","statistics_revision":1,"as_of":today,
               "periods":result["periods"],"territory_totals":{key:result["territory_totals"][key]
                   for key in ("visit_points","unknown_visit_cards","complete_visit_points","temporary_cards")}}
        binding,_=configured_card_binding("desktop")
        approval=dict(fictional_only=True,desktop=binding.desktop_id,portal=binding.portal_id,
             epoch=binding.epoch_id,revision=1,as_of=today,sha256=sha256(canonical(payload)).hexdigest(),
             valid_until=(now+timedelta(minutes=30)).isoformat(),
             reviews=["small_cells","complements","prior_releases","visible_group_and_loans"])
        service=payload["periods"]["service"]
        result=dict(approval=approval,coverage=dict(total=service["territories"],
                    completed=service["completed_territories"]))
        if action=="statistics-detail-review":
            detail=payload["reviewed_detail"]
            expect(detail["monthly_completions"][-1]=={"month":today[:7],"recorded":5}
                   and detail["rounded_completed_return_days"]==15,"e69-reviewed-detail-count-and-duration")
            result["reviewed_detail"]=detail
        print(canonical(result).decode())
        raise SystemExit(0)
    if action in ("group","statistics"):
        result=call("/api/portal/directory-publish",{"publisher_id":packet["publisher"],
            "kind":"group.status.project" if action=="group" else "congregation.statistics.project"})
        expect(result.get("state")=="delivered","normal-directory-delivery")
        print(json.dumps(result))
        raise SystemExit(0)
    if action in ("proposal-review","ib-review"):
        endpoint="/api/portal/"+("directory-proposal" if action=="proposal-review" else "fictional-ib-review")
        request={"publisher_id":packet["publisher"]}
        if "decision" in packet:request["decision"]=packet["decision"]
        print(json.dumps(call(endpoint,request)))
        raise SystemExit(0)
    if action=="paper-offline":
        from datetime import date
        saved=call("/api/state")
        expect(any(card["id"]==packet["card"] and str(card["number"]).startswith("TEST-")
                   for card in saved["cards"]),"offline-fictional-reserved-card")
        borrower=packet["publisher"]
        today=date.today().isoformat()
        issue={"publisher_id":borrower,"date":today,"from_box":True}
        try:
            change("loan.issue",dict(issue,card_id=packet["card"]))
        except SystemExit as error:
            expect(str(error)=="LTM-DESKTOP-CI /api/mutate http-400","offline-reserved-paper-denied")
        else:
            raise SystemExit("LTM-DESKTOP-CI offline-reserved-paper-denied unexpected-result")
        paper=change("card.save",{"number":"TEST-HAOS-PAPER","name":"TEST-HAOS paper card",
                                 "kind":"By","temporary":True})["id"]
        loan=change("loan.issue",dict(issue,card_id=paper))["id"]
        after=call("/api/state")
        expect(not any(row["card_id"]==packet["card"] and not row.get("returned") for row in after["loans"]),
               "offline-reserved-paper-no-loan")
        expect(sum(row["id"]==loan and row["card_id"]==paper and not row.get("returned")
                   for row in after["loans"])==1,"offline-ordinary-paper-issued")
        print(json.dumps({"paper_without_portal":True}))
        raise SystemExit(0)
    if action=="prepare-catalog-card":
        expect(re.fullmatch(r"TEST-[A-Z0-9-]{1,24}",packet["number"]),"normal-test-catalog-card")
        card=change("card.save",{"number":packet["number"],"name":"TEST-HAOS second catalog card",
            "kind":"By","temporary":False,
            "addresses":[{"road":"TEST-HAOS Katalogvej","numbers":"2","count":1,"type":"Hus"}]})["id"]
        change("geo.boundary",{"card_id":card,
            "polygon":[[9.76,55.55],[9.765,55.55],[9.765,55.555],[9.76,55.555],[9.76,55.55]]})
        print(json.dumps({"card":card}))
        raise SystemExit(0)
    if action in ("check-catalog-fences","check-expansion-fences"):
        result=call("/api/state")
        expected=set(packet["cards"])
        expect(len(expected)==(3 if action=="check-expansion-fences" else 2) and {c["id"] for c in result["cards"]
            if c["id"] in expected and c.get("haos_paper_blocked") is True
            and not any(l["card_id"]==c["id"] and not l.get("returned") for l in result["loans"])}==expected,
            "catalog-paper-fences")
        from datetime import date
        for card_id in sorted(expected):
            try:
                change("loan.issue",{"publisher_id":packet["publisher"],"date":date.today().isoformat(),
                                     "from_box":True,"card_id":card_id})
            except SystemExit as error:
                expect(str(error)=="LTM-DESKTOP-CI /api/mutate http-400","catalog-offline-paper-denied")
            else:
                raise SystemExit("LTM-DESKTOP-CI catalog-offline-paper-denied unexpected-result")
        final=call("/api/state")
        expect(not any(row["card_id"] in expected and not row.get("returned") for row in final["loans"]),
               "catalog-offline-no-paper-loan")
        print(json.dumps({"catalog_paper_fences":True}))
        raise SystemExit(0)
    expect(action in ("issue","issue-shared","issue-catalog","issue-expansion","issue-owned-expansion","issue-owned-shared-expansion"),"normal-test-issue")
    card=packet["card"]
    selection={"card_id":card,"publisher_id":packet["publisher"]}
    if action=="issue-shared":
        call("/api/portal/card-plan",{"card_id":card,"planned":True})
        selection["second_publisher_id"]=packet["second_publisher"]
    if action=="issue-catalog":
        from time import monotonic,sleep
        call("/api/portal/card-plan",{"card_id":card,"planned":True})
        stage("catalog-wait-confirmed-capability")
        limit=monotonic()+14
        while monotonic()<limit:
            status=call("/api/state")["settings"]["portal_setup"]
            if status.get("can_issue_catalog_followup") is True:break
            sleep(.25)
        expect(status.get("can_issue_catalog_followup") is True,"catalog-floor-offered")
        selection["catalog_followup"]=True
    if action=="issue-expansion":
        call("/api/portal/card-plan",{"card_id":card,"planned":True})
        selection["catalog_expansion"]=True
    if action=="issue-owned-expansion":
        call("/api/portal/card-plan",{"card_id":card,"planned":True})
        stage("v3-owned-review")
        review=call("/api/portal/card-preview",dict(selection,catalog_review=True,prepare_local_review=True))
        expect(review.get("status")=="review_only" and "confirmation" not in review,
               "owned-expansion-review-only")
        recorded=call("/api/portal/card-preview",{
            "confirm_catalog_review":review["review_confirmation"],"acknowledge_review_only":True})
        expect(recorded.get("status")=="paired_review_recorded"
               and recorded.get("proposal_sha256")==review["proposal_sha256"],"owned-expansion-reviewed")
        selection["catalog_owned_reviewed_issue"]=True
    if action=="issue-owned-shared-expansion":
        call("/api/portal/card-plan",{"card_id":card,"planned":True})
        stage("v3-owned-shared-review")
        selection["second_publisher_id"]=packet["second_publisher"]
        review=call("/api/portal/card-preview",dict(selection,catalog_shared_group_review=True))
        expect(review.get("status")=="shared_group_review_only" and "confirmation" not in review,
               "owned-expansion-review-only")
        recorded=call("/api/portal/card-preview",{
            "confirm_shared_group_review":review["shared_review_confirmation"],"acknowledge_review_only":True})
        expect(recorded.get("status")=="paired_shared_group_review_recorded","owned-expansion-reviewed")
        selection["catalog_shared_reviewed_issue"]=True
    if action=="issue-catalog":stage("catalog-preview")
    if action in ("issue-expansion","issue-owned-expansion","issue-owned-shared-expansion"):stage("v3-preview")
    confirmation=call("/api/portal/card-preview",selection)
    if action in ("issue-shared","issue-catalog","issue-expansion","issue-owned-expansion","issue-owned-shared-expansion"):
        expect(confirmation.get("group")=="TEST-NORD","shared-operator-reviewed-group")
    if action=="issue-catalog":stage("catalog-paper-confirm-and-issue")
    if action in ("issue-expansion","issue-owned-expansion","issue-owned-shared-expansion"):stage("v3-paper-confirm-and-issue")
    result=call("/api/portal/card-issue",{"confirmation":confirmation["confirmation"],"paper_removed":True})
    if result != {"status":"received"}:
        state=result.get("status")
        if state not in ("not_sent","receipt_unknown"):
            state="unexpected"
        raise SystemExit(f"LTM-NORMAL-CARD-ISSUE {state}")
    print(json.dumps({"status":"received"},separators=(",",":")))
"""


def check_f71_in_installed_desktop(transport, context, *, administrator, staff, publisher, group_change=False, reviewed_transfer=False):
    """Use the real private Desktop UI, not direct review calls or seeded browser state."""
    from urllib.parse import urlsplit
    from playwright.sync_api import expect
    from haos_supervisor_desktop_browser import FETCH, ORIGIN
    from haos_f32_installed_browser import open_portal_admin

    if (type(transport) is not NormalInstalledTransport or transport.active_upgrade is not None
            or not re.fullmatch(r"Test![a-zA-Z0-9_-]{32}7",administrator)
            or any(not re.fullmatch(r"[a-zA-Z0-9_-]{1,64}",value) for value in (staff,publisher))):
        raise ValueError("Exact fictional installed Desktop required")
    page = context.new_page()
    page.set_default_timeout(16000)
    page.add_init_script("localStorage.setItem('ltm-language','da')")

    cookie_name = "ltm_profiles_beta"
    login_probe = None

    def decode_object(raw):
        try:
            value = json.loads(raw)
        except (ValueError, UnicodeError):
            return {}
        return value if type(value) is dict else {}

    def status_kind(status):
        return str(status) if status in (200, 302, 400, 401, 403, 429, 500, 503) else "other"

    def report_login():
        if login_probe is None:
            return
        accepted = any(c["name"] == cookie_name for c in context.cookies(ORIGIN))
        print("F71 Desktop login: http-" + login_probe["http"]
              + " json-ok-" + str(login_probe["ok"]).lower()
              + " cookie-issued-" + str(login_probe["issued"]).lower()
              + " accepted-" + str(accepted).lower()
              + " forwarded-" + str(login_probe["forwarded"]).lower()
              + " state-" + login_probe["state"] + ".", flush=True)

    # Reviewed owner steps can run two sequential paired exchanges, each
    # already bounded by the application's own six-second deadline. Keep
    # the test relay alive long enough to observe its real outcome once.
    owner_fetch = FETCH.replace("8788, timeout=5", "8788, timeout=17", 1)
    if owner_fetch == FETCH:
        raise ValueError("Expected the bounded Desktop browser relay")

    owner_requests = 0
    # Retain exact static bytes served by this installed candidate for this
    # browser only. Chromium disables its cache under Playwright routing,
    # otherwise every reload serializes dozens of Docker exec requests.
    static_assets = {}
    static_bytes = 0

    def relay(route):
        nonlocal owner_requests, static_bytes
        request = route.request
        url = urlsplit(request.url)
        if f"{url.scheme}://{url.netloc}" != ORIGIN or request.method not in ("GET","POST"):
            route.abort()
            return
        path = url.path or "/"
        if url.query:
            path += "?" + url.query
        static = (request.method == "GET" and not url.query
                  and re.fullmatch(r"/(?:vendor/)?[a-zA-Z0-9_.-]+\.(?:js|css|svg|png)", path)
                  is not None)
        if static and path in static_assets:
            headers, decoded = static_assets[path]
            route.fulfill(status=200,headers=headers,body=decoded)
            return
        raw = base64.b64encode(request.post_data_buffer or b"").decode()
        packet = json.dumps([request.method,path,list(request.all_headers().items()),raw]).encode()
        owner_step = request.method == "POST" and path == "/api/portal/publisher-group-intent"
        if owner_step:
            owner_requests += 1
        try:
            result = transport.command(DESK,"python3","-c",owner_fetch if owner_step else FETCH,
                                       data=packet,timeout=22 if owner_step else 12)
            status, headers, body = json.loads(result.stdout)
            decoded = base64.b64decode(body,validate=True)
        except Exception:
            if owner_step:
                print("F71 Desktop owner relay could not read the app response.",flush=True)
            if login_probe is not None and path == "/api/login" and request.method == "POST":
                login_probe["http"] = "relay-error"
            raise
        if login_probe is not None:
            if path == "/api/login" and request.method == "POST":
                login_probe.update(http=status_kind(status),
                    ok=status == 200 and decode_object(decoded).get("ok") is True,
                    issued=any(k.lower() == "set-cookie" and v.startswith(cookie_name + "=")
                               for k,v in headers.items()))
            elif request.method == "GET" and path in ("/", "/api/state"):
                login_probe["forwarded"] |= any(
                    item.strip().startswith(cookie_name + "=")
                    for item in request.all_headers().get("cookie", "").split(";"))
                if path == "/api/state":
                    login_probe["state"] = (
                        "200-profile" if status == 200 and type(decode_object(decoded).get("profile")) is dict
                        else status_kind(status))
        if (static and status == 200 and static_bytes + len(decoded) <= 16 * 1024 * 1024
                and not any(k.lower() in ("set-cookie","vary","content-encoding") for k in headers)):
            static_assets[path] = (headers,decoded)
            static_bytes += len(decoded)
        route.fulfill(status=status,headers=headers,body=decoded)

    def response(path):
        return page.expect_response(lambda item: item.url == ORIGIN + path and item.request.method == "POST")

    def select(identity):
        page.locator("#portalPublisher").select_option(identity)
        with response("/api/portal/publisher-preview") as reply:
            page.locator('#portalPublisherPreviewForm button[type=submit]').first.click()
        if reply.value.status != 200:
            raise ValueError("Installed publisher preview failed")
        return reply.value.json()

    def phase(label):
        transport.checkpoint = "f71-desktop-" + label

    def open_admin():
        nonlocal login_probe
        login_probe = None
        phase("wait-for-login-or-nav")
        # Match the actual login or navigation DOM. Chromium's CSP does not
        # permit Playwright's string-evaluated predicate on this live page.
        page.locator("#loginName:visible, #nav button:visible").first.wait_for()
        login = page.locator("#loginName")
        if login.is_visible():
            phase("login-fill-ready-form")
            page.locator("#loginForm button[type=submit]").wait_for(state="visible")
            login.fill("TEST HAOS Admin")
            page.locator("#loginPassword").fill(administrator)
            phase("login-submit-once")
            login_probe = dict(http="absent",ok=False,issued=False,forwarded=False,state="absent")
            with response("/api/login") as reply:
                page.locator("#loginForm button[type=submit]").click()
            phase("login-check-relayed-receipt")
            # Chromium may discard the response buffer during the stock form's
            # navigation. Validate the actual app bytes before route.fulfill.
            if reply.value.status != 200 or not login_probe["ok"] or not login_probe["issued"]:
                raise ValueError("Installed Desktop rejected fictional browser login")
        phase("wait-for-authenticated-nav")
        page.locator("#nav button:visible").first.wait_for(timeout=30000)
        if login_probe is not None:
            report_login()
            login_probe = None
        phase("open-portal-admin")
        open_portal_admin(page, phase)

    page.route("**/*",relay)
    try:
        phase("cutoff-open-document")
        page.goto(ORIGIN,wait_until="domcontentloaded")
        open_admin()
        phase("cutoff-select-staff")
        select(staff)
        cutoff = page.locator("[data-portal-group-cutoff]")
        expect(cutoff).to_be_visible()
        month = cutoff.locator("input")
        chosen = "7" if month.input_value() == "6" else "6"
        month.fill(chosen)
        phase("cutoff-submit-once")
        with response("/api/mutate") as reply:
            cutoff.locator("[data-portal-group-cutoff-save]").click()
        if reply.value.status != 200 or reply.value.json().get("ok") is not True:
            raise ValueError("Installed Desktop did not confirm group cutoff save")
        phase("cutoff-saved-indicator")
        expect(page.locator("#saveState")).to_have_attribute("data-save-kind","saved")
        phase("cutoff-reload-document")
        # Require a fresh successful document, then wait for the real DOM in
        # open_admin. Unrelated assets must not block navigation acceptance.
        fresh = page.reload(wait_until="commit")
        if fresh is None or fresh.status != 200:
            raise ValueError("Installed Desktop document did not reload")
        open_admin()
        phase("cutoff-select-and-verify-after-reload")
        select(staff)
        expect(month).to_have_value(chosen)
    except Exception:
        if not page.is_closed():
            report_login()
        print("Installed Desktop cutoff stopped at " + transport.checkpoint + ".", flush=True)
        page.close()
        raise
    print("Mounted Desktop browser confirmed the fictional group cutoff after reload.",flush=True)
    previous = None
    stock_mail=reviewed_transfer and os.environ.get("LTM_CI_F71_MAIL_CAPTURE")=="1"
    if stock_mail:
        from f32_supervisor_mail import KEY

        phase("group-mail-configure-test-connector")
        page.locator("#portalBrevoKey").fill(KEY)
        page.once("dialog",lambda dialog:dialog.accept())
        with response("/api/portal/invite-mail-settings") as saved:
            page.locator('[data-portal-mail-setting="configure"]').click()
        if saved.value.status != 200 or saved.value.json()!={"mode":"reviewed"}:
            raise ValueError("The simulation could not configure reviewed group mail")

    def review(*,decision=None):
        nonlocal previous
        phase("ib-inbox-start")
        if decision is None:
            # The Portal journey can restart the apps and clear its browser
            # context's cookies. Reload and authenticate normally before a read;
            # decisions use the exact form and case that were just reviewed.
            phase("ib-inbox-reload")
            fresh = page.reload(wait_until="commit")
            if fresh is None or fresh.status != 200:
                raise ValueError("Installed Desktop IB document did not reload")
            open_admin()
            phase("ib-inbox-select")
            select(publisher)
            button = page.locator('[data-fictional-ib="fetch"]')
        else:
            if previous is None or decision != {"case_id":previous["case_id"],"digest":previous["digest"],"status":"approved"}:
                raise ValueError("No matching browser-reviewed IB case")
            button = page.locator('[data-fictional-ib="approved"]')
            page.once("dialog",lambda dialog: dialog.accept())
        phase("ib-inbox-fetch" if decision is None else "ib-inbox-approve")
        try:
            with response("/api/portal/fictional-ib-review") as reply:
                button.click()
        except Exception:
            print("Mounted Desktop IB browser stopped at " + transport.checkpoint + ".", flush=True)
            raise
        if reply.value.status != 200:
            raise ValueError("Installed IB inbox operation did not confirm")
        value = reply.value.json()
        item = value.get("case")
        previous = item if item and item.get("status") == "pending_admin" else None
        if item and item.get("status") == "approved":
            expected = ("Den fiktive IB-adresse er registreret" if item.get("kind") == "address"
                        else "IB-afgørelsen er gemt og kvitteret i Portal.")
            expect(page.locator("[data-portal-ib-output]")).to_contain_text(expected)
        return value

    def group_action(action):
        if not group_change or action not in ("move","restarted"):
            raise ValueError("The disposable group-change exercise is not enabled")
        phase("group-change-"+action)
        page.goto(ORIGIN,wait_until="domcontentloaded")
        open_admin()
        before = select(publisher)
        if before.get("publisher_id") != publisher or before.get("name") != "TEST-HAOS Helene":
            raise ValueError("Only the exact artificial group-change borrower is permitted")
        if action == "restarted":
            if before.get("group") != "TEST-SYD" or before.get("access_stage") != "disabled":
                raise ValueError("The stock Desktop did not preserve the group edit and durable denial")
            if before.get("confirmation") is not None:
                raise ValueError("The durable denial unexpectedly offered a normal invitation")
            expect(page.locator("[data-portal-ib-review]")).to_be_hidden()
            return
        if (before.get("group"),before.get("access_stage")) != ("TEST-NORD","enabled"):
            raise ValueError("No enabled artificial old group to change")
        page.locator("#nav").get_by_role("button",name="Forkyndere",exact=True).click()
        page.locator(f'[data-action="publisher"][data-id="{publisher}"]').click()
        form = page.locator(f'#publisherForm[data-id="{publisher}"]')
        expect(form.locator('[name="group"]')).to_have_value("TEST-NORD")
        form.locator('[name="group"]').fill("TEST-SYD")
        with response("/api/mutate") as reply:
            form.get_by_role("button",name="Gem",exact=True).click()
        if reply.value.status != 200 or reply.value.json().get("ok") is not True:
            raise ValueError("The stock Desktop publisher edit did not commit")
        expect(form).to_be_hidden()
        expect(page.locator("#saveState")).to_have_attribute("data-save-kind","saved")
        open_admin()
        moved = select(publisher)
        if (moved.get("publisher_id"),moved.get("name"),moved.get("group")) != (
                publisher,before["name"],"TEST-SYD"):
            raise ValueError("The ordinary group edit did not preserve the exact publisher")

    def revoke_access():
        transport.checkpoint = "f71-desktop-revoke-fictional-borrower"
        page.reload(wait_until="domcontentloaded")
        open_admin()
        phase("revoke-preview-before")
        before = select(publisher)
        before_stage = before.get("access_stage")
        print("F71 revoke preview: " + (before_stage if before_stage in
              ("enabled","disabled","unapproved","ready") else "other") + ".", flush=True)
        if before.get("publisher_id") != publisher or before.get("access_stage") != "enabled":
            raise ValueError("The exact fictional borrower is not enabled")
        phase("revoke-submit-once")
        page.once("dialog",lambda dialog: dialog.accept())
        with response("/api/portal/publisher-access") as reply:
            page.locator('[data-publisher-access="disabled"]').click()
        phase("revoke-receipt")
        status = reply.value.status
        try:
            result = reply.value.json()
        except Exception:
            result = None
        code = result.get("error") if type(result) is dict else None
        outcome = ("disabled" if result == {"status":"disabled"} else
                   "precommit-probe-busy" if status == 400 and code == "En forbindelsestest kører allerede." else
                   "precommit-pointer-missing" if status == 400 and code ==
                   "Portal kunne ikke bekræfte den aktuelle version. Adgangen er ikke ændret." else
                   "other")
        print("F71 revoke receipt: http-" + status_kind(status) + " result-" + outcome + ".", flush=True)
        if status != 200 or result != {"status":"disabled"}:
            raise ValueError("Installed Desktop did not confirm the exact revocation")
        phase("revoke-saved-banner")
        expect(page.locator("[data-publisher-preview]")).to_contain_text("Portal-adgang er spærret")
        phase("revoke-preview-after")
        after = select(publisher)
        after_stage = after.get("access_stage")
        same = all(after.get(field) == before.get(field) for field in ("publisher_id","name","group"))
        print("F71 revoke readback: " + (after_stage if after_stage in
              ("enabled","disabled","unapproved","ready") else "other") + " identity-preserved-"
              + str(same).lower() + ".", flush=True)
        if (after.get("access_stage") != "disabled" or
                any(after.get(field) != before.get(field) for field in ("publisher_id","name","group"))):
            raise ValueError("Portal revocation must preserve the Desktop borrower and group")
        expect(page.locator("[data-portal-ib-review]")).to_be_hidden()

    def reviewed(action):
        if not reviewed_transfer or action not in ("prepare","handoff","resume","publish","restart-read","probe"):
            raise ValueError("The reviewed disposable transfer is not selected")

        def step(selector,status):
            phase("reviewed-"+status)
            button=page.locator(selector)
            for attempt in range(6):
                expect(button).to_be_visible(timeout=16000)
                before_requests=owner_requests
                if status=="reviewed_staged_key_transferred":
                    matches=button.evaluate("(el) => !!el.form && el.dataset.publisher === el.form.elements.publisher_id.value")
                    if not matches:
                        raise ValueError("The installed key confirmation button did not bind the selected publisher")
                point="click"
                try:
                    with page.expect_response(lambda item: item.url == ORIGIN + "/api/portal/publisher-group-intent"
                                              and item.request.method == "POST",timeout=25500) as reply:
                        button.click()
                        point="await-http"
                except Exception:
                    print(f"F71 owner action {status}: {point}; relay-request-"
                          f"{'seen' if owner_requests>before_requests else 'absent'}.",flush=True)
                    if owner_requests==before_requests:
                        label=page.locator("[data-group-intent-status]").text_content(timeout=2000)
                        known={"Kontrollér den tidligere ændring med Opdater, før du gemmer igen.":"write-guard",
                               "Login er udløbet · log ind igen.":"login",
                               "Kontrollér valget igen.":"selection",
                               "Portal bekræftede ikke handlingen. Kontrollér status før et nyt forsøg.":"unconfirmed",
                               "Engangskoden er afleveret via separat overdragelse. Portal-adgangen er stadig spærret.":"unchanged"}
                        print(f"F71 owner UI result: {known.get(label,'other')}; "
                              f"button-{'visible' if button.is_visible() else 'hidden'}.",flush=True)
                    raise
                phase("reviewed-"+status)
                body=decode_object(reply.value.body())
                blocked=(reply.value.status==400 and body=={"error":"En forbindelsestest kører allerede."})
                if reply.value.status==200 and body.get("status")==status:
                    if status=="mail_accepted" and body!={"status":"mail_accepted"}:
                        raise ValueError("The browser received more than the mail submission result")
                    return
                if not blocked or attempt==5:
                    break
                # This exact refusal comes from the nonblocking portal lock,
                # before reading the pointer, opening a peer connection or
                # performing any change. Never retry an ambiguous response.
                page.wait_for_timeout(350+attempt*173)
            if reply.value.status!=200 or body.get("status")!=status:
                code=("precommit-probe-busy" if blocked else
                      "precommit-pointer-missing" if body.get("error")==
                      "Portal kunne ikke bekræfte den aktuelle version. Adgangen er ikke ændret." else "other")
                if (body.get("status")=="old_group_obligations_pending" and reply.value.status==200
                        and type(body.get("cards_pending")) is bool and type(body.get("ib_pending")) is bool):
                    code=("obligations-pending; cards-" + str(body["cards_pending"]).lower()
                          + "; ib-" + str(body["ib_pending"]).lower())
                if status=="mail_accepted" and body.get("status") in (
                        "mail_not_sent","mail_rejected","mail_unknown","group_transfer_mail_unconfirmed"):
                    code=body["status"]
                print(f"F71 reviewed transfer step {status}: HTTP {reply.value.status}; {code}.",flush=True)
                log=transport.run("docker","logs","--tail","45",transport.app(DESK),check=False)
                points=re.findall(rb"(?m)^LTM-DESKTOP-GROUP-CHECKPOINT "
                    rb"(?:haos_publisher_selection|haos_publisher_approvals|haos_peer_transport|"
                    rb"haos_version_gate|ltm2_fictional_pair_marker|storage|server|"
                    rb"haos_reviewed_card_sender|haos_card_workspace|haos_card_journal|"
                    rb"haos_card_delivery_transport)\.py:[1-9][0-9]{0,4} "
                    rb"(?:permission-denied|operation-failed)$",log.stdout+b"\n"+log.stderr)
                if points:
                    print(points[-1].decode("ascii"),flush=True)
                closure=re.findall(rb"(?m)^LTM-ADDRESSED-CLOSURE-CHECKPOINT desktop "
                    rb"(?:(?:acknowledge|surrender|release)(?: [a-z0-9_]+\.py:[1-9][0-9]{0,4}){0,4}|completed)$",
                    log.stdout+b"\n"+log.stderr)
                if closure:
                    print(closure[-1].decode("ascii"),flush=True)
                mail=re.findall(rb"(?m)^LTM-GROUP-MAIL-CHECKPOINT desktop (?:private-handoff|owner-recheck)-unconfirmed$",
                                log.stdout+b"\n"+log.stderr)
                if mail:
                    print(mail[-1].decode("ascii"),flush=True)
                log=transport.run("docker","logs","--tail","45",transport.app(PORT),timeout=10,check=False)
                site=(rb"(?:haos_card_startup|haos_card_delivery_transport|haos_card_journal|"
                      rb"haos_peer_transport|haos_account_runtime|haos_targeted_intake|"
                      rb"ltm2_fictional_pair_marker|storage|assignment_inbox|"
                      rb"account_administration)\.py:[1-9][0-9]{0,4}")
                points=re.findall(rb"(?m)^LTM-PORTAL-GROUP-CARD-CHECKPOINT "
                    +site+rb"(?: "+site+rb"){0,2}$",log.stdout+b"\n"+log.stderr)
                if points:
                    print(points[-1].decode("ascii"),flush=True)
                normal=re.findall(rb"(?m)^LTM-NORMAL-CARD-CHECKPOINT portal (?:version-marker|receive-and-recheck)"
                    rb"(?: (?:haos_|ltm2_)[a-z0-9_]+\.py:[1-9][0-9]{0,4}){0,3}$",log.stdout+b"\n"+log.stderr)
                if normal:
                    print(normal[-1].decode("ascii"),flush=True)
                raise ValueError("The installed transfer step did not return its exact status")

        if action in ("prepare","probe"):
            if action=="probe":
                phase("reviewed-probe-direct-read")
                result=transport.command(DESK,"python3","-c",_DESKTOP_OPERATOR,"8788",
                    data=json.dumps(dict(action="preview-transfer-target",administrator=administrator,
                                         publisher=publisher)).encode(),check=False,timeout=22)
                if result.returncode:
                    reason=re.findall(rb"(?m)^LTM-DESKTOP-CI /api/portal/publisher-group-intent "
                                      rb"(?:http-[1-5][0-9]{2}|request-failed)$",result.stderr or b"")
                    log=transport.run("docker","logs","--tail","45",transport.app(DESK),check=False)
                    points=re.findall(rb"(?m)^LTM-DESKTOP-GROUP-CHECKPOINT "
                        rb"(?:haos_publisher_selection|haos_publisher_approvals|haos_peer_transport|"
                        rb"haos_version_gate|ltm2_fictional_pair_marker|storage|server)\.py:[1-9][0-9]{0,4} "
                        rb"(?:permission-denied|operation-failed)$",log.stdout+b"\n"+log.stderr)
                    for item in reason[-1:]+points[-1:]:
                        print(item.decode("ascii"),flush=True)
                    raise ValueError("The exact installed read-only diagnostic did not confirm")
                if json.loads(result.stdout)!={"f71_direct_read_only":True}:
                    raise ValueError("Unexpected direct review diagnostic response")
                print("F71 mounted direct owner preview passed; checking the normal browser next.",flush=True)
            else:
                phase("reviewed-reload")
                page.reload(wait_until="domcontentloaded")
                open_admin()
            phase("reviewed-select-original")
            old=select(publisher)
            if (old.get("name"),old.get("group"),old.get("access_stage"))!=("TEST-HAOS Helene","TEST-NORD","enabled"):
                raise ValueError("The exact fictional publisher is not in the original enabled group")
            phase("reviewed-select-target")
            page.locator("[data-group-intent-target]").select_option("TEST-SYD")
            if action=="probe":
                step("[data-group-intent-review]","review_only")
                after=select(publisher)
                if any(old.get(k)!=after.get(k) for k in ("publisher_id","group","access_stage")):
                    raise ValueError("Preview changed the original publisher or access")
                return
            for selector,status in (
                ("review","review_only"),("save","intent_recorded"),("wake","intent_scope_exchanged"),
                ("ib-fence","pilot_ib_admission_fenced"),
                *((("card-account","first_card_account_confirmed"),)
                  if os.environ.get("LTM_CI_F71_CLOSED_HISTORY")=="1" else ()),
                ("card-fence","old_card_admissions_fenced"),
                ("drain","portal_readiness_recorded"),("retire","old_group_scope_retired"),("adopt","old_scope_quarantined")):
                step("[data-group-intent-"+selector+"]",status)
            old=select(publisher)
            if old.get("group_transfer_target_review")!="TEST-SYD" or old.get("access_stage")!="disabled":
                raise ValueError("Retirement unexpectedly changed group or access")
            if stock_mail and old.get("group_transfer_mail")!={"reviewed_address":True,"recipients":[]}:
                raise ValueError("The selected target did not offer normal reviewed mail")
            for selector,status in (
                ("review","target_review_only"),("save","target_review_recorded"),
                ("prepare","target_recovery_prepared")):
                step("[data-group-intent-"+selector+"]",status)
        elif action=="resume":
            # No saved page state or review permit may survive reload. A
            # fresh selected publisher shows only the already reviewed case.
            page.reload(wait_until="domcontentloaded")
            open_admin()
            saved=select(publisher)
            if (saved.get("publisher_id"),saved.get("group"),saved.get("access_stage"),
                    saved.get("group_transfer_resume_target"))!=(publisher,"TEST-NORD","disabled","TEST-SYD"):
                raise ValueError("Desktop did not restore the retired and already reviewed group transfer")
            expect(page.locator("[data-group-intent-review]")).to_be_hidden()
            expect(page.locator("[data-group-transfer-mail]")).to_be_visible(timeout=16000)
            expect(page.locator("[data-group-mail-send]")).to_be_hidden()
        elif action=="handoff":
            # Use the normal owner action only once the recipient browser is ready.
            # The earlier negative checks must not consume the code's lifetime.
            page.bring_to_front()
            if stock_mail:
                from f32_supervisor_mail import GROUP

                phase("group-mail-enter-fictional-recipient")
                # Reselecting the publisher resets the prepared UI controls.
                # Check that they still belong to the same selection instead.
                mail=page.locator("[data-group-transfer-mail]")
                expect(mail).to_be_visible(timeout=16000)
                expect(mail).to_have_attribute("data-publisher",publisher)
                mail.locator("[data-group-mail-address]").fill(GROUP)
                step("[data-group-mail-review]","group_transfer_recipient_reviewed")
                expect(page.locator("[data-group-intent-status]")).to_contain_text(GROUP)
                step("[data-group-mail-send]","mail_accepted")
            else:
                step("[data-group-intent-handoff]","reviewed_transfer_handoff_issued")
        elif action=="publish":
            # The replacement passkey was registered in another browser
            # context. Return to the visible Desktop, just as an owner would.
            page.bring_to_front()
            for selector,status in (
                ("key-offer","reviewed_staged_key_transferred"),("key-ack","pending_remap_confirmed"),
                ("prospective","side_stages_agree_not_active"),("disabled-target","disabled_target_delivered"),
                ("active-target-cards","reviewed_target_credential_published")):
                step("[data-group-intent-"+selector+"]",status)
        else:
            page.reload(wait_until="domcontentloaded")
            open_admin()
            final=select(publisher)
            if (final.get("publisher_id"),final.get("name"),final.get("group"),final.get("access_stage")) != (
                    publisher,"TEST-HAOS Helene","TEST-SYD","enabled"):
                raise ValueError("Restart did not preserve the same approved person and target group")

    return review,revoke_access,page.close,(group_action if group_change else None),(reviewed if reviewed_transfer else None)



def run_installed_journey(transport, context, staff_context, *, foreign_context=None, number="TEST-HAOS-01", shared=False, catalog=False,
                          reset_context=None, legacy_mail=False, group_change=False, transfer_context=None):
    """Drive the normal APIs behind Desktop's operator controls; no fixture credentials."""
    from secrets import token_urlsafe
    from time import monotonic, sleep
    from haos_normal_browser_journey import run_normal_browser_journey

    if type(transport) is not NormalInstalledTransport:
        raise ValueError("Exact installed normal transport is required")
    administrator = "Test!" + token_urlsafe(24) + "7"
    owned_catalog = shared and catalog and any(os.environ.get(name)=="1" for name in (
        "LTM_CI_CATALOG_V3_OWNED","LTM_CI_CATALOG_V3_SHARED_OWNED"))
    prepare = ("prepare-reset" if reset_context is not None else "prepare-owned-catalog" if owned_catalog
               else "prepare-shared" if shared else "prepare")
    packet = dict(action=prepare,
                  administrator=administrator,
                  bootstrap="ci-fictional-beta10-only",
                  number=number)
    transport.checkpoint = "normal-desktop-operator-setup"
    if reset_context is not None:
        print("F32 checkpoint: desktop-fixture-setup.",flush=True)
    result = transport.command(DESK, "python3", "-c", _DESKTOP_OPERATOR, "8788",
                               data=json.dumps(packet).encode(),timeout=90,check=False)
    if result.returncode:
        # Docker transports can forward terminal diagnostics on either stream.
        # Classify only named, fixed phases; never emit the streams or packet.
        channels = (result.stdout or b"", result.stderr or b"")
        phases = ("prepare-entered","bootstrap-login","profiles-active","origin-read-initial",
                  "origin-write-off","origin-read-off","origin-write-local","origin-read-local",
                  "origin-control-verified","publishers-saved",
                  "card-saved","boundary-saved","f32-paper-seed","f32-paper-seed-confirmed","preview-start","preview-verified",
                  "invite-acknowledged","access-enabled")
        reached = [phase for phase in phases if any(
            b"LTM-NORMAL-STAGE "+phase.encode("ascii") in channel for channel in channels)]
        labels = ("normal-test-card","fictional-bootstrap-only","initial-login","csrf",
                  "profile-activation","profile-login","portal.setup.enable","portal.setup.address","origin-policy-availability",
                  "origin-policy-mode","origin-policy-eligible","origin-policy-receipt",
                  "publisher.save","card.save","geo.boundary","invitation-preview","publisher-access")
        known = [label for label in labels if any(
            b"LTM-DESKTOP-CI "+label.encode("ascii")+b" unexpected-result" in channel
            for channel in channels)]
        mutations = re.findall(rb"LTM-NORMAL-MUTATION (enable-portal|save-portal-origin|"
                               rb"create-publisher|create-staff|create-card|save-card-boundary) "
                               rb"(http-[1-5][0-9]{2}|request-failed)",b"\n".join(channels))
        if mutations:
            known += ["/".join(item.decode("ascii") for item in mutations[-1])]
        endpoint_failures = re.findall(
            rb"(?m)^LTM-DESKTOP-CI /api/portal/"
            rb"(publisher-preview|publisher-confirm|publisher-access|origin-policy) "
            rb"(http-[1-5][0-9]{2}|request-failed)\r?$", b"\n".join(channels),
        )
        if endpoint_failures:
            known += ["/".join(item.decode("ascii") for item in endpoint_failures[-1])]
        outcomes = re.findall(rb"LTM-NORMAL-INVITATION (saved_locally|not_sent|receipt_unknown|unexpected)",
                              b"\n".join(channels))
        if outcomes:
            known += [outcomes[-1].decode("ascii")]
        faults = re.findall(rb"(?m)^(KeyError|IndexError|SyntaxError|NameError|AttributeError|TypeError|"
                            rb"AssertionError|ImportError|ModuleNotFoundError|RuntimeError|ValueError|"
                            rb"JSONDecodeError|OSError|TimeoutError)(?::|\r?$)", b"\n".join(channels))
        if faults:
            known += [faults[-1].decode("ascii")]
        print(f"Normal installed Desktop setup: exit={result.returncode}, "
              f"last={reached[-1] if reached else 'before-first-step'}, "
              f"reason={','.join(known) if known else 'unclassified'}, "
              f"stderr_present={bool(channels[1])}.",flush=True)
        if ("publisher-confirm/http-400" in known or
                "publisher-confirm/http-500" in known):
            try:
                logs = transport.run("docker","logs","--tail","45",transport.app(DESK),check=False)
                lines = re.findall(
                    rb"(?m)^LTM-INVITE-CHECKPOINT (?:type|missing-key|value)"
                    rb"(?: [a-z0-9_]+\.py:[0-9]{1,5}){1,3}\r?$",
                    (logs.stdout or b"")+b"\n"+(logs.stderr or b""),
                )
                for line in lines[-2:]:
                    print(line.decode("ascii").strip(),flush=True)
            except (OSError,ValueError,subprocess.SubprocessError):
                pass
        raise RuntimeError("The installed normal Desktop preparation did not complete")
    chosen = json.loads(result.stdout)
    if type(chosen) is not dict or set(chosen) != {"card", "publisher","staff"}:
        raise ValueError("The normal Desktop operator did not select the fictional roster and card")
    # The origin cycle intentionally replaced its private socket and CA.
    if reset_context is not None:
        print("F32 checkpoint: portal-private-origin.",flush=True)
    transport.checkpoint = "normal-portal-origin"
    response = transport.browser_bridge()

    def operator(action,publisher,**fields):
        allowed = ("statistics-review","statistics","group","proposal-review","invite",
                   "invite-foreign-shared","ib-review","reset-paper-snapshot")
        if os.environ.get("LTM_CI_REVIEWED_STATS")=="1":
            allowed += ("statistics-detail-review","statistics-detail-seed")
        supplemental = (("seed-transfer-history","read-transfer-history")
                        if os.environ.get("LTM_CI_F71_CLOSED_HISTORY")=="1" else ())
        if action not in allowed and not (transfer_context is not None
                and action in ("prepare-transfer-target",*supplemental)):
            raise ValueError("Unexpected normal Desktop browser operation")
        transport.checkpoint = "normal-operator-" + action
        packet=dict(action=action,administrator=administrator,publisher=publisher,**fields)
        try:
            raw=transport.command(DESK,"python3","-c",_DESKTOP_OPERATOR,"8788",
                                  data=json.dumps(packet).encode(),timeout=60)
        except subprocess.CalledProcessError:
            if action in ("proposal-review","ib-review"):
                result=transport.run("docker","logs","--tail","45",transport.app(DESK),check=False)
                allowed=re.compile(rb"(?m)^LTM-DESKTOP-REVIEW-CHECKPOINT [a-z0-9_]+\.py:[1-9][0-9]{0,4} (?:TimeoutError|ConnectionResetError|BrokenPipeError|ConnectionRefusedError|OperationalError|ProgrammingError|AttributeError|NameError|RuntimeError|FileNotFoundError|OSError|SSLError|InternalFailure|AccessDenied|PermissionError)$")
                reports=allowed.findall(result.stdout + b"\n" + result.stderr)
                if reports:print(reports[-1].decode("ascii"),flush=True)
                if action == "ib-review":
                    result=transport.run("docker","logs","--tail","45",transport.app(PORT),check=False)
                    allowed=re.compile(rb"(?m)^LTM-PORTAL-IB-CHECKPOINT "
                        rb"(?:open-request|live-subject|initial-witness|fictional-ib-review)"
                        rb"(?: (?:haos_|ltm2_)[a-z0-9_]+\.py:[1-9][0-9]{0,4}){1,3}$")
                    reports=allowed.findall(result.stdout + b"\n" + result.stderr)
                    if reports:print(reports[-1].decode("ascii"),flush=True)
            raise
        return json.loads(raw.stdout)

    def invitation():
        transport.checkpoint = "normal-portal-list-invitations"
        accounts = json.loads(transport.command(PORT,"python3","-m","portal.haos_invitation_handoff",
                                                "--pending").stdout)
        if (type(accounts) is not list or len(accounts) != 1
                or not re.fullmatch(r"[a-f0-9-]{36}",accounts[0])):
            raise ValueError("Expected one private normal Portal invitation")
        transport.checkpoint = "normal-portal-take-invitation"
        return json.loads(transport.command(PORT,"python3","-m","portal.haos_invitation_handoff",
                                            "--take",accounts[0]).stdout)

    if reset_context is not None:
        from haos_f32_installed_browser import run_reset_browser

        def stop_fixture_portal():
            transport.checkpoint="paper-without-portal"
            transport.run("ha","apps","stop","local_"+SLUGS[PORT],timeout=150)
            info=json.loads(transport.run("ha","apps","info","local_"+SLUGS[PORT],"--raw-json").stdout)
            if (info.get("data") or {}).get("state")!="stopped":
                raise RuntimeError("The disposable Portal is not stopped")

        run_reset_browser(transport,context,staff_context,reset_context,administrator=administrator,
            publisher=chosen["publisher"],private_response=response,take_invitation=invitation,
            paper_snapshot=lambda:operator("reset-paper-snapshot",chosen["publisher"]),
            migrate_options=transport.restart_without_legacy_mail if legacy_mail else None,
            verify_mail_budget=transport.verify_legacy_mail_fixture if legacy_mail else None,
            stop_fixture_portal=None if legacy_mail else stop_fixture_portal)
        return {"installed_legacy_mail_migration" if legacy_mail else "installed_fictional_reset":True}

    if shared:
        first_handoff = invitation()

        def invite_second():
            operator("invite", chosen["publisher"])
            return invitation()

        def run_desktop(action, **fields):
            transport.checkpoint = "normal-operator-" + action
            packet = dict(action=action, administrator=administrator)
            if action not in ("prepare-catalog-card","check-catalog-fences","check-expansion-fences"):
                packet["card"]=chosen["card"]
            if action!="prepare-catalog-card":
                packet["publisher"]=chosen["publisher"]
            packet.update(fields)
            result=transport.command(DESK,"python3","-c",_DESKTOP_OPERATOR,"8788",
                                     data=json.dumps(packet).encode(),timeout=90,check=False)
            if result.returncode:
                joined=(result.stdout or b"")+b"\n"+(result.stderr or b"")
                failures=re.findall(rb"(?m)^(?:LTM-NORMAL-CARD-ISSUE (?:not_sent|receipt_unknown|unexpected)|"
                    rb"LTM-DESKTOP-CI (?:/api/portal/card-(?:plan|preview|issue) http-[1-5][0-9]{2}"
                    rb"|(?:catalog-floor-offered|normal-test-catalog-card|catalog-paper-fences|"
                    rb"catalog-offline-paper-denied|catalog-offline-no-paper-loan|shared-operator-reviewed-group)"
                    rb" unexpected-result)|LTM-NORMAL-MUTATION (?:create-card|save-card-boundary) http-[1-5][0-9]{2})$",joined)
                phases=re.findall(rb"(?m)^LTM-NORMAL-STAGE (?:catalog-(?:wait-confirmed-capability|preview|paper-confirm-and-issue)|v3-(?:preview|paper-confirm-and-issue))$",joined)
                if phases:
                    print(phases[-1].decode("ascii"),flush=True)
                if failures:
                    print(failures[-1].decode("ascii"),flush=True)
                if action in ("issue-catalog","issue-expansion"):
                    # One bounded read of disposable logs per role. Emit
                    # only fixed source coordinates; never replay the issue.
                    labels=re.compile(rb"(?m)^LTM-NORMAL-CARD-CHECKPOINT "
                        rb"(?:desktop (?:catalog-followup|catalog-expansion)|portal (?:catalog-publication|v3-probe|v3-issue))"
                        rb"(?: (?:haos_|desktop_|ltm2_|beta_data_version)[a-z0-9_]*\.py:"
                        rb"[1-9][0-9]{0,4}){1,4}\r?$")
                    for role in (DESK,PORT):
                        try:
                            logs=transport.run("docker","logs","--tail","45",transport.app(role),timeout=10,check=False)
                            reports=labels.findall((logs.stdout or b"")+b"\n"+(logs.stderr or b""))
                            if reports:
                                print(reports[-1].decode("ascii").rstrip(),flush=True)
                        except (OSError,ValueError,subprocess.SubprocessError):
                            pass
                raise ValueError(f"Desktop {action} did not complete")
            return json.loads(result.stdout)

        def shared_receipt(*,retained=False,number=number):
            transport.checkpoint = ("normal-read-shared-retain-receipt" if retained
                                    else "normal-read-shared-return-receipt")
            extra = ("--retained",) if retained else ()
            expected = ({"card":number,"retains":1,"active":True} if retained else
                        {"card":number,"receipts":1,"completions":0})
            until = monotonic()+24
            sleep(2)
            while monotonic()<until:
                result = transport.command(DESK,"python3","-m","portal.haos_setup","card-return-receipt",
                        "--card-number",number,*extra,check=False)
                if result.returncode == 0 and json.loads(result.stdout)==expected:
                    return
                sleep(1)
            labels = re.compile(rb"(?m)^(?:LTM-RETURN-CHECKPOINT desktop"
                rb"|LTM-NORMAL-CARD-CHECKPOINT portal (?:version-marker|receive-and-recheck))"
                rb"(?: (?:haos_|desktop_|ltm2_)[a-z0-9_]+\.py:[1-9][0-9]{0,4}){1,3}$")
            for role in (DESK, PORT):
                logs = transport.run("docker", "logs", "--tail", "60", transport.app(role), check=False)
                reports = labels.findall(logs.stdout + b"\n" + logs.stderr)
                if reports:
                    print(reports[-1].decode("ascii"), flush=True)
            raise ValueError("Desktop did not confirm the shared retained cycle or return")

        from haos_normal_browser_journey import run_shared_browser_journey
        next_card = {}
        next_number = "TEST-HAOS-CATALOG-02"

        def issue_catalog_followup():
            created = run_desktop("prepare-catalog-card",number=next_number)
            if set(created)!={"card"}:
                raise ValueError("Unexpected second fictional card result")
            next_card.update(created)
            return run_desktop("issue-catalog",card=next_card["card"])

        shared_owned = catalog and os.environ.get("LTM_CI_CATALOG_V3_SHARED_OWNED")=="1"
        owned_expansion = shared_owned or catalog and os.environ.get("LTM_CI_CATALOG_V3_OWNED")=="1"
        expansion = owned_expansion or catalog and os.environ.get("LTM_CI_CATALOG_V3")=="1"
        third = {}
        third_number = "TEST-HAOS-CATALOG-03"

        def issue_catalog_expansion():
            created = run_desktop("prepare-catalog-card",number=third_number)
            if set(created)!={"card"}:
                raise ValueError("Unexpected third fictional card result")
            third.update(created)
            if shared_owned:
                return run_desktop("issue-owned-shared-expansion",card=third["card"],second_publisher=chosen["staff"])
            return run_desktop("issue-owned-expansion" if owned_expansion else "issue-expansion",card=third["card"])

        def expansion_receipt(*,sequence):
            # This dedicated scenario has one exact supported V3 loan lane;
            # startup emits a counter only after the guarded D23 commit.
            transport.checkpoint = f"normal-v3-desktop-progress-{sequence}"
            until = monotonic()+20
            while monotonic()<until:
                log = transport.run("docker","logs","--tail","150",transport.app(DESK),timeout=8,check=False)
                prefix = b"LTM-V3-OWNED-DESKTOP-ADOPTED" if owned_expansion else b"LTM-V3-CI-DESKTOP-ADOPTED"
                events = re.findall(rb"(?m)^"+prefix+rb" ([1-3])\r?$",log.stdout+b"\n"+log.stderr)
                if events==[str(i).encode() for i in range(1,sequence+1)]:
                    return
                if events and int(events[-1])>=sequence:
                    print("Installed V3 receipt order: "+",".join(v.decode("ascii") for v in events[-8:]),flush=True)
                    raise ValueError("Unexpected duplicate or out-of-order Desktop V3 confirmation")
                sleep(.2)
            print("Installed V3 last accepted receipts: "+",".join(v.decode("ascii") for v in events[-8:]),flush=True)
            raise ValueError("Desktop did not confirm the exact V3 progress")

        def invite_foreign():
            if operator("invite-foreign-shared",chosen["publisher"])!={"status":"invited"}:
                raise ValueError("The installed foreign account was not enrolled")
            return invitation()

        transport.checkpoint = "normal-shared-browser"
        result = run_shared_browser_journey(context, staff_context, private_response=response,
            first_invitation=first_handoff, invite_second=invite_second, card_number=number,
            issue=lambda:run_desktop("issue-shared",second_publisher=chosen["staff"]),
            restart=transport.restart_pair, receipt=shared_receipt,
            issue_followup=issue_catalog_followup if catalog else None,followup_number=next_number if catalog else None,
            issue_expansion=issue_catalog_expansion if expansion else None,
            expansion_number=third_number if expansion else None,
            expansion_receipt=expansion_receipt if expansion else None,
            restart_owned_expansion=owned_expansion,shared_owned_expansion=shared_owned,
            foreign_context=foreign_context,invite_foreign=invite_foreign if shared_owned else None)
        transport.checkpoint="paper-without-portal"
        transport.run("ha","apps","stop","local_"+SLUGS[PORT],timeout=150)
        if run_desktop("paper-offline")!={"paper_without_portal":True}:
            raise ValueError("The shared reservation did not keep its paper hold")
        if expansion:
            if run_desktop("check-expansion-fences",cards=[chosen["card"],next_card["card"],third["card"]])!={
                    "catalog_paper_fences":True}:
                raise ValueError("All three physical cards must remain held offline")
            result["three_paper_fences"] = True
        elif catalog:
            if run_desktop("check-catalog-fences",cards=[chosen["card"],next_card["card"]])!={"catalog_paper_fences":True}:
                raise ValueError("Both physically held cards must remain blocked offline")
            result["both_paper_fences"] = True
        return dict(result,paper_without_portal=True)

    staff_handoff=invitation()
    with_detail=os.environ.get("LTM_CI_REVIEWED_STATS")=="1" and transport.active_upgrade is None
    if with_detail and operator("statistics-detail-seed",chosen["staff"])!={"fictional_detail_seeded":True}:
        raise RuntimeError("The installed fictional trend data was not prepared")
    review=operator("statistics-detail-review" if with_detail else "statistics-review",chosen["staff"])
    from portal.content_profile import canonical
    approval = canonical(review["approval"])
    for role in (DESK,PORT):
        transport.checkpoint = "normal-statistics-review-input-" + role
        transport._save_setup_input(role,"directory-statistics-review.json",approval)
    try:
        operator("statistics",chosen["staff"])
    except subprocess.CalledProcessError:
        allowed = re.compile(rb"(?m)^LTM-DIRECTORY-(?:DESKTOP (?:selection|initial-witness|desktop-access|read-journal|commit-projection|publication-ack|deliver-projection)|PORTAL (?:open-request|live-subject|initial-witness|publication-ack|receive-projection))$")
        for role in (DESK,PORT):
            result = transport.run("docker","logs","--tail","45",transport.app(role),check=False)
            reports = allowed.findall(result.stdout + b"\n" + result.stderr)
            if reports:
                print(reports[-1].decode("ascii"),flush=True)
        raise
    from contextlib import ExitStack
    from haos_normal_browser_journey import exercise_normal_staff_views
    with ExitStack() as lifetime:
        try:
            check_other_account=lifetime.enter_context(exercise_normal_staff_views(
                staff_context,private_response=response,invitation=staff_handoff,
                publish_group=lambda:operator("group",chosen["staff"]),
                review=lambda **fields:operator("proposal-review",chosen["staff"],**fields),
                beta4=transport.active_upgrade is not None,
                coverage=review["coverage"], reviewed_detail=review.get("reviewed_detail")))
        except RuntimeError:
            allowed = re.compile(rb"(?m)^LTM-PORTAL-CHECKPOINT (?:auth\.invitation\.verify|groups\.mine) [a-z_]+\.py:[1-9][0-9]{0,4}$")
            result = transport.run("docker","logs","--tail","45",transport.app(PORT),check=False)
            reports = allowed.findall(result.stdout + b"\n" + result.stderr)
            if reports:
                print(reports[-1].decode("ascii"),flush=True)
            raise
        def issue(card_number):
            transport.checkpoint = "normal-operator-issue-card"
            if card_number != number:
                raise ValueError("Wrong test card")
            packet = dict(action="issue", administrator=administrator,card=chosen["card"],publisher=chosen["publisher"])
            try:
                result = transport.command(DESK,"python3","-c",_DESKTOP_OPERATOR,"8788",
                                           data=json.dumps(packet).encode(),timeout=60)
            except subprocess.CalledProcessError:
                allowed = re.compile(rb"(?m)^LTM-NORMAL-CARD-CHECKPOINT "
                    rb"(?:desktop (?:availability|version-settings|account-pointer|card-delivery|card-receipt)"
                    rb"|portal (?:version-marker|receive-and-recheck))"
                    rb"(?: (?:haos_|desktop_|ltm2_)[a-z0-9_]+\.py:[1-9][0-9]{0,4}){1,3}$")
                for role in (DESK,PORT):
                    logs = transport.run("docker","logs","--tail","45",transport.app(role),check=False)
                    matches = allowed.findall(logs.stdout + b"\n" + logs.stderr)
                    if matches:
                        print(matches[-1].decode("ascii"),flush=True)
                raise
            return json.loads(result.stdout)["status"]

        def last_receipt(card_number):
            transport.checkpoint = "normal-read-return-receipt"
            if card_number != number:
                raise ValueError("Wrong receipt card")
            until = monotonic()+20
            sleep(4)  # Keep the observation process out of the first receipt commit window.
            while monotonic()<until:
                result = transport.command(DESK,"python3","-m","portal.haos_setup","card-return-receipt",
                                           "--card-number",number,check=False)
                if result.returncode == 0:
                    value = json.loads(result.stdout)
                    if value == {"card":number,"receipts":1,"completions":1}:
                        return value
                sleep(1)  # Only read again. Never repeat claim, return or receipt import.
            desktop=transport.run("docker","logs","--tail","45",transport.app(DESK),check=False)
            reports=re.findall(rb"(?m)^LTM-RETURN-CHECKPOINT desktop"
                rb"(?: (?:haos_|desktop_|ltm2_)[a-z0-9_]+\.py:[1-9][0-9]{0,4}){1,3}$",
                desktop.stdout+b"\n"+desktop.stderr)
            # The normal card listener can report its own bounded return phase.
            portal=transport.run("docker","logs","--tail","45",transport.app(PORT),check=False)
            reports+=re.findall(rb"(?m)^LTM-NORMAL-CARD-CHECKPOINT portal (?:version-marker|receive-and-recheck)"
                rb"(?: (?:haos_|ltm2_)[a-z0-9_]+\.py:[1-9][0-9]{0,4}){1,3}$",
                portal.stdout+b"\n"+portal.stderr)
            for report in reports[-2:]:
                print(report.decode("ascii"),flush=True)
            raise ValueError("Desktop did not confirm the original normal return")

        review_ib = lambda **fields:operator("ib-review",chosen["publisher"],**fields)
        revoke_access = group_action = reviewed = None
        if transport.active_upgrade is None:
            review_ib, revoke_access, close_ib, group_action, reviewed = check_f71_in_installed_desktop(transport,context,
                administrator=administrator,staff=chosen["staff"],publisher=chosen["publisher"],group_change=group_change,
                reviewed_transfer=transfer_context is not None)
            lifetime.callback(close_ib)
        # Finish the cutoff and unused target-anchor setup before the
        # borrower's 60-second ordinary invitation is issued.
        if transfer_context is not None:
            if operator("prepare-transfer-target",chosen["publisher"])!={"status":"fictional_target_membership_ready"}:
                raise ValueError("The distinct fictional target did not get its normal membership")
            invitation()  # Consume only the unused fictional target anchor handoff.
        closed_history=transfer_context is not None and os.environ.get("LTM_CI_F71_CLOSED_HISTORY")=="1"
        if closed_history and operator("seed-transfer-history",chosen["publisher"])!={"f71_closed_history_seeded":True}:
            raise ValueError("The closed paper history was not created")
        operator("invite",chosen["publisher"])
        handoff=invitation()

        def take_reviewed_handoff(account):
            if transfer_context is None or not re.fullmatch(r"[a-f0-9-]{36}",account):
                raise ValueError("Unexpected reviewed transfer handoff request")
            if os.environ.get("LTM_CI_F71_MAIL_CAPTURE")=="1":
                from f32_supervisor_mail import GROUP

                transport.checkpoint="f71-group-mail-capture"
                result=transport.command(DESK,"python3","-I","/opt/distrikt/f32_supervisor_mail.py",
                    "--take-group",account,check=False,timeout=6)
                if result.returncode:
                    raise RuntimeError("The fictional mailbox did not capture the transfer message")
                value=json.loads(result.stdout)
                if (type(value) is not dict or value.keys()!={"account","code","recipient","link"}
                        or value["account"]!=account or value["recipient"]!=GROUP
                        or value["link"]!=handoff["link"] or type(value["code"]) is not str
                        or not re.fullmatch(r"[a-f0-9]{64}",value["code"])):
                    raise ValueError("The captured transfer mail did not match the reviewed fictional address")
                print("Installed F71 group mail reached the exact fictional capture inbox.",flush=True)
                return value["code"]
            # Captured directly; no printed output, argument, artifact or page URL carries the code.
            result=transport.command(PORT,"python3","-I","/opt/ltm/f71_supervisor_transfer_sink.py",
                                      "--take",account,check=False,timeout=6)
            if result.returncode:
                raise RuntimeError("The private reviewed transfer handoff is unavailable")
            value=json.loads(result.stdout)
            if (type(value) is not dict or value.keys()!={"account","code"} or value["account"]!=account
                    or type(value["code"]) is not str or not re.fullmatch(r"[a-f0-9]{64}",value["code"])):
                raise ValueError("Invalid private reviewed fixture handoff")
            return value["code"]

        try:
            result = run_normal_browser_journey(context, private_response=response, invitation=handoff,
                card_number=number, issue_card_in_desktop=issue, restart_apps=transport.restart_pair,
                read_desktop_receipt=last_receipt,review_ib=review_ib,
                check_other_account=check_other_account, beta4_before_upgrade=transport.active_upgrade is not None,
                revoke_access=revoke_access if reviewed is None else None, group_action=group_action,
                reviewed_transfer=reviewed,replacement_context=transfer_context,
                take_reviewed_handoff=take_reviewed_handoff if reviewed is not None else None,
                expired_group_mail=transfer_context is not None and os.environ.get("LTM_CI_F71_EXPIRED_MAIL")=="1",
                review_probe=transfer_context is not None and os.environ.get("LTM_CI_F71_REVIEW_PROBE")=="1",
                read_closed_history=(lambda:operator("read-transfer-history",chosen["publisher"])) if closed_history else None,
                exercise_mobile_map=os.environ.get("LTM_CI_E67_MOBILE_MAP")=="1",
                upgraded_card_startup=transport.upgraded_desktop_card_startup if transport.active_upgrade else None)
        except RuntimeError:
            if transfer_context is not None:
                logs=transport.run("docker","logs","--tail","45",transport.app(PORT),timeout=10,check=False)
                allowed=rb"(?m)^LTM-PORTAL-CHECKPOINT auth\.transfer\.(?:redeem|register) [a-z_]+\.py:[1-9][0-9]{0,4}$"
                reports=re.findall(allowed,logs.stdout+b"\n"+logs.stderr)
                if reports:
                    print(reports[-1].decode("ascii"),flush=True)
            raise
        if closed_history or result == {"f71_owner_preview_only":True}:
            return result


    if os.environ.get("LTM_CI_ORIGIN_RESTART") == "1":
        if transport.active_upgrade is not None or shared or catalog or reviewed is not None:
            raise RuntimeError("The origin restart requires the dedicated disposable normal journey")
        identity = transport.paired_credential()
        base = {"administrator":administrator,"card":chosen["card"]}

        def origin_operation(action, **fields):
            out = transport.command(DESK,"python3","-c",_DESKTOP_OPERATOR,"8788",timeout=40,
                data=json.dumps(dict(base,action=action,**fields)).encode())
            return json.loads(out.stdout)

        transport.checkpoint = "origin-close-from-installed-desktop"
        adopting = os.environ.get("LTM_CI_ORIGIN_ADOPTION") == "1"
        stopped = origin_operation("origin-adopt" if adopting else "origin-close")
        generation = stopped.get("closed_generation")
        if type(generation) is not int or generation<1:
            raise RuntimeError("No confirmed fictional listener closure")
        transport.checkpoint = "origin-restart-apps-while-closed"
        # Do not use restart_pair(): it expects Portal's browser listener up.
        if adopting:
            transport.checkpoint = "origin-remove-legacy-option"
            for role, options in transport._fictional_adoption_options.items():
                transport.options(role,options)
            print("Supervisor accepted both configurations without the already stored pairing inputs.",flush=True)
        transport.checkpoint = "origin-restart-portal-while-closed"
        transport.restart(PORT)
        transport.await_result(PORT,_PORTAL_PEER_HEALTH,seconds=40)
        transport.restart(DESK)
        transport.await_result(DESK,_DESKTOP_HTTP_READY,transport.versions[DESK],seconds=45)
        if adopting:
            transport.checkpoint = "origin-verify-legacy-options-absent"
            # Only inspect option names in the disposable Supervisor fixture.
            for role in (DESK,PORT):
                excluded = transport._retired_pairing_options | (
                    {"paired_local_origin"} if role == PORT else {"version_setup_key"})
                transport.run("docker","exec","--user","0:0",transport.app(role),"python3","-c",
                    "import json,sys;from pathlib import Path;"
                    "options=json.loads(Path('/data/options.json').read_bytes());"
                    "assert not set(sys.argv[1:])&options.keys() and options.get('public_beta_login') is not True",
                    *sorted(excluded))
            transport.checkpoint = "origin-verify-persisted-witness"
            transport.await_result(DESK,VERSION_READY,seconds=30)
        if (transport.paired_credential()!=identity
                or origin_operation("origin-still-closed",generation=generation)!={"still_off":True}):
            raise RuntimeError("Origin restart did not preserve the paired installation and closed mode")
        print("Installed Desktop switched Portal access off; both restarted with the same pairing, no public mode and unchanged card.",flush=True)
        if adopting:
            if origin_operation("origin-reopen",generation=generation)!={"local_only":True}:
                raise RuntimeError("Private adopted Portal did not reopen on an explicit Desktop action")
            transport.browser_bridge()
            if origin_operation("origin-close")!={"closed_generation":generation+2}:
                raise RuntimeError("The adopted private Portal could not be closed again")
            print("Installed Portal stayed off without its legacy local option, then Desktop reopened only private access and closed it again.",flush=True)

    # Finish on the already upgraded disposable Desktop, with Portal stopped.
    transport.checkpoint="paper-without-portal"
    transport.run("ha","apps","stop","local_"+SLUGS[PORT],timeout=150)
    stopped=json.loads(transport.run("ha","apps","info","local_"+SLUGS[PORT],"--raw-json").stdout)
    if (stopped.get("data") or {}).get("state") != "stopped":
        raise RuntimeError("The disposable Portal is not stopped")
    paper=transport.command(DESK,"python3","-c",_DESKTOP_OPERATOR,"8788",timeout=60,
        data=json.dumps(dict(action="paper-offline",administrator=administrator,
                             card=chosen["card"],publisher=chosen["publisher"])).encode())
    if json.loads(paper.stdout)!={"paper_without_portal":True}:
        raise RuntimeError("The installed Desktop did not verify paper offline")
    return dict(result,paper_without_portal=True)


def _require_catalog_result(result, *, expansion):
    """Accept only the exact scenario's independently checked conclusions."""
    if expansion:
        expected = {"v3_third_return_verified","v3_other_two_still_available",
                    "three_paper_fences","paper_without_portal"}
    else:
        expected = {"both_saw_offer","one_loan","same_passkey","shared_return",
                    "paper_without_portal","catalog_both_returned","both_paper_fences"}
    if type(result) is not dict or set(result)!=expected or any(result[key] is not True for key in expected):
        raise RuntimeError("The installed catalog result did not match its selected scenario")


def _card_startup_observation(result):
    if result.returncode:
        return "unknown"
    states = {
        "Begge kortlagres startversion er bekræftet. Kort synkroniseres ikke endnu.".encode(): "verified",
        "Kortlagrenes startversion kunne ikke bekræftes. Login fortsætter.".encode(): "unverified",
    }
    # Match whole lines; never emit the surrounding container logs.
    outcomes = {states[line] for stream in (result.stdout, result.stderr)
                for line in (stream or b"").splitlines() if line in states}
    return next(iter(outcomes)) if len(outcomes) == 1 else "unknown"


def _safe_journey_checkpoint(checkpoint):
    # Diagnostics consume only reviewed static phase names. Never surface
    # exceptions, route bodies, provider settings or identities here.
    exact = {"normal-desktop-operator-setup","normal-portal-list-invitations",
             "normal-portal-take-invitation","normal-portal-origin",
             "normal-playwright-launch","normal-browser-contexts","normal-shared-browser",
             "normal-catalog-result-v2","normal-catalog-result-v3","paper-without-portal",
             "f71-desktop-reviewed-probe-direct-read","f71-desktop-reviewed-reload",
             "f71-desktop-reviewed-select-original","f71-desktop-reviewed-select-target"}
    operator = {"invite","issue","issue-shared","issue-catalog","issue-expansion",
                "prepare-catalog-card","check-catalog-fences","check-expansion-fences","paper-offline",
                "prepare-transfer-target","seed-transfer-history","read-transfer-history"}
    exact.update("f71-desktop-reviewed-"+stage for stage in (
        "review_only","intent_recorded","intent_scope_exchanged","pilot_ib_admission_fenced",
        "first_card_account_confirmed","old_card_admissions_fenced","portal_readiness_recorded",
        "old_group_scope_retired","old_scope_quarantined",
        "target_review_only","target_review_recorded","target_recovery_prepared","reviewed_transfer_handoff_issued",
        "group_transfer_recipient_reviewed","mail_accepted",
        "reviewed_staged_key_transferred","pending_remap_confirmed","side_stages_agree_not_active",
        "disabled_target_delivered","reviewed_target_credential_published"))
    checkpoint = checkpoint if type(checkpoint) is str else ""
    return (checkpoint if checkpoint in exact or checkpoint in
            {"normal-operator-"+action for action in operator} or checkpoint in
            {"normal-v3-desktop-progress-"+str(i) for i in (1,2,3)} else "other")



def main():
    import os
    from pathlib import Path
    import sys
    from playwright.sync_api import sync_playwright

    if len(sys.argv) != 6 or sys.argv[-1] not in ("--normal-journey","--shared-group-journey","--catalog-journey",
                                                   "--active-beta4-upgrade"):
        raise SystemExit(64)
    outer, revision, work, operator_backup_sha256, mode = sys.argv[1:]
    catalog = mode == "--catalog-journey"
    shared = mode == "--shared-group-journey" or catalog
    upgrade = mode == "--active-beta4-upgrade"
    reset = os.environ.get("LTM_F32_NO_NETWORK_MAIL") == "1"
    first_pairing = mode == "--normal-journey" and os.environ.get("LTM_CI_F31_FIRST_PAIRING") == "1"
    legacy_mail = os.environ.get("LTM_CI_LEGACY_MAIL_MIGRATION") == "1"
    group_change = os.environ.get("LTM_CI_F71_GROUP_CHANGE") == "1"
    reviewed_transfer=os.environ.get("LTM_CI_F71_REVIEWED_TRANSFER")=="1"
    if reviewed_transfer and (mode!="--normal-journey" or reset or legacy_mail or group_change):
        raise SystemExit("F71 reviewed transfer requires its dedicated private normal fixture")
    if group_change and (mode != "--normal-journey" or reset or legacy_mail):
        raise SystemExit("F71 group change is only permitted in its separate private normal rehearsal")
    if (reset and mode != "--normal-journey") or (legacy_mail and not reset):
        raise SystemExit("F32 is only permitted in the private normal Supervisor rehearsal")
    folder = Path(work)
    if (folder.name != "normal-witness" or not folder.is_absolute()
            or folder.is_symlink() or folder.stat().st_mode & 0o077):
        raise SystemExit("Expected private disposable normal-witness inputs")
    active_upgrade = None
    if upgrade:
        from haos_active_beta4_signal import await_cutover
        candidate = os.environ.get("LTM_ACTIVE_BETA4_SUCCESSOR", "")
        active_upgrade = lambda: await_cutover(folder, candidate)
    transport = NormalInstalledTransport(outer, expected_revision=revision,
        operator_backup_sha256=operator_backup_sha256, active_upgrade=active_upgrade, first_pairing=first_pairing)
    with (folder/"operator.json").open("rb") as source:
        setup = json.loads(source.read(2049))
    with (folder/"ca.crt").open("rb") as source:
        ca = source.read(4097)
    roles = {DESK, PORT, "provisioner"}
    if (len(ca)>4096 or type(setup) is not dict or set(setup)!={"account","cards","directory"}
            or any(type(values) is not dict or set(values) != roles for values in setup.values())):
        raise SystemExit("Invalid normal witness inputs")
    all_tokens = [value for channel in setup.values() for value in channel.values()]
    if (any(type(value) is not str or not re.fullmatch(r"[A-Za-z0-9_-]{43}",value)
            for value in all_tokens) or len(set(all_tokens)) != 9):
        raise SystemExit("Normal witness roles must be isolated across all three channels")
    try:
        transport.configure_pair(setup["account"],setup["cards"],setup["directory"],ca,catalog=catalog,
                                 legacy_mail=legacy_mail,first_pairing=first_pairing)
        if first_pairing:
            return
    except Exception:
        print(f"Normal installed setup stopped at: {transport.checkpoint}.", flush=True)
        raise
    try:
        transport.checkpoint = "normal-playwright-launch"
        with sync_playwright() as pw:
            browser = pw.chromium.launch(executable_path=os.environ.get("PORTAL_SHELL_CHROMIUM"),
                args=["--disable-background-networking","--host-resolver-rules=MAP * ~NOTFOUND"])
            transport.checkpoint = "normal-browser-contexts"
            with browser.new_context(service_workers="block") as context, \
                 browser.new_context(service_workers="block") as staff_context:
                if reset:
                    with browser.new_context(service_workers="block") as replacement:
                        result = run_installed_journey(transport,context,staff_context,reset_context=replacement,
                                                       legacy_mail=legacy_mail)
                elif reviewed_transfer:
                    with browser.new_context(service_workers="block") as replacement:
                        result=run_installed_journey(transport,context,staff_context,transfer_context=replacement)
                elif catalog and os.environ.get("LTM_CI_CATALOG_V3_SHARED_OWNED")=="1":
                    with browser.new_context(service_workers="block") as foreign_context:
                        result = run_installed_journey(transport,context,staff_context,foreign_context=foreign_context,
                                                       shared=shared,catalog=catalog)
                else:
                    result = run_installed_journey(transport,context,staff_context,shared=shared,catalog=catalog,
                                                   group_change=group_change)
            browser.close()
    except Exception:
        print(f"Normal installed journey stopped at: {_safe_journey_checkpoint(transport.checkpoint)}.", flush=True)
        raise
    if legacy_mail:
        if result != {"installed_legacy_mail_migration":True}:
            raise RuntimeError("The installed legacy mail migration did not complete")
        print("Installed Desktop adopted legacy fictional mail without sending, retained reviewed mode after options removal and Desktop-only restart, and sent exactly one simulated invitation.")
        return
    if reset:
        if result != {"installed_fictional_reset":True}:
            raise RuntimeError("The installed F32 reset journey did not complete")
        print("Installed F32 reset rejected the old fictional passkey and code, registered a new key and preserved Desktop paper records.")
        return
    if reviewed_transfer and os.environ.get("LTM_CI_F71_REVIEW_PROBE")=="1":
        if result != {"f71_owner_preview_only":True}:
            raise RuntimeError("The diagnostic review-only fixture did not finish")
        print("Installed F71 owner preview passed only; no transfer was requested.",flush=True)
        return
    if catalog:
        expansion = any(os.environ.get(name)=="1" for name in ("LTM_CI_CATALOG_V3","LTM_CI_CATALOG_V3_OWNED","LTM_CI_CATALOG_V3_SHARED_OWNED"))
        transport.checkpoint = "normal-catalog-result-v3" if expansion else "normal-catalog-result-v2"
        try:
            _require_catalog_result(result,expansion=expansion)
        except RuntimeError:
            print(f"Normal installed journey stopped at: {_safe_journey_checkpoint(transport.checkpoint)}.",
                  flush=True)
            raise
        if expansion:
            print("Installed fictional Desktop and Portal verified the third-card return, the other two available, "
                  "and three offline paper holds.")
        else:
            print("Installed fictional Desktop and Portal confirmed both exact returns and both offline paper holds.")
        return
    if shared:
        if result != {"both_saw_offer":True,"one_loan":True,"same_passkey":True,
                      "shared_return":True,"paper_without_portal":True}:
            raise RuntimeError("The installed shared journey did not complete")
        print("Two fictional passkeys saw one shared card; only one claim persisted. "
              "Both apps restarted and Desktop verified the return and paper hold.")
        return
    expected = {"same_passkey":True,"claim":True,"reviewed_return":True,"desktop_receipts":1,"fictional_ib":True,
                "other_account_denied":True,"repeat_claim_unavailable":True,"paper_without_portal":True}
    if group_change:
        expected["f71_group_change_denied_after_restart"] = True
    if reviewed_transfer:
        expected["f71_reviewed_transfer"]={"old_key_denied":True,"old_session_denied":True,"handoff_one_use":True,
            "no_early_login":True,"new_key_after_both_restarts":True,"same_desktop_publisher_target_group":True,
            "return_history_preserved":True}
    closed_history=reviewed_transfer and os.environ.get("LTM_CI_F71_CLOSED_HISTORY")=="1"
    if closed_history:
        expected={"f71_reviewed_transfer":expected["f71_reviewed_transfer"],"closed_paper_history":True}
    if result != expected:
        raise RuntimeError("The installed normal journey did not complete")
    if reviewed_transfer:
        if re.fullmatch(r"[a-f0-9]{40}",revision) is None:
            raise RuntimeError("The installed transfer result has no exact candidate revision")
        schema=("ltm-f71-installed-reviewed-transfer-closed-paper-v1" if closed_history
                else "ltm-f71-installed-reviewed-transfer-v1")
        captured=os.environ.get("LTM_CI_F71_MAIL_CAPTURE")=="1"
        if captured:
            schema="ltm-f71-installed-reviewed-transfer-stock-mail-v1"
        evidence={"schema":schema,"fictional":True,"revision":revision,"verified":result["f71_reviewed_transfer"]}
        if captured:
            evidence["verified"]["reviewed_stock_mail_captured"]=True
        path=folder/"f71-reviewed-transfer-result.json"
        with os.fdopen(os.open(path,os.O_CREAT|os.O_EXCL|os.O_WRONLY|os.O_NOFOLLOW,0o600),"w") as output:
            json.dump(evidence,output,sort_keys=True,separators=(",",":"))
        if closed_history:
            print("Installed F71 transfer verified the replacement after both restarts and preserved prior closed paper history.",flush=True)
            return
        print("Installed F71 reviewed transfer verified the new key after both restarts and retained return history.",
              flush=True)
    if upgrade:
        print("Active fictional Beta 4 loan survived the verified candidate upgrade with the same passkey and one Desktop return.")
    else:
        print("Normal installed Portal used the same key after restart and Desktop recorded exactly one return.")
    print("Normal installed check passed for wrong account, repeat reservation and guarded paper loans with Portal stopped.")


if __name__ == "__main__":
    try:
        main()
    except Exception as error:
        raise SystemExit(f"Normal installed Supervisor check stopped: {type(error).__name__}.") from None
