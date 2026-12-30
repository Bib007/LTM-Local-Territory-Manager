"""One-shot private CI launcher; understands only the exact frozen fake input."""
from contextlib import closing, contextmanager, ExitStack
from hashlib import sha256
from ipaddress import ip_address, ip_network
import json
import os
import re
from pathlib import Path
import signal
import stat
import subprocess
import sys
import threading

BETA10 = "188bc0d6fe06d0f57c3c76773da1f2433ae828c5"
VERSION = "2.0.0-beta.1"
TRACK = "distrikt-beta"
STAGE = Path(__file__).resolve().parent
RECEIPT = "fictional-beta10-proof.json"
FRESH_PROFILE = "ltm-2.0-beta-fictional"
FRESH_STAGE = "fresh-fictional-profile"
PAIRED_EXISTING_STAGE = "paired-existing-fictional-profile"
FRESH_MARK = {"profile": FRESH_PROFILE, "schema": 1}
NORMAL_EMPTY_MARK = {"profile": FRESH_PROFILE, "schema": 1, "origin": "empty-normal-beta"}


def normal_empty_profile(volume):
    """Select a genuinely empty Beta volume, never an unproved migration."""
    if not stat.S_ISDIR(volume.lstat().st_mode):
        raise ValueError("The private volume must be a real directory")
    entries = {entry.name for entry in volume.iterdir()}
    if entries <= {"options.json"}:
        return True
    # Paths and marker are checked again as the fixed runtime owner before
    # any access to the profile; old layouts must take their existing path.
    return (FRESH_PROFILE in entries
            and entries <= {"options.json", FRESH_PROFILE, "ltm-deployment"})


def normal_empty_password(options):
    password = options.get("password")
    if type(password) is not str or not 12 <= len(password) <= 1024:
        raise ValueError("Set the Desktop Beta password in HAOS (12 characters or more)")
    return password

UID = GID = 10002


def inspect(path, *, folder=False):
    mode = path.lstat()
    correct = stat.S_ISDIR(mode.st_mode) if folder else stat.S_ISREG(mode.st_mode) and mode.st_nlink == 1
    if not correct or mode.st_uid != os.getuid() or mode.st_mode & 0o077:
        raise ValueError("Owned private fictional rehearsal files are required")


def inventory(root):
    inspect(root, folder=True)
    found = {}
    for entry in root.iterdir():
        inspect(entry)
        with entry.open("rb") as stream:
            found[entry.name] = sha256(stream.read()).hexdigest()
    return found


def approved_profile(volume, revision, *, consume=True):
    # Reject any missing receipt, wrong candidate, dirty input, or unverified
    # historical backup before importing/initializing Store or acquiring a lock.
    # This local attestation is CI scaffolding, not production admission.
    if not stat.S_ISDIR(volume.lstat().st_mode):
        raise ValueError("The private volume must be a real directory")
    receipt_file = volume / RECEIPT
    backup = volume / "fictional-beta10-backup.zip"
    inspect(receipt_file)
    inspect(backup)
    receipt = json.loads(receipt_file.read_text())
    root = volume / TRACK
    if (set(receipt) != {"private_fictional", "source", "candidate", "profile", "backup_sha256", "rollback"}
            or receipt["private_fictional"] is not True or receipt["rollback"] != "beta10-identical-record-digest"
            or receipt["source"] != BETA10 or receipt["candidate"] != revision
            or sha256(backup.read_bytes()).hexdigest() != receipt["backup_sha256"]
            or inventory(root) != receipt["profile"]):
        raise ValueError("The private upgrade/rollback proof is missing or no longer exact")
    # Consume before launching. A real retry requires a freshly verified copy.
    if consume:
        receipt_file.unlink()
    return root


def _write_once(path, payload):
    """Private fsynced activation; never replace an existing admission."""
    fd = os.open(path,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600)
    with os.fdopen(fd,"wb") as target:
        target.write(payload)
        target.flush()
        os.fsync(target.fileno())
    parent = os.open(path.parent,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW)
    try:
        os.fsync(parent)
    finally:
        os.close(parent)


_NORMAL_PREVIOUS_PROFILE_ADMISSIONS = {
    # The published Beta 12 preparation used this exact source tree.
    "2.0.0-beta.13": ("8fe2157002799452d608603c3bc0ea5ce72d30cb",),
    "2.0.0-beta.14": ("8fe2157002799452d608603c3bc0ea5ce72d30cb",
                      "cca068092e423dfb159569427cb2dff742f860e1"),
    "2.0.0-beta.15": ("8fe2157002799452d608603c3bc0ea5ce72d30cb",
                      "cca068092e423dfb159569427cb2dff742f860e1",
                      "00ed12ad0ca11febaa4dbb14a013695bbf4ad6d7"),
    "2.0.0-beta.16": ("8fe2157002799452d608603c3bc0ea5ce72d30cb",
                      "cca068092e423dfb159569427cb2dff742f860e1",
                      "00ed12ad0ca11febaa4dbb14a013695bbf4ad6d7",
                      "7ec35ce9450ed748133bffc5da91b3bd2e16deef"),
    "2.0.0-beta.17": ("8fe2157002799452d608603c3bc0ea5ce72d30cb",
                      "cca068092e423dfb159569427cb2dff742f860e1",
                      "00ed12ad0ca11febaa4dbb14a013695bbf4ad6d7",
                      "7ec35ce9450ed748133bffc5da91b3bd2e16deef",
                      "d4d3a69403ce9dbc2ee34abc04da40d912875138"),
    "2.0.0-beta.18": ("8fe2157002799452d608603c3bc0ea5ce72d30cb",
                      "cca068092e423dfb159569427cb2dff742f860e1",
                      "00ed12ad0ca11febaa4dbb14a013695bbf4ad6d7",
                      "7ec35ce9450ed748133bffc5da91b3bd2e16deef",
                      "d4d3a69403ce9dbc2ee34abc04da40d912875138",
                      "dc2deb9d3da946d10e88af59593330013a187063"),
}


def paired_existing_profile(volume, revision, *, normal_version=None):
    """Reopen a witnessed fictional profile or an explicitly supported previous admission."""
    from secrets import token_hex

    if not re.fullmatch(r"[a-f0-9]{40}",revision):
        raise ValueError("An exact candidate is required")
    root, deployment = volume/TRACK, volume/"ltm-deployment"
    inspect(root,folder=True)
    inspect(deployment,folder=True)
    backup, activation = volume/"fictional-beta10-backup.zip", deployment/"paired-existing-profile.json"
    sentinel = root/".ltm-beta1-fictional-profile"
    inspect(backup)
    with backup.open("rb") as stream:
        backup_sha = hashlib_file(stream)
    expected = {"profile":TRACK,"source":BETA10,"candidate":revision,"backup_sha256":backup_sha}
    if not os.path.lexists(activation):
        if os.path.lexists(sentinel):
            raise ValueError("An earlier paired admission is incomplete")
        if approved_profile(volume,revision,consume=False) != root:
            raise ValueError("Unexpected Beta profile")
        identity = token_hex(32)
        _write_once(sentinel,(identity+"\n").encode("ascii"))
        _write_once(activation,json.dumps(dict(expected,profile_identity=identity),
                                           sort_keys=True).encode("ascii"))
        (volume/RECEIPT).unlink()
    inspect(activation)
    inspect(sentinel)
    with activation.open("rb") as source:
        raw = source.read(2049)
    with sentinel.open("rb") as source:
        marker = source.read(66)
    saved = json.loads(raw)
    previous = _NORMAL_PREVIOUS_PROFILE_ADMISSIONS.get(normal_version,())
    candidates = (expected, *(dict(expected,candidate=revision) for revision in previous))
    if (len(raw)>2048 or type(saved) is not dict or saved.keys()!=expected.keys()|{"profile_identity"}
            or not any(all(saved[k]==v for k,v in allowed.items()) for allowed in candidates)
            or not re.fullmatch(r"[a-f0-9]{64}\n",marker.decode("ascii"))
            or saved["profile_identity"]!=marker.decode("ascii").strip()):
        raise ValueError("The exact existing fictional Beta admission could not be verified")
    return root


def hashlib_file(stream):
    digest = sha256()
    for chunk in iter(lambda:stream.read(1024*1024),b""):
        digest.update(chunk)
    return digest.hexdigest()


def run_existing_channel_fixture(capsule, action, **data):
    """Use only the separate fictional peer journal, never the upgraded profile."""
    if (os.environ.get("LTM_PRIVATE_PAIR_CANDIDATE") != "1"
            or Path(capsule).name != "ltm-desktop-peer-fictional-beta1"):
        raise ValueError("An explicit existing-channel fixture build and capsule are required")
    inspect(Path(capsule), folder=True)
    from scripts.ltm2_haos_peer_bridge import desktop_first_offer, desktop_return_poll
    operations = {"offer": desktop_first_offer, "return": desktop_return_poll}
    if action not in operations:
        raise ValueError("Unknown private Desktop action")
    return operations[action](capsule, channel=True, **data)



@contextmanager
def serve_desktop_scope_queries(answer,ready,lock,*,interval=1,after_answer=None):
    """Bounded local worker for an explicitly paired Desktop, not a login itself."""
    if (type(interval) not in (int,float) or not 0 < interval <= 5
            or (after_answer is not None and not callable(after_answer))):
        raise ValueError("Invalid account-scope worker interval")
    from concurrent.futures import ThreadPoolExecutor

    stop = threading.Event()

    def follow():
        try:
            after_answer()
        except (OSError,ValueError,RuntimeError):
            # A different verified card operation may already own the
            # private card socket. Never block or retry the account lookup.
            pass

    def work(card_worker):
        pending = None
        newer_verified_answer = False
        while not stop.wait(interval):
            held = False
            eligible = False
            try:
                eligible = ready()
                if eligible and lock.acquire(blocking=False):
                    held = True
                    # The paired Portal claims a single live request or declines.
                    # Never persist an answer, and never retry a prior request.
                    result = answer()
                    lock.release()
                    held = False
                    if result == "verified":
                        newer_verified_answer = True
            except (OSError,ValueError,RuntimeError):
                if stop.wait(interval):
                    return
            finally:
                if held:
                    lock.release()
            if (card_worker is not None and newer_verified_answer and not stop.is_set()
                    and eligible and (pending is None or pending.done())):
                # Coalesce a newer verified answer while the previous card
                # worker finishes. The new task reads fresh evidence, never
                # replays the prior account lookup or a browser mutation.
                newer_verified_answer = False
                pending = card_worker.submit(follow)

    with ExitStack() as tasks:
        card_worker = (tasks.enter_context(ThreadPoolExecutor(max_workers=1,thread_name_prefix="ltm-card-read"))
                       if after_answer is not None else None)
        thread = threading.Thread(target=work,args=(card_worker,),daemon=True,name="ltm-desktop-account-scope")
        thread.start()
        try:
            yield
        finally:
            stop.set()
            thread.join(timeout=8)


def background_portal_contact_allowed(store):
    """An explicit pause survives restart; do not rewrite older HA setups."""
    with store.lock:
        return (store.get("settings", "config") or {}).get("portal_opt_in") is not False


@contextmanager
def start_peer_contact(probe, lock, *, delays=(0, 1, 2, 4, 8), confirmed=None, allowed=lambda: True):
    """Allow a provisioned Desktop to find a Portal that boots later.

    The explicit authenticated HELLO remains a contact observation only.
    No successful result is injected into an administrator session or used
    as authority for journal writes.
    """
    stop = threading.Event()

    def work():
        for delay in delays:
            if stop.wait(delay):
                return
            if not lock.acquire(blocking=False):
                continue
            try:
                if not allowed():
                    continue
                observation = probe()
            except OSError:
                continue
            finally:
                lock.release()
            if observation == "fixture_quarantined":
                if confirmed is not None and not stop.is_set():
                    confirmed()
                return

    thread = threading.Thread(target=work, daemon=True, name="fictional-beta-peer-contact")
    thread.start()
    try:
        yield
    finally:
        stop.set()
        thread.join(timeout=12)


def _pc_bind():
    # Resolve the app's own narrow Supervisor network identity, never a
    # browser-supplied host, the public interface or a wildcard.
    from scripts.ltm2_haos_peer_bridge import _address, CHANNEL_DESKTOP
    return _address(CHANNEL_DESKTOP)


def _supervisor_options(volume):
    try:
        fd = os.open(volume / "options.json", os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    except FileNotFoundError:
        return {}
    with os.fdopen(fd, "rb") as file:
        info = os.fstat(file.fileno())
        if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or info.st_mode & 0o022:
            raise ValueError("Invalid owned Supervisor options")
        raw = file.read(4097)
    if len(raw) > 4096:
        raise ValueError("Invalid owned Supervisor options")
    options = json.loads(raw)
    if type(options) is not dict:
        raise ValueError("Invalid owned Supervisor options")
    return options


def pc_listener(volume, *, options=None):
    """Retain the old explicit LAN host, with its stored Beta credentials."""
    # The explicitly loopback-only CI image has no browser opt-in and
    # never requests Supervisor's private options file (written 0600).
    # All other builds retain the strict options-file validation below.
    if (STAGE / "supervisor-loopback-only").is_file() or os.environ.get("LTM_PRIVATE_PAIR_CANDIDATE") != "1":
        return "127.0.0.1", "127.0.0.1"
    if options is None:
        options = _supervisor_options(volume)
    enabled = options.get("private_pc_browser", False)
    if type(enabled) is not bool:
        raise ValueError("PC rehearsal requires a Supervisor boolean")
    if not enabled:
        return "127.0.0.1", "127.0.0.1"
    host = options.get("access_host")
    if type(host) is not str or len(host) > 253:
        raise ValueError("An existing LAN host is required")
    try:
        address = ip_address(host)
    except ValueError:
        if not re.fullmatch(r"(?:[a-zA-Z0-9](?:[a-zA-Z0-9-]{0,61}[a-zA-Z0-9])?\.)+local", host):
            raise ValueError("Use the existing local HA host") from None
    else:
        if address.version != 4 or not any(address in ip_network(net) for net in
                ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16")):
            raise ValueError("Use the existing private HA IPv4 address")
    bind = _pc_bind()
    return bind, host.lower()



def verify_ci_restart(root, revision):
    """The immutable CI-only variant admits a fresh witnessed launch."""
    from cryptography.exceptions import InvalidSignature
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
    from haos_cold_restart_proof import BootChallenge, read_restart_signature

    config = json.loads((STAGE / "ci-restart.json").read_text(encoding="ascii"))
    key = Ed25519PublicKey.from_public_bytes(bytes.fromhex(config["public_key"]))
    def observe():
        return {"guard_revision": 2, "profile": "fictional-cold-restart", "files": inventory(root)}
    boot = BootChallenge(revision, config["run"], observe())
    print("fictional_ci_restart_challenge " + boot.message().hex(), flush=True)
    response = read_restart_signature(sys.stdin.fileno(), deadline=boot._deadline)
    if response is None:
        raise ValueError("No current fictional authorization")
    try:
        boot.authorize(key, response, current_state=observe())
    except InvalidSignature:
        raise ValueError("Incorrect fictional authorization") from None
    print("fictional_ci_restart_authorized", flush=True)

def _paired_import_root():
    # The shipped launcher uses Python -I, so it never honors PYTHONPATH.
    # Load only the immutable packaged modules beside this launch file.
    if os.environ.get("LTM_PRIVATE_PAIR_CANDIDATE") == "1":
        root = str(STAGE)
        if root not in sys.path:
            sys.path.insert(0, root)


def _prepare_fresh_boot(volume):
    """Create only the dedicated fictional directory; never inspect Beta10."""
    os.umask(0o077)
    if os.geteuid() != 0 or not stat.S_ISDIR(volume.lstat().st_mode):
        raise ValueError("The fictional package requires the app-owned Supervisor volume")
    options = _supervisor_options(volume)
    if options.get("congregation_peer_transport") is True:
        _paired_import_root()
        from portal.haos_pair_setup import prepare_card_workspace, prepare_directory, prepare_owned_card_dirs
        prepare_directory(volume / "ltm-deployment", UID)
        prepare_owned_card_dirs("desktop")
        prepare_card_workspace("desktop")
    base = volume / FRESH_PROFILE
    try:
        base.mkdir(mode=0o700)
    except FileExistsError:
        pass
    else:
        os.chown(base, UID, GID, follow_symlinks=False)
    info = base.lstat()
    if (not stat.S_ISDIR(info.st_mode) or (info.st_uid, info.st_gid) != (UID, GID)
            or info.st_mode & 0o077):
        raise ValueError("The existing fictional workspace is not an owned directory")
    os.setgroups([])
    os.setgid(GID)
    os.setuid(UID)
    if os.geteuid() != UID or os.getegid() != GID or os.getgroups():
        raise ValueError("Desktop must run without root or supplementary groups")
    return options


def _prepare_paired_existing_boot(volume):
    os.umask(0o077)
    if os.geteuid()!=0 or not stat.S_ISDIR(volume.lstat().st_mode):
        raise ValueError("The paired test requires its own Supervisor volume")
    options = _supervisor_options(volume)
    if options.get("congregation_peer_transport") is not True:
        raise ValueError("Enable the normal paired runtime in the fictional test configuration")
    _paired_import_root()
    from portal.haos_pair_setup import prepare_card_workspace, prepare_directory, prepare_owned_card_dirs
    prepare_directory(volume/"ltm-deployment",UID)
    prepare_owned_card_dirs("desktop")
    prepare_card_workspace("desktop")
    os.setgroups([])
    os.setgid(GID)
    os.setuid(UID)
    if os.geteuid()!=UID or os.getegid()!=GID or os.getgroups():
        raise ValueError("Desktop must run without root or supplementary groups")
    return options


@contextmanager
def _fresh_workspace(volume, store_factory, lock_factory, *, paired=False, normal_empty=False):
    """An explicit 2.0 fictional profile, independent of the legacy app state."""
    base = volume / FRESH_PROFILE
    inspect(base, folder=True)
    workspace = base / "workspace"
    profile = base / "profile.json"
    marker = NORMAL_EMPTY_MARK if normal_empty else FRESH_MARK
    with ExitStack() as lifetime:
        lock_path = base / "startup.lock"
        if os.path.lexists(lock_path):
            inspect(lock_path)
        lock = lock_factory(lock_path)
        if lock is None:
            raise ValueError("The fictional workspace is already open")
        lifetime.enter_context(closing(lock))
        if not os.path.lexists(workspace) and not os.path.lexists(profile):
            if paired:
                raise ValueError("The paired fictional workspace must be provisioned offline")
            if {entry.name for entry in base.iterdir()} != {"startup.lock"}:
                raise ValueError("Unexpected content; no fictional profile opened")
            workspace.mkdir(mode=0o700)
            new = True
        else:
            inspect(workspace, folder=True)
            inspect(profile)
            if json.loads(profile.read_text()) != marker:
                raise ValueError("Unknown fictional profile format")
            for folder, directories, files in os.walk(workspace, followlinks=False):
                for name in directories:
                    inspect(Path(folder) / name, folder=True)
                for name in files:
                    inspect(Path(folder) / name)
            new = False
        store = lifetime.enter_context(closing(store_factory(workspace)))
        if new:
            from access import write_private
            store.mutate("settings.save", {"external_data_enabled": False})
            if not normal_empty:
                for number in range(1, 4):
                    store.mutate("card.save", {"number": f"TEST-{number}", "name": f"Fiktivt distrikt {number}",
                                               "kind": "By", "temporary": True})
                store.mutate("publisher.save", {"name": "Fiktiv forkynder", "group": "Fiktiv gruppe"})
            write_private(profile, marker)
        yield store


def launch(volume, *, port=8788, options=None, normal_private_beta=False, operator_root=None,
           expected_normal_version=None, normal_empty=False):
    _paired_import_root()
    if normal_empty and (not normal_private_beta or operator_root is not None):
        raise ValueError("Empty profile is only available to the normal fresh Beta")
    fresh_profile = normal_empty or (STAGE / FRESH_STAGE).is_file()
    same_profile = (normal_private_beta and not normal_empty) or (STAGE / PAIRED_EXISTING_STAGE).is_file()
    if normal_private_beta and any((STAGE / name).exists() for name in
            (FRESH_STAGE, PAIRED_EXISTING_STAGE, "ci-owned-login", "ci-local-peer",
             "ci-restart.json", "supervisor-loopback-only")):
        raise ValueError("A normal private Beta has no rehearsal options")

    if same_profile and (fresh_profile or options is None or os.environ.get("LTM_PRIVATE_PAIR_CANDIDATE")!="1"
                         or (STAGE/"ci-restart.json").is_file() or (STAGE/"ci-owned-login").is_file()):
        raise ValueError("Use only the normal paired fictional upgrade package")
    if fresh_profile and (options is None or os.environ.get("LTM_PRIVATE_PAIR_CANDIDATE") != "1"):
        raise ValueError("Use the explicit fictional HAOS bootstrap")
    revision = (STAGE / "source-commit.txt").read_text(encoding="ascii").strip()
    bind, host = pc_listener(volume, options=options)
    is_ci_restart = (not fresh_profile and (STAGE / "ci-restart.json").is_file()
                     and not os.path.lexists(volume / RECEIPT))
    root = (None if fresh_profile else volume/TRACK if same_profile or is_ci_restart
            else approved_profile(volume,revision))
    if operator_root is not None:
        if (not normal_private_beta or options.get("operator_fictional_beta10_import") is not True
                or operator_root != volume / "ltm-operator-beta10" / "workspace"):
            raise ValueError("Operator workspace is only available to the explicit normal Beta import")
        inspect(operator_root, folder=True)
        root = operator_root
    sys.path.insert(0, str(STAGE / "app"))
    os.environ["LTM_CHANNEL"] = "beta"
    from server import acquire_lock, Server, VERSION as server_version
    from store import Store

    expected_version = expected_normal_version if normal_private_beta and expected_normal_version else VERSION
    if not re.fullmatch(r"2\.0\.0-beta\.[1-9][0-9]*", expected_version) or server_version != expected_version:
        raise ValueError("Wrong staged Desktop version")
    if is_ci_restart:
        inspect(root, folder=True)
        inspect(root / "app.lock")
    with ExitStack() as lifetime:
        capsule = volume / "ltm-desktop-peer-fictional-beta1"
        paired = fresh_profile and not normal_empty and os.path.lexists(capsule / "haos-sync.json")
        congregation_transport = ((fresh_profile or same_profile) and options.get("congregation_peer_transport") is True
                                  and not is_ci_restart)
        if congregation_transport and paired:
            raise ValueError("Do not combine congregation and fictional peer transport")
        if fresh_profile:
            credential = options.get("password")
            if type(credential) is not str or not 12 <= len(credential) <= 1024:
                raise ValueError("Set the fictional Desktop password in the HAOS configuration")
            store_factory = Store
            if paired:
                from scripts.ltm2_haos_desktop_sync import open_paired_workspace
                store_factory = open_paired_workspace
            store = lifetime.enter_context(_fresh_workspace(
                volume, store_factory, acquire_lock, paired=paired, normal_empty=normal_empty))
        else:
            credential = None
            if same_profile:
                admission = volume/"ltm-deployment"/"existing-profile.lock"
                if os.path.lexists(admission):
                    inspect(admission)
                held = acquire_lock(admission)
                if held is None:
                    raise ValueError("The same-app upgrade is already running")
                lifetime.enter_context(closing(held))
                if operator_root is None:
                    normal_version = expected_version if normal_private_beta else None
                    if paired_existing_profile(volume,revision,normal_version=normal_version) != root:
                        raise ValueError("Unexpected admitted profile")
            lock = acquire_lock(root / "app.lock")
            if lock is None:
                raise ValueError("Fictional profile already open")
            lifetime.enter_context(closing(lock))
            if is_ci_restart:
                verify_ci_restart(root, revision)
            store = lifetime.enter_context(closing(Store(root)))
            if same_profile:
                store._haos_approved_existing_profile = True
        sync = None
        if fresh_profile or same_profile:
            from haos_normal_desktop_issue import bind_fictional_paper_fence
            bind_fictional_paper_fence(store, volume / "ltm-deployment")
        if paired:
            from scripts.ltm2_haos_desktop_sync import DesktopFictionalSync
            sync = DesktopFictionalSync(store)
        server = lifetime.enter_context(Server((bind, port), store, access_host=host, password=credential,
                                               fictional_haos_sync=sync))
        if fresh_profile or same_profile:
            from portal.haos_deployment import preparation_state
            server.haos_deployment_state = lambda: preparation_state(volume / "ltm-deployment", role="desktop")
        server.update_checker.fetcher = lambda: []
        # No HA API, scheduled fetching or sharing worker. The opt-in F31
        # fixture uses its own journal, never this restored Beta profile.
        if paired:
            if not server.access or server.profiles.enabled:
                raise ValueError("Use the existing private password-only fictional HAOS workspace")
            lifetime.enter_context(sync.browser_lease_worker())
        elif congregation_transport:
            from portal.haos_pair_setup import (desktop_startup_pairing_input, desktop_startup_pairing_options,
                                               pair_from_options, retire_desktop_witness)
            try:
                reviewed_options, reviewed_portal = (
                    desktop_startup_pairing_input(options, store.require("settings", "config"))
                    if normal_private_beta else (options,None)
                )
                pairing = pair_from_options("desktop",reviewed_options,reviewed_portal_witness=reviewed_portal)
            except (ValueError, OSError, TypeError, RuntimeError):
                print("Parring ikke bekræftet. Kontrollér fingeraftryk, versionsadresse og Portalens status. "
                      "Bevar eksisterende opsætning.", flush=True)
                pairing = "failed"
            if normal_private_beta and pairing in ("paired", "existing"):
                try:
                    retire_desktop_witness(options)
                except (ValueError, OSError):
                    print("Den private kladde til første parring kunne ikke ryddes. "
                          "Den gemte parring blev ikke ændret.", flush=True)
            if pairing == "paired":
                print("Desktop har gemt parringen. Forbindelsen kontrolleres nu.", flush=True)
        if congregation_transport:
            from haos_peer_registry import desktop_pairing_status

            server.haos_pairing_state = desktop_pairing_status(pairing)
            if normal_private_beta and pairing in ("setup", "failed"):
                from portal.haos_pair_setup import (can_stage_desktop_pairing, can_stage_desktop_witness,
                    desktop_setup_fingerprint, desktop_witness_ready, discard_desktop_witness,
                    save_desktop_first_peer_review, stage_desktop_witness)
                witness_from_ui = can_stage_desktop_witness(options)
                if pairing == "setup" or can_stage_desktop_pairing(options) or witness_from_ui:
                    server.haos_pairing_fingerprint = desktop_setup_fingerprint
                if witness_from_ui:
                    def update_first_pairing_witness(action, data):
                        with store.lock:
                            if store.require("settings", "config").get("portal_opt_in") is not True:
                                raise PermissionError()
                            if action == "stage_witness":
                                return stage_desktop_witness(options, data)
                            if action == "discard_witness":
                                return discard_desktop_witness(options, data)
                            raise PermissionError()
                    server.haos_first_pairing_witness = update_first_pairing_witness
                    server.haos_first_pairing_witness_ready = lambda: desktop_witness_ready(options)
                if can_stage_desktop_pairing(options) or witness_from_ui:
                    # Only the authenticated, explicitly reviewed local settings
                    # write is exposed. Startup still owns all pairing work.
                    def save_first_peer_review(data):
                        return save_desktop_first_peer_review(store,options,data)
                    server.haos_stage_first_pairing = save_first_peer_review
                    server.haos_first_pairing_reviewed = lambda: bool(desktop_startup_pairing_options(
                        options,store.require("settings", "config")).get("peer_fingerprint"))
        scope_work = None
        if congregation_transport and pairing in ("existing", "paired"):
            from portal.haos_peer_transport import (answer_portal_access_once,confirm_startup_connection,
                                                    probe_portal_transport,read_verified_enrollment_pointer)
            from portal.haos_deployment import BETA_ORIGIN
            server.portal_transport_probe = probe_portal_transport
            from haos_publisher_selection import bind_haos_publisher_selection
            deployment_root = volume / "ltm-deployment"
            if normal_private_beta:
                from portal.haos_invite_mail import BetaInviteMail
                from portal.haos_invite_mail_settings import InviteMailSettings
                mail_root = deployment_root / "invite-mail"
                server.haos_beta_invitation_settings = InviteMailSettings(
                    mail_root,legacy_mailer=BetaInviteMail.from_options(mail_root,options))
                # The mail action still needs a permitted fictional publisher,
                # Desktop-owned mail and an independently verified peer receipt.
                server.haos_beta_extra_device_invitations = True
                from haos_origin_admin import bind_origin_admin
                bind_origin_admin(server)
            bind_haos_publisher_selection(server, deployment_root)
            from portal.haos_deployment import isolated_owned_login_image
            if isolated_owned_login_image():
                from scripts.ltm2_haos_desktop_sync import bind_owned_card_scope_export
                bind_owned_card_scope_export(server,deployment_root)
            else:
                from haos_normal_desktop_issue import bind_fictional_card_issue
                from portal.haos_offer_publish_config import (catalog_followup_requested,
                                                             congregation_card_rehearsal_requested)

                followup = catalog_followup_requested(options,paired_fictional=(
                    normal_private_beta and same_profile and getattr(store,"_haos_approved_existing_profile",False) is True))
                if (followup and os.environ.get("LTM_CATALOG_SUPERVISOR_REHEARSAL")=="1"
                        and os.environ.get("LTM_CATALOG_V3_SUPERVISOR_REHEARSAL")=="1"):
                    from haos_normal_catalog_issue import DesktopV3ReceiptHandoff

                    server.haos_v3_read_handoff = DesktopV3ReceiptHandoff(deployment_root)
                common = congregation_card_rehearsal_requested(
                    options,paired_fictional=(normal_private_beta and
                        (store.root == volume/"ltm-2.0-beta-fictional"/"workspace"
                         or (same_profile and getattr(store,"_haos_approved_existing_profile",False) is True))))
                bind_fictional_card_issue(server,deployment_root,catalog_followup_opt_in=followup,
                                          common_rehearsal=common)
                if followup and callable(getattr(server,"haos_card_offer_issue",None)):
                    from haos_normal_catalog_issue import DesktopReviewedCatalogIssueWorker

                    # Eligibility only. No paper action or preview permit until
                    # both role-owned review receipts match on the live pair.
                    server.haos_reviewed_catalog_issue_worker = DesktopReviewedCatalogIssueWorker(
                        server,deployment_root)
                prepare_catalog = getattr(server,"haos_catalog_prepare",None)
                if followup and callable(prepare_catalog):
                    from threading import Thread

                    Thread(target=prepare_catalog,name="haos-catalog-first-floor",daemon=True).start()
                if normal_private_beta:
                    from haos_directory_projection import bind_normal_directory_publication
                    bind_normal_directory_publication(server,deployment_root)

            def ready_for_scope():
                with store.lock:
                    settings = store.get("settings","config") or {}
                return (server.profiles.enabled
                        and settings.get("portal_opt_in") is True
                        and settings.get("portal_browser_origin") == BETA_ORIGIN
                        and (deployment_root / "beta-data-version.json").is_file())

            follow_card_read = None
            if (not isolated_owned_login_image() and
                    (deployment_root/"beta-card-data-version.json").is_file()):
                from time import monotonic
                from haos_reviewed_browser_peer import supply_pending_card_read
                from haos_reviewed_card_return import fetch_reviewed_card_return
                from distrikt.app.haos_shared_card_return import fetch_shared_group_return

                def follow_card_read():
                    if not ready_for_scope():
                        return
                    handoff = getattr(server,"haos_v3_read_handoff",None)
                    receipt = handoff.current() if handoff is not None else None
                    if receipt is not None:
                        from haos_reviewed_browser_peer import serve_disposable_v3_member_work

                        outcome = serve_disposable_v3_member_work(handoff,deadline=monotonic()+3)
                        if type(outcome) is dict and outcome.get("contiguous_sequence") in (1,2,3):
                            # Exact signed D23 adoption completed; fixture-only
                            # status, never expose actor, card or receipt bytes.
                            print(f"LTM-V3-CI-DESKTOP-ADOPTED {outcome['contiguous_sequence']}",flush=True)
                        return
                    from haos_normal_catalog_issue import _V3_ACK11_REOPEN

                    if (normal_private_beta and same_profile
                            and getattr(store,"_haos_approved_existing_profile",False) is True
                            and os.path.lexists(deployment_root/"card-journal"/_V3_ACK11_REOPEN)):
                        from haos_normal_catalog_issue import has_selected_shared_catalog_publication
                        from haos_reviewed_browser_peer import (serve_owned_catalog_member_work,
                                                               serve_reviewed_shared_catalog_member_work)

                        # A local selector chooses a purpose, not authority:
                        # either worker must prove its own exact ACK11 and
                        # signer before releasing any scope or mutation.
                        worker = (serve_reviewed_shared_catalog_member_work
                                  if has_selected_shared_catalog_publication(deployment_root)
                                  else serve_owned_catalog_member_work)
                        outcome = worker(deadline=monotonic()+6)
                        if type(outcome) is dict and outcome.get("contiguous_sequence") in (1,2,3):
                            print(f"LTM-V3-OWNED-DESKTOP-ADOPTED {outcome['contiguous_sequence']}",flush=True)
                        return
                    result = supply_pending_card_read(deadline=monotonic()+3)
                    shared = type(result) is tuple and len(result) == 2 and result[0] == "shared_return_ready"
                    catalog = type(result) is tuple and len(result) == 2 and result[0] == "catalog_progress_ready"
                    common = type(result) is tuple and len(result) == 2 and result[0] == "common_claim_ready"
                    if result not in ("return_ready","renewed_return_ready") and not (shared or catalog or common):
                        return
                    # Both operations use the same local card port. Continue
                    # in the single-flight card worker; the independent V1
                    # account worker stays free for the receipt rechecks.
                    try:
                        if catalog:
                            from distrikt.app.haos_ack_catalog_reconcile import fetch_ack_catalog_progress

                            fetch_ack_catalog_progress(result[1],deadline=monotonic()+7)
                        elif common:
                            from distrikt.app.haos_congregation_claim_adoption import fetch_congregation_claim

                            fetch_congregation_claim(result[1],deadline=monotonic()+7)
                        elif shared:
                            fetch_shared_group_return(result[1],deadline=monotonic()+7)
                        elif result=="renewed_return_ready":
                            from haos_reviewed_card_return import process_renewed_haos_return

                            process_renewed_haos_return(store,root=deployment_root,deadline=monotonic()+25)
                        else:
                            fetch_reviewed_card_return(deadline=monotonic()+7)
                    except (OSError,ValueError,TypeError,RuntimeError) as error:
                        from traceback import extract_tb

                        sites = [f"{Path(entry.filename).name}:{entry.lineno}"
                                 for entry in extract_tb(error.__traceback__)
                                 if Path(entry.filename).name.startswith(("haos_","desktop_","ltm2_"))]
                        print(f"LTM-RETURN-CHECKPOINT desktop {' '.join(sites[-3:])}",flush=True)
                        print("Portalens kortretur er endnu ikke bekræftet i Desktop.",flush=True)
            scope_work = lambda: serve_desktop_scope_queries(
                lambda:answer_portal_access_once(store),ready_for_scope,server.portal_probe_lock,
                after_answer=follow_card_read)

            def inspect_card_connection(*, current=False):
                # This same read-only check supports startup and a deliberate
                # operator recheck. It never writes a baseline or issues a card.
                from sqlite3 import Error as SQLiteError
                from portal.haos_card_startup import probe_current_desktop_card_versions, probe_desktop_card_startup
                from portal.beta_data_version import observe_desktop_card_version_check
                from haos_normal_catalog_issue import _V3_ACK11_REOPEN, probe_normal_catalog_boot_recovery

                candidate = (normal_private_beta and same_profile
                    and getattr(store,"_haos_approved_existing_profile",False) is True
                    and os.path.lexists(deployment_root/"card-journal"/_V3_ACK11_REOPEN))
                with observe_desktop_card_version_check() as reasons:
                    try:
                        if candidate:
                            checked = probe_normal_catalog_boot_recovery()
                            if checked.get("status") != "verified_read_only":
                                raise ValueError("Unconfirmed catalog restart")
                            return "verified_read_only", None, candidate
                        status = (probe_current_desktop_card_versions() if current else
                                  probe_desktop_card_startup(existing_journal=normal_private_beta))
                        return status, None, candidate
                    except (ValueError, OSError, TypeError, RuntimeError, SQLiteError):
                        return "unverified", reasons[0] if reasons else None, candidate

            if normal_private_beta and not isolated_owned_login_image():
                def inspect_card_connection_for_operator():
                    if not ready_for_scope():
                        return "not_checked", None
                    status,reason,_ = inspect_card_connection(current=True)
                    return status,reason
                server.haos_card_connection_probe = inspect_card_connection_for_operator
                def inspect_account_connection_for_operator():
                    return probe_portal_transport(verify_version=True) == "verified"
                server.haos_account_connection_probe = inspect_account_connection_for_operator

            def observe_peer():
                with server.portal_probe_lock:
                    if normal_private_beta and not background_portal_contact_allowed(store):
                        server.haos_transport_at_startup = "paused"
                        print("LTM-PORTAL-STARTUP paused", flush=True)
                        return
                    link,version = confirm_startup_connection(
                        check_data_version=(deployment_root / "beta-data-version.json").is_file())
                    server.haos_transport_at_startup = link
                    server.haos_data_version_at_startup = version
                    if version == "verified":
                        server.haos_invitation_at_startup = ("verified" if
                            read_verified_enrollment_pointer() is not None else "unverified")

                    if not isolated_owned_login_image():
                        status,reason,candidate = inspect_card_connection()
                        server.haos_catalog_cold_recovery = status if candidate else "not_configured"
                        server.haos_card_startup_reason = reason
                        if status in ("verified_baseline","verified_read_only","unverified") or (
                                status == "not_configured" and normal_private_beta):
                            server.haos_card_startup = status
                        if candidate:
                            print("LTM-CATALOG-COLD-RECOVERY "+("verified-read-only" if
                                status == "verified_read_only" else "unverified"),flush=True)
                        if status == "unverified":
                            print("De gemte kortversioner kunne ikke bekræftes. Login fortsætter.",flush=True)
                        elif status == "verified_read_only":
                            print("De gemte kortversioner er bekræftet. Kortudlevering er ikke testet.",flush=True)
                        elif status == "verified_baseline":
                            print("Begge kortlagres startversion er bekræftet. Kort synkroniseres ikke endnu.",flush=True)
                        elif status == "not_configured" and normal_private_beta:
                            print("LTM-CARD-STARTUP not-configured",flush=True)

            server.haos_transport_at_startup = "checking"
            threading.Thread(target=observe_peer, name="ltm-haos-startup-probe", daemon=True).start()
        elif not paired and not congregation_transport and os.environ.get("LTM_PRIVATE_PAIR_CANDIDATE") == "1" and capsule.is_dir():
            from scripts.ltm2_haos_peer_bridge import channel_probe
            server.portal_transport_probe = lambda: channel_probe(capsule)
        def stop(*_):
            threading.Thread(target=server.shutdown, daemon=True).start()

        signal.signal(signal.SIGTERM, stop)
        signal.signal(signal.SIGINT, stop)
        print(f"fictional_beta10_upgrade_listening {server.server_port}", flush=True)
        with ExitStack() as peers:
            if scope_work is not None:
                peers.enter_context(scope_work())
            service = STAGE / "haos_ci_fixture_service.py"
            if is_ci_restart and (STAGE / "ci-local-peer").is_file() and service.is_file():
                process = subprocess.Popen([sys.executable, "-B", str(service), "desktop", "serve"],
                                           stdin=subprocess.DEVNULL)
                def stop_ci_worker():
                    if process.poll() is None:
                        process.terminate()
                        try:
                            process.wait(timeout=5)
                        except subprocess.TimeoutExpired:
                            process.kill()
                            process.wait(timeout=5)
                peers.callback(stop_ci_worker)
            if callable(server.portal_transport_probe):
                peers.enter_context(start_peer_contact(server.portal_transport_probe, server.portal_probe_lock,
                    confirmed=lambda: print("fictional_beta10_peer_contact_seen", flush=True),
                    allowed=lambda: not normal_private_beta or background_portal_contact_allowed(store)))
            server.serve_forever(poll_interval=.1)


if __name__ == "__main__":
    if len(sys.argv) != 1:
        raise SystemExit(78)
    volume = Path("/data")
    fresh = (STAGE / FRESH_STAGE).is_file()
    same = (STAGE / PAIRED_EXISTING_STAGE).is_file()
    stage = "supervisor-options-and-identity" if fresh or same else "legacy-rehearsal"
    try:
        if fresh and same:
            raise ValueError("Select exactly one profile mode")
        options = _prepare_fresh_boot(volume) if fresh else _prepare_paired_existing_boot(volume) if same else None
        if fresh:
            stage = "password-option"
            password = options.get("password")
            if type(password) is not str or not 12 <= len(password) <= 1024:
                raise ValueError("A configured password is required")
            stage = "fictional-workspace-and-listener"
        launch(volume, options=options)
    except (ValueError, TypeError, KeyError, OSError) as exc:
        if fresh:
            # Never render an exception, password, path, or Supervisor options.
            reason = type(exc).__name__
            if isinstance(exc, OSError):
                reason += f" errno={exc.errno}"
            print(f"Fictional Desktop startup error: {stage} ({reason})", file=sys.stderr, flush=True)
        raise SystemExit("Private Beta 10 rehearsal refused; no live upgrade is enabled.") from None
