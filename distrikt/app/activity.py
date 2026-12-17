"""Additive, bounded audit presentation data. Never copy raw payloads or secrets."""
import json

# Only these fields may be persisted in an activity summary. The underlying
# record/recovery data is not changed. Text fields containing addresses, IB,
# task replies, tokens, phone numbers and free-form notes are intentionally
# excluded. A marker can identify a changed protected field without its value.
FIELDS = {
    'cards': ('number', 'name', 'internal_number', 'internal_name', 'kind',
              'planned', 'archived', 'temporary', 'last_completed', 'in_folder',
              'front_revision', 'back_revision', 'map_color'),
    'loans': ('assigned', 'returned', 'cycle_start', 'reminder_count'),
    'completions': ('date', 'previous_completed', 'visits', 'visits_unknown'),
    'publishers': ('name', 'group', 'group_role', 'pioneer', 'exclude_from_suggestions'),
    'ib': ('date',),
    'notes': ('date', 'resolved', 'resolved_at'),
    'visits': ('date','scheduled'),
    'settings': ('folder_enabled', 'folder_minimum', 'rural_mode', 'rural_minimum',
                 'require_revision', 'history_years', 'ib_auto_match_threshold',
                 'external_data_enabled'),
}
MARKERS = {
    'cards': ('area_id', 'geo_polygon', 'address_ids', 'geo_addresses', 'addresses',
              'front_labels', 'import_note'),
    'loans': ('publisher_id',),
    'ib': ('road', 'number', 'postcode', 'date_text', 'address_id'),
    'notes': ('text', 'assignee_id', 'recurrence', 'task_history'),
    'publishers': ('contact_phone', 'aliases'),
    'visits': ('note',),
    'settings': ('dashboard_goal_days', 'dashboard_chart_period'),
}
RIGHTS = {
    'cards': {'cards.view'}, 'loans': {'cards.view', 'loans.view'},
    'completions': {'cards.view', 'history.view'}, 'publishers': {'publishers.view'},
    'ib': {'cards.view', 'ib.view'}, 'notes': {'notes.view'},
    'visits': {'history.view'}, 'settings': {'settings.manage'},
    'geo': {'cards.view', 'geo.view'}, 'maps': {'cards.view', 'geo.view'},
    'ignored': {'geo.view'},
}
FIELD_RIGHTS = {
    'geo_polygon': {'geo.view'}, 'address_ids': {'geo.view'},
    'geo_addresses': {'geo.view'}, 'addresses': {'geo.view'},
    'back_revision': {'ib.view'}, 'import_note': {'notes.view'},
    'publisher_id': {'publishers.view'},
    'contact_phone': {'publishers.phone_view'},
}
MAX_DETAILS = 100


def _scalar(value):
    return value is None or isinstance(value, (str, bool, int, float))


def _difference(field, old, new):
    # Missing is not an observed null. Preserve this distinction in new records.
    before, after = old.get(field), new.get(field)
    if before == after and (field in old) == (field in new):
        return None
    if not (_scalar(before) and _scalar(after)):
        return None
    change = {'field': field}
    if field in old:
        change['before'] = before
    if field in new:
        change['after'] = after
    return change


def capture(store, touched, action, data):
    """Call within the existing mutation transaction, before the audit insert."""
    rows = []
    for (module, ident), previous in touched.items():
        if module not in RIGHTS:
            continue
        old_payload = json.loads(previous[1]) if previous else {}
        new = store.get(module, ident) or {}
        old = old_payload if previous and not previous[2] else {}
        if old == new:
            continue
        # Private notes must never become public via a composite write, undo or
        # recovery. System IB follow-ups likewise need their own policy.
        if module == 'notes' and (old_payload.get('private_creator_id') or
                                  new.get('private_creator_id') or
                                  old_payload.get('entity') == 'activity' or
                                  new.get('entity') == 'activity' or
                                  ident.startswith('ib-review:')):
            continue
        current = new or old_payload
        card_id = ident if module == 'cards' else current.get('card_id')
        row = {'module': module, 'id': ident,
               'operation': 'deleted' if not new else
                            'restored' if previous and previous[2] else
                            'created' if not old else 'updated'}
        if card_id:
            target = current if module == 'cards' else store.get('cards', card_id, deleted=True)
            if not target:
                previous_card = touched.get(('cards', card_id))
                target = json.loads(previous_card[1]) if previous_card else None
            row['card_id'] = card_id
            if target and target.get('number'):
                row['card_number'] = target['number']
        if module == 'publishers' and current.get('name'):
            row['label'] = current['name']
        if module == 'loans':
            person = store.get('publishers', current.get('publisher_id'), deleted=True)
            if person and person.get('name'):
                row['publisher_name'] = person['name']
        changes = [change for field in FIELDS.get(module, ())
                   if (change := _difference(field, old, new)) is not None]
        for field in MARKERS.get(module, ()):
            if old.get(field) != new.get(field):
                changes.append({'field': field})
        if module == 'cards' and isinstance(old.get('address_ids'), list) and isinstance(new.get('address_ids'), list):
            if len(old['address_ids']) != len(new['address_ids']):
                changes.append({'field': 'address_count', 'before': len(old['address_ids']),
                                'after': len(new['address_ids'])})
        if module == 'loans' and action in ('loan.issue', 'loan.finish') and new:
            if action == 'loan.finish' and old and not old.get('returned'):
                row['position_before'] = 'issued'
            elif action == 'loan.issue' and card_id:
                previous_card = touched.get(('cards', card_id))
                if previous_card and not previous_card[2]:
                    config = store.get('settings', 'config') or {}
                    row['position_before'] = ('folder' if config.get('folder_enabled', True)
                                              and json.loads(previous_card[1]).get('in_folder') else 'box')
            row['position_after'] = 'box' if new.get('returned') else 'issued'
        if changes:
            row['changes'] = changes
        rows.append(row)
    # Keep bulk import logs bounded. Prioritize user-facing records rather than
    # derived address/map/settings rows and report omission explicitly.
    priority = {'loans': 0, 'ib': 1, 'completions': 2, 'cards': 3,
                'publishers': 4, 'notes': 5, 'visits': 6}
    rows.sort(key=lambda row: priority.get(row['module'], 7))
    return {'details_version': 1, 'details': rows[:MAX_DETAILS],
            'details_omitted': max(0, len(rows) - MAX_DETAILS)}


def project(item, rights=None):
    """Return a permission-filtered copy; never mutate stored audit evidence."""
    result = dict(item)
    if rights is None:
        return result
    rights = set(rights)
    if not {'cards.view', 'loans.view'} <= rights:
        result.pop('assignments', None)
    elif 'publishers.view' not in rights:
        result['assignments'] = [{k: v for k, v in a.items() if k != 'publisher'}
                                 for a in result.get('assignments', [])]
    if 'cards.view' not in rights:
        for key in ('cards', 'fields', 'changes'):
            result.pop(key, None)
    else:
        def allowed(field):
            return FIELD_RIGHTS.get(field, set()) <= rights
        if 'fields' in result:
            result['fields'] = [f for f in result['fields'] if allowed(f)]
        if 'changes' in result:
            result['changes'] = [c for c in result['changes'] if allowed(c.get('field'))]
    if 'details' in result:
        details = []
        for original in result['details']:
            needed = RIGHTS.get(original.get('module'))
            if needed is None or not needed <= rights:
                continue
            row = dict(original)
            if 'cards.view' not in rights:
                row.pop('card_id', None)
                row.pop('card_number', None)
            if 'publishers.view' not in rights:
                row.pop('publisher_name', None)
            row['changes'] = [c for c in row.get('changes', [])
                              if FIELD_RIGHTS.get(c.get('field'), set()) <= rights
                              and (c.get('field') != 'address_count' or 'geo.view' in rights)]
            details.append(row)
        result['details'] = details
        # A partial reader should not get a count of hidden record types.
        if not set().union(*RIGHTS.values()) <= rights:
            result.pop('details_omitted', None)
    if not set().union(*RIGHTS.values()) <= rights:
        result.pop('count', None)
        result.pop('batches', None)
        if 'details' in result:
            result['cards'] = sorted({str(row['card_number']) for row in result['details']
                                      if row.get('card_number')} |
                                     {str(row['card']) for row in result.get('assignments', [])
                                      if row.get('card') and 'cards.view' in rights})
            if not any(row['module'] == 'cards' for row in result['details']):
                result.pop('fields', None)
                result.pop('changes', None)
    return result


# Event-level read domains. A change to a derived card field does not confer
# access to the underlying IB, task, geography or administrative action.
_RECAP_DOMAINS = {
    'loan': {'cards.view', 'loans.view'},
    'folder': {'cards.view', 'loans.view'},
    'card': {'cards.view'},
    'history': {'cards.view', 'history.view', 'loans.view'},
    'completion': {'cards.view', 'history.view'},
    'visit': {'history.view'},
    'publisher': {'publishers.view'},
    'note': {'notes.view'},
    'ib': {'cards.view', 'ib.view'},
    'geo': {'cards.view', 'geo.view'},
    'map': {'cards.view', 'geo.view'},
    'ignore': {'geo.view'},
    'address': {'cards.view', 'geo.view'},
    'followup': {'cards.view', 'geo.view'},
    'revision': {'cards.view'},
    'settings': {'settings.manage'},
    'print': {'settings.manage'},
    'area': {'settings.manage'},
    'filter': {'settings.manage'},
    'backup': {'backup.export'},
    'split': {'cards.view', 'geo.view'},
}
_RECAP_SPECIAL = {
    'card.restructure.apply': {'cards.view', 'geo.view'},
    'geo.token': {'connections.manage'},
    'publisher.phone.add': {'publishers.view', 'publishers.phone_view'},
    'setup.ib.apply': {'cards.view', 'ib.view'},
    'setup.publisher-import.apply': {'publishers.view'},
    'setup.history-import.apply': {'cards.view', 'loans.view', 'history.view'},
    'setup.card-import.apply': {'cards.view'},
    'setup.apply': {'cards.view'},
    'setup.defaults': {'settings.manage'},
    'setup.onboarding.save': {'settings.manage'},
    'setup.onboarding.task': {'settings.manage'},
    'setup.territory-helper.apply': {'cards.view', 'geo.view', 'history.view',
                                    'ib.view', 'notes.view', 'publishers.view', 'loans.view'},
    'setup.territory-helper.review': {'settings.manage'},
    'setup.territory-helper.repair': {'settings.manage'},
}
_GENERIC = {'delete', 'restore', 'workflow.undo', 'recovery.purge'}


def recap_event(item, rights):
    """Project one event; exclude actions outside the reader's domain entirely.

    Reuse the history projection, not raw records/current-state counters.
    Generic legacy actions have no trustworthy target class; do not guess it.
    """
    rights = set(rights)
    action = item.get('action', '')
    if not isinstance(action, str):
        return None
    needed = _RECAP_SPECIAL.get(action, _RECAP_DOMAINS.get(action.split('.')[0]))
    result = project(item, rights)
    if action in _GENERIC:
        required_operation = {'delete': 'deleted', 'restore': 'restored'}.get(action)
        if not any(not required_operation or row.get('operation') == required_operation
                   for row in result.get('details', [])):
            return None
    elif needed is None or not needed <= rights:
        return None
    if 'activity.view' not in rights:
        result.pop('actor_id', None)
        result.pop('actor_name', None)
        result['actor_hidden'] = True
    # Return only the shared presentation contract; no recovery batches,
    # unrelated/private metadata or internal note linkage.
    keys = ('id', 'at', 'action', 'count', 'cards', 'fields', 'changes',
            'assignments', 'details_version', 'details', 'details_omitted',
            'actor_id', 'actor_name', 'actor_hidden')
    return {key: result[key] for key in keys if key in result}
