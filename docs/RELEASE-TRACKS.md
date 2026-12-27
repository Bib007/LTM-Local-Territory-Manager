# Independent release tracks

**Versioning (mandatory for all releases):** [Unified Beta/Stable version policy](VERSIONERING.md). A Beta `X.Y.Z-beta.N` and its subsequent Stable `X.Y.Z` share the same base. The publishing scripts reject reused tags, mismatched released Beta source and missing Stable ancestry. Historic versions before Stable 1.12.35 are grandfathered; never rename their tags.

LTM has one source tree and one version number. A version may be released to
each of these tracks at different times:

1. Home Assistant
2. macOS app
3. macOS server
4. Windows app
5. Windows server

## LTM 2.0 owner HAOS Beta

For the isolated 2.0 major-version train, develop-2.0.0 is the integration source; see the [historical Beta 1 HAOS procedure](ltm2/BETA1-SCOPE.md). The existing Desktop and Portal HAOS channels keep their app identities. The manual 2.0 candidate preparation does not include Windows or Mac jobs and cannot publish; existing 1.x workflow rules and all Stable checks remain unchanged. Use the [owner HAOS Beta preflight and acceptance policy](../AGENTS.md#owner-haos-beta-preflight-and-acceptance) for later owner Betas. Do not use the legacy develop workflow to publish 2.0.

## Default Beta-to-Stable scope

When the owner says **"merge Beta to Stable"** without specifying exceptions, the
release candidate must contain **all completed and verified changes released on
Beta since the currently published Stable baseline**, not merely the latest Beta
feature or last pull request. Review the full Beta-to-Stable difference, Beta
release history and Danish/English changelogs; consolidate the user-facing
Stable release notes for the whole promoted set. Explicitly document unfinished
or deliberately excluded work; do not treat pending PRs as released Beta.
Only a narrower explicit owner request changes this default. A successful
merge alone is never permission to publish Stable packages. Retain the exact-
commit checks, independent track releases and Mac-server physical test gate.

After a Stable hotfix or Stable-only release, reconcile its functional fixes into `develop` and include them in the next numbered Beta update. Compare the real code, not just version strings, to avoid omitting corrections or reverting newer Beta features. Do not merge unfinished pull requests merely to fill a Beta release. The Beta release workflow and its validation remain the release gate.

No normal merge publishes anything. A maintainer must manually select one
track from the **Stable release tracks** workflow on the exact `main` commit.
That run requires the full common checks and only the selected track's own
platform checks. Therefore Home Assistant never waits for an available Mac or
Windows runner, and an unavailable desktop runner never blocks a Home
Assistant update.

## Package formats

Each Beta and each Stable Windows app track includes a versioned, self-contained
`LTM-Windows-vVERSION-Setup.exe` and its SHA-256 file. A Windows runner installs
it and checks the installed program before publication can proceed. ZIPs remain
available for portable use. The separate Windows server track uses a ZIP with
its private-network setup launcher. macOS ZIPs include `.command` launchers.

- **App** packages start local-only use directly and keep their data outside
  the extracted program folder.
- **Server** packages guide the user through a private LAN/VPN address and
  server password. They do not open a public listener.
- **Home Assistant** is a source package for the existing add-on repository.
  It is not copied into an active installation by hand.

Published packages have an adjacent SHA-256 file. ZIP packages also contain
an in-package `SHA256SUMS` manifest. Existing release assets are immutable:
a second upload with the same name fails instead of replacing a file.

## Before a later release

1. Keep the version, app configuration and Danish/English changelogs synchronized in the
   common source. `scripts/check_changelog.py` checks both languages and both Home Assistant copies.
2. Run the common checks on the precise `main` commit.
3. Run the selected track manually. Confirm its own platform result and
   publicly downloaded ZIP/checksum before reporting that track released.
4. For macOS, make a physical Apple Silicon launch/restart check before the
   first independent macOS publication. `macos-15-intel` remains the hosted
   Intel check only; it does not prove Apple Silicon behaviour.
5. For the Windows app, verify the released Setup.exe and its checksum as well as the ZIP.

## Dansk kort fortalt

Der er ét fælles versionsnummer, men fem pakker kan udkomme hver for sig.
Home Assistant behøver kun fælles prøver og sin egen HA-prøve. En udgivelse
af Windows-appen skal indeholde en Setup.exe, som er installeret og afprøvet i CI,
samt en ZIP-pakke til portabel brug. Mac har sit eget udgivelsesspor med ZIP
og særskilt verificering af DMG til Intel og Apple Silicon. Mac-serveren har
sin egen fysiske prøve på Apple Silicon med LAN/VPN og genstart.
