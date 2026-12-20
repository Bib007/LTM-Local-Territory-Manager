# Staged local Portal app (private fictional Beta 1)

The independent local app slug is `ltm_portal_fixture_beta1`, intended to
sit beside, not replace, the isolated Desktop/server Beta app on the
existing Home Assistant Supervisor. No public repository, store URL,
release or user installation is included here.

Build a local Supervisor app folder with
`python -m scripts.stage_haos_portal_app --private-fictional --bundle <same-commit-content.mjs>`.
It emits a real `config.json` and Docker build context from the exact
committed Portal source archive, labeled revision and Chromium bundle.
It declares amd64 and aarch64, manual-only boot, no Ingress, no published
ports, no host network and no Supervisor role. The per-app
`app_config` mapping is read-only and contains only optional separately
provisioned fictional TLS inputs, not application data. No certificate,
key, session, database or ready-to-use invitation is shipped.

Default `disabled` exits without binding a socket. Only the explicit
`fictional_auth_loopback` profile, together with the exact canonical
`https://ltm-portal-fixture.test:<non-default port>` origin and a matching
disposable leaf/key and separate trust root in `/config/fictional-trust`,
can start the existing sign-in flow. The runtime verifies these before
serving from the exact container-local loopback socket. It leaves the
invitation and pinned launch context only in a local mode-0600 volatile
handoff, without serving or logging them; the original short proof window
bounds the run and its temporary state is discarded. AF_INET guards,
A05 D19 quarantine and protected content gates are unchanged. H44
checks disabled, invalid/unprovisioned, and real provisioned HTTPS
startup from the staged image without mapped ports. That is not a
passkey claim; the companion Chromium job exercises virtual registration.

No browser on the LAN or iPhone can use this container-only socket yet.
Before presenting an Add-on Store test link as usable, approve and
implement the device-reachable separate trusted Portal origin and the
persistent guarded Portal owner under the existing independent witness
rules. Do not mount login under Supervisor Ingress, assume HA origin
equals Portal's RP, or add a wildcard listener to get around this gate.
The two apps stay separate; the eventual private test should not depend
on a Mac, third appliance or changes to the normal HA installation.
