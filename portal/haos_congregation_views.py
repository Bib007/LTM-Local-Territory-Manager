"""Normal HAOS read admission for an independently witnessed D66 projection.

A future installed peer transport passes its already bound private V2
connection, committed Desktop projection source and the actual live V1
browser authority; neither Supervisor options nor browser data supply them.
This module does not mount routes, admit directory events or enable fixtures.
"""
from datetime import datetime, timezone
from hashlib import sha256
from time import monotonic

from .access_policy import Authorization, Freshness, GROUP_ROLES, Session, require
from .account_administration import AccountAdministration
from .assignment_inbox import _GuardedDomainAction
from .congregation_view_routes import _group_presentation
from .content_transport import ProtectedResult, VerifiedEnvelope
from .contract_version import V1, V2
from .haos_deployment import BETA_ORIGIN, isolated_owned_login_image
from .haos_peer_transport import VerifiedDesktopScope
from .haos_targeted_intake import _CongregationIntake
from .peer_pairing import Binding


_OPERATIONS = {"groups.mine": "group_mine", "statistics.congregation": "congregation_statistics"}


def read_committed_congregation_view(*, inbox, connection, source, session, evidence,
                                     read_live_scope, read_live_authorization, deadline):
    """Use only the current subject, its own group and the exact fixed aggregate.

    Projection transport must populate and independently witness D66 before
    calling this function. Group sources must prove the exact committed
    projection and each physical overdue deadline. Statistics sources must
    prove the committed singleton and independently approve its complete
    minimized output against small cells, complements and prior releases.
    D21 and AccessPolicy retain all existing guards and final checks.
    """
    require(type(inbox) is _CongregationIntake and not isolated_owned_login_image()
            and connection is not None and type(deadline) in (float, int)
            and monotonic() < deadline and callable(read_live_scope)
            and callable(read_live_authorization) and type(session) is Session
            and session.kind == "authenticated" and type(evidence) is VerifiedEnvelope
            and evidence.contract_version == V1 and evidence.origin == BETA_ORIGIN
            and evidence.operation in _OPERATIONS and evidence.body == b"{}"
            and evidence.payload_sha256 == sha256(b"{}").hexdigest()
            and (evidence.installation_id, evidence.epoch_id, evidence.auth_revision)
                == (session.installation_id, session.epoch_id, session.auth_revision))
    operation = _OPERATIONS[evidence.operation]
    group = operation == "group_mine"
    require(callable(getattr(source, "verify_group_projection" if group
                             else "verify_statistics_projection", None)))
    if group:
        require(callable(getattr(source, "overdue_deadline", None)))
    else:
        require(callable(getattr(source, "disclosure_safe", None)))

    scope, auth, verify_live = _live_congregation_subject(inbox, source, session, evidence,
            read_live_scope, read_live_authorization, deadline, group_required=group)

    def read():
        verify_live()
        require(inbox._normal_congregation_view.get() is None)
        token = inbox._normal_congregation_view.set((operation, source))
        try:
            return read_pinned()
        finally:
            inbox._normal_congregation_view.reset(token)

    def read_pinned():
        with inbox._guarded_transaction(connection=connection, source=source, write=False) as (db, checks):
            def same_role():
                current = AccountAdministration(db).state(scope.account_id)
                require(current is not None and current.enabled is True and current.local_deny is False
                        and (current.publisher_id, current.group_id, current.role)
                            == (scope.publisher_id, scope.group_id, auth.role))
                return current

            local = same_role()
            # V2 revisions are independently committed and may differ from
            # V1. This local policy object is never a new browser session.
            actor = Session(scope.account_id, scope.publisher_id, scope.installation_id,
                            scope.epoch_id, local.revision, "authenticated")
            action = _GuardedDomainAction(db, inbox, source, operation)
            try:
                action.execute(actor)

                def final_scope():
                    require(same_role() == local)
                    return verify_live()

                checks.extend((*action._checks, final_scope))
            finally:
                action._db = action._inbox = action._source = action._checks = None
        action._published = True
        value = action.published()
        return (_group_presentation(value) if group else value), local, verify_live()

    initial, initial_account, first_deadline = read()

    def before_publication():
        current, current_account, current_deadline = read()
        require(current == initial and current_account == initial_account)
        return min(first_deadline, current_deadline)

    return ProtectedResult(initial, before_publication)


def _live_congregation_subject(inbox, source, session, evidence, read_live_scope,
                               read_live_authorization, deadline, *, group_required):
    """Pin one independently verified V1 account and its corresponding V2 installation."""
    scope = read_live_scope()
    require(type(scope) is VerifiedDesktopScope and scope.enabled is True and scope.invitation is None
            and type(scope.binding) is Binding and scope.binding.checked().contract_version == V1
            and inbox.binding.checked().contract_version == V2
            and scope.binding.identity()[:3] == inbox.binding.identity()[:3]
            and (scope.binding.desktop_pin, scope.binding.portal_pin)
                == (inbox.binding.desktop_pin, inbox.binding.portal_pin)
            and (scope.account_id, scope.publisher_id, scope.installation_id, scope.epoch_id, scope.revision)
                == (session.account_id, session.publisher_id, session.installation_id,
                    session.epoch_id, session.auth_revision))
    auth = read_live_authorization()
    require(type(auth) is Authorization and auth.enabled is True and auth.local_deny is False
            and (auth.account_id, auth.publisher_id, auth.group_id, auth.revision, auth.role)
                == (scope.account_id, scope.publisher_id, scope.group_id, scope.revision, scope.role)
            and (not group_required or auth.role in GROUP_ROLES)
            and type(auth.freshness) is Freshness and auth.freshness.verified is True
            and (auth.freshness.installation_id, auth.freshness.epoch_id)
                == (scope.installation_id, scope.epoch_id))
    expires = datetime.fromtimestamp(evidence.expires_at, timezone.utc)

    def verify_live():
        now = datetime.now(timezone.utc)
        require(monotonic() < deadline and auth.freshness.issued_at <= now < auth.freshness.expires_at
                and evidence.issued_at <= now.timestamp() < evidence.expires_at
                and read_live_scope() == scope and read_live_authorization() == auth)
        source_deadline = source.check()
        require(type(source_deadline) is datetime and source_deadline.tzinfo is timezone.utc and now < source_deadline)
        return min(expires, auth.freshness.expires_at, source_deadline)

    return scope, auth, verify_live


def bind_committed_directory_projection(source, *, event_bytes, scope, connection, check_directory,
                                        check_disclosure=None):
    """Prove the exact projection whose current directory receipt is committed.

    The transport must give the independently witnessed directory receipt,
    not the browser envelope. No extra card event is injected here. The
    original D66 source remains responsible for authorization and overdue
    cycle evidence; this capability only narrows which view can be read.
    """
    from .card_assignments import DesktopEvidence, _load, _pack
    from .sync_directory import GROUP, STATISTICS

    require(type(scope) is VerifiedDesktopScope and scope.enabled is True and scope.invitation is None
            and type(scope.binding) is Binding and scope.binding.checked().contract_version == V1
            and type(source.binding) is Binding and source.binding.checked().contract_version == V2
            and source.binding.fields()[:3] == scope.binding.fields()[:3]
            and source.binding.fields()[4:] == scope.binding.fields()[4:]
            and type(event_bytes) is bytes and 0 < len(event_bytes) <= 256 * 1024
            and connection is not None and callable(check_directory))
    event = _load(event_bytes)
    require(type(event) is dict and _pack(event) == event_bytes
            and event["event_type"] in (GROUP, STATISTICS)
            and (event["installation_id"],event["peer_id"],event["security_epoch_id"],
                 event["contract_version"],event["stream_id"]) ==
                (*source.binding.identity(),source.desktop_stream))
    payload = event["payload"]
    is_group = event["event_type"] == GROUP
    if is_group:
        require(scope.role in GROUP_ROLES and payload["group_id"] == scope.group_id
                and check_disclosure is None)
    else:
        require(callable(check_disclosure))

    def verify():
        # This checks both peers' current pointers and the durable exact
        # directory receipt on the same connection. No content goes to the
        # version service.
        cutoff = check_directory(connection, event_bytes)
        authority = source.verify_desktop(event_bytes)
        now = datetime.now(timezone.utc)
        require(type(cutoff) is datetime and cutoff.tzinfo is timezone.utc and now < cutoff
                and type(authority) is DesktopEvidence and authority.freshness.verified is True
                and authority.freshness.issued_at <= now < authority.freshness.expires_at
                and (authority.freshness.installation_id, authority.freshness.epoch_id)
                    == (scope.installation_id, scope.epoch_id))
        return authority, min(cutoff, authority.freshness.expires_at)

    first, first_cutoff = verify()

    def current(raw, expected_group):
        require(raw == event_bytes and is_group == expected_group)
        evidence, deadline = verify()
        now = datetime.now(timezone.utc)
        require(evidence == first and now < min(first_cutoff,deadline))
        # Never renew original proof deadlines during read or reply sealing.
        from dataclasses import replace
        return replace(evidence, freshness=replace(evidence.freshness,
                                  expires_at=min(first_cutoff,deadline)))

    def disclose(selection):
        current(event_bytes, False)
        # Exact minimized aggregate: no dimensions, person or group data,
        # alternate query shape, or separate value for individual viewers.
        expected = {key: payload[key] for key in
                    ("statistics_revision", "as_of", "periods", "territory_totals")}
        require(selection == expected and check_disclosure(event_bytes, selection) is True)
        current(event_bytes, False)
        return True

    return ((lambda raw: current(raw, True)), None) if is_group else (
        (lambda raw: current(raw, False)), disclose)


class HAOSDirectoryViews:
    """Normal B62 composition. The installed peer owns its scoped read lease."""

    def __init__(self, owner, *, open_directory):
        from .content_transport import Route
        from .haos_login import _VersionedLogin

        require(type(owner) is _VersionedLogin and not owner._fictional_session
                and owner._scope_broker is not None and owner._reviewed_card_lease is not None
                and not isolated_owned_login_image() and callable(open_directory))
        self.owner = owner

        def build(operation):
            def read(policy,session,evidence):
                require(owner._directory_views is self and owner._routes[operation] is self.routes[operation]
                        and evidence.operation == operation)
                scope = owner._require_live_scope()[0]
                auth, _ = policy._actor(session)
                require(scope.role == auth.role and (operation != "groups.mine" or auth.role in GROUP_ROLES))
                peer = owner._request_lifetime.enter_context(open_directory(operation,scope,owner._deadline))
                require(type(peer) is tuple and len(peer) == 3)
                inbox, connection, source = peer
                return read_committed_congregation_view(inbox=inbox,connection=connection,source=source,
                    session=session,evidence=evidence,read_live_scope=lambda:owner._require_live_scope()[0],
                    read_live_authorization=lambda:policy._actor(session)[0],deadline=owner._deadline)

            return Route(lambda raw: raw == b"{}", read, read)

        self.routes = {operation:build(operation) for operation in _OPERATIONS}


class HAOSDirectoryStoredViews:
    """Normal guarded fictional roster and exact reviewed statistics."""

    def __init__(self, owner):
        from .access_policy import AccessPolicy, Projection, _readonly
        from .content_transport import Route
        from .congregation_view_routes import reviewed_fictional_paper_roster
        from .haos_directory_portal import (read_witnessed_fictional_group,
                                             read_witnessed_fictional_statistics)
        from zoneinfo import ZoneInfo
        from .haos_login import _VersionedLogin

        require(type(owner) is _VersionedLogin and not owner._fictional_session
                and owner._scope_broker is not None and owner._reviewed_card_lease is not None
                and not isolated_owned_login_image())
        self.owner = owner

        def read(policy,session,evidence):
            require(owner._directory_statistics is self and evidence.operation in self.routes
                    and owner._routes.get(evidence.operation) is self.routes[evidence.operation]
                    and evidence.body == b"{}" and evidence.contract_version == V1)
            auth,_ = policy._actor(session)
            group = evidence.operation == "groups.mine"
            require(not group or auth.role in GROUP_ROLES)
            scope,issued,authority_until,_ = owner._require_live_scope()
            original = min(authority_until,datetime.fromtimestamp(evidence.expires_at,timezone.utc))

            def current():
                again,_ = policy._actor(session)
                live = owner._require_live_scope()[0]
                require(again == auth and live == scope and owner._checked_utc() < original
                        and (scope.account_id,scope.group_id,scope.publisher_id,scope.role,scope.revision)
                            == (auth.account_id,auth.group_id,auth.publisher_id,auth.role,auth.revision))
                return live

            def project():
                if group:
                    data = read_witnessed_fictional_group(scope,recheck=current,deadline=owner._deadline)
                    require(data["as_of"] == owner._checked_utc().astimezone(ZoneInfo("Europe/Copenhagen"))
                                                                .date().isoformat())
                    result = reviewed_fictional_paper_roster(data,scope)
                    current()
                    return result
                data = read_witnessed_fictional_statistics(scope,recheck=current,deadline=owner._deadline)
                minimized = _readonly({key:value for key,value in data.items() if key != "projection_version"})
                fresh = Freshness(scope.installation_id,scope.epoch_id,issued,original,True)

                class Authority:
                    def authorization(self, account_id):
                        require(account_id == session.account_id)
                        current()
                        return auth

                    def statistics(self):
                        current()
                        return Projection(data,data["statistics_revision"],fresh,True)

                    def disclosure_safe(self, selection):
                        current()
                        return selection == minimized

                result = AccessPolicy(owner._db,Authority(),clock=owner._checked_utc).congregation_statistics(session)
                current()
                return result

            value = project()

            def final():
                require(project() == value)
                return original

            return ProtectedResult(value,final)

        self.routes = {operation:Route(lambda raw:raw == b"{}",read,read)
                       for operation in ("groups.mine","statistics.congregation")}
