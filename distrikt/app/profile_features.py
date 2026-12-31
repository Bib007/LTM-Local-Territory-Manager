"""Aggregate-only status and session-bound, read-only personal guides."""
from calendar import monthrange
from copy import deepcopy
from datetime import date
import uuid

DASHBOARD_LEGACY=frozenset(('cards.view','history.view','loans.view','publishers.view','notes.view','geo.view'))
REPORT_LEGACY=frozenset(('cards.view','history.view','loans.view','publishers.view'))
RELEASE='roles-guides-1'
# Stable feature ids survive a beta -> stable version-name change.
STEPS=(
 {'id':'start','page':'Forside','requires':(), 'title':('Din startside','Your start page'),'text':('Menuen viser de funktioner, dine roller giver adgang til. Du finder den trinvise LTM-guide under Hjælp.','The menu shows the features allowed by your roles. Find the step-by-step LTM guide under Help.')},
 {'id':'status','feature':'summary-status','page':'Forside','requires':('dashboard.view',),'title':('Forsidestatus','Home status'),'text':('Her vises samlede tal for distrikter, gennemgange og udleveret eller hjemme. Oversigtsretten giver ikke adgang til enkeltpersoner eller enkeltsager.','See totals for territories, completions, and assigned or home. Summary access does not grant access to people or individual records.')},
 {'id':'reports','feature':'summary-reports','page':'Rapporter','requires':('reports.view',),'title':('Rapportoversigt','Report summary'),'text':('Sammenlign kalenderår, tjenesteår og seneste 12 måneder. Gennemgange tælles hver gang; distrikter tælles én gang. Detaljer kræver særskilt adgang.','Compare the calendar year, service year and last 12 months. Every completion counts; territories count once. Details require separate access.')},
 {'id':'cards','page':'Distrikter','requires':('cards.view',),'title':('Distriktskort','Territory cards'),'text':('Find og læs dine kort. Indhold og handlinger følger dine aktuelle rettigheder.','Find and read your cards. Content and actions follow your current permissions.')},
 {'id':'desk','page':'Udlevering','requires':('cards.view','loans.view'),'title':('Daglig brug','Daily work'),'text':('Se kortenes udleveringsstatus. Knapper til ændringer kræver de relevante administrationsrettigheder.','See card assignment status. Changes require the relevant management permissions.')},
 {'id':'people','page':'Forkyndere','requires':('publishers.view',),'title':('Forkyndere','Publishers'),'text':('Denne side viser forkyndere. Administration kræver også redigeringsadgang.','This page shows publishers. Management also requires edit access.')},
 {'id':'tasks','page':'Opgaver','requires':('notes.view',),'title':('Opgaver','Tasks'),'text':('Læs opgaver her. Guiden opretter eller ændrer ingen opgaver.','Read tasks here. The guide does not create or change tasks.')},
 {'id':'roles','feature':'personal-guides','page':'Indstillinger','section':'users','requires':('users.manage',),'title':('Brugere og egne roller','Users and custom roles'),'text':('Opret egne roller med tydelige rettigheder. Du kan planlægge en individuel guide til en brugers næste login uden at ændre vedkommendes rettigheder.','Create custom roles with clear permissions. Schedule a personal guide for a user’s next login without changing their permissions.')},
 {'id':'settings','page':'Indstillinger','section':'general','requires':('settings.manage',),'title':('Fælles opsætning','Shared setup'),'text':('Fælles opsætning er adskilt fra din personlige guide. Guiden ændrer ingen indstillinger.','Shared setup is separate from your personal guide. The guide changes no settings.')},
)

def personal_open_task_count(notes, today, user_id):
    """Count only currently actionable assignments for one authenticated account.

    No task text or other account's identifiers leave the heartbeat endpoint.
    A weekly task scheduled in the future is not open for action yet.
    """
    from workflow_store import is_ib_review
    return sum(
        1 for note in notes
        if not is_ib_review(note)
        if note.get('assignee_id') == user_id
        and user_id is not None
        and not note.get('resolved')
        and not note.get('ignored')
        and note.get('task') is not False
        and note.get('entity') != 'activity'
        and (not note.get('recurrence')
             or (isinstance(note['recurrence'].get('next_due'), str)
                 and note['recurrence']['next_due'] <= today))
    )


def current_territory_totals(raw):
    """Only currently listed card street rows; never unassigned geographic points.

    Unknown street counts are excluded from the known subtotal and clearly
    flagged. A temporary card without streets does not invent visit points.
    """
    visits=0
    complete_visits=0
    incomplete=0
    cards=raw['cards']
    card_ids={card['id'] for card in cards}
    for card in cards:
        card_visits=0
        rows=card.get('addresses') or []
        unknown=not bool(rows)
        for row in rows:
            count=row.get('count') if isinstance(row,dict) else None
            if (not isinstance(row,dict) or row.get('count_unknown')
                    or type(count) is not int or count<0):
                unknown=True
            else:
                card_visits+=count
        visits+=card_visits
        if unknown:
            incomplete+=1
        else:
            complete_visits+=card_visits
    ib=raw.get('ib') or []
    ib_card_ids=[row.get('card_id') for row in ib if row.get('card_id') in card_ids]
    return {'visit_points':visits,'unknown_visit_cards':incomplete,
            'complete_visit_points':complete_visits,
            'temporary_cards':sum(bool(card.get('temporary')) for card in cards),
            'ib_total':len(ib),'ib_on_current_cards':len(ib_card_ids),
            'cards_with_ib':len(set(ib_card_ids))}


def summaries(raw, *, exclude_planned=False, service_only=False):
    """No raw identifiers/text/addresses leave this projection."""
    if exclude_planned:
        planned_ids={card['id'] for card in raw['cards']+raw.get('archived_cards',[]) if card.get('planned')}
        if planned_ids:
            raw={**raw,
                 'cards':[card for card in raw['cards'] if card['id'] not in planned_ids],
                 'completions':[event for event in raw['completions'] if event['card_id'] not in planned_ids]}
    today=date.fromisoformat(raw['today']);y=today.year;service=y+1 if today.month>=9 else y
    rolling=date(y-1,today.month,min(today.day,monthrange(y-1,today.month)[1]))
    periods={'calendar':(date(y,1,1),today),'service':(date(service-1,9,1),today),'rolling':(rolling,today)}
    if service_only:
        periods={'service':periods['service']}
    cards=raw['cards'];ids={c['id'] for c in cards};assigned={l['card_id'] for l in raw['loans'] if not l.get('returned') and l['card_id'] in ids}
    def known_day(value):
        if not isinstance(value,str):return None
        try:day=date.fromisoformat(value)
        except ValueError:return None
        return value if day.isoformat()==value and day<=today else None
    known={c['id']:set() for c in cards}
    for c in cards:
        day=known_day(c.get('last_completed'))
        if day:known[c['id']].add(day)
    for e in raw['completions']:
        if e['card_id'] in ids:
            for field in ('date','previous_completed'):
                day=known_day(e.get(field))
                if day:known[e['card_id']].add(day)
    result={}
    for kind,(start,end) in periods.items():
        a,b=start.isoformat(),end.isoformat();events=[e for e in raw['completions'] if known_day(e.get('date')) and a<=e['date']<=b]
        done={ident for ident,days in known.items() if any(a<=day<=b for day in days)}
        missing=ids-done
        result[kind]={'start':a,'end':b,'completions':len(events),'territories':len(ids),'completed_territories':len(done),'missing':len(missing),'assigned':len(assigned),'home':len(ids-assigned),'missing_assigned':len(missing&assigned),'missing_home':len(missing-assigned)}
    summary={'as_of':raw['today'],'revision':raw['revision'],'periods':result}
    if not service_only:
        summary['territory_totals']=current_territory_totals(raw)
    return summary


def guide_valid(value):
    """Strict bounded account-backup contract. No credentials/permissions here."""
    if not isinstance(value,dict) or set(value)-{'schema','completed_steps','seen_features','assigned','completed_assignment','assigned_steps'} or type(value.get('schema')) is not int or value.get('schema')!=1:raise ValueError('Ugyldig personlig guide.')
    for key in ('completed_steps','seen_features','assigned_steps'):
        items=value.get(key,[])
        if not isinstance(items,list) or len(items)>256 or any(not isinstance(v,str) or len(v)>100 for v in items):raise ValueError('Ugyldig personlig guide.')
    assigned=value.get('assigned')
    if assigned is not None:
        if not isinstance(assigned,dict) or set(assigned)!={'id','kind','release'} or assigned['kind'] not in ('intro','news') or assigned['release']!=RELEASE:raise ValueError('Ugyldig guideanmodning.')
        if not isinstance(assigned['id'],str) or len(assigned['id'])!=32 or any(c not in '0123456789abcdef' for c in assigned['id']):raise ValueError('Ugyldig guideanmodning.')
    completed=value.get('completed_assignment','')
    if not isinstance(completed,str) or len(completed)>32:raise ValueError('Ugyldig personlig guide.')
    return value


class GuideAccounts:
    def guide_assign(self,token,ident,kind,expected):
        with self.lock:
            self._admin(token)
            if kind not in ('intro','news'):raise ValueError('Vælg en gyldig guide.')
            old=self.data['users'].get(ident)
            if not old:raise ValueError('Account not found')
            self.require_user_edit(token,old,old['roles'])
            current=old.get('intro',{}).get('assigned')
            if expected!=(current or {}).get('id',''):raise ValueError('Guideplanen er ændret. Åbn brugeren igen.')
            data=self._copy();intro=data['users'][ident].setdefault('intro',{'schema':1})
            intro['assigned']={'id':uuid.uuid4().hex,'kind':kind,'release':RELEASE};intro['assigned_steps']=[]
            self._write(data)
            return deepcopy(intro['assigned'])

    def _guide_run(self,token):
        session,user=self._session(token);intro=user.get('intro',{});p=self._permissions(self.data,user)
        # Assignment was captured at successful login, never from heartbeat.
        assigned=session.get('guide_assignment')
        if not user.get('onboarded'):kind,request='intro','first'
        elif assigned and assigned==intro.get('assigned') and intro.get('completed_assignment')!=assigned['id']:kind,request=assigned['kind'],assigned['id']
        else:kind,request='news','release-'+RELEASE
        run=session.get('guide_run')
        if run and run['kind']=='replay':kind,request='replay',run['request_id']
        if not run or run['request_id']!=request:
            run={'id':uuid.uuid4().hex,'kind':kind,'request_id':request,'done':[]};session['guide_run']=run
        steps=[deepcopy(s) for s in STEPS if set(s['requires'])<=p and (kind!='news' or s.get('feature'))]
        done=intro.get('completed_steps',[]) if request=='first' else intro.get('assigned_steps',[]) if assigned and request==assigned['id'] else run['done']
        steps=[s for s in steps if s['id'] not in done and (kind!='news' or request!='release-'+RELEASE or s['feature'] not in intro.get('seen_features',[]))]
        return session,user,run,steps

    def guide_current(self,token):
        with self.lock:
            _,_,run,steps=self._guide_run(token)
            return {'run_id':run['id'],'request_id':run['request_id'],'kind':run['kind'],'release':RELEASE,'auth_revision':self.generation,'steps':steps}

    def guide_replay(self,token):
        with self.lock:
            session,_=self._session(token);session['guide_run']={'id':uuid.uuid4().hex,'kind':'replay','request_id':uuid.uuid4().hex,'done':[]}
            return self.guide_current(token)

    def guide_progress(self,token,run_id,request_id,step_id):
        with self.lock:
            session,user=self._session(token)
            receipt=session.get('guide_receipts',{}).get(run_id)
            if receipt and receipt['request']==request_id and step_id in receipt['steps']:return self.guide_current(token)
            session,user,run,steps=self._guide_run(token)
            if run_id!=run['id'] or request_id!=run['request_id']:raise ValueError('Guiden er ændret. Åbn guiden igen.')
            if step_id in run['done']:return self.guide_current(token)
            step=next((s for s in steps if s['id']==step_id),None)
            if step is None:raise PermissionError('Du har ikke adgang til dette guidetrin.')
            data=self._copy();target=data['users'][user['id']];intro=target.setdefault('intro',{'schema':1})
            if run['kind']!='replay':
                if request_id=='first':key='completed_steps'
                elif request_id==(intro.get('assigned') or {}).get('id'):key='assigned_steps'
                else:key=None
                if key:intro[key]=sorted(set(intro.get(key,[]))|{step_id})
                if step.get('feature'):intro['seen_features']=sorted(set(intro.get('seen_features',[]))|{step['feature']})
                if len(steps)==1:
                    if request_id=='first':target['onboarded']=True
                    elif request_id==(intro.get('assigned') or {}).get('id'):intro['completed_assignment']=request_id
                self._write(data)
            run['done'].append(step_id)
            receipts=session.setdefault('guide_receipts',{})
            if len(receipts)>=64 and run_id not in receipts:receipts.pop(next(iter(receipts)))
            receipts[run_id]={'request':request_id,'steps':list(run['done'])}
            return self.guide_current(token)
