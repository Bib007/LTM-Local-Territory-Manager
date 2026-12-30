"""Stage the distinct private local Portal Supervisor app, never publish it."""
import argparse
import json
from pathlib import Path

from scripts import stage_ltm2_candidate as candidate
from scripts import stage_haos_v2_runtime_probe as runtime

_MANIFEST = "portal/container/haos-portal-beta1.manifest.json.in"
_PROBE_ENTRY = 'ENTRYPOINT ["python", "-m", "scripts.ltm2_haos_private_runtime_probe"]'
_APP_ENTRY = 'ENTRYPOINT ["python", "-m", "scripts.ltm2_haos_portal_app"]'


def stage(bundle, *, output_parent=None):
    root = runtime.stage(bundle, output_parent=output_parent)
    pack = json.loads((root / "probe.json").read_text(encoding="utf-8"))
    revision = pack["source_revision"]
    manifest = json.loads(candidate.git("show", f"{revision}:{_MANIFEST}"))
    if (manifest["slug"] != "ltm_portal_fixture_beta1" or manifest["ingress"] or manifest["host_network"]
            or manifest["boot"] != "manual_only" or manifest["options"] != {"profile": "disabled", "origin": ""}
            or any(key in manifest for key in ("ports", "hassio_api", "homeassistant_api", "privileged",
                                              "devices", "full_access", "docker_api"))):
        raise ValueError("Private Portal manifest would expose the fixture")
    docker = (root / "Dockerfile").read_text(encoding="utf-8")
    if docker.count(_PROBE_ENTRY) != 1:
        raise ValueError("Unexpected runtime base entry point")
    folder = root.with_name(root.name.replace("runtime-probe", "portal-app", 1))
    (root / "Dockerfile").write_text(docker.replace(_PROBE_ENTRY, _APP_ENTRY), encoding="utf-8")
    (root / "config.json").write_text(json.dumps(manifest, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    (root / "probe.json").unlink()
    (root / "stage.json").write_text(json.dumps({
        **pack, "haos_installable": True, "runtime": "portal-local-app-fictional-auth-or-peer",
        "enabled_by_default": False, "device_reachable": False, "publishable": False,
    }, indent=2) + "\n", encoding="utf-8")
    root.rename(folder)
    return folder


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--private-fictional", action="store_true", required=True)
    parser.add_argument("--bundle", type=Path, required=True)
    print(stage(parser.parse_args().bundle))
