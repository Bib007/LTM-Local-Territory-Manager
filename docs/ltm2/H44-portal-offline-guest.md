# Offline Portal Supervisor local-build capsule

Target only a disposable amd64 HAOS guest with no NIC, not an installed
normal HAOS. This preserves the existing private, manual-only,
default-disabled Portal app configuration. A build/install test does not
exercise login, change device trust, expose a port, enable D19, or grant
the app access to a Docker socket.

## Why ordinary local staging cannot be assumed offline

Supervisor discovers the local app directory as local_ltm_portal_fixture_beta1
and selects a local build when there is no image field.
Its Docker builder invokes BuildKit with --pull; copying just the pinned
Python base image or a wheelhouse is not sufficient. The ordinary
Dockerfile also runs APT for OpenSSL and pip for wheels.
[Local app lifecycle](https://contributors.home-assistant.io/apps/how-apps-work/)
and [Supervisor build command](https://github.com/home-assistant/supervisor/blob/main/supervisor/apps/build.py).

The offline capsule instead wraps the exact prebuilt, stopped-container
filesystem with FROM scratch and ADD rootfs.tar /. No image reference,
RUN, Dockerfile frontend pull, APT or pip remains in the guest build.
Its source tree, JS bundle and entry point are preserved. The guest still
needs the exact amd64 Docker CLI builder image Supervisor selects
(docker:<guest Docker major.minor.patch>-cli, using the default Docker Hub
short name if that matches the actual Supervisor). Read the exact version
from the isolated guest before choosing a builder archive. Supervisor
and its dependencies have their own startup/job gates; a no-NIC VM can
still block store refresh or install for a separate reason. Do not override
health, network or job conditions. [Supervisor builder selection](https://github.com/home-assistant/supervisor/blob/main/supervisor/docker/app.py).

## Author on an approved private Docker builder

Use the exact task checkout (initial target #384 head
ad67cfb78d1dc9d62ae0f26135619dbc080710ae), exact frontend bundle and
the existing Supervisor-format local staging command. The new packaging
script may be called externally with the task checkout as working source
rather than modifying that revision. The standard H44 Docker step has the
correct image and stage available together. In that same scoped build,
after its revision-label check, for example:

    image=ltm-haos-portal-app:ci
    docker image inspect "$image" > "$RUNNER_TEMP/portal-image-inspect.json"
    image_id=$(docker image inspect --format '{{.Id}}' "$image")
    cid=$(docker create --network none "$image")
    docker export --output "$RUNNER_TEMP/portal-rootfs.tar" "$cid"
    docker rm "$cid"
    sha256sum "$RUNNER_TEMP/portal-rootfs.tar"

Do not start the authoring container, inject an options override, mount
app data, or pipe Docker credentials into the exporter. Export is distinct
from Docker save/load: [Docker export documentation](https://docs.docker.com/reference/cli/docker/container/export/).
Only the final offline capsule travels to the VM, not Docker inspect
JSON, authoring config, caches, tokens, browser profile or generated trust.
No registry login is needed for the eventual offline guest build.

Record revision SHA, Docker image config ID and rootfs SHA-256 separately
from trusted authoring output. A checksum supplied with the tar alone
does not authenticate it. Have the transport recipient pin these independently
(e.g. via the approved private execution/checkpoint channel). Then run
the stager with --private-fictional, --app-stage, --rootfs, --inspect,
--expected-revision, --expected-image-id and --expected-rootfs-sha.
It recreates the allowlisted committed source archive, verifies its
contents and bundle inside the flattened export, checks the exact
runtime config and refuses unauthenticated/mismatched hashes, discovered
extra app payload, data or credentials. Verify the SHA-256 of offline.json
as well as its named files after transport.

An existing public-repository Actions run can perform the build and
print commit/image/hash evidence, but an uploaded Actions artifact
from a public repo is not a private transfer mechanism. Use only a
separately approved private builder/artifact or direct scratch-workspace
handoff for the bytes. Do not upload a release or app store repo.

## Guest acceptance sequence (not yet run)

1. Record HAOS, Supervisor, Docker engine and architecture from the
   actual disposable guest CLI. Verify the NIC is absent and guest data
   belongs to the disposable VM. Verify approved transfer hashes.
2. If the matching builder image is missing, load only its independently
   pinned amd64 Docker archive through the disposable guest console.
   Confirm the loaded tag and image config ID. Loading an image is
   not detecting, installing or running the Portal app.
3. Put the exact staged app folder, not the original online Dockerfile,
   into the guest's documented local_apps directory. Use the supported
   Supervisor store reload and app info commands exposed by that guest's
   CLI (inspect the actual help first). Record the detected local slug
   and manifest version, then request normal Supervisor install. Record
   real build and install logs; don't substitute manual docker run.
4. Ask Supervisor to start the unchanged default-disabled app once.
   Capture its exact generated local image revision and the explicit
   disabled/no-listener message. Exit without enabling Portal. On any
   offline gate or builder error, preserve the error and stop rather
   than enabling an interface, privileged socket or alternative path.

A standard build test with synthetic rootfs archives only proves
verification and staging logic, not the real image, discovery or
installation. If the authoring Docker image or guest builder bytes are
missing, those are the exact inputs still required.
