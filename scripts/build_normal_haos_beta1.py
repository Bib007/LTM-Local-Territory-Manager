#!/usr/bin/env python3
"""Build a normal-only HAOS Beta 1 pair from reviewed Git input maps.

Requires packaging/haos-beta1/{desktop,portal}.json in the exact source
commit. Each maps package paths to tracked Git source paths, with the shape
{"files": {"repository.yaml": "...", "<app>/Dockerfile": "...", ...}}.
Desktop requires an explicit reviewed normal run.sh and may not import the
existing rehearsal launcher. Portal content.mjs is supplied separately and
checked against the expected bundle digest. No rehearsal output is an input.
"""
import argparse
import gzip
from hashlib import file_digest, sha256
import io
import json
from pathlib import Path, PurePosixPath
import re
import shutil
import subprocess
import tarfile
from tempfile import mkdtemp

from assemble_haos_beta1_manifest import (PACKAGES, expected_descriptor, inspect, require,
                                         unique_pairs)

ROOT = Path(__file__).resolve().parents[1]
CONFIG = "packaging/haos-beta1"
PREDECESSORS = {"desktop": "356e1562ac6d6f42236d19b4a0eb80d26a5e2590",
                "portal": "66f3a22101b0360886640bda275f8b873a513076"}
MAX_BUNDLE = 2_000_000


def git(*args):
    return subprocess.check_output(("git", "--literal-pathspecs", *args), cwd=ROOT, timeout=30)


def object_at(revision, source):
    path = PurePosixPath(source)
    require(source == path.as_posix() and path.parts and not path.is_absolute()
            and ".." not in path.parts and "\\" not in source
            and not source.startswith("tests/")
            and (not source.startswith("scripts/haos_beta10_upgrade/")
                 or source == "scripts/haos_beta10_upgrade/upgrade_entry.py")
            and not any(part.startswith(("ci-", ".")) for part in path.parts),
            "Unsafe source or rehearsal launcher in the normal input map")
    listing = git("ls-tree", "-z", revision, "--", source).rstrip(b"\0")
    require(b"\0" not in listing and b"\t" in listing, f"Missing tracked file: {source}")
    details, name = listing.split(b"\t", 1)
    mode, kind, oid = details.decode("ascii").split()
    require(kind == "blob" and mode in ("100644", "100755") and name.decode() == source,
            f"Not a regular Git file: {source}")
    return git("cat-file", "blob", oid), int(mode[-3:], 8)


def inputs(role, revision, bundle):
    _, _, folder, _, config = PACKAGES[role]
    name = f"{CONFIG}/{role}.json"
    try:
        raw, _ = object_at(revision, name)
    except ValueError as exc:
        raise ValueError(f"{role}: exact source commit lacks the reviewed normal-runtime map {name}") from exc
    descriptor = json.loads(raw, object_pairs_hook=unique_pairs)
    require(type(descriptor) is dict and descriptor.keys() == {"files"}
            and type(descriptor["files"]) is dict, f"{role}: invalid normal-runtime input map")
    files = descriptor["files"]
    required = {"repository.yaml", f"{folder}/{config}", f"{folder}/Dockerfile"}
    if role == "desktop":
        required.add(f"{folder}/run.sh")
    require(required <= files.keys(), f"{role}: missing normal launcher, app manifest or repository template")
    require(f"{folder}/content.mjs" not in files and "haos-release-input.json" not in files
            and f"{folder}/source-commit.txt" not in files,
            f"{role}: generated entries cannot be supplied in the input map")
    for destination, source in sorted(files.items()):
        path = PurePosixPath(destination)
        require(destination == path.as_posix() and path.parts and not path.is_absolute()
                and ".." not in path.parts and "\\" not in destination
                and (destination == "repository.yaml" or path.parts[0] == folder)
                and isinstance(source, str), f"{role}: unsafe package map")
        if source == "scripts/haos_beta10_upgrade/upgrade_entry.py":
            require(role == "desktop" and destination == f"{folder}/paired_runtime.py",
                    "Shared runtime may only be imported by the normal private Desktop entry point")
        data, mode = object_at(revision, source)
        if destination == "repository.yaml":
            prior, _ = object_at(PREDECESSORS[role], "repository.yaml")
            require(data == prior, f"{role}: the existing HAOS repository identity changed")
        if role == "desktop" and destination == f"{folder}/app/server.py":
            data, replaced = re.subn(rb"^VERSION='[^']+'$",
                                     ("VERSION='" + PACKAGES[role][3] + "'").encode("ascii"),
                                     data, flags=re.MULTILINE)
            require(replaced == 1, "Desktop server version could not be pinned")
        if destination in (f"{folder}/run.sh", f"{folder}/Dockerfile"):
            require(all(marker not in data for marker in (b"paired-existing-fictional-profile",
                    b"fresh-fictional-profile", b"supervisor-loopback-only", b"ci-owned-login",
                    b"/opt/distrikt/upgrade_entry.py")), f"{role}: rehearsal launcher is not a normal input")
        if role == "desktop" and destination == f"{folder}/normal_private_beta.py":
            pinned = re.findall(rb'^NORMAL_DESKTOP_VERSION = "([^"]+)"$', data, flags=re.MULTILINE)
            require(pinned == [PACKAGES[role][3].encode("ascii")], "Desktop launcher version differs from its manifest")
        if destination == f"{folder}/Dockerfile":
            pinned = re.findall(rb'io\.hass\.version="([^"]+)"', data)
            require(pinned == [PACKAGES[role][3].encode("ascii")], f"{role}: image label version differs from its manifest")
            require(b"org.opencontainers.image.revision" not in data, "Do not ship a stale image source revision")
            data = data.rstrip() + b'\nLABEL org.opencontainers.image.revision="' + revision.encode("ascii") + b'"\n'
        yield destination, data, mode
    if role == "portal":
        yield f"{folder}/content.mjs", bundle, 0o644
    if role == "desktop":
        yield f"{folder}/source-commit.txt", (revision + "\n").encode("ascii"), 0o644
    yield "haos-release-input.json", (
        json.dumps(expected_descriptor(role, revision), sort_keys=True) + "\n").encode(), 0o644


def make_archive(path, files):
    with path.open("xb") as target, gzip.GzipFile(filename="", mode="wb", fileobj=target, mtime=0) as compressed:
        with tarfile.open(fileobj=compressed, mode="w") as archive:
            for name, data, mode in files:
                metadata = tarfile.TarInfo(name)
                metadata.size, metadata.mode = len(data), mode
                archive.addfile(metadata, io.BytesIO(data))


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--expected-revision", required=True)
    parser.add_argument("--portal-bundle", required=True, type=Path)
    parser.add_argument("--expected-bundle-sha256", required=True)
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    temporary = None
    try:
        revision = args.expected_revision
        require(re.fullmatch(r"[a-f0-9]{40}", revision)
                and git("rev-parse", "HEAD").decode().strip() == revision,
                "Check out the exact integrated source revision")
        require(not args.output.exists() and not args.output.is_symlink(),
                "Refusing to overwrite an existing HAOS build")
        with args.portal_bundle.open("rb") as stream:
            bundle = stream.read(MAX_BUNDLE + 1)
        require(0 < len(bundle) <= MAX_BUNDLE and sha256(bundle).hexdigest() == args.expected_bundle_sha256,
                "Portal bundle differs from its pinned build input")
        temporary = Path(mkdtemp(prefix=".haos-beta1-build-", dir=args.output.parent))
        records = []
        for role, (_, _, _, version, _) in PACKAGES.items():
            archive = temporary / f"LTM-{role.capitalize()}-{version}-HAOS.tar.gz"
            make_archive(archive, inputs(role, revision, bundle))
            with archive.open("rb") as stream:
                checksum = file_digest(stream, "sha256").hexdigest()
            records.append(inspect(role, archive, checksum, revision))
        payload = dict(format="ltm-haos-beta1-build-handoff-1", source_revision=revision, packages=records)
        (temporary / "haos-build-handoff.json").write_text(json.dumps(payload, sort_keys=True, indent=2) + "\n")
        # A fresh output directory only. Never rewrite a staged/released build.
        args.output.mkdir(mode=0o700)
        for artifact in temporary.iterdir():
            artifact.rename(args.output / artifact.name)
    except (ValueError, OSError, subprocess.SubprocessError, tarfile.TarError) as error:
        parser.exit(2, message=f"Normal HAOS build refused: {error}\n")
    finally:
        if temporary is not None:
            shutil.rmtree(temporary)


if __name__ == "__main__":
    main()
