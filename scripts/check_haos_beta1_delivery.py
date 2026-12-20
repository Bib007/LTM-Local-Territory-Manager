#!/usr/bin/env python3
"""Read-only acceptance model over normalized disposable fictional observations."""
import argparse
from hashlib import sha1
import json
from pathlib import Path
import re

SOURCE = "https://github.com/Bib007/LTM-Local-Territory-Manager#beta"
OLD_HEAD = "188bc0d6fe06d0f57c3c76773da1f2433ae828c5"
OLD = "1.16.0-beta.10"
NEW = "2.0.0-beta.1"
PREFIX = sha1(SOURCE.lower().encode()).hexdigest()[:8]
APP = PREFIX + "_distrikt_beta"
HEX = re.compile(r"[a-f0-9]{64}")


def obj(value):
    return value if type(value) is dict else {}


def digest(value):
    return type(value) is str and HEX.fullmatch(value) is not None


def verify(evidence):
    if (type(evidence) is not dict or evidence.get("scope") != "disposable-fictional-haos"
            or evidence.get("supervisor_version") != "2026.12.0"):
        raise ValueError("Require normalized disposable fictional Supervisor 2026.12.0 evidence")
    repo = obj(evidence.get("repository"))
    installed, offered = obj(evidence.get("installed")), obj(evidence.get("offered"))

    def same_update(entry):
        return (entry.get("slug") == APP and entry.get("repository") == PREFIX
                and entry.get("version") == OLD and entry.get("version_latest") == NEW
                and entry.get("update_available") is True and entry.get("detached") is False)

    browser = obj(evidence.get("pc_browser"))
    baseline, candidate = obj(browser.get("baseline")), obj(browser.get("candidate"))
    retained = (candidate.get("mode") == "retain" and candidate.get("port") == 8788
                and candidate.get("network") == {"8788/tcp": 8788})
    replacement = (candidate.get("mode") == "replacement" and all(candidate.get(key) is True for key in
                   ("owner_approved_replacement", "replacement_documented", "verified_from_pc")))
    backups = obj(evidence.get("backups"))
    supervisor = obj(backups.get("supervisor"))
    ltm, cold = obj(backups.get("ltm_records_zip")), obj(backups.get("cold_copy"))
    checks = {
        "canonical_store_update": (repo.get("source") == SOURCE and repo.get("slug") == PREFIX
                                   and same_update(installed) and same_update(offered)
                                   and offered.get("installed") is True and offered.get("available") is True),
        "private_pc_browser": (
            browser.get("device") == "pc-browser" and browser.get("same_haos") is True
            and browser.get("second_desktop_app") is False
            and baseline.get("app_id") == candidate.get("app_id") == APP
            and baseline.get("version") == OLD and baseline.get("port") == 8788
            and baseline.get("fictional_login") is True and candidate.get("version") == NEW
            and candidate.get("fictional_login") is True and candidate.get("desktop_workspace_visible") is True
            and candidate.get("private_only") is True and (retained or replacement)),
        "supervisor_backup_limit_acknowledged": (
            supervisor.get("old_manifest_backup_exclude") == ["*"]
            and supervisor.get("relying_on_supervisor_for_app_data") is False),
        "ltm_record_export_verified": (
            ltm.get("format") == "distrikt-backup" and type(ltm.get("schema")) is int and ltm["schema"] == 1
            and ltm.get("source_version") == OLD and digest(ltm.get("sha256"))
            and ltm.get("restored_in_fresh_old_app_before_upgrade") is True
            and digest(ltm.get("original_records_sha256"))
            and ltm.get("original_records_sha256") == ltm.get("restored_records_sha256")),
        "cold_copy_and_matching_old_image_rollback": (
            cold.get("source_root") == "/data/distrikt-beta" and cold.get("source_version") == OLD
            and cold.get("source_commit") == OLD_HEAD
            and all(cold.get(key) is True for key in ("app_stopped_before_copy", "separate_volume",
                     "copy_verified", "rollback_booted_on_new_copy"))
            and digest(cold.get("copy_sha256")) and digest(cold.get("old_image_sha256"))
            and cold.get("old_image_sha256") == cold.get("rollback_image_sha256")),
    }
    return {"store_app_id": APP, "store_repository_id": PREFIX, "evidence_model_only": True, "checks": checks,
            "actual_release_or_install_verified_by_tool": False, "failed_checks": [k for k, v in checks.items() if not v]}


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    cli.add_argument("--private-fictional", action="store_true", required=True)
    cli.add_argument("normalized_evidence", type=Path)
    item = cli.parse_args().normalized_evidence
    if item.is_symlink() or not item.is_file() or item.stat().st_size > 64 * 1024:
        cli.error("Use a bounded ordinary normalized fictional evidence JSON file.")
    try:
        result = verify(json.loads(item.read_text()))
    except (ValueError, OSError):
        cli.error("Invalid scoped evidence; no candidate decision.")
    print(json.dumps(result, sort_keys=True))
    raise SystemExit(0 if all(result["checks"].values()) else 1)
