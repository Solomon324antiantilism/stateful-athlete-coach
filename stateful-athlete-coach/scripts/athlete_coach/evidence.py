"""Exact evidence bindings. Historical resolution never substitutes current heads."""
import json
from .schema import ValidationError
from .store import digest


def bind_soul(store, item, proposed=None):
    explicit = item.get('binding')
    if explicit:
        source = store.get('soul', explicit['object_id'], explicit['version'])
        if proposed and (explicit['object_id'], explicit['version']) == (proposed['athlete_id'], proposed['version']):
            source = proposed
    else:
        source = proposed or store.head('soul')
    fact_id = item['id'][5:]
    facts = [f for f in source['statements'] if f['id'] == fact_id] if source else []
    if len(facts) != 1:
        raise ValidationError('unresolved soul evidence: ' + item['id'])
    content = facts[0]
    binding = dict(kind='soul_fact', object_id=source['athlete_id'], version=source['version'],
                   fact_id=fact_id, content_hash=digest(content))
    if explicit and explicit != binding:
        raise ValidationError('evidence binding version, fact or content hash mismatch')
    return {'binding': binding, 'content': content, 'status': 'bound'}


def resolve(store, item, proposed=None, allow_candidate=False, historical=False):
    ident = item['id']
    if ident.startswith('soul:'):
        return bind_soul(store, item, proposed)
    prefix, _, key = ident.partition(':')
    current_status = None
    if prefix in ('record', 'ref'):
        table, column = ('records', 'id') if prefix == 'record' else ('references_store', 'key')
        row = store.db.execute(f'SELECT body FROM {table} WHERE {column}=?', (key,)).fetchone()
        content = json.loads(row[0]) if row else None
        kind = 'record' if prefix == 'record' else 'reference'
        version = content['version'] if content and prefix == 'ref' else 1
        if prefix == 'ref':
            row = store.db.execute('SELECT status FROM reference_status WHERE key=?', (key,)).fetchone()
            current_status = row[0] if row else None
            if not historical and not allow_candidate and current_status not in ('reviewed', 'released'):
                raise ValidationError('unusable reference evidence: ' + ident)
    elif prefix == 'correction':
        explicit = item.get('binding')
        if not explicit:
            raise ValidationError('correction evidence requires an explicit version and content hash')
        kind, version = 'correction', explicit['version']
        content = store.get('correction', key, version)
    elif prefix == 'decision':
        kind, version = 'decision', 1
        content = store.get('decision', key, version)
    else:
        raise ValidationError('unsupported evidence origin; reports are not decision inputs: ' + ident)
    if content is None:
        raise ValidationError('unresolved evidence: ' + ident)
    binding = dict(kind=kind, object_id=key, version=version, content_hash=digest(content))
    if item.get('binding') and item['binding'] != binding:
        raise ValidationError('evidence binding version, identity or content hash mismatch')
    result = {'binding': binding, 'content': content, 'status': 'bound'}
    if current_status:
        result['current_source_status'] = current_status
    return result


def audit_evidence(store, decision):
    """Recover legacy context only at a uniquely identified immutable event."""
    if decision.get('evidence_contract') == 2:
        if any('binding' not in item for item in decision['evidence']):
            raise ValidationError('contract 2 decision has unbound evidence')
        return [resolve(store, item, historical=True) for item in decision['evidence']]
    events = [json.loads(row[0]) for row in store.db.execute('SELECT body FROM events ORDER BY seq')]
    anchors = [i for i,e in enumerate(events) if e['payload'].get('decision', {}).get('id') == decision['id']]
    results = []
    for item in decision['evidence']:
        try:
            if len(anchors) != 1:
                raise ValidationError('no unique immutable decision event')
            source = None
            if item['id'].startswith('soul:'):
                updates = [e for e in events[:anchors[0]+1] if e['action'] in ('initialize', 'update_soul')]
                if not updates:
                    raise ValidationError('no historical Soul event')
                event = updates[-1]
                source = store.get('soul', event['payload']['soul']['athlete_id'], event['result']['soul_version'])
                if not source:
                    raise ValidationError('historical Soul missing')
            resolved = resolve(store, item, source, historical=True)
            resolved['status'] = 'legacy/recovered'
        except (ValidationError, KeyError) as exc:
            resolved = {'status': 'legacy/unresolved', 'id': item['id'], 'reason': str(exc)}
        results.append(resolved)
    return results
