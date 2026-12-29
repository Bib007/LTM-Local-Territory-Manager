"""Portal-owned, installation-scoped desired browser-origin mode."""
import json
import os
from tempfile import NamedTemporaryFile
from contextlib import contextmanager
from threading import Event, Lock, Thread
from uuid import UUID, uuid4

from .access_policy import require
from .haos_invite_mail import _open_private
from .storage import _private_directory, _slot_lock

MODES = ("off", "local", "public")
ADOPTION_STATUS = {"action": "status", "include_local_adoption": True}
_MAX_GENERATION = (1 << 53) - 1


def _uuid(value):
    return type(value) is str and str(UUID(value)) == value


def checked_intent(value):
    fields = {"mode", "generation", "operation"}
    require(type(value) is dict and value.keys() in (fields, fields | {"adopt_local"})
            and ("adopt_local" not in value or value["adopt_local"] is True and value["mode"] == "off")
            and type(value["mode"]) is str and value["mode"] in MODES
            and type(value["generation"]) is int and 0 <= value["generation"] < _MAX_GENERATION
            and _uuid(value["operation"]))
    return dict(value)


class PortalOriginPolicy:
    def __init__(self, path, *, installation, epoch, eligible, initial):
        require(_uuid(installation) and _uuid(epoch)
                and type(eligible) is frozenset and eligible <= frozenset(MODES)
                and "off" in eligible and initial in eligible)
        self.path = path
        self.identity = {"format": 1, "installation": installation, "epoch": epoch}
        self.eligible = eligible
        self.initial = initial

    def _read(self, *, migrate=False):
        try:
            fd = _open_private(self.path / "origin-policy.json", os.O_RDONLY)
        except FileNotFoundError:
            initial = dict(self.identity, mode=self.initial, generation=0, operation=None)
            if migrate:
                self._save(initial, recheck=lambda: True)
            return initial
        with os.fdopen(fd, "rb") as stream:
            raw = stream.read(1025)
        require(len(raw) <= 1024)
        value = json.loads(raw)
        fields = {*self.identity, "mode", "generation", "operation"}
        require(type(value) is dict and value.keys() in (fields, fields | {"desktop_local"})
                and ("desktop_local" not in value or value["desktop_local"] is True and value["generation"] != 0)
                and type(value["format"]) is int
                and all(value[key] == expected for key, expected in self.identity.items())
                and type(value["mode"]) is str and value["mode"] in MODES
                and type(value["generation"]) is int and 0 <= value["generation"] <= _MAX_GENERATION
                and (value["operation"] is None if value["generation"] == 0 else _uuid(value["operation"])))
        return value

    def _status(self, value):
        # Eligibility may be removed by the operator. A previously selected
        # mode must then be effectively off and never fall back to another.
        return {"mode": value["mode"] if value["mode"] in self.eligible else "off",
                "generation": value["generation"], "eligible": sorted(self.eligible)}

    def status(self, *, include_local_adoption=False):
        _private_directory(self.path)
        with _slot_lock(self.path):
            value = self._read(migrate=True)
            if (value["mode"] not in self.eligible or
                    value.get("desktop_local") is True and self.eligible != frozenset({"off","local"})):
                # Losing a provisioned origin is a stop, not permission to
                # reopen it later if the origin becomes eligible again. This
                # system-only transition can never select an active origin.
                require(value["generation"] < _MAX_GENERATION)
                value = dict(self.identity, mode="off", generation=value["generation"] + 1,
                             operation=str(uuid4()))
                self._save(value, recheck=lambda: True)
            result = self._status(value)
            if include_local_adoption is True:
                result["local_adopted"] = (self.eligible == frozenset({"off", "local"})
                                           and value.get("desktop_local") is True)
            return result

    def desktop_owns_local(self):
        """Read an explicit private-only adoption for this paired installation, without creating policy."""
        require(self.eligible == frozenset({"off","local"}))
        if not os.path.lexists(self.path):
            return False
        _private_directory(self.path)
        with _slot_lock(self.path):
            return self._read().get("desktop_local") is True

    def apply(self, intent, *, recheck):
        intent = checked_intent(intent)
        require(callable(recheck))
        _private_directory(self.path)
        with _slot_lock(self.path):
            prior = self._read()
            adoption = intent.get("adopt_local") is True
            require(intent["mode"] in self.eligible and
                    (not adoption or self.eligible == frozenset({"off","local"})))
            if intent["operation"] == prior["operation"]:
                require(intent["generation"] + 1 == prior["generation"]
                        and intent["mode"] == prior["mode"]
                        and (not adoption or prior.get("desktop_local") is True) and recheck() is True)
                return self._status(prior)
            require(intent["generation"] == prior["generation"])
            value = dict(self.identity, mode=intent["mode"], generation=prior["generation"]+1,
                         operation=intent["operation"])
            if adoption or prior.get("desktop_local") is True and self.eligible == frozenset({"off","local"}):
                value["desktop_local"] = True
            self._save(value,recheck=recheck)
            return self._status(value)

    def _keep_closed_for_local_recovery(self, *, verify_stopped):
        """Persist only off, under a local operator's validated stop snapshot."""
        require(callable(verify_stopped))
        _private_directory(self.path)
        with _slot_lock(self.path):
            require(verify_stopped() is True)
            prior = self._read()
            if prior["mode"] == "off":
                value = prior
            else:
                require(prior["generation"] < _MAX_GENERATION)
                value = dict(prior, mode="off", generation=prior["generation"] + 1,
                             operation=str(uuid4()))
            # Persist off explicitly even if no prior record exists. Otherwise
            # legacy startup inputs can select a browser origin after recovery.
            self._save(value, recheck=verify_stopped)

    def _save(self, value, *, recheck):
        staged = None
        try:
            with NamedTemporaryFile(dir=self.path, prefix=".origin-policy-", delete=False) as stream:
                staged = stream.name
                payload = json.dumps(value, sort_keys=True, ensure_ascii=True).encode("ascii")
                stream.write(payload)
                stream.flush()
                os.fsync(stream.fileno())
            # Authorization belongs to this exact intent and is rechecked
            # at the publish boundary, not when the app started.
            require(recheck() is True)
            os.replace(staged, self.path / "origin-policy.json")
            staged = None
            fd = os.open(self.path, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
            try:
                os.fsync(fd)
            finally:
                os.close(fd)
        finally:
            if staged is not None:
                os.unlink(staged)


class PortalOriginController:
    """One local worker owns at most one pre-provisioned origin lifecycle."""
    def __init__(self, policy, launchers):
        require(type(policy) is PortalOriginPolicy
                and set(launchers) == policy.eligible - {"off"} and all(callable(v) for v in launchers.values()))
        self.policy, self.launchers = policy, dict(launchers)
        self.changed, self.stopped = Event(), Event()
        self.lock = Lock()
        self.active = "off"

    def _active(self, mode):
        with self.lock:
            self.active = mode

    def request(self, body, recheck):
        adoption_status = body == ADOPTION_STATUS and body["include_local_adoption"] is True
        if body == {"action":"status"} or adoption_status:
            require(recheck() is True)
            result = self.policy.status(include_local_adoption=adoption_status)
        else:
            require(type(body) is dict and body.keys() == {"action","intent"} and body["action"] == "configure")
            result = self.policy.apply(body["intent"], recheck=recheck)
            self.changed.set()
        with self.lock:
            return dict(result, active=self.active)

    def _worker(self):
        failed = None
        try:
            while not self.stopped.is_set():
                desired = self.policy.status()
                mode, generation = desired["mode"],desired["generation"]
                if mode == "off" or failed == generation:
                    self._active("off" if mode == "off" else "unavailable")
                    self.changed.wait(0.25)
                    self.changed.clear()
                    continue
                try:
                    manager = self.launchers[mode]()
                    health = manager.__enter__()
                except (OSError,ValueError,TypeError,RuntimeError):
                    failed = generation
                    self._active("unavailable")
                    continue
                self._active(mode)
                try:
                    while not self.stopped.is_set():
                        self.changed.wait(0.25)
                        self.changed.clear()
                        current = self.policy.status()
                        if current["mode"] != mode:
                            break
                        if callable(health) and health() is not True:
                            failed = current["generation"]
                            break
                finally:
                    self._active("unavailable")
                    # An uncertain teardown must never lead to a second launch.
                    manager.__exit__(None,None,None)
                if failed is None:
                    self._active("off")
        except (OSError,ValueError,TypeError,RuntimeError):
            self._active("unavailable")
        finally:
            if self.stopped.is_set():
                self._active("off")

    @contextmanager
    def run(self):
        thread = Thread(target=self._worker,name="ltm-portal-origin-policy",daemon=True)
        thread.start()
        try:
            yield self
        finally:
            self.stopped.set()
            self.changed.set()
            thread.join()
