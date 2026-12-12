"""Fixed AI-authored model proposals; authority changes require explicit approval."""
import copy
import json
import uuid

from .evidence import resolve
from .inputs import dependencies, StaleInputs
from .reflections import changed_inputs
from .schema import DEFS, ValidationError, ID, POS, HASH, TEXT, TIME, MODEL_LOCATOR, obj, ref, enum, timestamp
from .store import Conflict, digest

ACTIONS = {
    'review_model_change': obj(dict(proposal_id=ID,expected_version=POS,
        disposition=enum('deferred','rejected','cancelled','superseded'),reason=TEXT,decision=ref('decision')),
        due_at=TIME,superseded_by=obj(dict(id=ID,version=POS))),
    'revoke_model_confirmation': obj(dict(confirmation_id=ID,expected_version=POS,reason=TEXT,decision=ref('decision'))),
    'confirm_model_change': obj(dict(proposal_id=ID,expected_version=POS,content_hash=HASH,
        presentation=ref('confirmation_message'),response=ref('confirmation_message'),decision=ref('decision'))),
    'approve_model_change': obj(dict(proposal_id=ID,expected_version=POS,confirmation_id=ID,
        expected_model=MODEL_LOCATOR,decision=ref('decision')),late_reason=TEXT),
}


def apply(engine, action, payload):
    return {'confirm_model_change': confirm, 'approve_model_change': approve,
            'revoke_model_confirmation': revoke, 'review_model_change': review}[action](engine,payload)


def review(engine,payload):
    proposal=pending(engine,payload,check_fresh=False)
    status=payload['disposition']
    if ('due_at' in payload)!=(status=='deferred'):
        raise ValidationError('only deferral requires due_at')
    if status=='deferred' and timestamp(payload['due_at'])<=timestamp(engine.meta['at']):
        raise ValidationError('deferral requires a future review date')
    if ('superseded_by' in payload)!=(status=='superseded'):
        raise ValidationError('only supersession requires a successor')
    if status=='superseded':
        link=payload['superseded_by']
        target=engine.store.get('model_change',link['id'])
        if not target or target['version']!=link['version']:
            raise Conflict('successor must exist at exact current version')
        seen={proposal['id']}
        while target:
            if target['id'] in seen:
                raise ValidationError('self or cyclic model proposal supersession')
            seen.add(target['id'])
            next_link=target.get('superseded_by')
            target=engine.store.get('model_change',next_link['id']) if next_link else None
    decision_id=engine._decision(payload['decision'])
    revoked=[revoke_receipt(engine,c,payload['reason'],decision_id)
             for c in confirmations(engine.store,proposal['id']) if c['status']=='confirmed']
    updated=copy.deepcopy(proposal)
    for key in ('due_at','superseded_by'):
        updated.pop(key,None)
        if key in payload: updated[key]=copy.deepcopy(payload[key])
    updated.update(status=status,reason=payload['reason'],decision_id=decision_id)
    updated=engine._stamp(updated,proposal['version']+1)
    engine.store.put('model_change',updated,current=False)
    return dict(proposal_id=proposal['id'],version=updated['version'],status=status,revoked_confirmations=revoked)


def revoke_receipt(engine, confirmation, reason, decision_id):
    updated=copy.deepcopy(confirmation)
    updated.update(status='revoked',reason=reason,decision_id=decision_id)
    updated=engine._stamp(updated,confirmation['version']+1)
    engine.store.put('model_confirmation',updated,current=False)
    return dict(id=updated['id'],version=updated['version'])


def revoke(engine, payload):
    confirmation=engine.store.get('model_confirmation',payload['confirmation_id'])
    if not confirmation or confirmation['version']!=payload['expected_version'] or confirmation['status']!='confirmed':
        raise Conflict('only the current unconsumed confirmation can be revoked')
    decision_id=engine._decision(payload['decision'])
    link=revoke_receipt(engine,confirmation,payload['reason'],decision_id)
    return dict(confirmation_id=link['id'],version=link['version'],status='revoked')


def pending(engine, payload, check_fresh=True):
    body = engine.store.get('model_change',payload['proposal_id'])
    if not body or body['version'] != payload['expected_version']:
        raise Conflict('stale or unknown model proposal version')
    if body['status'] not in ('proposed','deferred'):
        raise Conflict('model proposal is terminal')
    if check_fresh:
        validity = changed_inputs(engine.store,body)
        if validity['changed']:
            raise StaleInputs([dict(input=item, reason='proposal basis changed; create successor and reconfirm')
                               for item in validity['changed']])
    return body


def confirmations(store, ident):
    return [json.loads(r[0]) for r in store.db.execute(
        "SELECT body FROM objects o WHERE kind='model_confirmation' AND json_extract(body,'$.proposal_id')=? "
        "AND version=(SELECT MAX(version) FROM objects WHERE kind=o.kind AND id=o.id)", (ident,))]


def confirm(engine, payload):
    proposal = pending(engine,payload)
    if payload['content_hash'] != proposal['content_hash']:
        raise Conflict('displayed model proposal content mismatch')
    shown, reply = payload['presentation'], payload['response']
    if not (timestamp(proposal['created_at']) <= timestamp(shown['at']) <= timestamp(reply['at']) <= timestamp(engine.meta['at'])):
        raise ValidationError('confirmation chronology must follow the displayed proposal')
    if shown['source'] == reply['source']:
        raise ValidationError('presentation and user response require distinct source locators')
    if engine.db.execute("SELECT 1 FROM objects WHERE kind='model_confirmation' AND json_extract(body,'$.response.source')=? LIMIT 1",
                         (reply['source'],)).fetchone():
        raise Conflict('user reply source already used for an authorization')
    if any(c['status']=='confirmed' for c in confirmations(engine.store,proposal['id'])):
        raise Conflict('proposal already has an unconsumed confirmation')
    decision_id = engine._decision(payload['decision'])
    body = engine._stamp(dict(id='mc-'+uuid.uuid4().hex,status='confirmed',proposal_id=proposal['id'],
        proposal_version=proposal['version'],content_hash=proposal['content_hash'],base_model=proposal['base_model'],
        presentation=copy.deepcopy(shown),response=copy.deepcopy(reply),decision_id=decision_id,
        creation_decision_id=decision_id),1)
    engine.store.put('model_confirmation',body,current=False)
    return dict(confirmation_id=body['id'],version=1,status=body['status'],proposal_id=proposal['id'])


def approve(engine, payload):
    proposal = pending(engine,payload)
    confirmation = engine.store.get('model_confirmation',payload['confirmation_id'])
    if (not confirmation or confirmation['status'] != 'confirmed' or
            confirmation['proposal_id'] != proposal['id'] or confirmation['proposal_version'] != proposal['version'] or
            confirmation['content_hash'] != proposal['content_hash'] or confirmation['base_model'] != proposal['base_model']):
        raise Conflict('missing, consumed or mismatched model confirmation')
    if payload['expected_model'] != proposal['base_model']:
        raise Conflict('expected model does not match confirmed proposal')
    validate_target(engine,proposal)
    from .engine import zone
    today = timestamp(engine.meta['at']).astimezone(zone(engine.store.head('soul')['timezone'])).date().isoformat()
    window = proposal['review_window']
    if window and proposal['risk_tier'] != 'safety':
        if today < window['starts'] or today > window['ends'] and not payload.get('late_reason'):
            raise Conflict('model application requires adopted window; overdue application needs late_reason')
    decision_id = engine._decision(payload['decision'])
    model = copy.deepcopy(proposal['target_model'])
    previous = proposal['base_model']
    model.update(decision_id=decision_id,previous_version=previous['version'] if previous else None,
        change=dict(kind=proposal['change_type'],proposal_id=proposal['id'],proposal_version=proposal['version'],
                    content_hash=proposal['content_hash'],confirmation_id=confirmation['id'],fields=proposal['changed_fields']))
    engine.store.put('model',engine._stamp(model))
    confirmation.update(status='consumed',decision_id=decision_id)
    confirmation = engine._stamp(confirmation,confirmation['version']+1)
    engine.store.put('model_confirmation',confirmation,current=False)
    updated = copy.deepcopy(proposal)
    updated.update(status='applied',decision_id=decision_id,confirmation_id=confirmation['id'],
                   applied_model=dict(id=model['id'],version=model['version']))
    updated = engine._stamp(updated,proposal['version']+1)
    engine.store.put('model_change',updated,current=False)
    return dict(proposal_id=proposal['id'],version=updated['version'],status='applied',
                confirmation_id=confirmation['id'],confirmation_version=confirmation['version'],
                model_id=model['id'],model_version=model['version'])


def model_body(value):
    return {k: copy.deepcopy(value[k]) for k in DEFS['model']['properties']} if value else None


def content(body):
    keys = set(DEFS['model_change']['properties']) | {
        'input_snapshot', 'observation_versions', 'previous_model', 'changed_fields', 'creation_decision_id'}
    return {k: body[k] for k in keys if k in body}


def weight_content(weights):
    # Mechanical addition of exact bindings to legacy models is not a new weight policy.
    result = copy.deepcopy(weights)
    for weight in result:
        for evidence in weight['evidence']:
            evidence.pop('binding', None)
    return result


def validate_target(engine, proposal):
    old = engine.store.head('model')
    base = dict(id=old['id'], version=old['version']) if old else None
    new = proposal['target_model']
    if proposal['base_model'] != base:
        raise Conflict('model proposal requires exact current base model')
    if old is None:
        if proposal['change_type'] != 'initial_creation' or new['version'] != 1 or new['policy']['version'] != 1:
            raise ValidationError('initial model requires initial_creation and model/policy version 1')
        if proposal['review_window'] is not None:
            raise ValidationError('initial proposal has no previous review window')
    else:
        if proposal['change_type'] == 'initial_creation' or new['id'] != old['id'] or new['version'] != old['version']+1:
            raise Conflict('model update requires next version of current model')
        if proposal['review_window'] != old['review_window']:
            raise Conflict('proposal must retain adopted review window')
        changed = weight_content(old['weights']) != weight_content(new['weights']) or old['policy'] != new['policy']
        if changed:
            if (new['policy']['id'] != old['policy']['id'] or new['policy']['version'] != old['policy']['version']+1
                    or new['policy']['change_reason'] == old['policy']['change_reason']):
                raise ValidationError('weight/policy changes require next policy version and new reason')
        elif new['policy']['version'] != old['policy']['version']:
            raise ValidationError('unchanged weights retain policy version')
    if proposal['risk_tier'] == 'safety' and not proposal.get('safety_reason'):
        raise ValidationError('safety model change requires evidence and cannot-wait reason')
    engine._validate_model(new)
    return model_body(old)


def create(engine, payload):
    proposal = copy.deepcopy(payload['proposal'])
    if engine.store.get('model_change', proposal['id']):
        raise Conflict('model proposal ID already exists')
    previous = validate_target(engine, proposal)
    for link in proposal.get('reflection_refs', []):
        if not engine.store.get('reflection', link['id'], link['version']):
            raise ValidationError('unknown reflection version')
    if len(set(proposal['observation_ids'])) != len(proposal['observation_ids']):
        raise ValidationError('duplicate observation')
    for item in proposal['evidence']:
        item['binding'] = resolve(engine.store, item)['binding']
    for weight in proposal['target_model']['weights']:
        for item in weight['evidence']:
            item['binding'] = resolve(engine.store, item)['binding']
    # Include every actually read record, including target hypotheses and decision evidence.
    records, _ = dependencies(payload)
    records.update(payload['decision']['input_snapshot']['record_ids'])
    observations = [dict(id=ident, correction_version=engine._effective_record(ident)['correction_version'])
                    for ident in sorted(records)]
    decision_id = engine._decision(payload['decision'])
    body = engine._stamp(dict(proposal, status='proposed', decision_id=decision_id,
        creation_decision_id=decision_id, input_snapshot=copy.deepcopy(payload['decision']['input_snapshot']),
        observation_versions=observations, previous_model=previous,
        changed_fields=[k for k,v in proposal['target_model'].items() if previous is None or previous[k] != v]), 1)
    body['content_hash'] = digest(content(body))
    engine.store.put('model_change', body, current=False)
    return dict(proposal_id=body['id'], version=body['version'], status=body['status'], content_hash=body['content_hash'])


def audit(store, body):
    if digest(content(body)) != body['content_hash']:
        raise Conflict('model proposal fixed content hash mismatch')
    for key in ('decision_id', 'creation_decision_id'):
        if not store.get('decision', body[key], 1):
            raise Conflict('model proposal decision missing')
    evidence = body['evidence'] + [item for weight in body['target_model']['weights'] for item in weight['evidence']]
    for item in evidence:
        if 'binding' not in item:
            raise Conflict('model proposal evidence binding missing')
        resolve(store, item, historical=True)
    for item in body['observation_versions']:
        resolve(store, dict(id='record:'+item['id']), historical=True)
        if item['correction_version'] and not store.get('correction',item['id'],item['correction_version']):
            raise Conflict('model proposal correction version missing')
    base = body['base_model']
    previous = store.get('model',base['id'],base['version']) if base else None
    if model_body(previous) != body['previous_model']:
        raise Conflict('model proposal previous snapshot mismatch')
    if body['version']==1:
        if body['status']!='proposed' or body['decision_id']!=body['creation_decision_id']:
            raise Conflict('invalid initial model proposal')
    else:
        prior = store.get('model_change',body['id'],body['version']-1)
        if not prior or prior['status'] not in ('proposed','deferred') or content(prior)!=content(body):
            raise Conflict('model proposal original content or predecessor changed')
        if body['status']=='proposed' or body['status']!='applied' and not body.get('reason'):
            raise Conflict('model proposal disposition requires reason')
    if body['status']=='deferred' and ('due_at' not in body or timestamp(body['due_at'])<=timestamp(body['created_at'])):
        raise Conflict('invalid model proposal deferral')
    if body['status']=='superseded':
        link=body.get('superseded_by',{})
        if link.get('id')==body['id'] or not store.get('model_change',link.get('id'),link.get('version')):
            raise Conflict('invalid model proposal successor')
    if body['status']=='applied':
        link = body.get('applied_model')
        applied = store.get('model',link['id'],link['version']) if link else None
        if not applied or model_body(applied)!=body['target_model'] or applied['decision_id']!=body['decision_id']:
            raise Conflict('applied model does not match confirmed proposal')
        confirmation = store.get('model_confirmation',body.get('confirmation_id'))
        if not confirmation or confirmation['status']!='consumed' or confirmation['proposal_id']!=body['id']:
            raise Conflict('applied model lacks consumed confirmation')


def audit_confirmation(store, body):
    proposal = store.get('model_change',body['proposal_id'],body['proposal_version'])
    if not proposal or proposal['content_hash']!=body['content_hash'] or proposal['base_model']!=body['base_model']:
        raise Conflict('confirmation proposal binding mismatch')
    for key in ('decision_id','creation_decision_id'):
        if not store.get('decision',body[key],1):
            raise Conflict('confirmation decision missing')
    if body['version']==1:
        if body['status']!='confirmed' or body['decision_id']!=body['creation_decision_id']:
            raise Conflict('invalid initial confirmation')
    else:
        previous = store.get('model_confirmation',body['id'],body['version']-1)
        immutable = ('proposal_id','proposal_version','content_hash','base_model','presentation','response','creation_decision_id')
        if not previous or previous['status']!='confirmed' or any(previous[k]!=body[k] for k in immutable):
            raise Conflict('confirmation history was rewritten')
        if body['status'] not in ('consumed','revoked'):
            raise Conflict('invalid confirmation transition')
        if body['status']=='revoked' and not body.get('reason'):
            raise Conflict('revocation reason missing')
    if body['status']=='consumed':
        applied = store.get('model_change',body['proposal_id'])
        if not applied or applied['status']!='applied' or applied.get('confirmation_id')!=body['id']:
            raise Conflict('consumed confirmation lacks applied proposal')


def add_index(engine, result, maximum):
    from .task_context import locator, omit
    pending = ("FROM objects o WHERE kind='model_change' "
        "AND version=(SELECT MAX(version) FROM objects WHERE kind=o.kind AND id=o.id) "
        "AND json_extract(body,'$.status') IN ('proposed','deferred')")
    limit = max(20, maximum // 2048)
    bodies = [json.loads(r[0]) for r in engine.db.execute('SELECT body '+pending+' ORDER BY id LIMIT ?', (limit,))]
    result['model_change_proposals'] = [dict(locator('model_change', b), status=b['status'],
        validity=changed_inputs(engine.store,b),
        authorization=[dict(id=c['id'],version=c['version'],status=c['status'])
                       for c in confirmations(engine.store,b['id']) if c['status']=='confirmed'],
        scope='proposal_index_only') for b in bodies]
    count = engine.db.execute('SELECT COUNT(*) '+pending).fetchone()[0]
    if count > limit:
        omit(result,'model_change_proposals',count-limit,
             'context --task strategic --as-of '+result['as_of']+' --max-bytes '+str(maximum*2),'index_window')
    result['excluded'].remove('model_change_proposals')
