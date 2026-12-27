"""Generate a private, disposable H44 local-app folder from the checked-out Git commit."""
import argparse
import json
from pathlib import Path, PurePosixPath
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[1]
CONTAINER = "portal/container/"
MANIFEST = CONTAINER + "haos-smoke.manifest.json.in"
DOCKERFILE = CONTAINER + "Dockerfile.haos-smoke"
RUNTIME = (
    "portal/__init__.py", "portal/config.py", "portal/contract_version.py",
    "portal/fixtures.py", "portal/storage.py", "portal/requirements.txt",
    "portal/access_policy.py", "portal/congregation_stats_contract.py", "portal/domain_guard.py", "portal/sync_identity.py",
    CONTAINER + "haos_smoke.py", CONTAINER + "backup_probe.py",
)
MIGRATIONS = "portal/migrations/"


def git(*args):
    return subprocess.check_output(["git", *args], cwd=ROOT, timeout=15)


def stage():
    revision = git("rev-parse", "HEAD").decode("ascii").strip()
    migrations = git("ls-tree", "-r", "--name-only", "-z", revision, "--", MIGRATIONS)
    paths = [*RUNTIME, *(p.decode("utf-8") for p in migrations.split(b"\0")
                         if p and p.endswith(b".sql"))]
    manifest = json.loads(git("show", f"{revision}:{MANIFEST}"))
    dockerfile = git("show", f"{revision}:{DOCKERFILE}").decode("utf-8")
    files = {path: git("show", f"{revision}:{path}") for path in paths}
    output = Path(tempfile.mkdtemp(prefix="ltm-haos-smoke-"))
    for name, contents in files.items():
        relative = PurePosixPath(name)
        if relative.is_absolute() or ".." in relative.parts:
            raise ValueError("Unexpected path in fixture archive")
        target = output.joinpath(*relative.parts)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(contents)
    (output / "config.json").write_text(json.dumps(manifest, indent=2, ensure_ascii=False) + "\n",
                                       encoding="utf-8")
    # Git supplies the revision; never accept arbitrary label content as input.
    dockerfile = dockerfile.rstrip() + f'\nLABEL org.opencontainers.image.revision="{revision}"\n'
    (output / "Dockerfile").write_text(dockerfile, encoding="utf-8")
    return output


if __name__ == "__main__":
    argparse.ArgumentParser(description=__doc__, allow_abbrev=False).parse_args()
    print(stage())
