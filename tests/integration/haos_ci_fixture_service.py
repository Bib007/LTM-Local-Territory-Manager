"""One private control connection to a Supervisor-owned fictional worker."""
import os
from pathlib import Path
import select
import socket
import stat
import struct
import sys
from time import monotonic

ROLES = {"portal": (10001, Path("/opt/ltm")), "desktop": (10002, Path("/opt/distrikt"))}
DIRECTORY = Path("/tmp/ltm-ci-offer")
CONTROL = DIRECTORY / "control.sock"


def _identity(role):
    uid, root = ROLES[role]
    marker = root / "ci-local-peer"
    if (os.geteuid() != uid or Path(__file__).parent.resolve() != root
            or os.environ.get("LTM_PRIVATE_PAIR_CANDIDATE") != "1"):
        raise ValueError("Not a Supervisor CI fixture process")
    mode = marker.lstat()
    if not stat.S_ISREG(mode.st_mode) or mode.st_uid != 0 or mode.st_mode & 0o022:
        raise ValueError("Invalid immutable fixture marker")
    return uid


def _peer_uid(channel, uid):
    creds = channel.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, struct.calcsize("3i"))
    if struct.unpack("3i", creds)[1] != uid:
        raise ValueError("Unexpected local fixture peer")


def _serve(role, uid):
    from haos_pair_stdio import FixtureFrames
    from haos_supervisor_first_offer import worker

    os.umask(0o077)
    DIRECTORY.mkdir(mode=0o700)
    try:
        with socket.socket(socket.AF_UNIX) as listener:
            listener.bind(str(CONTROL))
            listener.listen(1)
            listener.settimeout(540)
            channel, _ = listener.accept()
            with channel:
                _peer_uid(channel, uid)
                with channel.makefile("rb", buffering=0) as source, channel.makefile("wb", buffering=0) as sink:
                    worker(role, FixtureFrames(source, sink))
        print("Supervisor-owned fictional worker finished: " + role, flush=True)
    finally:
        CONTROL.unlink(missing_ok=True)
        DIRECTORY.rmdir()


def _relay(uid):
    # No application payload parsing or storage here; the node that owns
    # the fixture checks FixtureFrames and all existing witness rules.
    with socket.socket(socket.AF_UNIX) as channel:
        channel.settimeout(8)
        channel.connect(str(CONTROL))
        _peer_uid(channel, uid)
        sources = [sys.stdin.fileno(), channel]
        end = monotonic() + 55
        while monotonic() < end:
            ready, _, _ = select.select(sources, [], [], max(0, end - monotonic()))
            if channel in ready:
                chunk = channel.recv(8192)
                if not chunk:
                    return
                sys.stdout.buffer.write(chunk)
                sys.stdout.buffer.flush()
            if sys.stdin.fileno() in ready:
                chunk = os.read(sys.stdin.fileno(), 8192)
                if not chunk:
                    sources.remove(sys.stdin.fileno())
                    channel.shutdown(socket.SHUT_WR)
                else:
                    channel.sendall(chunk)
        raise TimeoutError("Isolated relay ran out of time")


if __name__ == "__main__":
    if len(sys.argv) != 3 or sys.argv[1] not in ROLES or sys.argv[2] not in ("serve", "relay"):
        raise SystemExit(64)
    role, action = sys.argv[1:]
    try:
        uid = _identity(role)
        _serve(role, uid) if action == "serve" else _relay(uid)
    except Exception as error:
        raise SystemExit(f"Supervisor CI fixture {action} failed ({type(error).__name__})") from None
