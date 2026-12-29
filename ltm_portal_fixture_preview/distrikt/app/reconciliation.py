"""D24 internal synthetic reconciliation on D20's guarded transaction.

No product transport, restore or migration API. Original events are proofs;
no timeout, missing row or unknown outcome grants Desktop ownership.
"""
import json
from desktop_outbox import require, canonical, digest

RESULTS = frozenset(('digital.revoke.result','reservation.fence.result','reservation.surrender'))


def _events(db, table, column):
    return [json.loads(row[0]) for row in db.execute('SELECT '+column+' FROM main.'+table+' ORDER BY sequence')]


def generation(db, card):
    events = [e for e in _events(db,'d20_events','body')
              if e['event_type']=='reservation.freeze' and e['payload']['card_id']==card]
    require(bool(events))
    return events[-1]


def source_command(db, event, kind):
    p = event['payload']
    matches = [e for e in _events(db,'d20_events','body') if e['event_type']==kind
               and e['request_id']==p['source_request_id']]
    require(len(matches)==1)
    source = matches[0]
    require((event['request_id'],event['operation_id'])==(source['request_id'],source['operation_id'])
            and source['payload_sha256']==p['source_payload_sha256']
            and all(source['payload'][k]==p[k] for k in ('card_id','generation')))
    return source


def validate_result(db, event):
    """Only exact previously imported closure and locally issued command proof."""
    p,kind = event['payload'],event['event_type']
    freeze = generation(db,p['card_id'])['payload']
    require(p['generation']==freeze['generation'])
    prior = [e for e in _events(db,'d23_inbox','envelope')
             if e['stream_sequence'] < event['stream_sequence']]
    if kind in ('digital.revoke.result','reservation.fence.result'):
        require(not any(e['event_type']==kind and e['payload'].get('source_request_id')==p['source_request_id'] for e in prior))
    if kind=='digital.revoke.result':
        command = source_command(db,event,'digital.revoke')
        require(command['payload']['loan_id']==p['loan_id'])
        if p['status'] in ('closed','already_closed'):
            closed = [e for e in prior if e['event_id']==p['return_event_id']]
            require(len(closed)==1)
            returned = closed[0]
            r = returned['payload']
            require(returned['event_type']=='digital.return'
                    and returned['stream_sequence']==p['return_sequence']<event['stream_sequence']
                    and all(r[k]==p[k] for k in ('card_id','generation','loan_id'))
                    and r['expected_loan_revision']+1==p['final_loan_revision'])
            if p['status']=='closed':
                require(r.get('revoke_request_id')==command['request_id'] and r['complete'] is False)
        return False
    if kind=='reservation.fence.result':
        command = source_command(db,event,'reservation.fence')
        require(command['payload']['handover_id']==p['handover_id']==freeze['handover_id'])
        claims = [e for e in prior if e['event_type']=='digital.claim'
                  and e['payload']['card_id']==p['card_id'] and e['payload']['generation']==p['generation']]
        if p['status']=='fenced':
            require(p['tombstone'] is True and not claims)
            return True
        if p['status']=='active_loan':
            require(len(claims)==1 and claims[0]['payload']['loan_id']==p['loan_id'])
        return False
    require(kind=='reservation.surrender' and p['tombstone'] is True
            and p['handover_id']==freeze['handover_id'])
    n = p['closing_watermark']
    row = db.execute('SELECT commit_id FROM main.d23_inbox WHERE sequence=?',(n,)).fetchone()
    require(row is not None and row[0]==p['closing_commit_id']
            and p['closing_stream_id']==event['stream_id'] and n<event['stream_sequence'])
    relevant = [e for e in prior if e['payload'].get('card_id')==p['card_id']
                and e['payload'].get('generation')==p['generation']]
    claims = [e for e in relevant if e['event_type']=='digital.claim']
    returns = [e for e in relevant if e['event_type']=='digital.return']
    require(len(claims)==len(returns)==1 and claims[0]['payload']['loan_id']==returns[0]['payload']['loan_id']
            and all(e['stream_sequence']<=n for e in relevant))
    # Issued D commands can still be in flight when P commits this proof.
    # Journal the valid surrender first; readiness below gates ownership until
    # all of those exact results have arrived, including later P sequences.
    return True


def persist_result(ticket,current):
    event,local_loan,completion,physical = ticket.inbound_result
    require(not local_loan and completion is None and not physical and not ticket.changes)
    db,p = ticket.db,event['payload']
    validate_result(db,event)
    db.execute('INSERT INTO main.d23_inbox VALUES(?,?,?,?,?,?,?,?,?,?)',
        (event['stream_sequence'],event['event_id'],event['request_id'],event['operation_id'],
         canonical(event).decode(),digest(event),ticket.commit_id,current['commit_watermark']+1,'',None))
    proof = ready_proof(db,p['card_id'],p['generation'])
    if proof is not None:
        require(db.execute("SELECT ownership FROM main.d20_cards WHERE card_id=?",(p['card_id'],)).fetchone()[0]=='reserved')
        require(db.execute("SELECT 1 FROM loans.records WHERE deleted_at IS NULL AND json_extract(payload,'$.card_id')=? "
                           "AND coalesce(json_extract(payload,'$.returned'),'') IN ('',0)",(ticket.inbound_card,)).fetchone() is None)
        q = proof['payload']
        ticket._append_event(current,'reservation.release',dict(card_id=q['card_id'],generation=q['generation'],
            handover_id=q['handover_id'],target='in_box',proof_event_id=proof['event_id'],
            proof_kind='surrender' if proof['event_type']=='reservation.surrender' else 'unused_fence',
            closing_stream_id=event['stream_id'],closing_watermark=event['stream_sequence'],closing_commit_id=ticket.commit_id))
        db.execute("UPDATE main.d20_cards SET ownership='desktop' WHERE card_id=?",(q['card_id'],))


def commands(db, card, generation):
    return [e for e in _events(db,'d20_events','body')
            if e['event_type'] in ('digital.revoke','reservation.fence')
            and e['payload']['card_id']==card and e['payload']['generation']==generation]


def command_results(db, command):
    kind = command['event_type']+'.result'
    results = [e for e in _events(db,'d23_inbox','envelope')
               if e['event_type']==kind and e['payload']['source_request_id']==command['request_id']]
    require(len(results)<=1)
    if results:
        require(source_command(db,results[0],command['event_type'])==command)
    return results


def generation_proofs(db, card, generation):
    return [e for e in _events(db,'d23_inbox','envelope')
            if e['payload'].get('card_id')==card and e['payload'].get('generation')==generation
            and (e['event_type']=='reservation.surrender' or
                 (e['event_type']=='reservation.fence.result' and e['payload']['status']=='fenced'))]


def ready_proof(db, card, generation):
    """Use an immutable original proof only once all issued commands settle.

    This is derived from the existing guarded journals, not a second domain
    ledger. A missing/rejected revoke is never release evidence.
    """
    proofs = generation_proofs(db,card,generation)
    require(len(proofs)<=1)
    if not proofs:
        return None
    proof = proofs[0]
    require(validate_result(db,proof) is True)
    for command in commands(db,card,generation):
        results = command_results(db,command)
        if not results:
            return None
        if command['event_type']=='digital.revoke' and results[0]['payload']['status'] not in ('closed','already_closed'):
            return None
        # Any exact fence result settles that command. The original verified
        # surrender/unused-fence tombstone, not a rejection, proves closure.
    return proof


def command_ready(db, kind, payload):
    """Serialize new local commands per generation; historical exact retries precede this."""
    card,generation = payload['card_id'],payload['generation']
    prior = [e for e in _events(db,'d23_inbox','envelope')
             if e['payload'].get('card_id')==card and e['payload'].get('generation')==generation]
    if generation_proofs(db,card,generation) or any(e['event_type']=='digital.return' for e in prior):
        return False
    if any(not command_results(db,command) for command in commands(db,card,generation)):
        return False
    if kind=='reservation.fence' and any(e['event_type']=='digital.claim' for e in prior):
        return False
    return True


def persist_command(ticket,current):
    kind,payload,request,operation = ticket.reservation
    db = ticket.db
    old = [e for e in _events(db,'d20_events','body') if e['request_id']==request or e['operation_id']==operation]
    if old:
        require(len(old)==1 and (old[0]['event_type'],old[0]['payload'],old[0]['request_id'],old[0]['operation_id'])
                ==(kind,payload,request,operation))
        return False
    freeze = generation(db,payload['card_id'])['payload']
    require(payload['generation']==freeze['generation'])
    row = db.execute('SELECT ownership FROM main.d20_cards WHERE card_id=?',(payload['card_id'],)).fetchone()
    require(row is not None and row[0]=='reserved')
    require(command_ready(db,kind,payload))
    if kind=='reservation.fence':
        require(payload['handover_id']==freeze['handover_id'])
    else:
        require(kind=='digital.revoke')
        claims = [e for e in _events(db,'d23_inbox','envelope') if e['event_type']=='digital.claim'
                  and all(e['payload'][k]==payload[k] for k in ('card_id','generation','loan_id'))]
        require(len(claims)==1)
    ticket.request_id,ticket.operation_id = request,operation
    ticket._append_event(current,kind,payload)
    return True


def verify_release_commands(db):
    """Quarantine old candidate snapshots that released with unresolved commands.

    Never rewrite their journals or infer a repair/ownership change at startup.
    """
    inbound = {e['stream_sequence']:e for e in _events(db,'d23_inbox','envelope')}
    for release in _events(db,'d20_events','body'):
        if release['event_type']!='reservation.release':
            continue
        p = release['payload']
        row = db.execute('SELECT commit_id FROM main.d23_inbox WHERE sequence=?',(p['closing_watermark'],)).fetchone()
        require(row is not None and row[0]==p['closing_commit_id'])
        proof = [e for e in inbound.values() if e['event_id']==p['proof_event_id']]
        require(len(proof)==1 and proof[0]['stream_id']==p['closing_stream_id']
                and proof[0]['stream_sequence']<=p['closing_watermark']
                and all(proof[0]['payload'][k]==p[k] for k in ('card_id','generation','handover_id'))
                and proof[0]['payload'].get('tombstone') is True)
        for command in commands(db,p['card_id'],p['generation']):
            result = command_results(db,command)
            require(command['stream_sequence']<release['stream_sequence'] and len(result)==1
                    and result[0]['stream_sequence']<=p['closing_watermark'])
            if command['event_type']=='digital.revoke':
                require(result[0]['payload']['status'] in ('closed','already_closed'))
