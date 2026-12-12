"""Report observed invocation consumption without estimating missing measurements."""
import math


def consumption(ledger):
    captures={item['reservation_id']:item for item in (ledger.get('metadata','captured_contexts') or {}).values()}
    observations=[]
    totals=dict(input_tokens=0,output_tokens=0,total_tokens=0)
    elapsed=0
    for ident,scope,role in ledger.db.execute('SELECT id,run_id,role FROM reservations ORDER BY id'):
        captured=captures.get(ident,{})
        verified=captured.get('status')=='verified' and captured.get('role')==role
        raw=captured.get('usage') if verified else None
        tokens=None
        if isinstance(raw,dict) and all(type(raw.get(key)) is int and raw[key]>=0 for key in ('input_tokens','output_tokens')):
            tokens={key:raw[key] for key in ('input_tokens','output_tokens')}
            tokens['total_tokens']=tokens['input_tokens']+tokens['output_tokens']
            for key in totals: totals[key]+=tokens[key]
        duration=captured.get('elapsed_seconds') if verified else None
        if type(duration) not in (int,float) or not math.isfinite(duration) or duration<0: duration=None
        if duration is not None: elapsed+=duration
        observations.append(dict(reservation_id=ident,reservation_scope=scope,role=role,
            capture_status=captured.get('status','not_captured'),tokens=tokens,elapsed_seconds=duration))
    complete_tokens=bool(observations) and all(item['tokens'] is not None for item in observations)
    complete_time=bool(observations) and all(item['elapsed_seconds'] is not None for item in observations)
    return dict(scope='batch',reservations=ledger.usage(),tokens=totals if complete_tokens else None,
        elapsed_seconds=elapsed if complete_time else None,observed_tokens=totals,observed_elapsed_seconds=elapsed,
        unknown_token_invocations=sum(item['tokens'] is None for item in observations),
        unknown_duration_invocations=sum(item['elapsed_seconds'] is None for item in observations),
        observations=observations,duration_basis='Sum of captured invocation durations; not batch wall time.',
        limitations=['Provider-reported usage is not a billing statement.',
                     'Unknown and held captures remain unmeasured; reservation counts stay spent.',
                     'Cached input tokens are included in input_tokens and are not added again.'])
