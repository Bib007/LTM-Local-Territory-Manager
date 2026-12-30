"""Prepare, but never activate, a separate Beta 10 Desktop upgrade workspace.

Normal boot can use this workspace only after explicit fictional operator
approval and data verification. No source path is opened by SQLite, and no
CI activation or rollback markers are created.
"""
from contextlib import closing
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import shutil
import stat
from tempfile import mkdtemp
import zipfile

SOURCE_VERSION = "1.16.0-beta.10"
MAX_BACKUP = 512 * 1024**2
MAX_COLD_BYTES = 2 * 1024**3
MAX_COLD_ENTRIES = 30_000


def verify_backup(path, expected):
    if not isinstance(expected, str) or not re.fullmatch(r"[a-f0-9]{64}", expected):
        raise ValueError("An exact operator-reviewed Beta 10 backup hash is required")
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW)
    with os.fdopen(fd, "rb") as stream:
        info = os.fstat(stream.fileno())
        if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or info.st_mode & 0o077:
            raise ValueError("The Beta backup must be a private regular file")
        data = stream.read(MAX_BACKUP + 1)
    if not 0 < len(data) <= MAX_BACKUP or sha256(data).hexdigest() != expected:
        raise ValueError("The Beta 10 backup is invalid or does not match the reviewed copy")
    from io import BytesIO
    with zipfile.ZipFile(BytesIO(data)) as archive:
        if sum(entry.filename == "manifest.json" for entry in archive.infolist()) != 1:
            raise ValueError("A single backup manifest is required")
        if archive.getinfo("manifest.json").file_size > 32768:
            raise ValueError("Invalid backup manifest")
        manifest = json.loads(archive.read("manifest.json"))
        if not isinstance(manifest, dict) or (
                manifest.get("format"), manifest.get("schema"), manifest.get("version")
        ) != ("distrikt-backup", 1, SOURCE_VERSION):
            raise ValueError("Expected the operator's portable Beta 10 backup")
    return data


def inventory(root):
    if not stat.S_ISDIR(root.lstat().st_mode):
        raise ValueError("Expected the existing private Beta data directory")
    entries, total = {}, 0
    for folder, dirs, files in os.walk(root, followlinks=False):
        for name in sorted(dirs + files):
            path = Path(folder) / name
            info = path.lstat()
            directory = stat.S_ISDIR(info.st_mode)
            if not directory and (not stat.S_ISREG(info.st_mode) or info.st_nlink != 1):
                raise ValueError("Linked or special entries are not supported in a private Beta profile")
            total += info.st_size
            entries[path.relative_to(root)] = (directory, info.st_size if not directory else 0,
                                               info.st_mtime_ns, info.st_dev, info.st_ino)
            if len(entries) > MAX_COLD_ENTRIES or total > MAX_COLD_BYTES:
                raise ValueError("The Beta 10 profile exceeds the safe preparation limit")
    return entries


def copy_profile(source, shadow, entries):
    shadow.mkdir(mode=0o700)
    for rel, (directory, size, modified, device, inode) in entries.items():
        dest = shadow / rel
        if directory:
            dest.mkdir(mode=0o700, parents=True, exist_ok=True)
        elif rel.name != "app.lock" and not rel.name.endswith(".sqlite3-shm"):
            dest.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
            fd = os.open(source / rel, os.O_RDONLY | os.O_NOFOLLOW)
            with os.fdopen(fd, "rb") as src:
                actual = os.fstat(src.fileno())
                if (actual.st_size, actual.st_mtime_ns, actual.st_dev, actual.st_ino) != (size, modified, device, inode):
                    raise ValueError("Beta 10 profile changed while it was being copied")
                with dest.open("xb") as target:
                    shutil.copyfileobj(src, target, 1024 * 1024)
            dest.chmod(0o600)
    if inventory(source) != entries:
        raise ValueError("Beta 10 profile changed during preparation")


def check_shadow_databases(shadow):
    import sqlite3
    if not (shadow / "indstillinger.sqlite3").is_file() or not (shadow / "access.json").is_file():
        raise ValueError("Expected an existing Beta 10 database and its same-app access state")
    for path in sorted(shadow.glob("*.sqlite3")):
        with closing(sqlite3.connect(path, timeout=10)) as db:
            if db.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchone()[0] != 0:
                raise ValueError("The copied database's write-ahead log could not be recovered")
            if db.execute("PRAGMA quick_check").fetchall() != [("ok",)]:
                raise ValueError("A copied Beta 10 database failed its integrity check")


def prepare_copy(beta_volume, portable_backup, expected, *, version):
    """Make a local private test workspace with independently verified records.

    The caller must have locked the stopped Beta app before calling. The archive
    and original directory are only read. The candidate is never promoted here.
    """
    from portable import Restores, digest
    from store import Store

    volume = Path(beta_volume)
    if not stat.S_ISDIR(volume.lstat().st_mode) or not version.startswith("2.0.0-beta."):
        raise ValueError("Expected the private 2.0 Beta app volume and version")
    source = volume / "distrikt-beta"
    payload = verify_backup(Path(portable_backup), expected)
    entries = inventory(source)
    rehearsal = Path(mkdtemp(prefix=".operator-beta10-check-", dir=volume))
    try:
        shadow = rehearsal / "workspace"
        copy_profile(source, shadow, entries)
        check_shadow_databases(shadow)
        with closing(Store(shadow)) as copied:
            observed = digest(copied)
        with closing(Store(rehearsal / "restore-check")) as restored:
            restorer = Restores(restored, version)
            restorer.apply(restorer.preview(payload)["token"])
            if digest(restored) != observed:
                raise ValueError("The portable backup did not reproduce the original Beta 10 records")
        with closing(Store(shadow)) as reopened:
            if digest(reopened) != observed:
                raise ValueError("The prepared workspace did not reopen with the same records")
        if inventory(source) != entries:
            raise ValueError("The Beta 10 source changed; the prepared copy was discarded")
        shutil.rmtree(rehearsal / "restore-check")
        return shadow
    except BaseException:
        shutil.rmtree(rehearsal)
        raise

OPERATOR_ROOT = "ltm-operator-beta10"
OPERATOR_ARCHIVE = "operator-beta10-records.zip"
OPERATOR_PROOF = "operator-import.json"


def _matches_operator_proof(stored, record):
    if stored == record:
        return True
    # Keep exact published import proofs intact for supported upgrades and rollback.
    prior = {
        "2.0.0-beta.2":"a2d13c65480c42ecc220d3c914b15f08165ea8ed",
        "2.0.0-beta.3":"d6232e852ae3013f15bac11c6255edbbc6dc981d",
        "2.0.0-beta.4":"5c3568664b0e42702cfe2740499088c17b1b95d7",
        "2.0.0-beta.5":"a5aba16d37ea62826fc4d3763dfa392656b62687",
        "2.0.0-beta.6":"b3c84a4d32e2294b10648fa71e585746e9751f37",
        "2.0.0-beta.7":"7af8bbb97cfdb04e583a39edd520785b0ad17f68",
        "2.0.0-beta.8":"538154fd778a921a4e055ec5594acd15f9c36fdc",
        "2.0.0-beta.9":"6919bd29ecbdcbabd8202c6767f8cbcb842cbe19",
        "2.0.0-beta.10":"f8ab8a3c1d494e59c39a22d3139ea7f8d4857369",
        "2.0.0-beta.11":"d8c3e4aff440d90cf6919e0042d466d03ab51185",
        "2.0.0-beta.12":"8fe2157002799452d608603c3bc0ea5ce72d30cb",
        "2.0.0-beta.13":"cca068092e423dfb159569427cb2dff742f860e1",
        "2.0.0-beta.14":"00ed12ad0ca11febaa4dbb14a013695bbf4ad6d7",
    }
    allowed = {
        "2.0.0-beta.3":("2.0.0-beta.2",),
        "2.0.0-beta.4":("2.0.0-beta.2","2.0.0-beta.3"),
        "2.0.0-beta.5":("2.0.0-beta.4",),
        # Earlier releases preserve the original receipt rather than rewriting it.
        "2.0.0-beta.6":("2.0.0-beta.2","2.0.0-beta.3","2.0.0-beta.4","2.0.0-beta.5"),
        "2.0.0-beta.7":("2.0.0-beta.2","2.0.0-beta.3","2.0.0-beta.4","2.0.0-beta.5","2.0.0-beta.6"),
        "2.0.0-beta.8":("2.0.0-beta.2","2.0.0-beta.3","2.0.0-beta.4","2.0.0-beta.5","2.0.0-beta.6","2.0.0-beta.7"),
        "2.0.0-beta.9":("2.0.0-beta.2","2.0.0-beta.3","2.0.0-beta.4","2.0.0-beta.5","2.0.0-beta.6","2.0.0-beta.7","2.0.0-beta.8"),
        "2.0.0-beta.10":tuple(v for v in prior if v not in ("2.0.0-beta.10","2.0.0-beta.11")),
        "2.0.0-beta.11":tuple(v for v in prior if v != "2.0.0-beta.11"),
        "2.0.0-beta.12":tuple(v for v in prior if v != "2.0.0-beta.12"),
        "2.0.0-beta.13":tuple(v for v in prior if v != "2.0.0-beta.13"),
        "2.0.0-beta.14":tuple(v for v in prior if v != "2.0.0-beta.14"),
        "2.0.0-beta.15":tuple(prior),
        "2.0.0-beta.16":(*prior,"2.0.0-beta.15"),
        "2.0.0-beta.17":(*prior,"2.0.0-beta.15","2.0.0-beta.16"),
        "2.0.0-beta.18":(*prior,"2.0.0-beta.15","2.0.0-beta.16","2.0.0-beta.17"),
    }.get(record["target"], ())
    if record["target"] in ("2.0.0-beta.16","2.0.0-beta.17","2.0.0-beta.18"):
        prior = dict(prior, **{"2.0.0-beta.15":"7ec35ce9450ed748133bffc5da91b3bd2e16deef"})
    if record["target"] in ("2.0.0-beta.17","2.0.0-beta.18"):
        prior["2.0.0-beta.16"] = "d4d3a69403ce9dbc2ee34abc04da40d912875138"
    if record["target"] == "2.0.0-beta.18":
        prior["2.0.0-beta.17"]="dc2deb9d3da946d10e88af59593330013a187063"
    return any(stored == dict(record,target=target,revision=prior[target]) for target in allowed)


def operator_workspace(volume, expected, *, revision, version, uid):
    """Admit only a separately prepared workspace from an explicit operator import.

    Access metadata stays in the same private add-on. The original profile is
    never used by the new runtime and remains available to the old application.
    """
    import fcntl

    volume = Path(volume)
    if os.geteuid() != 0 or not re.fullmatch(r"[a-f0-9]{40}", revision):
        raise ValueError("This preparation requires the owned HAOS volume and the exact installed candidate")
    if type(expected) is not str or not re.fullmatch(r"[a-f0-9]{64}", expected):
        raise ValueError("Set the reviewed Beta 10 record backup checksum in the Beta app options")
    installed = volume / OPERATOR_ROOT
    record = {"format": "ltm-operator-beta10-import-v1", "source": SOURCE_VERSION,
              "revision": revision, "target": version, "portable_sha256": expected}

    def existing():
        base = installed.lstat()
        if not stat.S_ISDIR(base.st_mode) or base.st_uid != 0 or stat.S_IMODE(base.st_mode) != 0o711:
            raise ValueError("Operator workspace root is not protected")
        fd = os.open(installed / OPERATOR_PROOF, os.O_RDONLY | os.O_NOFOLLOW)
        with os.fdopen(fd, "rb") as source:
            info = os.fstat(source.fileno())
            if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or info.st_uid != 0 or info.st_mode & 0o077:
                raise ValueError("Operator workspace proof is not protected")
            raw = source.read(2049)
        if len(raw) > 2048:
            raise ValueError("Oversized operator workspace proof")
        if not _matches_operator_proof(json.loads(raw), record):
            raise ValueError("Existing operator workspace belongs to a different candidate or backup")
        workspace = installed / "workspace"
        state = workspace.lstat()
        if not stat.S_ISDIR(state.st_mode) or state.st_uid != uid or stat.S_IMODE(state.st_mode) != 0o700:
            raise ValueError("The prepared workspace is not an owned Beta directory")
        return workspace

    # Serializes concurrent preparations independently of the original profile.
    fd = os.open(volume / ".ltm-operator-import.lock",
                 os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, "r+b") as lock:
        info = os.fstat(lock.fileno())
        if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or info.st_uid != 0 or info.st_mode & 0o077:
            raise ValueError("Invalid operator import lock")
        fcntl.flock(lock.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        if os.path.lexists(installed):
            return existing()
        legacy = volume / "distrikt-beta"
        if not stat.S_ISDIR(legacy.lstat().st_mode):
            raise ValueError("Expected the existing Beta 10 profile")
        # Advisory locking the old application's own lock does not write or
        # create any file in the existing profile.
        fd = os.open(legacy / "app.lock", os.O_RDONLY | os.O_NOFOLLOW)
        with os.fdopen(fd, "rb") as legacy_lock:
            info = os.fstat(legacy_lock.fileno())
            if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
                raise ValueError("Invalid Beta 10 runtime lock")
            fcntl.flock(legacy_lock.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
            workspace = prepare_copy(volume, volume / OPERATOR_ARCHIVE, expected, version=version)
        stage = workspace.parent
        try:
            for folder, dirs, files in os.walk(workspace, topdown=False, followlinks=False):
                for name in files:
                    path = Path(folder) / name
                    info = path.lstat()
                    if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
                        raise ValueError("Unexpected linked file in new workspace")
                    os.chmod(path, 0o600)
                    os.chown(path, uid, uid, follow_symlinks=False)
                    with path.open("rb") as stream:
                        os.fsync(stream.fileno())
                path = Path(folder)
                os.chmod(path, 0o700)
                os.chown(path, uid, uid, follow_symlinks=False)
                sync_directory(path)
            fd = os.open(stage / OPERATOR_PROOF, os.O_CREAT | os.O_EXCL | os.O_WRONLY | os.O_NOFOLLOW, 0o600)
            with os.fdopen(fd, "w", encoding="utf-8") as proof:
                json.dump(record, proof, sort_keys=True)
                proof.flush()
                os.fsync(proof.fileno())
            os.chmod(stage, 0o711)
            sync_directory(stage)
            if os.path.lexists(installed):
                raise ValueError("Refusing to overwrite an existing operator workspace")
            stage.rename(installed)
            sync_directory(volume)
        except BaseException:
            if stage.exists():
                shutil.rmtree(stage)
            raise
        return existing()


def sync_directory(path):
    fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)
