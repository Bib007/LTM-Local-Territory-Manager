"""Explicit default-deny rules for the real application's profile mode.

Managing users never implies permission to read territory or personal data.
All checks run under the accounts lock, before the Store lock is acquired.
"""
from copy import deepcopy
import json
from profile_accounts import PERMISSIONS, SPLIT_PERMISSIONS
from workflow_store import task_visible,is_ib_review, is_ib_review_id
from profile_features import summaries

READ_ALL=frozenset(('cards.view','publishers.view','loans.view','ib.view','notes.view',
                    'history.view','geo.view','activity.view','settings.manage'))
WRITE_ALL=frozenset(('cards.edit','publishers.manage','loans.manage','ib.edit','notes.edit',
                     'history.edit','geo.edit','settings.manage')).union(*SPLIT_PERMISSIONS.values())

HISTORY_IMPORT_PERMISSIONS=('cards.view','cards.edit','loans.view','loans.manage','history.view','history.edit','publishers.view','publishers.manage')

GET={
 '/api/desk-schedule':(),
 '/api/state':(), '/api/profiles/guide':(), '/api/profiles/session':(), '/api/profiles/conflicts':(),
 '/api/profiles/admin':(), '/api/profiles/online':('presence.view',),
 '/api/profiles/backup':('users.manage','roles.manage'),
 '/api/connections/drive':('connections.manage',), '/api/connections/backup':('connections.manage',),
 '/offline-map-tile.svg':('cards.view','geo.view'), '/api/geo':('cards.view','geo.view'), '/api/geo/job':('geo.view',),
 '/api/geo/suggest':('geo.view',), '/api/map':('cards.view','geo.view'),
 '/api/storage':('settings.manage',), '/api/data-info':('settings.manage',),
 '/api/runtime/status':('settings.manage',),
 '/api/update-check':(),
 '/task-image.png':('notes.view',),
 '/api/profiles/since-login':(),
 '/api/activity':('activity.view',), '/api/usage-statistics':('settings.manage','activity.view'), '/api/address-source/status':('connections.manage',),
 '/api/share/status':('sharing.manage','cards.view'),
 '/api/share/qr':('sharing.manage','cards.view'), '/card-qr.svg':('sharing.manage','cards.view'),
 '/api/export/s13':('history.view','loans.view','publishers.view','cards.view'),
 '/api/export/backup':READ_ALL|{'backup.export'}, '/api/restore/safety':READ_ALL|{'backup.export'},
 '/api/setup/card-template.xlsx':('cards.import',), '/api/setup/card-template.csv':('cards.import',),
 '/api/setup/publisher-template.csv':('publishers.view','publishers.import'),
 '/api/setup/publisher-template.xlsx':('publishers.view','publishers.import'),
 '/api/setup/history-template.xlsx':HISTORY_IMPORT_PERMISSIONS,
 '/api/setup/ib-template.csv':('ib.import',),
 '/api/setup/ib-template.xlsx':('ib.import',),
 '/api/photo/status':('ib.view','ib.edit'), '/api/photo/job':('ib.view','ib.edit'),
}
POST={
 '/api/desk-schedule':(),
 '/api/logout':(), '/api/profiles/heartbeat':(),
 '/api/profiles/since-login/ack':(), '/api/profiles/since-login/reset':('users.manage',),
 '/api/profiles/edit-base':(), '/api/profiles/edit-base/release':(),
 '/api/runtime/test':('settings.manage',),
 '/api/profiles/intro/complete':(), '/api/profiles/guide/progress':(), '/api/profiles/guide/replay':(),
 '/api/profiles/guide/assign':('users.manage',), '/api/profiles/guide/preview':('users.manage',),
 '/api/profiles/users/save':('users.manage',), '/api/profiles/roles/save':('roles.manage',),
 '/api/profiles/conflicts/acknowledge':(),
 '/api/profiles/conflicts/resolve':(),
 '/api/profiles/backup/preview':('users.manage','roles.manage'), '/api/profiles/backup/apply':('users.manage','roles.manage'),
 '/api/mutate':(),
 '/api/restore/preview':READ_ALL|WRITE_ALL|{'backup.restore'},
 '/api/restore/apply':READ_ALL|WRITE_ALL|{'backup.restore'},
 '/api/beta/reset':READ_ALL|WRITE_ALL|{'backup.restore'},
 '/api/export/territory-helper':READ_ALL|{'backup.export'},
 '/api/export/readable/prepare':READ_ALL|{'backup.export'},
 '/api/export/readable/image':READ_ALL|{'backup.export'},
 '/api/export/readable/finish':READ_ALL|{'backup.export'},
 '/api/export/readable/cancel':READ_ALL|{'backup.export'},
 '/api/connections/restore':('connections.manage',),
 '/api/share/connect':('connections.manage',), '/api/share/check':('connections.manage',),
 '/api/share/disconnect':('connections.manage',),
 '/api/share/prepare':('sharing.manage','cards.view','geo.view','loans.view','history.view'),
 '/api/share/date-preview':('sharing.manage','cards.view','geo.view','loans.view','history.view'),
 '/api/share/publish':('sharing.manage','cards.view','geo.view','loans.view','history.view'),
 '/api/share/withdraw':('sharing.manage','cards.view'), '/api/share/retry':('sharing.manage','cards.view'),
 '/api/address-source/overture-preview':('connections.manage','settings.manage','geo.view'),
 '/api/address-source/connect':('connections.manage',), '/api/address-source/check':('connections.manage',),
 '/api/address-source/diagnose':('connections.manage',), '/api/address-source/disconnect':('connections.manage',),
 '/api/geo/download':('geo.view','geo.edit','connections.manage'), '/api/geo/pause':('geo.edit',),
 '/api/photo/read':('ib.view','ib.edit'), '/api/photo/cancel':('ib.view','ib.edit'),
 '/api/portal/first-pairing':('settings.manage','users.manage','roles.manage'),
 '/api/portal/connection-test':('settings.manage','users.manage','roles.manage'),
 '/api/portal/publisher-preview':('settings.manage','users.manage','roles.manage','publishers.view'),
 '/api/portal/publisher-confirm':('settings.manage','users.manage','roles.manage','publishers.view'),
 '/api/portal/invite-mail-settings':('settings.manage','users.manage','roles.manage','publishers.view'),
 '/api/portal/origin-policy':('settings.manage','users.manage','roles.manage','publishers.view'),
 '/api/portal/publisher-access':('settings.manage','users.manage','roles.manage','publishers.view'),
 # Group moves require both Portal administration and publisher management.
 '/api/portal/publisher-group-intent':('settings.manage','users.manage','roles.manage',
                                      'publishers.view','publishers.manage'),
 '/api/portal/card-plan':('settings.manage','users.manage','roles.manage','cards.view','loans.view','loans.issue'),
 '/api/portal/card-preview':('settings.manage','users.manage','roles.manage',
                             'publishers.view','cards.view','loans.view','loans.issue'),
 '/api/portal/card-issue':('settings.manage','users.manage','roles.manage',
                           'publishers.view','cards.view','loans.view','loans.issue'),
 # First authenticate the local operator; the paired handlers then recheck
 # the chosen publisher, current access and the exact operation independently.
 '/api/portal/directory-publish':('settings.manage','users.manage','roles.manage','publishers.view'),
 '/api/portal/directory-proposal':('settings.manage','users.manage','roles.manage','publishers.view'),
 '/api/portal/fictional-ib-review':('settings.manage','users.manage','roles.manage','publishers.view',
                                  'ib.view','ib.edit'),
 '/api/portal/fixture-owned-card-scope':('settings.manage','users.manage','roles.manage',
                                      'publishers.view','cards.view','loans.view','loans.issue'),
 '/api/portal/fixture-proposal-decision':('settings.manage','users.manage','roles.manage'),
 '/api/open-data':('settings.manage',), '/api/shutdown':('settings.manage',),
}

def require(permissions,needed):
    if needed is None or not set(needed)<=set(permissions):
        raise PermissionError('Du har ikke rettighed til denne handling.')

def route(permissions,path,post=False):
    require(permissions,(POST if post else GET).get(path))

GROUPS={
 ('cards.view','cards.edit'):'card.save card.color',
 ('cards.view','cards.bulk'):'card.bulk.preview card.bulk.create card.bulk.edit.preview card.bulk.edit',
 ('cards.view','cards.numbering'):'card.numbering.preview card.numbering.apply card.numbering.undo.preview card.numbering.undo',
 ('cards.view','geo.view','geo.edit','cards.edit'):'geo.assign geo.boundary geo.preview map.save map.outline card.restructure.preview card.restructure.apply',
 ('geo.view','geo.edit','cards.view','ib.view'):'geo.manual geo.type geo.import geo.import_file geo.postcode.save geo.postcode.road geo.main.save geo.main.prune.preview geo.main.prune address.change.outside.preview address.change.outside.reject geo.main.download.save geo.main.download.tile geo.main.import.preview geo.main.suggest.preview ignore.save address.change.review',
 ('cards.view','geo.view','geo.edit'):'followup.ignore geo.address_tracking',
 ('connections.manage',):'geo.token',
 ('cards.view','loans.view','folder.manage'):'folder.set folder.set_many',
 ('cards.view','loans.view','publishers.view','loans.issue'):'loan.issue',
 ('cards.view','loans.view','loans.return'):'loan.finish',
 ('cards.view','loans.view','publishers.view','loans.reminders'):'loan.reminder.add',
 ('cards.view','cards.front_text'):'card.front_labels.save',
 ('cards.view','print.approve'):'revision.approve revision.approve_many',
 ('loans.view','loans.manage','publishers.view','publishers.manage'):'loan.correct.preview loan.correct publisher.merge.preview publisher.merge',
 ('publishers.view','publishers.manage'):'publisher.save',
 ('publishers.view','publishers.phone'):'publisher.phone.add',
 ('publishers.view','publishers.import'):'setup.publisher-import.preview setup.publisher-import.apply',
 ('notes.view','notes.edit'):'note.save note.task',
 ('notes.view','notes.complete'):'note.resolve note.complete',
 ('notes.view','notes.reply_delete'):'note.reply.delete',
 ('notes.view',):'note.reply.read',
 ('cards.view','history.view','history.record_completion'):'completion.record',
 ('history.view','history.edit'):'visit.save',
 ('history.view','history.cleanup','loans.view','loans.manage'):'history.cleanup',
  ('cards.view','loans.view','loans.manage','publishers.view','history.view','history.edit'):'history.grid.add history.grid.edit',
 ('cards.view','ib.view','ib.edit'):'ib.save ib.review.resolve',
 ('cards.view','ib.view','ib.bulk'):'ib.bulk.preview ib.bulk.apply ib.global.preview ib.global.apply',
 ('cards.view','ib.view','ib.import'):'setup.ib.inspect setup.ib.preview setup.ib.apply',
 ('settings.manage',):'settings.save split.suggestion.ignore split.suggestion.restore setup.onboarding.save setup.onboarding.task setup.defaults',
 ('settings.manage','users.manage','roles.manage'):'portal.setup.enable portal.setup.disable portal.setup.address portal.setup.test',
 ('print.profiles',):'print.profile.save',
 ('areas.manage',):'area.save area.delete area.numbering.preview area.numbering.save',
 ('views.manage',):'filter.save filter.delete',
 ('settings.manage','geo.view','geo.edit','connections.manage'):'address.task.configure',
 ('backup.export',):'backup.record backup.snooze',
 ('cards.view','cards.import','geo.view'):'setup.card-import.inspect setup.card-import.preview setup.card-import.apply',
 HISTORY_IMPORT_PERMISSIONS:'setup.history-import.preview setup.history-import.apply',
 HISTORY_IMPORT_PERMISSIONS+('geo.view','geo.edit','ib.view','ib.edit','notes.view','notes.edit','settings.manage'):'setup.territory-helper.preview setup.territory-helper.apply setup.territory-helper.review setup.territory-helper.repair',
}
ACTIONS={action:frozenset(rights) for rights,actions in GROUPS.items() for action in actions.split()}
CASCADE=frozenset(('cards.view','cards.edit','loans.view','loans.manage','history.view','history.edit','ib.view','ib.edit','notes.view','notes.edit','geo.view','geo.edit'))
ACTIONS.update({'card.restructure.preview':CASCADE,'card.restructure.apply':CASCADE})
DELETE={'cards':CASCADE, 'ib':{'cards.view','ib.view','ib.delete'},
        'notes':{'notes.view','notes.delete'},'visits':{'history.view','history.delete'},
        'loans':{'cards.view','history.view','publishers.view','loans.view','loans.delete'},'completions':{'history.view','history.delete'},
        'publishers':{'publishers.view','publishers.delete','loans.view'},
        'ignored':{'geo.view','geo.edit'}}

DESK_ACTIONS=frozenset(('loan.issue','loan.finish'))

def mutation(user,action,data,store):
    if user.get('desk_only') and (action not in DESK_ACTIONS or data.get('retain')):
        raise PermissionError('Du har ikke rettighed til denne handling.')
    # A note permission never authorizes writes to a system-owned IB follow-up.
    if ((action in ('note.save','note.resolve','note.task','note.complete','note.reply.delete','note.reply.read')
         or (action=='delete' and data.get('module')=='notes'))
            and is_ib_review_id(data.get('id'))):
        raise PermissionError('Du har ikke rettighed til denne handling.')
    if action.startswith('note.') or (action=='delete' and data.get('module')=='notes'):
        if not task_visible(store.get('notes',data.get('id'),deleted=True),user['id']):
            raise PermissionError('Du har ikke rettighed til denne handling.')
    needed=ACTIONS.get(action)
    if action=='delete':needed=DELETE.get(data.get('module'))
    if action in ('restore','recovery.purge'):
        needed=READ_ALL|WRITE_ALL|{'backup.restore'}
        if any(note['_batch']==data.get('batch') and not task_visible(note,user['id']) for note in store.all('notes',deleted=True)):
            raise PermissionError('Du har ikke rettighed til denne handling.')
    if action=='workflow.undo':
        entry=store._undo or {}
        if entry.get('actor_id')!=user['id']:raise PermissionError('Fortryd findes kun for din egen seneste handling.')
        original=entry.get('action')
        context=entry.get('context',{})
        if original not in ACTIONS:raise PermissionError('Fortryd er ikke tilgængelig.')
        if context.get('created_publisher'):require(user['permissions'],('publishers.manage',))
        if original!='loan.issue':mutation(user,original,context,store)
        needed=set(ACTIONS[original])
        for (module,ident),previous in entry.get('rows',{}).items():
            if module=='notes' and is_ib_review_id(ident):needed.update(('cards.view','ib.view','ib.edit'))
            if module=='notes' and (json.loads(previous[1]) if previous else {}).get('assignee_id')!=(store.get('notes',ident) or {}).get('assignee_id'):needed.add('notes.assign')
    require(user['permissions'],needed)
    if action=='note.save' and 'assignee_id' in data:
        require(user['permissions'],('notes.assign',))
    # Authorize the secondary modules changed by composite operations too.
    if action=='history.grid.edit' and data.get('field')=='completed' and data.get('completed') is False:
        require(user['permissions'], DELETE['completions'])
    if action=='card.save' and data.get('initial_completed') and not data.get('id'):
        require(user['permissions'],('history.view','history.edit'))

    if action in ('loan.correct.preview','loan.correct'):
        loan=store.get('loans',data.get('id'))
        if loan and data.get('assigned')!=loan.get('assigned') and any(e.get('loan_id')==loan['id'] for e in store.all('completions')):
            require(user['permissions'],('history.view','history.edit'))
    if action=='setup.card-import.apply':
        plan=store.setup_require_preview(data,'card-import')
        if any(not area['existing'] for area in plan['areas']):
            require(user['permissions'],('areas.manage',))
    # A write that creates a publisher or note also needs that module's right.
    if action=='publisher.save' and {'contact_phone','contact_email'} & data.keys():require(user['permissions'],('publishers.phone',))
    if action=='loan.issue':
        if not data.get('publisher_id'):
            from store import clean_text
            name=clean_text(data.get('publisher_name'),100,True)
            from publisher_data import names
            if not any(alias.casefold()==name.casefold() for p in store.all('publishers') for alias in names(p)):
                require(user['permissions'],('publishers.manage',))
    if action=='loan.finish' and data.get('complete') and not user.get('desk_only'):require(user['permissions'],('history.view','history.edit'))
    if (action=='revision.approve' and data.get('side')=='back') or (action=='revision.approve_many' and isinstance(data.get('entries'),list) and any(isinstance(e,dict) and e.get('side')=='back' for e in data['entries'])):require(user['permissions'],('ib.view',))
    if action in ('loan.finish','completion.record') and data.get('note'):require(user['permissions'],('notes.view','notes.edit'))

CARD_FIELDS=set('id number internal_number internal_name name kind area_id map_color temporary planned in_folder archived last_completed created front_revision back_revision front_approved back_approved front_print_token back_print_token front_labels_token front_label_unmatched overture_print_blocked manual_print_rows addresses front_addresses address_ids geo_addresses imported_addresses coordinate_review geo_polygon geo_outline_source geo_updated polygon import_note planning_reference planning_date interim_transfer'.split())
FIELDS={
 'cards':CARD_FIELDS,'archived_cards':CARD_FIELDS,
 'publishers':{'id','name','group','group_role','pioneer','aliases','contact_phone','contact_email','exclude_from_suggestions'},
 'loans':set('id card_id publisher_id assigned cycle_start returned initial reminder_count'.split()),
 'ib':set('id card_id address_id road number date date_text postcode missing_fields import_note ib_print_blocked manual_ib_print'.split()),
 'notes':set('id card_id loan_id completion_id text date created resolved resolved_at task ignored recurrence task_history assignee_id followup_key images'.split()),
 'completions':set('id card_id loan_id date assigned previous_completed visits visits_unknown source'.split()),
 'visits':{'id','date','note','scheduled'},
}
MODULE_RIGHT={'cards':'cards.view','archived_cards':'cards.view','publishers':'publishers.view',
              'loans':'loans.view','ib':'ib.view','notes':'notes.view','completions':'history.view','visits':'history.view'}
CONFIG_FIELDS=set('id schema dashboard_chart_period dashboard_goal_days congregation folder_minimum rural_mode rural_minimum require_revision folder_minimum_configured publisher_card_guidance publisher_suggestion_limit portal_suggestion_limit folder_enabled location_labels history_years overdue_message_template overdue_message_row_template overdue_message_templates split_visit_limit split_suggestion_ignored print_profiles saved_views last_backup backup_snoozed_until backup_history onboarding address_provider international_street_grouping international_number_style ib_auto_match_threshold external_data_enabled drive_map_transparency'.split())

def state_for(raw,user):
    p=user['permissions'];result={k:deepcopy(raw[k]) for k in ('version','beta','today','revision')}
    for module,right in MODULE_RIGHT.items():
        result[module]=[{k:deepcopy(v) for k,v in row.items() if k in FIELDS[module]}
                        for row in raw[module] if module!='notes' or (not is_ib_review(row) and task_visible(row,user['id']))] if right in p else []
    # A same-day review is not necessarily the review that closed the loan.
    # Expose only the derived flag, not the underlying completion identifier.
    if {'loans.view','history.view'} <= p and not user.get('desk_only'):
        completions={(e['card_id'],e.get('loan_id'),e['id']) for e in result['completions']}
        visible_loans={row['id']:row for row in result['loans']}
        for loan in raw['loans']:
            if loan['id'] in visible_loans and 'return_completion_id' in loan:
                visible_loans[loan['id']]['return_completed']=bool(loan.get('returned') and
                    (loan['card_id'],loan['id'],loan['return_completion_id']) in completions)
    if user.get('desk_only') or not ({'publishers.phone_view','publishers.phone'} & p):
        for publisher in result['publishers']:publisher.pop('contact_phone',None)
    if user.get('desk_only') or not {'publishers.manage','publishers.phone'} <= p:
        for publisher in result['publishers']:publisher.pop('contact_email',None)
    # Follow-up identity without exposing the full private task/notes module.
    visible_cards={c['id'] for c in result['cards']}
    result['ib_reviews']=[deepcopy(row) for row in raw.get('ib_reviews',[]) if row.get('card_id') in visible_cards] if {'cards.view','ib.view'}<=p and not user.get('desk_only') else []
    if 'notes.view' not in p:
        for card in result['cards']+result['archived_cards']:
            card.pop('import_note',None)
    if user.get('desk_only'):
        for card in result['cards']+result['archived_cards']:
            for field in ('geo_polygon','polygon','geo_addresses','address_ids','imported_addresses','coordinate_review','planning_reference','interim_transfer'):
                card.pop(field,None)
    if 'cards.front_text' not in p:
        for card in result['cards']+result['archived_cards']:
            card.pop('front_labels_token',None)
    if 'geo.view' not in p:
        for card in result['cards']+result['archived_cards']:
            card.pop('imported_addresses',None)
            card.pop('coordinate_review',None)
            for field,key in (('planning_reference','membership'),('interim_transfer','address_ids')):
                if isinstance(card.get(field),dict):card[field].pop(key,None)
    source_notes={note['id']:note for note in raw['notes']} if result['notes'] else {}
    from workflow_store import task_reply_target
    import_review = not user.get('desk_only') and set(ACTIONS['setup.territory-helper.review']).issubset(p)
    for note in result['notes']:
        note['assigned']=bool(note.get('assignee_id'))
        note['assignee_self']=note.get('assignee_id')==user['id']
        source=source_notes[note['id']]
        if import_review and 'territory_helper_diagnostics' in source:
            note['territory_helper_diagnostics']=deepcopy(source['territory_helper_diagnostics'])
        note['private_task']=bool(source.get('private_creator_id'))
        assigned_by=source.get('assigned_by')
        if assigned_by and note['assigned']:note['assigned_by_name']=assigned_by['name']
        note['reply_target']=task_reply_target(source)
        for completion in note.get('task_history',[]):
            recipient=completion.pop('recipient_id',None)
            read_at=completion.pop('read_at',None)
            if recipient==user['id']:
                completion['recipient_self']=True
                completion['read']=bool(read_at)
        if 'notes.assign' not in p:note.pop('assignee_id',None)
        if 'geo.view' not in p:note.pop('followup_key',None)
    result['settings']={k:deepcopy(v) for k,v in raw['settings'].items() if k in CONFIG_FIELDS} if 'settings.manage' in p else {'congregation':'','folder_minimum':0,'rural_minimum':0,'rural_mode':'auto','require_revision':False}
    if {'cards.view','history.view','loans.view'}.issubset(p):
        for field in ('dashboard_goal_days','dashboard_chart_period'):
            if field in raw['settings']:result['settings'][field]=deepcopy(raw['settings'][field])
    result['settings']['external_data_enabled']=raw['settings'].get('external_data_enabled',True)
    if not user.get('desk_only') and ACTIONS['portal.setup.enable'] <= p:
        # Setup is global but only the Settings view of an administrator can
        # see the option. The flag is not an entitlement to Portal operations.
        result['settings']['portal_setup'] = {
            'state': 'setup' if raw['settings'].get('portal_opt_in') is True else 'disabled',
        }
        if raw['settings'].get('portal_opt_in') is True:
            result['settings']['portal_setup']['origin'] = raw['settings'].get('portal_browser_origin', '')
    if 'sharing.manage' in p:result['settings']['drive_map_transparency']=raw['settings'].get('drive_map_transparency',70)
    # Congregation-facing terms and folder workflow are visible to all card readers,
    # including restricted desk accounts, without granting settings.manage.
    if 'settings.manage' not in p and 'cards.view' in p:
        result['settings']['folder_enabled']=raw['settings'].get('folder_enabled', True)
        result['settings']['location_labels']=deepcopy(raw['settings'].get('location_labels', {}))
    # Show viewers only the non-sensitive threshold and opaque suppression keys,
    # never an administrator's free-text reason.
    if 'settings.manage' not in p and {'cards.view','geo.view','loans.view'}<=p:
        result['settings']['split_visit_limit']=raw['settings'].get('split_visit_limit',50)
        ignored=raw['settings'].get('split_suggestion_ignored') or {}
        result['settings']['split_suggestion_ignored']={k:{'fingerprint':v.get('fingerprint')} for k,v in ignored.items() if isinstance(v,dict)}
    # Non-managers who see assignments need the same advisory counts as admins,
    # without receiving unrelated administration or personal settings.
    if 'settings.manage' not in p and 'publishers.view' in p:
        from store import DEFAULT_PUBLISHER_CARD_GUIDANCE
        result['settings']['publisher_card_guidance']=deepcopy(raw['settings'].get('publisher_card_guidance', DEFAULT_PUBLISHER_CARD_GUIDANCE))
        result['settings']['publisher_suggestion_limit']=raw['settings'].get('publisher_suggestion_limit',5)
    if 'settings.manage' not in p and {'publishers.view','loans.view'}<=p:
        for key in ('overdue_message_template','overdue_message_row_template','overdue_message_templates'):
            if key in raw['settings']:result['settings'][key]=deepcopy(raw['settings'][key])
    if 'settings.manage' not in p and 'history.view' in p:
        result['settings']['history_years']=raw['settings'].get('history_years',2)
    if 'backup.notify' not in p:
        for key in ('last_backup','backup_snoozed_until','backup_history'):result['settings'].pop(key,None)
    result['backup_status']=({'last_day':raw['backup_last_day'],'snoozed_until':raw['settings'].get('backup_snoozed_until')} if 'backup.notify' in p else None)
    result['areas']=[{k:deepcopy(v) for k,v in r.items() if k in ('id','name','numbering','map_color')} for r in raw['areas']] if 'cards.view' in p else []
    if 'areas.manage' in p and 'cards.view' not in p:
        result['areas']=[{k:deepcopy(v) for k,v in row.items() if k in ('id','name','numbering','map_color')} for row in raw['areas']]
    for right,key in (('print.profiles','print_profiles'),('views.manage','saved_views')):
        if right in p and key in raw['settings']:result['settings'][key]=deepcopy(raw['settings'][key])
    result['numbering_last_batch']=deepcopy(raw.get('numbering_last_batch')) if {'cards.view','cards.numbering'}<=p else None
    result.update(ignored=[],followup_ignores=[],maps=[],recovery=[],public_maps=[],geo_info={},address_task={},backup_last_day=None,undo_available=False)
    if 'geo.view' in p:
        result['geo_info']=deepcopy(raw['geo_info'])
        if 'cards.view' in p:result['offline_basemap']=deepcopy(raw.get('offline_basemap',{}))
        result['ignored']=[{k:deepcopy(v) for k,v in r.items() if k in ('id','address_id','label','reason','date')} for r in raw['ignored']]
    if {'cards.view','geo.view'}<=p:
        result['maps']=deepcopy(raw['maps'])
        result['followup_ignores']=[{k:deepcopy(v) for k,v in row.items() if k in ('key','ignored','token','history')} for row in raw['followup_ignores']]
    result['loan_delete_tokens']={loan['id']:raw.get('loan_delete_tokens',{}).get(loan['id'],'') for loan in result['loans']}
    if 'sharing.manage' in p:result['public_maps']=deepcopy(raw['public_maps'])
    if 'settings.manage' in p:
        result['address_task']=deepcopy(raw['address_task'])
        result['runtime_status']=deepcopy(raw.get('runtime_status',{}))
    if 'backup.notify' in p:result['backup_last_day']=raw['backup_last_day']
    if READ_ALL|WRITE_ALL|{'backup.restore'}<=p:result['recovery']=deepcopy(raw['recovery'])
    for key,permission in (('dashboard_summary','dashboard.view'),('report_summary','reports.view')):
        summary=summaries(raw,exclude_planned=key=='report_summary') if permission in p else None
        if summary and 'ib.view' not in p:
            for field in ('ib_total','ib_on_current_cards','cards_with_ib'):
                summary['territory_totals'].pop(field,None)
        result[key]=summary
    result['profile']={'desk_only':bool(user.get('desk_only')),'language':user.get('language',''),'user':{'id':user['id'],'name':user['name'],'onboarded':user['onboarded']},'permissions':sorted(p),'auth_revision':user['revision'],'capabilities':capability_catalog()}
    return result


def capability_catalog():
    """UI and guide controls consume the same all-of policy as the server."""
    return {'actions':{key:sorted(value) for key,value in ACTIONS.items()},
            'delete':{key:sorted(value) for key,value in DELETE.items()},
            'get':{key:sorted(value) for key,value in GET.items()},
            'post':{key:sorted(value) for key,value in POST.items()}}
