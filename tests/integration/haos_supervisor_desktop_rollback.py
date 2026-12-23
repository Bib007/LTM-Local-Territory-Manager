"""Read and restore a cold, fictional Supervisor profile with the old app code."""

from contextlib import closing
from pathlib import Path
import sys

import server
from portable import Restores, digest, snapshot
from store import Store


def rehearse(work: Path) -> None:
    if server.VERSION != "1.16.0-beta.10" or not __debug__:
        raise RuntimeError("The exact historical Desktop and enabled assertions are required.")
    with closing(Store(work / "working")) as source:
        expected = digest(source)
        payload = snapshot(source, server.VERSION)
    backup = work / "app-backup.zip"
    with backup.open("xb") as file:
        file.write(payload)
    with closing(Store(work / "restored")) as target:
        restorer = Restores(target, server.VERSION)
        reviewed = restorer.preview(backup.read_bytes())
        restorer.apply(reviewed["token"])
        if digest(target) != expected:
            raise RuntimeError("The portable backup did not restore the historical records.")
    with closing(Store(work / "reopened")) as cold_copy:
        if digest(cold_copy) != expected:
            raise RuntimeError("The second cold copy did not reopen with the same records.")
    print("Historical Desktop verified both the cold copy and portable ZIP restore.")


if __name__ == "__main__":
    if len(sys.argv) != 2:
        raise SystemExit(64)
    rehearse(Path(sys.argv[1]))
