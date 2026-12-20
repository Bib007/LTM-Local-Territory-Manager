"""Initialize only the app-owned directory and drop root before serving."""
import os
from pathlib import Path
import stat
import sys

UID = GID = 10002


def main():
    os.umask(0o077)
    if len(sys.argv) != 1 or os.geteuid() not in (0, UID):
        raise SystemExit("Ugyldig start af fiktiv Desktop.")
    root = Path("/data")
    if not stat.S_ISDIR(root.lstat().st_mode):
        raise SystemExit("Den app-ejede /data-mappe mangler.")
    base = root / "ltm-desktop-fictional-beta1"
    if os.geteuid() == 0:
        try:
            base.mkdir(mode=0o700)
        except FileExistsError:
            pass
        else:
            # Never recursively repair or adopt a restored or unrelated folder.
            os.chown(base, UID, GID, follow_symlinks=False)
        status = base.lstat()
        if (not stat.S_ISDIR(status.st_mode) or (status.st_uid, status.st_gid) != (UID, GID)
                or status.st_mode & 0o077):
            raise SystemExit("Den eksisterende fiktive Desktop-mappe er ikke sikker.")
        os.setgroups([])
        os.setgid(GID)
        os.setuid(UID)
    if os.geteuid() != UID or os.getegid() != GID or os.getgroups():
        raise SystemExit("Desktop må kun køre med sin app-ejede bruger.")
    os.execv(sys.executable, (sys.executable, str(Path(__file__).with_name("runner.py"))))


if __name__ == "__main__":
    main()
