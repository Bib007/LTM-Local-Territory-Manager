"""Static and negative checks only: no QEMU or VM starts in this module."""
from hashlib import sha256
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

from scripts import private_haos_vm_boot_gate as gate


class BootGateTests(unittest.TestCase):
    def test_hash_and_type_before_using_input(self):
        work = Path(self.enterContext(tempfile.TemporaryDirectory()))
        image = work / "image"
        image.write_bytes(b"synthetic test")
        digest = sha256(image.read_bytes()).hexdigest()
        self.assertEqual(gate.clean(image, digest), image.resolve())
        with self.assertRaises(ValueError):
            gate.clean(image, "0" * 64)
        link = work / "link"
        link.symlink_to(image)
        with self.assertRaises(ValueError):
            gate.clean(link, digest)

    def test_command_is_offline_and_uses_disposable_writable_state(self):
        args = gate.argv("/tools/qemu-system-x86_64", Path("/src/image.qcow2"),
                         Path("/src/firmware.fd"), Path("/scratch/vars.fd"))
        self.assertEqual(args[args.index("-net") + 1], "none")
        self.assertIn("tcg,thread=multi", args)
        self.assertIn("file=/src/image.qcow2,if=none,id=haos,format=qcow2,snapshot=on", args)
        self.assertIn("if=pflash,unit=0,format=raw,readonly=on,file=/src/firmware.fd", args)
        self.assertNotIn("-netdev", args)
        self.assertNotIn("-virtfs", args)
        self.assertFalse(any("hostfwd" in arg for arg in args))

    def test_unavailable_runtime_does_not_invoke_any_process(self):
        profile = {"architecture": "x86_64", "qemu": {name: None for name in gate.NAMES}}
        with patch.object(gate, "capabilities", return_value=profile), patch.object(gate, "subprocess") as call:
            with self.assertRaisesRegex(RuntimeError, "no installs attempted"):
                gate.boot(Path("/fictional/img"), "0", Path("/fictional/rom"), "0", Path("/fictional/var"), "0")
            self.assertEqual(call.mock_calls, [])

    def test_guest_info_requires_structured_success_not_a_prompt(self):
        message = b'{"result":"ok","data":{"hassos":"18.3","supervisor":"2026.10.0","homeassistant":"2026.10.1","docker":"27.5.1"}}'
        self.assertIsNone(gate.supervisor_report(b"ha >", "18.3"))
        self.assertIsNone(gate.supervisor_report(message, "17.0"))
        with tempfile.TemporaryDirectory() as work:
            observed = gate.wait_supervisor([
                sys.executable, "-u", "-c",
                "import sys; sys.stdout.write('ha > '); "
                "assert input() == 'info --raw-json'; print(" + repr(message.decode()) + ")",
            ], Path(work), expected_haos="18.3")
        self.assertEqual(observed["hassos"], "18.3")
        self.assertEqual(observed["supervisor"], "2026.10.0")

    def test_stock_kernel_and_init_never_imply_supervisor(self):
        with tempfile.TemporaryDirectory() as work:
            observed = gate.wait_supervisor([
                sys.executable, "-u", "-c",
                "print('Linux version 6.18.52-haos (builder)'); "
                "print('Run /sbin/init as init process')",
            ], Path(work), expected_haos=None, observe_stock=True)
        self.assertEqual(observed, {"stock_kernel_and_init_observed": True})
