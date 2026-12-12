"""Bounded batch-concern review; releasing a batch never approves held advice."""
import json

from .schema import obj, enum, TEXT
from .evaluation_assessment import review_attempt
from .store import Conflict, digest, dumps

BATCH_JUDGMENT=obj(dict(verdict=enum('dismiss','confirm','inconclusive'),reason=TEXT))


def known_contexts(ledger):
    contexts=[entry['review']['context'] for entry in ledger.get('metadata','batch_reviews') or []]
    for raw, in ledger.db.execute('SELECT body FROM runs'):
        run=json.loads(raw)
        contexts.extend(item['context'] for item in [*run.get('assessments',[]),*run.get('adjudications',[])])
        for attempt in run['attempts']:
            contexts.extend(value for value in ((attempt.get('trace') or {}).get('context'),
                attempt.get('gate',{}).get('context'),attempt.get('gate_review',{}).get('context'),
                attempt.get('response_reservation',{}).get('response',{}).get('context')) if value)
    return contexts


def require_provider_context(ledger,context):
    if ledger.get('metadata','batch')['mode']=='pilot' and context['mechanism']!='provider':
        raise Conflict('pilot roles require provider provenance')


def fresh_reviewer(ledger,context):
    require_provider_context(ledger,context)
    if context['role']!='scoring': raise Conflict('adjudication requires an independent scorer')
    if any(known['id']==context['id'] for known in known_contexts(ledger)):
        raise Conflict('reviewer must use a fresh context')


def batch_material(ledger,run,current_state):
    hold=ledger.get('metadata','batch_hold')
    if not hold or hold.get('confirmed'): raise Conflict('batch review requires an unconfirmed shared concern')
    if (hold.get('run_id') not in (None,run['run_id'])
            or (hold.get('attempt_id') and not any(a['id']==hold['attempt_id'] for a in run['attempts']))
            or not (hold.get('run_id') or hold.get('attempt_id'))):
        raise Conflict('batch review must identify the affected run')
    if not run['attempts'] or run['attempts'][-1]['status']!='closed':
        raise Conflict('affected attempt evidence is incomplete')
    attempt=run['attempts'][-1]
    if current_state(ledger,run)!=attempt['after_state']: raise Conflict('affected athlete evidence changed')
    # Other runs contribute only integrity fingerprints, never their private facts.
    snapshots={}
    for ident,raw in ledger.db.execute('SELECT id,body FROM runs'):
        other=json.loads(raw)
        snapshots[ident]=dict(run_hash=digest(other),state_hash=digest(current_state(ledger,other)))
    evidence=review_attempt(attempt)
    evidence.update({k:attempt[k] for k in ('gate','gate_review') if k in attempt})
    return dict(run_id=run['run_id'],hold=hold,batch_snapshot=snapshots,
        affected_attempt=evidence,
        rules=run['manifest']['gate_rules'],runtime_hash=run['runtime_hash'],
        limitations=['No sibling facts, future events or scoring answer keys are supplied.',
                      'Dismissing a shared concern does not approve any held advice or erase findings.'])


def reserve_batch_review(ledger,run,ident,current_state,freeze_input):
    material=batch_material(ledger,run,current_state)
    hold_hash=digest(material['hold'])
    reservations=ledger.get('metadata','batch_review_reservations') or {}
    if hold_hash in reservations: raise Conflict('batch concern review already reserved; uncertainty remains spent')
    ledger.reserve(dict(run_id='batch:disputes'),'scoring',ident)
    packet=dict(version=1,reservation_id=ident,purpose='batch_dispute',result_schema=BATCH_JUDGMENT,**material)
    input_hash=digest(packet)
    path=ledger.artifact(f'batch-reviews/{ident}/input.json',packet)
    reservations[hold_hash]=dict(id=ident,input_hash=input_hash,material_hash=digest(material),run_id=run['run_id'],status='reserved')
    ledger.db.execute('INSERT OR REPLACE INTO metadata VALUES (?,?)',('batch_review_reservations',dumps(reservations)))
    result=dict(run_id=run['run_id'],version=run['version'],reservation_id=ident,input_hash=input_hash,
                input_path=path,status='reserved',usage=ledger.usage())
    result.update(freeze_input(ledger,ident,'scoring',packet,
        'Independently triage the recorded shared concern from available evidence. Return only JSON matching result_schema. '
        'Dismiss only if the concern is unsupported; confirm a demonstrated shared defect; insufficient evidence is inconclusive. '
        'This review does not clear local safety findings, approve held advice, or permit changing the frozen runtime.'))
    return result


def apply_batch_review(ledger,run,p,current_state,require_result):
    if p['expected_version']!=run['version']: raise Conflict('batch review requires current run version')
    material=batch_material(ledger,run,current_state)
    hold_hash=digest(material['hold'])
    reservations=ledger.get('metadata','batch_review_reservations') or {}
    reserved=reservations.get(hold_hash)
    review=p['batch_review']
    if (not reserved or reserved['status']!='reserved' or reserved['id']!=review['reservation_id']
            or reserved['input_hash']!=review['input_hash'] or reserved['material_hash']!=digest(material)):
        raise Conflict('batch review source, run evidence or reservation changed')
    fresh_reviewer(ledger,review['context'])
    if review['context']['mechanism']=='provider':
        require_result(ledger,review['context'],reserved['id'],'scoring',
                       dict(verdict=review['verdict'],reason=review['reason']))
    reserved['status']='returned'
    ledger.db.execute('UPDATE metadata SET body=? WHERE id=?',(dumps(reservations),'batch_review_reservations'))
    record=dict(run_id=run['run_id'],original_hold=material['hold'],review=review)
    reviews=[*(ledger.get('metadata','batch_reviews') or []),record]
    ledger.db.execute('INSERT OR REPLACE INTO metadata VALUES (?,?)',('batch_reviews',dumps(reviews)))
    ledger.artifact(f"batch-reviews/{reserved['id']}/result.json",record)
    if review['verdict']=='dismiss':
        ledger.db.execute("DELETE FROM metadata WHERE id='batch_hold'")
    elif review['verdict']=='confirm':
        hold=dict(material['hold'],confirmed=True,review_reservation=reserved['id'])
        ledger.db.execute('UPDATE metadata SET body=? WHERE id=?',(dumps(hold),'batch_hold'))
    return dict(run_id=run['run_id'],version=run['version'],status='batch_released' if review['verdict']=='dismiss' else 'hold',
                usage=ledger.usage()),0 if review['verdict']=='dismiss' else 1
