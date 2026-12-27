"""Portable snapshots and reviewed, transactional restores. No credentials are exported."""
import hashlib
import io
import json
import secrets
import shutil
import sqlite3
import tempfile
import time
import zipfile
from datetime import datetime, timezone
from pathlib import Path
from access import write_private_bytes
from store import MODULES,valid_day
from desktop_outbox import OutboxQuarantined
from task_images import validate_backup
from ui_errors import UIError

MAX_ARCHIVE=512*1024*1024
MAX_EXPANDED=1024*1024*1024
CORE={'settings','cards','publishers','loans','completions','ib','visits','maps','geo','ignored'}

def archive_limit_error():
    return UIError('Sikkerhedskopien må højst fylde 512 MB.')

def digest(store):
    h=hashlib.sha256()
    for module in MODULES:
        h.update(module.encode())
        for row in store.db.execute('SELECT id,payload,deleted_at,batch FROM '+store.alias(module)+'.records ORDER BY id'):
            h.update(json.dumps(tuple(row),ensure_ascii=False).encode())
    for row in store.db.execute('SELECT id,payload FROM notes.task_images ORDER BY id'):
        h.update(json.dumps(tuple(row),ensure_ascii=False).encode())
    return h.hexdigest()

def require_task_archive_access(notes,actor_id):
    from workflow_store import task_visible
    if any(not task_visible(note,actor_id) for note in notes):
        raise PermissionError('Du har ikke rettighed til denne handling.')


def require_store_archive_access(store,actor_id):
    with store.lock:
        require_task_archive_access(store.all('notes')+store.all('notes',deleted=True),actor_id)


def checked_safety_archive(path,actor_id):
    with path.open('rb') as source, zipfile.ZipFile(source) as archive:
        database=MODULES['notes']+'.sqlite3'
        if database in archive.namelist():
            with tempfile.TemporaryDirectory() as folder:
                target=Path(folder)/database
                with archive.open(database) as entry,target.open('wb') as output:
                    shutil.copyfileobj(entry,output,1024*1024)
                db=sqlite3.connect(target.as_uri()+'?mode=ro&immutable=1',uri=True)
                try:
                    db.execute('PRAGMA trusted_schema=OFF')
                    require_task_archive_access((json.loads(row[0]) for row in db.execute('SELECT payload FROM records')),actor_id)
                finally:db.close()
        source.seek(0)
        return source.read()


def snapshot(store,version):
    out=io.BytesIO()
    write_snapshot(store,version,out)
    return out.getvalue()

def write_snapshot(store,version,out,*,browser=False,actor_id=None):
    with store.lock, tempfile.TemporaryDirectory() as temp:
        if getattr(store, '_desktop_outbox', None):
            raise OutboxQuarantined('Guarded backup is not supported before G41')
        if browser:require_store_archive_access(store,actor_id)
        with zipfile.ZipFile(out,'w',zipfile.ZIP_DEFLATED) as z:
            for module,name in MODULES.items():
                target=Path(temp)/(name+'.sqlite3')
                db=sqlite3.connect(str(target))
                try:
                    store.db.backup(db,name=store.alias(module))
                    if module=='notes' and not db.execute('SELECT 1 FROM task_images LIMIT 1').fetchone():
                        db.execute('DROP TABLE task_images')
                        db.commit()
                    if module=='geo':
                        # Legacy custom connection values are not record-backup data.
                        db.execute('PRAGMA secure_delete=ON')
                        for ident,payload in db.execute('SELECT id,payload FROM records WHERE id=?',('config',)).fetchall():
                            item=json.loads(payload);item.pop('token',None)
                            db.execute('UPDATE records SET payload=? WHERE id=?',(json.dumps(item,ensure_ascii=False),ident))
                        db.commit();db.execute('VACUUM')
                finally:db.close()
                z.write(target,target.name)
            z.writestr('manifest.json',json.dumps({'format':'distrikt-backup','schema':1,'version':version,'created':datetime.now(timezone.utc).isoformat(),'databases':list(MODULES.values())}))
            z.writestr('LAES-MIG.txt','Privat sikkerhedskopi af Distrikt. Indeholder IB og personoplysninger. Upload ikke til AI, Drive eller offentlig deling. Google-login og adgangskode følger ikke med.\n')

class Restores:
    def __init__(self,store,version):self.store=store;self.version=version;self.pending={}
    def preview(self,payload):
        if getattr(self.store, '_desktop_outbox', None):
            raise OutboxQuarantined('Guarded restore is not supported before G41')
        source=io.BytesIO(payload) if isinstance(payload,bytes) else payload
        if not 0<source.seek(0,io.SEEK_END)<=MAX_ARCHIVE:raise archive_limit_error()
        source.seek(0)
        try:
            with zipfile.ZipFile(source) as z:
                files=z.infolist();names=[f.filename for f in files]
                permitted={n+'.sqlite3' for n in MODULES.values()}|{'manifest.json','LAES-MIG.txt'}
                if len(names)!=len(set(names)) or any(n not in permitted for n in names):raise ValueError('ZIP-filen indeholder ukendte eller dublerede filer.')
                if sum(f.file_size for f in files)>MAX_EXPANDED:raise ValueError('Den udpakkede sikkerhedskopi er for stor.')
                if not {MODULES[m]+'.sqlite3' for m in CORE}<=set(names):raise ValueError('Der mangler nødvendige databasefiler. Vælg en samlet Distrikt-sikkerhedskopi.')
                if 'manifest.json' in names:
                    manifest=json.loads(z.read('manifest.json'))
                    if not isinstance(manifest,dict) or manifest.get('format')!='distrikt-backup' or manifest.get('schema')!=1:raise ValueError('Sikkerhedskopiens format understøttes ikke.')
                rows={};counts={}
                with tempfile.TemporaryDirectory() as temp:
                    for module,name in MODULES.items():
                        filename=name+'.sqlite3';items=[]
                        if filename in names:
                            p=Path(temp)/filename
                            with z.open(filename) as entry,p.open('wb') as target:
                                shutil.copyfileobj(entry,target,1024*1024)
                            db=sqlite3.connect(p.as_uri()+'?mode=ro&immutable=1',uri=True)
                            try:
                                db.execute('PRAGMA trusted_schema=OFF')
                                if db.execute('PRAGMA user_version').fetchone()[0]!=1:raise UIError('Ukendt databaseversion: {file}',file=name)
                                objects=db.execute("SELECT type,name FROM sqlite_master WHERE name NOT LIKE 'sqlite_%'").fetchall()
                                expected={('table','records')}
                                has_images=module=='notes' and ('table','task_images') in objects
                                if has_images:expected.add(('table','task_images'))
                                if set(objects)!=expected:raise UIError('Ugyldig databasestruktur: {file}',file=name)
                                columns=[r[1] for r in db.execute('PRAGMA table_info(records)')]
                                if columns!=['id','payload','deleted_at','batch']:raise UIError('Ugyldigt databaseformat: {file}',file=name)
                                if db.execute('PRAGMA quick_check').fetchone()[0]!='ok':raise UIError('Beskadiget database: {file}',file=name)
                                seen=set()
                                for row in db.execute('SELECT id,payload,deleted_at,batch FROM records'):
                                    ident=row[0]
                                    item=json.loads(row[1])
                                    if not isinstance(ident,str) or not ident.strip() or not isinstance(item,dict) or item.get('id')!=ident:
                                        raise UIError('Ugyldig post i {file}',file=name)
                                    if ident in seen:
                                        raise UIError('Dubleret post-id i {file}',file=name)
                                    seen.add(ident)
                                    items.append(tuple(row))
                                if has_images:
                                    if [r[1] for r in db.execute('PRAGMA table_info(task_images)')]!=columns:
                                        raise UIError('Ugyldigt databaseformat: {file}',file=name)
                                    rows['task_images']=db.execute('SELECT id,payload,deleted_at,batch FROM task_images').fetchall()
                            finally:db.close()
                        rows[module]=items;counts[module]=sum(r[2] is None for r in items)
                rows.setdefault('task_images',[])
                validate_backup(rows['notes'], rows['task_images'])
                settings=[json.loads(r[1]) for r in rows['settings'] if r[0]=='config' and r[2] is None]
                if len(settings)!=1:raise ValueError('Sikkerhedskopien mangler indstillinger.')
                from overdue_templates import validate_overdue_templates
                from publisher_data import normalize_contact_phone, normalize_contact_email
                validate_overdue_templates(settings[0])
                for _,payload,_,_ in rows['publishers']:
                    person=json.loads(payload)
                    if 'contact_phone' in person and normalize_contact_phone(person['contact_phone'])!=person['contact_phone']:
                        raise ValueError('Sikkerhedskopien indeholder et ugyldigt telefonnummer.')
                    if 'contact_email' in person and normalize_contact_email(person['contact_email'])!=person['contact_email']:
                        raise ValueError('Sikkerhedskopien indeholder en ugyldig mailadresse.')
                cards={ident:json.loads(payload) for ident,payload,_,_ in rows['cards']}
                publishers={r[0] for r in rows['publishers']}
                active_publishers={r[0] for r in rows['publishers'] if r[2] is None}
                active_cards={r[0] for r in rows['cards'] if r[2] is None
                              and not (cards[r[0]].get('archived') or cards[r[0]].get('planned'))}
                active_loans=set()
                for module in ('loans','completions','ib','notes'):
                    for row in rows[module]:
                        if row[2] is not None:continue
                        item=json.loads(row[1])
                        card_id=item.get('card_id')
                        if not (module=='notes' and (item.get('entity')=='activity' or card_id is None)) and (not isinstance(card_id,str) or card_id not in cards):
                            raise ValueError('Sikkerhedskopien har historik uden tilhørende kort.')
                        if module=='completions':
                            dates=[item.get('date')]
                            dates.extend(item[field] for field in ('assigned','previous_completed')
                                         if item.get(field) not in (None,''))
                            try:
                                if any(valid_day(day,future=True)!=day for day in dates):
                                    raise ValueError()
                            except ValueError:
                                raise ValueError('Sikkerhedskopien har gennemgange med ugyldige datoer.') from None
                        if module!='loans':continue
                        count=item.get('reminder_count',0)
                        if type(count) is not int or not 0<=count<=999999:raise ValueError('Ugyldigt antal påmindelser.')
                        publisher_id=item.get('publisher_id')
                        if not isinstance(publisher_id,str) or publisher_id not in publishers:
                            raise ValueError('Sikkerhedskopien har udlån uden tilhørende forkynder.')
                        assigned=item.get('assigned')
                        cycle_start=item.get('cycle_start')
                        if cycle_start in (None,''):cycle_start=assigned
                        returned=item.get('returned')
                        if returned=='':returned=None
                        dates=(assigned,cycle_start,returned) if returned is not None else (assigned,cycle_start)
                        try:
                            if any(valid_day(day,future=True)!=day for day in dates):
                                raise ValueError()
                        except ValueError:
                            raise ValueError('Sikkerhedskopien har udlån med ugyldige datoer.') from None
                        if cycle_start<assigned or (returned and returned<cycle_start):
                            raise ValueError('Sikkerhedskopien har udlån med datoer i forkert rækkefølge.')
                        if returned:continue
                        if publisher_id not in active_publishers:
                            raise ValueError('Sikkerhedskopien har et aktivt udlån til en slettet forkynder.')
                        if card_id not in active_cards:
                            raise ValueError('Sikkerhedskopien har et aktivt udlån uden et aktivt kort.')
                        if card_id in active_loans:
                            raise ValueError('Sikkerhedskopien har flere aktive udlån for samme kort.')
                        active_loans.add(card_id)
        except (zipfile.BadZipFile,sqlite3.Error,json.JSONDecodeError,RuntimeError,UnicodeError) as exc:
            raise ValueError('Sikkerhedskopien er ugyldig eller beskadiget.') from exc
        # Match the lists shown by Store.state(); retain raw counts for callers
        # that inspect all stored records, including archived cards and activity.
        visible_counts=dict(counts)
        visible_counts['cards']=sum(r[2] is None and not json.loads(r[1]).get('archived') for r in rows['cards'])
        visible_counts['notes']=sum(r[2] is None and json.loads(r[1]).get('entity')!='activity' for r in rows['notes'])
        token=secrets.token_urlsafe(32)
        with self.store.lock:
            self.pending={token:{'rows':rows,'expires':time.monotonic()+600,'digest':digest(self.store)}}
        return {'token':token,'counts':counts,'visible_counts':visible_counts,'warning':'Import erstatter alle lokale registreringer. Der gemmes automatisk en sikkerhedskopi af de nuværende data først. Hvis denne installation allerede har delte kort, skal deres offentlige adgang fjernes under Deling og QR før import.'}
    def _may_have_public_maps(self):
        return any(row.get('entity')=='publication' and row.get('file_id') and
                   (row.get('status')!='private' or row.get('possibly_public') or row.get('url'))
                   for row in self.store.all('maps')+self.store.all('maps',deleted=True))

    def apply(self,token):
        with self.store.lock:
            if getattr(self.store, '_desktop_outbox', None):
                raise OutboxQuarantined('Guarded restore is not supported before G41')
            if self._may_have_public_maps():
                raise ValueError('Fjern først offentlig adgang til de nuværende kort under Deling og QR. Derefter kan du importere uden at efterlade delte billeder uden registrering.')
            data=self.pending.get(token)
            if not data or data['expires']<time.monotonic():raise ValueError('Forhåndsvisningen er udløbet. Vælg sikkerhedskopien igen.')
            if digest(self.store)!=data['digest']:raise ValueError('Data er ændret siden forhåndsvisningen. Vælg sikkerhedskopien igen.')
            local_geo_token=(self.store.get('geo','config') or {}).get('token')
            folder=self.store.root/'backups';folder.mkdir(mode=0o700,exist_ok=True)
            filename='foer-import-'+datetime.now().strftime('%Y%m%d-%H%M%S')+'-'+secrets.token_hex(3)+'.zip'
            write_private_bytes(folder/filename,snapshot(self.store,self.version))
            with self.store.transaction():
                self.store._dirty_modules.update(MODULES)
                for module,rows in data['rows'].items():
                    table=self.store.record_table(module)
                    self.store.db.execute('DELETE FROM '+table)
                    self.store.db.executemany('INSERT INTO '+table+'(id,payload,deleted_at,batch) VALUES(?,?,?,?)',rows)
                self.store.migrate_tasks()
                # Record restore cannot replace the destination's connection value.
                config=self.store.get('geo','config')
                if config is not None or local_geo_token:
                    config=config or {'id':'config'}
                    config.pop('token',None)
                    if local_geo_token:config['token']=local_geo_token
                    self.store.put('geo',config)
                # Never resume public uploads from a different installation or an older backup.
                for item in self.store.all('maps'):
                    if item.get('entity')=='publication':
                        # Imported identities are never authority for live Drive operations.
                        item={key:item[key] for key in ('id','entity','card_id') if key in item}
                        item.update(status='review',error='Kontrollér kortbilledet og publicér igen efter import.')
                        self.store.put('maps',item)
            self.pending.clear()
            return {'ok':True,'safety_backup':filename}

    def reset_beta(self,confirmation,revision):
        """Called only by the beta-gated HTTP route, under the sharing lock."""
        with self.store.lock:
            if getattr(self.store, '_desktop_outbox', None):
                raise OutboxQuarantined('Guarded reset is not supported before G41')
            if confirmation!='NULSTIL BETA':raise ValueError('Skriv NULSTIL BETA for at bekræfte.')
            if revision!=self.store.revision:raise ValueError('Data er ændret. Genindlæs og kontrollér nulstillingen igen.')
            if self._may_have_public_maps():
                raise ValueError('Fjern først offentlig adgang til kortene under Deling og QR. Nulstilling må ikke efterlade offentlige billeder uden registrering.')
            folder=self.store.root/'backups';folder.mkdir(mode=0o700,exist_ok=True)
            filename='foer-beta-nulstilling-'+datetime.now().strftime('%Y%m%d-%H%M%S')+'-'+secrets.token_hex(3)+'.zip'
            write_private_bytes(folder/filename,snapshot(self.store,self.version))
            with self.store.transaction():
                self.store._dirty_modules.update(MODULES)
                for module in MODULES:self.store.db.execute('DELETE FROM '+self.store.alias(module)+'.records')
                self.store.db.execute('DELETE FROM notes.task_images')
                self.store.put('settings',{'id':'config','congregation':'','folder_minimum':0,
                    'rural_mode':'auto','rural_minimum':0,'require_revision':False,'schema':1})
            self.store.workflow_init()
            self.pending.clear()
            return {'ok':True,'safety_backup':filename}
