"""Generate a disconnected, unpublished Portal-only App Store source layout."""
import argparse
from hashlib import file_digest
import json
from pathlib import Path
import re
import shutil
import tempfile

from scripts import stage_haos_portal_app as portal_app
from scripts import stage_ltm2_candidate as candidate

SLUG = "ltm_portal_fixture_beta1"
REPOSITORY_NAME = "LTM Portal · privat Beta 1-prøve"
_STAGE_FILES = ("Dockerfile", "config.json", "ltm2-fictional-v2.tar", "content.mjs")
_CONFIG_FIELDS = {"name", "description", "version", "slug", "arch", "stage", "startup", "boot",
                  "init", "ingress", "host_network", "map", "options", "schema"}
_README = """# LTM Portal · privat Beta 1-prøve

Dette er et lokalt, ikke-publiceret klargøringskatalog til én separat fiktiv
Portal-app. Det erstatter ikke LTM Desktop Beta, og der findes ikke en
installationsadresse. Brug ikke rigtige navne eller adresser.

This is an unpublished source-build layout, not a Git repository URL or a
working phone test. The Portal app starts disabled and exposes no listener
to other devices. The app does not grant new Supervisor permissions.
"""
_APP_DOCS = """# Private fictional Portal app

Default: disabled; manual-only boot; no Host networking, Ingress, published
ports, or Supervisor access. The opt-in fictional HTTPS profile still
requires isolated test credentials and only binds container loopback. Do not
put keys, database files, login invitations or app data in this source tree.
The separate fictional peer profile requires a read-only test capsule and
allows authenticated contact on the isolated app network, not data sync.
This layout does not enable user sign-in from a phone, public access or sync.
"""


def _digest(path):
    with path.open("rb") as file:
        return file_digest(file, "sha256").hexdigest()


def _verify_config(path):
    config = json.loads(path.read_text(encoding="utf-8"))
    if (set(config) != _CONFIG_FIELDS or config["slug"] != SLUG
            or config["boot"] != "manual_only" or config["host_network"] is not False
            or config["ingress"] is not False or config["map"] != [{"type": "app_config", "read_only": True}]
            or config["options"] != {"profile": "disabled", "origin": ""}
            or config["schema"] != {"profile": "list(disabled|fictional_auth_loopback|fictional_peer_only)", "origin": "str"}):
        raise ValueError("The reviewed default-disabled Portal manifest changed")


def stage(bundle, *, expected_revision, expected_bundle_sha256, output_parent=None):
    if (not re.fullmatch(r"[a-f0-9]{40}", expected_revision)
            or not re.fullmatch(r"[a-f0-9]{64}", expected_bundle_sha256)
            or candidate.git("rev-parse", "HEAD").decode("ascii").strip() != expected_revision):
        raise ValueError("An exact pinned source revision and bundle SHA-256 are required")
    with tempfile.TemporaryDirectory(prefix="ltm-portal-store-work-") as work:
        source = portal_app.stage(bundle, output_parent=work)
        manifest = json.loads((source / "stage.json").read_text(encoding="utf-8"))
        if (manifest["source_revision"] != expected_revision or manifest["archive"] != _STAGE_FILES[2]
                or manifest["browser_bundle_sha256"] != expected_bundle_sha256
                or _digest(source / "content.mjs") != expected_bundle_sha256
                or manifest["sha256"] != _digest(source / _STAGE_FILES[2])
                or manifest["synthetic_only"] is not True or manifest["publishable"] is not False
                or manifest["enabled_by_default"] is not False or manifest["device_reachable"] is not False):
            raise ValueError("Staged source or bundle does not match the reviewed private Portal candidate")
        _verify_config(source / "config.json")
        root = Path(tempfile.mkdtemp(prefix="ltm-portal-store-layout-", dir=output_parent))
        try:
            app = root / SLUG
            app.mkdir()
            # Supervisor accepts repository.json with name alone. Do not invent
            # a URL, maintainer, image registry, Git remote or workflow.
            (root / "repository.json").write_text(json.dumps({"name": REPOSITORY_NAME}, ensure_ascii=False) + "\n",
                                                  encoding="utf-8")
            (root / "README.md").write_text(_README, encoding="utf-8")
            (root / "LICENSE").write_bytes(candidate.git("show", f"{expected_revision}:LICENSE"))
            (app / "DOCS.md").write_text(_APP_DOCS, encoding="utf-8")
            for name in _STAGE_FILES:
                shutil.copyfile(source / name, app / name)
            hashes = {str(path.relative_to(root)): _digest(path)
                      for path in sorted(root.rglob("*")) if path.is_file()}
            (root / "source-layout.json").write_text(json.dumps({
                "profile": "ltm-portal-private-store-source-1", "source_revision": expected_revision,
                "app_slug": SLUG, "source_archive_sha256": manifest["sha256"],
                "browser_bundle_sha256": expected_bundle_sha256, "sha256": hashes,
                "contains_container_image": False, "hosted": False, "publishable": False,
            }, indent=2, sort_keys=True) + "\n", encoding="utf-8")
            return root
        except BaseException:
            shutil.rmtree(root)
            raise


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--private-fictional", action="store_true", required=True)
    parser.add_argument("--bundle", type=Path, required=True)
    parser.add_argument("--expected-revision", required=True)
    parser.add_argument("--expected-bundle-sha256", required=True)
    args = vars(parser.parse_args())
    args.pop("private_fictional")
    print(stage(**args))
