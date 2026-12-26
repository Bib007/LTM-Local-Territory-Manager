"""Disposable installed Portal overlay. Never package or run on a user's HA."""
import json
import os
from pathlib import Path
import re
import runpy
import stat
import sys

_ROOT=Path("/config/ltm-deployment")
_KEY=re.compile(r"[a-f0-9]{64}\Z")
_ACC=re.compile(r"[a-f0-9-]{36}\Z")


def _box():
    from portal.storage import _private, _private_directory
    if os.environ.get("LTM_CI_F71_TRANSFER_OVERLAY")!="1":
        raise PermissionError()
    _private(_ROOT,directory=True)
    root=_ROOT/"ci-f71-transfer-handoff"
    _private_directory(root)
    return root


def sink(account,code):
    if type(account) is not str or not _ACC.fullmatch(account) or type(code) is not str or not _KEY.fullmatch(code):
        raise PermissionError()
    path=_box()/(account+".json")
    with os.fdopen(os.open(path,os.O_CREAT|os.O_EXCL|os.O_WRONLY|os.O_NOFOLLOW,0o600),"w") as target:
        json.dump({"account":account,"code":code},target,separators=(",",":"))
        target.flush()
        os.fsync(target.fileno())


def take(account):
    # Used only by the outer fixture with subprocess stdout captured in memory.
    # Never call this with a terminal, shell pipe or logging consumer.
    if type(account) is not str or not _ACC.fullmatch(account) or sys.stdout.isatty():
        raise PermissionError()
    path=_box()/(account+".json")
    with os.fdopen(os.open(path,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK),"rb") as source:
        info=os.fstat(source.fileno())
        if not stat.S_ISREG(info.st_mode) or info.st_mode&0o077 or info.st_nlink!=1:
            raise PermissionError()
        data=source.read(256)
    path.unlink()
    record=json.loads(data)
    if record.keys()!={"account","code"} or record["account"]!=account or not _KEY.fullmatch(record["code"]):
        raise PermissionError()
    sys.stdout.buffer.write(data)


def main():
    if os.environ.get("LTM_CI_F71_TRANSFER_OVERLAY")!="1":
        raise PermissionError()
    sys.path[:0]=["/opt/ltm","/opt/ltm/distrikt/app"]
    if len(sys.argv)==3 and sys.argv[1]=="--take":
        take(sys.argv[2])
        return
    if len(sys.argv)!=1:
        raise PermissionError()
    from portal.haos_invitation_handoff import open_congregation_login
    from portal import haos_invitation_handoff
    from functools import partial

    haos_invitation_handoff.open_paired_group_mail_login=partial(open_congregation_login,_reviewed_transfer_sink=sink)
    runpy.run_module("portal.container.haos_preview",run_name="__main__")


if __name__=="__main__":
    try:
        main()
    except Exception:
        raise SystemExit("F71 private fixture handoff unavailable") from None
