#!/usr/bin/env python3
"""Local desktop or authenticated private LAN server. Only approved PNGs leave it."""
import argparse
import hashlib
from html import escape as escape_html
import io
import json
import os
import re
import secrets
import hmac
import signal
import shutil
import tempfile
import subprocess
import sys
import threading
import time
import urllib.request
import webbrowser
import ipaddress
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from socketserver import TCPServer
from pathlib import Path
from resource_paths import app_dir, desktop_build_id
from urllib.parse import parse_qs, urlsplit
from store import Store
from pdf_export import s13_pdf
from readable_export import ReadableExport
from geodata import Downloads
from access import Access, LOGIN, private_client, write_private
from portable import Restores, write_snapshot, archive_limit_error, MAX_ARCHIVE, checked_safety_archive, require_store_archive_access
from sharing import Publications
from address_source import Datafordeler
from address_schedule import AddressSchedule
from setup_jobs import SetupJobs
from photo_ocr import PhotoOCR
from ui_errors import UIError,error_payload
from profile_accounts import ProfileAccounts
from profile_routes import ProfileRoutes,ProfileRuntime,PortalInvitationQueue,PortalInvitationQueueBusy,profile_error
from runtime_status import RuntimeStatus
from runtime_probe import http_probe
from update_notice import UpdateChecker
from connection_backup import export as export_connections,restore as restore_connections

APP=app_dir()
VERSION='2.0.0-beta.16'
# Preview installers can share a version number. Do not reuse an older
# server after any shipped application-code or UI change.
IMPORT_BUILD=desktop_build_id(APP) if '-beta.' in VERSION else None
DEFAULT_DATA=(Path.home()/'Library'/'Application Support'/'Distrikt' if sys.platform=='darwin' else Path(os.environ.get('LOCALAPPDATA',str(Path.home()/'.local'/'share')))/'Distrikt')

if '-beta.' in VERSION:DEFAULT_DATA=DEFAULT_DATA.with_name('Distrikt-beta')

class Server(ThreadingHTTPServer):
    daemon_threads=True
    def server_close(self):
        if hasattr(self,'runtime_status'):self.runtime_status.close()
        if hasattr(self,'photo_ocr'):self.photo_ocr.close()
        if hasattr(self,'readable'):
            with self.readable.lock:self.readable.clear()
        super().server_close()
    def server_bind(self):
        # All listeners bind an explicit IP. Reverse DNS is unnecessary and can
        # delay local startup on macOS/offline networks. Keep the bound address.
        TCPServer.server_bind(self)
        self.server_name,self.server_port=self.socket.getsockname()[:2]
    def __init__(self, address, store, access_host=None, password=None, *, portal_transport_probe=None, fictional_haos_sync=None):
        super().__init__(address,Handler)
        self.store=store
        self.portal_transport_probe=portal_transport_probe  # OS-local composition, never request data.
        self.portal_probe_lock=threading.Lock()
        self.portal_invitation_queue=PortalInvitationQueue()
        self.portal_last_probe=None  # Local display only. Never evidence of pairing.
        self.haos_deployment_state=None  # Installed only by the HAOS beta launcher.
        self.haos_pairing_state=None
        self.haos_pairing_fingerprint=None
        self.haos_stage_first_pairing=None
        self.haos_first_pairing_reviewed=None
        self.haos_first_pairing_witness=None
        self.haos_first_pairing_witness_ready=None
        self.haos_transport_at_startup=None
        self.haos_data_version_at_startup=None
        self.haos_invitation_at_startup=None
        self.haos_card_connection_probe=None
        self.haos_account_connection_probe=None
        self.haos_card_startup=None
        self.haos_card_startup_reason=None
        self.haos_publisher_preview=None
        self.haos_publisher_confirm=None
        self.haos_publisher_confirm_queued=None
        self.haos_publisher_access=None
        self.haos_card_plan_save=None
        self.haos_card_plan_ids=None
        self.haos_card_offer_preview=None
        self.haos_card_offer_issue=None
        self.haos_card_offer_available=None
        self.haos_directory_publish=None
        self.haos_directory_review=None
        self.haos_fictional_ib_review=None
        self.haos_directory_available=None
        self.fictional_haos_sync=fictional_haos_sync  # Installed only by an explicitly provisioned HAOS beta.
        self.readable=ReadableExport(store)
        self.setup_jobs=SetupJobs(store)
        self.photo_ocr=PhotoOCR()
        self.beta=os.environ.get('LTM_CHANNEL')=='beta'
        # Public, opaque cache scope; never embed congregation data or a credential.
        self.brand_scope=''
        scope_path=Path(store.root)/('brand-scope-beta.json' if self.beta else 'brand-scope-stable.json')
        try:
            try: scope=json.loads(scope_path.read_text(encoding='utf-8'))
            except FileNotFoundError:
                scope=secrets.token_hex(16)
                write_private(scope_path,scope)
            if isinstance(scope,str) and len(scope)==32 and all(c in '0123456789abcdef' for c in scope):
                self.brand_scope=scope
        except (OSError,ValueError):pass
        self.address_source=Datafordeler(store.root)
        self.downloads=Downloads(store,self.address_source)
        self.token=secrets.token_urlsafe(32)
        self.accounts=ProfileAccounts(store.root,allow_remembered=False)
        self.profiles=ProfileRuntime(self,self.accounts)
        # A listener bound to one LAN interface cannot be reached through loopback.
        self.origin='http://%s:%s'%('127.0.0.1' if self.server_name=='0.0.0.0' else self.server_name,self.server_port)
        self.access=Access(store.root,password,allow_remembered=False) if access_host else None
        self.hosts={'127.0.0.1:%s'%self.server_port}
        self.public_url=self.origin
        if access_host:
            parsed=urlsplit('http://'+access_host)
            if parsed.username or parsed.password or parsed.path or parsed.query or parsed.fragment or not parsed.hostname or parsed.port:
                raise ValueError('Angiv kun HA-maskinens lokale IP-adresse eller værtsnavn, uden port eller http://.')
            host=parsed.hostname.lower()
            if not all(c.isalnum() or c in '.-' for c in host):raise ValueError('Ugyldigt lokalt værtsnavn.')
            try:
                ip=ipaddress.ip_address(host)
                if not private_client(str(ip)):raise ValueError('Brug en privat lokal IP-adresse.')
            except ValueError:
                if not host.endswith('.local'):raise ValueError('Brug en privat IP-adresse eller et .local-værtsnavn.')
            self.hosts.add('%s:%s'%(host,self.server_port))
            self.public_url='http://%s:%s'%(host,self.server_port)
        self.restores=Restores(store,VERSION)
        # Publications runs a normal write transaction at startup. The
        # paired fixture must not start that feature or touch its journal.
        self.sharing=None if fictional_haos_sync is not None else Publications(store)
        self.address_schedule=AddressSchedule(store,self.downloads,available=os.environ.get('DISTRIKT_HOME_ASSISTANT')=='1')
        self.runtime_probe_key=secrets.token_urlsafe(32)
        self.runtime_status=RuntimeStatus(self.address_schedule,VERSION,self.beta,
            probe=lambda:http_probe(self.origin,self.runtime_probe_key),task_status=self.runtime_task_status)
        self.update_checker=UpdateChecker(VERSION,home_assistant=os.environ.get('DISTRIKT_HOME_ASSISTANT')=='1',server_mode=bool(access_host))

    def runtime_task_status(self):
        # Witness progress through BOTH application locks in the sampler worker.
        # Release Accounts before reading Store: monitoring must not hold one
        # application lock while waiting for another. Delivery takes neither.
        with self.accounts.lock:pass
        with self.store.lock:return self.address_schedule.status()

    def app_state(self,profile_token=None):
        """The same local overview for page reads and confirmed write responses."""
        with self.accounts.lock,self.store.lock:
            result=self.store.state()
            result.update(version=VERSION,beta=self.beta,public_maps=self.sharing.front_links() if self.sharing is not None else [],address_task=self.address_schedule.status())
            result['runtime_status']=self.runtime_status.status()
            if self.haos_deployment_state is not None:
                result['haos_deployment_state']=self.haos_deployment_state()
            if self.haos_pairing_state is not None:
                result['haos_pairing_state']=self.haos_pairing_state
            if self.haos_transport_at_startup is not None:
                result['haos_transport_at_startup']=self.haos_transport_at_startup
            if self.haos_data_version_at_startup is not None:
                result['haos_data_version_at_startup']=self.haos_data_version_at_startup
            if self.fictional_haos_sync is not None:
                result['fictional_haos_sync']=self.fictional_haos_sync.public_status()
            from offline_basemap import status as offline_status
            result['offline_basemap']=offline_status(self.store.root,(self.store.main_boundary() or {}).get('points',[]))
            if self.profiles.enabled:
                if profile_token is None:raise PermissionError('Profile session required')
                scoped=self.profiles.state(profile_token,result)
                from desk_schedule import cover_view,view
                with self.accounts.authorized_session(profile_token) as user:
                    scoped['desk_schedule']=view(self.store,self.accounts,user)
                    scoped['desk_cover']=cover_view(self.store,self.accounts,user)
                    setup = scoped.get('settings',{}).get('portal_setup') or {}
                    if (setup.get('state') == 'setup'
                            and callable(getattr(self,'haos_invite_mail_settings',None))
                            and not user['desk_only']):
                        from haos_publisher_selection import RIGHTS, _reviewed_fictional_workspace
                        if RIGHTS <= user['permissions'] and _reviewed_fictional_workspace(self.store):
                            setup['can_manage_invite_mail'] = True
                    if (setup.get('state') == 'setup'
                            and callable(getattr(self,'haos_origin_admin',None))
                            and not user['desk_only']):
                        from haos_publisher_selection import RIGHTS, _reviewed_fictional_workspace
                        if RIGHTS <= user['permissions'] and _reviewed_fictional_workspace(self.store):
                            setup['can_manage_origin'] = True
                            if self.haos_pairing_state == 'paired':
                                from portal.haos_deployment import BETA_ORIGIN
                                setup['provisioned_origin'] = BETA_ORIGIN
                    if (setup.get('state') == 'setup'
                            and (self.haos_pairing_state == 'setup'
                                 or self.haos_pairing_state == 'unconfirmed' and callable(self.haos_stage_first_pairing))
                            and callable(self.haos_pairing_fingerprint) and not user['desk_only']
                            and {'settings.manage','users.manage','roles.manage'} <= user['permissions']):
                        fingerprint = self.haos_pairing_fingerprint()
                        if fingerprint is not None:
                            setup['desktop_setup_fingerprint'] = fingerprint
                            witness_ready = False
                            if callable(self.haos_first_pairing_witness) and callable(self.haos_first_pairing_witness_ready):
                                witness_ready = self.haos_first_pairing_witness_ready() is True
                                setup['can_stage_first_pairing_witness'] = True
                                setup['first_pairing_witness_ready'] = witness_ready
                            if callable(self.haos_stage_first_pairing) and (
                                    not callable(self.haos_first_pairing_witness) or witness_ready):
                                setup['can_stage_first_pairing'] = True
                                if callable(self.haos_first_pairing_reviewed):
                                    setup['first_pairing_reviewed'] = self.haos_first_pairing_reviewed() is True
                    required={'cards.view','loans.view','loans.issue','settings.manage','users.manage','roles.manage'}
                    if self.haos_invitation_at_startup is not None and not user['desk_only'] and required <= user['permissions']:
                        scoped['haos_invitation_at_startup']=self.haos_invitation_at_startup
                    if self.haos_card_startup is not None and not user['desk_only'] and required <= user['permissions']:
                        scoped['haos_card_startup']=self.haos_card_startup
                        if self.haos_card_startup == 'unverified' and self.haos_card_startup_reason is not None:
                            scoped['haos_card_startup_reason']=self.haos_card_startup_reason
                    if (self.store._desktop_outbox is not None
                            and not user['desk_only'] and required <= user['permissions']):
                        statuses=self.store._desktop_outbox.targeted_delivery_status()
                        visible={card['id'] for card in scoped.get('cards', [])}
                        if statuses.keys() & visible:
                            scoped['portal_card_delivery']={key:value for key,value in statuses.items() if key in visible}
                return scoped
            from workflow_store import task_visible
            result['notes']=[note for note in result['notes'] if task_visible(note)]
            from profile_features import summaries
            result['dashboard_summary']=summaries(result)
            result['report_summary']=summaries(result,exclude_planned=True)
            result['boundary_report']=self.store.boundary_report()
            from desk_schedule import view
            result['desk_schedule']=view(self.store,self.accounts,None)
            result['profiles_available']=True
            return result

class Handler(ProfileRoutes,BaseHTTPRequestHandler):
    def log_message(self,*args):
        # Names, addresses and history must not appear in logs.
        pass
    def send(self,data,kind='application/json',status=200,headers=None,*,size=None):
        stream=size is not None
        if not stream and not isinstance(data,bytes):data=json.dumps(data,ensure_ascii=False).encode('utf8')
        headers=dict(headers or {})
        if not stream and len(data)>16384 and any(v.strip().split(';')[0]=='gzip' and not __import__('re').search(r'q=0(?:\.0*)?\s*$',v) for v in self.headers.get('Accept-Encoding','').split(',')):
            data=__import__('gzip').compress(data,compresslevel=4);headers['Content-Encoding']='gzip';headers['Vary']='Accept-Encoding'
        self.send_response(status)
        self.send_header('Content-Type',kind+('; charset=utf-8' if kind in ('text/html','text/css','text/javascript','application/json') else ''))
        self.send_header('Content-Length',str(size if stream else len(data)))
        self.send_header('Cache-Control','no-store')
        if getattr(self,'profile_user',None):self.send_header('X-LTM-Authorization',str(getattr(self,'preview_authorization',self.server.accounts.generation)))
        for key,value in (headers or {}).items():self.send_header(key,value)
        self.send_header('X-Content-Type-Options','nosniff')
        self.send_header('Referrer-Policy','strict-origin-when-cross-origin')
        self.send_header('Content-Security-Policy',"default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data: blob: https://tile.openstreetmap.org; connect-src 'self'; font-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'")
        self.end_headers()
        if stream:shutil.copyfileobj(data,self.wfile,1024*1024)
        else:self.wfile.write(data)
    def archive_response(self,filename,generate):
        archive=tempfile.TemporaryFile()
        try:
            generate(archive)
            size=archive.tell()
            archive.seek(0)
        except BaseException:
            archive.close()
            raise
        self.pending_archive=archive,filename,size

    def send_pending_archive(self):
        response=getattr(self,'pending_archive',None)
        if response:
            self.pending_archive=None
            archive,filename,size=response
            with archive:
                try:self.send(archive,'application/zip',headers={'Content-Disposition':f'attachment; filename="{filename}"'},size=size)
                except (BrokenPipeError,ConnectionResetError,TimeoutError):pass

    def allowed(self,token=False,public=False):
        host=self.headers.get('Host','').lower()
        if host not in self.server.hosts:
            self.send({'error':'Ukendt lokal vært. Brug den konfigurerede lokale adresse.'},status=403);return False
        origin=self.headers.get('Origin')
        if origin and origin!='http://'+host:
            self.send({'error':'Kun den lokale app har adgang.'},status=403);return False
        if self.server.access:
            if not private_client(self.client_address[0]):
                self.send({'error':'Kun hjemmenetværk og VPN har adgang.'},status=403);return False
            if not public and not (self.server.profiles.valid(self.headers.get('Cookie')) if self.server.profiles.enabled else self.server.access.valid(self.headers.get('Cookie'))):
                self.send({'error':'Log ind igen på den lokale adresse.'},status=401);return False
        if self.server.profiles.enabled and not public and not self.server.profiles.valid(self.headers.get('Cookie')):
            self.send({'error':'Log ind igen på den lokale adresse.'},status=401);return False
        expected=self.server.profiles.csrf(self.profile_token()) if self.server.profiles.enabled else self.server.token
        if token and self.headers.get('X-Distrikt-Token')!=expected:
            self.send({'error':'Genindlæs appen, og prøv igen.'},status=403);return False
        return True
    def do_GET(self):
        path=urlsplit(self.path).path
        # Public, read-only liveness checks must not wait behind an expensive
        # profile write or state snapshot. Preserve the usual host/LAN checks.
        if path=='/api/ping':
            if self.allowed(public=True):
                try:self.send({'app':'Distrikt','version':VERSION,**({'import_build':IMPORT_BUILD} if IMPORT_BUILD else {})})
                except (BrokenPipeError,ConnectionResetError,TimeoutError):pass
            return
        # This machine-only route must precede profile_scope (accounts lock).
        # It never waits for Store/accounts, reads data, or permits mutations.
        if path=='/api/runtime/probe':
            return self.runtime_probe()
        with self.profile_scope() as permitted:
            if permitted:self._get()
        self.send_pending_archive()
    def runtime_probe(self):
        if (self.client_address[0]!='127.0.0.1'
                or self.headers.get('Host','').lower() not in self.server.hosts
                or self.headers.get('Origin')
                or not hmac.compare_digest(self.headers.get('X-LTM-Probe-Key','').encode('utf8'),self.server.runtime_probe_key.encode())):
            return self.send({'error':'Adgang afvist.'},status=403)
        challenge=self.headers.get('X-LTM-Probe-Challenge','')
        if len(challenge)!=32 or any(c not in '0123456789abcdef' for c in challenge):
            return self.send({'error':'Ugyldig prøve.'},status=400)
        acquired=[]
        try:
            for lock in (self.server.accounts.lock,self.server.store.lock):
                if not lock.acquire(blocking=False):break
                acquired.append(lock)
            status='ok' if len(acquired)==2 else 'busy'
        finally:
            for lock in reversed(acquired):lock.release()
        try:self.send({'status':status,'challenge':challenge})
        except (BrokenPipeError,ConnectionResetError,TimeoutError):pass

    def _get(self):
        parsed=urlsplit(self.path);path=parsed.path;q=parse_qs(parsed.query)
        public=path in ('/','/login.js','/style.css','/theme.js','/theme.css','/brand-mark.svg','/brand-logo.svg','/brand-logo-light.svg','/apple-touch-icon.png','/api/ping')
        if not self.allowed(public=public):return
        if (self.server.fictional_haos_sync is not None and path.startswith('/api/')
                and path not in ('/api/state','/api/geo','/api/map','/api/update-check')):
            return self.send({'error':'Handlingen er ikke tilgængelig i den fiktive prøve.'},status=403)
        try:
            if self.profile_get(path):return
            if path=='/offline-map-tile.svg':
                from offline_tiles import local_tile
                try:
                    z,x,y=(int(q.get(k,[''])[0]) for k in ('z','x','y'))
                    tile=local_tile(self.server.store.root,z,x,y)
                except (ValueError,OSError,OverflowError):tile=None
                if tile is None:
                    tile=b'<svg xmlns="http://www.w3.org/2000/svg" width="256" height="256"><rect width="256" height="256" fill="#e9e9e9"/><path d="M0 0L256 256M-128 0L128 256M128 0L384 256" stroke="#d4d4d4"/><text x="128" y="128" text-anchor="middle" font-family="sans-serif" font-size="11" fill="#777">No local coverage</text></svg>'
                return self.send(tile,'image/svg+xml')
            if path=='/api/photo/status':return self.send(self.server.photo_ocr.available())
            if path=='/api/photo/job':return self.send(self.server.photo_ocr.status(q.get('id',[''])[0]))
            if path=='/api/ping':return self.send({'app':'Distrikt','version':VERSION})
            if path=='/':
                profile=self.server.profiles.enabled
                valid=self.server.profiles.valid(self.headers.get('Cookie')) if profile else not self.server.access or self.server.access.valid(self.headers.get('Cookie'))
                if not valid:
                    login=LOGIN.replace("__BRAND_SCOPE__",self.server.brand_scope)
                    if profile:login=login.replace('<label for="loginPassword"', '<label for="loginName" data-ui="Brugernavn">Brugernavn</label><input id="loginName" name="name" autocomplete="username" maxlength="100" required><label for="loginPassword"')
                    return self.send(login.encode(),'text/html')
                html=(APP/'index.html').read_text().replace('__BRAND_SCOPE__',self.server.brand_scope).replace('__TOKEN__',self.server.profiles.csrf(self.profile_token()) if profile else self.server.token)
                # The installation label is available to authenticated users
                # only. This does not grant access to any other settings.
                name=''
                try:
                    if profile:
                        with self.server.accounts.authorized_session(self.profile_token()),self.server.store.lock:
                            name=(self.server.store.get('settings','config') or {}).get('congregation','')
                    else:
                        with self.server.store.lock:
                            name=(self.server.store.get('settings','config') or {}).get('congregation','')
                except PermissionError:pass
                brand_label=escape_html(name.strip() if isinstance(name,str) else '',quote=True)
                html=html.replace('__AUTHORIZED_BRAND__',brand_label)
                if brand_label:
                    html=html.replace('<p id="initialDataCongregation" hidden></p>',
                                      '<p id="initialDataCongregation">'+brand_label+'</p>')
                if self.server.beta and '<b>LTM</b>' in html:html=html.replace('<b>LTM</b>','<b>LTM Beta</b>').replace('<body>','<body class="betaChannel">')
                if self.server.access or profile:html=html.replace('<button class="stop" data-action="stop" data-ui="Luk den lokale app">Luk den lokale app</button>','<button class="stop" data-action="logout" data-ui="Log ud">Log ud</button>')
                return self.send(html.encode(),'text/html')
            if path in ('/profile-backup-ui.js','/profile-review-ui.js','/profiles-ui.js','/profile-guide.js','/profiles-ui.css','/theme.js','/theme.css','/updates.css','/updates.js','/app.js','/overdue-loans.js','/usage-stats.js','/front-label-ui.js','/i18n.js','/welcome.js','/onboarding.js','/column-import-ui.js','/card-import-ui.js','/territory-helper-ui.js','/publisher-import-ui.js','/photo-import-ui.js','/history-import-ui.js','/history-grid.js','/history-grid.css','/workspace.js','/activity-view.js','/release-news.js','/ktm-report-ui.js','/split-suggestions.js','/setup-ui.js','/overview-map.js','/login.js','/transfer-ui.js','/readable-export-ui.js','/connection-backup-ui.js','/address-source-ui.js','/share-ui.js','/desk-schedule-ui.js','/navigation.js','/ib-ui.js','/basemaps.js','/geo.js','/street-suggestions.js','/road-search.js','/publisher-search.js','/map-export.js','/s12-layout.js','/printing.js','/admin.js','/territory-numbering-ui.js','/district-map.js','/main-boundary.js','/boundary-import.js','/s13-template.js','/report-print.js','/report-map.js','/style.css','/workspace.css'):
                return self.send((APP/path[1:]).read_bytes(),'text/javascript' if path.endswith('.js') else 'text/css')
            if path in ('/vendor/leaflet.js','/vendor/leaflet.css','/vendor/connection-crypto.js'):
                return self.send((APP/path[1:]).read_bytes(),'text/javascript' if path.endswith('.js') else 'text/css')
            if path in ('/brand-mark.svg','/brand-logo.svg','/brand-logo-light.svg'):return self.send((APP/path[1:]).read_bytes(),'image/svg+xml')
            # Only bundled, fictional release-news screenshots. Never serve a
            # path into the installation data directory.
            if re.fullmatch(r'/recap-news/[a-z0-9-]+\.png',path):
                image=APP/path[1:]
                if image.is_file() and not image.is_symlink():return self.send(image.read_bytes(),'image/png')
            if path=='/territory-helper-icon.webp':return self.send((APP/path[1:]).read_bytes(),'image/webp')
            if path=='/apple-touch-icon.png':return self.send((APP/'apple-touch-icon.png').read_bytes(),'image/png')
            if path=='/s12-template-en.png':return self.send((APP.parent/'templates'/'S-12-E-source.png').read_bytes(),'image/png')
            if path=='/s13-background-en.jpg':return self.send((APP.parent/'templates'/'S-13-E-background.jpg').read_bytes(),'image/jpeg')
            if path in ('/forms/S-12-en.pdf','/forms/S-13-en.pdf'):return self.send((APP.parent/'templates'/('S-12-E.pdf' if 'S-12' in path else 'S-13-E.pdf')).read_bytes(),'application/pdf')
            if path=='/s12-template.png':return self.send((APP.parent/'templates'/'S-12-source.png').read_bytes(),'image/png')
            if path=='/s13-background.jpg':return self.send((APP.parent/'templates'/'S-13-background.jpg').read_bytes(),'image/jpeg')
            if path=='/task-image.png':
                from task_images import read_image
                from workflow_store import task_visible
                task_id=q.get('task',[''])[0]
                with self.server.store.lock:
                    note=self.server.store.get('notes',task_id)
                    image=read_image(self.server.store,task_id,q.get('id',[''])[0]) if task_visible(note,(self.profile_user or {}).get('id')) else None
                if image is None:return self.send({'error':'Opgavebilledet findes ikke.'},status=404)
                return self.send(image,'image/png',headers={'Cross-Origin-Resource-Policy':'same-origin'})
            if path=='/card-qr.svg':
                if self.server.sharing is None:
                    return self.send({'error':'Handlingen er ikke tilgængelig i den fiktive prøve.'},status=403)
                return self.send(self.server.sharing.qr(q.get('card_id',[''])[0],require_current=True),'image/svg+xml')
            if path.startswith('/api/') and not self.allowed(token=True):return
            if path=='/api/setup/history-template.xlsx':
                from history_xlsx import template_xlsx
                return self.send(template_xlsx(),'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',headers={'Content-Disposition':'attachment; filename=LTM-historik-5-perioder.xlsx'})
            if path=='/api/setup/card-template.xlsx':
                return self.send((APP/'kort-import-skabelon.xlsx').read_bytes(),'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',headers={'Content-Disposition':'attachment; filename=LTM-kort-import-skabelon.xlsx'})
            if path=='/api/setup/card-template.csv':
                from card_import import template_csv
                return self.send(template_csv(),'text/csv',headers={'Content-Disposition':'attachment; filename=LTM-kort-import-skabelon.csv'})
            if path in ('/api/setup/publisher-template.csv','/api/setup/publisher-template.xlsx'):
                from publisher_import import template_csv,template_xlsx
                xlsx=path.endswith('.xlsx')
                return self.send(template_xlsx() if xlsx else template_csv(),'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet' if xlsx else 'text/csv',headers={'Content-Disposition':'attachment; filename=Forkynder-import-skabelon.'+('xlsx' if xlsx else 'csv')})
            if path=='/api/setup/ib-template.csv':
                from setup_store import ib_template
                return self.send(ib_template(),'text/csv',headers={'Content-Disposition':'attachment; filename=IB-import-skabelon.csv'})
            if path=='/api/setup/ib-template.xlsx':
                from ib_import import template_xlsx
                return self.send(template_xlsx(),'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',headers={'Content-Disposition':'attachment; filename=IB-import-skabelon.xlsx'})
            if path=='/api/geo':return self.send(self.server.store.geo_state())
            if path=='/api/setup/job':raise UIError('Automatisk kortinddeling er sat på pause. Brug korteditoren til at oprette kort.')
            if path=='/api/geo/job':return self.send(self.server.downloads.status(q.get('id',[''])[0]))
            if path=='/api/geo/suggest':return self.send(self.server.downloads.suggest(q.get('road',[''])[0],q.get('postcode',[''])[0]))
            if path=='/api/desk-schedule':
                from desk_schedule import view
                with self.server.store.lock:
                    return self.send(view(self.server.store,self.server.accounts,self.profile_user))
            if path=='/api/state':
                if self.server.fictional_haos_sync is None:
                    self.server.store.purge_expired()
                return self.send(self.server.app_state(self.profile_token()))
            if path=='/api/storage':return self.send(self.server.store.storage_info())
            if path=='/api/runtime/status':return self.send(self.server.runtime_status.status())
            if path=='/api/update-check':
                from address_provider import external_data_enabled
                return self.send(self.server.update_checker.check() if external_data_enabled(self.server.store) else None)
            if path=='/api/activity':
                items=self.server.profiles.authors(self.server.store.activity())
                from activity import project
                rights = self.profile_user['permissions'] if self.profile_user else None
                items = [project(item, rights) for item in items]
                return self.send({'items':items})
            if path=='/api/usage-statistics':
                from usage_stats import summarize
                result=summarize(self.server.store.activity(limit=None))
                result['users']=self.server.profiles.authors(result['users'])
                return self.send(result)
            if path=='/api/map':
                with self.server.store.lock:
                    m=self.server.store.get('maps','background')
                return self.send(m or {})
            if path=='/api/export/s13':
                year=int(q.get('year',['0'])[0])
                if not 2000<=year<=2200:raise ValueError('Ugyldigt tjenesteår.')
                report=self.server.store.state()
                if callable(getattr(self.server.store,'_haos_portal_report_state',None)):
                    from haos_normal_desktop_issue import portal_report_rows
                    digital=portal_report_rows(self.server.store,report)
                    for key in ('loans','completions'):
                        report[key]=report[key]+digital[key]
                return self.send(s13_pdf(report,year,q.get('language',['da'])[0]),'application/pdf')
            if path=='/api/export/backup':return self.archive_response('Distrikt-sikkerhedskopi.zip',lambda out:write_snapshot(self.server.store,VERSION,out,browser=True,actor_id=(self.profile_user or {}).get('id')))
            if path=='/api/address-source/status':return self.send(self.server.address_source.status())
            if path=='/api/connections/backup':return self.send(export_connections(self.server),headers={'Cache-Control':'no-store'})
            if path=='/api/connections/drive':
                status=self.server.sharing.status()
                return self.send({key:status.get(key) for key in ('connected','account')})
            if path=='/api/share/status':
                status=self.server.sharing.status()
                if self.server.profiles.enabled and 'connections.manage' not in self.profile_user['permissions']:status.pop('account',None)
                return self.send(status)
            if path=='/api/share/qr':return self.send(self.server.sharing.qr(q.get('card_id',[''])[0]),'image/svg+xml')
            if path=='/api/restore/safety':
                name=q.get('name',[''])[0]
                if not name.startswith(('foer-import-','foer-beta-nulstilling-')) or Path(name).name!=name or not name.endswith('.zip'):raise ValueError('Ukendt sikkerhedskopi.')
                return self.send(checked_safety_archive(self.server.store.root/'backups'/name,(self.profile_user or {}).get('id')),'application/zip')
            if path=='/api/data-info':return self.send({'path':str(self.server.store.root),'cutoff':self.server.store.history_cutoff(),'server_mode':bool(self.server.access),'address':self.server.public_url})
            return self.send({'error':'Siden findes ikke.'},status=404)
        except PermissionError:self.send({'error':'Du har ikke rettighed til denne handling.'},status=403)
        except (ValueError,KeyError,TypeError) as e:self.send(error_payload(profile_error(e)),status=400)
        except Exception:self.send({'error':'Lokal læsefejl. Data er ikke sendt nogen steder.'},status=500)
    def do_POST(self):
        # Never hold global account authority while waiting on a caller's body.
        if not self.allowed(public=True):return
        restore=self.path=='/api/restore/preview'
        if restore and not self.allowed(token=True):return
        upload=None
        try:
            try:
                length=int(self.headers.get('Content-Length',0))
                limit=4095 if self.path=='/api/login' else MAX_ARCHIVE if restore else 16000000
                if not 0<length<=limit:
                    if restore:return self.send(error_payload(archive_limit_error()),status=413)
                    raise ValueError()
                self.connection.settimeout(15)
                if restore:
                    upload=tempfile.TemporaryFile()
                    remaining=length
                    while remaining:
                        chunk=self.rfile.read(min(1024*1024,remaining))
                        if not chunk:raise ValueError()
                        upload.write(chunk)
                        remaining-=len(chunk)
                    upload.seek(0)
                else:
                    payload=self.rfile.read(length)
                    if len(payload)!=length:raise ValueError()
                    self.rfile=io.BytesIO(payload)
            except (ValueError,OSError):
                self.send({'error':'Forespørgslen blev ikke modtaget fuldt. Ingen ændring er udført.'},status=408);return
            self.geo_preview_work=None
            self.portal_probe_work=None
            self.portal_invitation_work=None
            with self.profile_scope(post=True) as permitted:
                if permitted:self._post(restore_upload=upload)
            if self.geo_preview_work is not None:self.finish_geo_preview()
            if self.portal_probe_work is not None:self.finish_portal_probe()
            if self.portal_invitation_work is not None:self.finish_portal_invitation()
            self.send_pending_archive()
        finally:
            if upload:upload.close()
    def _post(self,restore_upload=None):
        if self.path=='/api/login':
            if not self.allowed(public=True):return
            try:
                if not self.server.access:raise ValueError('Login bruges kun i serverversionen.')
                if self.headers.get('Content-Type','').split(';')[0]!='application/json':raise ValueError('Ugyldigt format.')
                length=int(self.headers.get('Content-Length',0))
                if not 0<length<4096:raise ValueError('Ugyldigt login.')
                data=json.loads(self.rfile.read(length))
                session=self.server.access.login(data.get('password'),self.client_address[0])
                return self.send({'ok':True},headers={'Set-Cookie':self.server.access.cookie_name+'='+session+'; HttpOnly; SameSite=Strict; Path=/; Max-Age=43200'})
            except (ValueError,TypeError,AttributeError):return self.send({'error':'Forkert adgangskode eller for mange forsøg. Vent fem minutter efter gentagne forsøg.'},status=401)
        if not self.allowed(token=True):return
        if self.server.fictional_haos_sync is not None:
            if self.path not in ('/api/portal/fictional-haos-transfer','/api/logout'):
                return self.send({'error':'Den fiktive arbejdsprofil kan kun sende og modtage testkort.'},status=403)
        if self.path=='/api/restore/preview':
            try:
                if self.headers.get('Content-Type')!='application/zip':raise ValueError('Vælg en ZIP-sikkerhedskopi.')
                return self.send(self.server.restores.preview(restore_upload))
            except ValueError as error:return self.send(error_payload(error),status=400)
        if self.headers.get('Content-Type','').split(';')[0]!='application/json':return self.send({'error':'Ugyldigt format.'},status=415)
        try:
            length=int(self.headers.get('Content-Length',0))
            if not 0<length<=16000000:raise ValueError('Forespørgslen er for stor eller tom.')
            data=json.loads(self.rfile.read(length))
            if not isinstance(data,dict):raise ValueError('Ugyldige data.')
            if self.path=='/api/portal/fictional-haos-transfer':
                runtime=self.server.fictional_haos_sync
                if runtime is None or not self.server.access or self.server.profiles.enabled:
                    return self.send({'error':'Den fiktive prøve er ikke aktiv.'},status=404)
                if data.keys()!={'action'} or data['action'] not in ('offer','return'):
                    return self.send({'error':'Ugyldig handling.'},status=400)
                try:
                    state=runtime.run(data['action'])
                except (PermissionError,ValueError,OSError,RuntimeError):
                    return self.send({'error':'Portal bekræftede ikke overførslen. Ingen ny aflevering er bekræftet.'},status=409)
                return self.send({'ok':True,'state':state})
            if self.path=='/api/portal/connection-test':
                return self.prepare_portal_probe(data)
            if self.path=='/api/portal/publisher-group-intent':
                prepare=getattr(self.server,'haos_publisher_group_intent',None)
                if not self.server.profiles.enabled or not self.profile_user or not callable(prepare):
                    raise PermissionError()
                return self.send(prepare(self.profile_token(),data))
            if self.path=='/api/portal/publisher-preview':
                if not self.server.profiles.enabled or not self.profile_user or self.server.haos_publisher_preview is None:
                    raise PermissionError()
                return self.send(self.server.haos_publisher_preview(self.profile_token(), data))
            if self.path=='/api/portal/first-pairing':
                action = data.get("action")
                stage = self.server.haos_stage_first_pairing if action is None else self.server.haos_first_pairing_witness
                user = self.profile_user
                if (not self.server.profiles.enabled or not user or user.get("desk_only")
                        or not {"settings.manage", "users.manage", "roles.manage"} <= user["permissions"]
                        or self.server.haos_pairing_state not in ("setup", "unconfirmed") or not callable(stage)
                        or (self.server.store.get("settings", "config") or {}).get("portal_opt_in") is not True
                        or self.headers.get("Origin") != f"http://127.0.0.1:{self.server.server_port}"):
                    raise PermissionError()
                if action is not None:
                    if type(action) is not str or action not in ("stage_witness", "discard_witness"):
                        raise PermissionError()
                    try:
                        result = stage(action,{key:value for key,value in data.items() if key != "action"})
                    except (OSError, ValueError, TypeError):
                        return self.send({'error':'De private forbindelsesoplysninger blev ikke ændret.'},status=409)
                    if result not in ({"state":"staged"},{"state":"not_staged"}):
                        raise PermissionError()
                    return self.send(result)
                return self.send(stage(data))
            if self.path=='/api/portal/origin-policy':
                admin = getattr(self.server,'haos_origin_admin',None)
                if (not self.server.profiles.enabled or not self.profile_user
                        or self.profile_user.get('desk_only') or not callable(admin)
                        or (self.server.store.get('settings','config') or {}).get('portal_opt_in') is not True):
                    raise PermissionError()
                return self.send(admin(self.profile_token(),data))
            if self.path=='/api/portal/invite-mail-settings':
                admin = getattr(self.server,'haos_invite_mail_settings',None)
                if (not self.server.profiles.enabled or not self.profile_user
                        or self.profile_user.get('desk_only') or not callable(admin)):
                    raise PermissionError()
                if data.get('action')=='configure':
                    # Require the known Desktop loopback origin, not a proxy
                    # header or a credential sent over the usual LAN HTTP UI.
                    if self.headers.get('Origin')!=f'http://127.0.0.1:{self.server.server_port}':
                        raise PermissionError()
                return self.send(admin(self.profile_token(),data))
            if self.path=='/api/portal/publisher-confirm':
                if not self.server.profiles.enabled or not self.profile_user or self.server.haos_publisher_confirm is None:
                    raise PermissionError()
                queue=self.server.haos_publisher_confirm_queued
                from haos_publisher_selection import is_invitation_mail_submit
                if callable(queue) and is_invitation_mail_submit(data):
                    if (type(data["confirmation"]) is not str or len(data["confirmation"])!=32
                            or type(data["recipient"]) is not str or len(data["recipient"])>254
                            or ("activate" in data and data["activate"] is not True)):
                        raise ValueError("Ugyldige data.")
                    self.portal_invitation_work=(self.profile_token(),self.profile_user["id"],queue,data)
                    return
                return self.send(self._commit_portal_invitation(self.server.haos_publisher_confirm,
                                                               self.profile_token(),data))
            if self.path=='/api/portal/publisher-access':
                if not self.server.profiles.enabled or not self.profile_user or self.server.haos_publisher_access is None:
                    raise PermissionError()
                return self.send(self.server.haos_publisher_access(self.profile_token(), data))
            if self.path=='/api/portal/fictional-ib-review':
                review=self.server.haos_fictional_ib_review
                if (not self.server.profiles.enabled or not self.profile_user
                        or self.profile_user.get('desk_only') or not callable(review)):
                    raise PermissionError()
                return self.send(review(self.profile_token(),data))
            if self.path in ('/api/portal/directory-publish','/api/portal/directory-proposal'):
                publish=(self.server.haos_directory_publish if self.path.endswith('publish')
                         else self.server.haos_directory_review)
                if (not self.server.profiles.enabled or not self.profile_user
                        or self.profile_user.get('desk_only') or not callable(publish)):
                    raise PermissionError()
                return self.send(publish(self.profile_token(),data))
            if self.path in ('/api/portal/card-plan','/api/portal/card-preview','/api/portal/card-issue'):
                from desktop_outbox import OutboxQuarantined
                from haos_publisher_approvals import CardRecipientApprovalUnavailable
                from portal.card_diagnostics import emit_card_event, observe_desktop_card_failure

                code, callback = {
                    '/api/portal/card-plan': ('LTM-CARD-301', self.server.haos_card_plan_save),
                    '/api/portal/card-preview': ('LTM-CARD-302', self.server.haos_card_offer_preview),
                    '/api/portal/card-issue': ('LTM-CARD-303', self.server.haos_card_offer_issue),
                }[self.path]
                def classify(error):
                    if isinstance(error, OutboxQuarantined):
                        return 'journal-unconfirmed'
                    if isinstance(error, (PermissionError, ValueError, KeyError, TypeError)):
                        return 'rejected'
                    return 'stage-failed'
                try:
                    with observe_desktop_card_failure(code, classify=classify):
                        if (not self.server.profiles.enabled or not self.profile_user
                                or self.profile_user.get('desk_only') or not callable(callback)):
                            emit_card_event("desktop", "LTM-CARD-336", "rejected")
                            raise PermissionError()
                        result = callback(self.profile_token(),data)
                except CardRecipientApprovalUnavailable:
                    return self.send({'error':'Forkynderens adgang til Portal kan ikke bekræftes. Kontrollér adgangen i forkynderoversigten.'},status=409)
                except OutboxQuarantined:
                    return self.send({'error':'Kortets digitale status kunne ikke bekræftes.'},status=409)
                return self.send(result)
            if self.path=='/api/portal/fixture-owned-card-scope':
                isolated_scope=getattr(self.server,'isolated_owned_card_scope',None)
                if isolated_scope is None or self.client_address[0]!='127.0.0.1':
                    return self.send({'error':'Den fiktive prøve er ikke aktiv.'},status=404)
                if not self.server.profiles.enabled or not self.profile_user or self.profile_user.get('desk_only'):
                    raise PermissionError()
                return self.send(isolated_scope(self.profile_token(),data))
            if self.path=='/api/portal/fixture-proposal-decision':
                decisions=getattr(self.server,'fixture_proposal_decisions',None)
                if decisions is None or self.client_address[0]!='127.0.0.1':
                    return self.send({'error':'Den fiktive prøve er ikke aktiv.'},status=404)
                if not self.profile_user or self.profile_user.get('desk_only'):
                    raise PermissionError()
                action=data.get('action')
                fields={'proposal_id','digest','action'}
                if action=='existing':fields.add('publisher_id')
                if action=='new_name':fields.add('new_name')
                if (action not in ('existing','new_name','reject') or set(data)!=fields
                        or any(type(value) is not str for value in data.values())):
                    raise ValueError('Vælg en gyldig afgørelse i den fiktive prøve.')
                try:
                    result=decisions.decide(self.profile_token(),**data)
                except ValueError:
                    return self.send({'error':'Afgørelsen kunne ikke gemmes. Opdatér den fiktive liste.'},status=400)
                return self.send({'ok':True,'action':result['action']})

            if self.path=='/api/mutate' and data.get('action')=='geo.preview':
                return self.prepare_geo_preview(data.get('data',{}))
            if self.path=='/api/mutate' and data.get('action') in (
                    'setup.territory-helper.preview','setup.territory-helper.apply',
                    'setup.territory-helper.review','setup.territory-helper.repair'):
                if self.profile_user and self.profile_user.get('desk_only'):
                    raise PermissionError()
                payload=data.get('data')
                if not isinstance(payload,dict):raise ValueError('Ugyldige data.')
                identity=self.profile_token() if self.server.profiles.enabled else self.headers.get('Cookie','')
                owner=hmac.new(self.server.token.encode(),identity.encode(),hashlib.sha256).hexdigest()
                data['data']={**payload,'_owner':owner}
            if self.profile_post(self.path,data):return
            if self.path=='/api/desk-schedule':
                from desk_schedule import write
                return self.send(write(self.server.store,self.server.accounts,self.profile_user,data))
            if self.path=='/api/runtime/test':return self.send(self.server.runtime_status.test_notification())
            if self.path=='/api/photo/read':return self.send(self.server.photo_ocr.start(data))
            if self.path=='/api/photo/cancel':return self.send(self.server.photo_ocr.cancel(data.get('id')))
            if self.path=='/api/export/territory-helper':
                if self.profile_user and self.profile_user.get('desk_only'):raise PermissionError()
                from territory_helper_export import write_export
                phase=data.get('phase','boundaries')
                if phase not in ('boundaries','matched'):raise ValueError('Vælg et eksporttrin.')
                return self.archive_response('LTM-Territory-Helper.zip',lambda out:write_export(self.server.store,out,data.get('target_type','(Imported)'),phase=phase,destination=data.get('destination')))
            if self.path=='/api/export/readable/prepare':return self.send(self.server.readable.prepare(editable=data.get('editable') is True))
            if self.path=='/api/export/readable/cancel':return self.send(self.server.readable.cancel(data.get('token')))
            if self.path=='/api/export/readable/image':return self.send(self.server.readable.image(data))
            if self.path=='/api/export/readable/finish':return self.archive_response('LTM-laesearkiv.zip',lambda out:self.server.readable.finish(data.get('token'),out))
            if self.path=='/api/logout':
                if self.server.profiles.enabled:
                    token=self.profile_token();self.server.profiles.bases.revoke_session(token);self.server.accounts.logout(token)
                    return self.send({'ok':True},headers={'Set-Cookie':self.server.profiles.cookie_header('')})
                if self.server.access:self.server.access.logout(self.headers.get('Cookie'))
                cookie_name=self.server.access.cookie_name if self.server.access else 'distrikt_session'
                return self.send({'ok':True},headers={'Set-Cookie':cookie_name+'=; HttpOnly; SameSite=Strict; Path=/; Max-Age=0'})
            if self.path=='/api/beta/reset':
                if not self.server.beta:return self.send({'error':'Nulstilling findes kun i betakanalen.'},status=404)
                # Hold this lock until commit: a concurrent request cannot start a download.
                with self.server.address_schedule.lock, self.server.downloads.lock:
                    if self.server.address_schedule.busy():raise ValueError('Vent på den automatiske adressekontrol før nulstilling eller gendannelse.')
                    if self.server.downloads.active:raise ValueError('Vent på adressehentningen, eller sæt den på pause før nulstilling.')
                    with self.server.sharing.lock:
                        require_store_archive_access(self.server.store,(self.profile_user or {}).get('id'))
                        result=self.server.restores.reset_beta(data.get('confirmation'),data.get('revision'))
                    self.server.downloads.jobs.clear();self.server.downloads.suggestion_cache.clear();self.server.profiles.bases.clear()
                return self.send(result)
            if self.path=='/api/restore/apply':
                with self.server.address_schedule.lock, self.server.downloads.lock:
                    if self.server.address_schedule.busy():raise ValueError('Vent på den automatiske adressekontrol før nulstilling eller gendannelse.')
                    if self.server.downloads.active:raise ValueError('Sæt adressehentningen på pause før import.')
                    with self.server.sharing.lock:
                        require_store_archive_access(self.server.store,(self.profile_user or {}).get('id'))
                        result=self.server.restores.apply(data.get('token'));self.server.profiles.bases.clear()
                        return self.send(result)
            if self.path in ('/api/address-source/overture-preview','/api/address-source/connect','/api/address-source/check','/api/address-source/diagnose','/api/geo/download'):
                from address_provider import require_external_data
                require_external_data(self.server.store)
            if self.path=='/api/address-source/overture-preview':
                if self.profile_user and self.profile_user.get('desk_only'):raise PermissionError()
                from overture_preview import download_preview
                return self.send(download_preview(data.get('bbox')))
            if self.path=='/api/address-source/connect':return self.send(self.server.address_source.connect(data.get('api_key')))
            if self.path=='/api/connections/restore':return self.send(restore_connections(self.server,data.get('backup'),data.get('confirmation')))
            if self.path=='/api/address-source/check':return self.send(self.server.address_source.check())
            if self.path=='/api/address-source/diagnose':
                from dar_diagnostic import diagnose
                return self.send(diagnose(self.server.address_source))
            if self.path=='/api/address-source/disconnect':return self.send(self.server.address_source.disconnect())
            if self.path=='/api/share/check':return self.send(self.server.sharing.drive.check())
            if self.path=='/api/share/connect':
                with self.server.sharing.lock:
                    before=self.server.sharing.drive.status();old_auth=json.loads(self.server.sharing.drive.path.read_text()) if self.server.sharing.drive.connected() else None
                    result=self.server.sharing.drive.connect(data)
                    if before.get('account') and before['account']!=result.get('account'):
                        with self.server.store.lock:has_shared=any(r.get('file_id') and r.get('status')!='private' for r in self.server.sharing.rows())
                        if has_shared:
                            write_private(self.server.sharing.drive.path,old_auth);self.server.sharing.drive.access='';self.server.sharing.drive.expires=0
                            raise ValueError('Fjern først offentlig adgang til kortene på den gamle Google-konto. Forbind derefter den nye konto.')
                        with self.server.store.transaction():
                            for row in self.server.sharing.rows():
                                for key in ('file_id','url','queued_png'):row.pop(key,None)
                                row.update(status='review',error='Ny Google-konto: publicér igen. QR-links fra den tidligere konto ændres.');self.server.store.put('maps',row)
                    return self.send(result)
            if self.path=='/api/share/disconnect':
                with self.server.sharing.lock:self.server.sharing.drive.disconnect()
                return self.send({'ok':True})
            if self.path=='/api/share/prepare':return self.send(self.server.sharing.prepare(data.get('card_id')))
            if self.path=='/api/share/date-preview':
                try:return self.send(self.server.sharing.date_preview(data))
                except OSError:return self.send({'error':'Kortets lokale datoressourcer kunne ikke læses. Installer den nyeste version af LTM. Der er ikke uploadet noget.'},status=500)
            if self.path=='/api/share/publish':return self.send(self.server.sharing.enqueue(data))
            if self.path=='/api/share/withdraw':return self.send(self.server.sharing.withdraw(data.get('card_id')))
            if self.path=='/api/share/retry':return self.send(self.server.sharing.retry(data.get('card_id')))
            if self.path=='/api/geo/download':
                with self.server.address_schedule.lock:
                    if self.server.address_schedule.busy():raise ValueError('Den automatiske adressekontrol kører eller venter på genprøve. Vent før en manuel hentning.')
                    return self.send(self.server.downloads.start(data.get('kind'),data.get('data',{})))
            if self.path=='/api/geo/pause':return self.send(self.server.downloads.pause(data.get('job_id')))
            if self.path=='/api/mutate':
                # W81: retain implementation in setup_store/setup_jobs for later development,
                # but reject both synchronous and asynchronous public entry points.
                if data.get('action') in ('setup.preview','setup.adjust.preview','setup.apply'):
                    raise UIError('Automatisk kortinddeling er sat på pause. Brug korteditoren til at oprette kort.')
                with self.server.address_schedule.lock:
                    change=data.get('data',{})
                    if data.get('action')=='settings.save' and isinstance(change,dict) and change.get('external_data_enabled') is False and self.server.downloads.status().get('status')=='running':
                        raise ValueError('Afslut eller sæt den aktuelle hentning på pause, før ekstern datahentning slås fra.')
                    provider_change=(data.get('action')=='settings.save' and isinstance(change,dict) and 'address_provider' in change or data.get('action')=='setup.onboarding.save' and isinstance(change,dict) and isinstance(change.get('answers'),dict) and 'address_provider' in change['answers'])
                    if provider_change and self.server.downloads.status().get('status')=='running':raise ValueError('Afslut adressehentningen før adressekilden ændres.')
                    if data.get('action') in ('geo.main.prune','geo.main.save','address.change.outside.reject') and self.server.address_schedule.busy():raise ValueError('Vent på den automatiske adressekontrol før grænsen ændres eller adresser ryddes op.')
                    if data.get('action') in ('geo.main.prune','geo.main.save','address.change.outside.reject') and self.server.downloads.status().get('status')=='running':raise ValueError('Sæt hentningen på pause før grænsen gemmes eller adresser ryddes op.')
                    with self.server.store.lock:
                        generation=getattr(self.server.store,'geo_generation',0)
                        editor_snapshot=None
                        if self.server.profiles.enabled:
                            from profile_policy import mutation
                            if data.get('action')=='address.task.configure':
                                mutation(self.profile_user,data.get('action'),data.get('data',{}),self.server.store)
                                result=self.server.address_schedule.configure(data.get('data',{}))
                            else:result,editor_snapshot=self.server.profiles.mutate(self.profile_token(),self.profile_user,data.get('action'),data.get('data',{}),data.get('profile_snapshot'))
                        else:
                            if data.get('action')=='note.save' and 'assignee_id' in data.get('data',{}):
                                raise ValueError('Aktivér brugerprofiler for at vælge en ansvarshavende.')
                            result=(self.server.address_schedule.configure(data.get('data',{})) if data.get('action')=='address.task.configure' else self.server.store.mutate(data.get('action'),data.get('data',{})))
                        response={'ok':True,'result':result,'revision':self.server.store.revision,
                            'geo_changed':getattr(self.server.store,'geo_generation',0)!=generation}
                        if editor_snapshot:response['profile_snapshot']=editor_snapshot
                        if data.get('include_state') is True and not str(data.get('action','')).endswith('.preview'):
                            # The write is already committed. An optional read must never
                            # turn its acknowledgement into a pre-commit rejection.
                            try:response['state']=self.server.app_state(self.profile_token())
                            except Exception:response['state_unavailable']=True
                    return self.send(response)
            if self.path=='/api/open-data':
                if not self.server.access:
                    if sys.platform=='darwin':subprocess.Popen(['/usr/bin/open',str(self.server.store.root)])
                    elif sys.platform=='win32':os.startfile(str(self.server.store.root))
                return self.send({'ok':True,'path':str(self.server.store.root)})
            if self.path=='/api/shutdown':
                if self.server.access:raise ValueError('Stop serverversionen fra Home Assistant.')
                self.send({'ok':True});threading.Thread(target=self.server.shutdown,daemon=True).start();return
            return self.send({'error':'Ukendt handling.'},status=404)
        except PermissionError as error:
            self._log_directory_review_error(error)
            self.send({'error':'Du har ikke rettighed til denne handling.'},status=403)
        except (ValueError,KeyError,TypeError,json.JSONDecodeError) as e:
            payload=error_payload(profile_error(e))
            if str(e)=='Edit snapshot is unavailable':payload['code']='edit_base_unavailable'
            self.send(payload,status=400)
        except Exception as error:
            self._log_directory_review_error(error)
            self.send({'error':'Ændringen blev ikke gemt. Prøv igen; eksisterende data er bevaret.'},status=500)

    def _commit_portal_invitation(self, callback, token, data):
        try:
            return callback(token,data)
        except (ValueError,TypeError,KeyError) as error:
            # Source coordinates only; never log addresses, codes or requests.
            known={'server.py','haos_publisher_selection.py','haos_publisher_approvals.py',
                   'haos_version_gate.py','ltm2_fictional_pair_marker.py','haos_deployment.py',
                   'haos_peer_transport.py','haos_peer_registry.py','access_policy.py','beta_data_version.py','storage.py'}
            points=[]
            trace=error.__traceback__
            while trace is not None:
                name=trace.tb_frame.f_code.co_filename.rsplit('/',1)[-1]
                if name in known:
                    points.append(f'{name}:{trace.tb_lineno}')
                trace=trace.tb_next
            kind='type' if isinstance(error,TypeError) else 'missing-key' if isinstance(error,KeyError) else 'value'
            print(f"LTM-INVITE-CHECKPOINT {kind} {' '.join(points[-3:])}",flush=True)
            raise

    def finish_portal_invitation(self):
        token,actor,callback,data=self.portal_invitation_work
        self.portal_invitation_work=None
        result=None
        try:
            with self.server.portal_invitation_queue.slot(self.server.portal_probe_lock,self.server.accounts.lock):
                with self.profile_scope(post=True) as permitted:
                    if not permitted or not self.allowed(token=True):return
                    if (not self.profile_user or self.profile_user["id"]!=actor or self.profile_token()!=token
                            or self.server.haos_publisher_confirm_queued is not callback):
                        raise PermissionError()
                    result=self._commit_portal_invitation(callback,token,data)
            if result is not None:self.send(result)
        except PortalInvitationQueueBusy:
            self.send({'error':'Invitationen kom ikke til afsendelse. Vælg Næste for at bekræfte den igen.'},status=409)
        except PermissionError:
            self.send({'error':'Du har ikke rettighed til denne handling.'},status=403)
        except (ValueError,KeyError,TypeError) as error:
            self.send(error_payload(profile_error(error)),status=400)
        except (BrokenPipeError,ConnectionResetError):
            pass
        except Exception:
            self.send({'error':'Afsendelsen kunne ikke bekræftes. Kontrollér indbakken før et nyt forsøg.'},status=500)

    def _log_directory_review_error(self,error):
        if (self.path=='/api/portal/publisher-group-intent'
                and callable(getattr(self.server,'haos_publisher_group_intent',None))):
            known={'haos_publisher_selection.py','haos_publisher_approvals.py','haos_peer_transport.py',
                   'haos_version_gate.py','ltm2_fictional_pair_marker.py','storage.py','server.py',
                   'haos_reviewed_card_sender.py','haos_card_workspace.py','haos_card_journal.py',
                   'haos_card_delivery_transport.py'}
            trace=error.__traceback__
            point='server.py:1'
            while trace is not None:
                filename=trace.tb_frame.f_code.co_filename.rsplit('/',1)[-1]
                if filename in known:
                    point=f'{filename}:{trace.tb_lineno}'
                trace=trace.tb_next
            kind='permission-denied' if isinstance(error,PermissionError) else 'operation-failed'
            print(f'LTM-DESKTOP-GROUP-CHECKPOINT {point} {kind}',flush=True)
        if (self.path in ('/api/portal/directory-proposal','/api/portal/fictional-ib-review')
                and callable(self.server.haos_directory_available)):
            known_files={'haos_directory_projection.py','haos_directory_transport.py',
                         'haos_directory_receipts.py','haos_reviewed_card_sender.py',
                         'haos_peer_transport.py','haos_version_gate.py','ltm2_fictional_pair_marker.py',
                         'haos_card_delivery_transport.py','haos_ib_anchor.py','haos_card_workspace.py','storage.py','server.py'}
            known_errors={'TimeoutError','ConnectionResetError','BrokenPipeError','ConnectionRefusedError',
                          'OperationalError','ProgrammingError','AttributeError','NameError','RuntimeError',
                          'FileNotFoundError','OSError','SSLError','AccessDenied','PermissionError'}
            trace=error.__traceback__
            point='server.py:1'
            while trace is not None:
                filename=trace.tb_frame.f_code.co_filename.rsplit('/',1)[-1]
                if filename in known_files:
                    point=f'{filename}:{trace.tb_lineno}'
                trace=trace.tb_next
            label=type(error).__name__
            if label not in known_errors:label='InternalFailure'
            print(f'LTM-DESKTOP-REVIEW-CHECKPOINT {point} {label}',flush=True)

def running(data):
    try:
        info=json.loads((data/'run.json').read_text())
        url=info['url']
        parsed=urlsplit(url)
        if parsed.scheme!='http' or not private_client(parsed.hostname) or parsed.username or parsed.password or parsed.path or parsed.query or parsed.fragment:return None
        req=urllib.request.Request(url+'/api/ping')
        with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(req,timeout=1) as r:
            ping=json.load(r)
        if ping.get('app')=='Distrikt':return dict(info,version=ping['version'],import_build=ping.get('import_build'))
    except Exception:pass
    return None

def stop_running(data):
    info=running(data)
    if info:
        req=urllib.request.Request(info['url']+'/api/shutdown',data=b'{}',method='POST',headers={'Content-Type':'application/json','X-Distrikt-Token':info['token']})
        with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(req,timeout=3) as r:r.read()
    return bool(info)

def current_desktop_build(info):
    return bool(info and info['version']==VERSION and (not IMPORT_BUILD or info.get('import_build')==IMPORT_BUILD))

def acquire_lock(path):
    stream=open(path,'a+b')
    try:
        if sys.platform=='win32':
            import msvcrt
            stream.seek(0);stream.write(b'0');stream.flush();stream.seek(0);msvcrt.locking(stream.fileno(),msvcrt.LK_NBLCK,1)
        else:
            import fcntl
            fcntl.flock(stream,fcntl.LOCK_EX|fcntl.LOCK_NB)
        return stream
    except OSError:stream.close();return None

def require_supported_python():
    if sys.version_info < (3, 10):
        raise RuntimeError('LTM 2.0 requires Python 3.10 or newer / kræver Python 3.10 eller nyere.')


def main(argv=None):
    require_supported_python()
    previous=os.environ.get('LTM_CHANNEL')
    if '-beta.' in VERSION:os.environ['LTM_CHANNEL']='beta'
    try:return _main(argv)
    finally:
        if previous is None:os.environ.pop('LTM_CHANNEL',None)
        else:os.environ['LTM_CHANNEL']=previous


def _main(argv=None):
    p=argparse.ArgumentParser();p.add_argument('--data-dir',default=os.environ.get('DISTRIKT_DATA_DIR',str(DEFAULT_DATA)));p.add_argument('--language',choices=('da','en'),help='Installer language for a new browser profile');p.add_argument('--serve',action='store_true');p.add_argument('--stop',action='store_true');p.add_argument('--no-browser',action='store_true');p.add_argument('--lan',action='store_true');p.add_argument('--access-host');p.add_argument('--bind');p.add_argument('--port',type=int,default=8787);args=p.parse_args(argv)
    if args.bind:
        try:address=ipaddress.IPv4Address(args.bind)
        except ValueError:raise ValueError('Vælg en privat IPv4-adresse til serveren.') from None
        if not args.lan or not private_client(str(address)) or address.is_unspecified:raise ValueError('En bestemt netværksadresse kræver privat servertilstand.')
    data=Path(args.data_dir).expanduser().resolve();data.mkdir(parents=True,exist_ok=True,mode=0o700)
    if args.lan and (not args.serve or not args.access_host):raise ValueError('Servertilstand kræver --serve --lan --access-host med en lokal IP-adresse.')
    if args.stop:stop_running(data);return
    info=running(data)
    if not args.serve:
        if info and not current_desktop_build(info):
            stop_running(data)
            for _ in range(30):
                if not running(data):break
                time.sleep(.1)
            info=None
        if not info:
            command=([sys.executable] if getattr(sys,'frozen',False) else [sys.executable,str(APP/'server.py')])
            with open(data/'start.log','a') as log:
                subprocess.Popen(command+['--serve','--data-dir',str(data)],cwd=str(APP),stdin=subprocess.DEVNULL,stdout=log,stderr=log,**({'creationflags':subprocess.CREATE_NEW_PROCESS_GROUP|subprocess.DETACHED_PROCESS} if sys.platform=='win32' else {'start_new_session':True}))
            for _ in range(60):
                info=running(data)
                if current_desktop_build(info):break
                time.sleep(.1)
        if not current_desktop_build(info):raise RuntimeError('Appen kunne ikke starte. Se start.log i datamappen.')
        if not args.no_browser:webbrowser.open(info['url']+('?ltm_start_language='+args.language if args.language else ''))
        print('Distrikt er startet: '+info['url']);return
    if info:return
    lock=acquire_lock(data/'app.lock')
    if lock is None:return
    store=Store(data);server=Server((args.bind or '0.0.0.0',args.port) if args.lan else ('127.0.0.1',0),store,access_host=args.access_host if args.lan else None,password=os.environ.pop('DISTRIKT_PASSWORD',None) if args.lan else None)
    server.sharing.start()
    server.address_schedule.start()
    server.runtime_status.start()
    run={'url':server.origin,'public_url':server.public_url,'token':server.token,'pid':os.getpid(),'version':VERSION}
    runpath=data/'run.json';runpath.write_text(json.dumps(run));os.chmod(runpath,0o600)
    def cleanup_loop():
        while not stop_event.wait(60):
            try:store.purge_expired()
            except Exception:pass
    stop_event=threading.Event();threading.Thread(target=cleanup_loop,daemon=True).start()
    def shutdown(signum,frame):threading.Thread(target=server.shutdown,daemon=True).start()
    signal.signal(signal.SIGTERM,shutdown);signal.signal(signal.SIGINT,shutdown)
    if hasattr(signal,'SIGBREAK'):signal.signal(signal.SIGBREAK,shutdown)
    try:server.serve_forever(poll_interval=.2)
    finally:
        stop_event.set();server.address_schedule.close();server.sharing.close();server.server_close();store.close()
        try:runpath.unlink()
        except FileNotFoundError:pass
        lock.close()

if __name__=='__main__':
    try:main()
    except Exception as e:print('Distrikt: '+str(e),file=sys.stderr);sys.exit(1)
