#!/usr/bin/env python3
"""Seal a local, read-only transport disk for the exact fictional Desktop rehearsal."""
import argparse
from hashlib import file_digest, sha256
import json
from pathlib import Path, PurePosixPath
import re
import shutil
import stat
import subprocess
import tarfile
import tempfile

if __package__:
    from .stage_private_haos_beta10_upgrade import stage
else:
    from stage_private_haos_beta10_upgrade import stage

ROOT = Path(__file__).resolve().parents[1]
OLD = "188bc0d6fe06d0f57c3c76773da1f2433ae828c5"
HEAD = "758afd7624f900f7bc08dfaaf5b908570cbbf150"
MODE = "fictional-haos-desktop-transfer"
LABEL = "LTM2FICT"
ROLES = ("supervisor-builder", "beta10-base", "candidate-base", "beta10-app", "candidate-app")
PLATFORM = {"amd64": "amd64", "aarch64": "arm64"}
MAX_ARCHIVE = 2048 * 1024**2
MAX_TOTAL = 4096 * 1024**2
HASH = re.compile(r"[a-f0-9]{64}")
TAG = re.compile(r"[a-z0-9][a-z0-9._/-]{0,180}:[a-zA-Z0-9][a-zA-Z0-9._-]{0,90}")
SOURCES = ("distrikt", "repository.yaml", "SHA256SUMS.txt")


def require(ok, message):
    if not ok:
        raise ValueError(message)


def digest(path):
    with path.open("rb") as stream:
        return file_digest(stream, "sha256").hexdigest()


def member_path(name):
    parts = PurePosixPath(name).parts
    require(bool(parts) and all(part not in ("/", ".", "..") and not part.startswith(".") for part in parts)
            and name == "/".join(parts) and "\\" not in name
            and all(32 <= ord(ch) < 127 for ch in name), "Unsafe archive member")
    return PurePosixPath(*parts)


def old_source(destination):
    with destination.open("xb") as target:
        subprocess.run(["git", "archive", "--format=tar", OLD, "--", *SOURCES],
                       cwd=ROOT, stdout=target, check=True, timeout=30)
    with tarfile.open(destination, mode="r:") as archive:
        seen = set()
        for item in archive:
            path = member_path(item.name.rstrip("/") if item.isdir() else item.name)
            require(path.parts[0] in SOURCES and (item.isfile() or item.isdir())
                    and path not in seen and path.suffix not in (".sqlite", ".sqlite3", ".key", ".pem"),
                    "Unexpected old app source archive entry")
            seen.add(path)
        config = archive.extractfile("distrikt/config.yaml").read()
        require(b"slug: distrikt_beta\n" in config and b'version: "1.16.0-beta.10"\n' in config
                and b'backup_exclude:\n  - "*"\n' in config, "Wrong exact Beta 10 app config")
        require(b"--data-dir /data/distrikt-beta" in archive.extractfile("distrikt/run.sh").read()
                and b"#beta" in archive.extractfile("repository.yaml").read(), "Wrong APP data/repo identity")


def load_json(archive, item):
    require(item.isfile() and item.size <= 1024 * 1024, "Not a bounded Docker metadata file")
    return json.load(archive.extractfile(item))


def docker_archive(path, tag, platform):
    # Load metadata only; never extract, import or execute a layer.
    require(TAG.fullmatch(tag) is not None, "Select a single exact named tag")
    with tarfile.open(path, mode="r:") as archive:
        items = {}
        for item in archive:
            name = member_path(item.name.rstrip("/") if item.isdir() else item.name).as_posix()
            require(len(items) < 4096 and name not in items and (item.isfile() or item.isdir()),
                    "Docker archive duplicates, links, or too many entries")
            items[name] = item
        require("manifest.json" in items, "Require a Docker save tar with Docker manifest")
        manifest = load_json(archive, items["manifest.json"])
        require(type(manifest) is list and len(manifest) == 1 and manifest[0]["RepoTags"] == [tag],
                "Source is not a single-image, single-pinned-tag archive")
        data = manifest[0]
        config_path = member_path(data["Config"]).as_posix()
        require(config_path in items, "Missing Docker image config")
        config = load_json(archive, items[config_path])
        require(config.get("os") == "linux" and config.get("architecture") == platform,
                "Docker archive architecture does not match HAOS architecture")
        layers = [member_path(name).as_posix() for name in data["Layers"]]
        require(layers and len(layers) == len(set(layers))
                and all(layer in items and items[layer].isfile() for layer in layers), "Missing Docker layer")
        return sha256(archive.extractfile(items[config_path]).read()).hexdigest()


def seal(output, architecture, images):
    require(architecture in PLATFORM, "Unsupported architecture")
    mke2fs = shutil.which("mke2fs")
    require(mke2fs is not None, "Local mke2fs is required; no system install is performed")
    output = Path(output)
    output.mkdir(mode=0o700)  # Existing destination refused before touching it.
    try:
        # Keep the mutable source tree private and separate from any VM. The
        # whole output is committed only after all inputs and the ext2 build pass.
        with tempfile.TemporaryDirectory(prefix=".staging-", dir=output) as temp:
            root = Path(temp) / "tree"
            root.mkdir(mode=0o700)
            historical = root / "beta10-source.tar"
            old_source(historical)
            candidate = stage(HEAD, root / "desktop-2.0-beta1")
            index = candidate / "offline-stage.json"
            stage_meta = json.loads(index.read_text())
            require(stage_meta.get("source_revision") == HEAD and stage_meta.get("legacy_revision") == OLD
                    and stage_meta.get("fictional_only") is True
                    and stage_meta.get("publishable") is False, "Wrong generated Desktop stage")
            total = sum(path.stat().st_size for path in root.rglob("*") if path.is_file())
            roles, details = set(), []
            for role, expected, tag, path in images:
                path = Path(path)
                require(role in ROLES and role not in roles and HASH.fullmatch(expected) is not None,
                        "Each optional archive requires a unique known role and exact SHA-256")
                roles.add(role)
                info = path.lstat()
                require(stat.S_ISREG(info.st_mode) and info.st_nlink == 1
                        and 0 < info.st_size <= MAX_ARCHIVE and total + info.st_size <= MAX_TOTAL,
                        "Optional archive must be a regular bounded file")
                (root / "images").mkdir(exist_ok=True, mode=0o700)
                dest = root / "images" / (role + ".tar")
                with path.open("rb") as source, dest.open("xb") as target:
                    # An unexpected growth during copy fails the permitted size
                    # and the independently supplied digest.
                    remaining = info.st_size
                    while remaining:
                        block = source.read(min(1024**2, remaining))
                        require(bool(block), "Optional archive truncated")
                        target.write(block)
                        remaining -= len(block)
                    require(not source.read(1), "Optional archive grew during staging")
                require(digest(dest) == expected, "Optional local archive digest mismatch")
                image_id = docker_archive(dest, tag, PLATFORM[architecture])
                total += info.st_size
                details.append({"role": role, "tag": tag, "sha256": expected,
                                "path": dest.relative_to(root).as_posix(), "config_sha256": image_id})
            checksums = {}
            for file in sorted(root.rglob("*")):
                require(not file.is_symlink() and (file.is_file() or file.is_dir()),
                        "Unsafe transfer staging filesystem entry")
                if file.is_file():
                    checksums[file.relative_to(root).as_posix()] = digest(file)
                    file.chmod(0o555 if file.name == "run.sh" else 0o444)
                else:
                    file.chmod(0o755)
            require(all(checksums["desktop-2.0-beta1/" + path] == expected
                        for path, expected in stage_meta["files"].items()), "Exact candidate inventory changed")
            metadata = {"schema": 1, "type": MODE, "fictional_only": True, "install_verified": False,
                        "architecture": architecture, "docker_architecture": PLATFORM[architecture],
                        "beta10_source": OLD, "desktop_candidate": HEAD, "label": LABEL,
                        "image_archives": details, "files": checksums}
            (root / "transfer.json").write_text(json.dumps(metadata, indent=2, sort_keys=True) + "\n")
            (root / "SHA256SUMS").write_text("".join(
                f"{value}  {name}\n" for name, value in checksums.items()
            ) + f"{digest(root / 'transfer.json')}  transfer.json\n")
            root.chmod(0o755)
            filesystem = Path(temp) / "transfer.ext2"
            with filesystem.open("xb") as image:
                image.truncate(total + total // 8 + 32 * 1024**2)
            subprocess.run([mke2fs, "-q", "-F", "-t", "ext2", "-m", "0", "-L", LABEL, "-d", str(root),
                            str(filesystem)], check=True, timeout=180)
            checksum = digest(filesystem)
            filesystem.rename(output / "transfer.ext2")
            (output / "transfer.ext2.sha256").write_text(f"{checksum}  transfer.ext2\n")
            (output / "transfer.json").write_text(json.dumps(metadata, indent=2, sort_keys=True) + "\n")
            for file in output.glob("*"):
                if file.is_file():
                    file.chmod(0o400)
    except BaseException:
        shutil.rmtree(output)
        raise
    return metadata


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    cli.add_argument("--private-fictional", action="store_true", required=True)
    cli.add_argument("--arch", choices=PLATFORM, required=True)
    cli.add_argument("--output", type=Path, required=True)
    cli.add_argument("--docker", action="append", default=[], nargs=4,
                     metavar=("ROLE", "SHA256", "TAG", "DOCKER_SAVE_TAR"))
    opts = cli.parse_args()
    print(json.dumps(seal(opts.output, opts.arch, opts.docker), sort_keys=True))
