"""Fixed discovery-only console packet for the official isolated HAOS VM."""

from hashlib import file_digest
import json
from pathlib import Path
import re
import tempfile

if __package__:
    from .stage_private_haos_desktop_transfer import OLD, old_source
else:
    from stage_private_haos_desktop_transfer import OLD, old_source

SLUG = "local_distrikt_beta"
VERSION = "1.16.0-beta.10"


def expected_archive_sha():
    # Reconstruct the verified historical source archive on the host. A
    # caller may never supply a replacement SHA for the extracted program.
    with tempfile.TemporaryDirectory(prefix="ltm-historical-") as work:
        source = Path(work) / "beta10-source.tar"
        old_source(source)
        with source.open("rb") as stream:
            return file_digest(stream, "sha256").hexdigest()


def steps(expected_sha):
    if not re.fullmatch(r"[a-f0-9]{64}", expected_sha):
        raise ValueError("Invalid generated historical transfer digest")
    commands = [
        ('d=$(readlink -f /dev/disk/by-label/LTM2FICT) && test -b "$d" && '
         'test "$(cat "/sys/class/block/${d##*/}/ro")" = 1', "RO"),
        ('m=/tmp/ltm-beta10-input; mkdir "$m" && mount -t ext2 -o ro,nodev,nosuid,noexec "$d" "$m"', "MOUNTED"),
        (f'printf "%s  %s\n" "{expected_sha}" "$m/beta10-source.tar" | sha256sum -c >/dev/null', "HASH"),
        ('p=/mnt/data/supervisor/apps/local; test -d "$p" && test "$(readlink -f "$p")" = "$p"', "PATH"),
        ('s=/mnt/data/supervisor/apps/local; test -z "$(ls -A "$s")" && '
         'test ! -e "$s/../data/local_distrikt_beta" && test ! -L "$s/../data/local_distrikt_beta"', "FRESH"),
        ('tar -xf "$m/beta10-source.tar" -C "$s" distrikt', "STAGED"),
    ]
    # Receipt is not present verbatim in any command echo. No supplied shell, mount path
    # or destination is accepted; only the host-derived hex digest is inserted.
    result = [(f"{cmd} && printf '%s%s\n' LTM_STEP_ {name}\r".encode("ascii"),
               f"LTM_STEP_{name}".encode("ascii")) for cmd, name in commands]
    return (*result, (b"ha store reload --raw-json\r", None), (b"ha apps info local_distrikt_beta --raw-json\r", None))


class Discovery:
    def __init__(self, expected_sha):
        self.steps = steps(expected_sha)
        self.index = 0
        self.awaiting = False
        self.frame = b""
        self.finished = False

    def next_command(self):
        if self.awaiting or self.finished:
            return None
        self.awaiting = True
        return self.steps[self.index][0]

    def _advance(self):
        self.index += 1
        self.awaiting = False

    def feed(self, line):
        if not self.awaiting or self.finished:
            return None
        _, marker = self.steps[self.index]
        if marker is not None:
            if line == marker:
                self._advance()
            return None
        line = line.strip()
        if not self.frame and not line.startswith(b"{"):
            return None
        if len(self.frame) + len(line) > 16384:
            raise RuntimeError("The fixed discovery reply exceeded the approved bound")
        self.frame += line + b"\n"
        try:
            response = json.loads(self.frame)
        except (ValueError, RecursionError):
            return None
        self.frame = b""
        if type(response) is not dict or response.get("result") != "ok":
            raise RuntimeError("Supervisor refused the normal fixed discovery operation")
        if self.index == len(self.steps) - 2:
            self._advance()
            return None
        data = response.get("data")
        if type(data) is not dict or not (
                data.get("slug") == SLUG and data.get("repository") == "local"
                and "version" in data and data["version"] is None and data.get("version_latest") == VERSION
                and data.get("state") == "unknown" and data.get("build") is True
                and data.get("installed") is False):
            raise RuntimeError("Missing exact uninstalled Beta 10 discovery evidence")
        self.finished = True
        return {"discovery_only": True, "slug": SLUG, "repository": "local",
                "version": VERSION, "state": "unknown", "installed": False,
                "build_tested": False, "started": False, "source_commit": OLD}
