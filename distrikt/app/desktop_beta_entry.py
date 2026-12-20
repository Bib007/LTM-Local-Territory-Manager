"""Private, fictional 2.0 candidate entry; built only on explicit request."""

import argparse
import json
import os
from pathlib import Path
import stat
import sys

import desktop_entry
import server
from access import write_private
from store import Store


CONFIG = {"candidate": "ltm-2.0.0-beta.1-fictional", "schema": 1,
          "version": "2.0.0-beta.1", "bundle_id": "org.localterritorymanager.ltm.beta"}
PROFILE = "Distrikt-beta-portal-fictional"


def configuration():
    if getattr(sys, "frozen", False):
        path = Path(sys._MEIPASS) / "private-beta" / "candidate.json"
    else:
        path = Path(__file__).resolve().parents[1] / "private-beta" / "candidate.json"
    try:
        config = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        raise ValueError("Kandidaten mangler indstillinger til den fiktive Portal-beta.") from None
    if config != CONFIG or type(config["schema"]) is not int:
        raise ValueError("Indstillingerne passer ikke til denne fiktive Portal-beta.")
    return config


def _check_path(path, *, directory=False, private=False):
    st = path.lstat()
    correct_kind = stat.S_ISDIR(st.st_mode) if directory else stat.S_ISREG(st.st_mode) and st.st_nlink == 1
    if not correct_kind or st.st_uid != os.getuid() or (private and st.st_mode & 0o077):
        raise ValueError("Testprofilen indeholder en sti, der ikke kan bruges sikkert.")


def _paths():
    # Path selection has no filesystem side effects (even for bad CLI args).
    return Path.home().resolve(strict=True) / "Library" / "Application Support" / PROFILE


def _profile(root, config, *, provision):
    marker = root / ".private-portal-beta.json"
    for folder in (root.parent.parent, root.parent):
        if provision:
            folder.mkdir(exist_ok=True, mode=0o700)
        _check_path(folder, directory=True)
    if provision:
        try:
            root.mkdir(mode=0o700)
        except FileExistsError:
            pass
        else:
            store = Store(root)
            try:
                store.mutate("settings.save", {"external_data_enabled": False})
                store.mutate("setup.onboarding.save", {
                    "answers": {"mode": "desk", "boundary": "later", "cards": "numbers", "ib": "later"},
                    "tour_completed": True,
                })
                for number in range(1, 4):
                    store.mutate("publisher.save", {"name": f"Fiktiv forkynder {number}",
                                                    "group": "Fiktiv gruppe"})
                    store.mutate("card.save", {"number": f"TEST-{number}", "name": f"Fiktivt distrikt {number}",
                                               "temporary": True})
            finally:
                store.close()
            # A partial initialization is not reopened by the next launch.
            write_private(marker, config)
    _check_path(root, directory=True, private=True)
    _check_path(marker, private=True)
    saved = json.loads(marker.read_text(encoding="utf-8"))
    if saved != config or type(saved["schema"]) is not int:
        raise ValueError("Den eksisterende mappe er ikke denne fiktive testprofil.")
    for base, directories, files in os.walk(root, followlinks=False):
        for name in directories:
            _check_path(Path(base) / name, directory=True)
        for name in files:
            try:
                _check_path(Path(base) / name)
            except FileNotFoundError:
                # A live SQLite writer may remove its own transient journal.
                if not name.endswith(("-journal", "-wal", "-shm")):
                    raise
    return root


def main(argv=None):
    config = configuration()
    args = list(sys.argv[1:] if argv is None else argv)
    if args in (["--ltm-read-s13"], ["--ltm-check-network-resources"]):
        return desktop_entry.main(args)
    parser = argparse.ArgumentParser(description="LTM Portal Beta 1 · kun fiktive testdata",
                                     allow_abbrev=False)
    parser.add_argument("--serve", action="store_true", help=argparse.SUPPRESS)
    parser.add_argument("--data-dir", type=Path, help=argparse.SUPPRESS)
    parser.add_argument("--no-browser", action="store_true")
    parser.add_argument("--stop", action="store_true")
    opts = parser.parse_args(args)
    root = _paths()
    if (opts.serve and (opts.data_dir != root or opts.stop)
            or not opts.serve and opts.data_dir is not None):
        parser.error("Denne kandidat åbner kun sin egen fiktive testprofil.")
    data = _profile(root, config, provision=not (opts.stop or opts.serve))
    command = ["--data-dir", str(data)]
    if opts.serve:
        command.append("--serve")
    if opts.stop:
        command.append("--stop")
    if opts.no_browser:
        command.append("--no-browser")
    previous = server.VERSION
    try:
        server.VERSION = config["version"]
        return server.main(command, private_beta=True)
    finally:
        server.VERSION = previous


if __name__ == "__main__":
    try:
        main()
    except Exception as error:
        print("Den fiktive Portal-beta kunne ikke starte: " + str(error), file=sys.stderr)
        sys.exit(1)
