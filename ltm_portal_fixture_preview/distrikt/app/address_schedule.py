"""Durable HA address-check task. Only complete snapshots can propose removals."""
import copy
import re
import threading
import time
import uuid
from datetime import datetime, timedelta, timezone
from admin_store import signature
from address_provider import selected, external_data_enabled
from overture_licenses import REVIEWED_RELEASE
from runtime_pressure import resource_pressure

RECORD='address-check-task'

def utcnow():return datetime.now(timezone.utc)
def iso(value):return value.isoformat(timespec='seconds')
def next_night(current,days,clock):
    # Use the host's HA-configured local timezone, including its DST rules.
    local=current.astimezone();hour,minute=map(int,clock.split(':'))
    day=local.date()+timedelta(days=days)
    naive=datetime.combine(day,datetime.min.time()).replace(hour=hour,minute=minute)
    return iso(naive.astimezone(timezone.utc))

class AddressSchedule:
    def __init__(self,store,downloads,available=False,clock=utcnow,pressure=None):
        self.store=store;self.downloads=downloads;self.available=available;self.clock=clock
        self.pressure=pressure if pressure is not None else lambda:resource_pressure()['high']
        self.lock=threading.RLock();self.stop=threading.Event();self.thread=None;self.job=None
    def row(self):return copy.deepcopy(self.store.get('settings',RECORD) or {'id':RECORD,'entity':'address_task','enabled':False,'days':7,'time':'02:00','status':'idle'})
    def status(self):
        with self.store.lock:
            row=self.row();row['available']=self.available
            row['selected_provider']=selected(self.store)
            if row['selected_provider']!=row.get('provider','danish') and row.get('enabled'):
                row['status']='paused';row['message']='Adressekontrollen er sat på pause efter skift af adressekilde. Gem tidsplanen for den valgte kilde.'
            if not external_data_enabled(self.store) and row.get('enabled'):
                row['status']='paused';row['message']='Ekstern datahentning er slået fra. Tidsplanen er bevaret.'
            row['pending']=self.store.geo_info().get('changes',0)
            if self.job:
                job=self.downloads.status(self.job)
                row['progress']={k:job[k] for k in ('completed','total','received_count') if k in job}
        return row
    def busy(self):
        with self.store.lock:return bool(self.row().get('run')) and (external_data_enabled(self.store) or bool(self.job and self.downloads.status(self.job)['status']=='running'))
    def configure(self,data):
        with self.lock:
            if not self.available:raise ValueError('Automatisk adressekontrol findes på Home Assistant.')
            enabled=data.get('enabled');days=data.get('days');clock=data.get('time')
            if type(enabled)!=bool or type(days)!=int or not 1<=days<=30 or not isinstance(clock,str) or not re.fullmatch(r'(?:[01]\d|2[0-3]):[0-5]\d',clock):
                raise ValueError('Vælg 1–30 dage og et gyldigt klokkeslæt.')
            with self.store.transaction():
                row=self.row()
                if row.get('run'):
                    if enabled:raise ValueError('Vent på den igangværende adressekontrol, før tidsplanen ændres.')
                    row.update(enabled=False,status='stopping',message='Stopper efter det aktuelle opslag…');self.store.put('settings',row)
                    self.downloads.cancel_event.set()
                    return {'ok':True}
                provider=selected(self.store)
                if enabled and provider=='manual':raise ValueError('Vælg en automatisk adressekilde først.')
                if enabled and not self.store.main_boundary():raise ValueError('Gem den samlede distriktsgrænse før automatisk adressekontrol.')
                if enabled and provider=='danish' and not self.downloads.address_source.status().get('configured'):raise ValueError('Forbind Datafordeleren under Kortdata først.')
                if enabled and provider=='overture':
                    from overture_preview import available
                    if not available():raise ValueError('Overture-klienten er ikke installeret i denne version.')
                row.update(provider=provider,enabled=enabled,days=days,time=clock,status='scheduled' if enabled else 'idle',next_due=next_night(self.clock(),0,clock))
                row.pop('retry_at',None);row.pop('last_problem',None)
                if row['next_due']<=iso(self.clock()):row['next_due']=next_night(self.clock(),1,clock)
                self.store.put('settings',row)
            return {'ok':True}
    def start(self):
        if self.available and self.thread is None:
            self.thread=threading.Thread(target=self.loop,daemon=True);self.thread.start()
    def close(self):
        self.stop.set()
        if self.thread:self.thread.join(timeout=3)
        if self.job:
            self.downloads.cancel_event.set()
            until=time.monotonic()+125
            while self.downloads.status(self.job)['status']=='running' and time.monotonic()<until:threading.Event().wait(.1)
    def loop(self):
        while not self.stop.is_set():
            try:self.tick()
            except Exception:
                # Never log credentials/provider payloads. Retry after restart or transient local errors.
                pass
            self.stop.wait(10)
    def tick(self):
        if not self.available:return
        with self.lock:
            current=self.clock()
            with self.store.lock:row=self.row()
            if not external_data_enabled(self.store):return
            if not row.get('enabled'):
                if row.get('run'):
                    if self.job and self.downloads.status(self.job)['status']=='running':return
                    self.job=None
                    with self.store.transaction():
                        row=self.row();row.pop('run',None);row.update(status='idle',message='Automatisk adressekontrol er slået fra.');self.store.put('settings',row)
                return
            provider=row.get('provider','danish')
            international=provider=='overture'
            if self.job:
                job=self.downloads.status(self.job)
                if job['status']=='running':return
                self.job=None
                result=job.get('result') or {}
                finished=result.get('scan_finished') if international else result.get('complete')
                if job['status']=='done' and finished:
                    with self.store.transaction():
                        row=self.row();run=row.pop('run',{})
                        counts={kind:0 for kind in ('new','changed','retired')}
                        for a in self.store.all('geo'):
                            if a.get('entity')=='address_change' and a.get('check_run')==run.get('id'):counts[a['kind']]+=1
                        row.update(status='complete',completed_at=iso(current),last_result=counts,message=('Adressekontrollen er færdig. Gennemgå og godkend ændringerne.' if sum(counts.values()) else 'Adressekontrollen er færdig. Ingen nye adresseændringer fundet.'),next_due=next_night(current,row['days'],row['time']))
                        if international:
                            row.update(last_release=run.get('overture_release'),last_boundary_key=run.get('boundary_key'),
                                       identity_conflicts=result.get('identity_conflicts',0))
                        for key in ('retry_at','retry_reason','retry_streak','last_problem'):row.pop(key,None)
                        self.store.put('settings',row)
                    return
                with self.store.transaction():
                    row=self.row();run=row.get('run',{})
                    if international:
                        from overture_download import CHECKPOINT_ID
                        manifest=self.store.get('geo',CHECKPOINT_ID) or {}
                        done=manifest.get('completed',0) if manifest.get('check_run')==run.get('id') else 0
                    else:
                        manifest=self.store.get('geo','main-boundary-download') or {}
                        done=sum(t.get('status')=='done' for t in manifest.get('tiles',[]))
                    streak=1 if done>run.get('completed_tiles',0) else row.get('retry_streak',0)+1
                    run['completed_tiles']=done
                    retry=result.get('retry') or {}
                    retry={**retry,**{key:job[key] for key in ('reason','retryable','retry_after') if key in job}}
                    reason=job.get('reason') or retry.get('reason','interrupted')
                    source_delay=max(0,min(31*86400,int(job.get('retry_after') or retry.get('retry_after') or 0)))
                    delay=0 if streak<=3 else min(3600,60*2**min(streak-4,6))
                    if retry.get('retryable') is False:delay=max(delay,3600)
                    if reason=='budget':delay=max(delay,900);run.pop('cycle_started',None)
                    if reason=='pressure':delay=max(delay,60)
                    if job.get('status')=='paused' and reason=='interrupted':delay=max(delay,900)
                    delay=max(delay,source_delay)
                    problem=job.get('message') if job.get('status') in ('error','paused') else next(iter(result.get('warnings') or []),'Et udsnit er ikke færdigt endnu.')
                    message=('Et midlertidigt problem genprøves ved næste kontroltrin. Færdige udsnit er bevaret.' if delay==0 else 'Adressekontrollen holder en kort pause før næste forsøg. Færdige udsnit er bevaret.')
                    row.update(status='waiting',attempt=row.get('attempt',0)+1,retry_streak=streak,retry_reason=reason,retry_at=iso(current+timedelta(seconds=delay)),last_problem=str(problem)[:500],message=message)
                    self.store.put('settings',row)
                return
            if provider not in ('danish','overture') or selected(self.store)!=provider:return
            if row.get('retry_at','')>iso(current):return
            if not row.get('run') and row.get('next_due','9999')>iso(current):return
            if self.pressure():
                with self.store.transaction():
                    row=self.row();row.update(status='waiting',retry_reason='pressure',retry_at=iso(current+timedelta(seconds=60)),message='Systemet er under vedvarende ressourcepres. Kontrollens fremdrift bevares; prøver igen efter en kort pause.');self.store.put('settings',row)
                return
            # The shared Downloads reservation rejects simultaneous interactive work.
            with self.downloads.lock:
                if self.downloads.active:return
            with self.store.transaction():
                row=self.row();boundary=self.store.main_boundary()
                if not boundary:return
                key=signature(boundary['points']);run=row.get('run')
                if run and (run['boundary_key']!=key or (international and run.get('overture_release')!=REVIEWED_RELEASE)):
                    row.pop('run',None);row.update(status='waiting',next_due=next_night(current,1,row['time']),message='Grænsen eller kildeversionen er ændret. En ny kontrol køres næste nat.');self.store.put('settings',row);return
                if not run and international and row.get('last_release')==REVIEWED_RELEASE and row.get('last_boundary_key')==key:
                    row.update(status='scheduled',next_due=next_night(current,row['days'],row['time']),
                               message='Området er allerede kontrolleret mod den gennemgåede Overture-version.')
                    self.store.put('settings',row);return
                if not run:
                    run={'id':uuid.uuid4().hex,'boundary_key':key}
                    if international:run['overture_release']=REVIEWED_RELEASE
                    row.update(run=run,attempt=0,retry_streak=0,started_at=iso(current))
                cycle=datetime.fromisoformat(run.get('cycle_started',iso(current)))
                remaining=10800-(current-cycle).total_seconds()
                if remaining<=0:
                    run.pop('cycle_started',None);row.update(status='waiting',retry_reason='budget',retry_at=iso(current+timedelta(minutes=15)),message='Arbejdsrundens tidsgrænse er nået. Færdige udsnit bevares; kontrollen fortsætter efter en kort pause.');self.store.put('settings',row);return
                run.setdefault('cycle_started',iso(current))
                manifest=self.store.get('geo','main-boundary-download') or {}
                refresh=manifest.get('check_run')!=run['id']
                row.update(status='running',message='Kontrollerer adresser indenfor den samlede grænse…');row.pop('retry_at',None);self.store.put('settings',row)
            try:self.job=self.downloads.start('boundary',{'refresh':refresh,'review_all':True,'check_run':run['id'],'max_seconds':remaining,'_provider':provider})['job_id']
            except ValueError:
                with self.store.transaction():
                    row=self.row();row.update(status='waiting',retry_at=iso(current+timedelta(seconds=10)),message='En anden hentning er startet. Kontrollens fremdrift bevares.');self.store.put('settings',row)
