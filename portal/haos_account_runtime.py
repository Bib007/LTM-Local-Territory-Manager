"""One owner for the HAOS account slot, shared by browser and private peer."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack, contextmanager
from copy import deepcopy
from threading import Lock
from time import monotonic

from .access_policy import require
from .content_transport import Reply
from .haos_account_version import _pointer
from .haos_first_publisher import guarded_publisher_receiver
from .haos_login import open_haos_login


class HAOSAccountRuntime:
    """A local runtime handle; its trusted dependencies are not browser inputs."""
    def __init__(self, executor, login, receiver, scope_broker=None):
        self._executor = executor
        self._login = login
        self._receiver = receiver
        self._invitation_handoff = None
        self._scope_broker = scope_broker
        self._descriptor = login.descriptor()
        self._slot = Lock()
        self._closed = False

    def _invoke(self, operation, *args, **kwargs):
        require(self._slot.acquire(blocking=False))
        try:
            require(not self._closed)
            return self._executor.submit(operation, *args, **kwargs).result()
        finally:
            self._slot.release()

    def descriptor(self):
        return deepcopy(self._descriptor)

    def pointer(self):
        return self._invoke(_pointer, self._login._db)

    def owned_card_delivery_scope(self, account_id):
        """One fresh scope for the separate private rehearsal, never a browser session."""
        from .haos_deployment import isolated_owned_login_image
        from .haos_peer_transport import VerifiedDesktopScope

        require(not self._closed and self._scope_broker is not None and isolated_owned_login_image())
        before = self.pointer()
        result = self._scope_broker.request(account_id,timeout=2,portal_pointer=before)
        require(type(result) is VerifiedDesktopScope and result.account_id == account_id
                and result.enabled is True and result.invitation is None and self.pointer() == before)
        return result

    def normal_directory_subject(self, account_id, *, deadline, publisher_ib=False):
        """One short current group-staff decision, not a browser session."""
        from .access_policy import GROUP_ROLES, uuid
        from .account_administration import AccountAdministration
        from .haos_deployment import isolated_owned_login_image
        from .haos_peer_transport import VerifiedDesktopScope
        from .haos_version_gate import VersionPointer

        require(not self._closed and not isolated_owned_login_image() and not self._login._fictional_session
                and self._scope_broker is not None and uuid(account_id) == account_id and monotonic() < deadline)
        before = self.pointer()
        require(type(before) is VersionPointer and before.role == "portal")
        result = self._scope_broker.request(account_id,timeout=min(3,deadline-monotonic()),portal_pointer=before)
        require(type(publisher_ib) is bool and type(result) is VerifiedDesktopScope and result.account_id == account_id
                and result.enabled is True and result.invitation is None
                and result.role in ({"publisher"} if publisher_ib else GROUP_ROLES))

        def observed():
            db = self._login._db
            require(not db.in_transaction)
            # Read the guarded account state and its pointer in the same
            # snapshot. AccountAdministration refuses reads outside a transaction.
            db.execute("BEGIN")
            try:
                return _pointer(db),AccountAdministration(db).state(account_id)
            finally:
                db.rollback()

        def current():
            require(monotonic() < deadline)
            version,state = self._invoke(observed)
            require(monotonic() < deadline and version == before and state is not None
                    and state.enabled is True and state.local_deny is False
                    and (state.account_id,state.publisher_id,state.group_id,state.revision,state.role)
                        == (result.account_id,result.publisher_id,result.group_id,result.revision,result.role))
            return result

        current()
        return current

    def admin_last_sign_in(self, scope, version):
        """One current, peer-requested account generation; never a browser route."""
        from .access_policy import emergency_stopped
        from .account_administration import AccountAdministration
        from .haos_account_version import read_current_sign_in

        def read():
            db = self._login._db
            require(self._scope_broker is not None and not self._login._fictional_session
                    and not db.in_transaction)
            db.execute("BEGIN")
            try:
                require(_pointer(db) == version)
                state = AccountAdministration(db).state(scope["account_id"])
                if (state is None or not state.enabled or state.local_deny or emergency_stopped(db)
                        or (state.publisher_id,state.group_id,state.revision,state.role) != (
                            scope["publisher_id"],scope["group_id"],scope["revision"],scope.get("role","publisher"))):
                    return None
                return read_current_sign_in(db,state.account_id,state.revision)
            finally:
                db.rollback()
        return self._invoke(read)

    def exchange(self, origin, token, body, *, peer=None):
        try:
            return self._invoke(self._login.exchange, origin, token, body, peer=peer)
        except PermissionError:
            return Reply(503, "UNAVAILABLE")

    def receive(self, enrollment, desktop_pointer, recheck, deadline):
        require(self._receiver is not None and monotonic() < deadline)
        return self._invoke(self._receiver, enrollment, desktop_pointer, recheck, deadline)

    def _close(self, stack):
        with self._slot:
            self._closed = True
            self._executor.submit(stack.close).result()


@contextmanager
def open_haos_account_runtime(store, gate, *, read_desktop, verify_desktop_decision,
                              freshness_for,on_committed=None,clock=None,scope_broker=None,fictional_session=False,
                              issuance_scope_only=False,_card_lease=None,_card_actions=False,reviewed_read_lease=None,
                              open_directory=None, reviewed_ib_providers=None, directory_statistics=False):
    """Keep TEMP sessions and durable account writes on the same owned connection.

    Missing authority is not replaced with the enrollment message, the TLS
    connection, or cached credentials. The caller supplies the approved live
    Desktop providers and exclusively owns the publication of local invitations.
    """
    require(callable(on_committed) or (on_committed is None and scope_broker is not None))
    stack = ExitStack()
    with ThreadPoolExecutor(max_workers=1, thread_name_prefix="ltm-haos-accounts") as executor:
        def start():
            login, _ = stack.enter_context(open_haos_login(store, gate=gate, read_desktop=read_desktop,
                verify_desktop_decision=verify_desktop_decision,freshness_for=freshness_for,clock=clock,
                scope_broker=scope_broker,fictional_session=fictional_session,_card_lease=_card_lease,
                _card_actions=_card_actions,reviewed_read_lease=reviewed_read_lease))
            require(type(directory_statistics) is bool and (not directory_statistics or open_directory is None))
            if open_directory is not None:
                login._bind_directory_views(open_directory=open_directory)
            elif directory_statistics:
                login._bind_directory_statistics()
            if reviewed_ib_providers is not None:
                require(type(reviewed_ib_providers) is tuple and len(reviewed_ib_providers) == 2)
                login._bind_reviewed_ib_display(read_current_projection=reviewed_ib_providers[0],
                                                 read_guarded_ib=reviewed_ib_providers[1])
            receiver = None if on_committed is None else guarded_publisher_receiver(
                store,gate,freshness_for=freshness_for,on_committed=on_committed,clock=clock,_owned_db=login._db,
                issuance_scope_only=issuance_scope_only, _allow_fictional_staff=reviewed_read_lease is not None)
            return HAOSAccountRuntime(executor,login,receiver,scope_broker)

        runtime = None
        try:
            runtime = executor.submit(start).result()
            yield runtime
        finally:
            if runtime is None:
                executor.submit(stack.close).result()
            else:
                runtime._close(stack)


@contextmanager
def serve_owned_peer_transport(runtime, *, scope_broker=None, origin_policy_control=None):
    """Mount only the one owned account worker, not a standalone writer."""
    from .haos_peer_transport import portal_transport_service

    require(type(runtime) is HAOSAccountRuntime)
    if scope_broker is None:
        scope_broker = runtime._scope_broker
    if scope_broker is not None:
        from .haos_access_scope_broker import HAOSAccessScopeBroker

        require(type(scope_broker) is HAOSAccessScopeBroker)
    # Validate that the worker is live before opening the bound peer port.
    runtime.pointer()
    enrollment = runtime.receive if runtime._receiver is not None else None
    from .haos_deployment import isolated_owned_login_image
    from .haos_offer_expand import record_catalog_review_from_paired_admin

    catalog_owner = None
    if not isolated_owned_login_image() and not runtime._login._fictional_session:
        catalog_owner = lambda body,recheck,current,deadline: record_catalog_review_from_paired_admin(
            runtime,body=body,recheck=recheck,account_pointer=current,deadline=deadline)
    with portal_transport_service(enrollment_rechecked=enrollment,account_pointer=runtime.pointer,
            enrollment_handoff=runtime._invitation_handoff,origin_policy_control=origin_policy_control,
            catalog_owner_control=catalog_owner,
            account_scope_requested=scope_broker.claim if scope_broker is not None else None,
            account_scope_pointer=scope_broker.claimed_pointer if scope_broker is not None else None,
            account_activity=runtime.admin_last_sign_in if scope_broker is not None else None):
        yield


@contextmanager
def open_existing_haos_beta_login(*, fictional_session=False, _isolated_sink=None,
                                  _isolated_card_lease=None, _isolated_card_actions=False, _normal_sink=None):
    """Own the paired store for existing accounts without an invitation publisher.

    A staged operator or rehearsal can supply its private origin separately.
    The live peer provides all membership and redemption checks. Do not seed,
    initialize, or reset storage at startup or discard newly issued codes.
    """
    from .haos_access_scope_broker import HAOSAccessScopeBroker
    from .haos_account_store import HAOSAccountStore
    from .haos_peer_registry import HAOSPortalPeerRegistry
    from .haos_version_gate import HAOSVersionGate

    if _normal_sink is not None:
        from .haos_deployment import isolated_owned_login_image

        require(callable(_normal_sink) and fictional_session is False and not isolated_owned_login_image()
                and _isolated_sink is None and _isolated_card_lease is None and not _isolated_card_actions)
    sink = _normal_sink if _normal_sink is not None else _isolated_sink
    require(type(_isolated_card_actions) is bool and (not _isolated_card_actions or _isolated_card_lease is not None))
    if _isolated_sink is not None or _isolated_card_lease is not None:
        from .haos_deployment import isolated_owned_login_image

        require(fictional_session is True and isolated_owned_login_image()
                and (_isolated_sink is None or callable(_isolated_sink)))
    peers = HAOSPortalPeerRegistry.from_owned_admin_key()
    store = HAOSAccountStore(peers)
    gate = HAOSVersionGate.load(store.folder.parent,role="portal")
    broker = HAOSAccessScopeBroker()
    from .haos_card_startup import _card_marker_configured
    from .haos_reviewed_browser_lease import HAOSReviewedBrowserLease

    try:
        use_cards = not fictional_session and _card_marker_configured(store.folder.parent,"portal")
    except (OSError,ValueError,TypeError):
        use_cards = False  # A card configuration error must not break account login.
    reviewed_read_lease = HAOSReviewedBrowserLease() if use_cards else None
    from .beta_data_version import BetaDataVersion
    try:
        use_statistics = (use_cards and _normal_sink is not None
                          and (store.folder.parent/"directory-journal"/"inbox.sqlite3").is_file()
                          and BetaDataVersion.from_haos_file(store.folder.parent,role="portal",
                                                            channel="directory") is not None)
    except (OSError,ValueError,TypeError):
        use_statistics = False  # A separate directory fault must not interrupt normal sign-in.


    def unavailable(*_):
        raise PermissionError("The live paired account check is required")

    try:
        with open_haos_account_runtime(store,gate,read_desktop=unavailable,
                verify_desktop_decision=unavailable,freshness_for=unavailable,
                scope_broker=broker,fictional_session=fictional_session,on_committed=sink,
                issuance_scope_only=sink is not None,_card_lease=_isolated_card_lease,
                _card_actions=_isolated_card_actions,reviewed_read_lease=reviewed_read_lease,
                directory_statistics=use_statistics) as runtime:
            yield runtime
    finally:
        broker.close()
