"""Stage the private fictional HAOS preview from tracked bytes of the current commit."""
import argparse
import json
from pathlib import Path, PurePosixPath
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[1]
CONTAINER = "portal/container/"
FILES = (
    "portal/__init__.py", "portal/config.py", "portal/contract_version.py",
    "portal/fixtures.py", "portal/storage.py", "portal/requirements.txt",
    "portal/access_policy.py", "portal/congregation_stats_contract.py", "portal/domain_guard.py", "portal/sync_identity.py",
    "portal/frontend/index.html", "portal/frontend/portal.css", "portal/frontend/portal.js",
    CONTAINER + "haos_preview.py",
)


def git(*args):
    return subprocess.check_output(["git", *args], cwd=ROOT, timeout=15)


def stage(*, output_parent=None, v2_storage_rehearsal=False):
    rev = git("rev-parse", "HEAD").decode("ascii").strip()
    migrations = git("ls-tree", "-r", "--name-only", "-z", rev, "--", "portal/migrations/")
    paths = [*FILES, *(x.decode() for x in migrations.split(b"\0") if x.endswith(b".sql"))]
    if not v2_storage_rehearsal:
        paths.append("portal/frontend/haos-preview-cards.mjs")
    manifest = json.loads(git("show", f"{rev}:{CONTAINER}haos-preview.manifest.json.in"))
    dockerfile = git("show", f"{rev}:{CONTAINER}Dockerfile.haos-preview").decode()
    if v2_storage_rehearsal:
        manifest.update(version="0.1.0", name="LTM Portal · privat fiktiv 2.0-lagerprøve",
                        description="Vedvarende fiktivt 2.0-lager, uden login eller parring",
                        slug="ltm_portal_fixture_v2_storage")
        dockerfile = git("show", f"{rev}:{CONTAINER}Dockerfile.haos-v2-storage").decode()
    files = {path: git("show", f"{rev}:{path}") for path in paths}
    output = Path(tempfile.mkdtemp(prefix="ltm-haos-preview-", dir=output_parent))
    for name, content in files.items():
        relative = PurePosixPath(name)
        if relative.is_absolute() or ".." in relative.parts:
            raise ValueError("Unexpected HAOS preview path")
        target = output.joinpath(*relative.parts)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(content)
    (output / "config.json").write_text(json.dumps(manifest, indent=2, ensure_ascii=False) + "\n",
                                        encoding="utf-8")
    (output / "Dockerfile").write_text(dockerfile.rstrip() +
                                      f'\nLABEL org.opencontainers.image.revision="{rev}"\n', encoding="utf-8")
    return output


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--private-fictional", action="store_true", required=True,
                        help="Acknowledge this is a private synthetic preview, not a release")
    parser.add_argument("--v2-storage-rehearsal", action="store_true",
                        help="Stage the separate unpaired V2 storage package; never enables login")
    args = parser.parse_args()
    print(stage(v2_storage_rehearsal=args.v2_storage_rehearsal))
