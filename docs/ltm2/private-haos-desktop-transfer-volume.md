# Private Desktop source and image transport

This is only offline **transport** into a disposable HAOS guest.
It does not load Docker images, install or update an app, alter existing
HAOS profiles, approve an update, or perform the [Supervisor upgrade
rehearsal](private-haos-beta1-supervisor-check.md).

The tool reconstructs two immutable program trees: the published Beta 10
`188bc0d6fe06d0f57c3c76773da1f2433ae828c5` and staged Desktop candidate
`758afd7624f900f7bc08dfaaf5b908570cbbf150` (#382). It consumes no
loose checkout files or runtime profile input. The staging inputs must
exist as these exact local Git objects. Use an existing verified
`mke2fs` from e2fsprogs; there is no package installation step.

```sh
python3 scripts/stage_private_haos_desktop_transfer.py --private-fictional \
  --arch amd64 --output NEW_TRANSFER_DIRECTORY
(cd NEW_TRANSFER_DIRECTORY && sha256sum -c transfer.ext2.sha256)
```

For a separate ARM rehearsal, use `--arch aarch64`; OCI architecture is
then `arm64`. Optional images can be supplied as single-image,
single-tag, uncompressed `docker image save` archives from a clean
synthetic build with explicit `--docker ROLE SHA256 TAG PATH`.
Recognized roles are `supervisor-builder`, `beta10-base`,
`candidate-base`, `beta10-app`, and `candidate-app`. Publish none.
Do not pass archives from live Docker hosts or containing real data,
build credentials, bind mounts, or private repository credentials.
Every optional archive is at most 2 GiB and aggregate file payload at
most 4 GiB; allow extra scratch for the ext2 build. The stager rejects
an existing destination, symlinks, archive escapes and non-regular
entries. It checks each archive's exact file digest, single expected tag
and Linux architecture before recording the Docker config digest.
Nested Docker layer content is not interpreted; only import archives
built in the authorized fictional environment.

On the disposable VM host, verify the **outer** image checksum before
attaching. Prefer an unmounted staging image and a second virtio SCSI
drive marked `format=raw,readonly=on`; for a QEMU argument list with the
existing virtio SCSI controller add:

```text
-drive file=PATH_TO_TRANSFER_EXT2,format=raw,if=none,id=ltm_transfer,readonly=on
-device scsi-hd,drive=ltm_transfer
```

Do not boot from this drive. In the **disposable HAOS guest only**, identify
the new device by label `LTM2FICT` and mount it with
`ro,nodev,nosuid,noexec` at a fresh mountpoint. From that directory verify
`sha256sum -c SHA256SUMS` before using any input. The transfer index and
outer checksum cover different layers. No script in this change mounts a
drive, invokes guest commands, tries a host Docker socket or overwrites
existing data. Store copies must be staged in the real guest's own Local
Apps path under the same test app slug, not executed from the disk.

## What must be built and pinned separately

A [verified HAOS Full Image](https://github.com/home-assistant/operating-system-full-images#verify-downloads)
is a separate boot disk and contains no LTM package. For no-network
app builds, first observe the guest's Docker engine version and pin the
matching Supervisor app builder `<version>-cli` image and each architecture's
exact base. The legacy Beta 10 Dockerfile additionally needs Alpine
APK runtime/OCR dependencies and, when enabled, Overture's Python wheels.
A prebuilt exact historical image tests rollback; its cached existence
does not prove Supervisor can rebuild Beta 10 offline. The #382 private
candidate has its own pinned Python slim base. [Supervisor's app
builder](https://github.com/home-assistant/supervisor/blob/main/supervisor/docker/app.py#L3518-L3609)
uses a local build for local source; a registry `image:` declaration uses
the pull path. Do not silently substitute an imported image for a proven
Supervisor build/install/update. An explicit local-only import of a
verified archive can still serve as a separate test, but never changes
these readiness claims.

Keep the separately verified LTM Beta 10 record backup and cold guest data
outside this transfer image; the historical manifest excludes all app data
from a normal Supervisor backup. No Portal branch or runtime is transported
by this Desktop-specific stage.
