"""One real Playwright journey for the normal guarded Portal in disposable HAOS.

The calling Supervisor harness supplies an in-app Unix TLS bridge and normal
Desktop UI operator; this helper does not start apps, seed a login, publish
an origin, or accept a fixture login as equivalent evidence.
"""
from contextlib import contextmanager
import re
from re import fullmatch
from time import monotonic, sleep, time
from urllib.parse import parse_qs, urlsplit

from portal.haos_deployment import BETA_ORIGIN

_GET = frozenset(("/", "/haos-sign-in", "/device-content.mjs", "/haos-login.mjs",
                 "/portal-login.mjs", "/passkey.mjs", "/portal.css", "/s12-front.mjs",
                 "/protected-ib-list.mjs","/ib-case-summary.mjs","/ib-note.mjs","/haos-congregation-view.mjs",
                 "/group-roster.mjs","/group-roster-view.mjs","/group-publisher-proposal.mjs",
                 "/congregation-stats-view.mjs"))


def _open_available_card_list(page, *, beta4):
    # The published Beta 4 has the load button directly on the territories
    # page. The current candidate puts the same protected list behind a tab.
    if not beta4:
        page.get_by_role("button", name="Available cards", exact=True).click()
    return page.locator("[data-available-load]")


def _exercise_installed_account_tabs(page):
    """Match the demo's compact navigation without changing the signed-in session."""
    from playwright.sync_api import expect

    original = page.viewport_size
    if not isinstance(original, dict):
        raise ValueError("A disposable browser viewport is required")
    page.set_viewport_size({"width":320,"height":700})
    try:
        nav = page.locator(".haos-territory-nav")
        account = page.locator("[data-portal-account]")
        available = page.locator("[data-available]")
        mine = nav.get_by_role("button", name="My cards", exact=True)
        nav.get_by_role("button", name="My account", exact=True).click()
        expect(account.get_by_role("heading",name="My account",exact=True)).to_be_visible()
        expect(account.get_by_role("heading",name="Passkey",exact=True)).to_be_visible()
        expect(account.get_by_role("heading",name="Add Portal to your home screen",exact=True)).to_be_visible()
        logout = account.get_by_role("button",name="Sign out",exact=True)
        expect(logout).to_be_visible()
        if logout.evaluate("(node) => node.getBoundingClientRect().height") < 44:
            raise ValueError("Account sign out must remain a full mobile touch target")
        choose_language=account.get_by_role("combobox",name="Portal language",exact=True)
        expect(choose_language).to_have_value("en")
        choose_language.select_option("da")
        expect(page.locator("html")).to_have_attribute("lang","da")
        expect(page.locator("#language")).to_have_value("da")
        expect(account.get_by_role("heading",name="Min konto",exact=True)).to_be_visible()
        account.get_by_role("combobox",name="Sprog i Portal",exact=True).select_option("en")
        expect(account.get_by_role("heading",name="My account",exact=True)).to_be_visible()
        expect(page.locator("#language")).to_have_value("en")
        account.get_by_role("button",name="‹ Back to My territories",exact=True).click()
        expect(mine).to_have_attribute("aria-current","page")
        expect(logout).to_be_hidden()
        nav.get_by_role("button",name="Available cards",exact=True).click()
        expect(available).to_be_visible()
        available.get_by_role("button",name="‹ Back to My territories",exact=True).click()
        expect(mine).to_have_attribute("aria-current","page")
        expect(page.locator("#mine-territories-title")).to_be_focused()
        if page.evaluate("document.documentElement.scrollWidth > window.innerWidth"):
            raise ValueError("The installed portrait navigation must not cause horizontal scrolling")
    finally:
        page.set_viewport_size(original)
    print("Installed Portal confirmed account and available-list back navigation at mobile width.",flush=True)


def _exercise_installed_narrow_map(page, name, reached):
    """Normal private Portal map; no actual browser handoff or external Maps request."""
    from playwright.sync_api import expect

    original = page.viewport_size
    if not isinstance(original, dict):
        raise ValueError("A disposable browser viewport is required")
    page.set_viewport_size({"width":320,"height":700})
    viewport = page.locator("[data-map-viewport]")
    transform = page.locator("[data-map-transform]")
    reached("initial-lock")
    zoom = page.get_by_role("button",name="Zoom in",exact=True)
    expect(zoom).to_be_disabled()
    page.get_by_role("button",name="Unlock map",exact=True).click()
    reached("zoom")
    zoom.click()
    reached("rotate")
    page.get_by_role("button",name="Rotate 45°",exact=True).click()
    reached("pan")
    viewport.press("ArrowRight")
    adjusted = transform.get_attribute("transform")
    if not adjusted or not all(token in adjusted for token in ("translate(18 0)","rotate(45)","scale(1.25)")):
        raise ValueError("Fictional map controls did not change the local view")

    reached("maps-intercept")
    page.evaluate("""() => {
        window.fixtureMapHandoffs = [];
        window.fixtureOriginalOpen = window.open;
        window.open = (...args) => { window.fixtureMapHandoffs.push(args); };
    }""")
    try:
        maps = page.get_by_role("button",name="Open in Google Maps",exact=True)
        reached("maps-decline")
        page.once("dialog",lambda dialog:dialog.dismiss())
        maps.click()
        if page.evaluate("window.fixtureMapHandoffs") != []:
            raise ValueError("Declining Maps unexpectedly opened a window")
        reached("maps-confirm")
        page.once("dialog",lambda dialog:dialog.accept())
        maps.click()
        # This is the center of the fixture boundary from the ordinary
        # Desktop map editor, not the current viewport or protected address.
        if page.evaluate("window.fixtureMapHandoffs") != [[
            "https://www.google.com/maps/search/?api=1&query=55.55250%2C9.75250",
            "_blank","noopener,noreferrer"]]:
            raise ValueError("The installed viewer did not hand off only the territory center")
    finally:
        page.evaluate("""() => {
            window.open=window.fixtureOriginalOpen;
            delete window.fixtureOriginalOpen;
            delete window.fixtureMapHandoffs;
        }""")
    reached("lock")
    page.get_by_role("button",name="Lock map",exact=True).click()
    expect(page.get_by_role("button",name="Zoom in",exact=True)).to_be_disabled()
    if viewport.evaluate("(el) => getComputedStyle(el).touchAction") != "auto":
        raise ValueError("Locking the fictional map did not restore native scrolling")
    reached("fullscreen")
    page.get_by_role("button",name="Large map",exact=True).click()
    dialog = page.locator("[data-map-dialog]")
    expect(dialog).to_be_visible()
    hint = dialog.locator("[data-map-rotate]")
    reached("portrait-hint")
    expect(hint).to_be_visible()
    page.set_viewport_size({"width":700,"height":320})
    expect(hint).to_be_hidden()
    reached("fullscreen-close")
    page.keyboard.press("Escape")
    expect(dialog).to_be_hidden()
    expect(transform).to_have_attribute("transform",adjusted)
    expect(page.get_by_role("button",name="Unlock map",exact=True)).to_be_visible()
    # Fullscreen was exercised in landscape. Return to the mobile portrait
    # breakpoint before asserting its fixed bottom navigation on the list.
    page.set_viewport_size({"width":320,"height":700})
    reached("back")
    page.go_back(wait_until="commit")
    expect(page.locator("[data-map-body]")).to_be_hidden()
    button=page.get_by_role("button",name=f"View map · {name}",exact=True)
    reached("back-card-list")
    expect(button).to_be_visible()
    reached("list-layout")
    tile = page.locator("[data-mine-list] .territory-list-card").filter(has=button)
    cover = tile.locator(".territory-list-cover")
    expect(cover).to_be_visible()
    expect(cover).to_have_attribute("aria-hidden", "true")
    expect(cover.locator(".territory-cover-label")).to_have_text("Illustration")
    if not cover.evaluate("(node) => node.clientWidth > node.clientHeight && !node.querySelector('img,svg,iframe')"):
        raise ValueError("The installed card list did not show a wide data-free illustration")
    reached("portrait-list-navigation")
    nav = page.locator(".haos-territory-nav")
    if nav.evaluate("(node) => getComputedStyle(node).position") != "fixed":
        raise ValueError("The installed narrow layout did not retain the bottom navigation")
    reached("forward")
    page.go_forward(wait_until="commit")
    expect(page.locator("[data-map-body]")).to_be_hidden()
    page.set_viewport_size(original)
    reached("reopen")
    button.click()
    expect(page.locator("[data-map-body]")).to_be_visible()
    reached("detail-actions")
    page.set_viewport_size({"width":320,"height":700})
    detail=page.get_by_role("region",name="What would you like to do with this territory?")
    show_return=detail.get_by_role("button",name="Return territory",exact=True)
    expect(show_return).to_be_visible()
    if show_return.bounding_box()["height"] < 44:
        raise ValueError("The detail return action is too short for comfortable touch")
    page.evaluate("""() => {
        window.fixtureDetailPopped = false;
        window.addEventListener('popstate', () => { window.fixtureDetailPopped = true; }, {once:true});
    }""")
    show_return.click()
    reached("detail-confirmation")
    confirmation=page.locator(".territory-actions")
    expect(confirmation.get_by_role("button",name="Confirm return",exact=True)).to_be_visible()
    expect(page.locator("[data-map-body]")).to_be_hidden()
    expect(detail).to_be_hidden()
    confirmation.get_by_role("button",name="Back to My territories",exact=True).click()
    reached("detail-cancel")
    expect(confirmation).to_be_hidden()
    expect(button).to_be_visible()
    page.set_viewport_size(original)
    # Let the previous history traversal finish before another map open.
    page.wait_for_function("window.fixtureDetailPopped === true && history.state === null")
    page.evaluate("delete window.fixtureDetailPopped")
    button.click()
    expect(page.locator("[data-map-body]")).to_be_visible()
    print("Installed Portal narrow browser confirmed map locking, rotation, Back and center-only Maps.",flush=True)
    print("Installed Portal showed a confirmation from the card and preserved the loan after cancelling.",flush=True)


def run_normal_browser_journey(context, *, private_response, invitation, card_number,
                                issue_card_in_desktop, restart_apps, read_desktop_receipt, review_ib,
                                check_other_account, beta4_before_upgrade=False, revoke_access=None, group_action=None,
                                reviewed_transfer=None,replacement_context=None,take_reviewed_handoff=None,
                                review_probe=False,read_closed_history=None,expired_group_mail=False,
                                exercise_mobile_map=False,upgraded_card_startup=None):
    """Normal private login, claim, restart and return; exact Desktop receipt is required."""
    from playwright.sync_api import expect

    if not all(map(callable, (private_response, issue_card_in_desktop, restart_apps, read_desktop_receipt,review_ib,check_other_account))):
        raise ValueError("The isolated installed app transport and operator are required")
    if beta4_before_upgrade != callable(upgraded_card_startup):
        raise ValueError("The active upgrade requires the successor Desktop startup observer")
    if revoke_access is not None and (beta4_before_upgrade or not callable(revoke_access)):
        raise ValueError("Revocation requires the mounted normal Desktop browser")
    if group_action is not None and (revoke_access is None or not callable(group_action)):
        raise ValueError("Group change requires its separately enabled mounted Desktop fixture")
    if reviewed_transfer is not None and (not callable(reviewed_transfer) or replacement_context is None
            or not callable(take_reviewed_handoff) or revoke_access is not None or group_action is not None
            or beta4_before_upgrade or replacement_context is context):
        raise ValueError("Exact isolated reviewed transfer browser inputs required")
    if read_closed_history is not None and (not callable(read_closed_history) or reviewed_transfer is None or review_probe):
        raise ValueError("Closed-history testing requires the exact reviewed transfer")
    if expired_group_mail and (reviewed_transfer is None or review_probe or read_closed_history is not None):
        raise ValueError("Mail expiry requires the exact unredeemed installed transfer")
    if review_probe and reviewed_transfer is None:
        raise ValueError("The diagnostic preview requires the normal reviewed Desktop browser")
    if type(invitation) is not dict or set(invitation) != {"link", "code", "expires_at"}:
        raise ValueError("Expected the protected Portal operator handoff")
    start = invitation["link"]
    url = urlsplit(start)
    fields = parse_qs(url.fragment, strict_parsing=True)
    if (f"{url.scheme}://{url.netloc}" != BETA_ORIGIN or url.path != "/" or url.query
            or set(fields) != {"account", "device-key"} or any(len(v) != 1 for v in fields.values())
            or not fullmatch(r"[a-f0-9-]{36}", fields["account"][0])
            or not fullmatch(r"[a-f0-9]{64}", fields["device-key"][0])
            or not fullmatch(r"[a-f0-9]{64}", invitation["code"])
            or not fullmatch(r"TEST-[A-Z0-9-]{1,32}", card_number)):
        raise ValueError("Expected the exact Beta host and fictional operator data")

    # Desktop administration deliberately shares this browser context.
    # Clearing every site's cookies would sign the owner out of Desktop
    # when only the Portal publisher needs a fresh authentication check.
    portal_cookie_domain = re.compile(r"^\.?" + re.escape(url.hostname) + r"$")

    page = context.new_page()
    page.set_default_timeout(16000)
    cdp = context.new_cdp_session(page)
    cdp.send("WebAuthn.enable")
    authenticator = cdp.send("WebAuthn.addVirtualAuthenticator", {"options": {
        "protocol": "ctap2", "transport": "internal", "hasResidentKey": True,
        "hasUserVerification": True, "isUserVerified": True, "automaticPresenceSimulation": True,
    }})["authenticatorId"]

    verify_exchanges = []
    observing_invitation = False
    transfer_exchanges = []
    observing_transfer = False
    return_offline = False
    blocked_return_requests = 0

    def private_only(route):
        nonlocal blocked_return_requests
        req = route.request
        address = urlsplit(req.url)
        path = address.path or "/"
        if (f"{address.scheme}://{address.netloc}" != BETA_ORIGIN or address.query
                or not ((req.method == "GET" and path in _GET) or
                        (req.method == "POST" and path == "/v1/content"))):
            route.abort()
            return
        if return_offline and req.method == "POST" and path == "/v1/content":
            blocked_return_requests += 1
            route.abort("internetdisconnected")
            return
        route_kind = {"/haos-sign-in":"login", "/v1/content":"content"}.get(path)
        watched = observing_invitation and route_kind is not None and len(verify_exchanges) < 8
        transfer_watched = observing_transfer and route_kind is not None and len(transfer_exchanges)<8
        try:
            status, headers, body = private_response(req.method, path, req.all_headers(),
                                                     req.post_data_buffer or b"")
        except Exception:
            if watched:
                verify_exchanges.append((route_kind,"relay-error"))
            if transfer_watched:
                transfer_exchanges.append((route_kind,"relay-error"))
            raise
        if watched:
            verify_exchanges.append((route_kind, status if type(status) is int and 100 <= status <= 599 else "other"))
        if transfer_watched:
            transfer_exchanges.append((route_kind,status if type(status) is int and 100<=status<=599 else "other"))
        route.fulfill(status=status, headers=headers, body=body)

    def visit():
        page.goto(start)
        page.locator("#language").select_option("en")
        page.locator("#portal-login[data-reviewed-card-actions]").wait_for()
        if page.locator("#portal-login[data-owned-card-actions]").count():
            raise ValueError("The fixture card runtime cannot verify the normal app")

    def confirm():
        page.get_by_role("button", name="Continue on this device", exact=True).click()
        page.locator("#portal-login[data-auth-state=confirmed]").wait_for()

    def keys():
        return [entry["credentialId"] for entry in cdp.send("WebAuthn.getCredentials", {
            "authenticatorId": authenticator,
        })["credentials"]]

    page.route("**/*", private_only)
    phase = "browser-entry"
    try:
        phase = "card-open-invitation"
        visit()
        page.get_by_role("button", name="I have an invitation", exact=True).click()
        page.get_by_label("Invitation code", exact=True).fill(invitation["code"])
        phase = "card-invitation-submit-once"
        observing_invitation = True
        page.get_by_role("button", name="Verify invitation", exact=True).click()
        phase = "card-invitation-verify-and-prepare"
        ready = page.get_by_text("Invitation verified. Now create a passkey.", exact=True)
        failures = {
            "denied":"Access could not be verified. The code may be incorrect or expired. Ask for a new invitation.",
            "uncertain":"The connection could not be confirmed. Check the local connection and start again.",
            "invalid":"Check that you entered the full code.",
            "unavailable":"This device cannot use passkeys in this view.",
            "expired":"The passkey request expired. Start again.",
        }
        terminal = ready
        for message in failures.values():
            terminal = terminal.or_(page.get_by_text(message, exact=True))
        terminal.wait_for(state="visible")
        if not ready.is_visible():
            print("Normal card invitation UI: " + next(
                (label for label,message in failures.items()
                 if page.get_by_text(message,exact=True).is_visible()), "unknown") + ".", flush=True)
            raise ValueError("Portal did not prepare the fictional invitation")
        observing_invitation = False
        phase = "card-enroll-passkey"
        confirm()
        credential = keys()
        if len(credential) != 1:
            raise ValueError("Expected one new fictional passkey")
        if review_probe:
            phase = "f71-reviewed-preview-only"
            reviewed_transfer("probe")
            return {"f71_owner_preview_only":True}
        if read_closed_history is not None:
            phase="f71-reviewed-empty-before-transfer"
            load=page.locator("[data-mine-retry]")
            expect(load).to_be_visible(timeout=16000)
            expect(page.locator("[data-mine-status]")).to_have_text("You have no active territories.",timeout=16000)
            receipt=read_closed_history()
        else:
            phase = "card-desktop-issue"
            if issue_card_in_desktop(card_number) != "received":
                raise ValueError("Desktop did not confirm the original delivery")
            began = monotonic()
            phase = "card-deny-other-account"
            check_other_account(card_number)
            phase = "card-list-and-claim"
            _open_available_card_list(page, beta4=beta4_before_upgrade).click()
            name = f"Territory {card_number}"
            page.get_by_role("button", name=f"Take territory · {name}", exact=True).click()
            page.get_by_role("button", name="Confirm assignment", exact=True).click()
            page.get_by_text("The territory is saved in Portal. Desktop syncs separately.", exact=True).wait_for()

            phase = "card-claimed-not-available-again"
            _open_available_card_list(page, beta4=beta4_before_upgrade).click()
            page.get_by_text("No digital territories are available.", exact=True).wait_for()
            if page.get_by_role("button", name=f"Take territory · {name}", exact=True).count():
                raise ValueError("An already claimed territory became available again")

            page.goto("about:blank")
            context.clear_cookies(domain=portal_cookie_domain)
            phase = "card-restart-both-apps"
            restart_apps()
            # One deliberate wait proves that the first, short receipt/authority
            # window isn't being passed off as normal continued account access.
            sleep(max(0, 65 - (monotonic()-began)))
            phase = "card-reopen-after-restart"
            visit()
            phase = "card-relogin"
            page.get_by_role("button", name="Sign in with a passkey", exact=True).click()
            confirm()
            if keys() != credential:
                raise ValueError("The restarted app did not use the same passkey")
            if beta4_before_upgrade:
                phase = "card-upgrade-first-automatic-lists"
                missing = []
                try:
                    expect(page.locator("[data-mine-list]").get_by_role(
                        "button", name=f"View map · {name}", exact=True)).to_be_visible(timeout=15000)
                except AssertionError:
                    missing.append("mine")
                try:
                    # Available is hidden on entry. Read the completed status
                    # without selecting the tab or clicking a refresh/retry.
                    expect(page.locator("[data-available-status]")).to_have_text(
                        "No digital territories are available.", timeout=15000)
                except AssertionError:
                    missing.append("available")
                startup = upgraded_card_startup()
                print("Installed upgrade first reads: "
                      f"mine={'fail' if 'mine' in missing else 'pass'}, "
                      f"available={'fail' if 'available' in missing else 'pass'}, "
                      f"desktop_startup={startup if startup in ('verified', 'unverified') else 'unknown'}.",
                      flush=True)
                if missing:
                    raise ValueError("Installed upgraded Portal did not load both initial card lists")
                phase = "card-upgrade-populated-startup-observation"
                # The prior app already issued and claimed this card. The
                # startup probe verifies only a revision-one, empty baseline;
                # it must not report that proof for this populated fixture.
                # The reads above and the protected round trip below, not
                # this expected warning, are evidence of upgrade readiness.
                if startup != "unverified":
                    raise ValueError("Expected the populated upgrade to reject a pristine card baseline")
            if exercise_mobile_map and not beta4_before_upgrade:
                phase = "card-installed-account-tabs"
                _exercise_installed_account_tabs(page)
            phase = "card-map-and-s12"
            page.get_by_role("button", name=f"View map · {name}", exact=True).click()
            page.locator("[data-map-body]").wait_for()
            if exercise_mobile_map and not beta4_before_upgrade:
                phase = "card-e67-installed-narrow-map-and-maps"
                def reached(step):
                    nonlocal phase
                    phase = "card-e67-" + step
                _exercise_installed_narrow_map(page, name, reached)
            page.get_by_role("button", name="Show S-12 front", exact=True).click()
            page.locator("#portal-s12-front canvas").wait_for()
            page.get_by_role("button",name="Show S-12 back",exact=True).click()
            page.locator("#portal-s12-back").get_by_text("Fiktiv Testvej 1",exact=True).wait_for()
            phase = "card-s12-back-and-ib"
            page.get_by_role("button",name="Show approved addresses",exact=True).click()
            page.locator("[data-map-ib] input[type=date]").fill("2026-12-02")
            page.get_by_role("button",name="Request date change",exact=True).click()
            page.get_by_text("Request received. Awaiting decision.",exact=True).wait_for()
            phase = "card-desktop-review-ib"
            reviewed=review_ib()["case"]
            if reviewed is None or reviewed["status"]!="pending_admin" or reviewed["card_number"]!=card_number:
                raise ValueError("Desktop did not retrieve the exact fictional IB case")
            resolved=review_ib(decision={"case_id":reviewed["case_id"],"digest":reviewed["digest"],"status":"approved"})["case"]
            if resolved is None or (resolved["case_id"],resolved["status"])!=(reviewed["case_id"],"approved"):
                raise ValueError("Desktop did not verify Portal's fictional IB decision receipt")
            phase = "card-read-ib-decision"
            page.get_by_role("button",name="Load my case status",exact=True).click()
            page.locator("[data-map-ib-cases]").get_by_text("Approved",exact=False).wait_for()
            phase = "card-ib-deletion-reload-approved-addresses"
            page.get_by_role("button",name="Reload approved addresses",exact=True).click()
            phase = "card-ib-deletion-verify-updated-date"
            page.locator("[data-map-ib]").get_by_text("2026-12-02",exact=False).wait_for()
            phase = "card-ib-deletion-submit-once"
            page.once("dialog",lambda dialog:dialog.accept())
            page.get_by_role("button",name="Request deletion",exact=True).click()
            phase = "card-ib-deletion-portal-receipt"
            page.get_by_text("Request received. Awaiting decision.",exact=True).wait_for()
            phase = "card-ib-deletion-desktop-fetch"
            removal=review_ib()["case"]
            if removal is None or removal.get("kind")!="delete" or removal["status"]!="pending_admin" or removal["card_number"]!=card_number:
                raise ValueError("Desktop did not retrieve the exact fictional IB deletion")
            phase = "card-ib-deletion-desktop-approve-once"
            remove_result=review_ib(decision={"case_id":removal["case_id"],"digest":removal["digest"],"status":"approved"})["case"]
            if remove_result is None or (remove_result["case_id"],remove_result["status"])!=(removal["case_id"],"approved"):
                raise ValueError("Desktop did not verify Portal's fictional IB deletion receipt")
            phase = "card-read-ib-deletion"
            page.get_by_role("button",name="Reload approved addresses",exact=True).click()
            page.get_by_text("No approved IB addresses.",exact=True).wait_for()
            page.get_by_role("button",name="Refresh my case status",exact=True).click()
            page.locator("[data-map-ib-cases]").get_by_text("Approved: 2",exact=True).wait_for()
            updated=page.locator("[data-map-ib]")
            approved_rows=updated.locator("ul > li")
            cases=page.locator("[data-map-ib-cases]")
            phase = "card-report-fixture-ib-address-search"
            address_form=page.locator("[data-map-address]")
            address_form.get_by_role("searchbox").fill("Testvej 2")
            phase = "card-report-fixture-ib-address-choice"
            address_form.get_by_role("button",name="Fiktiv Testvej 2",exact=True).click()
            phase = "card-report-fixture-ib-address-date"
            address_form.locator("input[type=date]").fill("2026-12-02")
            phase = "card-report-fixture-ib-address-submit"
            address_form.get_by_role("button",name="Report selected address",exact=True).click()
            phase = "card-report-fixture-ib-address-receipt"
            address_form.get_by_text("Received by Portal.",exact=True).wait_for()
            phase = "card-ib-unverified-address-not-approved"
            page.get_by_role("button",name="Reload approved addresses",exact=True).click()
            expect(updated.get_by_text("No approved IB addresses.",exact=True)).to_be_visible(timeout=16000)
            expect(approved_rows).to_have_count(0,timeout=16000)
            registration=review_ib()["case"]
            if registration is None or registration.get("kind")!="address" or registration["status"]!="approved":
                raise ValueError("Desktop did not verify and register the exact fictional address")
            address_form.get_by_role("button",name="Refresh case status",exact=True).click()
            address_form.get_by_text("Created in Desktop.",exact=True).wait_for()
            phase = "card-report-fixture-ib-note"
            note_form=page.locator("[data-map-note]")
            note_form.get_by_role("combobox").select_option(label="Fiktiv note til test")
            note_form.locator("input[type=date]").fill("2026-12-02")
            note_form.get_by_role("button",name="Submit for approval",exact=True).click()
            note_form.get_by_text("Received by Portal.",exact=True).wait_for()
            note_case=review_ib()["case"]
            if note_case is None or note_case.get("kind")!="note" or note_case["status"]!="pending_admin":
                raise ValueError("Desktop did not retrieve the exact fictional IB note")
            phase = "card-ib-pending-note-not-approved"
            page.get_by_role("button",name="Reload approved addresses",exact=True).click()
            expect(updated.get_by_text("Fiktiv Testvej 2",exact=False)).to_be_visible(timeout=16000)
            expect(approved_rows).to_have_count(1,timeout=16000)
            expect(updated.get_by_text("Fiktiv note til test",exact=False)).to_have_count(0,timeout=16000)
            page.get_by_role("button",name="Refresh my case status",exact=True).click()
            expect(cases.get_by_text("Awaiting administrator: 1",exact=True)).to_be_visible(timeout=16000)
            note_result=review_ib(decision={"case_id":note_case["case_id"],"digest":note_case["digest"],"status":"approved"})["case"]
            if note_result is None or (note_result["case_id"],note_result["status"])!=(note_case["case_id"],"approved"):
                raise ValueError("Desktop did not verify Portal's fictional IB note receipt")
            phase = "card-read-witnessed-ib-additions"
            page.get_by_role("button",name="Reload approved addresses",exact=True).click()
            expect(updated.get_by_text("Fiktiv Testvej 2",exact=False)).to_have_count(1,timeout=16000)
            expect(updated.get_by_text("Fiktiv note til test",exact=False)).to_have_count(1,timeout=16000)
            expect(approved_rows).to_have_count(2,timeout=16000)
            phase = "card-ib-confirmed-unique-after-refresh"
            page.get_by_role("button",name="Refresh my case status",exact=True).click()
            expect(cases.get_by_text("Approved: 3",exact=True)).to_be_visible(timeout=16000)
            expect(cases.get_by_text("Created in Desktop: 1",exact=True)).to_be_visible(timeout=16000)
            expect(cases.locator("ul > li")).to_have_count(2,timeout=16000)
            if review_ib()["case"] is not None:
                raise ValueError("A settled fictional IB case reappeared in the Desktop inbox")
            print("F71 installed browser: pending IB stayed hidden; four terminal cases and two unique approved rows.",flush=True)
            if updated.get_by_role("button",name="Request deletion",exact=True).count():
                raise ValueError("Witnessed read-only additions acquired unsupported editing controls")
            page.locator("[data-map-close]").click()
            if reviewed_transfer is not None:
                # Model a disconnected browser before any return write reaches Portal.
                # Explicitly refresh what is still assigned before retrying.
                phase = "f34-offline-return-keeps-assignment"
                return_action=page.get_by_role("button",name=f"Return territory · {name}",exact=True)
                return_action.click()
                return_offline=True
                try:
                    page.get_by_role("button",name="Confirm return",exact=True).click()
                    expect(page.get_by_text(
                        "No receipt came back. Refresh My territories to see whether the change was saved before trying again.",
                        exact=True)).to_be_visible(timeout=16000)
                    if blocked_return_requests != 1:
                        raise ValueError("Offline return did not stop after the first blocked request")
                    expect(page.get_by_text(
                        "The return is saved in Portal. Desktop sync happens separately.",exact=True)).to_have_count(0)
                finally:
                    return_offline=False
                page.get_by_role("button",name="Refresh My territories",exact=True).click()
                expect(return_action).to_be_visible(timeout=16000)
                print("F34 offline return did not confirm or remove the outstanding territory.",flush=True)
            phase = "card-return-and-desktop-receipt"
            page.get_by_role("button", name=f"Return territory · {name}", exact=True).click()
            page.get_by_label("Mark as completed", exact=True).check()
            page.get_by_role("button", name="Confirm return", exact=True).click()
            page.get_by_text("The return is saved in Portal. Desktop sync happens separately.", exact=True).wait_for()

            phase = "card-return-and-desktop-receipt"
            receipt = read_desktop_receipt(card_number)
            if (type(receipt) is not dict or set(receipt) != {"card", "receipts", "completions"}
                    or receipt != {"card": card_number, "receipts": 1, "completions": 1}):
                raise ValueError("Desktop has not confirmed exactly one durable return and completion")
            if reviewed_transfer is not None:
                # The return is never repeated. Verify the fresh Portal view
                # after Desktop has durably adopted its exact receipt.
                phase = "f71-reviewed-post-return-mine"
                retry = page.locator("[data-mine-retry]")
                expect(retry).to_be_enabled(timeout=16000)
                retry.click()
                outcome=page.locator("[data-mine-status]")
                try:
                    expect(outcome).to_have_text("You have no active territories.", timeout=16000)
                except AssertionError:
                    known={"Your territories could not be loaded securely.":"unavailable",
                           "Loading your active territories…":"loading","":"active-or-empty-label"}
                    print(f"F71 post-return Portal list: {known.get(outcome.text_content(timeout=2000),'other')}.",
                          flush=True)
                    raise
            if revoke_access is not None:
                phase = "f71-revocation-baseline-same-passkey"
                page.goto("about:blank")
                context.clear_cookies(domain=portal_cookie_domain)
                visit()
                page.get_by_role("button",name="Sign in with a passkey",exact=True).click()
                confirm()
                if keys() != credential:
                    raise ValueError("The fictional passkey changed before revocation")
                mine_status=page.locator("[data-mine-status]")
                expect(mine_status).to_have_text("You have no active territories.",timeout=16000)
                refresh=page.locator("[data-mine-retry]")
                expect(refresh).to_be_enabled(timeout=16000)
                if group_action is not None:
                    phase = "f71-desktop-move-fictional-borrower"
                    group_action("move")
                    phase = "f71-old-active-session-denied-before-explicit-revocation"
                    refresh.click()
                    expect(mine_status).to_have_text("Your territories could not be loaded securely.",timeout=16000)

                phase = "f71-desktop-revoke-existing-borrower"
                revoke_access()
                if group_action is None:
                    phase = "f71-revoked-active-session-cannot-read"
                    refresh.click()
                    expect(mine_status).to_have_text("Your territories could not be loaded securely.",timeout=16000)

                def denied_old_passkey():
                    page.goto("about:blank")
                    context.clear_cookies(domain=portal_cookie_domain)
                    visit()
                    page.get_by_role("button",name="Sign in with a passkey",exact=True).click()
                    prompt=page.get_by_role("button",name="Continue on this device",exact=True)
                    denied=page.get_by_text(re.compile(r"^(Access could not be verified\.|The connection could not be confirmed\.)"))
                    # Exercise the same key if the app issues a challenge before looking up authority.
                    prompt.filter(visible=True).or_(denied.filter(visible=True)).first.wait_for(state="visible")
                    if prompt.is_visible():
                        prompt.click()
                    expect(denied).to_be_visible(timeout=16000)
                    if page.locator("#portal-login[data-auth-state=confirmed]").count() or keys() != credential:
                        raise ValueError("Revocation must deny the existing passkey, not replace it")

                phase = "f71-revoked-passkey-cannot-sign-in"
                denied_old_passkey()
                if group_action is not None:
                    phase = "f71-restart-both-apps-after-group-change"
                    restart_apps()
                    group_action("restarted")
                    phase = "f71-retry-old-passkey-after-group-change-restart"
                    denied_old_passkey()
                    print("F71 group-change negative: old session and unchanged key denied; Desktop edit/denial survived restart.",
                          flush=True)
                else:
                    print("F71 installed browser: Desktop blocked the fictional borrower, kept the record, and denied old access.",flush=True)

        transfer_result=None
        if reviewed_transfer is not None:
            def deny_in(page_to_check):
                page_to_check.get_by_role("button",name="Sign in with a passkey",exact=True).click()
                prompt=page_to_check.get_by_role("button",name="Continue on this device",exact=True)
                denied=page_to_check.get_by_text(re.compile(r"^(Access could not be verified\.|The connection could not be confirmed\.)"))
                prompt.filter(visible=True).or_(denied.filter(visible=True)).first.wait_for(state="visible")
                if prompt.is_visible():
                    prompt.click()
                expect(denied).to_be_visible(timeout=16000)
                expect(page_to_check.locator("#portal-login[data-auth-state=confirmed]")).to_have_count(0)

            phase="f71-reviewed-owner-drain-retire"
            reviewed_transfer("prepare")
            phase="f71-reviewed-existing-session-cut-off"
            retry=page.locator("[data-mine-retry]")
            expect(retry).to_be_enabled(timeout=16000)
            retry.click()
            expect(page.locator("[data-mine-status]")).to_have_text(
                "Your territories could not be loaded securely.",timeout=16000)
            phase="f71-reviewed-old-key-denied-before-registration"
            # The invitation URL differs from the current URL by a fragment.
            # Force new document/context state while keeping this exact passkey.
            page.goto("about:blank")
            context.clear_cookies(domain=portal_cookie_domain)
            visit()
            deny_in(page)
            if keys()!=credential:
                raise ValueError("The old browser key was changed")
            replacement=replacement_context.new_page()
            try:
                replacement.set_default_timeout(16000)
                replacement.route("**/*",private_only)
                cdp_new=replacement_context.new_cdp_session(replacement)
                cdp_new.send("WebAuthn.enable")
                newslot=cdp_new.send("WebAuthn.addVirtualAuthenticator",{"options":{
                    "protocol":"ctap2","transport":"internal","hasResidentKey":True,"hasUserVerification":True,
                    "isUserVerified":True,"automaticPresenceSimulation":True}})["authenticatorId"]

                def replacement_visit():
                    replacement.goto("about:blank")
                    replacement.goto(start)
                    replacement.locator("#language").select_option("en")
                    expect(replacement.locator("#portal-transfer-recovery")).to_be_visible(timeout=16000)

                def submit_transfer(code):
                    panel=replacement.locator("#portal-transfer-recovery")
                    panel.get_by_label("One-time group transfer code",exact=True).fill(code)
                    panel.get_by_role("button",name="Check the code",exact=True).click()
                    return panel

                phase="f71-reviewed-prepare-new-browser"
                replacement_visit()
                phase="f71-reviewed-owner-send-handoff"
                reviewed_transfer("handoff")
                code=take_reviewed_handoff(fields["account"][0])
                failure_text="The action could not be confirmed. Ask the owner to check its status before trying again."
                if expired_group_mail:
                    phase="f71-reviewed-expire-unused-code"
                    sleep(62)  # Actual group invitation TTL is 60 seconds; no test clock in the apps.
                    replacement.bring_to_front()
                    replacement_visit()
                    refused=submit_transfer(code)
                    expect(refused.get_by_text(failure_text,exact=True)).to_be_visible(timeout=16000)
                    expect(refused.get_by_role("button",name="Create new passkey",exact=True)).to_be_hidden()
                    replacement_visit()
                    phase="f71-reviewed-resume-desktop"
                    reviewed_transfer("resume")
                    phase="f71-reviewed-send-replacement"
                    reviewed_transfer("handoff")  # Full new recipient review + send in ordinary UI.
                    new_code=take_reviewed_handoff(fields["account"][0])
                    if new_code==code:
                        raise ValueError("The replacement did not supersede the expired group code")
                    code=new_code
                    print("Installed F71 refused the expired unused code and sent a distinct reviewed replacement.",flush=True)
                replacement.bring_to_front()
                phase="f71-reviewed-redeem-in-new-browser"
                observing_transfer=True
                panel=submit_transfer(code)
                failure=panel.get_by_text(failure_text,exact=True)
                create=panel.get_by_role("button",name="Create new passkey",exact=True)
                create.or_(failure).first.wait_for(state="visible")
                if not create.is_visible():
                    raise ValueError("The reviewed one-time code was not accepted")
                phase="f71-reviewed-register-new-passkey-while-quarantined"
                create.click()
                staged=panel.get_by_text("The passkey is registered. Wait for the owner’s approval before signing in.",
                                         exact=True)
                staged.or_(failure).first.wait_for(state="visible")
                if not staged.is_visible():
                    raise ValueError("The new passkey was not staged")
                observing_transfer=False
                new_keys=lambda:[entry["credentialId"] for entry in cdp_new.send("WebAuthn.getCredentials",
                    {"authenticatorId":newslot})["credentials"]]
                fresh=new_keys()
                if len(fresh)!=1 or fresh==credential:
                    raise ValueError("The staged key must be distinct")
                phase="f71-reviewed-invitation-is-one-use"
                replacement_visit()
                panel=submit_transfer(code)
                code=None
                expect(panel.get_by_text("The action could not be confirmed. Ask the owner to check its status before trying again.",
                                         exact=True)).to_be_visible(timeout=16000)
                phase="f71-reviewed-new-key-denied-before-final-publication"
                replacement_visit()
                deny_in(replacement)
                phase="f71-reviewed-owner-terminal-publication"
                reviewed_transfer("publish")
                phase="f71-reviewed-restart-both-apps"
                restart_apps()
                reviewed_transfer("restart-read")
                phase="f71-reviewed-old-key-denied-after-restart"
                page.goto("about:blank")
                context.clear_cookies(domain=portal_cookie_domain)
                visit()
                # With the target enabled, the server can issue an
                # authentication challenge, but only for the replacement
                # credential. A browser with just the old key can otherwise
                # wait in a native prompt for up to the full 90 seconds.
                # Observe the actual native call without replacing its result.
                page.evaluate("""({prior,replacement}) => {
                    const url64 = s => s.replaceAll('+','-').replaceAll('/','_').replace(/=+$/,'');
                    const nativeGet = navigator.credentials.get.bind(navigator.credentials);
                    navigator.credentials.get = (request) => {
                        const allowed = request.publicKey.allowCredentials.map(item =>
                            url64(btoa(String.fromCharCode(...new Uint8Array(item.id)))));
                        document.documentElement.dataset.ltmF71KeyCheck = allowed.length === 1
                            && allowed[0] === url64(replacement) && !allowed.includes(url64(prior))
                            ? 'replacement-only' : 'unexpected';
                        return nativeGet(request);
                    };
                }""",{"prior":credential[0],"replacement":fresh[0]})
                page.bring_to_front()
                page.get_by_role("button",name="Sign in with a passkey",exact=True).click()
                page.get_by_role("button",name="Continue on this device",exact=True).click()
                expect(page.locator("html")).to_have_attribute("data-ltm-f71-key-check","replacement-only")
                if keys()!=credential:
                    raise ValueError("The real Portal challenge did not exclude the preserved old key")
                expect(page.locator("#portal-login[data-auth-state=confirmed]")).to_have_count(0)
                # Close the old native prompt before completing the positive
                # sign-in with the distinct, already registered browser key.
                page.goto("about:blank")
                phase="f71-reviewed-new-key-authenticated-after-restart"
                replacement_context.clear_cookies(domain=portal_cookie_domain)
                replacement_visit()
                replacement.get_by_role("button",name="Sign in with a passkey",exact=True).click()
                replacement.get_by_role("button",name="Continue on this device",exact=True).click()
                expect(replacement.locator("#portal-login[data-auth-state=confirmed]")).to_be_visible(timeout=16000)
                if new_keys()!=fresh:
                    raise ValueError("Restart changed the staged replacement key")
                phase="f71-reviewed-return-history-after-restart"
                after=read_closed_history() if read_closed_history is not None else read_desktop_receipt(card_number)
                if after!=receipt:
                    raise ValueError("The verified closed history did not survive the transfer")
                transfer_result={"old_key_denied":True,"old_session_denied":True,"handoff_one_use":True,"no_early_login":True,
                    "new_key_after_both_restarts":True,"same_desktop_publisher_target_group":True,
                    "return_history_preserved":True}
            finally:
                replacement.close()

        if read_closed_history is not None:
            return {"f71_reviewed_transfer":transfer_result,"closed_paper_history":True}
        result = {"same_passkey":True,"claim":True,"reviewed_return":True,"desktop_receipts":1,"fictional_ib":True,
                  "other_account_denied":True,"repeat_claim_unavailable":True}
        if group_action is not None:
            result["f71_group_change_denied_after_restart"] = True
        if transfer_result is not None:
            result["f71_reviewed_transfer"]=transfer_result
        return result
    except Exception as error:
        # Never log Playwright's URLs, rendered data, or invocation arguments.
        if observing_invitation:
            expiry = invitation["expires_at"]
            age = "unknown" if type(expiry) is not int else ("elapsed" if expiry <= time() else "pending")
            print("Normal card invitation exchanges: " + (
                ", ".join(f"{route}={result}" for route,result in verify_exchanges) or "none")
                + "; handoff-expiry-" + age + ".", flush=True)
        if observing_transfer:
            print("F71 transfer login exchanges: " + (
                ", ".join(f"{route}={result}" for route,result in transfer_exchanges) or "none") + ".",flush=True)
        print(f"Normal installed browser stopped at {phase}: {type(error).__name__}.",flush=True)
        raise RuntimeError(f"Normal installed card journey did not complete: {type(error).__name__}") from None
    finally:
        page.close()

@contextmanager
def exercise_normal_staff_views(context,*,private_response,invitation,publish_group,review,coverage,
                               beta4=False,reviewed_detail=None):
    """Normal group staff signs in, sees only their group, and checks a real receipt."""
    exchanges = []
    page=context.new_page()
    page.set_default_timeout(16000)
    cdp=context.new_cdp_session(page)
    cdp.send("WebAuthn.enable")
    cdp.send("WebAuthn.addVirtualAuthenticator",{"options":{
        "protocol":"ctap2","transport":"internal","hasResidentKey":True,
        "hasUserVerification":True,"isUserVerified":True,"automaticPresenceSimulation":True,
    }})

    def private_only(route):
        req=route.request
        address=urlsplit(req.url)
        path=address.path or "/"
        if (f"{address.scheme}://{address.netloc}" != BETA_ORIGIN or address.query
                or not ((req.method=="GET" and path in _GET) or
                        (req.method=="POST" and path=="/v1/content"))):
            route.abort()
            return
        status,headers,body=private_response(req.method,path,req.all_headers(),req.post_data_buffer or b"")
        if path in ("/haos-sign-in", "/v1/content") and len(exchanges) < 16:
            exchanges.append(("login" if path == "/haos-sign-in" else "content",
                              status if type(status) is int and 100 <= status <= 599 else 0))
        route.fulfill(status=status,headers=headers,body=body)

    page.route("**/*",private_only)
    phase = "browser-entry"
    try:
        phase = "staff-open-invitation"
        page.goto(invitation["link"])
        page.locator("#language").select_option("en")
        page.get_by_role("button",name="I have an invitation",exact=True).click()
        page.get_by_label("Invitation code",exact=True).fill(invitation["code"])
        phase = "staff-verify-invitation"
        page.get_by_role("button",name="Verify invitation",exact=True).click()
        page.get_by_text("Invitation verified. Now create a passkey.",exact=True).wait_for()
        phase = "staff-enroll-passkey"
        page.get_by_role("button",name="Continue on this device",exact=True).click()
        page.locator("#portal-login[data-auth-state=confirmed][data-reviewed-proposals]").wait_for()
        phase = "staff-open-congregation"
        page.get_by_role("button",name="Group and statistics",exact=True).click()
        phase = "staff-read-statistics"
        page.get_by_role("button",name="Congregation statistics",exact=True).click()
        from playwright.sync_api import expect
        statistics = page.locator("#portal-congregation dl").first
        expect(statistics).to_be_visible()
        if not beta4:
            total, completed = coverage["total"], coverage["completed"]
            if type(total) is not int or type(completed) is not int or not 0 <= completed <= total or total < 1:
                raise ValueError("The installed fictional Desktop did not supply valid service-year totals")
            phase = "staff-verify-installed-coverage"
            coverage_view = statistics.locator(".congregation-coverage")
            meter = coverage_view.get_by_role("meter")
            expect(meter).to_have_attribute("max", str(total))
            expect(meter).to_have_attribute("value", str(completed))
            count_label = f"{completed:,} of {total:,} cards completed"
            expect(coverage_view.get_by_text(count_label, exact=True)).to_be_visible()
            expect(coverage_view.locator("dd > p").last).to_have_text(re.compile(r".+ – .+"))
            print("Installed Portal displayed the exact fictional service-year coverage received from Desktop.",flush=True)
        if reviewed_detail is not None:
            phase = "staff-verify-installed-reviewed-statistics-detail"
            view = page.locator("#portal-congregation")
            table = view.get_by_role("table", name="Completions by month")
            cells = table.locator("tbody td")
            values=["Not shown" if row["recorded"] is None else str(row["recorded"])
                    for row in reviewed_detail["monthly_completions"]]
            expect(cells).to_have_text(values)
            approx=f"About {reviewed_detail['rounded_completed_return_days']} days"
            expect(view.get_by_text(approx, exact=True)).to_be_visible()
            print("Installed Portal displayed reviewed monthly totals and approximate completed-return time.",flush=True)
        phase = "staff-desktop-publish-group"
        publish_group()
        phase = "staff-read-own-roster"
        page.get_by_role("button",name="My group",exact=True).click()
        # Match the protected group list itself rather than searching the
        # whole page. Require both exact fictional rows without asserting order.
        roster=page.locator("#portal-congregation .group-roster-members")
        expect(roster).to_be_visible()
        expect(roster.get_by_text("TEST-HAOS Helene",exact=True)).to_be_visible()
        expect(roster.get_by_text("TEST-HAOS Leder",exact=True)).to_be_visible()
        page.get_by_label("Name",exact=True).fill("TEST-HAOS Forslag")
        page.get_by_label("Short reason",exact=True).fill("Fictional normal HAOS proposal")
        phase = "staff-submit-proposal"
        page.get_by_role("button",name="Save proposal",exact=True).click()
        page.get_by_text("Saved in Portal. Waiting for Desktop.",exact=True).wait_for()
        phase = "staff-desktop-review-proposal"
        saved=review()["proposal"]
        if saved is None or saved["status"]!="stored_in_desktop":
            raise ValueError("The exact normal proposal did not reach Desktop")
        decided=review(decision={"proposal_id":saved["proposal_id"],"digest":saved["digest"],
                                 "outcome":"processed_in_desktop"})["proposal"]
        if decided is None or (decided["proposal_id"],decided["status"])!=(saved["proposal_id"],"processed_in_desktop"):
            raise ValueError("Normal proposal decision was not witnessed by Portal")
        phase = "staff-read-proposal-receipt"
        page.get_by_role("button",name="Check receipt",exact=True).click()
        page.get_by_text(re.compile("Processed.*Desktop")).wait_for()

        def check_other_account(card_number):
            if not fullmatch(r"TEST-[A-Z0-9-]{1,32}",card_number):
                raise ValueError("Expected the fictional reserved card")
            page.get_by_role("button",name="Back to territories",exact=True).click()
            _open_available_card_list(page, beta4=beta4).click()
            outcome=page.locator("[data-available-status]").get_by_text(
                re.compile(r"^(No digital territories are available\.|Available territories could not be loaded securely\.)$"))
            outcome.wait_for()
            if page.locator("[data-available-list]").get_by_text(f"Territory {card_number}",exact=False).count():
                raise ValueError("A different authenticated account saw the reserved card")
            # This account is no longer needed; leave no subscriber or
            # second account session active during the restart and return.
            page.close()
            context.clear_cookies()
    except Exception as error:
        print(f"Normal installed browser stopped at {phase}: {type(error).__name__}.",flush=True)
        if phase == "staff-read-own-roster":
            panel=page.locator("#portal-congregation")
            if panel.get_by_text("The group overview is unavailable.",exact=True).count():
                print("Normal staff roster: unavailable",flush=True)
            elif panel.get_by_text("There are no members in this group.",exact=True).count():
                print("Normal staff roster: empty",flush=True)
            elif panel.locator(".group-roster-members strong").count():
                roster = panel.locator(".group-roster-members")
                found = roster.locator("strong").all_text_contents()
                print(f"Normal staff roster: rows={len(found)}, expected-member={('TEST-HAOS Helene' in found)}, "
                      f"expected-staff={('TEST-HAOS Leder' in found)}, visible={roster.is_visible()}",flush=True)
            else:
                print("Normal staff roster: not rendered",flush=True)
        # Only known request categories and statuses, no URL or reply body.
        print("Normal staff browser exchanges: " +
              ", ".join(f"{route}={status}" for route,status in exchanges),flush=True)
        raise RuntimeError(f"Normal installed staff journey did not complete: {type(error).__name__}") from None
    else:
        yield check_other_account
    finally:
        if not page.is_closed():
            page.close()
        context.clear_cookies()


def _check_shared_login_shell(page, *, unlinked=False):
    reviewed = page.locator("#portal-login[data-reviewed-card-actions]")
    if unlinked:
        reviewed.wait_for(state="attached")
        if reviewed.is_visible():
            raise ValueError("An unlinked browser must keep the private login panel hidden")
    else:
        reviewed.wait_for(state="visible")
    if page.locator("#portal-login[data-owned-card-actions]").count():
        raise ValueError("Fixture-only card access cannot verify the installed shared flow")


def run_shared_browser_journey(first_context, second_context, *, private_response,
                               first_invitation, invite_second, card_number, issue, restart, receipt,
                               issue_followup=None, followup_number=None,
                               issue_expansion=None, expansion_number=None, expansion_receipt=None,
                               restart_owned_expansion=False,shared_owned_expansion=False,
                               foreign_context=None,invite_foreign=None):
    """Two independent normal invite/passkey sessions use the exact same shared offer."""
    if (first_context is second_context or not callable(invite_second)
            or not fullmatch(r"TEST-[A-Z0-9-]{1,32}", card_number)):
        raise ValueError("Expected distinct disposable browser contexts and a fictional card")
    if (issue_followup is not None and (not callable(issue_followup)
            or not fullmatch(r"TEST-[A-Z0-9-]{1,32}",followup_number or "") or followup_number==card_number)):
        raise ValueError("Expected a distinct second fictional card")

    if issue_expansion is not None and (
            not callable(issue_expansion) or not callable(issue_followup) or not callable(expansion_receipt)
            or not fullmatch(r"TEST-[A-Z0-9-]{1,32}",expansion_number or "")
            or len({card_number,followup_number,expansion_number}) != 3):
        raise ValueError("Expected a separately verified disposable V3 card scenario")

    if shared_owned_expansion and (foreign_context is None or foreign_context in (first_context,second_context)
                                   or not callable(invite_foreign)):
        raise ValueError("The installed shared test requires an independent foreign member")

    race_armed = False
    pending_race = {}
    catalog_http = {}

    def is_protected_post(req):
        return req.method=="POST" and req.url==BETA_ORIGIN+"/v1/content"

    def bridge(route):
        req = route.request
        address = urlsplit(req.url)
        path = address.path or "/"
        if (f"{address.scheme}://{address.netloc}" != BETA_ORIGIN or address.query
                or not ((req.method == "GET" and path in _GET) or
                        (req.method == "POST" and path == "/v1/content"))):
            route.abort()
            return
        if race_armed and req.method=="POST":
            page = req.frame.page
            if page in pending_race or page not in (first,second):
                route.abort()
                raise ValueError("Unexpected extra competing action")
            pending_race[page]=(route,req.method,path,req.all_headers(),req.post_data_buffer or b"")
            return
        status, headers, body = private_response(req.method, path, req.all_headers(),
                                                 req.post_data_buffer or b"")
        if req.method == "POST" and phase.startswith("catalog-member-"):
            # Report only fixed stages and HTTP response codes. The encrypted
            # request, response, account and session never enter the CI log.
            catalog_http.setdefault(phase, []).append(status)
        route.fulfill(status=status, headers=headers, body=body)

    def visit(page, target, *, unlinked=False):
        page.goto(target)
        page.locator("#language").select_option("en")
        _check_shared_login_shell(page, unlinked=unlinked)

    def confirm(page):
        page.get_by_role("button", name="Continue on this device", exact=True).click()
        page.locator("#portal-login[data-auth-state=confirmed]").wait_for()

    def enroll(context, invitation, slot):
        nonlocal phase
        phase = f"{slot}-handoff"
        if type(invitation) is not dict or set(invitation) != {"link", "code", "expires_at"}:
            raise ValueError("Expected a private fictional invitation")
        address = urlsplit(invitation["link"])
        fields = parse_qs(address.fragment, strict_parsing=True)
        if (f"{address.scheme}://{address.netloc}" != BETA_ORIGIN or address.path != "/" or address.query
                or set(fields) != {"account", "device-key"} or any(len(v) != 1 for v in fields.values())
                or not fullmatch(r"[a-f0-9-]{36}", fields["account"][0])
                or not fullmatch(r"[a-f0-9]{64}", fields["device-key"][0])
                or not fullmatch(r"[a-f0-9]{64}", invitation["code"])):
            raise ValueError("Expected the Beta origin and exact normal invitation fields")
        page = context.new_page()
        page.set_default_timeout(16000)
        page.route("**/*", bridge)
        cdp = context.new_cdp_session(page)
        cdp.send("WebAuthn.enable")
        auth = cdp.send("WebAuthn.addVirtualAuthenticator", {"options": {
            "protocol": "ctap2", "transport": "internal", "hasResidentKey": True,
            "hasUserVerification": True, "isUserVerified": True, "automaticPresenceSimulation": True,
        }})["authenticatorId"]

        def key():
            records = cdp.send("WebAuthn.getCredentials", {"authenticatorId": auth})["credentials"]
            if len(records) != 1:
                raise ValueError("Expected one virtual credential in each device")
            return records[0]["credentialId"]

        phase = f"{slot}-guest"
        visit(page,BETA_ORIGIN+"/",unlinked=True)
        page.get_by_role("heading",name="No passkey linked to this browser",exact=True).wait_for()
        page.get_by_text("Contact your group overseer or a territory servant for access.",exact=False).wait_for()
        if page.get_by_role("button",name="Sign in with a passkey",exact=True).count():
            raise ValueError("An unlinked browser must not offer an account")
        # A fragment-only navigation from the root does not reload the
        # entry module. Open the received link as a new document.
        phase = f"{slot}-open-invite"
        page.goto("about:blank")
        visit(page,invitation["link"])
        page.get_by_role("button", name="I have an invitation", exact=True).click()
        page.get_by_label("Invitation code", exact=True).fill(invitation["code"])
        phase = f"{slot}-verify-code"
        page.get_by_role("button", name="Verify invitation", exact=True).click()
        page.get_by_text("Invitation verified. Now create a passkey.", exact=True).wait_for()
        phase = f"{slot}-create-passkey"
        confirm(page)
        return page, key

    def refresh_catalog_mine(page):
        # The automatic Mine read after a Portal mutation may overlap the
        # independently acknowledged Desktop adoption. Once that receipt is
        # verified, ask the stock UI for one fresh read (never repeat a write).
        page.get_by_role("button",name="My cards",exact=True).click()
        with page.expect_request(lambda req: req.method=="POST" and req.url==BETA_ORIGIN+"/v1/content"):
            page.locator("[data-mine-retry]").click()

    phase = "enroll-first"
    try:
        first, first_key = enroll(first_context, first_invitation, "enroll-first")
        first_credential = first_key()
        # The second invitation starts only when its own browser is about to
        # use it. It must not spend validity time enrolling another account.
        phase = "invite-second"
        second, second_key = enroll(second_context, invite_second(), "enroll-second")
        credential = second_key()
        if first_credential == credential:
            raise ValueError("Two accounts require two distinct passkeys")
        phase = "desktop-group-operator"
        if issue() != {"status":"received"}:
            raise ValueError("Desktop did not confirm both group members received scope")
        if issue_expansion is not None:
            # Keep the first two available: the scoped third-card D23 stream
            # deliberately refuses any prior/interleaved card progress.
            phase = "catalog-member-v3-ack8-no-loan"
            if issue_followup() != {"status":"received"}:
                raise ValueError("Desktop did not confirm the unclaimed second catalog offer")
            phase = "catalog-member-v3-ack11"
            if issue_expansion() != {"status":"received"}:
                raise ValueError("Desktop did not confirm the third catalog offer")
            if restart_owned_expansion:
                phase = "catalog-member-v3-cold-ack11"
                # Restart drops temporary B62 sessions; the passkey and its
                # linked device stay. Confirm the same key on a fresh page
                # rather than treating stale browser UI as authorization.
                eligible = ((first,first_context,first_key,first_credential),
                            (second,second_context,second_key,credential))
                eligible = eligible if shared_owned_expansion else eligible[1:]
                for page,context,_,_ in eligible:
                    page.goto("about:blank")
                    context.clear_cookies()
                restart()
                phase = "catalog-member-v3-cold-same-passkey"
                for page,_,key,known in eligible:
                    visit(page, BETA_ORIGIN+"/")
                    page.get_by_role("button", name="Sign in with a passkey", exact=True).click()
                    confirm(page)
                    if key()!=known:
                        raise ValueError("A reviewed account did not keep its original passkey")
                print("Owned catalog reauthenticated the reviewed passkeys after restart.",flush=True)
            if shared_owned_expansion:
                phase = "catalog-member-v3-foreign-enroll"
                foreign,foreign_key = enroll(foreign_context,invite_foreign(),"catalog-member-v3-foreign")
                if foreign_key() in (first_credential,credential):
                    raise ValueError("The foreign account did not enroll a distinct passkey")
                phase = "catalog-member-v3-foreign-available"
                foreign.get_by_role("button",name="Available cards",exact=True).click()
                with foreign.expect_response(lambda response: is_protected_post(response.request)):
                    foreign.locator("[data-available-load]").click()
                phase = "catalog-member-v3-foreign-response"
                foreign.locator("[data-available-status]").filter(has_text=re.compile(
                    r"^(Available territories could not be loaded securely\.|No digital territories are available\.)$"
                )).wait_for()
                if foreign.locator("[data-claim-index]").count():
                    raise ValueError("The separate foreign group must not receive an offer")
            phase = "catalog-member-v3-three-available"
            second.get_by_role("button",name="Available cards",exact=True).click()
            second.locator("[data-available-load]").click()
            for number in (card_number,followup_number,expansion_number):
                match = second.get_by_role("button",name=f"Take territory · Territory {number}",exact=True)
                match.wait_for()
                if match.count()!=1:
                    raise ValueError("Each exact witnessed offer must appear once")
            name = f"Territory {expansion_number}"
            if shared_owned_expansion:
                phase = "catalog-member-v3-shared-two-eligible"
                first.get_by_role("button",name="Available cards",exact=True).click()
                first.locator("[data-available-load]").click()
                first.get_by_role("button",name=f"Take territory · {name}",exact=True).click()
            phase = "catalog-member-v3-claim"
            second.get_by_role("button",name=f"Take territory · {name}",exact=True).click()
            accepted = "The territory is saved in Portal. Desktop syncs separately."
            if shared_owned_expansion:
                from concurrent.futures import ThreadPoolExecutor
                from threading import Barrier

                phase = "catalog-member-v3-shared-overlap"
                race_armed = True
                try:
                    for page in (first,second):
                        with page.expect_request(is_protected_post):
                            page.get_by_role("button",name="Confirm assignment",exact=True).click()
                    until = monotonic()+3
                    while len(pending_race)<2 and monotonic()<until:
                        second.wait_for_timeout(20)
                    if set(pending_race)!={first,second}:
                        raise ValueError("Both genuine browser actions must reach the stock bridge")
                finally:
                    race_armed = False
                start = Barrier(2,timeout=5)
                def send_action(arguments):
                    start.wait()
                    return private_response(*arguments)
                with ThreadPoolExecutor(max_workers=2) as race:
                    sent = {page:race.submit(send_action,args[1:]) for page,args in pending_race.items()}
                    for page,future in sent.items():
                        status,headers,body = future.result(timeout=30)
                        pending_race[page][0].fulfill(status=status,headers=headers,body=body)
                outcome = {}
                for page in (first,second):
                    report = page.get_by_text(re.compile(
                        "The territory is saved in Portal|Assignment could not be confirmed"))
                    report.wait_for()
                    outcome[page] = report.inner_text()
                winners = [page for page,value in outcome.items() if value==accepted]
                if len(winners)!=1:
                    raise ValueError("Expected exactly one competing browser claim to succeed")
                second = winners[0]
            else:
                second.get_by_role("button",name="Confirm assignment",exact=True).click()
                second.get_by_text(accepted,exact=True).wait_for()
            phase = "catalog-member-v3-desktop-claim-receipt"
            expansion_receipt(sequence=1)
            phase = "catalog-member-v3-mine-after-claim"
            refresh_catalog_mine(second)
            second.get_by_role("button",name=f"Report completed and keep territory · {name}",exact=True).click()
            phase = "catalog-member-v3-confirm-retain"
            second.get_by_role("button",name="Confirm completion",exact=True).click()
            second.get_by_text("The completion is saved in Portal, and you keep the territory. Desktop sync happens separately.",
                               exact=True).wait_for()
            phase = "catalog-member-v3-desktop-retain-receipt"
            expansion_receipt(sequence=2)
            phase = "catalog-member-v3-mine-after-retain"
            refresh_catalog_mine(second)
            second.get_by_role("button",name=f"Return territory · {name}",exact=True).click()
            phase = "catalog-member-v3-confirm-return"
            review = second.get_by_label("Mark as completed",exact=True)
            review.wait_for(state="visible")
            if review.is_checked():
                review.uncheck()
            second.get_by_role("button",name="Confirm return",exact=True).click()
            second.get_by_text("The return is saved in Portal. Desktop sync happens separately.",exact=True).wait_for()
            phase = "catalog-member-v3-desktop-return-receipt"
            expansion_receipt(sequence=3)
            phase = "catalog-member-v3-mine-after-return"
            refresh_catalog_mine(second)
            second.get_by_text("You have no active territories.",exact=True).wait_for()
            phase = "catalog-member-v3-original-two-unaffected"
            second.get_by_role("button",name="Available cards",exact=True).click()
            second.locator("[data-available-load]").click()
            for number in (card_number,followup_number):
                second.get_by_role("button",name=f"Take territory · Territory {number}",exact=True).wait_for()
            return {"v3_third_return_verified":True,"v3_other_two_still_available":True}
        began = monotonic()
        name = f"Territory {card_number}"
        phase = "both-see-same-shared-card"
        for page in (first,second):
            page.get_by_role("button", name="Available cards", exact=True).click()
            page.locator("[data-available-load]").click()
            page.get_by_role("button", name=f"Take territory · {name}", exact=True).click()
        phase = "one-winner-stale-second-attempt"
        second.get_by_role("button", name="Confirm assignment", exact=True).click()
        second.get_by_text("The territory is saved in Portal. Desktop syncs separately.", exact=True).wait_for()
        first.get_by_role("button", name="Confirm assignment", exact=True).click()
        first.get_by_text("Assignment could not be confirmed.", exact=False).wait_for()
        if first.get_by_role("button", name=f"Return territory · {name}", exact=True).count():
            raise ValueError("The losing account must not gain the winner's loan")
        phase = "restart-and-same-passkey"
        second.goto("about:blank")
        second_context.clear_cookies()
        restart()
        sleep(max(0, 65 - (monotonic()-began)))
        visit(second,BETA_ORIGIN+"/")
        second.get_by_role("button", name="Sign in with a passkey", exact=True).click()
        confirm(second)
        if second_key() != credential:
            raise ValueError("The winner did not keep their original passkey")
        phase = "retain-after-restart-button"
        second.get_by_role("button", name=f"Report completed and keep territory · {name}", exact=True).click()
        phase = "retain-after-restart-confirm"
        second.get_by_role("button", name="Confirm completion", exact=True).click()
        phase = "retain-after-restart-portal-receipt"
        result = second.locator("[data-loan-result]")
        result.wait_for()
        if result.inner_text() != (
                "The completion is saved in Portal, and you keep the territory. Desktop sync happens separately."):
            raise ValueError("Portal did not verify the retained cycle")
        phase = "retain-after-restart-desktop-receipt"
        receipt(retained=True)
        phase = "retain-after-restart-still-assigned"
        # Distinguish the outcome without printing a title, card ID, payload
        # or credential. The verified Retain and Desktop receipts remain strict.
        try:
            second.get_by_role("button", name=f"Return territory · {name}", exact=True).wait_for()
        except Exception:
            state = second.locator("[data-mine-status]").text_content(timeout=1500)
            known = {
                "Your territories could not be loaded securely.":"read-denied",
                "You have no active territories.":"empty",
                "Loading your active territories…":"loading",
                "":"no-status",
            }
            print(f"Shared retained Mine outcome: {known.get(state,'unclassified')}.",flush=True)
            raise
        if issue_followup is not None:
            phase = "desktop-catalog-followup-preview-and-paper-issue"
            if issue_followup() != {"status":"received"}:
                raise ValueError("Desktop did not confirm the second catalog offer")
            second_name = f"Territory {followup_number}"
            phase = "catalog-member-open-available"
            second.get_by_role("button",name="Available cards",exact=True).click()
            phase = "catalog-member-load-available"
            second.locator("[data-available-load]").click()
            phase = "catalog-member-find-second"
            second.get_by_role("button",name=f"Take territory · {second_name}",exact=True).click()
            phase = "catalog-member-confirm-second"
            second.get_by_role("button",name="Confirm assignment",exact=True).click()
            phase = "catalog-member-receipt-second"
            second.get_by_text("The territory is saved in Portal. Desktop syncs separately.",exact=True).wait_for()
            phase = "both-catalog-cards-in-same-member-mine"
            second.get_by_role("button",name="My cards",exact=True).click()
            for title in (name,second_name):
                second.get_by_role("button",name=f"Return territory · {title}",exact=True).wait_for()
            if second_key() != credential:
                raise ValueError("Catalog follow-up changed the authenticated passkey")

        phase = "return-after-restart-button"
        second.get_by_role("button", name=f"Return territory · {name}", exact=True).click()
        phase = "return-after-restart-review-control"
        review = second.get_by_label("Mark as completed", exact=True)
        review.wait_for(state="visible")
        if review.is_checked():
            review.uncheck()
        phase = "return-after-restart-confirm"
        confirm_return = second.get_by_role("button", name="Confirm return", exact=True)
        confirm_return.wait_for(state="visible")
        def protected_request(req):
            return req.method == "POST" and req.url == BETA_ORIGIN + "/v1/content"
        phase = "return-after-restart-request"
        with second.expect_request(protected_request):
            confirm_return.click()
        phase = "return-after-restart-portal-receipt"
        result.wait_for()
        if result.inner_text() != "The return is saved in Portal. Desktop sync happens separately.":
            raise ValueError("Portal did not verify the final return")
        phase = "desktop-confirmed-shared-return"
        receipt()
        returned = {"both_saw_offer":True,"one_loan":True,"same_passkey":True,"shared_return":True}
        if issue_followup is not None:
            phase = "other-card-still-active-after-first-return"
            second.get_by_role("button",name="My cards",exact=True).click()
            second.get_by_role("button",name=f"Return territory · {second_name}",exact=True).wait_for()
            if second.get_by_role("button",name=f"Return territory · {name}",exact=True).count():
                raise ValueError("A closed first generation is still active")
            phase = "ordinary-member-returns-second"
            second.get_by_role("button",name=f"Return territory · {second_name}",exact=True).click()
            second_review = second.get_by_label("Mark as completed",exact=True)
            second_review.wait_for(state="visible")
            if second_review.is_checked():
                second_review.uncheck()
            with second.expect_request(protected_request):
                second.get_by_role("button",name="Confirm return",exact=True).click()
            second.get_by_text("The return is saved in Portal. Desktop sync happens separately.",exact=True).wait_for()
            phase = "desktop-confirmed-second-catalog-return"
            receipt(number=followup_number)
            returned["catalog_both_returned"] = True
        return returned
    except Exception as error:
        if phase.startswith("catalog-member-"):
            print("Shared catalog HTTP: " + ", ".join(
                f"{step}={'/'.join(map(str,statuses[-4:]))}" for step,statuses in catalog_http.items()),flush=True)
            try:
                states = {
                    "Your territories could not be loaded securely.": "denied",
                    "No digital territories are available.": "empty",
                    "Loading available territories…": "loading",
                    "": "no-message",
                }
                mine_states = {
                    "Your territories could not be loaded securely.": "denied",
                    "You have no active territories.": "empty",
                    "Loading your active territories…": "loading",
                    "": "no-message",
                }
                mine = second.locator("[data-mine-status]").text_content(timeout=1000)
                print(f"Shared catalog Mine: state={mine_states.get(mine,'other')}, "
                      f"retain_buttons={second.locator('[data-loan-choice=retain]').count()}.",flush=True)
                label = second.locator("[data-available-status]").text_content(timeout=1000)
                claim = second.locator("[data-claim-result]").text_content(timeout=1000) or ""
                print(f"Shared catalog page: available={states.get(label,'other')}, "
                      f"buttons={second.locator('[data-claim-index]').count()}, "
                      f"claim_unknown={claim.startswith('Assignment could not be confirmed.')}, "
                      f"confirmed={second.locator('#portal-login[data-auth-state=confirmed]').count() == 1}.",
                      flush=True)
            except Exception:
                print("Shared catalog page: state unavailable.",flush=True)
        print(f"Shared installed browser stopped at {phase}: {type(error).__name__}.",flush=True)
        raise RuntimeError(f"Installed shared journey stopped at {phase}") from None
