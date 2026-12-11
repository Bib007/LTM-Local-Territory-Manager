"""B07 configuration and readiness regressions; no extra HTTP test dependency."""
import asyncio
from contextlib import contextmanager, closing
from dataclasses import FrozenInstanceError, replace
import json
import os
from pathlib import Path
import sqlite3
import sys
import tempfile
import unittest
from unittest.mock import patch

from portal.__main__ import main
from portal.app import create_app
from portal.config import PortalConfig


class Configuration(unittest.TestCase):
    def test_valid_configurations(self):
        for mode in ("development", "test"):
            for profile in ("small", "load"):
                for port in (1024, 8790, 65535):
                    with self.subTest(mode=mode, profile=profile, port=port):
                        config = PortalConfig(mode, profile, port)
                        create_app(config=config)
                        self.assertEqual(config.uvicorn_options()["port"], port)
        with self.assertRaises(FrozenInstanceError):
            PortalConfig("test").port = 9999

    def test_invalid_and_unsafe_values(self):
        base = PortalConfig("test")
        invalid = (
            ("mode", None), ("mode", "production"), ("mode", ""),
            ("profile", None), ("profile", "real"), ("profile", []),
            ("port", True), ("port", "8790"), ("port", 8790.0),
            ("port", 0), ("port", 1023), ("port", 65536),
            ("port", 8787), ("port", 8788),
            ("host", "0.0.0.0"), ("host", "::"), ("host", "localhost"),
            ("host", "192.0.2.1"), ("workers", 2), ("workers", True),
            ("workers", 0), ("reload", True), ("reload", 0),
            ("proxy_headers", True), ("proxy_headers", "false"),
            ("synthetic_only", False), ("synthetic_only", 1),
            ("ib_enabled", True), ("ib_enabled", 0),
        )
        for field, value in invalid:
            with self.subTest(field=field, value=value), self.assertRaises(ValueError):
                replace(base, **{field: value})
        for options in ({"mode": "test", "profile": None}, {"config": {}},
                        {"config": base, "mode": "test"},
                        {"config": base, "profile": "load"}):
            with self.subTest(options=options), self.assertRaises(ValueError):
                create_app(**options)

    def test_launcher_fixed_settings_even_with_environment(self):
        with patch.object(sys, "argv", ["portal", "--mode", "test", "--fixture", "load"]), \
                patch.dict(os.environ, {"UVICORN_HOST": "0.0.0.0", "UVICORN_PORT": "8787",
                                        "WEB_CONCURRENCY": "8", "FORWARDED_ALLOW_IPS": "*"}), \
                patch("portal.__main__.uvicorn.run") as run:
            main()
        run.assert_called_once()
        self.assertEqual(run.call_args.kwargs, {
            "host": "127.0.0.1", "port": 8790, "workers": 1, "reload": False,
            "proxy_headers": False, "forwarded_allow_ips": "", "access_log": False,
            "server_header": False, "ws": "none", "lifespan": "on",
            "loop": "asyncio", "http": "h11",
        })

    def test_cli_rejects_before_app_creation(self):
        for args in (["--mode", "test", "--port", "8787"],
                     ["--mode", "production"], ["--mode", "test", "--workers", "2"],
                     ["--mode", "test", "--proxy-headers"], ["--mode", "test", "--ib-enabled"]):
            with self.subTest(args=args), patch.object(sys, "argv", ["portal", *args]), \
                    patch("portal.__main__.create_app") as factory, \
                    patch("portal.__main__.uvicorn.run") as run, \
                    self.assertRaises(SystemExit) as exc:
                main()
            self.assertEqual(exc.exception.code, 2)
            factory.assert_not_called()
            run.assert_not_called()


async def get_health(app, host="127.0.0.1"):
    """Drive the real ASGI HTTP middleware/route without starting a server."""
    messages = []
    first = True

    async def receive():
        nonlocal first
        if first:
            first = False
            return {"type": "http.request", "body": b"", "more_body": False}
        await asyncio.Event().wait()

    async def send(message):
        messages.append(message)

    await asyncio.wait_for(app({
        "type": "http", "asgi": {"version": "3.0", "spec_version": "2.4"},
        "http_version": "1.1", "method": "GET", "scheme": "http",
        "path": "/health", "raw_path": b"/health", "query_string": b"",
        "root_path": "", "headers": [(b"host", host.encode())],
        "client": ("127.0.0.1", 12345), "server": ("127.0.0.1", 8790),
    }, receive, send), timeout=5)
    status = messages[0]["status"]
    headers = dict(messages[0]["headers"])
    body = b"".join(m.get("body", b"") for m in messages[1:])
    return status, headers, body


class Readiness(unittest.IsolatedAsyncioTestCase):
    async def assert_health(self, app, ready):
        status, headers, body = await get_health(app)
        self.assertEqual(status, 200 if ready else 503)
        self.assertEqual(json.loads(body), {
            "status": "ok" if ready else "unavailable",
            "synthetic_only": True, "ib_enabled": False,
        })
        self.assertEqual(headers[b"cache-control"], b"no-store")
        self.assertEqual(headers[b"x-content-type-options"], b"nosniff")
        self.assertEqual(headers[b"referrer-policy"], b"no-referrer")
        self.assertIn(b"frame-ancestors 'none'", headers[b"content-security-policy"])
        self.assertNotIn(b"set-cookie", headers)

    async def test_lifecycle_and_fresh_store(self):
        app = create_app(mode="test")
        await self.assert_health(app, False)
        async with app.router.lifespan_context(app):
            first = app.state.database_path
            self.assertTrue(first.is_file())
            await self.assert_health(app, True)
            status, headers, _ = await get_health(app, "external.invalid")
            self.assertEqual(status, 400)
            self.assertEqual(headers[b"cache-control"], b"no-store")
        self.assertFalse(first.parent.exists())
        await self.assert_health(app, False)
        async with app.router.lifespan_context(app):
            second = app.state.database_path
            self.assertNotEqual(first, second)
            await self.assert_health(app, True)
        self.assertFalse(second.parent.exists())
        await self.assert_health(app, False)

    async def test_failed_initialization_never_ready_and_cleans_up(self):
        app = create_app(mode="test")
        with patch("portal.storage.initialize_fresh", side_effect=RuntimeError("SECRET /private/path")):
            with self.assertRaises(RuntimeError):
                async with app.router.lifespan_context(app):
                    self.fail("Startup must not complete")
        self.assertIsNone(app.state.database_path)
        await self.assert_health(app, False)

        # A store which yields but fails the readiness probe is also rejected.
        with tempfile.TemporaryDirectory() as folder:
            invalid = Path(folder) / "portal.sqlite3"
            invalid.write_bytes(b"not a database")

            @contextmanager
            def invalid_store(profile):
                yield invalid

            with patch("portal.app.development_store", invalid_store):
                with self.assertRaisesRegex(RuntimeError, "initialization failed"):
                    async with app.router.lifespan_context(app):
                        self.fail("Startup must not complete")
            await self.assert_health(app, False)

    async def test_missing_database_is_not_recreated(self):
        app = create_app(mode="test")
        async with app.router.lifespan_context(app):
            path = app.state.database_path
            path.unlink()
            await self.assert_health(app, False)
            self.assertFalse(path.exists())

    async def test_wrong_schema_and_lock_fail_closed(self):
        app = create_app(mode="test")
        async with app.router.lifespan_context(app):
            path = app.state.database_path
            with closing(sqlite3.connect(path)) as connection:
                connection.execute("BEGIN EXCLUSIVE")
                try:
                    await self.assert_health(app, False)
                finally:
                    connection.rollback()
                await self.assert_health(app, True)
                connection.execute("PRAGMA user_version=99")
                await self.assert_health(app, False)


if __name__ == "__main__":
    unittest.main()
