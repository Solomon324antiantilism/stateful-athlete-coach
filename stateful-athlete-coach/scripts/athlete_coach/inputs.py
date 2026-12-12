"""Read-set validation inside the caller's SQLite write transaction."""
from .schema import ValidationError, timestamp
from .store import Conflict

HEADS = ('soul', 'data', 'model', 'plan')
ATHLETE_ACTIONS = {'review_model_change','revoke_model_confirmation','confirm_model_change','approve_model_change','create_model_change','initialize','build_model','review_phase','plan_phase','adjust_session','create_reflection','review_reflection',
                   'assess_readiness','update_data','link_execution','set_execution_outcome','correct_record','select_activity_measurements'}


class StaleInputs(Conflict):
    def __init__(self, differences):
        self.differences = differences
        super().__init__('stale_inputs: relevant inputs changed; reread and reanalyse')


def dependencies(payload):
    records, references = set(), set()
    def walk(value):
        if isinstance(value, dict):
            for key, item in value.items():
                if key == 'input_snapshot':
                    continue
                if key == 'id' and isinstance(item, str):
                    if item.startswith('ref:'): references.add(item[4:])
                    if item.startswith('record:'): records.add(item[7:])
                    if item.startswith('correction:'): records.add(item[11:])
                elif key == 'record_id' and isinstance(item, str): records.add(item)
                elif key in ('record_ids','observation_ids','clearance_record_ids'): records.update(item)
                elif key in ('keys','deprecated_keys','reference_ids','reference_versions'): references.update(item)
                elif key in ('key','origin','target') and isinstance(item, str): references.add(item)
                walk(item)
        elif isinstance(value, list):
            for item in value: walk(item)
    walk(payload)
    return records, references


def snapshot(store, at, reference_keys=(), record_ids=()):
    heads = {}
    for kind in HEADS:
        body = store.head(kind)
        heads[kind] = {'id':body['id'], 'version':body['version']} if body else None
    refs = []
    for key in sorted(set(reference_keys)):
        row = store.db.execute('SELECT status FROM reference_status WHERE key=?',(key,)).fetchone()
        if not row: raise ValidationError('unknown input reference: ' + key)
        refs.append({'key':key,'status':row[0]})
    return dict(as_of=at, heads=heads, record_ids=sorted(set(record_ids)), references=refs)


def uses_soul(value):
    if isinstance(value, dict):
        if 'role' in value and value.get('id','').startswith('soul:'):
            return True
        return any(uses_soul(item) for key,item in value.items() if key != 'input_snapshot')
    return isinstance(value,list) and any(uses_soul(item) for item in value)


def check(store, action, payload, at):
    decision = payload.get('decision')
    if not decision:
        return
    value = decision.get('input_snapshot')
    if value is None:
        raise ValidationError('new decisions require input_snapshot from the analysis read')
    if timestamp(value['as_of']) > timestamp(at):
        raise ValidationError('input_snapshot cannot be from the future')
    required = set(HEADS) if action in ATHLETE_ACTIONS else set()
    if action == 'update_soul' or uses_soul(payload):
        required.add('soul')
    if not required <= value['heads'].keys():
        raise ValidationError('input_snapshot missing required heads: ' + ','.join(sorted(required)))
    differences = []
    for kind, expected in value['heads'].items():
        body = store.head(kind)
        actual = {'id':body['id'],'version':body['version']} if body else None
        if expected != actual:
            differences.append(dict(input='head:'+kind, expected=expected, actual=actual))
    for entry in value['references']:
        row = store.db.execute('SELECT status FROM reference_status WHERE key=?',(entry['key'],)).fetchone()
        actual = row[0] if row else None
        if actual != entry['status']:
            differences.append(dict(input='reference:'+entry['key'], expected=entry['status'],actual=actual))
    if differences:
        raise StaleInputs(differences)
    records, refs = dependencies(payload)
    if not records <= set(value['record_ids']) or not refs <= {r['key'] for r in value['references']}:
        raise ValidationError('input_snapshot omits referenced records or sources')
    for ident in value['record_ids']:
        if not store.db.execute('SELECT 1 FROM records WHERE id=?',(ident,)).fetchone():
            raise ValidationError('unknown input record: ' + ident)
