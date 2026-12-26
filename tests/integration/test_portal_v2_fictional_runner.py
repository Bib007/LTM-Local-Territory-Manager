"""Check the real-clock fictional V2 pairing entrypoint and cleanup."""
import os
from pathlib import Path
import tempfile
import time
import unittest

from scripts.ltm2_v2_fictional_pair import pair_trial, pair_trial_link
from test_portal_d19_pairing import material


class TrialPairTest(unittest.TestCase):
    def test_isolated_real_clock_pairing_and_cleanup(self):
        with tempfile.TemporaryDirectory() as work:
            folder = Path(work)
            pins = material(folder)
            args = dict(desktop_cert=folder / "desktop.pem", desktop_key=folder / "desktop.key",
                        portal_cert=folder / "portal.pem", portal_key=folder / "portal.key")
            with pair_trial(**args) as (first, registry, binding, credential):
                self.assertTrue(first.is_file())
                self.assertEqual(binding.contract_version, "2.0.0")
                self.assertEqual((binding.desktop_pin, binding.portal_pin), (pins["desktop"], pins["portal"]))
                self.assertLess(abs(registry.clock() - time.time()), 2)
                self.assertTrue(credential)
                with pair_trial(**args) as (second, _, other, _):
                    self.assertNotEqual(first, second)
                    self.assertNotEqual(binding.identity(), other.identity())
                self.assertFalse(second.exists())
                self.assertTrue(first.exists())
            self.assertFalse(first.exists())

    def test_trial_link_is_real_pinned_mutual_tls_on_loopback(self):
        with tempfile.TemporaryDirectory() as work:
            folder = Path(work)
            material(folder)
            args = dict(peer_ca=folder / "ca.pem",
                        desktop_cert=folder / "desktop.pem", desktop_key=folder / "desktop.key",
                        portal_cert=folder / "portal.pem", portal_key=folder / "portal.key")
            with pair_trial_link(**args) as (path, _, binding, credential, desktop, tls, client, server):
                self.assertEqual(client.getpeername()[0], "127.0.0.1")
                self.assertEqual(server.getpeername()[0], "127.0.0.1")
                self.assertEqual(desktop.authorize_transport(client, credential).portal_pin, binding.portal_pin)
                self.assertEqual(tls.local_pin(server, binding=binding, credential_id=credential), binding.portal_pin)
                self.assertEqual(client.version(), "TLSv1.3")
                client.sendall(b"fixture")
                self.assertEqual(server.recv(7), b"fixture")
            self.assertFalse(path.exists())
            self.assertEqual((client.fileno(), server.fileno()), (-1, -1))

    def test_workspace_mints_invitation_only_from_real_received_desktop_intent(self):
        from portal.card_assignments import _pack
        from portal.fixture_v2_channel import _FixtureV2AuthTransport, _open_fixture_v2_channel
        from scripts.ltm2_v2_fictional_workspace import fictional_workspace

        with tempfile.TemporaryDirectory() as work:
            folder = Path(work)
            material(folder)
            args = dict(peer_ca=folder / "ca.pem",
                        desktop_cert=folder / "desktop.pem", desktop_key=folder / "desktop.key",
                        portal_cert=folder / "portal.pem", portal_key=folder / "portal.key")
            with fictional_workspace(**args) as (inbox, peer, source, account, reconcile):
                event = source.snapshot["events"][-1]
                self.assertEqual(event["event_type"], "account.invite")
                self.assertEqual(event["payload"]["account_id"], account)
                with _open_fixture_v2_channel(inbox, connection=peer, source=source,
                                              origin="https://ltm-portal-fixture.test:18443") as channel:
                    transport = _FixtureV2AuthTransport(channel, synthetic_ib_display=True)
                    self.assertTrue(transport._issue_committed_desktop_invitation(_pack(event)))
                self.assertIsNone(reconcile())

    def test_real_clock_workspace_delivers_three_committed_card_actions_to_desktop(self):
        self._real_clock_workspace_delivers_actions()

    @unittest.skipUnless(os.environ.get("LTM_G41_WORKERD") == "1", "requires local workerd")
    def test_real_clock_workspace_with_persistent_pair_marker(self):
        with tempfile.TemporaryDirectory(prefix="ltm-g41-witness-") as directory:
            self._real_clock_workspace_delivers_actions(marker_dir=Path(directory))

    def _real_clock_workspace_delivers_actions(self, *, marker_dir=None):
        from dataclasses import replace
        from datetime import datetime
        from zoneinfo import ZoneInfo
        from hashlib import sha256
        from uuid import uuid4

        from portal.access_policy import Session
        from portal.card_assignments import _pack
        from portal.content_transport import VerifiedEnvelope
        from portal.fixtures import fixture_id
        from scripts.ltm2_v2_fictional_workspace import fictional_workspace

        def uid():
            return str(uuid4())

        with tempfile.TemporaryDirectory() as work:
            folder = Path(work)
            material(folder)
            args = dict(peer_ca=folder / "ca.pem",
                        desktop_cert=folder / "desktop.pem", desktop_key=folder / "desktop.key",
                        portal_cert=folder / "portal.pem", portal_key=folder / "portal.key")
            with fictional_workspace(marker_dir=marker_dir, **args) as (inbox, peer, source, account, reconcile):
                binding = source.binding
                projection = next(e["payload"] for e in source.snapshot["events"]
                                  if e["event_type"] == "card.projection.upsert")
                body = {key: projection[key] for key in
                        ("card_id", "generation", "card_revision", "projection_revision")}
                raw = _pack(dict(body, idempotency_key=uid()))
                now = int(time.time())
                revision = source.snapshot["events"][-1]["payload"]["auth_revision"]
                evidence = VerifiedEnvelope(
                    operation="cards.claim", body=raw, payload_sha256=sha256(raw).hexdigest(),
                    request_id=uid(), operation_id=uid(), client_id=uid(), signing_kid="test",
                    encryption_kid="test", installation_id=binding.portal_id, epoch_id=binding.epoch_id,
                    session_id=uid(), auth_revision=revision, origin="https://test.invalid",
                    server_signing_kid="test", server_encryption_kid="test", nonce_id=uid(),
                    issued_at=now, expires_at=now+30, request_hash="test", contract_version="2.0.0",
                )
                session = Session(account, fixture_id("publisher", 1), binding.portal_id,
                                  binding.epoch_id, revision, "authenticated")
                def execute(operation, proof):
                    return inbox.domain(operation, connection=peer, source=source, session=session, evidence=proof)

                def action(name, loan, **extra):
                    payload = _pack(dict(body, loan_id=loan["loan_id"], loan_revision=loan["loan_revision"],
                                         cycle_revision=loan["cycle_revision"], auth_revision=revision,
                                         idempotency_key=uid(), **extra))
                    return replace(evidence, operation=name, body=payload, payload_sha256=sha256(payload).hexdigest(),
                                   request_id=uid(), operation_id=uid(), nonce_id=uid())

                loan = execute("claim", evidence)
                day = datetime.now(ZoneInfo("Europe/Copenhagen")).date().isoformat()
                kept = execute("retain", action("loans.retain", loan, completion_date=day))
                latest = dict(loan, loan_revision=kept["loan_revision"], cycle_revision=kept["cycle_revision"])
                closed = execute("return", action("loans.return", latest, complete=False))
                self.assertTrue(closed["closed"])
                receipt = reconcile()
                self.assertEqual(receipt["contiguous_sequence"], 3)
                self.assertEqual(receipt["committed_watermark"], 3)
                self.assertTrue(receipt["commit_id"])

    def test_trial_starts_real_https_without_serving_the_invitation_or_pin(self):
        from concurrent.futures import ThreadPoolExecutor
        import socket
        import ssl
        from urllib.parse import urlsplit

        from cryptography.hazmat.primitives import serialization
        from portal.config import PRIVATE_FIXTURE_RP
        from scripts.ltm2_v2_fictional_run import run_trial
        from test_portal_private_https_preflight import FixtureCA, issue

        ca = FixtureCA()
        ca.addCleanup = self.addCleanup
        ca.setUp()
        name = PRIVATE_FIXTURE_RP
        cert = issue(name, ca.key, ca.ca.subject, ca.ca_key, san=name)
        chain = ca.write("CERT.pem", cert.public_bytes(serialization.Encoding.PEM))
        material(ca.root)

        def open_page(server, url, invitation):
            try:
                self.assertTrue(invitation)
                target = urlsplit(url)
                pin = target.fragment.split("=")[1]
                for _ in range(120):
                    if server.started:
                        break
                    time.sleep(.025)
                self.assertTrue(server.started)
                context = ssl.create_default_context(cafile=str(ca.ca_path))
                context.hostname_checks_common_name = False
                with socket.create_connection(("127.0.0.1", target.port), timeout=3) as raw:
                    with context.wrap_socket(raw, server_hostname=name) as peer:
                        peer.sendall((f"GET /fixture-v2-sign-in HTTP/1.1\r\nHost: {target.netloc}\r\n"
                                      "Connection: close\r\n\r\n").encode())
                        response = peer.makefile("rb").read()
                self.assertIn(b"200 OK", response)
                self.assertIn(b"synthetic_ib_display", response)
                self.assertNotIn(invitation.encode(), response)
                self.assertNotIn(pin.encode(), response)
            finally:
                server.stop()

        jobs = []
        with ThreadPoolExecutor(max_workers=1) as pool:
            run_trial(certificate=chain, key=ca.key_path, ca_bundle=ca.ca_path, bundle=b"// test only",
                      peer_ca=ca.root / "ca.pem",
                      desktop_cert=ca.root / "desktop.pem", desktop_key=ca.root / "desktop.key",
                      portal_cert=ca.root / "portal.pem", portal_key=ca.root / "portal.key",
                      on_ready=lambda *values: jobs.append(pool.submit(open_page, *values)))
            self.assertEqual(len(jobs), 1)
            jobs[0].result(timeout=3)

    @unittest.skipUnless(os.environ.get("PORTAL_PRIVATE_DNS_BROWSER") == "1"
                         and os.environ.get("B62_BROWSER_BUNDLE"), "Dedicated V2 Chromium fixture")
    def test_real_clock_trial_runner_in_chromium(self):
        from concurrent.futures import ThreadPoolExecutor

        from scripts.ltm2_v2_fictional_certificates import disposable_certificates
        from scripts.ltm2_v2_fictional_chromium import chromium_profile
        from scripts.ltm2_v2_fictional_run import run_trial
        from test_portal_d21_durable_sync import DurableAssignmentTests

        def browser_flow(server, url, invitation):
            try:
                for _ in range(120):
                    if server.started:
                        break
                    time.sleep(.025)
                self.assertTrue(server.started)
                DurableAssignmentTests._v2_browser_journey(
                    self, None, None, None, invitation, launch_args=launch_args,
                    real_trial_url=url, synthetic_ib_display=True,
                )
            finally:
                server.stop()

        jobs, desktop = [], []
        with disposable_certificates() as credentials, chromium_profile(credentials["ca_bundle"]) as profile:
            environment, arguments = profile
            # Playwright owns its profile directory; NSS and resolver are the
            # same isolated trust setup used by the interactive launcher.
            launch_args = dict(env=environment, args=[
                argument for argument in arguments if not argument.startswith("--user-data-dir=")
            ])
            with (ThreadPoolExecutor(max_workers=1) as pool,
                  tempfile.TemporaryDirectory(prefix="ltm-g41-browser-witness-") as directory):
                marker_dir = Path(directory) if os.environ.get("LTM_G41_WORKERD") == "1" else None
                result = run_trial(bundle=Path(os.environ["B62_BROWSER_BUNDLE"]).read_bytes(), **credentials,
                                   marker_dir=marker_dir,
                                   on_ready=lambda *values: jobs.append(pool.submit(browser_flow, *values)),
                                   on_desktop_sync=desktop.append)
                self.assertEqual(len(jobs), 1)
                jobs[0].result(timeout=3)
                self.assertEqual(result, {"desktop_confirmed": True, "desktop_committed_through": 3})
                self.assertEqual(desktop, [{"state": "committed", "committed_through": 3,
                                            "actions": {"claims": 1, "reviews_kept": 1, "returns": 1}}])
