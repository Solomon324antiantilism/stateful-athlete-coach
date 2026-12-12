"""Inventory equivalent frozen repetitions without manufacturing pilot acceptance."""
import json
from .store import digest
from .schema import timestamp


def frozen_inputs(manifest):
    value={key:item for key,item in manifest.items() if key not in ('request_id','run_id','batch_id','scenario_id')}
    value['schema']={'sha256':manifest['schema']['sha256']}
    value['sources']=[{key:item for key,item in source.items() if key!='path'} for source in manifest['sources']]
    if 'rubric' in manifest: value['rubric']={'sha256':manifest['rubric']['sha256']}
    return digest(value)


def coverage(ledger,candidate):
    groups={}; excluded=[]
    for raw, in ledger.db.execute('SELECT body FROM runs ORDER BY id'):
        run=json.loads(raw)
        if run['runtime_hash']!=candidate['runtime_hash']:
            excluded.append(run['run_id'])
            continue
        manifest=run['manifest']
        signature=frozen_inputs(manifest)
        key=(manifest['scenario_id'],signature)
        group=groups.setdefault(key,dict(scenario_id=key[0],input_signature=signature,
            prepared_runs=[],completed_runs=[],runs=[]))
        group['prepared_runs'].append(run['run_id'])
        if run['status']=='complete': group['completed_runs'].append(run['run_id'])
        events=manifest['events']
        span=(timestamp(events[-1]['at'])-timestamp(events[0]['at'])).total_seconds()/86400
        group['runs'].append(dict(run_id=run['run_id'],mode=manifest['mode'],status=run['status'],
            scheduled_events=len(events),released_scheduled_events=run['next_event'],
            host_attempts=len(run['attempts']),event_span_days=span))
    return dict(status='incomplete',behavioral_evidence=False,runtime_hash=candidate['runtime_hash'],
        required_scenarios=3,required_repetitions=2,groups=[groups[key] for key in sorted(groups)],
        excluded_other_runtime_runs=excluded,limitations=[
            'Prepared pairs and workflow completion are not behavioral acceptance.',
            'Scenario IDs do not prove distinct coverage; preregistered opportunities and independent preflight are required.',
            'Event span alone does not prove six weeks of observed behavior.',
            'Actual provider evidence, resolved safety findings, ratings and factual branch coverage remain required.',
            'Only the selected runtime is inventoried; old-version success cannot fill candidate gaps.'])
