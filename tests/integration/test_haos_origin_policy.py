from pathlib import Path
from tempfile import TemporaryDirectory
from contextlib import contextmanager
from time import monotonic, sleep
import stat
from types import SimpleNamespace
from unittest.mock import patch
import unittest
from uuid import uuid4

from portal.haos_origin_policy import PortalOriginController, PortalOriginPolicy


class PortalOriginPolicyTest(unittest.TestCase):
    def setUp(self):
        self.path = Path(self.enterContext(TemporaryDirectory())) / "policy"
        self.ids = {"installation": str(uuid4()), "epoch": str(uuid4())}

    def open(self, eligible=("off", "local", "public"), initial="local", **identity):
        return PortalOriginPolicy(self.path, **dict(self.ids, **identity),
                                  eligible=frozenset(eligible), initial=initial)

    def test_existing_mode_migrates_or_fails_closed_after_eligibility_removed(self):
        policy = self.open()
        self.assertEqual(policy.status()["mode"], "local")
        self.assertEqual(self.open(initial="public").status()["mode"], "local")
        self.assertEqual(policy.apply(dict(mode="public", generation=0, operation=str(uuid4())),
                                      recheck=lambda: True)["mode"], "public")
        self.assertEqual(self.open().status()["generation"], 1)
        reduced = self.open(("off", "local")).status()
        self.assertEqual(reduced, {"mode":"off", "generation":2, "eligible":["local", "off"]})
        restored = self.open(initial="public")
        self.assertEqual(restored.status(), {"mode":"off", "generation":2,
                                             "eligible":["local", "off", "public"]})
        with self.assertRaises(PermissionError):
            restored.apply(dict(mode="public", generation=1, operation=str(uuid4())), recheck=lambda: True)
        self.assertEqual(restored.status()["mode"], "off")
        self.assertEqual(restored.apply(dict(mode="local", generation=2, operation=str(uuid4())),
                                        recheck=lambda: True)["mode"], "local")
        self.assertEqual(stat.S_IMODE((self.path / "origin-policy.json").stat().st_mode), 0o600)
        with self.assertRaises(PermissionError):
            self.open(epoch=str(uuid4())).status()

    def test_replay_does_not_mutate_and_stale_or_revoked_state_does_not_commit(self):
        policy = self.open()
        intent = dict(mode="off", generation=0, operation=str(uuid4()))
        with self.assertRaises(PermissionError):
            policy.apply(intent, recheck=lambda: False)
        self.assertEqual(policy.status()["mode"], "local")
        accepted = policy.apply(intent, recheck=lambda: True)
        self.assertEqual(accepted["generation"], 1)
        self.assertEqual(policy.apply(intent, recheck=lambda: True), accepted)
        for alternate in (dict(intent, mode="local"), dict(intent, operation=str(uuid4()))):
            with self.assertRaises(PermissionError):
                policy.apply(alternate, recheck=lambda: True)
        policy.apply(dict(mode="local", generation=1, operation=str(uuid4())), recheck=lambda: True)
        with self.assertRaises(PermissionError):
            policy.apply(intent, recheck=lambda: True)

    def test_unprovisioned_public_mode_is_rejected(self):
        policy = self.open(("off", "local"))
        with self.assertRaises(PermissionError):
            policy.apply(dict(mode="public", generation=0, operation=str(uuid4())), recheck=lambda: True)
        self.assertEqual(policy.status()["generation"], 0)

    def test_explicit_local_adoption_is_private_only_and_starts_off(self):
        private = self.open(("off", "local"))
        self.assertFalse(private.desktop_owns_local())
        self.assertFalse(self.path.exists())
        self.assertEqual(private.status()["mode"],"local")
        adopt = dict(mode="off",generation=0,operation=str(uuid4()),adopt_local=True)
        for intent in (dict(adopt,mode="public"),dict(adopt,mode="local"),dict(adopt,adopt_local=False)):
            with self.assertRaises(PermissionError):
                private.apply(intent,recheck=lambda:True)
        with self.assertRaises(PermissionError):
            self.open().apply(adopt,recheck=lambda:True)
        with self.assertRaises(PermissionError):
            private.apply(adopt,recheck=lambda:False)
        self.assertFalse(private.desktop_owns_local())
        self.assertEqual(private.apply(adopt,recheck=lambda:True)["mode"],"off")
        after = self.open(("off", "local"),initial="off")
        self.assertTrue(after.desktop_owns_local())
        self.assertEqual(after.status()["generation"],1)
        self.assertTrue(private.apply(adopt,recheck=lambda:True)["mode"]=="off")
        with self.assertRaises(PermissionError):
            self.open(("off", "local"),epoch=str(uuid4())).desktop_owns_local()
        self.assertEqual(self.open(("off",),initial="off").status()["mode"],"off")
        self.assertFalse(after.desktop_owns_local())
        self.assertEqual(after.status()["generation"],2)

    def test_normal_pair_restores_only_adopted_private_capability_and_veto_cancels(self):
        from portal import haos_pair_setup
        from portal.haos_peer_registry import HAOSPortalPeerRegistry

        path = self.path / "origin-policy"
        slot = PortalOriginPolicy(path, **self.ids, eligible=frozenset({"off","local"}), initial="local")
        owner = SimpleNamespace(installation_identity=lambda:(self.ids["installation"],self.ids["epoch"]))
        paired = {"congregation_peer_transport":True}
        with (patch.dict("os.environ", {"LTM_PRIVATE_PAIR_CANDIDATE":"1"}),
              patch.object(haos_pair_setup, "isolated_owned_login_image", return_value=False),
              patch.object(haos_pair_setup, "PORTAL", self.path),
              patch.object(HAOSPortalPeerRegistry,"from_owned_admin_key",return_value=owner)):
            restore = haos_pair_setup._managed_local_after_pair
            self.path.mkdir()
            self.assertFalse(restore(paired))
            slot.apply(dict(mode="off",generation=0,operation=str(uuid4()),adopt_local=True),recheck=lambda:True)
            self.assertTrue(restore(paired))
            self.assertFalse(restore(dict(paired,public_beta_login=True)))
            self.assertFalse(restore(dict(paired,private_device_login=True)))
            self.assertEqual(slot.status()["mode"],"off")
            self.assertFalse(restore(dict(paired,paired_local_origin=False)))
            self.assertFalse(restore(paired))
            self.assertFalse(slot.desktop_owns_local())

    def test_linked_state_never_opens_fallback(self):
        policy = self.open()
        policy.status()
        (self.path / "origin-policy.json").unlink()
        (self.path / "origin-policy.json").symlink_to(self.path / "missing")
        with self.assertRaises(OSError):
            policy.status()

    def test_worker_stops_one_origin_before_opening_another_and_keeps_off_on_restart(self):
        operations = []
        active = set()

        @contextmanager
        def start(mode):
            self.assertFalse(active)
            active.add(mode)
            operations.append(("start",mode))
            try:
                yield lambda: True
            finally:
                active.remove(mode)
                operations.append(("stop",mode))

        def controller():
            return PortalOriginController(self.open(), {"local":lambda:start("local"),
                                                       "public":lambda:start("public")})

        def wait(target, managed):
            until = monotonic()+2
            while monotonic()<until:
                if managed.request({"action":"status"},lambda: True)["active"] == target:
                    return
                sleep(.01)
            self.fail(f"Did not reach keyless origin status {target}")

        with controller().run() as managed:
            wait("local",managed)
            managed.request({"action":"configure","intent":{
                "mode":"public","generation":0,"operation":str(uuid4())}},lambda: True)
            wait("public",managed)
            managed.request({"action":"configure","intent":{
                "mode":"off","generation":1,"operation":str(uuid4())}},lambda: True)
            wait("off",managed)
        with controller().run() as restarted:
            wait("off",restarted)
            self.assertEqual(restarted.request({"action":"status"},lambda: True)["mode"],"off")
        self.assertEqual(operations,[("start","local"),("stop","local"),
                                     ("start","public"),("stop","public")])

    def test_worker_does_not_open_new_origin_when_teardown_is_uncertain(self):
        operations = []

        @contextmanager
        def start(mode):
            operations.append(mode)
            yield lambda: True
            if mode == "local":
                raise OSError("fictional unconfirmed stop")

        managed = PortalOriginController(self.open(), {"local":lambda:start("local"),"public":lambda:start("public")})
        with managed.run():
            until = monotonic()+2
            while managed.request({"action":"status"},lambda: True)["active"] != "local" and monotonic()<until:
                sleep(.01)
            managed.request({"action":"configure","intent":{
                "mode":"public","generation":0,"operation":str(uuid4())}},lambda: True)
            while managed.request({"action":"status"},lambda: True)["active"] != "unavailable" and monotonic()<until:
                sleep(.01)
            self.assertEqual(managed.request({"action":"status"},lambda: True)["active"], "unavailable")
        self.assertEqual(operations,["local"])
