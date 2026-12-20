"""Fake serial observations only; never invokes Docker or a HAOS VM."""
import json
from pathlib import Path
import sys
import tempfile
import unittest

from scripts import private_haos_vm_boot_gate as gate

GOOD = {"result": "ok", "data": {"hassos": "18.4", "supervisor": "2026.12.0",
                                  "homeassistant": "2026.12.1", "docker": "29.0.0"}}


def read_prefix():
    return ("import os; read=lambda: bytes(iter(lambda: os.read(0,1)[0],13)); "
            "print('homeassistant login: ', end=''); assert read() == b'root'; "
            "print('~ # ', end=''); ")


class CliProbeTests(unittest.TestCase):
    def test_echoed_inspect_cannot_advance_and_order_fixed(self):
        p = gate.ContainerCliProbe("18.4")
        first = p.next_command()
        self.assertIn(b"hassio_supervisor", first)
        self.assertNotIn(b"LTM_CST_S", first)
        p.feed(first)
        self.assertIsNone(p.next_command())
        p.feed(b"LTM_CST_S running")
        second = p.next_command()
        self.assertIn(b"hassio_cli", second)
        self.assertNotIn(b"LTM_CST_C", second)
        p.feed(second)
        self.assertIsNone(p.next_command())
        p.feed(b"LTM_CST_C running")
        self.assertEqual(p.next_command(), b"timeout 15 docker exec hassio_cli ha info --no-progress --raw-json\r")
        p.feed(json.dumps(GOOD).encode())
        self.assertEqual(p.result["hassos"], "18.4")

    def test_absence_confirmed_only_by_successful_filtered_query(self):
        for evidence, state in ((b"LTM_CEX_C 0 ", "absent"),
                                (b"LTM_CEX_C 1 ", "unconfirmed"),
                                (b"LTM_CEX_C 0 hassio_cli", "unconfirmed")):
            p = gate.ContainerCliProbe("18.4")
            p.next_command()
            p.feed(b"LTM_CST_S running")
            p.next_command()
            p.feed(b"LTM_CST_C ")
            fallback = p.next_command()
            self.assertIn(b"name=^/hassio_cli$", fallback)
            p.feed(fallback)
            self.assertIsNone(p.next_command())
            p.feed(evidence)
            self.assertEqual(p.obs["cli_container"], state)
            self.assertIsNone(p.next_command())
            self.assertFalse(p.obs["info_attempted"])

    def test_any_nonrunning_container_means_no_info(self):
        for sup, cli in (("starting", "running"), ("exited", "running"), ("running", "exited")):
            p = gate.ContainerCliProbe("18.4")
            p.next_command()
            p.feed(("LTM_CST_S " + sup).encode())
            if sup == "starting":
                p.next_command()
                p.feed(b"LTM_CEX_S 0 hassio_supervisor")
            p.next_command()
            p.feed(("LTM_CST_C " + cli).encode())
            self.assertIsNone(p.next_command())
            self.assertFalse(p.obs["info_attempted"])

    def test_same_fake_serial_noninteractive_info_is_distinct_from_no_json(self):
        for with_reply in (True, False):
            p = gate.ContainerCliProbe("18.4")
            sup = p.next_command()
            p.feed(b"LTM_CST_S running")
            cli = p.next_command()
            p.feed(b"LTM_CST_C running")
            info = p.next_command()
            response = json.dumps(GOOD) if with_reply else "not a structured reply"
            program = (read_prefix()
                       + "assert read() == " + repr(sup[:-1])
                       + "; print('LTM_CST_S running'); print('~ # ', end=''); assert read() == "
                       + repr(cli[:-1])
                       + "; print('LTM_CST_C running'); print('~ # ', end=''); assert read() == "
                       + repr(info[:-1]) + "; print(" + repr(response) + ")")
            with tempfile.TemporaryDirectory() as work:
                observed, result = gate.wait_container_cli(
                    [sys.executable, "-u", "-c", program], Path(work), timeout=3)
            self.assertEqual(observed["supervisor_container"], "running")
            self.assertEqual(observed["cli_container"], "running")
            self.assertTrue(observed["info_attempted"])
            self.assertEqual(observed["terminal"], "matching_noninteractive_info" if with_reply else "no_matching_cli_json")
            self.assertEqual(result is not None, with_reply)
