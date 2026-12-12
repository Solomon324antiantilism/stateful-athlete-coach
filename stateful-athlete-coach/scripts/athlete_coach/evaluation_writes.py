"""Match captured public applications to audited immutable event projections.

This checks source consistency, not protection against a malicious process owner
forging both provider records and state. It never executes or manufactures requests.
"""
import json

from .store import Conflict, digest


def reconcile_writes(root,before,after,writes):
    if not writes:
        if before!=after: raise Conflict('provider source cannot explain athlete state change')
        return
    if not after.get('audit',{}).get('ok'): raise Conflict('captured applications require audited athlete state')
    first=before.get('audit',{}).get('events',0)
    last=after['audit']['events']
    if last<first: raise Conflict('athlete events were removed')
    events={}
    for seq in range(1,last+1):
        event=json.loads((root/f'decision/events/{seq:08d}.json').read_text(encoding='utf-8'))
        events[event['request_id']]=(seq,event)
    explained=[]
    for write in writes:
        envelope=write['request']['envelope']
        entry=events.get(envelope.get('request_id'))
        if not entry: raise Conflict('captured application has no immutable event')
        seq,event=entry
        recorded={key:value for key,value in event.items() if key not in ('result','prev_hash','hash')}
        if digest(recorded)!=digest(envelope) or digest(event['result'])!=digest(write['result']):
            raise Conflict('captured request or result differs from committed event')
        if seq>first and seq not in explained: explained.append(seq)
    if explained!=list(range(first+1,last+1)):
        raise Conflict('athlete event changes are missing from or reordered in captured applications')
    if first==last and before!=after:
        raise Conflict('idempotent applications cannot explain additional state changes')
