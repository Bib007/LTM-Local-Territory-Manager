"""Fake acceptance observations only; never contacts a HAOS host."""
from unittest import TestCase

from scripts import check_haos_beta1_delivery as gate


def sample():
    app = dict(slug="9e5a50d1_distrikt_beta", repository="9e5a50d1", version=gate.OLD,
               version_latest=gate.NEW, update_available=True, detached=False)
    return dict(
        scope="disposable-fictional-haos", supervisor_version="2026.12.0",
        repository=dict(source=gate.SOURCE, slug="9e5a50d1"), installed=dict(app),
        offered=dict(app, installed=True, available=True),
        pc_browser=dict(device="pc-browser", same_haos=True, second_desktop_app=False,
                        baseline=dict(app_id=app["slug"], version=gate.OLD, port=8788, fictional_login=True),
                        candidate=dict(app_id=app["slug"], version=gate.NEW, mode="retain", port=8788,
                                       network={"8788/tcp": 8788}, fictional_login=True,
                                       desktop_workspace_visible=True, private_only=True)),
        backups=dict(supervisor=dict(old_manifest_backup_exclude=["*"], relying_on_supervisor_for_app_data=False),
                     ltm_records_zip=dict(format="distrikt-backup", schema=1, source_version=gate.OLD,
                                          sha256="1"*64, restored_in_fresh_old_app_before_upgrade=True,
                                          original_records_sha256="2"*64, restored_records_sha256="2"*64),
                     cold_copy=dict(source_root="/data/distrikt-beta", source_version=gate.OLD,
                                    source_commit=gate.OLD_HEAD, app_stopped_before_copy=True,
                                    separate_volume=True, copy_sha256="3"*64, copy_verified=True,
                                    old_image_sha256="4"*64, rollback_image_sha256="4"*64,
                                    rollback_booted_on_new_copy=True)),
    )


class DeliveryTests(TestCase):
    def test_correct_fake_evidence_is_not_actual_release_or_install(self):
        seen = gate.verify(sample())
        self.assertEqual(seen["store_app_id"], "9e5a50d1_distrikt_beta")
        self.assertTrue(all(seen["checks"].values()))
        self.assertFalse(seen["actual_release_or_install_verified_by_tool"])

    def test_new_git_repo_local_slug_or_new_install_fail(self):
        for changed in ("https://github.com/Bib007/LTM-Local-Territory-Manager",
                        gate.SOURCE + "-new", "https://github.com/Bib007/Other#beta"):
            fake = sample()
            fake["repository"]["source"] = changed
            self.assertFalse(gate.verify(fake)["checks"]["canonical_store_update"])
        for diff in (dict(slug="local_distrikt_beta", repository="local"),
                     dict(installed=False), dict(update_available=False), dict(version=gate.NEW)):
            fake = sample()
            fake["offered"].update(diff)
            self.assertFalse(gate.verify(fake)["checks"]["canonical_store_update"])

    def test_offline_382_fails_pc_entry_separately_and_no_second_desktop(self):
        fake = sample()
        fake["pc_browser"]["candidate"].update(network={"8788/tcp": None}, port=None,
                                              fictional_login=False, desktop_workspace_visible=False)
        self.assertFalse(gate.verify(fake)["checks"]["private_pc_browser"])
        self.assertTrue(gate.verify(fake)["checks"]["canonical_store_update"])
        fake = sample()
        fake["pc_browser"]["second_desktop_app"] = True
        self.assertFalse(gate.verify(fake)["checks"]["private_pc_browser"])

    def test_replacement_requires_explicit_approval_docs_and_pc_verification(self):
        for omitted in (None, "owner_approved_replacement", "replacement_documented", "verified_from_pc"):
            fake = sample()
            candidate = fake["pc_browser"]["candidate"]
            candidate.update(mode="replacement", network={}, port=None, owner_approved_replacement=True,
                             replacement_documented=True, verified_from_pc=True)
            if omitted:
                candidate.pop(omitted)
            self.assertEqual(gate.verify(fake)["checks"]["private_pc_browser"], omitted is None)

    def test_three_backup_concepts_are_independent(self):
        for name, check in (
            ("supervisor", "supervisor_backup_limit_acknowledged"),
            ("ltm_records_zip", "ltm_record_export_verified"),
            ("cold_copy", "cold_copy_and_matching_old_image_rollback"),
        ):
            fake = sample()
            fake["backups"].pop(name)
            self.assertEqual(gate.verify(fake)["failed_checks"], [check])
        fake = sample()
        fake["backups"]["cold_copy"]["rollback_image_sha256"] = "0"*64
        self.assertFalse(gate.verify(fake)["checks"]["cold_copy_and_matching_old_image_rollback"])

    def test_real_environment_marker_refused(self):
        fake = sample()
        fake["scope"] = "existing-user-host"
        with self.assertRaises(ValueError):
            gate.verify(fake)
