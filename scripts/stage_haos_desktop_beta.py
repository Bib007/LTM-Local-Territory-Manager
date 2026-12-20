#!/usr/bin/env python3
"""Stage a private local Desktop app from an exact tracked Git commit only."""
import argparse
from pathlib import Path
import re
import shutil
import subprocess
import tarfile

if __package__:
    from .stage_ltm2_candidate import TOP, V2_EXTRA, members
else:
    from stage_ltm2_candidate import TOP, V2_EXTRA, members

ROOT = Path(__file__).resolve().parents[1]
APP_PREFIX = Path("scripts/haos_desktop_beta")
CODE_PREFIX = Path("distrikt")
TRACKED = (APP_PREFIX, CODE_PREFIX / "app", CODE_PREFIX / "templates")


def stage(commit, output):
    if not re.fullmatch(r"[a-f0-9]{40}", commit):
        raise ValueError("Provide the complete Git commit SHA.")
    output = Path(output).resolve()
    output.mkdir(mode=0o700)
    try:
        # git archive excludes the operator's untracked data, credentials, editor
        # files and local changes even if the checkout is not clean.
        # Same tracked source boundary as the existing authenticated peer proof.
        vetted = set(members(commit, top=TOP + V2_EXTRA))
        peer = vetted.difference(name for name in vetted if name.startswith(("distrikt/app/", "distrikt/templates/")))
        args = ["git", "-C", str(ROOT), "archive", "--format=tar", commit, *map(str, TRACKED), *sorted(peer)]
        with subprocess.Popen(args, stdout=subprocess.PIPE) as archive:
            with tarfile.open(fileobj=archive.stdout, mode="r|") as files:
                for member in files:
                    name = Path(member.name)
                    if member.isdir():
                        continue
                    if not member.isfile() or name.is_absolute() or ".." in name.parts:
                        raise ValueError("Unsupported Git archive entry.")
                    if APP_PREFIX in name.parents:
                        relative = name.relative_to(APP_PREFIX)
                    elif any(base in name.parents for base in TRACKED[1:]) or name.as_posix() in peer:
                        relative = name
                    else:
                        raise ValueError("Unexpected Git archive entry.")
                    dest = output / relative
                    dest.parent.mkdir(parents=True, exist_ok=True)
                    with files.extractfile(member) as source, dest.open("xb") as target:
                        shutil.copyfileobj(source, target)
            if archive.wait() != 0:
                raise RuntimeError("The exact Desktop source could not be staged.")
        required = ("config.yaml", "Dockerfile", "container_boot.py", "runner.py",
                    "operator.js", "operator.css", "index.html", "distrikt/app/server.py",
                    "scripts/ltm2_haos_peer_bridge.py", "portal/requirements.txt")
        if not all((output / p).is_file() for p in required):
            raise FileNotFoundError("The Desktop capsule source is incomplete.")
        (output / "source-commit.txt").write_text(commit + "\n", encoding="ascii")
    except BaseException:
        shutil.rmtree(output)
        raise
    return output


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--commit", required=True)
    parser.add_argument("--output", type=Path, required=True)
    opts = parser.parse_args()
    print(stage(opts.commit, opts.output))
