"""Reusable private fixture support for D21 guarded synthetic integrations.

Not shipped or mounted by the Portal. The caller must provision the isolated
fixture and open its actual Desktop mTLS connection. The witness reads the
committed local D20 prefix off wire; this cannot provide G41 evidence.
"""
import copy
from dataclasses import replace
from datetime import datetime, timedelta, timezone
import hashlib

from loan_calendar import review_deadline
from distrikt.app.assignment_sync import capture_synthetic_snapshot
from portal.access_policy import DESKTOP_CALENDAR_RULE, Freshness, OverdueDeadline, require
from portal.card_assignments import DesktopEvidence, _load, _pack
from portal.card_delivery import FrontApproval
from portal.ib import IBResultApproval
from portal.peer_pairing import PairingRegistry
from portal.reservations import ClosingAckEvidence


def digest(value):
    return hashlib.sha256(_pack(value)).hexdigest()


class CommittedSource:
    """Original, immutable, local D20 commit witness; no DB/network callbacks."""
    @classmethod
    def capture(cls, *, store, desktop, connection, registry, binding, credential_id,
                desktop_stream, portal_stream, accounts, ib_enabled=False, targeted=None, next_targeted_span=False):
        """Capture a fixed proof from the existing Desktop store and live binding."""
        require(type(registry) is PairingRegistry and type(ib_enabled) is bool)
        start = registry.clock()
        window = registry.deadlines.capture(start, int(start) + 60)
        snapshot = capture_synthetic_snapshot(store, desktop, connection, credential_id,targeted=targeted,
                                              next_targeted_span=next_targeted_span)
        return cls(snapshot, window, registry=registry, binding=binding,
                   credential_id=credential_id, desktop_stream=desktop_stream,
                   portal_stream=portal_stream, accounts=accounts, ib_enabled=ib_enabled)

    def __init__(self, snapshot, window, *, registry, binding, credential_id,
                 desktop_stream, portal_stream, accounts, ib_enabled, owned_front=False):
        self._registry = registry
        self._accounts = frozenset(accounts)
        require(type(owned_front) is bool and (not owned_front or not ib_enabled))
        self._owned_front = owned_front
        self._ib_enabled = ib_enabled
        self.snapshot, self.window = copy.deepcopy(snapshot), window
        self.binding, self.credential_id = binding, credential_id
        self.desktop_stream, self.portal_stream = desktop_stream, portal_stream
        snapshot = self.snapshot
        state = snapshot["state"]
        require((state["installation_id"],state["peer_id"],state["security_epoch_id"],
                state["contract_version"],state["stream_id"]) == (
                *self.binding.identity(),self.desktop_stream))
        require((snapshot["credential_id"],snapshot["desktop_pin"],snapshot["portal_pin"]) == (
                self.credential_id,self.binding.desktop_pin,self.binding.portal_pin))
        self.freshness = Freshness(self.binding.portal_id,self.binding.epoch_id,
            datetime.fromtimestamp(window.wall_from,timezone.utc),
            datetime.fromtimestamp(window.wall_until,timezone.utc),True,0)
        self.events = {}
        self.projections = {}
        self.handover = set()
        cards = {row[0]:row[1:] for row in snapshot["cards"]}
        head = "0"*64
        for seq,event in enumerate(snapshot["events"],1):
            require(event["stream_sequence"] == seq)
            require(digest(event["payload"]) == event["payload_sha256"])
            head = digest([head,event])
            self.events[_pack(event)] = event
        require(head == state["journal_head_sha256"])
        require(len(self.events) == state["stream_sequence"])
        for index,event in enumerate(snapshot["events"]):
            payload,kind = event["payload"],event["event_type"]
            if kind == "reservation.freeze":
                card = payload["card_id"]
                trio = snapshot["events"][index:index+3]
                require(len(trio) == 3 and [e["event_type"] for e in trio] == [
                    "reservation.freeze","card.projection.upsert","reservation.grant"])
                require(all((e["operation_id"],e["request_id"]) == (event["operation_id"],event["request_id"])
                           for e in trio))
                projection,grant = (e["payload"] for e in trio[1:])
                keys = ("card_id","generation","handover_id","card_revision")
                require(all(payload[k] == projection[k] == grant[k] for k in keys))
                require(payload["paper_removed"] is True and projection["projection_revision"] == grant["projection_revision"])
                later = snapshot["events"][index+3:]
                released = any(e["event_type"] == "reservation.release" and
                               e["payload"]["card_id"] == card and
                               e["payload"]["generation"] == payload["generation"] for e in later)
                if not released:
                    require(cards[card] == ["reserved",payload["card_revision"],grant["projection_revision"]])
                self.handover.update((_pack(event),_pack(trio[2])))
            if kind in ("card.projection.upsert","physical.loan.project"):
                card = payload["card_id"]
                if cards[card][1:] == [payload["card_revision"],payload["projection_revision"]]:
                    minimal = {key:value for key,value in payload.items() if key not in ("ib_count","ib_entries")}
                    minimal["card"] = {"base":payload["card"]["base"]}
                    self.projections[_pack(minimal)] = self.freshness

    def check(self):
        self._registry.deadlines.check(self.window, self._registry.clock())
        return self.freshness.expires_at

    def verify_desktop(self, raw):
        self.check()
        if raw not in self.events:
            return None
        return DesktopEvidence(self.freshness, raw in self.handover)

    def verify_closing_ack(self, raw):
        self.check()
        ack = _load(raw)
        n = ack["contiguous_sequence"]
        rows = self.snapshot.get("inbound",[])
        if (ack["stream_id"] != self.portal_stream or ack["security_epoch_id"] != self.binding.epoch_id
                or n != ack["committed_watermark"] or not 1 <= n <= len(rows)
                or rows[n-1][0] != n or rows[n-1][2] != ack["commit_id"]):
            return None
        require(all(row[0] == seq for seq,row in enumerate(rows,1)))
        return ClosingAckEvidence(self.binding.portal_id,self.binding.desktop_id,self.binding.epoch_id,raw,self.freshness)

    def verify_front(self, raw):
        self.check()
        if not (self._ib_enabled or self._owned_front):
            return None
        for event in self.events.values():
            if event["event_type"] in ("card.projection.upsert","physical.loan.project") and _pack(event["payload"]) == raw:
                card = event["payload"]["card"]
                if self._owned_front:
                    from portal.haos_owned_card_material import OWNED_CARD_NAME, OWNED_CARD_NUMBER, OWNED_FRONT
                    if (event["event_type"] != "card.projection.upsert"
                            or (card["base"]["number"],card["base"]["name"]) != (OWNED_CARD_NUMBER,OWNED_CARD_NAME)
                            or card["addresses"] or card["street_lines"]
                            or card["s12_front"]["content_sha256"] != hashlib.sha256(OWNED_FRONT).hexdigest()):
                        return None
                return FrontApproval(hashlib.sha256(raw).hexdigest(),card["s12_front"]["content_sha256"],
                                     True,self.freshness)
        return None

    def verify_ib_result(self, raw, original_raw):
        self.check()
        if not self._ib_enabled or raw not in self.events:
            return None
        event, original = self.events[raw], _load(original_raw)
        original_digest = hashlib.sha256(original_raw).hexdigest()
        for result, submitted, actor in self.snapshot["ib_decisions"]:
            if (event["event_id"],original_digest) == (result,submitted):
                update = self.snapshot["ib_updates"].get(result)
                return IBResultApproval(hashlib.sha256(raw).hexdigest(),original["event_id"],
                    original["payload_sha256"],actor != "automatic-address",self.freshness,
                    update.encode() if update is not None else None)
        return None

    def projection_freshness(self, raw):
        self.check()
        return self.projections.get(raw)

    def account_freshness(self,state,installation,epoch):
        self.check()
        if ((installation,epoch) == (self.binding.portal_id,self.binding.epoch_id)
                and (state.account_id,state.publisher_id) in self._accounts
                and state.enabled and not state.local_deny):
            current = [e for e in self.events.values() if e["event_type"] in ("authorization.snapshot","account.disable")
                       and e["payload"]["account_id"] == state.account_id]
            if not current and state.revision == 1:
                return self.freshness
            if current and current[-1]["event_type"] == "authorization.snapshot":
                data = current[-1]["payload"]
                if (state.revision,state.role,state.group_id) == (data["auth_revision"],data["role"],data["group_id"]):
                    expiry = datetime.fromisoformat(data["expires_at"])
                    return replace(self.freshness,expires_at=min(expiry,self.freshness.expires_at))
        return None

    def verify_account_event(self,raw,command,installation,epoch):
        self.check()
        event = self.events.get(raw)
        return (event is not None and event["event_id"] in self.snapshot["directory_admin"]
                and (installation,epoch) == (self.binding.portal_id,self.binding.epoch_id)
                and event["payload"]["account_id"] == command.account_id
                and event["payload"]["auth_revision"] == command.revision)

    def verify_invitation_event(self,raw,*,latest=False):
        self.check()
        event = self.events.get(raw)
        if (event is None or event["event_type"] != "account.invite"
                or event["event_id"] not in self.snapshot["directory_admin"]):
            return False
        invite = event["payload"]
        account = invite["account_id"]
        if (account,invite["publisher_id"]) not in self._accounts:
            return False
        prior = [candidate for candidate in self.events.values()
                 if candidate["stream_sequence"] < event["stream_sequence"]
                 and candidate["event_type"] in ("authorization.snapshot","authorization.revoke","account.disable")
                 and candidate["payload"]["account_id"] == account]
        if not prior or prior[-1]["event_type"] != "authorization.snapshot":
            return False
        auth = prior[-1]["payload"]
        if (auth["publisher_id"] != invite["publisher_id"] or auth["auth_revision"] != invite["auth_revision"]
                or auth["role"] != "publisher" or auth["enabled"] is not True
                or invite["expires_at"] > auth["expires_at"]):
            return False
        if latest and any(candidate["stream_sequence"] > event["stream_sequence"]
                          and candidate["event_type"] in ("authorization.snapshot","authorization.revoke",
                                                           "account.disable","account.invite")
                          and candidate["payload"]["account_id"] == account for candidate in self.events.values()):
            return False
        return True

    def verify_group_projection(self,raw):
        self.check()
        event = self.events.get(raw)
        if event is None:
            return None
        group = event["payload"]["group_id"]
        current = [e for e in self.events.values() if e["event_type"] == "group.status.project"
                   and e["payload"]["group_id"] == group]
        if current and current[-1] == event and event["event_id"] in self.snapshot["directory_admin"]:
            return DesktopEvidence(self.freshness)
        return None

    def overdue_deadline(self,group_id,group_revision,publisher_id,card_id,loan_type,issued_date,as_of,cycle_start):
        self.check()
        if loan_type != "physical":
            return None
        loans = [e["payload"] for e in self.events.values() if e["event_type"] == "physical.loan.project"
                 and (e["payload"]["publisher_id"],e["payload"]["card_id"],e["payload"]["issued_date"]) ==
                     (publisher_id,card_id,issued_date)]
        if not loans or (cycle_start is not None and loans[-1]["cycle_start"] != cycle_start):
            return None
        cycle_start = loans[-1]["cycle_start"]
        deadline = review_deadline(cycle_start)
        return OverdueDeadline(group_id,group_revision,publisher_id,card_id,loan_type,issued_date,
                               cycle_start,as_of,deadline.isoformat(),DESKTOP_CALENDAR_RULE,1,1,self.freshness)

    def verify_state(self,state):
        self.check()
        return state == self.hello_state()

    def verify_applied_prefix(self, receipts):
        self.check()
        return receipts == tuple((event["stream_sequence"],event["event_id"],digest(event))
                                 for event in self.snapshot["events"])

    def hello_state(self):
        s = self.snapshot["state"]
        return dict(guard=dict(state="intact",guard_revision=s["guard_revision"],
                               commit_watermark=s["commit_watermark"],journal_head_sha256=s["journal_head_sha256"]),
                    outbound=dict(stream_id=self.desktop_stream,sequence=s["stream_sequence"]),
                    inbound=dict(stream_id=self.portal_stream,sequence=0))
