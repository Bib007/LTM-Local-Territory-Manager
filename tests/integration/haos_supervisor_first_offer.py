"""One witnessed fictional offer using two installed Supervisor containers.

The outer runner owns the witness and transports only bounded control frames.
This fixture neither touches the normal app profiles nor exposes a host port.
"""
from contextlib import closing, ExitStack, contextmanager
from hashlib import sha256
import json
import os
from pathlib import Path
from queue import Queue
import re
import secrets
import shutil
import subprocess
import sys
import tempfile
from threading import Thread
from time import monotonic
from uuid import uuid4

from haos_pair_stdio import FixtureFrames, InstalledPairWitness
from portal.card_assignments import _pack



def claim_and_return(inbox, link, proof, *, account, publisher, binding, clock):
    from portal.access_policy import Session
    from portal.content_transport import VerifiedEnvelope

    if proof._accounts != {(account, publisher)}:
        raise ValueError("Unexpected fictional card actor")
    card = proof.snapshot["events"][1]["payload"]
    session = Session(account, publisher, binding.portal_id, binding.epoch_id, 1, "authenticated")
    def evidence(operation, **fields):
        body = _pack({**{k: card[k] for k in ("card_id", "generation", "card_revision", "projection_revision")},
                      "idempotency_key": str(uuid4()), **fields})
        now = int(clock())
        return VerifiedEnvelope(operation=operation, body=body, payload_sha256=sha256(body).hexdigest(),
            request_id=str(uuid4()), operation_id=str(uuid4()), client_id=str(uuid4()),
            signing_kid="test", encryption_kid="test", installation_id=binding.portal_id,
            epoch_id=binding.epoch_id, session_id=str(uuid4()), auth_revision=1,
            origin="https://test.invalid", server_signing_kid="test", server_encryption_kid="test",
            nonce_id=str(uuid4()), issued_at=now, expires_at=now + 15, request_hash="test",
            contract_version=binding.contract_version)
    loan = inbox.domain("claim", connection=link, source=proof, session=session, evidence=evidence("cards.claim"))
    returned = inbox.domain("return", connection=link, source=proof, session=session,
        evidence=evidence("loans.return", loan_id=loan["loan_id"], loan_revision=1, cycle_revision=1,
                          auth_revision=1, complete=False))
    if returned["closed"] is not True:
        raise ValueError("The fictional card did not close")

def worker(role):
    from portal.assignment_inbox import SyntheticInbox, _read_guard
    from portal.account_administration import AccountAdministration, AccountCommand
    from portal.fixtures import fixture_id
    from scripts import ltm2_haos_peer_bridge as bridge
    from scripts.ltm2_fictional_pair_marker import PairMarker
    from distrikt.app.desktop_outbox import delivery_high, guard_path, read_guard

    if (os.getuid() != {"desktop": 10002, "portal": 10001}[role]
            or bridge.CHANNEL_PORTAL != "local-ltm-portal-fixture-preview"
            or bridge.CHANNEL_DESKTOP != "local-distrikt-beta"):
        raise ValueError("This worker needs an installed isolated app")
    # Keep the normal read-only HELLO listener unchanged on 9243.
    bridge.PORT = 9244
    wire = FixtureFrames(sys.stdin.buffer, sys.stdout.buffer)
    channel, payload = wire.read(timeout=12)
    if channel != "phase":
        raise ValueError("Missing fixture setup")
    cfg = json.loads(payload)
    streams = cfg["streams"]
    receipt_key = bytes.fromhex(cfg["receipt_key"])
    account, publisher = fixture_id("account", 1), fixture_id("publisher", 1)

    # Match the existing SyntheticInbox contract: it admits only a dedicated
    # ltm-portal-b08-* directory directly below /tmp, never an app dataset.
    prefix = "ltm-portal-b08-" if role == "portal" else "ltm-installed-offer-"
    with tempfile.TemporaryDirectory(prefix=prefix, dir="/tmp") as work:
        base = Path(work)
        capsule = base / "ltm-desktop-peer-fictional-beta1" if role == "desktop" else base / "portal-peer"
        capsule.mkdir(mode=0o700)
        names = ("ca.pem", "app.pem", "app.key", "peer.json")
        if role == "portal":
            names += ("portal.sqlite3", "admin.pub")
        installed = (Path("/data/ltm-desktop-peer-fictional-beta1") if role == "desktop"
                     else Path("/data/ltm2-private-home/ci-fictional-peer"))
        bridge._paths(installed)
        for name in names:
            source = installed / name
            bridge._private(source)
            bridge._write(capsule / name, source.read_bytes())
        binding, credential = bridge._metadata(capsule, channel=True)
        if role == "desktop":
            root = capsule / "journal"
            with closing(bridge.Store(root)) as store:
                card = store.mutate("card.save", {"number": "TEST-BRIDGE", "kind": "By",
                    "name": "TEST-D21-HAOS-BRIDGE", "temporary": True})["id"]
                person = store.mutate("publisher.save", {"name": "TEST-D21-PUBLISHER"})["id"]
                bridge.provision(store, [(card, "desktop")], identity=(*binding.identity()[:3], streams[0]),
                    account_mappings={person: (publisher, account)}, inbound=True, reconciliation=True,
                    delivery=(streams[1], sha256(receipt_key).hexdigest()), contract_version=bridge.V2)
            observed = read_guard(guard_path(root))["state"]
        else:
            path = base / "portal.sqlite3"
            bridge._write(path, (capsule / path.name).read_bytes())
            admin_key = bridge.Ed25519PublicKey.from_public_bytes((capsule / "admin.pub").read_bytes())
            registry = bridge.PairingRegistry(path, admin_public_key=admin_key, deadlines=bridge.DeadlineBook())
            tls = bridge.BoundPortalTLS(ca_file=capsule/"ca.pem", cert_file=capsule/"app.pem", key_file=capsule/"app.key")
            inbox = SyntheticInbox(path, registry, binding, credential, *streams, witness_key=receipt_key, tls=tls)
            with inbox._db() as db:
                group, = db.execute("SELECT group_id FROM publishers WHERE publisher_id=?", (publisher,)).fetchone()
                db.execute("BEGIN IMMEDIATE")
                admin = AccountAdministration(db, verify_desktop=lambda c, i, e:
                    (c.account_id, c.publisher_id, i, e) == (account, publisher, binding.portal_id, binding.epoch_id))
                admin.apply(AccountCommand("create", account, publisher, 0, 1))
                admin.apply(AccountCommand("snapshot", account, publisher, 1, 1, role="publisher", group_id=group,
                                           enabled=True))
                db.commit()
            inbox.provision()
            observed = _read_guard(inbox.guard)
        other = json.loads(wire.request("phase", _pack(observed), timeout=12))
        if role == "desktop":
            import upgrade_entry as app
            from multiprocessing import Pipe
            from scripts.ltm2_fictional_pair_marker import DesktopPipeMarker

            marker_end, relay_end = Pipe()
            from threading import Lock
            gate = Lock()
            def guarded_request(channel, payload):
                with gate:
                    return wire.request(channel, payload)
            def marker_relay():
                with relay_end:
                    try:
                        while True:
                            raw = relay_end.recv_bytes(8192)
                            relay_end.send_bytes(guarded_request("marker", raw))
                    except (EOFError, OSError):
                        return
            Thread(target=marker_relay, daemon=True).start()
            marker = DesktopPipeMarker(marker_end)
            try:
                with closing(bridge.open_fixture(root, contract_version=bridge.V2,
                             fixture_marker=marker.participant("desktop"))) as store:
                    with store.transaction():
                        store._desktop_outbox.stage_assignment(card, expected_revision=1,
                            paper_removed=True, auth_revision=None)
                wire.request("phase", _pack(read_guard(guard_path(root))["state"]), timeout=12)
                commit = app.run_existing_channel_fixture(capsule, "offer", marker=marker,
                    receipt_key=receipt_key, give_offer=lambda raw: wire.send("handoff", raw),
                    read_receipt=lambda: json.loads(read_handoff(wire)))
                wire.send("phase", _pack({"offer": commit, "state": read_guard(guard_path(root))["state"]}))
                if read_handoff(wire, "phase") != b"return-start":
                    raise ValueError("The fresh return listener was not ready")
                returned = app.run_existing_channel_fixture(capsule, "return", marker=marker,
                    receipt_key=receipt_key, give_offer=lambda raw: wire.send("handoff", raw),
                    read_receipt=lambda: json.loads(read_handoff(wire)))
                if returned["contiguous_sequence"] != 2:
                    raise ValueError("Expected distinct claim and return events")
                with closing(bridge.open_fixture(root, contract_version=bridge.V2,
                             fixture_marker=marker.participant("desktop"))) as reopened:
                    outbox = reopened._desktop_outbox
                    row = outbox.db.execute(
                        "SELECT commit_id,json_extract(envelope,'$.event_type') FROM d23_inbox WHERE sequence=2"
                    ).fetchone()
                    if tuple(row or ()) != (returned["commit_id"], "digital.return") or delivery_high(outbox.db) != 3:
                        raise ValueError("The returned card did not survive reopening Desktop's journal")
                wire.send("phase", _pack({"returned": True}))
            finally:
                marker_end.close()
        else:
            from portal.container import haos_preview as app

            marker = PairMarker(lambda call: wire.request("marker", _pack(call)) == b"ok")
            marker.resume(other, observed)
            app.run_existing_channel_fixture(capsule, "offer", db_path=path, marker=marker,
                desktop_stream=streams[0], portal_stream=streams[1], receipt_key=receipt_key,
                read_offer=lambda: read_handoff(wire), give_receipt=lambda receipt: wire.send("handoff", _pack(receipt)),
                on_ready=lambda: wire.send("phase", b"listening"),
                on_issued=lambda inbox, link, proof: claim_and_return(inbox, link, proof,
                    account=account, publisher=publisher, binding=binding, clock=registry.clock))
            with inbox._db() as db:
                commit, = db.execute("SELECT commit_id FROM d21_batches").fetchone()
            observed = _read_guard(inbox.guard)
            wire.send("phase", _pack({"offer": commit, "state": observed}))
            # Drop the old connection, deadline book and in-memory offer.
            # The next watcher only uses the two current persisted journals.
            other = json.loads(read_handoff(wire, "phase"))
            marker = PairMarker(lambda call: wire.request("marker", _pack(call)) == b"ok")
            marker.resume(other, observed)
            app.run_existing_channel_fixture(capsule, "resume-return", db_path=path, marker=marker,
                desktop_stream=streams[0], portal_stream=streams[1], receipt_key=receipt_key,
                read_offer=lambda: read_handoff(wire), give_receipt=lambda receipt: wire.send("handoff", _pack(receipt)),
                on_ready=lambda: wire.send("phase", b"return-listening"))
            wire.send("phase", _pack({"returned": True}))


def read_handoff(wire, expect="handoff"):
    channel, data = wire.read(timeout=10)
    if channel != expect:
        raise ValueError("Unexpected installed offer phase")
    return data


@contextmanager
def process(command):
    worker = subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE)
    try:
        yield FixtureFrames(worker.stdout, worker.stdin), worker
    finally:
        if worker.poll() is None:
            worker.kill()
        worker.wait(timeout=5)
        worker.stdin.close()
        worker.stdout.close()


def coordinate(name, desktop, portal):
    from scripts.ltm2_fictional_pair_marker import _open_pair_marker_rpc

    if (os.environ.get("GITHUB_ACTIONS"), os.environ.get("RUNNER_ENVIRONMENT"),
            os.environ.get("GITHUB_HEAD_REF")) != ("true", "github-hosted", "feature/ltm2-g41-fictional-pair-marker"):
        raise ValueError("Installed offer runner restricted to disposable CI")
    if not (re.fullmatch(r"ltm-supervisor-[0-9]+-[0-9]+", name)
            and desktop in ("app_local_distrikt_beta", "addon_local_distrikt_beta")
            and portal in ("app_local_ltm_portal_fixture_preview", "addon_local_ltm_portal_fixture_preview")):
        raise ValueError("Unexpected app identity")

    with ExitStack() as stack:
        workers, wires = {}, {}
        packets = Queue()
        for role, container, uid in (("desktop", desktop, 10002), ("portal", portal, 10001)):
            root = "/opt/distrikt" if role == "desktop" else "/opt/ltm"
            search = f"{root}:{root}/distrikt/app:/tmp/ltm-offer-tools"
            command = ["docker", "exec", "-i", name, "docker", "exec", "-i", "--user", f"{uid}:{uid}",
                "--env", f"PYTHONPATH={search}", container, "python3", "-P", "-B", "-m",
                "haos_supervisor_first_offer", "worker", role]
            wires[role], workers[role] = stack.enter_context(process(command))

        def receive(role):
            while True:
                try:
                    channel, payload = wires[role].read(timeout=25)
                except (EOFError, OSError, ValueError, TimeoutError) as error:
                    packets.put((role, "closed", type(error).__name__))
                    return
                packets.put((role, channel, payload))

        setup = _pack({"streams": [str(uuid4()), str(uuid4())], "receipt_key": secrets.token_hex(32)})
        for role in workers:
            wires[role].send("phase", setup)
            Thread(target=receive, args=(role,), daemon=True).start()

        initial = {}
        deadline = monotonic() + 40
        def packet():
            return packets.get(timeout=max(0.01, deadline - monotonic()))
        for _ in workers:
            role, channel, payload = packet()
            if channel != "phase" or role in initial:
                raise RuntimeError(f"No initial witnessed state from {role}: {channel}")
            initial[role] = json.loads(payload)
        folder = Path(stack.enter_context(tempfile.TemporaryDirectory(prefix="ltm-installed-offer-witness-")))
        marker_service = stack.enter_context(ExitStack())
        rpc = marker_service.enter_context(_open_pair_marker_rpc(folder, independent_of=()))
        witness = InstalledPairWitness(rpc, **initial)
        # Keep Portal parked until Desktop has committed the reservation.
        wires["desktop"].send("phase", _pack(initial["portal"]))
        commits = {}
        done = set()
        latest = None
        freeze = stack.enter_context(ExitStack())
        while len(done) < 2:
            role, channel, payload = packet()
            other = "portal" if role == "desktop" else "desktop"
            if channel == "marker":
                verdict = witness.state(role, payload) if role == "desktop" else witness.pointers(role, json.loads(payload))
                wires[role].send("marker", verdict)
            elif channel == "handoff":
                if role == "portal":
                    freeze.close()
                wires[other].send("handoff", payload)
            elif channel == "phase" and role == "desktop" and latest is None:
                latest = payload
                freeze.enter_context(witness.desktop_offer())
                wires["portal"].send("phase", latest)
            elif channel == "phase" and role == "portal" and payload == b"listening":
                wires["desktop"].send("phase", b"start")
            elif channel == "phase" and role == "portal" and payload == b"return-listening":
                wires["desktop"].send("phase", b"return-start")
            elif channel == "phase":
                data = json.loads(payload)
                if data == {"returned": True} and role in commits:
                    done.add(role)
                elif set(data) == {"offer", "state"} and role not in commits:
                    commits[role] = data
                    if len(commits) == 2:
                        if commits["desktop"]["offer"] != commits["portal"]["offer"]:
                            raise RuntimeError("The two installed apps did not acknowledge the same offer")
                        # Keep the durable state outside both apps, but discard
                        # the former process, adapter and in-memory pointers.
                        marker_service.close()
                        reopened_rpc = marker_service.enter_context(
                            _open_pair_marker_rpc(folder, independent_of=()))
                        witness = InstalledPairWitness.open_existing(reopened_rpc, **{
                            role: report["state"] for role, report in commits.items()
                        })
                        print("The external witness restarted and verified both committed fictional app journals.",
                              flush=True)
                        # Freeze the verified Desktop generation until Portal supplies its receipt.
                        freeze.enter_context(witness.desktop_offer())
                        wires["portal"].send("phase", _pack(commits["desktop"]["state"]))
                else:
                    raise RuntimeError("Unexpected completion frame")
            elif channel == "closed" and role in done:
                continue
            else:
                raise RuntimeError(f"Unexpected installed offer phase: {role}/{channel}")
        for worker in workers.values():
            if worker.wait(timeout=5) != 0:
                raise RuntimeError("An installed fixture worker failed")
    print("Both installed app containers issued and returned one witnessed fictional card; Desktop retained the return after reopening.")


if __name__ == "__main__":
    if sys.argv[1] == "worker":
        worker(sys.argv[2])
    elif sys.argv[1] == "coordinate":
        coordinate(*sys.argv[2:])
    else:
        raise SystemExit(64)
