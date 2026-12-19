"""Stage both disconnected fictional test artifacts from one exact Git commit."""
import argparse
import hashlib
import json
from pathlib import Path
import tempfile
import tarfile

from scripts import stage_haos_preview, stage_ltm2_candidate


def _digest(path):
    with path.open("rb") as file:
        return hashlib.file_digest(file, "sha256").hexdigest()


def _haos_tar(source, target):
    with tarfile.open(target, "w", format=tarfile.PAX_FORMAT) as archive:
        for path in sorted(source.rglob("*")):
            if path.is_symlink() or not (path.is_dir() or path.is_file()):
                raise ValueError("Unexpected HAOS preview member")
            relative = path.relative_to(source).as_posix()
            name = f"ltm_portal_fixture_preview/{relative}"
            info = tarfile.TarInfo(name)
            if path.is_dir():
                info.type = tarfile.DIRTYPE
                info.mode = 0o755
                archive.addfile(info)
            else:
                info.mode = 0o644
                info.size = path.stat().st_size
                with path.open("rb") as file:
                    archive.addfile(info, file)


def stage():
    """Never install. Separate artifacts must prove the same exact source revision."""
    with tempfile.TemporaryDirectory(prefix="ltm-private-test-pair-work-") as work:
        computer = stage_ltm2_candidate.stage(fictional_v2=True, output_parent=work)
        haos = stage_haos_preview.stage(output_parent=work)
        metadata = json.loads((computer / "candidate.json").read_text(encoding="utf-8"))
        revision = metadata["source_revision"]
        source_tree = metadata["source_tree"]
        dockerfile = (haos / "Dockerfile").read_text(encoding="utf-8")
        if (not dockerfile.rstrip().endswith(f'LABEL org.opencontainers.image.revision="{revision}"')
                or stage_ltm2_candidate.git("rev-parse", "HEAD^{tree}").decode().strip() != source_tree):
            raise ValueError("The two private tests must come from the same Git commit")
        computer_tar = computer / "ltm2-fictional-v2.tar"
        if metadata["sha256"] != _digest(computer_tar):
            raise ValueError("The computer archive did not match its own manifest")
        output = Path(tempfile.mkdtemp(prefix="ltm-private-test-pair-"))
        desktop_path = output / computer_tar.name
        desktop_path.write_bytes(computer_tar.read_bytes())
        haos_path = output / "ltm2-haos-private-preview.tar"
        _haos_tar(haos, haos_path)
        report = {"schema": 1, "source_revision": revision, "source_tree": source_tree,
                  "fictional_only": True, "release": False, "shared_runtime": False,
                  "artifacts": {
                      "computer": {"file": desktop_path.name, "sha256": _digest(desktop_path),
                                   "scope": "local HTTPS; fictional passkey, S-12 and Desktop"},
                      "haos": {"file": haos_path.name, "sha256": _digest(haos_path),
                               "scope": "Supervisor Ingress status only; no Portal login or Desktop sync"},
                  }}
        (output / "test-pair.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    return output


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--private-fictional", action="store_true", required=True)
    parser.parse_args()
    print(stage())


if __name__ == "__main__":
    main()
