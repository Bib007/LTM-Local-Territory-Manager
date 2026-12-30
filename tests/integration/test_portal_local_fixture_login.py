"""Exercise the actual C13 and B12 contracts with encrypted fixture requests."""
from datetime import date, datetime, timedelta, timezone
import os
from pathlib import Path
import re
import unittest

from portal.config import PortalConfig
from portal.fixture_login import local_fixture_login
from test_portal_content_encryption import Client


class LocalFixtureLogin(unittest.TestCase):
    def config(self, **overrides):
        return PortalConfig(**({"mode": "test", "port": 18790} | overrides))

    def test_h47_fixture_login_surface_preserves_private_headers(self):
        import asyncio
        import json

        from portal.app import create_app
        from test_portal_haos_smoke import request

        async def verify():
            config = self.config()
            with local_fixture_login(config) as auth:
                app = create_app(config=config, synthetic_login=auth,
                                 synthetic_bundle=b"// fictional header check")
                headers = [(b"host", b"localhost:18790")]
                async with app.router.lifespan_context(app):
                    for path in ("/", "/fixture-sign-in", "/fixture-login.mjs",
                                 "/fixture-content.mjs", "/portal-login.mjs"):
                        with self.subTest(path=path):
                            status, outgoing, body = await request(
                                app, "127.0.0.1", path, scheme="https", headers=headers)
                            self.assertEqual(status, 200)
                            self.assertEqual(outgoing[b"cache-control"], b"no-store")
                            self.assertEqual(outgoing[b"referrer-policy"], b"no-referrer")
                            self.assertEqual(outgoing[b"x-content-type-options"], b"nosniff")
                            self.assertNotIn(b"set-cookie", outgoing)
                            self.assertNotIn(auth.invitation.encode(), body)
                            if path == "/fixture-sign-in":
                                self.assertEqual(json.loads(body)["descriptor"]["origin"],
                                                 config.fixture_origin)

        asyncio.run(verify())

    def test_ephemeral_authenticated_composition_uses_single_use_invitation(self):
        class Clock:
            @staticmethod
            def clock():
                return datetime.now(timezone.utc)

        f = Clock()
        with local_fixture_login(self.config(profile="load")) as auth:
            f.transport = auth.transport
            path = auth.path
            self.assertTrue(path.is_file())
            self.assertNotIn(auth.invitation.encode(), path.read_bytes())
            self.assertNotIn(auth.invitation, repr(auth))
            self.assertEqual(auth.transport.descriptor()["origin"], "https://localhost:18790")
            a = Client(f)
            a.begin()
            result = a.send("auth.invitation.verify", {"invitation_token": auth.invitation})
            self.assertEqual(result["kind"], "recovery_only")
            opts = a.send("auth.options", {"account_id": auth.account_id})
            self.assertEqual(opts["kind"], "registration")
            self.assertEqual(opts["publicKey"]["rp"]["id"], "localhost")
            self.assertNotEqual(a.send("auth.complete", {"assertion": "not-a-passkey"}),
                                {"kind": "authenticated"})
            b = Client(f)
            b.begin()
            self.assertNotEqual(
                (b.send("auth.invitation.verify", {"invitation_token": auth.invitation}) or {}).get("kind"),
                "recovery_only",
            )
        self.assertFalse(path.exists())

    def test_card_opt_in_seeds_only_one_guarded_digital_reservation(self):
        import sqlite3
        from contextlib import closing

        with local_fixture_login(self.config(), with_card=True) as auth:
            self.assertTrue(auth.has_card)
            with closing(sqlite3.connect(auth.path)) as db:
                self.assertEqual(db.execute("SELECT COUNT(*) FROM c17_material").fetchone()[0], 1)
                self.assertEqual(db.execute("SELECT COUNT(*) FROM c64_loans").fetchone()[0], 0)
                self.assertEqual(db.execute("SELECT COUNT(*) FROM c64_outbox").fetchone()[0], 0)
                self.assertNotIn(b"IB", db.execute("SELECT detail FROM c17_material").fetchone()[0])
            class Clock:
                transport = auth.transport

                @staticmethod
                def clock():
                    return datetime.now(timezone.utc)
            pre_auth = Client(Clock())
            pre_auth.begin()
            self.assertNotIn("cards", pre_auth.send("cards.available", {}) or {})
            # Exercise the actual card authority in B11 after C13 redemption.
            # Recovery-only still cannot read cards, and does not replace B12.
            result = pre_auth.send("auth.invitation.verify", {"invitation_token": auth.invitation})
            self.assertEqual(result["kind"], "recovery_only")
            self.assertNotIn("cards", pre_auth.send("cards.available", {}) or {})
            opts = pre_auth.send("auth.options", {"account_id": auth.account_id})
            self.assertEqual(opts["kind"], "registration")

    def test_ib_is_local_opt_in_and_does_not_change_default_gate(self):
        import sqlite3
        from contextlib import closing

        with self.assertRaises(ValueError):
            with local_fixture_login(self.config(), with_ib=True):
                self.fail("IB opened without the disposable card")
        with local_fixture_login(self.config(), with_card=True, with_ib=True) as auth:
            self.assertTrue(auth.has_ib)
            with closing(sqlite3.connect(auth.path)) as db:
                self.assertEqual(db.execute("SELECT ib_enabled FROM instance").fetchone(), (0,))
                stored = db.execute("SELECT detail FROM c17_material").fetchone()[0]
                self.assertIn(b"Fiktiv adresse A", stored)
                self.assertNotIn(b"s12_ib_back", stored)
                self.assertEqual(db.execute("SELECT COUNT(*) FROM c65_cases").fetchone()[0], 0)

    def test_group_proposal_mode_still_requires_passkey_and_owns_its_store(self):
        class Clock:
            @staticmethod
            def clock():
                return datetime.now(timezone.utc)

        from uuid import uuid4
        with self.assertRaises(ValueError):
            with local_fixture_login(self.config(), with_card=True, with_proposals=True):
                self.fail("group fixture mixed with publisher card")
        with local_fixture_login(self.config(profile="load"), with_proposals=True) as auth:
            self.assertTrue(auth.has_proposals)
            self.assertFalse(auth.has_card)
            actor = Clock()
            actor.transport = auth.transport
            client = Client(actor)
            client.begin()
            request = dict(name="Fiktiv person", reason="Fiktiv grund", idempotency_key=str(uuid4()))
            self.assertNotEqual((client.send("groups.publisher.propose", request) or {}).get("status"),
                                "pending_desktop")
            self.assertEqual(client.send("auth.invitation.verify", {"invitation_token": auth.invitation})
                             ["kind"], "recovery_only")
            self.assertNotEqual((client.send("groups.publisher.propose", request) or {}).get("status"),
                                "pending_desktop")
            self.assertNotIn("members", client.send("groups.mine", {}) or {})
            self.assertEqual(client.send("auth.options", {"account_id": auth.account_id})
                             ["kind"], "registration")

    def test_synthetic_group_projection_contains_paper_member_only_in_own_group(self):
        from portal.access_policy import AccessPolicy, Session
        from portal.content_transport import VerifiedEnvelope
        from portal.fixtures import fixture_id

        with local_fixture_login(self.config(profile="load"), with_proposals=True) as auth:
            transport = auth.transport
            db = transport._db
            instance = transport.descriptor()
            session = Session(auth.account_id, fixture_id("publisher", 1), instance["installation_id"],
                              instance["security_epoch_id"], 1, "authenticated")
            route = transport._routes["groups.mine"]
            self.assertTrue(route.validate(b"{}"))
            self.assertFalse(route.validate(b'{"group_id":"alternate"}'))
            db.execute("BEGIN")
            try:
                policy = AccessPolicy(db, transport._b11._authority)
                result = policy.own_group_status(session)
                self.assertEqual(len(result), 21)
                self.assertNotIn("TEST-PUBLISHER-002", {row["display_name"] for row in result})
                paper, = (row for row in result if row["loans"])
                self.assertEqual(db.execute("SELECT COUNT(*) FROM accounts WHERE publisher_id=?",
                                            (paper["publisher_id"],)).fetchone(), (0,))
                loan, = paper["loans"]
                self.assertEqual((loan["card_number"], loan["loan_type"], loan["overdue_boolean"]),
                                 ("TEST-002", "physical", True))
                # Observe the actual response adapter, after the authority has
                # checked the original IDs in the owned fixture transaction.
                evidence = VerifiedEnvelope(
                    operation="groups.mine", body=b"{}", payload_sha256="",
                    request_id="", operation_id="", client_id="", signing_kid="",
                    encryption_kid="", installation_id=instance["installation_id"],
                    epoch_id=instance["security_epoch_id"], session_id="",
                    auth_revision=1, origin=instance["origin"], server_signing_kid="",
                    server_encryption_kid="", nonce_id="", issued_at=0,
                    expires_at=0, request_hash="",
                )
                protected = route.handler(policy, session, evidence)
                members = protected.result["members"]
                self.assertEqual(list(protected.result), ["members"])
                self.assertEqual([row["row_ref"] for row in members], list(range(1, 22)))
                self.assertTrue(all(set(row) == {"row_ref", "display_name", "loans"} for row in members))
                self.assertEqual([row["display_name"] for row in members],
                                 [row["display_name"] for row in result])
                visible_loan, = [item for row in members for item in row["loans"]]
                self.assertEqual(visible_loan, {"row_ref": 1, "card_number": "TEST-002",
                                               "loan_type": "physical", "age_days": 155,
                                               "overdue_boolean": True})
                self.assertGreater(protected.final_check(), datetime.now(timezone.utc))
            finally:
                db.execute("ROLLBACK")
        with local_fixture_login(self.config()) as auth:
            self.assertNotIn("groups.mine", auth.transport._routes)

    def test_combined_fixture_keeps_both_protected_capabilities(self):
        with local_fixture_login(self.config(), with_card=True, with_ib=True, with_statistics=True) as auth:
            self.assertTrue(auth.has_card and auth.has_ib and auth.has_statistics)
            self.assertIn("cards.available", auth.transport._routes)
            self.assertIn("ib.entries", auth.transport._routes)
            self.assertIn("statistics.congregation", auth.transport._routes)
            self.assertNotIn("groups.mine", auth.transport._routes)

    def test_audit_is_explicit_and_never_part_of_default_fixture_startup(self):
        for enabled in (False, True):
            with self.subTest(enabled=enabled), local_fixture_login(self.config(), with_audit=enabled) as auth:
                db = auth.transport._db
                count = db.execute("SELECT count(*) FROM sqlite_schema WHERE name='technical_audit_state'").fetchone()[0]
                self.assertEqual(count, int(enabled))
                self.assertEqual(auth.transport._fixture_audit is not None, enabled)

    def test_rejects_non_test_or_persistent_composition(self):
        for config in (self.config(mode="development"),
                       self.config(persistent_slot="not-allowed"), None):
            with self.subTest(config=config), self.assertRaises(ValueError):
                with local_fixture_login(config):
                    self.fail("fixture login opened an unsupported store")


@unittest.skipUnless(os.environ.get("B62_BROWSER_BUNDLE"),
                     "requires the existing B12 Chromium/WebAuthn CI dependencies")
class FixtureLoginBrowser(unittest.TestCase):
    def test_existing_login_controls_from_real_launcher(self):
        self.launch_portal_flow(proposals=False)

    def test_group_proposal_from_real_launcher(self):
        self.launch_portal_flow(proposals=True, delivery=True)

    def test_statistics_from_real_launcher(self):
        self.launch_portal_flow(proposals=False, statistics=True)

    def launch_portal_flow(self, *, proposals, statistics=False, delivery=False):
        import base64
        import hashlib
        import json
        import os
        import selectors
        import signal
        import subprocess
        import sys
        from cryptography import x509
        from cryptography.hazmat.primitives import serialization
        from playwright.sync_api import expect, sync_playwright

        repo = Path(__file__).resolve().parents[2]
        staged = not (proposals or statistics)
        if staged:
            import shutil
            import tarfile
            import tempfile
            from scripts import stage_ltm2_candidate

            candidate = stage_ltm2_candidate.stage()
            self.addCleanup(shutil.rmtree, candidate)
            extracted = Path(self.enterContext(tempfile.TemporaryDirectory()))
            manifest = json.loads((candidate / "candidate.json").read_text())
            archive = candidate / manifest["archive"]
            self.assertEqual(hashlib.sha256(archive.read_bytes()).hexdigest(), manifest["sha256"])
            with tarfile.open(archive) as source:
                source.extractall(extracted, filter="data")
            launch_root = extracted / stage_ltm2_candidate.PREFIX
            self.assertFalse((launch_root / ".git").exists())
            # Mirror the documented dependency install without any registry
            # requests in this test: use the workflow's isolated Node modules.
            shutil.copytree(repo / "portal/node_modules", launch_root / "portal/node_modules",
                            symlinks=True)
            repo = launch_root
        mode = "--portal-statistics" if statistics else ("--portal-proposals" if proposals else "--portal-ib")
        options = [mode]
        if delivery:
            options.append("--portal-proposal-delivery")
        if not (proposals or statistics):
            options.append("--portal-combined")
        child = subprocess.Popen(
            [sys.executable, "-u", "scripts/start_ltm2_fixture.py", "--fixture", "load" if proposals else "small",
             "--https", "--portal-login", *options], cwd=repo, stdout=subprocess.PIPE,
            stderr=subprocess.PIPE, text=True, env={**os.environ, "PYTHONPATH": ""} if staged else None)
        try:
            with selectors.DefaultSelector() as selector:
                selector.register(child.stdout, selectors.EVENT_READ)
                self.assertTrue(selector.select(timeout=45), "fixture startup timed out")
            line = child.stdout.readline()
            self.assertTrue(line, "fixture did not produce its ready record")
            ready = json.loads(line)
            self.assertIs(ready["portal_login"], True)
            self.assertIs(ready["portal_ib"], not (proposals or statistics))
            self.assertIs(ready["sync"], False)
            self.assertIs(ready["portal_statistics"], not proposals)
            cert = x509.load_pem_x509_certificate(Path(ready["portal_tls"]["certificate"]).read_bytes())
            key = cert.public_key().public_bytes(serialization.Encoding.DER,
                                                serialization.PublicFormat.SubjectPublicKeyInfo)
            pin = base64.b64encode(hashlib.sha256(key).digest()).decode()
            with sync_playwright() as pw:
                browser = pw.chromium.launch(args=["--ignore-certificate-errors-spki-list=" + pin],
                                             executable_path=os.environ.get("PORTAL_SHELL_CHROMIUM"))
                try:
                    context = browser.new_context(locale="en-US")
                    wrong = context.new_page()
                    origin = ready["portal"].split("#", 1)[0]
                    wrong.goto(origin + "#fixture-key=" + "0" * 64)
                    wrong.wait_for_load_state("networkidle")
                    self.assertFalse(wrong.get_by_role("button", name="Sign in with a passkey").is_visible())
                    wrong.close()

                    page = context.new_page()
                    cdp = context.new_cdp_session(page)
                    cdp.send("WebAuthn.enable")
                    cdp.send("WebAuthn.addVirtualAuthenticator", {"options": {
                        "protocol": "ctap2", "transport": "internal", "hasResidentKey": True,
                        "hasUserVerification": True, "isUserVerified": True,
                        "automaticPresenceSimulation": True,
                    }})
                    page.goto(ready["portal"])
                    page.get_by_role("button", name="I have an invitation").click()
                    code = ready["portal_invitation"]
                    self.assertNotIn(code, page.content())
                    page.get_by_label("Invitation code").fill(code)
                    page.get_by_role("button", name="Verify invitation").click()
                    page.get_by_text("Invitation verified. Now create a passkey.").wait_for()
                    page.get_by_role("button", name="Continue on this device").click()
                    expected_login = ("Sign-in confirmed. This test does not display territory data."
                                      if proposals or statistics else "Sign-in confirmed.")
                    page.get_by_text(expected_login, exact=True).wait_for()
                    page.get_by_role("button", name="Sign out of the test").click()
                    page.get_by_text("Test sign-in ended.").wait_for()
                    page.get_by_role("button", name="Sign in with a passkey").click()
                    page.get_by_role("button", name="Continue on this device").click()
                    page.get_by_text(expected_login, exact=True).wait_for()
                    notice = page.locator("[data-fixture-sync-notice]")
                    expect(notice).to_contain_text("not approval." if delivery else "Nothing is sent to Desktop.")
                    page.locator("#language").select_option("da")
                    expect(notice).to_contain_text("ikke godkendelse." if delivery else "Intet sendes til Desktop.")
                    page.locator("#language").select_option("en")
                    expect(notice).to_contain_text("not approval." if delivery else "Nothing is sent to Desktop.")
                    if statistics:
                        stats = page.locator("[data-fixture-stats]")
                        stats.get_by_role("heading", name="Congregation statistics").wait_for()
                        coverage = stats.locator(".congregation-coverage")
                        self.assertTrue(coverage.locator("dd").inner_text().startswith("50%"))
                        self.assertEqual(coverage.get_by_role("meter").get_attribute("max"), "180")
                        self.assertEqual(coverage.get_by_role("meter").get_attribute("value"), "90")
                        self.assertTrue(coverage.get_by_text("90 of 180 cards completed", exact=True).is_visible())
                        self.assertEqual(stats.locator("div:not(.congregation-coverage) > dd").all_text_contents(),
                                         ["720", "101", "120", "90", "54"])
                        self.assertEqual(stats.locator("input, select, button, a").count(), 0)
                        self.assertNotIn("TEST-PUBLISHER", stats.inner_text())
                        page.get_by_role("button", name="Sign out of the test").click()
                        page.get_by_text("Test sign-in ended.").wait_for()
                        self.assertFalse(stats.is_visible())
                        self.assertEqual(stats.locator("dd").count(), 0)
                        return
                    if proposals:
                        self.assertEqual((ready["publishers"], ready["groups"]), (126, 6))
                        self.assertFalse(page.get_by_role("button", name="Load available territories").is_visible())
                        proposal = page.locator("[data-proposal]")
                        proposal.get_by_text("The group overview is loaded.", exact=True).wait_for()
                        self.assertEqual(proposal.locator(".group-roster-members > li").count(), 21)
                        self.assertTrue(proposal.get_by_text("TEST-PUBLISHER-001", exact=True).is_visible())
                        self.assertFalse(proposal.get_by_text("TEST-PUBLISHER-002", exact=True).is_visible())
                        proposal.get_by_role("combobox", name="Show", exact=True).select_option("overdue")
                        self.assertEqual(proposal.locator(".group-roster-members > li").count(), 1)
                        self.assertTrue(proposal.get_by_text("TEST-002", exact=True).is_visible())
                        proposal.get_by_role("combobox", name="Show", exact=True).select_option("all")
                        search=proposal.get_by_role("searchbox", name="Search by name or card number", exact=True)
                        search.fill("TEST-PUBLISHER-002")
                        proposal.get_by_text("No matches for this search or filter.", exact=True).wait_for()
                        search.fill("")
                        proposal.get_by_label("Name", exact=True).fill("Fictional group person")
                        proposal.get_by_label("Short reason").fill("Fictional rationale")
                        proposal.get_by_role("button", name="Save proposal").click()
                        proposal.get_by_text("Saved in Portal. Waiting for Desktop.", exact=True).wait_for()
                        if delivery:
                            self.assertEqual(ready["proposal_delivery"], "f71-fixture/1")
                            self.assertIs(ready["sync"], False)
                            desktop = context.new_page()
                            origin = ready["desktop"]
                            before = desktop.request.get(origin + "/api/state")
                            self.assertEqual(before.status, 401)
                            login = desktop.request.post(origin + "/api/login",
                                headers={"Origin": origin},
                                data={"name": ready["desktop_admin"], "password": ready["desktop_password"]})
                            self.assertTrue(login.json()["ok"])
                            # This is the same per-session token the real Desktop UI
                            # reads from its authenticated HTML and sends with API calls.
                            desktop.goto(origin)
                            token = desktop.locator('meta[name="app-token"]').get_attribute("content")
                            self.assertTrue(token)
                            headers = {"Origin": origin, "X-Distrikt-Token": token}
                            from time import monotonic, sleep
                            end = monotonic() + 8
                            while True:
                                response = desktop.request.get(origin + "/api/state", headers=headers)
                                self.assertEqual(response.status, 200, "Desktop inbox state request was denied")
                                state = response.json()
                                rows = state["settings"]["fixture_proposal_inbox"]
                                if rows or monotonic() >= end:
                                    break
                                sleep(.1)
                            self.assertEqual(rows, [{"name": "Fictional group person", "reason": "Fictional rationale"}])
                            self.assertEqual(len(state["publishers"]), 126)
                            desktop.goto(origin)
                            desktop.locator('#nav [data-navigation="2:2"]').click()
                            if desktop.locator(".settingsAdvanced:not([open])").count():
                                desktop.locator(".settingsAdvanced > summary").click()
                            desktop.locator("[data-work=settings-tab][data-value=connections]").click()
                            desktop.locator("[data-fixture-proposal-inbox]").get_by_text(
                                "Fictional group person", exact=True).wait_for()
                            proposal.get_by_role("button", name="Check receipt").click()
                            proposal.get_by_text("Received by the Desktop test. Not approved.",
                                                 exact=True).wait_for()
                            desktop.locator("[data-fixture-proposal-inbox]").get_by_role(
                                "button", name=re.compile("Afvis fiktivt forslag|Reject fictional proposal")).click()
                            desktop.locator("[data-fixture-proposal-inbox]").get_by_text(
                                re.compile("Fiktivt forslag afvist|Fictional proposal rejected")).wait_for()
                            desktop.close()
                            proposal.get_by_role("button", name="Check decision").click()
                            proposal.get_by_text("Rejected by the Desktop test.", exact=True).wait_for()
                        self.assertEqual(proposal.get_by_label("Name", exact=True).input_value(), "")
                        proposal.get_by_label("Name", exact=True).fill("Discard this fictional draft")
                        page.get_by_role("button", name="Sign out of the test").click()
                        page.get_by_text("Test sign-in ended.").wait_for()
                        self.assertFalse(proposal.is_visible())
                        self.assertEqual(proposal.locator("input").count(), 0)
                        if delivery:
                            page.get_by_role("button", name="Sign in with a passkey").click()
                            page.get_by_role("button", name="Continue on this device").click()
                            page.get_by_text(expected_login, exact=True).wait_for()
                            proposal.get_by_role("button", name="Check latest proposal").click()
                            proposal.get_by_text("Rejected by the Desktop test.", exact=True).wait_for()
                            self.assertNotIn("Fictional group person", proposal.inner_text())
                            self.assertNotIn("Fictional rationale", proposal.inner_text())
                            self.assertEqual(proposal.get_by_label("Name", exact=True).input_value(), "")
                        return
                    toggle = page.get_by_role("button", name="Show congregation statistics")
                    toggle.click()
                    stats = page.locator("[data-fixture-stats]")
                    stats.get_by_role("heading", name="Congregation statistics").wait_for()
                    coverage = stats.locator(".congregation-coverage")
                    self.assertTrue(coverage.locator("dd").inner_text().startswith("50%"))
                    self.assertEqual(coverage.get_by_role("meter").get_attribute("max"), "180")
                    self.assertEqual(coverage.get_by_role("meter").get_attribute("value"), "90")
                    self.assertTrue(coverage.get_by_text("90 of 180 cards completed", exact=True).is_visible())
                    self.assertEqual(stats.locator("div:not(.congregation-coverage) > dd").all_text_contents(),
                                     ["720", "101", "120", "90", "54"])
                    self.assertFalse(page.get_by_role("button", name="Load available territories").is_visible())
                    page.get_by_role("button", name="Back to territories").click()
                    self.assertEqual(stats.locator("dd").count(), 0)
                    page.get_by_role("button", name="Load available territories").click()
                    page.get_by_role("button", name="Take territory", exact=False).click()
                    page.get_by_role("button", name="Cancel", exact=True).click()
                    page.get_by_text("You have no active territories.").wait_for()
                    page.get_by_role("button", name="Take territory", exact=False).click()
                    page.get_by_role("button", name="Confirm assignment").click()
                    page.get_by_text("The territory is saved in Portal. Desktop syncs separately.").wait_for()
                    # Resume the same staged candidate after a normal page reload,
                    # without resetting its store or reusing the invitation.
                    active = page.locator("[data-mine-list] > li")
                    expect(active).to_have_count(1)
                    territory = active.locator("strong").inner_text()
                    page.reload()
                    page.locator("#language").select_option("en")
                    sign_in = page.get_by_role("button", name="Sign in with a passkey")
                    expect(sign_in).to_be_visible()
                    expect(active).to_have_count(0)
                    sign_in.click()
                    page.get_by_role("button", name="Continue on this device").click()
                    page.get_by_text(expected_login, exact=True).wait_for()
                    expect(active).to_have_count(1)
                    expect(active.locator("strong")).to_have_text(territory)
                    page.get_by_role("button", name="Load available territories").click()
                    page.get_by_text("No digital territories are available.", exact=True).wait_for()
                    expect(active.locator("strong")).to_have_text(territory)
                    # The served, signed-in fixture must fail closed if the
                    # connection drops, then recover without a new passkey.
                    context.set_offline(True)
                    try:
                        page.get_by_role("button", name="View map", exact=False).click()
                        page.get_by_text("The map could not be loaded securely.", exact=True).wait_for()
                        self.assertFalse(page.locator("[data-map-viewport]").is_visible())
                        self.assertEqual(page.locator("[data-map-outline]").get_attribute("d"), "")
                        self.assertNotIn("Fiktiv adresse A", page.content())
                    finally:
                        context.set_offline(False)
                    page.locator(".territory-map").get_by_role("button", name="Try again", exact=True).click()
                    page.locator("[data-map-viewport]").wait_for()
                    self.assertTrue(page.locator("[data-map-outline]").get_attribute("d"))
                    panel = page.locator("[data-map-ib]")
                    self.assertNotIn("Fiktiv adresse A", page.content())
                    panel.get_by_role("button", name="Show approved addresses").click()
                    panel.get_by_text("Fiktiv adresse A", exact=False).wait_for()
                    note = page.locator("[data-map-note]")
                    note.get_by_label("Note to administrator").fill("FIKTIVT TJEK")
                    note.get_by_role("button", name="Submit for approval").click()
                    note.get_by_text("Received by Portal.", exact=True).wait_for()
                    note.get_by_role("button", name="Refresh case status").click()
                    note.get_by_text("Awaiting administrator.", exact=True).wait_for()
                    self.assertNotIn("FIKTIVT TJEK", page.content())
                    first = panel.get_by_role("listitem").filter(has_text="Fiktiv adresse A")
                    old_date = first.locator("time").inner_text()
                    first.get_by_label("New date").fill(
                        (date.fromisoformat(old_date) - timedelta(days=1)).isoformat())
                    first.get_by_role("button", name="Request date change").click()
                    first.get_by_text("Request received. Awaiting decision.").wait_for()
                    self.assertEqual(first.locator("time").inner_text(), old_date)

                    second = panel.get_by_role("listitem").filter(has_text="Fiktiv adresse B")
                    page.once("dialog", lambda dialog: dialog.dismiss())
                    second.get_by_role("button", name="Request deletion").click()
                    self.assertFalse(second.get_by_text("Request received. Awaiting decision.").is_visible())
                    page.once("dialog", lambda dialog: dialog.accept())
                    second.get_by_role("button", name="Request deletion").click()
                    second.get_by_text("Request received. Awaiting decision.").wait_for()
                    panel.get_by_role("button", name="Reload approved addresses").click()
                    second.wait_for()
                    self.assertEqual(first.locator("time").inner_text(), old_date)

                    report = page.locator("[data-map-address]")
                    report.get_by_role("searchbox").fill("Fiktiv adresse C")
                    report.get_by_role("button", name="Fiktiv adresse C", exact=True).click()
                    report.get_by_role("button", name="Report selected address").click()
                    report.get_by_text("Received by Portal.", exact=True).wait_for()
                    report.get_by_role("button", name="Refresh case status").click()
                    report.get_by_text("Waiting for Desktop.", exact=True).wait_for()
                    front_button = page.get_by_role("button", name="Show S-12 front")
                    self.assertEqual(front_button.get_attribute("aria-controls"), "portal-s12-front")
                    front_button.click()
                    page.get_by_role("img", name="S-12 front", exact=True).wait_for()
                    self.assertEqual(page.locator("[data-back-view] table").count(), 0)
                    back_button = page.get_by_role("button", name="Show S-12 back")
                    self.assertEqual(back_button.get_attribute("aria-controls"), "portal-s12-back")
                    back_button.click()
                    back = page.locator("[data-back-view]")
                    back.get_by_role("table").wait_for()
                    self.assertEqual(back.get_by_role("status").count(), 0)
                    self.assertEqual(page.locator("[data-s12-status]").inner_text(), "")
                    self.assertEqual(page.locator("[data-front-view] canvas").count(), 0)
                    self.assertEqual(back.get_by_role("cell", name="Fiktiv adresse A", exact=True).count(), 1)
                    self.assertEqual(back.get_by_role("cell", name="Fiktiv adresse B", exact=True).count(), 1)
                    self.assertEqual(back.get_by_role("cell", name="Fiktiv adresse C", exact=True).count(), 0)
                    self.assertNotIn("FIKTIVT TJEK", back.inner_text())
                    self.assertEqual(back.locator("a, input, button, [data-ib-id]").count(), 0)
                    page.set_viewport_size({"width":320,"height":700})
                    self.assertTrue(page.evaluate("()=>document.documentElement.scrollWidth===innerWidth"))
                    page.get_by_role("button", name="Hide S-12 back").click()
                    self.assertEqual(back.get_by_role("table").count(), 0)
                    page.get_by_role("button", name="Show S-12 back").click()
                    back.get_by_role("table").wait_for()
                    page.get_by_role("button", name="Large map", exact=True).click()
                    self.assertEqual(back.get_by_role("table").count(), 0)
                    page.get_by_role("button", name="Close large map").click()
                    page.get_by_role("button", name="Show S-12 back").click()
                    back.get_by_role("table").wait_for()
                    page.get_by_role("button", name="Back to My territories", exact=True).click()
                    self.assertEqual(back.get_by_role("table").count(), 0)
                    self.assertEqual(page.locator("[data-front-view] canvas").count(), 0)
                    self.assertNotIn("Fiktiv adresse A", page.content())
                    page.get_by_role("button", name="Sign out of the test").click()
                    page.get_by_text("Test sign-in ended.").wait_for()
                    page.get_by_role("button", name="Sign in with a passkey").click()
                    page.get_by_role("button", name="Continue on this device").click()
                    page.get_by_role("button", name="View map", exact=False).click()
                    cases = page.locator("[data-map-ib-cases]")
                    cases.get_by_role("button", name="Load my case status").click()
                    cases.get_by_text("Awaiting administrator: 3", exact=True).wait_for()
                    cases.get_by_text("Waiting for Desktop: 1", exact=True).wait_for()
                    cases.get_by_role("status").get_by_text("Case status updated.", exact=True).wait_for()
                    context.set_offline(True)
                    try:
                        cases.get_by_role("button", name="Refresh my case status", exact=True).click()
                        cases.get_by_role("status").get_by_text("Case status unavailable.", exact=True).wait_for()
                        self.assertEqual(cases.get_by_role("listitem").count(), 0)
                    finally:
                        context.set_offline(False)
                    cases.get_by_role("button", name="Try loading case status again", exact=True).click()
                    cases.get_by_role("status").get_by_text("Case status updated.", exact=True).wait_for()
                    cases.get_by_text("Awaiting administrator: 3", exact=True).wait_for()
                    cases.get_by_text("Waiting for Desktop: 1", exact=True).wait_for()
                    self.assertNotIn("FIKTIVT TJEK", cases.inner_text())
                    page.get_by_role("button", name="Back to My territories", exact=True).click()
                    self.assertNotIn("Awaiting administrator: 3", page.content())
                    page.get_by_role("button", name="Report completed and keep territory", exact=False).click()
                    page.get_by_role("button", name="Confirm completion").click()
                    page.get_by_text("The completion is saved in Portal, and you keep the territory. Desktop sync happens separately.").wait_for()
                    page.get_by_role("button", name="Return territory", exact=False).click()
                    page.get_by_role("button", name="Confirm return").click()
                    page.get_by_text("The return is saved in Portal. Desktop sync happens separately.").wait_for()
                    page.get_by_text("You have no active territories.").wait_for()
                    page.get_by_role("button", name="Sign out of the test").click()
                    page.get_by_text("Test sign-in ended.").wait_for()
                    self.assertNotIn(code, page.url)
                    self.assertIsNone(page.evaluate("localStorage.getItem('invitation')"))
                finally:
                    browser.close()
        finally:
            if child.poll() is None:
                child.send_signal(signal.SIGINT)
            try:
                child.communicate(timeout=15)
            except subprocess.TimeoutExpired:
                child.kill()
                child.communicate()
                raise
