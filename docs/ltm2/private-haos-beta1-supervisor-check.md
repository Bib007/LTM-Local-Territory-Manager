# Private HAOS Desktop Beta 1 — Supervisor upgrade and rollback

**Not performed yet. Do not follow on Tobias's existing Home Assistant.**
This protocol is restricted to freshly created, disposable HAOS VMs
with fictional data, no production accounts, and an isolated network.
Repeat separately on amd64 and aarch64. The Dot Cloud worker has no
Supervisor, Docker socket, QEMU or KVM device. A hosted Docker smoke does
not substitute for this run.

Frozen baseline: published `188bc0d6fe06d0f57c3c76773da1f2433ae828c5`,
`1.16.0-beta.10`. Candidate: `758afd7624f900f7bc08dfaaf5b908570cbbf150`
from PR #382, private staged `2.0.0-beta.1`.

## Operator procedure on the test infrastructure

1. **Prepare the two source trees outside the VM.** Export the historical
   tracked `distrikt/` from the exact published Beta branch. Build the
   candidate with `scripts/stage_private_haos_beta10_upgrade.py
   --private-fictional --commit <candidate> --output <stage>`. Record the
   exact old build image ID and candidate source manifest digest. Do not
   add a public or private Git repo to anyone's ordinary Home Assistant.
2. **Install only the old local app once** on the disposable VM. Place the
   historical app in the VM's local app directory as `distrikt/`, reload
   the Store, and install Supervisor ID `local_distrikt_beta` from Local
   Apps. Keep protected/manual and no forwarding outside the disposable
   network. Save `host.json` from `ha info --raw-json`. Start the old
   app, log in with the fictitious Beta password, create one synthetic
   card, publisher, active loan and IB record. Export the **LTM
   application backup** before stopping the app. Save it as
   `ltm-beta10.zip`. Record the record digest and verify a restore from
   this ZIP with the exact old code in a separate disposable profile.
   A Supervisor backup alone does not count: Beta 10 excludes all
   its data via `backup_exclude: ["*"]`. Save `baseline.json` with
   `ha addons info local_distrikt_beta --raw-json`.
3. **Stop the VM app and protect the old data.** From the disposable VM
   console or its offline disk snapshot (not a privileged product app),
   capture a cold copy and digest of its app-owned data, old options,
   and exact old image. Keep the copy outside the VM being updated.
   Confirm the old source remains untouched, the tested LTM ZIP still
   matches its recorded digest, and the original app is stopped. The
   fictional stage refuses startup until its [one-shot
   receipt contract](private-haos-beta10-upgrade-rehearsal.md) is prepared
   from the independently verified fake data. Prepare the receipt and
   the backed-up copy specifically for this test volume with UID/GID
   10002:10002 and private modes; never provision them into a real
   installed app. Preserve the same Supervisor app data volume while
   swapping only the source and confirmed synthetic inputs.
4. **Update, do not install a second app.** Replace only `distrikt/` in
   Local Apps with the staged candidate from #382. Reload the Store.
   Save `offered.json` from app info: installed Beta 10, latest Beta 1,
   real update available, same slug, currently stopped. Use the update
   operation, not uninstall/install. Confirm one Supervisor app ID and
   no published host port, HA API, automatic startup or full privileges.
   Start intentionally. Verify the one-shot candidate log
   `fictional_beta10_upgrade_listening` and check its HTTP using **only**
   the app container's own loopback on the isolated VM, never by
   enabling privileged access or a published port. Observe old Beta
   login and fake records, and Portal unavailable. Save
   `updated.json` after the start. If this fails, keep the exact fresh
   log and stop; never relax the gate.
5. **Rollback on a second disposable fresh volume.** Stop the
   candidate. Recover the exact old app image and original local app
   files back onto an isolated VM with the same local slug. Restore the
   old sidecars only from the cold old copy, and use the independent
   record ZIP to recover the same LTM records. Do not point old code at
   an updated or guarded candidate profile. Observe the prior login,
   confirm the record digests match and the rollback image ID matches
   old exactly; collect `rollback.json`. Remove/discard disposable
   VMs after evidence verification.
6. **Check only fictional evidence.** App info may contain test
   passwords under `data.options`. Strip `options` from each captured
   JSON before transferring; do not capture authorization headers or any
   personal data. Record in `rehearsal.json`: `fictional_only`,
   `disposable_vm`, `architecture`, `stage_index_sha256`,
   `app_backup_sha256`, `cold_before_sha256`,
   `baseline_record_sha256`, `rollback_record_sha256`,
   `old_image_sha256`, `updated_image_sha256`, `rollback_image_sha256`
   (64 lowercase hex characters, no prefix),
   `backup_restored_in_old_app_before_update`,
   `cold_copy_verified_before_update`, `same_volume_across_update`,
   `rollback_used_fresh_volume`, and `candidate_start_log_seen`.
   Inspect the source of each observation, then run:

   ```sh
   python3 scripts/check_haos_beta1_supervisor_rehearsal.py --private-fictional \
     --stage <stage> --evidence <evidence-directory>
   ```

The checker's result measures evidence consistency, not live authenticity.
It cannot prove a real run without trustworthy VM captures. Even success
only attests that the same **local** repository ID and slug upgraded on
that architecture. It does not show the user's existing remote Store
repository is release-ready, can be upgraded with real data, supports
ordinary production restart, or can activate Portal.

Primary references: [HA app operations](https://contributors.home-assistant.io/apps/supervisor-api/apps/),
[Store reload/update](https://contributors.home-assistant.io/apps/supervisor-api/store/),
[HA CLI JSON output](https://github.com/home-assistant/cli/blob/main/README.md).

For example, filter observations on the isolated console (or in the
runner's capture process) before storing the JSON:

```sh
ha addons info local_distrikt_beta --raw-json |
  jq '{result,data:(.data | {slug,repository,version,version_latest,update_available,state,boot,host_network,full_access,hassio_api,protected,network,homeassistant_api})}' > baseline.json
ha info --raw-json |
  jq '{result,data:(.data | {hassos,supervisor,docker})}' > host.json
```

Use the same app-info filter for the other three phases. Keep the ZIP
with the evidence in protected scratch storage; it must contain only
fixture data. The stage and evidence checker do not supply a VM runner
or an installation token.
