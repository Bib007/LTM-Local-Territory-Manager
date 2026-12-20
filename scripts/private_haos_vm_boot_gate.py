#!/usr/bin/env python3
"""Opt-in amd64 offline HAOS boot gate. Never provisions, downloads or claims a passed upgrade."""
import argparse
from hashlib import file_digest, sha256
import lzma
import json
from pathlib import Path
import platform
import re
import selectors
import shlex
import shutil
import stat
import subprocess
import tempfile
from time import monotonic

NAMES = ("qemu-system-x86_64", "qemu-img")
OFFICIAL_FULL_HASH = "20f70693370a0f4c89019df81bd7eb2282b973f4d20884268620a3a455482db5"
OFFICIAL_FULL_OS = "18.4"
OFFICIAL_FULL_CORE = "2026.12.1"


def capabilities():
    return {"architecture": platform.machine(), "qemu": {name: shutil.which(name) for name in NAMES},
            "kvm": Path("/dev/kvm").is_char_device(),
            "network_for_vm": "none", "supervisor_upgrade_tested": False}


def clean(path, expected):
    info = path.lstat()
    if not stat.S_ISREG(info.st_mode) or "," in str(path) or not re.fullmatch(r"[a-f0-9]{64}", expected):
        raise ValueError("Offline VM input must be a regular file with exact independent checksum")
    with path.open("rb") as stream:
        if file_digest(stream, "sha256").hexdigest() != expected:
            raise ValueError("Wrong pinned input digest")
    return path.resolve()


def argv(qemu, disks, rom, nvram):
    return [qemu, "-no-user-config", "-nodefaults", "-machine", "q35", "-accel", "tcg,thread=multi",
            "-m", "4096", "-smp", "2", "-display", "none", "-serial", "stdio", "-monitor", "none",
            "-net", "none", "-no-reboot", "-drive", f"if=pflash,unit=0,format=raw,readonly=on,file={rom}",
            "-drive", f"if=pflash,unit=1,format=raw,file={nvram}",
            "-device", "virtio-scsi-pci", "-drive",
            f"file={disks},if=none,id=haos,format=qcow2,snapshot=on", "-device", "scsi-hd,drive=haos"]


def supervisor_report(line, expected_haos):
    try:
        # CLI's --raw-json is a single JSON response on stdout. Prompts or
        # monitor output alone never count and no guest strings get executed.
        response = json.loads(line)
        if response.get("result") != "ok":
            return None
        found = response["data"]
        result = {key: found[key] for key in ("hassos", "supervisor", "homeassistant", "docker")}
        if result["hassos"] != expected_haos or not all(
                type(value) is str and re.fullmatch(r"[a-zA-Z0-9._+:-]{1,48}", value)
                and value.lower() not in ("none", "null", "unknown") for value in result.values()):
            return None
        return result
    except (AttributeError, KeyError, TypeError, ValueError):
        return None


class SerialLines:
    """Bounded terminal filter; retain no raw stream and accept split ANSI."""
    def __init__(self):
        self.escape = "text"
        self.line = bytearray()
        self.long = False

    def feed(self, raw):
        for byte in raw:
            if self.escape == "esc":
                self.escape = "csi" if byte == 91 else "osc" if byte == 93 else "text"
            elif self.escape == "csi":
                if 64 <= byte <= 126:
                    self.escape = "text"
            elif self.escape == "osc":
                if byte == 7:
                    self.escape = "text"
                elif byte == 27:
                    self.escape = "osc_end"
            elif self.escape == "osc_end":
                self.escape = "text" if byte == 92 else "osc"
            elif byte == 27:
                self.escape = "esc"
            elif byte in (10, 13):
                if self.line and not self.long:
                    yield self.pending
                self.clear()
            elif byte in (8, 127):
                del self.line[-1:]
            elif byte == 9 or 32 <= byte <= 126:
                if len(self.line) < 8192 and not self.long:
                    self.line.append(byte)
                else:
                    self.long = True

    @property
    def pending(self):
        return bytes(self.line) if not self.long else b""

    def clear(self):
        self.line.clear()
        self.long = False


class JsonReply:
    """Bounded single/multiline JSON; diagnostics expose booleans, not values."""
    fields = ("hassos", "supervisor", "homeassistant", "docker")

    def __init__(self):
        self.payload = b""

    def feed(self, line, progress, expected_haos):
        clean = line.strip()
        if not self.payload and not clean.startswith(b"{"):
            return None
        self.payload += clean + b"\n"
        if len(self.payload) > 16384:
            self.payload = b""
            return None
        try:
            response = json.loads(self.payload)
        except (ValueError, RecursionError):
            # Keep waiting for a complete multiline object, including an
            # indented nested closing brace. Prompt retries reset the frame.
            return None
        payload, self.payload = self.payload, b""
        if type(response) is not dict:
            return None
        progress["json_replies"] += 1
        if response.get("result") == "ok":
            progress["ok_replies"] += 1
        elif response.get("result") == "error":
            progress["error_replies"] += 1
        data = response.get("data")
        if type(data) is dict:
            for field in self.fields:
                progress["info_fields_seen"][field] |= field in data
            progress["expected_haos_seen"] |= data.get("hassos") == expected_haos
            progress["expected_official_core_seen"] |= data.get("homeassistant") == OFFICIAL_FULL_CORE
        return supervisor_report(payload, expected_haos)


# This packet is used only after the official-image local root login.
# The same outer VM deadline still applies; every guest query also has a
# short timeout. These are status reads only, never service mutations.
_ROOT_STATUS_SCRIPT = (
    "svc() { s=$(timeout 4 systemctl is-active \"$2\" 2>/dev/null); "
    "case \"$s\" in active|inactive|failed|activating|deactivating|reloading|maintenance|refreshing) ;; "
    "*) s=unknown;; esac; printf 'LTM_HA_STATUS %s %s\\n' \"$1\" \"$s\"; }; "
    "svc supervisor haos-supervisor.service; "
    "d=$(svc docker docker.service); printf '%s\\n' \"$d\"; "
    "if [ \"$d\" = 'LTM_HA_STATUS docker active' ]; then "
    "c=$(timeout 4 docker container inspect --format '{{.State.Status}}' hassio_supervisor 2>/dev/null); "
    "case \"$c\" in created|running|paused|restarting|removing|exited|dead) ;; *) c=unconfirmed;; esac; "
    "printf 'LTM_HA_STATUS container %s\\n' \"$c\"; "
    "if timeout 4 docker image inspect ghcr.io/home-assistant/amd64-hassio-supervisor:2026.12.0 >/dev/null 2>&1; "
    "then printf 'LTM_HA_STATUS image present\\n'; else printf 'LTM_HA_STATUS image unconfirmed\\n'; fi; "
    "if timeout 4 docker image inspect ghcr.io/home-assistant/amd64-hassio-supervisor:latest >/dev/null 2>&1; "
    "then printf 'LTM_HA_STATUS image_latest present\\n'; "
    "else printf 'LTM_HA_STATUS image_latest unconfirmed\\n'; fi; fi; "
    "if command -v ha >/dev/null 2>&1; then "
    "printf 'LTM_HA_STATUS ha present\\n'; j=$(timeout 12 ha info --raw-json 2>/dev/null); "
    "rc=$?; printf 'LTM_HA_STATUS info_exit %s\\n' \"$rc\"; "
    "if [ \"$rc\" -eq 0 ]; then printf '%s\\n' \"$j\"; fi; "
    "else printf 'LTM_HA_STATUS ha missing\\n'; fi"
)
ROOT_STATUS_COMMAND = ("sh -c " + shlex.quote(_ROOT_STATUS_SCRIPT) + "\n").encode("ascii")
SERVICE_STATES = frozenset(("active", "inactive", "failed", "activating", "deactivating",
                            "reloading", "maintenance", "refreshing", "unknown"))
CONTAINER_STATES = frozenset(("created", "running", "paused", "restarting", "removing", "exited", "dead", "unconfirmed"))
SAFE_STATUS = {"supervisor": SERVICE_STATES, "docker": SERVICE_STATES, "container": CONTAINER_STATES,
               "image": frozenset(("present", "unconfirmed")), "image_latest": frozenset(("present", "unconfirmed")),
               "ha": frozenset(("present", "missing"))}


def root_status(line, progress):
    fields = line.strip().split()
    if len(fields) != 3 or fields[0] != b"LTM_HA_STATUS":
        return False
    # Return True even for an invalid marked line: it is never fed to the
    # JSON parser or echoed. Report only known keys and enum members.
    _, key, value = (item.decode("ascii") for item in fields)
    if value in SAFE_STATUS.get(key, ()):
        progress["guest_root_status"][key] = value
    elif key == "info_exit" and re.fullmatch(r"[0-9]{1,3}", value) and int(value) <= 255:
        progress["guest_root_status"][key] = int(value)
    return True



def wait_supervisor(command, scratch, *, expected_haos, observe_stock=False,
                    official_console=False, clock=monotonic, retry_seconds=15, timeout=240):
    deadline = clock() + timeout
    progress = {"kernel_seen": False, "init_seen": False, "login_prompt_seen": False,
                "cli_prompt_seen": False, "shell_prompt_seen": False, "password_prompt_seen": False,
                "local_login_requested": False, "info_commands": 0, "json_replies": 0,
                "ok_replies": 0, "error_replies": 0,
                "expected_haos_seen": False, "expected_official_core_seen": False,
                "info_fields_seen": dict.fromkeys(JsonReply.fields, False), "terminal": "probe_error",
                "root_status_commands": 0, "guest_root_status": {}}
    with subprocess.Popen(command, cwd=scratch, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                          stderr=subprocess.STDOUT) as guest, selectors.DefaultSelector() as select:
        import os
        try:
            select.register(guest.stdout, selectors.EVENT_READ)
            serial, replies = SerialLines(), JsonReply()
            next_request = 0
            while clock() < deadline:
                pending = serial.pending
                if not observe_stock:
                    if re.fullmatch(rb"homeassistant login: *", pending):
                        progress["login_prompt_seen"] = True
                        if official_console:
                            if progress["local_login_requested"]:
                                progress["terminal"] = "returned_to_login"
                                raise RuntimeError("The isolated guest returned to the local login prompt")
                            guest.stdin.write(b"root\n")
                            guest.stdin.flush()
                            serial.clear()
                            progress["local_login_requested"] = True
                    elif official_console and progress["local_login_requested"] and re.fullmatch(rb"Password: *", pending):
                        progress["password_prompt_seen"] = True
                        progress["terminal"] = "password_prompt"
                        raise RuntimeError("Unexpected password prompt in the isolated guest")
                    else:
                        cli = bool(re.fullmatch(rb"ha ?[>#] *", pending))
                        local = (official_console and progress["local_login_requested"] and
                                 bool(re.fullmatch(rb"(?:homeassistant(?::~)? ?#|[~/] #|#) *", pending)))
                        progress["cli_prompt_seen"] |= cli
                        progress["shell_prompt_seen"] |= local
                        requests = progress["info_commands"]
                        if (cli or local) and clock() >= next_request and (
                                requests == 0 or official_console and requests < 6):
                            guest.stdin.write(b"info --raw-json\n" if cli else ROOT_STATUS_COMMAND)
                            if local:
                                progress["root_status_commands"] += 1
                            guest.stdin.flush()
                            serial.clear()
                            replies.payload = b""
                            progress["info_commands"] += 1
                            next_request = clock() + retry_seconds
                wait_until = deadline
                if official_console and serial.pending and progress["info_commands"] < 6 and clock() < next_request:
                    wait_until = min(wait_until, next_request)
                if not select.select(timeout=max(0, wait_until - clock())):
                    continue
                raw = os.read(guest.stdout.fileno(), 4096)
                if not raw:
                    progress["terminal"] = "serial_eof"
                    break
                for line in serial.feed(raw):
                    progress["kernel_seen"] |= re.search(rb"Linux version [^ ]+-haos ", line) is not None
                    progress["init_seen"] |= b"Run /sbin/init as init process" in line
                    if observe_stock and progress["kernel_seen"] and progress["init_seen"]:
                        progress["terminal"] = "kernel_and_init"
                        return {"stock_kernel_and_init_observed": True}
                    if progress["root_status_commands"] and root_status(line, progress):
                        continue
                    if progress["info_commands"]:
                        report = replies.feed(line, progress, expected_haos)
                        if report is not None:
                            progress["terminal"] = "matching_supervisor_info"
                            return report
            if progress["terminal"] == "probe_error":
                progress["terminal"] = "deadline"
            if observe_stock:
                raise RuntimeError("No matching HAOS kernel and init on the offline guest console")
            raise RuntimeError("No matching successful Supervisor info on the offline guest console")
        finally:
            progress["exit_before_cleanup"] = guest.poll()
            try:
                guest.terminate()
                try:
                    guest.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    guest.kill()
                    guest.wait(timeout=5)
            finally:
                progress["exit_after_cleanup"] = guest.poll()
                if official_console:
                    print(json.dumps({"offline_guest_diagnostics": progress}, sort_keys=True), flush=True)



# Fixed transport-only option. The receipt is absent as one literal in the
# transmitted printf (including its echoed command), and must be a whole line.
TRANSPORT_PROBE = b"printf '%s%s\\n' LTM_SERIAL_ TRANSPORT_OK\r"
TRANSPORT_MARKER = b"LTM_SERIAL_TRANSPORT_OK"
UNIT_PROBES = (
    (b"LTM_UNIT_S ", b"printf 'LTM_UNIT_S %s\\n' \"$(timeout 4 systemctl is-active haos-supervisor.service 2>/dev/null)\"\r"),
    (b"LTM_UNIT_D ", b"printf 'LTM_UNIT_D %s\\n' \"$(timeout 4 systemctl is-active docker.service 2>/dev/null)\"\r"),
)


def wait_serial_transport(command, scratch, *, clock=monotonic, timeout=430, marker_timeout=12, unit_timeout=18):
    """Confirm a single CR-terminated printf on the pinned local guest only."""
    import os
    cutoff = clock() + timeout
    status = {"local_login_prompt": False, "trusted_shell_prompt": False,
              "marker_sent": False, "marker_confirmed": False,
              "supervisor_unit": None, "docker_unit": None,
              "terminal": "deadline_before_marker", "supervisor_ready_tested": False}
    serial = SerialLines()
    entered = False
    unit_sent = 0
    received = set()
    marker_deadline = units_deadline = cutoff
    with subprocess.Popen(command, cwd=scratch, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                          stderr=subprocess.STDOUT) as guest, selectors.DefaultSelector() as select:
        def send(value):
            guest.stdin.write(value)
            guest.stdin.flush()
            serial.clear()

        try:
            select.register(guest.stdout, selectors.EVENT_READ)
            while clock() < min(cutoff, marker_deadline, units_deadline):
                prompt = serial.pending
                if prompt.rstrip(b" ") == b"homeassistant login:":
                    status["local_login_prompt"] = True
                    if entered:
                        status["terminal"] = "returned_to_login"
                        break
                    send(b"root\n")
                    entered = True
                elif entered and prompt.rstrip(b" ") == b"Password:":
                    status["terminal"] = "password_prompt"
                    break
                elif entered and re.fullmatch(rb"(?:homeassistant(?::~)? ?#|[~/] #|#) *", prompt):
                    status["trusted_shell_prompt"] = True
                    if not status["marker_sent"]:
                        send(TRANSPORT_PROBE)
                        status["marker_sent"] = True
                        status["terminal"] = "marker_not_received"
                        marker_deadline = clock() + marker_timeout
                    elif (status["marker_confirmed"] and unit_sent < len(UNIT_PROBES)
                          and len(received) == unit_sent):
                        send(UNIT_PROBES[unit_sent][1])
                        unit_sent += 1
                wait_until = min(cutoff, marker_deadline, units_deadline)
                if not select.select(timeout=max(0, wait_until - clock())):
                    break
                raw = os.read(guest.stdout.fileno(), 4096)
                if not raw:
                    if not status["marker_confirmed"]:
                        status["terminal"] = "serial_eof_without_marker"
                    break
                for line in serial.feed(raw):
                    if (status["marker_sent"] and not status["marker_confirmed"]
                            and line == TRANSPORT_MARKER):
                        status["marker_confirmed"] = True
                        status["terminal"] = "marker_confirmed"
                        marker_deadline = cutoff
                        units_deadline = clock() + unit_timeout
                    elif status["marker_confirmed"]:
                        for idx, (key, _) in enumerate(UNIT_PROBES[:unit_sent]):
                            if line.startswith(key):
                                value = line[len(key):].decode("ascii")
                                if value in SERVICE_STATES:
                                    status[("supervisor_unit", "docker_unit")[idx]] = value
                                    received.add(idx)
                if len(received) == len(UNIT_PROBES):
                    break
        finally:
            guest.terminate()
            try:
                guest.wait(timeout=5)
            except subprocess.TimeoutExpired:
                guest.kill()
                guest.wait(timeout=5)
    return status


def boot(disk, expected_disk, firmware, expected_firmware, variables, expected_variables, *, expected_haos=None, observe_stock=False, official_console=False, serial_transport_only=False):
    status = capabilities()
    if status["architecture"] != "x86_64" or not all(status["qemu"].values()):
        raise RuntimeError("Need amd64 and local qemu-system-x86_64 plus qemu-img; no installs attempted")
    disk, rom, vars_template = (clean(path, checksum) for path, checksum in (
        (disk, expected_disk), (firmware, expected_firmware), (variables, expected_variables)))
    result = json.loads(subprocess.check_output(
        [status["qemu"]["qemu-img"], "info", "--output=json", "-f", "qcow2", str(disk)], timeout=15))
    if (result.get("format") != "qcow2" or "backing-filename" in result or
            "full-backing-filename" in result or "data-file" in result.get("format-specific", {}).get("data", {})):
        raise ValueError("Use only a flat QCOW2 test image, not one referencing any other disk")
    with tempfile.TemporaryDirectory(prefix="haos-fictional-vm-") as work:
        scratch = Path(work)
        nvram = scratch / "nvram.fd"
        shutil.copyfile(vars_template, nvram)
        try:
            command = argv(status["qemu"]["qemu-system-x86_64"], disk, rom, nvram)
            if serial_transport_only:
                if not official_console:
                    raise ValueError("Serial transport-only requires the official pinned full image")
                report = wait_serial_transport(command, scratch)
                print(json.dumps({"offline_serial_transport": report, "no_network": True,
                                  "upgrade_tested": False}, sort_keys=True), flush=True)
                if not report["marker_confirmed"]:
                    raise RuntimeError("The fixed CR-terminated serial marker was not confirmed")
                return
            if observe_stock:
                report = wait_supervisor(command, scratch, expected_haos=None, observe_stock=True)
                print(json.dumps({**report, "no_network": True, "supervisor_ready_tested": False,
                                  "upgrade_tested": False}, sort_keys=True))
                return
            if expected_haos is not None:
                report = wait_supervisor(command, scratch, expected_haos=expected_haos,
                                         official_console=official_console, timeout=430 if official_console else 240)
                if official_console and report["homeassistant"] != OFFICIAL_FULL_CORE:
                    raise RuntimeError("Unexpected Core version in the official full guest")
                print(json.dumps({"guest_supervisor_info_ok": True, **report,
                                  "no_network": True, "upgrade_tested": False}, sort_keys=True))
                return
            subprocess.run(command, cwd=scratch, timeout=240, check=True)
        finally:
            clean(disk, expected_disk)
    print("Offline VM process ended. Confirm actual Supervisor boot separately; no upgrade result.")


def boot_official_full(archive, firmware, firmware_sha, variables, variables_sha, *,
                       serial_transport_only=False):
    # Automatic local-console entry is never accepted for an arbitrary disk.
    # Prove the exact compressed official input before asking QEMU to launch.
    if not all(capabilities()["qemu"].values()):
        raise RuntimeError("Local QEMU programs are missing")
    archive = clean(archive, OFFICIAL_FULL_HASH)
    with tempfile.TemporaryDirectory(prefix="haos-official-full-") as work:
        disk = Path(work) / "official-18.4.qcow2"
        checksum = sha256()
        total = 0
        with lzma.open(archive, "rb") as source, disk.open("xb") as target:
            for block in iter(lambda: source.read(1024**2), b""):
                total += len(block)
                if total > 8 * 1024**3:
                    raise RuntimeError("Official image expansion exceeded the scratch limit")
                checksum.update(block)
                target.write(block)
        disk.chmod(0o400)
        boot(disk, checksum.hexdigest(), firmware, firmware_sha, variables, variables_sha,
             expected_haos=OFFICIAL_FULL_OS, official_console=True, serial_transport_only=serial_transport_only)


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    cli.add_argument("--private-fictional", action="store_true", required=True)
    ops = cli.add_subparsers(dest="action", required=True)
    ops.add_parser("capabilities")
    execute = ops.add_parser("boot-preloaded")
    for option in ("disk", "firmware", "variables"):
        execute.add_argument(f"--{option}", type=Path, required=True)
        execute.add_argument(f"--{option}-sha256", required=True)
    goal = execute.add_mutually_exclusive_group()
    goal.add_argument("--observe-stock", action="store_true", help="Record kernel/init only on the fresh stock disk")
    goal.add_argument("--expected-haos", help="Require a live guest Supervisor CLI info response at this OS version")
    official = ops.add_parser("boot-official-full", help="Probe only the pinned official full 18.4 image offline")
    official.add_argument("--archive", type=Path, required=True)
    for option in ("firmware", "variables"):
        official.add_argument(f"--{option}", type=Path, required=True)
        official.add_argument(f"--{option}-sha256", required=True)
    official.add_argument("--probe-serial-transport", action="store_true",
                          help="Only test the fixed local CR marker and separate read-only unit queries")
    args = cli.parse_args()
    if args.action == "capabilities":
        print(json.dumps(capabilities(), sort_keys=True))
    elif args.action == "boot-official-full":
        boot_official_full(args.archive, args.firmware, args.firmware_sha256,
                           args.variables, args.variables_sha256, serial_transport_only=args.probe_serial_transport)
    else:
        boot(args.disk, args.disk_sha256, args.firmware, args.firmware_sha256,
             args.variables, args.variables_sha256, expected_haos=args.expected_haos, observe_stock=args.observe_stock)
