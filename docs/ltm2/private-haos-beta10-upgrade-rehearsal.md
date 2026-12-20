# Existing HAOS Beta track → private LTM 2.0 Beta 1

This is a fictional rehearsal, not a released upgrade, Store repository
installation, or authorization to mutate a real HAOS installation. The
private Desktop proof slug from #380 is disposable and must not become a
third day-to-day Desktop app.

## Exact starting point

The existing [published Beta tree](https://github.com/Bib007/LTM-Local-Territory-Manager/tree/188bc0d6fe06d0f57c3c76773da1f2433ae828c5)
is `1.16.0-beta.10`. The Store repository is the existing
`https://github.com/Bib007/LTM-Local-Territory-Manager#beta`, with app
folder `distrikt`, slug `distrikt_beta`, manual boot, and app-local
`/data/distrikt-beta` (current port 8788). Any eventual upgrade must keep
the current Supervisor repository identity and app slug, and test that
Supervisor recognizes an update rather than another app. Do not change
Stable (`distrikt`, its own app volume). The eventual Portal client is a
separate new HAOS application.

**A Supervisor-only backup is not enough:** the [Beta 10 manifest](https://github.com/Bib007/LTM-Local-Territory-Manager/blob/188bc0d6fe06d0f57c3c76773da1f2433ae828c5/distrikt/config.yaml)
declares `backup_exclude: ["*"]`. The old app's own ZIP is a *record*
backup, not a credentials/settings-sidecar or Docker-image backup. Do not
send a real snapshot to GitHub, Drive, chats or other outside services.

## Reproduce the offline proof

Make the exact Beta Git object available without checking out or changing
the working branch (use the normal verified upstream):

```sh
git fetch --no-tags https://github.com/Bib007/LTM-Local-Territory-Manager.git 188bc0d6fe06d0f57c3c76773da1f2433ae828c5
python3 scripts/rehearse_haos_beta10_upgrade.py --private-fictional
```

The test seeds a district, publisher, active loan and IB record with the
exact old code, exports an app backup, rejects absent/wrong/unsupported
backup input, imports it into a fresh 2.0 local Store and reopens it,
then separately opens/reopens a cold synthetic copy in 2.0. Finally it
restores the original app backup in an isolated 1.16 Store and checks the
original data digest. It verifies source files are unchanged and Portal
remains off. It does not show real profile login, service migration,
guarded backup, availability of old images after an update, or physical
Supervisor success.

## Gates for a future real release

1. Preserve the existing repository+slug; stage and rehearse the real
   add-on update on a disposable Supervisor using a synthetic Beta 10
   install first. Verify both architectures supported by Beta 10.
2. Before any conversion, stop the test app to preserve a consistent cold
   copy of its app-owned data (including sidecars); separately produce the
   app's record ZIP before shutdown, retain both locally under appropriate
   access control, and record their digests. Verify a restore to a fresh
   copy. Reject unsupported source version/schema, incomplete backup, or
   a running source; do not silently initialize or migrate in place.
3. Prove the existing settings route and log-in, startup without Portal,
   and old-version rollback with a known local Beta 10 image and restored
   data. Rollback never points the old binary at a 2.0-mutated profile.
   Only after this evidence and distinct authorization should an existing
   Beta installation be offered the real update.
4. Keep paired Portal activation and guarded backup/G41 as separate gates.
   This test works on the unpaired local data model and does not relax
   the existing no-guarded-restore rule.
