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


async def reviewed_documents(browser, width):
    """Render synthetic list and detail replies. No real credentials or protected reads."""
    html = """<html lang="da"><meta name="viewport" content="width=device-width, initial-scale=1"><link rel="stylesheet" href="/portal.css"><body class="haos-portal"><header class="shell-header"><div class="frame haos-header">
<div class="brand"><span class="haos-mark"></span>LTM Portal <span class="haos-beta">Beta</span></div>
<label class="locale"><span>Sprog</span><select><option>Dansk</option><option>English</option></select></label>
</div></header><main class="frame"><section id="portal-login" class="reviewed-portal-cards"></section></main>
<script type="module">
import {mountPortalLogin} from './portal-login.mjs';
Object.defineProperty(navigator,'credentials',{value:{get:async()=>({toJSON:()=>({})})}});
window.PublicKeyCredential ||= class {};
const row={number:'T1',name:'Testbyen',area:'Nord',card_id:crypto.randomUUID(),loan_id:crypto.randomUUID(),card_revision:1,loan_revision:1,cycle_revision:1,projection_revision:1,auth_revision:1,generation:1,status:'active',loan_type:'digital'};
const client={send:async(op,p)=>({'auth.options':{kind:'authentication',publicKey:{timeout:60000,challenge:'YWJjZA',allowCredentials:[]}},'auth.complete':{kind:'authenticated'},'cards.mine':{assignments:[row,{...row,number:'T2',loan_type:'physical',generation:null}]},'cards.available':{cards:[]},'cards.detail':{...p,number:p.generation?'T1':'T2',boundary_simplified:[[[9,55],[9.01,55],[9,55.01],[9,55]]]}})[op]};
window.reads=0;
mountPortalLogin(document.querySelector('section'),{accountId:crypto.randomUUID(),createReadyClient:async()=>client,showMap:true,showMine:true,showAvailable:true,autoLoadAvailable:true,renderS12:()=>{reads++},readS12Back:()=>{reads++},mountIbList:()=>({setLanguage(){},setCard(){},clear(){},dispose(){}})});
</script></html>"""
    page = await browser.new_page(viewport={"width": width, "height": 820})
    page.set_default_timeout(5000)
    frontend = Path(__file__).resolve().parents[2] / "portal/frontend"

    async def route_asset(route):
        path = urlsplit(route.request.url).path
        if path == "/":
            await route.fulfill(body=html, content_type="text/html")
        elif path in ("/portal-login.mjs", "/passkey.mjs", "/portal.css"):
            await route.fulfill(path=frontend / path[1:], content_type=(
                "text/css" if path.endswith(".css") else "text/javascript"))
        else:
            await route.abort()

    await page.route("**/*", route_asset)
    await page.goto("https://test.invalid/")
    await page.click("[data-auth-login]")
    await page.click("[data-auth-continue]")
    await page.wait_for_selector('[data-map-index="0"]')
    await page.click(".portal-account-shortcut")
    await expect(page.locator("#portal-account-title")).to_be_focused()
    await expect(page.locator("[data-account-key-help]")).to_be_visible()
    await page.click('[data-territory-tab="mine"]')
    await page.click('[data-map-index="0"]')
    await page.wait_for_selector("[data-map-back-panel]")
    await expect(page.locator(".portal-account-shortcut")).to_be_hidden()
    assert await page.locator(".territory-document-section:visible").count() == 2
    assert await page.evaluate("document.documentElement.scrollWidth <= innerWidth && reads === 0")
    assert (await page.locator("[data-back]").bounding_box())["height"] >= 44
    await page.click("[data-map-close]")
    await page.click('[data-map-index="1"]')
    await page.wait_for_selector("[data-front]")
    await expect(page.locator("[data-map-back-panel]")).to_be_hidden()
    assert await page.evaluate("reads === 0")
    await page.context.close()


async def review_desktop(browser, prefix):
    """Simulate the Supervisor ingress adapter with the real production review routes."""
    from portal import haos_pair_setup as pair
    local, peer = "a"*64, "b"*64
    app = create_preview_app(paired_connection=True, congregation_transport=True,
                             pairing_options={"congregation_peer_transport":True})
    app.state.pair_help = None
    app.state.peer_listener_started = False
    review = app.state.first_review = pair.FirstPortalReview(local)
    page = await browser.new_page(viewport={"width":320,"height":780})
    page.set_default_timeout(5000)

    async def serve(route):
        req = route.request
        url = urlsplit(req.url)
        if url.netloc != "ha-fixture.test" or not url.path.startswith(prefix):
            await route.abort()
            return
        fields = dict(req.headers)
        fields["x-ingress-path"] = prefix
        # The proxy carries the browser's same-origin context, including on WebKit.
        fields.setdefault("sec-fetch-site", "same-origin")
        status, headers, body = await request(app, INGRESS_PEER, "/" + url.path[len(prefix):],
            method=req.method, headers=[(k.encode(),v.encode()) for k,v in fields.items()],
            body=req.post_data_buffer or b"")
        await route.fulfill(status=status, headers={k.decode():v.decode() for k,v in headers.items()}, body=body)

    with patch.object(pair, "portal_setup_fingerprint", return_value=local), \
            patch("portal.haos_deployment.preparation_state", return_value="not_configured"):
        await page.route("**/*", serve)
        await page.goto("https://ha-fixture.test" + prefix)
        await expect(page.locator("[data-portal-pairing-identity]")).to_have_text(local)
        await expect(page.locator("[data-approve]")).to_be_disabled()
        await page.fill("[data-desktop-pin]", peer)
        await page.check("[data-reviewed]")
        assert await page.evaluate("document.documentElement.scrollWidth <= innerWidth")
        await page.click("[data-approve]")
        await expect(page.locator("[role=status]")).to_contain_text("Genstart Desktop")
        assert review.peer == peer and review.approved_tunnel is None
        await page.reload()
        await expect(page.locator("[data-approve]")).to_have_count(0)
    await page.context.close()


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
        await review_desktop(browser, prefix)
        for width in ((320, 1024) if engine == "chromium" else (390,)):
            await reviewed_documents(browser, width)
        await browser.close()


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser()
    parser.add_argument("engine", choices=("chromium", "webkit"))
    asyncio.run(run(parser.parse_args().engine))
