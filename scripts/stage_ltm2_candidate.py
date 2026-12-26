"""Stage a private, source-only desktop/Portal test archive from exact Git HEAD."""
import argparse
from hashlib import sha256
import json
from pathlib import Path, PurePosixPath
import subprocess
import tarfile
import tempfile

ROOT = Path(__file__).resolve().parents[1]
PREFIX = "ltm2-fictional/"
TOP = ("LICENSE", "scripts/start_ltm2_fixture.py", "docs/ltm2/first-fixture.md",
       "docs/ltm2/E67-mobile-check.md", "docs/ltm2/E69-local-proposal.md",
       "docs/ltm2/E69-local-statistics.md", "docs/ltm2/publisher-local-candidate.md",
       "portal/requirements.txt", "portal/package.json")
CI_FIXTURE_FILES = ("haos_ci_fixture_service.py", "haos_pair_stdio.py", "haos_supervisor_first_offer.py")
V2_EXTRA = ("scripts/ltm2_fictional_desktop_store.py", "scripts/ltm2_fictional_sync_witness.py",
            "scripts/ltm2_fictional_desktop_receipt.py", "scripts/ltm2_haos_private_runtime_probe.py",
            "scripts/ltm2_haos_private_browser_login.py",
            "scripts/ltm2_haos_portal_app.py",
            "scripts/ltm2_v2_peer_process_probe.py",
            "scripts/ltm2_fictional_tls_exporter.py", "scripts/ltm2_fictional_exporter_hello.py",
            "scripts/ltm2_haos_peer_bridge.py",
            "scripts/ltm2_v2_fictional_pair.py", "scripts/ltm2_v2_fictional_run.py",
            "scripts/ltm2_v2_fictional_seed.py", "scripts/ltm2_v2_fictional_workspace.py",
            "scripts/ltm2_v2_loopback.py", "scripts/preflight_ltm2_private_https.py",
            "scripts/ltm2_v2_fictional_certificates.py", "scripts/ltm2_v2_fictional_chromium.py",
            "scripts/ltm2_fictional_pair_marker.py", "scripts/ltm2_fictional_a05_exchange.py",
            "scripts/g41-fictional-marker/fixture-bridge.mjs", "scripts/g41-fictional-marker/marker.mjs",
            "scripts/g41-fictional-marker/worker.mjs", "scripts/g41-fictional-marker/package.json",
            "scripts/g41-fictional-marker/package-lock.json",
            "docs/ltm2/private-v2-runner.md")
DIRECTORIES = ("distrikt/app", "distrikt/templates", "distrikt/translations",
               "portal/frontend", "portal/migrations", "shared/contracts")


def git(*args):
    return subprocess.check_output(["git", *args], cwd=ROOT, timeout=30)


def members(revision, *, top=TOP):
    listing = git("ls-tree", "-r", "-z", revision, "--", *top, *DIRECTORIES, "portal").split(b"\0")
    selected = set()
    for entry in filter(None, listing):
        meta, name = entry.decode("utf-8").split("\t", 1)
        path = PurePosixPath(name)
        allowed = (name in top or
                   name.startswith(tuple(f"{folder}/" for folder in DIRECTORIES)) or
                   (path.parent == PurePosixPath("portal") and path.suffix == ".py"))
        if not allowed:
            continue
        if (path.is_absolute() or any(part in (".", "..") for part in path.parts)
                or meta.split(" ")[:2] not in (["100644", "blob"], ["100755", "blob"])):
            raise ValueError("Unexpected candidate member")
        if path.suffix in (".sqlite", ".sqlite3", ".db", ".key", ".pem") or path.name.startswith(".env"):
            raise ValueError("No data files or credentials belong in the candidate")
        selected.add(name)
    if not set(top).issubset(selected):
        raise ValueError("Incomplete candidate inputs")
    return sorted(selected)


def stage(*, fictional_v2=False, output_parent=None):
    prefix = "ltm2-fictional-v2/" if fictional_v2 else PREFIX
    name = "ltm2-fictional-v2.tar" if fictional_v2 else "ltm2-fictional.tar"
    revision = git("rev-parse", "HEAD").decode("ascii").strip()
    tree = git("rev-parse", "HEAD^{tree}").decode("ascii").strip()
    files = members(revision, top=TOP + V2_EXTRA if fictional_v2 else TOP)
    with tempfile.TemporaryDirectory(prefix="ltm2-candidate-work-") as work:
        temporary = Path(work) / "candidate.tar"
        with temporary.open("wb") as target:
            subprocess.run(["git", "-c", "tar.umask=0022", "archive", "--format=tar",
                            "--prefix=" + prefix, revision, "--", *files],
                           cwd=ROOT, stdout=target, check=True, timeout=40)
        with tarfile.open(temporary) as archive:
            entries = archive.getmembers()
            actual = sorted(member.name.removeprefix(prefix) for member in entries if member.isfile())
            if actual != files or any(not (member.name.startswith(prefix) or
                                              (member.isdir() and member.name == prefix.rstrip("/")))
                                      or not (member.isfile() or member.isdir())
                                      for member in entries):
                raise ValueError("Unexpected staged archive contents")
        output = Path(tempfile.mkdtemp(prefix="ltm2-candidate-", dir=output_parent))
        tar_path = output / name
        contents = temporary.read_bytes()
        tar_path.write_bytes(contents)
        manifest = {"schema": 1, "synthetic_only": True, "release": False,
                    "source_revision": revision, "source_tree": tree, "archive": tar_path.name,
                    "files": len(files), "sha256": sha256(contents).hexdigest()}
        if fictional_v2:
            manifest["track"] = "private-fictional-v2"
        (output / "candidate.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    return output


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--private-fictional-v2", action="store_true")
    print(stage(fictional_v2=parser.parse_args().private_fictional_v2))
