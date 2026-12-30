"""One fictional D20 reservation in a staged Desktop subprocess, never HAOS."""
from contextlib import closing
from hashlib import sha256
import json
from pathlib import Path
import sys
from uuid import UUID

import rfc8785


def main():
    package_arg, copy_arg = sys.argv[1:]
    package, copied = Path(package_arg).resolve(strict=True), Path(copy_arg).resolve(strict=True)
    if copied.name != "desktop" or not copied.parent.name.startswith("ltm-g41-package-write-"):
        raise ValueError("A disposable fictional copy is required")
    sys.path[:0] = [str(package), str(package / "distrikt/app")]

    from desktop_outbox import _Ticket
    from scripts import ltm2_fictional_desktop_store as source

    for module in (source, sys.modules[_Ticket.__module__]):
        Path(module.__file__).resolve().relative_to(package)

    def marker(op, commit_id, state):
        print(json.dumps({"op": op, "ticket": UUID(commit_id).hex if commit_id is not None else None, "marker": {
            "revision": state["guard_revision"], "digest": sha256(rfc8785.dumps(state)).hexdigest()}}),
            flush=True)
        return sys.stdin.readline(4) == "ok\n"

    with closing(source.open_fixture(copied, contract_version="2.0.0", fixture_marker=marker)) as store:
        cards = [record["id"] for record in store.all("cards")
                 if record["number"] == "D21-D" and record["name"] == "TEST-D21-DIGITAL"]
        if len(cards) != 1:
            raise ValueError("Exactly one seeded fictional card is required")
        card, = cards
        with store.transaction():
            store._desktop_outbox.stage_assignment(card, expected_revision=1, paper_removed=True,
                                                   auth_revision=None)
    print(json.dumps({"state": "committed"}), flush=True)


if __name__ == "__main__":
    main()
