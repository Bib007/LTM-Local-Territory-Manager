"""Build exactly the private loopback runtime probe context; not a HAOS add-on."""
import argparse
from hashlib import sha256
import json
from pathlib import Path
import shutil
import tempfile

from scripts import stage_ltm2_candidate as candidate


def stage(bundle, *, output_parent=None):
    with Path(bundle).open("rb") as source:
        browser = source.read(2_000_001)
    if not 1 <= len(browser) <= 2_000_000:
        raise ValueError("Provide the browser bundle built from the same commit")
    with tempfile.TemporaryDirectory(prefix="ltm-haos-runtime-stage-") as work:
        source_dir = candidate.stage(fictional_v2=True, output_parent=work)
        manifest = json.loads((source_dir / "candidate.json").read_text())
        archive = source_dir / manifest["archive"]
        revision = manifest["source_revision"]
        dockerfile = candidate.git("show", f"{revision}:portal/container/Dockerfile.haos-v2-runtime-probe").decode()
        output = Path(tempfile.mkdtemp(prefix="ltm-haos-v2-runtime-probe-", dir=output_parent))
        shutil.copyfile(archive, output / archive.name)
        (output / "content.mjs").write_bytes(browser)
        (output / "Dockerfile").write_text(dockerfile.rstrip() +
                   f'\nLABEL org.opencontainers.image.revision="{revision}"\n', encoding="utf-8")
        (output / "probe.json").write_text(json.dumps({**manifest, "browser_bundle_sha256": sha256(browser).hexdigest(),
                   "haos_installable": False, "runtime": "private-fictional-loopback"}, indent=2) + "\n",
                   encoding="utf-8")
        return output


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--private-fictional", action="store_true", required=True)
    parser.add_argument("--bundle", type=Path, required=True)
    args = parser.parse_args()
    print(stage(args.bundle))


if __name__ == "__main__":
    main()
