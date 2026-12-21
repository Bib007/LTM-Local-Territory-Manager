"""Ephemeral real LTM server with fictional cards and roles."""
import json
import signal
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'distrikt/app'))
from server import Server
from store import Store

with tempfile.TemporaryDirectory(prefix='ltm-fictional-d04-') as root:
    store = Store(root)
    north = store.mutate('area.save', {'name': 'Fiktivt område Nord'})['id']
    south = store.mutate('area.save', {'name': 'Fiktivt område Syd'})['id']
    ids = []
    for number, area, kind, offset in [('F101', north, 'Land', 0), ('F102', south, 'By', .02), ('F103', north, 'Land', .04),
                                        ('F104', north, 'Land', .06), ('F105', north, 'Land', .08)]:
        card = store.mutate('card.save', {'number': number, 'name': 'Fiktivt distrikt',
                                          'temporary': number in ('F101', 'F102'), 'planned': number == 'F105', 'area_id': area, 'kind': kind,
                                          'addresses': [{'road': 'Fiktivvej', 'numbers': '1', 'count': 1}]})['id']
        with store.transaction():
            store.put('cards', {**store.require('cards', card),
                                'geo_polygon': [[10+offset, 55], [10.01+offset, 55], [10+offset, 55.01]]})
        ids.append(card)
    store.mutate('folder.set', {'ids': [ids[2]], 'in_folder': True})
    publisher = store.mutate('publisher.save', {'name': 'Fiktiv forkynder'})['id']
    store.mutate('loan.issue', {'card_id': ids[3], 'publisher_id': publisher,
                               'date': store.state()['today'], 'initial': True})
    store.mutate('setup.onboarding.save', {'answers': {'mode': 'desk', 'boundary': 'later',
                 'cards': 'numbers', 'ib': 'later'}, 'tour_completed': True})
    server = Server(('127.0.0.1', 0), store)
    accounts = server.accounts
    accounts.bootstrap('Fiktiv administrator', 'Fictional-password-123')
    admin = accounts.login('Fiktiv administrator', 'Fictional-password-123', 'd04-admin')
    from browser_state import returning_admin
    returning_admin(server, admin)
    def reader(name, rights, *, desk_only=False):
        role = accounts.save_role(admin, name, rights, desk_only=desk_only)
        accounts.save_user(admin, name, [role], password='Fictional-password-456')
        return accounts.login(name, 'Fictional-password-456', name)
    def cookie(value):
        return {'name': server.profiles.cookie, 'value': value, 'url': server.origin}
    def stop(*args):
        raise SystemExit(0)
    signal.signal(signal.SIGTERM, stop)
    print(json.dumps({'origin': server.origin, 'north': north, 'ids': ids, 'admin': cookie(admin),
                      'reader': cookie(reader('Fiktiv kortlæser', ['cards.view', 'geo.view', 'loans.view'])),
                      'mapOnly': cookie(reader('Fiktiv kortlæser uden udlån', ['cards.view', 'geo.view'])),
                      'listOnly': cookie(reader('Fiktiv listelæser', ['cards.view'])),
                      'desk': cookie(reader('Fiktiv vagtkonto', ['cards.view', 'loans.view'], desk_only=True))}), flush=True)
    try:
        server.serve_forever()
    finally:
        server.server_close()
        store.close()
