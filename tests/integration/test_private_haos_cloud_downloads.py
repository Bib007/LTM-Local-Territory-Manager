import sys
import tempfile
import unittest
from pathlib import Path

from scripts import private_haos_vm_boot_gate as gate


class CloudDownloadsTests(unittest.TestCase):
    def test_explicit_slirp_no_forward_and_offline_default(self):
        values = ("/usr/bin/qemu", Path("/tmp/image"), Path("/tmp/rom"), Path("/tmp/nvram"))
        self.assertIn("none", gate.argv(*values))
        self.assertNotIn("-netdev", gate.argv(*values))
        net = gate.argv(*values, cloud_downloads=True)
        self.assertIn("user,id=public_downloads,ipv6=off", net)
        self.assertNotIn("-net", net)
        self.assertNotIn("hostfwd", " ".join(net))
        self.assertNotIn("guestfwd", " ".join(net))
        self.assertNotIn("-enable-kvm", net)

    def test_arbitrary_disk_cannot_enable_cloud_mode(self):
        with self.assertRaisesRegex(ValueError, "pinned official"):
            gate.boot(None, "", None, "", None, "", cloud_downloads=True)

    def test_real_transport_shape_over_fake_console(self):
        guest = """
import os
read = lambda: bytes(iter(lambda: os.read(0, 1)[0], 13))
print('homeassistant login: ', end='')
assert read() == b'root'
print('~ # ', end='')
assert read() == b'timeout 15 docker exec hassio_cli ha info --no-progress --raw-json'
print('{"result":"ok","data":{"hassos":"18.4","supervisor":"2026.12.0","homeassistant":"2026.12.1","docker":"29.0.0"}}')
"""
        with tempfile.TemporaryDirectory() as work:
            result = gate.wait_supervisor([sys.executable, "-u", "-c", guest], Path(work),
                                          expected_haos="18.4", official_console=True,
                                          timeout=3, cloud_downloads=True)
        self.assertEqual(result["supervisor"], "2026.12.0")
