"""E67 available-card display accepts only the minimized C17 shape."""
import os
from pathlib import Path
import shutil
import subprocess
import unittest


@unittest.skipUnless(shutil.which("node"), "Node required for Portal browser module")
class AvailableSummaryTests(unittest.TestCase):
    def test_strict_display_shape_no_geometry_or_hidden_ids(self):
        root = Path(__file__).resolve().parents[2]
        script = """
import assert from 'node:assert/strict';
import {projectTerritory, mineCardFacts, availableTerritoryRows as rows, claimReceiptMatches as matches} from './portal/frontend/portal-login.mjs';
assert.equal(projectTerritory([[[10,54],[12,54],[12,55],[10,54]]]).center,'54.50000,11.00000');
assert.equal(projectTerritory([[[179,1],[-179,1],[-179,3],[179,1]]]).center,'2.00000,-180.00000');
assert.equal(projectTerritory([[[10,54],[12,54],[12,55],[11,54]]]),null);
const card={card_id:'00000000-0000-4000-8000-000000000001', number:'E67', name:'Fictional',
            area:'Test', boundary_simplified:[[[1,2]]], visit_count:0, last_completed_date:'2026-12-01',
            card_revision:1, projection_revision:1, generation:1};
assert.deepEqual(rows({cards:[card]}),[{number:'E67',name:'Fictional',area:'Test',visits:0,completed:'2026-12-01'}]);
assert.deepEqual(rows({cards:[]}),[]);
for(const cards of [[{...card,addresses:['synthetic canary']}],[{...card,generation:0}],
                    [{...card,last_completed_date:'2026-02-31'}],[card,card]]){
  assert.throws(()=>rows({cards}),/Unconfirmed/);
}
assert.equal(rows({cards:[{...card,visit_count:null,last_completed_date:null}]})[0].visits,null);
const owned = {...card, issued_date:'2026-12-17', addresses:['private'], loan_id:'private'};
assert.deepEqual(mineCardFacts(owned),{name:'Fictional',area:'Test',visits:0,completed:'2026-12-01',issued:'2026-12-17'});
assert.deepEqual(mineCardFacts({}),{name:'',area:'',visits:null,completed:'',issued:''});
assert.deepEqual(mineCardFacts({ ...owned, area:'a'.repeat(161), visit_count:-1,
  last_completed_date:'2026-02-31', issued_date:'2026-12-1' }),
  {name:'Fictional',area:'',visits:null,completed:'',issued:''});
const {binding}=rows({cards:[card]},true)[0];
assert.deepEqual(Object.keys(binding),['card_id','card_revision','projection_revision','generation']);
const receipt={loan_id:'00000000-0000-4000-8000-000000000002', card_id:card.card_id,
               generation:1, loan_revision:1, cycle_revision:1};
assert.equal(matches(receipt,binding),true);
assert.equal(matches({...receipt,generation:2},binding),false);
assert.equal(matches({...receipt,unwanted:'should fail'},binding),false);
assert.equal(matches({...receipt,loan_id:'not a loan'},binding),false);

"""
        subprocess.run(["node", "--input-type=module", "-e", script], cwd=root,
                       check=True, capture_output=True, text=True)


@unittest.skipUnless(os.environ.get("PORTAL_SHELL_BROWSER"), "isolated portal browser workflow")
class AvailableInitialViewTests(unittest.TestCase):
    def test_available_load_follows_mine_only_after_login(self):
        from playwright.sync_api import sync_playwright

        root = Path(__file__).resolve().parents[2] / "portal" / "frontend"
        origin = "http://localhost:8799"
        with sync_playwright() as pw:
            browser = pw.chromium.launch(executable_path=os.environ.get("PORTAL_SHELL_CHROMIUM"))
            try:
                for auto in (True, False):
                    with self.subTest(auto=auto):
                        page = browser.new_page(viewport={"width": 390, "height": 780})
                        try:
                            def respond(route):
                                url = route.request.url
                                if url == origin + "/":
                                    route.fulfill(content_type="text/html", body=(
                                        "<!doctype html><link rel='stylesheet' href='/portal.css'>"
                                        "<body class='haos-portal'><main id='portal-login'></main></body>"))
                                elif url == origin + "/portal.css":
                                    route.fulfill(content_type="text/css", body=(root / "portal.css").read_text())
                                elif url in [origin + "/" + name for name in ("portal-login.mjs", "passkey.mjs")]:
                                    route.fulfill(content_type="application/javascript",
                                                  body=(root / url.rsplit("/", 1)[1]).read_text())
                                else:
                                    route.abort()
                            page.route("**/*", respond)
                            page.goto(origin)
                            page.evaluate("""async auto => {
                                const {mountPortalLogin} = await import('/portal-login.mjs');
                                window.requests = [];
                                window.mineResult = null;
                                const originalTimer=window.setTimeout;
                                window.setTimeout=(fn,ms,...args)=>originalTimer(fn,
                                  window.availableMode==='timeout'&&ms===10000?25:ms,...args);
                                Object.defineProperty(navigator.credentials, 'get', {
                                  value: async () => ({toJSON: () => ({id:'fictional'})})
                                });
                                mountPortalLogin(document.querySelector('main'),{
                                  accountId:'00000000-0000-4000-8000-000000000001',
                                  showMine:true, showAvailable:true, showMap:true, autoLoadAvailable:auto,
                                  showActions:auto, returnOnly:false, reviewOnReturn:auto,
                                  renderS12:auto ? async()=>document.createElement('canvas') : null,
                                  createReadyClient:async () => ({discard(){}, async send(op,body,_retry,signal) {
                                    requests.push(op);
                                    if (op==='auth.options') return {kind:'authentication',
                                      publicKey:{challenge:'YXNk',allowCredentials:[],timeout:30000}};
                                    if (op==='auth.complete') return {kind:'authenticated'};
                                    if (op==='cards.mine') {
                                      if (window.rejectRetainedMineOnce) {
                                        window.rejectRetainedMineOnce=false;
                                        return {status:'rejected'};
                                      }
                                      if (window.mineResult === 'failed') throw new Error('Unconfirmed list');
                                      if (window.mineResult) return window.mineResult;
                                      return new Promise(resolve => {
                                        window.finishMine = () => resolve({assignments:[]});
                                      });
                                    }
                                    if (op==='cards.available') {
                                      if (window.availableMode==='invalid') return {};
                                      if (window.availableMode==='timeout') return new Promise((_,reject)=>
                                        signal.addEventListener('abort',()=>reject(Error('synthetic-private-message'))));
                                      return {cards:window.offer||[]};
                                    }
                                    if (op==='cards.claim') {
                                      window.offer=null;
                                      return {loan_id:'00000000-0000-4000-8000-000000000023',
                                        card_id:body.card_id,generation:body.generation,
                                        loan_revision:1,cycle_revision:1};
                                    }
                                    if (op==='cards.detail') {
                                      if (window.showMapContent) return {...body,number:'T81',
                                        boundary_simplified:[[[9,55],[9.1,55],[9.1,55.1],[9,55]]]};
                                      return new Promise(resolve => {
                                        window.finishMap = () => resolve({status:'rejected'});
                                      });
                                    }
                                    if (op==='loans.retain') {
                                      window.retainChoice = body;
                                      return new Promise(resolve => {
                                        window.finishRetain = () => resolve({
                                          loan_id:body.loan_id,card_id:body.card_id,generation:body.generation,
                                          loan_revision:body.loan_revision+1,cycle_revision:body.cycle_revision+1,
                                          retained:true,event_id:'00000000-0000-4000-8000-000000000024'
                                        });
                                      });
                                    }
                                    if (op==='loans.return') {
                                      window.returnChoice = body;
                                      return new Promise(resolve => {
                                        window.finishReturn = () => resolve({
                                          ...window.returnChoice,
                                          loan_revision:window.returnChoice.loan_revision+1,closed:true
                                        });
                                      });
                                    }
                                    throw new Error('Unexpected request');
                                  }})
                                });
                            }""", auto)
                            self.assertEqual(page.evaluate("requests"), [])
                            self.assertFalse(page.locator("[data-available]").is_visible())
                            page.locator("[data-auth-login]").click()
                            page.locator("[data-auth-continue]").click()
                            page.wait_for_function("typeof window.finishMine === 'function'")
                            self.assertEqual(page.evaluate("requests"),
                                             ["auth.options", "auth.complete", "cards.mine"])
                            page.evaluate("window.finishMine()")
                            page.get_by_text("Du har ingen aktive distrikter.").wait_for()
                            if auto:
                                mine_tab = page.get_by_role("button", name="Mine kort",exact=True)
                                self.assertEqual(mine_tab.get_attribute("aria-current"),"page")
                                nav = page.get_by_role("navigation",name="Portal-navigation")
                                self.assertEqual(nav.evaluate("el=>getComputedStyle(el).position"),"fixed")
                                self.assertAlmostEqual(nav.evaluate("el=>el.getBoundingClientRect().bottom"),780)
                                self.assertGreaterEqual(mine_tab.bounding_box()["height"],44)
                                self.assertEqual(mine_tab.evaluate("el=>getComputedStyle(el).color"),"rgb(40, 102, 78)")
                                self.assertEqual(page.evaluate("document.documentElement.scrollWidth"),390)
                                self.assertFalse(page.locator("[data-available]").is_visible())
                                page.get_by_role("button",name="Ledige kort",exact=True).click()
                                page.get_by_text("Der er ingen ledige digitale kort.").wait_for()
                                page.get_by_role("button",name="Min konto",exact=True).click()
                                page.get_by_role("heading",name="Min konto",exact=True).wait_for()
                                self.assertTrue(page.locator("[data-auth-logout]").is_visible())
                                guidance = page.locator(".territory-account-guidance")
                                self.assertTrue(guidance.is_visible())
                                self.assertEqual(guidance.evaluate("el=>getComputedStyle(el).backgroundColor"),"rgb(246, 247, 243)")
                                mine_tab.click()
                            else:
                                self.assertNotIn("cards.available", page.evaluate("requests"))
                                page.locator("[data-available-load]").click()
                                page.get_by_text("Der er ingen ledige digitale kort.").wait_for()
                            self.assertEqual(page.evaluate("requests")[-2:],
                                             ["cards.mine", "cards.available"])
                            refresh = page.get_by_role("button", name="Opdatér Mine distrikter")
                            page.evaluate("""window.mineResult = {assignments:[{
                                number:'T81', status:'active', loan_type:'digital',
                                card_id:'00000000-0000-4000-8000-000000000022',
                                loan_id:'00000000-0000-4000-8000-000000000023',
                                card_revision:1, loan_revision:1, cycle_revision:1,
                                projection_revision:1, auth_revision:1, generation:1,
                                issued_date:'2026-12-25',visit_count:0,last_completed_date:'2026-12-17'
                            }]}""")
                            refresh.click()
                            card = page.get_by_text("Distrikt T81", exact=True)
                            card.wait_for()
                            if auto:
                                visual_card = page.locator("[data-mine-list] .territory-list-card")
                                visual_card.locator("dd").get_by_text("2026-12-25", exact=True).wait_for()
                                self.assertFalse(page.locator("[data-auth-login]").is_visible())
                                self.assertFalse("cards.detail" in page.evaluate("requests"))
                                self.assertEqual(visual_card.locator("svg,canvas,img").count(), 0)
                                for width in (390,1024):
                                    page.set_viewport_size({"width":width,"height":780})
                                    self.assertEqual(visual_card.locator(".territory-list-cover").bounding_box()["height"],115)
                                    self.assertEqual(visual_card.locator(".territory-list-body").evaluate(
                                        "el=>getComputedStyle(el).padding"),"12px")
                                page.set_viewport_size({"width":390,"height":780})
                            else:
                                page.get_by_text("Udleveret: 2026-12-25", exact=True).wait_for()
                            card_map = page.get_by_role("button", name="Vis kort · Distrikt T81")
                            if auto:
                                self.assertEqual(card_map.evaluate("el=>getComputedStyle(el).backgroundColor"),"rgb(255, 255, 255)")
                            card_map.click()
                            page.wait_for_function("typeof window.finishMap === 'function'")
                            page.get_by_role("button",name="Tilbage til Mine distrikter",exact=True).click()
                            self.assertTrue(card_map.evaluate("el=>el===document.activeElement"))
                            self.assertEqual(card_map.get_attribute("aria-disabled"),"true")
                            page.evaluate("window.finishMap()")
                            page.wait_for_function("document.querySelector('[data-map-index]').getAttribute('aria-disabled') === 'false'")
                            self.assertTrue(card_map.evaluate("el=>el===document.activeElement"))
                            if auto:
                                page.evaluate("window.showMapContent=true")
                                card_map.click()
                                cover = page.locator(".territory-detail-cover")
                                sheet = page.locator("[data-map-documents]")
                                sheet.wait_for()
                                self.assertTrue(cover.locator("[data-map-viewport]").is_visible())
                                self.assertTrue(cover.locator(".territory-map-openers [data-map-google]").is_visible())
                                self.assertTrue(sheet.get_by_role("heading",name="S-12-forside",exact=True).is_visible())
                                self.assertNotIn("cards.s12",page.evaluate("requests"))
                                for width in (320,1024):
                                    page.set_viewport_size({"width":width,"height":780})
                                    self.assertEqual(page.evaluate("document.documentElement.scrollWidth"),width)
                                    facts = cover.locator("[data-map-facts] .territory-card-facts")
                                    self.assertEqual(facts.locator("dd").all_text_contents(),
                                                     ["0","2026-12-17","2026-12-25"])
                                    self.assertTrue(facts.evaluate("""el => {
                                        const bounds = [...el.children].map(x => x.getBoundingClientRect());
                                        return getComputedStyle(el).display === 'grid' &&
                                            bounds.every(b => b.top === bounds[0].top && Math.abs(b.width - bounds[0].width) < 1) &&
                                            el.scrollWidth === el.clientWidth;
                                    }"""))
                                page.get_by_role("button",name="Stor visning",exact=True).click()
                                dialog = page.locator("dialog[data-map-dialog][open]")
                                self.assertTrue(dialog.locator("[data-map-viewport]").is_visible())
                                page.get_by_role("button",name="Luk stor visning",exact=True).click()
                                self.assertTrue(cover.locator("[data-map-viewport]").is_visible())
                                detail_actions = page.get_by_role("region",name="Hvad vil du gøre med kortet?")
                                controls = detail_actions.locator("[data-map-loan]")
                                self.assertEqual(controls.evaluate_all("xs=>xs.map(x=>x.dataset.mapLoan)"),["return","retain"])
                                self.assertLess(controls.nth(0).bounding_box()["y"], controls.nth(1).bounding_box()["y"])
                                retain_detail = detail_actions.get_by_role("button",name="Meld gennemgået og behold kort")
                                self.assertGreaterEqual(retain_detail.bounding_box()["height"],44)
                                retain_detail.click()
                                self.assertFalse(sheet.is_visible())
                                self.assertFalse(detail_actions.is_visible())
                                self.assertNotIn("loans.retain",page.evaluate("requests"))
                                retain_prompt = page.get_by_role("button", name="Bekræft gennemgang")
                                retain_prompt.click()
                                page.wait_for_function("typeof window.finishRetain === 'function'")
                                self.assertTrue(retain_prompt.is_disabled())
                                self.assertFalse(page.evaluate("Object.hasOwn(retainChoice,'complete')"))
                                self.assertEqual(page.evaluate("requests.filter(x=>x==='loans.retain').length"), 1)
                                page.evaluate("""Object.assign(mineResult.assignments[0],
                                    {cycle_revision:2,loan_revision:2});
                                    window.rejectRetainedMineOnce=true; finishRetain()""")
                                page.get_by_text("Gennemgangen er gemt i Portal, og du beholder kortet.",exact=False).wait_for()
                                page.get_by_text("Dine distrikter kunne ikke hentes sikkert.",exact=True).wait_for()
                                self.assertFalse(card.is_visible())
                                card.wait_for()
                                self.assertEqual(page.evaluate("requests.slice(-3)"),
                                                 ["loans.retain","cards.mine","cards.mine"])
                                page.get_by_role("button", name="Aflever kort · Distrikt T81").click()
                                page.get_by_text("Kortet afleveres uden at registrere en gennemgang.",exact=False).wait_for()
                                checked = page.get_by_role("checkbox", name="Markér som gennemgået")
                                self.assertFalse(checked.is_checked())
                                checked.check()
                                page.get_by_text("dagens dato registreres som gennemgang",exact=False).wait_for()
                                checked.uncheck()
                                page.get_by_text("Kortet afleveres uden at registrere en gennemgang.",exact=False).wait_for()
                                confirm = page.get_by_role("button", name="Bekræft aflevering")
                                confirm.click()
                                page.wait_for_function("typeof window.finishReturn === 'function'")
                                self.assertTrue(confirm.is_disabled())
                                self.assertFalse(page.evaluate("window.returnChoice.complete"))
                                self.assertEqual(page.evaluate("window.returnChoice.loan_revision"),2)
                                self.assertEqual(page.evaluate("window.returnChoice.cycle_revision"),2)
                                self.assertEqual(page.evaluate("requests.filter(x=>x==='loans.return').length"), 1)
                                page.evaluate("window.beforeReturn = mineResult; window.mineResult = {assignments:[]}; finishReturn()")
                                page.get_by_text("Afleveringen er gemt i Portal.", exact=False).wait_for()
                                page.get_by_text("Du har ingen aktive distrikter.").wait_for()
                                self.assertFalse(card.is_visible())
                                page.evaluate("window.mineResult = beforeReturn")
                                refresh.click()
                                card.wait_for()
                            page.evaluate("window.mineResult = 'failed'")
                            refresh.click()
                            page.get_by_text("Dine distrikter kunne ikke hentes sikkert.",exact=True).wait_for()
                            self.assertFalse(card.is_visible())
                            self.assertEqual(page.locator("[data-mine-status]").get_attribute("data-read-failure"),"request-rejected")
                            if auto:
                                page.locator("[data-mine-help]").get_by_text(
                                    "Listen blev ikke hentet.", exact=False).wait_for()
                            page.evaluate("window.mineResult = {assignments:[]}")
                            page.locator("[data-mine-retry]").click()
                            page.get_by_text("Du har ingen aktive distrikter.").wait_for()
                            if auto:
                                page.get_by_text("Kun digitale udleveringer vises her.",exact=False).wait_for()
                                page.evaluate("""window.offer = [{
                                  card_id:'00000000-0000-4000-8000-000000000022',
                                  number:'T81',name:'Fiktiv',area:'Nord',boundary_simplified:[],
                                  visit_count:4,last_completed_date:null,card_revision:1,
                                  projection_revision:1,generation:1
                                }]""")
                                available_tab = page.get_by_role("button",name="Ledige kort",exact=True)
                                available_tab.click()
                                page.locator("[data-available-load]").click()
                                take = page.get_by_role("button",name="Tag kort · Distrikt T81",exact=True)
                                self.assertEqual(take.evaluate("el=>getComputedStyle(el).backgroundColor"),"rgb(40, 102, 78)")
                                take.click()
                                page.get_by_role("button",name="Bekræft udlevering",exact=True).click()
                                receipt = page.get_by_text("Kortet er gemt i Portal. Desktop synkroniserer særskilt.",exact=True)
                                receipt.wait_for()
                                self.assertEqual(receipt.count(),1)
                                self.assertEqual(mine_tab.get_attribute("aria-current"),"page")
                                available_tab.click()
                                page.locator("[data-available-load]").click()
                                page.get_by_text("Der er ingen ledige digitale kort.",exact=True).wait_for()
                                status = page.locator("[data-available-status]")
                                for mode, failure in [("invalid","response-validation"),("timeout","timeout")]:
                                    page.evaluate("mode=>window.availableMode=mode",mode)
                                    page.locator("[data-available-load]").click()
                                    status.get_by_text("Ledige kort kunne ikke hentes sikkert.", exact=True).wait_for()
                                    self.assertEqual(status.get_attribute("data-read-failure"),failure)
                                self.assertNotIn("synthetic-private-message",page.content())
                                page.evaluate("window.availableMode=null")
                                page.locator("[data-available-load]").click()
                                status.get_by_text("Der er ingen ledige digitale kort.",exact=True).wait_for()
                                self.assertIsNone(status.get_attribute("data-read-failure"))
                        finally:
                            page.close()
            finally:
                browser.close()
