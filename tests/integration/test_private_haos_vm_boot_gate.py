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

    def test_exact_official_serial_login_and_read_only_command(self):
        message = b'{"result":"ok","data":{"hassos":"18.4","supervisor":"2026.12.0","homeassistant":"2026.12.1","docker":"29.1.2","private":"not emitted"}}'
        with tempfile.TemporaryDirectory() as work:
            for prompt, command in (("# ", "ha info --raw-json"), ("~ # ", "ha info --raw-json"),
                                    ("ha > ", "info --raw-json")):
                with self.subTest(prompt=prompt):
                    result = gate.wait_supervisor([
                        sys.executable, "-u", "-c",
                        "import sys; sys.stdout.write('homeassistant login: '); assert input() == 'root'; "
                        "sys.stdout.write(" + repr(prompt) + "); assert input() == " + repr(command) +
                        "; print(" + repr(message.decode()) + ")",
                    ], Path(work), expected_haos="18.4", official_console=True, timeout=3)
                    self.assertEqual(result["homeassistant"], "2026.12.1")
                    self.assertNotIn("private", result)

    def test_never_enters_arbitrary_or_password_console(self):
        with tempfile.TemporaryDirectory() as work:
            for command, official in (("print('arbitrary login: ', end='')", True),
                                      ("print('homeassistant login: ', end='')", False),
                                      ("print('homeassistant login: ', end=''); "
                                       "assert input() == 'root'; print('Password: ', end='')", True)):
                with self.subTest(official=official, command=command), self.assertRaises(RuntimeError):
                    gate.wait_supervisor([sys.executable, "-u", "-c", command], Path(work),
                                         expected_haos="18.4", official_console=official, timeout=2)

    def test_first_unready_response_does_not_count_and_retries_at_prompt(self):
        message = '{"result":"ok","data":{"hassos":"18.4","supervisor":"2026.12.0","homeassistant":"2026.12.1","docker":"29.1.2"}}'
        with tempfile.TemporaryDirectory() as work:
            observed = gate.wait_supervisor([
                sys.executable, "-u", "-c",
                "print('ha > ', end=''); assert input() == 'info --raw-json'; "
                "print('{\"result\":\"error\"}'); print('ha > ', end=''); "
                "assert input() == 'info --raw-json'; print(" + repr(message) + ")",
            ], Path(work), expected_haos="18.4", official_console=True, retry_seconds=.02, timeout=3)
            self.assertEqual(observed["hassos"], "18.4")

    def test_wrong_official_archive_never_enters_guest(self):
        with tempfile.TemporaryDirectory() as work:
            archive = Path(work) / "not-official.xz"
            archive.write_bytes(b"not official")
            with patch.object(gate, "capabilities", return_value={"qemu": {name: name for name in gate.NAMES}}), \
                    patch.object(gate, "boot") as boot:
                with self.assertRaisesRegex(ValueError, "Wrong pinned input digest"):
                    gate.boot_official_full(archive, archive, "0"*64, archive, "0"*64)
                boot.assert_not_called()

    def test_fragmented_ansi_crlf_and_multiline_info_are_handled(self):
        import json
        from contextlib import redirect_stdout
        import io
        out = io.StringIO()
        body = json.dumps({"result": "ok", "data": {"hassos": "18.4", "supervisor": "2026.12.0",
                         "homeassistant": "2026.12.1", "docker": "29.0.0",
                         "never_print": "test-private-marker"}}, indent=2)
        with tempfile.TemporaryDirectory() as work, redirect_stdout(out):
            result = gate.wait_supervisor([
                sys.executable, "-u", "-c",
                "import os,time; w=lambda b: os.write(1,b); "
                "w(b'Linux version 6.18-haos (builder)\\r\\nRun /sbin/init as init process\\r\\n'); "
                "w(b'\\x1b['); time.sleep(.02); w(b'32mhomeassistant lo'); "
                "time.sleep(.02); w(b'gin: \\x1b[0m'); assert input() == 'root'; "
                "w(b'\\r\\n~ # '); assert input() == 'ha info --raw-json'; "
                "print(" + repr(body) + ")",
            ], Path(work), expected_haos="18.4", official_console=True, timeout=3)
        self.assertEqual(result["hassos"], "18.4")
        aggregate = json.loads(out.getvalue())["offline_guest_diagnostics"]
        for field in ("kernel_seen", "init_seen", "login_prompt_seen", "shell_prompt_seen",
                      "expected_haos_seen", "expected_official_core_seen"):
            self.assertTrue(aggregate[field], field)
        self.assertEqual(aggregate["terminal"], "matching_supervisor_info")
        self.assertNotIn("test-private-marker", out.getvalue())

    def test_incomplete_info_prints_presence_and_no_raw_output(self):
        import json
        from contextlib import redirect_stdout
        import io
        out = io.StringIO()
        body = json.dumps({"result": "ok", "data": {"hassos": "18.4", "supervisor": "2026.12.0",
                         "homeassistant": "2026.12.1", "secret": "test-private-marker"}}, indent=2)
        with tempfile.TemporaryDirectory() as work, redirect_stdout(out), self.assertRaises(RuntimeError):
            gate.wait_supervisor([
                sys.executable, "-u", "-c", "print('ha > ', end=''); "
                "assert input() == 'info --raw-json'; print(" + repr(body) + ")",
            ], Path(work), expected_haos="18.4", official_console=True, timeout=3)
        aggregate = json.loads(out.getvalue())["offline_guest_diagnostics"]
        self.assertTrue(aggregate["cli_prompt_seen"])
        self.assertEqual(aggregate["ok_replies"], 1)
        self.assertFalse(aggregate["info_fields_seen"]["docker"])
        self.assertEqual(aggregate["terminal"], "serial_eof")
        self.assertNotIn("test-private-marker", out.getvalue())
