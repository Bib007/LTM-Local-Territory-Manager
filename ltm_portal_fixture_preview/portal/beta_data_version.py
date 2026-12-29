"""HAOS beta transport for the independent G41 marker, not a pairing grant."""
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field
from http.client import HTTPSConnection, HTTPException
import json
import os
from pathlib import Path
import re
import ssl
import stat
from time import monotonic

from .card_diagnostics import emit_card_event
from urllib.parse import urlsplit

_HOST = re.compile(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?(?:\.[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?)+")
_TOKEN = re.compile(r"[A-Za-z0-9_-]{43}")
_DIGEST = re.compile(r"[0-9a-f]{64}")
_TICKET = re.compile(r"[0-9a-f]{32}")
_SIDES = {"portal", "desktop"}
_EXPECTED = {"verify": "verified", "prepare": "held", "finish": "committed"}
_CHANNELS = {
    "account": ("beta-data-version.json", "/v1/marker"),
    "cards": ("beta-card-data-version.json", "/v1/card-marker"),
    "directory": ("beta-directory-data-version.json", "/v1/directory-marker"),
}


LOCAL_TEST_WITNESS = "ltm-beta-version.test"
_card_check = ContextVar("desktop_card_version_check", default=None)


@contextmanager
def observe_desktop_card_version_check():
    """Capture only the fixed result code for this synchronous startup check."""
    codes = []
    token = _card_check.set(codes)
    try:
        yield codes
    finally:
        _card_check.reset(token)



def marker_tls(directory, host):
    """Use the owned disposable lab CA only for the fixed local .test host."""
    from .haos_deployment import isolated_owned_login_image, local_beta_store_identity
    from .storage import _private, _safe_ancestors

    if host != LOCAL_TEST_WITNESS or not local_beta_store_identity() or isolated_owned_login_image():
        return ssl.create_default_context()
    directory = Path(directory)
    _safe_ancestors(directory)
    ca = directory / "marker-ca.pem"
    _private(ca)
    # No public roots or verification bypass in the disposable witness path.
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    context.minimum_version = ssl.TLSVersion.TLSv1_2
    context.load_verify_locations(cafile=str(ca))
    return context


def _pointer(value):
    return (type(value) is dict and value.keys() == {"revision", "digest"}
            and type(value["revision"]) is int and 1 <= value["revision"] <= 2**53 - 1
            and type(value["digest"]) is str and bool(_DIGEST.fullmatch(value["digest"])))


@dataclass(frozen=True)
class BetaDataVersion:
    """A fixed HTTPS origin supplied by the HAOS operator, never by a browser.

    Only revision/hash pairs and write tickets leave the app. A failed
    request is not retried automatically: whether a remote write completed
    is unknown, and the existing coordinator must stop on an ambiguous reply.
    This adapter intentionally cannot provision or reset a marker.
    """

    origin: str
    role: str
    _token: str = field(repr=False)
    _tls: ssl.SSLContext = field(init=False, repr=False, compare=False)
    _host: str = field(init=False, repr=False)
    channel: str = field(default="account", kw_only=True)

    def __post_init__(self):
        if type(self.channel) is not str or self.channel not in _CHANNELS:
            raise ValueError("Invalid beta version channel")
        origin = urlsplit(self.origin)
        host = origin.hostname or ""
        if self.origin != f"https://{host}" or len(host) > 253 or not _HOST.fullmatch(host):
            raise ValueError("An exact HTTPS marker origin is required")
        if type(self.role) is not str or self.role not in _SIDES:
            raise ValueError("Use the role of this beta app")
        if type(self._token) is not str or not _TOKEN.fullmatch(self._token):
            raise ValueError("A beta marker access token is required")
        object.__setattr__(self, "_host", host)
        object.__setattr__(self, "_tls", ssl.create_default_context())

    @classmethod
    def from_haos_file(cls, directory, *, role, channel="account"):
        """Read only this app's private operator configuration, if present.

        Configuration is deliberately not a HA ingress, browser input, or
        part of either app's shared pairing capsule. No network request is
        made here. A missing file leaves synchronization disabled.
        """
        from portal.storage import _safe_ancestors

        if role not in _SIDES or type(channel) is not str or channel not in _CHANNELS:
            raise ValueError("Invalid beta role or version channel")
        directory = Path(directory)
        _safe_ancestors(directory)
        try:
            fd = os.open(directory / _CHANNELS[channel][0],
                         os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        except FileNotFoundError:
            return None
        with os.fdopen(fd, "rb") as source:
            info = os.fstat(source.fileno())
            if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid()
                    or info.st_nlink != 1 or info.st_mode & 0o077):
                raise ValueError("Unsafe HAOS beta data-version configuration")
            raw = source.read(1025)
        if len(raw) > 1024:
            raise ValueError("Invalid HAOS beta data-version configuration")

        def unique(items):
            result = {}
            for key, value in items:
                if key in result:
                    raise ValueError("Duplicate beta data-version option")
                result[key] = value
            return result

        config = json.loads(raw, object_pairs_hook=unique)
        if (type(config) is not dict or config.keys() != {"origin", "role", "token"}
                or config["role"] != role or type(config["origin"]) is not str):
            raise ValueError("Wrong beta data-version configuration for this app")
        result = cls(config["origin"], role, config["token"], channel=channel)
        if result._host == LOCAL_TEST_WITNESS:
            object.__setattr__(result, "_tls", marker_tls(directory,result._host))
        return result

    def __call__(self, request):
        if type(request) is not dict:
            return False
        op = request.get("op")
        if type(op) is not str or op not in _EXPECTED:
            return False
        fields = {"op", "pair"} if op == "verify" else {"op", "pair", "side", "ticket"}
        if request.keys() != fields:
            return False
        pair = request["pair"]
        if type(pair) is not dict or pair.keys() != _SIDES or not all(_pointer(v) for v in pair.values()):
            return False
        if op != "verify" and (request["side"] != self.role or type(request["ticket"]) is not str
                               or not _TICKET.fullmatch(request["ticket"])):
            return False
        started = monotonic()
        def record(reason, status=None):
            if self.channel == "cards" and (reason != "ok" or op != "verify"):
                emit_card_event(self.role, {"verify":"LTM-CARD-101", "prepare":"LTM-CARD-102",
                                           "finish":"LTM-CARD-103"}[op], reason,
                                desktop=pair["desktop"]["revision"], portal=pair["portal"]["revision"],
                                elapsed_ms=int((monotonic()-started)*1000), http_status=status)

        def unconfirmed(reason, status=None):
            record(reason, status)
            # Preserve the established operator log code and Desktop status mapping.
            if self.channel == "cards" and op == "verify":
                legacy = ("witness-connection-failed" if reason in ("witness-timeout", "witness-tls-failed")
                          else reason)
                try:
                    print(f"LTM-CARD-VERSION {self.role} {legacy}", flush=True)
                except Exception:
                    pass
                codes = _card_check.get()
                if self.role == "desktop" and codes is not None and not codes:
                    codes.append(legacy)
            return False

        body = json.dumps(request, separators=(",", ":"), ensure_ascii=True).encode("ascii")
        connection = HTTPSConnection(self._host, 443, timeout=3, context=self._tls)
        try:
            connection.request("POST", _CHANNELS[self.channel][1], body=body, headers={
                "Authorization": "Bearer " + self._token,
                "Content-Type": "application/json",
                "Accept": "application/json",
                "Connection": "close",
            })
            with connection.getresponse() as response:
                if response.status != 200:
                    reason = {401: "witness-access-refused", 403: "witness-access-refused",
                              404: "witness-route-missing", 409: "witness-pair-conflict",
                              429: "witness-rate-limit"}.get(response.status,"witness-http-unconfirmed")
                    return unconfirmed(reason, response.status)
                if response.getheader("Content-Type") != "application/json":
                    return unconfirmed("witness-response-format", response.status)
                raw = response.read(129)
                if len(raw) > 128:
                    return unconfirmed("witness-response-format", response.status)
                if json.loads(raw) != {"state": _EXPECTED[op]}:
                    return unconfirmed("witness-state-unconfirmed", response.status)
                record("ok", response.status)
                return True
        except ValueError:
            return unconfirmed("witness-response-format")
        except ssl.SSLError:
            return unconfirmed("witness-tls-failed")
        except TimeoutError:
            return unconfirmed("witness-timeout")
        except (OSError, HTTPException):
            return unconfirmed("witness-connection-failed")
        finally:
            connection.close()
