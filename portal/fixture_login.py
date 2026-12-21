"""Loopback-only passkey building block for a disposable synthetic Portal."""
from contextlib import closing, contextmanager
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path
import re
import secrets
import sqlite3
from uuid import UUID

from . import content_profile as p
from .access_policy import Freshness
from .account_administration import AccountAdministration, AccountCommand
from .config import PortalConfig
from .content_transport import ContentTransport, ServerKeys
from .fixtures import fixture_id
from .invitations import Decision, Invitations, PURPOSE, TTL
from .passkey_auth import create_passkey_transport
from .storage import development_store


@dataclass(frozen=True)
class FixtureLogin:
    path: Path
    account_id: str
    transport: ContentTransport = field(repr=False)
    invitation: str = field(repr=False)
    has_card: bool = False
    has_ib: bool = False
    has_proposals: bool = False
    has_statistics: bool = False


@contextmanager
def local_fixture_login(config, *, with_card=False, with_ib=False, with_proposals=False, with_statistics=False, proposal_receipt=None, with_audit=False):
    """Own a new fixture; no path, externally provisioned authorizer, mail or sync."""
    if type(config) is not PortalConfig or config.mode != "test" or config.persistent_slot is not None:
        raise ValueError("An ephemeral test configuration is required")
    if type(with_card) is not bool or type(with_ib) is not bool or (with_ib and not with_card):
        raise ValueError("IB requires the explicit synthetic card fixture")
    if type(with_proposals) is not bool or (with_proposals and with_card):
        raise ValueError("The synthetic group role is a separate explicit fixture")
    if type(with_statistics) is not bool or (with_statistics and with_proposals):
        raise ValueError("Statistics cannot be combined with the separate group fixture")
    if proposal_receipt is not None and (not with_proposals or not callable(proposal_receipt)):
        raise ValueError("Synthetic receipts require the explicit proposal fixture")
    if type(with_audit) is not bool:
        raise ValueError("Audit must be an explicit fixture option")
    with _owned_fixture_login(
        config.profile, origin=config.fixture_origin, rp_id=config.fixture_rp,
        with_card=with_card, with_ib=with_ib, with_proposals=with_proposals,
        with_statistics=with_statistics, proposal_receipt=proposal_receipt, with_audit=with_audit,
    ) as fixture:
        yield fixture


@contextmanager
def _owned_fixture_login(profile, *, origin, rp_id, with_card=False, with_ib=False,
                         with_proposals=False, with_statistics=False, proposal_receipt=None, with_audit=False,
                         card_journey_only=False):
    # Private to explicitly validated compositions. Always fresh, never opens
    # or pairs a persistent database or uses a production account.
    if card_journey_only and (not with_card or with_ib or with_proposals or with_statistics):
        raise ValueError("The fictional map journey must be isolated from other data features")
    role = "group_assistant" if with_proposals else "publisher"
    with development_store(profile) as path, closing(sqlite3.connect(
        path.as_uri() + "?mode=rw", uri=True, isolation_level=None, check_same_thread=False,
    )) as db:
        db.execute("PRAGMA foreign_keys=ON")
        installation, epoch = db.execute("SELECT installation_id,epoch_id FROM instance").fetchone()
        account, publisher, group = (fixture_id(k, 1) for k in ("account", "publisher", "group"))
        create = AccountCommand("create", account, publisher, 0, 1)
        snapshot = AccountCommand("snapshot", account, publisher, 1, 1,
                                  role=role, group_id=group, enabled=True)
        started = datetime.now(timezone.utc)
        valid_until = started + timedelta(hours=12)

        def verify_seed(command, i, e):
            return active_seed and command in (create, snapshot) and (i, e) == (installation, epoch)

        def fixture_freshness(state, i, e):
            # This witness exists only for this owned disposable database, one
            # fixture actor and fixed lifetime. It is not proof of Desktop sync.
            now = datetime.now(timezone.utc)
            if ((i, e, state.account_id, state.publisher_id, state.group_id,
                 state.revision, state.role) == (installation, epoch, account, publisher,
                                                group, 1, role)
                    and started <= now < valid_until):
                # Account and card witnesses use one in-process UTC clock
                # in this fixture. A real Desktop skew is not measured here.
                return Freshness(i, e, started, valid_until, True, clock_skew_seconds=0)
            return None

        authority = AccountAdministration(db, verify_desktop=verify_seed,
                                          freshness_for=fixture_freshness)
        active_seed = True
        db.execute("BEGIN IMMEDIATE")
        try:
            authority.apply(create)
            authority.apply(snapshot)
            db.execute("COMMIT")
        finally:
            active_seed = False
            if db.in_transaction:
                db.execute("ROLLBACK")

        issued = int(started.timestamp())
        decision = Decision(account, publisher, installation, epoch, 1, PURPOSE, 1,
                            issued, issued + TTL)
        invitations = Invitations(db, authority, verify_admin=lambda actual: actual == decision)
        keys = ServerKeys(p.ECKey.generate_key("P-256"), p.ECKey.generate_key("P-256"))
        content = authority
        routes = None
        proposals = None
        if with_proposals:
            from .publisher_proposals import SyntheticPublisherProposalQueue

            from .fixture_group import compose_group_fixture

            routes = compose_group_fixture(db, authority, group=group, installation=installation,
                                           epoch=epoch, started=started, valid_until=valid_until)
            proposals = SyntheticPublisherProposalQueue(db, synthetic_enabled=True)
            if proposal_receipt is not None:
                from .fixture_proposal_delivery import STATUS_OPERATION, receipt_route
                routes[STATUS_OPERATION] = receipt_route(db, proposal_receipt, valid_until)
        if with_card:
            from .fixture_cards import seed_digital_card
            content = seed_digital_card(db, authority, installation=installation, epoch=epoch,
                                        started=started, valid_until=valid_until, with_ib=with_ib)
            routes = content.routes()
            if card_journey_only:
                routes = {name: routes[name] for name in
                          ("cards.available", "cards.mine", "cards.claim", "cards.detail", "cards.s12")}
        if with_statistics:
            from .fixture_statistics import compose_statistics_fixture
            statistic_routes = compose_statistics_fixture(db, content, installation=installation, epoch=epoch,
                                                          started=started, valid_until=valid_until)
            routes = {**(routes or {}), **statistic_routes}
        fixture_audit = None
        if with_audit:
            from .technical_audit import AUDIT_SCHEMA, AuditJournal, TechnicalAudit

            # Opt-in and owned by this disposable database only. Not a
            # production retention setting or a recoverable audit key.
            fixture_audit = AuditJournal(TechnicalAudit(
                key=secrets.token_bytes(32), retention_seconds=3600,
                clock=lambda: int(datetime.now(timezone.utc).timestamp()),
            ), stream_id=UUID(installation))
            with db:
                db.execute("BEGIN IMMEDIATE")
                db.execute(AUDIT_SCHEMA)
                fixture_audit.initialize(db)
        transport = create_passkey_transport(
            db, content, origin=origin, rp_id=rp_id, keys=keys, routes=routes,
            verify_grant=invitations.verify_grant, publisher_proposals=proposals,
            fixture_audit=fixture_audit,
        )
        invitation = invitations.issue(decision)
        if re.fullmatch(r"[a-f0-9]{64}", invitation) is None:
            raise RuntimeError("Unexpected local fixture invitation")
        yield FixtureLogin(path, account, transport, invitation, with_card, with_ib, with_proposals, with_statistics)
