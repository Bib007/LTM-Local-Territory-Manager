"""Browser smoke of the real preview routes under a simulated HA Ingress path."""
import asyncio
from pathlib import Path
import tempfile
from urllib.parse import urlsplit
from unittest.mock import patch

from playwright.async_api import async_playwright, expect
from portal import storage
from portal.container.haos_preview import INGRESS_PEER, create_preview_app
from test_portal_haos_smoke import request


async def run(engine):
    prefix = "/api/hassio_ingress/fake/"
    async with async_playwright() as pw:
        browser = await getattr(pw, engine).launch()
        with tempfile.TemporaryDirectory() as work, patch.object(
            storage, "_persistent_root", return_value=Path(work) / "fixture"
        ):
            app = create_preview_app()
            async with app.router.lifespan_context(app):
                original = app.state.path.read_bytes()
                for width, locale, theme in [(320, "da-DK", "dark"), (390, "en-GB", "light"),
                                             (768, "da-DK", "light"), (1440, "en-GB", "dark")]:
                    page = await browser.new_page(viewport={"width": width, "height": 720},
                                                  locale=locale, color_scheme=theme)
                    invalid = []
                    async def serve(route):
                        url = urlsplit(route.request.url)
                        if (url.netloc != "ha-fixture.test" or not url.path.startswith(prefix)
                                or route.request.method != "GET"):
                            invalid.append(route.request.url)
                            await route.abort()
                            return
                        status, headers, body = await request(app, INGRESS_PEER, "/" + url.path[len(prefix):])
                        await route.fulfill(status=status, headers={
                            name.decode(): value.decode() for name, value in headers.items()
                        }, body=body)
                    await page.route("**/*", serve)
                    await page.goto("http://ha-fixture.test" + prefix)
                    await expect(page.locator("#status")).to_have_attribute("data-state", "ready")
                    group = page.locator("#haos-test-cards")
                    await expect(group.get_by_role("button", name="T01", exact=False)).to_be_visible()
                    await expect(group.locator("figure")).to_be_hidden()
                    card = group.get_by_role("button", name="T02", exact=False)
                    assert (await card.bounding_box())["height"] >= 44
                    await card.focus()
                    await page.keyboard.press("Enter")
                    await expect(card).to_have_attribute("aria-pressed", "true")
                    await expect(group.locator("figure")).to_be_visible()
                    await expect(group.locator("path")).to_have_attribute(
                        "d", "M 41 72 L 101 26 L 198 47 L 183 122 L 130 153 L 57 133 Z"
                    )
                    new = "en" if locale.startswith("da") else "da"
                    await page.locator("#language").select_option(new)
                    await expect(group.locator("figcaption")).to_have_text(
                        "T02 · South test area" if new == "en" else "T02 · Testområde syd"
                    )
                    assert await page.evaluate("document.documentElement.scrollWidth <= innerWidth")
                    await group.locator("[data-close]").click()
                    await expect(card).to_be_focused()
                    await expect(group.locator("figure")).to_be_hidden()
                    assert not invalid, invalid
                    await page.context.close()
                assert app.state.path.read_bytes() == original
        await browser.close()


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser()
    parser.add_argument("engine", choices=("chromium", "webkit"))
    asyncio.run(run(parser.parse_args().engine))
