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
          <body class="haos-portal"><main class="frame"><div id="portal-login" class="reviewed-portal-cards"><section class="territory-map">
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
                browser = engine.launch(executable_path=os.environ.get("PORTAL_SHELL_CHROMIUM")
                                        if engine.name == "chromium" else None)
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
                          {address:label,date:'2026-01-02',entry_ref:'1767400000.'+'a'.repeat(64)},
                          {address:'Testvej 2',date:'2026-01-03',entry_ref:'1767400000.'+'b'.repeat(64)}]});
                      window.parts=[
                        mountIbNote(document.querySelector('[data-map-address]'),{addressMode:true,send:()=>{}}),
                        mountIbNote(document.querySelector('[data-map-note]'),{send:()=>{}}),
                        mountProtectedIbList(document.querySelector('[data-map-ib]'),{
                          read,edit:(operation,body)=>new Promise(resolve=>{
                            window.editCall={operation,body};
                            window.finishEdit=()=>resolve({accepted:true,case_revision:1,
                              case_id:'00000000-0000-4000-8000-000000000033'});
                          })})];
                      parts[0].open([{label,address_id:crypto.randomUUID(),address_revision:1}]);
                      parts[1].open();parts[2].setCard({});
                    }""")
                    page.locator('[data-map-ib] button').first.click()
                    page.locator('[data-map-ib] li').nth(1).wait_for()
                    page.locator('input[type=search]').fill('TEST')
                    for lang in ['da','en']:
                        page.evaluate("lang=>parts.forEach(p=>p.setLanguage(lang))",lang)
                        for width,height in [(320,650),(390,820),(820,390),(1280,720)]:
                            with self.subTest(engine=engine.name,language=lang,width=width):
                                page.set_viewport_size(dict(width=width,height=height))
                                self.assertEqual(page.evaluate("()=>document.documentElement.scrollWidth"),width)
                    page.set_viewport_size(dict(width=320,height=650))
                    rows = page.locator('[data-map-ib] li')
                    # Touch controls must keep their actual usable height even
                    # while the long saved address wraps on a phone viewport.
                    sizes = rows.nth(0).locator('button,input[type=date]').evaluate_all(
                        '(controls)=>controls.map(el=>el.getBoundingClientRect().height)')
                    self.assertGreaterEqual(len(sizes), 2)
                    self.assertTrue(all(height >= 44 for height in sizes))
                    rows.nth(0).locator("input").fill("2026-01-10")
                    rows.nth(1).locator("input").fill("2026-01-11")
                    submit = rows.nth(0).get_by_role("button", name="Request date change")
                    submit.focus()
                    submit.press("Enter")
                    pending = rows.nth(0).get_by_role("status")
                    self.assertEqual(pending.inner_text(),"Submitting…")
                    self.assertTrue(pending.evaluate("el=>el===document.activeElement"))
                    rows.nth(1).locator("input").focus()
                    page.evaluate("window.finishEdit()")
                    rows.nth(0).get_by_text("Request received. Awaiting decision.").wait_for()
                    self.assertEqual(rows.nth(0).locator("time").inner_text(),"2026-01-02")
                    self.assertEqual(rows.nth(1).locator("input").input_value(),"2026-01-11")
                    self.assertTrue(rows.nth(1).locator("input").evaluate("el=>el===document.activeElement"))
                    request = page.evaluate("window.editCall")
                    self.assertEqual(request["operation"],"ib.date.requests")
                    self.assertEqual(request["body"]["new_date"],"2026-01-10")
                    self.assertTrue(request["body"]["entry_ref"].endswith("a"*64))
                    page.evaluate("()=>parts.forEach(p=>p.dispose())")
                    self.assertNotIn('TEST-',page.content())
                finally:
                    browser.close()
