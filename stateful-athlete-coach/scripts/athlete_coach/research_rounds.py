"""Shared budgets for local research rounds. Called under the Engine write lock."""
import re

from .schema import ID, IDS, POS, TEXT, TEXTS, TIME, STAMP, DEFS, ValidationError, arr, enum, obj, timestamp, validate
from .store import Conflict, digest

BUDGET = obj(dict(questions=POS, requests=POS, bytes=POS, tokens=POS, seconds=POS))
DEFAULTS = {
    'daily': dict(questions=2,requests=6,bytes=1000000,tokens=20000,seconds=180),
    'weekly': dict(questions=5,requests=15,bytes=3000000,tokens=60000,seconds=600),
}
COUNT = {'anyOf':[{'type':'integer','minimum':0},{'type':'null'}]}
ACTIONS = {
    'configure_research_policy': obj(dict(mode=enum('daily','weekly'),budget=BUDGET,
        expected_version={'type':'integer','minimum':0},reason=TEXT),timezone=TEXT),
    'begin_research_round': obj(dict(mode=enum('daily','weekly','deep'),task_id=ID,
        question_ids=arr(ID,1)),budget=BUDGET),
    'reserve_research_request': obj(dict(round_id=ID,question_id=ID,
        operation=enum('search','page','video','crossref'),public_query=TEXT,byte_limit=POS,token_limit=POS)),
    'complete_research_request': obj(dict(round_id=ID,reservation_id=ID,
        outcome=enum('completed','failed','budget_exhausted'),bytes_used=COUNT,tokens_used=COUNT,
        source=TEXT,reading_scope=TEXT,result=TEXT,candidate_keys=TEXTS)),
    'close_research_round': obj(dict(round_id=ID,reason=TEXT)),
}

DEFS['research_policy_state'] = obj(dict(id=enum('daily','weekly'),version=POS,budget=BUDGET,
    reason=TEXT,timezone=TEXT,**STAMP))
DEFS['research_round_state'] = obj(dict(id=ID,version=POS,mode=enum('daily','weekly','deep'),
    period=TEXT,question_ids=arr(ID,1),question_versions={'type':'object'},budget=BUDGET,
    policy_version={'type':'integer','minimum':0},timezone=TEXT,status=enum('open','stopped','closed'),
    started_at=TIME,requests={'type':'object'},**STAMP),close_reason=TEXT)


def apply(engine, action, payload, *, adapter=False):
    from .engine import zone
    p = payload
    store = engine.store
    at = timestamp(engine.meta['at'])
    if action == 'configure_research_policy':
        old = store.get('research_policy',p['mode'])
        version = old['version'] if old else 0
        if p['expected_version'] != version:
            raise Conflict('research policy version changed')
        timezone_name = p.get('timezone',old['timezone'] if old else 'Asia/Shanghai')
        zone(timezone_name)
        prior = engine.db.execute("SELECT body FROM objects WHERE kind='research_round' AND json_extract(body,'$.mode')=? LIMIT 1",(p['mode'],)).fetchone()
        if prior:
            import json
            if json.loads(prior[0])['timezone'] != timezone_name:
                raise Conflict('round calendar timezone already in use')
        store.put('research_policy',engine._stamp(dict(id=p['mode'],budget=p['budget'],
            reason=p['reason'],timezone=timezone_name),version+1),current=False)
        return {'version':version+1}
    if action == 'begin_research_round':
        mode = p['mode']
        if (mode == 'deep') != ('budget' in p):
            raise ValidationError('only deep rounds require an explicit budget')
        policy = store.get('research_policy',mode)
        timezone_name = policy['timezone'] if policy else 'Asia/Shanghai'
        period = at.astimezone(zone(timezone_name)).strftime('%G-W%V') if mode == 'weekly' else p['task_id']
        ident = digest([mode,period])
        old = store.get('research_round',ident)
        if old:
            if old['question_ids'] != p['question_ids'] or (mode == 'deep' and old['budget'] != p['budget']):
                raise Conflict('round already exists with another scope')
            return {'round_id':ident,'budget':old['budget'],'status':old['status']}
        budget = p['budget'] if mode == 'deep' else (policy['budget'] if policy else DEFAULTS[mode])
        ids = p['question_ids']
        if len(ids) > budget['questions'] or len(set(ids)) != len(ids):
            raise ValidationError('invalid round question count')
        versions = {}
        for key in ids:
            question = store.get('research_question',key)
            if not question or question['status'] not in ('open','deferred'):
                raise ValidationError('round requires pending questions')
            versions[key] = question['version']
        body = dict(id=ident,mode=mode,period=period,question_ids=ids,question_versions=versions,
            budget=budget,policy_version=policy['version'] if policy else 0,status='open',
            started_at=engine.meta['at'],timezone=timezone_name,requests={})
        store.put('research_round',engine._stamp(body,1),current=False)
        return {'round_id':ident,'budget':budget,'status':'open'}
    body = store.get('research_round',p['round_id'])
    if not body:
        raise ValidationError('unknown research round')
    requests = body['requests']
    if action == 'reserve_research_request':
        budget = body['budget']
        if body['status'] != 'open' or (at - timestamp(body['started_at'])).total_seconds() >= budget['seconds']:
            raise Conflict('round closed, stopped or expired')
        if p['question_id'] not in body['question_ids']:
            raise ValidationError('question outside round')
        if p['operation'] == 'crossref' and not adapter:
            raise ValidationError('Crossref reservations require start_research')
        question = store.get('research_question',p['question_id'],body['question_versions'][p['question_id']])
        if not adapter and p['public_query'] != ' '.join(question['public_terms']):
            raise ValidationError('host query must match the pinned approved public terms')
        if re.search(r'@|https?://|\b\d{4}-\d\d-\d\d\b',p['public_query']):
            raise ValidationError('public query contains an identifier')
        if len(requests) >= budget['requests']:
            raise Conflict('round request budget exhausted')
        for metric,cap in [('bytes','byte_limit'),('tokens','token_limit')]:
            used = 0
            for request in requests.values():
                receipt = request.get('receipt')
                cost = receipt[metric+'_used'] if receipt else request[cap]
                if receipt and metric == 'bytes':
                    cost = max(cost,len(receipt['result'].encode('utf-8')))
                used += cost
            if used+p[cap] > budget[metric]:
                raise Conflict('round '+metric+' budget exhausted')
        rid = engine.meta['request_id']
        requests[rid] = dict(p,reserved_at=engine.meta['at'])
        result = {'reservation_id':rid,'round_id':body['id']}
    elif action == 'complete_research_request':
        req = requests.get(p['reservation_id'])
        if not req or 'receipt' in req:
            raise Conflict('unknown or completed reservation')
        if req['operation'] == 'crossref' and not adapter:
            raise Conflict('Crossref receipts require complete_research')
        if len(p['result'].encode('utf-8')) > req['byte_limit']:
            raise ValidationError('archived result exceeds reservation byte limit')
        for key in p['candidate_keys']:
            engine.inspect_reference(key)
        req['receipt'] = dict(p,recorded_at=engine.meta['at'])
        exhausted = p['outcome'] == 'budget_exhausted' or (at-timestamp(body['started_at'])).total_seconds() >= body['budget']['seconds']
        if body['status'] == 'open' and (exhausted or any(p[metric] is None or p[metric] > req[cap]
                for metric,cap in [('bytes_used','byte_limit'),('tokens_used','token_limit')])):
            body['status'] = 'stopped'
        result = {'reservation_id':p['reservation_id'],'status':body['status']}
    else:
        if body['status'] == 'closed':
            raise Conflict('round already closed')
        body.update(status='closed',close_reason=p['reason'])
        result = {'round_id':body['id'],'status':'closed'}
    store.put('research_round',engine._stamp(body,body['version']+1),current=False)
    return result


def audit(store, body):
    previous = store.get('research_round',body['id'],body['version']-1)
    if body['version'] > 1 and not previous:
        raise Conflict('research round missing predecessor')
    fixed = ('mode','period','question_ids','question_versions','budget','policy_version','started_at','timezone')
    if previous and any(previous[k] != body[k] for k in fixed):
        raise Conflict('research round scope or budget changed')
    if body['id'] != digest([body['mode'],body['period']]):
        raise Conflict('research round identity mismatch')
    if set(body['question_ids']) != set(body['question_versions']):
        raise Conflict('research round question scope mismatch')
    for ident,version in body['question_versions'].items():
        if not store.get('research_question',ident,version):
            raise Conflict('research round missing question version')
    if body['policy_version']:
        policy = store.get('research_policy',body['mode'],body['policy_version'])
        if not policy or policy['budget'] != body['budget'] or policy['timezone'] != body['timezone']:
            raise Conflict('research round policy mismatch')
    if len(body['requests']) > body['budget']['requests'] or len(body['question_ids']) > body['budget']['questions']:
        raise Conflict('research round exceeds budget')
    for ident,request in body['requests'].items():
        validate(ident,ID)
        validate({k:v for k,v in request.items() if k not in ('receipt','reserved_at')},ACTIONS['reserve_research_request'])
        validate(request['reserved_at'],TIME)
        if request['round_id'] != body['id'] or request['question_id'] not in body['question_versions']:
            raise Conflict('research reservation scope mismatch')
        if 'receipt' in request:
            receipt = request['receipt']
            validate({k:v for k,v in receipt.items() if k != 'recorded_at'},ACTIONS['complete_research_request'])
            validate(receipt['recorded_at'],TIME)
            if receipt['round_id'] != body['id'] or receipt['reservation_id'] != ident:
                raise Conflict('research receipt identity mismatch')
    if previous:
        for ident,old in previous['requests'].items():
            new = body['requests'].get(ident,{})
            if any(new.get(k) != v for k,v in old.items()):
                raise Conflict('historical research reservation changed')
