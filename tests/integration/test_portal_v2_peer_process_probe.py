"""D19/V2 hello uses a separate peer process and never applies domain state."""
import subprocess
import sys
import unittest

from scripts import ltm2_v2_peer_process_probe


class ProcessSeparatedD19Probe(unittest.TestCase):
    def test_exact_v2_hello_is_quarantined_between_separate_processes(self):
        self.assertEqual(ltm2_v2_peer_process_probe.run(), {
            "committed_local_events": 3, "portal_pin_checked": True,
            "portal_client_pin_checked": True, "portal_required_client_certificate": True,
            "paired_hello_received": True,
            "sync_authorized": False, "result": "QUARANTINED", "separate_process": True,
            "portal_domain_writes": False,
        })

    def test_process_probe_requires_explicit_fictional_opt_in(self):
        result = subprocess.run([sys.executable, "-m", "scripts.ltm2_v2_peer_process_probe"],
                                capture_output=True, timeout=10)
        self.assertEqual(result.returncode, 2)
        self.assertIn(b"--private-fictional", result.stderr)
