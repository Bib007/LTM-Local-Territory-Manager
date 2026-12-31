"""Private territory desk schedule, keyed by original meeting date."""
from datetime import date, timedelta
from uuid import uuid4

RECORD='desk-schedule'
DESK_RIGHTS={'loans.issue','loans.return'}


def permissions(user):
    if user is None:
        return True,True,True
    rights=user['permissions']
    configure='settings.manage' in rights
    edit=configure or 'desk_schedule.edit' in rights
    return configure or edit or DESK_RIGHTS<=rights,edit,configure


def read(store):
    return store.get('settings',RECORD) or {
        'id':RECORD,'entity':'desk_schedule','enabled':False,'weekdays':[],
        'moves':{},'extras':[],'assignments':{},'revision':''
    }


def meeting_date(value):
    try:
        if len(value)==10 and date.fromisoformat(value).isoformat()==value:
            return value
    except (TypeError,ValueError):
        pass
    raise ValueError('Vælg en gyldig mødedato.')


def meetings(plan,today):
    dates=(today+timedelta(days=i) for i in range(84))
    result={day.isoformat():day.isoformat() for day in dates if day.weekday() in plan['weekdays']}
    for day in plan['extras']:
        if day>=today.isoformat():
            result['extra:'+day]=day
    for original,moved in plan['moves'].items():
        result.pop(original,None)
        if moved and moved>=today.isoformat():
            result[original]=moved
    # Keep manually assigned upcoming shifts visible if the weekly rules change.
    for key in plan['assignments']:
        if (key not in result and not key.startswith('extra:') and key>=today.isoformat()
                and key not in plan['moves']):
            result[key]=key
    return result


def active_users(accounts):
    return {user['id']:user for user in accounts.data['users'].values() if not user.get('disabled')}


def cover_view(store,accounts,user,today=None):
    if user is None:
        return None
    plan=read(store)
    if not plan['enabled']:
        return None
    people=active_users(accounts)
    actor=user['id']
    can_view=permissions(user)[0]
    rows=[]
    for key,day in sorted(meetings(plan,today or date.today()).items(),key=lambda item:(item[1],item[0])):
        assignment=plan['assignments'].get(key,{})
        assigned=assignment.get('user')
        requested=bool(assignment.get('substitute'))
        if requested or (assigned==actor and not can_view):
            rows.append({'key':key,'date':day,'name':people.get(assigned,{}).get('name'),
                         'requested':requested,'can_accept':requested and assigned!=actor,
                         'can_request':assigned==actor and not requested})
    return {'revision':plan['revision'],'rows':rows}


def view(store,accounts,user,today=None):
    can_view,can_edit,can_configure=permissions(user)
    if not can_view:
        return None
    plan=read(store)
    if not plan['enabled']:
        return {'enabled':False,'revision':plan['revision'],'can_configure':True} if can_configure else None
    active=active_users(accounts)
    people={key:person['name'] for key,person in active.items()
            if can_edit and permissions({'permissions':accounts._permissions(accounts.data,person)})[0]}
    actor=user['id'] if user else None
    rows=[]
    for key,day in sorted(meetings(plan,today or date.today()).items(),key=lambda item:(item[1],item[0])):
        assignment=plan['assignments'].get(key,{})
        assigned=assignment.get('user')
        requested=bool(assignment.get('substitute'))
        rows.append({'key':key,'date':day,'name':active.get(assigned,{}).get('name'),
                     'assignee':assigned if can_edit else None,'requested':requested,
                     'can_request':bool(assigned and (assigned==actor or can_edit)),
                     'can_accept':bool(actor and actor in active and requested and assigned!=actor)})
    return {'enabled':True,'revision':plan['revision'],'can_edit':can_edit,'can_configure':can_configure,
            'people':[{'id':key,'name':name} for key,name in sorted(people.items(),key=lambda row:row[1].casefold())] if can_edit else [],
            'rows':rows,
            **({'weekdays':plan['weekdays'],'moves':plan['moves'],'extras':plan['extras']} if can_edit else {})}


def assign(plan,key,assignee,dates,people,accounts):
    if key not in dates:
        raise ValueError('Mødet findes ikke længere i vagtplanen.')
    if assignee is not None and not isinstance(assignee,str):
        raise ValueError('Vælg en aktiv bruger med adgang til vagtplanen.')
    if not assignee:
        plan['assignments'].pop(key,None)
    elif assignee!=plan['assignments'].get(key,{}).get('user'):
        person=people.get(assignee)
        if person is None or not permissions({'permissions':accounts._permissions(accounts.data,person)})[0]:
            raise ValueError('Vælg en aktiv bruger med adgang til vagtplanen.')
        plan['assignments'][key]={'user':assignee,'substitute':False}


def write(store,accounts,user,data):
    can_view,can_edit,can_configure=permissions(user)
    action=data.get('action')
    if not can_view and (user is None or action not in ('accept','request')):
        raise PermissionError()
    today=date.today()
    with store.transaction():
        plan=read(store)
        if plan['revision']!=data.get('revision'):
            raise ValueError('Vagtplanen er ændret. Opdater og prøv igen.')
        if action=='toggle':
            if not can_configure or type(data.get('enabled')) is not bool:
                raise PermissionError()
            plan['enabled']=data['enabled']
        elif not plan['enabled']:
            raise PermissionError()
        elif action=='weekdays' and can_edit:
            days=data.get('days')
            if not isinstance(days,list) or len(days)>7 or any(type(day) is not int or not 0<=day<=6 for day in days):
                raise ValueError('Vælg gyldige mødedage.')
            plan['weekdays']=sorted(set(days))
        elif action in ('exception','remove_exception') and can_edit:
            original=data.get('original')
            moved=data.get('moved')
            if not original and not moved:
                raise ValueError('Vælg mindst én mødedato.')
            original=meeting_date(original) if original else None
            moved=meeting_date(moved) if moved else None
            if action=='exception':
                if original and original==moved:
                    raise ValueError('Vælg en anden dato til det flyttede møde.')
                if original:
                    plan['moves'][original]=moved
                else:
                    plan['extras']=sorted(set(plan['extras'])|{moved})
            elif original:
                plan['moves'].pop(original,None)
            else:
                plan['extras']=[day for day in plan['extras'] if day!=moved]
                plan['assignments'].pop('extra:'+moved,None)
        elif action=='assign_many' and can_edit:
            changes=data.get('assignments')
            dates=meetings(plan,today)
            if not isinstance(changes,dict) or not changes or len(changes)>len(dates):
                raise ValueError('Vælg mindst én vagt at gemme.')
            people=active_users(accounts)
            for key,assignee in changes.items():
                assign(plan,key,assignee,dates,people,accounts)
        else:
            key=data.get('key')
            actor=user['id'] if user else None
            assignment=plan['assignments'].get(key,{}) if isinstance(key,str) else {}
            if not can_view and not (assignment.get('substitute') or assignment.get('user')==actor):
                raise PermissionError()
            dates=meetings(plan,today)
            if not isinstance(key,str) or key not in dates:
                raise ValueError('Mødet findes ikke længere i vagtplanen.')
            people=active_users(accounts)
            if action=='assign' and can_edit:
                assign(plan,key,data.get('assignee'),dates,people,accounts)
            elif action=='request' and assignment.get('user') and (can_edit or actor==assignment['user']):
                assignment['substitute']=True
            elif action=='accept' and actor in people and assignment.get('substitute') and assignment.get('user')!=actor:
                plan['assignments'][key]={'user':actor,'substitute':False}
            else:
                raise PermissionError()
        plan['revision']=uuid4().hex
        store.put('settings',plan)
        return {**(view(store,accounts,user,today) or {}),'cover':cover_view(store,accounts,user,today)}
