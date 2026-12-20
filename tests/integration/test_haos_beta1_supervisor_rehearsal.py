"""Model-only tests: no Home Assistant VM, credentials or socket."""
from hashlib import sha256
import json
from pathlib import Path
import tempfile
import unittest
import zipfile

from scripts import check_haos_beta1_supervisor_rehearsal as checker


def write(path, content):
    path.write_text(json.dumps(content))


class EvidenceChecks(unittest.TestCase):
    def setUp(self):
        work = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.stage, self.evidence = work / "staged", work / "evidence"
        self.stage.mkdir()
        self.evidence.mkdir()
        # Artificial evidence is generated only inside this test. Never report
        # this JSON model as a Supervisor observation.
        content = b"fictional checker unit test"
        (self.stage / "test-input").write_bytes(content)
        write(self.stage / "offline-stage.json", dict(
            source_revision=checker.CANDIDATE, legacy_revision=checker.HISTORICAL, fictional_only=True,
            publishable=False, slug="distrikt_beta", version=checker.NEW,
            files={"test-input": sha256(content).hexdigest()},
        ))
        old_digest, new_digest = "1" * 64, "2" * 64
        app_zip = self.evidence / "ltm-beta10.zip"
        with zipfile.ZipFile(app_zip, "w") as archive:
            archive.writestr("manifest.json", json.dumps(
                dict(format="distrikt-backup", schema=1, version=checker.OLD)))
            archive.writestr("kort.sqlite3", b"fixture filename only")
        self.rec = dict(fictional_only=True, disposable_vm=True, architecture="amd64",
                        stage_index_sha256=checker.digest(self.stage / "offline-stage.json"),
                        app_backup_sha256=checker.digest(app_zip), cold_before_sha256="3"*64,
                        baseline_record_sha256="4"*64, rollback_record_sha256="4"*64,
                        old_image_sha256=old_digest, updated_image_sha256=new_digest,
                        rollback_image_sha256=old_digest, backup_restored_in_old_app_before_update=True,
                        cold_copy_verified_before_update=True, same_volume_across_update=True,
                        rollback_used_fresh_volume=True, candidate_start_log_seen=True)
        write(self.evidence / "rehearsal.json", self.rec)
        write(self.evidence / "host.json", dict(result="ok", data=dict(
            supervisor="TEST", hassos="TEST", docker="TEST")))
        self.updated = dict(slug=checker.APP, repository="local", version=checker.NEW, version_latest=checker.NEW,
                            update_available=False, state="started", boot="manual", homeassistant_api=False,
                            host_network=False, full_access=False, hassio_api=False, protected=True,
                            network={"8788/tcp": None})
        for phase in ("baseline", "rollback"):
            self.phase(phase, version=checker.OLD, version_latest=checker.OLD, homeassistant_api=True)
        self.phase("offered", version=checker.OLD, update_available=True, state="stopped")
        self.phase("updated")

    def phase(self, phase, **overrides):
        write(self.evidence / (phase + ".json"), dict(result="ok", data={**self.updated, **overrides}))

    def test_valid_offline_evidence_never_claims_connection_or_authentication(self):
        observed = checker.verify(self.stage, self.evidence)
        self.assertTrue(observed["offline_evidence_consistent"])
        self.assertFalse(observed["real_supervisor_connected_by_this_tool"])
        self.assertTrue(observed["provenance_attested_not_authenticated"])

    def test_new_app_is_not_an_upgrade(self):
        self.phase("updated", slug="local_other")
        with self.assertRaisesRegex(ValueError, "wrong app identity"):
            checker.verify(self.stage, self.evidence)

    def test_wrong_image_different_records_or_unverified_restore_are_blockers(self):
        for key, value in (("rollback_image_sha256", "9"*64), ("rollback_record_sha256", "9"*64),
                           ("backup_restored_in_old_app_before_update", False)):
            with self.subTest(key=key):
                write(self.evidence / "rehearsal.json", {**self.rec, key: value})
                with self.assertRaises(ValueError):
                    checker.verify(self.stage, self.evidence)

    def test_missing_ltm_backup_even_if_another_archive_exists(self):
        (self.evidence / "ltm-beta10.zip").rename(self.evidence / "supervisor-backup.tar")
        with self.assertRaisesRegex(ValueError, "LTM app ZIP"):
            checker.verify(self.stage, self.evidence)

    def test_changed_stage_fails_before_interpreting_supervisor_evidence(self):
        (self.stage / "test-input").write_bytes(b"other candidate")
        with self.assertRaisesRegex(ValueError, "Staged bytes"):
            checker.verify(self.stage, self.evidence)

    def test_published_host_port_is_a_failure(self):
        self.phase("updated", network={"8788/tcp": 8788})
        with self.assertRaisesRegex(ValueError, "host ports"):
            checker.verify(self.stage, self.evidence)
