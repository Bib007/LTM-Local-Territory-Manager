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


def wait_supervisor(command, scratch, *, expected_haos, observe_stock=False,
                    official_console=False, clock=monotonic, retry_seconds=15, timeout=240):
    deadline = clock() + timeout
    with subprocess.Popen(command, cwd=scratch, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                          stderr=subprocess.STDOUT) as guest, selectors.DefaultSelector() as select:
        import os
        try:
            select.register(guest.stdout, selectors.EVENT_READ)
            pending = b""
            requests = 0
            next_request = 0
            entered_local_console = False
            stock_kernel = False
            while clock() < deadline:
                if not observe_stock:
                    if official_console and re.fullmatch(rb"homeassistant login: *", pending):
                        if entered_local_console:
                            raise RuntimeError("The isolated guest returned to the local login prompt")
                        guest.stdin.write(b"root\n")
                        guest.stdin.flush()
                        pending = b""
                        entered_local_console = True
                    elif official_console and entered_local_console and re.fullmatch(rb"Password: *", pending):
                        raise RuntimeError("Unexpected password prompt in the isolated guest")
                    else:
                        cli = re.fullmatch(rb"ha ?[>#] *", pending)
                        local = (official_console and entered_local_console and
                                 re.fullmatch(rb"(?:homeassistant(?::~)? ?#|[~/] #|#) *", pending))
                        if (cli or local) and clock() >= next_request and (
                                requests == 0 or official_console and requests < 6):
                            guest.stdin.write(b"info --raw-json\n" if cli else b"ha info --raw-json\n")
                            guest.stdin.flush()
                            pending = b""
                            requests += 1
                            next_request = clock() + retry_seconds
                wait_until = deadline
                if official_console and pending and requests < 6 and clock() < next_request:
                    wait_until = min(wait_until, next_request)
                if not select.select(timeout=max(0, wait_until - clock())):
                    continue
                raw = os.read(guest.stdout.fileno(), 4096)
                if not raw:
                    break
                pending += re.sub(rb"\x1b\[[0-?]*[ -/]*[@-~]", b"", raw)
                while b"\n" in pending:
                    line, pending = pending.split(b"\n", 1)
                    if observe_stock:
                        stock_kernel = stock_kernel or re.search(rb"Linux version [^ ]+-haos ", line) is not None
                        if stock_kernel and b"Run /sbin/init as init process" in line:
                            return {"stock_kernel_and_init_observed": True}
                    elif requests:
                        report = supervisor_report(line.strip(), expected_haos)
                        if report is not None:
                            return report
                # Ignore complete prior lines and carriage-return redraws.
                if b"\r" in pending:
                    pending = pending.rsplit(b"\r", 1)[-1]
                if len(pending) > 16384:
                    pending = pending[-1024:]
            if observe_stock:
                raise RuntimeError("No matching HAOS kernel and init on the offline guest console")
            raise RuntimeError("No matching successful Supervisor info on the offline guest console")
        finally:
            guest.terminate()
            try:
                guest.wait(timeout=5)
            except subprocess.TimeoutExpired:
                guest.kill()
                guest.wait(timeout=5)


def boot(disk, expected_disk, firmware, expected_firmware, variables, expected_variables, *, expected_haos=None, observe_stock=False, official_console=False):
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


def boot_official_full(archive, firmware, firmware_sha, variables, variables_sha):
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
             expected_haos=OFFICIAL_FULL_OS, official_console=True)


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
    args = cli.parse_args()
    if args.action == "capabilities":
        print(json.dumps(capabilities(), sort_keys=True))
    elif args.action == "boot-official-full":
        boot_official_full(args.archive, args.firmware, args.firmware_sha256,
                           args.variables, args.variables_sha256)
    else:
        boot(args.disk, args.disk_sha256, args.firmware, args.firmware_sha256,
             args.variables, args.variables_sha256, expected_haos=args.expected_haos, observe_stock=args.observe_stock)
