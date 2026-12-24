"""Build an unpublished in-place update for the existing HAOS Portal preview."""
import argparse
from hashlib import sha256
import json
import os
from pathlib import Path
import tempfile

from scripts import stage_haos_preview as preview
from scripts.stage_ltm2_candidate import CI_FIXTURE_FILES, V2_EXTRA, members

VERSION = "0.1.2"
SLUG = "ltm_portal_fixture_preview"
BUNDLE_LIMIT = 2_000_000
PUBLIC_VERSION = "0.1.4"
PAIRED_VERSION = "0.1.6"
PUBLIC_BASE = "27da3ae7e89c2cfdc64ac6f8c4e764ee80eaa620"
PUBLIC_SOURCE = "https://github.com/Bib007/LTM-Local-Territory-Manager#portal-haos-preview"
PUBLIC_FILES = ("portal/container/haos_public_beta_tunnel.py", "scripts/ltm2_public_beta_login.py")
# Upstream release asset checksums, not a mutable "latest" image:
# https://github.com/cloudflare/cloudflared/releases/tag/2026.12.2
CLOUDFLARED_DOCKER = r"""
ARG TARGETARCH
RUN set -eu; \
    case "$TARGETARCH" in \
      amd64) sha=758796d8fdea3c095a6899865e50a7a80b99d12d63a6e0e881ac14dcb1da51c2 ;; \
      arm64) sha=4dcab96c353485a9b7f3919c2762f2875560553469460c821a696b6f16e2d947 ;; \
      *) exit 2 ;; \
    esac; \
    python -c 'from sys import argv; from urllib.request import urlretrieve; urlretrieve(argv[1], argv[2])' \
      "https://github.com/cloudflare/cloudflared/releases/download/2026.12.2/cloudflared-linux-$TARGETARCH" \
      /usr/local/bin/cloudflared; \
    echo "$sha  /usr/local/bin/cloudflared" | sha256sum -c -; \
    chmod 0755 /usr/local/bin/cloudflared; \
    cloudflared --version
ENV LTM_PUBLIC_BETA_PREVIEW=1
"""
LAUNCHER_FILES = (
    "portal/container/haos_device_preview.py",
    "scripts/ltm2_private_device_login.py",
    "scripts/preflight_ltm2_private_https.py",
)


def stage(bundle, *, expected_revision, expected_bundle_sha256, output_parent=None, public_tunnel=False, paired_connection=False, ci_local_peer=False, ci_owned_login=False, ci_owned_cards=False):
    if ci_local_peer and not (paired_connection and os.environ.get("GITHUB_ACTIONS") == "true"
            and os.environ.get("RUNNER_ENVIRONMENT") == "github-hosted"
            and os.environ.get("GITHUB_HEAD_REF") == "feature/ltm2-g41-fictional-pair-marker"):
        raise ValueError("Local peer names are for the isolated Supervisor CI only.")
    if ci_owned_cards and not ci_owned_login:
        raise ValueError("The isolated cards variant requires the owned login image.")
    if ci_owned_login and not (paired_connection and not ci_local_peer
            and os.environ.get("GITHUB_ACTIONS") == "true"
            and os.environ.get("RUNNER_ENVIRONMENT") == "github-hosted"
            and os.environ.get("GITHUB_HEAD_REF") == "feature/ltm2-haos-congregation-beta"):
        raise ValueError("The owned login image is only for the isolated paired Supervisor CI.")
    revision = preview.git("rev-parse", "HEAD").decode("ascii").strip()
    if revision != expected_revision:
        raise ValueError("The source checkout must match the pinned commit")
    with Path(bundle).open("rb") as source:
        payload = source.read(BUNDLE_LIMIT + 1)
    if not 1 <= len(payload) <= BUNDLE_LIMIT or sha256(payload).hexdigest() != expected_bundle_sha256:
        raise ValueError("Provide the matching browser bundle from the exact source")
    version = PAIRED_VERSION if paired_connection else PUBLIC_VERSION if public_tunnel else VERSION
    if paired_connection and not public_tunnel:
        raise ValueError("The paired connection candidate requires the existing beta Portal identity")
    top = LAUNCHER_FILES + (PUBLIC_FILES if public_tunnel else ()) + ((V2_EXTRA + ("scripts/ltm2_haos_paired_receiver.py",)) if paired_connection else ())
    if ci_owned_login:
        top += ("scripts/ltm2_owned_card_fixture.py",)
    prefixes = ("portal/", "scripts/", "shared/contracts/") + (("distrikt/app/",) if paired_connection else ())
    paths = [path for path in members(revision, top=top) if path.startswith(prefixes)]
    with tempfile.TemporaryDirectory(prefix="ltm-haos-device-work-", dir=output_parent) as work:
        app = preview.stage(output_parent=work)
        manifest = json.loads((app / "config.json").read_text())
        if (manifest["slug"] != SLUG or manifest["version"] != "0.1.1" or not manifest["ingress"]
                or manifest["ingress_port"] != 8099 or manifest["options"] or manifest["schema"]
                or {"ports", "host_network", "map", "privileged", "full_access"} & manifest.keys()):
            raise ValueError("The unchanged preview identity and manifest are required")
        manifest.update(version=version, host_network=False,
                        description="Fiktiv Portal-prøve. Privat enhedslogin er slået fra som standard.",
                        ports={"8443/tcp": None}, ports_description={"8443/tcp": "Privat HTTPS til fiktiv Portal-login"},
                        map=[{"type": "app_config", "read_only": False}],
                        options={"private_device_login": False}, schema={"private_device_login": "bool"})
        if public_tunnel:
            manifest["options"]["public_beta_login"] = False
            manifest["schema"]["public_beta_login"] = "bool"
            manifest["description"] = "Fiktiv Portal-prøve. Beta-login og tunnel er slået fra som standard."
        if paired_connection:
            # Compare the complete reviewed installed manifest, not just its
            # name. A same-version image would never show as an update.
            predecessor = json.loads(preview.git("show", f"{PUBLIC_BASE}:{SLUG}/config.json"))
            if predecessor != dict(manifest, version=PUBLIC_VERSION):
                raise ValueError("The published Portal app identity or Supervisor options changed")
            repository = preview.git("show", f"{PUBLIC_BASE}:repository.yaml")
            manifest["options"]["congregation_peer_transport"] = False
            manifest["schema"]["congregation_peer_transport"] = "bool"
            manifest["options"]["paired_local_origin"] = False
            manifest["schema"]["paired_local_origin"] = "bool"
            manifest["schema"].update(peer_fingerprint="str?", version_origin="str?", version_token="password?",
                                      card_version_token="password?")
        for path in paths:
            target = app / path
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(preview.git("show", f"{revision}:{path}"))
        (app / "config.json").write_text(json.dumps(manifest, indent=2, ensure_ascii=False) + "\n")
        (app / "content.mjs").write_bytes(payload)
        docker = (app / "Dockerfile").read_text().replace('io.hass.version="0.1.1"', f'io.hass.version="{version}"')
        (app / "Dockerfile").write_text(docker.rstrip() + """
COPY scripts/ scripts/
COPY shared/ shared/
COPY content.mjs /opt/ltm/content.mjs
ENV LTM_PRIVATE_DEVICE_PREVIEW=1
""" + (CLOUDFLARED_DOCKER if public_tunnel else "") + ("""
COPY distrikt/app/ distrikt/app/
ENV PYTHONPATH=/opt/ltm:/opt/ltm/distrikt/app LTM_PRIVATE_PAIR_CANDIDATE=1
""" if paired_connection else "") + ("COPY ci-local-peer " + " ".join(CI_FIXTURE_FILES) + " ./\n" if ci_local_peer else "")
            + ("COPY ci-owned-login ./\n" if ci_owned_login else "")
            + ("COPY ci-owned-cards ./\n" if ci_owned_cards else ""))
        if ci_local_peer:
            (app / "ci-local-peer").write_text("private CI identities only\n", encoding="ascii")
            for file in CI_FIXTURE_FILES:
                (app / file).write_bytes(preview.git("show", f"{revision}:tests/integration/{file}"))
        if ci_owned_login:
            (app / "ci-owned-login").write_bytes(b"isolated owned login only\n")
        if ci_owned_cards:
            (app / "ci-owned-cards").write_bytes(b"isolated owned cards only\n")
        (app / "stage.json").write_text(json.dumps({
            "source_revision": revision, "browser_bundle_sha256": expected_bundle_sha256,
            "app_slug": SLUG, "version": version, "fictional_only": True, "publishable": False,
            "private_login_default": False, "host_port_default": None,
            **({"paired_probe_only": not ci_owned_login, "paired_writes_default": False,
                "store_source": PUBLIC_SOURCE, "previous_revision": PUBLIC_BASE,
                "previous_version": PUBLIC_VERSION, "supervisor_install_verified": False} if paired_connection else {}),
            **({"isolated_owned_login": True} if ci_owned_login else {}),
            **({"public_tunnel_default": False, "connector_version": "2026.12.2"} if public_tunnel else {}),
        }, indent=2) + "\n")
        parent = Path(tempfile.mkdtemp(prefix="ltm-haos-device-preview-", dir=output_parent))
        final = parent / SLUG
        app.rename(final)
        if paired_connection:
            (parent / "repository.yaml").write_bytes(repository)
        return final


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--private-fictional", action="store_true", required=True)
    parser.add_argument("--bundle", type=Path, required=True)
    parser.add_argument("--public-tunnel", action="store_true",
                        help="Stage the disabled-by-default fictional public tunnel option")
    parser.add_argument("--paired-connection", action="store_true",
                        help="Stage the local, provisioned, read-only peer check; never publish")
    parser.add_argument("--ci-local-peer", action="store_true")
    parser.add_argument("--ci-owned-login", action="store_true")
    parser.add_argument("--ci-owned-cards", action="store_true")
    parser.add_argument("--expected-revision", required=True)
    parser.add_argument("--expected-bundle-sha256", required=True)
    args = vars(parser.parse_args())
    args.pop("private_fictional")
    print(stage(**args))
