# Reserved HAOS package boundary

A06 intentionally provides no config.yaml, Dockerfile, image, port mapping or
Supervisor integration. This directory is not an installable HAOS app.
A61/43-48 must establish a separate explicit build allowlist for portal and the
necessary shared contracts, a nonprivileged runtime, private mounts, guarded
restore and listener isolation. No Desktop/HA access, credentials or fixtures
belong in a production image. No release or real-data operation is approved.
