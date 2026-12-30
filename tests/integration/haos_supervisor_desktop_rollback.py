"""Read and restore a cold, fictional Supervisor profile with the old app code."""

from contextlib import closing
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import shutil
import stat
import sys

LEGACY = "188bc0d6fe06d0f57c3c76773da1f2433ae828c5"
SERVICE_UID = 10002


def inventory(path: Path) -> dict[str, str]:
    if not stat.S_ISDIR(path.lstat().st_mode):
        raise ValueError("Expected a real profile directory.")
    files = {}
    for entry in path.iterdir():
        info = entry.lstat()
        if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
            raise ValueError("Expected a flat copy containing only ordinary files.")
        files[entry.name] = sha256(entry.read_bytes()).hexdigest()
    if "access.json" not in files or not any(name.endswith(".sqlite3") for name in files):
        raise ValueError("Expected a historical Desktop profile with its existing login file.")
    return files


def rehearse(work: Path) -> None:
    import server
    from portable import Restores, digest, snapshot
    from store import Store

    if server.VERSION != "1.16.0-beta.10" or not __debug__:
        raise RuntimeError("The exact historical Desktop and enabled assertions are required.")
    with closing(Store(work / "working")) as source:
        expected = digest(source)
        payload = snapshot(source, server.VERSION)
    backup = work / "app-backup.zip"
    with backup.open("xb") as file:
        file.write(payload)
    with closing(Store(work / "restored")) as target:
        restorer = Restores(target, server.VERSION)
        reviewed = restorer.preview(backup.read_bytes())
        restorer.apply(reviewed["token"])
        if digest(target) != expected:
            raise RuntimeError("The portable backup did not restore the historical records.")
    with closing(Store(work / "reopened")) as cold_copy:
        if digest(cold_copy) != expected:
            raise RuntimeError("The second cold copy did not reopen with the same records.")
    result = {
        "source": LEGACY, "profile": inventory(work / "cold"),
        "backup_sha256": sha256(backup.read_bytes()).hexdigest(),
    }
    with (work / "verified-rollback.json").open("x") as file:
        json.dump(result, file)
    print("Historical Desktop verified both the cold copy and portable ZIP restore.")


def prepare(work: Path, volume: Path, candidate: str, *, keep_profile=False) -> None:
    if work != Path("/rehearsal") or volume != Path("/fixture-data") or not re.fullmatch(r"[a-f0-9]{40}", candidate):
        raise ValueError("Run only against the two fixed disposable CI mounts.")
    original = volume / "distrikt-beta"
    shadow = volume / ".ci-verified-profile"
    retired = volume / ".ci-before-positive-start"
    backup = volume / "fictional-beta10-backup.zip"
    receipt = volume / "fictional-beta10-proof.json"
    if any(os.path.lexists(path) for path in (shadow, retired, backup, receipt)):
        raise ValueError("Refusing to overwrite an existing test copy or receipt.")
    verified = json.loads((work / "verified-rollback.json").read_text())
    cold = work / "cold"
    archive = (work / "app-backup.zip").read_bytes()
    if verified != {"source": LEGACY, "profile": inventory(cold),
                    "backup_sha256": sha256(archive).hexdigest()} or inventory(original) != verified["profile"]:
        raise ValueError("The exact backed-up profile or verified ZIP changed.")

    # For normal same-app upgrade, retain the original directory and files.
    # This ownership change is restricted to the verified fictional CI mount.
    os.umask(0o077)
    if keep_profile:
        for name in verified["profile"]:
            dest = original / name
            os.chmod(dest, 0o600)
            os.chown(dest, SERVICE_UID, SERVICE_UID, follow_symlinks=False)
        os.chmod(original, 0o700)
        os.chown(original, SERVICE_UID, SERVICE_UID, follow_symlinks=False)
        if inventory(original) != verified["profile"]:
            raise ValueError("The prior profile differs from its verified cold copy.")
    else:
        # Only the verified copy is repointed to the service UID. Save the original
        # bytes and ownership separately; the isolated app mount itself must be
        # writable to its service UID so it can consume the one-shot receipt.
        shadow.mkdir(mode=0o700)
        for name in verified["profile"]:
            dest = shadow / name
            shutil.copyfile(cold / name, dest)
            os.chown(dest, SERVICE_UID, SERVICE_UID)
        if inventory(shadow) != verified["profile"]:
            raise ValueError("The private copy does not match the rollback evidence.")
        os.chown(shadow, SERVICE_UID, SERVICE_UID)
        original.rename(retired)
        shadow.rename(original)
    os.chmod(volume, 0o700)
    os.chown(volume, SERVICE_UID, SERVICE_UID)
    with backup.open("xb") as file:
        file.write(archive)
    os.chown(backup, SERVICE_UID, SERVICE_UID)
    with receipt.open("x") as file:
        json.dump({"private_fictional": True, **verified, "candidate": candidate,
                   "rollback": "beta10-identical-record-digest"}, file)
    os.chown(receipt, SERVICE_UID, SERVICE_UID)


if __name__ == "__main__":
    if len(sys.argv) == 2:
        rehearse(Path(sys.argv[1]))
    elif len(sys.argv) == 5 and sys.argv[1] in ("--prepare", "--prepare-existing"):
        prepare(Path(sys.argv[2]), Path(sys.argv[3]), sys.argv[4],
                keep_profile=sys.argv[1] == "--prepare-existing")
    else:
        raise SystemExit(64)
