"""Private, installation-local invitation mail settings. Never return the key to Desktop."""
import json
import os
from tempfile import NamedTemporaryFile

from .access_policy import require
from .haos_invite_mail import BetaInviteMail, _open_private
from .storage import _private, _private_directory, _slot_lock

_FILE = "mail-settings.json"
_MAX = 1024


class InviteMailSettings:
    def __init__(self, path, *, legacy_mailer=None):
        require(legacy_mailer is None or type(legacy_mailer) is BetaInviteMail)
        self.path, self._legacy = path, legacy_mailer

    def _read(self):
        target = self.path / _FILE
        try:
            _private(target)
        except FileNotFoundError:
            return None
        with os.fdopen(_open_private(target, os.O_RDONLY),"rb") as stream:
            raw = stream.read(_MAX+1)
        require(len(raw)<=_MAX)
        value = json.loads(raw)
        require(type(value) is dict and set(value) == {"version","mode","key"}
                and type(value["version"]) is int and value["version"] == 1
                and value["mode"] in ("legacy","paused","reviewed"))
        self._build(value)
        return value

    def _build(self,value):
        if value is None:
            return self._legacy
        mode, key = value["mode"], value["key"]
        if mode == "legacy":
            require(key is None)
            return self._legacy
        if key is not None or mode == "reviewed":
            # Validate an adopted configuration even while it is paused.
            mailer = BetaInviteMail(self.path,recipients=(),key=key,reviewed_address=True)
            return None if mode == "paused" else mailer
        return None

    def _state(self,value):
        if value is None or value["mode"] == "legacy":
            return {"mode":"legacy" if self._legacy is not None else "unconfigured"}
        mode = value["mode"]
        if mode == "paused":
            result = {"mode":mode,"can_resume":value["key"] is not None or self._legacy is not None}
            if value["key"] is None and self._legacy is not None:
                result["can_adopt_legacy"] = True
            return result
        return {"mode":mode}

    def state(self):
        _private_directory(self.path)
        with _slot_lock(self.path):
            return self._state(self._read())

    def mailer(self):
        _private_directory(self.path)
        with _slot_lock(self.path):
            return self._build(self._read())

    def adopt_legacy(self):
        return self._write("use_existing")

    def pause(self):
        return self._write("pause")

    def resume(self):
        return self._write("resume")

    def configure(self,key):
        """Install the administrator-provided key without returning or testing it."""
        return self._write("configure",key=key)

    def _write(self,action,*,key=None):
        _private_directory(self.path)
        with _slot_lock(self.path):
            prior = self._read()
            status = self._state(prior)
            if action == "configure":
                # Rotating a key must not implicitly resume a paused sender.
                mode = "paused" if status["mode"] == "paused" else "reviewed"
                BetaInviteMail(self.path,recipients=(),key=key,reviewed_address=True)
            elif action == "use_existing":
                # Provider credentials remain on the host. The Desktop UI
                # only requests that the existing mail setup be adopted.
                require(status["mode"] == "legacy" or status.get("can_adopt_legacy") is True)
                # A pre-existing pause is a deliberate send prohibition.
                # Persist the older key without briefly enabling legacy mail.
                mode,key = ("paused" if status["mode"] == "paused" else "reviewed"),self._legacy._key
            elif action == "pause":
                require(status["mode"] in ("legacy","reviewed"))
                mode,key = "paused",prior["key"] if status["mode"] == "reviewed" else None
            else:
                require(action == "resume" and status["mode"] == "paused" and status["can_resume"])
                key = prior["key"]
                mode = "reviewed" if key is not None else "legacy"
            value = {"version":1,"mode":mode,"key":key}
            self._build(value)
            target = self.path / _FILE
            staged_path = None
            try:
                with NamedTemporaryFile(dir=self.path,prefix=".mail-settings-",delete=False) as staged:
                    staged_path = staged.name
                    payload = json.dumps(value,ensure_ascii=True,separators=(",",":")).encode("ascii")
                    require(len(payload)<=_MAX)
                    staged.write(payload)
                    staged.flush()
                    os.fsync(staged.fileno())
                os.replace(staged_path,target)
                staged_path = None
                fd = os.open(self.path,os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
                try:
                    os.fsync(fd)
                finally:
                    os.close(fd)
            finally:
                if staged_path is not None:
                    os.unlink(staged_path)
            return self._state(value)
