"""Private offline local-build capsule for a disposable HAOS guest only."""
import argparse
from hashlib import sha256
import json
from pathlib import Path, PurePosixPath
import re
import shutil
import stat
import tarfile
import tempfile

from scripts import stage_ltm2_candidate as candidate

MAX_ROOTFS = 1024 * 1024 * 1024
APP_PATH = "opt/ltm/ltm2-fictional-v2"
ENTRYPOINT = ["python", "-m", "scripts.ltm2_haos_portal_app"]
ENVIRONMENT = {
    "PATH": "/usr/local/bin:/usr/local/sbin:/usr/sbin:/usr/bin:/sbin:/bin",
    "PYTHONDONTWRITEBYTECODE": "1",
    "PYTHONUNBUFFERED": "1",
    "PYTHONNOUSERSITE": "1",
    "PIP_DISABLE_PIP_VERSION_CHECK": "1",
    "PYTHONPATH": f"/{APP_PATH}:/{APP_PATH}/distrikt/app",
}
MANIFEST = "portal/container/haos-portal-beta1.manifest.json.in"
BASE_DOCKERFILE = "portal/container/Dockerfile.haos-v2-runtime-probe"


def _require(condition, detail):
    if not condition:
        raise ValueError(detail)


def _small_json(path, limit=65536):
    with Path(path).open("rb") as file:
        data = file.read(limit + 1)
    _require(0 < len(data) <= limit, "Unexpected metadata length")
    return json.loads(data)


def _hash(file):
    digest = sha256()
    for chunk in iter(lambda: file.read(1024 * 1024), b""):
        digest.update(chunk)
    return digest.hexdigest()


def _hash_file(path):
    with Path(path).open("rb") as file:
        return _hash(file)


def _image_metadata(path, revision, image_id):
    inspected = _small_json(path)
    _require(type(inspected) is list and len(inspected) == 1, "Supply one exact docker image inspect result")
    image = inspected[0]
    cfg = image["Config"]
    env = dict(item.split("=", 1) for item in cfg["Env"])
    _require(image["Id"] == image_id and image["Architecture"] == "amd64" and image["Os"] == "linux"
             and cfg["Entrypoint"] == ENTRYPOINT and cfg["User"] == "10001:10001"
             and cfg["WorkingDir"] == "/" + APP_PATH and not cfg.get("Cmd")
             and not any(cfg.get(k) for k in ("Volumes", "ExposedPorts", "Healthcheck"))
             and cfg["Labels"]["org.opencontainers.image.revision"] == revision
             and list(dict.fromkeys(env.get("PATH", "").split(":"))) == ENVIRONMENT["PATH"].split(":")
             and all(env.get(k) == v for k, v in ENVIRONMENT.items() if k != "PATH"),
             "Image is not the expected non-published Portal amd64 runtime")
    return image


def _member_name(value):
    path = PurePosixPath(value)
    _require(not path.is_absolute() and ".." not in path.parts, "Unsafe rootfs member path")
    return str(path)


def _app_members(source_tar):
    with tarfile.open(source_tar, mode="r:") as archive:
        content = {}
        for member in archive:
            if member.isdir():
                continue
            path = PurePosixPath(_member_name(member.name))
            _require(member.isfile() and path.parts[0] == "ltm2-fictional-v2",
                     "Unexpected source archive member")
            target = str(PurePosixPath("opt/ltm") / path)
            _require(target not in content, "Duplicate source archive member")
            with archive.extractfile(member) as file:
                content[target] = _hash(file)
        return content


def _check_rootfs(rootfs, source_tar, bundle_sha):
    expected = _app_members(source_tar)
    expected["opt/ltm/content.mjs"] = bundle_sha
    found = set()
    members = {}
    with tarfile.open(rootfs, mode="r:") as archive:
        for member in archive:
            path = _member_name(member.name)
            _require(path not in members and (member.isfile() or member.isdir() or member.issym()
                     or member.islnk()), "Duplicate or unsupported rootfs member")
            members[path] = member
            if member.islnk():
                _member_name(member.linkname)
            if path in expected:
                _require(member.isfile(), "Staged app files must be ordinary files")
                with archive.extractfile(member) as file:
                    _require(_hash(file) == expected[path], "Build rootfs differs from the exact staged app")
                found.add(path)
            elif path == "opt/ltm" or path.startswith("opt/ltm/"):
                _require(member.isdir(), "Unexpected private app payload or credential in rootfs")
            _require(not path.startswith(("data/", "config/fictional-trust/", "root/.docker/", "root/.ssh/")),
                     "Container data, trust or credentials must not be transported")
        _require(found == set(expected), "The rootfs is missing staged application files")
        _require("usr/local/bin/python" in members and "usr/bin/openssl" in members
                 and not members["usr/local/bin/python"].isdir() and members["usr/bin/openssl"].isfile(),
                 "The rootfs is missing the staged Python or OpenSSL runtime")


def stage(app_stage, rootfs, inspect, *, expected_revision, expected_image_id, expected_rootfs_sha,
          output_parent=None):
    """Package, but do not load, build, install or start anything."""
    _require(re.fullmatch(r"[a-f0-9]{40}", expected_revision)
             and re.fullmatch(r"sha256:[a-f0-9]{64}", expected_image_id)
             and re.fullmatch(r"[a-f0-9]{64}", expected_rootfs_sha),
             "Independently pinned revision, image ID, and rootfs SHA-256 are required")
    app_stage, rootfs = Path(app_stage), Path(rootfs)
    revision = candidate.git("rev-parse", "HEAD").decode("ascii").strip()
    _require(revision == expected_revision, "The authoring checkout does not match the pinned revision")
    stage_record = _small_json(app_stage / "stage.json")
    _require(stage_record["source_revision"] == revision and stage_record["synthetic_only"] is True
             and stage_record["publishable"] is False
             and stage_record["archive"] == "ltm2-fictional-v2.tar",
             "Expected an exact private Supervisor-format Portal stage")
    manifest = candidate.git("show", f"{revision}:{MANIFEST}")
    _require(json.loads(manifest) == _small_json(app_stage / "config.json"), "Staged config differs from Git")
    config = json.loads(manifest)
    _require(config["slug"] == "ltm_portal_fixture_beta1"
             and config["options"] == {"profile": "disabled", "origin": ""}
             and config["ingress"] is False and config["host_network"] is False and config["boot"] == "manual_only"
             and not any(k in config for k in ("image", "ports", "hassio_api", "homeassistant_api", "privileged",
                                              "devices", "full_access", "docker_api")),
             "The offline fixture config must remain private and disabled")
    source = app_stage / stage_record["archive"]
    bundle = app_stage / "content.mjs"
    _require(_hash_file(source) == stage_record["sha256"]
             and _hash_file(bundle) == stage_record["browser_bundle_sha256"],
             "Staged source or browser bundle did not match its inventory")
    # Rebuild the deterministic allowlisted source archive from this commit
    # instead of trusting an editable staged inventory or shell-derived label.
    with tempfile.TemporaryDirectory(prefix="ltm-offline-source-check-") as work:
        reference = candidate.stage(fictional_v2=True, output_parent=work)
        expected = _small_json(reference / "candidate.json")
        _require(expected["source_revision"] == revision and expected["sha256"] == stage_record["sha256"],
                 "Staged source archive differs from the approved commit")
    _image_metadata(inspect, revision, expected_image_id)
    info = rootfs.lstat()
    _require(stat.S_ISREG(info.st_mode) and 0 < info.st_size <= MAX_ROOTFS,
             "Provide a bounded uncompressed docker export, not a Docker save or link")
    output = Path(tempfile.mkdtemp(prefix="ltm-haos-portal-offline-", dir=output_parent))
    try:
        frozen = output / "rootfs.tar"
        shutil.copyfile(rootfs, frozen)
        _require(_hash_file(frozen) == expected_rootfs_sha, "Offline rootfs SHA-256 mismatch")
        _check_rootfs(frozen, source, stage_record["browser_bundle_sha256"])
        statements = ["FROM scratch", "ADD rootfs.tar /",
                      f'LABEL org.opencontainers.image.revision="{revision}"']
        statements.extend(f"ENV {k}={v}" for k, v in ENVIRONMENT.items())
        statements += [f"WORKDIR /{APP_PATH}", "USER 10001:10001",
                       f"ENTRYPOINT {json.dumps(ENTRYPOINT)}"]
        (output / "Dockerfile").write_text("\n".join(statements) + "\n", encoding="utf-8")
        (output / "config.json").write_bytes(manifest)
        hash_map = {name: _hash_file(output / name) for name in ("config.json", "Dockerfile", "rootfs.tar")}
        base_ref = candidate.git("show", f"{revision}:{BASE_DOCKERFILE}").decode().splitlines()
        pinned_base = next(line[5:] for line in base_ref if line.startswith("FROM "))
        manifest_proof = {"profile": "ltm-portal-offline-guest-1", "source_revision": revision,
                          "arch": "amd64", "authoring_base": pinned_base, "authoring_image_id": expected_image_id,
                          "source_archive_sha256": stage_record["sha256"],
                          "browser_bundle_sha256": stage_record["browser_bundle_sha256"], "sha256": hash_map,
                          "network_build_inputs": False, "privileged_guest_loader_required": True,
                          "supervisor_install_verified": False, "publishable": False}
        (output / "offline.json").write_text(json.dumps(manifest_proof, indent=2, sort_keys=True) + "\n")
        return output
    except BaseException:
        shutil.rmtree(output)
        raise


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--private-fictional", action="store_true", required=True)
    for name in ("app-stage", "rootfs", "inspect"):
        parser.add_argument("--" + name, type=Path, required=True)
    for name in ("expected-revision", "expected-image-id", "expected-rootfs-sha"):
        parser.add_argument("--" + name, required=True)
    args = vars(parser.parse_args())
    args.pop("private_fictional")
    print(stage(**args))


if __name__ == "__main__":
    main()
