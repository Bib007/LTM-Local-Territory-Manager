"""Normal HAOS Portal's read-only admission to its provisioned card journal."""
from contextlib import closing, contextmanager
import os
import sqlite3

from .access_policy import require, uuid
from .assignment_inbox import _mark, _read_guard
from .contract_version import V2, fixture_contract
from .haos_card_provision import read_card_slot
from .peer_pairing import Binding, PairingRegistry
from .peer_tls import BoundPortalTLS
from .storage import DB_NAME, _check_files, _existing_header, _scripts, _slot_lock, _validate
from .sync_identity import journal_peer


@contextmanager
def _open_portal_card_snapshot(registry, binding):
    """Read the fixed app-owned slot; never create, migrate, or adopt a journal."""
    from .haos_deployment import isolated_owned_login_image
    from .haos_pair_setup import PORTAL

    require(not isolated_owned_login_image() and type(registry) is PairingRegistry
            and type(binding) is Binding and binding.checked().contract_version == V2)
    folder = PORTAL / "card-journal"
    path = folder / DB_NAME
    require(registry.path == path)
    # Check before obtaining a slot lock so a missing journal is not staged.
    _check_files(path, startup=True)
    with _slot_lock(folder):
        _check_files(path, startup=True)
        _existing_header(path)
        slot = read_card_slot(folder, role="portal", binding=binding)
        pending = folder / ".d21-pending.json"
        guard = folder / ".d21-guard.json"
        require(not os.path.lexists(pending))
        with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True,
                                     isolation_level=None, timeout=1)) as db:
            db.execute("PRAGMA query_only=ON")
            require(db.execute("PRAGMA journal_mode").fetchone()[0] == "delete")
            db.execute("BEGIN")
            try:
                require(fixture_contract(db) == V2)
                version = db.execute("PRAGMA user_version").fetchone()[0]
                require(version >= 21)
                _validate(db, _scripts(V2), version)
                registry._require_root(db)
                require(registry._peer(db) == binding.identity() and journal_peer(db) == binding.desktop_id)

                def current():
                    require(db.in_transaction and not os.path.lexists(pending))
                    observed = _mark(db)
                    require(observed == _read_guard(guard))
                    state = observed["state"]
                    require(all(state[key] == slot[key] for key in ("desktop_id", "portal_id", "epoch_id",
                                "desktop_stream", "portal_stream", "witness_key_sha256")))
                    # The locked snapshot may supply a revision/digest, not a
                    # browser response or permission to apply card events.
                    return observed

                current()
                yield db, current
            finally:
                db.rollback()


def _old_member_card_rows(db, scope, *, admission_fenced=False):
    """Read conservative D21 custody blockers, including returns awaiting release."""
    account,publisher,group = scope.account_id,scope.publisher_id,scope.group_id
    matching = db.execute("SELECT publisher_id FROM accounts WHERE account_id=?",(account,)).fetchone()
    require(matching == (publisher,))
    physical = db.execute("""SELECT EXISTS(SELECT 1 FROM assignments
        WHERE account_id=? AND publisher_id=? AND closed_at IS NULL)""",(account,publisher)).fetchone()[0]
    digital = db.execute("""SELECT EXISTS(SELECT 1 FROM c64_loans l JOIN c64_reservations r
        ON (l.card_id,l.generation)=(r.card_id,r.generation)
        WHERE l.account_id=? AND l.publisher_id=? AND (l.active=1 OR r.state<>'in_box'))""",
        (account,publisher)).fetchone()[0]
    addressed = db.execute("""SELECT EXISTS(SELECT 1 FROM c64_reservation_recipients t JOIN c64_reservations r
        ON (t.card_id,t.generation)=(r.card_id,r.generation) WHERE t.account_id=? AND t.publisher_id=?
        AND r.state<>'in_box')""",(account,publisher)).fetchone()[0]
    shared = db.execute("""SELECT EXISTS(SELECT 1 FROM c64_shared_groups t JOIN c64_reservations r
        ON (t.card_id,t.generation)=(r.card_id,r.generation) WHERE t.group_id=?
        AND r.state<>'in_box')""",(group,)).fetchone()[0]
    ib = db.execute("""SELECT EXISTS(SELECT 1 FROM c65_cases WHERE account_id=?
        AND status IN ('pending_desktop','pending_admin'))""",(account,)).fetchone()[0]
    return {"cards_pending":bool(physical or digital or addressed or (shared and not admission_fenced)),"card_ib_pending":bool(ib)}


def staged_group_card_obligations(registry, *, binding, scope, recheck):
    """A guarded local observation, not a delivery acceptance or clearance."""
    from dataclasses import replace
    from .haos_peer_transport import VerifiedDesktopScope

    require(type(scope) is VerifiedDesktopScope and scope.enabled is True and scope.role == "publisher"
            and type(scope.binding) is Binding and replace(scope.binding,contract_version=V2) == binding
            and callable(recheck))
    with _open_portal_card_snapshot(registry,binding) as (db,current):
        require(recheck() == scope)
        mark = current()
        result = _old_member_card_rows(db,scope)
        require(current() == mark and recheck() == scope)
        return mark,result


def _negotiate_portal_card_journal(connection, *, registry, binding, credential_id, tls, deadline):
    """Normal private receiver admission before applying any card request.

    Return only the independently compared local revision. The next operation
    must re-acquire its writer lock and recheck all authority; this is not a
    write permit and does not expose a card or authorize an account.
    """
    from scripts.ltm2_fictional_pair_marker import negotiate_congregation_card_marker

    require(type(tls) is BoundPortalTLS)
    uuid(credential_id)
    with _open_portal_card_snapshot(registry, binding) as (db, current):
        def authorize():
            local_pin = tls.local_pin(connection, binding=binding, credential_id=credential_id,
                                      registry_now=registry.clock())
            require(registry._transport_binding_locked(db, connection, local_pin=local_pin,
                                                        binding=binding) == credential_id)
            return binding

        marker = negotiate_congregation_card_marker("portal", connection, local_journal=current,
                                                      authorize=authorize, deadline=deadline)
        return marker, current()["state"]["revision"]


def verify_portal_card_journal(connection, *, registry, binding, credential_id, tls, deadline):
    """Return only the compared revision, not a witness or a write permit."""
    _, revision = _negotiate_portal_card_journal(connection, registry=registry, binding=binding,
                                                credential_id=credential_id, tls=tls, deadline=deadline)
    return revision


def verify_desktop_card_journal(connection, *, store, authorize_transport, deadline):
    """Compare the live Desktop outbox without installing a write authority."""
    from distrikt.app.desktop_outbox import delivery_config
    from .haos_deployment import isolated_owned_login_image
    from .haos_pair_setup import DESKTOP
    from .storage import _private, _safe_ancestors
    from scripts.ltm2_fictional_pair_marker import negotiate_congregation_card_marker

    folder = DESKTOP / "card-journal" / "workspace"
    require(not isolated_owned_login_image() and callable(authorize_transport)
            and store.root == folder)
    _safe_ancestors(folder)
    _private(folder, directory=True)
    outbox = store._desktop_outbox
    require(outbox is not None and outbox.root == folder and outbox.db is store.db)
    with store.lock, outbox.lock:
        binding = authorize_transport(connection)
        require(type(binding) is Binding and binding.checked().contract_version == V2)
        slot = read_card_slot(folder.parent, role="desktop", binding=binding)

        def authorize():
            require(authorize_transport(connection) == binding)
            return binding

        def current():
            require(outbox.active is None and not outbox.db.in_transaction)
            state = outbox.verify()
            require((state["installation_id"], state["peer_id"], state["security_epoch_id"],
                     state["contract_version"]) == binding.identity()
                    and state["stream_id"] == slot["desktop_stream"]
                    and delivery_config(outbox.db) == (slot["portal_stream"], slot["witness_key_sha256"]))
            return state

        negotiate_congregation_card_marker("desktop", connection, local_journal=current,
                                            authorize=authorize, deadline=deadline)
        return current()["guard_revision"]


def read_card_account_revision(connection, *, registry, binding, credential_id, tls, scope, expected_watermark=1,
                               renewed_personal=False,renewed_release=False):
    """Read the exact committed D66 revision, independent of the V1 login revision.

    This is only local evidence. Addressed intake must still compare the
    independent journal versions and the original applied D66 receipt.
    """
    from .haos_card_activation import _authorize_portal
    from .haos_peer_transport import VerifiedDesktopScope

    require(type(expected_watermark) is int and type(renewed_personal) is bool
            and expected_watermark in ((2,5) if renewed_personal else (1,4))
            and type(renewed_release) is bool
            and (not renewed_release or renewed_personal and expected_watermark==5)
            and type(scope) is VerifiedDesktopScope and scope.enabled is True and scope.invitation is None
            and (scope.installation_id,scope.epoch_id) == (binding.portal_id,binding.epoch_id))
    with _open_portal_card_snapshot(registry,binding) as (db,current):
        mark = current()
        require(mark["state"]["watermark"] in ((5,6) if renewed_release else (expected_watermark,)))
        _authorize_portal(db,connection,tls=tls,registry=registry,binding=binding,credential_id=credential_id)
        row = db.execute("""SELECT a.auth_revision FROM accounts a
            JOIN account_authorization x ON x.account_id=a.account_id
            JOIN publishers p ON p.publisher_id=a.publisher_id
            WHERE a.account_id=? AND a.publisher_id=? AND a.enabled=1 AND x.local_deny=0
              AND x.role='publisher' AND x.state='active' AND x.group_id=? AND p.group_id=?""",
            (scope.account_id,scope.publisher_id,scope.group_id,scope.group_id)).fetchone()
        require(row is not None and type(row[0]) is int and 0 < row[0] < 2**53 and current() == mark)
        return row[0]
