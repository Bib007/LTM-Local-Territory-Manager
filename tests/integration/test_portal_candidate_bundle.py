"""Private source bundle: exact revision, safe entries, no native install."""
from contextlib import ExitStack
from hashlib import sha256
import json
from pathlib import Path
import selectors
import shutil
import signal
import subprocess
import sys
import tarfile
import tempfile
import unittest
from urllib.request import build_opener, ProxyHandler

from scripts import stage_ltm2_candidate as candidate


@unittest.skipUnless(sys.platform != "win32", "Local POSIX fixture startup")
class CandidateBundleTests(unittest.TestCase):
    def test_exact_source_archive_reproduces_and_starts_without_a_checkout(self):
        with ExitStack() as stack:
            outputs = [candidate.stage(), candidate.stage()]
            for output in outputs:
                stack.callback(shutil.rmtree, output)
            descriptors = [json.loads((root / "candidate.json").read_text()) for root in outputs]
            self.assertEqual(*descriptors)
            meta = descriptors[0]
            self.assertIs(meta["release"], False)
            self.assertIs(meta["synthetic_only"], True)
            self.assertEqual(meta["source_revision"], candidate.git("rev-parse", "HEAD").decode().strip())
            self.assertEqual(meta["source_tree"], candidate.git("rev-parse", "HEAD^{tree}").decode().strip())
            tar_path = outputs[0] / meta["archive"]
            self.assertEqual(sha256(tar_path.read_bytes()).hexdigest(), meta["sha256"])
            target = Path(stack.enter_context(tempfile.TemporaryDirectory()))
            with tarfile.open(tar_path) as bundle:
                names = bundle.getnames()
                self.assertNotIn(candidate.PREFIX + "repository.yaml", names)
                self.assertNotIn(candidate.PREFIX + "distrikt/config.yaml", names)
                self.assertNotIn(candidate.PREFIX + "ltm_portal/config.yaml", names)
                bundle.extractall(target, filter="data")
            root = target / candidate.PREFIX
            self.assertFalse((root / ".git").exists())
            p = subprocess.Popen([sys.executable, "-u", "scripts/start_ltm2_fixture.py", "--fixture", "small"],
                                 cwd=root, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
            try:
                with selectors.DefaultSelector() as selector:
                    selector.register(p.stdout, selectors.EVENT_READ)
                    self.assertTrue(selector.select(timeout=45), "staged fixture startup timed out")
                line = p.stdout.readline()
                self.assertTrue(line, "staged fixture did not start")
                ready = json.loads(line)
                self.assertIs(ready["synthetic_only"], True)
                self.assertIs(ready["sync"], False)
                for name in ("desktop", "portal"):
                    self.assertRegex(ready[name], r"^http://127\.0\.0\.1:[0-9]+$")
                self.assertEqual((ready["publishers"], ready["groups"], ready["cards"]), (6, 2, 8))
                opener = build_opener(ProxyHandler({}))
                with opener.open(ready["portal"] + "/health", timeout=5) as response:
                    self.assertEqual(json.load(response)["status"], "ok")
            finally:
                if p.poll() is None:
                    p.send_signal(signal.SIGINT)
                try:
                    p.communicate(timeout=15)
                except subprocess.TimeoutExpired:
                    p.kill()
                    p.communicate()
                    raise
            self.assertEqual(p.returncode, 0)
