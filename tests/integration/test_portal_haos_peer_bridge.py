from contextlib import contextmanager
import os
from pathlib import Path
import tempfile
from unittest import TestCase

from portal.access_policy import AccessDenied
from scripts.ltm2_haos_peer_bridge import _address, _metadata, prepare, DESKTOP, PORTAL



@contextmanager
def _packaged_beta_browser(app, bundle):
    """Keep one private virtual passkey while the installed peer transports start."""
    from concurrent.futures import ThreadPoolExecutor
    from datetime import datetime, timezone
    import json
    import os
    import ssl
    from time import monotonic, sleep
    from urllib.parse import urlsplit

    from cryptography import x509
    from cryptography.x509.oid import ExtendedKeyUsageOID
    from playwright.sync_api import sync_playwright

    from portal.public_beta_login import BETA_HOST, BETA_ORIGIN
    from scripts.ltm2_public_beta_login import _owned_origin, SOCKET_NAME
    from scripts.ltm2_v2_fictional_certificates import _authority, _leaf
    from test_portal_public_beta_login import _packaged_request

    @contextmanager
    def origin(mode, **lease):
        runtime = config / ("run-" + mode)
        runtime.mkdir(mode=0o700)
        handoff = runtime / "portal-device-login.json"
        settings = dict(bundle=bundle, certificate=certificate, key=key, ca_bundle=roots,
                        runtime_directory=runtime, beta_config=config)
        context = (app.existing_channel_paired_origin(**settings, **lease) if lease else
                   _owned_origin(enabled=True, **settings))
        with context as (server, listener), ThreadPoolExecutor(max_workers=1) as http_worker:
            running = http_worker.submit(server.run, sockets=[listener])
            deadline = monotonic() + 5
            try:
                while not handoff.exists() or not (raw := handoff.read_bytes()).endswith(b"\n"):
                    if running.done():
                        running.result()
                        raise RuntimeError("The installed beta origin exited early")
                    if monotonic() >= deadline:
                        raise TimeoutError("The installed beta origin did not start")
                    sleep(.015)
                yield (runtime / SOCKET_NAME, tls), json.loads(raw)
            finally:
                server.should_exit = True
                running.result(timeout=6)

    with (tempfile.TemporaryDirectory(prefix="ltm-app-browser-", dir="/tmp") as work,
          tempfile.TemporaryDirectory() as trust, sync_playwright() as pw):
        config = Path(work)
        now = datetime.now(timezone.utc)
        ca, signer, roots = _authority(Path(trust), "haos-existing-browser", now)
        certificate, key = _leaf(Path(trust), "haos-existing-origin", ca, signer, now, x509.DNSName(BETA_HOST),
                                 ExtendedKeyUsageOID.SERVER_AUTH)
        tls = ssl.create_default_context(cafile=str(roots))
        browser = pw.chromium.launch(executable_path=os.environ.get("PORTAL_SHELL_CHROMIUM"))
        try:
            page = browser.new_page(locale="en-US", viewport={"width": 390, "height": 780})
            page.set_default_timeout(4500)
            cdp = page.context.new_cdp_session(page)
            cdp.send("WebAuthn.enable")
            cdp.send("WebAuthn.addVirtualAuthenticator", {"options": {
                "protocol": "ctap2", "transport": "internal", "hasResidentKey": True,
                "hasUserVerification": True, "isUserVerified": True, "automaticPresenceSimulation": True,
            }})
            endpoint = None

            def fulfill(route):
                req = route.request
                headers = [(k.encode(), v.encode()) for k, v in req.all_headers().items()]
                status, fields, body = _packaged_request(*endpoint, req.method, urlsplit(req.url).path,
                                                         headers, req.post_data_buffer or b"")
                route.fulfill(status=status, headers=fields, body=body)

            page.route(BETA_ORIGIN + "/**", fulfill)
            # No other network origin is needed. A fixture bug must not send
            # any browser data to the real Beta site or an outside origin.
            page.route(lambda url: not url.startswith(BETA_ORIGIN + "/"), lambda route: route.abort())
            with origin("enroll") as (endpoint, handoff):
                url = handoff["url"]
                page.goto(url)
                page.get_by_role("button", name="I have an invitation").click()
                page.get_by_label("Invitation code").fill(handoff["invitation"])
                page.get_by_role("button", name="Verify invitation").click()
                page.get_by_text("Invitation verified. Now create a passkey.").wait_for()
                page.get_by_role("button", name="Continue on this device").click()
                page.get_by_role("button", name="Load available territories").wait_for()

            def run_offer(inbox, link, source):
                nonlocal endpoint
                with origin("paired", inbox=inbox, connection=link, source=source) as (endpoint, handoff):
                    assert handoff["url"] == url and handoff["invitation"] is None
                    page.reload()
                    page.get_by_role("button", name="Sign in with a passkey", exact=True).click()
                    page.get_by_role("button", name="Continue on this device").click()
                    page.get_by_role("button", name="Load available territories").click()
                    page.get_by_role("button", name="Take territory · Territory TEST-BRIDGE", exact=True).click()
                    page.get_by_role("button", name="Confirm assignment", exact=True).click()
                    page.get_by_text("The territory is saved in Portal. Desktop syncs separately.", exact=True).wait_for()
                    page.get_by_role("button", name="View map · Territory TEST-BRIDGE", exact=True).click()
                    page.locator("[data-map-body]").wait_for(state="visible")
                    page.get_by_role("button", name="Back to My territories", exact=True).click()
                    page.get_by_role("button", name="Return territory · Territory TEST-BRIDGE", exact=True).click()
                    page.get_by_role("button", name="Confirm return", exact=True).click()
                    page.get_by_text("The return is saved in Portal. Desktop sync happens separately.", exact=True).wait_for()

            yield run_offer
        finally:
            browser.close()


class PrivateBridgeTests(TestCase):
    def test_exact_supervisor_alias_cannot_resolve_to_lan_wildcard_or_mixed_answer(self):
        def lookup(*answers):
            return lambda *_: [(None, None, None, None, (a, 9243)) for a in answers]
        self.assertEqual(_address(PORTAL, lookup("172.30.33.6")), "172.30.33.6")
        self.assertEqual(_address(DESKTOP, lookup("172.30.32.9")), "172.30.32.9")
        for host, answers in ((PORTAL, ("192.168.1.1",)), (PORTAL, ("127.0.0.1",)),
                              (PORTAL, ("172.30.32.2",)), (PORTAL, ("172.30.33.6", "8.8.8.8")),
                              (PORTAL, ("0.0.0.0",)), ("supervisor", ("172.30.33.6",))):
            with self.subTest(host=host, answers=answers), self.assertRaises(AccessDenied):
                _address(host, lookup(*answers))

    def test_offline_capsules_are_distinct_and_never_adopt_existing_data(self):
        desktop = Path(self.enterContext(tempfile.TemporaryDirectory()))
        portal = Path(self.enterContext(tempfile.TemporaryDirectory()))
        prepare(portal, desktop)
        self.assertEqual(_metadata(portal), _metadata(desktop))
        self.assertNotEqual((portal / "app.key").read_bytes(), (desktop / "app.key").read_bytes())
        self.assertFalse((desktop / "portal.sqlite3").exists())
        self.assertFalse((desktop / "admin.pub").exists())
        with self.assertRaises(AccessDenied):
            prepare(portal, desktop)

    def test_durable_journal_can_be_reopened_but_not_silently_reprovisioned(self):
        from scripts.ltm2_haos_peer_bridge import durable_hello, prepare_journal

        desktop = Path(self.enterContext(tempfile.TemporaryDirectory()))
        portal = Path(self.enterContext(tempfile.TemporaryDirectory()))
        prepare(portal, desktop)
        with self.assertRaises(FileNotFoundError):
            durable_hello(desktop)
        prepare_journal(desktop)
        first, second = [durable_hello(desktop) for _ in range(2)]
        self.assertEqual(first["body"], second["body"])
        self.assertNotEqual(first["request_id"], second["request_id"])
        self.assertEqual(first["body"]["state"]["outbound"]["sequence"], 3)
        with self.assertRaises(AccessDenied):
            prepare_journal(desktop)

    def test_paired_application_ports_exchange_actual_a05_and_deny_mutation(self):
        # Exercise the exact socket entry points on loopback aliases when no
        # Docker exists. H44 uses a real internal bridge and Supervisor names.
        import socket
        from concurrent.futures import ThreadPoolExecutor
        from unittest.mock import patch
        from scripts import ltm2_haos_peer_bridge as bridge

        desktop = Path(self.enterContext(tempfile.TemporaryDirectory()))
        portal = Path(self.enterContext(tempfile.TemporaryDirectory()))
        prepare(portal, desktop)
        bridge.prepare_journal(desktop)
        addresses = {PORTAL: "127.0.0.2", DESKTOP: "127.0.0.3"}
        for mode, status in (("hello", 503), ("write", 404)):
            with socket.socket() as test_socket:
                test_socket.bind((addresses[PORTAL], 0))
                port = test_socket.getsockname()[1]
            from threading import Event
            ready = Event()
            with patch.object(bridge, "_address", addresses.__getitem__), patch.object(bridge, "PORT", port), \
                    patch.object(bridge, "print", lambda *_a, **_kw: ready.set(), create=True), ThreadPoolExecutor(1) as pool:
                server = pool.submit(bridge.portal_once, portal)
                self.assertTrue(ready.wait(5))
                client = bridge.desktop_once(desktop, mode, durable=(mode == "hello"))
                bridge.check(server.result(5), client, status)

    def test_existing_channel_capsules_only_report_authenticated_quarantine(self):
        import socket
        from concurrent.futures import ThreadPoolExecutor
        from threading import Event
        from unittest.mock import patch
        from scripts import ltm2_haos_peer_bridge as bridge

        desktop = Path(self.enterContext(tempfile.TemporaryDirectory()))
        portal = Path(self.enterContext(tempfile.TemporaryDirectory()))
        prepare(portal, desktop, channel=True)
        bridge.prepare_journal(desktop, channel=True)
        with self.assertRaises(AccessDenied):
            _metadata(portal)
        self.assertEqual(_metadata(portal, channel=True), _metadata(desktop, channel=True))
        hosts = {bridge.CHANNEL_PORTAL: "127.0.0.2", bridge.CHANNEL_DESKTOP: "127.0.0.3"}
        with socket.socket() as test_socket:
            test_socket.bind((hosts[bridge.CHANNEL_PORTAL], 0))
            port = test_socket.getsockname()[1]
        ready = Event()
        with patch.object(bridge, "_address", hosts.__getitem__), patch.object(bridge, "PORT", port), \
                patch.object(bridge, "print", lambda *_a, **_kw: ready.set(), create=True), ThreadPoolExecutor(1) as pool:
            receiver = pool.submit(bridge.portal_once, portal, bound=True, channel=True)
            self.assertTrue(ready.wait(5))
            self.assertEqual(bridge.channel_probe(desktop), "fixture_quarantined")
            self.assertFalse(receiver.result(timeout=5)["portal_domain_writes"])

    def test_existing_channel_service_accepts_a_restart_and_rechecks_ownership(self):
        import os
        import socket
        from concurrent.futures import ThreadPoolExecutor
        from queue import Queue
        from threading import Event
        from unittest.mock import patch
        from scripts import ltm2_haos_peer_bridge as bridge

        desktop = Path(self.enterContext(tempfile.TemporaryDirectory()))
        portal = Path(self.enterContext(tempfile.TemporaryDirectory()))
        prepare(portal, desktop, channel=True)
        bridge.prepare_journal(desktop, channel=True)
        hosts = {bridge.CHANNEL_PORTAL: "127.0.0.2", bridge.CHANNEL_DESKTOP: "127.0.0.3"}
        with socket.socket() as test_socket:
            test_socket.bind((hosts[bridge.CHANNEL_PORTAL], 0))
            port = test_socket.getsockname()[1]
        listening, stopped = Queue(), Event()
        with patch.dict(os.environ, LTM_PRIVATE_PAIR_CANDIDATE="0"), self.assertRaises(AccessDenied):
            bridge.serve_existing_channel(portal, stop=stopped)
        with (patch.dict(os.environ, LTM_PRIVATE_PAIR_CANDIDATE="1"),
              patch.object(bridge, "_address", hosts.__getitem__), patch.object(bridge, "PORT", port),
              ThreadPoolExecutor(max_workers=1) as pool):
            service = pool.submit(bridge.serve_existing_channel, portal, stop=stopped,
                                  on_ready=lambda: listening.put(True))
            try:
                listening.get(timeout=5)
                for _ in range(2):
                    self.assertEqual(bridge.channel_probe(desktop), "fixture_quarantined")
                    listening.get(timeout=5)
                # The service is still running, not a successful one-shot
                # that stops listening when Desktop next starts.
                self.assertFalse(service.done())
            finally:
                stopped.set()
            service.result(timeout=5)

    def test_existing_desktop_starts_contact_when_portal_becomes_ready_later(self):
        import os
        import socket
        from concurrent.futures import ThreadPoolExecutor
        from threading import Event, Lock
        from unittest.mock import patch
        from scripts.haos_beta10_upgrade.upgrade_entry import start_peer_contact
        from scripts import ltm2_haos_peer_bridge as bridge

        desktop = Path(self.enterContext(tempfile.TemporaryDirectory()))
        portal = Path(self.enterContext(tempfile.TemporaryDirectory()))
        prepare(portal, desktop, channel=True)
        bridge.prepare_journal(desktop, channel=True)
        hosts = {bridge.CHANNEL_PORTAL: "127.0.0.2", bridge.CHANNEL_DESKTOP: "127.0.0.3"}
        with socket.socket() as test_socket:
            test_socket.bind((hosts[bridge.CHANNEL_PORTAL], 0))
            port = test_socket.getsockname()[1]
        failed_before_portal_boot = Event()
        started, stop, contacted = Event(), Event(), Event()

        def probe():
            observation = bridge.channel_probe(desktop)
            if observation == "unverified":
                failed_before_portal_boot.set()
                if not started.wait(5):
                    return "unverified"
            return observation

        with (patch.dict(os.environ, LTM_PRIVATE_PAIR_CANDIDATE="1"),
              patch.object(bridge, "_address", hosts.__getitem__), patch.object(bridge, "PORT", port),
              ThreadPoolExecutor(max_workers=1) as pool, start_peer_contact(probe, Lock(), delays=(0, .1, .2),
                                                                          confirmed=contacted.set)):
            try:
                self.assertTrue(failed_before_portal_boot.wait(5))
                worker = pool.submit(bridge.serve_existing_channel, portal, stop=stop, on_ready=started.set)
                self.assertTrue(contacted.wait(5))
                self.assertFalse(worker.done())
            finally:
                stop.set()
                started.set()

    def test_paired_application_link_preserves_desktop_and_portal_socket_evidence(self):
        import socket
        from concurrent.futures import ThreadPoolExecutor
        from threading import Event
        from unittest.mock import patch
        from scripts import ltm2_haos_peer_bridge as bridge

        desktop = Path(self.enterContext(tempfile.TemporaryDirectory()))
        portal = Path(self.enterContext(tempfile.TemporaryDirectory()))
        prepare(portal, desktop)
        addresses = {PORTAL: "127.0.0.2", DESKTOP: "127.0.0.3"}
        with socket.socket() as test_socket:
            test_socket.bind((addresses[PORTAL], 0))
            port = test_socket.getsockname()[1]
        ready = Event()

        def run_portal():
            with bridge.portal_app_tls(portal, on_ready=ready.set) as (tls, link, binding, credential):
                self.assertEqual(tls.local_pin(link, binding=binding, credential_id=credential), binding.portal_pin)
                self.assertEqual(link.recv(4), b"test")
                link.sendall(b"okay")

        with patch.object(bridge, "_address", addresses.__getitem__), patch.object(bridge, "PORT", port), \
                ThreadPoolExecutor(max_workers=1) as pool:
            other = pool.submit(run_portal)
            self.assertTrue(ready.wait(5))
            with bridge.desktop_app_tls(desktop) as (store, link, credential):
                self.assertEqual(store.authorize_transport(link, credential).portal_pin, _metadata(portal)[0].portal_pin)
                link.sendall(b"test")
                self.assertEqual(link.recv(4), b"okay")
            other.result(timeout=5)

    def test_witnessed_offer_from_desktop_remains_acknowledged_after_reopen(self):
        import os
        import secrets
        import socket
        import subprocess
        import sys
        from concurrent.futures import ThreadPoolExecutor
        from contextlib import closing, ExitStack
        from hashlib import sha256
        from multiprocessing import get_context
        import json
        from threading import Event
        from unittest.mock import patch
        from uuid import uuid4

        from distrikt.app.desktop_outbox import delivery_high, guard_path, read_guard
        from portal.assignment_inbox import SyntheticInbox, _read_guard
        from portal.access_policy import Session
        from portal.card_assignments import _pack
        from portal.content_transport import VerifiedEnvelope
        from portal.fixtures import fixture_id
        from portal.account_administration import AccountAdministration, AccountCommand
        from scripts import ltm2_haos_peer_bridge as bridge, ltm2_haos_portal_app as portal_app
        from scripts.ltm2_fictional_pair_marker import open_pair_marker

        if os.environ.get("LTM_G41_WORKERD") != "1":
            self.skipTest("requires isolated independent workerd marker")
        existing = os.environ.get("LTM_HAOS_PEER_EXISTING") == "1"
        with_browser = os.environ.get("LTM_HAOS_PEER_EXISTING_BROWSER") == "1"
        if existing:
            from portal.container import haos_preview as portal_app
        if with_browser:
            self.assertTrue(existing and os.environ.get("LTM_HAOS_PEER_PORTAL_STAGE"))
        if staged := os.environ.get("LTM_HAOS_PEER_PORTAL_STAGE"):
            self.assertTrue(Path(portal_app.__file__).resolve().is_relative_to(Path(staged)))
            self.assertTrue(Path(bridge.__file__).resolve().is_relative_to(Path(staged)))
            self.assertTrue(Path(sys.modules[SyntheticInbox.__module__].__file__).resolve().is_relative_to(Path(staged)))
            # The independent fixture runner remains outside both app archives.
            runner = Path(__file__).resolve().parents[2] / "scripts/g41-fictional-marker/fixture-bridge.mjs"
            self.enterContext(patch(open_pair_marker.__module__ + ".BRIDGE", runner))
        container = os.environ.get("LTM_HAOS_PEER_CONTAINER") == "1"
        desktop_parent = Path("/pair-data") if container else Path(self.enterContext(tempfile.TemporaryDirectory()))
        desktop = desktop_parent / "ltm-desktop-peer-fictional-beta1"
        desktop.mkdir(mode=0o700)
        capsule = Path(self.enterContext(tempfile.TemporaryDirectory()))
        slot = Path(self.enterContext(tempfile.TemporaryDirectory(prefix="ltm-portal-b08-", dir="/tmp")))
        witness = Path(self.enterContext(tempfile.TemporaryDirectory(dir="/pair-witness" if container else None)))
        prepare(capsule, desktop, channel=existing)
        options = slot / "options.json"
        bridge._write(options, b'{"profile":"fictional_peer_only","origin":""}')
        binding, credential = _metadata(capsule, channel=existing)
        path = slot / "portal.sqlite3"
        bridge._write(path, (capsule / path.name).read_bytes())
        key = bridge.Ed25519PublicKey.from_public_bytes((capsule / "admin.pub").read_bytes())
        registry = bridge.PairingRegistry(path, admin_public_key=key, deadlines=bridge.DeadlineBook())
        tls = bridge.BoundPortalTLS(ca_file=capsule/"ca.pem", cert_file=capsule/"app.pem",
                                    key_file=capsule/"app.key")
        streams = tuple(str(uuid4()) for _ in range(2))
        receipt_key = secrets.token_bytes(32)
        inbox = SyntheticInbox(path, registry, binding, credential, *streams, witness_key=receipt_key, tls=tls)
        with inbox._db() as db:
            if existing:
                publisher, group = db.execute("SELECT publisher_id,group_id FROM publishers WHERE publisher_id=?",
                                              (fixture_id("publisher", 1),)).fetchone()
                account = fixture_id("account", 1)
            else:
                publisher, group = db.execute("SELECT publisher_id,group_id FROM publishers ORDER BY publisher_id LIMIT 1").fetchone()
                account = str(uuid4())
            db.execute("BEGIN IMMEDIATE")
            admin = AccountAdministration(db, verify_desktop=lambda c, i, e:
                (c.account_id, c.publisher_id, i, e) == (account, publisher, binding.portal_id, binding.epoch_id))
            admin.apply(AccountCommand("create", account, publisher, 0, 1))
            admin.apply(AccountCommand("snapshot", account, publisher, 1, 1, role="publisher", group_id=group,
                                       enabled=True))
            db.commit()
        inbox.provision()
        root = desktop / "journal"
        with closing(bridge.Store(root)) as store:
            card = store.mutate("card.save", {"number": "TEST-BRIDGE", "kind": "By",
                "name": "TEST-D21-HAOS-BRIDGE", "temporary": True})["id"]
            local_publisher = store.mutate("publisher.save", {"name": "TEST-D21-PUBLISHER"})["id"]
            bridge.provision(store, [(card, "desktop")], identity=(*binding.identity()[:3], streams[0]),
                account_mappings={local_publisher: (publisher, account)}, inbound=True, reconciliation=True,
                delivery=(streams[1], sha256(receipt_key).hexdigest()), contract_version=bridge.V2)

        def return_card(inbox, link, original):
            from scripts.ltm2_fictional_sync_witness import CommittedSource
            if existing:
                self.assertEqual(original._accounts, {(account, publisher)})
                proof = original
            else:
                proof = CommittedSource(original.snapshot, original.window, registry=original._registry, binding=binding,
                    credential_id=credential, desktop_stream=streams[0], portal_stream=streams[1],
                    accounts=[(account, publisher)], ib_enabled=False)
            card = proof.snapshot["events"][1]["payload"]
            session = Session(account, publisher, binding.portal_id, binding.epoch_id, 1, "authenticated")
            def evidence(operation, **fields):
                body = _pack({**{k: card[k] for k in ("card_id","generation","card_revision","projection_revision")},
                              "idempotency_key": str(uuid4()), **fields})
                now = int(registry.clock())
                return VerifiedEnvelope(operation=operation, body=body, payload_sha256=sha256(body).hexdigest(),
                    request_id=str(uuid4()), operation_id=str(uuid4()), client_id=str(uuid4()),
                    signing_kid="test", encryption_kid="test", installation_id=binding.portal_id,
                    epoch_id=binding.epoch_id, session_id=str(uuid4()), auth_revision=1,
                    origin="https://test.invalid", server_signing_kid="test", server_encryption_kid="test",
                    nonce_id=str(uuid4()), issued_at=now, expires_at=now+15, request_hash="test",
                    contract_version=binding.contract_version)
            loan = inbox.domain("claim", connection=link, source=proof, session=session, evidence=evidence("cards.claim"))
            closed = inbox.domain("return", connection=link, source=proof, session=session,
                evidence=evidence("loans.return", loan_id=loan["loan_id"], loan_revision=1, cycle_revision=1,
                                  auth_revision=1, complete=False))
            self.assertTrue(closed["closed"])

        portal_alias, desktop_alias = (bridge.CHANNEL_PORTAL, bridge.CHANNEL_DESKTOP) if existing else (PORTAL, DESKTOP)
        addresses = {portal_alias: "127.0.0.2", desktop_alias: "127.0.0.3"}

        def trial_port():
            if container:
                return bridge.PORT
            with socket.socket() as test_socket:
                test_socket.bind((addresses[portal_alias], 0))
                return test_socket.getsockname()[1]

        port = trial_port()
        ready = Event()
        def open_marker():
            return open_pair_marker(witness, independent_of=(desktop, slot, capsule))

        with ExitStack() as marker_lifetime, ThreadPoolExecutor(max_workers=1) as portal_worker, ExitStack() as lifetime:
            marker = marker_lifetime.enter_context(open_marker())
            browser_offer = None
            if with_browser:
                bundle = (Path(staged) / "content.mjs").read_bytes()
                browser = _packaged_beta_browser(portal_app, bundle)
                browser_offer = portal_worker.submit(browser.__enter__).result(timeout=18)
                lifetime.callback(lambda: portal_worker.submit(browser.__exit__, None, None, None).result(timeout=8))
            marker.provision(read_guard(guard_path(root))["state"], _read_guard(inbox.guard))
            with closing(bridge.open_fixture(root, contract_version=bridge.V2,
                         fixture_marker=marker.participant("desktop"))) as store:
                with store.transaction():
                    store._desktop_outbox.stage_assignment(card, expected_revision=1,
                        paper_removed=True, auth_revision=None)
            from multiprocessing.connection import wait
            spawn = get_context()
            from time import monotonic
            source_root = Path(__file__).resolve().parents[2]
            if not container:
                from scripts import stage_haos_desktop_beta
                revision = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=source_root, text=True).strip()
                package_root = Path(self.enterContext(tempfile.TemporaryDirectory(prefix="ltm-haos-app-stage-")))
                if existing:
                    from scripts import stage_private_haos_beta10_upgrade as upgrade
                    package = upgrade.stage(revision, package_root / "app", paired_connection=True) / "distrikt"
                    # The exact staged tree retains the same app directory; the
                    # Dockerfile copies it to /opt/distrikt/distrikt/app.
                    (package / "distrikt").mkdir()
                    (package / "distrikt" / "app").symlink_to(package / "app", target_is_directory=True)
                else:
                    package = stage_haos_desktop_beta.stage(revision, package_root / "app")
                inherited = [p for p in os.environ.get("PYTHONPATH", "").split(os.pathsep)
                             if p and Path(p).is_absolute()]
                env = dict(os.environ, PYTHONPATH=os.pathsep.join(map(str, [
                    package, package / "distrikt/app", *inherited])))
                if existing:
                    env["LTM_PRIVATE_PAIR_CANDIDATE"] = "1"

            captured = []
            def exchange(operation, original=None):
                def read_offer():
                    self.assertTrue(portal_handoff.poll(5), "Desktop offer was absent")
                    raw = portal_handoff.recv_bytes(128 * 1024)
                    captured.append(raw)
                    return raw

                def serve():
                    kwargs = dict(marker=marker, receipt_key=receipt_key, read_offer=read_offer,
                        give_receipt=lambda data: portal_handoff.send_bytes(_pack(data)), on_ready=ready.set)
                    if existing:
                        launch = portal_app.run_existing_channel_fixture
                        app_args = (capsule,)
                    else:
                        launch = portal_app.serve_peer_fixture
                        app_args = (options, capsule)
                    if operation == "offer":
                        return launch(*app_args, "offer", db_path=path, desktop_stream=streams[0],
                                      portal_stream=streams[1],
                                      on_issued=lambda *parts: portal_worker.submit(browser_offer or return_card, *parts).result(timeout=7),
                                      **kwargs)
                    if existing and original is None:
                        return launch(*app_args, "resume-return", db_path=path, desktop_stream=streams[0],
                                      portal_stream=streams[1], **kwargs)
                    return launch(*app_args, "return", original=original, **kwargs)

                from contextlib import ExitStack
                from multiprocessing.connection import Connection
                ready.clear()
                with ExitStack() as stack:
                    if container:
                        listeners = []
                        for role in ("marker", "handoff"):
                            endpoint = Path(f"/pair-control/{role}-{operation}.sock")
                            listener = stack.enter_context(socket.socket(socket.AF_UNIX))
                            listener.bind(str(endpoint))
                            endpoint.chmod(0o600)
                            listener.listen(1)
                            listener.settimeout(8)
                            stack.callback(endpoint.unlink, missing_ok=True)
                            listeners.append(listener)
                    else:
                        boss, worker = spawn.Pipe()
                        portal_handoff, desktop_handoff = spawn.Pipe()
                        stack.enter_context(boss)
                        stack.enter_context(portal_handoff)
                        stack.enter_context(patch.object(bridge, "_address", addresses.__getitem__))
                        stack.enter_context(patch.object(bridge, "PORT", port))
                    pool = stack.enter_context(ThreadPoolExecutor(max_workers=1))
                    if container:
                        boss, portal_handoff = [
                            stack.enter_context(Connection(listener.accept()[0].detach())) for listener in listeners]
                    receiver = pool.submit(serve)
                    if not ready.wait(8):
                        if receiver.done():
                            receiver.result()
                        self.fail("Scoped Portal peer never opened its internal listener")
                    process = None
                    if not container:
                        process = subprocess.Popen([sys.executable, "-P",
                            str(source_root / "tests/integration/haos_staged_desktop_first_offer.py"),
                            str(package), str(desktop), str(port), str(worker.fileno()), str(desktop_handoff.fileno())],
                            pass_fds=(worker.fileno(), desktop_handoff.fileno()), cwd=package, env=env)
                        worker.close()
                        desktop_handoff.close()
                    try:
                        portal_handoff.send_bytes(_pack({"addresses": addresses, "receipt_key": receipt_key.hex(),
                                                         "operation": operation}))
                        deadline = monotonic() + 16
                        participant = marker.participant("desktop")
                        while True:
                            channels = wait([boss], timeout=max(0, deadline - monotonic()))
                            self.assertTrue(boss in channels, "Desktop marker call timed out")
                            try:
                                call = json.loads(boss.recv_bytes(8192))
                            except EOFError:
                                break
                            self.assertEqual(call.keys(), {"op", "commit_id", "state"})
                            self.assertTrue(participant(**call))
                            boss.send_bytes(b"ok")
                        result = receiver.result(timeout=8)
                        if process is not None:
                            self.assertEqual(process.wait(timeout=3), 0)
                        self.assertTrue(portal_handoff.poll(1))
                        return json.loads(portal_handoff.recv_bytes(8192))["result"], result
                    finally:
                        if process is not None and process.poll() is None:
                            process.kill()
                            process.wait(timeout=3)

            commit, original = exchange("offer")
            if existing:
                from scripts.ltm2_fictional_a05_exchange import _decode_offer

                raw = captured[0]
                with self.assertRaises(AccessDenied):
                    _decode_offer(raw, inbox, original.window)
                for field in ("beta_actor_tag", "state"):
                    changed = json.loads(raw)
                    if field == "state":
                        changed[field]["guard_revision"] += 1
                    else:
                        changed.pop(field)
                    with self.assertRaises(AccessDenied):
                        _decode_offer(_pack(changed), inbox, original.window, allow_beta_actor=True)
                # Simulate the original app session ending before delivery:
                # only persistent journal state and the independent witness
                # survive. Reopen with a fresh pairing deadline book.
                original = None
                marker_lifetime.close()
                marker = marker_lifetime.enter_context(open_marker())
                marker.resume(read_guard(guard_path(root))["state"], _read_guard(inbox.guard))
            port = trial_port()
            returned, _ = exchange("return", original=original)
            self.assertEqual(returned["contiguous_sequence"], 2)

        with open_pair_marker(witness, independent_of=(desktop, slot, capsule)) as reopened:
            reopened.resume(read_guard(guard_path(root))["state"], _read_guard(inbox.guard))
            with closing(bridge.open_fixture(root, contract_version=bridge.V2,
                         fixture_marker=reopened.participant("desktop"))) as restarted:
                outbox = restarted._desktop_outbox
                self.assertEqual(delivery_high(outbox.db), 3)
                row = outbox.db.execute("SELECT commit_id,json_extract(envelope,'$.event_type') FROM d23_inbox WHERE sequence=2").fetchone()
                self.assertEqual(tuple(row), (returned["commit_id"], "digital.return"))
                with inbox._db() as db:
                    self.assertEqual(db.execute("SELECT commit_id FROM d21_batches").fetchone(), (commit,))


    def test_exact_packaged_portal_reads_the_staged_desktop_offer(self):
        import json
        import os
        import subprocess
        import sys
        import tarfile
        from scripts import stage_haos_portal_app

        bundle = os.environ.get("LTM_G41_PACKAGED_BUNDLE")
        if not bundle or os.environ.get("LTM_G41_WORKERD") != "1":
            self.skipTest("requires both HAOS staged sources and independent workerd")
        root = Path(self.enterContext(tempfile.TemporaryDirectory(prefix="ltm-haos-portal-stage-")))
        package = stage_haos_portal_app.stage(bundle, output_parent=root)
        stage = json.loads((package / "stage.json").read_text())
        source_root = Path(__file__).resolve().parents[2]
        revision = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=source_root, text=True).strip()
        self.assertEqual(stage["source_revision"], revision)
        self.assertFalse(stage["publishable"])
        extracted = root / "ltm2-fictional-v2"
        with tarfile.open(package / stage["archive"]) as archive:
            archive.extractall(root, filter="data")
        inherited = [p for p in os.environ.get("PYTHONPATH", "").split(os.pathsep)
                     if p and Path(p).is_absolute()]
        env = dict(os.environ, LTM_HAOS_PEER_PORTAL_STAGE=str(extracted),
                   PYTHONPATH=os.pathsep.join(map(str, [extracted, source_root,
                       source_root / "distrikt/app", *inherited])))
        result = subprocess.run([sys.executable, "-P", "-m", "unittest", "discover",
            "-s", "tests/integration", "-p", Path(__file__).name, "-k", "witnessed_offer", "-v"],
            cwd=source_root, env=env, capture_output=True, text=True, timeout=30)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("test_witnessed_offer_from_desktop_remains_acknowledged_after_reopen", result.stderr)
        self.assertIn("... ok", result.stderr)


    def test_existing_beta_two_staged_apps_share_a_single_browser_offer(self):
        import hashlib
        import json
        import os
        import socket
        import subprocess
        import sys
        from scripts import stage_haos_device_preview

        bundle = os.environ.get("B62_BROWSER_BUNDLE")
        if not bundle or os.environ.get("LTM_G41_WORKERD") != "1":
            self.skipTest("requires isolated Chromium, browser bundle, and workerd")
        try:
            with socket.socket(socket.AF_UNIX):
                pass
        except PermissionError:
            self.skipTest("Runner disallows private Unix sockets")
        root = Path(self.enterContext(tempfile.TemporaryDirectory(prefix="ltm-haos-existing-browser-stage-")))
        source = Path(__file__).resolve().parents[2]
        revision = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=source, text=True).strip()
        stage = stage_haos_device_preview.stage(bundle, expected_revision=revision, output_parent=root,
            expected_bundle_sha256=hashlib.sha256(Path(bundle).read_bytes()).hexdigest(),
            public_tunnel=True, paired_connection=True)
        self.assertEqual(stage.name, "ltm_portal_fixture_preview")
        previous = json.loads(stage_haos_device_preview.preview.git("show",
            stage_haos_device_preview.PUBLIC_BASE + ":ltm_portal_fixture_preview/config.json"))
        candidate = json.loads((stage / "config.json").read_text())
        observed = json.loads((stage / "stage.json").read_text())
        expected = dict(previous, version=stage_haos_device_preview.PAIRED_VERSION,
            options=dict(previous["options"], congregation_peer_transport=False),
            schema=dict(previous["schema"], congregation_peer_transport="bool",
                        peer_fingerprint="str?", version_origin="str?", version_token="password?",
                        card_version_token="password?"))
        self.assertEqual(candidate, expected)
        self.assertGreater(tuple(map(int, candidate["version"].split("."))),
                           tuple(map(int, previous["version"].split("."))))
        self.assertEqual(observed["store_source"], stage_haos_device_preview.PUBLIC_SOURCE)
        self.assertFalse(observed["supervisor_install_verified"])
        self.assertEqual((stage.parent / "repository.yaml").read_bytes(),
                         stage_haos_device_preview.preview.git("show", stage_haos_device_preview.PUBLIC_BASE + ":repository.yaml"))
        inherited = [p for p in os.environ.get("PYTHONPATH", "").split(os.pathsep)
                     if p and Path(p).is_absolute()]
        env = dict(os.environ, LTM_PRIVATE_PAIR_CANDIDATE="1", LTM_HAOS_PEER_EXISTING="1",
                   LTM_HAOS_PEER_EXISTING_BROWSER="1", LTM_HAOS_PEER_PORTAL_STAGE=str(stage),
                   PYTHONPATH=os.pathsep.join(map(str, [stage, source, source / "distrikt/app", *inherited])))
        result = subprocess.run([sys.executable, "-P", "-m", "unittest", "discover",
            "-s", "tests/integration", "-p", Path(__file__).name, "-k", "witnessed_offer", "-v"],
            cwd=source, env=env, capture_output=True, text=True, timeout=50)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("test_witnessed_offer_from_desktop_remains_acknowledged_after_reopen", result.stderr)
        self.assertIn("Ran 1 test", result.stderr)
        self.assertNotIn("skipped", result.stderr)
        self.assertIn("\nOK", result.stderr)


class InstalledPairControlFrameTests(TestCase):
    def test_group_transfer_opcodes_fit_the_installed_fixed_width_reader(self):
        from portal import haos_peer_transport as peer

        operations=(peer.ACCOUNT_SCOPE_REQUEST,peer.GROUP_INTENT_WAKE_REQUEST,
                    peer.GROUP_IB_FENCE_REQUEST,peer.GROUP_IB_SCOPE_REQUEST,
                    peer.GROUP_RETIRED_SCOPE,*peer._GROUP_POST_RETIRE)
        self.assertEqual(len(set(operations)),len(operations))
        for operation in operations:
            with self.subTest(operation=operation):
                self.assertEqual(len(operation),len(peer.REQUEST))
                self.assertTrue(operation.endswith(b"\r\n\r\n"))

    def test_supervisor_relay_selects_the_local_socket_and_pipes(self):
        import io
        from types import SimpleNamespace
        from unittest.mock import patch, MagicMock

        import haos_ci_fixture_service as service

        socket_context = MagicMock()
        channel = socket_context.__enter__.return_value
        channel.recv.side_effect = [b"fixture frame", b""]
        reads = iter([[19], [channel], [channel]])

        def select_ready(readable, writable, exceptional, timeout):
            self.assertEqual(readable, [19, channel])
            self.assertEqual((writable, exceptional), ([], []))
            self.assertTrue(0 < timeout <= 55)
            return next(reads), [], []

        stdout = io.BytesIO()
        with (patch.object(service, "sys", SimpleNamespace(stdin=SimpleNamespace(fileno=lambda: 19),
                                                           stdout=SimpleNamespace(buffer=stdout))),
              patch.object(service.socket, "socket", return_value=socket_context),
              patch.object(service, "_peer_uid") as peer,
              patch.object(service.select, "select", side_effect=select_ready),
              patch.object(service.os, "read", return_value=b"fixture input")):
            service._relay(10002)
        channel.connect.assert_called_once_with(str(service.CONTROL))
        peer.assert_called_once_with(channel, 10002)
        channel.sendall.assert_called_once_with(b"fixture input")
        self.assertEqual(stdout.getvalue(), b"fixture frame")

    def test_isolated_witness_and_offer_channels_cross_a_real_process_boundary(self):
        import subprocess
        import sys
        from pathlib import Path
        from haos_pair_stdio import FixtureFrames

        child = """
import sys
from haos_pair_stdio import FixtureFrames
wire = FixtureFrames(sys.stdin.buffer, sys.stdout.buffer)
assert wire.request("marker", b"verify-stopped-pair") == b"ok"
assert wire.request("handoff", b"offer") == b"receipt"
wire.send("phase", b"done")
"""
        env = dict(os.environ, PYTHONPATH=str(Path(__file__).resolve().parent))
        with subprocess.Popen([sys.executable, "-P", "-c", child], env=env,
                              stdin=subprocess.PIPE, stdout=subprocess.PIPE) as worker:
            wire = FixtureFrames(worker.stdout, worker.stdin)
            self.assertEqual(wire.read(timeout=5), ("marker", b"verify-stopped-pair"))
            wire.send("marker", b"ok")
            self.assertEqual(wire.read(timeout=5), ("handoff", b"offer"))
            wire.send("handoff", b"receipt")
            self.assertEqual(wire.read(timeout=5), ("phase", b"done"))
            self.assertEqual(worker.wait(timeout=5), 0)

    def test_partial_frame_cannot_hold_the_witness_open(self):
        from haos_pair_stdio import FixtureFrames, FRAME_LIMIT

        read, write = os.pipe()
        with os.fdopen(read, "rb") as source, os.fdopen(write, "wb") as sink:
            wire = FixtureFrames(source, sink)
            with self.assertRaises(ValueError):
                wire.send("unexpected", b"data")
            with self.assertRaises(ValueError):
                wire.send("handoff", b"x" * FRAME_LIMIT)
            sink.write(b'["marker","')
            sink.flush()
            with self.assertRaises(TimeoutError):
                wire.read(timeout=0.1)

    def test_idle_reader_cannot_hold_the_sending_process_open(self):
        from haos_pair_stdio import FixtureFrames, PAYLOAD_LIMIT

        read, write = os.pipe()
        with os.fdopen(read, "rb") as source, os.fdopen(write, "wb") as sink:
            wire = FixtureFrames(source, sink)
            with self.assertRaises(TimeoutError):
                wire.send("handoff", b"x" * PAYLOAD_LIMIT, timeout=0.1)

    def test_outer_runner_witness_only_allows_the_app_holding_a_change(self):
        import json
        from uuid import uuid4
        from haos_pair_stdio import InstalledPairWitness
        from scripts.ltm2_fictional_pair_marker import _open_pair_marker_rpc

        if os.environ.get("LTM_G41_WORKERD") != "1":
            self.skipTest("requires isolated independent workerd marker")
        store = Path(self.enterContext(tempfile.TemporaryDirectory()))
        desktop = {"guard_revision": 1, "fixture": "desktop"}
        portal = {"state": {"revision": 1}, "fixture": "portal"}
        current = {**desktop, "guard_revision": 2}
        ticket = str(uuid4())

        def frame(op, commit_id, state):
            return json.dumps({"op": op, "commit_id": commit_id, "state": state}).encode()

        with _open_pair_marker_rpc(store, independent_of=()) as rpc:
            remote = InstalledPairWitness(rpc, desktop=desktop, portal=portal)
            self.assertEqual(remote.state("desktop", frame("verify", None, desktop)), b"ok")
            self.assertEqual(remote.state("desktop", frame("prepare", ticket, desktop)), b"ok")
            with self.assertRaises(ValueError):
                remote.state("portal", frame("finish", ticket, portal))
            with self.assertRaises(ValueError):
                remote.state("portal", frame("verify", None, portal))
            self.assertEqual(remote.state("desktop", frame("finish", ticket, current)), b"ok")
            with self.assertRaises(ValueError):
                remote.state("desktop", frame("verify", None, desktop))
            self.assertEqual(remote.state("desktop", frame("verify", None, current)), b"ok")
            with remote.desktop_offer():
                self.assertEqual(remote.state("desktop", frame("verify", None, current)), b"ok")
                with self.assertRaises(ValueError):
                    remote.state("desktop", frame("prepare", str(uuid4()), current))

    def test_outer_runner_reopens_only_the_current_pair_without_reset(self):
        import json
        from uuid import uuid4
        from haos_pair_stdio import InstalledPairWitness
        from scripts.ltm2_fictional_pair_marker import _open_pair_marker_rpc

        if os.environ.get("LTM_G41_WORKERD") != "1":
            self.skipTest("requires isolated independent workerd marker")
        store = Path(self.enterContext(tempfile.TemporaryDirectory()))
        desktop = {"guard_revision": 1, "fixture": "desktop"}
        portal = {"state": {"revision": 1}, "fixture": "portal"}
        current = {**desktop, "guard_revision": 2}

        def frame(op, commit_id, state):
            return json.dumps({"op": op, "commit_id": commit_id, "state": state}).encode()

        with _open_pair_marker_rpc(store, independent_of=()) as rpc:
            with self.assertRaises(ValueError):
                InstalledPairWitness.open_existing(rpc, desktop=desktop, portal=portal)
            witness = InstalledPairWitness(rpc, desktop=desktop, portal=portal)
            ticket = str(uuid4())
            witness.state("desktop", frame("prepare", ticket, desktop))
            witness.state("desktop", frame("finish", ticket, current))

        with _open_pair_marker_rpc(store, independent_of=()) as rpc:
            with self.assertRaises(ValueError):
                InstalledPairWitness.open_existing(rpc, desktop=desktop, portal=portal)
            witness = InstalledPairWitness.open_existing(rpc, desktop=current, portal=portal)
            self.assertEqual(witness.state("portal", frame("verify", None, portal)), b"ok")
            witness.state("desktop", frame("prepare", str(uuid4()), current))

        with _open_pair_marker_rpc(store, independent_of=()) as rpc:
            with self.assertRaises(ValueError):
                InstalledPairWitness.open_existing(rpc, desktop=current, portal=portal)
