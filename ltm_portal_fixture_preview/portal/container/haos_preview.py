"""Supervisor-only, persistent fictional preview; never serves Portal authentication."""
from contextlib import ExitStack, asynccontextmanager, contextmanager
from html import escape
import json
import os
from pathlib import Path
import re
import stat
import subprocess
import sys

from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, Response

from ..storage import (HAOS_V2_SLOT, database_ready, haos_v2_storage_ready,
                       persistent_haos_v2_storage_rehearsal, persistent_store)

INGRESS_PEER = "172.30.32.2"
PORT = 8099
ID = 10001
HOME = "ltm2-private-home"
REHEARSAL_HOME = "ltm2-haos-v2-rehearsal"
SLOT = "haos-preview"
FRONTEND = Path(__file__).resolve().parents[1] / "frontend"
HEADERS = {
    "Cache-Control": "no-store",
    "Content-Security-Policy": "default-src 'none'; script-src 'self'; style-src 'self'; connect-src 'self'; base-uri 'none'; frame-ancestors 'self'; form-action 'none'",
    "Referrer-Policy": "no-referrer",
    "X-Content-Type-Options": "nosniff",
}


def _recover_supervisor_fixture(top, flags, uid, gid, *, rehearsal=False):
    """Restore ownership only for the exact closed, private fictional store layout."""
    owner = (os.getuid(), os.getgid())
    with ExitStack() as opened:
        def checked(parent, name, *, directory):
            def valid(info):
                mode = stat.S_IMODE(info.st_mode)
                if (info.st_uid, info.st_gid) != owner:
                    return False
                if directory:
                    return stat.S_ISDIR(info.st_mode) and mode == 0o700
                return (stat.S_ISREG(info.st_mode) and info.st_nlink == 1
                        and mode in (0o600, 0o644))

            info = os.stat(name, dir_fd=parent, follow_symlinks=False)
            if not valid(info):
                raise ValueError("Unexpected HAOS restored fixture entry")
            entry_flags = flags if directory else os.O_NOFOLLOW | os.O_NONBLOCK
            fd = os.open(name, entry_flags, dir_fd=parent)
            opened.callback(os.close, fd)
            actual = os.fstat(fd)
            if not valid(actual) or (info.st_dev, info.st_ino) != (actual.st_dev, actual.st_ino):
                raise ValueError("Changed HAOS restored fixture entry")
            return fd

        home = checked(top, REHEARSAL_HOME if rehearsal else HOME, directory=True)
        if set(os.listdir(home)) != {".ltm-portal-synthetic"}:
            raise ValueError("Unexpected HAOS restored fixture home")
        store = checked(home, ".ltm-portal-synthetic", directory=True)
        slot_name = HAOS_V2_SLOT if rehearsal else SLOT
        if set(os.listdir(store)) != {slot_name}:
            raise ValueError("Unexpected HAOS restored fixture store")
        slot = checked(store, slot_name, directory=True)
        if set(os.listdir(slot)) != {".service.lock", "portal.sqlite3"}:
            raise ValueError("Expected a cold HAOS fixture backup")
        lock = checked(slot, ".service.lock", directory=False)
        db = checked(slot, "portal.sqlite3", directory=False)
        if (os.fstat(lock).st_size != 0 or not 100 <= os.fstat(db).st_size <= 16 * 1024 * 1024
                or os.pread(db, 16, 0) != b"SQLite format 3\x00"):
            raise ValueError("Unexpected HAOS restored fixture files")
        # No writes to the database. Validate every descriptor before changing
        # anything, tighten modes while root owns the files, then drop ownership
        # from the leaves up. The regular unprivileged store validates the DB.
        for fd in (lock, db):
            os.fchmod(fd, 0o600)
        for fd in (lock, db, slot, store, home):
            os.fchown(fd, uid, gid)


def initialize_private_home(parent=Path("/data"), uid=ID, gid=ID, *, rehearsal=False):
    """Prepare this app's private volume before dropping privileges."""
    home_name = REHEARSAL_HOME if rehearsal else HOME
    flags = os.O_DIRECTORY | os.O_NOFOLLOW
    top = os.open(parent, flags)
    try:
        info = os.fstat(top)
        if info.st_uid != os.getuid() or stat.S_IMODE(info.st_mode) & 0o022:
            raise ValueError("Unsafe HAOS fixture volume")
        created = False
        try:
            os.mkdir(home_name, 0o700, dir_fd=top)
            created = True
        except FileExistsError:
            pass
        # On restart, the directory belongs to the dropped UID and is 0700.
        # Inspect only its metadata; do not grant root permission to read it.
        home_flags = flags if created else flags | getattr(os, "O_PATH", 0)
        fd = os.open(home_name, home_flags, dir_fd=top)
        try:
            info = os.fstat(fd)
            if created:
                if info.st_uid != os.getuid() or stat.S_IMODE(info.st_mode) != 0o700:
                    raise ValueError("Unexpected new fixture home")
                if (info.st_uid, info.st_gid) != (uid, gid):
                    os.fchown(fd, uid, gid)
            info = os.fstat(fd)
            if (info.st_uid, info.st_gid) == (uid, gid) and stat.S_IMODE(info.st_mode) == 0o700:
                return
            # Supervisor's cold restore may normalize ownership to root and
            # regular file modes to 0644. Never adopt arbitrary existing paths.
            if (not created and os.getuid() == 0
                    and (info.st_uid, info.st_gid) == (0, 0)
                    and stat.S_IMODE(info.st_mode) == 0o700):
                _recover_supervisor_fixture(top, flags, uid, gid, rehearsal=rehearsal)
                return
            raise ValueError("Existing fixture home is not private or app-owned")
        finally:
            os.close(fd)
    finally:
        os.close(top)


def _supervisor_options(options):
    try:
        with options.open("rb") as source:
            raw = source.read(4097)
        if len(raw) > 4096:
            raise ValueError("Unexpected Supervisor options")
        return json.loads(raw)
    except FileNotFoundError:
        return {}


def _device_login_modes(options=Path("/data/options.json"), *, public_supported=False,
                        transport_supported=False):
    """Read Supervisor settings without loading any tunnel credentials."""
    return _validate_login_options(_supervisor_options(options), public_supported=public_supported,
                                   transport_supported=transport_supported)


def _validate_login_options(value, *, public_supported, transport_supported):
    allowed = {"private_device_login"}
    if public_supported:
        allowed.add("public_beta_login")
    if transport_supported:
        allowed.update(("congregation_peer_transport", "peer_fingerprint", "version_origin", "version_token",
                        "card_version_token", "directory_version_token", "paired_local_origin",
                        "fictional_catalog_followup", "accept_desktop_witness_setup", "review_after_local_stop"))
    if (type(value) is not dict or set(value) - allowed
            or any(key in value and type(value[key]) is not bool
                   for key in ("accept_desktop_witness_setup","review_after_local_stop"))):
        raise ValueError("Unexpected Supervisor options")
    private = value.get("private_device_login") is True
    public = value.get("public_beta_login") is True
    if private and public:
        raise ValueError("Choose only one fictional login mode")
    return private, public


def _supervisor_startup_config(options=Path("/data/options.json"), *, public_supported, paired_candidate):
    """Select listener modes and pairing from the same validated startup snapshot."""
    return _startup_modes(_supervisor_options(options), public_supported=public_supported,
                          paired_candidate=paired_candidate)


def _startup_modes(value, *, public_supported, paired_candidate):
    private, public = _validate_login_options(value, public_supported=public_supported,
                                              transport_supported=paired_candidate)
    transport = paired_candidate and value.get("congregation_peer_transport") is True
    local = paired_candidate and value.get("paired_local_origin") is True
    return private, public, transport, local, value if transport else None


def _review_only_options(value):
    """No implicit listener, no adoption of an existing operator configuration."""
    if (set(value) <= {"fictional_catalog_followup", "private_device_login"}
            and value.get("private_device_login") is False
            and not os.path.lexists("/config/fictional-peer")):
        return dict(value)
    return None


def device_login_requested(options=Path("/data/options.json")):
    """Keep the original private-device configuration contract."""
    return _device_login_modes(options)[0]


def _stop_device_login(process):
    if process.poll() is None:
        process.terminate()
        try:
            process.wait(timeout=8)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait()


def run_existing_channel_fixture(peer_dir, action, **data):
    """Private Supervisor rehearsal only: never starts from an HTTP route."""
    if os.environ.get("LTM_PRIVATE_PAIR_CANDIDATE") != "1":
        raise ValueError("An explicit existing-channel fixture build is required")
    from scripts.ltm2_haos_peer_bridge import portal_first_offer, portal_resume_pending_return, portal_return_poll
    operations = {"offer": portal_first_offer, "return": portal_return_poll, "resume-return": portal_resume_pending_return}
    if action not in operations:
        raise ValueError("Unknown private Portal action")
    return operations[action](peer_dir, channel=True, **data)


@contextmanager
def existing_channel_paired_origin(*, inbox, connection, source, beta_config, bundle,
                                   certificate, key, ca_bundle, runtime_directory):
    """Serve the existing Beta passkey state during one live witnessed peer lease.

    The isolated HAOS runner owns this context and its open mTLS connection.
    No Supervisor option, CLI, HTTP request or tunnel can select the paired
    route, supply its proof, or extend the Desktop's lease.
    """
    if os.environ.get("LTM_PRIVATE_PAIR_CANDIDATE") != "1":
        raise ValueError("An explicit existing-channel fixture build is required")
    from portal.access_policy import require
    from portal.paired_beta_read import PairedBetaRead
    from scripts.ltm2_fictional_sync_witness import CommittedSource
    from scripts.ltm2_public_beta_login import _owned_origin

    require(type(source) is CommittedSource and not source._ib_enabled)
    view = PairedBetaRead(inbox, connection, source)
    view._checked_inbox()
    require(source.binding == inbox.binding and source.credential_id == inbox.credential_id
            and source._registry.path == inbox.path
            and (source.desktop_stream, source.portal_stream) == (inbox.desktop_stream, inbox.portal_stream))
    source.check()
    require(beta_config is not None)
    with _owned_origin(enabled=True, bundle=bundle, certificate=certificate, key=key,
                       ca_bundle=ca_bundle, runtime_directory=runtime_directory,
                       beta_config=beta_config, paired_read=view, paired_actions=True) as owned:
        source.check()
        yield owned


def _pairing_help(preparation, *, enabled, listening):
    """Fixed operator hints. Listening is not evidence that Desktop is paired."""
    if preparation == "invalid":
        return "Portalens lokale opsætning kunne ikke læses. Ret opsætningen, og genstart Portal."
    if preparation != "configured":
        return "Portal mangler lokal opsætning til denne installation. Ingen parring er bekræftet."
    if not enabled:
        return "Den interne forbindelse er slået fra. Slå den til for begge beta-apps i Home Assistant, når parringen er klargjort."
    if not listening:
        return "Portal kunne ikke åbne den interne forbindelse. Kontrollér den lokale parring, og genstart Portal."
    return "Portal lytter internt. Åbn Portal-indstillinger i Desktop, og test forbindelsen. Kort og invitationer er ikke slået til."


def create_preview_app(*, store=persistent_store, rehearsal=False, device_login=False, public_beta=False,
                       paired_connection=False, congregation_transport=False, pairing_options=None,
                       open_owned_accounts=None, open_owned_origin=None, review_only=False):
    if review_only and (not paired_connection or congregation_transport or rehearsal or device_login
                        or public_beta or pairing_options is None or open_owned_accounts is not None):
        raise ValueError("An initial review cannot start a login or transport")
    pairing_ui = congregation_transport or review_only
    if open_owned_accounts is not None and (not callable(open_owned_accounts)
            or not paired_connection or not congregation_transport or pairing_options is None
            or rehearsal or device_login or public_beta):
        raise ValueError("An owned account runtime requires the paired launcher without a parallel login process")
    if open_owned_origin is not None and (not callable(open_owned_origin) or open_owned_accounts is None):
        raise ValueError("A guarded origin must share the paired owner account runtime")
    check = haos_v2_storage_ready if rehearsal else database_ready

    @asynccontextmanager
    async def lifespan(app):
        context = persistent_haos_v2_storage_rehearsal() if rehearsal else store("load", SLOT)
        with context as path:
            if not check(path):
                raise RuntimeError("The isolated HAOS preview store could not start")
            app.state.path = path
            process = peer_process = paired_receiver = ci_worker = None
            peers = ExitStack()
            app.state.peer_listener_started = False
            app.state.card_startup = "not_configured"
            app.state.pair_help = None
            try:
                child = None
                if not rehearsal:
                    if device_login and public_beta:
                        raise ValueError("Choose only one fictional login mode")
                    if device_login:
                        child = "portal.container.haos_device_preview"
                    elif public_beta:
                        child = "portal.container.haos_public_beta_tunnel"
                if child:
                    process = subprocess.Popen([sys.executable, "-m", child], stdin=subprocess.DEVNULL)
                if pairing_ui and paired_connection and not rehearsal and pairing_options is not None:
                    from portal.haos_pair_setup import serve_portal_pairing
                    peers.enter_context(serve_portal_pairing(pairing_options, app.state, review_only=review_only,
                                                           open_owned_accounts=open_owned_accounts,open_owned_origin=open_owned_origin))
                elif congregation_transport and paired_connection and not rehearsal:
                    from portal.haos_peer_transport import portal_transport_service
                    try:
                        peers.enter_context(portal_transport_service())
                    except (OSError, ValueError):
                        pass  # Leave existing browser login usable when pairing is not ready.
                    else:
                        app.state.peer_listener_started = True
                root = Path(__file__).resolve().parents[2]
                ci_image = paired_connection and (root / "ci-local-peer").is_file()
                capsule = (Path("/data/ltm2-private-home/ci-fictional-peer") if ci_image
                           else Path("/config/fictional-peer"))
                if not rehearsal and ci_image and (root / "haos_ci_fixture_service.py").is_file():
                    ci_worker = subprocess.Popen([sys.executable, "-B", str(root / "haos_ci_fixture_service.py"),
                        "portal", "serve"], stdin=subprocess.DEVNULL)
                if not pairing_ui and not rehearsal and paired_connection and (capsule / "peer.json").is_file():
                    peer_process = subprocess.Popen([sys.executable, "-m", "scripts.ltm2_haos_peer_bridge",
                        "--private-fictional", "--existing-channel", "portal-service", str(capsule)],
                        stdin=subprocess.DEVNULL)
                if (not pairing_ui and not rehearsal and paired_connection and not ci_image and not public_beta
                        and os.environ.get("LTM_SUPERVISOR_REHEARSAL_ORIGIN") != "1"
                        and (capsule / "haos-sync.json").is_file()):
                    paired_receiver = subprocess.Popen([sys.executable, "-m",
                        "scripts.ltm2_haos_paired_receiver"], stdin=subprocess.DEVNULL)
                yield
            finally:
                app.state.path = None
                peers.close()
                for child_process in (ci_worker, paired_receiver, peer_process, process):
                    if child_process is not None:
                        _stop_device_login(child_process)

    app = FastAPI(lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None,
                  debug=False, redirect_slashes=False)
    app.state.path = None

    @app.middleware("http")
    async def private_ingress(request: Request, call_next):
        peer = request.client.host if request.client else None
        if peer != INGRESS_PEER and not (peer == "127.0.0.1" and request.url.path == "/health"):
            return JSONResponse({"status": "denied"}, status_code=403, headers=HEADERS)
        response = await call_next(request)
        response.headers.update(HEADERS)
        return response

    if paired_connection and pairing_ui and not (rehearsal or device_login or public_beta):
        @app.post("/approve-desktop")
        async def approve_desktop(request: Request):
            review = getattr(app.state, "first_review", None)
            headers = request.headers
            if (review is None or headers.get("sec-fetch-site") != "same-origin"
                    or headers.get("content-type") != "text/plain"
                    or not headers.get("x-ingress-path", "").startswith("/api/hassio_ingress/")
                    or headers.get("x-ltm-tunnel") not in (None, "allow")
                    or ("x-ltm-tunnel" in headers and not review.tunnel)
                    or not headers.get("x-ltm-review")):
                return Response(status_code=403)
            raw = bytearray()
            async for chunk in request.stream():
                if len(raw) + len(chunk) > 64:
                    return Response(status_code=403)
                raw.extend(chunk)
            if len(raw) != 64 or not raw.isascii() or not review.approve(
                    headers["x-ltm-review"], raw.decode(), tunnel=review.tunnel if "x-ltm-tunnel" in headers else None):
                return Response(status_code=403)
            return Response(status_code=202)

        @app.get("/first-review.js")
        def first_review_script():
            return Response(r"""
;(() => {
  const box = document.querySelector('[data-review]');
  if (!box) return;
  if (!window.isSecureContext) {
    box.querySelector('[role=status]').textContent = 'Åbn Home Assistant via HTTPS for at godkende Desktop.';
    return;
  }
  const pin = box.querySelector('[data-desktop-pin]');
  const check = box.querySelector('[data-reviewed]');
  const button = box.querySelector('[data-approve]');
  const status = box.querySelector('[role=status]');
  pin.oninput = () => { check.checked = false; button.disabled = true; };
  check.onchange = () => {
    button.disabled = !check.checked || !/^[a-f0-9]{64}$/.test(pin.value);
    status.textContent = check.checked && button.disabled ?
      'Indtast alle 64 tegn fra Desktop.' : 'Der åbnes ingen browseradgang.';
  };
  button.onclick = async () => {
    if (button.disabled || !check.checked) return;
    const choice = box.querySelector('[data-connector]');
    if (choice) choice.disabled = true;
    button.disabled = check.disabled = pin.disabled = true;
    try {
      const connector = box.querySelector('[data-connector]:checked');
      const headers = {'X-LTM-Review':box.dataset.review,'Content-Type':'text/plain'};
      if (connector) headers['X-LTM-Tunnel'] = 'allow';
      const result = await fetch('./approve-desktop', {method:'POST', mode:'same-origin',
        credentials:'same-origin', redirect:'error', cache:'no-store',
        headers, body:pin.value});
      if (result.status !== 202) throw new Error();
      status.textContent = 'Godkendelsen er modtaget. Genstart Desktop nu. Opdatér siden for at kontrollere parringen.';
    } catch {
      status.textContent = 'Godkendelsen kunne ikke bekræftes. Opdatér siden, og kontrollér status.';
    }
  };
})();
""", media_type="text/javascript")

    @app.get("/health")
    def health():
        ok = app.state.path is not None and check(app.state.path)
        result = {"status": "ok" if ok else "unavailable", "synthetic_only": True,
                  "portal_login": False, "ib_enabled": False}
        if rehearsal:
            result.update(storage_contract="2.0.0", paired=False)
        if paired_connection and not rehearsal:
            from portal.haos_deployment import preparation_state
            result["deployment_setup"] = preparation_state(Path("/config/ltm-deployment"), role="portal")
        if pairing_ui:
            result["peer_listener_started"] = app.state.peer_listener_started
            result["card_startup"] = app.state.card_startup
        return JSONResponse(result, status_code=200 if ok else 503)

    @app.get("/")
    def preview():
        source = (FRONTEND / "index.html").read_text(encoding="utf-8")
        source = source.replace('href="/portal.css"', 'href="./portal.css"')
        source = source.replace('src="/portal.js"', 'src="./portal.js"')
        source = source.replace('<main class="frame content">', '''<main class="frame content">
      <aside class="panel">HAOS-prøve: fiktive data. Kun visning gennem Home Assistant.
      Intet Portal-login, ingen rigtige kortdata og ingen synkronisering.</aside>''')
        if paired_connection and not rehearsal:
            from portal.haos_deployment import preparation_state
            setup = preparation_state(Path("/config/ltm-deployment"), role="portal")
            hint = app.state.pair_help or _pairing_help(setup, enabled=pairing_ui,
                                 listening=app.state.peer_listener_started)
            identity = ""
            if (pairing_ui and pairing_options is not None
                    and setup == "not_configured" and not app.state.peer_listener_started):
                from portal.haos_pair_setup import portal_setup_fingerprint

                pin = portal_setup_fingerprint()
                if type(pin) is str and re.fullmatch(r"[a-f0-9]{64}", pin):
                    identity = (f'<p>Portalens offentlige fingeraftryk: '
                                f'<code data-portal-pairing-identity>{pin}</code></p>')
                    review = getattr(app.state, "first_review", None)
                    nonce = review.challenge(pin) if review else None
                    if nonce:
                        public_choice = ""
                        if review.tunnel:
                            public_choice = ('<label><input type="checkbox" data-connector> '
                                'Tillad, at Desktop senere kan vælge betaportal.localterritorymanager.com '
                                'via den klargjorte tunnel. Adgangen forbliver slukket indtil da.</label>')
                        identity += f'''<div data-review="{nonce}">
                          <p>Gem først Portalens fingeraftryk og nøglerne i Desktop under Indstillinger → Portal.</p>
                          <label>Desktops offentlige fingeraftryk
                            <input data-desktop-pin autocomplete="off" spellcheck="false" maxlength="64">
                          </label>
                          <label><input type="checkbox" data-reviewed> Jeg har sammenlignet begge fingeraftryk
                          og godkender, at Portal modtager sine nøgler fra denne Desktop.</label>
                          {public_choice}
                          <button type="button" data-approve disabled>Godkend Desktop i 90 sekunder</button>
                          <p role="status">Godkendelsen åbner hverken privat eller offentlig browseradgang.</p>
                        </div>'''
                    if not app.state.pair_help:
                        hint = ("Kontrollér begge fingeraftryk, før du sammenkobler appsene."
                                if nonce else "Kontrollér opsætningen i Desktop, og opdatér siden.")
            panel = (f'<section class="panel" aria-labelledby="haos-pairing-title">'
                     f'<h2 id="haos-pairing-title">Forbind til Desktop</h2>'
                     f'<p>{escape(hint)}</p>{identity}</section>')
            if pairing_ui and pairing_options is not None and not (device_login or public_beta):
                return HTMLResponse(f'''<!doctype html><html lang="da"><head><meta charset="utf-8">
                  <meta name="viewport" content="width=device-width, initial-scale=1">
                  <title>Forbind til Desktop · LTM Portal Beta</title>
                  <link rel="stylesheet" href="./portal.css">
                  <script type="module" src="./first-review.js"></script></head>
                  <body><main class="frame portal-pairing">
                    <h1>LTM Portal Beta</h1>{panel}
                    <p>Adgang, invitationer og mail administreres i Desktop under Indstillinger → Portal.</p>
                  </main></body></html>''')
            source = source.replace('<div class="panels">', panel + '<div class="panels">', 1)
        if rehearsal:
            source = source.replace("HAOS-prøve: fiktive data.",
                                    "HAOS-prøve: fiktivt 2.0-lager uden parring.", 1)
        else:
            source = source.replace('</head>',
                '<script type="module" src="./haos-preview-cards.mjs"></script></head>', 1)
            source = source.replace('<div class="panels">', '''
    <section id="haos-test-cards" class="panel" aria-labelledby="haos-test-title" hidden>
      <h2 id="haos-test-title"></h2>
      <p data-intro></p>
      <fieldset class="haos-preview-card-list"><legend></legend></fieldset>
      <p data-empty></p>
      <figure id="haos-example-map" class="haos-preview-card" aria-live="polite" hidden>
        <figcaption></figcaption>
        <svg viewBox="0 0 240 175" role="img"><path></path></svg>
      </figure>
      <button type="button" data-close hidden></button>
    </section>
    <div class="panels">''', 1)
        return HTMLResponse(source)

    if not rehearsal:
        @app.get("/haos-preview-cards.mjs")
        def cards_script():
            return FileResponse(FRONTEND / "haos-preview-cards.mjs", media_type="text/javascript")

    @app.get("/portal.css")
    def css():
        return FileResponse(FRONTEND / "portal.css", media_type="text/css")

    @app.get("/portal.js")
    def js():
        script = (FRONTEND / "portal.js").read_text(encoding="utf-8")
        # The same Home Assistant Ingress session that served this page and its assets
        # must authenticate its relative health request. Leave the standalone Portal
        # script unchanged and never send credentials to a different origin.
        original = "fetch('/health', {cache: 'no-store', credentials: 'omit',"
        through_ingress = "fetch('./health', {cache: 'no-store', credentials: 'same-origin',"
        if script.count(original) != 1:
            raise RuntimeError("The HAOS preview health request needs updating")
        return Response(script.replace(original, through_ingress, 1), media_type="text/javascript")

    return app



@contextmanager
def _open_isolated_invitation_runtime():
    """Private handoff inside the disposable app, only after the account commit."""
    from tempfile import TemporaryDirectory
    from portal.haos_account_runtime import open_existing_haos_beta_login

    with TemporaryDirectory(prefix="ltm-owned-invites-",dir="/tmp") as work:
        path = Path(work) / "invitation.json"
        staging = path.with_suffix(".creating")
        published = False

        def publish(invite):
            nonlocal published
            if published:
                raise PermissionError("The isolated handoff accepts exactly one invitation")
            raw = json.dumps({"account":invite.account_id,"code":invite.code},separators=(",",":")).encode()
            fd = os.open(staging,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600)
            try:
                with os.fdopen(fd,"wb") as file:
                    file.write(raw)
                os.link(staging,path,follow_symlinks=False)
                published = True
            finally:
                staging.unlink(missing_ok=True)

        with ExitStack() as lifetime:
            # A malformed or unconfirmed capsule is never a fallback.
            from portal.haos_deployment import isolated_owned_cards_image
            from scripts.ltm2_haos_paired_receiver import ENABLE_FILE,serve_owned_card_leases

            runtime = None

            def read_current_scope(account):
                if runtime is None:
                    raise PermissionError("The isolated account owner is not ready")
                return runtime.owned_card_delivery_scope(account)

            lease = (lifetime.enter_context(serve_owned_card_leases(read_current_scope=read_current_scope))
                     if os.path.lexists(ENABLE_FILE) else None)
            runtime = lifetime.enter_context(open_existing_haos_beta_login(fictional_session=True,
                _isolated_sink=publish,_isolated_card_lease=lease,
                _isolated_card_actions=lease is not None and isolated_owned_cards_image()))
            yield runtime

def _isolated_owned_login(root, *, paired_candidate, congregation_transport, rehearsal,
                          device_login, public_beta):
    marker = root / "ci-owned-login"
    if not marker.is_file():
        return {}
    if not (paired_candidate and congregation_transport and not (rehearsal or device_login or public_beta)
            and not (root / "ci-local-peer").is_file()
            and marker.read_bytes() == b"isolated owned login only\n"):
        raise ValueError("The isolated account listener requires the paired test image and no fallback")
    from scripts.ltm2_public_beta_login import serve_isolated_paired_origin

    return {"open_owned_accounts":_open_isolated_invitation_runtime,
            "open_owned_origin":serve_isolated_paired_origin}


def _paired_slot_present(folder):
    """Treat incomplete paired state as paired; do not reopen earlier login."""
    from portal.haos_deployment import FILE

    for name in (FILE, "portal-accounts"):
        try:
            (folder / name).lstat()
        except FileNotFoundError:
            continue
        return True
    return False


def _login_launchers(root, *, paired_candidate, congregation_transport, rehearsal,
                     device_login, public_beta, paired_state_present=False, local_beta=False,_reviewed_transfer_sink=None):
    """One startup owner; disabling pairing must not reopen an old login."""
    if _reviewed_transfer_sink is not None and (not local_beta or not callable(_reviewed_transfer_sink)):
        raise ValueError("Reviewed transfer is available only to a trusted local paired composition")
    if local_beta:
        from portal.haos_deployment import isolated_owned_login_image
        if (not paired_candidate or not congregation_transport or rehearsal or device_login
                or public_beta or isolated_owned_login_image() or (root / "ci-local-peer").exists()):
            raise ValueError("The normal local origin requires a paired Beta without another login")
        from portal.haos_invitation_handoff import open_congregation_login,open_paired_group_mail_login
        from portal.container.haos_public_beta_tunnel import serve_local_congregation_origin

        if _reviewed_transfer_sink is not None:
            from functools import partial
            accounts=partial(open_congregation_login,_reviewed_transfer_sink=_reviewed_transfer_sink)
        else:
            accounts=open_paired_group_mail_login
        return {"open_owned_accounts":accounts,
                "open_owned_origin":serve_local_congregation_origin}, False
    isolated = _isolated_owned_login(root, paired_candidate=paired_candidate,
        congregation_transport=congregation_transport, rehearsal=rehearsal,
        device_login=device_login, public_beta=public_beta)
    if isolated:
        return isolated, False
    if paired_candidate and paired_state_present:
        if device_login:
            raise ValueError("A paired Beta must not reopen the unpaired device login")
        if not congregation_transport:
            return {}, False  # Keep the existing paired profile closed, not replaced.
    if paired_candidate and congregation_transport and public_beta and not (rehearsal or device_login):
        from portal.haos_invitation_handoff import open_paired_group_mail_login
        from portal.container.haos_public_beta_tunnel import serve_congregation_beta

        return {"open_owned_accounts":open_paired_group_mail_login,
                "open_owned_origin":serve_congregation_beta}, False
    return {}, public_beta


def _stop_review_app():
    """Private, receive-only witness review. Never constructs a Portal origin."""
    @asynccontextmanager
    async def lifespan(app):
        from portal.haos_peer_transport import portal_transport_service
        with ExitStack() as peers:
            try:
                peers.enter_context(portal_transport_service(stop_review_only=True))
            except (OSError, ValueError):
                app.state.peer_ready = False
            else:
                app.state.peer_ready = True
            yield

    app = FastAPI(lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None,
                  debug=False, redirect_slashes=False)
    app.state.peer_ready = False

    @app.middleware("http")
    async def private_ingress(request: Request, call_next):
        peer = request.client.host if request.client else None
        if peer != INGRESS_PEER and not (peer == "127.0.0.1" and request.url.path == "/health"):
            return JSONResponse({"status": "denied"}, status_code=403, headers=HEADERS)
        response = await call_next(request)
        response.headers.update(HEADERS)
        return response

    @app.get("/health")
    async def health():
        return {"status": "ok", "mode": "stop-review"}

    @app.get("/", response_class=HTMLResponse)
    async def status():
        peer = ("Desktop kan kontrollere dataversionerne." if app.state.peer_ready
                else "Den private forbindelse kunne ikke åbnes.")
        return ("<!doctype html><html lang='da'><meta charset='utf-8'>"
                "<title>Portal er lukket</title><h1>Portal er lukket</h1><p>" + peer
                + "</p><p>Login, invitationer og kort er fortsat lukket."
                  " Ingen kortspærringer er fjernet.</p>")

    return app


def _supervisor_server(config, *, deployment_root=None):
    """Check durable disable before creating any listener and while serving."""
    import uvicorn
    from portal.haos_setup import apply_local_service_stop, local_service_stop_requested

    if deployment_root is not None and local_service_stop_requested(deployment_root):
        return None

    class SupervisorServer(uvicorn.Server):
        async def on_tick(self, counter):
            if (deployment_root is not None and counter % 10 == 0
                    and apply_local_service_stop(self, deployment_root)):
                print("LTM Portal Beta lukker nu: lokal afbrydelse registreret.", flush=True)
            return await super().on_tick(counter)

    return SupervisorServer(config)


if __name__ == "__main__":
    # No externally configured storage paths, proxy claims, credentials or ports.
    if os.getuid() != 0:
        raise SystemExit("The Supervisor image must initialize its own private volume")
    args = sys.argv[1:]
    if args not in ([], ["--v2-storage-rehearsal"]):
        raise SystemExit("Unknown private Supervisor app variant")
    rehearsal = bool(args)
    device_login = public_beta = congregation_transport = local_beta = False
    paired_candidate = os.environ.get("LTM_PRIVATE_PAIR_CANDIDATE") == "1"
    pairing_options = None
    review_only = stop_review = False
    from portal.haos_peer_registry import DEPLOYMENT_ROOT
    from portal.haos_setup import local_service_stop_requested

    if not rehearsal and os.environ.get("LTM_PRIVATE_DEVICE_PREVIEW") == "1":
        snapshot = _supervisor_options(Path("/data/options.json"))
        device_login, public_beta, congregation_transport, local_beta, pairing_options = _startup_modes(
            snapshot, public_supported=os.environ.get("LTM_PUBLIC_BETA_PREVIEW") == "1", paired_candidate=paired_candidate)
        stop_review = paired_candidate and snapshot.get("review_after_local_stop") is True
        if paired_candidate and not (device_login or public_beta or congregation_transport or local_beta):
            pairing_options = _review_only_options(snapshot)
            review_only = pairing_options is not None
    if paired_candidate and not rehearsal and not stop_review and local_service_stop_requested(DEPLOYMENT_ROOT):
        print("LTM Portal Beta starter ikke: lokal afbrydelse registreret.", flush=True)
        raise SystemExit(0)
    if not stop_review:
        login, public_beta = _login_launchers(Path(__file__).resolve().parents[2],
            paired_candidate=paired_candidate,congregation_transport=congregation_transport,
            rehearsal=rehearsal,device_login=device_login,public_beta=public_beta,
            paired_state_present=paired_candidate and _paired_slot_present(Path("/config/ltm-deployment")),
            local_beta=local_beta)
        initialize_private_home(rehearsal=rehearsal)
    if not stop_review and (congregation_transport or review_only):
        from portal.haos_pair_setup import prepare_card_workspace, prepare_directory, prepare_owned_card_dirs
        prepare_directory(Path("/config/ltm-deployment"), ID)
        prepare_owned_card_dirs("portal")
        prepare_card_workspace("portal")
    os.setgroups([])
    os.setgid(ID)
    os.setuid(ID)
    import signal
    import uvicorn

    if stop_review:
        if not local_service_stop_requested(DEPLOYMENT_ROOT):
            raise SystemExit("Der er ingen lokal afbrydelse at afstemme. Portal åbnes ikke i denne tilstand.")
        app = _stop_review_app()
    else:
        app = create_preview_app(rehearsal=rehearsal, device_login=device_login, public_beta=public_beta,
            paired_connection=paired_candidate, congregation_transport=congregation_transport,
            pairing_options=pairing_options,review_only=review_only,**login)
    server = _supervisor_server(uvicorn.Config(app,
        host="0.0.0.0", port=PORT, workers=1, reload=False,
        proxy_headers=False, forwarded_allow_ips="", access_log=False,
        server_header=False, ws="none", timeout_graceful_shutdown=5,
    ), deployment_root=DEPLOYMENT_ROOT if paired_candidate and not rehearsal and not stop_review else None)
    if server is None:
        print("LTM Portal Beta starter ikke: lokal afbrydelse registreret.", flush=True)
        raise SystemExit(0)
    # Uvicorn replays SIGTERM to the previous handler after completing shutdown.
    # Let that handler request the same normal shutdown instead of killing the
    # already-stopped app (143), which Supervisor reports as an error.
    previous_term = signal.signal(signal.SIGTERM, server.handle_exit)
    try:
        server.run()
    finally:
        signal.signal(signal.SIGTERM, previous_term)
    if not server.started:
        raise SystemExit(3)
