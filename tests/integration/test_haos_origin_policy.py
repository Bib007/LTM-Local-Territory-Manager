from pathlib import Path
from tempfile import TemporaryDirectory
from contextlib import contextmanager
from time import monotonic, sleep
import stat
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
