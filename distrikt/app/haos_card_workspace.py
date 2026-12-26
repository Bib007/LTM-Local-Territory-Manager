"""Desktop's scoped, witnessed card workspace; never the normal application DB."""
from contextlib import contextmanager
import os
from pathlib import Path
from time import monotonic

from portal.access_policy import require, uuid
from portal.contract_version import V2
from portal.haos_card_provision import read_card_slot
from portal.haos_card_startup import _same_pair
from portal.haos_deployment import isolated_owned_login_image
from portal.peer_pairing import Binding
from portal.storage import _private, _safe_ancestors

from desktop_outbox import delivery_config, guard_path
from distrikt.app.haos_peer_registry import HAOSDesktopCardPeerRegistry, HAOSDesktopPeerRegistry
from distrikt.app.store import MODULES, Store
from scripts.ltm2_fictional_pair_marker import negotiate_congregation_card_marker


def desktop_v2_contract_root():
    """Use the installed qualified Desktop layout, not a flat app module."""
    return Path(__file__).resolve().parents[2]/"shared"/"contracts"/"v2"


def _authorize_haos_desktop_card_peer(connection, *, peers, credential_id, deadline):
    from portal.haos_pair_setup import DESKTOP

    require(not isolated_owned_login_image() and type(peers) is HAOSDesktopCardPeerRegistry
            and peers.root == DESKTOP/peers.peer_directory and uuid(credential_id) == credential_id
            and type(deadline) in (float,int) and monotonic() < deadline)
    deadline = min(deadline,monotonic()+7)
    account = HAOSDesktopPeerRegistry()
    require(account.root == DESKTOP/account.peer_directory and account.deployment == peers.deployment)
    account_id = account.transport_credential()
    require(account_id != credential_id and peers.transport_credential() == credential_id)
    first = peers.authorize_transport(connection,credential_id)
    binding = Binding(*(getattr(first,k) for k in Binding.__dataclass_fields__)).checked()
    require(binding.contract_version == V2 and binding.desktop_id == peers.deployment.installation)
    first_account = account.binding(account_id)
    _same_pair(first_account,binding)

    def authorize():
        require(monotonic() < deadline and peers.transport_credential() == credential_id
                and peers.authorize_transport(connection,credential_id) == first
                and account.transport_credential() == account_id and account.binding(account_id) == first_account)
        return binding

    authorize()
    return binding, authorize, deadline


@contextmanager
def _open_haos_desktop_card_store(connection, *, peers, credential_id, deadline, v3_issue_account=None,v3_probe=False):
    """Hold only an existing card writer for one bonded transport/deadline.

    Do not open the ordinary store, adopt a journal, start a transaction
    before independent comparison, or reconnect on expiry. The local slot
    may be reopened after a clean restart only when the same witness agrees.
    """
    from portal.haos_pair_setup import DESKTOP

    binding, authorize, deadline = _authorize_haos_desktop_card_peer(
        connection, peers=peers, credential_id=credential_id, deadline=deadline)
    with _open_authorized_card_slot(connection,peers=peers,credential_id=credential_id,
            binding=binding,authorize=authorize,deadline=deadline,v3_issue_account=v3_issue_account,v3_probe=v3_probe) as store:
        yield store


@contextmanager
def _open_authorized_card_slot(connection, *, peers, credential_id, binding, authorize, deadline, v3_issue_account,v3_probe=False):
    """Compose the guarded slot only after the caller has authorized this socket."""
    from portal.haos_pair_setup import DESKTOP

    require(authorize()==binding and monotonic()<deadline and type(v3_probe) is bool
            and (not v3_probe or v3_issue_account is not None))
    if v3_issue_account is not None:
        require(os.environ.get("LTM_CATALOG_SUPERVISOR_REHEARSAL")=="1"
                and os.environ.get("LTM_CATALOG_V3_SUPERVISOR_REHEARSAL")=="1")
        uuid(v3_issue_account)
    folder = DESKTOP/"card-journal"
    workspace = folder/"workspace"
    metadata = read_card_slot(folder,role="desktop",binding=binding)
    _safe_ancestors(workspace)
    _private(workspace,directory=True)
    for name in MODULES.values():
        path = workspace/(name+".sqlite3")
        _private(path)
        require(not any(os.path.lexists(str(path)+suffix) for suffix in ("-wal","-shm","-journal")))
    _private(guard_path(workspace))

    store = Store.__new__(Store)
    store._initialize(workspace)
    # No caller-supplied schemas. The packaged Desktop uses the same
    # installed V2 contract files as its other guarded card paths.
    contracts = desktop_v2_contract_root()
    try:
        # Merely opening registers TEMP guards. No write operation is exposed
        # while the marker and peer are still being verified.
        store._open_sealed_d20(contracts,None)
        outbox = store._desktop_outbox

        def current():
            state = outbox.verify()
            require(outbox.active is None
                    and tuple(state[k] for k in ("installation_id","peer_id","security_epoch_id",
                                                 "contract_version")) == binding.identity()
                    and state["stream_id"] == metadata["desktop_stream"]
                    and delivery_config(store.db) == (metadata["portal_stream"],metadata["witness_key_sha256"])
                    and read_card_slot(folder,role="desktop",binding=binding) == metadata)
            return state

        with store.lock:
            def compare_versions():
                authorize()
                marker = negotiate_congregation_card_marker("desktop",connection,local_journal=current,
                                                             authorize=authorize,deadline=deadline)
                writer = marker.participant("desktop")

                def verified_marker(operation,commit,state):
                    authorize()
                    require(read_card_slot(folder,role="desktop",binding=binding) == metadata)
                    result = writer(operation,commit,state)
                    authorize()
                    return result

                # Refresh this after a durable Portal write before a Desktop
                # receipt commit; never keep using its earlier Portal pointer.
                outbox._fixture_marker = verified_marker
                outbox._haos_card_marker_observation = (marker,verified_marker)
                return marker

            if v3_issue_account is not None:
                from portal.haos_card_delivery_transport import _frame
                from portal.haos_offer_expand import V3_CATALOG_ISSUE,V3_CATALOG_PROBE

                state = current()
                require(state["stream_sequence"]==8 and
                        state["card_offer_catalog"]["format"]=="haos-card-offer-catalog-fixture-v2"
                        and authorize()==binding)
                connection.sendall(V3_CATALOG_PROBE if v3_probe else V3_CATALOG_ISSUE)
                _frame(connection,b"U",36,deadline,v3_issue_account.encode("ascii"))
            initial = compare_versions()
            store._haos_v3_issue_account = None if v3_probe else v3_issue_account
            store._haos_v3_probe_account = v3_issue_account if v3_probe else None
            store._haos_card_exchange = (connection,peers,credential_id,authorize,compare_versions,initial)
            try:
                yield store
                authorize()
            finally:
                store._haos_card_exchange = None
                store._haos_v3_issue_account = None
                store._haos_v3_probe_account = None
    finally:
        if store._d20_instance is not None:
            store.close()
