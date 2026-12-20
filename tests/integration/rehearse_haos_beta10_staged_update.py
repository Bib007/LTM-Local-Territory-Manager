"""Private same-track Beta stage: run exact staged HTTP over fictional Beta10 files."""
import argparse
from contextlib import closing
from hashlib import sha256
from http.client import HTTPConnection
from importlib.util import module_from_spec, spec_from_file_location
import json
from pathlib import Path
import re
import select
import shutil
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from scripts.rehearse_haos_beta10_upgrade import BETA10, ROLLBACK, SEED, historical_code, inventory
from scripts.stage_private_haos_beta10_upgrade import stage

PASSWORD = "Fictional Beta 10 login only!"
APPLICATION_ACCOUNT = {"name": "Fiktiv administrator", "password": PASSWORD,
                       "confirmation": "AKTIVÉR PROFILER"}
SETUP = """
from access import Access
from pathlib import Path
import os, sys
root = Path(sys.argv[1]) / "distrikt-beta"
(root / "access.json").unlink()
os.environ["LTM_CHANNEL"] = "beta"
Access(root, sys.argv[2])
"""
LAUNCH = """
import importlib.util
from pathlib import Path
import sys
spec = importlib.util.spec_from_file_location("staged", sys.argv[1])
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)
module.launch(Path(sys.argv[2]), port=0)
"""


def request(port, path, *, status=200, data=None, cookie="", token="", decode=True):
    headers = {"Cookie": cookie} if cookie else {}
    if token:
        headers["X-Distrikt-Token"] = token
    if data is not None:
        headers.update({"Content-Type": "application/json", "Origin": f"http://127.0.0.1:{port}"})
    with closing(HTTPConnection("127.0.0.1", port, timeout=6)) as connection:
        connection.request("POST" if data is not None else "GET", path,
                           None if data is None else json.dumps(data), headers)
        response = connection.getresponse()
        payload = response.read()
        assert response.status == status, (path, response.status, payload[:200])
        return (json.loads(payload) if decode else payload.decode(), response.getheader("Set-Cookie", ""))


def cookie(header, name):
    assert header.startswith(f"{name}=") and "HttpOnly" in header and "SameSite=Strict" in header
    return header.split(";", 1)[0]


def rehearse(commit):
    if not __debug__:
        raise RuntimeError("Run the rehearsal with checks enabled")
    with tempfile.TemporaryDirectory(prefix="ltm-distrikt-beta-staged-") as work:
        root = Path(work)
        build = stage(commit, root / "staged")
        config = (build / "distrikt/config.yaml").read_text()
        assert all(term in config for term in ('slug: distrikt_beta\n', 'boot: manual\n',
                                               'version: "2.0.0-beta.1"\n', '8788/tcp: null',
                                               'backup_exclude:\n  - "*"\n'))
        assert (build / "repository.yaml").read_bytes() == subprocess.check_output(
            ("git", "show", BETA10 + ":repository.yaml"), cwd=ROOT, timeout=10)
        historic = historical_code(root / "exact-beta10")
        old = json.loads(subprocess.check_output(
            (sys.executable, "-B", "-c", SEED, str(root)), cwd=historic, text=True, timeout=15))
        subprocess.run((sys.executable, "-B", "-c", SETUP, str(root), PASSWORD),
                       cwd=historic, check=True, timeout=15)
        assert subprocess.check_output(
            (sys.executable, "-B", "-c", ROLLBACK, str(root)), cwd=historic, text=True, timeout=15
        ).strip() == old["digest"]
        original = root / "distrikt-beta"
        original_files = inventory(original)
        (root / "stable-volume").mkdir()
        canary = root / "stable-volume" / "canary"
        canary.write_text("unchanged stable")
        volume = root / "private-app-volume"
        volume.mkdir(mode=0o700)
        profile = volume / "distrikt-beta"
        shutil.copytree(original, profile)
        launcher = build / "distrikt/upgrade_entry.py"
        spec = spec_from_file_location("receipt_helper", launcher)
        staged = module_from_spec(spec)
        spec.loader.exec_module(staged)
        command = (sys.executable, "-IB", "-c", LAUNCH, str(launcher), str(volume))

        def refuses():
            inspection = inventory(profile)
            fail = subprocess.run(command, capture_output=True, timeout=8)
            assert fail.returncode != 0 and not fail.stdout
            assert inventory(profile) == inspection

        refuses()  # No approval or backup means no open/write.
        backup = volume / "fictional-beta10-backup.zip"
        shutil.copyfile(root / "app-backup.zip", backup)
        backup.chmod(0o600)
        receipt_path = volume / staged.RECEIPT
        receipt_path.touch(mode=0o600)
        receipt = {"private_fictional": True, "source": BETA10, "candidate": commit,
                   "profile": staged.inventory(profile), "backup_sha256": sha256(backup.read_bytes()).hexdigest(),
                   "rollback": "beta10-identical-record-digest"}
        receipt_path.write_text(json.dumps({**receipt, "candidate": "0"*40}))
        refuses()
        receipt_path.write_text(json.dumps(receipt))
        original_backup = backup.read_bytes()
        backup.write_bytes(b"not the verified backup")
        refuses()
        backup.write_bytes(original_backup)
        with subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True) as server:
            try:
                assert select.select([server.stdout], [], [], 8)[0], "Staged HTTP app not ready"
                greeting = server.stdout.readline()
                assert greeting.startswith("fictional_beta10_upgrade_listening "), server.communicate(timeout=8)
                port = int(greeting.split()[-1])
                assert request(port, "/api/ping")[0]["version"] == "2.0.0-beta.1"
                request(port, "/api/state", status=401)
                _, login = request(port, "/api/login", data={"password": PASSWORD})
                legacy = cookie(login, "distrikt_beta_session")
                page, _ = request(port, "/", cookie=legacy, decode=False)
                assert "LTM Beta" in page
                token = re.search(r'name="app-token" content="([A-Za-z0-9_-]+)"', page)[1]
                state = request(port, "/api/state", cookie=legacy, token=token)[0]
                assert state["cards"][0]["id"] == old["refs"]["cards"]
                assert state["loans"][0]["id"] == old["refs"]["loans"]
                assert state["ib"][0]["id"] == old["refs"]["ib"]
                request(port, "/api/profiles/activate", data=APPLICATION_ACCOUNT, token=token, cookie=legacy)
                _, account = request(port, "/api/login", data=APPLICATION_ACCOUNT, cookie=legacy)
                session = account.split(";", 1)[0]
                page, _ = request(port, "/", cookie=session, decode=False)
                current = re.search(r'name="app-token" content="([A-Za-z0-9_-]+)"', page)[1]
                state = request(port, "/api/state", cookie=session, token=current)[0]
                request(port, "/api/mutate", cookie=session, token=current,
                        data={"action": "portal.setup.enable", "data": {},
                              "profile_snapshot": state["profile"]["snapshot"]})
                state = request(port, "/api/state", cookie=session, token=current)[0]
                assert state["settings"]["portal_setup"]["state"] == "setup"
                path = "/api/portal/connection-test"
                assert request(port, path, token=current, cookie=session, data={})[0] == {
                    "ok": True, "result": {"transport": "unavailable"}}
            finally:
                server.terminate()
                server.wait(timeout=8)
        assert not receipt_path.exists()
        refuses()  # This is intentionally a one-shot proof, not install support.
        assert inventory(original) == original_files
        assert canary.read_text() == "unchanged stable"
    print(f"{commit} staged: previous Beta login, loan/IB, private F31 unavailable and cold rollback verified")


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    cli.add_argument("--private-fictional", action="store_true", required=True)
    cli.add_argument("--commit", required=True)
    rehearse(cli.parse_args().commit)
