"""Local-only, separate SQLite files. No network, telemetry or external dependency."""
import json
import hashlib
import re
import os
import sqlite3
import threading
import uuid
from contextlib import contextmanager, nullcontext
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from geo_store import GeoStore, address_key
from admin_store import AdminStore
from workflow_store import WorkflowStore, is_ib_review, is_ib_review_id, task_visible
from followup_store import FollowupStore
from setup_store import SetupStore
from ui_errors import UIError
from territory_numbers import TerritoryNumbering, internal_code
from desktop_outbox import guard_path, OutboxQuarantined

MODULES = {'settings': 'indstillinger', 'cards': 'kort', 'publishers': 'forkyndere',
           'loans': 'udleveringer', 'completions': 'gennemgange', 'ib': 'ib',
           'visits': 'ktm_besoeg', 'maps': 'kortbilleder', 'geo': 'geodata', 'ignored': 'se_bort_fra', 'notes': 'kortnoter'}
ADDRESS_TYPES = ['Hus', 'Lejlighed', 'Lejlighedskompleks', 'Butik', 'Kontor', 'Virksomhed', 'Andet']
DEFAULT_PUBLISHER_CARD_GUIDANCE = {'member': 1, 'pioneer': 2, 'assistant': 2, 'overseer': 3}
DEFAULT_HISTORY_YEARS = 2
MAX_HISTORY_YEARS = 100
# Values are UI labels, never stored placement/loan state identifiers.
LOCATION_LABEL_KEYS = frozenset(('home', 'folder', 'issued'))

def now(precision='seconds'):
    return datetime.now(timezone.utc).isoformat(timespec=precision)

def today():
    return date.today().isoformat()

def valid_day(value, field='Dato', future=False):
    try:
        d = date.fromisoformat(str(value))
    except (ValueError, TypeError):
        raise UIError('{field} skal være en gyldig dato.',field=field)
    if not future and d > date.today():
        raise UIError('{field} må ikke ligge i fremtiden.',field=field)
    return d.isoformat()

def new_id():
    return uuid.uuid4().hex

def clean_text(value, maxlen=100, required=False):
    value = str(value or '').strip()
    if len(value) > maxlen:
        raise ValueError('Teksten er for lang.')
    if required and not value:
        raise ValueError('Udfyld det krævede felt.')
    return value

def split_fingerprint(card, limit):
    """Bind a suggestion to the current estimated visits, membership and limit."""
    rows=card.get('addresses') or []
    if not rows or any(not isinstance(row,dict) or row.get('count_unknown') or type(row.get('count')) is not int or row['count']<0 for row in rows):
        return None
    total=sum(row['count'] for row in rows)
    if total<=limit:return None
    return json.dumps([card['id'],card['number'],total,limit,sorted(card.get('address_ids') or [])],ensure_ascii=False,separators=(',',':'))


class Store(TerritoryNumbering,SetupStore,WorkflowStore,AdminStore,GeoStore,FollowupStore):
    def __init__(self, root, *, _d20_test_contracts=None, _d20_fixture_marker=None):
        self._initialize(root)
        if _d20_test_contracts is not None:
            self._open_d20_fixture(_d20_test_contracts, _d20_fixture_marker)
            return
        if _d20_fixture_marker is not None:
            raise OutboxQuarantined("The external marker requires an explicit fictional Desktop store")
        # No production activation until the complete D20/G41 path is reviewed.
        guard = guard_path(self.root)
        if guard.exists() or guard.is_symlink():
            raise OutboxQuarantined('Guarded Desktop startup is not enabled')
        self.root.mkdir(parents=True, exist_ok=True, mode=0o700)
        os.chmod(self.root, 0o700)
        for filename in MODULES.values():
            existing = self.root / (filename + '.sqlite3')
            if existing.exists() and existing.stat().st_size:
                probe = sqlite3.connect(existing.as_uri() + '?mode=ro', uri=True)
                try:
                    version = probe.execute('PRAGMA user_version').fetchone()[0]
                    tables = probe.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
                    if any(t[0].startswith(('d20_','d21_')) for t in tables):
                        raise OutboxQuarantined('Guarded Desktop startup is not enabled')
                    if version != 1 or not any(t[0] == 'records' for t in tables):
                        raise RuntimeError('Ukendt databaseformat: ' + filename + '. Data er ikke ændret.')
                finally:
                    probe.close()
        self.lock = threading.RLock()
        self.db = sqlite3.connect(str(self.root / (MODULES['settings'] + '.sqlite3')), check_same_thread=False)
        try:
            self.db.execute("SELECT json_extract('{}', '$.id')").fetchone()
            self._sqlite_json = True
        except sqlite3.OperationalError:
            self._sqlite_json = False
        self.db.row_factory = sqlite3.Row
        self.db.execute('PRAGMA busy_timeout=10000')
        for module, filename in MODULES.items():
            alias = 'main' if module == 'settings' else module
            path = self.root / (filename + '.sqlite3')
            if alias != 'main':
                self.db.execute('ATTACH DATABASE ? AS ' + alias, (str(path),))
            version = self.db.execute('PRAGMA ' + alias + '.user_version').fetchone()[0]
            if version not in (0, 1):
                raise RuntimeError('Databaseversion understøttes ikke: ' + filename + '. Brug den nyeste app. Data er ikke ændret.')
            self.db.execute('PRAGMA ' + alias + '.journal_mode=DELETE')
            self.db.execute('PRAGMA ' + alias + '.synchronous=FULL')
            self.db.execute('PRAGMA ' + alias + '.secure_delete=ON')
            self.db.execute('CREATE TABLE IF NOT EXISTS ' + alias + '.records (id TEXT PRIMARY KEY, payload TEXT NOT NULL, deleted_at TEXT, batch TEXT)')
            self.db.execute('PRAGMA ' + alias + '.user_version=1')
            os.chmod(path, 0o600)
        from task_images import create_table
        create_table(self.db)
        self.db.commit()
        with self.transaction():
            self.migrate_tasks()
            # Repair old lossy labels from their exact geographic membership.
            # Manual/imported lines have no authoritative geographic snapshot.
            from geography import card_street_rows
            from territory_helper_import import grouped_import_addresses
            for c in self.all('cards'):
                if c.get('haos_portal_hold') is not None:
                    continue
                if c.get('geo_addresses'):
                    rows=card_street_rows(c,self.get('settings','config'))
                    if rows!=c.get('addresses'):
                        c['addresses']=rows;c['front_revision']=True
                        self.put('cards',c)
                elif (rows := grouped_import_addresses(c)) is not None and rows!=c.get('addresses'):
                    c['addresses']=rows
                    self.put('cards',c)
            # Remove the credential belonging to the retired aerial-photo feature only.
            self.db.execute("DELETE FROM geo.records WHERE id = ?",('basemap-config',))
            if not self.get('settings', 'config'):
                self.put('settings', {'id': 'config', 'congregation': '', 'folder_minimum': 0,
                    'rural_mode': 'auto', 'rural_minimum': 0, 'require_revision': False,
                    'publisher_card_guidance': dict(DEFAULT_PUBLISHER_CARD_GUIDANCE),
                    'history_years': DEFAULT_HISTORY_YEARS, 'schema': 1})
        self.purge_expired()

    def _initialize(self, root):
        self.geo_generation=0
        self.workflow_init()
        self._geo_card_before=None
        self._known_record_changes=0
        self.root = Path(root).expanduser().resolve()
        self._desktop_outbox = None
        self._d20_instance = None
        self._d20_failed = False

    def _open_d20_fixture(self, contracts, marker):
        """Explicit test-only opening of an existing guarded fixture."""
        self._open_sealed_d20(contracts, marker)

    def _open_sealed_d20(self, contracts, marker, *, isolated_v3_receipt=None, isolated_v3_progress=None):
        """Common sealed journal opener; callers admit their own fixed slot."""
        from desktop_outbox import DesktopOutbox, acquire_instance, read_guard, require
        self.lock = threading.RLock()
        self._d20_instance = acquire_instance(self.root)
        try:
            require(read_guard(guard_path(self.root)).get("status") == "committed")
            for filename in MODULES.values():
                path = self.root / (filename + '.sqlite3')
                require(path.is_file() and not path.is_symlink())
            main = self.root / (MODULES['settings'] + '.sqlite3')
            self.db = sqlite3.connect(main.as_uri() + '?mode=rw', uri=True,
                                      check_same_thread=False, cached_statements=0)
            self.db.row_factory = sqlite3.Row
            self.db.execute('PRAGMA busy_timeout=10000')
            for module, filename in MODULES.items():
                alias = 'main' if module == 'settings' else module
                path = self.root / (filename + '.sqlite3')
                if alias != 'main':
                    self.db.execute('ATTACH DATABASE ? AS ' + alias, (path.as_uri()+'?mode=rw',))
                require(self.db.execute('PRAGMA '+alias+'.user_version').fetchone()[0] == 1)
                require(self.db.execute('PRAGMA '+alias+'.journal_mode').fetchone()[0] == 'delete')
                self.db.execute('PRAGMA '+alias+'.synchronous=FULL')
                self.db.execute('PRAGMA '+alias+'.secure_delete=ON')
            self.db.execute("SELECT json_extract('{}', '$.id')").fetchone()
            self._sqlite_json = True
            self._desktop_outbox = DesktopOutbox(self, contracts, fixture_marker=marker, isolated_v3_receipt=isolated_v3_receipt,
                                                 isolated_v3_progress=isolated_v3_progress)
            current = self._desktop_outbox.verify()
            if marker is not None:
                require(marker("verify", None, dict(current)) is True)
        except BaseException:
            self.close()
            raise

    def _assert_access(self):
        if self._d20_failed:
            raise OutboxQuarantined('Desktop outbox quarantined')
        if self._desktop_outbox:
            with self.lock:
                try:
                    self._desktop_outbox.assert_readable()
                except BaseException:
                    # An invalid live ticket must unwind via Store rollback;
                    # closing its connection here would discard that proof.
                    if self._desktop_outbox.active is None or self._desktop_outbox.poisoned:
                        self._quarantine_d20()
                    raise

    def _quarantine_d20(self):
        self._d20_failed = True
        self._geo_cache = self._info_cache = self._boundary_report_cache = None
        self._undo = None
        self._setup_previews.clear()
        self.revision = uuid.uuid4().hex
        self.close()

    @contextmanager
    def transaction(self):
        with self.lock:
            self._assert_access()
            try:
                with self._transaction():
                    yield
            except BaseException:
                if self._desktop_outbox and self._desktop_outbox.poisoned:
                    self._quarantine_d20()
                raise

    @contextmanager
    def _transaction(self):
        with self.lock, (self._desktop_outbox.writer() if self._desktop_outbox else nullcontext()) as outbox:
            before=self.db.total_changes
            self._dirty_modules=set()
            # Capture just the original card rows touched by this transaction.
            # Every other SQL write is checked against the known rowcount below.
            self._geo_card_before={}
            self._known_record_changes=0
            # Preserve the existing unguarded BEGIN boundary. Only guarded
            # startup needs the ticket's rollback proof if BEGIN itself fails.
            if outbox is None:
                self.db.execute('BEGIN IMMEDIATE')
            try:
                if outbox is not None:
                    outbox._begin()
                yield
                if outbox is None:
                    self.db.commit()
                else:
                    outbox.before_commit()
                    outbox._commit()
                    outbox.after_commit()
                if self.db.total_changes!=before:
                    self.revision=uuid.uuid4().hex
                    # Keep an immutable geo_state snapshot for non-geographic card
                    # writes (name, color, physical folder, completion). Unknown
                    # SQL and direct restore/undo paths must conservatively reload.
                    changed_rows=self.db.total_changes-before
                    untracked=changed_rows!=self._known_record_changes
                    geo_changed=(not self._dirty_modules
                        or bool(self._dirty_modules.intersection({'geo','ignored'}))
                        or untracked
                        or not self._geo_cards_unchanged())
                    if geo_changed:
                        self._geo_cache=None
                        self.geo_generation=getattr(self,'geo_generation',0)+1
                    if not self._dirty_modules or untracked or 'geo' in self._dirty_modules:self._info_cache=None
                    if self._boundary_report_cache is not None and (
                            not self._dirty_modules or untracked
                            or self._dirty_modules.intersection({'geo','ignored','ib'})
                            or ('cards' in self._dirty_modules and not self._boundary_cards_unchanged())):
                        self._boundary_report_cache=None
            except BaseException:
                if outbox is None:
                    self.db.rollback()
                elif not outbox.finished:
                    outbox._rollback()
                raise
            finally:
                self._geo_card_before=None
                self._known_record_changes=0

    @staticmethod
    def _geo_card_signature(row):
        # geo_state() only sees non-deleted, non-archived cards. The other
        # card fields it reads are ID, number, explicit/legacy owners and polygon.
        if row is None or row[2] is not None:return None
        card=json.loads(row[1])
        if card.get('archived'):return None
        return (card.get('id'),card.get('number'),
            card.get('address_ids') or [],
            tuple(address_key(a) for a in (card.get('geo_addresses') or [])),
            card.get('geo_polygon') or [])

    def _geo_cards_unchanged(self):
        try:
            for ident,old in self._geo_card_before.items():
                current=self.db.execute('SELECT id,payload,deleted_at,batch FROM cards.records WHERE id=?',(ident,)).fetchone()
                if self._geo_card_signature(old)!=self._geo_card_signature(current):
                    return False
            return True
        except Exception:
            # A post-commit cache check must never reject a committed write.
            return False

    def _boundary_cards_unchanged(self):
        # The boundary report only reads the saved address membership and
        # full local address copies from cards. The geo-state signature is
        # deliberately narrower and does not detect changes such as counts.
        def report_inputs(row):
            if row is None or row[2] is not None:
                return [], []
            card=json.loads(row[1])
            return card.get('address_ids',[]),card.get('geo_addresses',[])

        try:
            for ident,old in self._geo_card_before.items():
                current=self.db.execute(
                    'SELECT id,payload,deleted_at,batch FROM cards.records WHERE id=?',
                    (ident,)).fetchone()
                if report_inputs(old)!=report_inputs(current):
                    return False
            return True
        except Exception:
            return False

    def _check_paper_handoff(self, card_id):
        """Do not edit or issue paper for a card committed to the beta handoff."""
        if not card_id:
            return
        saved = self.get("cards",card_id,deleted=True)
        witness = getattr(self,"_haos_paper_fence",None)
        if (saved and saved.get("haos_portal_hold") is not None) or (witness is not None and witness(card_id)):
            raise ValueError("Kortet er spærret for papirudlån, mens Portal har det.")

    def _track_record_write(self,module,ident):
        if module == "cards":
            self._check_paper_handoff(ident)
        self._track_record_preimage(module,ident)

    def _track_record_preimage(self,module,ident):
        # Reuse the workflow preimage when available; also support direct
        # Store.transaction() calls where workflow tracking is disabled.
        self.workflow_track(module,ident)
        if module=='cards' and self._geo_card_before is not None and ident not in self._geo_card_before:
            key=(module,ident)
            if self._tracking is not None and key in self._tracking:
                old=self._tracking[key]
            else:
                row=self.db.execute('SELECT id,payload,deleted_at,batch FROM cards.records WHERE id=?',(ident,)).fetchone()
                old=tuple(row) if row else None
            self._geo_card_before[ident]=old

    def _clear_returned_portal_hold(self, card_id, handoff_id, *, check):
        """Remove only the verified custody field; keep all paper-card content."""
        from desktop_outbox import require

        require(self._desktop_outbox is None and self.db.in_transaction and callable(check))
        check()
        card = self.require("cards",card_id)
        require(card.get("haos_portal_hold") in (None,handoff_id)
                and self.active_loan(card_id) is None)
        if card.get("haos_portal_hold") is None:
            return False
        card.pop("haos_portal_hold")
        self._track_record_preimage("cards",card_id)
        self._dirty_modules.add("cards")
        cursor = self.db.execute("""UPDATE cards.records SET payload=?
            WHERE id=? AND deleted_at IS NULL AND json_extract(payload,'$.haos_portal_hold')=?""",
            (json.dumps(card,ensure_ascii=False),card_id,handoff_id))
        require(cursor.rowcount==1)
        self._known_record_changes+=cursor.rowcount
        check()
        return True

    def alias(self, module):
        if module not in MODULES:
            raise ValueError('Ukendt datafil.')
        return 'main' if module == 'settings' else module

    def record_table(self, module):
        return 'notes.task_images' if module == 'task_images' else self.alias(module) + '.records'

    def migrate_tasks(self):
        """Keep the legacy storage/API names; promote records without changing their content.

        Called inside the startup/restore transaction. Deleted rows retain their
        original recovery batch and timestamps; activity summaries are not tasks.
        """
        for row in self.db.execute('SELECT id,payload FROM notes.records').fetchall():
            item=json.loads(row['payload'])
            if item.get('entity')!='activity' and item.get('task') is not True:
                item['task']=True
                self._dirty_modules.add('notes')
                self.db.execute('UPDATE notes.records SET payload=? WHERE id=?',
                                (json.dumps(item,ensure_ascii=False),row['id']))

    def all(self, module, deleted=False):
        with self.lock:
            self._assert_access()
            sql = 'SELECT * FROM ' + self.alias(module) + '.records WHERE deleted_at IS ' + ('NOT NULL' if deleted else 'NULL')
            rows = self.db.execute(sql).fetchall()
            return [dict(json.loads(r['payload']), **({'_deleted_at': r['deleted_at'], '_batch': r['batch']} if deleted else {})) for r in rows]

    def get(self, module, ident, deleted=False):
        with self.lock:
            self._assert_access()
            row = self.db.execute('SELECT * FROM ' + self.record_table(module) + ' WHERE id=?', (ident,)).fetchone()
            if row and (deleted or not row['deleted_at']):
                return json.loads(row['payload'])
            return None

    def put(self, module, item):
        self._assert_access()
        if module=='loans' and item.get('card_id') and not item.get('returned'):
            self._check_paper_handoff(item['card_id'])
            card=self.get('cards',item['card_id'])
            if card and card.get('planned'):
                raise ValueError('Kortet er under opbygning og kan ikke udleveres endnu.')
        if module=='notes' and item.get('entity')!='activity':item=dict(item,task=True)
        self._dirty_modules.add(module)
        self._track_record_write(module,item['id'])
        cursor=self.db.execute('INSERT INTO ' + self.record_table(module) + '(id,payload) VALUES(?,?) ON CONFLICT(id) DO UPDATE SET payload=excluded.payload', (item['id'], json.dumps(item, ensure_ascii=False)))
        self._known_record_changes+=cursor.rowcount
        return item

    def require(self, module, ident):
        item = self.get(module, ident)
        if not item:
            raise ValueError('Posten findes ikke længere. Opdater siden.')
        return item

    def active_loan(self, card_id):
        with self.lock:
            self._assert_access()
            if self._sqlite_json:
                row=self.db.execute(
                    'SELECT payload FROM '+self.record_table('loans')+
                    " WHERE deleted_at IS NULL AND json_extract(payload,'$.card_id')=?"
                    " AND COALESCE(json_extract(payload,'$.returned'),'') IN ('',0) LIMIT 1",
                    (card_id,)).fetchone()
                return json.loads(row['payload']) if row else None
            return next((l for l in self.all('loans') if l['card_id'] == card_id and not l.get('returned')), None)

    def overlapping_loans(self, loan):
        from history_loans import overlaps
        return {l['id'] for l in self.all('loans')
                if l['id'] != loan['id'] and l['card_id'] == loan['card_id'] and overlaps(loan, l)}

    def print_context(self, ib=None, settings=None, maps=None):
        # Build once per overview/batch. In particular, never deserialize every
        # stored map image again for each of hundreds of selected fronts.
        by_card={};links={}
        for item in self.all('ib') if ib is None else ib:
            by_card.setdefault(item.get('card_id'),[]).append(item)
        for item in self.all('maps') if maps is None else maps:
            if item.get('entity')=='publication':links.setdefault(item.get('card_id'),[]).append(item.get('front_url',''))
        return {'ib':{key:sorted(items,key=lambda i:i['id']) for key,items in by_card.items()},
            'links':{key:sorted(items) for key,items in links.items()},
            'areas':{item['id']:item.get('name','') for item in (self.all('settings') if settings is None else settings)}}

    def print_token(self, c, side, context=None):
        context=self.print_context() if context is None else context
        fields=('id','number','name','area_id','addresses','geo_addresses','address_ids','temporary','geo_polygon') if side=='front' else ('id','number')
        content={k:c.get(k) for k in fields}
        if side=='front' and c.get('front_line_overrides'):
            content['front_line_overrides']=c['front_line_overrides']
        if side=='front' and c.get('manual_print_rows'):
            content['manual_print_rows']=c['manual_print_rows']
        if side=='back':
            content['ib']=context['ib'].get(c['id'],[])
            from front_labels import print_blocked
            from ib_address_suggestions import ib_print_blocked
            blocked=print_blocked(self,c)
            restricted=[i['id'] for i in content['ib'] if ib_print_blocked(self,c,i,blocked)]
            if restricted:content['ib_print_restricted']=restricted
        else:
            content['area_name']=context['areas'].get(c.get('area_id'),'')
            content['links']=context['links'].get(c['id'],[])
        return hashlib.sha256(json.dumps(content,sort_keys=True,ensure_ascii=False).encode()).hexdigest()

    @staticmethod
    def loan_history_tokens(cards, loans):
        grouped={}
        for loan in loans:grouped.setdefault(loan['card_id'],[]).append(loan)
        cards={c['id']:c for c in cards}
        return {ident:hashlib.sha256(json.dumps({'card_id':ident,'archived':bool(cards.get(ident,{}).get('archived')),
            'loans':sorted(rows,key=lambda row:row['id'])},sort_keys=True,ensure_ascii=False).encode()).hexdigest() for ident,rows in grouped.items()}

    def state(self):
        with self.lock:
            result = {m: self.all(m) for m in MODULES if m not in ('maps','geo','notes')}
            from geography import front_summaries
            maps=self.all('maps');print_context=self.print_context(result['ib'],result['settings'],maps)
            from overture_licenses import address_permissions
            from front_labels import print_blocked, token as front_labels_token
            for c in result['cards']:
                # Concurrency tokens must describe stored rows, not enriched response data.
                c['front_labels_token']=front_labels_token(c)
                c.setdefault('internal_number','')  # Old cards remain valid.
                c.setdefault('internal_name','')  # Optional local label on legacy cards.
                for side in ('front','back'):c[side+'_print_token']=self.print_token(c,side,print_context)
                for address in c.get('geo_addresses', []):
                    address.update(address_permissions(address))
                c['overture_print_blocked'] = print_blocked(self,c)
            from ib_address_suggestions import ib_print_blocked
            card_lookup={c['id']:c for c in result['cards']}
            for item in result['ib']:
                c=card_lookup.get(item['card_id'])
                if c: item['ib_print_blocked']=ib_print_blocked(self,c,item,c['overture_print_blocked'])
            histories=self.loan_history_tokens(result['cards'],result['loans'])
            result['loan_delete_tokens']={loan['id']:histories[loan['card_id']] for loan in result['loans']}
            front_summaries(result['cards'],next((x for x in result['settings'] if x['id']=='config'),None))
            settings_rows=result['settings']
            result['settings'] = next((x for x in settings_rows if x['id']=='config'),None)
            try:
                result['backup_last_day']=datetime.fromisoformat(result['settings'].get('last_backup','').replace('Z','+00:00')).astimezone().date().isoformat()
            except (ValueError,TypeError,AttributeError,OverflowError):result['backup_last_day']=None
            result['areas'] = [x for x in settings_rows if x['id'] != 'config' and not x.get('entity')]
            number_batches=sorted((x for x in settings_rows if x.get('entity')=='territory-numbering-batch' and not x.get('undone_at')),key=lambda x:x.get('created',''),reverse=True)
            result['numbering_last_batch']=({'id':number_batches[0]['id'],'count':len(number_batches[0]['changes'])} if number_batches else None)
            result['followup_ignores'] = [x for x in settings_rows if x.get('entity') == 'followup_ignore']
            # A save receipt rebuilds the overview. Audit events are never
            # included, so avoid deserializing their history into Python.
            if self._sqlite_json:
                visible_notes = [json.loads(row['payload']) for row in self.db.execute(
                    "SELECT payload FROM notes.records WHERE deleted_at IS NULL "
                    "AND json_extract(payload,'$.entity') IS NOT 'activity'")]
            else:
                visible_notes = [note for note in self.all('notes') if note.get('entity') != 'activity']
            # Reviews from existing installations retain their original records,
            # but are exposed exclusively through the purpose-built projection.
            result['ib_reviews']=[{'id':n['id'],'card_id':n.get('card_id'),'date':n.get('date'),
                'resolved':bool(n.get('resolved'))} for n in visible_notes
                if is_ib_review(n) and isinstance(n.get('loan_id'),str)
                and n['id']=='ib-review:'+n['loan_id']
                and n.get('followup_key')==json.dumps(['ib-review',n['loan_id']],ensure_ascii=False,separators=(',',':'))]
            result['notes']=[n for n in visible_notes if not is_ib_review(n)]
            from territory_helper_import import diagnostic
            for note in result['notes']:
                pending = note.pop('territory_helper_issues', None)
                if pending:
                    note['territory_helper_diagnostics'] = {'total': len(pending),
                                                            'rows': [diagnostic(entry) for entry in pending[:3]]}
            from redistribution import planning_date
            for c in result['cards']:
                if c.get('planning_reference'):c['planning_date']=planning_date(c)
            result['archived_cards']=[c for c in result['cards'] if c.get('archived')]
            result['cards']=[c for c in result['cards'] if not c.get('archived')]
            result['revision']=self.revision
            result['undo_available']=bool(self._undo and self._undo['revision']==self.revision and self._undo['until']>__import__('time').monotonic())
            if result['undo_available']:result['undo_action']=self._undo['action']
            result['maps'] = [{k: v for k, v in m.items() if k != 'image'} for m in maps if m.get('entity')!='publication']
            result['recovery'] = self.recovery()
            result['today'] = today()
            result['version'] = '1.12.0-beta.7'
            result['geo_info'] = self.geo_info()
            return result

    def purge_expired(self):
        cutoff = (datetime.now(timezone.utc) - timedelta(days=2)).isoformat(timespec='seconds')
        from task_images import purge_note_images
        with self.transaction():
            purge_note_images(self, 'deleted_at<=?', cutoff)
            for m in MODULES:
                cursor=self.db.execute('DELETE FROM ' + self.alias(m) + '.records WHERE deleted_at IS NOT NULL AND deleted_at<=?', (cutoff,))
                if cursor.rowcount:self._dirty_modules.add(m)

    def recovery(self):
        cutoff = (datetime.now(timezone.utc) - timedelta(days=2)).isoformat(timespec='seconds')
        rows = []
        for m in MODULES:
            if m=='maps':
                continue
            for item in self.all(m, deleted=True):
                if item['_deleted_at'] > cutoff:
                    label = item.get('number') or item.get('name') or item.get('date') or item.get('road') or m
                    if m == 'loans':
                        card = self.get('cards', item['card_id'], deleted=True) or {}
                        publisher = self.get('publishers', item.get('publisher_id')) or {}
                        dates = item['assigned'] + (' → ' + item['returned'] if item.get('returned') else '')
                        label = ' · '.join(filter(None, (card.get('number'), publisher.get('name'), dates)))
                    rows.append({'batch': item['_batch'], 'at': item['_deleted_at'],
                        'label': 'Adresser uden for samlet grænse' if m=='geo' else label})
        if not rows:return []
        actors={batch:{k:event[k] for k in ('actor_id','actor_name','action') if k in event} for event in self.activity(10000) for batch in event.get('batches',[])}
        groups = {}
        for row in rows:
            row.update(actors.get(row['batch'],{}))
            if row['batch'] not in groups:
                groups[row['batch']] = dict(row, count=0)
            groups[row['batch']]['count'] += 1
        return sorted(groups.values(), key=lambda r: r['at'], reverse=True)

    def mark_deleted(self, module, ident, batch, stamp):
        self._assert_access()
        self._dirty_modules.add(module)
        self._track_record_write(module,ident)
        cursor=self.db.execute('UPDATE ' + self.alias(module) + '.records SET deleted_at=?,batch=? WHERE id=? AND deleted_at IS NULL', (stamp, batch, ident))
        self._known_record_changes+=cursor.rowcount

    def create_completion(self, card, day, loan_id=None):
        loan = self.get('loans', loan_id) if loan_id else None
        item = {'id': new_id(), 'card_id': card['id'], 'date': day, 'loan_id': loan_id,
                'assigned': loan.get('cycle_start') if loan else None, 'previous_completed': card.get('last_completed'),
                'visits':sum(a.get('count',0) for a in card.get('addresses',[]))}
        if not card.get('addresses') or any(a.get('count_unknown') for a in card['addresses']):
            item.update(visits=0,visits_unknown=True)
        self.put('completions', item)
        if not card.get('last_completed') or day > card['last_completed']:
            card['last_completed'] = day
            self.put('cards', card)
        return item

    def mutate(self, action, data, *, review=None):
        with self.lock:return self.guarded_mutate(action,data,review=review)

    def guarded_mutate(self, action, data, *, review=None):
        self.purge_expired()
        with self.transaction():
            # Cross-tab revision rejection is paused until user profiles are designed.
            self._tracking={}
            try:
                note_action=action.startswith('note.') or (action=='delete' and data.get('module')=='notes')
                previous_note=self.get('notes',data.get('id')) if note_action else None
                if not task_visible(previous_note,review.actor if review else None):
                    raise PermissionError('Du har ikke rettighed til denne handling.')
                if action in ('portal.setup.enable', 'portal.setup.disable', 'portal.setup.address') and not (review and review.actor):
                    raise PermissionError('Kun en administrator med brugerprofil kan aktivere Portal.')
                if review:data=review.prepare(self,action,data)
                if action == 'followup.ignore':
                    # Identity is trusted only from the authenticated profile session.
                    # Client-supplied actor fields are never accepted.
                    data = {**data, '_actor_id':review.actor if review else None,
                            '_actor_name':getattr(review,'actor_name','') if review else ''}
                if action in ('note.save','note.resolve','note.complete','note.reply.read'):
                    data={**data,'_task_actor_id':review.actor if review else None,
                          '_task_actor_name':getattr(review,'actor_name','') if review else ''}
                result = self._mutate(action, data)
                self.onboarding_after_write(action,data)
                touched=self._tracking
                if review:review.finish(self,dict(touched))
                changed=any(before!=tuple(after) if after else before is not None for (m,i),before in touched.items() for after in [self.db.execute('SELECT id,payload,deleted_at,batch FROM '+self.record_table(m)+' WHERE id=?',(i,)).fetchone()])
                private_task_change=note_action and (bool((previous_note or {}).get('private_creator_id')) or data.get('private_task') is True)
                # Composite recovery/undo operations may touch a private task
                # even though their action is not note.*. Do not write a public
                # audit event for those transactions.
                private_task_change = private_task_change or any(
                    module == 'notes' and (
                        (json.loads(before[1]).get('private_creator_id') if before else False)
                        or (self.get('notes', ident, deleted=True) or {}).get('private_creator_id'))
                    for (module, ident), before in touched.items())
                if changed and not private_task_change and not action.startswith(('geo.import','geo.postcode','geo.main.download')):
                    self._tracking=None
                    targets=set();fields=set();assignments=[];changes=[]
                    for (module,ident),previous in touched.items():
                        after=self.get(module,ident) or {};old=json.loads(previous[1]) if previous else {}
                        current=after or old
                        if module=='cards':
                            if current.get('number'):targets.add(current['number'])
                            fields.update(k for k in set(old)|set(after) if k not in ('id','created') and old.get(k)!=after.get(k))
                            if action=='card.save' and previous:
                                for key in ('number','name','kind','last_completed'):
                                    if old.get(key)!=after.get(key):
                                        changes.append({'field':key,'before':old.get(key),'after':after.get(key)})
                        elif module=='loans' and action in ('loan.issue','loan.finish') and after:
                            target=self.get('cards',after['card_id'])
                            publisher=self.get('publishers',after['publisher_id'])
                            if target:
                                targets.add(target['number'])
                                assignments.append({'card':target['number'],'publisher':(publisher or {}).get('name',''),
                                    'date':data.get('date'),'complete':bool(data.get('complete')),
                                    'position':'Udleveret' if action=='loan.issue' or data.get('retain') else 'Kort i kassen'})

                        elif current.get('card_id'):
                            target=self.get('cards',current['card_id'])
                            if target:targets.add(target['number'])
                    from activity import capture
                    details = capture(self, touched, action, data)
                    self.put('notes',{'id':new_id(),'entity':'activity','at':datetime.now(timezone.utc).isoformat(timespec='microseconds'),'action':action,'result_status':'recorded','count':len(touched),**details,'card_id':None,'cards':sorted(targets),'fields':sorted(fields),**({'assignments':assignments} if assignments else {}),**({'changes':changes} if changes else {}),'batches':sorted({row['batch'] for (module,ident) in touched for row in self.db.execute('SELECT batch FROM '+self.record_table(module)+' WHERE id=? AND deleted_at IS NOT NULL',(ident,)) if row['batch']}),**({'actor_id':review.actor,'actor_name':getattr(review,'actor_name','')} if review else {})})
                reversible=action in ('card.save','card.front_labels.save','card.color','publisher.save','publisher.merge','loan.issue','loan.finish','folder.set','folder.set_many','note.save','note.resolve','note.complete','note.task','completion.record','history.grid.add','history.grid.edit','visit.save','ib.save','ib.bulk.apply','ib.global.apply','revision.approve','revision.approve_many') or (action=='card.restructure.apply' and data.get('mode') in ('split','multi_split'))
                undo_context = {}
                if changed and reversible:
                    undo_context = {key: bool(data[key]) for key in ('complete', 'note', 'assignee_id', 'initial_completed', 'id') if key in data}
                    if action=='history.grid.edit' and data.get('field')=='completed':
                        undo_context.update(field='completed', completed=data['completed'])
                    if action=='revision.approve':
                        undo_context['side']=data.get('side')
                    if action=='revision.approve_many':
                        undo_context['entries']=[{'side': entry['side']} for entry in data['entries']]
                    if action=='loan.issue':
                        undo_context['created_publisher']=any(module=='publishers' and previous is None for (module,_),previous in touched.items())
                candidate={'rows':touched,'action':action,'context':undo_context,'until':__import__('time').monotonic()+120,**({'actor_id':review.actor} if review else {})} if changed and reversible and not (review and review.conflicts) else None
            finally:self._tracking=None
        if candidate:
            candidate['revision']=self.revision;self._undo=candidate
        elif changed:self._undo=None
        return result

    def _mutate(self, action, data, *, geographic=False, ib_address_only=False, portal_return=None, portal_calendar=False):
        if portal_return is not None and action != 'loan.finish':
            raise OutboxQuarantined('Portal return requires loan.finish')
        if portal_calendar and action not in ('loan.issue','loan.finish'):
            raise OutboxQuarantined('Invalid Portal calendar operation')
        def loan_day(value):
            if not portal_calendar:
                return valid_day(value)
            from zoneinfo import ZoneInfo
            result = valid_day(value,future=True)
            if result != value or result > datetime.now(ZoneInfo('Europe/Copenhagen')).date().isoformat():
                raise OutboxQuarantined('Invalid Portal business date')
            return result
        # Domain boundary also applies in shared-login mode and to direct Store calls.
        # Never allow generic note actions to change a system IB review.
        if (action in ('note.save','note.resolve','note.task','note.complete','note.reply.delete','note.reply.read')
                or (action=='delete' and data.get('module')=='notes')) and is_ib_review_id(data.get('id')):
            raise PermissionError('Du har ikke rettighed til denne handling.')
        if action in ('ib.bulk.preview', 'ib.bulk.apply'):
            from ib_address_suggestions import mutate
            return mutate(self, action, data)
        if action in ('ib.global.preview', 'ib.global.apply'):
            from ib_global_suggestions import mutate
            return mutate(self, action, data)
        if action.startswith('history.grid.'):
            from history_grid import mutate_grid
            return mutate_grid(self, action, data)
        if action == 'followup.ignore':return self.followup_mutate(data)
        if action.startswith(('card.numbering.', 'area.numbering.')):return self.numbering_mutate(action,data)
        if action.startswith('setup.'):return self.setup_mutate(action,data)
        if action.startswith(('filter.','workflow.','card.restructure.','address.change.')) or action in ('backup.record','backup.snooze','note.task','note.complete','note.reply.delete','note.reply.read'):
            return self.workflow_mutate(action,data)
        if action in ('card.bulk.preview','card.bulk.create','card.bulk.edit.preview','card.bulk.edit','loan.correct.preview','loan.correct'):
            return self.admin_mutate(action,data)
        if isinstance(action,str) and (action.startswith('geo.') or action.startswith('ignore.')):
            return self.geo_mutate(action,data)
        if action == 'card.front_labels.save':
            from front_labels import save
            return save(self,data)
        if action == 'card.color':
            card = self.require('cards', data['card_id'])
            color = data.get('map_color')
            if not isinstance(color, str) or not re.fullmatch(r'#[0-9a-fA-F]{6}', color):
                raise ValueError('Vælg en gyldig kortfarve.')
            card['map_color'] = color.lower()
            self.put('cards', card)
            return {'id': card['id']}
        if action == 'card.save':
            old = self.get('cards', data.get('id')) if data.get('id') else None
            if data.get('id') and not old:
                raise ValueError('Kortet findes ikke længere.')
            card = dict(old or {'id': new_id(), 'in_folder': False, 'last_completed': None, 'created': now(), 'front_revision': False, 'back_revision': False})
            number = clean_text(data.get('number'), 30, True)
            # Reserve deleted numbers during recovery so restoration cannot collide.
            reserved = self.all('cards') + self.all('cards', deleted=True)
            if any(c['number'].casefold() == number.casefold() and c['id'] != card['id'] for c in reserved):
                raise ValueError('Kortnummeret findes allerede (evt. i 48-timers gendannelse).')
            internal=internal_code(data.get('internal_number',card.get('internal_number','')))
            if any(c.get('internal_number','').casefold()==internal.casefold() and c['id']!=card['id'] for c in reserved) and internal:
                raise ValueError('Det interne nummer findes allerede (evt. i 48-timers gendannelse).')
            card.update(number=number, internal_number=internal,
                        internal_name=clean_text(data.get('internal_name',card.get('internal_name','')),160),
                        name=clean_text(data.get('name'), 100), area_id=data.get('area_id') or '',
                        kind=data.get('kind', 'Ukendt'), temporary=bool(data.get('temporary', True)))
            if 'planned' in data:
                planned=data['planned']
                if type(planned) is not bool:
                    raise ValueError('Ugyldig status for distriktskort.')
                if planned and old and not old.get('planned') and self.active_loan(card['id']):
                    raise ValueError('Aflever kortet, før det sættes under opbygning.')
                if planned:card['in_folder']=False
                card['planned']=planned
            # A new or reassigned card inherits the destination area's colour unless
            # the caller explicitly supplies a card-specific override.
            area = self.get('settings', card['area_id']) if card['area_id'] else None
            area_color = (area or {}).get('map_color', '#477596')
            fallback_color = (card.get('map_color', area_color) if old and old.get('area_id') == card['area_id'] else area_color)
            color = data.get('map_color', fallback_color)
            if not isinstance(color, str) or not re.fullmatch(r'#[0-9a-fA-F]{6}', color):
                raise ValueError('Vælg en gyldig kortfarve.')
            card['map_color'] = color.lower()
            if card['kind'] not in ('By', 'Land', 'Ukendt'):
                raise ValueError('Vælg By, Land eller Ukendt.')
            if card['area_id'] and not self.get('settings', card['area_id']):
                raise ValueError('Området findes ikke.')
            addresses = data.get('addresses', [])
            if not isinstance(addresses, list) or len(addresses) > 300:
                raise ValueError('For mange adresser på ét kort.')
            normalized = []
            for a in addresses:
                if not isinstance(a, dict):
                    raise ValueError('Ugyldig adresse.')
                unknown=a.get('count_unknown') is True
                count = 0 if unknown else int(a.get('count', 1))
                if not unknown and not 1 <= count <= 10000:
                    raise ValueError('Antal besøg skal være mellem 1 og 10.000.')
                typ = a.get('type', 'Hus')
                if typ not in ADDRESS_TYPES:
                    raise ValueError('Ugyldig adressetype.')
                normalized.append({'road': clean_text(a.get('road'), 120, True), 'numbers': clean_text(a.get('numbers'), 100, True), 'count': count, 'type': typ})
                if unknown:normalized[-1]['count_unknown']=True
            if card.get('planned') and not normalized:card['temporary']=True
            if not card['temporary'] and not normalized:
                raise ValueError('Tilføj en vejliste eller behold kortet som midlertidigt.')
            if old and (old.get('address_ids') or old.get('geo_addresses')) and normalized != old.get('addresses', []) and not geographic:
                raise ValueError('Vejlisten følger de valgte huse. Brug Tegn og vælg adresser for at ændre den.')
            if old and old.get('imported_addresses') and normalized!=old.get('addresses',[]):
                by_unit={(a['road'],a['numbers']):a for a in normalized}
                from street_suggestions import includes, ranges
                specs=[]
                for line in normalized:
                    try:specs.append((line, ranges(line['numbers'])))
                    except ValueError:continue
                card['imported_addresses']=[]
                for a in old['imported_addresses']:
                    if re.fullmatch(r'[a-f0-9]{32}', a.get('id','')):
                        if any(line['road']==a['road'] and line['type']==a['type'] and
                               (line['numbers']==a['numbers'] or any(includes(a['number'], part) for part in parts))
                               for line, parts in specs):
                            card['imported_addresses'].append(a)
                        continue
                    edited=by_unit.get((a['road'],a['numbers']))
                    if edited is None:continue
                    updated=dict(a,count=edited['count'],type=edited['type'])
                    updated.pop('count_unknown',None)
                    if edited.get('count_unknown'):updated['count_unknown']=True
                    card['imported_addresses'].append(updated)
            card['addresses'] = normalized
            if old and (old.get('addresses', []) != normalized or old['number'] != number or old.get('name') != card['name'] or (old.get('area_id') != card['area_id'] and not card['name'])):
                card['front_revision'] = True
            if old and old['number'] != number:
                card['back_revision'] = True
            self.put('cards', card)
            if data.get('initial_completed') and not old:
                self.create_completion(card, valid_day(data['initial_completed']))
            return {'id': card['id']}
        if action in ('publisher.merge.preview', 'publisher.merge'):
            from publisher_data import merge
            return merge(self, data, preview=action.endswith('.preview'))
        if action == 'publisher.phone.add':
            from publisher_data import normalize_contact_phone
            person=self.require('publishers',data.get('id'))
            phone=normalize_contact_phone(data.get('contact_phone'))
            if not phone:raise ValueError('Angiv et gyldigt telefonnummer med landekode.')
            if person.get('contact_phone'):
                if person['contact_phone']==phone:return {'id':person['id']}
                raise ValueError('Telefonnummeret er allerede gemt. Åbn beskeden igen.')
            person['contact_phone']=phone
            self.put('publishers',person)
            return {'id':person['id']}
        if action == 'publisher.save':
            from publisher_data import save
            return save(self,data)
        if action == 'loan.issue':
            if 'additional_card_ids' in data:
                extra = data['additional_card_ids']
                if (not isinstance(extra, list) or not 1 <= len(extra) <= 4
                        or any(not isinstance(ident, str) or not ident for ident in extra)
                        or len(set(extra)) != len(extra) or data.get('card_id') in extra
                        or data.get('initial')):
                    raise ValueError('Vælg højst fem forskellige ledige kort.')
                issue_data = {key: value for key, value in data.items() if key != 'additional_card_ids'}
                results = []
                for ident in [data['card_id'], *extra]:
                    card = self.require('cards', ident)
                    try:
                        result = self._mutate('loan.issue', {**issue_data, 'card_id': ident})
                    except ValueError as exc:
                        raise UIError('Kort {number}: {reason}',number=card['number'],reason=str(exc)) from exc
                    results.append(result['id'])
                    issue_data['publisher_id'] = self.require('loans', result['id'])['publisher_id']
                return {'id': results[0], 'ids': results}
            c = self.require('cards', data['card_id'])
            self._check_paper_handoff(c['id'])
            if c.get('archived'):raise ValueError('Kortet er arkiveret efter sammenlægning.')
            if c.get('planned'):raise ValueError('Kortet er under opbygning og kan ikke udleveres endnu.')
            if self.active_loan(c['id']):
                raise ValueError('Kortet er allerede udleveret.')
            config = self.require('settings', 'config')
            if config['require_revision'] and (c.get('front_revision') or c.get('back_revision')):
                raise ValueError('Kortets ændrede side skal printes og godkendes først.')
            if data.get('publisher_id'):
                publisher = self.require('publishers', data['publisher_id'])
            else:
                name = clean_text(data.get('publisher_name'), 100, True)
                from publisher_data import names
                publisher = next((p for p in self.all('publishers') if any(alias.casefold() == name.casefold() for alias in names(p))), None)
                if not publisher:
                    ident = self._mutate('publisher.save', {'name': name})['id']
                    publisher = self.require('publishers', ident)
            day = loan_day(data.get('date'))
            initial = bool(data.get('initial', False))
            if not initial and config.get('folder_enabled', True) is not False and not c['in_folder'] and data.get('from_box') is not True:
                raise ValueError('Læg kortet i mappen først, eller vælg registrering af et eksisterende udlån.')
            item = {'id': new_id(), 'card_id': c['id'], 'publisher_id': publisher['id'],
                'assigned': day, 'cycle_start': day, 'returned': None, 'initial': initial}
            self.put('loans', item)
            c['in_folder'] = False
            self.put('cards', c)
            return {'id': item['id']}
        if action == 'note.save':
            c=self.require('cards',data['card_id']) if data.get('card_id') else None
            item=dict(self.require('notes',data['id']) if data.get('id') else {'id':new_id(),'date':today(),'created':now('microseconds'),'resolved':False})
            if item.get('entity')=='activity':raise ValueError('Vælg en opgave.')
            if 'assignee_id' in data:
                owner=data['assignee_id']
                if owner is not None and (not isinstance(owner,str) or not re.fullmatch(r'user-[a-f0-9]{32}',owner)):
                    raise ValueError('Vælg en aktiv bruger som ansvarshavende.')
                if 'assignee_before' not in data or data['assignee_before']!=item.get('assignee_id'):
                    raise ValueError('Den ansvarshavende er ændret. Opdater oversigten, og vælg igen.')
                if owner!=item.get('assignee_id'):
                    if item.get('private_creator_id'):
                        raise ValueError('Den ansvarshavende kan ikke ændres på en privat opgave.')
                    item.pop('assigned_by',None)
                    if owner and data.get('_task_actor_id'):
                        item['assigned_by']={'id':data['_task_actor_id'],'name':data['_task_actor_name']}
                item['assignee_id']=owner
            if 'private_task' in data:
                if data.get('id') or type(data['private_task']) is not bool:
                    raise ValueError('Privat synlighed kan kun vælges ved oprettelse.')
                if data['private_task']:
                    if not item.get('assignee_id') or not data.get('_task_actor_id'):
                        raise ValueError('Vælg en ansvarshavende til den private opgave.')
                    item['private_creator_id']=data['_task_actor_id']
            if item.get('private_creator_id') and not item.get('assignee_id'):
                raise ValueError('Vælg en ansvarshavende til den private opgave.')
            if item.get('private_creator_id') and (item.get('followup_key') or data.get('followup_key')):
                raise ValueError('En opfølgning på en fælles oversigt kan ikke være privat.')
            if 'followup_key' in data:
                key=data['followup_key']
                try:parts=json.loads(key) if isinstance(key,str) and len(key)<=1000 else None
                except (ValueError,TypeError):parts=None
                if not isinstance(parts,list) or len(parts)<2 or parts[0] not in ('checks','reprint','loans','addresses') or not all(isinstance(p,str) for p in parts):
                    raise ValueError('Vælg en gyldig opfølgning.')
                if item.get('followup_key') not in (None,key):raise ValueError('Opgavens opfølgning kan ikke ændres.')
                if any(n.get('followup_key')==key and n['id']!=item['id'] for n in self.all('notes')):
                    raise ValueError('Opfølgningen har allerede en opgave. Opdater oversigten.')
                item['followup_key']=key
            item['card_id']=c['id'] if c else None
            item['task']=True
            item['text']=clean_text(data.get('text'),1000,True)
            if 'recurrence' in data:self.task_configure(item,data['recurrence'])
            if 'attachments' in data:
                from task_images import update_images
                update_images(self,item,data['attachments'])
            self.put('notes',item);return {'id':item['id']}
        if action == 'note.resolve':
            item=self.require('notes',data.get('id'))
            if item.get('entity')=='activity':raise ValueError('Vælg en opgave.')
            if item.get('recurrence'):raise ValueError('Vælg en tilbagevendende opgave og markér den aktuelle forekomst udført.')
            if item.get('card_id'):self.require('cards',item['card_id'])
            if type(data.get('resolved'))!=bool:raise ValueError('Ugyldig opgavestatus.')
            if 'reply' in data and (not data['resolved'] or item.get('resolved')):
                raise UIError('Opgaven er allerede udført. Opdater oversigten.')
            if data['resolved'] and not item.get('resolved'):
                self.record_task_completion(item,data,today())
            item.update(resolved=data['resolved'],resolved_at=now() if data['resolved'] else None)
            self.put('notes',item);return {'id':item['id']}
        if action == 'ib.review.resolve':
            item=self.require('notes',data.get('id'))
            loan_id=item.get('loan_id')
            if (not isinstance(loan_id,str) or item.get('id')!='ib-review:'+loan_id
                    or item.get('followup_key')!=json.dumps(['ib-review',loan_id],ensure_ascii=False,separators=(',',':'))):
                raise ValueError('Vælg en IB-opfølgning fra listen.')
            if item.get('resolved'):
                raise ValueError('IB-opfølgningen er allerede afsluttet. Opdater oversigten.')
            self.record_task_completion(item,{},today())
            item.update(resolved=True,resolved_at=now())
            self.put('notes',item)
            return {'id':item['id']}
        if action == 'loan.reminder.add':
            from loan_calendar import review_deadline
            loan=self.require('loans',data.get('id'))
            if loan.get('returned') or loan.get('cycle_start')!=data.get('cycle_start') or loan.get('publisher_id')!=data.get('publisher_id'):
                raise ValueError('Udleveringen er ændret. Opdater oversigten.')
            threshold=review_deadline(loan['cycle_start'])
            if threshold>=date.today():raise ValueError('Kortet er ikke udleveret for længe.')
            card=self.require('cards',loan['card_id'])
            if card.get('archived') or card.get('planned'):raise ValueError('Vælg et aktivt kort.')
            count=loan.get('reminder_count',0)
            if type(count) is not int or not 0<=count<999999:raise ValueError('Ugyldigt antal påmindelser.')
            loan['reminder_count']=count+1
            self.put('loans',loan)
            return {'id':loan['id'],'reminder_count':loan['reminder_count']}
        if action == 'loan.finish':
            loan = self.require('loans', data['id'])
            if loan.get('returned'):
                raise ValueError('Kortet er allerede afleveret.')
            c = self.require('cards', loan['card_id'])
            # Only the private authenticated inbox can supply separate closure
            # and completion dates. Public paper actions retain their single day.
            if portal_return is None:
                day = loan_day(data.get('date'))
                completion_day = day
            else:
                from zoneinfo import ZoneInfo
                service_today = datetime.now(ZoneInfo('Europe/Copenhagen')).date().isoformat()
                day = valid_day(portal_return[0], future=True)
                completion_day = (valid_day(portal_return[1], future=True)
                                  if portal_return[1] is not None else None)
                if (day != portal_return[0] or day != data.get('date') or day > service_today
                        or data.get('retain') is not False
                        or type(data.get('complete')) is not bool
                        or data['complete'] != (completion_day is not None)
                        or (completion_day is not None and not
                            loan['cycle_start'] <= completion_day <= day)):
                    raise OutboxQuarantined('Invalid authoritative Portal return dates')
            if day < loan['cycle_start']:
                raise ValueError('Datoen skal være efter udlevering / seneste gennemgang.')
            note=clean_text(data.get('note'),1000)
            complete = bool(data.get('complete'))
            retain = bool(data.get('retain'))
            revise_ib=data.get('revise_ib',False)  # Older clients may omit the choice.
            if type(revise_ib) is not bool:
                raise ValueError('Vælg Ja eller Nej til IB-revision.')
            if retain and revise_ib:
                raise ValueError('IB-opfølgning kan kun oprettes ved indlevering.')
            if retain and not complete:
                raise ValueError('En ny gennemgang kan kun starte efter en afsluttet gennemgang.')
            completion = self.create_completion(c, completion_day, loan['id']) if complete else None
            if retain:
                loan['cycle_start'] = day
                loan.pop('reminder_count',None)
            else:
                loan['returned'] = day
                # Explicit final-cycle linkage. Missing key means legacy history;
                # null means an intentional return without completion.
                loan['return_completion_id'] = completion['id'] if completion else None
                if portal_return is not None:
                    loan['return_date_independent'] = True
                c['in_folder'] = False
                self.put('cards', c)
            self.put('loans', loan)
            if retain and self._desktop_outbox:
                self._desktop_outbox.active.retained.add(loan['id'])
            if note:self.put('notes',{'id':new_id(),'card_id':c['id'],'loan_id':loan['id'],'date':day,'text':note,'created':now('microseconds'),'resolved':False})
            if revise_ib:
                # Written atomically with the return; the loan ID is the deduplication key.
                self.put('notes',{'id':'ib-review:'+loan['id'],'card_id':c['id'],
                    'loan_id':loan['id'],'followup_key':json.dumps(['ib-review',loan['id']],ensure_ascii=False,separators=(',',':')),
                    'date':day,'created':now('microseconds'),'text':'Revidér IB på det fysiske distriktskort.',
                    'resolved':False})
            return {'id': loan['id']}
        if action == 'folder.set_many':
            # One locked transaction, but each card is validated through the same
            # domain operation as a single move. A stale/issued card cannot block
            # the other explicitly selected cards.
            ids = data.get('ids')
            if (not isinstance(ids, list) or not 1 <= len(ids) <= 500
                    or any(not isinstance(i, str) or not i or len(i) > 100 for i in ids)
                    or len(set(ids)) != len(ids)
                    or data.get('in_folder') is not True
                    or data.get('expected_in_folder') is not False):
                raise ValueError('Vælg 1–500 forskellige kort, der skal lægges i mappen.')
            updated, skipped = [], []
            for ident in ids:
                try:
                    self._mutate('folder.set', {'ids': [ident],
                        'in_folder': True, 'expected_in_folder': False})
                except (ValueError, KeyError) as error:
                    skipped.append({'id': ident, 'reason': str(error)})
                else:
                    updated.append(ident)
            return {'count': len(updated), 'updated': updated, 'skipped': skipped}
        if action == 'folder.set':
            if self.require('settings', 'config').get('folder_enabled', True) is False:
                raise ValueError('Mappen er slået fra under Menighedstilpasning.')
            ids = data.get('ids', [])
            if not isinstance(ids, list) or any(not isinstance(i, str) for i in ids) or len(ids) != len(set(ids)):
                raise ValueError('Ugyldig kortliste eller samme kort valgt flere gange.')
            expected = data.get('expected_in_folder')
            if 'expected_in_folder' in data and not isinstance(expected, bool):
                raise ValueError('Ugyldig forventet kortplacering.')
            # Check all cards before writing any changes; another session may have
            # moved or issued one since the picker was opened.
            cards = [self.require('cards', ident) for ident in ids]
            for c in cards:
                if data.get('in_folder') and c.get('planned'):
                    raise ValueError('Kortet er under opbygning og kan ikke lægges i mappen.')
                if self.active_loan(c['id']):
                    raise ValueError('Et udlånt kort kan ikke lægges i mappen.')
                if 'expected_in_folder' in data and bool(c.get('in_folder')) != expected:
                    raise ValueError('Kortet er allerede flyttet. Opdater siden og vælg igen.')
            for c in cards:
                c['in_folder'] = bool(data.get('in_folder'))
                self.put('cards', c)
            return {'count': len(ids)}
        if action == 'area.save':
            old = self.get('settings', data.get('id')) if data.get('id') else None
            if data.get('id') and not old:
                raise ValueError('Posten er ændret eller slettet. Opdater siden.')
            if old and (old['id'] == 'config' or old.get('entity')):
                raise ValueError('Ugyldigt område.')
            name = clean_text(data.get('name'), 80, True)
            if any(a['id'] != 'config' and a.get('name', '').casefold() == name.casefold() and a['id'] != data.get('id') for a in self.all('settings') + self.all('settings', deleted=True)):
                raise ValueError('Områdenavnet findes allerede (evt. i 48-timers gendannelse).')
            previous_color = (old or {}).get('map_color', '#477596')
            color = data.get('map_color', previous_color)
            if not isinstance(color, str) or not re.fullmatch(r'#[0-9a-fA-F]{6}', color):
                raise ValueError('Vælg en gyldig områdefarve.')
            color = color.lower()
            color_changed = bool(old and color != previous_color.lower())
            if color_changed and data.get('reset_card_colors') is not True:
                raise ValueError('Bekræft at tidligere kortfarver overskrives for hele området.')
            item = dict(old or {'id': new_id()})
            item.update(name=name, map_color=color)
            if old and old.get('name') != name:
                for c in self.all('cards'):
                    if c.get('area_id') == item['id'] and not c.get('name'):
                        c['front_revision'] = True
                        self.put('cards', c)
            if color_changed:
                # Deliberately reset every previous card override in one transaction.
                # A card may receive its own colour again after this operation.
                for c in self.all('cards'):
                    if c.get('area_id') == item['id']:
                        c['map_color'] = color
                        self.put('cards', c)
            self.put('settings', item)
            return {'id': item['id']}
        if action == 'area.delete':
            ident = data.get('id')
            if ident == 'config':
                raise ValueError('Ugyldigt område.')
            if self.require('settings', ident).get('entity'):raise ValueError('Ugyldigt område.')
            restore_cards = []
            for c in self.all('cards'):
                if c.get('area_id') == ident:
                    restore_cards.append(c['id'])
                    c['area_id'] = ''
                    if not c.get('name'): c['front_revision'] = True
                    self.put('cards', c)
            area_item = self.require('settings', ident)
            area_item['restore_cards'] = restore_cards
            self.put('settings', area_item)
            batch, stamp = new_id(), now()
            self.mark_deleted('settings', ident, batch, stamp)
            return {'batch': batch}
        if action in ('split.suggestion.ignore','split.suggestion.restore'):
            config=dict(self.require('settings','config'))
            ignored=dict(config.get('split_suggestion_ignored') or {})
            ident=data.get('card_id')
            if not isinstance(ident,str) or not ident or len(ident)>100:
                raise ValueError('Vælg et gyldigt distriktskort.')
            if action=='split.suggestion.ignore':
                c=self.require('cards',ident)
                limit=config.get('split_visit_limit',50)
                fingerprint=split_fingerprint(c,limit)
                if not fingerprint or data.get('fingerprint')!=fingerprint:
                    raise ValueError('Opdelingsforslaget er ændret. Opdater listen først.')
                reason=clean_text(data.get('reason'),300,True)
                ignored[ident]={'fingerprint':fingerprint,'reason':reason,'at':now()}
            else:
                if ident not in ignored:raise ValueError('Forslaget er allerede gendannet.')
                ignored.pop(ident)
            config['split_suggestion_ignored']=ignored
            self.put('settings',config)
            return {}
        if action in ('portal.setup.enable', 'portal.setup.disable'):
            if type(data) is not dict or data:
                raise ValueError('Portal-aktivering tager ingen opsætningsdata.')
            config = dict(self.require('settings', 'config'))
            enabled = action == 'portal.setup.enable'
            if (config.get('portal_opt_in') is True) != enabled:
                config['portal_opt_in'] = enabled
                config['portal_setup_generation'] = config.get('portal_setup_generation', 0) + 1
                self.put('settings', config)
            # Pause only the local setup/probe. Do not clear the address,
            # modify peer or reservation state, or infer connection rights.
            return {'state': 'setup' if enabled else 'disabled'}
        if action == 'portal.setup.address':
            from portal_setup import browser_origin
            config = dict(self.require('settings', 'config'))
            if config.get('portal_opt_in') is not True:
                raise ValueError('Aktivér Portal før opsætning.')
            if type(data) is not dict or set(data) != {'origin'}:
                raise ValueError('Angiv en HTTPS-adresse til Portal uden sti eller login.')
            # This is presentation configuration only. It is never dialed.
            origin = browser_origin(data['origin'])
            if config.get('portal_browser_origin') != origin:
                config['portal_browser_origin'] = origin
                # A switch away and back still invalidates the previously
                # observed configuration and any unfinished connection check.
                config['portal_setup_generation'] = config.get('portal_setup_generation', 0) + 1
                self.put('settings', config)
            return {'state': 'setup', 'origin': origin}
        if action == 'settings.save':
            c = dict(self.require('settings', 'config'))
            if 'address_provider' in data:
                from address_provider import set_preference
                set_preference(self,c,data['address_provider'])
            if 'external_data_enabled' in data:
                if type(data['external_data_enabled']) is not bool:raise ValueError('Vælg om ekstern datahentning er tilladt.')
                c['external_data_enabled']=data['external_data_enabled']
            if 'drive_map_transparency' in data:
                transparency=data['drive_map_transparency']
                if type(transparency) is not int or not 0<=transparency<=100:raise ValueError('Gennemsigtigheden skal være 0–100 %.')
                c['drive_map_transparency']=transparency
            if 'dashboard_chart_period' in data:
                period=data['dashboard_chart_period']
                if period not in ('service','calendar'):
                    raise UIError('Vælg tjenesteår eller kalenderår for forsidens månedsgraf.')
                c['dashboard_chart_period']=period
            if 'dashboard_goal_days' in data:
                goals=data['dashboard_goal_days']
                if (not isinstance(goals,dict) or set(goals)!={'queue','loan'}
                        or any(value is not None and (type(value) is not int or not 1<=value<=1095) for value in goals.values())):
                    raise UIError('Vælg mellem 1 og 1.095 dage for hvert forsidemål, eller lad feltet stå tomt.')
                c['dashboard_goal_days']=dict(goals)
            if 'portal_suggestion_limit' in data:
                count=data['portal_suggestion_limit']
                if type(count) is not int or not 0<=count<=15:
                    raise ValueError('Vælg mellem 0 og 15 kortforslag til Portal.')
                c['portal_suggestion_limit']=count
            if 'publisher_suggestion_limit' in data:
                count=data['publisher_suggestion_limit']
                if type(count) is not int or not 0<=count<=15:raise ValueError('Vælg mellem 0 og 15 forkynderforslag.')
                c['publisher_suggestion_limit']=count
            if 'ib_auto_match_threshold' in data:
                threshold=data['ib_auto_match_threshold']
                if type(threshold) is not int or not 80<=threshold<=99:raise ValueError('IB-matchgrænsen skal være 80–99 %.')
                c['ib_auto_match_threshold']=threshold
            previous_layout=(c.get('international_street_grouping','locality'),c.get('international_number_style','auto'))
            for field,allowed in (('international_street_grouping',('locality','postcode')),('international_number_style',('auto','parity','exact'))):
                if field in data:
                    if data[field] not in allowed:raise ValueError('Ugyldigt internationalt vejlinjeformat.')
                    c[field]=data[field]
            new_layout=(c.get('international_street_grouping','locality'),c.get('international_number_style','auto'))
            if previous_layout!=new_layout:
                from geography import card_street_rows
                for card in self.all('cards'):
                    if any(a.get('source')=='Overture Maps' for a in card.get('geo_addresses',[])):
                        rows=card_street_rows(card,c)
                        if rows!=card.get('addresses'):
                            card['addresses']=rows;card['front_revision']=True;self.put('cards',card)
            minimum = int(data.get('folder_minimum', c.get('folder_minimum',0)))
            rural = int(data.get('rural_minimum', c.get('rural_minimum',0)))
            mode = data.get('rural_mode', c.get('rural_mode', 'auto'))
            years = data.get('history_years', c.get('history_years', DEFAULT_HISTORY_YEARS))
            if type(years) is not int or not 1 <= years <= MAX_HISTORY_YEARS:
                raise ValueError('Antal år med historik skal være mellem 1 og 100.')
            if mode == 'auto':
                rural = min(rural, minimum)
            if not 0 <= minimum <= 1000 or not 0 <= rural <= minimum or mode not in ('auto', 'manual'):
                raise ValueError('Kontrollér minimum og antal landkort.')
            limit=data.get('split_visit_limit',c.get('split_visit_limit',50))
            if type(limit) is not int or not 1<=limit<=1000:
                raise ValueError('Grænsen for besøg pr. kort skal være 1–1.000.')
            # Local suggestions only: never used to reject loan.issue / loan.finish.
            defaults = DEFAULT_PUBLISHER_CARD_GUIDANCE
            limits = data.get('publisher_card_guidance', c.get('publisher_card_guidance', defaults))
            if not isinstance(limits, dict) or set(limits) != set(defaults) or any(
                type(value) is not int or not 0 <= value <= 100 for value in limits.values()
            ):
                raise ValueError('Kontrollér de vejledende kortantal (0–100).')
            folder_enabled = data.get('folder_enabled', c.get('folder_enabled', True))
            if type(folder_enabled) is not bool:
                raise ValueError('Vælg om menigheden bruger en mappe.')
            labels = data.get('location_labels', c.get('location_labels', {}))
            if (not isinstance(labels, dict) or set(labels) - LOCATION_LABEL_KEYS
                    or any(not isinstance(value, str) or len(value.strip()) > 48
                           or any(ord(char) < 32 or ord(char) == 127 for char in value)
                           for value in labels.values())):
                raise ValueError('Stednavne må højst være 48 tegn og må ikke indeholde kontroltegn.')
            normalized = {key: value.strip() for key, value in labels.items() if value.strip()}
            template = data.get('overdue_message_template', c.get('overdue_message_template'))
            if template is not None:
                if (not isinstance(template, str) or not template.strip() or len(template) > 3000
                        or '{kort}' not in template or any(ord(char) < 32 and char not in '\n\t'
                                                            or ord(char) == 127 for char in template)):
                    raise ValueError('Beskedskabelonen skal indeholde {kort}, være højst 3.000 tegn og må ikke indeholde kontroltegn.')
            c.update(congregation=clean_text(data.get('congregation', c.get('congregation')), 100),
                folder_minimum=minimum, rural_mode=mode, rural_minimum=rural,
                require_revision=bool(data.get('require_revision', c.get('require_revision'))),
                publisher_card_guidance=dict(limits), split_visit_limit=limit,
                folder_enabled=folder_enabled, location_labels=normalized,
                history_years=years)
            if template is not None:
                c['overdue_message_template'] = template
            from overdue_templates import validate_overdue_templates
            c.update(validate_overdue_templates(data))
            if 'portal_group_overdue' in data:
                setting = data['portal_group_overdue']
                if type(setting) is not dict or set(setting) != {'group', 'months'}:
                    raise ValueError('Vælg en tjenestegruppe og en grænse for gamle kort.')
                group, months = setting['group'], setting['months']
                if (type(group) is not str or not group or len(group) > 160
                        or not group.isprintable()
                        or group not in {person.get('group') for person in self.all('publishers')}
                        or type(months) is not int or not 1 <= months <= 24):
                    raise ValueError('Vælg en eksisterende tjenestegruppe og 1–24 kalendermåneder.')
                cutoffs = dict(c.get('portal_group_overdue_months', {}))
                if months == 4:
                    cutoffs.pop(group, None)
                else:
                    cutoffs[group] = months
                c['portal_group_overdue_months'] = cutoffs
            if minimum!=self.require('settings','config')['folder_minimum'] or data.get('folder_minimum_confirmed') is True:
                c['folder_minimum_configured']=True
            self.put('settings', c)
            return {}
        if action == 'completion.record':
            card = self.require('cards', data.get('card_id'))
            if self.active_loan(card['id']):
                raise ValueError('Kortet er udleveret. Brug Gennemgået · behold kort eller Aflever.')
            day = valid_day(data.get('date'))
            if any(e['card_id'] == card['id'] and e['date'] == day for e in self.all('completions')):
                raise ValueError('Gennemgangen er allerede registreret på denne dato.')
            note=clean_text(data.get('note'),1000)
            item = self.create_completion(card, day)
            if note:self.put('notes',{'id':new_id(),'card_id':card['id'],'completion_id':item['id'],'date':day,'text':note,'created':now('microseconds'),'resolved':False})
            return {'id': item['id']}
        if action == 'print.profile.save':
            import math
            side = data.get('side')
            if side not in ('front', 'back'):
                raise ValueError('Vælg forside eller bagside.')
            profile = dict(data.get('profile') or {})
            for key, low, high in (('width', 50, 190), ('height', 50, 277), ('x', -10, 10), ('y', -10, 10)):
                try:
                    value = float(profile[key])
                except (KeyError, ValueError, TypeError):
                    raise ValueError('Kontrollér mål og placering.')
                if not math.isfinite(value) or not low <= value <= high:
                    raise ValueError('Kontrollér mål og placering.')
                profile[key] = value
            if profile.get('orientation') not in ('portrait', 'landscape') or profile.get('paper') not in ('cut', 'a4') or profile.get('mode') not in ('full', 'data'):
                raise ValueError('Kontrollér retning, papir og tryk.')
            if (profile['orientation'] == 'portrait') != (profile['height'] >= profile['width']):
                raise ValueError('Retning og kortmål stemmer ikke overens.')
            form_language=profile.get('form_language')
            if form_language is not None and form_language not in ('da','en'):raise ValueError('Vælg dansk eller engelsk formular.')
            # The installation's settings are local to its congregation. Keep separate
            # placement presets for the Danish and English S-12 source forms.
            layout=profile.get('s12_layout',{}) if side=='front' else {}
            if not isinstance(layout,dict) or set(layout)-{'da','en'}:
                raise ValueError('Ugyldig S-12-skabelon.')
            checked={}
            for language,positions in layout.items():
                if not isinstance(positions,dict) or set(positions)!={'title','number','streets','qr'}:
                    raise ValueError('Kontrollér S-12-felterne.')
                checked[language]={}
                for field,offset in positions.items():
                    if not isinstance(offset,dict) or set(offset)!={'x','y','scale'}:
                        raise ValueError('Kontrollér S-12-positionerne.')
                    values={}
                    for key,low,high in (('x',-2,2),('y',-2,2),('scale',1,1) if field=='qr' else ('scale',0.95,1.05)):
                        value=offset.get(key)
                        if isinstance(value,bool) or not isinstance(value,(int,float)) or not math.isfinite(value) or not low<=value<=high:
                            raise ValueError('S-12-offset skal være højst 2 mm; tekstskala 95–105 %. QR-størrelse fastholdes.')
                        values[key]=float(value)
                    checked[language][field]=values
            profile = {key: profile[key] for key in ('orientation', 'paper', 'mode', 'width', 'height', 'x', 'y')}
            if form_language is not None:profile['form_language']=form_language
            if side=='front' and checked:profile['s12_layout']=checked
            config = dict(self.require('settings', 'config'))
            profiles = dict(config.get('print_profiles') or {})
            profiles[side] = profile
            config['print_profiles'] = profiles
            self.put('settings', config)
            return {}
        if action == 'visit.save':
            old = self.get('visits', data.get('id')) if data.get('id') else None
            if data.get('id') and not old:
                raise ValueError('Posten er ændret eller slettet. Opdater siden.')
            scheduled = data.get('scheduled', (old or {}).get('scheduled', False))
            if type(scheduled) is not bool:
                raise UIError('Vælg en gyldig status for KTM-besøget.')
            day = valid_day(data.get('date'), future=scheduled)
            if scheduled and day < date.today().isoformat() and (not old or not old.get('scheduled') or day != old['date']):
                raise UIError('Vælg dags dato eller en fremtidig dato for planlagte KTM-besøg.')
            # Existing non-Tuesday dates remain readable and can be saved unchanged.
            # New dates represent the Tuesday in the CO visit week.
            if (not old or day != old['date']) and date.fromisoformat(day).weekday() != 1:
                raise UIError('Vælg tirsdagen i KTM-ugen')
            item = dict(old or {'id': new_id(), 'note': ''})
            item['date'] = day
            if scheduled:item['scheduled'] = True
            else:item.pop('scheduled',None)
            # Omitted note means untouched, not cleared: preserve all historic remarks.
            if 'note' in data:
                item['note'] = clean_text(data['note'], 200)
            self.put('visits', item)
            return {'id': item['id']}
        if action == 'ib.save':
            from ib_address_suggestions import (address_fields, card_addresses, ib_postcode,
                                                international_address, international_ib)
            c = self.require('cards', data['card_id'])
            old = self.get('ib', data.get('id')) if data.get('id') else None
            if data.get('id') and not old:
                raise ValueError('Posten er ændret eller slettet. Opdater siden.')
            if old and old['card_id'] != c['id']:
                raise ValueError('IB tilhører et andet kort.')
            item = dict(old or {'id': new_id(), 'card_id': c['id']})
            payload = dict(data)
            address_id = clean_text(payload.get('address_id'), 160)
            address = None
            if address_id:
                addresses = card_addresses(self, c)
                address = next((a for a in addresses if a and a.get('id') == address_id), None)
                if not address:
                    raise ValueError('Adressen er ikke på dette distriktskort. Vælg en adresse fra kortets liste.')
                payload.update(address_fields(address))
                if any(i['id'] != item['id'] and i['card_id'] == c['id'] and (i.get('address_id') == address_id or i['road'].casefold() == payload['road'].casefold() and i['number'].casefold() == payload['number'].casefold()) for i in self.all('ib')):
                    raise ValueError('Denne adresse er allerede registreret som IB.')
                item['address_id'] = address_id
            elif 'address_id' in payload:
                item.pop('address_id', None)
            item.update(road=clean_text(payload.get('road'), 120, True),
                        number=clean_text(payload.get('number'), 80, True))
            if not ib_address_only:
                date_text=clean_text(payload.get('date_text'),60)
                if date_text and re.fullmatch(r'\d{4}-\d{2}-\d{2}',date_text):
                    raise ValueError('Brug datofeltet til en præcis dato.')
                item['date'] = '' if date_text else valid_day(payload.get('date'))
                if date_text:item['date_text']=date_text
                else:item.pop('date_text',None)
            if 'postcode' in payload:
                international = (international_address(address) if address else
                                 international_ib(self, card_addresses(self, c)))
                # Existing international manual IB can still be edited after a source switch.
                if old and address is None and payload['postcode'] == old.get('postcode'):
                    international = True
                postcode = ib_postcode(payload['postcode'], international)
                item['postcode']=postcode
                item['missing_fields']=[] if postcode else ['postcode']
            from ib_address_suggestions import independent_ib_print
            independent_ib_print(self,c,old,item,data)
            self.put('ib', item)
            c['back_revision'] = True
            self.put('cards', c)
            return {'id': item['id']}
        if action == 'revision.approve_many':
            entries=data.get('entries')
            if not isinstance(entries,list) or not entries or len(entries)>10000:
                raise ValueError('Vælg de printede sider, der skal godkendes.')
            context=self.print_context();checked=[];seen=set()
            for item in entries:
                if not isinstance(item,dict) or item.get('side') not in ('front','back'):
                    raise ValueError('Vælg forside eller bagside.')
                side=item['side'];c=self.require('cards',item.get('card_id'))
                key=(c['id'],side)
                if key in seen:raise ValueError('Den samme side er valgt flere gange.')
                seen.add(key)
                if c.get('archived') or item.get('token')!=self.print_token(c,side,context):
                    raise ValueError('Printgrundlaget er ændret. Åbn print igen.')
                checked.append((c['id'],side))
            approved=0
            for ident,side in checked:
                c=self.require('cards',ident)
                if not c.get(side+'_revision'):continue
                c[side+'_revision']=False;c[side+'_approved']=now();self.put('cards',c);approved+=1
            return {'approved':approved,'selected':len(checked)}
        if action == 'revision.approve':
            c = self.require('cards', data['card_id'])
            side = data.get('side')
            if side not in ('front', 'back'):
                raise ValueError('Vælg forside eller bagside.')
            c[side + '_revision'] = False
            c[side + '_approved'] = now()
            self.put('cards', c)
            return {}
        if action == 'map.save':
            import base64
            image = data.get('image', '')
            if image:
                if len(image) > 8000000:
                    raise ValueError('Kortbilledet må højst være 5 MB.')
                try:
                    header, encoded = image.split(',', 1)
                    content = base64.b64decode(encoded, validate=True)
                except Exception:
                    raise ValueError('Ugyldigt billede.')
                if not ((header == 'data:image/png;base64' and content.startswith(b'\x89PNG\r\n\x1a\n')) or (header == 'data:image/jpeg;base64' and content.startswith(b'\xff\xd8'))):
                    raise ValueError('Brug PNG eller JPEG.')
                if len(content) > 5 * 1024 * 1024:
                    raise ValueError('Kortbilledet må højst være 5 MB.')
                self.put('maps', {'id': 'background', 'image': image, 'name': clean_text(data.get('name'), 150)})
                # A new background invalidates all outlines to prevent misleading geography.
                for c in self.all('cards'):
                    if c.get('polygon'):
                        c['polygon'] = []
                        self.put('cards', c)
            return {}
        if action == 'map.outline':
            c = self.require('cards', data['card_id'])
            points = data.get('points', [])
            if not isinstance(points, list) or (points and len(points) < 3) or len(points) > 150:
                raise ValueError('En grænse skal have mindst tre punkter.')
            norm = []
            for pt in points:
                if len(pt) != 2:
                    raise ValueError('Ugyldigt punkt.')
                x, y = float(pt[0]), float(pt[1])
                if not (0 <= x <= 1000 and 0 <= y <= 700):
                    raise ValueError('Punkt uden for kortet.')
                norm.append([round(x, 2), round(y, 2)])
            c['polygon'] = norm
            self.put('cards', c)
            return {}
        if action == 'delete':
            module = data.get('module')
            if module not in ('cards', 'ib', 'visits', 'loans', 'completions', 'ignored', 'notes', 'publishers'):
                raise ValueError('Denne post kan ikke slettes her.')
            item = self.require(module, data['id'])
            if module == 'publishers':
                # Require the exact observed person, not an ID from an out-of-date dialog.
                expected = data.get('expected')
                fields = ('name', 'group', 'group_role', 'pioneer')
                if (data.get('confirmation') != 'SLET FORKYNDER'
                        or not isinstance(expected, dict)
                        or set(expected) not in (set(fields), set(fields)|{'aliases'})):
                    raise ValueError('Bekræft sletningen af forkynderen igen.')
                if any(item.get(key, '' if key != 'pioneer' else False) != expected[key] for key in fields):
                    raise ValueError('Forkynderen er ændret. Opdater og kontrollér før sletning.')
                if item.get('aliases', []) != expected.get('aliases', []):
                    raise ValueError('Forkynderen er ændret. Opdater og kontrollér før sletning.')
                # Both current and recoverable assignments retain the person ID.
                # Never orphan S-13 allocations, returns or old reports.
                if any(loan.get('publisher_id') == item['id']
                       for loan in self.all('loans') + self.all('loans', deleted=True)):
                    raise ValueError('Forkynderen har udleveringer eller historik og kan ikke slettes. Behold forkynderen for at bevare historikken.')
            if module == 'loans':
                if 'history_token' in data:
                    c=self.require('cards',item['card_id'])
                    history=[loan for loan in self.all('loans') if loan['card_id']==item['card_id']]
                    expected=self.loan_history_tokens([c],history)[item['card_id']]
                    valid=isinstance(data['history_token'],str) and data['history_token']==expected
                else:
                    # Older browser tabs retain their conservative revision guard.
                    valid=data.get('history_revision')==self.revision
                if not valid:raise ValueError('Historikken er ændret. Opdater og vælg udleveringen igen.')
                if not item.get('returned'):
                    c = self.require('cards', item['card_id'])
                    if c.get('archived'):
                        raise ValueError('Kortet er arkiveret efter sammenlægning.')
                    location = data.get('location')
                    if location not in ('folder', 'box'):
                        raise ValueError('Vælg, hvor det fysiske kort ligger.')
                    c['in_folder'] = location == 'folder'
                    self.put('cards', c)
                # Legacy histories can already overlap. Recovery only rejects new conflicts.
                item['delete_overlaps'] = sorted(self.overlapping_loans(item))
                self.put('loans', item)
            batch, stamp = new_id(), now()
            self.mark_deleted(module, item['id'], batch, stamp)
            if module == 'cards':
                for m in ('loans', 'completions', 'ib', 'notes'):
                    for child in self.all(m):
                        if child['card_id'] == item['id']:
                            self.mark_deleted(m, child['id'], batch, stamp)
            if module == 'ib':
                c = self.require('cards', item['card_id'])
                c['back_revision'] = True
                self.put('cards', c)
            if module == 'completions':
                c = self.require('cards', item['card_id'])
                remaining = [e for e in self.all('completions') if e['card_id'] == c['id']]
                day = item['date']
                if not any(e['date'] == day for e in remaining):
                    # Reports also read previous_completed as evidence of older history.
                    # Remove references to the erroneous date, including in recoverable records.
                    previous = item.get('previous_completed')
                    if previous and previous >= day:
                        previous = None
                    for e in remaining + self.all('completions', deleted=True):
                        if e['id'] != item['id'] and e['card_id'] == c['id'] and e.get('previous_completed') == day:
                            clean = self.get('completions', e['id'], deleted=True)
                            clean['previous_completed'] = previous
                            self.put('completions', clean)
                            e['previous_completed'] = previous
                if c.get('last_completed') == day:
                    dates = [e['date'] for e in remaining]
                    dates.extend(e['previous_completed'] for e in remaining if e.get('previous_completed'))
                    if item.get('previous_completed') and item['previous_completed'] < day:
                        dates.append(item['previous_completed'])
                    c['last_completed'] = max(dates, default=None)
                    self.put('cards', c)
            return {'batch': batch}
        if action == 'recovery.purge':
            batch=data.get('batch')
            if not isinstance(batch,str) or not batch:raise ValueError('Vælg en post fra Gendan ved fejl.')
            from task_images import purge_note_images
            purge_note_images(self, 'batch=?', batch)
            count=0
            for module in MODULES:
                if module=='maps':continue
                cursor=self.db.execute('DELETE FROM '+self.alias(module)+'.records WHERE deleted_at IS NOT NULL AND batch=?',(batch,))
                if cursor.rowcount:self._dirty_modules.add(module)
                count+=cursor.rowcount
            if not count:raise ValueError('Posten findes ikke længere i Gendan ved fejl.')
            return {'count':count}
        if action == 'restore':
            batch = data.get('batch')
            entries = [(m, item) for m in MODULES for item in self.all(m, deleted=True) if item['_batch'] == batch]
            if not entries:
                raise ValueError('Gendannelsesperioden er udløbet.')
            for module, item in entries:
                if module == 'publishers':
                    from card_import import norm
                    from publisher_data import UNIQUE_GROUP_ROLES, names
                    for other in self.all('publishers'):
                        if other['id'] == item['id']:continue
                        if {n.casefold() for n in names(other)} & {n.casefold() for n in names(item)}:
                            raise ValueError('Navnet findes allerede. Ret den eksisterende forkynder før gendannelse.')
                        if (item.get('group_role') in UNIQUE_GROUP_ROLES
                                and item.get('group_role') == other.get('group_role')
                                and norm(item.get('group')) == norm(other.get('group'))):
                            raise ValueError('Der er flere med samme gruppefunktion i tjenestegruppen. Ret valget før gemning.')
                if module=='cards':
                    from geo_store import address_key
                    keys={address_key(a) for a in item.get('geo_addresses',[])};ids=set(item.get('address_ids',[]))
                    if any(ids.intersection(c.get('address_ids',[])) or keys.intersection(address_key(a) for a in c.get('geo_addresses',[])) for c in self.all('cards')):
                        raise ValueError('Adresser fra det slettede kort er nu på et andet kort. Fjern dem derfra før gendannelse.')
                    if any(i['address_id'] in ids for i in self.all('ignored')):raise ValueError('En adresse fra kortet er nu markeret Se bort fra. Fjern markeringen før gendannelse.')
                if module == 'ignored':
                    from geo_store import address_key
                    a=self.get('geo',item['address_id'])
                    if not a:raise ValueError('Adressen findes ikke længere.')
                    if any(i['address_id']==item['address_id'] for i in self.all('ignored')):
                        raise ValueError('Adressen er allerede markeret Se bort fra.')
                    if any(item['address_id'] in c.get('address_ids',[]) or any(address_key(a)==address_key(old) for old in c.get('geo_addresses',[])) for c in self.all('cards')):
                        raise ValueError('Adressen er nu på et distriktskort. Fjern den fra kortet før gendannelse af Se bort fra.')
                if module in ('ib', 'loans', 'completions') and not self.get('cards', item['card_id']) and not any(m == 'cards' and i['id'] == item['card_id'] for m, i in entries):
                    raise ValueError('Gendan kortet først.')
                if module == 'loans' and not item.get('returned'):
                    c = self.require('cards', item['card_id'])
                    if c.get('archived'):
                        raise ValueError('Kortet er arkiveret efter sammenlægning.')
                    if c.get('planned'):
                        raise ValueError('Kortet er under opbygning og kan ikke udleveres endnu.')
                    if self.active_loan(c['id']):
                        raise ValueError('Kortet har allerede et nyt aktivt udlån.')
                    if c.get('in_folder'):
                        c['in_folder'] = False
                        self.put('cards', c)
                if module == 'loans' and 'delete_overlaps' in item:
                    if self.overlapping_loans(item).difference(item['delete_overlaps']):
                        raise ValueError('Udleveringen overlapper en anden udlevering og kan ikke gendannes.')
                    clean = self.get('loans', item['id'], deleted=True)
                    clean.pop('delete_overlaps')
                    self.put('loans', clean)
                self._dirty_modules.add(module)
                self.db.execute('UPDATE ' + self.alias(module) + '.records SET deleted_at=NULL,batch=NULL WHERE id=?', (item['id'],))
                if module == 'settings' and item.get('restore_cards'):
                    for ident in item['restore_cards']:
                        c = self.get('cards', ident)
                        if c and not c.get('area_id'):
                            c['area_id'] = item['id']
                            if not c.get('name'): c['front_revision'] = True
                            self.put('cards', c)
                    clean = self.require('settings', item['id'])
                    clean.pop('restore_cards', None)
                    self.put('settings', clean)
                if module == 'ib' and self.get('cards', item['card_id']):
                    c = self.require('cards', item['card_id']); c['back_revision'] = True; self.put('cards', c)
                if module == 'completions' and self.get('cards', item['card_id']):
                    c = self.require('cards', item['card_id'])
                    c['last_completed'] = max(c.get('last_completed') or '', item['date'])
                    self.put('cards', c)
            return {}
        if action == 'history.cleanup':
            cutoff = self.history_cutoff()
            batch, stamp, count = new_id(), now(), 0
            for m in ('loans', 'completions'):
                for item in self.all(m):
                    day = item.get('returned') if m == 'loans' else item['date']
                    if day and day < cutoff:
                        self.mark_deleted(m, item['id'], batch, stamp); count += 1
            return {'batch': batch, 'count': count}
        raise ValueError('Ukendt handling.')

    def history_years(self):
        years = self.require('settings', 'config').get('history_years', DEFAULT_HISTORY_YEARS)
        return years if type(years) is int and 1 <= years <= MAX_HISTORY_YEARS else DEFAULT_HISTORY_YEARS

    def history_cutoff(self):
        d = date.today()
        year = d.year - self.history_years()
        try:
            return d.replace(year=year).isoformat()
        except ValueError:
            return d.replace(year=year, day=28).isoformat()

    def close(self):
        try:
            if getattr(self, 'db', None) is not None:
                self.db.close()
        finally:
            if self._d20_instance is not None:
                os.close(self._d20_instance)
                self._d20_instance = None
