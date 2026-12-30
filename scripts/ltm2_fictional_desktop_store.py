"""Private D20 fixture initialization shared by the tests and isolated runner.

Never imported by a normal Desktop or Portal entry point.
"""
from pathlib import Path

from desktop_outbox import (SCHEMA, D21_SCHEMA, OBJECT_MODULES, canonical,
                            durable_replace, guard_path, initial_state, new_uuid)
from store import Store

CONTRACTS = Path(__file__).resolve().parents[1] / "shared/contracts/v1"


def provision(store, cards, projected=(), *, identity=None, account_mappings=None, delivery=None, targeted=False,
              inbound=False, contract_version='1.0.0', reconciliation=False, ib_front=None,
              directory_groups=(), publisher_ids=None, ib_addresses=(), ib_entries=()):
    """Fictional provisioning only: real fixture loans + explicit account mapping."""
    marker = guard_path(store.root)
    if store._desktop_outbox is not None or marker.exists() or marker.is_symlink():
        raise ValueError("An unprovisioned synthetic Desktop store is required")
    store.db.executescript(SCHEMA)
    if delivery is not None:
        store.db.executescript(D21_SCHEMA)
        store.db.execute("INSERT INTO main.d21_config VALUES(1,?,?)",delivery)
    if targeted:
        from desktop_outbox import TARGETED_SCHEMA
        assert delivery is not None and contract_version == "2.0.0"
        store.db.executescript(TARGETED_SCHEMA)
    if inbound:
        assert delivery is not None
        from desktop_inbox import D23_SCHEMA, D24_SCHEMA
        assert not reconciliation or contract_version == "2.0.0"
        store.db.executescript(D24_SCHEMA if reconciliation else D23_SCHEMA)
    if ib_front is not None:
        from desktop_inbox import D66_CONFIG, D66_CASES
        assert inbound and reconciliation and contract_version == "2.0.0"
        store.db.executescript(D66_CONFIG+D66_CASES)
        store.db.execute("INSERT INTO d66_ib_config VALUES (1,?)", (ib_front,))
    if directory_groups:
        from desktop_directory import SCHEMA as DIRECTORY_SCHEMA, ADMIN_SCHEMA
        assert inbound and reconciliation and contract_version == "2.0.0"
        store.db.executescript(DIRECTORY_SCHEMA+ADMIN_SCHEMA)
        store.db.executemany("INSERT INTO d66_directory_groups VALUES(?,?,?)",directory_groups)
    bindings = {}
    account_mappings = account_mappings or {}
    publisher_ids = (publisher_ids or {}) | {local: binding[0] for local,binding in account_mappings.items()}
    for module in OBJECT_MODULES:
        legacy = "settings" if module == "main" else module
        for record in store.all(legacy, deleted=True) + store.all(legacy):
            ident = publisher_ids.get(record["id"]) if module == "publishers" else None
            ident = ident or new_uuid()
            store.db.execute("INSERT INTO main.d20_objects VALUES(?,?,?,?,?)",
                             (module, record["id"], ident, 1, int(module == "loans")))
            bindings[(module, record["id"])] = ident
    accounts = {}
    for publisher,(publisher_id,account_id) in account_mappings.items():
        assert bindings[("publishers",publisher)] == publisher_id
        store.db.execute("INSERT INTO main.d20_accounts VALUES(?,?,?)",(publisher,publisher_id,account_id))
        accounts[publisher] = account_id
    for card, ownership in cards:
        loan = store.active_loan(card) if card in projected else None
        if card in projected:
            assert loan and ownership == "desktop"
            publisher = loan["publisher_id"]
            if publisher not in accounts:
                accounts[publisher] = new_uuid()
                store.db.execute("INSERT INTO main.d20_accounts VALUES(?,?,?)",
                                 (publisher, bindings[("publishers",publisher)], accounts[publisher]))
        store.db.execute("INSERT INTO main.d20_cards VALUES(?,?,?,?,?,?,?)",
                         (card, new_uuid(), ownership, 1, int(loan is not None),
                          bindings[("loans",loan["id"])] if loan else None,
                          accounts[loan["publisher_id"]] if loan else None))
    if ib_addresses:
        from desktop_ib_sync import TABLES
        assert ib_front is not None
        store.db.executescript("".join(TABLES.values()))
        store.db.executemany("INSERT INTO d66_ib_addresses VALUES(?,?,?,?)",ib_addresses)
    for local_card, address_id, ib_date in ib_entries:
        # Seed explicitly approved synthetic read examples before sealing
        # the initial Desktop state. Do not write to a provisioned fixture.
        assert any(row[:2] == (local_card,address_id) for row in ib_addresses)
        card_id, = store.db.execute("SELECT card_id FROM main.d20_cards WHERE local_id=?",
                                    (local_card,)).fetchone()
        store.db.execute("INSERT INTO main.d66_ib_entries VALUES(?,?,1,?,?,NULL,0)",
                         (new_uuid(),card_id,ib_date,address_id))
    first = initial_state(store.db, *(identity if identity is not None else
                                      (new_uuid() for _ in range(4))),contract_version=contract_version)
    store.db.execute("INSERT INTO main.d20_state VALUES(1,?)", (canonical(first).decode(),))
    store.db.commit()
    durable_replace(guard_path(store.root), {"status": "committed", "state": first})


def open_fixture(root, *, contract_version='1.0.0', fixture_marker=None):
    assert contract_version in ('1.0.0','2.0.0')
    return Store(root, _d20_test_contracts=CONTRACTS if contract_version == '1.0.0' else CONTRACTS.with_name('v2'),
                 _d20_fixture_marker=fixture_marker)


