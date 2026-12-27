"""Normal HAOS shell appearance; all data and browser replies are synthetic."""
import os
from pathlib import Path
import re
import unittest


@unittest.skipUnless(os.environ.get("PORTAL_SHELL_BROWSER"), "isolated Portal browser")
class PortalTheme(unittest.TestCase):
    def test_normal_shell_system_and_explicit_theme(self):
        from playwright.sync_api import sync_playwright
        root = Path(__file__).resolve().parents[2] / "portal"
        markup = re.search(r'"""(<!doctype html>.*?)"""\.replace\("__CARD_READS__"',
                           (root / "haos_browser_login.py").read_text(), re.S).group(1)
        markup = markup.replace("__CARD_READS__", "data-reviewed-card-reads data-reviewed-card-actions")
        origin = "https://portal-fictional.example.invalid"
        with sync_playwright() as pw:
            browser = pw.chromium.launch(executable_path=os.environ.get("PORTAL_SHELL_CHROMIUM"))
            try:
                page = browser.new_page(color_scheme="dark", viewport={"width": 320, "height": 750})
                def route(r):
                    path = r.request.url.removeprefix(origin)
                    if path.split("#")[0] == "/":
                        r.fulfill(content_type="text/html", body=markup)
                    elif path == "/haos-sign-in":
                        r.fulfill(json={"descriptor": {}})
                    elif path == "/device-content.mjs":
                        r.fulfill(content_type="text/javascript", body="""export async function createContentClient(){
                          let enrollment=false;
                          return {discard(){},async bootstrap(){},async send(op,body){
                            switch(op){
                              case 'auth.invitation.verify':
                                enrollment = body.invitation_token === '1'.repeat(64);
                                return {kind:enrollment?'recovery_only':'denied'};
                              case 'auth.options':return {kind:enrollment?'registration':'authentication',
                                publicKey:{challenge:'YXNk',allowCredentials:[],timeout:30000}};
                              case 'auth.complete': return {kind:'authenticated'};
                              case 'cards.mine':return {assignments:[{number:'T81',status:'active',loan_type:'digital',visit_count:0}]};
                              default: throw Error('Unexpected synthetic operation');
                            }
                          }};
                        }""")
                    elif path in {"/portal.css", "/haos-login.mjs", "/portal-login.mjs", "/s12-front.mjs", "/passkey.mjs"}:
                        r.fulfill(content_type="text/css" if path.endswith("css") else "text/javascript",
                                  body=(root / "frontend" / path[1:]).read_bytes())
                    else:
                        r.abort()
                page.route("**/*", route)
                page.add_init_script("""Object.defineProperty(navigator.credentials, 'get', {
                  value: async () => ({toJSON: () => ({id:'fictional'})})
                });""")

                def assert_contrast(selector):
                    ratio = page.locator(selector).evaluate(r"""el => {
                      const luminance = color => {
                        const value = color.match(/[\d.]+/g).slice(0,3).map(Number).map(n=>n/255)
                          .map(n=>n<=.04045?n/12.92:((n+.055)/1.055)**2.4);
                        return .2126*value[0]+.7152*value[1]+.0722*value[2];
                      };
                      const fg = luminance(getComputedStyle(el).color);
                      let bg = el;
                      while (getComputedStyle(bg).backgroundColor === 'rgba(0, 0, 0, 0)') bg=bg.parentElement;
                      const back = luminance(getComputedStyle(bg).backgroundColor);
                      return (Math.max(fg,back)+.05)/(Math.min(fg,back)+.05);
                    }""")
                    self.assertGreaterEqual(ratio, 4.5, selector)

                page.goto(origin + "/")
                self.assertTrue(page.get_by_role("heading", name="Du har ikke adgang").is_visible())
                self.assertIn("den browser, du brugte", page.locator("#login-message").inner_text())
                self.assertIn("din menigheds distriktstjener", page.locator("#login-next-help").inner_text())
                self.assertFalse(page.locator("#portal-login").is_visible())
                page.keyboard.press("Tab")
                self.assertTrue(page.get_by_label("Sprog").evaluate("el=>el.matches(':focus-visible')"))
                self.assertTrue(page.evaluate("document.documentElement.scrollWidth === innerWidth"))
                assert_contrast("#login-next-help p")
                page.goto(origin + "/#fictional-malformed-link")
                page.reload()
                self.assertTrue(page.get_by_role("heading", name="Du har ikke adgang").is_visible())
                self.assertFalse(page.locator("#portal-login").is_visible())
                page.goto(origin + "/")
                page.reload()
                theme = page.get_by_label("Tema")
                self.assertEqual(theme.input_value(), "system")
                self.assertEqual(page.locator("body").evaluate("el=>getComputedStyle(el).backgroundColor"),
                                 "rgb(19, 29, 36)")
                assert_contrast("#login-message")
                theme.select_option("light")
                page.reload()
                self.assertEqual(theme.input_value(), "light")
                self.assertEqual(page.locator("body").evaluate("el=>getComputedStyle(el).backgroundColor"),
                                 "rgb(242, 245, 248)")
                assert_contrast("#login-message")
                assert_contrast("#login-next-help p")
                language = page.locator("#language")
                language.select_option("en")
                self.assertTrue(page.get_by_role("heading", name="You don’t have access").is_visible())
                self.assertIn("your congregation’s territory servant", page.locator("#login-next-help").inner_text())
                language.select_option("da")
                theme.select_option("dark")
                page.emulate_media(color_scheme="light")
                page.goto(origin + "/#account=00000000-0000-4000-8000-000000000001&device-key=" + 64*"a")
                page.reload()
                page.locator("[data-auth-invite]").click()
                self.assertEqual(theme.input_value(), "dark")
                assert_contrast("#portal-invitation-code")
                self.assertEqual(page.evaluate("document.documentElement.scrollWidth"), 320)
                for appearance in ("light", "dark"):
                    with self.subTest(appearance=appearance):
                        theme.select_option(appearance)
                        code = page.locator("#portal-invitation-code")
                        code.fill("0" * 64)
                        page.locator("#portal-invitation-form button[type=submit]").click()
                        denied = page.get_by_text("Du har ikke adgang.",exact=False)
                        denied.wait_for()
                        self.assertEqual(code.input_value(), "")
                        assert_contrast("[data-auth-status]")
                        self.assertEqual(page.evaluate("document.documentElement.scrollWidth"), 320)
                        page.locator("[data-auth-invite]").click()
                code.fill("1" * 64)
                page.locator("#portal-invitation-form button[type=submit]").click()
                page.get_by_text("Invitation bekræftet.",exact=False).wait_for()
                self.assertEqual(code.input_value(), "")
                self.assertTrue(page.locator("#portal-invitation-setup-help").is_visible())
                self.assertEqual(page.locator("body").get_attribute("data-theme"),"dark")
                page.reload()
                page.locator("[data-auth-login]").click()
                page.locator("[data-auth-continue]").click()
                page.locator(".territory-list-card").wait_for()
                assert_contrast(".territory-card-fact dt")
                assert_contrast(".territory-list-card .territory-badge")
                assert_contrast('[data-territory-tab="mine"]')
                for width in (320, 1024):
                    page.set_viewport_size({"width": width, "height": 750})
                    self.assertEqual(page.evaluate("document.documentElement.scrollWidth"), width)
                theme.select_option("system")
                self.assertEqual(page.locator("body").evaluate("el=>getComputedStyle(el).backgroundColor"),
                                 "rgb(242, 245, 248)")
            finally:
                browser.close()
