"""One-time operator initialization of the Beta card versions, never account versions."""
import argparse
from http.client import HTTPSConnection, HTTPException
import json
import os
from pathlib import Path
import ssl
import stat

from portal.beta_data_version import _pointer, _TOKEN
from portal.haos_deployment import _unique
from portal.storage import _safe_ancestors

HOST = "betaversion.localterritorymanager.com"
PATH = "/v1/card-marker"


def _read_private(path, maximum):
    path = Path(path).absolute()
    _safe_ancestors(path.parent)
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, "rb") as file:
        info = os.fstat(file.fileno())
        if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid()
                or info.st_nlink != 1 or info.st_mode & 0o077):
            raise ValueError("Expected an operator-owned private file")
        raw = file.read(maximum+1)
    if not 0 < len(raw) <= maximum:
        raise ValueError("Invalid input size")
    return raw


def _initial_pair(raw):
    pair = json.loads(raw, object_pairs_hook=_unique)
    if (type(pair) is not dict or pair.keys() != {"desktop", "portal"}
            or not all(_pointer(value) and value["revision"] == 1 for value in pair.values())):
        raise ValueError("Provide only both freshly provisioned revision-1 card pointers")
    return pair


def provision(provisioner_file, pointers_file):
    """Send only an explicitly selected initial pair; no retry or reset."""
    pair = _initial_pair(_read_private(pointers_file, 1024))
    token = _read_private(provisioner_file, 64).decode("ascii").removesuffix("\n")
    if _TOKEN.fullmatch(token) is None:
        raise ValueError("Invalid card provisioner token")
    payload = json.dumps({"op": "provision", "pair": pair}, separators=(",", ":")).encode("ascii")
    connection = HTTPSConnection(HOST, 443, timeout=5, context=ssl.create_default_context())
    try:
        connection.request("POST", PATH, body=payload, headers={
            "Content-Type": "application/json", "Authorization": "Bearer " + token,
        })
        with connection.getresponse() as result:
            if (result.status != 201 or result.getheader("Content-Type") != "application/json"
                    or json.loads(result.read(129)) != {"state": "provisioned"}):
                raise ValueError("The live card version service did not confirm initialization")
    finally:
        connection.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--operator-provision", action="store_true", required=True)
    parser.add_argument("--provisioner-file", type=Path, required=True)
    parser.add_argument("--pointers-file", type=Path, required=True)
    options = parser.parse_args()
    try:
        provision(options.provisioner_file, options.pointers_file)
    except (OSError, ValueError, HTTPException):
        raise SystemExit("Card marker not confirmed. Verify current state before any further attempt.") from None
    print("Initial Beta card version pair confirmed.")


if __name__ == "__main__":
    main()
