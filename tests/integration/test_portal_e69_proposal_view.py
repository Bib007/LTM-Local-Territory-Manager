"""Run the synthetic proposal UI contract in the Portal CI matrix."""
from pathlib import Path
import shutil
import subprocess
import unittest


@unittest.skipUnless(shutil.which("node"), "Node required for the Portal view module")
class PublisherProposalView(unittest.TestCase):
    def test_ui_proposal_contract(self):
        root = Path(__file__).resolve().parents[2]
        subprocess.run(["node", "--test", "tests/integration/portal-group-publisher-proposal.test.mjs"],
                       cwd=root, check=True, capture_output=True, text=True)
