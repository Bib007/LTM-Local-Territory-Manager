"""Local workflow tools. Activity stores summaries only; undo payloads stay in RAM."""
from calendar import monthrange
import json
import re
import time
import uuid
from datetime import date, timedelta
from geography import enclosing_outline, street_rows, point_in_polygon, valid_coordinate
from admin_store import signature


IB_REVIEW_PREFIX='ib-review:'


def is_ib_review_id(ident):
    """Reserved ID, not mutable note text/metadata, identifies system follow-ups."""
    return isinstance(ident,str) and ident.startswith(IB_REVIEW_PREFIX)


def is_ib_review(item):
    return isinstance(item,dict) and is_ib_review_id(item.get('id'))


def task_reply_target(item):
    return signature([item['id'],item.get('assignee_id'),item.get('assigned_by')])


def task_visible(note,user_id=None):
    if not note or not note.get('private_creator_id'):
        return True
    return bool(user_id) and user_id in (note['private_creator_id'],note.get('assignee_id'))


class WorkflowStore:
    def copy_split_completions(self, source, target_id, events):
        """Inherit actual completion dates, not loans or historic visit totals."""
        target=self.require('cards',target_id)
        for event in events:
            self.put('completions',{'id':uuid.uuid4().hex,'card_id':target_id,
                'date':event['date'],'loan_id':None,'assigned':None,
                'previous_completed':event.get('previous_completed'),
                'visits':0,'visits_unknown':True,'source':'split-history'})
        target['last_completed']=max([d for d in [source.get('last_completed')]+[e['date'] for e in events] if d],default=None)
        self.put('cards',target)

    @staticmethod
    def task_next_due(rule, start):
        frequency=rule['frequency']
        if frequency=='weekly':
            return (start+timedelta(days=(rule['weekday']-start.weekday())%7)).isoformat()
        if frequency=='dates':
            return next((day for day in rule['dates'] if day>=start.isoformat()),None)
        first=start.replace(day=1)
        while True:
            last=monthrange(first.year,first.month)[1]
            day={'first':1,'last':last,'monthly':min(rule.get('day',1),last)}[frequency]
            due=first.replace(day=day)
            if due>=start:
                return due.isoformat()
            first=first.replace(day=last)+timedelta(days=1)

    def task_configure(self,item,recurrence):
        if recurrence is None:
            item.pop('recurrence',None)
            return
        if not isinstance(recurrence,dict):
            raise ValueError('Vælg en gyldig opgaveplan.')
        frequency=recurrence.get('frequency')
        rule={'frequency':frequency}
        if frequency=='weekly':
            weekday=recurrence.get('weekday')
            if type(weekday) is not int or not 0<=weekday<=6:
                raise ValueError('Vælg en ugedag.')
            rule['weekday']=weekday
        elif frequency=='monthly':
            day=recurrence.get('day')
            if type(day) is not int or not 1<=day<=31:
                raise ValueError('Vælg en dag mellem 1 og 31.')
            rule['day']=day
        elif frequency=='dates':
            values=recurrence.get('dates')
            if not isinstance(values,list) or not 1<=len(values)<=366:
                raise ValueError('Angiv mindst én og højst 366 faste datoer.')
            try:
                normalized=[date.fromisoformat(value).isoformat() for value in values]
                if normalized!=values:
                    raise ValueError()
                rule['dates']=sorted(set(normalized))
            except (TypeError,ValueError):
                raise ValueError('Brug datoformatet ÅÅÅÅ-MM-DD.') from None
        elif frequency not in ('first','last'):
            raise ValueError('Vælg en gyldig opgaveplan.')
        previous=item.get('recurrence') or {}
        same_rule=all(previous.get(key)==value for key,value in rule.items())
        due=previous.get('next_due') if same_rule else None
        due=due or self.task_next_due(rule,date.today())
        if not due:
            raise ValueError('Angiv mindst én fast dato fra i dag og frem.')
        item['recurrence']={**rule,'next_due':due}
        item['resolved']=False

    def workflow_init(self):
        self.revision=uuid.uuid4().hex
        self._geo_cache=None
        self._info_cache=None
        self._boundary_report_cache=None
        self._setup_previews={}
        self._undo=None
        self._tracking=None
        self._dirty_modules=set()

    def workflow_track(self,module,ident):
        if self._tracking is not None and (module,ident) not in self._tracking:
            row=self.db.execute('SELECT id,payload,deleted_at,batch FROM '+self.record_table(module)+' WHERE id=?',(ident,)).fetchone()
            self._tracking[module,ident]=tuple(row) if row else None

    def activity(self,limit=200):
        with self.lock:
            return sorted([r for r in self.all('notes') if r.get('entity')=='activity'],key=lambda r:r['at'],reverse=True)[:limit]

    def record_task_completion(self, item, data, day, due=None):
        from store import clean_text, new_id, now
        raw = data.get('reply', '')
        if not isinstance(raw, str):
            from ui_errors import UIError
            raise UIError('Skriv et gyldigt svar på opgaven.')
        reply = clean_text(raw, 1000)
        entry = {'id': new_id(), 'date': day, 'at': now()}
        if due:
            entry['due'] = due
        if reply:
            if 'reply_target' in data and data['reply_target']!=task_reply_target(item):
                from ui_errors import UIError
                raise UIError('Opgavens tildeling er ændret. Åbn opgaven igen før du svarer.')
            entry['reply'] = reply
            if data.get('_task_actor_name'):
                entry['author'] = data['_task_actor_name']
            recipient = item.get('assigned_by')
            if recipient:
                entry.update(recipient_id=recipient['id'], recipient=recipient['name'])
        item['task_history'] = [*(item.get('task_history') or []), entry]


    def address_outside_review(self):
        """Read-only preview: only unambiguously outside pending DAR changes.

        Coordinates on the saved boundary count as inside. A moved address
        that used to be inside (or has uncertain coordinates) requires a
        person to review it; never silently dismiss that change.
        """
        boundary=self.main_boundary()
        if not boundary:raise ValueError('Gem den samlede distriktsgrænse før du afviser adresseændringer.')
        polygon=boundary['points']
        west=min(p[0] for p in polygon);east=max(p[0] for p in polygon)
        south=min(p[1] for p in polygon);north=max(p[1] for p in polygon)
        def location(row):
            if not isinstance(row,dict):return None
            try:return valid_coordinate([row['lng'],row['lat']])
            except (ValueError,KeyError,TypeError,OverflowError):return None
        def within(row):
            point=location(row)
            if point is None:return None
            x,y=point
            return west<=x<=east and south<=y<=north and point_in_polygon(point,polygon)
        changes=sorted((r for r in self.all('geo') if r.get('entity')=='address_change'),key=lambda r:r['id'])
        ids=[];examples=[];uncertain=0;protected=0
        for entry in changes:
            if entry.get('kind') not in ('new','changed','retired'):
                uncertain+=1;continue
            after=entry.get('after')
            if not isinstance(after,dict):
                uncertain+=1;continue
            outside=within(after)
            if outside is None:
                uncertain+=1;continue
            if outside:continue
            before=entry.get('before')
            if before is not None:
                old_inside=within(before)
                if old_inside is None:
                    uncertain+=1;continue
                if old_inside:
                    protected+=1;continue
            elif entry.get('kind')!='new':
                uncertain+=1;continue
            ids.append(entry['id'])
            if len(examples)<30:
                label=after.get('label') or ' '.join(str(after.get(k) or '').strip() for k in ('road','number','postcode')).strip()
                examples.append({'id':entry['id'],'label':str(label)[:240],'kind':entry['kind']})
        fingerprint=signature([boundary,[(r['id'],r.get('kind'),r.get('before'),r.get('after')) for r in changes]])
        return {'count':len(ids),'ids':ids,'examples':examples,'protected':protected,'uncertain':uncertain,
                'remaining':len(changes)-len(ids),'expected':fingerprint}

    def workflow_mutate(self,action,data):
        from store import clean_text, now
        if action=='note.complete':
            item=self.require('notes',data.get('id'));recurrence=item.get('recurrence') or {}
            if item.get('entity')=='activity' or not recurrence.get('next_due'):raise ValueError('Vælg en tilbagevendende opgave.')
            if item.get('card_id'):self.require('cards',item['card_id'])
            due=recurrence['next_due'];day=date.today()
            if data.get('due')!=due or due>day.isoformat():raise ValueError('Opgaven er ikke forfalden eller er allerede håndteret. Opdater oversigten.')
            self.record_task_completion(item,data,day.isoformat(),due)
            start=date.fromisoformat(due) if recurrence['frequency']=='dates' else day
            next_due=self.task_next_due(recurrence,start+timedelta(days=1))
            item.update(resolved=not next_due,resolved_at=now())
            if next_due:
                item['recurrence']={**recurrence,'next_due':next_due}
            else:
                item.pop('recurrence',None)
            self.put('notes',item);return {'id':item['id']}
        if action=='note.reply.read':
            from ui_errors import UIError
            item=self.require('notes',data.get('id'))
            entry=next((h for h in item.get('task_history',[]) if h.get('id')==data.get('entry_id') and h.get('reply')),None)
            if entry is None:
                raise UIError('Svaret findes ikke længere.')
            actor=data.get('_task_actor_id')
            if not actor or entry.get('recipient_id')!=actor:
                raise PermissionError('Kun modtageren kan markere svaret som læst.')
            if not entry.get('read_at'):
                entry['read_at']=now()
                self.put('notes',item)
            return {'id':item['id']}
        if action=='note.reply.delete':
            from ui_errors import UIError
            item=self.require('notes',data.get('id'))
            entry=next((h for h in item.get('task_history',[]) if h.get('id')==data.get('entry_id') and h.get('reply')),None)
            if entry is None:
                raise UIError('Svaret findes ikke længere.')
            for key in ('reply','author','recipient_id','recipient'):
                entry.pop(key,None)
            self.put('notes',item)
            return {'id':item['id']}
        if action=='filter.save':
            config=dict(self.require('settings','config'));views=list(config.get('saved_views',[]))
            name=clean_text(data.get('name'),60,True)
            allowed={'query','area','status','kind','page','addressTab','addressPostcode','filters'}
            raw=data.get('view')
            if not isinstance(raw,dict) or len(json.dumps(raw))>4000:raise ValueError('Ugyldig filtervisning.')
            view={k:v for k,v in raw.items() if k in allowed}
            views=[v for v in views if v['name']!=name]
            if len(views)>=30:raise ValueError('Der kan gemmes højst 30 visninger.')
            views.append({'id':uuid.uuid4().hex,'name':name,'view':view});config['saved_views']=views;self.put('settings',config);return {}
        if action=='filter.delete':
            config=dict(self.require('settings','config'));config['saved_views']=[v for v in config.get('saved_views',[]) if v['id']!=data.get('id')];self.put('settings',config);return {}
        if action=='backup.record':
            status=data.get('status','download_started');ident=data.get('id') or uuid.uuid4().hex
            if status not in ('created','download_started','file_saved') or not isinstance(ident,str) or not re.fullmatch(r'[A-Za-z0-9-]{1,64}',ident):
                raise ValueError('Ugyldig backupregistrering.')
            config=dict(self.require('settings','config'));history=list(config.get('backup_history') or [])
            existing=next((entry for entry in history if entry['id']==ident),None)
            if existing:
                if existing['status']==status:return {}
                if existing['status']!='created' or status=='created':raise ValueError('Ugyldig backupregistrering.')
                entry={**existing,'status':status,'at':now()};history=[entry if item['id']==ident else item for item in history]
            else:
                if data.get('id') and status!='created':raise ValueError('Ugyldig backupregistrering.')
                entry={'id':ident,'created':now(),'at':now(),'status':status};history.append(entry)
            config['backup_history']=history[-100:]
            if status!='created':
                config['last_backup']=entry['at'];config.pop('backup_snoozed_until',None)
            self.put('settings',config);return {}
        if action=='backup.snooze':
            config=dict(self.require('settings','config'))
            config['backup_snoozed_until']=(date.today()+timedelta(days=1)).isoformat()
            self.put('settings',config);return {}
        if action=='workflow.undo':
            entry=self._undo
            if not entry or ('expected_revision' in data and data['expected_revision']!=self.revision) or entry['until']<time.monotonic() or entry['revision']!=self.revision:raise ValueError('Fortryd er udløbet, eller data er ændret siden handlingen.')
            for (module,ident),row in entry['rows'].items():
                self._dirty_modules.add(module)
                self.workflow_track(module,ident)
                self.db.execute('DELETE FROM '+self.record_table(module)+' WHERE id=?',(ident,))
                if row:self.db.execute('INSERT INTO '+self.record_table(module)+'(id,payload,deleted_at,batch) VALUES(?,?,?,?)',row)
            return {'undone':entry['action']}
        if action in ('card.restructure.preview','card.restructure.apply'):
            return self.restructure(action,data)
        if action=='note.task':
            n=self.require('notes',data.get('id'))
            if n.get('entity')=='activity':raise ValueError('Vælg en opgave.')
            n['task']=True;n['resolved']=False;self.put('notes',n);return {'id':n['id']}
        if action in ('address.change.outside.preview','address.change.outside.reject'):
            preview=self.address_outside_review()
            if action.endswith('.preview'):
                return {k:v for k,v in preview.items() if k!='ids'}
            if data.get('confirm')!='AFVIS UDENFOR':
                raise ValueError('Skriv AFVIS UDENFOR for at bekræfte.')
            if not preview['expected'] or data.get('expected')!=preview['expected']:
                raise ValueError('Distriktsgrænsen eller adresseændringerne er ændret. Vis en ny forhåndsvisning.')
            if not preview['count']:
                raise ValueError('Ingen sikre adresseændringer uden for den samlede grænse at afvise.')
            self._dirty_modules.add('geo')
            for ident in preview['ids']:
                self.workflow_track('geo',ident)
                self.db.execute('DELETE FROM geo.records WHERE id=?',(ident,))
            return {'count':preview['count'],'remaining':preview['remaining']}
        if action=='address.change.review':
            self._dirty_modules.add('geo')
            pending=self.require('geo',data.get('id'))
            if pending.get('entity')!='address_change':raise ValueError('Vælg en adresseændring.')
            if data.get('decision') not in ('accept','reject'):raise ValueError('Vælg godkend eller afvis.')
            if data.get('expected')!=self.address_change_token(pending):
                raise ValueError('Adressen er ændret. Genindlæs kontrollen.')
            if data['decision']=='accept':
                after=pending['after'];current=self.get('geo',after['id'])
                if current!=pending.get('before'):raise ValueError('Adressen er ændret. Genindlæs kontrollen.')
                self.put('geo',after)
                self.db.execute('UPDATE geo.records SET deleted_at=NULL,batch=NULL WHERE id=?',(after['id'],))
            self.workflow_track('geo',pending['id'])
            self.db.execute('DELETE FROM geo.records WHERE id=?',(pending['id'],));return {}
        raise ValueError('Ukendt arbejdsgang.')

    def restructure(self,action,data):
        from store import clean_text,now
        mode=data.get('mode');ids=data.get('ids',[])
        plan_only=data.get('plan_only') is True
        if plan_only and (mode not in ('split','multi_split') or action!='card.restructure.preview'):
            raise ValueError('Kontrollér forhåndsvisningen og skriv ÆNDR KORT for at bekræfte.')
        if mode=='multi_split':
            from multi_split import restructure_many
            return restructure_many(self,action,data)
        if mode in ('transfer','interim','finalize'):
            from redistribution import redistribute
            return redistribute(self,action,data)
        if mode not in ('split','merge') or not isinstance(ids,list) or len(set(ids))!=len(ids):raise ValueError('Vælg opdel eller sammenlæg.')
        if (mode=='split' and len(ids)!=1) or (mode=='merge' and not 2<=len(ids)<=20):raise ValueError('Vælg ét kort til opdeling eller 2–20 til sammenlægning.')
        cards=[self.require('cards',i) for i in ids]
        if any(c.get('interim_transfer') for c in cards) or any((c.get('interim_transfer') or {}).get('status')=='pending' and c['interim_transfer'].get('target_id') in ids for c in self.all('cards')):
            raise ValueError('Afslut den midlertidige flytning først.')
        if any(self.active_loan(c['id']) for c in cards) or mode=='split' and cards[0].get('in_folder'):raise ValueError('Aflever kortene før opdeling eller sammenlægning.')
        if any(c.get('archived') or c.get('temporary') for c in cards):raise ValueError('Vælg færdige aktive kort med adresser.')
        number='' if plan_only else clean_text(data.get('number'),30,True)
        if not plan_only and any(c['number'].casefold()==number.casefold() for c in self.all('cards')+self.all('cards',deleted=True)):raise ValueError('Det nye kortnummer findes allerede.')
        members=[]
        for c in cards:
            rows=c.get('geo_addresses') or [self.require('geo',i) for i in c.get('address_ids',[])]
            if not rows:raise ValueError('Kortet skal have geografisk valgte adresser før opdeling/sammenlægning.')
            members.extend(rows)
        if len({a['id'] for a in members})!=len(members):raise ValueError('Kortene indeholder dublerede adresser. Ret kortkontrollen først.')
        if mode=='split':
            from ib_address_suggestions import split_ib_matches,split_ib_owners,SPLIT_IB_UNRESOLVED
            ib_matches,ib_unresolved=split_ib_matches(self.all('ib'),ids[0],members)
        if plan_only:
            from territory_partition import split_editor_plan,split_map_context,overlaps,split_contains
            source=cards[0];poly=source.get('geo_polygon')
            if not poly:raise ValueError('Tegn en grænse på det eksisterende kort før opdeling.')
            raw=data.get('address_ids',[])
            if not isinstance(raw,list) or not all(isinstance(i,str) for i in raw) or not set(raw)<={a['id'] for a in members}:
                raise ValueError('Adressevalget er ikke på kortet.')
            if len(members)>10000:raise ValueError('For mange adresser. Vælg et mindre område.')
            context=split_map_context(poly,self.all('geo'))
            polygons,moving,basis,warnings=split_editor_plan(poly,members,raw,roads=[r for r in context if r['entity']=='road'],dividers=[r for r in context if r['entity']=='divider'])
            blockers=[]
            if ib_unresolved:
                blockers.append(SPLIT_IB_UNRESOLVED)
            try:
                split_ib_owners(ib_matches,{a['id']:int(a['id'] not in moving) for a in members})
            except ValueError as error:
                warnings.append(str(error))
            neighbors=[c for c in self.all('cards') if c['id'] not in ids and not c.get('archived')]
            member_ids={a['id'] for a in members}
            if any(set(c.get('address_ids',[]))&member_ids for c in neighbors):
                blockers.append('Kortene indeholder dublerede adresser. Ret kortkontrollen først.')
            if any(overlaps(r,c['geo_polygon']) for r in polygons for c in neighbors if len(c.get('geo_polygon') or [])>=3):
                blockers.append('De redigerede grænser skal dække det oprindelige kort uden overlap eller huller.')
            if any(not split_contains([a['lng'],a['lat']],poly) for a in members):
                blockers.append('Ret den eksisterende kortgrænse, så alle adresser ligger indenfor.')
            return {'mode':'split','number':'','numbers':[source['number']],'polygons':polygons,'address_ids':moving,'split_basis':basis,'map_context':context,'plan_warnings':warnings,'plan_blockers':blockers}
        moving=set(data.get('address_ids',[])) if mode=='split' else {a['id'] for a in members}
        if not moving or not moving<{a['id'] for a in members} and mode=='split':raise ValueError('Vælg nogle, men ikke alle, adresser til det nye kort.')
        if not moving<={a['id'] for a in members}:raise ValueError('Adressevalget er ikke på kortet.')
        chosen=[a for a in members if a['id'] in moving]
        ib=self.all('ib');notes=[n for n in self.all('notes') if n.get('card_id') in ids]
        if mode=='split' and ib_unresolved:raise ValueError('En eller flere IB-adresser kan ikke placeres entydigt. Kontrollér de umatchede IB-adresser på kortet før opdeling.')
        source=cards[0]
        retained_number=source['number']
        if mode=='split':
            from territory_numbers import split_retained_number
            retained_number=split_retained_number(source,self.all('cards')+self.all('cards',deleted=True),data.get('retained_number'))
            if retained_number.casefold()==number.casefold():raise ValueError('Det nye kortnummer findes allerede.')
        options={'name':clean_text(data.get('name'),100),'area_id':data.get('area_id',source.get('area_id','')) or '',
                 'kind':data.get('kind',source.get('kind','Ukendt')),'internal_number':clean_text(data.get('internal_number'),30),
                 'internal_name':clean_text(data.get('internal_name'),160),'planned':data.get('planned',False)}
        if options['kind'] not in ('By','Land','Ukendt') or type(options['planned']) is not bool:raise ValueError('Ugyldige kortindstillinger.')
        area=self.get('settings',options['area_id']) if options['area_id'] else None
        if options['area_id'] and not area:raise ValueError('Området findes ikke.')
        options['map_color']=data.get('map_color',(area or {}).get('map_color','#477596'))
        if not isinstance(options['map_color'],str) or not re.fullmatch(r'#[0-9a-fA-F]{6}',options['map_color']):raise ValueError('Vælg en gyldig kortfarve.')
        internal=options['internal_number']
        if internal and (not re.fullmatch(r'[A-Za-z0-9]+',internal) or any(c.get('internal_number','').casefold()==internal.casefold() for c in self.all('cards')+self.all('cards',deleted=True))):
            raise ValueError('Det interne nummer er ugyldigt eller findes allerede.')
        neighbors=[c for c in self.all('cards') if c['id'] not in ids and not c.get('archived')]
        polygons=None;basis=None;context=[]
        if mode=='split':
            from territory_partition import split_selected,split_map_context
            if not source.get('geo_polygon'):raise ValueError('Tegn en grænse på det eksisterende kort før opdeling.')
            member_ids={a['id'] for a in members}
            if any(set(c.get('address_ids',[]))&member_ids for c in neighbors):
                raise ValueError('Kortene indeholder dublerede adresser. Ret kortkontrollen først.')
            context=split_map_context(source['geo_polygon'],self.all('geo'))
            neighbor_rings=[c['geo_polygon'] for c in neighbors if len(c.get('geo_polygon') or [])>=3]
            if 'edited_polygons' in data:
                from partition_edit import edited_partition
                parts=edited_partition(source['geo_polygon'],members,data['edited_polygons'],2,neighbor_rings)
                polygons=[p['polygon'] for p in parts];basis={'kind':'edited','name':''}
                chosen=parts[0]['members'];moving={a['id'] for a in chosen}
            else:
                polygons,basis=split_selected(source['geo_polygon'],chosen,[a for a in members if a['id'] not in moving],
                                        neighbor_rings,roads=[r for r in context if r['entity']=='road'],
                                        dividers=[r for r in context if r['entity']=='divider'],with_basis=True,manual_line=data.get('split_line'))
        ib_destinations=split_ib_owners(ib_matches,{a['id']:int(a['id'] not in moving) for a in members}) if mode=='split' else {}
        completions=sorted((e for e in self.all('completions') if e['card_id']==source['id']),key=lambda e:(e['date'],e['id'])) if mode=='split' else []
        expected=signature([cards,ib,notes,completions,[(c['id'],c.get('geo_polygon'),c.get('address_ids')) for c in neighbors] if mode=='split' else [],polygons,basis,options,data.get('split_line') if mode=='split' else None,{'mode':mode,'ids':ids,'address_ids':sorted(moving),'number':number,'retained_number':retained_number}])
        result={'expected':expected,'mode':mode,'numbers':[c['number'] for c in cards],'number':number,'moving':len(chosen),'remaining':len(members)-len(chosen),'warning':'Historik bevares på de oprindelige kort. Nye kort får ingen opdigtet gennemgang. Grænser er forslag og skal kontrolleres. Forsider og IB-bagsider skal genprintes.'}
        if mode=='split':
            result['retained_number']=retained_number
            result['warning']='Gennemgangsdatoer kopieres til de nye kort. Udleveringer og noter bevares på det oprindelige kort. Kontrollér grænserne og genprint for- og bagsider.'
        if polygons:result.update(polygons=polygons,address_ids=sorted(moving),split_basis=basis,map_context=context,visits=sum(a.get('count',1) for a in chosen),remaining_visits=sum(a.get('count',1) for a in members if a['id'] not in moving))
        if action.endswith('preview'):return result
        if data.get('expected')!=expected or data.get('confirm')!='ÆNDR KORT':raise ValueError('Kontrollér forhåndsvisningen og skriv ÆNDR KORT for at bekræfte.')
        ident=self._mutate('card.save',dict(number=number,temporary=True,**options))['id']
        def assign(c,addresses,polygon=None):
            c.update(address_ids=[a['id'] for a in addresses],geo_addresses=addresses,addresses=street_rows(addresses),geo_polygon=polygon if polygon is not None else enclosing_outline([[a['lng'],a['lat']] for a in addresses]),geo_outline_source='suggestion',temporary=False,front_revision=True,back_revision=True)
            self.put('cards',c)
        assign(self.require('cards',ident),chosen,polygons[0] if polygons else None)
        if mode=='split':
            assign({**source,'number':retained_number},[a for a in members if a['id'] not in moving],polygons[1])
            self.copy_split_completions(source,ident,completions)
        else:
            for c in cards:
                c.update(archived=True,in_folder=False,replaced_by=ident)
                self.put('cards',c)
        for i in ib:
            if i['card_id'] in ids and (mode=='merge' or ib_destinations.get(i['id'])==0):i['card_id']=ident;self.put('ib',i)
        if mode=='merge':
            for n in notes:n['card_id']=ident;self.put('notes',n)
        self.put('notes',{'id':uuid.uuid4().hex,'card_id':ident,'date':now()[:10],'created':now(),'text':'Kontrollér den foreslåede grænse og genprint efter '+('opdeling' if mode=='split' else 'sammenlægning')+'. Historik: kort '+', '.join(c['number'] for c in cards)+'.','task':True,'resolved':False})
        return {'id':ident,'count':len(chosen)}
