"""Disposable activity/recap browser server; only fictional records."""
import json
import signal
import sys
import tempfile
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[2]/'distrikt/app'))
from store import Store
import server as app_server

PASSWORD='Fiktiv-password-123'
with tempfile.TemporaryDirectory(prefix='ltm-fictional-activity-') as root:
    # Exercise the upcoming version's news without bumping the actual release.
    app_server.VERSION='1.16.0-beta.9'
    store=Store(root)
    server=app_server.Server(('127.0.0.1',0),store)
    server.update_checker.fetcher=lambda:[]
    server.accounts.bootstrap('Fiktiv admin',PASSWORD)
    admin=server.accounts.login('Fiktiv admin',PASSWORD,'fixture')
    role=server.accounts.save_role(admin,'Fiktiv læser',['activity.recap','cards.view','loans.view'])
    server.accounts.save_user(admin,'Fiktiv læser',[role],password=PASSWORD)
    server.accounts.login('Fiktiv læser',PASSWORD,'fixture')
    server.accounts.save_user(admin,'Fiktiv ny',[role],password=PASSWORD)
    server.accounts.save_user(admin,'Fiktiv overdragelse',[role],password=PASSWORD)
    server.accounts.save_user(admin,'Fiktiv genåbning',[role],password=PASSWORD)
    news_role=server.accounts.save_role(admin,'Fiktiv nyhedslæser',['activity.recap','cards.view','loans.view','publishers.view'])
    server.accounts.save_user(admin,'Fiktiv nyhedslæser',[news_role],password=PASSWORD)
    server.accounts.save_user(admin,'Fiktiv ældre session',[role],password=PASSWORD)
    legacy=server.accounts.login('Fiktiv ældre session',PASSWORD,'fixture')
    # Model a missing interval on an already authenticated fictional session.
    # Production no longer accepts a persistent cookie from before the upgrade.
    server.accounts.sessions[legacy].pop('login_window',None)
    card=store.mutate('card.save',{'number':'F101','name':'Fiktivt kort','temporary':True})['id']
    person=store.mutate('publisher.save',{'name':'Fiktiv Person'})['id']
    store.mutate('loan.issue',{'card_id':card,'publisher_id':person,'date':store.state()['today'],'initial':True})
    store.mutate('note.save',{'text':'Fiktiv offentlig opgave','task':True})
    store.mutate('ib.save',{'card_id':card,'road':'Fiktiv hemmelig vej','number':'88','date':store.state()['today']})
    def stop(*args):raise SystemExit(0)
    signal.signal(signal.SIGTERM,stop)
    print(json.dumps({'origin':server.origin,'card':card,'legacy_cookie':{'name':server.profiles.cookie,'value':legacy}}),flush=True)
    try:server.serve_forever()
    finally:server.server_close();store.close()
