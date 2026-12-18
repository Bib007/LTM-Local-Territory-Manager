"""E68: long synthetic address labels must wrap without widening the viewport."""
import os
from pathlib import Path
import unittest


@unittest.skipUnless(os.environ.get("PORTAL_SHELL_BROWSER") == "1", "Browser fixture")
class MobileIbLayout(unittest.TestCase):
    def test_mobile_and_desktop(self):
        from playwright.sync_api import sync_playwright
        base = Path(__file__).resolve().parents[2] / "portal/frontend"
        html = """<!doctype html><html lang="da">
          <meta name="viewport" content="width=device-width, initial-scale=1">
          <link rel="stylesheet" href="/portal.css">
          <main class="frame"><div id="portal-login"><section class="territory-map">
          <section data-map-address></section><section data-map-note></section>
          <div data-map-ib></div></section></div></main></html>"""

        def route(request):
            name = request.request.url.split('/')[-1]
            if not name:
                request.fulfill(body=html,content_type='text/html')
            elif name in ['portal.css','ib-note.mjs','protected-ib-list.mjs']:
                request.fulfill(body=(base/name).read_bytes(),
                                content_type='text/css' if name.endswith('.css') else 'text/javascript')
            else:
                request.abort()

        with sync_playwright() as pw:
            engines = [pw.chromium]
            if os.environ.get("PORTAL_TEST_WEBKIT") == "1":
                engines.append(pw.webkit)
            for engine in engines:
                browser = engine.launch()
                try:
                    page = browser.new_page(viewport={'width':320,'height':650},has_touch=True,is_mobile=True)
                    page.set_default_timeout(6000)
                    page.route('**/*',route)
                    page.goto('https://fictional.example.invalid/')
                    page.evaluate("""async()=>{
                      const {mountIbNote}=await import('/ib-note.mjs');
                      const {mountProtectedIbList}=await import('/protected-ib-list.mjs');
                      const label='TEST-'+('a'.repeat(240));
                      const read=async()=>({state:'ready',entries:[
                          {address:label,date:'2026-01-02',entry_ref:'1767400000.'+'a'.repeat(64)}]});
                      window.parts=[
                        mountIbNote(document.querySelector('[data-map-address]'),{addressMode:true,send:()=>{}}),
                        mountIbNote(document.querySelector('[data-map-note]'),{send:()=>{}}),
                        mountProtectedIbList(document.querySelector('[data-map-ib]'),{read,edit:()=>{}})];
                      parts[0].open([{label,address_id:crypto.randomUUID(),address_revision:1}]);
                      parts[1].open();parts[2].setCard({});
                    }""")
                    page.locator('[data-map-ib] button').first.click()
                    page.locator('[data-map-ib] li').wait_for()
                    page.locator('input[type=search]').fill('TEST')
                    for lang in ['da','en']:
                        page.evaluate("lang=>parts.forEach(p=>p.setLanguage(lang))",lang)
                        for width,height in [(320,650),(390,820),(820,390),(1280,720)]:
                            with self.subTest(engine=engine.name,language=lang,width=width):
                                page.set_viewport_size(dict(width=width,height=height))
                                self.assertEqual(page.evaluate("()=>document.documentElement.scrollWidth"),width)
                    page.evaluate("()=>parts.forEach(p=>p.dispose())")
                    self.assertNotIn('TEST-',page.content())
                finally:
                    browser.close()
