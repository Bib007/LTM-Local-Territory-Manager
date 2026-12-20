"""Verify and unpack the fictional HAOS status app into a fresh staging directory."""
import argparse
import hashlib
import hmac
from io import BytesIO
import json
from pathlib import Path
import re
import shutil
import tarfile
import tempfile

from scripts.stage_haos_preview import FILES

SLUG = "ltm_portal_fixture_preview"
MAX_BYTES = 16 * 1024 * 1024
REQUIRED = {"Dockerfile", "config.json", *FILES}
CARDS_VIEW = "portal/frontend/haos-preview-cards.mjs"
MIGRATION = re.compile(r"portal/migrations/(?:a05_v2/)?[0-9]{3}_[a-z0-9_]+\.sql")
POLICY = {
    "slug": SLUG, "stage": "experimental", "boot": "manual_only", "backup": "cold",
    "arch": ["amd64", "aarch64"], "startup": "application", "init": True,
    "ingress": True, "ingress_port": 8099, "ingress_panel": False,
    "watchdog": "http://[HOST]:[PORT:8099]/health", "tmpfs": True,
    "options": {}, "schema": {},
}


def prepare(archive, *, sha256, revision, output_parent=None):
    if not re.fullmatch(r"[a-f0-9]{64}", sha256) or not re.fullmatch(r"[a-f0-9]{40}", revision):
        raise ValueError("An exact SHA-256 and Git commit are required")
    with archive.open("rb") as source:
        payload = source.read(MAX_BYTES + 1)
    if len(payload) > MAX_BYTES or not hmac.compare_digest(hashlib.sha256(payload).hexdigest(), sha256):
        raise ValueError("HAOS archive size or SHA-256 does not match")

    files, seen = {}, set()
    allowed_dirs = {"portal", "portal/migrations", "portal/migrations/a05_v2",
                    "portal/frontend", "portal/container"}
    with tarfile.open(fileobj=BytesIO(payload), mode="r:") as bundle:
        for member in bundle:
            prefix = SLUG + "/"
            if not member.name.startswith(prefix) or member.name in seen:
                raise ValueError("Unexpected or duplicate HAOS archive entry")
            seen.add(member.name)
            name = member.name[len(prefix):]
            if member.isdir() and name in allowed_dirs:
                continue
            if not member.isfile() or not (name in REQUIRED or name == CARDS_VIEW or MIGRATION.fullmatch(name)):
                raise ValueError("HAOS archive contains a file outside the private preview")
            with bundle.extractfile(member) as content:
                files[name] = content.read()

    if not REQUIRED <= files.keys() or "portal/migrations/001_initial.sql" not in files:
        raise ValueError("HAOS archive is missing required preview files")
    config = json.loads(files["config.json"])
    # Type-sensitive comparison also rejects 0/1 substituted for booleans.
    if (not isinstance(config, dict) or set(config) != POLICY.keys() | {"name", "description", "version"}
            or any(type(config[key]) is not type(value) or config[key] != value for key, value in POLICY.items())
            or any(not isinstance(config[key], str) or not config[key].strip()
                   for key in ("name", "description", "version"))):
        raise ValueError("HAOS app configuration does not match its private status-only policy")
    if (CARDS_VIEW in files) != (config["version"] == "0.1.1"):
        raise ValueError("HAOS preview version and example-view asset do not match")
    expected = f'LABEL org.opencontainers.image.revision="{revision}"'.encode()
    if files["Dockerfile"].rstrip().splitlines()[-1:] != [expected]:
        raise ValueError("HAOS Dockerfile does not match the expected source commit")

    output = Path(tempfile.mkdtemp(prefix="ltm-haos-verified-", dir=output_parent))
    app = output / SLUG
    try:
        for name, content in files.items():
            path = app / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(content)
    except BaseException:
        shutil.rmtree(output)
        raise
    return app


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--private-fictional", action="store_true", required=True)
    parser.add_argument("--archive", required=True, type=Path)
    parser.add_argument("--sha256", required=True, help="Expected checksum from the verified handoff")
    parser.add_argument("--revision", required=True, help="Expected full Git commit from the verified handoff")
    args = parser.parse_args()
    try:
        print(prepare(args.archive, sha256=args.sha256, revision=args.revision))
    except (OSError, ValueError, tarfile.TarError) as error:
        parser.exit(1, f"HAOS preview was not prepared: {error}\n")


if __name__ == "__main__":
    main()
