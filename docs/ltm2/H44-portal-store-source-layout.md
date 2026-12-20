# Unpublished Portal App Store source layout

This is staging only. No app repository, remote link, registry image,
release, user installation or live system is created. It is separate
from the current LTM Desktop Beta repository and slug, and does not
replace the existing local app staging or offline guest capsule.

Home Assistant's [repository guide](https://contributors.home-assistant.io/apps/guides/repository/)
and [app files reference](https://contributors.home-assistant.io/apps/reference/files/#repository)
allow repository.json at the Git root; only name is required. The
stager emits a Portal-only tree with one folder matching the app slug
ltm_portal_fixture_beta1. Its config.json is the exact developed manifest,
its Dockerfile is the existing local-build variant, and the archive
contains only committed allowlisted source; the browser bundle is
a separately pinned build input. No image, credentials, database,
CI workflow, Desktop app folder or app-store URL is shipped.

Build the browser bundle from the exact selected LTM commit with the
existing pinned frontend dependencies, then run:

    python -m scripts.stage_haos_portal_store_candidate --private-fictional \
      --bundle <same-commit-content.mjs> --expected-revision <full-commit> \
      --expected-bundle-sha256 <approved-sha256>

The output inventory lists content hashes and separates the exact
revision, committed source archive and browser build hash. The same
inputs produce byte-identical file contents. Test bundles used by
unit tests are stubs; for review, use an actual same-commit esbuild
bundle, not the stub. There is no git init, Git push, remote call or
publishing action in the stager.

## Local directory vs Store URL

A staged folder can be handed to the controlled guest install process;
only the individual app folder is appropriate for Supervisor local-app
discovery. Its local ID would be local_ltm_portal_fixture_beta1. The
Add-on Store repository field instead expects a Git URL the Supervisor
can clone, with repository metadata and the app folder published in
that Git location. A path, archive, revision, or the application's
HTTPS site is not such a link. The Git repository URL determines the
Supervisor ID prefix, so choose the final stable URL before adoption;
switching from local discovery or a different URL/branch yields a
different app identity and must not silently adopt existing app data.

## Hosting decision before a real link

The owner must explicitly choose **public source** or an approved
**restricted Git clone path** reachable by the intended Supervisor.
Public source would disclose the repository and code (not a running
Portal endpoint); it is not authorized by generating this layout.
Private Git must demonstrate a supported, scoped, read-only clone
method on that Supervisor first. Do not put credentials in the
repository URL, metadata, pull request, chat, logs or backup. If
neither path is approved, keep this local and supply no Add-on Store
link. Installing still requires a verified Supervisor candidate and
does not enable the dedicated phone origin, witness or sync.
