"""Fake canonical console only: never opens a guest or installs an app."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from scripts import private_haos_beta10_discovery as probe
from scripts import private_haos_vm_boot_gate as gate

HOST = dict(result="ok", data=dict(hassos="18.4", supervisor="2026.12.0",
                                  homeassistant="2026.12.1", docker="29.1.2"))
APP = dict(result="ok", data=dict(repository="local", slug=probe.SLUG,
                                version=None, version_latest=probe.VERSION,
                                state="unknown", build=True, installed=False))
SHA = "a" * 64


class DiscoveryTests(unittest.TestCase):
    def test_commands_short_cr_fixed_no_install_and_echo_cannot_advance(self):
        for command, marker in probe.steps(SHA):
            self.assertLess(len(command), 240)
            self.assertTrue(command.endswith(b"\r"))
            self.assertNotRegex(command, rb"ha (?:apps|store) (?:install|update|start|build)\b")
            if marker:
                self.assertNotIn(marker, command)
            subprocess.run(["sh", "-n"], input=command[:-1], check=True, timeout=3)
        p = probe.Discovery(SHA)
        first = p.next_command()
        p.feed(first)
        self.assertIsNone(p.next_command())
        p.feed(b"LTM_STEP_RO")
        self.assertIn(b"mount -t ext2 -o ro,nodev,nosuid,noexec", p.next_command())
        with self.assertRaises(ValueError):
            probe.steps("x; unknown")

    def test_exact_ready_then_short_discovery_commands_only(self):
        # Simulate the documented local-root entry and CR inputs. The guest
        # deliberately never emits an installed app, nor any fake build logs.
        commands = []
        for command, marker in probe.steps(SHA):
            expected = repr(command[:-1])
            response = marker.decode() if marker else (
                json.dumps(APP) if b" apps info " in command else '{"result":"ok","data":{}}')
            commands.append("assert read() == " + expected + "; print(" + repr(response) + "); print('~ # ', end=''); ")
        head = ("import os; read=lambda: bytes(iter(lambda: os.read(0,1)[0],13)); "
                "print('homeassistant login: ', end=''); assert input() == 'root'; "
                "print('~ # ', end=''); assert read() == " + repr(gate.ROOT_INFO_COMMAND[:-1])
                + "; print(" + repr(json.dumps(HOST)) + "); print('~ # ', end=''); ")
        with tempfile.TemporaryDirectory() as work:
            result = gate.wait_supervisor([sys.executable, "-u", "-c", head + "".join(commands)],
                Path(work), expected_haos="18.4", official_console=True,
                discovery=probe.Discovery(SHA), timeout=4)
        self.assertEqual(result["source_commit"], probe.OLD)
        self.assertEqual(result["slug"], probe.SLUG)
        self.assertFalse(result["installed"])
        self.assertFalse(result["build_tested"])

    def test_incomplete_or_wrong_core_readiness_never_sends_discovery(self):
        for data in ({**HOST["data"], "docker": None}, {**HOST["data"], "homeassistant": "unexpected"},
                     {**HOST["data"], "supervisor": "unexpected"}):
            reply = json.dumps(dict(result="ok", data=data))
            p = probe.Discovery(SHA)
            with tempfile.TemporaryDirectory() as work, self.assertRaises(RuntimeError):
                gate.wait_supervisor([sys.executable, "-u", "-c",
                    "import os; print('ha > ', end=''); "
                    "assert bytes(iter(lambda: os.read(0,1)[0],13)) == b'info --raw-json'; "
                    "print(" + repr(reply) + ")"],
                    Path(work), expected_haos="18.4", official_console=True, discovery=p, timeout=2)
            self.assertFalse(p.awaiting)
            self.assertEqual(p.index, 0)

    def test_canonical_app_reply_must_not_be_installed(self):
        for field, value in (("installed", True), ("state", "stopped"), ("version", probe.VERSION),
                             ("version_latest", "2.0.0-beta.1"), ("repository", "github"), ("slug", "different")):
            p = probe.Discovery(SHA)
            for _, marker in p.steps[:-2]:
                p.next_command()
                p.feed(marker)
            p.next_command()
            p.feed(b'{"result":"ok","data":{}}')
            p.next_command()
            with self.subTest(field=field), self.assertRaises(RuntimeError):
                p.feed(json.dumps(dict(result="ok", data={**APP["data"], field: value})).encode())
