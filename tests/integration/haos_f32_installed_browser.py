"""Opt-in F32 rehearsal through both Supervisor-started apps."""
import base64
import json
import re
from time import monotonic, sleep, time
from urllib.parse import parse_qs, urlsplit

from f32_supervisor_mail import KEY, ORIGINAL, REPLACEMENT
from haos_normal_browser_journey import _GET
from haos_supervisor_desktop_browser import FETCH, ORIGIN
from portal.haos_deployment import BETA_ORIGIN
from portal.invitations import TTL as INVITATION_TTL


def open_portal_admin(page, phase):
    """Navigate only after known onboarding/recap overlays have closed."""
    from playwright.sync_api import TimeoutError as BrowserTimeout

    welcome = page.locator("#dialog[open] [data-profile=welcome-done]")
    recap = page.locator("#dialog[open] [data-recap-modal]")
    nav = page.locator("#nav").get_by_role("button", name="Portal", exact=True)
    publisher = page.locator("[data-portal-admin-page] #portalPublisher")
    for _ in range(3):
        if welcome.is_visible():
            phase("desktop-close-profile-welcome")
            welcome.click()
            welcome.wait_for(state="hidden")
        if recap.is_visible():
            phase("desktop-close-login-recap")
            page.keyboard.press("Escape")
            recap.wait_for(state="hidden")
        try:
            nav.click(timeout=3500)
            publisher.wait_for(timeout=3500)
            return
        except BrowserTimeout:
            # Since-login opens after an async read. Retry only the
            # read-only navigation, and only if a known overlay intervened.
            if not (welcome.is_visible() or recap.is_visible()):
                if page.locator("#dialog[open]").is_visible():
                    phase("desktop-unrecognized-dialog")
                else:
                    phase("desktop-portal-admin-not-ready")
                raise
    raise RuntimeError("Desktop onboarding or login recap still blocks navigation")


def run_reset_browser(transport, desktop_context, old_context, new_context, *,
                      administrator, publisher, private_response, take_invitation, paper_snapshot,
                      migrate_options=None, verify_mail_budget=None, stop_fixture_portal=None):
    """No browser request reaches the public network; use existing private relays."""
    desktop = desktop_context.new_page()
    desktop.add_init_script("localStorage.setItem('ltm-language','da')")
    desktop.set_default_timeout(16000)
    boot = {"watch":True,"posted":False,"login_ok":False,"cookie_set":False,
            "forwarded":False,"document":"absent","state":"absent","script_error":False}
    cookie_name = "ltm_profiles_beta"

    def category(status):
        return str(status) if status in (200,301,302,400,401,403,404,429,500,503) else "other"

    def observe(req,path,status,headers,body):
        if not boot["watch"]:
            return
        if req.method == "POST" and path == "/api/login":
            boot["posted"] = True
            try:
                data = json.loads(body)
            except (ValueError,UnicodeError):
                data = None
            boot["login_ok"] = status == 200 and type(data) is dict and data.get("ok") is True
            boot["cookie_set"] = any(k.lower()=="set-cookie" and v.startswith(cookie_name+"=")
                                     for k,v in headers.items())
            print("F32 login receipt: http-" + category(status)
                  + " json-" + ("ok" if boot["login_ok"] else "not-ok")
                  + " cookie-" + ("set" if boot["cookie_set"] else "missing") + ".", flush=True)
        elif boot["posted"] and req.method == "GET":
            if path in ("/","/api/state"):
                boot["forwarded"] |= any(c.strip().startswith(cookie_name+"=")
                    for c in req.all_headers().get("cookie","").split(";"))
                if path == "/":
                    boot["document"] = category(status)
                else:
                    boot["state"] = category(status)
                    if status == 200:
                        try:
                            data = json.loads(body)
                        except (ValueError,UnicodeError):
                            data = None
                        boot["state"] = ("200-profile" if type(data) is dict and type(data.get("profile")) is dict
                                         else "200-no-profile")
            elif req.resource_type == "script" and status >= 400:
                boot["script_error"] = True

    def summarize_boot():
        try:
            accepted = any(c["name"] == cookie_name for c in desktop_context.cookies(ORIGIN))
        except Exception:
            accepted = False
        print("F32 boot: cookie-" + ("accepted" if accepted else "not-observed")
              + " forwarded-" + ("yes" if boot["forwarded"] else "no")
              + " document-" + boot["document"] + " state-" + boot["state"]
              + " script-error-" + ("yes" if boot["script_error"] else "no") + ".", flush=True)
        for label, selector in (("login-form","#loginName"),("welcome","#dialog[open] [data-profile=welcome-done]"),
                                ("recap","#dialog[open] [data-recap-modal]"),("startup-error",".startupError"),
                                ("nav","#nav button:visible")):
            try:
                if desktop.locator(selector).first.is_visible():
                    print("F32 boot visible: " + label + ".", flush=True)
            except Exception:
                pass

    def desktop_relay(route):
        req = route.request
        url = urlsplit(req.url)
        if f"{url.scheme}://{url.netloc}" != ORIGIN or req.method not in ("GET", "POST"):
            route.abort()
            return
        path = url.path or "/"
        if url.query:
            path += "?" + url.query
        body = base64.b64encode(req.post_data_buffer or b"").decode()
        packet = json.dumps([req.method, path, list(req.all_headers().items()), body]).encode()
        result = transport.command("desktop", "python3", "-c", FETCH, data=packet, timeout=12)
        status, headers, raw = json.loads(result.stdout)
        body_decoded = base64.b64decode(raw, validate=True)
        observe(req,path,status,headers,body_decoded)
        route.fulfill(status=status, headers=headers, body=body_decoded)

    def reply_for(path):
        return desktop.expect_response(lambda r: r.url == ORIGIN + path and r.request.method == "POST")

    def receipt(response, accepted):
        """Return actual response; log only fixed result enums and HTTP categories."""
        if response.status != 200:
            category = response.status if response.status in (400, 401, 403, 409, 429, 500, 503) else "other"
            print("F32 HTTP result: " + str(category) + ".", flush=True)
            raise ValueError("F32 installed action refused")
        try:
            data = response.json()
        except ValueError:
            print("F32 result: invalid-json.", flush=True)
            raise
        allowed = {"preview_only", "recipient_reviewed", "mail_accepted", "mail_not_sent",
                   "mail_rejected", "mail_unknown", "not_sent", "receipt_unknown", "enabled", "saved_locally"}
        status = data.get("status") if type(data) is dict else None
        code = status if type(status) is str and status in allowed else "unexpected"
        print("F32 result: " + code + ".", flush=True)
        if code != accepted:
            raise ValueError("F32 installed action not confirmed")
        return data

    def invite(recipient, reset=False, *, offline=False, current_link=None):
        for delay in (350, 600, 950, 1400, 0):
            result = attempt_invite(recipient, reset, offline=offline, current_link=current_link)
            if result is not probe_busy:
                return result
            if not delay:
                raise ValueError("F32 contention did not clear before the reviewed send")
            desktop.wait_for_timeout(delay)

    probe_busy = object()

    def attempt_invite(recipient, reset=False, *, offline=False, current_link=None):
        nonlocal steps
        prefix = "desktop-reset-" if reset else "desktop-original-"
        form = desktop.locator("#portalPublisherPreviewForm")
        steps = phase(prefix + "publisher-preview")
        form.locator("#portalPublisher").select_option(publisher)
        with reply_for("/api/portal/publisher-preview") as preview:
            form.locator("button[type=submit]").first.click()
        if receipt(preview.value, "preview_only").get("publisher_id") != publisher:
            raise ValueError("F32 preview did not select the exact publisher")
        if reset:
            steps = phase(prefix + "authorization-preview")
            with reply_for("/api/portal/publisher-preview") as reply:
                form.locator("[data-publisher-reset]").click()
            if receipt(reply.value, "preview_only").get("reset") is not True:
                raise ValueError("F32 installed Desktop did not authorize reset")
        steps = phase(prefix + "review-address")
        form.locator("#portalInviteAddress").fill(recipient)
        send = form.locator("[data-send-invite-mail]")
        with reply_for("/api/portal/publisher-confirm") as review:
            send.click()
        if receipt(review.value, "recipient_reviewed").get("recipient") != recipient:
            raise ValueError("F32 installed Desktop did not review the fictional address")
        # The HTTP response can arrive before the stock form finishes applying
        # the reviewed address and rotating its one-use confirmation permit.
        form.locator("#portalInviteAddress[readonly]").wait_for()
        if offline:
            steps=phase("desktop-stop-portal-before-confirmed-send")
            stop_fixture_portal()
        steps = phase(prefix + "submit-once")
        desktop.once("dialog", lambda dialog: dialog.accept())
        with reply_for("/api/portal/publisher-confirm") as submitted:
            send.click()
        # Exact pre-commit contention. The application clears the displayed
        # review on any submission, so rerun the ordinary review before clicking.
        # Do not retry unknown, ambiguous, or provider responses.
        if (not offline and submitted.value.status == 400
                and submitted.value.json() == {"error": "En forbindelsestest kører allerede."}):
            print("F32 send refused before commit: connection probe busy.", flush=True)
            return probe_busy
        if offline:
            if submitted.value.status!=403:
                raise ValueError("Offline Portal did not refuse the reviewed mail submission")
            if submitted.value.json()!={"error":"Du har ikke rettighed til denne handling."}:
                raise ValueError("Offline attempt returned unexpected data")
            return
        receipt(submitted.value, "mail_accepted")
        if current_link is not None:
            # Read the actual envelope from the no-network provider seam.
            # The stock Portal handoff may have been collected during reissue.
            steps = phase("desktop-fake-provider-read-unused-envelope")
            accepted_at = monotonic()
            account = parse_qs(urlsplit(current_link).fragment, strict_parsing=True).get("account", [])
            if (not reset or len(account) != 1
                    or re.fullmatch(r"[a-f0-9-]{36}", account[0]) is None):
                raise ValueError("Invalid fixture expiry account")
            handoff = json.loads(transport.command(
                "desktop", "python3", "-I", "/opt/distrikt/f32_supervisor_mail.py",
                "--take-f32", account[0], timeout=20,
            ).stdout)
            if (type(handoff) is not dict or set(handoff) != {"account", "link", "code", "recipient"}
                    or handoff["account"] != account[0] or handoff["recipient"] != recipient
                    or type(handoff["code"]) is not str
                    or re.fullmatch(r"[a-f0-9]{64}", handoff["code"]) is None):
                raise ValueError("Invalid disposable provider envelope")
            return dict(handoff, accepted_at=accepted_at)
        if not reset:
            steps = phase(prefix + "enable-access")
            for delay in (350, 600, 950, 1400, 0):
                with reply_for("/api/portal/publisher-access") as activated:
                    button = form.locator('[data-publisher-access="enabled"]')
                    desktop.once("dialog", lambda dialog: dialog.accept())
                    button.click()
                if not (delay and activated.value.status == 400
                        and activated.value.json() == {"error": "En forbindelsestest kører allerede."}):
                    break
                desktop.wait_for_timeout(delay)
            receipt(activated.value, "enabled")
        steps = phase(prefix + "read-handoff")
        return take_invitation()

    def portal_page(context):
        page = context.new_page()
        page.set_default_timeout(16000)
        cdp = context.new_cdp_session(page)
        cdp.send("WebAuthn.enable")
        authenticator = cdp.send("WebAuthn.addVirtualAuthenticator", {"options": {
            "protocol": "ctap2", "transport": "internal", "hasResidentKey": True,
            "hasUserVerification": True, "isUserVerified": True, "automaticPresenceSimulation": True,
        }})["authenticatorId"]

        def relay(route):
            req = route.request
            url = urlsplit(req.url)
            path = url.path or "/"
            if (f"{url.scheme}://{url.netloc}" != BETA_ORIGIN or url.query
                    or not (req.method == "GET" and path in _GET
                            or req.method == "POST" and path == "/v1/content")):
                route.abort()
                return
            status, headers, body = private_response(req.method, path, req.all_headers(),
                                                      req.post_data_buffer or b"")
            route.fulfill(status=status, headers=headers, body=body)

        def ids():
            result = cdp.send("WebAuthn.getCredentials", {"authenticatorId": authenticator})
            return {item["credentialId"] for item in result["credentials"]}

        page.route("**/*", relay)
        return page, ids

    def open_entry(page, handoff):
        page.goto(handoff["link"], wait_until="domcontentloaded")
        page.locator("#language").select_option("en")
        page.locator("#portal-login[data-reviewed-card-actions]").wait_for()

    def enter_code(page, code):
        page.get_by_role("button", name="I have an invitation", exact=True).click()
        page.get_by_label("Invitation code", exact=True).fill(code)
        page.get_by_role("button", name="Verify invitation", exact=True).click()

    def deny(page):
        page.get_by_text("Access could not be verified.", exact=False).wait_for()

    def phase(name):
        print("F32 checkpoint: " + name + ".", flush=True)
        return name

    def open_desktop():
        nonlocal steps
        steps = phase("desktop-auth-navigate")
        entry = desktop.goto(ORIGIN, wait_until="domcontentloaded")
        if entry is None or entry.status != 200:
            raise RuntimeError("F32 installed Desktop entry not available")
        steps = phase("desktop-auth-form-or-session")
        # Same installed startup readiness as the F71 Desktop browser. A
        # rendered navigation means there is no login form to fill.
        desktop.locator("#loginName:visible, #nav button:visible").first.wait_for()
        name = desktop.locator("#loginName")
        if name.is_visible():
            steps = phase("desktop-auth-form")
            name.fill("TEST HAOS Admin")
            desktop.locator("#loginPassword").fill(administrator)
            steps = phase("desktop-auth-submit-and-receipt")
            with reply_for("/api/login") as logged_in:
                desktop.locator("#loginForm button[type=submit]").click()
            if logged_in.value.status != 200 or not boot["login_ok"] or not boot["cookie_set"]:
                raise ValueError("F32 installed Desktop login failed")
            phase("desktop-auth-receipt-ok")
        else:
            phase("desktop-auth-existing-navigation")
        steps = phase("desktop-authenticated-nav")
        desktop.locator("#nav button:visible").first.wait_for(timeout=30000)
        summarize_boot()
        boot["watch"] = False
        steps = phase("desktop-open-portal-admin")
        open_portal_admin(desktop, phase)

    def mail_setting(action, mode):
        button = desktop.locator('[data-portal-mail-setting="' + action + '"]')
        for delay in (350, 600, 950, 1400, 0):
            if action == "configure":
                desktop.locator("#portalBrevoKey").fill(KEY)
            if action != "status":
                desktop.once("dialog", lambda dialog: dialog.accept())
            with reply_for("/api/portal/invite-mail-settings") as response:
                button.click()
            status = response.value.status
            try:
                packet = response.value.json()
            except ValueError:
                packet = None
            # This exact refusal precedes all changes and never sends mail.
            contention = status == 400 and packet == {"error":"En forbindelsestest kører allerede."}
            if not contention or not delay:
                break
            desktop.wait_for_timeout(delay)
        actual = packet.get("mode") if type(packet) is dict else None
        known_mode = actual if actual in ("legacy","reviewed","unconfigured","paused") else "unexpected"
        shape = "mode-only" if type(packet) is dict and set(packet) == {"mode"} else "other"
        print("F32 mail settings receipt: http-" + category(status) + " mode-" + known_mode
              + " shape-" + shape + " probe-busy-" + ("yes" if contention else "no") + ".", flush=True)
        if status != 200 or packet != {"mode": mode}:
            raise ValueError("Installed Desktop did not confirm the expected mail mode")
        button.wait_for(state="hidden" if action == "use_existing" else "visible")

    desktop.route("**/*", desktop_relay)
    steps = phase("desktop-auth-navigate")
    try:
        open_desktop()
        if migrate_options is None:
            steps = phase("desktop-mock-mail-configure")
            desktop.locator("#portalBrevoKey").fill(KEY)
            mail_setting("configure", "reviewed")
        else:
            steps = phase("legacy-mail-verify-mounted-options-before-adoption")
            verify_mail_budget(expected=0, legacy=True)
            steps = phase("legacy-mail-status-before-adoption")
            mail_setting("status", "legacy")
            steps = phase("legacy-mail-adopt-once")
            mail_setting("use_existing", "reviewed")
            steps = phase("legacy-mail-no-send-after-adoption")
            verify_mail_budget(expected=0, legacy=True)
            steps = phase("legacy-mail-restart-desktop-only")
            migrate_options()
            verify_mail_budget(expected=0, legacy=False)
            desktop_context.clear_cookies()
            boot.update(watch=True,posted=False,login_ok=False,cookie_set=False,
                        forwarded=False,document="absent",state="absent",script_error=False)
            open_desktop()
            steps = phase("legacy-mail-reviewed-after-restart")
            mail_setting("status", "reviewed")
            desktop.locator('[data-portal-mail-setting="pause"]').wait_for()
            if desktop.locator('[data-portal-mail-setting="use_existing"]').is_visible():
                raise ValueError("Adopted settings unexpectedly require legacy migration again")
        steps = phase("desktop-original-paper-snapshot")
        before = paper_snapshot()
        original = invite(ORIGINAL if migrate_options is None else REPLACEMENT)
        steps = phase("portal-original-open-origin")
        old, old_ids = portal_page(old_context)
        open_entry(old, original)
        steps = phase("portal-original-fill-and-submit-code")
        enter_code(old, original["code"])
        steps = phase("portal-original-code-confirmation")
        old.get_by_text("Invitation verified. Now create a passkey.", exact=True).wait_for()
        steps = phase("portal-original-create-passkey")
        old.get_by_role("button", name="Continue on this device", exact=True).click()
        steps = phase("portal-original-session-confirmation")
        old.locator("#portal-login[data-auth-state=confirmed]").wait_for()
        original_key = old_ids()
        if len(original_key) != 1:
            raise ValueError("F32 original fictional key was not registered")
        if migrate_options is not None:
            steps = phase("legacy-mail-exactly-one-simulated-send")
            verify_mail_budget(expected=1, legacy=False)
            return
        steps = phase("portal-original-code-one-use-before-reset")
        replay, replay_ids = portal_page(new_context)
        try:
            open_entry(replay,original)
            if type(original["expires_at"]) is not int or original["expires_at"]-time() < 5:
                raise ValueError("The exact replay must be tested before expiration")
            enter_code(replay,original["code"])
            deny(replay)
            if original["expires_at"] <= time() or replay_ids() or old_ids()!=original_key:
                raise ValueError("Replay denial must not be caused by expiry or change a credential")
        finally:
            replay.close()
            # This context has never logged in, but drop the rejected pre-auth
            # session before receiving the independent replacement invitation.
            new_context.clear_cookies()
        # End the original session before proving that its stored key cannot sign in again.
        steps = phase("portal-original-account-sign-out")
        old.locator('[data-territory-tab="account"]').click()
        old.locator("[data-auth-logout]").click()
        old.locator("#portal-login[data-auth-state=idle]").wait_for()
        steps = phase("desktop-reviewed-reset")
        replacement = invite(REPLACEMENT, reset=True)
        def account(handoff):
            return parse_qs(urlsplit(handoff["link"]).fragment, strict_parsing=True)["account"]
        if account(original) != account(replacement) or replacement["code"] == original["code"]:
            raise ValueError("F32 reset did not keep identity with a fresh code")
        steps = phase("portal-old-key-and-code-denied")
        open_entry(old, original)
        old.get_by_role("button", name="Sign in with a passkey", exact=True).click()
        deny(old)
        enter_code(old, original["code"])
        deny(old)
        if old_ids() != original_key:
            raise ValueError("F32 old-key denial did not use the old browser credential")
        steps = phase("portal-replacement-new-key")
        fresh, fresh_ids = portal_page(new_context)
        open_entry(fresh, replacement)
        steps = phase("portal-replacement-fill-and-submit-code")
        enter_code(fresh, replacement["code"])
        steps = phase("portal-replacement-code-confirmation")
        fresh.get_by_text("Invitation verified. Now create a passkey.", exact=True).wait_for()
        steps = phase("portal-replacement-create-passkey")
        fresh.get_by_role("button", name="Continue on this device", exact=True).click()
        steps = phase("portal-replacement-session-confirmation")
        fresh.locator("#portal-login[data-auth-state=confirmed]").wait_for()
        new_keys = fresh_ids()
        if len(new_keys) != 1 or not new_keys.isdisjoint(original_key):
            raise ValueError("F32 replacement did not register a distinct fictional key")
        steps = phase("desktop-paper-and-publisher-preserved")
        if paper_snapshot() != before:
            raise ValueError("F32 reset changed Desktop publisher or paper records")

        # Use a distinct, never redeemed code of the same installed product.
        # Do not fake the Portal clock or reuse the earlier consumed code.
        fresh.close()
        new_context.clear_cookies()
        steps = phase("desktop-issue-unused-expiry-sample")
        expiry_sample=invite(REPLACEMENT,reset=True,current_link=replacement["link"])
        if expiry_sample["code"] in (original["code"],replacement["code"]):
            raise ValueError("The expiry sample is not a fresh invitation")
        # Use the product's invitation lifetime, not the separate short-lived
        # transport or WebAuthn proofs. The provider accepts only after issue.
        steps=phase("portal-unused-code-wait-real-cutoff")
        sleep(max(0, expiry_sample["accepted_at"] + INVITATION_TTL + 2 - monotonic()))
        expiring, expiry_keys = portal_page(new_context)
        try:
            steps = phase("portal-open-fresh-entry-after-expiry")
            open_entry(expiring, expiry_sample)
            steps = phase("portal-expired-first-submit")
            enter_code(expiring,expiry_sample["code"])
            steps = phase("portal-expired-first-denial")
            deny(expiring)
            if expiry_keys():
                raise ValueError("An expired invitation created a key")
        finally:
            expiring.close()
        if paper_snapshot()!=before:
            raise ValueError("Expiry changed the Desktop publisher or paper records")
        print("Installed F32 verified denial of a distinct unused expired code.",flush=True)
        if stop_fixture_portal is not None:
            invite(REPLACEMENT,reset=True,offline=True)
            steps=phase("desktop-offline-paper-records-unchanged")
            if paper_snapshot()!=before:
                raise ValueError("Offline invitation changed the Desktop publisher or paper records")
            check=transport.command("desktop","python3","-I","-c",
                "from pathlib import Path; import re; rows=(Path('/data/ltm-deployment/invite-mail')/"
                "'send-budget').read_bytes().splitlines(); "
                "raise SystemExit(0 if len(rows)==3 and all(re.fullmatch(rb'[0-9]+ [0-9a-f]{64}',r) for r in rows) else 1)",
                check=False,timeout=6)
            if check.returncode:
                raise ValueError("An offline attempt must not add provider usage")
            print("Installed F32 refused reviewed mail while Portal was stopped and preserved paper records.",flush=True)
    except Exception:
        if boot["watch"]:
            summarize_boot()
        # Do not let Playwright output URLs, selector values, or request data.
        print("F32 failed at: " + steps + ".", flush=True)
        raise RuntimeError("Installed F32 rehearsal stopped.") from None
    finally:
        desktop.close()
