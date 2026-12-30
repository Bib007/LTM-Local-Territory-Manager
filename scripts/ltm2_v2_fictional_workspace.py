"""Fresh, real-clock Desktop-to-Portal bootstrap for the private V2 trial."""
from contextlib import ExitStack, closing, contextmanager
from datetime import datetime, timezone
from hashlib import sha256
from pathlib import Path
import secrets
import sqlite3
import tempfile
from uuid import uuid4

from desktop_inbox import adopt_portal_poll, prepare_portal_poll
from distrikt.app.assignment_sync import prepare_synthetic_exchange, accept_synthetic_ack
from portal.account_administration import AccountAdministration, AccountCommand
from portal.assignment_inbox import SyntheticInbox, _read_guard
from portal.card_assignments import _pack
from portal.fixtures import fixture_id, generate
from portal.s12_pdf import static_pdf
from scripts.ltm2_fictional_desktop_store import Store, open_fixture, provision
from scripts.ltm2_fictional_sync_witness import CommittedSource
from scripts.ltm2_v2_fictional_pair import pair_trial_link
from scripts.ltm2_v2_fictional_seed import provision_trial_invitation


def _read_exact(sock, count):
    data = bytearray()
    while len(data) < count:
        part = sock.recv(count - len(data))
        if not part:
            raise RuntimeError("The fictional Desktop transport closed before its receipt")
        data.extend(part)
    return bytes(data)


@contextmanager
def fictional_workspace(*, on_desktop_sync=None, marker_dir=None, **peer_material):
    """Issue a single fake card and verify the actual mTLS receipt before yielding."""
    with ExitStack() as cleanup:
        path, registry, binding, credential, desktop, tls, client, server = cleanup.enter_context(
            pair_trial_link(**peer_material))
        publisher, account = fixture_id("publisher", 1), fixture_id("account", 1)
        groups = [(g["group_id"], g["label"], 120) for g in generate("small")["groups"]]
        with closing(sqlite3.connect(path, isolation_level=None)) as db:
            db.execute("PRAGMA foreign_keys=ON")
            db.execute("BEGIN IMMEDIATE")
            group, = db.execute("SELECT group_id FROM publishers WHERE publisher_id=?", (publisher,)).fetchone()
            admin = AccountAdministration(db, verify_desktop=lambda c, i, e: (
                (c.account_id, c.publisher_id, i, e) == (account, publisher, binding.portal_id, binding.epoch_id)))
            admin.apply(AccountCommand("create", account, publisher, 0, 1))
            admin.apply(AccountCommand("snapshot", account, publisher, 1, 1, role="publisher", group_id=group,
                                       enabled=True))
            db.commit()
        root = Path(cleanup.enter_context(tempfile.TemporaryDirectory(prefix="ltm-v2-trial-data-"))) / "data"
        desktop_stream, portal_stream = str(uuid4()), str(uuid4())
        witness_key = secrets.token_bytes(32)
        address = str(uuid4())
        today = datetime.now(timezone.utc).date().isoformat()
        with closing(Store(root)) as unguarded:
            card = unguarded.mutate("card.save", {"number": "D21-D", "name": "TEST-D21-DIGITAL",
                                                    "temporary": True, "kind": "By"})["id"]
            person = unguarded.mutate("publisher.save", {"name": "TEST-D21-PUBLISHER",
                                    "group": next(label for gid, label, _ in groups if gid == group)})["id"]
            provision(unguarded, [(card, "desktop")],
                      identity=(*binding.identity()[:3], desktop_stream),
                      account_mappings={person: (publisher, account)},
                      delivery=(portal_stream, sha256(witness_key).hexdigest()),
                      inbound=True, contract_version="2.0.0", reconciliation=True,
                      directory_groups=groups,
                      ib_front=static_pdf(b"BT /F1 14 Tf 30 40 Td (TEST-D66) Tj ET\n"),
                      ib_addresses=[(card, address, 1, "TEST-D66 Address 1")],
                      ib_entries=[(card, address, today)])
        marker = None
        if marker_dir is not None:
            from desktop_outbox import guard_path, read_guard
            from scripts.ltm2_fictional_pair_marker import open_pair_marker
            marker = cleanup.enter_context(open_pair_marker(marker_dir, independent_of=(root.parent, path.parent)))
        inbox = SyntheticInbox(path, registry, binding, credential, desktop_stream, portal_stream,
                               witness_key=witness_key, tls=tls, synthetic_ib_enabled=True,
                               fixture_marker=marker.participant("portal") if marker is not None else None)
        inbox.provision()
        if marker is not None:
            marker.provision(read_guard(guard_path(root))["state"], _read_guard(inbox.guard))
        store = cleanup.enter_context(closing(open_fixture(root, contract_version="2.0.0",
            fixture_marker=marker.participant("desktop") if marker is not None else None)))
        with store.transaction():
            store._desktop_outbox.stage_assignment(card, expected_revision=1, paper_removed=True,
                                                     auth_revision=None)
        provision_trial_invitation(store, account)
        source = CommittedSource.capture(store=store, desktop=desktop, connection=client, registry=registry,
                                         binding=binding, credential_id=credential,
                                         desktop_stream=desktop_stream, portal_stream=portal_stream,
                                         accounts=[(account, publisher)], ib_enabled=True)
        events = source.snapshot["events"]
        endpoint = "/v1/sync/exchange"
        cursor = dict(receive_after=dict(stream_id=portal_stream, sequence=0), max_events=100)

        def request(body):
            return _pack(dict(contract_version=binding.contract_version, installation_id=binding.desktop_id,
                              peer_id=binding.portal_id, security_epoch_id=binding.epoch_id,
                              request_id=str(uuid4()), operation_id=str(uuid4()), idempotency_key=str(uuid4()),
                              occurred_at=datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z"),
                              endpoint=endpoint, body=body, payload_sha256=sha256(_pack(body)).hexdigest()))

        def exchange(message):
            if marker is not None:
                from concurrent.futures import ThreadPoolExecutor
                from scripts.ltm2_fictional_a05_exchange import receive_exchange, send_exchange

                authority = b"ltm-portal-fixture.test"
                with ThreadPoolExecutor(max_workers=1) as pool:
                    worker = pool.submit(receive_exchange, server, inbox, source=source, authority=authority)
                    try:
                        result = send_exchange(client, message, authority=authority)
                    except Exception:
                        # If the Portal refused to publish, preserve its real failure.
                        worker.result(timeout=7)
                        raise
                    worker.result(timeout=7)
                    return result

            client.sendall(message)
            response = inbox.receive(_read_exact(server, len(message)), endpoint=endpoint,
                                     connection=server, source=source)
            server.sendall(response)
            received = _read_exact(client, len(response))
            if response != received:
                raise RuntimeError("The fictional Desktop transport returned an inconsistent reply")
            return received

        body = dict(**cursor, batch=dict(
            contract_version=binding.contract_version, installation_id=binding.desktop_id,
            peer_id=binding.portal_id, security_epoch_id=binding.epoch_id,
            stream_id=desktop_stream, from_sequence=1, to_sequence=len(events), events=events))
        raw = request(body)
        attempt = prepare_synthetic_exchange(store, desktop, client, credential, raw, witness_key=witness_key)
        received = exchange(raw)
        receipt = inbox.committed_receipt(raw, received, connection=server)
        accept_synthetic_ack(attempt, received, receipt)

        def reconcile():
            # No extra lifetime is inferred from a new Desktop poll.
            source.check()
            raw_poll = request(cursor)
            poll = prepare_portal_poll(store, desktop, client, credential, raw_poll, witness_key=witness_key)
            reply = exchange(raw_poll)
            receipt = inbox.committed_poll_receipt(raw_poll, reply, connection=server)
            source.check()
            committed = adopt_portal_poll(poll, reply, receipt)
            if on_desktop_sync is not None:
                from scripts.ltm2_fictional_desktop_receipt import summarize_desktop_receipt

                on_desktop_sync(summarize_desktop_receipt(store, committed))
            return committed

        yield inbox, server, source, account, reconcile
