"""Stage a private, source-only desktop/Portal test archive from exact Git HEAD."""
import argparse
from hashlib import sha256
import json
from pathlib import Path, PurePosixPath
import subprocess
import tarfile
import tempfile

ROOT = Path(__file__).resolve().parents[1]
PREFIX = "ltm2-fictional/"
TOP = ("LICENSE", "scripts/start_ltm2_fixture.py", "docs/ltm2/first-fixture.md",
       "docs/ltm2/E67-mobile-check.md", "docs/ltm2/E69-local-proposal.md",
       "docs/ltm2/E69-local-statistics.md", "docs/ltm2/publisher-local-candidate.md",
       "portal/requirements.txt", "portal/package.json")
DIRECTORIES = ("distrikt/app", "distrikt/templates", "distrikt/translations",
               "portal/frontend", "portal/migrations", "shared/contracts")


def git(*args):
    return subprocess.check_output(["git", *args], cwd=ROOT, timeout=30)


def members(revision):
    listing = git("ls-tree", "-r", "-z", revision, "--", *TOP, *DIRECTORIES, "portal").split(b"\0")
    selected = set()
    for entry in filter(None, listing):
        meta, name = entry.decode("utf-8").split("\t", 1)
        path = PurePosixPath(name)
        allowed = (name in TOP or
                   name.startswith(tuple(f"{folder}/" for folder in DIRECTORIES)) or
                   (path.parent == PurePosixPath("portal") and path.suffix == ".py"))
        if not allowed:
            continue
        if (path.is_absolute() or any(part in (".", "..") for part in path.parts)
                or meta.split(" ")[:2] not in (["100644", "blob"], ["100755", "blob"])):
            raise ValueError("Unexpected candidate member")
        if path.suffix in (".sqlite", ".sqlite3", ".db", ".key", ".pem") or path.name.startswith(".env"):
            raise ValueError("No data files or credentials belong in the candidate")
        selected.add(name)
    if not set(TOP).issubset(selected):
        raise ValueError("Incomplete candidate inputs")
    return sorted(selected)


def stage():
    revision = git("rev-parse", "HEAD").decode("ascii").strip()
    tree = git("rev-parse", "HEAD^{tree}").decode("ascii").strip()
    files = members(revision)
    with tempfile.TemporaryDirectory(prefix="ltm2-candidate-work-") as work:
        temporary = Path(work) / "candidate.tar"
        with temporary.open("wb") as target:
            subprocess.run(["git", "-c", "tar.umask=0022", "archive", "--format=tar",
                            "--prefix=" + PREFIX, revision, "--", *files],
                           cwd=ROOT, stdout=target, check=True, timeout=40)
        with tarfile.open(temporary) as archive:
            entries = archive.getmembers()
            actual = sorted(member.name.removeprefix(PREFIX) for member in entries if member.isfile())
            if actual != files or any(not (member.name.startswith(PREFIX) or
                                              (member.isdir() and member.name == PREFIX.rstrip("/")))
                                      or not (member.isfile() or member.isdir())
                                      for member in entries):
                raise ValueError("Unexpected staged archive contents")
        output = Path(tempfile.mkdtemp(prefix="ltm2-candidate-"))
        tar_path = output / "ltm2-fictional.tar"
        contents = temporary.read_bytes()
        tar_path.write_bytes(contents)
        manifest = {"schema": 1, "synthetic_only": True, "release": False,
                    "source_revision": revision, "source_tree": tree, "archive": tar_path.name,
                    "files": len(files), "sha256": sha256(contents).hexdigest()}
        (output / "candidate.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    return output


if __name__ == "__main__":
    argparse.ArgumentParser(description=__doc__, allow_abbrev=False).parse_args()
    print(stage())
