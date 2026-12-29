"""Profile integration for the normal HTTP server; no anonymous bootstrap."""
from contextlib import contextmanager
from http.cookies import SimpleCookie
import hashlib
import hmac
import json
import threading
import time
from urllib.parse import parse_qs,urlsplit
from profile_accounts import PERMISSIONS
from profile_policy import route,mutation,state_for
from profile_edits import ReviewedMutation,capture
from edit_snapshots import EditSnapshots
from profile_workspace import ProfileWorkspace

CARD_PROBE_RIGHTS=frozenset(('cards.view','loans.view','loans.issue','settings.manage','users.manage','roles.manage'))
CARD_PROBE_REASONS=frozenset(('witness-access-refused','witness-route-missing','witness-pair-conflict',
    'witness-rate-limit','witness-http-unconfirmed','witness-response-format',
    'witness-state-unconfirmed','witness-connection-failed'))

ERRORS={
 'A name is required':'Udfyld et navn på højst 100 tegn.',
 'Password must contain 12–1024 characters':'Adgangskoden skal være mellem 12 og 1.024 tegn.',
 'At least one active account must manage users and roles':'Mindst én aktiv konto skal kunne administrere både brugere og roller.',
 'Select existing roles':'Vælg mindst én eksisterende rolle.',
 'Unknown permission':'Vælg gyldige rettigheder fra listen.',
 'Role not found':'Rollen findes ikke længere. Åbn brugeradministrationen igen.',
 'Account not found':'Brugeren findes ikke længere. Åbn brugeradministrationen igen.',
 'Role name already exists':'Der findes allerede en rolle med det navn.',
 'Account name already exists':'Der findes allerede en bruger med det navn.',
 'Choose an initial password':'Vælg en adgangskode til den nye bruger.',
 'Accounts already exist':'Profiler er allerede aktiveret. Log ind med din individuelle konto.',
 'Edit snapshot is unavailable':'Redigeringens udgangspunkt er udløbet eller ikke længere tilgængeligt. Kopiér eventuelt din tekst, og åbn redigeringen igen.',
 'Too many active edit snapshots':'Der er ikke plads til flere aktive redigeringer. Afslut nogle åbne faner, eller prøv igen senere.',
}

def profile_error(error):
    return ValueError(ERRORS[str(error)]) if str(error) in ERRORS else error

class PortalInvitationQueueBusy(Exception):
    """No Desktop approval, Portal write or provider submission began."""


class PortalInvitationQueue:
    """Bounded FIFO before taking the shared transport and account locks."""
    def __init__(self, *, capacity=8, wait_seconds=7):
        self._changed=threading.Condition()
        self._pending=[]
        self._processing=None
        self._capacity=capacity
        self._wait_seconds=wait_seconds

    def waiting_count(self):
        """Point-in-time count, excluding the operation already under way."""
        with self._changed:
            return len(self._pending)-(self._processing is not None)

    @contextmanager
    def slot(self, transport_lock, account_lock):
        ticket=object()
        deadline=time.monotonic()+self._wait_seconds
        with self._changed:
            if len(self._pending)>=self._capacity:
                raise PortalInvitationQueueBusy()
            self._pending.append(ticket)
        transport_acquired=account_acquired=False
        try:
            with self._changed:
                while self._pending[0] is not ticket:
                    remaining=deadline-time.monotonic()
                    if remaining<=0:
                        raise PortalInvitationQueueBusy()
                    self._changed.wait(remaining)
            while not account_acquired:
                remaining=deadline-time.monotonic()
                if remaining<=0 or not transport_lock.acquire(timeout=remaining):
                    raise PortalInvitationQueueBusy()
                transport_acquired=True
                account_acquired=account_lock.acquire(blocking=False)
                if not account_acquired:
                    # Keep the FIFO turn, not the transport lock, while an
                    # existing administrative request leaves its account scope.
                    transport_lock.release()
                    transport_acquired=False
                    remaining=deadline-time.monotonic()
                    if remaining<=0 or not account_lock.acquire(timeout=remaining):
                        raise PortalInvitationQueueBusy()
                    account_lock.release()
            if time.monotonic()>=deadline:
                raise PortalInvitationQueueBusy()
            with self._changed:
                self._processing=ticket
            yield
        finally:
            if account_acquired:
                account_lock.release()
            if transport_acquired:
                transport_lock.release()
            with self._changed:
                if self._processing is ticket:
                    self._processing=None
                self._pending.remove(ticket)
                self._changed.notify_all()


class ProfileRuntime:
    def __init__(self,server,accounts):
        self.server=server;self.accounts=accounts
        self.cookie='ltm_profiles_beta' if server.beta else 'ltm_profiles'
        self.bases=EditSnapshots(capacity=512)
        self.workspace=ProfileWorkspace(accounts,server.store,self.bases)
        self._native_login_window=None
        self.recap_claims={}
        from profile_resolutions import ProfileResolutions
        self.reviews=ProfileResolutions(self)

    @property
    def enabled(self):return bool(self.accounts.data['users'])

    def native_login_window(self):
        """Record the first authorized dashboard visit of this server process."""
        from login_window import InstallationVisits
        with self.accounts.lock:
            if self._native_login_window is None:
                visits=InstallationVisits(self.server.store.root,'native-beta' if self.server.beta else 'native')
                window=visits.prepare(time.time())
                visits.commit(window)
                self._native_login_window=window
            return self._native_login_window

    def token(self,cookie):
        try:
            value=SimpleCookie();value.load(cookie or '')
            return value[self.cookie].value if self.cookie in value else ''
        except Exception:return ''

    def csrf(self,token):
        return hmac.new(self.server.token.encode(),token.encode(),hashlib.sha256).hexdigest()

    def valid(self,cookie):
        try:
            with self.accounts.authorized_session(self.token(cookie)):return True
        except PermissionError:return False

    def cookie_header(self,token):
        return self.cookie+'='+token+'; HttpOnly; SameSite=Strict; Path=/; Max-Age='+('43200' if token else '0')

    def authors(self,items):
        # Resolve legacy IDs only to known accounts; never guess an author.
        with self.accounts.lock:
            return [{**item,**({'actor_name':self.accounts.data['users'][item['actor_id']]['name']} if not item.get('actor_name') and item.get('actor_id') in self.accounts.data['users'] else {})} for item in items]

    def state(self,token,raw):
        with self.accounts.authorized_session(token) as user,self.server.store.lock:
            result=state_for(raw,user)
            setup=result.get('settings',{}).get('portal_setup')
            # All card operators must see the paper fence, even while Portal
            # is paused. Only authorized Portal administrators see the audience
            # class; neither the private handoff identifier nor names leave here.
            held = {card["id"] for card in raw.get("cards",[]) if card.get("haos_portal_hold") is not None}
            read_publication = getattr(self.server.store,"_haos_portal_publication_state",None)
            for card in result.get("cards",[]):
                if card["id"] in held:
                    card["haos_paper_blocked"] = True
            if callable(read_publication):
                try:
                    publication = read_publication()
                except (OSError,ValueError,TypeError,RuntimeError):
                    publication = None
                if publication:
                    held.add(publication[0])
                permissions = set(user["permissions"])
                portal_operator = (setup and
                    {"settings.manage","users.manage","roles.manage","cards.view","loans.view","loans.issue"}
                    <= permissions)
                catalog_publication = getattr(self.server.store,"_haos_catalog_publication_state",None)
                common_publication = getattr(self.server.store,"_haos_common_card_publication",None)
                progress = getattr(self.server.store,"_haos_portal_progress_state",None)
                for card in result.get("cards",[]):
                    if card["id"] in held:
                        card["haos_paper_blocked"] = True
                    if not portal_operator:
                        continue
                    audience = publication[1] if publication and card["id"] == publication[0] else None
                    if audience is None and callable(common_publication) and card["id"] in held:
                        try:
                            audience = common_publication(card["id"])
                        except (OSError,ValueError,TypeError,RuntimeError):
                            pass
                    if audience is None and callable(catalog_publication) and card["id"] in held:
                        try:
                            audience = catalog_publication(card["id"])
                        except (OSError,ValueError,TypeError,RuntimeError):
                            pass
                    if audience is None:
                        continue
                    if setup["state"] == "setup":
                        card["haos_portal_publication"] = audience
                    if callable(progress) and "history.view" in permissions:
                        try:
                            # Pausing local setup does not erase verified history.
                            card["haos_portal_progress"] = progress(card["id"])
                        except (OSError,ValueError,TypeError,RuntimeError):
                            card["haos_portal_progress_unverified"] = True
            if ({"history.view","loans.view","publishers.view","cards.view"} <= set(user["permissions"])
                    and callable(getattr(self.server.store,"_haos_portal_report_state",None))):
                from haos_normal_desktop_issue import portal_report_rows
                result["haos_portal_report"] = portal_report_rows(self.server.store,result)
            # Retain only the non-sensitive readiness enum for administrators
            # whose scoped settings already allow Portal setup.
            readiness = raw.get('haos_deployment_state')
            if setup and readiness in ('configured','not_configured','invalid'):
                result['haos_deployment_state'] = readiness
            pairing = raw.get('haos_pairing_state')
            if setup and setup['state']=='setup' and pairing in ('paired','setup','unconfirmed'):
                result['haos_pairing_state'] = pairing
            inbox = getattr(self.server, 'fixture_proposal_inbox', None)
            if setup and callable(inbox):
                result['settings']['fixture_proposal_inbox'] = inbox()
                decisions=getattr(self.server,'fixture_proposal_decisions',None)
                if decisions is not None:
                    result['settings']['fixture_proposal_review']=decisions.list(token)
            if (setup and setup['state']=='setup' and callable(self.server.haos_publisher_preview)
                    and setup.get('origin') == 'https://betaportal.localterritorymanager.com'
                    and 'publishers.view' in user['permissions']):
                setup['can_preview_publisher']=True
                ready=getattr(self.server,'haos_card_offer_available',None)
                if callable(ready) and ready() and {
                        'cards.view','loans.view','loans.issue'} <= set(user['permissions']):
                    setup['can_issue_beta_card']=True
                catalog=getattr(self.server,'haos_catalog_issue_available',None)
                if (callable(catalog) and
                        {'settings.manage','users.manage','roles.manage','cards.view','loans.view','loans.issue'}
                        <= set(user['permissions']) and catalog()):
                    setup['can_issue_catalog_followup']=True
                if (callable(getattr(self.server,'haos_catalog_setup_review_probe',None)) and
                        {'settings.manage','users.manage','roles.manage','cards.view','loans.view','loans.issue'}
                        <= set(user['permissions'])):
                    setup['can_review_catalog_setup']=True
            plan = self.server.haos_card_plan_ids
            if (setup and setup['state']=='setup' and callable(plan)
                    and setup.get('origin') == 'https://betaportal.localterritorymanager.com'
                    and {'settings.manage','users.manage','roles.manage','cards.view','loans.view','loans.issue'}
                    <= set(user['permissions'])):
                setup['planned_portal_cards'] = plan()
                common = getattr(self.server,'haos_common_publication_available',None)
                if not user['desk_only'] and callable(common) and common():
                    setup['can_publish_common_card'] = True
            if (setup and setup['state']=='setup' and pairing=='paired' and not user['desk_only']
                    and {'settings.manage','users.manage','roles.manage'} <= user['permissions']
                    and callable(self.server.haos_publisher_confirm_queued)):
                setup['waiting_invitation_attempts']=self.server.portal_invitation_queue.waiting_count()
            if setup and setup['state']=='setup' and callable(self.server.portal_transport_probe):
                setup['can_test_connection']=True
                if (self.server.haos_pairing_state=='paired' and callable(self.server.haos_card_connection_probe)
                        and not user['desk_only'] and CARD_PROBE_RIGHTS <= user['permissions']):
                    setup['can_test_card_connection']=True
                if (self.server.haos_pairing_state=='paired' and callable(self.server.haos_account_connection_probe)
                        and not user['desk_only'] and {'settings.manage','users.manage','roles.manage'} <= user['permissions']):
                    setup['can_test_account_connection']=True
                previous=self.server.portal_last_probe
                if previous:
                    actor, generation, origin, provider, setup_generation, observed, result_status=previous
                    age=time.monotonic()-observed
                    if (actor==user['id'] and generation==user['revision']
                            and origin==setup['origin'] and provider is self.server.portal_transport_probe
                            and setup_generation==raw['settings'].get('portal_setup_generation',0)
                            and 0 <= age < 300):
                        setup['last_probe']=result_status
                        setup['last_probe_remaining_ms']=int((300-age)*1000)
            from workflow_store import task_visible
            hidden_batches={note['_batch'] for note in self.server.store.all('notes',deleted=True) if not task_visible(note,user['id'])}
            result['recovery']=self.authors([entry for entry in result.get('recovery',[]) if entry['batch'] not in hidden_batches])
            permissions=user['permissions']
            if 'reports.view' in permissions:
                result['report_congregation']=raw['settings'].get('congregation','')
            if {'reports.view','cards.view','geo.view'}<=permissions:
                totals=self.server.store.boundary_report()
                result['boundary_report']=None if totals is None else {
                    key:value for key,value in totals.items() if key not in ('ib','ib_total') or 'ib.view' in permissions
                }
            if {'notes.assign','notes.view'}<=user['permissions']:
                result['task_users']=[{'id':u['id'],'name':u['name']} for u in self.accounts.data['users'].values() if not u.get('disabled')]
            from profile_policy import MODULE_RIGHT
            modules={m for m,right in MODULE_RIGHT.items() if right in user['permissions']}
            if {'settings.manage','areas.manage','print.profiles','views.manage'} & user['permissions']:modules.add('settings')
            if {'geo.view','cards.view'}<=user['permissions']:modules.add('maps')
            self.bases.limit_session(token)
            result['profile']['snapshot']=self.bases.create(token,'workspace','workspace',capture(self.server.store,modules,loaded=raw))
            result['profile']['conflicts']=len(self.workspace.conflicts(token))+(len(self.accounts.reviews(token)) if {'users.manage','roles.manage'} & user['permissions'] else 0)
            from profile_policy import ACTIONS
            if ACTIONS['history.cleanup']<=permissions:
                result['history_cleanup_cutoff']=self.server.store.history_cutoff()
            result['undo_available']=False
            if raw['undo_available']:
                try:
                    mutation(user,'workflow.undo',{},self.server.store)
                except PermissionError:
                    pass
                else:
                    result['undo_available']=True
                    result['undo_action']=self.server.store._undo['action']
            return result

    def mutate(self,token,user,action,data,snapshot):
        store=self.server.store
        with store.lock:
            mutation(user,action,data,store)
            if action=='note.save' and data.get('assignee_id'):
                owner=self.accounts.data['users'].get(data['assignee_id']) if isinstance(data['assignee_id'],str) else None
                current=store.get('notes',data.get('id')) or {}
                if (not owner or owner.get('disabled')) and data['assignee_id']!=current.get('assignee_id'):
                    raise ValueError('Vælg en aktiv bruger som ansvarshavende.')
                if data.get('private_task') is True and 'notes.view' not in self.accounts._permissions(self.accounts.data,owner):
                    raise ValueError('Den ansvarshavende skal have adgang til opgaver.')
            if action.endswith('.preview'):return store.mutate(action,data),None
            with self.bases.claim(snapshot,token,'workspace','workspace') as base:
                reserved=[]
                protected=self.bases.is_protected(snapshot,token)
                def reserve(observed):reserved.append(self.bases.create(token,'workspace','workspace',observed,protected=protected))
                reviewed=ReviewedMutation(base,user['id'],reserve)
                reviewed.actor_name=user['name']
                try:result=store.mutate(action,data,review=reviewed)
                except BaseException:
                    for key in reserved:self.bases.discard(key,token)
                    raise
                return result,reserved[0]

class ProfileRoutes:
    def profile_token(self):return self.server.profiles.token(self.headers.get('Cookie'))

    @contextmanager
    def profile_scope(self,post=False):
        self.profile_user=None
        if not self.allowed(public=True):yield False;return
        runtime=self.server.profiles;handed=False
        try:
            # Accounts -> jobs/sharing -> Store. Keep rights stable through writes.
            with runtime.accounts.lock:
                if not runtime.enabled:handed=True;yield True;return
                path=urlsplit(self.path).path
                # The desktop updater owns the private run.json secret, but has
                # no browser session. Keep its stop channel local and distinct
                # from profile CSRF tokens; never allow it on the LAN/HA server.
                if (post and path=='/api/shutdown' and not self.server.access
                        and self.client_address[0]=='127.0.0.1'
                        and hmac.compare_digest(self.headers.get('X-Distrikt-Token',''),self.server.token)):
                    self.send({'ok':True})
                    threading.Thread(target=self.server.shutdown,daemon=True).start()
                    yield False;return
                if post and path=='/api/login':
                    self.profile_login();yield False;return
                protected=path.startswith('/api/') and path!='/api/ping' or path in ('/card-qr.svg','/task-image.png','/offline-map-tile.svg')
                if not post and not protected:handed=True;yield True;return
                token=self.profile_token()
                try:
                    with runtime.accounts.authorized_session(token) as user:self.profile_user=user
                except PermissionError:
                    self.send({'error':'Log ind igen på den lokale adresse.'},status=401);yield False;return
                if (post or path.startswith('/api/')) and not hmac.compare_digest(self.headers.get('X-Distrikt-Token',''),runtime.csrf(token)):
                    raise PermissionError()
                route(self.profile_user['permissions'],path,post)
                handed=True;yield True
        except PermissionError:
            self.send({'error':'Du har ikke rettighed til denne handling.'},status=403)
            if not handed:yield False

    def _portal_probe_input(self):
        store=self.server.store
        if not self.server.profiles.enabled or not self.profile_user:
            raise PermissionError()
        mutation(self.profile_user,'portal.setup.test',{},store)
        config=store.get('settings','config') or {}
        return (self.profile_user['id'],config.get('portal_opt_in') is True,
                config.get('portal_browser_origin',''),self.server.portal_transport_probe,
                config.get('portal_setup_generation',0))

    def _portal_card_probe(self):
        if self.profile_user.get('desk_only') or not CARD_PROBE_RIGHTS <= self.profile_user['permissions']:
            raise PermissionError()
        return (self.server.haos_card_connection_probe if self.server.haos_pairing_state == 'paired' else None)

    def _portal_account_probe(self):
        if (self.profile_user.get('desk_only')
                or not {'settings.manage','users.manage','roles.manage'} <= self.profile_user['permissions']):
            raise PermissionError()
        return (self.server.haos_account_connection_probe if self.server.haos_pairing_state == 'paired' else None)

    def prepare_portal_probe(self,data):
        if type(data) is dict and data.keys()=={'card_diagnostics'} and data['card_diagnostics'] is True:
            from portal.card_diagnostics import desktop_card_report
            with self.server.store.lock:
                request=self._portal_probe_input()
                if not request[1] or request[3] is None or not callable(self._portal_card_probe()):
                    raise PermissionError()
            return self.send({'ok':True,'diagnostics':desktop_card_report()})
        if type(data) is not dict or data not in ({},{'check_cards':True},{'check_accounts':True}) or any(value is not True for value in data.values()):
            raise ValueError('Ugyldige data.')
        with self.server.store.lock:
            request=self._portal_probe_input()
            card_probe=self._portal_card_probe() if data.get('check_cards') else None
            account_probe=self._portal_account_probe() if data.get('check_accounts') else None
        if (not request[1] or request[3] is None or (data.get('check_cards') and not callable(card_probe))
                or (data.get('check_accounts') and not callable(account_probe))):
            return self.send({'ok':True,'result':{'transport':'unavailable'}})
        self.portal_probe_work=(request,card_probe,account_probe)

    def finish_portal_probe(self):
        request,card_probe,account_probe=self.portal_probe_work
        self.portal_probe_work=None
        lock=self.server.portal_probe_lock
        if not lock.acquire(blocking=False):
            return self.send({'ok':True,'result':{'transport':'busy'}})
        try:
            # The probe does not run with the account or Desktop Store lock held.
            try:observation=request[3]()
            except OSError:observation=False
            transport='verified' if observation is True else 'unverified'
            if type(observation) is str and observation in ('verified','unverified','unreachable','fixture_quarantined'):
                transport=observation
            result={'transport':transport}
            if account_probe is not None:
                result['accounts']='not_checked'
                if transport=='verified':
                    try: confirmed=account_probe() is True
                    except (OSError,ValueError,TypeError,RuntimeError): confirmed=False
                    result['accounts']='verified' if confirmed else 'unverified'
            if card_probe is not None:
                result['cards']='not_checked'
                if transport=='verified':
                    try: card_status,card_reason=card_probe()
                    except (OSError,ValueError,TypeError,RuntimeError): card_status,card_reason='unverified',None
                    if type(card_status) is str and card_status in ('not_configured','verified_baseline','verified_read_only','unverified'):
                        result['cards']=card_status
                    if result['cards']=='unverified' and type(card_reason) is str and card_reason in CARD_PROBE_REASONS:
                        result['card_reason']=card_reason
            with self.profile_scope(post=True) as permitted:
                if not permitted or not self.allowed(token=True):return
                with self.server.store.lock:
                    current=self._portal_probe_input()
                    unchanged=(current[:3]==request[:3] and current[3] is request[3] and current[4]==request[4]
                               and (card_probe is None or self._portal_card_probe() is card_probe)
                               and (account_probe is None or self._portal_account_probe() is account_probe))
                    self.server.portal_last_probe=(
                        request[0],self.server.accounts.generation,request[2],request[3],request[4],
                        time.monotonic(),transport) if unchanged else None
                    self.preview_authorization=self.server.accounts.generation
            if unchanged:
                self.send({'ok':True,'result':result})
            else:
                self.send({'error':'Du har ikke rettighed til denne handling.'},status=403)
        except (BrokenPipeError,ConnectionResetError,TimeoutError):pass
        finally:lock.release()

    def prepare_geo_preview(self,data):
        # Called inside the normal authenticated request scope. No transaction,
        # expiry purge, profile-base claim or other write is permitted here.
        store=self.server.store
        with store.lock:
            if self.server.profiles.enabled:mutation(self.profile_user,'geo.preview',data,store)
            snapshot,revision=store.geo_preview_snapshot()
            self.geo_preview_work=(snapshot,revision,data,self.server.profiles.enabled,
                self.profile_user['id'] if self.profile_user else None)

    def finish_geo_preview(self):
        from ui_errors import error_payload
        snapshot,revision,data,enabled,user_id=self.geo_preview_work
        self.geo_preview_work=None
        try:
            calculation_error=None
            try:result=snapshot.geo_preview(data)
            except Exception as error:calculation_error=error
            # Re-enter normal session/CSRF/route authorization after computation.
            # Validate in accounts -> Store order; socket writes run unlocked.
            with self.profile_scope(post=True) as permitted:
                if not permitted:return
                # profile_scope alone does not validate shared server login.
                # Repeat the same session/token check used by _post, including
                # logout/expiry while the unlocked calculation was running.
                if not self.allowed(token=True):return
                if enabled!=self.server.profiles.enabled or (self.profile_user['id'] if self.profile_user else None)!=user_id:
                    raise PermissionError()
                with self.server.store.lock:
                    if enabled:mutation(self.profile_user,'geo.preview',data,self.server.store)
                    if revision!=self.server.store.revision:
                        raise ValueError('Grundlaget for adresseforslaget er ændret. Hent et nyt forslag.')
                    if calculation_error is not None:raise calculation_error
                    response={'ok':True,'result':result,'revision':revision,'geo_changed':False}
                    self.preview_authorization=self.server.accounts.generation
            self.send(response)
        except (BrokenPipeError,ConnectionResetError,TimeoutError):pass
        except PermissionError:
            try:self.send({'error':'Du har ikke rettighed til denne handling.'},status=403)
            except (BrokenPipeError,ConnectionResetError,TimeoutError):pass
        except Exception as error:
            # Do not expose an internal exception or private snapshot contents.
            payload=error_payload(error) if isinstance(error,ValueError) else {'error':'Adresseforslaget kunne ikke beregnes. Prøv igen.'}
            try:self.send(payload,status=400 if isinstance(error,ValueError) else 500)
            except (BrokenPipeError,ConnectionResetError,TimeoutError):pass

    def profile_login(self):
        try:
            if self.headers.get('Content-Type','').split(';')[0]!='application/json':raise ValueError()
            length=int(self.headers.get('Content-Length',0))
            if not 0<length<4096:raise ValueError()
            data=json.loads(self.rfile.read(length))
            token=self.server.accounts.login(data.get('name'),data.get('password'),self.client_address[0])
            self.send({'ok':True},headers={'Set-Cookie':self.server.profiles.cookie_header(token)})
        except (ValueError,TypeError,AttributeError,PermissionError):
            self.send({'error':'Forkert brugernavn eller adgangskode. Vent fem minutter efter gentagne forsøg.'},status=401)

    def profile_get(self,path):
        if path=='/api/profiles/since-login' and not self.server.profiles.enabled:
            # profile_get runs before the generic API token check. Preserve
            # the same CSRF/host/LAN boundary for the profile-less route.
            if not self.allowed(token=True):return True
            from profile_recap import recap
            runtime=self.server.profiles
            if self.server.access:
                previous,current=self.server.access.login_window(self.headers.get('Cookie'))
            else:
                previous,current=runtime.native_login_window()
            self.send(recap(runtime,{'permissions':PERMISSIONS,'id':None},previous,current,False))
            return True
        if not self.server.profiles.enabled:return False
        runtime=self.server.profiles;token=self.profile_token()
        if path=='/api/profiles/since-login':
            from profile_recap import recap
            previous,current,forced=runtime.accounts.login_window(token)
            self.send(recap(runtime,self.profile_user,previous,current,forced));return True
        if path=='/api/profiles/guide':
            self.send(self.server.accounts.guide_current(token));return True
        if path=='/api/profiles/backup':
            from profile_recovery import backup_value
            self.send(backup_value(self.server.accounts),headers={'Content-Disposition':'attachment; filename="LTM-kontobackup.json"'});return True
        if path=='/api/profiles/session':
            self.send({'user':{k:v for k,v in self.profile_user.items() if k!='permissions'},'permissions':sorted(self.profile_user['permissions']),'enabled':True});return True
        if path=='/api/profiles/admin':
            from copy import deepcopy
            overview=runtime.accounts.overview(token)
            runtime.bases.limit_session(token)
            edit=runtime.bases.create(token,'accounts','accounts',{'id':'accounts','data':deepcopy(runtime.accounts.data)})
            self.send({**overview,'permissions':sorted(PERMISSIONS),'edit_snapshot':edit});return True
        if path=='/api/profiles/online':
            q=parse_qs(urlsplit(self.path).query)
            result=(runtime.accounts.online_with_events(token,q.get('epoch',[''])[0],q.get('after',[''])[0])
                    if q.get('events')==['1'] else runtime.accounts.online(token))
            self.send(result);return True
        if path=='/api/profiles/conflicts':
            self.send(runtime.reviews.list(token));return True
        return False

    def profile_post(self,path,data):
        runtime=self.server.profiles;token=self.profile_token()
        if path=='/api/profiles/activate':
            if runtime.enabled:raise PermissionError()
            if data.get('confirmation')!='AKTIVÉR PROFILER':raise ValueError('Skriv AKTIVÉR PROFILER for at bekræfte.')
            self.server.accounts.bootstrap(data.get('name'),data.get('password'))
            self.send({'ok':True,'login_required':True});return True
        if path=='/api/profiles/since-login/ack' and (data.get('mark_read') is True or data.get('claim_popup') is True or 'popup_rendered' in data):
            from profile_recap import acknowledge_popup, claim_popup, mark_read
            def receipt(user,previous,current,forced=False,token=None):
                if data.get('claim_popup') is True:
                    return claim_popup(runtime,user,current,data.get('login_at'),data.get('version'),
                                       data.get('history') is True,data.get('news') is True,data.get('owner'),previous,forced)
                if 'popup_rendered' in data:
                    return {'ok':acknowledge_popup(runtime,user,current,data.get('login_at'),data['popup_rendered'])}
                mark_read(runtime,user,current,data.get('login_at'),token)
                return {'ok':True}
            if runtime.enabled:
                with runtime.accounts.authorized_session(token) as user:
                    previous,current,forced=runtime.accounts.login_window(token)
                    response=receipt(user,previous,current,forced,token)
            else:
                if self.server.access:
                    previous,current=self.server.access.login_window(self.headers.get('Cookie'))
                else:
                    previous,current=runtime.native_login_window()
                response=receipt({'permissions':PERMISSIONS,'id':None},previous,current)
            self.send(response);return True
        if not runtime.enabled:return False
        if path=='/api/profiles/since-login/reset':
            runtime.accounts.reset_recap(token,data.get('user_id'))
            self.send({'ok':True});return True
        if path=='/api/profiles/since-login/ack':
            runtime.accounts.acknowledge_recap(token,data.get('login_at'))
            self.send({'ok':True});return True
        if path=='/api/profiles/edit-base':
            self.send({'snapshot':runtime.bases.fork(data.get('snapshot'),token)});return True
        if path=='/api/profiles/edit-base/release':
            runtime.bases.discard(data.get('snapshot'),token)
            self.send({'ok':True});return True
        if path=='/api/profiles/backup/preview':
            from profile_recovery import parsed_backup
            try:self.server.accounts.confirm_password(token,data.get('password'),self.client_address[0])
            except PermissionError:raise ValueError('Adgangskoden kunne ikke bekræftes. Kontrollér den, eller vent fem minutter efter gentagne forsøg.') from None
            if len(json.dumps(data.get('backup')).encode())>8*1024*1024:raise ValueError('Vælg en kontobackup på højst 8 MB i appen. Større filer gendannes med det lokale værktøj.')
            backup=parsed_backup(data.get('backup'))
            runtime.bases.limit_session(token)
            snapshot=runtime.bases.create(token,'account-restore','accounts',{'id':'accounts','data':backup,'generation':self.server.accounts.generation,'until':time.monotonic()+300})
            self.send({'snapshot':snapshot,'users':len(backup['users']),'roles':len(backup['roles'])});return True
        if path=='/api/profiles/backup/apply':
            if data.get('confirmation')!='GENDAN KONTI':raise ValueError('Skriv GENDAN KONTI for at bekræfte.')
            from profile_recovery import restore_value
            with runtime.bases.claim(data.get('snapshot'),token,'account-restore','accounts') as snapshot:
                if snapshot['until']<time.monotonic() or snapshot['generation']!=self.server.accounts.generation:raise ValueError('Konti eller roller er ændret, eller forhåndsvisningen er udløbet. Kontrollér filen igen.')
                restore_value(self.server.accounts,snapshot['data'])
                runtime.bases.clear()
                self.send({'ok':True,'login_required':True});return True
        if path=='/api/profiles/conflicts/resolve':
            runtime.reviews.resolve(token,data)
            self.send({'ok':True,'login_required':token not in self.server.accounts.sessions});return True
        if path in ('/api/profiles/roles/save','/api/profiles/users/save'):
            module='roles' if '/roles/' in path else 'users'
            with runtime.bases.claim(data.get('edit_snapshot'),token,'accounts','accounts') as snapshot:
                base=snapshot['data'][module].get(data.get('id'))
                if data.get('id') and base is None:raise ValueError('Åbn brugeren eller rollen igen.')
                if module=='roles':ident=self.server.accounts.save_role(token,data.get('name'),data.get('permissions'),data.get('id'),base=base,language=data.get('language'),desk_only=data.get('desk_only'))
                else:ident=self.server.accounts.save_user(token,data.get('name'),data.get('roles'),data.get('id'),data.get('disabled',False),data.get('password'),base=base)
                self.send({'id':ident});return True
        if path=='/api/profiles/guide/preview':
            from profile_features import STEPS
            from copy import deepcopy
            user=self.server.accounts.data['users'].get(data.get('user_id'))
            if not user:raise ValueError('Account not found')
            runtime.accounts.require_user_edit(token,user,user['roles'])
            rights=self.server.accounts._permissions(self.server.accounts.data,user)
            self.send({'preview':True,'steps':[deepcopy(s) for s in STEPS if set(s['requires'])<=rights]});return True
        if path=='/api/profiles/guide/assign':
            assigned=self.server.accounts.guide_assign(token,data.get('user_id'),data.get('kind'),data.get('expected_assignment'))
            self.send({'ok':True,'assigned':assigned});return True
        if path=='/api/profiles/guide/replay':
            self.send(self.server.accounts.guide_replay(token));return True
        if path=='/api/profiles/guide/progress':
            self.send(self.server.accounts.guide_progress(token,data.get('run_id'),data.get('request_id'),data.get('step_id')));return True
        if path=='/api/profiles/heartbeat':
            if 'presence_tab' in data:
                accounts=self.server.accounts
                closed=data.get('presence_closed',False)
                response={'ok':False}
                with accounts.lock:
                    returned=accounts.presence_pulse(token,data.get('presence_tab'),data.get('presence_visible'),closed)
                    accepted=returned is not None
                    if accepted:
                        changed=returned is True and accounts.record_recap_return(token)
                        accounts.record_recap_contact(token,flush=closed is True)
                        response={'ok':True,'recap_changed':changed,'recap_visit_at':accounts.recap_return_at(token)}
                self.send(response,status=200 if accepted else 400)
                return True
            self.server.accounts.heartbeat(token)
            runtime.bases.keep_workspace_alive(token,data.get('edit_bases'))
            status={'ok':True,'language':self.profile_user['language'],'desk_only':self.profile_user['desk_only'],'permissions':sorted(self.profile_user['permissions']),'auth_revision':self.server.accounts.generation,
                    'conflicts':len(runtime.workspace.conflicts(token))+(len(self.server.accounts.reviews(token)) if {'users.manage','roles.manage'} & self.profile_user['permissions'] else 0)}
            from desk_schedule import cover_view
            with self.server.store.lock:
                status['desk_cover']=cover_view(self.server.store,self.server.accounts,self.profile_user)
            if 'notes.view' in self.profile_user['permissions']:
                # Return only this account's count, never other users' task data.
                from profile_features import personal_open_task_count
                from datetime import date
                with self.server.store.lock:
                    status['my_open_tasks']=personal_open_task_count(self.server.store.all('notes'),date.today().isoformat(),self.profile_user['id'])
            self.send(status);return True
        if path=='/api/profiles/intro/complete':
            self.server.accounts.complete_intro(token);self.send({'ok':True});return True
        if path=='/api/profiles/conflicts/acknowledge':
            if str(data.get('id','')).startswith('account-review-'):
                self.server.accounts.acknowledge_review(token,data.get('id'));self.send({'changed':True});return True
            self.send({'changed':runtime.workspace.acknowledge_conflict(token,data.get('id'))});return True
        return False
