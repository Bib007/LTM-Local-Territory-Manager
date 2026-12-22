"""Isolated test helper. Read one copied fictional guard using one staged app."""
from contextlib import closing
from hashlib import sha256
import json
from pathlib import Path
import sqlite3
import sys

import rfc8785


def main():
    side, package_arg, copy_arg = sys.argv[1:]
    package, copied = Path(package_arg).resolve(strict=True), Path(copy_arg).resolve(strict=True)
    if side not in ("desktop", "portal") or copied.name != side or not copied.parent.name.startswith(
            "ltm-g41-package-readback-"):
        raise ValueError("An explicit staged app and disposable fictional copy are required")
    sys.path[:0] = [str(package), str(package / "distrikt/app")]
    if side == "desktop":
        from scripts import ltm2_fictional_desktop_store as source

        Path(source.__file__).resolve().relative_to(package)
        with closing(source.open_fixture(copied, contract_version="2.0.0")) as store:
            verified = store._desktop_outbox.verify()
        revision, guard = verified["guard_revision"], verified
    else:
        from portal import assignment_inbox as source

        Path(source.__file__).resolve().relative_to(package)
        if (copied / ".d21-pending.json").exists():
            raise ValueError("Pending Portal write")
        db_path = copied / "portal.sqlite3"
        with closing(sqlite3.connect(db_path.as_uri() + "?mode=ro", uri=True)) as db:
            guard = source._mark(db)
        if guard != source._read_guard(copied / ".d21-guard.json"):
            raise ValueError("The copied Portal guard does not describe the copied database")
        revision = guard["state"]["revision"]
    print(json.dumps({"revision": revision, "digest": sha256(rfc8785.dumps(guard)).hexdigest()}))


if __name__ == "__main__":
    main()
