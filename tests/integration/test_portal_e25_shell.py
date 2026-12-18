"""E25 real browser layout; loopback synthetic service only."""
import os
from pathlib import Path
import socket
import subprocess
import sys
import time
import unittest
from urllib.error import URLError
from urllib.request import build_opener, ProxyHandler

ROOT = Path(__file__).resolve().parents[2]


@unittest.skipUnless(os.environ.get("PORTAL_SHELL_BROWSER"), "isolated portal browser workflow")
class PortalShell(unittest.TestCase):
    def test_mobile_layout_navigation_language_and_service_states(self):
        from playwright.sync_api import sync_playwright

        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            port = sock.getsockname()[1]
        process = subprocess.Popen(
            [sys.executable, "-m", "portal", "--mode", "test", "--port", str(port)],
            cwd=ROOT, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE,
        )
        self.addCleanup(process.stderr.close)
        self.addCleanup(lambda: process.wait(timeout=10))
        self.addCleanup(process.terminate)
        origin = f"http://127.0.0.1:{port}"
        opener = build_opener(ProxyHandler({}))
        for _ in range(100):
            if process.poll() is not None:
                self.fail(process.stderr.read().decode())
            try:
                with opener.open(origin + "/health", timeout=1) as response:
                    self.assertEqual(response.status, 200)
                break
            except URLError:
                time.sleep(.05)
        else:
            self.fail("Synthetic portal startup timed out")

        with sync_playwright() as pw:
            browser = pw.chromium.launch(executable_path=os.environ.get("PORTAL_SHELL_CHROMIUM"))
            try:
                cases = [(width, locale, theme)
                         for width, locale in ((320, "da-DK"), (390, "en-GB"),
                                               (768, "da-DK"), (1440, "en-GB"))
                         for theme in ("light", "dark")]
                for width, locale, color in cases:
                    with self.subTest(width=width, locale=locale, theme=color):
                        context = browser.new_context(
                            viewport={"width": width, "height": 780},
                            locale=locale, color_scheme=color, has_touch=width <= 768,
                        )
                        try:
                            page = context.new_page()
                            requests = []
                            errors = []
                            page.on("pageerror", lambda error: errors.append(str(error)))
                            def only_portal(route):
                                requests.append(route.request.url)
                                if route.request.url.startswith(origin + "/"):
                                    route.continue_()
                                else:
                                    route.abort()
                            page.route("**/*", only_portal)
                            page.goto(origin)
                            page.locator("#status[data-state=ready]").wait_for()
                            self.assertEqual(page.locator("html").get_attribute("lang"), locale[:2])
                            self.assertLessEqual(page.evaluate("document.documentElement.scrollWidth"), width)
                            page.keyboard.press("Tab")
                            self.assertEqual(page.evaluate("document.activeElement.className"), "skip")
                            page.keyboard.press("Enter")
                            self.assertEqual(page.evaluate("document.activeElement.id"), "overview")
                            for target in page.get_by_role("navigation").get_by_role("link").all():
                                self.assertGreaterEqual(target.bounding_box()["height"], 44)
                            page.locator("nav a[href='#help']").click()
                            self.assertEqual(page.evaluate("location.hash"), "#help")
                            shortcut = page.locator(".portal-shortcut")
                            self.assertFalse(shortcut.locator("dl").is_visible())
                            before_shortcut = list(requests)
                            shortcut.locator("summary").focus()
                            page.keyboard.press("Enter")
                            self.assertTrue(shortcut.locator("dl").is_visible())
                            self.assertGreaterEqual(shortcut.locator("summary").bounding_box()["height"], 44)
                            self.assertIn("Safari", shortcut.inner_text())
                            self.assertIn("Chrome", shortcut.inner_text())
                            self.assertIn("offline", shortcut.inner_text())
                            self.assertEqual(before_shortcut, requests)
                            self.assertEqual(page.evaluate("async()=> (await navigator.serviceWorker.getRegistrations()).length"),0)
                            page.keyboard.press("Enter")
                            self.assertFalse(shortcut.locator("dl").is_visible())
                            other = "en" if locale.startswith("da") else "da"
                            page.locator("#language").select_option(other)
                            page.reload()
                            page.locator("#status[data-state=ready]").wait_for()
                            self.assertEqual(page.locator("html").get_attribute("lang"), other)
                            self.assertEqual(page.locator("h1").inner_text(),
                                             "Portal development environment" if other == "en"
                                             else "Portalens udviklingsmiljø")
                            self.assertEqual(page.locator("form").count(), 0)
                            self.assertEqual(page.locator(".portal-shortcut summary").inner_text(),
                                             "Optional: Add a shortcut" if other == "en"
                                             else "Valgfrit: Tilføj en genvej")
                            self.assertEqual(page.evaluate("()=>Object.keys(localStorage)"),["ltm-portal-language"])
                            self.assertTrue(all(url.startswith(origin + "/") for url in requests))
                            self.assertEqual(errors, [])
                        finally:
                            context.close()

                page = browser.new_page()
                page.route("**/health", lambda route: route.fulfill(
                    status=503, content_type="application/json",
                    body='{"status":"unavailable","secret":"not for the UI"}',
                ))
                page.goto(origin)
                page.locator("#status[data-state=unavailable]").wait_for()
                self.assertNotIn("not for the UI", page.locator("#status").inner_text())
                page.unroute("**/health")
                page.locator("#retry").click()
                page.locator("#status[data-state=ready]").wait_for()
                self.assertEqual(page.evaluate("document.activeElement.id"), "status")
                self.assertFalse(page.locator("#retry").is_visible())
            finally:
                browser.close()
