"""A disposable CI rendezvous. No invitation, token or account data crosses it."""
import os
from pathlib import Path
from re import fullmatch
from time import monotonic, sleep


def await_cutover(folder, revision, *, timeout=260):
    if (type(folder) is not type(Path()) or folder.name != "normal-witness"
            or not folder.is_absolute() or folder.resolve(strict=True) != folder
            or not folder.is_dir() or folder.stat().st_mode & 0o077
            or not fullmatch(r"[a-f0-9]{40}", revision)):
        raise ValueError("Expected a disposable private Beta 4 rendezvous and exact successor")
    request, reply = folder/"active-beta4-request", folder/"active-beta4-complete"
    if os.path.lexists(reply):
        raise ValueError("A stale Beta 4 completion is not acceptance evidence")
    with request.open("x", encoding="ascii") as output:
        output.write("active-fictional-loan\n")
    until = monotonic()+timeout
    while monotonic()<until:
        if os.path.lexists(reply):
            if reply.is_symlink() or not reply.is_file():
                raise ValueError("Invalid Beta 4 cutover completion")
            with reply.open("rb") as result:
                if result.read(42) != (revision+"\n").encode("ascii"):
                    raise ValueError("Supervisor did not verify the exact successor")
            return revision
        sleep(.25)
    raise TimeoutError("The disposable Beta 4 cutover did not complete")
