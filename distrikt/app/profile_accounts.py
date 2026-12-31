"""Local accounts, configurable roles and session authorization for LTM."""
import hashlib
import hmac
import json
import os
import secrets
import threading
import time
import unicodedata
import uuid
from collections import deque
from copy import deepcopy
from datetime import datetime,timezone
from login_window import window_at, restore_window, preceding_visit, RecapContacts
from concurrent_edits import reconcile
from pathlib import Path
from contextlib import contextmanager

from access import write_private
from remembered_sessions import RememberedSessions, REMEMBER_LIFETIME
from profile_features import GuideAccounts,DASHBOARD_LEGACY,REPORT_LEGACY

SPLIT_PERMISSIONS = {
    'loans.manage': {'folder.manage', 'loans.issue', 'loans.return'},
    'publishers.manage': {'publishers.delete'},
    'cards.edit': {'print.approve', 'cards.front_text'},
    'history.edit': {'history.cleanup'},
}
# Migrated once. Newly saved roles select each permission independently.
GRANULAR_PERMISSIONS = {
    'loans.view': {'activity.recap','publishers.phone_view'},
    'loans.manage': {'loans.reminders','loans.delete'},
    'cards.edit': {'cards.bulk','cards.numbering','cards.import'},
    'publishers.manage': {'publishers.import','publishers.phone','publishers.phone_view'},
    'notes.edit': {'notes.complete','notes.delete','notes.reply_delete'},
    'users.manage': {'notes.assign','roles.manage'},
    'settings.manage': {'areas.manage','print.profiles','views.manage'},
    'ib.edit': {'ib.import','ib.bulk','ib.delete'},
    'history.edit': {'history.record_completion','history.delete'},
}
LEGACY_PERMISSIONS=frozenset(('cards.view','cards.edit','loans.manage','publishers.manage',
    'ib.view','ib.edit','history.view','settings.manage','users.manage','activity.view','presence.view',
    'notes.view','notes.edit','publishers.view','loans.view','history.edit',
    'geo.view','geo.edit','backup.export','backup.restore','backup.notify','connections.manage','sharing.manage','dashboard.view','reports.view'))
DESK_SCHEDULE_EDIT='desk_schedule.edit'
PERMISSIONS=LEGACY_PERMISSIONS.union(*SPLIT_PERMISSIONS.values(),*GRANULAR_PERMISSIONS.values(),{DESK_SCHEDULE_EDIT,'dashboard.statistics'})
PERMISSION_SCHEMA=6
DESK_PERMISSIONS=frozenset(('cards.view','loans.view','loans.manage','loans.issue','loans.return','publishers.view','dashboard.view'))

def can_see_recap(rights):
    return 'activity.recap' in rights or {'users.manage','roles.manage'}<=rights

SESSION_LIFETIME=12*60*60
ONLINE_WINDOW=90
PRESENCE_VISIBLE_SECONDS=15
PRESENCE_BACKGROUND_SECONDS=120
PRESENCE_HISTORY_LIMIT=200
KDF_ITERATIONS=600000


def _name(value):
    if not isinstance(value,str):raise ValueError('A name is required')
    value=unicodedata.normalize('NFKC',value).strip()
    if not value or len(value)>100:raise ValueError('A name is required')
    return value


def _secret(password,salt,iterations):
    return hashlib.pbkdf2_hmac('sha256',password.encode('utf-8'),bytes.fromhex(salt),iterations).hex()


def _credential(password):
    if not isinstance(password,str) or not 12<=len(password)<=1024:raise ValueError('Password must contain 12–1024 characters')
    salt=secrets.token_hex(24)
    return {'salt':salt,'hash':_secret(password,salt,KDF_ITERATIONS),'iterations':KDF_ITERATIONS}


class ProfileAccounts(GuideAccounts):
    def __init__(self,root,clock=time.monotonic,*,load=True,wall_clock=time.time,allow_remembered=True):
        self.allow_remembered=allow_remembered
        self.root=Path(root);self.path=self.root/'profiles.json';self.clock=clock;self.wall_clock=wall_clock
        self.remembered=RememberedSessions(root,'profiles-beta' if os.environ.get('LTM_CHANNEL')=='beta' else 'profiles',clock=wall_clock)
        self.lock=threading.RLock();self.sessions={};self.attempts={};self.account_attempts={};self.generation=0
        self.recap_contacts=RecapContacts(self.root/('login-contacts-beta.json' if os.environ.get('LTM_CHANNEL')=='beta' else 'login-contacts-stable.json'))
        self.presence_tabs={};self.presence_present=set();self.presence_left=set();self.presence_departed=set();self.presence_stale={}
        self.presence_events=deque(maxlen=PRESENCE_HISTORY_LIMIT);self.presence_sequence=0;self.presence_epoch=uuid.uuid4().hex
        channel='beta' if os.environ.get('LTM_CHANNEL')=='beta' else 'stable'
        self.presence_history_path=self.root/f'presence-history-{channel}.json'
        if load:self._load_presence_history()
        self.data=json.loads(self.path.read_text(encoding='utf-8')) if load and self.path.exists() else {'users':{},'roles':{},'permission_schema':PERMISSION_SCHEMA}
        if self.data['users'] and self.data.get('permission_schema')!=PERMISSION_SCHEMA:self._write(self._copy())

    def _write(self,data):
        if 'permission_schema' not in data:
            # Upgrade once: only prior full administrators keep all rights.
            # The marker preserves an administrator's later opt-out on restart.
            previous=LEGACY_PERMISSIONS-{'backup.notify','dashboard.view','reports.view'}
            for role in data['roles'].values():
                if previous<=set(role['permissions']):role['permissions']=sorted(set(role['permissions'])|{'backup.notify'})
            data['permission_schema']=2
        if data.get('permission_schema')==2:
            for role in data['roles'].values():
                rights=set(role['permissions'])
                if DASHBOARD_LEGACY<=rights:rights.add('dashboard.view')
                if REPORT_LEGACY<=rights:rights.add('reports.view')
                role['permissions']=sorted(rights)
            # Preserve actual unions, including disabled accounts for reactivation.
            # Compatibility access lives only in ordinary, visible editable roles.
            compatibility={}
            for user in data['users'].values():
                rights={p for role in user['roles'] for p in data['roles'][role]['permissions']}
                extra=frozenset(p for p,needed in [('dashboard.view',DASHBOARD_LEGACY),('reports.view',REPORT_LEGACY)] if needed<=rights and p not in rights)
                if not extra:continue
                if extra not in compatibility:
                    ident='role-'+uuid.uuid4().hex
                    name='Bevaret oversigtsadgang '+ident[-8:]
                    data['roles'][ident]={'id':ident,'name':name,'permissions':sorted(extra)}
                    compatibility[extra]=ident
                user['roles'].append(compatibility[extra])
            data['permission_schema']=3
        for schema, additions in ((3,SPLIT_PERMISSIONS),(4,GRANULAR_PERMISSIONS),(5,{'dashboard.view':{'dashboard.statistics'}})):
            if data.get('permission_schema')!=schema:continue
            def upgrade(permissions):
                rights=set(permissions)
                for previous, added in additions.items():
                    if previous in rights:
                        rights.update(added)
                return sorted(rights)
            for role in data['roles'].values():
                role['permissions']=upgrade(role['permissions'])
                if schema==4 and role.get('desk_only') and 'activity.recap' not in role['permissions']:
                    role['permissions'].append('activity.recap')
                    role['permissions'].sort()
                if schema==5 and role.get('desk_only') and 'dashboard.statistics' not in role['permissions']:
                    role['permissions'].append('dashboard.statistics')
                    role['permissions'].sort()
            for review in data.get('reviews', []):
                if review.get('field')=='permissions':
                    for version in ('base', 'saved', 'incoming'):
                        value=review[version]
                        if value['present'] and isinstance(value['value'], list):
                            value['value']=upgrade(value['value'])
            data['permission_schema']=schema+1
        self.root.mkdir(mode=0o700,parents=True,exist_ok=True)
        os.chmod(self.root,0o700)
        write_private(self.path,data)
        self.data=data
        self.generation+=1

    def _copy(self):return json.loads(json.dumps(self.data))

    def _permissions(self,data,user):
        if not user or user.get('disabled'):return set()
        roles = [data['roles'].get(ident,{}) for ident in user['roles']]
        if any(role.get('desk_only') for role in roles):
            allowed=set(DESK_PERMISSIONS)
            if any(role.get('desk_only') and 'activity.recap' in role['permissions'] for role in roles):
                allowed.add('activity.recap')
            if any(role.get('desk_only') and 'dashboard.statistics' in role['permissions'] for role in roles):
                allowed.add('dashboard.statistics')
            for role in roles:
                rights=set(role.get('permissions',[]))
                if DESK_SCHEDULE_EDIT in rights and (role.get('desk_only') or rights<=DESK_PERMISSIONS|{DESK_SCHEDULE_EDIT,'activity.recap'}):
                    allowed.add(DESK_SCHEDULE_EDIT)
                    break
            return allowed
        return {p for role in roles for p in role.get('permissions',[]) if p in PERMISSIONS}

    def _require_admin_remaining(self,data):
        required={'users.manage','roles.manage'}
        if not any(required<=self._permissions(data,user) for user in data['users'].values()):
            raise ValueError('At least one active account must manage users and roles')

    def _role_list(self,data,roles):
        if not isinstance(roles,list) or not roles or any(not isinstance(r,str) or r not in data['roles'] for r in roles):
            raise ValueError('Select existing roles')
        return list(dict.fromkeys(roles))

    @staticmethod
    def _credential_id(user):
        return hashlib.sha256((user['salt']+user['hash']).encode()).hexdigest()

    def _session(self,token):
        session=self.sessions.get(token);now=self.clock()
        if not session or session['expires']<=now:
            self.sessions.pop(token,None)
            session=None
            record=self.remembered.get(token) if self.allow_remembered else None
            user=self.data['users'].get(record['user']) if record else None
            if (user and not user.get('disabled')
                    and hmac.compare_digest(record['credential'],self._credential_id(user))):
                remaining=record['until']-self.wall_clock()
                if remaining>0:
                    session={'user':user['id'],'expires':now+remaining,'seen':now,'remembered_credential':record['credential'],
                             'guide_assignment':deepcopy(record.get('assignment')),
                             'login_window':restore_window(record.get('login_window'))}
                    self.sessions[token]=session
            if not session:raise PermissionError('Sign in again')
        user=self.data['users'].get(session['user'])
        if (not user or user.get('disabled') or
                (session.get('remembered_credential') and not hmac.compare_digest(session['remembered_credential'],self._credential_id(user)))):
            self.sessions.pop(token,None);raise PermissionError('Sign in again')
        return session,user

    def authorize(self,token,permission):
        with self.lock:
            session,user=self._session(token)
            if permission not in self._permissions(self.data,user):raise PermissionError('Permission denied')
            session['seen']=self.clock()
            return user['id']

    @contextmanager
    def authorized_session(self,token):
        """Hold current session/rights stable through a local data operation.

        Lock order is accounts, then Store. Never acquire this while holding a
        Store lock. Returned values are copies and cannot grant permissions.
        """
        with self.lock:
            session,user=self._session(token)
            session['seen']=self.clock()
            roles = [self.data['roles'][ident] for ident in user['roles']]
            languages = {role.get('language') for role in roles}
            yield {'desk_only':any(role.get('desk_only') for role in roles),
                   'language':next((lang for lang in ('da','en') if lang in languages),''),
                   'id':user['id'],'name':user['name'],'onboarded':bool(user.get('onboarded')),'revision':self.generation,
                   'permissions':frozenset(self._permissions(self.data,user))}

    def bootstrap(self,name,password):
        """Caller must first prove control of the existing installation."""
        with self.lock:
            if self.data['users']:raise ValueError('Accounts already exist')
            name=_name(name);cred=_credential(password);data=self._copy()
            role='role-'+uuid.uuid4().hex;ident='user-'+uuid.uuid4().hex
            data['roles'][role]={'id':role,'name':'Administrator','permissions':sorted(PERMISSIONS)}
            data['users'][ident]={'id':ident,'name':name,'roles':[role],'disabled':False,**cred}
            self._write(data);return ident

    def login(self,name,password,client,*,remember=False,_verify_only=False):
        if type(remember) is not bool:raise ValueError('Invalid remember option')
        remember=remember and self.allow_remembered
        with self.lock:
            if not isinstance(client,str) or not client or len(client)>100:raise ValueError('Invalid client')
            now=self.clock()
            name=unicodedata.normalize('NFKC',name if isinstance(name,str) and len(name)<=100 else '').strip().casefold()
            account=hashlib.sha256(name.encode('utf-8')).hexdigest()
            # Never evict an active rate-limit entry merely because many names
            # or clients were supplied; discard expired entries, then fail closed.
            for bucket,key in ((self.attempts,client),(self.account_attempts,account)):
                if len(bucket)>=1000 and key not in bucket:
                    for old in list(bucket):
                        if not any(t>now-300 for t in bucket[old]):del bucket[old]
                    if len(bucket)>=1000:raise PermissionError('Try again later')
            attempts=[t for t in self.attempts.get(client,[]) if t>now-300]
            account_attempts=[t for t in self.account_attempts.get(account,[]) if t>now-300]
            if len(attempts)>=8 or len(account_attempts)>=8:raise PermissionError('Try again later')
            attempts.append(now);account_attempts.append(now)
            self.attempts[client]=attempts;self.account_attempts[account]=account_attempts
            user=next((u for u in self.data['users'].values() if u['name'].casefold()==name),None)
            # Perform the same KDF for unknown users; do not reveal which part failed.
            salt=user['salt'] if user else '00'*24
            iterations=user['iterations'] if user else KDF_ITERATIONS
            if type(iterations) is not int or not 100000<=iterations<=2000000:raise ValueError('Invalid credential settings')
            actual=_secret(password if isinstance(password,str) and len(password)<=1024 else '',salt,iterations)
            valid=hmac.compare_digest(actual,user['hash'] if user else '00'*32)
            if not user or user.get('disabled') or not valid:raise PermissionError('Incorrect login')
            self.attempts.pop(client,None);self.account_attempts.pop(account,None)
            if _verify_only:return user['id']
            last_login=user.get('last_login')
            contact=self.recap_contacts.last(user['id'],last_login)
            window=window_at(preceding_visit(last_login,user.get('last_logout'),contact),self.wall_clock())
            data=self._copy()
            data['users'][user['id']]['last_login']=window[1]
            token=secrets.token_urlsafe(40)
            # Do not advance the account marker if persisting the remembered
            # lease fails. A token is not disclosed until both writes succeed.
            if remember:
                self.remembered.issue(token,user['id'],self._credential_id(user),
                                      user.get('intro',{}).get('assigned'),login_window=window)
            try:
                write_private(self.path,data)
            except OSError:
                if remember:self.remembered.revoke(token)
                raise
            self.data=data
            self.sessions={k:v for k,v in self.sessions.items() if v['expires']>now}
            if len(self.sessions)>=100:self.sessions.pop(next(iter(self.sessions)))
            self.sessions[token]={'user':user['id'],'expires':now+(REMEMBER_LIFETIME if remember else SESSION_LIFETIME),'seen':now,'guide_assignment':deepcopy(user.get('intro',{}).get('assigned')),
                                  'login_window':window,
                                  **({'remembered_credential':self._credential_id(user)} if remember else {})}
            self._presence_event(user['id'],'login')
            return token

    def _recap_window(self,session,user):
        auth = restore_window(session.get('login_window'))
        if auth[1] is not None and auth[1] == user.get('last_login'):
            visit = self.recap_contacts.visit(user['id'],auth[1])
            if visit[1] is not None:return visit
        return auth

    def login_window(self,token):
        with self.lock:
            session,user=self._session(token)
            previous,current=self._recap_window(session,user)
            return previous,current,bool(session.get('recap_forced'))

    def recap_return_at(self,token):
        with self.lock:
            session,user=self._session(token)
            _,auth_at=restore_window(session.get('login_window'))
            if auth_at is not None and auth_at==user.get('last_login'):
                return self.recap_contacts.visit(user['id'],auth_at)[1]
            return None

    def record_recap_return(self,token):
        """Start a recap-only visit after presence observed a final-tab departure."""
        with self.lock:
            try:session,user=self._session(token)
            except PermissionError:return False
            _,auth_at=restore_window(session.get('login_window'))
            if auth_at is None or auth_at!=user.get('last_login'):return False
            try:return self.recap_contacts.reopen(user['id'],auth_at,self.wall_clock(),self.data['users'])
            except OSError:return False

    def record_recap_contact(self,token,*,flush=False):
        """A successful authenticated connection observed by the server, not a logout."""
        with self.lock:
            try:session,user=self._session(token)
            except PermissionError:return
            _,current=restore_window(session.get('login_window'))
            if current is None or current!=user.get('last_login'):return
            try:self.recap_contacts.record(user['id'],current,self.wall_clock(),self.data['users'],flush=flush)
            except OSError:pass # Recap persistence must not affect authenticated use.

    def reset_recap(self,token,ident):
        """Compatibility for the old modal: replay only an actual lease window."""
        with self.lock:
            self.authorize(token,'users.manage')
            user=self.data['users'].get(ident) if isinstance(ident,str) else None
            if not user:raise ValueError('Account not found')
            self.require_user_edit(token,user,user['roles'])
            if not can_see_recap(self._permissions(self.data,user)):
                raise ValueError('Brugeren skal have adgang til Sket siden sidst.')
            for session in self.sessions.values():
                if session['user']==ident and session['expires']>self.clock():
                    previous,current=self._recap_window(session,user)
                    if previous is not None and current is not None:
                        session['recap_forced']=True

    def acknowledge_recap(self,token,login_at):
        """Closing the old modal never consumes or moves a login interval."""
        with self.lock:
            session,user=self._session(token)
            _,current=self._recap_window(session,user)
            if can_see_recap(self._permissions(self.data,user)) and current is not None and login_at==current:
                session.pop('recap_forced',None)

    def logout(self,token):
        with self.lock:
            try:session,user=self._session(token)
            except PermissionError:session,user=None,None
            self.remembered.revoke(token)
            self.sessions.pop(token,None)
            if user:
                _,current=restore_window(session.get('login_window'))
                if current is not None and current==user.get('last_login'):
                    data=self._copy()
                    data['users'][user['id']]['last_logout']=window_at(current,self.wall_clock())[1]
                    try:self._write(data)
                    except OSError:pass # Recap persistence must not prevent sign-out.
                self._presence_event(user['id'],'logout')

    @staticmethod
    def _presence_deadline(row):
        _,seen,visible,closing=row
        return closing if closing is not None else seen+(PRESENCE_VISIBLE_SECONDS if visible else PRESENCE_BACKGROUND_SECONDS)

    def _presence_sweep(self,now):
        old_seen={};before=self.presence_tabs
        for row in before.values():
            ident=row[0];expires=self._presence_deadline(row)
            old_seen[ident]=max(expires,old_seen.get(ident,expires))
        self.presence_departed.intersection_update(self.sessions)
        self.presence_left.intersection_update(self.data['users'])
        self.presence_tabs={key:row for key,row in self.presence_tabs.items()
                            if now<self._presence_deadline(row) and key[0] in self.sessions
                            and self.sessions[key[0]]['expires']>now}
        self.presence_stale={key:ident for key,ident in self.presence_stale.items() if key[0] in self.sessions}
        for key,row in before.items():
            if key not in self.presence_tabs and key[0] in self.sessions:
                self.presence_stale[key]=row[0]
        while len(self.presence_stale)>1024:self.presence_stale.pop(next(iter(self.presence_stale)))
        states={}
        for ident,_,visible,_ in self.presence_tabs.values():
            if visible or ident not in states:states[ident]='online' if visible else 'background'
        for ident in sorted(self.presence_present-states.keys()):
            self.presence_departed.update(key[0] for key,owner in self.presence_stale.items() if owner==ident)
            left_at=min(now,old_seen.get(ident,now))
            if ident not in self.presence_left:
                self.presence_left.add(ident)
                self._presence_event(ident,'left',left_at)
        self.presence_present=set(states)
        return states

    def presence_pulse(self,token,tab,visible,closed=False):
        if not isinstance(tab,str) or len(tab)!=32 or any(ch not in '0123456789abcdef' for ch in tab) or type(visible) is not bool or type(closed) is not bool:
            return None
        with self.lock:
            _,user=self._session(token)
            now=self.clock()
            # Record the current tab before sweeping: a returning/same browser pulse
            # never creates a speculative sign-out/sign-in pair by itself.
            key=(token,tab)
            if closed:
                if key in self.presence_tabs:
                    ident,seen,was_visible,closing=self.presence_tabs[key]
                    if closing is None:self.presence_tabs[key]=(ident,seen,was_visible,now+3)
                self._presence_sweep(now)
                return False
            if key not in self.presence_tabs:self._presence_sweep(now)
            if key not in self.presence_tabs and len(self.presence_tabs)>=1024:return None
            if key in self.presence_tabs and self.presence_tabs[key][3] is not None:return False
            returned=token in self.presence_departed and key not in self.presence_stale
            self.presence_departed.discard(token)
            self.presence_stale.pop(key,None)
            self.presence_tabs[key]=(user['id'],now,visible,None)
            if visible and user['id'] in self.presence_left:
                self.presence_left.discard(user['id'])
                self._presence_event(user['id'],'returned')
            self.presence_present.add(user['id'])
            self._presence_sweep(now)
            return returned

    def _load_presence_history(self):
        try:rows=json.loads(self.presence_history_path.read_text(encoding='utf-8'))
        except (OSError,ValueError):return
        if not isinstance(rows,list):return
        now=self.clock()
        for row in rows[-self.presence_events.maxlen:]:
            if (not isinstance(row,list) or len(row)!=3 or not isinstance(row[0],str)
                or row[1] not in ('login','logout','left','returned') or type(row[2]) is not int
                or not 0<=row[2]<=8640000000000000):continue
            self.presence_sequence+=1
            self.presence_events.append((self.presence_sequence,now,row[0],row[1],row[2]))

    def _presence_event(self,ident,kind,at=None):
        if kind=='login':
            self.presence_left.discard(ident)
            self.presence_departed.difference_update(key for key,session in self.sessions.items() if session['user']==ident)
        if kind=='logout':
            # The explicit event already explains the absence when this was the last tab.
            if not any(row[0]==ident and key[0] in self.sessions and self.clock()<min(self.sessions[key[0]]['expires'],self._presence_deadline(row))
                       for key,row in self.presence_tabs.items()):
                self.presence_present.discard(ident)
                self.presence_left.discard(ident)
        self.presence_sequence+=1
        now=self.clock()
        at=now if at is None else at
        self.presence_events.append((self.presence_sequence,at,ident,kind,int((self.wall_clock()-max(0,now-at))*1000)))
        # Save only the bounded audit entries, never credentials, names or tab IDs.
        # A read-only disk must not prevent login or logout.
        try:
            write_private(self.presence_history_path,[(actor,event,wall) for _,_,actor,event,wall in self.presence_events])
        except OSError:pass

    def online_with_events(self,token,epoch='',after=''):
        with self.lock:
            users=self.online(token)  # Existing presence.view authorization.
            cursor=int(after) if isinstance(after,str) and after.isascii() and after.isdigit() and len(after)<=16 else -1
            now=self.clock();states=self._presence_sweep(now);events=[];history=[]
            oldest=self.presence_events[0][0] if self.presence_events else 1
            incremental=epoch==self.presence_epoch and oldest-1<=cursor<=self.presence_sequence
            for sequence,at,ident,kind,wall_time in self.presence_events:
                user=self.data['users'].get(ident)
                if not user or user.get('disabled'):continue
                event={'seq':sequence,'id':ident,'name':user['name'],'kind':kind,'at':wall_time,'recent':0<=now-at<=ONLINE_WINDOW}
                if not incremental:history.append(event)
                elif sequence>cursor:events.append(event)
            signed_in={session['user'] for session in self.sessions.values() if session['expires']>now}
            payload={'users':users,'events':events,'epoch':self.presence_epoch,'cursor':self.presence_sequence,'signed_in':len(signed_in),
                     'online_count':sum(status=='online' and ident in self.data['users'] and not self.data['users'][ident].get('disabled')
                                        for ident,status in states.items())}
            tracked={ident for _,_,ident,_,_ in self.presence_events}|set(states)
            payload['presence']=[{'id':ident,'name':self.data['users'][ident]['name'],'status':states.get(ident,'offline')}
                                 for ident in sorted(tracked)
                                 if ident in self.data['users'] and not self.data['users'][ident].get('disabled')]
            if not incremental:payload['history']=history
            return payload


    def _admin(self,token):self.authorize(token,'users.manage')

    def confirm_password(self,token,password,client):
        with self.lock:
            self._admin(token);_,user=self._session(token)
            return self.login(user['name'],password,client,_verify_only=True)

    def _review_account(self,data,module,old,proposed,base,actor):
        if base is None or old is None:return proposed
        if base.get('id')!=old['id']:raise ValueError('Åbn brugeren eller rollen igen.')
        def record(row):
            result=deepcopy(row)
            if module=='users':result['credential']={k:result.pop(k) for k in ('salt','hash','iterations')}
            return result
        fields={'name','permissions','language','desk_only'} if module=='roles' else {'name','roles','disabled','credential'}
        result=reconcile(record(base),record(old),record(proposed),fields)
        for conflict in result['conflicts']:
            reviews=data.setdefault('reviews',[])
            if len(reviews)>=5000:raise ValueError('Gennemgå de gemte kontorettelser før flere ændringer.')
            reviews.append({'id':'account-review-'+uuid.uuid4().hex,'module':module,'record_id':old['id'],
                'actor_id':actor,'at':datetime.now(timezone.utc).isoformat(timespec='microseconds'),
                **conflict,'resolved':False})
            # Changes to access rights/passwords do not silently win a collision.
            field=conflict['field']
            if field in record(old):result['record'][field]=deepcopy(record(old)[field])
            else:result['record'].pop(field,None)
        merged=result['record']
        if module=='users':merged.update(merged.pop('credential'))
        return merged

    def require_role_edit(self,token,current,proposed):
        ident=self.authorize(token,'roles.manage')
        _,user=self._session(token)
        rights=self._permissions(self.data,user)
        if 'users.manage' not in rights:
            for role in (current or {},proposed):
                if role.get('desk_only') or not set(role.get('permissions',()))<=rights:
                    raise PermissionError('Role exceeds delegated authority')
        return ident

    def save_role(self,token,name,permissions,ident=None,*,base=None,language=None,desk_only=None):
        with self.lock:
            self.authorize(token,'roles.manage');name=_name(name)
            if not isinstance(permissions,list) or any(p not in PERMISSIONS for p in permissions):raise ValueError('Unknown permission')
            data=self._copy()
            if ident is not None and ident not in data['roles']:raise ValueError('Role not found')
            ident=ident or 'role-'+uuid.uuid4().hex
            if ident not in data['roles'] and any(r['name'].casefold()==name.casefold() for r in data['roles'].values()):raise ValueError('Role name already exists')
            if any(r['id']!=ident and r['name'].casefold()==name.casefold() for r in data['roles'].values()):raise ValueError('Role name already exists')
            previous = base or data['roles'].get(ident,{})
            language = previous.get('language','') if language is None else language
            desk_only = previous.get('desk_only',False) if desk_only is None else desk_only
            if language not in ('','da','en') or type(desk_only) is not bool:
                raise ValueError('Ugyldige rolleindstillinger.')
            proposed={'id':ident,'name':name,'permissions':sorted(set(permissions))}
            if language:
                proposed['language']=language
            if desk_only:
                proposed['desk_only']=True
            current=data['roles'].get(ident)
            actor=self.require_role_edit(token,current,proposed)
            data['roles'][ident]=self._review_account(data,'roles',current,proposed,base,actor)
            if any(r['id']!=ident and r['name'].casefold()==data['roles'][ident]['name'].casefold() for r in data['roles'].values()):raise ValueError('Role name already exists')
            self._require_admin_remaining(data);self._write(data);return ident

    def _may_manage_roles(self,role_ids,rights):
        return all(set(self.data['roles'][ident]['permissions'])<=rights for ident in role_ids)

    def require_user_edit(self,token,current,role_ids):
        ident=self.authorize(token,'users.manage')
        _,actor=self._session(token)
        rights=self._permissions(self.data,actor)
        if 'roles.manage' not in rights and not self._may_manage_roles([*(current or {}).get('roles',[]),*role_ids],rights):
            raise PermissionError('Account exceeds delegated authority')
        return ident

    def save_user(self,token,name,roles,ident=None,disabled=False,password=None,*,base=None):
        with self.lock:
            self._admin(token);name=_name(name);data=self._copy();roles=self._role_list(data,roles)
            if type(disabled) is not bool:raise ValueError('Invalid account status')
            if ident is not None and ident not in data['users']:raise ValueError('Account not found')
            ident=ident or 'user-'+uuid.uuid4().hex;old=data['users'].get(ident)
            if any(u['id']!=ident and u['name'].casefold()==name.casefold() for u in data['users'].values()):raise ValueError('Account name already exists')
            if not old and password is None:raise ValueError('Choose an initial password')
            actor=self.require_user_edit(token,old,roles)
            credential=_credential(password) if password is not None else {k:old[k] for k in ('salt','hash','iterations')}
            proposed={'id':ident,'name':name,'roles':roles,'disabled':disabled,**credential,
                                  **({k:deepcopy(old[k]) for k in ('onboarded','intro','last_login','last_logout','recap_since','recap_last_since','recap_reset_at') if k in old} if old else {})}
            if old and base is not None and password is None:
                # No password field in the form means the editor did not change
                # the observed credential, even if another admin just reset it.
                proposed.update({k:base[k] for k in ('salt','hash','iterations')})
            data['users'][ident]=self._review_account(data,'users',old,proposed,base,actor)
            if any(u['id']!=ident and u['name'].casefold()==data['users'][ident]['name'].casefold() for u in data['users'].values()):raise ValueError('Account name already exists')
            self._require_admin_remaining(data)
            if disabled or password is not None:self.remembered.revoke_user(ident)
            self._write(data)
            if disabled or password is not None:self.sessions={k:v for k,v in self.sessions.items() if v['user']!=ident}
            return ident

    def overview(self,token):
        with self.lock:
            _,actor=self._session(token)
            rights=self._permissions(self.data,actor)
            if not {'users.manage','roles.manage'} & rights:raise PermissionError('Permission denied')
            data=self._copy()
            users=[{**{k:u[k] for k in ('id','name','roles','disabled')},'guide':{'onboarded':bool(u.get('onboarded')),'assigned':deepcopy(u.get('intro',{}).get('assigned')),'completed_assignment':u.get('intro',{}).get('completed_assignment','')}} for u in data['users'].values()]
            if 'roles.manage' not in rights:
                users=[user for user in users if self._may_manage_roles(user['roles'],rights)]
            roles=list(data['roles'].values())
            editable=[role['id'] for role in roles if 'roles.manage' in rights and (
                'users.manage' in rights or not role.get('desk_only') and set(role['permissions'])<=rights)]
            return {'users':users if 'users.manage' in rights else [],'roles':roles,'editable_roles':editable,
                    'assignable_roles':[role['id'] for role in roles if 'roles.manage' in rights or self._may_manage_roles([role['id']],rights)]}

    def _account_review_visible(self,row,rights):
        module=row['module']
        current=self.data[module].get(row['record_id'])
        if module=='roles':
            return 'roles.manage' in rights and ('users.manage' in rights or bool(
                current and not current.get('desk_only') and set(current['permissions'])<=rights))
        return 'users.manage' in rights and ('roles.manage' in rights or bool(
            current and self._may_manage_roles(current['roles'],rights)))

    def reviews(self,token):
        with self.lock:
            result=[]
            _,actor=self._session(token)
            rights=self._permissions(self.data,actor)
            for row in self.data.get('reviews',[]):
                if row.get('resolved') or not self._account_review_visible(row,rights):continue
                item=deepcopy(row)
                current=self.data[item['module']].get(item['record_id'],{})
                item['record_label']=('Bruger ' if item['module']=='users' else 'Rolle ')+current.get('name','')
                item['record_display']={'key':'Bruger {name}' if item['module']=='users' else 'Rolle {name}','name':current.get('name','')}
                item['current']={'present':item['field'] in current,'value':deepcopy(current.get(item['field']))}
                if item['field']=='credential':
                    for key in ('base','saved','incoming','current'):item[key]={'present':True,'value':'Adgangskodeændring (vises ikke)'}
                result.append(item)
            return result

    def acknowledge_review(self,token,ident):
        with self.lock:
            data=self._copy()
            row=next((r for r in data.get('reviews',[]) if r['id']==ident),None)
            _,actor=self._session(token)
            if not row or not self._account_review_visible(row,self._permissions(self.data,actor)):
                raise ValueError('Kontorettelsen findes ikke.')
            row.update(resolved=True,reviewed_by=actor['id'],reviewed_at=datetime.now(timezone.utc).isoformat())
            self._write(data)

    def online(self,token):
        with self.lock:
            self.authorize(token,'presence.view');now=self.clock();active={}
            for key in list(self.sessions):
                try:session,user=self._session(key)
                except PermissionError:continue
                if now-session['seen']<=ONLINE_WINDOW:active[user['id']]={'id':user['id'],'name':user['name']}
            return sorted(active.values(),key=lambda u:u['name'].casefold())

    def heartbeat(self,token):
        with self.lock:
            session,_=self._session(token);session['seen']=self.clock()

    def complete_intro(self,token):
        with self.lock:
            _,user=self._session(token)
            data=self._copy();data['users'][user['id']]['onboarded']=True;self._write(data)

    def recover_admin(self,name,password):
        """Local console only, with the application stopped and its file lock held."""
        with self.lock:
            name=_name(name);credential=_credential(password);data=self._copy()
            user=next((u for u in data['users'].values() if u['name'].casefold()==name.casefold()),None)
            ident=user['id'] if user else 'user-'+uuid.uuid4().hex
            role='role-'+uuid.uuid4().hex
            data['roles'][role]={'id':role,'name':'Gendannet administrator '+role[-8:],'permissions':sorted(PERMISSIONS)}
            data['users'][ident]={'id':ident,'name':name,'roles':[role],'disabled':False,**credential}
            self.remembered.clear()
            self._write(data);self.sessions.clear()
            return ident
