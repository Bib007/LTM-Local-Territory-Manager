"""Disposable D01 server, accounts and settings; no production data."""
import json, os, signal, sys, tempfile
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[2]/'distrikt/app'))
from server import Server
from store import Store

with tempfile.TemporaryDirectory(prefix='ltm-d01-') as root:
    store=Store(root)
    store.mutate('settings.save',{'split_visit_limit':73})
    store.mutate('card.save',{'number':'F101','name':'Fiktivt kort','temporary':True})
    store.mutate('setup.onboarding.save',{'answers':{'mode':'desk','boundary':'later','cards':'numbers','ib':'later'},'tour_completed':True})
    server=Server(('127.0.0.1',0),store,access_host='127.0.0.1' if os.environ.get('DISTRIKT_HOME_ASSISTANT')=='1' else None,password='Fiktiv-LAN-password-123')
    if sys.argv[1:] == ['--no-release-feed']:
        # A dashboard test exercises the real same-origin route but must
        # not poll GitHub's release feed while its browser is reloading.
        server.update_checker.check=lambda:None
    accounts=server.accounts
    accounts.bootstrap('Fiktiv admin','Fiktiv-password-123')
    admin=accounts.login('Fiktiv admin','Fiktiv-password-123','admin')
    from browser_state import returning_admin
    returning_admin(server, admin)
    role=accounts.save_role(admin,'Kun forbindelser',['connections.manage'])
    accounts.save_user(admin,'Fiktiv begrænset',[role],password='Fiktiv-password-456')
    restricted=accounts.login('Fiktiv begrænset','Fiktiv-password-456','restricted')
    reader_role=accounts.save_role(admin,'Kortlæser',['cards.view','loans.view','geo.view'])
    accounts.save_user(admin,'Fiktiv kortlæser',[reader_role],password='Fiktiv-password-789')
    reader=accounts.login('Fiktiv kortlæser','Fiktiv-password-789','reader')
    cookie=lambda token:{'name':server.profiles.cookie,'value':token,'url':server.origin}
    signal.signal(signal.SIGTERM,lambda *_:sys.exit(0))
    print(json.dumps({'origin':server.origin,'admin':cookie(admin),'restricted':cookie(restricted),'reader':cookie(reader)}),flush=True)
    try:server.serve_forever()
    finally:server.server_close();store.close()
