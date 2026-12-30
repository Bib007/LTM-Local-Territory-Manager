"""One pre-provisioned fictional card in the ordinary HAOS Desktop beta app."""
from hashlib import sha256
import hmac
import json
import os
from pathlib import Path
import re
import stat
from contextlib import contextmanager
from threading import Event, Lock, Thread

from distrikt.app.desktop_inbox import high as inbox_high
from distrikt.app.desktop_outbox import delivery_config, delivery_high
from portal.access_policy import require
from portal.beta_data_version import BetaDataVersion
from portal.card_assignments import _pack
from portal.storage import _private, _safe_ancestors
from scripts.ltm2_fictional_desktop_store import open_fixture
from scripts.ltm2_fictional_pair_marker import _HAOS_ROLE_PRIVATE_CONFIG
from scripts.ltm2_fictional_a05_exchange import capture_first_offer, capture_first_targeted_source
from scripts.ltm2_haos_peer_bridge import (
    _HAOS_OWNED_CARD_DESKTOP, _desktop_exchange_store, _desktop_marker_round, _local_evidence_frame,
    desktop_app_tls, desktop_first_offer, desktop_return_poll, desktop_send_targeted_card,
)

CAPSULE = Path("/data/ltm-desktop-peer-fictional-beta1")
WORKSPACE = Path("/data/ltm-2.0-beta-fictional/workspace")
PROVISIONED = CAPSULE / "haos-sync.json"


def _configuration():
    require(os.environ.get("LTM_PRIVATE_PAIR_CANDIDATE") == "1")
    _safe_ancestors(CAPSULE)
    _private(CAPSULE, directory=True)
    fd = os.open(PROVISIONED, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, "rb") as source:
        info = os.fstat(source.fileno())
        require(stat.S_ISREG(info.st_mode) and info.st_uid == os.getuid()
                and info.st_nlink == 1 and not info.st_mode & 0o077)
        raw = source.read(1025)
    require(0 < len(raw) <= 1024)
    config = json.loads(raw)
    require(type(config) is dict and _pack(config) == raw and config.keys() == {"profile", "receipt_key"}
            and config["profile"] in ("ltm-haos-paired-fictional-1","ltm-haos-paired-fictional-targeted-1")
            and type(config["receipt_key"]) is str
            and re.fullmatch(r"[a-f0-9]{64}", config["receipt_key"]) is not None)
    for name in ("app.key", "app.pem", "ca.pem", "peer.json"):
        _private(CAPSULE / name)
    require(BetaDataVersion.from_haos_file(_HAOS_ROLE_PRIVATE_CONFIG["desktop"], role="desktop") is not None)
    return bytes.fromhex(config["receipt_key"]), config["profile"] == "ltm-haos-paired-fictional-targeted-1"


def _require_live_operation(*_):
    # The bridge temporarily installs the role-owned verified marker. No
    # ordinary settings/cards route may commit on a mere local sidecar.
    return False


def open_paired_workspace(path):
    require(path == WORKSPACE)
    _configuration()
    _safe_ancestors(WORKSPACE)
    _private(WORKSPACE, directory=True)
    # This opening does not migrate, stage or provision a pair. It exposes
    # only a locally consistent fictional workspace; remote writes require
    # the fresh independent checks at the bounded exchange entry point.
    store = open_fixture(WORKSPACE, contract_version="2.0.0")
    try:
        config = store.get("settings", "config")
        require(type(config) is dict and config.get("external_data_enabled") is False)
        store._desktop_outbox._fixture_marker = _require_live_operation
    except BaseException:
        store.close()
        raise
    return store



@contextmanager
def open_owned_haos_card_workspace():
    """Only reopen an externally provisioned, marked and isolated card workspace."""
    from contextlib import closing
    import fcntl
    from distrikt.app.desktop_outbox import guard_path
    from portal.haos_deployment import isolated_owned_login_image

    require(os.environ.get("LTM_PRIVATE_PAIR_CANDIDATE") == "1" and isolated_owned_login_image())
    path = _HAOS_OWNED_CARD_DESKTOP
    _safe_ancestors(path)
    _private(path,directory=True)
    _private(guard_path(path))
    lock_path = path.parent / ".desktop-card-owner.lock"
    fd = os.open(lock_path,os.O_CREAT|os.O_RDWR|os.O_NOFOLLOW,0o600)
    try:
        _private(lock_path)
        fcntl.flock(fd,fcntl.LOCK_EX|fcntl.LOCK_NB)
        with closing(open_fixture(path,contract_version="2.0.0")) as store:
            config = store.get("settings","config") or {}
            require(config.get("external_data_enabled") is False
                    and store._desktop_outbox.verify().get("targeted_tail_sha256") is not None)
            store._desktop_outbox._fixture_marker = _require_live_operation
            yield store
    finally:
        os.close(fd)

def offer_owned_card_read(store, *, capsule):
    """Send evidence for one read of the already acknowledged fictional card.

    This is not a delivery, provisioning, or authorization path. The Portal
    reader independently matches the live signed-in account and its own ACK.
    """
    from distrikt.app.assignment_sync import (
        capture_synthetic_snapshot, read_acknowledged_owned_card_fixture,
    )

    from portal.haos_deployment import isolated_owned_login_image

    marker_config = BetaDataVersion.from_haos_file(
        _HAOS_ROLE_PRIVATE_CONFIG["desktop"],role="desktop")
    require(os.environ.get("LTM_PRIVATE_PAIR_CANDIDATE") == "1" and isolated_owned_login_image()
            and marker_config is not None
            and marker_config.origin == "https://ltm-beta-cards-version.test")
    with _desktop_exchange_store(None, None, owned_store=store, versioned=True, owned_card_profile=True) as owned:
        with desktop_app_tls(capsule, channel=True, owned_sync=True) as (desktop,link,credential):
            binding = desktop.authorize_transport(link,credential)
            link.settimeout(2)
            link.sendall(b"P")
            response = link.recv(1)
            if response == b"0":
                return False
            require(response == b"1")
            marker = _desktop_marker_round(owned,desktop,link,credential)
            offer = read_acknowledged_owned_card_fixture(owned,desktop,link,credential)
            snapshot = capture_synthetic_snapshot(owned,desktop,link,credential,
                                                  targeted=offer,owned_card_profile=True)
            with marker.desktop_offer(snapshot["state"]):
                require(desktop.authorize_transport(link,credential) == binding)
                _local_evidence_frame(link,b"T",offer)
                _local_evidence_frame(link,b"O",_pack(snapshot))
                link.settimeout(5)
                result = link.recv(1)
                if result == b"M":
                    from portal.haos_deployment import isolated_owned_cards_image

                    require(isolated_owned_cards_image())
                    marker = _desktop_marker_round(owned,desktop,link,credential)
                    link.settimeout(2)
                    result = link.recv(1)
                require(result == b"1")
                require(desktop.authorize_transport(link,credential) == binding)
                marker.participant("desktop")("verify",None,snapshot["state"])
            return True


def deliver_owned_card_stage(store, *, capsule, receipt_key, read_current_scope, targeted):
    """Send one owned HAOS fixture batch and adopt only its exact durable ACK."""
    from distrikt.app.assignment_sync import (accept_synthetic_ack,capture_synthetic_snapshot,
        prepare_synthetic_exchange,prepare_targeted_synthetic_exchange,read_targeted_synthetic_offer)
    from portal.haos_deployment import isolated_owned_login_image
    from portal.haos_peer_transport import VerifiedDesktopScope
    from scripts.ltm2_fictional_a05_exchange import (capture_first_owned_account,first_owned_account_request,
        owned_targeted_request,send_exchange)
    from scripts.ltm2_haos_peer_bridge import _metadata,CHANNEL_PORTAL

    version = BetaDataVersion.from_haos_file(_HAOS_ROLE_PRIVATE_CONFIG["desktop"],role="desktop")
    require(os.environ.get("LTM_PRIVATE_PAIR_CANDIDATE") == "1" and isolated_owned_login_image()
            and version is not None and version.origin == "https://ltm-beta-cards-version.test"
            and callable(read_current_scope) and type(targeted) is bool
            and type(receipt_key) is bytes and len(receipt_key) == 32)
    binding,expected = _metadata(capsule,channel=True)
    scope = read_current_scope()
    require(type(scope) is VerifiedDesktopScope and scope.enabled is True and scope.invitation is None
            and scope.binding is not None and (scope.binding.identity()[:3],scope.binding.desktop_pin,
                scope.binding.portal_pin) == (binding.identity()[:3],binding.desktop_pin,binding.portal_pin))
    with _desktop_exchange_store(None,None,owned_store=store,versioned=True,owned_card_profile=True) as owned:
        outbox = owned._desktop_outbox
        current = outbox.verify()
        portal_stream,key_hash = delivery_config(outbox.db)
        require(hmac.compare_digest(sha256(receipt_key).hexdigest(),key_hash)
                and (current["stream_sequence"],delivery_high(outbox.db)) == ((4,1) if targeted else (1,0)))
        with desktop_app_tls(capsule,channel=True,owned_sync=True) as (desktop,link,credential):
            require(credential == expected)
            observed = desktop.authorize_transport(link,credential)
            link.settimeout(2)
            link.sendall(b"T" if targeted else b"U")
            marker = _desktop_marker_round(owned,desktop,link,credential)
            if targeted:
                offer = read_targeted_synthetic_offer(owned,desktop,link,credential)
                snapshot = capture_synthetic_snapshot(owned,desktop,link,credential,targeted=offer,
                    owned_card_profile=True,pending_owned_card=True)
                raw = _pack(snapshot)
                request = owned_targeted_request(offer,binding=binding,portal_stream=portal_stream,snapshot=snapshot)
                attempt = prepare_targeted_synthetic_exchange(owned,desktop,link,credential,request,offer,
                                                               witness_key=receipt_key)
            else:
                offer = None
                raw = capture_first_owned_account(owned,desktop,link,credential,account_scope=scope)
                request = first_owned_account_request(raw,account_scope=scope,binding=binding,portal_stream=portal_stream)
                attempt = prepare_synthetic_exchange(owned,desktop,link,credential,request,witness_key=receipt_key)
            # _desktop_exchange_store holds the actual local writer locks;
            # Portal holds its separate marker freeze during its D21 write.
            require(desktop.authorize_transport(link,credential) == observed
                    and marker.participant("desktop")("verify",None,current))
            if targeted:
                _local_evidence_frame(link,b"T",offer)
            _local_evidence_frame(link,b"O",raw)
            response = send_exchange(link,request,authority=CHANNEL_PORTAL.encode())
            _local_evidence_frame(link,b"C",b"1")
            _desktop_marker_round(owned,desktop,link,credential)
            proof = _local_evidence_frame(link,b"R")
            receipt = json.loads(proof)
            require(type(receipt) is dict and _pack(receipt) == proof
                    and desktop.authorize_transport(link,credential) == observed)
            return accept_synthetic_ack(attempt,response,receipt)


def _stage_owned_card_mutation(store, scope, *, card, person, targeted):
    """Use only the one provisioned card and the same confirmed account."""
    from secrets import token_urlsafe
    from desktop_directory import publish
    from haos_card_offer import CardOfferCandidate
    from profile_accounts import ProfileAccounts
    from portal.haos_owned_card_material import OWNED_CARD_NAME, OWNED_CARD_NUMBER
    from portal.haos_owned_card_revision import first_card_authorization_revision

    outbox = store._desktop_outbox
    current = outbox.verify()
    require((current["stream_sequence"],delivery_high(outbox.db)) == ((1,1) if targeted else (0,0)))
    row = store.get("cards",card)
    require(row and row["name"] == OWNED_CARD_NAME and str(row["number"]) == str(OWNED_CARD_NUMBER)
            and [tuple(row) for row in outbox.db.execute("SELECT * FROM d20_accounts LIMIT 2")]
            == [(person,scope.publisher_id,scope.account_id)])
    if targeted:
        candidate = CardOfferCandidate(card,scope.account_id,scope.publisher_id,scope.group_id,store.revision)
        with store.transaction():
            outbox.stage_targeted_assignment(store,candidate,expected_revision=1,paper_removed=True,
                authorization_revision=first_card_authorization_revision(scope.revision))
    else:
        accounts = ProfileAccounts(store.root)
        password = "Test!"+token_urlsafe(24)+"7"
        accounts.bootstrap("TEST-D66 Owned",password)
        auth = accounts.login("TEST-D66 Owned",password,"TEST-D66")
        publish(store,accounts,auth,kind="authorization.snapshot",target_id=scope.account_id)



@contextmanager
def _independently_witnessed_owned_slot(owned, capsule, binding, expected):
    with _desktop_exchange_store(None,None,owned_store=owned,versioned=True,
                                 owned_card_profile=True) as store:
        with desktop_app_tls(capsule,channel=True,owned_sync=True) as (desktop,link,credential):
            require(credential == expected and desktop.authorize_transport(link,credential).identity()[:3]
                    == binding.identity()[:3])
            link.settimeout(4)
            link.sendall(b"S")
            _desktop_marker_round(store,desktop,link,credential)
            link.settimeout(3)
            require(link.recv(1) == b"1")
            yield store


def _verified_local_return(owned, card, scope):
    """Match the two events, closed loan and immutable local return receipt."""
    outbox = owned._desktop_outbox
    state = outbox.verify()
    require(delivery_high(outbox.db) == 4 and inbox_high(outbox.db) == 2
            and not owned.active_loan(card))
    rows = outbox.db.execute("SELECT envelope,commit_id,local_loan_id,completion_id FROM d23_inbox "
                             "ORDER BY sequence").fetchall()
    require(len(rows) == 2 and rows[0][2] and rows[0][2] == rows[1][2] and rows[1][3] is None)
    claim,returned = (json.loads(row[0]) for row in rows)
    first,last = claim["payload"],returned["payload"]
    require((claim["event_type"],returned["event_type"]) == ("digital.claim","digital.return")
            and (first["account_id"],first["publisher_id"]) == (scope.account_id,scope.publisher_id)
            and all(first[k] == last[k] for k in ("card_id","generation","loan_id"))
            and last["complete"] is False)
    mapped = outbox.db.execute("SELECT card_id FROM d20_cards WHERE local_id=?",(card,)).fetchone()
    require(mapped is not None and mapped[0] == first["card_id"])
    return dict(commit_id=rows[1][1],sequence=2,epoch_id=state["security_epoch_id"])

def do_installed_owned_card_step(*, scope, read_current_scope, card, person, operation):
    """Only callable in the isolated card build, through the private CI driver."""
    from portal.haos_deployment import isolated_owned_cards_image
    from scripts.ltm2_owned_card_fixture import _scope_binding
    from scripts.ltm2_haos_peer_bridge import _metadata

    require(os.environ.get("LTM_PRIVATE_PAIR_CANDIDATE") == "1" and isolated_owned_cards_image()
            and operation in ("account","reservation","read","sync-return","return-status")
            and callable(read_current_scope))
    bound = _scope_binding(scope)
    # While the browser holds Portal's account owner, asking that owner for
    # another pointer would deadlock. P serves only the already acknowledged
    # local reservation. Portal's pending browser request separately holds
    # and rechecks the fresh live account proof before publishing anything.
    if operation != "read":
        require(read_current_scope() == scope)
    capsule = _HAOS_OWNED_CARD_DESKTOP.parent / "card-peer"
    _safe_ancestors(capsule)
    _private(capsule,directory=True)
    binding, expected = _metadata(capsule,channel=True)
    require(bound.identity()[:3] == binding.identity()[:3]
            and (bound.desktop_pin,bound.portal_pin) == (binding.desktop_pin,binding.portal_pin))
    enable = capsule / "haos-sync.json"
    _private(enable)
    with enable.open("rb") as source:
        configuration = json.loads(source.read(1025))
    require(configuration.keys() == {"profile","receipt_key"}
            and configuration["profile"] == "ltm-haos-owned-card-read-1"
            and re.fullmatch(r"[a-f0-9]{64}",configuration["receipt_key"]))
    receipt_key = bytes.fromhex(configuration["receipt_key"])
    with open_owned_haos_card_workspace() as owned:
        if operation == "read":
            outbox = owned._desktop_outbox
            require([tuple(row) for row in outbox.db.execute("SELECT * FROM d20_accounts LIMIT 2")]
                    == [(person,scope.publisher_id,scope.account_id)]
                    and owned.get("cards",card) is not None
                    and delivery_high(outbox.db) == 4)
            return offer_owned_card_read(owned,capsule=capsule)
        if operation in ("sync-return","return-status"):
            if operation == "sync-return":
                require(inbox_high(owned.db) == 0)
                receipt = desktop_return_poll(capsule,marker=None,receipt_key=receipt_key,give_offer=None,
                    read_receipt=None,channel=True,negotiated_version=True,owned_store=owned,
                    targeted=True,owned_card_profile=True)
                require(type(receipt) is dict and receipt.get("contiguous_sequence") == 2)
            else:
                receipt = None
            require(read_current_scope() == scope)
            with _independently_witnessed_owned_slot(owned,capsule,binding,expected) as reopened:
                saved = _verified_local_return(reopened,card,scope)
            require(receipt is None or saved["commit_id"] == receipt["commit_id"])
            return saved
        targeted = operation == "reservation"
        # Obtain the actual independent witness before any local D20 write.
        # The account check above used the normal app, not this journal lock.
        with _independently_witnessed_owned_slot(owned,capsule,binding,expected) as store:
            _stage_owned_card_mutation(store,scope,card=card,person=person,targeted=targeted)

        def fresh_same_scope():
            value = read_current_scope()
            require(value == scope)
            return value

        deliver_owned_card_stage(owned,capsule=capsule,receipt_key=receipt_key,
                                 read_current_scope=fresh_same_scope,targeted=targeted)
        expected_count = 4 if targeted else 1
        require(delivery_high(owned.db) == expected_count)
        return expected_count


class DesktopFictionalSync:
    def __init__(self, store):
        require(store.root == WORKSPACE and store._desktop_outbox is not None
                and store._desktop_outbox._fixture_marker is _require_live_operation)
        self.store = store
        self.lock = Lock()
        self._receipt_key,self._targeted = _configuration()
        self.status()

    def status(self):
        outbox = self.store._desktop_outbox
        with self.store.lock, outbox.lock:
            current = outbox.verify()
            _, bound_key = delivery_config(outbox.db)
            require(hmac.compare_digest(sha256(self._receipt_key).hexdigest(), bound_key))
            require(current["stream_sequence"] == 3 and
                    ("targeted_tail_sha256" in current) == self._targeted)
            offered, received = delivery_high(outbox.db), inbox_high(outbox.db)
            require((offered, received) in ((0, 0), (3, 0), (3, 2)))
            return "ready" if offered == 0 else "returned" if received == 2 else "sent"

    def public_status(self):
        try:
            return self.status()
        except (PermissionError, ValueError, OSError, RuntimeError):
            return "paused"

    def run(self, action):
        require(action in ("offer", "return"))
        if not self.lock.acquire(blocking=False):
            return "busy"
        try:
            current = self.status()
            require((action, current) in (("offer", "ready"), ("return", "sent")))
            if self._targeted and action == "offer":
                desktop_send_targeted_card(CAPSULE,owned_store=self.store,receipt_key=self._receipt_key)
            else:
                operation = desktop_first_offer if action == "offer" else desktop_return_poll
                options = {"targeted":self._targeted} if action == "return" else {}
                operation(CAPSULE,marker=None,receipt_key=self._receipt_key,
                          channel=True,negotiated_version=True,owned_store=self.store,
                          give_offer=None,read_receipt=None,**options)
            return self.status()
        finally:
            self.lock.release()


    def _offer_browser_lease(self):
        if not self.lock.acquire(blocking=False):
            return
        try:
            if self.status() != "sent":
                return
            with _desktop_exchange_store(None, None, owned_store=self.store, versioned=True) as store:
                with desktop_app_tls(CAPSULE, channel=True, owned_sync=True) as (desktop, link, credential):
                    desktop.authorize_transport(link, credential)
                    link.settimeout(2)
                    link.sendall(b"P")
                    response = link.recv(1)
                    if response == b"0":
                        return
                    require(response == b"1")
                    _desktop_marker_round(store, desktop, link, credential)
                    if self._targeted:
                        from distrikt.app.assignment_sync import read_acknowledged_targeted_fixture

                        offer = read_acknowledged_targeted_fixture(store,desktop,link,credential)
                        offered = capture_first_targeted_source(store,desktop,link,credential,offer,
                                                               receipt_key=self._receipt_key)
                        _local_evidence_frame(link,b"T",offer)
                    else:
                        offered = capture_first_offer(store,desktop,link,credential,
                                                     beta_receipt_key=self._receipt_key)
                    _local_evidence_frame(link,b"O",offered)
                    # Keep this guarded prefix alive only through one browser
                    # operation, no token or "always-on" authorization.
                    link.settimeout(5)
                    require(link.recv(1) == b"1")
                    desktop.authorize_transport(link, credential)
        finally:
            self.lock.release()

    @contextmanager
    def browser_lease_worker(self):
        stopped = Event()

        def run():
            while not stopped.wait(1):
                try:
                    self._offer_browser_lease()
                except (PermissionError, ValueError, OSError, RuntimeError):
                    if stopped.wait(1):
                        return

        worker = Thread(target=run, daemon=True)
        worker.start()
        try:
            yield
        finally:
            stopped.set()
            worker.join(timeout=12)
            require(not worker.is_alive())


def bind_owned_card_scope_export(server, deployment_root):
    """Expose the authenticated fixture's metadata across the loopback test driver."""
    from dataclasses import asdict
    from haos_publisher_approvals import DesktopPublisherApprovals
    from portal.access_policy import uuid
    from portal.haos_deployment import isolated_owned_login_image
    from portal.haos_peer_transport import VerifiedDesktopScope, read_verified_owned_desktop_scope

    require(os.environ.get("LTM_PRIVATE_PAIR_CANDIDATE") == "1" and isolated_owned_login_image())
    journal = DesktopPublisherApprovals(deployment_root)

    def exported(token, data):
        require(type(data) is dict and data.keys() == {"publisher_id"}
                and type(data["publisher_id"]) is str)
        with journal.checked_card_target(server.store,server.accounts,token,publisher_id=data["publisher_id"]) as target:
            account,publisher,group = target
            require(all(uuid(v) == v for v in target))
        # Never retain the admin/Store lock during the request to the normal
        # peer; it can call back into the separate membership worker.
        with server.portal_probe_lock:
            scope = read_verified_owned_desktop_scope(server.store,account)
        require(type(scope) is VerifiedDesktopScope and scope.enabled is True and scope.revision == 1
                and scope.invitation is None and (scope.account_id,scope.publisher_id,scope.group_id)
                    == (account,publisher,group))
        with journal.checked_card_target(server.store,server.accounts,token,publisher_id=data["publisher_id"]) as again:
            require(again == target)
        return asdict(scope)

    server.isolated_owned_card_scope = exported
