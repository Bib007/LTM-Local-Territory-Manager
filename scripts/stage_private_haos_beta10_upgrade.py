#!/usr/bin/env python3
"""Stage a private same-identity HAOS Desktop upgrade rehearsal, never publish it."""
import argparse
from hashlib import sha256
import io
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import tarfile

if __package__:
    from .stage_ltm2_candidate import CI_FIXTURE_FILES, V2_EXTRA, members
else:
    from stage_ltm2_candidate import CI_FIXTURE_FILES, V2_EXTRA, members

ROOT = Path(__file__).resolve().parents[1]
FROZEN = "188bc0d6fe06d0f57c3c76773da1f2433ae828c5"
VERSION = "2.0.0-beta.1"
CANDIDATE_DIR = "scripts/haos_beta10_upgrade"
PARTS = ("app", "templates", "translations")
FILES = ("config.yaml", "icon.png", "logo.png")
PRIVATE = {"access.json", "drive-auth.json", "profiles.json", "datafordeler-auth.json", "run.json"}


def git(*args):
    return subprocess.check_output(("git", *args), cwd=ROOT, timeout=40)


def stage(commit, output, *, paired_connection=False, supervisor_offline=False, ci_restart=None, fresh_fictional_profile=False, ci_owned_login=False, ci_owned_cards=False, paired_existing_profile=False):
    if paired_existing_profile and (not paired_connection or fresh_fictional_profile or supervisor_offline
                                    or ci_restart is not None or ci_owned_login or ci_owned_cards):
        raise ValueError("The normal same-app upgrade uses neither a fresh profile nor a CI variant")
    if fresh_fictional_profile and (not paired_connection or supervisor_offline or ci_restart is not None):
        raise ValueError("The fresh fictional profile is a separate private PC beta package")
    if ci_owned_cards and not ci_owned_login:
        raise ValueError("The isolated cards variant requires the owned login image.")
    if ci_owned_login and not (fresh_fictional_profile
            and os.environ.get("GITHUB_ACTIONS") == "true"
            and os.environ.get("RUNNER_ENVIRONMENT") == "github-hosted"
            and os.environ.get("GITHUB_HEAD_REF") == "feature/ltm2-haos-congregation-beta"):
        raise ValueError("The owned login Desktop image is only for the isolated Supervisor CI.")
    if ci_restart is not None:
        run, public_key = ci_restart
        if not (supervisor_offline and re.fullmatch(r"ci-[0-9]+", run)
                and re.fullmatch(r"[a-f0-9]{64}", public_key)
                and os.environ.get("GITHUB_ACTIONS") == "true"
                and os.environ.get("RUNNER_ENVIRONMENT") == "github-hosted"
                and os.environ.get("GITHUB_HEAD_REF") == "feature/ltm2-g41-fictional-pair-marker"):
            raise ValueError("Restart authorization is limited to the isolated Supervisor CI fixture.")
    if supervisor_offline and not paired_connection:
        raise ValueError("Offline Supervisor mode requires the private paired fixture.")
    if not re.fullmatch(r"[a-f0-9]{40}", commit) or git("rev-parse", commit).decode().strip() != commit:
        raise ValueError("Use exact 40-character candidate commit")
    old = git("show", FROZEN + ":distrikt/config.yaml").decode()
    if not all(item in old for item in ('name: Distrikt Beta\n', 'slug: distrikt_beta\n', 'boot: manual\n',
                                        'version: "1.16.0-beta.10"\n', 'backup_exclude:\n  - "*"\n')):
        raise ValueError("The exact existing Beta manifest was not found")
    output = Path(output).absolute()
    output.mkdir(mode=0o700)
    try:
        app = output / "distrikt"
        app.mkdir(mode=0o700)
        files = [f"distrikt/{name}" for name in (*PARTS, *FILES[1:])]
        files += [f"{CANDIDATE_DIR}/{name}" for name in ("run.sh", "upgrade_entry.py")]
        top = V2_EXTRA + ("portal/requirements.txt","scripts/ltm2_haos_desktop_sync.py")
        if ci_owned_login:
            top += ("scripts/ltm2_owned_card_fixture.py",)
        extras = {path for path in members(commit,top=top)
                  if path.startswith(("portal/","scripts/","shared/contracts/"))} if paired_connection else set()
        archive = git("archive", "--format=tar", commit, *files, *sorted(extras))
        with tarfile.open(fileobj=io.BytesIO(archive)) as entries:
            for item in entries:
                member = Path(item.name)
                if item.isdir():
                    continue
                if (not item.isfile() or member.is_absolute() or any(
                        part.startswith(".") for part in member.parts) or member.name in PRIVATE or
                        member.suffix in {".sqlite", ".sqlite3", ".db", ".pem", ".key", ".pyc", ".log"}):
                    raise ValueError("Untracked or unsafe stage input")
                if member.parts[0] == "distrikt":
                    dest = output / member
                elif member.parent.as_posix() == CANDIDATE_DIR:
                    dest = app / member.name
                elif member.as_posix() in extras:
                    dest = app / member
                else:
                    raise ValueError("Unexpected upgrade source")
                dest.parent.mkdir(parents=True, exist_ok=True)
                dest.write_bytes(entries.extractfile(item).read())
        # Preserve numeric app port and config schema; never map the port in
        # this offline variant. The LAN bridge is not active or pre-authorized.
        config = old.replace('version: "1.16.0-beta.10"', f'version: "{VERSION}"').replace(
            "homeassistant_api: true", "homeassistant_api: false").replace("8788/tcp: 8788", "8788/tcp: null")
        config = "\n".join(line for line in config.split("\n")
                           if not line.startswith(("watchdog:",) if paired_connection and not supervisor_offline else ("webui:", "watchdog:")))
        if paired_connection and not supervisor_offline:
            # Expose the familiar LAN route only after both an explicit
            # application opt-in and a Supervisor port mapping.
            config = config.replace("options:\n", "options:\n  private_pc_browser: false\n  congregation_peer_transport: false\n", 1).replace(
                "schema:\n", "schema:\n  private_pc_browser: bool\n  congregation_peer_transport: bool\n  peer_fingerprint: str?\n  version_origin: str?\n  version_token: password?\n  card_version_token: password?\n  version_setup_key: password?\n", 1)
        if supervisor_offline:
            (app / "supervisor-loopback-only").write_text("fictional CI fixture: no LAN listener\n", encoding="ascii")
        if ci_restart is not None:
            if re.search(r"^stdin:", config, re.M):
                raise ValueError("Unexpected inherited stdin setting")
            config += "\nstdin: true\n"
            (app / "ci-local-peer").write_text("private CI identities only\n", encoding="ascii")
            (app / "ci-restart.json").write_text(json.dumps({"run": run, "public_key": public_key}), encoding="ascii")
            for file in ("haos_cold_restart_proof.py", *CI_FIXTURE_FILES):
                (app / file).write_bytes(git("show", f"{commit}:tests/integration/{file}"))
        if fresh_fictional_profile:
            (app / "fresh-fictional-profile").write_text("2.0 beta: fictional data only\n", encoding="ascii")
        if paired_existing_profile:
            (app / "paired-existing-fictional-profile").write_text("Approved same-app fictional upgrade only\n",encoding="ascii")
        if ci_owned_login:
            (app / "ci-owned-login").write_bytes(b"isolated owned login only\n")
        if ci_owned_cards:
            (app / "ci-owned-cards").write_bytes(b"isolated owned cards only\n")
        (app / "config.yaml").write_text(config)
        (output / "repository.yaml").write_bytes(git("show", FROZEN + ":repository.yaml"))
        server = app / "app/server.py"
        source, n = re.subn(r"^VERSION='[^']+'$", f"VERSION='{VERSION}'", server.read_text(), count=1, flags=re.M)
        if n != 1:
            raise ValueError("Cannot identify the staged server version")
        server.write_text(source)
        (app / "source-commit.txt").write_text(commit + "\n", encoding="ascii")
        (app / "Dockerfile").write_text("""FROM python:3.13-slim-bookworm@sha256:f0fa218d5b06f9b9235024fa061cde2cb141f726de52134471053d2d9b5324a3
ARG BUILD_VERSION
ARG BUILD_ARCH
LABEL io.hass.version="${BUILD_VERSION}" io.hass.type="app" io.hass.arch="${BUILD_ARCH}"
WORKDIR /opt/distrikt
COPY app ./app
COPY templates ./templates
COPY run.sh upgrade_entry.py source-commit.txt ./
RUN chmod 0555 run.sh
""" + ("""
COPY scripts ./scripts
COPY portal ./portal
COPY shared ./shared
RUN python -m pip install --no-cache-dir --only-binary=:all: -r portal/requirements.txt && python -m pip check
COPY app ./distrikt/app
ENV PYTHONPATH=/opt/distrikt:/opt/distrikt/app LTM_PRIVATE_PAIR_CANDIDATE=1
""" if paired_connection else "") + (
            "COPY supervisor-loopback-only ./supervisor-loopback-only\n" if supervisor_offline else "") + (
            "COPY ci-restart.json haos_cold_restart_proof.py ci-local-peer " + " ".join(CI_FIXTURE_FILES) + " ./\n" if ci_restart is not None else "") + ("COPY fresh-fictional-profile ./fresh-fictional-profile\nUSER 0:0\n" if fresh_fictional_profile
       else "COPY paired-existing-fictional-profile ./paired-existing-fictional-profile\nUSER 0:0\n" if paired_existing_profile
       else "USER 10002:10002\n") + ("COPY ci-owned-login ./ci-owned-login\n" if ci_owned_login else "") + ("COPY ci-owned-cards ./ci-owned-cards\n" if ci_owned_cards else "") + """CMD ["/opt/distrikt/run.sh"]
""")
        dockerfile = app / "Dockerfile"
        dockerfile.write_text(dockerfile.read_text() + f'LABEL org.opencontainers.image.revision="{commit}"\n')
        (output / "README.md").write_text(
            "# Offline LTM Beta 10 update rehearsal only\n\n"
            "Not an Add-on Store repository to add or publish. No real upgrade, public ports, or automatic start.\n"
            + ("Starts a clean fictional profile and leaves the Beta 10 profile closed.\n"
               if fresh_fictional_profile else "The normal paired runtime reopens the existing approved fictional Beta profile.\n"
               if paired_existing_profile else "An independently prepared one-shot fictional upgrade receipt is mandatory.\n")
        )
        manifest = {"fictional_only": True, "publishable": False, "source_revision": commit,
                    "legacy_revision": FROZEN, "data_path": "/data/ltm-2.0-beta-fictional/workspace"
                    if fresh_fictional_profile else "/data/distrikt-beta",
                    "slug": "distrikt_beta", "version": VERSION,
                    **({"isolated_owned_login": True} if ci_owned_login else {}),
                    **({"paired_probe_only": not paired_existing_profile, "paired_writes_default": False} if paired_connection else {}),
                    **({"paired_existing_fictional_profile":True,"uses_beta10_data":True} if paired_existing_profile else {}),
                    **({"supervisor_loopback_only": True} if supervisor_offline else {}),
                    **({"fresh_fictional_profile": True, "uses_beta10_data": False} if fresh_fictional_profile else {}),
                    "files": {p.relative_to(output).as_posix(): sha256(p.read_bytes()).hexdigest()
                              for p in sorted(output.rglob("*")) if p.is_file()}}
        (output / "offline-stage.json").write_text(json.dumps(manifest, indent=2, sort_keys=True) + "\n")
    except BaseException:
        shutil.rmtree(output)
        raise
    return output


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    cli.add_argument("--private-fictional", action="store_true", required=True)
    cli.add_argument("--commit", required=True)
    cli.add_argument("--output", type=Path, required=True)
    cli.add_argument("--paired-connection", action="store_true",
                     help="Stage the local, provisioned, read-only peer check; never publish")
    cli.add_argument("--supervisor-offline", action="store_true",
                     help="Immutable loopback-only Desktop listener, for isolated Supervisor CI")
    cli.add_argument("--ci-restart", nargs=2, metavar=("RUN", "PUBLIC_KEY"))
    cli.add_argument("--fresh-fictional-profile", action="store_true")
    cli.add_argument("--paired-existing-profile", action="store_true")
    cli.add_argument("--ci-owned-login", action="store_true")
    cli.add_argument("--ci-owned-cards", action="store_true")
    opts = cli.parse_args()
    print(stage(opts.commit, opts.output, paired_connection=opts.paired_connection,
                supervisor_offline=opts.supervisor_offline, ci_restart=opts.ci_restart,
                fresh_fictional_profile=opts.fresh_fictional_profile, ci_owned_login=opts.ci_owned_login,
                ci_owned_cards=opts.ci_owned_cards,paired_existing_profile=opts.paired_existing_profile))
