"""Private hosted CI coordinator; the witness is never mounted into an app."""
from contextlib import contextmanager
import json
import os
from pathlib import Path
import re
from haos_cold_restart_proof import DOMAIN
import sys
import tempfile
from uuid import uuid4

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from haos_cold_restart_proof import BootChallenge, exercise_worker
from scripts.ltm2_fictional_pair_marker import open_pair_marker


def main():
    name, scratch, image, revision, run, inventory_file, prior_file, *native = sys.argv[1:]
    if (os.environ.get("GITHUB_ACTIONS"), os.environ.get("RUNNER_ENVIRONMENT"),
            os.environ.get("GITHUB_HEAD_REF")) != ("true", "github-hosted", "feature/ltm2-g41-fictional-pair-marker"):
        return 64
    if not (re.fullmatch(r"ltm-supervisor-[0-9]+-[0-9]+", name)
            and re.fullmatch(r"/mnt/supervisor/ltm-restart-ci[.][a-zA-Z0-9]{8}", scratch)
            and re.fullmatch(r"sha256:[a-f0-9]{64}", image)):
        return 64
    files = json.loads(Path(inventory_file).read_text())
    current = {"guard_revision": 2, "profile": "fictional-cold-restart", "files": files}
    prior = {**current, "guard_revision": 1, "files": json.loads(Path(prior_file).read_text())}
    if not native and prior["files"] == current["files"]:
        raise RuntimeError("The prior and current fictional snapshots must differ.")
    portal = {"state": {"revision": 1}, "profile": "fictional-cold-restart"}
    key = Ed25519PrivateKey.generate()
    with tempfile.TemporaryDirectory(prefix="ltm-ci-restart-witness-") as directory:
        @contextmanager
        def witness():
            # The witness directory only exists in the outer runner; no
            # Docker bind below points at it or the app's original volume.
            with open_pair_marker(Path(directory), independent_of=()) as marker:
                yield marker

        with witness() as marker:
            marker.provision(prior, portal)
            checkpoint = marker.participant("desktop")
            ticket = str(uuid4())
            checkpoint("prepare", ticket, prior)
            checkpoint("finish", ticket, current)

        if native:
            key_path, challenge = native
            boot = BootChallenge(revision, run, current)
            raw = bytes.fromhex(challenge)
            if not raw.startswith(DOMAIN):
                raise ValueError("Wrong restart request domain")
            boot.nonce = json.loads(raw[len(DOMAIN):])["nonce"]
            if boot.message() != raw:
                raise ValueError("The live challenge does not name the held stopped snapshot")
            with witness() as marker:
                marker.resume(current, portal)
                signing_key = Ed25519PrivateKey.from_private_bytes(Path(key_path).read_bytes())
                print(signing_key.sign(raw).hex(), flush=True)
            return 0

        for snapshot, available, expected in (("current", True, (0, "verified stopped fictional profile\n")),
                                              ("current", False, (2, "")),
                                              ("prior", True, (2, ""))):
            command = ["docker", "exec", "-i", name, "docker", "run", "--rm", "-i",
                       "--network", "none", "--read-only", "--cap-drop", "ALL", "--user", "10002:10002",
                       "--security-opt", "no-new-privileges",
                       "--mount", f"type=bind,src={scratch}/tools,dst=/fixture-tools,readonly",
                       "--mount", f"type=bind,src={scratch}/{snapshot},dst=/fixture-profile,readonly",
                       "--env", "PYTHONPATH=/opt/distrikt:/opt/distrikt/app:/fixture-tools",
                       "--entrypoint", "python3", image, "-P", "-B", "-m", "haos_cold_restart_proof",
                       "/fixture-profile", revision, run, key.public_key().public_bytes_raw().hex()]
            boot = BootChallenge(revision, run, current)
            result = exercise_worker(command, expected=boot, key=key, marker_open=witness,
                                     portal_state=portal, available=available)
            if result != expected:
                raise RuntimeError(f"Unexpected cold restart verdict: {snapshot}, witness={available}, status={result[0]}")
    print("The verified non-root Desktop image accepted only the current read-only copy with its independent witness.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
