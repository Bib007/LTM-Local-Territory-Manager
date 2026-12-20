#!/usr/bin/env python3
"""Prepare a bundled, local-only desktop LTM app; never upload or publish it.

Use on the target OS. The GitHub Actions workflow packages the resulting app
as an unsigned Windows installer or an unsigned macOS disk image.
"""
import argparse
import os
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
APP = ROOT / "distrikt" / "app"
TEMPLATES = ROOT / "distrikt" / "templates"
PRIVATE_BETA_CONFIG = ROOT / "distrikt" / "private-beta" / "candidate.json"


def version():
    match = re.search(r"^VERSION='([^']+)'", (APP / "server.py").read_text(), re.M)
    if not match:
        raise RuntimeError("LTM version not found")
    return match.group(1)


def command(output, *, private_portal_beta=False):
    output = Path(output).resolve()
    for folder in (APP, TEMPLATES):
        if not folder.is_dir():
            raise FileNotFoundError(folder)
    if sys.platform not in ("darwin", "win32"):
        raise RuntimeError("Build native LTM on macOS or Windows, not on Linux.")
    if private_portal_beta and (sys.platform != "darwin" or "-beta." not in version()
                                or not PRIVATE_BETA_CONFIG.is_file()):
        raise RuntimeError("The private Portal candidate requires the macOS Beta track and its configuration.")
    # Source tree is the public repository; no private user-data folder is read.
    args = [
        sys.executable, "-m", "PyInstaller",
        "--noconfirm", "--clean", "--onedir", "--name", "LTM",
        "--distpath", str(output),
        "--workpath", str(output / "_build"),
        "--specpath", str(output / "_spec"),
        "--paths", str(APP),
        "--paths", str(APP / "vendor_py"),
        "--add-data", str(APP) + os.pathsep + "app",
        "--add-data", str(TEMPLATES) + os.pathsep + "templates",
        "--hidden-import", "pypdf",
        "--hidden-import", "qrcode",
        "--hidden-import", "s13_reader",
        "--icon", str(ROOT / "distrikt" / "icon.png"),
    ]
    if os.environ.get('LTM_OVERTURE_PREVIEW')=='1':
        args += ['--hidden-import','overturemaps.cli','--collect-all','overturemaps','--recursive-copy-metadata','overturemaps','--collect-data','certifi']
    if sys.platform == "darwin":
        args += ["--windowed", "--osx-bundle-identifier", "org.localterritorymanager.ltm" + (".beta" if "-beta." in version() else "")]
    else:
        # Keep stdin/stdout pipes available for the isolated S-13 reader.
        # PyInstaller's hide-console support avoids a distracting command window.
        args += ["--console", "--hide-console", "hide-early"]
    if private_portal_beta:
        args += ["--add-data", str(PRIVATE_BETA_CONFIG) + os.pathsep + "private-beta"]
    args.append(str(APP / ("desktop_beta_entry.py" if private_portal_beta else "desktop_entry.py")))
    return args


def build(output, *, private_portal_beta=False):
    output = Path(output).resolve()
    if private_portal_beta and output.exists() and any(output.iterdir()):
        raise RuntimeError("The private Portal candidate requires a fresh build directory.")
    args = command(output, private_portal_beta=private_portal_beta)
    subprocess.run(args, cwd=ROOT, check=True)
    if sys.platform == "win32":
        from PIL import Image
        with Image.open(ROOT / "distrikt" / "icon.png") as icon:
            icon.save(Path(output).resolve() / "ltm.ico", format="ICO", sizes=[(16,16),(32,32),(48,48),(64,64),(128,128)])
    result = Path(output).resolve() / ("LTM.app" if sys.platform == "darwin" else "LTM/LTM.exe")
    if not result.exists():
        raise RuntimeError("Missing native application: " + str(result))
    label = "Private fictional LTM 2.0.0 Beta 1" if private_portal_beta else "Native LTM " + version()
    print(label + ": " + str(result))
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path)
    parser.add_argument("--private-portal-beta", action="store_true",
                        help="Build the private fictional macOS candidate with the existing Beta bundle ID")
    arguments = parser.parse_args()
    default = "dist-private-portal-beta" if arguments.private_portal_beta else "dist-native"
    build(arguments.output or ROOT / default, private_portal_beta=arguments.private_portal_beta)
