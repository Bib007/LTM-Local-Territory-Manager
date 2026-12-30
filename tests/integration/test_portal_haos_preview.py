"""HAOS preview checks, isolated from any existing device or installation."""
from contextlib import closing, contextmanager, nullcontext
import asyncio
import json
import os
from pathlib import Path
import sqlite3
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from portal import storage
from portal.container.haos_preview import (HOME, INGRESS_PEER, REHEARSAL_HOME, create_preview_app,
                                           _recover_supervisor_fixture, initialize_private_home)
from test_portal_haos_smoke import request
from haos_preview_restore_probe import load_fixture, restore


class HaosPreview(unittest.IsolatedAsyncioTestCase):
    async def test_one_ingress_review_only_for_blank_transport(self):
        from portal import haos_pair_setup as pair
        options = {"congregation_peer_transport": True, "public_beta_login": False,
                   "private_device_login": False, "fictional_catalog_followup": False}
        app = create_preview_app(paired_connection=True, congregation_transport=True, pairing_options=options)
        local, peer = "a"*64, "b"*64
        with tempfile.TemporaryDirectory() as work, patch.object(pair, "PORTAL", Path(work)), \
                patch.object(pair, "isolated_owned_login_image", return_value=False), \
                patch.object(pair, "portal_setup_fingerprint", return_value=local) as fingerprint:
            for field in ("peer_fingerprint", "version_token", "paired_local_origin",
                          "accept_desktop_witness_setup", "public_beta_login", "private_device_login"):
                self.assertIsNone(pair._blank_portal_review(dict(options, **{field:True})))
            review = app.state.first_review = pair._blank_portal_review(options)
            app.state.pair_help = None
            app.state.peer_listener_started = False
            with patch("portal.haos_deployment.preparation_state", return_value="not_configured"):
                page = (await request(app, INGRESS_PEER, "/"))[2]
            self.assertNotIn(b"haos-test-cards", page)
            self.assertIn(b"./first-review.js", page)
            self.assertIn(b"./approve-desktop", (await request(app, INGRESS_PEER, "/first-review.js"))[2])
            nonce = review.challenge(local)
            self.assertIn(f'data-review="{nonce}"'.encode(), page)
            headers = [(b"x-ingress-path", b"/api/hassio_ingress/fixture"),
                       (b"sec-fetch-site", b"same-origin"), (b"content-type", b"text/plain"),
                       (b"content-length", b"64"), (b"x-ltm-review", nonce.encode())]

            async def submit(ip=INGRESS_PEER, fields=headers, value=peer):
                return (await request(app, ip, "/approve-desktop", method="POST",
                                      headers=fields, body=value.encode()))[0]

            self.assertEqual(await submit("127.0.0.1"), 403)
            self.assertEqual(await submit(fields=headers[:-1]), 403)
            self.assertEqual(await submit(value=local), 403)
            self.assertEqual(await submit(value="X"*64), 403)
            fingerprint.return_value = "c"*64
            self.assertEqual(await submit(), 403)
            fingerprint.return_value = local
            review.deadline = 0
            self.assertEqual(await submit(), 403)
            headers[-1] = (b"x-ltm-review", review.challenge(local).encode())
            self.assertEqual(await submit(), 202)
            self.assertEqual(await submit(), 403)
            self.assertEqual(review.peer, peer)
            self.assertIsNone(review.challenge(local))
            self.assertNotIn("peer_fingerprint", options)

    def test_public_choice_is_bound_to_pair_and_provisioned_tunnel(self):
        from portal import haos_pair_setup as pair
        from portal.container import haos_public_beta_tunnel as tunnel
        from uuid import uuid4

        installation, epoch, connector = [str(uuid4()) for _ in range(3)]
        with tempfile.TemporaryDirectory() as work, patch.object(pair, "PORTAL", Path(work)), \
                patch.object(tunnel, "provisioned_beta_tunnel", return_value=connector) as provisioned, \
                patch.object(pair, "portal_setup_fingerprint", return_value="a"*64), \
                patch.object(pair, "isolated_owned_login_image", return_value=False):
            options = {"congregation_peer_transport": True}
            review = pair._blank_portal_review(options)
            self.assertEqual(review.tunnel, connector)
            self.assertIsNone(pair._blank_portal_review(dict(options, public_beta_login=False)).tunnel)
            nonce = review.challenge(review.local)
            self.assertFalse(review.approve(nonce, "b"*64, tunnel="other"))
            self.assertTrue(review.approve(nonce, "b"*64, tunnel=connector))
            self.assertIsNone(pair._reviewed_connector(installation, epoch))
            self.assertEqual(pair._reviewed_connector(installation, epoch, approval=review.approved_tunnel), connector)
            self.assertEqual(pair._reviewed_connector(installation, epoch), connector)
            self.assertIsNone(pair._reviewed_connector(installation, str(uuid4())))
            self.assertIsNone(pair._reviewed_connector(str(uuid4()), epoch))
            provisioned.return_value = str(uuid4())
            self.assertIsNone(pair._reviewed_connector(installation, epoch))
            provisioned.return_value = None
            self.assertIsNone(pair._reviewed_connector(installation, epoch))

    async def test_review_wakes_only_the_fresh_worker_and_requires_a_receipt(self):
        from portal import haos_pair_setup as pair
        from threading import Event
        from types import SimpleNamespace
        state = SimpleNamespace(peer_listener_started=False)
        options = dict(private_device_login=False, fictional_catalog_followup=False)
        local, peer = "a"*64, "b"*64
        reviewed = Event()
        seen = []

        def ceremony(role, inputs, **kwargs):
            seen.append((role, dict(inputs)))
            reviewed.set()
            return "paired"

        with tempfile.TemporaryDirectory() as work, patch.object(pair, "PORTAL", Path(work)), \
                patch.object(pair, "isolated_owned_login_image", return_value=False), \
                patch.object(pair, "portal_setup_fingerprint", return_value=local), \
                patch.object(pair, "_identity"), \
                patch("portal.container.haos_public_beta_tunnel.provisioned_beta_tunnel", return_value=None), \
                patch.object(pair, "pair_from_options", side_effect=ceremony), \
                patch.object(pair, "_portal_received_witness", return_value=False) as receipt, \
                patch("portal.haos_peer_transport.portal_transport_service") as listener:
            with pair.serve_portal_pairing(options, state, review_only=True):
                for _ in range(100):
                    if state.first_review:
                        break
                    await asyncio.sleep(.01)
                review = state.first_review
                self.assertIsNotNone(review)
                self.assertEqual(seen, [])
                self.assertTrue(review.approve(review.challenge(local), peer))
                self.assertTrue(await asyncio.to_thread(reviewed.wait, 2))
            expected = dict(options, congregation_peer_transport=True, peer_fingerprint=peer, accept_desktop_witness_setup=True)
            self.assertEqual(seen, [("portal", expected)])
            receipt.assert_called_once_with(expected)
            listener.assert_not_called()
            self.assertFalse(state.peer_listener_started)
            self.assertIsNone(state.first_review)

    async def test_internal_pair_help_distinguishes_setup_from_pairing(self):
        with tempfile.TemporaryDirectory() as work:
            root = Path(work) / "portal-synthetic"
            cases = (
                ("not_configured", False, False, "mangler lokal opsætning"),
                ("invalid", True, False, "kunne ikke læses"),
                ("configured", False, False, "slået fra"),
                ("configured", True, False, "kunne ikke åbne den interne forbindelse"),
                ("configured", True, True, "Portal lytter internt"),
            )
            with patch.object(storage, "_persistent_root", return_value=root):
                for setup, enabled, listening, hint in cases:
                    app = create_preview_app(paired_connection=True, congregation_transport=enabled)
                    target = "portal.haos_peer_transport.portal_transport_service"
                    with patch("portal.haos_deployment.preparation_state", return_value=setup), patch(
                            target, return_value=nullcontext(), side_effect=None if listening else OSError()):
                        async with app.router.lifespan_context(app):
                            code, _, body = await request(app, INGRESS_PEER, "/")
                            self.assertEqual(code, 200)
                            self.assertIn(b"Forbind til Desktop", body)
                            self.assertIn(hint.encode(), body)
                            self.assertEqual((await request(app, "127.0.0.1", "/"))[0], 403)
                            self.assertEqual((await request(app, "192.0.2.7", "/"))[0], 403)
                ordinary = create_preview_app()
                async with ordinary.router.lifespan_context(ordinary):
                    self.assertNotIn(b"Forbind til Desktop", (await request(ordinary, INGRESS_PEER, "/"))[2])

    async def test_initial_public_portal_pin_only_appears_in_ingress_before_pairing(self):
        pin = "ab" * 32
        with tempfile.TemporaryDirectory() as work:
            for setup, enabled, value in (("not_configured", True, pin),
                                          ("configured", True, pin),
                                          ("not_configured", False, pin),
                                          ("not_configured", True, "<script>")):
                app = create_preview_app(paired_connection=True, congregation_transport=enabled,
                                         pairing_options={})
                with patch.object(storage, "_persistent_root", return_value=Path(work) / "portal"), patch(
                        "portal.haos_pair_setup.serve_portal_pairing", return_value=nullcontext()), patch(
                        "portal.haos_deployment.preparation_state", return_value=setup), patch(
                        "portal.haos_pair_setup.portal_setup_fingerprint", return_value=value) as read_pin:
                    async with app.router.lifespan_context(app):
                        self.assertEqual((await request(app, "192.0.2.7", "/"))[0], 403)
                        status, _, page = await request(app, INGRESS_PEER, "/")
                        self.assertEqual(status, 200)
                        self.assertEqual(read_pin.call_count, int(enabled and setup == "not_configured"))
                        self.assertEqual(pin.encode() in page, enabled and setup == "not_configured" and value == pin)
                        self.assertNotIn(b"<script>", page)
                        self.assertNotIn(pin.encode(), (await request(app, INGRESS_PEER, "/health"))[2])

    def test_isolated_owned_login_requires_exact_test_mode(self):
        from portal.container.haos_preview import _isolated_owned_login,_open_isolated_invitation_runtime

        options = dict(paired_candidate=True,congregation_transport=True,rehearsal=False,
                       device_login=False,public_beta=False)
        with tempfile.TemporaryDirectory() as work:
            root = Path(work)
            self.assertEqual(_isolated_owned_login(root,**options),{})
            marker = root / "ci-owned-login"
            marker.write_bytes(b"isolated owned login only\n")
            factories = _isolated_owned_login(root,**options)
            self.assertTrue(callable(factories["open_owned_origin"]))
            self.assertIs(factories["open_owned_accounts"],_open_isolated_invitation_runtime)
            for overrides in ({"paired_candidate":False},{"congregation_transport":False},
                              {"rehearsal":True},{"device_login":True},{"public_beta":True}):
                with self.assertRaises(ValueError):
                    _isolated_owned_login(root,**(options|overrides))
            (root / "ci-local-peer").touch()
            with self.assertRaises(ValueError):
                _isolated_owned_login(root,**options)

    async def test_paired_startup_owns_one_account_receiver_without_a_preview_fallback(self):
        for state in ("existing", "setup", "invalid-runtime"):
            with self.subTest(state=state), tempfile.TemporaryDirectory() as work:
                root = Path(work) / "portal-synthetic"
                lifetime = []
                runtime = object()

                @contextmanager
                def owned():
                    lifetime.append("account-open")
                    if state == "invalid-runtime":
                        raise PermissionError("No current Desktop authority")
                    try:
                        yield runtime
                    finally:
                        lifetime.append("account-close")

                @contextmanager
                def peer(handle):
                    self.assertIs(handle, runtime)
                    lifetime.append("peer-open")
                    try:
                        yield
                    finally:
                        lifetime.append("peer-close")

                @contextmanager
                def owned_origin(handle):
                    self.assertIs(handle,runtime)
                    lifetime.append("browser-open")
                    try:
                        yield
                    finally:
                        lifetime.append("browser-close")

                app = create_preview_app(paired_connection=True, congregation_transport=True,
                    pairing_options={},open_owned_accounts=owned,open_owned_origin=owned_origin)
                with (patch.object(storage, "_persistent_root", return_value=root),
                      patch("portal.haos_pair_setup.pair_from_options",
                            return_value="setup" if state == "setup" else "existing") as pair,
                      patch("portal.haos_account_runtime.serve_owned_peer_transport", side_effect=peer),
                      patch("portal.haos_peer_transport.portal_transport_service") as fallback):
                    async with app.router.lifespan_context(app):
                        for _ in range(50):
                            if app.state.peer_listener_started or app.state.pair_help:
                                break
                            await asyncio.sleep(.01)
                        self.assertEqual(app.state.peer_listener_started, state == "existing")
                        if state == "invalid-runtime":
                            self.assertIn("Parringen er gemt",app.state.pair_help)
                        self.assertEqual((await request(app, INGRESS_PEER, "/"))[0], 200)
                    pair.assert_called_once()
                    fallback.assert_not_called()
                self.assertEqual(lifetime, {"existing":["account-open","peer-open","browser-open","browser-close","peer-close","account-close"],
                                            "setup":[], "invalid-runtime":["account-open"]}[state])

        for options in ({}, {"public_beta":True}, {"device_login":True}, {"rehearsal":True}):
            with self.assertRaises(ValueError):
                if options:
                    create_preview_app(paired_connection=True, congregation_transport=True,
                        pairing_options={},open_owned_accounts=lambda:None,**options)
                else:
                    create_preview_app(open_owned_accounts=lambda:None)

    def test_cli_stages_only_the_private_app_from_exact_commit(self):
        repo = Path(__file__).resolve().parents[2]
        command = [sys.executable, "scripts/stage_haos_preview.py"]
        skipped = subprocess.run(command, cwd=repo, capture_output=True, timeout=15)
        self.assertNotEqual(skipped.returncode, 0)
        output = Path(subprocess.check_output([*command, "--private-fictional"],
                                             cwd=repo, text=True, timeout=30).strip())
        self.addCleanup(shutil.rmtree, output)
        manifest = json.loads((output / "config.json").read_text())
        self.assertEqual(manifest["slug"], "ltm_portal_fixture_preview")
        self.assertEqual(manifest["boot"], "manual_only")
        self.assertEqual(manifest["backup"], "cold")
        self.assertTrue(manifest["ingress"])
        self.assertEqual(manifest["options"], {})
        self.assertFalse({"ports", "host_network", "map", "privileged", "image",
                          "docker_api", "hassio_api", "auth_api", "homeassistant_api"}
                         & manifest.keys())
        rev = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=repo, text=True).strip()
        self.assertIn(rev, (output / "Dockerfile").read_text())
        self.assertIn(f'io.hass.version="{manifest["version"]}"', (output / "Dockerfile").read_text())
        self.assertTrue((output / "portal/frontend/haos-preview-cards.mjs").is_file())
        with (output / "portal" / "frontend" / "index.html").open("rb") as html:
            self.assertEqual(html.read(), subprocess.check_output(
                ["git", "show", f"{rev}:portal/frontend/index.html"], cwd=repo))
        for absent in ("portal/app.py", "portal/fixture_login.py", "distrikt", ".git", "shared"):
            self.assertFalse((output / absent).exists(), absent)


    def test_stage_v2_rehearsal_separate_from_existing_status_app(self):
        repo = Path(__file__).resolve().parents[2]
        output = Path(subprocess.check_output(
            [sys.executable, "scripts/stage_haos_preview.py", "--private-fictional",
             "--v2-storage-rehearsal"], cwd=repo, text=True, timeout=30).strip())
        self.addCleanup(shutil.rmtree, output)
        manifest = json.loads((output / "config.json").read_text())
        self.assertEqual(manifest["slug"], "ltm_portal_fixture_v2_storage")
        self.assertEqual(manifest["boot"], "manual_only")
        self.assertEqual(manifest["backup"], "cold")
        self.assertTrue(manifest["ingress"])
        self.assertFalse({"ports", "host_network", "map", "privileged", "image",
                          "docker_api", "hassio_api", "homeassistant_api"} & manifest.keys())
        self.assertIn('"--v2-storage-rehearsal"', (output / "Dockerfile").read_text())
        self.assertTrue((output / "portal/migrations/a05_v2/018_peer_pairing.sql").is_file())
        for absent in ("portal/fixture_v2_channel.py", "portal/assignment_inbox.py",
                       "portal/app.py", "distrikt", "shared"):
            self.assertFalse((output / absent).exists(), absent)

    async def test_v2_storage_rehearsal_reopens_the_same_read_only_store(self):
        with tempfile.TemporaryDirectory() as work:
            root = Path(work) / "portal-synthetic"
            with patch.object(storage, "_persistent_root", return_value=root):
                hashes = []
                for _ in range(2):
                    app = create_preview_app(rehearsal=True)
                    async with app.router.lifespan_context(app):
                        path = app.state.path
                        self.assertEqual(path.parent.name, storage.HAOS_V2_SLOT)
                        self.assertFalse(storage.database_ready(path))
                        self.assertTrue(storage.haos_v2_storage_ready(path))
                        code, _, body = await request(app, "127.0.0.1", "/health")
                        self.assertEqual(code, 200)
                        self.assertEqual(json.loads(body), {"status": "ok", "synthetic_only": True,
                            "portal_login": False, "ib_enabled": False, "storage_contract": "2.0.0", "paired": False})
                        self.assertEqual((await request(app, "127.0.0.1", "/"))[0], 403)
                        code, _, body = await request(app, INGRESS_PEER, "/")
                        self.assertEqual(code, 200)
                        self.assertIn(b"2.0-lager uden parring", body)
                        for route in ("/fixture-sign-in", "/fixture/v2/content", "/v1/sync/exchange", "/haos-preview-cards.mjs"):
                            self.assertEqual((await request(app, INGRESS_PEER, route))[0], 404)
                    hashes.append(path.read_bytes())
                self.assertEqual(hashes[0], hashes[1])
                self.assertFalse((root / "haos-preview").exists())
                with closing(sqlite3.connect(path)) as db:
                    db.execute("INSERT INTO d19_admin_commands VALUES ('TEST-D19')")
                    db.commit()
                used = path.read_bytes()
                app = create_preview_app(rehearsal=True)
                with self.assertRaisesRegex(ValueError, "must remain unpaired"):
                    async with app.router.lifespan_context(app):
                        self.fail("A previously used slot must not be served")
                self.assertEqual(path.read_bytes(), used)

    def test_v2_bootstrap_does_not_read_or_modify_the_existing_status_home(self):
        uid, gid = os.getuid(), os.getgid()
        with tempfile.TemporaryDirectory() as work, tempfile.TemporaryDirectory() as outside:
            volume = Path(work)
            other = Path(outside) / "existing-data"
            other.write_bytes(b"untouched")
            (volume / HOME).symlink_to(outside, target_is_directory=True)
            initialize_private_home(volume, uid, gid, rehearsal=True)
            self.assertTrue((volume / HOME).is_symlink())
            self.assertEqual(other.read_bytes(), b"untouched")
            self.assertEqual((volume / REHEARSAL_HOME).stat().st_mode & 0o777, 0o700)

    def test_v2_rehearsal_refuses_a_misplaced_v1_store_without_migration(self):
        with tempfile.TemporaryDirectory() as work:
            with patch.object(storage, "_persistent_root", return_value=Path(work) / "new"):
                with storage.persistent_store("load", storage.HAOS_V2_SLOT) as path:
                    original = path.read_bytes()
                with self.assertRaises(ValueError):
                    with storage.persistent_haos_v2_storage_rehearsal():
                        self.fail("V1 must not be adopted as V2")
                self.assertEqual(path.read_bytes(), original)


    def test_bootstrap_does_not_follow_or_adopt_an_existing_home(self):
        uid, gid = os.getuid(), os.getgid()
        with tempfile.TemporaryDirectory() as owner, tempfile.TemporaryDirectory() as outside:
            root = Path(owner)
            home = root / HOME
            home.symlink_to(outside, target_is_directory=True)
            with self.assertRaises(OSError):
                initialize_private_home(root, uid, gid)
            home.unlink()
            home.mkdir(0o755)
            with self.assertRaises(ValueError):
                initialize_private_home(root, uid, gid)
            home.rmdir()
            initialize_private_home(root, uid, gid)
            initialize_private_home(root, uid, gid)
            self.assertEqual(home.stat().st_mode & 0o777, 0o700)

    def test_supervisor_restore_metadata_normalization_is_narrow(self):
        for variant in ("native", "wal", "symlink", "hardlink", "mode", "invalid-db"):
            with self.subTest(variant=variant), tempfile.TemporaryDirectory() as work:
                volume = Path(work)
                home = volume / HOME
                store = home / ".ltm-portal-synthetic"
                slot = store / "haos-preview"
                for directory in (home, store, slot):
                    directory.mkdir(0o700)
                with closing(sqlite3.connect(slot / "portal.sqlite3")) as db:
                    db.execute("CREATE TABLE rehearsal(id)")
                original = (slot / "portal.sqlite3").read_bytes()
                if variant == "invalid-db":
                    (slot / "portal.sqlite3").write_bytes(b"not sqlite")
                lock = slot / ".service.lock"
                outside = volume / "outside"
                outside.touch(mode=0o644)
                if variant == "symlink":
                    lock.symlink_to(outside)
                elif variant == "hardlink":
                    lock.hardlink_to(outside)
                else:
                    lock.touch(mode=0o644)
                (slot / "portal.sqlite3").chmod(0o644)
                if variant == "wal":
                    (slot / "portal.sqlite3-wal").touch()
                if variant == "mode":
                    store.chmod(0o755)
                flags = os.O_DIRECTORY | os.O_NOFOLLOW
                top = os.open(volume, flags)
                try:
                    if variant == "native":
                        _recover_supervisor_fixture(top, flags, os.getuid(), os.getgid())
                        self.assertEqual(lock.stat().st_mode & 0o777, 0o600)
                        self.assertEqual((slot / "portal.sqlite3").stat().st_mode & 0o777, 0o600)
                        self.assertEqual((slot / "portal.sqlite3").read_bytes(), original)
                    else:
                        with self.assertRaises((ValueError, OSError)):
                            _recover_supervisor_fixture(top, flags, os.getuid(), os.getgid())
                        self.assertEqual((slot / "portal.sqlite3").stat().st_mode & 0o777, 0o644)
                    self.assertEqual(outside.stat().st_mode & 0o777, 0o644)
                finally:
                    os.close(top)

    def test_disposable_restore_reopens_in_a_distinct_store(self):
        def in_store(root):
            with patch.object(storage, "_persistent_root", return_value=root):
                with storage.persistent_store("load", "haos-preview") as path:
                    self.assertTrue(storage.database_ready(path))
                    return path
        with tempfile.TemporaryDirectory() as work:
            source_root, target_root = Path(work) / "source", Path(work) / "target"
            source, target = in_store(source_root), in_store(target_root)
            source_id, source_data = load_fixture(source)
            target_id, _ = load_fixture(target)
            self.assertNotEqual(source_id, target_id)
            self.assertEqual(restore(source, target), source_id)
            self.assertEqual(load_fixture(in_store(target_root))[0], source_id)
            self.assertEqual(load_fixture(source), (source_id, source_data))
            with self.assertRaises(ValueError):
                restore(source, target)

    async def test_watchdog_health_tracks_an_unavailable_running_fixture_store(self):
        for rehearsal in (False, True):
            with self.subTest(rehearsal=rehearsal), tempfile.TemporaryDirectory() as work:
                root = Path(work) / "portal-synthetic"
                with patch.object(storage, "_persistent_root", return_value=root):
                    app = create_preview_app(rehearsal=rehearsal)
                    async with app.router.lifespan_context(app):
                        path = app.state.path
                        saved = path.with_name("temporarily-offline.sqlite3")
                        before = path.read_bytes()
                        for peer in ("127.0.0.1", INGRESS_PEER):
                            self.assertEqual((await request(app, peer, "/health"))[0], 200)

                        # Only this disposable file is moved. A health request
                        # must signal failure without creating fresh data.
                        path.rename(saved)
                        try:
                            for peer in ("127.0.0.1", INGRESS_PEER):
                                code, headers, body = await request(app, peer, "/health")
                                self.assertEqual(code, 503)
                                self.assertEqual(headers[b"cache-control"], b"no-store")
                                status = json.loads(body)
                                self.assertEqual(status["status"], "unavailable")
                                self.assertIs(status["synthetic_only"], True)
                                self.assertIs(status["ib_enabled"], False)
                                self.assertFalse(path.exists())
                        finally:
                            saved.rename(path)

                        for peer in ("127.0.0.1", INGRESS_PEER):
                            self.assertEqual((await request(app, peer, "/health"))[0], 200)
                        self.assertEqual(path.read_bytes(), before)

    async def test_real_fixture_persists_but_only_ingress_can_view_the_frontend(self):
        with tempfile.TemporaryDirectory() as owner:
            root = Path(owner) / "portal-synthetic"
            paths, identities = [], []
            with patch.object(storage, "_persistent_root", return_value=root):
                for _ in range(2):
                    app = create_preview_app()
                    self.assertEqual((await request(app, INGRESS_PEER, "/health"))[0], 503)
                    async with app.router.lifespan_context(app):
                        path = app.state.path
                        paths.append(path)
                        with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as db:
                            identities.append(db.execute("SELECT installation_id FROM instance").fetchone())
                            self.assertEqual(db.execute("SELECT count(*) FROM publishers").fetchone(), (126,))
                            self.assertEqual(db.execute("SELECT ib_enabled FROM instance").fetchone(), (0,))
                        code, headers, body = await request(app, INGRESS_PEER, "/")
                        self.assertEqual(code, 200)
                        self.assertIn(b'href="./portal.css"', body)
                        self.assertIn(b'src="./portal.js"', body)
                        self.assertIn(b'src="./haos-preview-cards.mjs"', body)
                        self.assertIn(b'id="haos-test-cards"', body)
                        self.assertEqual((await request(app, INGRESS_PEER, "/haos-preview-cards.mjs"))[0], 200)
                        self.assertIn(b"HAOS", body)
                        self.assertNotIn(b"fixture-login.mjs", body)
                        self.assertEqual(headers[b"cache-control"], b"no-store")
                        self.assertEqual((await request(app, INGRESS_PEER, "/portal.css"))[0], 200)
                        js = (await request(app, INGRESS_PEER, "/portal.js"))[2]
                        self.assertIn(b"fetch('./health', {cache: 'no-store', credentials: 'same-origin',", js)
                        self.assertNotIn(b"credentials: 'include'", js)
                        standalone = (Path(__file__).resolve().parents[2] / "portal/frontend/portal.js").read_bytes()
                        self.assertIn(b"fetch('/health', {cache: 'no-store', credentials: 'omit',", standalone)
                        self.assertEqual(json.loads((await request(app, "127.0.0.1", "/health"))[2]),
                                         {"status": "ok", "synthetic_only": True, "portal_login": False, "ib_enabled": False})
                        for route in ("/", "/portal.js", "/haos-preview-cards.mjs"):
                            self.assertEqual((await request(app, "127.0.0.1", route))[0], 403)
                            self.assertEqual((await request(app, "172.30.33.41", route, headers=[
                                (b"x-forwarded-for", INGRESS_PEER.encode()),
                                (b"x-remote-user-name", b"Fictitious user")]))[0], 403)
                        for route in ("/fixture-sign-in", "/fixture-login.mjs", "/v1/content",
                                      "/v1/sync/status", "/openapi.json"):
                            self.assertEqual((await request(app, INGRESS_PEER, route))[0], 404)
                    self.assertTrue(path.is_file())
                self.assertEqual(paths[0], paths[1])
                self.assertEqual(identities[0], identities[1])
