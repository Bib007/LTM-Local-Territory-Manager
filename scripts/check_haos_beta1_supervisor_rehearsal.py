#!/usr/bin/env python3
"""Offline checker for a disposable HAOS upgrade evidence bundle; no HA API calls."""
import argparse
from hashlib import file_digest
import json
from pathlib import Path
import re
import zipfile

CANDIDATE = "758afd7624f900f7bc08dfaaf5b908570cbbf150"
HISTORICAL = "188bc0d6fe06d0f57c3c76773da1f2433ae828c5"
OLD = "1.16.0-beta.10"
NEW = "2.0.0-beta.1"
APP = "local_distrikt_beta"
PHASES = ("baseline", "offered", "updated", "rollback")
HASH = re.compile(r"[0-9a-f]{64}")


def require(ok, message):
    if not ok:
        raise ValueError(message)


def digest(path):
    with path.open("rb") as stream:
        return file_digest(stream, "sha256").hexdigest()


def read(path):
    require(path.is_file() and not path.is_symlink() and path.stat().st_size <= 1024 * 1024,
            f"Missing or invalid bounded evidence: {path.name}")
    return json.loads(path.read_bytes())


def data(raw):
    require(raw.get("result") == "ok" and type(raw.get("data")) is dict, "Supervisor did not return success")
    return raw["data"]


def check_stage(stage):
    index = read(stage / "offline-stage.json")
    require(index.get("source_revision") == CANDIDATE and index.get("legacy_revision") == HISTORICAL
            and index.get("fictional_only") is True and index.get("publishable") is False
            and index.get("slug") == "distrikt_beta" and index.get("version") == NEW,
            "The stage must be the exact private #382 Desktop candidate")
    observed = {}
    for entry in stage.rglob("*"):
        require(not entry.is_symlink(), "Symlinks not allowed in an evidence stage")
        if entry.is_file() and entry != stage / "offline-stage.json":
            observed[entry.relative_to(stage).as_posix()] = digest(entry)
    require(observed == index["files"], "Staged bytes do not match exact file inventory")
    return digest(stage / "offline-stage.json")


def verify_backup(path, expected):
    require(path.is_file() and not path.is_symlink() and digest(path) == expected, "Missing/different LTM app ZIP")
    with zipfile.ZipFile(path) as archive:
        manifest = archive.getinfo("manifest.json")
        require(manifest.file_size < 4096, "Unexpected LTM app manifest")
        meta = json.loads(archive.read(manifest))
        require(meta.get("format") == "distrikt-backup" and meta.get("schema") == 1
                and meta.get("version") == OLD and "kort.sqlite3" in archive.namelist(),
                "Require a Beta 10 LTM application backup, not only a Supervisor archive")


def verify(stage, evidence):
    stage_hash = check_stage(stage)
    check = read(evidence / "rehearsal.json")
    require(check.get("fictional_only") is True and check.get("disposable_vm") is True
            and check.get("architecture") in ("amd64", "aarch64")
            and check.get("stage_index_sha256") == stage_hash, "Missing private rehearsal identity")
    host = data(read(evidence / "host.json"))
    require(all(type(host.get(key)) is str and host[key] for key in ("hassos", "supervisor", "docker")),
            "Expected Home Assistant OS with Supervisor/Docker, not a local mock")
    versions = {"baseline": (OLD, OLD, False, "started"), "offered": (OLD, NEW, True, "stopped"),
                "updated": (NEW, NEW, False, "started"), "rollback": (OLD, OLD, False, "started")}
    for phase in PHASES:
        info = data(read(evidence / f"{phase}.json"))
        require((info.get("slug"), info.get("repository")) == (APP, "local"), f"{phase}: wrong app identity")
        expected_version, latest, available, state = versions[phase]
        require(info.get("version") == expected_version and info.get("version_latest") == latest
                and info.get("update_available") is available and info.get("state") == state
                and info.get("boot") == "manual", f"{phase}: unexpected Supervisor state or version")
        require(info.get("host_network") is False and info.get("full_access") is False
                and info.get("hassio_api") is False and info.get("protected") is True,
                f"{phase}: unsafe Supervisor settings")
        if phase == "updated":
            require(info.get("network") in ({"8788/tcp": None}, {}, None)
                    and info.get("homeassistant_api") is False, "Candidate had host ports or HA API enabled")
    verify_backup(evidence / "ltm-beta10.zip", check.get("app_backup_sha256"))
    for name in ("cold_before_sha256", "baseline_record_sha256", "rollback_record_sha256",
                 "old_image_sha256", "updated_image_sha256", "rollback_image_sha256"):
        require(isinstance(check.get(name), str) and HASH.fullmatch(check[name]), f"Invalid {name}")
    require(check["old_image_sha256"] == check["rollback_image_sha256"] != check["updated_image_sha256"],
            "Rollback must use the exact old image rather than the candidate")
    require(check["baseline_record_sha256"] == check["rollback_record_sha256"],
            "Recovered Beta 10 record digest differs")
    for name in ("backup_restored_in_old_app_before_update", "cold_copy_verified_before_update",
                 "same_volume_across_update", "rollback_used_fresh_volume", "candidate_start_log_seen"):
        require(check.get(name) is True, f"Missing separate disposable-operator attestation: {name}")
    return {"offline_evidence_consistent": True, "provenance_attested_not_authenticated": True,
            "real_supervisor_connected_by_this_tool": False, "architecture": check["architecture"],
            "supervisor_version": host["supervisor"], "candidate": CANDIDATE, "local_rehearsal_slug": APP}


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    cli.add_argument("--private-fictional", action="store_true", required=True)
    cli.add_argument("--stage", type=Path, required=True)
    cli.add_argument("--evidence", type=Path, required=True)
    args = cli.parse_args()
    print(json.dumps(verify(args.stage, args.evidence), sort_keys=True))
