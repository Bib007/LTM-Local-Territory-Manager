"""Create the two role-local settings files for a new congregation HAOS beta."""
import argparse
import os
from pathlib import Path
import shutil
import sys
from uuid import uuid4

from portal.haos_deployment import BETA_ORIGIN, HAOSDeployment
from portal.storage import _safe_ancestors


def prepare(output: Path, version_origin: str):
    """Make a new private export; never read, mount, or update installed apps."""
    _safe_ancestors(output.parent)
    identity = str(uuid4())
    configs = {role: HAOSDeployment(identity, role, BETA_ORIGIN, version_origin)
               for role in ("desktop", "portal")}
    configs["desktop"].require_match(configs["portal"])
    output.mkdir(mode=0o700)  # Existing exports must not be changed.
    try:
        for role, config in configs.items():
            root = output / role
            root.mkdir(mode=0o700)
            config.write_new(root)
            if HAOSDeployment.load(root, role=role) != config:
                raise ValueError("HAOS settings did not round-trip")
        dirfd = os.open(output, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        try:
            os.fsync(dirfd)
        finally:
            os.close(dirfd)
    except BaseException:
        shutil.rmtree(output)
        raise
    return output


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--version-origin", required=True)
    args = parser.parse_args()
    try:
        prepare(args.output.absolute(), args.version_origin)
    except (OSError, ValueError):
        print("HAOS setup stopped. Use a new private directory and a separate HTTPS version address.",
              file=sys.stderr)
        return 2
    print("Both private role settings were created. No pairing or installation has been performed.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
