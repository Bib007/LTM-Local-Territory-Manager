"""Build an unpublished in-place update for the existing HAOS Portal preview."""
import argparse
from hashlib import sha256
import json
from pathlib import Path
import tempfile

from scripts import stage_haos_preview as preview
from scripts.stage_ltm2_candidate import members

VERSION = "0.1.2"
SLUG = "ltm_portal_fixture_preview"
BUNDLE_LIMIT = 2_000_000
LAUNCHER_FILES = (
    "portal/container/haos_device_preview.py",
    "scripts/ltm2_private_device_login.py",
    "scripts/preflight_ltm2_private_https.py",
)


def stage(bundle, *, expected_revision, expected_bundle_sha256, output_parent=None):
    revision = preview.git("rev-parse", "HEAD").decode("ascii").strip()
    if revision != expected_revision:
        raise ValueError("The source checkout must match the pinned commit")
    with Path(bundle).open("rb") as source:
        payload = source.read(BUNDLE_LIMIT + 1)
    if not 1 <= len(payload) <= BUNDLE_LIMIT or sha256(payload).hexdigest() != expected_bundle_sha256:
        raise ValueError("Provide the matching browser bundle from the exact source")
    paths = [path for path in members(revision, top=LAUNCHER_FILES)
             if path.startswith(("portal/", "scripts/", "shared/contracts/"))]
    with tempfile.TemporaryDirectory(prefix="ltm-haos-device-work-", dir=output_parent) as work:
        app = preview.stage(output_parent=work)
        manifest = json.loads((app / "config.json").read_text())
        if (manifest["slug"] != SLUG or manifest["version"] != "0.1.1" or not manifest["ingress"]
                or manifest["ingress_port"] != 8099 or manifest["options"] or manifest["schema"]
                or {"ports", "host_network", "map", "privileged", "full_access"} & manifest.keys()):
            raise ValueError("The unchanged preview identity and manifest are required")
        manifest.update(version=VERSION, host_network=False,
                        description="Fiktiv Portal-prøve. Privat enhedslogin er slået fra som standard.",
                        ports={"8443/tcp": None}, ports_description={"8443/tcp": "Privat HTTPS til fiktiv Portal-login"},
                        map=[{"type": "app_config", "read_only": False}],
                        options={"private_device_login": False}, schema={"private_device_login": "bool"})
        for path in paths:
            target = app / path
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(preview.git("show", f"{revision}:{path}"))
        (app / "config.json").write_text(json.dumps(manifest, indent=2, ensure_ascii=False) + "\n")
        (app / "content.mjs").write_bytes(payload)
        docker = (app / "Dockerfile").read_text().replace('io.hass.version="0.1.1"', f'io.hass.version="{VERSION}"')
        (app / "Dockerfile").write_text(docker.rstrip() + """
COPY scripts/ scripts/
COPY shared/ shared/
COPY content.mjs /opt/ltm/content.mjs
ENV LTM_PRIVATE_DEVICE_PREVIEW=1
""")
        (app / "stage.json").write_text(json.dumps({
            "source_revision": revision, "browser_bundle_sha256": expected_bundle_sha256,
            "app_slug": SLUG, "version": VERSION, "fictional_only": True, "publishable": False,
            "private_login_default": False, "host_port_default": None,
        }, indent=2) + "\n")
        parent = Path(tempfile.mkdtemp(prefix="ltm-haos-device-preview-", dir=output_parent))
        final = parent / SLUG
        app.rename(final)
        return final


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--private-fictional", action="store_true", required=True)
    parser.add_argument("--bundle", type=Path, required=True)
    parser.add_argument("--expected-revision", required=True)
    parser.add_argument("--expected-bundle-sha256", required=True)
    args = vars(parser.parse_args())
    args.pop("private_fictional")
    print(stage(**args))
