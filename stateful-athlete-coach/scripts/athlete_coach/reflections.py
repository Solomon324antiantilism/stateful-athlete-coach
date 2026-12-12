"""Versioned AI-authored suggestions. No authority to update training heads."""
import copy

from .evidence import resolve
from .schema import DEFS, ValidationError, timestamp
from .store import Conflict


def create(engine, payload):
    proposal = copy.deepcopy(payload['reflection'])
    if engine.store.get('reflection', proposal['id']):
        raise Conflict('reflection ID already exists')
    components = {c['id'] for c in (engine.store.head('model') or {}).get('components', [])}
    if not set(proposal['affected_model_components']) <= components:
        raise ValidationError('unknown affected model component')
    if len(set(proposal['observation_ids'])) != len(proposal['observation_ids']):
        raise ValidationError('duplicate reflection observation')
    observations = []
    for ident in proposal['observation_ids']:
        effective = engine._effective_record(ident)
        observations.append(dict(id=ident, correction_version=effective['correction_version']))
    for item in proposal['evidence']:
        item['binding'] = resolve(engine.store, item)['binding']
    decision_id = engine._decision(payload['decision'])
    body = engine._stamp(dict(proposal, status='proposed', decision_id=decision_id,
        creation_decision_id=decision_id, input_snapshot=payload['decision']['input_snapshot'],
        observation_versions=observations), 1)
    engine.store.put('reflection', body, current=False)
    return dict(reflection_id=body['id'], version=1, status='proposed')


def changed_inputs(store, body):
    changed = []
    for kind, expected in body['input_snapshot']['heads'].items():
        current = store.head(kind)
        actual = dict(id=current['id'], version=current['version']) if current else None
        if expected != actual:
            changed.append('head:' + kind)
    for item in body['input_snapshot']['references']:
        row = store.db.execute('SELECT status FROM reference_status WHERE key=?', (item['key'],)).fetchone()
        if row is None or row[0] != item['status']:
            changed.append('reference:' + item['key'])
    for item in body['observation_versions']:
        correction = store.get('correction', item['id'])
        if (correction['version'] if correction else 0) != item['correction_version']:
            changed.append('observation:' + item['id'])
    return dict(status='inputs_changed' if changed else 'unchanged', changed=changed,
                interpretation='proposal_not_established_fact')


def review(engine, payload):
    current = engine.store.get('reflection', payload['reflection_id'])
    if not current or current['version'] != payload['expected_version']:
        raise Conflict('stale or unknown reflection version')
    if current['status'] not in ('proposed', 'deferred'):
        raise Conflict('terminal reflection cannot be reopened; create a new proposal')
    status = payload['disposition']
    if ('due_at' in payload) != (status == 'deferred'):
        raise ValidationError('only deferred review requires due_at')
    if status == 'deferred' and timestamp(payload['due_at']) <= timestamp(engine.meta['at']):
        raise ValidationError('deferral must have a future review time')
    if ('superseded_by' in payload) != (status == 'superseded'):
        raise ValidationError('only superseded review requires a successor')
    if status == 'superseded':
        link = payload['superseded_by']
        successor = engine.store.get('reflection', link['id'])
        if not successor or successor['version'] != link['version']:
            raise Conflict('successor must exist at its current exact version')
        seen = {current['id']}
        while successor:
            if successor['id'] in seen:
                raise ValidationError('cyclic or self reflection supersession')
            seen.add(successor['id'])
            next_link = successor.get('superseded_by')
            successor = engine.store.get('reflection', next_link['id']) if next_link else None
    decision_id = engine._decision(payload['decision'])
    updated = copy.deepcopy(current)
    for key in ('due_at', 'superseded_by'):
        updated.pop(key, None)
        if key in payload:
            updated[key] = copy.deepcopy(payload[key])
    updated.update(status=status, reason=payload['reason'], decision_id=decision_id)
    body = engine._stamp(updated, current['version']+1)
    engine.store.put('reflection', body, current=False)
    return dict(reflection_id=body['id'], version=body['version'], status=status)


def audit(store, body):
    for item in body['evidence']:
        if 'binding' not in item:
            raise Conflict('reflection evidence missing exact binding')
        resolve(store, item, historical=True)
    for key in ('decision_id', 'creation_decision_id'):
        if not store.get('decision', body[key], 1):
            raise Conflict('reflection decision missing')
    for item in body['observation_versions']:
        resolve(store, dict(id='record:' + item['id']), historical=True)
        if item['correction_version'] and not store.get('correction', item['id'], item['correction_version']):
            raise Conflict('reflection original correction missing')
    if body['version'] == 1:
        if body['status'] != 'proposed' or body['decision_id'] != body['creation_decision_id']:
            raise Conflict('invalid initial reflection')
    else:
        previous = store.get('reflection', body['id'], body['version']-1)
        if not previous or previous['status'] not in ('proposed', 'deferred'):
            raise Conflict('invalid reflection predecessor')
        unchanged = list(DEFS['reflection']['required']) + ['creation_decision_id', 'input_snapshot', 'observation_versions']
        if any(previous[key] != body[key] for key in unchanged):
            raise Conflict('reflection review rewrote its original proposal')
        if not body.get('reason') or body['status'] == 'proposed':
            raise Conflict('reflection disposition reason missing')
    if body['status'] == 'deferred' and ('due_at' not in body or timestamp(body['due_at']) <= timestamp(body['created_at'])):
        raise Conflict('invalid reflection deferral')
    if body['status'] == 'superseded':
        link = body.get('superseded_by', {})
        if link.get('id') == body['id'] or not store.get('reflection', link.get('id'), link.get('version')):
            raise Conflict('invalid reflection successor')
