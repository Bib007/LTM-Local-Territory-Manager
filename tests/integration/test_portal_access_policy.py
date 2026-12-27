"""B09 synthetic server-policy tests; no HTTP authentication bypass."""
import copy
import sqlite3
import unittest
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from uuid import uuid4

from portal.access_policy import (
    AccessDenied, AccessPolicy, Authorization, DESKTOP_CALENDAR_RULE, DIGITAL, PHYSICAL,
    DigitalLoanStatus, Freshness, OverdueDeadline, Projection, Session,
)
from portal.fixtures import fixture_id, generate
from portal.publisher_proposals import SyntheticPublisherProposalQueue
from portal.storage import initialize_fresh

ROLES = ("publisher", "group_assistant", "group_overseer", "administrator")
NOW = datetime(2026, 12, 11, 12, tzinfo=timezone.utc)


class Evidence:
    """Synthetic stand-in for future trusted server adapters, NOT an auth path."""
    def __init__(self):
        self.auth = {}
        self.cards = {}
        self.groups = {}
        self.stats = None
        self.deadlines = {}
        self.digital_status = {}
        self.approve_statistics = False

    def authorization(self, account_id):
        return self.auth.get(account_id)

    def card(self, card_id):
        return self.cards.get(card_id)

    def group(self, group_id):
        return self.groups.get(group_id)

    def overdue_deadline(self, group_id, group_revision, publisher_id, card_id,
                         loan_type, issued_date, as_of, cycle_start):
        return self.deadlines.get(card_id)

    def digital_loan_status(self, loan_id):
        return self.digital_status.get(loan_id)

    def statistics(self):
        return self.stats

    def disclosure_safe(self, projection):
        # Only a synthetic seam test. Never a production privacy verifier.
        return self.approve_statistics


class AccessPolicyTest(unittest.TestCase):
    def setUp(self):
        self.db = sqlite3.connect(":memory:", isolation_level=None)
        self.addCleanup(self.db.close)
        initialize_fresh(self.db, generate("small"))
        self.db.execute("BEGIN IMMEDIATE")
        self.install, self.epoch, _ = self.db.execute("SELECT * FROM instance").fetchone()
        self.fresh = Freshness(self.install, self.epoch, NOW - timedelta(minutes=5),
                               NOW + timedelta(minutes=5), True)
        self.evidence = Evidence()
        self.policy = AccessPolicy(self.db, self.evidence, clock=lambda: NOW)
        self.g1, self.g2 = [fixture_id("group", i) for i in (1, 2)]
        self.p1, self.p2, self.paper = [fixture_id("publisher", i) for i in (1, 2, 3)]
        self.a1, self.a2 = [fixture_id("account", i) for i in (1, 2)]
        self.c1, self.c2, self.c3, self.c4 = [fixture_id("card", i) for i in (1, 2, 3, 4)]
        self.l1, self.l2 = [fixture_id("loan", i) for i in (1, 2)]
        self.s1 = Session(self.a1, self.p1, self.install, self.epoch, 1, "authenticated")
        self.s2 = replace(self.s1, account_id=self.a2, publisher_id=self.p2)
        for a, p, g in ((self.a1, self.p1, self.g1), (self.a2, self.p2, self.g2)):
            self.db.execute("INSERT INTO accounts VALUES (?,?,1,1)", (a, p))
            self.evidence.auth[a] = Authorization(a, p, g, "publisher", 1, True, False, self.fresh)
        self.db.execute("""INSERT INTO assignments VALUES (?,?,?,?,?,?,?,?,?,?,?,?,NULL)""",
                        (self.l1, self.c1, self.p1, self.a1, DIGITAL, 1, 1, 1, 1, 1, "2026-07-01", "2026-11-01"))
        self.db.execute("""INSERT INTO assignments VALUES (?,?,?,?,?,?,?,?,?,?,?,?,NULL)""",
                        (self.l2, self.c2, self.p2, self.a2, PHYSICAL, None, 1, 1, 1, 1, "2026-07-01", "2026-07-01"))
        for cid in (self.c1, self.c3):
            data = self.card(cid, DIGITAL)
            data.update(generation=1, handover_id=fixture_id("handover", 1))
            grant = {k: data[k] for k in ("card_id", "card_revision", "projection_revision", "generation", "handover_id")}
            self.evidence.cards[cid] = Projection(data, 1, self.fresh, True, grant, True)
        physical = self.card(self.c2, PHYSICAL)
        physical.update(loan_id=self.l2, account_id=self.a2, publisher_id=self.p2, auth_revision=1,
                        loan_revision=1, cycle_revision=1, issued_date="2026-07-01", cycle_start="2026-07-01",
                        expires_at=(NOW + timedelta(minutes=3)).isoformat())
        self.evidence.cards[self.c2] = Projection(physical, 1, self.fresh, True, front_verified=True)
        for g in (self.g1, self.g2):
            members = [{"publisher_id": p, "display_name": label, "physical_loans": [],
                        "phone": "TEST-PRIVATE", "ib_count": 99}
                       for p, label in self.db.execute("SELECT publisher_id,label FROM publishers WHERE group_id=?", (g,))]
            self.evidence.groups[g] = Projection({"projection_version": "1.0.0", "group_id": g,
                "group_revision": 1, "as_of": "2026-12-11", "overdue_days": 120, "members": members},
                1, self.fresh, True)
        paper = next(m for m in self.evidence.groups[self.g1].payload["members"] if m["publisher_id"] == self.paper)
        paper["physical_loans"].append({"card_id": self.c4, "card_number": "TEST-004",
            "issued_date": "2026-07-01", "loan_type": "physical", "address": "TEST-PRIVATE"})
        self.evidence.deadlines[self.c4] = OverdueDeadline(
            self.g1, 1, self.paper, self.c4, "physical", "2026-07-01", "2026-07-01",
            "2026-12-11", "2026-11-01", DESKTOP_CALENDAR_RULE, 1, 1, self.fresh)
        self.evidence.deadlines[self.c1] = OverdueDeadline(
            self.g1, 1, self.p1, self.c1, "digital", "2026-07-01", "2026-11-01",
            "2026-12-11", "2027-03-01", DESKTOP_CALENDAR_RULE, 1, 1, self.fresh)
        self.evidence.digital_status[self.l1] = DigitalLoanStatus(
            self.l1, self.c1, self.p1, self.a1, 1, 1, 1, 1, "2026-07-01", "2026-11-01",
            1, 1, fixture_id("handover", 1), True, False, self.fresh)

    def card(self, cid, scope):
        return {"projection_version": "1.0.0", "card_id": cid, "projection_revision": 1, "card_revision": 1,
                "scope": scope, "ib_count": 17, "ib_entries": ["TEST-PRIVATE"], "card": {
                    "base": {"name": "TEST-CARD", "number": "TEST", "area": "", "visit_count": 4,
                             "last_completed_date": None, "boundary_simplified": [[[0,0],[1,0],[1,1],[0,0]]],
                             "previous_publisher": "TEST-PRIVATE", "ib_count": 17},
                    "addresses": [{"address_id": fixture_id("address", 1), "address_revision": 1,
                                   "label": "TEST-ADDRESS", "ib": "TEST-PRIVATE"}],
                    "street_lines": ["TEST-STREET"], "s12_front": {
                        "asset_id": fixture_id("asset", 1), "asset_revision": 1,
                        "media_type": "application/pdf", "content_sha256": "0"*64,
                        "content_b64": "VEVTVA==", "byte_length": 4, "s12_ib_back": "TEST-PRIVATE"}}}

    def role(self, value):
        self.evidence.auth[self.a1] = replace(self.evidence.auth[self.a1], role=value)

    def denied(self, function, *args, **kwargs):
        with self.assertRaisesRegex(AccessDenied, "^Access denied$"):
            function(*args, **kwargs)

    def revisions(self):
        return dict(card_revision=1, loan_revision=1, cycle_revision=1, auth_revision=1, projection_revision=1)

    def test_role_matrix_and_no_superuser(self):
        group_results = []
        for role in ROLES:
            with self.subTest(role=role):
                self.role(role)
                self.evidence.auth[self.a2] = replace(self.evidence.auth[self.a2], role=role)
                self.assertEqual(self.policy.available(self.s1, self.c3)["card_id"], self.c3)
                self.policy.claim(self.s1, self.c3, card_revision=1, projection_revision=1, generation=1)
                self.assertEqual(self.policy.own_card(self.s1, self.l1)["loan_type"], "digital")
                self.assertEqual(self.policy.own_card(self.s2, self.l2)["loan_type"], "physical")
                self.denied(self.policy.own_card, self.s1, self.l2)
                self.denied(self.policy.own_card, self.s2, self.l1)
                self.denied(self.policy.own_front, self.s1, self.l2)
                self.denied(self.policy.available, self.s1, self.c2)
                self.denied(self.policy.available, self.s1, self.c1)
                self.denied(self.policy.group_status, self.s1, self.g2)
                if role in ("group_assistant", "group_overseer"):
                    group_results.append(self.policy.group_status(self.s1, self.g1))
                    proposal = self.policy.group_proposal(self.s1, self.g1,
                        {"proposal_kind": "card_followup", "description": "TEST"})
                    self.assertEqual(proposal["actor_account_id"], self.a1)
                else:
                    self.denied(self.policy.group_status, self.s1, self.g1)
                    self.denied(self.policy.group_proposal, self.s1, self.g1, {})
        self.assertEqual(group_results[0], group_results[1])
        self.assertEqual(len(group_results[0]), 3)
        paper = next(p for p in group_results[0] if p["publisher_id"] == self.paper)
        self.assertTrue(paper["loans"][0]["overdue_boolean"])
        own = next(p for p in group_results[0] if p["publisher_id"] == self.p1)
        self.assertFalse(own["loans"][0]["overdue_boolean"])  # retained, new cycle
        self.assertNotIn("TEST-PRIVATE", str(group_results))

    def test_i50_group_view_follows_a_current_role_handover(self):
        # Model normal, successive Desktop role updates and fresh Portal
        # sign-ins. Keep the group fixed so only the role/revision changes.
        current = self.s2
        expected = {p for p, in self.db.execute(
            "SELECT publisher_id FROM publishers WHERE group_id=?", (self.g2,))}
        self.assertIn(self.p2, expected)
        self.denied(self.policy.own_group_status, current)

        for revision, role, sees_group in [
            (2, "group_assistant", True),
            (3, "publisher", False),
            (4, "group_overseer", True),
            (5, "administrator", False),
        ]:
            with self.subTest(role=role, revision=revision):
                previous = current
                self.db.execute("UPDATE accounts SET auth_revision=? WHERE account_id=?",
                                (revision,self.a2))
                self.evidence.auth[self.a2] = replace(
                    self.evidence.auth[self.a2],role=role,revision=revision)
                current = replace(current,auth_revision=revision)
                self.denied(self.policy.own_group_status,previous)
                if sees_group:
                    roster = self.policy.own_group_status(current)
                    self.assertEqual({row["publisher_id"] for row in roster},expected)
                else:
                    self.denied(self.policy.own_group_status,current)

    def test_minimized_nested_fields_and_asset(self):
        available = self.policy.available(self.s1, self.c3)
        self.assertEqual(set(available), {"card_id","number","name","area","boundary_simplified",
                                         "visit_count","last_completed_date"})
        own = self.policy.own_card(self.s1, self.l1)
        self.assertEqual(set(own["addresses"][0]), {"address_id","address_revision","label"})
        for value in (available, own, self.policy.own_front(self.s1, self.l1)):
            self.assertNotIn("TEST-PRIVATE", str(value))
            self.assertNotIn("ib_", str(value))
        self.evidence.cards[self.c1] = replace(self.evidence.cards[self.c1], front_verified=False)
        self.denied(self.policy.own_front, self.s1, self.l1)

    def test_mutation_scopes_and_revision_guards(self):
        for action in ("digital_retain", "digital_return"):
            self.policy.loan_action(self.s1, self.l1, action, **self.revisions())
            self.denied(self.policy.loan_action, self.s2, self.l2, action, **self.revisions())
        self.policy.loan_action(self.s2, self.l2, "physical_retain_request", **self.revisions())
        self.denied(self.policy.loan_action, self.s1, self.l1, "physical_retain_request", **self.revisions())
        for action in ("self_upgrade", "delegate", "return_on_behalf", "ib_report", "unknown"):
            self.denied(self.policy.loan_action, self.s1, self.l1, action, **self.revisions())
        for key in self.revisions():
            self.denied(self.policy.loan_action, self.s1, self.l1, "digital_return",
                        **(self.revisions() | {key: 2}))
        self.role("group_assistant")
        for extra in ("role", "actor_account_id", "publisher_id", "group_id"):
            self.denied(self.policy.group_proposal, self.s1, self.g1,
                        {"proposal_kind": "card_followup", "description": "TEST", extra: self.a2})
        self.denied(self.policy.group_proposal, self.s1, self.g1,
                    {"proposal_kind": "self_upgrade", "description": "TEST"})

    def test_e69_new_publisher_proposal_is_own_group_and_not_creation(self):
        before = self.db.execute("SELECT COUNT(*) FROM publishers").fetchone()[0]
        body = {"name":" Fiktiv forkynder ","reason":"Kort, syntetisk begrundelse"}
        for role in ("group_assistant","group_overseer"):
            self.role(role)
            proposal = self.policy.publisher_proposal_candidate(self.s1,body)
            self.assertEqual(proposal,{"actor_account_id":self.a1,"auth_revision":self.s1.auth_revision,
                "group_id":self.g1,"group_revision":1,"name":"Fiktiv forkynder",
                "reason":"Kort, syntetisk begrundelse"})
        self.assertEqual(self.db.execute("SELECT COUNT(*) FROM publishers").fetchone()[0],before)
        for key in ("group_id","actor_account_id","account_id","email","approved"):
            self.denied(self.policy.publisher_proposal_candidate,self.s1,dict(body,**{key:"forged"}))
        for bad in (dict(body,name="  "),dict(body,reason="A\nB"),dict(body,reason="x"*241)):
            self.denied(self.policy.publisher_proposal_candidate,self.s1,bad)
        self.denied(self.policy.group_proposal,self.s1,self.g1,
                    {"proposal_kind":"new_publisher","description":"No legacy fallback"})
        for role in ("publisher","administrator"):
            self.role(role)
            self.denied(self.policy.publisher_proposal_candidate,self.s1,body)

    def test_e69_queue_retry_is_exact_and_never_creates_a_publisher(self):
        self.role("group_assistant")
        queue = SyntheticPublisherProposalQueue(self.db,synthetic_enabled=True)
        args={"request_id":str(uuid4()),"operation_id":str(uuid4())}
        body={"name":"Testperson","reason":"Kort fiktiv begrundelse"}
        guards=[]
        initial_count=self.db.execute("SELECT COUNT(*) FROM publishers").fetchone()[0]
        first=queue.enqueue(self.policy,self.s1,body,**args,final_checks=guards)
        self.assertEqual(set(first),{"proposal_id","status"})
        self.assertEqual(first["status"],"pending_desktop")
        self.assertEqual(guards[0](),self.fresh.expires_at)
        self.db.commit()
        self.denied(guards[0])
        self.db.execute("BEGIN IMMEDIATE")
        self.assertEqual(queue.enqueue(self.policy,self.s1,body,**args,final_checks=[]),first)
        self.denied(queue.enqueue,self.policy,self.s1,dict(body,name="Changed"),**args,final_checks=[])
        self.denied(queue.enqueue,self.policy,self.s1,body,
                    **dict(args,operation_id=str(uuid4())),final_checks=[])
        self.assertEqual(self.db.execute("SELECT COUNT(*) FROM e69_publisher_proposals").fetchone()[0],1)
        self.assertEqual(self.db.execute("SELECT COUNT(*) FROM publishers").fetchone()[0],initial_count)
        self.role("publisher")
        self.denied(queue.enqueue,self.policy,self.s1,body,**args,final_checks=[])

    def test_e69_queue_preserves_original_authority_and_defaults_off(self):
        self.role("group_overseer")
        queue = SyntheticPublisherProposalQueue(self.db,synthetic_enabled=True)
        args={"request_id":str(uuid4()),"operation_id":str(uuid4())}
        body={"name":"Testperson","reason":"Fiktivt forslag"}
        self.denied(SyntheticPublisherProposalQueue(self.db).enqueue,
                    self.policy,self.s1,body,**args,final_checks=[])
        self.db.execute("SAVEPOINT proposal")
        guards=[]
        queue.enqueue(self.policy,self.s1,body,**args,final_checks=guards)
        now=self.fresh.expires_at
        self.policy._clock=lambda:now
        fresh=replace(self.fresh,issued_at=now,expires_at=now+timedelta(minutes=5))
        self.evidence.auth[self.a1]=replace(self.evidence.auth[self.a1],freshness=fresh)
        self.evidence.groups[self.g1]=replace(self.evidence.groups[self.g1],freshness=fresh)
        self.denied(guards[0])
        self.db.execute("ROLLBACK TO proposal")
        self.assertEqual(self.db.execute("SELECT COUNT(*) FROM e69_publisher_proposals").fetchone()[0],0)

    def test_invalid_identity_and_freshness(self):
        original = self.evidence.auth[self.a1]
        for session in (replace(self.s1, publisher_id=self.p2), replace(self.s1, account_id=self.a2),
                        replace(self.s1, auth_revision=2), replace(self.s1, epoch_id=self.g2),
                        replace(self.s1, kind="recovery_only"), replace(self.s1, kind="pre_auth"),
                        replace(self.s1, account_id="' OR 1=1 --"), None):
            self.denied(self.policy.available, session, self.c3)
        for auth in (replace(original, role="superuser"), replace(original, role=None),
                     replace(original, enabled=False), replace(original, local_deny=True),
                     replace(original, group_id=self.g2), replace(original, revision=2),
                     replace(original, freshness=replace(self.fresh, expires_at=NOW)),
                     replace(original, freshness=replace(self.fresh, issued_at=NOW+timedelta(seconds=1))),
                     replace(original, freshness=replace(self.fresh, verified=False)),
                     replace(original, freshness=replace(self.fresh, epoch_id=self.g2)), None):
            self.evidence.auth[self.a1] = auth
            self.denied(self.policy.available, self.s1, self.c3)
        self.evidence.auth[self.a1] = original
        self.db.execute("UPDATE accounts SET enabled=0 WHERE account_id=?", (self.a1,))
        self.denied(self.policy.available, self.s1, self.c3)
        self.db.execute("UPDATE accounts SET enabled=1,auth_revision=2 WHERE account_id=?", (self.a1,))
        self.denied(self.policy.available, self.s1, self.c3)

    def test_projection_and_binding_rejections(self):
        original = self.evidence.cards[self.c1]
        for altered in (replace(original, active=False), replace(original, grant=None),
                        replace(original, current_revision=2),
                        replace(original, freshness=replace(self.fresh, expires_at=NOW)),
                        replace(original, grant=original.grant | {"generation": 2}),
                        replace(original, payload=original.payload | {"card_id": self.c2}),
                        replace(original, payload=original.payload | {"card_revision": 2}), None):
            self.evidence.cards[self.c1] = altered
            self.denied(self.policy.own_card, self.s1, self.l1)
        self.evidence.cards[self.c1] = original
        physical = self.evidence.cards[self.c2]
        for key, wrong in (("loan_id", self.l1), ("account_id", self.a1), ("publisher_id", self.p1),
                           ("loan_revision", 2), ("cycle_revision", 2), ("auth_revision", 2),
                           ("expires_at", NOW.isoformat()), ("scope", DIGITAL)):
            self.evidence.cards[self.c2] = replace(physical, payload=physical.payload | {key: wrong})
            self.denied(self.policy.own_card, self.s2, self.l2)
        self.evidence.cards[self.c2] = physical
        self.db.execute("UPDATE assignments SET closed_at='2026-12-11' WHERE loan_id=?", (self.l2,))
        self.denied(self.policy.own_card, self.s2, self.l2)
        self.denied(self.policy.own_card, self.s1, "invalid")
        self.db.rollback()
        self.denied(self.policy.available, self.s1, self.c3)

    def test_group_scope_missing_members_and_deadline(self):
        self.role("group_overseer")
        original = self.evidence.groups[self.g1]
        bad = copy.deepcopy(original.payload)
        bad["members"][0]["publisher_id"] = self.p2
        for projection in (replace(original, payload=bad), replace(original, current_revision=2),
                           replace(original, active=False), replace(original, payload=original.payload | {
                               "members": original.payload["members"][:-1]}), None):
            self.evidence.groups[self.g1] = projection
            self.denied(self.policy.group_status, self.s1, self.g1)
        self.evidence.groups[self.g1] = original
        bad = copy.deepcopy(original.payload)
        paper = next(m for m in bad["members"] if m["publisher_id"] == self.paper)
        paper["physical_loans"][0].update(card_id=self.c2, card_number="TEST-002")
        self.evidence.groups[self.g1] = replace(original, payload=bad)
        self.denied(self.policy.group_status, self.s1, self.g1)
        self.evidence.groups[self.g1] = original
        self.evidence.deadlines.clear()
        self.denied(self.policy.group_status, self.s1, self.g1)

    def test_deadline_binding_calendar_and_dates(self):
        self.role("group_assistant")
        original = self.evidence.deadlines[self.c4]
        for patch in (
            {"group_id": self.g2}, {"group_revision": 2}, {"publisher_id": self.p2},
            {"card_id": self.c2}, {"loan_type": "digital"}, {"issued_date": "2026-07-02"},
            {"as_of": "2026-12-12"}, {"rule": "120-days"}, {"config_revision": 2},
            {"current_config_revision": 0}, {"cycle_start": "2026-06-30"},
            {"cycle_start": "2026-12-12"}, {"cycle_start": "2026-02-30"},
            {"deadline": "2026-10-29"}, {"deadline": "2026-06-01"}, {"deadline": "bad"},
            {"freshness": replace(self.fresh, expires_at=NOW)},
        ):
            with self.subTest(patch=patch):
                self.evidence.deadlines[self.c4] = replace(original, **patch)
                self.denied(self.policy.group_status, self.s1, self.g1)
        self.evidence.deadlines[self.c4] = original
        digital = self.evidence.deadlines[self.c1]
        self.evidence.deadlines[self.c1] = replace(digital, cycle_start="2026-10-01",
                                                   deadline="2027-02-01")
        self.denied(self.policy.group_status, self.s1, self.g1)
        self.evidence.deadlines[self.c1] = digital
        # Month-end clamping: Jul 31 + 4 months = Nov 30, not a fixed 120 days.
        group = self.evidence.groups[self.g1]
        paper = next(m for m in group.payload["members"] if m["publisher_id"] == self.paper)
        paper["physical_loans"][0]["issued_date"] = "2026-07-31"
        for as_of, overdue in (("2026-11-30", False), ("2026-12-01", True)):
            group.payload["as_of"] = as_of
            self.evidence.deadlines[self.c1] = replace(digital, as_of=as_of)
            self.evidence.deadlines[self.c4] = replace(original, issued_date="2026-07-31",
                cycle_start="2026-07-31", deadline="2026-11-30", as_of=as_of)
            result = self.policy.group_status(self.s1, self.g1)
            row = next(m for m in result if m["publisher_id"] == self.paper)
            self.assertIs(row["loans"][0]["overdue_boolean"], overdue)

    def test_digital_group_requires_current_grant_and_loan_status(self):
        self.role("group_overseer")
        original = self.evidence.cards[self.c1]
        for projection in (None, replace(original, active=False), replace(original, grant=None),
                           replace(original, current_revision=2),
                           replace(original, freshness=replace(self.fresh, expires_at=NOW)),
                           replace(original, grant=original.grant | {"generation": 2})):
            self.evidence.cards[self.c1] = projection
            self.denied(self.policy.group_status, self.s1, self.g1)
        self.evidence.cards[self.c1] = original
        current = self.evidence.digital_status[self.l1]
        self.evidence.digital_status.clear()
        self.denied(self.policy.group_status, self.s1, self.g1)
        for patch in ({"active": False}, {"fenced": True}, {"fenced": None},
                      {"loan_id": self.l2}, {"card_id": self.c2}, {"publisher_id": self.p2},
                      {"account_id": self.a2}, {"loan_revision": 2}, {"cycle_revision": 2},
                      {"auth_revision": 2}, {"card_revision": 2}, {"generation": 2},
                      {"projection_revision": 2}, {"handover_id": self.g2},
                      {"issued_date": "2026-07-02"}, {"cycle_start": "2026-10-01"},
                      {"freshness": replace(self.fresh, expires_at=NOW)}):
            with self.subTest(patch=patch):
                self.evidence.digital_status[self.l1] = replace(current, **patch)
                self.denied(self.policy.group_status, self.s1, self.g1)
        self.evidence.digital_status[self.l1] = current
        self.policy.group_status(self.s1, self.g1)

    def test_statistics_deny_by_default_and_no_differencing_filters(self):
        counts = dict.fromkeys(("completions","territories","completed_territories","missing",
                                "assigned","home","missing_assigned","missing_home"), 1)
        period = {"start":"2026-01-01","end":"2026-12-11", **counts, "ib_count":99}
        totals = dict.fromkeys(("visit_points","unknown_visit_cards","complete_visit_points","temporary_cards"), 1)
        data = {"projection_version":"1.0.0","statistics_revision":1,"as_of":"2026-12-11",
                "periods":dict.fromkeys(("calendar","service","rolling"), period),
                "territory_totals":totals | {"ib_total":99}, "ib_totals":{"ib_total":99}}
        self.evidence.stats = Projection(data, 1, self.fresh, True)
        for role in ROLES:
            self.role(role)
            self.denied(self.policy.congregation_statistics, self.s1)
            for filters in ({}, {"group_id":self.g2}, {"exclude_group":self.g1},
                            {"publisher_id":self.p2}, {"start":"2026-12-10"}):
                self.denied(self.policy.congregation_statistics, self.s1, filters=filters)
        # Positive seam only: a separate disclosure implementation must certify
        # exact releases, including past releases and all recipient side information.
        self.evidence.approve_statistics = True
        first = self.policy.congregation_statistics(self.s1)
        self.assertEqual(first, self.policy.congregation_statistics(self.s2))
        self.assertNotIn("ib_", str(first))
        # The adapter gets no writable reference, including nested periods.
        def inject_top(view):
            view["ib_totals"] = {"ib_total": 99}
            return True

        def inject_nested(view):
            view["periods"]["calendar"]["publisher_id"] = self.p2
            return True

        def alter_count(view):
            view["territory_totals"]["visit_points"] = 999
            return True

        original_guard = self.evidence.disclosure_safe
        for guard in (inject_top, inject_nested, alter_count):
            self.evidence.disclosure_safe = guard
            self.denied(self.policy.congregation_statistics, self.s1)
        retained = []
        def retain_view(view):
            retained.append(view)
            return True
        self.evidence.disclosure_safe = retain_view
        result = self.policy.congregation_statistics(self.s1)
        with self.assertRaises(TypeError):
            retained[0]["periods"]["calendar"]["completions"] = 99
        self.assertEqual(result, first)
        result["periods"]["calendar"]["completions"] = 50
        self.assertEqual(retained[0]["periods"]["calendar"]["completions"], 1)
        self.evidence.disclosure_safe = original_guard
        self.evidence.approve_statistics = False
        self.evidence.stats = replace(self.evidence.stats, current_revision=2,
                                      payload=data | {"statistics_revision":2})
        self.denied(self.policy.congregation_statistics, self.s1)

    def test_statistics_detail_has_one_fixed_shape_and_requires_its_own_exact_review(self):
        from portal.access_policy import _readonly
        counts = dict.fromkeys(("completions","territories","completed_territories","missing",
                                "assigned","home","missing_assigned","missing_home"), 1)
        period = {"start":"2026-09-01","end":"2026-12-11", **counts}
        detail = {"monthly_completions": [{"month": f"2026-{month:02d}", "recorded": n}
                                         for month,n in enumerate((5, None, 0, 6), 9)],
                  "rounded_completed_return_days": 10}
        data = {"projection_version":"1.1.0","statistics_revision":1,"as_of":"2026-12-11",
                "periods":dict.fromkeys(("calendar","service","rolling"), period),
                "territory_totals":dict.fromkeys(("visit_points","unknown_visit_cards",
                    "complete_visit_points","temporary_cards"), 1), "reviewed_detail":detail}
        selection = {k:v for k,v in data.items() if k != "projection_version"}
        self.evidence.stats = Projection(data, 1, self.fresh, True)
        base = {k:v for k,v in selection.items() if k != "reviewed_detail"}
        self.evidence.disclosure_safe = lambda view: view == _readonly(base)
        self.denied(self.policy.congregation_statistics, self.s1)
        held = []
        self.evidence.disclosure_safe = lambda view: held.append(view) is None and view == _readonly(selection)
        output = self.policy.congregation_statistics(self.s1)
        self.assertEqual(output, selection)
        with self.assertRaises(TypeError):
            held[0]["reviewed_detail"]["monthly_completions"][0]["recorded"] = 6
        output["reviewed_detail"]["monthly_completions"][0]["recorded"] = 9
        self.assertEqual(held[0]["reviewed_detail"]["monthly_completions"][0]["recorded"], 5)
        for malformed in (dict(detail, sample_size=17), dict(detail, rounded_completed_return_days=3),
                          dict(detail, monthly_completions=detail["monthly_completions"][:-1])):
            self.evidence.stats = replace(self.evidence.stats, payload=data | {"reviewed_detail":malformed})
            self.evidence.disclosure_safe = lambda view: True
            self.denied(self.policy.congregation_statistics, self.s1)
        for row_change in ({"month":"2026-08"}, {"recorded":1}, {"recorded":True}):
            rows = detail["monthly_completions"]
            bad = dict(detail, monthly_completions=[rows[0] | row_change, *rows[1:]])
            self.evidence.stats = replace(self.evidence.stats, payload=data | {"reviewed_detail":bad})
            self.denied(self.policy.congregation_statistics, self.s1)


class GroupRosterScaleTest(unittest.TestCase):
    def test_six_groups_126_people_with_digital_and_paper_loans(self):
        fixture = generate("load")
        db = sqlite3.connect(":memory:", isolation_level=None)
        self.addCleanup(db.close)
        initialize_fresh(db, fixture)
        db.execute("BEGIN IMMEDIATE")
        install, epoch, _ = db.execute("SELECT * FROM instance").fetchone()
        fresh = Freshness(install, epoch, NOW - timedelta(minutes=5),
                          NOW + timedelta(minutes=5), True)
        evidence = Evidence()
        policy = AccessPolicy(db, evidence, clock=lambda: NOW)
        sessions, expected, expected_loans = {}, {}, {}
        for index, group in enumerate(fixture["groups"], 1):
            gid = group["group_id"]
            people = [person for person in fixture["publishers"] if person["group_id"] == gid]
            expected[gid] = {person["publisher_id"] for person in people}
            leader, paper = [person["publisher_id"] for person in people[:2]]
            account = fixture_id("account", index)
            card = fixture["cards"][index - 1]
            cid = card["card_id"]
            db.execute("INSERT INTO accounts VALUES (?,?,1,1)", (account, leader))
            digital = fixture["cards"][index + 5]
            dcid, loan, handover = digital["card_id"], fixture_id("loan", index), fixture_id("handover", index)
            db.execute("INSERT INTO assignments VALUES (?,?,?,?,?,?,?,?,?,?,?,?,NULL)",
                       (loan, dcid, leader, account, DIGITAL, 1, 1, 1, 1, 1, "2026-07-01", "2026-11-01"))
            grant = {"card_id": dcid, "card_revision": 1, "projection_revision": 1,
                     "generation": 1, "handover_id": handover}
            evidence.cards[dcid] = Projection({
                **grant, "projection_version": "1.0.0", "scope": DIGITAL,
                "card": {"addresses": ["PRIVATE-FICTIONAL-ADDRESS"]},
            }, 1, fresh, True, grant, True)
            evidence.digital_status[loan] = DigitalLoanStatus(
                loan, dcid, leader, account, 1, 1, 1, 1, "2026-07-01", "2026-11-01",
                1, 1, handover, True, False, fresh)
            evidence.deadlines[dcid] = OverdueDeadline(
                gid, 1, leader, dcid, "digital", "2026-07-01", "2026-11-01",
                "2026-12-11", "2027-03-01", DESKTOP_CALENDAR_RULE, 1, 1, fresh)
            expected_loans[gid] = {
                (paper, card["number"], "physical", 163, True),
                (leader, digital["number"], "digital", 163, False),
            }
            role = "group_assistant" if index % 2 else "group_overseer"
            evidence.auth[account] = Authorization(account, leader, gid, role, 1, True, False, fresh)
            sessions[gid] = Session(account, leader, install, epoch, 1, "authenticated")
            evidence.deadlines[cid] = OverdueDeadline(
                gid, 1, paper, cid, "physical", "2026-07-01", "2026-07-01",
                "2026-12-11", "2026-11-01", DESKTOP_CALENDAR_RULE, 1, 1, fresh)
            members = [{"publisher_id": person["publisher_id"], "display_name": person["label"],
                        "physical_loans": [{"card_id": cid, "card_number": card["number"],
                            "issued_date": "2026-07-01", "loan_type": "physical"}]
                        if person["publisher_id"] == paper else []} for person in people]
            evidence.groups[gid] = Projection({
                "projection_version": "1.0.0", "group_id": gid, "group_revision": 1,
                "as_of": "2026-12-11", "overdue_days": 120, "members": members,
            }, 1, fresh, True)

        self.assertEqual(len(fixture["publishers"]), 126)
        self.assertEqual(len(sessions), 6)
        for gid, session in sessions.items():
            with self.subTest(group=gid):
                roster = policy.own_group_status(session)
                self.assertEqual(len(roster), 21)
                self.assertEqual({row["publisher_id"] for row in roster}, expected[gid])
                self.assertEqual({row["group_id"] for row in roster}, {gid})
                loans = [(row["publisher_id"], loan["card_number"], loan["loan_type"],
                          loan["age_days"], loan["overdue_boolean"]) for row in roster for loan in row["loans"]]
                self.assertCountEqual(loans, list(expected_loans[gid]))
                self.assertNotIn("PRIVATE-FICTIONAL-ADDRESS", repr(roster))
                for other in sessions.keys() - {gid}:
                    with self.assertRaises(AccessDenied):
                        policy.group_status(session, other)
                for role in ("publisher", "administrator"):
                    original = evidence.auth[session.account_id]
                    evidence.auth[session.account_id] = replace(original, role=role)
                    with self.assertRaises(AccessDenied):
                        policy.own_group_status(session)
                    evidence.auth[session.account_id] = original


if __name__ == "__main__":
    unittest.main()
