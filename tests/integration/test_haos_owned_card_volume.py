"""Card-specific staging does not activate or adopt anything in an ordinary app."""
from pathlib import Path
import os
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from portal import haos_deployment as deployment, haos_pair_setup as setup
from portal.access_policy import AccessDenied
from scripts import stage_haos_device_preview as portal_stage, stage_private_haos_beta10_upgrade as desktop_stage


class OwnedCardVolumeTests(unittest.TestCase):
    def test_exact_card_marker_requires_owned_login_image_and_rejects_symlink(self):
        with TemporaryDirectory() as work:
            root = Path(work)
            module = root / "portal/haos_deployment.py"
            with patch.object(deployment, "__file__", str(module)):
                self.assertFalse(deployment.isolated_owned_cards_image())
                marker = root / "ci-owned-cards"
                marker.write_bytes(b"isolated owned cards only\n")
                with self.assertRaises(ValueError):
                    deployment.isolated_owned_cards_image()
                (root / "ci-owned-login").write_bytes(b"isolated owned login only\n")
                self.assertTrue(deployment.isolated_owned_cards_image())
                marker.rename(root / "copied")
                marker.symlink_to(root / "copied")
                with self.assertRaises(ValueError):
                    deployment.isolated_owned_cards_image()

    def test_only_fixed_role_layouts_are_initialized(self):
        with patch.object(setup, "_prepare_owned_card_directory") as prepare, \
                patch.object(deployment, "isolated_owned_cards_image", return_value=False) as image:
            setup.prepare_owned_card_dirs("portal")
            prepare.assert_not_called()
            image.return_value = True
            with patch.object(setup.os, "geteuid", return_value=0):
                with self.assertRaises(AccessDenied):
                    setup.prepare_owned_card_dirs("other")
                prepare.assert_not_called()
                for role, expected in {
                    "desktop": (10002, ("/data/ltm-haos-owned-card-desktop", "/data/ltm2-data-version-desktop")),
                    "portal": (10001, ("/config/fictional-peer", "/config/ltm2-data-version-portal",
                                       "/data/ltm2-private-home/paired-fictional-beta")),
                }.items():
                    setup.prepare_owned_card_dirs(role)
                    self.assertEqual([call.args for call in prepare.call_args_list],
                                     [(Path(folder), expected[0]) for folder in expected[1]])
                    prepare.reset_mock()

    def test_normal_workspace_stays_under_role_owned_deployment_and_never_uses_fixture(self):
        with TemporaryDirectory() as work:
            folder = Path(work)
            desktop = folder / "desktop"
            portal = folder / "portal"
            for root in (desktop, portal):
                root.mkdir(mode=0o700)
            with patch.object(setup, "DESKTOP", desktop), patch.object(setup, "PORTAL", portal), \
                    patch.object(setup.os, "geteuid", return_value=0), \
                    patch.object(setup, "isolated_owned_login_image", return_value=True) as isolated:
                self.assertIsNone(setup.prepare_card_workspace("portal"))
                self.assertFalse((portal / "card-journal").exists())
                isolated.return_value = False
                # A non-app-owned deployment root is rejected before any mkdir.
                with self.assertRaises(AccessDenied):
                    setup.prepare_card_workspace("portal")
                self.assertFalse((portal / "card-journal").exists())
                with patch.object(Path, "lstat", autospec=True) as stat_path, \
                        patch.object(setup, "_prepare_owned_card_directory") as prepare, \
                        patch.object(setup, "_safe_ancestors"):
                    for (role, root, uid) in (("desktop", desktop, 10002), ("portal", portal, 10001)):
                        from types import SimpleNamespace
                        stat_path.return_value = SimpleNamespace(st_mode=0o700, st_uid=uid, st_gid=uid)
                        self.assertEqual(setup.prepare_card_workspace(role), root / "card-journal")
                        prepare.assert_called_once_with(root / "card-journal", uid)
                        prepare.reset_mock()

    def test_existing_dir_is_preserved_and_unsafe_layout_rejected(self):
        with TemporaryDirectory() as work:
            root = Path(work)
            slot = root / "slot"
            slot.mkdir(mode=0o700)
            guard = slot / "existing"
            guard.write_bytes(b"unchanged")
            with patch.object(setup.os, "chown") as chown:
                setup._prepare_owned_card_directory(slot, os.getuid())
                self.assertEqual(guard.read_bytes(), b"unchanged")
                slot.chmod(0o755)
                with self.assertRaises(AccessDenied):
                    setup._prepare_owned_card_directory(slot, os.getuid())
                link = root / "link"
                link.symlink_to(slot)
                with self.assertRaises(AccessDenied):
                    setup._prepare_owned_card_directory(link, os.getuid())
                chown.assert_not_called()

    def test_stagers_refuse_cards_without_owned_login_and_refuse_local_selection(self):
        for owned in (False, True):
            with patch.dict(os.environ, {"GITHUB_ACTIONS": "false"}):
                with self.assertRaises(ValueError):
                    portal_stage.stage("absent", expected_revision="", expected_bundle_sha256="",
                                       ci_owned_login=owned, ci_owned_cards=True)
                with self.assertRaises(ValueError):
                    desktop_stage.stage("", Path("/unused"), ci_owned_login=owned, ci_owned_cards=True)

    def test_signed_installed_role_journals_stay_disabled_and_cannot_be_replaced(self):
        from contextlib import closing
        from hashlib import sha256
        from ssl import PEM_cert_to_DER_cert
        import sqlite3
        from uuid import uuid4

        from distrikt.app.peer_binding import sign_pairing_proof
        from portal.peer_pairing import Binding, sign_local_proof
        from portal.haos_peer_transport import VerifiedDesktopScope
        from portal.haos_version_gate import VersionPointer
        from scripts import ltm2_owned_card_fixture as fixture
        from scripts.ltm2_v2_fictional_certificates import disposable_certificates

        with TemporaryDirectory() as work, disposable_certificates() as certs:
            root = Path(work)
            peers = {role: root / (role + "-peer") for role in ("desktop", "portal")}
            for role, peer in peers.items():
                peer.mkdir(mode=0o700)
                for name, source in {"app.pem": role + "_cert", "app.key": role + "_key",
                                     "ca.pem": "peer_ca"}.items():
                    dst = peer / name
                    dst.write_bytes(certs[source].read_bytes())
                    dst.chmod(0o600)
            dc, pc = (PEM_cert_to_DER_cert((peers[r] / "app.pem").read_text()) for r in peers)
            desk, portal, epoch, account, publisher, group, first, second = (str(uuid4()) for _ in range(8))
            binding = Binding(desk, portal, epoch, sha256(dc).hexdigest(), sha256(pc).hexdigest(), "1.0.0")
            scope = VerifiedDesktopScope(account, publisher, group, 1, True, portal, epoch,
                                         VersionPointer("desktop", 1, "c"*64), binding=binding)
            layouts = {role: tuple(root / name for name in names) for role, names in {
                "desktop": ("desk-dest", "desk-marker"),
                "portal": ("portal-dest", "portal-marker", "portal-db"),
            }.items()}
            for paths in layouts.values():
                for path in paths:
                    path.mkdir(mode=0o700)

            def desktop_sign(challenge, code, b):
                return sign_pairing_proof(key_file=peers["desktop"] / "app.key", challenge_id=challenge,
                    code=code, desktop_id=b.desktop_id, portal_id=b.portal_id, epoch_id=b.epoch_id,
                    desktop_pin=b.desktop_pin, portal_pin=b.portal_pin, contract_version=b.contract_version)

            def portal_sign(challenge, code, b):
                return sign_local_proof(peers["portal"] / "app.key", challenge, code, b)

            common = dict(scope=scope, streams=(first, second), receipt_key=b"r"*32)
            p = dict(common, marker_token="a"*43, desktop_certificate=dc, portal_certificate=pc,
                     sign_desktop=desktop_sign, sign_portal=portal_sign, read_current_scope=lambda: scope)
            with patch.object(fixture, "_card_role_layout", side_effect=layouts.__getitem__), \
                    patch.object(fixture, "_CARD_LOGIN_PEER", peers):
                portal_pointer, credential = fixture.install_owned_portal_store(**p)
                d = dict(common, marker_token="b"*43, credential=credential)
                desktop_pointer, _, _ = fixture.install_owned_desktop_store(**d)
                self.assertEqual((desktop_pointer["revision"], portal_pointer["revision"]), (1, 1))
                for work_fn, args in ((fixture.install_owned_portal_store, p),
                                      (fixture.install_owned_desktop_store, d)):
                    with self.assertRaises(AccessDenied):
                        work_fn(**args)

            desk_root, desk_marker = layouts["desktop"]
            portal_peer, portal_marker, portal_db = layouts["portal"]
            for role, dest, marker in (("desktop", desk_root / "card-peer", desk_marker),
                                       ("portal", portal_peer, portal_marker)):
                self.assertFalse((dest / "haos-sync.json").exists())
                self.assertTrue((dest / ".haos-sync-pending.json").is_file())
                self.assertEqual((dest / "app.key").read_bytes(), (peers[role] / "app.key").read_bytes())
                self.assertNotEqual((dest / "app.key").read_bytes(), (peers["desktop" if role == "portal" else "portal"] / "app.key").read_bytes())
                self.assertTrue((marker / "beta-data-version.json").exists())
            with closing(sqlite3.connect(portal_db / "portal.sqlite3")) as db:
                self.assertEqual(db.execute("SELECT account_id,enabled FROM accounts").fetchall(), [(account, 0)])
            self.assertEqual(fixture.read_guard(fixture.guard_path(desk_root / "workspace"))["state"]["stream_sequence"], 0)

            pair = dict(desktop=desktop_pointer, portal=portal_pointer)
            from unittest.mock import Mock
            version = Mock(return_value=False, origin="https://ltm-beta-cards-version.test")
            with patch.object(fixture, "_card_role_layout", side_effect=layouts.__getitem__), \
                    patch("portal.beta_data_version.BetaDataVersion.from_haos_file", return_value=version):
                for role, dest in (("desktop", desk_root / "card-peer"), ("portal", portal_peer)):
                    version.return_value = False
                    with self.assertRaises(AccessDenied):
                        fixture.activate_installed_card_store(role, pair)
                    self.assertFalse((dest / "haos-sync.json").exists())
                    version.return_value = True
                    stale = pair | {role: dict(revision=1, digest="f"*64)}
                    with self.assertRaises(AccessDenied):
                        fixture.activate_installed_card_store(role, stale)
                    self.assertFalse((dest / "haos-sync.json").exists())
                    fixture.activate_installed_card_store(role, pair)
                    version.assert_called_with(dict(op="verify", pair=pair))
                    self.assertEqual((dest / "haos-sync.json").stat().st_nlink, 1)
                    self.assertFalse((dest / ".haos-sync-pending.json").exists())
