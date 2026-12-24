"""Loopback-only passkey building block for a disposable synthetic Portal."""
from contextlib import closing, contextmanager, ExitStack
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
    invitation: str | None = field(repr=False)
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
                         card_journey_only=False, beta_config=None, paired_read=None, paired_actions=False,
                         existing_beta_login=False):
    # Private to explicitly validated fictional compositions; never paired.
    if card_journey_only and (not with_card or with_ib or with_proposals or with_statistics):
        raise ValueError("The fictional map journey must be isolated from other data features")
    role = "group_assistant" if with_proposals else "publisher"
    if beta_config is not None and (not card_journey_only or with_audit or profile != "small"):
        raise ValueError("Persistent login requires the isolated fictional Beta")
    if type(paired_actions) is not bool or (paired_actions and paired_read is None):
        raise ValueError("An explicit guarded fictional action view is required")
    if paired_read is not None:
        from .paired_beta_read import PairedBetaRead, PairedBetaRequestView
        if type(paired_read) not in (PairedBetaRead, PairedBetaRequestView) or beta_config is None:
            raise ValueError("A guarded paired read requires the owned beta login")
    if existing_beta_login and (beta_config is None or not paired_actions):
        raise ValueError("An existing login is only required by the paired Beta origin")
    with ExitStack() as stack:
        if beta_config is None:
            path = stack.enter_context(development_store(profile))
            keys = ServerKeys(p.ECKey.generate_key("P-256"), p.ECKey.generate_key("P-256"))
        else:
            from .public_beta_state import public_beta_state
            path, keys = stack.enter_context(public_beta_state(beta_config, existing_only=existing_beta_login))
        db = stack.enter_context(closing(sqlite3.connect(
            path.as_uri() + "?mode=rw", uri=True, isolation_level=None, check_same_thread=False,
        )))
        db.execute("PRAGMA foreign_keys=ON")
        installation, epoch = db.execute("SELECT installation_id,epoch_id FROM instance").fetchone()
        account, publisher, group = (fixture_id(k, 1) for k in ("account", "publisher", "group"))
        if existing_beta_login and db.execute("""SELECT 1 FROM b12_credentials WHERE revoked=0
                AND account_id=? AND publisher_id=? AND installation_id=? AND epoch_id=?
                AND revision=1 AND origin=? AND rp_id=? LIMIT 1""",
                (account, publisher, installation, epoch, origin, rp_id)).fetchone() is None:
            raise ValueError("An enrolled fictional Beta passkey is required")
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
            existing = db.execute("SELECT account_id,publisher_id,auth_revision,enabled FROM accounts").fetchall()
            if not existing:
                authority.apply(create)
                authority.apply(snapshot)
            elif beta_config is None or existing != [(account, publisher, 1, 1)] or not authority.authorization(account):
                raise ValueError("Unexpected beta account state; no reset was attempted")
            db.execute("COMMIT")
        finally:
            active_seed = False
            if db.in_transaction:
                db.execute("ROLLBACK")

        issued = int(started.timestamp())
        previous = db.execute("SELECT sequence,expires,redemption_hash FROM c13_invitations WHERE account_id=?",
                              (account,)).fetchone() if beta_config is not None else None
        decision = Decision(account, publisher, installation, epoch, 1, PURPOSE, (previous[0]+1) if previous else 1,
                            issued, issued + TTL)
        invitations = Invitations(db, authority, verify_admin=lambda actual: actual == decision)
        content = authority
        routes = None
        proposals = None
        intent = None
        if with_proposals:
            from .publisher_proposals import SyntheticPublisherProposalQueue

            from .fixture_group import compose_group_fixture

            routes = compose_group_fixture(db, authority, group=group, installation=installation,
                                           epoch=epoch, started=started, valid_until=valid_until)
            proposals = SyntheticPublisherProposalQueue(db, synthetic_enabled=True)
            if proposal_receipt is not None:
                from .fixture_proposal_delivery import STATUS_OPERATION, receipt_route
                routes[STATUS_OPERATION] = receipt_route(db, proposal_receipt, valid_until)
        if paired_read is not None:
            routes = paired_read.routes(login_instance=installation, login_epoch=epoch, include_mine=paired_actions)
            if paired_actions:
                from .paired_beta_intent import PairedBetaIntentAdmission
                intent = PairedBetaIntentAdmission(paired_read, db, login_instance=installation,
                    login_epoch=epoch, origin=origin, clock=lambda: datetime.now(timezone.utc))
                routes.update(intent.routes())
        elif with_card:
            from .fixture_cards import seed_digital_card
            content = seed_digital_card(db, authority, installation=installation, epoch=epoch,
                                        started=started, valid_until=valid_until, with_ib=with_ib,
                                        persistent_beta=beta_config is not None)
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
        if intent is not None:
            intent._attach(transport)
            transport._paired_beta_intent = intent
        if paired_read is not None and type(paired_read) is PairedBetaRequestView:
            transport._paired_beta_request_view = paired_read
        enrolled = beta_config is not None and db.execute("SELECT 1 FROM b12_credentials LIMIT 1").fetchone()
        pending = previous and previous[2] is not None and issued < previous[1]
        invitation = None if enrolled or pending else invitations.issue(decision)
        if invitation is not None and re.fullmatch(r"[a-f0-9]{64}", invitation) is None:
            raise RuntimeError("Unexpected local fixture invitation")
        yield FixtureLogin(path, account, transport, invitation, with_card, with_ib, with_proposals, with_statistics)
