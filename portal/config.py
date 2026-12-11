"""Validated synthetic-only service configuration. No environment or file loader."""
from dataclasses import dataclass

from .fixtures import SIZES

DEFAULT_PORT = 8790
DESKTOP_PORTS = frozenset({8787, 8788})
LOOPBACK = "127.0.0.1"
ALLOWED_HOSTS = (LOOPBACK, "localhost")


@dataclass(frozen=True, slots=True)
class PortalConfig:
    mode: str
    profile: str = "small"
    port: int = DEFAULT_PORT
    host: str = LOOPBACK
    workers: int = 1
    reload: bool = False
    proxy_headers: bool = False
    synthetic_only: bool = True
    ib_enabled: bool = False

    def __post_init__(self):
        # Strict types: bool is a subclass of int; coercion is not validation.
        if type(self.mode) is not str or self.mode not in ("development", "test"):
            raise ValueError("Explicit synthetic development/test mode required")
        if type(self.profile) is not str or self.profile not in SIZES:
            raise ValueError("Unknown synthetic fixture profile")
        if (type(self.port) is not int or not 1024 <= self.port <= 65535
                or self.port in DESKTOP_PORTS):
            raise ValueError("Choose a non-Desktop port between 1024 and 65535")
        if type(self.host) is not str or self.host != LOOPBACK:
            raise ValueError("Portal must bind to IPv4 loopback")
        if type(self.workers) is not int or self.workers != 1:
            raise ValueError("Portal requires exactly one worker")
        if (self.reload is not False or self.proxy_headers is not False
                or self.synthetic_only is not True or self.ib_enabled is not False):
            raise ValueError("Unsafe synthetic portal configuration")

    def uvicorn_options(self):
        return dict(host=self.host, port=self.port, workers=self.workers,
                    reload=self.reload, proxy_headers=self.proxy_headers,
                    forwarded_allow_ips="", access_log=False, server_header=False,
                    ws="none", lifespan="on", loop="asyncio", http="h11")
