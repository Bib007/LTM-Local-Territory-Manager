#!/usr/bin/env python3
"""Index two already-built, SHA-pinned normal HAOS Beta 1 packages offline.

Each tar.gz contains repository.yaml, haos-release-input.json and its app
folder at the archive root. The input JSON repeats the exact role metadata
defined by expected_descriptor(). This does not build, promote, or check out
anything. The supplied archive hashes must come from the approved immutable
build; matching hashes and metadata do not attest to installed acceptance.
"""
import argparse
from hashlib import file_digest
import json
import os
from pathlib import Path, PurePosixPath
import re
import tarfile
from tempfile import NamedTemporaryFile

# The two normal HAOS beta apps ship as one versioned pair. The historical
# builders are run from their original commits, with their original versions.
NORMAL_HAOS_BETA_VERSION = "2.0.0-beta.7"
PACKAGES = {
    "desktop": ("beta", "distrikt_beta", "distrikt", NORMAL_HAOS_BETA_VERSION, "config.yaml"),
    "portal": ("portal-haos-preview", "ltm_portal_fixture_preview", "ltm_portal_fixture_preview", NORMAL_HAOS_BETA_VERSION, "config.json"),
}
FORMAT = "ltm-haos-beta1-normal"
MAX_METADATA = 64 * 1024
REHEARSAL = frozenset({"offline-stage.json", "stage.json", "fresh-fictional-profile",
                       "paired-existing-fictional-profile", "supervisor-loopback-only",
                       "fictional-beta10-proof.json", "fictional-beta10-backup.zip"})
PRIVATE = frozenset({".env", "access.json", "beta-service-keys.json", "card-startup-receipt.key",
                     "options.json", "pairing.json", "tunnel.json"})


def require(ok, message):
    if not ok:
        raise ValueError(message)


def expected_descriptor(role, revision):
    channel, slug, folder, version, _ = PACKAGES[role]
    return dict(format=FORMAT, role=role, source_revision=revision, channel=channel,
                slug=slug, folder=folder, version=version, fictional_only=True)


def metadata(archive, member):
    require(member.size <= MAX_METADATA, "HAOS package metadata is too large")
    stream = archive.extractfile(member)
    require(stream is not None, "HAOS package metadata is missing")
    with stream:
        return stream.read(MAX_METADATA + 1)


def unique_pairs(items):
    result = {}
    for key, value in items:
        require(key not in result, "Duplicate key in HAOS package metadata")
        result[key] = value
    return result


def inspect(role, path, expected_hash, revision):
    _, slug, folder, version, config = PACKAGES[role]
    descriptor = expected_descriptor(role, revision)
    required = {"repository.yaml", "haos-release-input.json", f"{folder}/{config}", f"{folder}/Dockerfile"}
    found = {}
    seen = set()
    with path.open("rb") as stream:
        observed = file_digest(stream, "sha256").hexdigest()
        require(observed == expected_hash, f"{role}: package hash differs from the accepted build")
        stream.seek(0)
        with tarfile.open(fileobj=stream, mode="r|gz") as archive:
            for member in archive:
                location = PurePosixPath(member.name)
                require(not location.is_absolute() and ".." not in location.parts
                        and "\\" not in member.name and bool(location.parts),
                        f"{role}: unsafe archive path")
                name = location.as_posix()
                require(name not in seen and (member.isfile() or member.isdir()),
                        f"{role}: unexpected duplicate or linked archive entry")
                seen.add(name)
                require(name in required or location.parts[0] == folder,
                        f"{role}: unexpected file outside the HAOS app")
                require(not member.name.endswith((".key", ".sqlite", ".sqlite3", ".pem"))
                        and not any(part in REHEARSAL or part in PRIVATE or part.startswith("ci-")
                                    for part in location.parts),
                        f"{role}: rehearsal or private state found in release input")
                if name in required:
                    require(member.isfile(), f"{role}: a required package file is missing")
                    found[name] = metadata(archive, member)
    require(found.keys() == required, f"{role}: incomplete HAOS app repository package")
    reported = json.loads(found["haos-release-input.json"], object_pairs_hook=unique_pairs)
    require(type(reported) is dict and reported == descriptor
            and reported["fictional_only"] is True, f"{role}: wrong release identity or revision")
    if config == "config.json":
        settings = json.loads(found[f"{folder}/{config}"], object_pairs_hook=unique_pairs)
        require(type(settings) is dict and settings.get("slug") == slug and settings.get("version") == version,
                f"{role}: incorrect Supervisor manifest")
    else:
        # The Desktop stager emits literal top-level YAML scalars, not aliases.
        config_text = found[f"{folder}/{config}"].decode("utf-8")
        for field, value in (("slug", slug), ("version", version)):
            matches = re.findall(rf"^{field}:[ \t]*(.*)$", config_text, flags=re.MULTILINE)
            require(matches in ([value], [f'"{value}"'], [f"'{value}'"]), f"{role}: incorrect Supervisor {field}")
    return dict(**descriptor, archive=path.name, sha256=observed)


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--expected-revision", required=True)
    for role in PACKAGES:
        parser.add_argument(f"--{role}", type=Path, required=True)
        parser.add_argument(f"--{role}-sha256", required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    revision = args.expected_revision
    try:
        require(re.fullmatch(r"[a-f0-9]{40}", revision), "Expected an exact integrated Git commit")
        require(args.desktop.name != args.portal.name, "Distinct archive filenames are required")
        records = []
        for role in PACKAGES:
            expected_hash = getattr(args, f"{role}_sha256")
            require(re.fullmatch(r"[a-f0-9]{64}", expected_hash), f"{role}: expected a pinned SHA-256")
            records.append(inspect(role, getattr(args, role), expected_hash, revision))
        payload = dict(format="ltm-haos-beta1-package-index-1", source_revision=revision, packages=records)
        with NamedTemporaryFile(mode="w", encoding="utf-8", dir=args.output.parent, prefix=".haos-index-") as target:
            json.dump(payload, target, indent=2, sort_keys=True)
            target.write("\n")
            target.flush()
            os.fsync(target.fileno())
            os.link(target.name, args.output, follow_symlinks=False)
    except (ValueError, OSError, tarfile.TarError) as error:
        parser.exit(2, message=f"HAOS package index not written: {error}\n")


if __name__ == "__main__":
    main()
