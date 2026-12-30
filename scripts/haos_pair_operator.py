"""One private operator command to relay the existing HAOS pairing consoles."""
import argparse
import json
from pathlib import PurePosixPath
import subprocess
import sys
import time

from portal.access_policy import require, uuid
from portal.haos_pair_cli import FIELDS, line_input
from portal.peer_pairing import Binding, pin

# Fixed names of local apps in a disposable Supervisor, not the public Store apps.
PORTAL = "app_local_ltm_portal_fixture_preview"
DESKTOP = "app_local_distrikt_beta"


def _command(container, action, options):
    uid = {PORTAL: 10001, DESKTOP: 10002}[container]
    return ["docker", "exec", "-i", "--user", f"{uid}:{uid}", container,
            "python3", "-m", "portal.haos_setup", action, *options]


def _line(packet):
    return (json.dumps(packet, separators=(",", ":"), ensure_ascii=True) + "\n").encode("ascii")


def _complete(command, packet, *, deadline):
    remaining = deadline - time.time()
    require(remaining > 0)
    return subprocess.run(command, input=_line(packet), stdout=subprocess.PIPE,
                          stderr=subprocess.DEVNULL, timeout=remaining, check=True).stdout


def _fingerprints(packet, pins):
    require(type(packet) is dict and type(packet.get("binding")) is dict
            and packet["binding"].keys() == FIELDS)
    binding = Binding(**packet["binding"]).checked()
    require((binding.desktop_pin, binding.portal_pin) == pins)


def pair_operator(*, desktop_pin, portal_pin, admin_key, desktop_certificate, command=_command):
    """Relay only through existing trusted local operator channels.

    An operator first checks the two fingerprint values out of band. Do not
    pass secrets on the command line; the supplied paths are inside Portal.
    A failed or partial pairing is never repeated automatically.
    """
    pins = pin(desktop_pin), pin(portal_pin)
    for value in (admin_key, desktop_certificate):
        path = PurePosixPath(value)
        require(path.is_absolute() and ".." not in path.parts)
    options = ["--desktop-pin", pins[0], "--portal-pin", pins[1]]
    portal = command(PORTAL, "pair-portal",
        options + ["--admin-key", admin_key, "--desktop-cert", desktop_certificate])
    with subprocess.Popen(portal, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                          stderr=subprocess.DEVNULL) as child:
        try:
            challenge = line_input(child.stdout, time.time() + 15)
            _fingerprints(challenge, pins)
            deadline = challenge.get("deadline")
            now = time.time()
            require(type(deadline) is int and now < deadline <= now + 120)
            proof = _complete(command(DESKTOP, "prove-desktop", options), challenge, deadline=deadline)
            require(0 < len(proof) < 4096 and proof.endswith(b"\n") and proof.count(b"\n") == 1)
            child.stdin.write(proof)
            child.stdin.flush()
            child.stdin.close()
            receipt = line_input(child.stdout, deadline)
            require(child.wait(timeout=max(0.01, deadline - time.time())) == 0)
        finally:
            if child.poll() is None:
                child.kill()
                child.wait()
    _fingerprints(receipt, pins)
    require(receipt.keys() == {"binding", "credential"} and receipt["binding"] == challenge["binding"])
    uuid(receipt["credential"])
    _complete(command(DESKTOP, "finish-desktop", options), receipt, deadline=deadline)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--private-fictional", action="store_true", required=True)
    parser.add_argument("--desktop-pin", required=True)
    parser.add_argument("--portal-pin", required=True)
    parser.add_argument("--admin-key", required=True)
    parser.add_argument("--desktop-certificate", required=True)
    args = vars(parser.parse_args(argv))
    args.pop("private_fictional")
    try:
        pair_operator(**args)
    except (OSError, ValueError, subprocess.SubprocessError):
        print("Parringen blev ikke bekræftet. Kontrollér begge apps, før du forsøger igen.", file=sys.stderr)
        return 2
    print("Begge lokale parregistre er gemt. Kort og invitationer er ikke slået til.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
