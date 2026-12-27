from dataclasses import replace
from contextlib import redirect_stderr, redirect_stdout
from datetime import datetime, timedelta, timezone
from io import StringIO
import shutil
from pathlib import Path
import tempfile
from types import SimpleNamespace
from unittest.mock import patch
from uuid import uuid4

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from distrikt.app import haos_peer_registry as desktop_registry
from portal import haos_pair_setup, haos_peer_registry as portal_registry, haos_peer_transport
from portal.access_policy import AccessDenied, Freshness
from portal.account_administration import AccountAdministration, AccountCommand
from portal.haos_account_store import HAOSAccountStore
from portal.haos_setup import main as setup
from portal.haos_pair_cli import finish_desktop, pair_portal, prove_desktop
from portal.haos_login import open_haos_login
from test_portal_content_encryption import Client
from portal.haos_publisher_invitation import HAOSPublisherInvitations, issue_guarded_publisher_invitation
from portal.invitations import Decision, PURPOSE
from portal.haos_deployment import BETA_ORIGIN, HAOSDeployment
from portal.peer_pairing import Binding
import test_portal_d19_pairing as fixture


class HAOSOwnedPairTests(fixture.PairingTests):
    def test_desktop_setup_fingerprint_only_reads_existing_public_identity(self):
        from hashlib import sha256
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            with patch.object(haos_pair_setup, "DESKTOP", root):
                self.assertIsNone(haos_pair_setup.desktop_setup_fingerprint())
                self.assertEqual(list(root.iterdir()), [])
                folder, certificate = haos_pair_setup._identity(root, "desktop")
                self.assertEqual(haos_pair_setup.desktop_setup_fingerprint(), sha256(certificate).hexdigest())
                public = folder / "app.pem"
                public.chmod(0o644)
                self.assertIsNone(haos_pair_setup.desktop_setup_fingerprint())
                public.chmod(0o600)
                (root / "desktop-peer").mkdir()
                self.assertIsNone(haos_pair_setup.desktop_setup_fingerprint())

    def test_first_pair_review_never_overrides_legacy_or_applies_after_pause_or_identity_change(self):
        own, peer = "aa" * 32, "bb" * 32
        switches = {"congregation_peer_transport": True, "version_token": "x" * 43}
        draft_key = haos_pair_setup.DESKTOP_PAIR_DRAFT
        with patch.object(haos_pair_setup, "desktop_setup_fingerprint", return_value=own) as public:
            saved = haos_pair_setup.desktop_pairing_draft(switches, {"portal_pin": peer, "confirmed": True})
            self.assertEqual(set(saved), {"desktop_pin", "portal_pin", "version_origin"})
            with self.assertRaises(PermissionError):
                haos_pair_setup.desktop_pairing_draft(switches, {"portal_pin": own, "confirmed": True})
            with self.assertRaises(PermissionError):
                haos_pair_setup.desktop_pairing_draft(switches, {"portal_pin": peer, "confirmed": False})
            with self.assertRaises(PermissionError):
                haos_pair_setup.desktop_pairing_draft(switches, {"portal_pin": peer, "confirmed": True,
                                                                 "version_origin": "https://other.invalid"})
            config = {"portal_opt_in": True, draft_key: saved}
            result = haos_pair_setup.load_desktop_pairing_draft(switches, config)
            self.assertEqual(result["peer_fingerprint"], peer)
            self.assertEqual(result["version_token"], switches["version_token"])
            for legacy in (dict(switches, peer_fingerprint="cc" * 32),
                           dict(switches, version_origin="https://other.invalid"),
                           dict(switches, version_token=""),
                           dict(switches, congregation_peer_transport=False)):
                self.assertIs(haos_pair_setup.load_desktop_pairing_draft(legacy, config), legacy)
            self.assertIs(haos_pair_setup.load_desktop_pairing_draft(
                switches, dict(config, portal_opt_in=False)), switches)
            for identity in ("dd" * 32, None):
                public.return_value = identity
                self.assertIs(haos_pair_setup.load_desktop_pairing_draft(switches, config), switches)

    def test_desktop_witness_stage_is_private_bound_expiring_and_legacy_safe(self):
        own = "ab" * 32
        switches = {"congregation_peer_transport":True}
        values = {key:letter*43 for key,letter in zip(sorted(haos_pair_setup._WITNESS_TOKEN_FIELDS),"abcd")}
        with tempfile.TemporaryDirectory() as work:
            root = Path(work)
            with patch.object(haos_pair_setup,"DESKTOP",root), patch.object(
                    haos_pair_setup,"desktop_setup_fingerprint",return_value=own) as identity, patch.object(
                    haos_pair_setup,"isolated_owned_login_image",return_value=False), patch.object(
                    haos_pair_setup,"_version_host",return_value="fixture.invalid"), patch.object(
                    haos_pair_setup.time,"time",return_value=1000) as clock:
                self.assertIs(haos_pair_setup.load_desktop_witness(switches),switches)
                for request in (dict(values,confirmed=False), dict(values,confirmed=True,host="elsewhere"),
                                dict.fromkeys(values,"x"*43) | {"confirmed":True}):
                    with self.assertRaises(PermissionError):
                        haos_pair_setup.stage_desktop_witness(switches,request)
                reviewed = dict(values,confirmed=True)
                self.assertEqual(haos_pair_setup.stage_desktop_witness(switches,reviewed),{"state":"staged"})
                draft = root / haos_pair_setup._DESKTOP_WITNESS_DRAFT
                self.assertEqual(draft.stat().st_mode & 0o777, 0o600)
                self.assertEqual(haos_pair_setup.load_desktop_witness(switches),
                                 dict(switches,version_origin="https://fixture.invalid",**values))
                peer = "ef"*32
                combined = dict(switches,version_origin="https://fixture.invalid",**values)
                cfg = {"portal_opt_in": True, haos_pair_setup.DESKTOP_PAIR_DRAFT:
                       haos_pair_setup.desktop_pairing_draft(combined,{"portal_pin":peer,"confirmed":True})}
                self.assertEqual(haos_pair_setup.desktop_startup_pairing_options(switches,cfg),
                                 dict(combined,peer_fingerprint=peer))
                self.assertIs(haos_pair_setup.desktop_startup_pairing_options(
                    switches,dict(cfg,portal_opt_in=False)),switches)
                self.assertEqual(haos_pair_setup.desktop_startup_pairing_options(
                    switches,{"portal_opt_in":True}),combined)
                for override in (dict(version_token="e"*43), dict(peer_fingerprint="ef"*32),
                                 dict(version_origin="https://elsewhere.invalid")):
                    configured = dict(switches,**override)
                    self.assertIs(haos_pair_setup.load_desktop_witness(configured),configured)
                    with self.assertRaises(PermissionError):
                        haos_pair_setup.stage_desktop_witness(configured,reviewed)
                with self.assertRaises(FileExistsError):
                    haos_pair_setup.stage_desktop_witness(switches,reviewed)
                identity.return_value=None
                self.assertIs(haos_pair_setup.load_desktop_witness(switches),switches)
                identity.return_value="cd"*32
                self.assertIs(haos_pair_setup.load_desktop_witness(switches),switches)
                identity.return_value=own
                clock.return_value=4600
                self.assertIs(haos_pair_setup.load_desktop_witness(switches),switches)
                clock.return_value=1000
                draft.chmod(0o644)
                with self.assertRaises(PermissionError):
                    haos_pair_setup.load_desktop_witness(switches)

    def test_desktop_witness_explicit_reset_and_paired_retirement_only_remove_stage(self):
        switches = {"congregation_peer_transport": True}
        values = {key:letter*43 for key,letter in zip(sorted(haos_pair_setup._WITNESS_TOKEN_FIELDS),"abcd")}
        with tempfile.TemporaryDirectory() as work:
            root = Path(work)
            with patch.object(haos_pair_setup,"DESKTOP",root), patch.object(
                    haos_pair_setup,"desktop_setup_fingerprint",return_value="ab"*32) as identity, patch.object(
                    haos_pair_setup,"isolated_owned_login_image",return_value=False), patch.object(
                    haos_pair_setup,"_version_host",return_value="fixture.invalid"), patch.object(
                    haos_pair_setup.time,"time",return_value=1000) as clock, patch.object(
                    haos_pair_setup.HAOSDeployment,"load",return_value=None) as deployment:
                current_marker = root / "existing-runtime-marker"
                current_marker.write_text("unchanged", encoding="ascii")
                stage = root / haos_pair_setup._DESKTOP_WITNESS_DRAFT
                haos_pair_setup.stage_desktop_witness(switches,dict(values,confirmed=True))
                clock.return_value=4600
                self.assertIs(haos_pair_setup.load_desktop_witness(switches),switches)
                with self.assertRaises(PermissionError):
                    haos_pair_setup.discard_desktop_witness(switches,{"confirmed":False})
                with self.assertRaises(PermissionError):
                    haos_pair_setup.retire_desktop_witness(switches)
                self.assertTrue(stage.is_file())
                stage.chmod(0o644)
                with self.assertRaises(PermissionError):
                    haos_pair_setup.discard_desktop_witness(switches,{"confirmed":True})
                stage.chmod(0o600)
                self.assertEqual(haos_pair_setup.discard_desktop_witness(switches,{"confirmed":True}),
                                 {"state":"not_staged"})
                self.assertFalse(stage.exists())
                haos_pair_setup.stage_desktop_witness(switches,dict(values,confirmed=True))
                identity.return_value=None
                with self.assertRaises(PermissionError):
                    haos_pair_setup.discard_desktop_witness(switches,{"confirmed":True})
                from types import SimpleNamespace
                deployment.return_value=SimpleNamespace(data_version_origin="https://other.invalid")
                with self.assertRaises(PermissionError):
                    haos_pair_setup.retire_desktop_witness(switches)
                deployment.return_value=SimpleNamespace(data_version_origin="https://fixture.invalid")
                haos_pair_setup.retire_desktop_witness(switches)
                haos_pair_setup.retire_desktop_witness(switches)
                self.assertFalse(stage.exists())
                self.assertEqual(current_marker.read_text(encoding="ascii"),"unchanged")

    def test_portal_first_witness_approval_binds_only_disjoint_role_inputs_to_reviewed_pin(self):
        pin = "de"*32
        d = {key:letter*43 for key,letter in zip(sorted(haos_pair_setup._WITNESS_TOKEN_FIELDS),"abcd")}
        p = {key:letter*43 for key,letter in zip(sorted(haos_pair_setup._PORTAL_WITNESS_FIELDS),"efg")}
        review={"portal_pin":pin,"tokens":p}
        self.assertEqual(haos_pair_setup._portal_first_pair_input(d,pin,review),p)
        self.assertIsNot(haos_pair_setup._portal_first_pair_input(d,pin,review),p)
        for invalid in (
            dict(review,portal_pin="ab"*32),
            dict(review,version_origin="http://elsewhere.invalid"),
            dict(review,tokens=dict(p,version_setup_key=d["version_setup_key"])),
            dict(review,tokens=dict(p,version_token=d["version_token"])),
            dict(review,tokens=dict(p,version_token=p["card_version_token"])),
            dict(review,tokens={"version_token":p["version_token"]}),
        ):
            with self.assertRaises(PermissionError):
                haos_pair_setup._portal_first_pair_input(d,pin,invalid)

    def test_portal_first_witness_eligibility_does_not_adopt_legacy_or_browser_modes(self):
        opts = {"congregation_peer_transport":True,"accept_desktop_witness_setup":True}
        with patch.object(haos_pair_setup,"isolated_owned_login_image",return_value=False):
            self.assertTrue(haos_pair_setup._portal_first_pair_eligible(opts))
            for fields in ({"accept_desktop_witness_setup":False},
                           {"congregation_peer_transport":False},
                           {"private_device_login":True},{"paired_local_origin":True},{"public_beta_login":True},
                           {"version_origin":"https://existing.invalid"},{"directory_version_token":"b"*43},
                           {"version_token":"a"*43}):
                self.assertFalse(haos_pair_setup._portal_first_pair_eligible(dict(opts,**fields)))
        with patch.object(haos_pair_setup,"isolated_owned_login_image",return_value=True):
            self.assertFalse(haos_pair_setup._portal_first_pair_eligible(opts))

    def test_portal_first_witness_frame_is_used_only_by_matching_reviewed_mode(self):
        from uuid import uuid4

        with patch.object(haos_pair_setup,"_version_host",return_value="fixture.invalid"):
            deployment=haos_pair_setup.HAOSDeployment(str(uuid4()),"desktop",haos_pair_setup.BETA_ORIGIN,
                                                        "https://fixture.invalid")
            values={key:letter*43 for key,letter in zip(sorted(haos_pair_setup._PORTAL_WITNESS_FIELDS),"efg")}
            frame=haos_pair_setup._portal_bootstrap_frame(deployment,values)
            self.assertEqual(haos_pair_setup._parse_portal_bootstrap(frame,allow_witness=True),
                             (deployment,values))
            self.assertEqual(haos_pair_setup._parse_portal_bootstrap(vars(deployment)),(deployment,None))
            for wrong_frame, mode in ((frame, False), (vars(deployment), True),
                                       (dict(frame,setup_mode="unknown"),True),
                                       (dict(frame,public_mode=True),True),
                                       (dict(frame,deployment=dict(vars(deployment),role="portal")),True),
                                       (dict(frame,deployment=dict(vars(deployment),
                                            data_version_origin="https://elsewhere.invalid")),True)):
                with self.assertRaises(PermissionError):
                    haos_pair_setup._parse_portal_bootstrap(wrong_frame,allow_witness=mode)

    def test_portal_first_witness_ceremony_writes_only_after_matching_local_mode(self):
        import json
        from unittest.mock import Mock
        from uuid import uuid4

        with tempfile.TemporaryDirectory() as work, patch.object(
                haos_pair_setup,"_version_host",return_value="fixture.invalid"):
            folder = Path(work)/"pairing-identity"
            deployment = haos_pair_setup.HAOSDeployment(str(uuid4()),"desktop",haos_pair_setup.BETA_ORIGIN,
                                                         "https://fixture.invalid")
            values = {key:letter*43 for key,letter in zip(sorted(haos_pair_setup._PORTAL_WITNESS_FIELDS),"efg")}
            frame = haos_pair_setup._portal_bootstrap_frame(deployment,values)
            link=Mock()
            class StopBeforeRegistry(Exception):
                pass
            with patch.object(haos_pair_setup,"_receive",return_value=json.dumps(frame).encode()), patch.object(
                    haos_pair_setup,"_send") as send, patch.object(haos_pair_setup.HAOSDeployment,"write_new") as save, patch.object(
                    haos_pair_setup,"_install_marker") as marker, patch.object(
                    haos_pair_setup,"_install_card_marker") as cards, patch.object(
                    haos_pair_setup,"_install_directory_marker",side_effect=StopBeforeRegistry) as directory:
                with self.assertRaises(PermissionError):
                    haos_pair_setup._ceremony(link,"portal",folder,b"public","ab"*32,"cd"*32,
                                             deployment.data_version_origin,None,None)
                for call in (send,save,marker,cards,directory):
                    call.assert_not_called()
                with self.assertRaises(StopBeforeRegistry):
                    haos_pair_setup._ceremony(link,"portal",folder,b"public","ab"*32,"cd"*32,
                                             deployment.data_version_origin,None,None,accept_portal_witness=True)
                reply = json.loads(send.call_args.args[1])
                self.assertEqual(reply["role"],"portal")
                self.assertNotIn("portal_witness",reply)
                self.assertFalse(any(value in json.dumps(reply) for value in values.values()))
                save.assert_called_once_with(folder.parent)
                for call, field in ((marker,"version_token"),(cards,"card_version_token"),
                                    (directory,"directory_version_token")):
                    root, args_config, value = call.call_args.args
                    self.assertEqual((root,args_config.role,value),(folder.parent,"portal",values[field]))

    def test_combined_desktop_draft_never_transfers_portal_inputs_without_separate_matching_review(self):
        opts={"congregation_peer_transport":True}
        local={key:letter*43 for key,letter in zip(sorted(haos_pair_setup._WITNESS_TOKEN_FIELDS),"abcd")}
        remote={key:letter*43 for key,letter in zip(sorted(haos_pair_setup._PORTAL_WITNESS_FIELDS),"efg")}
        review={"portal_pin":"13"*32,"tokens":remote}
        with tempfile.TemporaryDirectory() as work, patch.object(haos_pair_setup,"DESKTOP",Path(work)), patch.object(
                haos_pair_setup,"desktop_setup_fingerprint",return_value="12"*32), patch.object(
                haos_pair_setup,"isolated_owned_login_image",return_value=False), patch.object(
                haos_pair_setup,"_version_host",return_value="fixture.invalid"):
            self.assertEqual(haos_pair_setup.stage_desktop_witness(opts,dict(local,confirmed=True,portal_review=review)),
                             {"state":"staged"})
            local_config=haos_pair_setup.load_desktop_witness(opts)
            self.assertNotIn("portal_review",local_config)
            self.assertFalse(any(value in local_config.values() for value in remote.values()))
            self.assertEqual(haos_pair_setup.desktop_startup_pairing_input(opts,{"portal_opt_in":False}),(opts,None))
            self.assertEqual(haos_pair_setup.desktop_startup_pairing_input(opts,{"portal_opt_in":True}),(local_config,None))
            field=haos_pair_setup.DESKTOP_PAIR_DRAFT
            cfg={"portal_opt_in":True,field:haos_pair_setup.desktop_pairing_draft(
                 local_config,{"portal_pin":"14"*32,"confirmed":True})}
            with self.assertRaises(PermissionError):
                haos_pair_setup.desktop_startup_pairing_input(opts,cfg)
            cfg[field]=haos_pair_setup.desktop_pairing_draft(
                 local_config,{"portal_pin":review["portal_pin"],"confirmed":True})
            self.assertEqual(haos_pair_setup.desktop_startup_pairing_input(opts,cfg),
                             (dict(local_config,peer_fingerprint=review["portal_pin"]),review))

    def test_portal_witness_receipt_is_private_and_bound_to_completed_slot(self):
        from uuid import uuid4

        with tempfile.TemporaryDirectory() as work, patch.object(haos_pair_setup,"PORTAL",Path(work)), patch.object(
                haos_pair_setup,"isolated_owned_login_image",return_value=False), patch.object(
                haos_pair_setup,"_version_host",return_value="fixture.invalid"):
            opts={"congregation_peer_transport":True}
            root=Path(work)
            config=haos_pair_setup.HAOSDeployment(str(uuid4()),"portal",haos_pair_setup.BETA_ORIGIN,
                                                   "https://fixture.invalid")
            with patch.object(haos_pair_setup.HAOSDeployment,"load",return_value=config) as load:
                self.assertFalse(haos_pair_setup._portal_received_witness(opts))
                haos_pair_setup._portal_witness_receipt(root,config)
                self.assertTrue(haos_pair_setup._portal_received_witness(opts))
                self.assertEqual((root/haos_pair_setup._PORTAL_WITNESS_RECEIPT).stat().st_mode & 0o777,0o600)
                with self.assertRaises(PermissionError):
                    haos_pair_setup._portal_received_witness(dict(opts,private_device_login=True))
                load.return_value=haos_pair_setup.HAOSDeployment(str(uuid4()),"portal",haos_pair_setup.BETA_ORIGIN,
                                                                 "https://fixture.invalid")
                with self.assertRaises(PermissionError):
                    haos_pair_setup._portal_received_witness(opts)

    def test_initial_pairing_review_persists_only_public_setup_for_the_same_local_store(self):
        from contextlib import closing
        from distrikt.app.store import Store

        options = {"congregation_peer_transport": True, "version_token": "x" * 43}
        request = {"portal_pin": "ab" * 32, "confirmed": True}
        field = haos_pair_setup.DESKTOP_PAIR_DRAFT
        with tempfile.TemporaryDirectory() as work, patch.object(
                haos_pair_setup, "desktop_setup_fingerprint", return_value="cd" * 32):
            with closing(Store(work)) as store:
                with self.assertRaises(PermissionError):
                    haos_pair_setup.save_desktop_pairing_draft(store, options, request)
                with store.transaction():
                    state = dict(store.require("settings", "config"), portal_opt_in=True)
                    store.put("settings", state)
                card = store.mutate("card.save", {"number": "F31-01", "temporary": True})["id"]
                self.assertEqual(haos_pair_setup.save_desktop_pairing_draft(store, options, request),
                                 {"state": "staged"})
            with closing(Store(work)) as reopened:
                saved = reopened.require("settings", "config")
                self.assertNotIn("version_token", saved[field])
                self.assertEqual(haos_pair_setup.load_desktop_pairing_draft(options, saved)["peer_fingerprint"],
                                 request["portal_pin"])
                self.assertEqual(reopened.require("cards", card)["number"],"F31-01")

    def test_startup_retries_contact_but_never_data_version(self):
        with patch.object(haos_peer_transport, "sleep") as pause:
            with patch.object(haos_peer_transport, "probe_portal_transport",
                              side_effect=["unverified", "verified", "unverified"]) as probe:
                self.assertEqual(haos_peer_transport.confirm_startup_connection(check_data_version=True),
                                 ("verified", "unverified"))
                self.assertEqual([call.kwargs for call in probe.call_args_list],
                                 [{}, {}, {"verify_version": True}])
                pause.assert_called_once_with(1)
            pause.reset_mock()
            with patch.object(haos_peer_transport, "probe_portal_transport",
                              return_value="unverified") as probe:
                self.assertEqual(haos_peer_transport.confirm_startup_connection(check_data_version=True),
                                 ("unverified", "waiting_for_portal"))
                self.assertEqual([call.kwargs for call in probe.call_args_list], [{}] * 4)
                self.assertEqual([call.args for call in pause.call_args_list], [(1,), (2,), (4,)])

    def test_missing_version_configuration_is_not_a_failed_version_check(self):
        with patch.object(haos_peer_transport, "probe_portal_transport", return_value="verified") as probe:
            self.assertEqual(haos_peer_transport.confirm_startup_connection(check_data_version=False),
                             ("verified", "not_configured"))
            probe.assert_called_once_with()

    def test_isolated_owned_image_uses_only_local_supervisor_aliases_and_witness(self):
        from portal import haos_deployment,haos_pair_setup

        with tempfile.TemporaryDirectory() as work:
            root = Path(work)
            module = root / "portal" / "haos_deployment.py"
            module.parent.mkdir()
            module.touch()
            with patch.object(haos_deployment,"__file__",str(module)):
                self.assertEqual(haos_pair_setup._version_host(),"betaversion.localterritorymanager.com")
                self.assertEqual(haos_deployment.beta_app_ids(),
                                 ("9e5a50d1_distrikt_beta","a688c396_ltm_portal_fixture_preview"))
                marker = root / "ci-owned-login"
                marker.write_bytes(b"isolated owned login only\n")
                self.assertEqual(haos_pair_setup._version_host(),"ltm-beta-version.test")
                addresses = [[(None,None,None,None,("172.30.32.40",9245))],
                             [(None,None,None,None,("172.30.32.41",9245))]]
                with patch.object(haos_peer_transport.socket,"getaddrinfo",side_effect=addresses) as resolve:
                    self.assertEqual(haos_peer_transport._addresses(),("172.30.32.40","172.30.32.41"))
                self.assertEqual([call.args[0] for call in resolve.call_args_list],
                                 ["local-distrikt-beta","local-ltm-portal-fixture-preview"])
                marker.write_bytes(b"unexpected mode\n")
                with self.assertRaises(ValueError):
                    haos_pair_setup._version_host()

    def test_normal_labels_require_a_reviewed_beta_profile(self):
        from haos_publisher_selection import _reviewed_fictional_workspace

        volume = Path("/fictional-tests")
        shadow = SimpleNamespace(root=volume / "distrikt-beta")
        with patch.object(haos_pair_setup, "DESKTOP", volume / "ltm-2.0-beta"):
            self.assertFalse(_reviewed_fictional_workspace(shadow))
            shadow._haos_approved_existing_profile = True
            self.assertTrue(_reviewed_fictional_workspace(shadow))
            shadow.root = volume / "distrikt"
            self.assertFalse(_reviewed_fictional_workspace(shadow))

    def test_both_owned_registries_reopen_same_approved_credential(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        portal_path, desktop_path = root / "portal", root / "desktop"
        settings = HAOSDeployment(str(uuid4()), "portal", BETA_ORIGIN,
                                  "https://version.example.test")
        desktop_settings = replace(settings, role="desktop")
        for path, config in ((portal_path, settings), (desktop_path, desktop_settings)):
            path.mkdir(mode=0o700)
            config.write_new(path)
        self.enterContext(patch.object(portal_registry, "DEPLOYMENT_ROOT", portal_path))
        self.enterContext(patch.object(desktop_registry, "DEPLOYMENT_ROOT", desktop_path))

        (portal_path / "portal-peer").mkdir(mode=0o700)
        with redirect_stdout(StringIO()):
            self.assertEqual(setup(["initialize-desktop"]), 0)
        key = desktop_path / "desktop-peer" / "admin.key"
        secret = key.read_bytes()
        self.assertEqual(len(secret), 32)
        with redirect_stderr(StringIO()):
            self.assertEqual(setup(["initialize-desktop"]), 2)
        self.assertEqual(key.read_bytes(), secret)

        def open_portal():
            return portal_registry.HAOSPortalPeerRegistry(admin_public_key=self.key.public_key())

        portal = open_portal()
        desktop = desktop_registry.HAOSDesktopPeerRegistry()
        public = portal.path.parent / "admin.pub"
        public.write_bytes(self.key.public_key().public_bytes(
            serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo))
        public.chmod(0o600)
        operator = root / "operator.pem"
        operator.touch(mode=0o600)
        operator.write_bytes(Ed25519PrivateKey.generate().private_bytes(serialization.Encoding.PEM,
            serialization.PrivateFormat.PKCS8, serialization.NoEncryption()))
        with redirect_stderr(StringIO()):
            self.assertEqual(setup(["initialize-peer", "--admin-key", str(operator)]), 2)
        self.assertFalse(portal.path.exists())
        operator.write_bytes(self.key.private_bytes(serialization.Encoding.PEM,
            serialization.PrivateFormat.PKCS8, serialization.NoEncryption()))
        operator.chmod(0o600)
        with redirect_stdout(StringIO()) as success:
            self.assertEqual(setup(["initialize-peer", "--admin-key", str(operator)]), 0)
        self.assertIn("ikke parret", success.getvalue())
        portal_id, epoch_id = portal.installation_identity()
        with self.assertRaises(AccessDenied):
            portal.initialize()
        binding = Binding(settings.installation, portal_id, epoch_id,
                          self.pins["desktop"], self.pins["portal"])

        for folder, role in ((portal.path.parent, "portal"), (desktop.root, "desktop")):
            for source, target in ((role + ".key", "app.key"), (role + ".pem", "app.pem"),
                                   ("ca.pem", "ca.pem")):
                shutil.copyfile(self.folder / source, folder / target)
                (folder / target).chmod(0o600)
        pins = dict(desktop_pin=binding.desktop_pin, portal_pin=binding.portal_pin)
        def exchange(packet, deadline):
            self.assertEqual(packet["deadline"], deadline)
            with self.assertRaises(AccessDenied):
                prove_desktop(packet, **dict(pins, portal_pin=self.pins["portal2"]))
            return prove_desktop(packet, **pins)
        receipt = pair_portal(registry=portal, approval_key=self.key,
                             desktop_certificate=self.folder / "desktop.pem",
                             exchange=exchange, **pins)
        local = finish_desktop(receipt, port=fixture.free_port(), **pins)
        credential = receipt["credential"]

        self.assertEqual(desktop_registry.HAOSDesktopPeerRegistry().binding(credential), local)
        reopened = open_portal()
        with reopened._transaction() as db:
            self.assertEqual(reopened._peer(db), binding.identity())
            self.assertEqual([row[0] for row in reopened._active(db, reopened._time(db))],
                             [credential])
            self.assertFalse(db.execute("SELECT 1 FROM sqlite_schema WHERE name IN "
                                        "('accounts', 'cards', 'b12_credentials')").fetchall())
        with self.assertRaises(ValueError):
            self.registry.__class__(portal.path, admin_public_key=self.key.public_key())._check_registry_file()

        with patch.object(haos_peer_transport, "_addresses", return_value=("127.0.0.2", "127.0.0.3")):
            with patch.object(haos_peer_transport, "PORT", fixture.free_port()):
                with haos_peer_transport.portal_transport_service():
                    self.assertEqual(haos_peer_transport.probe_portal_transport(), "verified")
                self.assertEqual(haos_peer_transport.probe_portal_transport(), "unverified")
                def portal_finishes_starting(_):
                    startup.enter_context(haos_peer_transport.portal_transport_service())

                from contextlib import ExitStack
                with ExitStack() as startup:
                    with patch.object(haos_peer_transport, "sleep", side_effect=portal_finishes_starting) as wait:
                        self.assertEqual(haos_peer_transport.confirm_startup_connection(check_data_version=False),
                                         ("verified", "not_configured"))
                        wait.assert_called_once_with(1)


        # The existing login isn't read, copied, or reset by first setup.
        old = portal_path / "fictional-login-v1"
        old.mkdir()
        (old / "marker").write_text("fictional old slot")
        accounts = HAOSAccountStore(reopened)
        with redirect_stdout(StringIO()) as success:
            self.assertEqual(setup(["prepare-first-login"]), 0)
        self.assertIn("Ingen forkynderkonto", success.getvalue())
        from portal.haos_login_keys import KEYS
        key_path = accounts.folder / KEYS
        initial_keys = key_path.read_bytes()
        with redirect_stdout(StringIO()):
            self.assertEqual(setup(["prepare-first-login"]), 0)
        self.assertEqual(initial_keys, key_path.read_bytes())
        key_path.write_bytes(b"fictional malformed service keys")
        with redirect_stderr(StringIO()):
            self.assertEqual(setup(["prepare-first-login"]), 2)
        self.assertEqual(key_path.read_bytes(), b"fictional malformed service keys")
        key_path.unlink()  # Fixture only. The operator command cannot do this.
        with redirect_stderr(StringIO()) as refused:
            self.assertEqual(setup(["initialize-accounts"]), 2)
        self.assertIn("Ingen nulstilling", refused.getvalue())
        now = datetime.now(timezone.utc)
        account, publisher, group = (str(uuid4()) for _ in range(3))
        with accounts.open() as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM accounts").fetchone(), (0,))
            self.assertEqual(db.execute("SELECT COUNT(*) FROM b12_credentials").fetchone(), (0,))
            create = AccountCommand("create", account, publisher, 0, 1)
            snapshot = AccountCommand("snapshot", account, publisher, 1, 1,
                                      role="publisher", group_id=group, enabled=True)
            authority = AccountAdministration(db,
                verify_desktop=lambda c, i, e: c in (create, snapshot) and (i,e) == (portal_id,epoch_id),
                freshness_for=lambda _, i, e: Freshness(i,e,now,now+timedelta(minutes=1),True))
            db.execute("BEGIN IMMEDIATE")
            db.execute("INSERT INTO groups VALUES (?,?)", (group, "TEST-GROUP"))
            db.execute("INSERT INTO publishers VALUES (?,?,?)", (publisher, group, "TEST-PUBLISHER"))
            authority.apply(create)
            authority.apply(snapshot)
            db.execute("COMMIT")
            issued = int(now.timestamp())
            decision = Decision(account, publisher, portal_id, epoch_id, 1, PURPOSE, 1, issued, issued+60)
            invitation = HAOSPublisherInvitations(settings, authority, clock=lambda: now,
                verify_desktop_decision=lambda candidate: candidate == decision).issue(decision)
            self.assertEqual(invitation.origin, BETA_ORIGIN)
        with HAOSAccountStore(open_portal()).open() as db:
            self.assertEqual(db.execute("SELECT account_id,publisher_id FROM accounts").fetchall(),
                             [(account, publisher)])
            self.assertEqual(db.execute("SELECT account_id FROM c13_invitations").fetchall(), [(account,)])
            self.assertEqual(db.execute("SELECT COUNT(*) FROM b12_credentials").fetchone(), (0,))
        self.assertEqual((old / "marker").read_text(), "fictional old slot")

        from portal.beta_data_version import BetaDataVersion
        from portal.haos_account_version import guarded_account_change, portal_account_pointer
        from portal.haos_version_gate import HAOSVersionGate, VersionPointer
        marker = BetaDataVersion(settings.data_version_origin, "portal", "a" * 43)
        gate = HAOSVersionGate(settings, marker, monotonic=lambda: 1.0)
        desktop_current = VersionPointer("desktop", 1, "a" * 64)
        operations = []
        portal_before = portal_account_pointer(accounts)
        def witness(request):
            operations.append(request)
            return True

        with patch.object(BetaDataVersion, "__call__", side_effect=witness):
            result = guarded_account_change(accounts, gate, read_desktop=lambda: desktop_current,
                deadline=2, action=lambda db: db.execute("UPDATE groups SET label='TEST New group'").rowcount)
        self.assertEqual(result, 1)
        self.assertEqual([x["op"] for x in operations], ["verify", "prepare", "finish"])
        self.assertEqual(operations[1]["ticket"], operations[2]["ticket"])
        self.assertEqual(operations[0]["pair"]["portal"], portal_before.request_value())
        self.assertEqual(operations[2]["pair"]["portal"]["revision"], portal_before.revision+1)
        self.assertNotIn("TEST", str(operations))
        def freshness(_, i, e):
            return Freshness(i,e,now,now+timedelta(minutes=1),True)

        next_decision = replace(decision, sequence=2)
        def approve(candidate):
            return candidate == next_decision
        params = dict(read_desktop=lambda: desktop_current, verify_desktop_decision=approve,
                      freshness_for=freshness, deadline=2, clock=lambda: now)
        operations.clear()
        with patch.object(BetaDataVersion, "__call__", side_effect=witness):
            with self.assertRaises(AccessDenied):
                issue_guarded_publisher_invitation(accounts, gate, decision, **params)
            self.assertEqual(operations, [])
            prior_code = invitation.code
            invitation = issue_guarded_publisher_invitation(accounts, gate, next_decision, **params)
            self.assertNotEqual(prior_code, invitation.code)
            self.assertEqual([x["op"] for x in operations], ["verify", "prepare", "finish"])
            with self.assertRaises(AccessDenied):
                issue_guarded_publisher_invitation(accounts, gate, next_decision, **params)
            self.assertEqual(len(operations), 3)
        self.assertNotIn(invitation.code, str(operations))

        from portal.haos_first_publisher import (PublisherEnrollment, decode_publisher_enrollment,
                                                  enroll_and_issue)
        fresh = replace(decision, account_id=str(uuid4()), publisher_id=str(uuid4()), sequence=3)
        new_publisher = PublisherEnrollment(settings.installation, str(uuid4()), fresh)
        expected = dict(read_desktop=lambda: desktop_current,
            verify_enrollment=lambda approval: approval == new_publisher,
            freshness_for=freshness, deadline=2, clock=lambda: now)
        operations.clear()
        with patch.object(BetaDataVersion, "__call__", side_effect=witness):
            with self.assertRaises(AccessDenied):
                enroll_and_issue(accounts, gate, replace(new_publisher, group_id=group), **expected)
            self.assertEqual(operations, [])
            first_code = enroll_and_issue(accounts, gate, new_publisher, **expected)
            self.assertEqual(first_code.origin, BETA_ORIGIN)
            self.assertEqual([x["op"] for x in operations], ["verify","prepare","finish"])
            with self.assertRaises(AccessDenied):
                enroll_and_issue(accounts, gate, new_publisher, **expected)
            self.assertEqual(len(operations), 3)
        with accounts.open() as db:
            self.assertEqual(db.execute("SELECT role,group_id FROM account_authorization WHERE account_id=?",
                                        (fresh.account_id,)).fetchall(), [("publisher",new_publisher.group_id)])
            self.assertEqual(db.execute("SELECT label FROM publishers WHERE publisher_id=?",
                                        (fresh.publisher_id,)).fetchall(), [("",)])

        # Retry through the same guarded receiver without creating an account.
        def retry(candidate):
            retry_now = datetime.fromtimestamp(candidate.decision.issued, timezone.utc)
            return enroll_and_issue(accounts, gate, candidate, read_desktop=lambda: desktop_current,
                verify_enrollment=lambda approval: approval == candidate, deadline=2,
                clock=lambda: retry_now, freshness_for=lambda _,i,e: Freshness(
                    i,e,retry_now,retry_now+timedelta(minutes=10),True))

        renewal = replace(new_publisher, for_mail=True, decision=replace(fresh,
            sequence=fresh.sequence+1, issued=fresh.expires, expires=fresh.expires+600))
        early = replace(renewal, decision=replace(renewal.decision, issued=fresh.expires-1,
                                                expires=fresh.expires+599))
        operations.clear()
        with patch.object(BetaDataVersion, "__call__", side_effect=witness):
            for denied in (early, replace(renewal, group_id=group),
                           replace(renewal, decision=replace(renewal.decision, publisher_id=str(uuid4())))):
                with self.assertRaises(AccessDenied):
                    retry(denied)
            self.assertEqual(operations, [])
            renewed = retry(renewal)
            self.assertTrue(renewed.reissued)
            self.assertEqual(renewed.account_id, first_code.account_id)
            self.assertNotEqual(renewed.code, first_code.code)
            with self.assertRaises(AccessDenied):
                retry(renewal)
            self.assertEqual([x["op"] for x in operations], ["verify","prepare","finish"])
        with accounts.open() as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM accounts WHERE publisher_id=?",
                                        (fresh.publisher_id,)).fetchone(), (1,))
            self.assertEqual(db.execute("SELECT sequence FROM c13_invitations WHERE account_id=?",
                                        (fresh.account_id,)).fetchone(), (renewal.decision.sequence,))

        # Model a previously registered key independently of redemption state.
        # The same operation must be refused without changing that credential.
        credential = (b"fixture-key", b"fixture-public", 7, fresh.account_id, fresh.publisher_id,
                      portal_id, epoch_id, 1, BETA_ORIGIN, "betaportal.localterritorymanager.com", "0"*64, 0)
        with accounts.open() as db:
            db.execute("INSERT INTO b12_credentials VALUES (?,?,?,?,?,?,?,?,?,?,?,?)", credential)
        next_retry = replace(renewal, decision=replace(renewal.decision,
            sequence=renewal.decision.sequence+1, issued=renewal.decision.expires,
            expires=renewal.decision.expires+600))
        operations.clear()
        with patch.object(BetaDataVersion, "__call__", side_effect=witness):
            with self.assertRaises(AccessDenied):
                retry(next_retry)
            self.assertEqual(operations, [])
        with accounts.open() as db:
            self.assertEqual(db.execute("SELECT * FROM b12_credentials WHERE account_id=?",
                                        (fresh.account_id,)).fetchone(), credential)

        # An explicit witnessed reset can supersede an unexpired redeemed
        # handoff, but preserves identity, records and the attempt budget.
        with accounts.open() as db:
            import hashlib
            db.execute("UPDATE c13_invitations SET token_hash=NULL,redemption_hash=? WHERE account_id=?",
                       (hashlib.sha256(b"fictional redemption").digest(),fresh.account_id))
            before_ids = db.execute("SELECT * FROM publishers WHERE publisher_id=?",(fresh.publisher_id,)).fetchall()
        reset = replace(renewal, reset=True, decision=replace(renewal.decision, revision=2,
                   sequence=renewal.decision.sequence+1, issued=renewal.decision.issued+1,
                   expires=renewal.decision.expires+1))
        from portal.haos_first_publisher import encode_publisher_enrollment
        self.assertEqual(decode_publisher_enrollment(encode_publisher_enrollment(reset)),reset)
        operations.clear()
        with patch.object(BetaDataVersion, "__call__", side_effect=witness):
            with self.assertRaises(AccessDenied):
                retry(replace(reset, group_id=group))
            self.assertEqual(operations, [])
            replacement = retry(reset)
            self.assertTrue(replacement.reset)
            self.assertEqual(replacement.account_id, first_code.account_id)
            self.assertNotEqual(replacement.code, renewed.code)
            with self.assertRaises(AccessDenied):
                retry(reset)
            self.assertEqual([x["op"] for x in operations], ["verify","prepare","finish"])
        with accounts.open() as db:
            self.assertEqual(db.execute("SELECT auth_revision,enabled FROM accounts WHERE account_id=?",
                                        (fresh.account_id,)).fetchone(),(2,1))
            self.assertEqual(db.execute("SELECT revision,revoked FROM b12_credentials WHERE account_id=?",
                                        (fresh.account_id,)).fetchall(),[(1,1)])
            self.assertEqual(db.execute("SELECT * FROM publishers WHERE publisher_id=?",
                                        (fresh.publisher_id,)).fetchall(),before_ids)
            self.assertEqual(db.execute("SELECT revision,redemption_hash FROM c13_invitations WHERE account_id=?",
                                        (fresh.account_id,)).fetchall(),[(2,None)])

        # Existing reviewed staff accounts may reset through that same staff
        # receiver, not through the ordinary mail or an unreviewed receiver.
        for n, staff_role in enumerate(("group_assistant","group_overseer")):
            staff_other = "group_overseer" if staff_role == "group_assistant" else "group_assistant"
            staff_decision = replace(fresh,account_id=str(uuid4()),publisher_id=str(uuid4()),sequence=30+n*10)
            staff = PublisherEnrollment(settings.installation,str(uuid4()),staff_decision,role=staff_role)

            def reviewed_staff(candidate, *, reviewed=True):
                stamp = datetime.fromtimestamp(candidate.decision.issued,timezone.utc)
                return enroll_and_issue(accounts,gate,candidate,read_desktop=lambda:desktop_current,
                    verify_enrollment=lambda approval:approval == candidate,deadline=2,clock=lambda:stamp,
                    freshness_for=lambda _,i,e:Freshness(i,e,stamp,stamp+timedelta(minutes=10),True),
                    _allow_fictional_staff=reviewed)

            with self.subTest(role=staff_role), patch.object(BetaDataVersion,"__call__",side_effect=witness):
                with self.assertRaises(AccessDenied):
                    encode_publisher_enrollment(replace(staff,for_mail=True))
                first = reviewed_staff(staff)
                key = (("old-"+staff_role).encode(), b"fake-public", 7, staff_decision.account_id,
                       staff_decision.publisher_id, portal_id, epoch_id, 1, BETA_ORIGIN,
                       "betaportal.localterritorymanager.com", "0"*64, 0)
                with accounts.open() as db:
                    db.execute("INSERT INTO b12_credentials VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",key)
                reset_staff = replace(staff,for_mail=True,reset=True,decision=replace(staff_decision,
                   revision=2,sequence=staff_decision.sequence+1,issued=staff_decision.issued+1,
                   expires=staff_decision.issued+601))
                operations.clear()
                with self.assertRaises(AccessDenied):
                    reviewed_staff(reset_staff,reviewed=False)
                with self.assertRaises(AccessDenied):
                    reviewed_staff(replace(reset_staff,role=staff_other))
                with self.assertRaises(AccessDenied):
                    reviewed_staff(replace(reset_staff,group_id=group))
                self.assertEqual(operations,[])
                replacement = reviewed_staff(reset_staff)
                self.assertTrue(replacement.reset)
                self.assertEqual(replacement.account_id,first.account_id)
                self.assertNotEqual(replacement.code,first.code)
                with accounts.open() as db:
                    self.assertEqual(db.execute("""SELECT a.auth_revision,a.enabled,b.role,b.group_id
                        FROM accounts a JOIN account_authorization b USING(account_id) WHERE account_id=?""",
                        (staff_decision.account_id,)).fetchall(),[(2,1,staff_role,staff.group_id)])
                    self.assertEqual(db.execute("SELECT revision,revoked FROM b12_credentials WHERE account_id=?",
                        (staff_decision.account_id,)).fetchall(),[(1,1)])

        # First-run setup cannot manufacture replacement keys for an account store.
        with redirect_stderr(StringIO()):
            self.assertEqual(setup(["prepare-first-login"]), 2)
        self.assertFalse(key_path.exists())

        from portal.haos_login_keys import load_keys
        with self.assertRaises(FileNotFoundError):
            load_keys(accounts)
        with redirect_stdout(StringIO()):
            self.assertEqual(setup(["initialize-login-keys"]), 0)
        beta_public = load_keys(accounts).public()
        with redirect_stderr(StringIO()):
            self.assertEqual(setup(["initialize-login-keys"]), 2)
        self.assertEqual(load_keys(accounts).public(), beta_public)
        with open_haos_login(accounts, verify_desktop_decision=approve,
                             freshness_for=freshness, clock=lambda: now) as (login, _):
            self.assertEqual(login.descriptor()["origin"], BETA_ORIGIN)
            client = Client(SimpleNamespace(transport=login, clock=lambda: now))
            client.begin()
            granted = client.send("auth.invitation.verify", {"invitation_token": invitation.code})
            self.assertEqual(granted["kind"], "recovery_only")
            public = client.send("auth.options", {"account_id":account})["publicKey"]
            self.assertEqual(public["rp"]["id"], "betaportal.localterritorymanager.com")
            self.assertEqual(login._routes, {})

        # Both genuine app journals supply their own pointer over the pinned TLS connection.
        import json
        from haos_publisher_approvals import DesktopPublisherApprovals
        journal = DesktopPublisherApprovals(desktop_path)
        journal.initialize()
        for root, deployment in ((desktop_path, desktop_settings), (portal_path, settings)):
            config = root / "beta-data-version.json"
            config.write_text(json.dumps({"role":deployment.role,"origin":deployment.data_version_origin,
                                          "token":"x"*43}))
            config.chmod(0o600)
        expected = {"desktop":journal.pointer().request_value(),
                    "portal":portal_account_pointer(accounts).request_value()}
        roles = []
        def check_exact(marker, request):
            roles.append(marker.role)
            return request == {"op":"verify","pair":expected}
        with patch.object(haos_peer_transport, "_addresses", return_value=("127.0.0.2", "127.0.0.3")):
            with patch.object(haos_peer_transport, "PORT", fixture.free_port()):
                with haos_peer_transport.portal_transport_service():
                    with patch.object(BetaDataVersion, "__call__", autospec=True, side_effect=check_exact):
                        self.assertEqual(haos_peer_transport.probe_portal_transport(verify_version=True), "verified")
                    self.assertCountEqual(roles, ["desktop","portal"])
                    expected["portal"] = dict(expected["portal"], revision=999)
                    with patch.object(BetaDataVersion, "__call__", autospec=True, side_effect=check_exact):
                        self.assertEqual(haos_peer_transport.probe_portal_transport(verify_version=True), "unverified")

        # Use the actual Desktop administrator selection, durable guarded
        # approval, and both app journals; only the external marker is local.
        from haos_publisher_selection import select_publisher, verified_selection
        from profile_accounts import ProfileAccounts
        from store import Store
        self.enterContext(patch.object(haos_pair_setup, "DESKTOP", desktop_path))
        local = Store(desktop_path.parent / "ltm-2.0-beta-fictional" / "workspace")
        self.addCleanup(local.close)
        person = local.mutate("publisher.save", {"name":"Helene Eksempel","group":"Nord"})["id"]
        with local.transaction():
            settings_record = local.get("settings", "config")
            settings_record.update(portal_opt_in=True, portal_browser_origin=BETA_ORIGIN)
            local.put("settings", settings_record)
        admin = ProfileAccounts(local.root)
        admin.bootstrap("TEST Admin","Fictional local 123!")
        token = admin.login("TEST Admin","Fictional local 123!","TEST")
        selection = select_publisher(local, admin, token, desktop_settings, {"publisher_id":person})
        self.assertTrue(selection.mail_eligible)
        self.assertFalse(replace(selection, fictional_workspace=False).mail_eligible)
        self.assertFalse(replace(selection, portal_role="group_overseer").mail_eligible)
        desktop_marker = BetaDataVersion(settings.data_version_origin,"desktop","x"*43)
        desktop_gate = HAOSVersionGate(desktop_settings, desktop_marker, monotonic=lambda:1.0)
        known_pair = {"desktop":journal.pointer().request_value(),
                      "portal":portal_account_pointer(accounts).request_value()}
        held = []

        reject_portal_version = False

        def independent(marker, request):
            if marker.role == "portal" and reject_portal_version:
                return False
            if request["op"] == "verify":
                return not held and request["pair"] == known_pair
            if request["op"] == "prepare":
                if held or request["pair"] != known_pair or marker.role != request["side"]:
                    return False
                held.append((request["side"], request["ticket"]))
                return True
            if request["op"] == "finish" and held == [(request["side"],request["ticket"])]:
                side = request["side"]
                other = "portal" if side == "desktop" else "desktop"
                if request["pair"][other] != known_pair[other] or (
                        request["pair"][side]["revision"] != known_pair[side]["revision"]+1):
                    return False
                known_pair.update(request["pair"])
                held.clear()
                return True
            return False

        with patch.object(BetaDataVersion, "__call__", autospec=True, side_effect=independent):
            portal_version = portal_account_pointer(accounts)
            with patch.object(haos_peer_transport, "_addresses", return_value=("127.0.0.2", "127.0.0.3")):
                with patch.object(haos_peer_transport, "PORT", fixture.free_port()):
                    before = journal.pointer()
                    with self.assertRaises(AccessDenied):
                        journal.approve_peer(local, admin, token, expected=selection)
                    self.assertEqual(journal.pointer(), before)
                    with haos_peer_transport.portal_transport_service():
                        self.assertEqual(haos_peer_transport.read_verified_portal_pointer(), portal_version)
                        self.assertIsNone(haos_peer_transport.read_verified_enrollment_pointer())
                        with self.assertRaises(AccessDenied):
                            journal.approve_peer(local, admin, token, expected=selection)
                    self.assertEqual(journal.pointer(), before)

                    def must_not_receive(*_):
                        self.fail("Readiness must not send an enrollment")

                    with haos_peer_transport.portal_transport_service(enrollment_rechecked=must_not_receive,
                            account_pointer=lambda: portal_account_pointer(accounts)):
                        approval = journal.approve_peer(local, admin, token, expected=selection, for_mail=True)
                    self.assertEqual(journal.pointer().revision, before.revision+1)
            observed = approval
            message = journal.enrollment_payload(local, admin, token, expected=selection,
                approval=approval, portal_identity=(portal_id, epoch_id), gate=desktop_gate,
                read_portal=lambda:portal_version, deadline=2, for_mail=True)
            approval_pointer = journal.pointer()
            exact = decode_publisher_enrollment(message)
            self.assertEqual(exact, PublisherEnrollment(settings.installation, observed.group_id,
                Decision(observed.account_id, observed.publisher_id, portal_id, epoch_id, 1, PURPOSE,
                         observed.sequence, observed.issued, observed.expires), for_mail=True))
            self.assertEqual(observed.expires - observed.issued, 600)
            self.assertTrue(exact.transport_current(observed.issued + 59))
            self.assertFalse(exact.transport_current(observed.issued + 60))
            from portal.haos_first_publisher import encode_publisher_enrollment
            legacy_message = encode_publisher_enrollment(replace(exact,
                decision=replace(exact.decision, expires=exact.decision.issued + 60), for_mail=False))
            with self.assertRaises(AccessDenied):
                encode_publisher_enrollment(replace(exact,for_mail=False))
            with self.assertRaises(AccessDenied):
                encode_publisher_enrollment(replace(exact,role="group_overseer"))

            for invalid in (message[:-1] + b',"name":"Test"}',
                            message[:-1] + b',"group_id":"duplicate"}',
                            message.replace(b'"sequence":' + str(observed.sequence).encode(),
                                            b'"sequence":true'),
                            message + b" ", b" " * 641):
                with self.assertRaises((AccessDenied, ValueError)):
                    decode_publisher_enrollment(invalid)

            def export(identity, portal_pointer, _deadline):
                self.assertEqual(portal_pointer, portal_version)
                return journal.enrollment_payload(local, admin, token, expected=selection,
                    approval=approval, portal_identity=identity, gate=desktop_gate,
                    read_portal=lambda: portal_version, deadline=2, for_mail=True)

            def verify_exact(candidate):
                with verified_selection(local, admin, token, desktop_settings,
                                        {"publisher_id":person}) as current:
                    return (current == selection and candidate == exact
                            and journal.pointer() == approval_pointer and int(journal.clock()) < observed.expires)

            def actual_clock():
                return datetime.now(timezone.utc)

            def received_freshness(*_):
                self.fail("A paired invitation must not assume browser account authority")

            # The exact limited invitation scope must come from the live peer,
            # without a test callback looking into Desktop or granting login.
            issued_in_portal = []

            def accept_committed(invitation):
                self.assertFalse(held)
                self.assertEqual(known_pair["portal"]["revision"], portal_version.revision+1)
                issued_in_portal.append(invitation)

            from contextlib import contextmanager
            from portal.haos_account_runtime import open_haos_account_runtime, serve_owned_peer_transport
            from portal.haos_browser_login import create_haos_browser_login, publisher_start_link
            from portal.haos_invitation_handoff import InvitationHandoff

            @contextmanager
            def serve_mail_peer():
                box = InvitationHandoff(accounts.folder.parent / "publisher-invitations")

                def committed(invitation):
                    accept_committed(invitation)
                    box.put(invitation, publisher_start_link(owned, invitation))

                with open_haos_account_runtime(accounts, gate, read_desktop=journal.pointer,
                        verify_desktop_decision=lambda d: d == exact.decision and verify_exact(exact),
                        freshness_for=received_freshness, on_committed=committed,
                        clock=actual_clock, issuance_scope_only=True) as owned:
                    owned._invitation_handoff = box.read_for_new_enrollment
                    with serve_owned_peer_transport(owned):
                        yield create_haos_browser_login(owned, bundle=b"export {};"), owned

            with patch.object(haos_peer_transport, "_addresses", return_value=("127.0.0.2", "127.0.0.3")):
                with patch.object(haos_peer_transport, "PORT", fixture.free_port()):
                    with haos_peer_transport.portal_transport_service():
                        self.assertIs(haos_peer_transport.transfer_publisher_enrollment(export),
                                      haos_peer_transport.EnrollmentDelivery.NOT_SENT)
                    self.assertEqual(portal_account_pointer(accounts), portal_version)
                    self.assertFalse(issued_in_portal)
                    heard = []

                    def capture_but_do_not_ack(enrollment):
                        heard.append(enrollment)
                        return False

                    with haos_peer_transport.portal_transport_service(enrollment_received=capture_but_do_not_ack):
                        self.assertIsNone(haos_peer_transport.read_verified_enrollment_pointer())
                        self.assertFalse(heard)
                        self.assertIs(haos_peer_transport.transfer_publisher_enrollment(
                            lambda *_: legacy_message), haos_peer_transport.EnrollmentDelivery.RECEIPT_UNKNOWN)
                        self.assertEqual(heard, [decode_publisher_enrollment(legacy_message)])
                        self.assertEqual(portal_account_pointer(accounts), portal_version)
                    with serve_mail_peer() as (app, runtime):
                        self.assertEqual(haos_peer_transport.read_verified_enrollment_pointer(), portal_version)
                        self.assertEqual(runtime.pointer(), portal_version)
                        self.assertFalse(issued_in_portal)
                        self._exercise_owned_https_origin(runtime)
                        # A refused check in Portal cannot reach even the export,
                        # much less the guarded writer.
                        def must_not_export(*_):
                            self.fail("A failed Portal version check released the approval")

                        reject_portal_version = True
                        self.assertIs(haos_peer_transport.transfer_publisher_enrollment(must_not_export),
                                      haos_peer_transport.EnrollmentDelivery.NOT_SENT)
                        reject_portal_version = False
                        self.assertFalse(issued_in_portal)
                        self.assertEqual(runtime.pointer(), portal_version)
                        with patch.object(journal, "recheck_inflight", return_value=False):
                            self.assertIs(journal.deliver_peer(local, admin, token, expected=selection,
                                                               approval=approval, mail_handoff=True),
                                          haos_peer_transport.EnrollmentDelivery.RECEIPT_UNKNOWN)
                        self.assertFalse(issued_in_portal)
                        self.assertFalse(held)
                        self.assertEqual(runtime.pointer(), portal_version)
                        from haos_publisher_selection import SelectionConfirmation
                        from portal.haos_invite_mail import BetaInviteMail
                        from test_haos_invite_mail import Connection, KEY, RECIPIENT, Links

                        inbox = Connection()
                        mailer = BetaInviteMail(root / "beta-test-mail", recipients=(RECIPIENT,),
                                                key=KEY, connect=lambda _:inbox)
                        confirmations = SelectionConfirmation.for_peer(journal, local, admin, mailer=mailer,
                                                                       mail_activation=True)
                        preview = confirmations.prepare(token,selection)
                        self.assertEqual(preview["mail_recipients"],[RECIPIENT])
                        # The approval was obtained above to test its actual
                        # guarded bytes and denial paths. The actual form
                        # confirmation now delivers it and submits mock mail.
                        request = {"confirmation":preview["confirmation"], "recipient":RECIPIENT,
                                   "activate":True}
                        self.assertIsNone(journal.read_portal_access(local,account_id=observed.account_id,
                            gate=desktop_gate,read_portal=runtime.pointer,deadline=2))
                        load_gate = HAOSVersionGate.load
                        with (patch.object(journal, "approve_peer", return_value=approval) as already_approved,
                              patch.object(HAOSVersionGate, "load", side_effect=lambda root,*,role:
                                  desktop_gate if role == "desktop" else load_gate(root,role=role))):
                            result = confirmations.commit(token,request)
                            self.assertEqual((result["status"],result["activation"]),("mail_accepted","enabled"))
                            with self.assertRaises(PermissionError):
                                confirmations.commit(token,request)
                            # Fresh permit is not a resend of an activated invitation.
                            fresh = confirmations.prepare(token,selection)
                            with self.assertRaises(PermissionError):
                                confirmations.commit(token,dict(request,confirmation=fresh["confirmation"]))
                        already_approved.assert_called_once_with(local,admin,token,expected=selection,for_mail=True)
                        self.assertEqual(result["code"],issued_in_portal[0].code)
                        posted, = inbox.posts
                        self.assertEqual(posted["to"],[{"email":RECIPIENT}])
                        links = Links()
                        links.feed(posted["htmlContent"])
                        self.assertEqual(links.links,[publisher_start_link(runtime,issued_in_portal[0])])
                        self.assertIn(result["code"],posted["textContent"])
                        self.assertIn(result["code"],posted["htmlContent"])
                        self.assertNotIn(result["code"],links.links[0])
                        created_version = runtime.pointer()
                        self.assertEqual(created_version.revision, portal_version.revision + 1)

                        def repeat(identity, pointer, _deadline):
                            self.assertEqual(pointer, created_version)
                            self.assertEqual(identity, (portal_id, epoch_id))
                            return message

                        self.assertIs(haos_peer_transport.transfer_publisher_enrollment(repeat, mail_handoff=True),
                                      haos_peer_transport.EnrollmentDelivery.RECEIPT_UNKNOWN)
                        self.assertEqual(runtime.pointer(), created_version)
                        self.assertEqual(len(issued_in_portal), 1)
                        self.assertFalse(held)
            self.assertEqual(portal_account_pointer(accounts),created_version)
            access_args = dict(gate=desktop_gate,read_portal=lambda:portal_account_pointer(accounts),deadline=2)
            enabled = journal.read_portal_access(local,account_id=observed.account_id,**access_args)
            self.assertTrue(enabled.enabled)
            self.assertEqual(journal.local_access_stage(local,admin,token,expected=selection),"enabled")
            self.assertEqual(journal.read_portal_access(local,account_id=observed.account_id,**access_args),enabled)

            from concurrent.futures import ThreadPoolExecutor
            from time import monotonic,sleep
            from portal.haos_access_scope_broker import HAOSAccessScopeBroker

            def check_scope(expected):
                broker = HAOSAccessScopeBroker()
                try:
                    with patch.object(haos_peer_transport,"_addresses",return_value=("127.0.0.2","127.0.0.3")):
                        with patch.object(haos_peer_transport,"PORT",fixture.free_port()):
                            with haos_peer_transport.portal_transport_service():
                                self.assertEqual(haos_peer_transport.answer_portal_access_once(local),"unverified")
                            def must_not_wait_for_owner():
                                self.fail("A scope request must use the committed request pointer, not wait on its worker")

                            with haos_peer_transport.portal_transport_service(account_scope_requested=broker.claim,
                                    account_pointer=must_not_wait_for_owner,account_scope_pointer=broker.claimed_pointer):
                                self.assertEqual(haos_peer_transport.answer_portal_access_once(local),"unverified")
                                with ThreadPoolExecutor(max_workers=1) as work:
                                    requested = work.submit(broker.request,observed.account_id,
                                                            portal_pointer=portal_account_pointer(accounts))
                                    end = monotonic()+1
                                    while broker._pending is None and monotonic() < end:
                                        sleep(.005)
                                    self.assertEqual(haos_peer_transport.answer_portal_access_once(local),"verified")
                                    seen = requested.result(timeout=3)
                finally:
                    broker.close()
                self.assertEqual(seen,haos_peer_transport.VerifiedDesktopScope(
                    expected.account_id,expected.publisher_id,expected.group_id,expected.revision,
                    expected.enabled,portal_id,epoch_id,journal.pointer(),binding=binding))

            check_scope(enabled)
            invite_check = dict(access_args,account_id=observed.account_id)
            self.assertEqual(journal.read_portal_access(local,**invite_check,invitation=exact.decision),enabled)
            self.assertIsNone(journal.read_portal_access(local,**invite_check,
                invitation=replace(exact.decision,sequence=exact.decision.sequence+1)))
            self.assertIsNone(journal.read_portal_access(local,**invite_check,
                invitation=replace(exact.decision,expires=exact.decision.expires+1)))

            from portal.haos_account_runtime import open_existing_haos_beta_login,serve_owned_peer_transport
            from portal.haos_browser_login import create_haos_browser_login
            from portal.haos_card_scope import pin_reviewed_card_scope
            from portal.haos_targeted_reservation import TargetedReservationBinding

            card_pair = replace(binding,contract_version="2.0.0")
            target = TargetedReservationBinding(card_pair.desktop_id,portal_id,epoch_id,
                str(uuid4()),1,str(uuid4()),1,1,enabled.account_id,enabled.publisher_id,enabled.group_id,2)

            def check_reviewed_card_scope(*, revoke):
                with (patch.object(haos_peer_transport,"_addresses",return_value=("127.0.0.2","127.0.0.3")),
                      patch.object(haos_peer_transport,"PORT",fixture.free_port()),
                      open_existing_haos_beta_login() as runtime,
                      serve_owned_peer_transport(runtime),
                      ThreadPoolExecutor(max_workers=1) as work):
                    def answer(operation):
                        result = work.submit(operation)
                        end = monotonic()+2
                        while not result.done() and monotonic() < end:
                            demand = runtime._scope_broker._pending
                            if demand is not None and not demand.claimed:
                                self.assertEqual(haos_peer_transport.answer_portal_access_once(local),"verified")
                                break
                            sleep(.005)
                        return result.result(timeout=2)

                    envelope = pin_reviewed_card_scope(runtime,target,card_pair=card_pair,deadline=monotonic()+6)
                    scope = answer(envelope.__enter__)
                    try:
                        self.assertEqual(scope.current().account_id,enabled.account_id)
                        if revoke:
                            local.mutate("publisher.save",{"id":person,"name":"TEST Anna","group":"TEST Other"})
                            with self.assertRaises(AccessDenied):
                                answer(scope.before_receipt)
                            with self.assertRaises(AccessDenied):
                                scope.current()
                        else:
                            original = scope.current()
                            self.assertIsNone(answer(scope.before_receipt))
                            self.assertEqual(scope.current(),original)
                            with self.assertRaises(AccessDenied):
                                scope.before_receipt()
                    finally:
                        envelope.__exit__(None,None,None)
                    with self.assertRaises(AccessDenied):
                        scope.current()

            check_reviewed_card_scope(revoke=False)

            # Normal origin mounts only the reviewed card reads and its
            # guarded actions, never the isolated fixture flags.
            with patch("portal.haos_card_startup._card_marker_configured",return_value=True):
                with open_existing_haos_beta_login() as runtime:
                    import asyncio

                    self.assertEqual(set(runtime._login._routes),
                                     {"cards.available","cards.mine","cards.detail","cards.s12",
                                      "cards.claim","loans.return","loans.retain"})
                    normal_app = create_haos_browser_login(runtime,bundle=b"export {};")
                    async def browser_surface():
                        import httpx
                        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=normal_app,client=None),
                                                     base_url=BETA_ORIGIN) as http:
                            entry = await http.get("/")
                            front = await http.get("/s12-front.mjs")
                            return entry,front
                    entry,front = asyncio.run(browser_surface())
                    self.assertEqual(entry.status_code,200)
                    self.assertIn(b"data-reviewed-card-reads",entry.content)
                    self.assertIn(b"data-reviewed-card-actions",entry.content)
                    self.assertNotIn(b"data-owned-card-actions",entry.content)
                    self.assertEqual(front.status_code,200)

            with patch.object(haos_peer_transport,"_addresses",return_value=("127.0.0.2","127.0.0.3")):
                with patch.object(haos_peer_transport,"PORT",fixture.free_port()):
                    credential = _FictionalAuthenticator()

                    def check_login(runtime, *, relogin):
                        app = create_haos_browser_login(runtime,bundle=b"export {};")
                        broker = runtime._scope_broker
                        with serve_owned_peer_transport(runtime):
                            self.assertIsNone(runtime._receiver)
                            if not relogin:
                                self.assertIsNone(haos_peer_transport.read_verified_enrollment_pointer())
                            with ThreadPoolExecutor(max_workers=1) as work:
                                login_test = work.submit(self._exercise_haos_sign_in,app,runtime,
                                    issued_in_portal[0],actual_clock,wait_for_operator=not relogin,
                                    credential=credential,relogin=relogin)
                                deadline = monotonic()+19
                                checked, allowed = 0, 3 if relogin else 4
                                while not login_test.done() and monotonic() < deadline:
                                    demand = broker._pending
                                    if demand is not None and not demand.claimed and checked < allowed:
                                        self.assertEqual(haos_peer_transport.answer_portal_access_once(local),"verified")
                                        checked += 1
                                    else:
                                        sleep(.01)
                                login_test.result(timeout=2)
                                self.assertEqual(checked,allowed)
                    # Exercise the normal runtime: real per-request peer
                    # checks must allow time for a human between requests.
                    with open_existing_haos_beta_login() as runtime:
                        descriptor = runtime.descriptor()
                        check_login(runtime,relogin=False)
                        self.assertEqual(runtime.pointer().revision,created_version.revision+2)
                    with open_existing_haos_beta_login() as runtime:
                        self.assertEqual(runtime.descriptor(),descriptor)
                        check_login(runtime,relogin=True)
                        self.assertEqual(runtime.pointer().revision,created_version.revision+3)
                        from haos_publisher_selection import guarded_last_sign_in
                        from threading import Lock

                        activity_lock = Lock()
                        with serve_owned_peer_transport(runtime):
                            previous_sign_in = guarded_last_sign_in(journal,local,admin,token,selection,
                                                                    lock=activity_lock)
                            self.assertIsInstance(previous_sign_in,int)
                            self.assertLessEqual(previous_sign_in,int(actual_clock().timestamp()))
                            self.assertGreaterEqual(previous_sign_in,int(actual_clock().timestamp())-10)
                            with self.assertRaises(PermissionError):
                                guarded_last_sign_in(journal,local,admin,"not-administrator",selection,
                                                     lock=activity_lock)
                            self.assertEqual(runtime.pointer().revision,created_version.revision+3)
            check_reviewed_card_scope(revoke=True)
            self.assertFalse(journal.read_portal_access(local,account_id=observed.account_id,**access_args).enabled)
            local.mutate("publisher.save",{"id":person,"name":selection.name,"group":selection.group})
            current = select_publisher(local,admin,token,desktop_settings,{"publisher_id":person})
            self.assertEqual(journal.read_portal_access(local,**invite_check,invitation=exact.decision),enabled)
            denied = journal.record_portal_access(local,admin,token,expected=current,enable=False,**access_args)
            self.assertIsNone(journal.read_portal_access(local,**invite_check,invitation=exact.decision))
            self.assertEqual(local.require("publishers",person)["group"],selection.group)
            self.assertFalse(denied.enabled)
            self.assertEqual(journal.local_access_stage(local,admin,token,expected=current),"disabled")
            self.assertEqual(denied.revision,enabled.revision+1)
            self.assertEqual(journal.read_portal_access(local,account_id=observed.account_id,**access_args),denied)
            check_scope(denied)
            with self.assertRaises(AccessDenied):
                journal.record_portal_access(local,admin,token,expected=current,enable=True,**access_args)

            # Use the normal paired receiver and real guarded Desktop
            # confirmation, but send only to an in-process fake mail inbox.
            old_invitation = issued_in_portal[0]
            original_publisher = local.require("publishers",person).copy()
            paper_ids = []
            for i in range(2):
                paper_card = local.mutate("card.save",{"number":"RESET-PAPER-"+str(i),"name":"Fictional paper"})["id"]
                paper = local.mutate("loan.issue",{"card_id":paper_card,"publisher_id":person,
                                                  "date":"2026-01-01","initial":True})["id"]
                if i == 0:
                    local.mutate("loan.finish",{"id":paper,"date":"2026-01-05","complete":True})
                paper_ids.append(paper)
            paper_before = [local.require("loans",k).copy() for k in paper_ids]
            workspace_revision = local.revision
            rotated = []
            box = InvitationHandoff(accounts.folder.parent / "publisher-invitations")

            def commit_reset(invite):
                self.assertFalse(held)
                self.assertTrue(invite.reset)
                box.put(invite, publisher_start_link(runtime,invite))
                rotated.append(invite)

            with (patch.object(haos_peer_transport,"_addresses",return_value=("127.0.0.2","127.0.0.3")),
                  patch.object(haos_peer_transport,"PORT",fixture.free_port()),
                  open_existing_haos_beta_login(_normal_sink=commit_reset) as runtime):
                runtime._invitation_handoff = box.read_for_new_enrollment
                with serve_owned_peer_transport(runtime):
                    mailbox = Connection()
                    mailer = BetaInviteMail(root/"beta-reset-test-mail",recipients=(),reviewed_address=True,
                                            key=KEY,connect=lambda _:mailbox)
                    # Exercise the real Desktop UI route and its CSRF boundary.
                    import json
                    from threading import Thread
                    from urllib.error import HTTPError
                    from urllib.request import Request,urlopen
                    from server import Server
                    from haos_publisher_selection import bind_haos_publisher_selection

                    with Server(("127.0.0.1",0),local) as desktop_server:
                        desktop_server.haos_beta_invitation_mailer = mailer
                        desktop_server.haos_deployment_state = lambda:"configured"
                        desktop_server.haos_pairing_state = lambda:"paired"
                        bind_haos_publisher_selection(desktop_server,desktop_path)
                        serving = Thread(target=desktop_server.serve_forever,daemon=True)
                        serving.start()
                        try:
                            headers = {"Origin":desktop_server.origin,"Content-Type":"application/json"}

                            def post(path,body):
                                with urlopen(Request(desktop_server.origin+path,data=json.dumps(body).encode(),
                                        headers=headers),timeout=8) as response:
                                    if path == "/api/login":
                                        headers["Cookie"] = response.headers["Set-Cookie"].split(";",1)[0]
                                    return json.load(response)

                            preview_path = "/api/portal/publisher-preview"
                            confirm_path = "/api/portal/publisher-confirm"
                            request_reset = {"publisher_id":person,"reset":True}
                            with self.assertRaises(HTTPError) as logged_out:
                                post(preview_path,request_reset)
                            self.assertIn(logged_out.exception.code,(401,403))
                            post("/api/login",{"name":"TEST Admin","password":"Fictional local 123!"})
                            with self.assertRaises(HTTPError) as missing_csrf:
                                post(preview_path,request_reset)
                            self.assertEqual(missing_csrf.exception.code,403)
                            headers["X-Distrikt-Token"] = desktop_server.profiles.csrf(headers["Cookie"].split("=",1)[1])
                            new_mail = "replacement@example.test"
                            self.assertNotEqual(new_mail,RECIPIENT)
                            preview = post(preview_path,request_reset)
                            self.assertTrue(preview["reset"])
                            rejected_review = post(confirm_path,{"confirmation":preview["confirmation"],
                                                                "review_recipient":new_mail})
                            with self.assertRaises(HTTPError) as changed_address:
                                post(confirm_path,{"confirmation":rejected_review["confirmation"],"recipient":RECIPIENT})
                            self.assertEqual(changed_address.exception.code,403)
                            self.assertFalse(mailbox.posts)
                            preview = post(preview_path,request_reset)
                            review = post(confirm_path,{"confirmation":preview["confirmation"],
                                                       "review_recipient":new_mail})
                            replacement = post(confirm_path,{"confirmation":review["confirmation"],"recipient":new_mail})
                            self.assertEqual(replacement["status"],"mail_accepted")
                        finally:
                            desktop_server.shutdown()
                            serving.join()
                    self.assertEqual(mailbox.posts[0]["to"],[{"email":new_mail}])
                    self.assertEqual(rotated[0].account_id,old_invitation.account_id)
                    self.assertNotEqual(rotated[0].code,old_invitation.code)
                    self.assertIsNone(guarded_last_sign_in(journal,local,admin,token,current,lock=activity_lock))
                    self.assertEqual(local.require("publishers",person),original_publisher)
                    self.assertEqual(local.revision,workspace_revision)
                    self.assertEqual([local.require("loans",k) for k in paper_ids],paper_before)

                    app = create_haos_browser_login(runtime,bundle=b"export {};")
                    with ThreadPoolExecutor(max_workers=1) as work:
                        for invitation, deny, new_key, relogin, expected_checks in (
                            (old_invitation,True,None,False,0),
                            (old_invitation,True,None,True,1),
                            (rotated[0],False,_FictionalAuthenticator(),False,4),
                        ):
                            login_test = work.submit(self._exercise_haos_sign_in,app,runtime,invitation,
                                actual_clock,credential=new_key,relogin=relogin,expect_denied=deny)
                            deadline = monotonic()+8
                            checked = 0
                            while not login_test.done() and monotonic() < deadline:
                                demand = runtime._scope_broker._pending
                                if demand is not None and not demand.claimed and checked < expected_checks:
                                    self.assertEqual(haos_peer_transport.answer_portal_access_once(local),"verified")
                                    checked += 1
                                else:
                                    sleep(.01)
                            login_test.result(timeout=2)
                            self.assertEqual(checked,expected_checks)
                            if deny:
                                self.assertIsNone(guarded_last_sign_in(journal,local,admin,token,current,
                                                                      lock=activity_lock))
                    new_sign_in = guarded_last_sign_in(journal,local,admin,token,current,lock=activity_lock)
                    self.assertIsInstance(new_sign_in,int)
                    self.assertGreaterEqual(new_sign_in,previous_sign_in)

        # Actual paired Desktop review only admits staff reset for the
        # exact historical role, not for a recent local role change.
        with patch.object(BetaDataVersion, "__call__", autospec=True, side_effect=independent):
            staff_id = local.mutate("publisher.save",{"name":"TEST-Group assistant","group":"TEST-Nord",
                "group_role":"assistant"})["id"]
            selection = select_publisher(local,admin,token,desktop_settings,{"publisher_id":staff_id})
            self.assertEqual(selection.portal_role,"group_assistant")
            self.assertFalse(selection.mail_eligible)
            self.assertTrue(selection.reset_mail_eligible)
            staff_invites = []

            def staff_received(invitation):
                box.put(invitation,publisher_start_link(runtime,invitation))
                staff_invites.append(invitation)

            with (patch.object(haos_peer_transport,"_addresses",return_value=("127.0.0.2","127.0.0.3")),
                  patch.object(haos_peer_transport,"PORT",fixture.free_port()),
                  patch("portal.haos_card_startup._card_marker_configured",return_value=True),
                  open_existing_haos_beta_login(_normal_sink=staff_received) as runtime):
                runtime._invitation_handoff = box.read_for_new_enrollment
                with serve_owned_peer_transport(runtime):
                    staff_approval = journal.approve_peer(local,admin,token,expected=selection)
                    self.assertIs(journal.deliver_peer(local,admin,token,expected=selection,approval=staff_approval),
                                  haos_peer_transport.EnrollmentDelivery.RECEIVED)
                    access = journal.record_portal_access(local,admin,token,expected=selection,enable=True,
                        gate=desktop_gate,read_portal=runtime.pointer,deadline=2)
                    self.assertEqual(journal.local_access_summary(local,admin,token,expected=selection),
                                     ("enabled",staff_approval.issued))
                    local.mutate("publisher.save",{"id":staff_id,"name":selection.name,"group":selection.group,"group_role":"overseer"})
                    changed = select_publisher(local,admin,token,desktop_settings,{"publisher_id":staff_id})
                    before = journal.pointer()
                    with self.assertRaises(AccessDenied):
                        journal.approve_peer(local,admin,token,expected=changed,for_mail=True,reset=True)
                    self.assertEqual(journal.pointer(),before)
                    self.assertFalse(held)
                    local.mutate("publisher.save",{"id":staff_id,"name":selection.name,"group":selection.group,"group_role":"assistant"})
                    selection = select_publisher(local,admin,token,desktop_settings,{"publisher_id":staff_id})
                    mailbox = Connection()
                    mailer = BetaInviteMail(root/"beta-staff-reset-test-mail",recipients=(),reviewed_address=True,
                                            key=KEY,connect=lambda _:mailbox)
                    confirm_staff = SelectionConfirmation.for_peer(journal,local,admin,mailer=mailer)
                    self.assertNotIn("review_mail_address",confirm_staff.prepare(token,selection))
                    reset_preview = confirm_staff.prepare(token,selection,reset=True)
                    self.assertTrue(reset_preview["review_mail_address"])
                    recipient = "replacement-staff@example.test"
                    reviewed = confirm_staff.commit(token,{"confirmation":reset_preview["confirmation"],
                                                            "review_recipient":recipient})
                    sent = confirm_staff.commit(token,{"confirmation":reviewed["confirmation"],"recipient":recipient})
                    self.assertEqual(sent["status"],"mail_accepted")
                    self.assertEqual(mailbox.posts[0]["to"],[{"email":recipient}])
                    self.assertEqual(staff_invites[-1].account_id,access.account_id)
                    self.assertTrue(staff_invites[-1].reset)
                    after = journal.read_portal_access(local,account_id=access.account_id,gate=desktop_gate,
                                                        read_portal=runtime.pointer,deadline=2)
                    self.assertEqual((after.role,after.group_id,after.revision),
                                     ("group_assistant",access.group_id,access.revision+1))
            with accounts.open() as db:
                self.assertEqual(db.execute("""SELECT a.auth_revision,b.role,b.group_id FROM accounts a
                    JOIN account_authorization b USING(account_id) WHERE account_id=?""",
                    (access.account_id,)).fetchall(),[(2,"group_assistant",access.group_id)])

        with patch.object(BetaDataVersion, "__call__", side_effect=[True, True, False]):
            with self.assertRaises(AccessDenied):
                guarded_account_change(accounts, gate, read_desktop=lambda: desktop_current,
                    deadline=2, action=lambda db: db.execute("UPDATE groups SET label='TEST ambiguous'"))
        # The local commit made it to SQLite, but the operation did not succeed
        # at the authority boundary and no caller receives a result.
        with accounts.open() as db:
            self.assertEqual(db.execute("SELECT label FROM groups").fetchone(), ("TEST ambiguous",))

    def _exercise_owned_https_origin(self,runtime):
        from http.client import HTTPResponse
        from pathlib import Path
        import os
        import socket
        import ssl
        import tempfile
        from portal.container.haos_public_beta_tunnel import _ephemeral_origin_identity
        from portal.public_beta_login import BETA_HOST
        from scripts.ltm2_public_beta_login import serve_guarded_origin

        with self.subTest("owned Unix TLS origin"):
            try:
                with socket.socket(socket.AF_UNIX,socket.SOCK_STREAM):
                    pass
            except PermissionError:
                if os.environ.get("GITHUB_ACTIONS") == "true":
                    raise
                self.skipTest("Local sandbox denies Unix sockets; the hosted check must run this case")
            with tempfile.TemporaryDirectory(prefix="ltm-origin-",dir="/tmp") as work:
                folder = Path(work).resolve()
                certificate,key,ca = _ephemeral_origin_identity(folder)
                with serve_guarded_origin(runtime,bundle=b"export {};",certificate=certificate,key=key,
                                         ca_bundle=ca,runtime_directory=folder) as endpoint:
                    self.assertEqual(endpoint.stat().st_mode & 0o777,0o600)
                    client_tls = ssl.create_default_context(cafile=str(ca))

                    def get(path,host=BETA_HOST):
                        with socket.socket(socket.AF_UNIX,socket.SOCK_STREAM) as raw:
                            raw.settimeout(3)
                            raw.connect(str(endpoint))
                            with client_tls.wrap_socket(raw,server_hostname=BETA_HOST) as client:
                                client.sendall(
                                    f"GET {path} HTTP/1.1\r\nHost: {host}\r\nConnection: close\r\n\r\n".encode("ascii"))
                                reply = HTTPResponse(client)
                                reply.begin()
                                return reply.status,reply.read()

                    self.assertEqual(get("/haos-sign-in")[0],200)
                    self.assertEqual(get("/fixture-v2-sign-in")[0],404)
                    self.assertEqual(get("/","elsewhere.invalid")[0],403)
                    self.assertFalse((folder/"portal-device-login.json").exists())
                self.assertFalse(endpoint.exists())

    def _exercise_haos_sign_in(self,app,login,invitation,clock,*,wait_for_operator=False,
                               credential=None,relogin=False,expect_denied=False):
        import asyncio
        import json
        from test_portal_haos_smoke import request
        from urllib.parse import parse_qs, urlsplit
        from portal.content_profile import digest
        from portal.content_transport import Reply
        from portal.haos_browser_login import create_haos_browser_login, publisher_start_link
        from portal.session_security import COOKIE

        with self.assertRaises(TypeError):
            create_haos_browser_login(SimpleNamespace(), bundle=b"export {};")
        account_id, code = invitation.account_id, invitation.code
        start = publisher_start_link(login, invitation)
        self.assertNotIn(code, start)
        self.assertEqual(parse_qs(urlsplit(start).fragment),
            {"account": [account_id], "device-key": [digest(login.descriptor())]})

        def route(method, path, *, headers=None, raw=b"", peer=None, host=None):
            headers = dict(headers or ())
            headers["host"] = host or urlsplit(BETA_ORIGIN).netloc
            return asyncio.run(request(app, peer, path, method=method, body=raw, scheme="https",
                headers=[(key.lower().encode(), value.encode()) for key, value in headers.items()]))

        self.assertEqual(route("GET", "/", peer="127.0.0.1")[0], 403)
        self.assertEqual(route("GET", "/", headers={"X-Ingress-Path":"/test"})[0], 403)
        self.assertEqual(route("GET", "/", host="portal.localterritorymanager.com")[0], 403)
        self.assertEqual(route("GET", "/v1/sync/exchange")[0], 404)
        self.assertEqual(route("GET", "/protected-ib-list.mjs")[0], 404)
        status, headers, payload = route("GET", "/haos-sign-in")
        self.assertEqual(status, 200)
        self.assertEqual(headers[b"cache-control"], b"no-store")
        self.assertEqual(json.loads(payload), {"descriptor":login.descriptor()})
        self.assertNotIn(account_id.encode(), payload)
        self.assertNotIn(code.encode(), payload)
        self.assertIn(b"/haos-login.mjs", route("GET", "/")[2])

        def exchange(origin, token, body):
            headers = {"origin":origin, "content-type":"application/jose"}
            if token:
                headers["cookie"] = COOKIE + "=" + token
            status, headers, output = route("POST", "/v1/content", headers=headers, raw=body.encode("ascii"))
            cookie = headers.get(b"set-cookie")
            return Reply(status, output.decode(), cookie.decode() if cookie else None,
                         headers.get(b"content-type") == b"application/jose")

        fixture_transport = SimpleNamespace(transport=SimpleNamespace(descriptor=login.descriptor,exchange=exchange),
                                            clock=clock)
        client = Client(fixture_transport)
        client.begin()
        if expect_denied:
            from test_portal_passkeys import denied
            response = (client.send("auth.options",{"account_id":account_id}) if relogin
                         else client.send("auth.invitation.verify",{"invitation_token":code}))
            self.assertTrue(denied(response))
            return
        if not relogin:
            self.assertEqual(client.send("auth.invitation.verify", {"invitation_token":code})["kind"],
                             "recovery_only")
        if wait_for_operator:
            from time import sleep

            sleep(5.2)  # Longer than the protected operation window; the next lookup must still happen.
        options = client.send("auth.options", {"account_id":account_id})
        self.assertEqual(options["kind"],"authentication" if relogin else "registration")
        self.assertEqual(options["publicKey"].get("rpId") if relogin else options["publicKey"]["rp"]["id"],
                         "betaportal.localterritorymanager.com")
        if credential is not None:
            self.assertEqual(client.send("auth.complete",{"credential":credential.respond(options)})["kind"],
                             "authenticated")
            self.assertEqual(client.send("session.logout",{}),{"closed":True})
        if wait_for_operator:
            from test_portal_passkeys import denied

            # Neither a persistent passkey nor an earlier live response is a new membership grant.
            client = Client(fixture_transport)
            client.begin()
            self.assertTrue(denied(client.send("auth.options",{"account_id":account_id})))


class _FictionalAuthenticator:
    """A disposable positive WebAuthn fixture; never a browser or hardware claim."""
    def __init__(self):
        from cryptography.hazmat.primitives.asymmetric import ec
        from secrets import token_bytes

        self.key = ec.generate_private_key(ec.SECP256R1())
        self.credential_id = token_bytes(32)
        self.sign_count = 0

    def respond(self,options):
        from hashlib import sha256
        from urllib.parse import urlsplit
        from cbor2 import dumps
        from cryptography.hazmat.primitives import hashes
        from cryptography.hazmat.primitives.asymmetric import ec
        from portal import content_profile as p

        registration = options["kind"] == "registration"
        public = options["publicKey"]
        client = p.canonical({"type":"webauthn.create" if registration else "webauthn.get",
                              "challenge":public["challenge"],"origin":BETA_ORIGIN,"crossOrigin":False})
        rp_hash = sha256(urlsplit(BETA_ORIGIN).hostname.encode("ascii")).digest()
        if registration:
            key = self.key.public_key().public_numbers()
            cose = dumps({1:2,3:-7,-1:1,-2:key.x.to_bytes(32,"big"),-3:key.y.to_bytes(32,"big")})
            data = rp_hash + b"\x45" + bytes(20) + len(self.credential_id).to_bytes(2,"big") + self.credential_id + cose
            response = {"attestationObject":p.b64(dumps({"fmt":"none","attStmt":{},"authData":data}))}
        else:
            assert public["allowCredentials"] == [{"type":"public-key","id":p.b64(self.credential_id)}]
            self.sign_count += 1
            data = rp_hash + b"\x05" + self.sign_count.to_bytes(4,"big")
            response = {"authenticatorData":p.b64(data),
                        "signature":p.b64(self.key.sign(data+sha256(client).digest(),ec.ECDSA(hashes.SHA256())))}
        response["clientDataJSON"] = p.b64(client)
        id_ = p.b64(self.credential_id)
        return {"type":"public-key","id":id_,"rawId":id_,"response":response}
