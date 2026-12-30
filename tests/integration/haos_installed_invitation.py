"""Disposable Supervisor only. No test authority or witness ships in either app."""
import inspect
import json
from pathlib import Path
import secrets
import selectors
import subprocess
import time
from contextlib import ExitStack

from portal.haos_deployment import BETA_ORIGIN
from portal.haos_pair_cli import line_input
from test_portal_content_encryption import Client, keys

# Each worker runs inside its installed app as the app user. The only test
# substitution for the version service is a separate process on the runner.
COMMON = """
import hashlib, json, secrets, sys, time
from portal import haos_peer_transport as transport
from portal.beta_data_version import BetaDataVersion
from portal.haos_deployment import BETA_ORIGIN
from portal.haos_pair_cli import line_input
transport.DESKTOP_APP = 'local_distrikt_beta'
transport.PORTAL_APP = 'local_ltm_portal_fixture_preview'

def safe_failure(kind, error, tb):
    import traceback
    frames = traceback.extract_tb(tb)[-4:]
    send(failure=kind.__name__, frames=[[f.name, f.lineno] for f in frames])

sys.excepthook = safe_failure

def send(**fields):
    print(json.dumps(fields), flush=True)

def answer():
    return line_input(sys.stdin, time.time()+25)

def mark(marker, request):
    send(marker=request)
    return answer() == {"accepted":True}

BetaDataVersion.__call__ = mark

def fingerprint(d, group):
    return hashlib.sha256(json.dumps([d.account_id,d.publisher_id,group,
        d.sequence,d.issued,d.expires]).encode()).hexdigest()
"""


def desktop():
    from tempfile import TemporaryDirectory
    from pathlib import Path
    from unittest.mock import patch
    from haos_peer_registry import DEPLOYMENT_ROOT
    from haos_publisher_approvals import DesktopPublisherApprovals
    from haos_publisher_selection import select_publisher
    from profile_accounts import ProfileAccounts
    from store import Store

    journal = DesktopPublisherApprovals(DEPLOYMENT_ROOT)
    with TemporaryDirectory(dir=DEPLOYMENT_ROOT) as temp:
        local = Store(Path(temp) / "workspace")
        try:
            person = local.mutate("publisher.save", {"name":"TEST HELENE","group":"TEST NORD"})["id"]
            with local.transaction():
                config = local.get("settings", "config")
                config.update(portal_opt_in=True, portal_browser_origin=BETA_ORIGIN)
                local.put("settings", config)
            admin = ProfileAccounts(local.root)
            password = "Test!" + secrets.token_urlsafe(24) + "7"
            admin.bootstrap("TEST Admin", password)
            token = admin.login("TEST Admin", password, "TEST")
            chosen = select_publisher(local, admin, token, journal.settings, {"publisher_id":person})
            approval = journal.approve_peer(local, admin, token, expected=chosen)
            assert journal.pointer().revision == 2
            send(approved=fingerprint(approval, approval.group_id))

            def deliver():
                return journal.deliver_peer(local, admin, token, expected=chosen, approval=approval)

            outcome = transport.EnrollmentDelivery
            with patch.object(journal, "recheck_inflight", return_value=False):
                assert deliver() is outcome.RECEIPT_UNKNOWN
            send(refused=True)
            assert deliver() is outcome.RECEIVED
            send(received=True)
            assert deliver() is outcome.RECEIPT_UNKNOWN
            assert journal.pointer().revision == 2
            send(replayed=True)
        finally:
            local.close()


def portal():
    from datetime import datetime, timezone
    from threading import Event
    from types import SimpleNamespace
    from portal.access_policy import Freshness
    from portal.haos_account_store import HAOSAccountStore
    from portal.haos_account_version import portal_account_pointer
    from portal.haos_first_publisher import guarded_publisher_receiver
    from portal.haos_login import open_haos_login
    from portal.haos_peer_registry import DEPLOYMENT_ROOT, HAOSPortalPeerRegistry
    from portal.haos_version_gate import HAOSVersionGate

    accounts = HAOSAccountStore(HAOSPortalPeerRegistry.from_owned_admin_key())
    gate = HAOSVersionGate.load(DEPLOYMENT_ROOT, role="portal")
    completed = Event()
    codes, attempts, snapshots = [], [], []

    def clock():
        return datetime.now(timezone.utc)

    def fresh(state, installation, epoch):
        # Ephemeral test authority for this exact fictional subject only.
        d = attempts[0].decision
        if (state.account_id, state.publisher_id, state.group_id, installation, epoch) != (
                d.account_id, d.publisher_id, attempts[0].group_id, d.installation_id, d.epoch_id):
            return None
        return Freshness(installation, epoch, datetime.fromtimestamp(d.issued, timezone.utc),
                         datetime.fromtimestamp(d.expires, timezone.utc), True)

    def committed(invitation):
        assert len(attempts) == 2 and not codes and invitation.origin == BETA_ORIGIN
        assert portal_account_pointer(accounts).revision == 2
        codes.append(invitation)

    receive = guarded_publisher_receiver(accounts, gate, freshness_for=fresh,
                                          on_committed=committed, clock=clock)

    def observe(enrollment, pointer, recheck, deadline):
        assert not attempts or enrollment == attempts[0]
        assert not snapshots or pointer == snapshots[0]
        snapshots.append(pointer)
        attempts.append(enrollment)
        try:
            return receive(enrollment, pointer, recheck, deadline)
        finally:
            if len(attempts) == 3:
                completed.set()

    with transport.portal_transport_service(enrollment_rechecked=observe):
        send(ready=True)
        assert completed.wait(35)
    assert len(attempts) == 3 and len(codes) == 1
    assert portal_account_pointer(accounts).revision == 2
    d = attempts[0].decision
    with accounts.open() as db:
        assert db.execute("SELECT account_id,publisher_id FROM accounts").fetchall() == [
            (d.account_id, d.publisher_id)]
        assert db.execute("SELECT count(*) FROM c13_invitations").fetchone() == (1,)
    send(issued=fingerprint(d, attempts[0].group_id))
    assert answer() == {"redeem": True}
    with open_haos_login(accounts, verify_desktop_decision=lambda candidate: candidate == d,
                         freshness_for=fresh, clock=clock, gate=gate,
                         read_desktop=lambda: snapshots[0]) as (login, _):
        fixture = SimpleNamespace(transport=login, clock=clock)
        client = Client(fixture)
        client.begin()
        body = {"invitation_token": codes[0].code}
        assert client.send("auth.invitation.verify", body)["kind"] == "recovery_only"
        send(redeemed=True)
        second = Client(fixture)
        second.begin()
        denied = second.send("auth.invitation.verify", body)
        assert denied is None or denied.get("status") == "rejected"
        send(single_use=True)
        for kind in ("registration", "authentication"):
            if kind == "authentication":
                client = Client(fixture)
                client.begin()
            options = client.send("auth.options", {"account_id":d.account_id})
            assert options["kind"] == kind
            send(options=options)
            assert client.send("auth.complete", answer())["kind"] == "authenticated"
            assert client.send("session.logout", {}) == {"closed":True}
        send(logged_out=True)


def after_restart():
    from datetime import datetime, timedelta, timezone
    from types import SimpleNamespace
    from portal.access_policy import Freshness
    from portal.haos_account_store import HAOSAccountStore
    from portal.haos_account_version import portal_account_pointer
    from portal.haos_login import open_haos_login
    from portal.haos_peer_registry import DEPLOYMENT_ROOT, HAOSPortalPeerRegistry
    from portal.haos_version_gate import HAOSVersionGate, VersionPointer

    store = HAOSAccountStore(HAOSPortalPeerRegistry.from_owned_admin_key())
    with store.open() as db:
        [(account, publisher, group)] = db.execute(
            "SELECT a.account_id,a.publisher_id,p.group_id FROM accounts a "
            "JOIN publishers p ON p.publisher_id=a.publisher_id").fetchall()
        assert db.execute("SELECT COUNT(*) FROM b12_credentials WHERE revoked=0").fetchone() == (1,)
        assert db.execute("SELECT COUNT(*) FROM c13_invitations WHERE token_hash IS NULL "
                          "AND redemption_hash IS NOT NULL").fetchone() == (1,)
    identity = store.peers.installation_identity()
    send(reopened=portal_account_pointer(store).request_value())
    peer = VersionPointer("desktop", **answer()["pointer"])
    now = datetime.now(timezone.utc)

    def fresh(state, installation, epoch):
        if (state.account_id, state.publisher_id, state.group_id) == (account, publisher, group) and (
                installation, epoch) == identity:
            return Freshness(*identity, now, now + timedelta(seconds=30), True)

    with open_haos_login(store, verify_desktop_decision=lambda _: False,
                         freshness_for=fresh, clock=lambda: datetime.now(timezone.utc),
                         gate=HAOSVersionGate.load(DEPLOYMENT_ROOT, role="portal"),
                         read_desktop=lambda: peer) as (login, _):
        client = Client(SimpleNamespace(transport=login, clock=lambda:datetime.now(timezone.utc)))
        client.begin()
        options = client.send("auth.options", {"account_id":account})
        assert options["kind"] == "authentication"
        send(options=options)
        assert client.send("auth.complete", answer())["kind"] == "authenticated"
        assert client.send("session.logout", {}) == {"closed":True}
        send(logged_out=True)


class Witness:
    """Compare both owner snapshots and serialize exactly one next revision."""
    def __init__(self, desktop_pointer, portal_pointer):
        self.pair = {"desktop":desktop_pointer, "portal":portal_pointer}
        self.held = None

    def accept(self, role, request):
        pair, op = request["pair"], request["op"]
        if op == "verify":
            return not self.held and pair == self.pair
        if request["side"] != role:
            return False
        key = role, request["ticket"]
        if op == "prepare" and not self.held and pair == self.pair:
            self.held = key
            return True
        other = "portal" if role == "desktop" else "desktop"
        if (op == "finish" and self.held == key and pair[other] == self.pair[other]
                and pair[role]["revision"] == self.pair[role]["revision"] + 1):
            self.held, self.pair = None, pair
            return True
        return False


def browser_proof(stack):
    from playwright.sync_api import sync_playwright
    driver = stack.enter_context(sync_playwright())
    browser = driver.chromium.launch()
    stack.callback(browser.close)
    page = browser.new_page(service_workers="block")
    helper = (Path(__file__).resolve().parents[2] / "portal/frontend/passkey.mjs").read_text()

    def route(request):
        if request.request.url == BETA_ORIGIN + "/":
            return request.fulfill(content_type="text/html", body="<title>Isolated beta</title>")
        if request.request.url == BETA_ORIGIN + "/passkey.mjs":
            return request.fulfill(content_type="text/javascript", body=helper)
        request.abort()

    page.route("**/*", route)
    page.goto(BETA_ORIGIN)
    page.evaluate("async()=>{window.pk=await import('/passkey.mjs')}")
    cdp = page.context.new_cdp_session(page)
    cdp.send("WebAuthn.enable")
    cdp.send("WebAuthn.addVirtualAuthenticator", {"options":{
        "protocol":"ctap2", "transport":"internal", "hasResidentKey":True,
        "hasUserVerification":True, "isUserVerified":True, "automaticPresenceSimulation":True}})
    return page

def read_event(stream, deadline):
    frame = line_input(stream, deadline)
    if "failure" in frame:
        raise ValueError(f"Installed worker failed: {frame['failure']} {frame['frames']}")
    return frame


def run_invitation(command, uids, roots, private_file, readiness, restart):
    first, second = map(json.loads, readiness.splitlines())
    witness = Witness(first, second[0])
    for role, root in roots.items():
        private_file(role, root + "/beta-data-version.json",
                     json.dumps({"role":role, "origin":"https://version.example.test",
                                 "token":secrets.token_urlsafe(32)}).encode())

    def reply(child, **fields):
        child.stdin.write(json.dumps(fields).encode() + b"\n")
        child.stdin.flush()

    with ExitStack() as stack:
        page = browser_proof(stack)
        selector = stack.enter_context(selectors.DefaultSelector())

        def start(role, worker):
            source = COMMON
            if role == "portal":
                source += ("from uuid import uuid4\nfrom portal import content_profile as p\n"
                           "from portal.content_transport import ServerKeys\n")
                source += inspect.getsource(keys) + "\n" + inspect.getsource(Client)
            source += "\n" + inspect.getsource(worker) + f"\n{worker.__name__}()\n"
            child = stack.enter_context(subprocess.Popen(
                command(role, uids[role], "python3", "-u", "-c", source),
                stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL))
            stack.callback(child.kill)
            selector.register(child.stdout, selectors.EVENT_READ, (role, child))
            return child

        receiver = start("portal", portal)
        assert read_event(receiver.stdout, time.time()+12) == {"ready":True}
        sender = start("desktop", desktop)
        expected = ["approved", "refused", "received", "replayed"]
        approval = issued = credential = None
        deadline = time.time()+45
        while expected or not issued:
            ready = selector.select(max(0, deadline-time.time()))
            if not ready:
                raise ValueError("Timed out waiting for the installed invitation.")
            for key, _ in ready:
                role, child = key.data
                frame = read_event(child.stdout, deadline)
                if "marker" in frame:
                    reply(child, accepted=witness.accept(role, frame["marker"]))
                elif role == "desktop":
                    event = expected.pop(0)
                    assert set(frame) == {event}
                    if event == "approved":
                        approval = frame[event]
                    elif event == "refused":
                        assert not witness.held and witness.pair["portal"]["revision"] == 1
                    elif event == "received":
                        assert not witness.held and witness.pair["portal"]["revision"] == 2
                    else:
                        selector.unregister(child.stdout)
                    print("Installed Desktop:", event, flush=True)
                else:
                    issued = frame["issued"]
                    selector.unregister(child.stdout)
        assert sender.wait(timeout=5) == 0 and approval and approval == issued
        assert not witness.held and all(p["revision"] == 2 for p in witness.pair.values())
        print("Exact installed approval matched one account and one code after replay.", flush=True)
        def next_event():
            while True:
                event = read_event(receiver.stdout, deadline)
                if "marker" not in event:
                    return event
                reply(receiver, accepted=witness.accept("portal", event["marker"]))

        reply(receiver, redeem=True)
        for event in ("redeemed", "single_use"):
            assert next_event() == {event:True}
            assert not witness.held and witness.pair['portal']['revision'] == 3
            print("Installed Portal:", event, flush=True)
        for kind in ("registration", "authentication"):
            options = next_event()["options"]
            assert options["kind"] == kind
            raw = page.evaluate("async o=>pk.collectPasskey(o)", options)
            if credential is None:
                credential = raw["id"]
            assert credential == raw["id"]
            reply(receiver, credential=raw)
        assert next_event() == {"logged_out":True}
        assert not witness.held and witness.pair['portal']['revision'] >= 4
        assert receiver.wait(timeout=5) == 0
        print("Installed B12 passed virtual Chromium registration, logout and same-key login. "
              "Isolated fixture authority and intercepted origin only.", flush=True)
        pointer = restart()
        assert pointer == witness.pair["desktop"]
        receiver = start("portal", after_restart)
        deadline = time.time() + 30
        assert next_event() == {"reopened":witness.pair["portal"]}
        reply(receiver, pointer=pointer)
        options = next_event()["options"]
        assert options["kind"] == "authentication"
        raw = page.evaluate("async o=>pk.collectPasskey(o)", options)
        assert raw["id"] == credential
        reply(receiver, credential=raw)
        assert next_event() == {"logged_out":True}
        assert receiver.wait(timeout=5) == 0 and not witness.held
        print("Same pairing, witnessed journals, redeemed invitation and virtual passkey "
              "survived Supervisor restart of both apps.", flush=True)
