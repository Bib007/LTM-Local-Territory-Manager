"""One isolated Linux Chromium profile for the fictional V2 computer trial."""
from contextlib import contextmanager
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

from portal.config import LOOPBACK, PRIVATE_FIXTURE_RP


@contextmanager
def chromium_profile(ca_bundle):
    """Import the trial CA only into this profile's throwaway NSS database."""
    if not sys.platform.startswith("linux") or not (certutil := shutil.which("certutil")):
        raise ValueError("The guided trial requires Linux Chromium and certutil")
    with tempfile.TemporaryDirectory(prefix="ltm-v2-fictional-chromium-") as work:
        home = Path(work)
        nss = home / ".pki/nssdb"
        nss.mkdir(parents=True)
        xdg = home / ".local/share/pki/nssdb"
        xdg.parent.mkdir(parents=True)
        xdg.symlink_to(nss, target_is_directory=True)
        db = f"sql:{nss}"
        environment = {**os.environ, "HOME": str(home), "XDG_DATA_HOME": str(home / ".local/share"),
                       "XDG_CONFIG_HOME": str(home / ".config"), "XDG_CACHE_HOME": str(home / ".cache")}
        subprocess.run([certutil, "-N", "--empty-password", "-d", db], env=environment, check=True, timeout=5)
        subprocess.run([certutil, "-A", "-d", db, "-n", "Disposable LTM V2 CA", "-t", "C,,",
                        "-i", str(ca_bundle)], env=environment, check=True, timeout=5)
        yield environment, [
            f"--user-data-dir={home / 'profile'}",
            f"--host-resolver-rules=MAP {PRIVATE_FIXTURE_RP} {LOOPBACK}, MAP * ~NOTFOUND",
            "--no-proxy-server", "--no-first-run", "--no-default-browser-check",
            "--disable-background-networking", "--disable-sync",
        ]


@contextmanager
def launch_private_chromium(executable, ca_bundle):
    binary = Path(executable).resolve(strict=True)
    if not binary.is_file() or not os.access(binary, os.X_OK):
        raise ValueError("Select an installed Chromium executable")
    with chromium_profile(ca_bundle) as (environment, args):
        with subprocess.Popen([str(binary), *args, "about:blank"], env=environment,
                              stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                              stderr=subprocess.DEVNULL) as browser:
            try:
                yield browser
            finally:
                if browser.poll() is None:
                    browser.terminate()
                    try:
                        browser.wait(timeout=7)
                    except subprocess.TimeoutExpired:
                        browser.kill()
                        browser.wait(timeout=3)
