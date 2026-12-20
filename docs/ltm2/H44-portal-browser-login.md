# Dedicated private Portal browser login proof (fictional only)

This H44 proof uses the real staged Portal/B62 V2 login shell and the
existing disposable Desktop-backed invitation ceremony. Its server
accepts auth operations only; card, IB and sync operations are not
registered. Ordinary V2 fixture mode is unchanged. The application
accepts a separately supplied fictional certificate, key and CA through
an explicit, read-only input directory. The supplied leaf is checked
against the independently supplied root and the exact fixed synthetic RP,
`https://ltm-portal-fixture.test:<ephemeral port>`, before start.
The browser puts that CA in an isolated NSS database and restricts DNS
resolution to that single loopback RP. No operating-system trust or
global browser flags are changed. The launcher passes the invitation and
descriptor pin only in-process; CI prints no invitation or launch URL.

## Build and verification path

H44 builds the exact archive from the checked-out commit:
`python -m scripts.stage_haos_v2_runtime_probe --private-fictional --bundle <this-commit-browser-bundle>`.
Build its staged Dockerfile as the private runtime image. The CI-only
`portal/container/Dockerfile.haos-v2-browser-proof` installs the repo-pinned
Playwright browser over that image without replacing its source or bundle.
A networkless provision command makes temporary test trust; the networkless
browser command reads it from a read-only mount. Both Portal and Chromium
run within the same private container loopback. CI expects virtual WebAuthn
registration, sign-out, passkey re-login and another sign-out; it also checks
the wrong descriptor pin and rejects peer sync through the browser route.
No ports are mapped. This checks Chromium, not an actual telephone.

## What prevents a HAOS Store install and iPhone login

The staged output is intentionally a test runtime image, **not an
installable Supervisor repository**. The protected channel requires
`SyntheticInbox` with its exact disposable path, existing live
Desktop witness and fixed authenticated loopback RP. Startup must keep
those constraints until a separately reviewed persistent Portal owner is
introduced (its own HAOS data namespace, explicit restore policy and
separate verified authority). Packaging that runtime as an add-on
also requires an approved device-reachable dedicated HTTPS RP design:
trusted certificate, precise browser name and exposure policy, not a
generic hostname flag or an insecure IP fallback.

Desktop and Portal may share the same existing Supervisor as separate
apps. Its Ingress/control path uses the outer Home Assistant origin; it
does not create a dedicated Portal RP or validate LTM passkeys. The
new runtime does not mount authentication anywhere under Ingress.
Installing both app manifests, integrating separately authenticated
D20/D21 writers and verifying the independent witness stay separate from
the virtual sign-in proof. No public trust changes, host mappings, device
installation, release or change to D19 write admission.
