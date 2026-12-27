"""HAOS Beta sign-in UI for the guarded account store, not the fixture login."""
from contextlib import contextmanager
from urllib.parse import urlencode

from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, HTMLResponse, Response

from .access_policy import uuid
from .app import FRONTEND
from .content_http import _install_checked_content_route
from .content_profile import digest
from .haos_login import _OWNED_CARD_ACTIONS, _OWNED_CARD_READS, _VersionedLogin
from .haos_account_runtime import HAOSAccountRuntime, open_haos_account_runtime, serve_owned_peer_transport
from .haos_publisher_invitation import PublisherInvitation
from .public_beta_login import BETA_ORIGIN, _tunnel_socket_only
from .session_security import SECURITY_HEADERS


def _internal(login):
    value = login._login if type(login) is HAOSAccountRuntime else login
    if type(value) is not _VersionedLogin or not hasattr(value,"_gate"):
        raise TypeError("A version-guarded HAOS transport is required")
    selected = frozenset(value._routes)
    if getattr(value,"_reviewed_card_lease",None) is not None:
        from .haos_reviewed_browser_lease import HAOSReviewedBrowserLease
        from .haos_reviewed_browser_read import _OPERATIONS
        from .haos_reviewed_browser_intent import OPERATIONS, ReviewedHAOSIntentAdmission

        from .haos_congregation_views import HAOSDirectoryStoredViews, HAOSDirectoryViews
        from .haos_reviewed_ib import ReviewedIBDisplay

        expected = frozenset(_OPERATIONS)|OPERATIONS
        views, ib = value._directory_views, value._reviewed_ib_display
        normal_ib = value._normal_fictional_ib
        if normal_ib is not None:
            from .haos_ib_anchor import HAOSFictionalIBRoutes, IB_MUTATIONS, IB_READS
            if (type(normal_ib) is not HAOSFictionalIBRoutes or normal_ib.owner is not value or ib is not None
                    or set(normal_ib.routes) != (IB_MUTATIONS|IB_READS)
                    or any(value._routes.get(op) is not route for op,route in normal_ib.routes.items())):
                raise TypeError("Unexpected normal fictional IB composition")
            expected |= frozenset(normal_ib.routes)
        statistics = value._directory_statistics
        if statistics is not None:
            if (type(statistics) is not HAOSDirectoryStoredViews or statistics.owner is not value or views is not None
                    or set(statistics.routes) != {"groups.mine","statistics.congregation"}
                    or any(value._routes.get(op) is not route for op,route in statistics.routes.items())):
                raise TypeError("Unexpected stored directory composition")
            expected |= frozenset(statistics.routes)
        proposals = value._normal_proposals
        if proposals is not None:
            from .haos_publisher_proposals import HAOSNormalProposalRoutes, PROPOSE, RECEIPT
            if (type(proposals) is not HAOSNormalProposalRoutes or proposals.owner is not value
                    or set(proposals.routes) != {PROPOSE,RECEIPT}
                    or any(value._routes.get(op) is not route for op,route in proposals.routes.items())):
                raise TypeError("Unexpected normal proposal composition")
            expected |= frozenset(proposals.routes)
        if views is not None:
            if (type(views) is not HAOSDirectoryViews or views.owner is not value
                    or set(views.routes) != {"groups.mine","statistics.congregation"}
                    or any(value._routes.get(op) is not route for op,route in views.routes.items())):
                raise TypeError("Unexpected directory composition")
            expected |= frozenset(views.routes)
        if ib is not None:
            if type(ib) is not ReviewedIBDisplay or ib.owner is not value or value._routes.get("ib.entries") is not ib.route:
                raise TypeError("Unexpected protected IB reader")
            expected |= {"ib.entries"}
        if (type(value._reviewed_card_lease) is not HAOSReviewedBrowserLease or value._fictional_session
                or selected != expected or value._owned_card_lease is not None
                or type(getattr(value,"_paired_beta_intent",None)) is not ReviewedHAOSIntentAdmission
                or value._paired_beta_intent._transport is not value):
            raise TypeError("Unexpected routes on the reviewed HAOS card transport")
        return value
    if selected:
        allowed = _OWNED_CARD_READS
        if selected & _OWNED_CARD_ACTIONS:
            from .haos_deployment import isolated_owned_cards_image
            from .paired_beta_intent import OwnedCardIntentView, PairedBetaIntentAdmission

            intent = getattr(value,"_paired_beta_intent",None)
            if not (isolated_owned_cards_image() and type(intent) is PairedBetaIntentAdmission
                    and intent._transport is value and type(intent._view_binding) is OwnedCardIntentView
                    and intent._view_binding.login is value):
                raise TypeError("Unexpected actions on the owned HAOS transport")
            allowed |= _OWNED_CARD_ACTIONS
        if value._owned_card_lease is None or selected != allowed:
            raise TypeError("Unexpected routes on the owned HAOS transport")
    return value


def _descriptor(login):
    _internal(login)
    descriptor = login.descriptor()
    if descriptor.get("origin") != BETA_ORIGIN:
        raise ValueError("Unexpected HAOS beta origin")
    return descriptor


def publisher_start_link(login, invitation):
    """Private invitation handoff. The one-time code is never put in the URL."""
    if type(invitation) is not PublisherInvitation or invitation.origin != BETA_ORIGIN:
        raise ValueError("A local Beta invitation is required")
    return _account_start_link(login, invitation.account_id)


def _account_start_link(login, account):
    """The fragment carries the verified device fingerprint, never a recovery code."""
    return BETA_ORIGIN + "/#" + urlencode({"account": uuid(account), "device-key": digest(_descriptor(login))})


def create_haos_browser_login(login, *, bundle):
    """Mount only on the owned tunnel socket; no startup, cards or account lookup."""
    descriptor = _descriptor(login)
    routes = _internal(login)._routes
    reviewed = getattr(_internal(login),"_reviewed_card_lease",None) is not None
    attrs = "data-reviewed-card-reads" if reviewed else ("data-owned-card-reads" if routes else "")
    if _OWNED_CARD_ACTIONS <= routes.keys():
        attrs += " data-reviewed-card-actions" if reviewed else " data-owned-card-actions"
    if getattr(_internal(login),"_transfer_browser",False) is True:
        attrs += " data-reviewed-transfer-recovery"
    extra_assets = ()
    directory_group = reviewed and (_internal(login)._directory_views is not None
                                    or _internal(login)._directory_statistics is not None)
    if directory_group or (reviewed and _internal(login)._directory_statistics is not None):
        attrs += " data-reviewed-directory"
        if directory_group:
            attrs += " data-reviewed-group"
        if _internal(login)._normal_proposals is not None:
            attrs += " data-reviewed-proposals"
        extra_assets += ("haos-congregation-view.mjs", "group-roster.mjs", "group-roster-view.mjs",
                         "group-publisher-proposal.mjs", "congregation-stats-view.mjs")
    editable_ib = reviewed and _internal(login)._normal_fictional_ib is not None
    if editable_ib or (reviewed and _internal(login)._reviewed_ib_display is not None):
        attrs += " data-reviewed-ib-display"
        extra_assets += ("protected-ib-list.mjs",)
        if editable_ib:
            import json
            from html import escape
            from .haos_ib_anchor import REPORT_ADDRESS, REPORT_NOTE

            fixture_ib = escape(json.dumps({"address":REPORT_ADDRESS,"note":REPORT_NOTE}),quote=True)
            attrs += f' data-reviewed-ib-cases data-reviewed-ib-fixtures="{fixture_ib}"'
            extra_assets += ("ib-case-summary.mjs", "ib-note.mjs")
    if type(bundle) is not bytes or not 1 <= len(bundle) <= 2_000_000:
        raise ValueError("A staged browser bundle is required")
    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None, debug=False)

    @app.middleware("http")
    async def private_headers(request: Request, call_next):
        response = await call_next(request)
        response.headers.update(SECURITY_HEADERS)
        return response

    _install_checked_content_route(app, login, thread_safe=type(login) is HAOSAccountRuntime)

    @app.get("/")
    async def index():
        return HTMLResponse("""<!doctype html>
<html lang="da"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover">
<title>LTM Portal Beta</title><link rel="stylesheet" href="/portal.css">
<script type="module" src="/haos-login.mjs"></script></head>
<body class="haos-portal">
<header class="shell-header"><div class="frame haos-header">
<div class="brand"><svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 96 96" class="haos-mark" aria-hidden="true"><defs><linearGradient id="blue" x1="0" y1="0" x2=".8" y2="1"><stop stop-color="#04afff"/><stop offset="1" stop-color="#0879ee"/></linearGradient><radialGradient id="black" cx=".2" cy="0" r="1.15"><stop stop-color="#24282d"/><stop offset="1" stop-color="#08090b"/></radialGradient></defs><rect x="1" y="1" width="94" height="94" rx="24" fill="url(#black)" stroke="#30363c" stroke-width=".6"/><g fill="url(#blue)" stroke="#39a7ff" stroke-width=".35" stroke-linejoin="round"><path d="M20 34Q20 30 24 28L37 21Q38 20 38 22V67L25 75Q20 78 20 73Z"/><path d="M43 21Q42 20 42 22V68L56 77Q57 78 57 76V31Z"/><path d="M62 30 73 23Q79 19 79 26V66Q79 70 75 72L62 80Q61 81 61 79V32Q61 31 62 30Z"/></g><g transform="translate(43 39) scale(.58)" stroke-linecap="round" stroke-linejoin="round"><path d="M33 84 H68 A11.5 11.5 0 0 0 68 61 Q66 61 64 62 A15 15 0 0 0 35 62 A11 11 0 1 0 33 84Z" fill="#101820" stroke="#080c12" stroke-width="5"/><path d="M33 84 H68 A11.5 11.5 0 0 0 68 61 Q66 61 64 62 A15 15 0 0 0 35 62 A11 11 0 1 0 33 84Z" fill="#101820" stroke="#f3f8ff" stroke-width="2.6"/><g transform="translate(40.4 60.5) scale(.8)" fill="none" stroke="#22adff" stroke-width="2.5"><path d="M3 12a9 9 0 0 1 9-9 9 9 0 0 1 6.7 3L21 8 M21 3v5h-5"/><path d="M21 12a9 9 0 0 1-9 9 9 9 0 0 1-6.7-3L3 16 M8 16H3v5"/></g></g></svg><span>LTM Portal</span><span class="haos-beta">Beta</span></div>
<label class="locale"><span data-entry-copy="language">Sprog</span>
<select id="language" aria-label="Sprog"><option value="da">Dansk</option><option value="en">English</option></select></label>
</div></header>
<main class="frame content haos-content">
<section class="hero haos-welcome" aria-labelledby="welcome-title">
<p class="eyebrow" data-entry-copy="eyebrow">DIT DISTRIKTSOVERBLIK</p>
<h1 id="welcome-title" data-entry-copy="welcome">Velkommen til LTM Portal</h1>
<p data-entry-copy="intro">Find dine distrikter, åbn kortet, og meld distriktet gennemgået, når du er klar.</p>
</section>
<section class="panel haos-entry-help" id="login-help" aria-labelledby="entry-title">
<p class="eyebrow" data-entry-copy="access">ADGANG TIL PORTALEN</p>
<h2 id="entry-title">Du har ikke adgang</h2>
<p id="login-message" role="status">Prøv at åbne dit personlige startlink fra invitationen i den browser, du brugte, da du satte Portal op.</p>
<div id="login-next-help" class="haos-entry-followup">
<h3 data-entry-copy="missingHelpTitle">Har du stadig brug for hjælp?</h3>
<p data-entry-copy="missingHelp">Spørg gerne din menigheds distriktstjener om hjælp.</p>
</div>
</section>
<section id="portal-login" class="panel" __CARD_READS__ hidden></section>
<section id="portal-transfer-recovery" class="panel" hidden></section>
<p id="login-entry-hint" class="haos-shortcut" hidden></p>
<button type="button" class="haos-shortcut" id="login-forget" hidden>Glem denne browser</button>
<p id="login-shortcut" class="haos-shortcut" hidden></p>
</main><footer class="frame footer" data-entry-copy="footer">LTM Portal Beta · Kun fiktive testdata</footer></body></html>""".replace("__CARD_READS__", attrs))

    @app.get("/haos-sign-in")
    async def sign_in():
        # No default account, account enumeration or invitation information.
        return {"descriptor": descriptor}

    @app.get("/device-content.mjs")
    async def content_bundle():
        return Response(bundle, media_type="text/javascript")

    for name in ("portal.css", "haos-login.mjs", "portal-login.mjs", "passkey.mjs", "s12-front.mjs", *extra_assets):
        def route_for(asset):
            async def asset_route():
                media = "text/css" if asset.endswith(".css") else "text/javascript"
                return FileResponse(FRONTEND / asset, media_type=media)
            return asset_route
        app.add_api_route("/" + name, route_for(name), methods=["GET"])

    return _tunnel_socket_only(app)


@contextmanager
def serve_haos_paired_sign_in(store, gate, *, bundle, read_desktop, verify_desktop_decision,
                              freshness_for,on_committed,clock=None,scope_broker=None,fictional_session=False,
                              issuance_scope_only=False):
    """Compose the isolated browser and peer surfaces into one account runtime.

    Entry-point code must supply checked Desktop authority before exposing this
    through its owned TLS socket. No ordinary preview or fallback is started.
    """
    with open_haos_account_runtime(store, gate, read_desktop=read_desktop,
            verify_desktop_decision=verify_desktop_decision,freshness_for=freshness_for,
            on_committed=on_committed,clock=clock,scope_broker=scope_broker,
            fictional_session=fictional_session,issuance_scope_only=issuance_scope_only) as runtime:
        app = create_haos_browser_login(runtime, bundle=bundle)
        with serve_owned_peer_transport(runtime):
            yield app, runtime
