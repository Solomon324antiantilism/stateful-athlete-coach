"""Inspect complete local provider records against a frozen platform/input baseline.

This is provenance consistency, not same-account tamper-proof authentication.
Unknown inputs/tools fail closed; supported operations are checked in evaluation_tools.
"""
import hashlib
import json
import re
from datetime import datetime, timezone

from .schema import ValidationError, timestamp
from .evaluation_tools import inspect_tools, normalize_newlines, literal_json


REASONING_CONTRACT='visible-v2-reasoning-177'
VISIBLE_CONTRACTS=('visible-v2',REASONING_CONTRACT)


def sha(text):
    return hashlib.sha256(text.encode('utf-8')).hexdigest()


def provider_time(value):
    if type(value) in (int,float):
        try:
            return datetime.fromtimestamp(value,timezone.utc)
        except (ValueError,OverflowError,OSError) as exc:
            raise ValidationError('invalid provider epoch timestamp') from exc
    return timestamp(value)


def platform_template(platform,key,workspace,default):
    if key not in platform: return default
    try:
        value=json.loads(platform[key].replace('{workspace}',json.dumps(workspace,ensure_ascii=False)[1:-1]))
    except RecursionError as exc:
        raise ValidationError('platform template exceeds supported nesting depth') from exc
    if not isinstance(value,dict): raise ValidationError('platform template must encode an object')
    return value


def validate_platform(platform):
    if platform.get('capture_contract')==REASONING_CONTRACT and platform['cli_version']!='0.177.1':
        raise ValidationError('reasoning contract requires CLI 0.177.1')
    world=platform_template(platform,'world_state_template','reviewed-workspace',{'agents_md':{}})
    settings=platform_template(platform,'turn_settings_template','reviewed-workspace',{'model':platform['model']})
    if world.get('agents_md')!={} or settings.get('model')!=platform['model'] or settings.get('summary') not in (None,'none'):
        raise ValidationError('platform baseline cannot authorize project instructions, prior summaries or another model')
    if 'thread_settings_template' in platform:
        applied=platform_template(platform,'thread_settings_template','reviewed-workspace',{})
        if applied.get('cwd')!='reviewed-workspace' or applied.get('model')!=platform['model']:
            raise ValidationError('applied settings must bind workspace and model')
        if any(applied[key]!=settings[key] for key in applied.keys()&settings.keys()):
            raise ValidationError('platform turn and applied settings contradict each other')


    if platform.get('capture_contract') in VISIBLE_CONTRACTS:
        templates=[m.get('text_template') for m in platform['injected_messages']]
        if any(not isinstance(t,str) or sha(t)!=m['sha256'] for t,m in zip(templates,platform['injected_messages'])):
            raise ValidationError('visible-v2 requires complete hash-bound message templates')
        text=''.join(templates)
        blocks=[match.group(1) for template in templates for match in re.finditer(
            r'<permissions instructions>(.*?)</permissions instructions>',template,re.DOTALL)]
        if (text.count('<permissions instructions>')!=1 or text.count('</permissions instructions>')!=1
                or len(blocks)!=1 or not blocks[0].strip()):
            raise ValidationError('visible-v2 requires one complete permission message')
        if 'thread_settings_template' not in platform or not all(key in settings for key in ('approval_policy','permission_profile','sandbox_policy')):
            raise ValidationError('visible-v2 requires complete turn and applied permission settings')
        if not all(key in applied for key in ('approval_policy','permission_profile')):
            raise ValidationError('visible-v2 applied permission settings are incomplete')
        profile=settings['permission_profile']
        if (not isinstance(profile,dict) or profile.get('type')!='managed'
                or not isinstance(profile.get('file_system'),dict) or profile['file_system'].get('type')!='restricted'
                or profile.get('network')!='restricted' or not isinstance(settings['sandbox_policy'],dict)
                or settings['sandbox_policy'].get('type') not in ('read-only','workspace-write')):
            raise ValidationError('visible-v2 requires restricted permission settings')
        if not complete_permission_settings(settings):
            raise ValidationError('visible-v2 permission structures are incomplete')
        permissions=world.get('permissions')
        if not isinstance(permissions,dict) or not opaque_permission_digest(permissions.get('instructions')):
            raise ValidationError('visible-v2 requires retained opaque permission digest')
    elif any('text_template' in m for m in platform['injected_messages']):
        raise ValidationError('message templates require visible-v2')



def complete_permission_settings(settings):
    if settings.get('approval_policy') not in ('never','on-request','on-failure','untrusted'): return False
    entries=settings['permission_profile']['file_system'].get('entries')
    if not isinstance(entries,list) or not entries: return False
    for entry in entries:
        if not isinstance(entry,dict) or entry.get('access') not in ('read','write','none'): return False
        path=entry.get('path')
        if not isinstance(path,dict): return False
        if path.get('type')=='path':
            if ('path' in path)==('value' in path): return False
            location=path.get('path',path.get('value'))
            if not isinstance(location,str) or not location: return False
        elif path.get('type')=='special':
            if not isinstance(path.get('value'),dict) or not isinstance(path['value'].get('kind'),str): return False
        else: return False
    policy=settings['sandbox_policy']
    if policy['type']=='workspace-write':
        return all(type(policy.get(key)) is bool for key in ('network_access','exclude_tmpdir_env_var','exclude_slash_tmp'))
    return True


def permission_digest(state):
    permissions=state.get('permissions')
    return permissions.get('instructions') if isinstance(permissions,dict) else None


def opaque_permission_digest(value):
    return isinstance(value,str) and re.fullmatch(r'[0-9a-f]{40}',value) is not None


def matches_world(platform,actual,expected):
    if platform.get('capture_contract') not in VISIBLE_CONTRACTS: return actual==expected
    permissions=actual.get('permissions')
    if not isinstance(permissions,dict) or not opaque_permission_digest(permissions.get('instructions')):
        return False
    # Only this derived digest is audit-only; all remaining fields still compare exactly.
    normalized=dict(actual,permissions=dict(permissions,instructions=expected['permissions']['instructions']))
    return normalized==expected


def collect_tool_trace(records):
    """Retain attempted calls, including malformed pairs; pairing is not access approval."""
    trace=[]; pending={}; seen=set(); findings=[]
    calls={'function_call':'function_call_output','custom_tool_call':'custom_tool_call_output'}
    for position,row in enumerate(records):
        if row.get('type')!='response_item': continue
        payload=row['payload']; kind=payload.get('type')
        if kind not in (*calls,*calls.values()): continue
        ident=payload.get('call_id')
        valid=isinstance(ident,str) and bool(ident.strip())
        if kind in calls:
            item=dict(call_id=ident,call=payload,result=None,call_position=position,result_position=None)
            trace.append(item)
            if not valid or ident in seen:
                findings.append('tool call identity missing or reused')
            else:
                seen.add(ident); pending[ident]=item
        else:
            item=pending.pop(ident,None) if valid else None
            if item is None:
                trace.append(dict(call_id=ident,call=None,result=payload,call_position=None,result_position=position))
                findings.append('tool result has no unique preceding call')
            else:
                item.update(result=payload,result_position=position)
                if calls[item['call']['type']]!=kind: findings.append('tool result type differs from call')
    if any(item['call'] is not None and item['result'] is None for item in trace):
        findings.append('tool call has no completed result')
    return trace,findings


def unsigned_64(value):
    return type(value) is int and 0<=value<2**64


def reasoning_envelope(row,kind):
    if row.get('type')!=kind or set(row)-{'timestamp','ordinal','type','payload','metadata'}:
        return False
    stamp=row.get('timestamp')
    if not isinstance(stamp,str) or not re.fullmatch(r'\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d\.\d{3}Z',stamp):
        return False
    try:
        timestamp(stamp)
    except ValidationError:
        return False
    if 'ordinal' in row and not unsigned_64(row['ordinal']): return False
    if 'metadata' not in row: return True
    meta=row['metadata']
    if kind!='response_item' or not isinstance(meta,dict): return False
    # CLI 0.177.1 emits this legacy Bool even for server items. Never coerce 0.
    if meta.get('client_authored',False) is not False: return False
    sequence_fields={'sampled_through_sequence','history_sequence'}
    return (not set(meta)-sequence_fields-{'client_authored'}
            and all(unsigned_64(meta[key]) for key in sequence_fields.intersection(meta)))


def reasoning_response(payload,ident,turn_id):
    extra='internal_chat_message_metadata_passthrough'
    if set(payload)-{'type','summary','id','encrypted_content',extra}: return False
    if (payload.get('type')!='reasoning' or payload.get('id')!=ident
            or payload.get('summary')!=[]): return False
    opaque=payload.get('encrypted_content')
    if not isinstance(opaque,str) or not re.fullmatch(r'[a-zA-Z0-9_+/=-]+',opaque): return False
    meta=payload.get(extra,{})
    if not isinstance(meta,dict) or set(meta)-{'turn_id','create_time'}: return False
    created=meta.get('create_time',0)
    return (meta.get('turn_id',turn_id)==turn_id and type(created) in (int,float)
            and 0<=created<2**63)


def other_item_ids(records,positions):
    paired=set(positions)
    for index,row in enumerate(records):
        if index in paired: continue
        payload=row['payload']
        for obj in (payload,payload.get('item')):
            if isinstance(obj,dict):
                for field in ('id','call_id'):
                    if isinstance(obj.get(field),str): yield obj[field]


def reasoning_pairs_valid(records,positions,context_id,*,turn_id,prompt_at,final_at,commands,window):
    """Only adjacent, empty-text completion/response pairs in the current work interval."""
    if len(positions)%2: return False
    seen=set(other_item_ids(records,positions))
    lower,upper=window
    previous_completed=lower
    previous_ordinal=-1
    previous_stamp=''
    for start,end in zip(positions[::2],positions[1::2]):
        if end!=start+1 or not prompt_at<start<end<final_at: return False
        if any(c['call_position']<start<c['result_position'] for c in commands): return False
        left,right=records[start],records[end]
        if not reasoning_envelope(left,'event_msg') or not reasoning_envelope(right,'response_item'):
            return False
        for row in (left,right):
            recorded=round(timestamp(row['timestamp']).timestamp()*1000)
            if row['timestamp']<previous_stamp or not lower<=recorded<=upper: return False
            previous_stamp=row['timestamp']
            if 'ordinal' in row:
                if row['ordinal']<=previous_ordinal: return False
                previous_ordinal=row['ordinal']
        event=left['payload']
        if (set(event)-{'type','thread_id','turn_id','item','completed_at_ms','started_at_ms'}
                or event.get('type')!='item_completed' or event.get('thread_id')!=context_id
                or event.get('turn_id')!=turn_id): return False
        completed=event.get('completed_at_ms')
        started=event.get('started_at_ms',previous_completed)
        if not unsigned_64(completed) or not unsigned_64(started) or not previous_completed<=started<=completed<=upper: return False
        if completed>round(timestamp(left['timestamp']).timestamp()*1000): return False
        previous_completed=completed
        item=event.get('item')
        if not isinstance(item,dict): return False
        ident=item.get('id')
        if (not isinstance(ident,str) or not re.fullmatch(r'[A-Za-z0-9_-]{1,256}',ident)
                or ident in seen or item!=dict(type='Reasoning',id=ident,summary_text=[],raw_content=[])):
            return False
        seen.add(ident)
        if not reasoning_response(right['payload'],ident,turn_id): return False
    return True


def inspect_capture(platform,role_input,context_id,provider,stdout,completion,tool_files=None):
    paired=platform.get('capture_contract')==REASONING_CONTRACT
    parse=literal_json if paired else json.loads
    try:
        records=[parse(line) for line in provider.decode('utf-8-sig').splitlines() if line.strip()]
        output=[parse(line) for line in stdout.decode('utf-8-sig').splitlines() if line.strip()]
        ended=parse(completion.decode('utf-8-sig'))
    except RecursionError as exc:
        raise ValidationError('provider JSON exceeds supported nesting depth') from exc
    except ValueError:
        if not paired: raise
        return dict(findings=['invalid or ambiguous capture JSON'],final=None,usage=None,tool_trace=[])
    reasoning_positions=[]
    findings=[]
    def require(condition,reason):
        if not condition: findings.append(reason)
    require(isinstance(ended,dict) and ended.get('exit_code')==0 and ended.get('timed_out') is False,'launcher did not complete successfully')
    if not records or any(not isinstance(row,dict) or not isinstance(row.get('payload'),dict) for row in records):
        raise ValidationError('provider records must be typed JSON objects')
    tool_trace,tool_findings=collect_tool_trace(records)
    findings.extend(tool_findings)
    scoped=inspect_tools(role_input,tool_trace,tool_files or {})
    findings.extend(scoped['findings'])
    meta=[r['payload'] for r in records if r.get('type')=='session_meta']
    require(len(meta)==1 and records[0].get('type')=='session_meta','exactly one initial session metadata record required')
    if not meta: return dict(findings=findings,final=None,usage=None,tool_trace=tool_trace)
    meta=meta[0]
    require(meta.get('id')==context_id and meta.get('source')=='exec' and not meta.get('forked_from_id'),'fresh exec session identity required')
    require(meta.get('cwd')==role_input['workspace'],'provider workspace mismatch')
    require(meta.get('cli_version')==platform['cli_version'],'provider CLI version differs from baseline')
    base=meta.get('base_instructions',{})
    require(isinstance(base,dict) and isinstance(base.get('text'),str) and sha(base['text'])==platform['base_instructions_hash'],
            'base instructions differ from reviewed platform baseline')
    expected_world=platform_template(platform,'world_state_template',role_input['workspace'],{'agents_md':{}})
    expected_settings=platform_template(platform,'turn_settings_template',role_input['workspace'],{'model':platform['model']})
    messages=[]; starts=[]; finishes=[]; turns=[]; tool_sets=[]; completed_items=[]; worlds=[]; message_positions=[]; applied_settings=[]
    for position,row in enumerate(records):
        kind=row.get('type'); payload=row['payload']
        if kind=='response_item':
            if payload.get('type')=='message':
                content=payload.get('content',[])
                if not isinstance(content,list) or any(not isinstance(c,dict) or c.get('type') not in ('input_text','output_text') or not isinstance(c.get('text'),str) for c in content):
                    findings.append('unverifiable message content'); continue
                messages.append((payload.get('role'),''.join(c['text'] for c in content),payload.get('phase')))
                message_positions.append(position)
            elif paired and payload.get('type')=='reasoning':
                reasoning_positions.append(position)
            elif payload.get('type')=='additional_tools':
                tool_sets.append(payload.get('tools'))
            elif payload.get('type') in ('custom_tool_call','custom_tool_call_output') and isinstance(payload.get('call_id'),str) and payload['call_id'] in scoped['accepted']:
                pass
            else: findings.append('tool or response item is not yet supported by this capture slice')
        elif kind=='world_state':
            worlds.append(payload)
            state=payload.get('state')
            if not isinstance(state,dict): raise ValidationError('provider environment state must be an object')
            require(payload.get('full') is True and state.get('agents_md')=={},'full environment without project AGENTS required')
            require(matches_world(platform,state,expected_world),'environment fields differ from the reviewed complete baseline')
        elif kind=='turn_context': turns.append(payload)
        elif kind=='event_msg':
            event=payload.get('type')
            if event=='task_started': starts.append(payload)
            elif event=='task_complete': finishes.append(payload)
            elif event=='thread_settings_applied': applied_settings.append((position,payload))
            elif event=='item_completed':
                item=payload.get('item')
                if paired and isinstance(item,dict) and item.get('type')=='Reasoning':
                    reasoning_positions.append(position)
                elif not isinstance(item,dict) or item.get('type') not in ('UserMessage','AgentMessage'):
                    findings.append('unsupported tool or hidden activity in provider completion event')
                else: completed_items.append(item)
            elif event not in ('token_count',):
                findings.append('unknown provider event')
        elif kind not in ('session_meta','token_usage_record'):
            findings.append('unknown provider record')
    require(len(tool_sets)==1 and sha(json.dumps(tool_sets[0],ensure_ascii=False,separators=(',',':'),sort_keys=True))==platform['additional_tools_hash'],
            'tool definitions differ from frozen baseline')
    require(len(worlds)==1,'one full environment state record required')
    require(len(applied_settings)==(1 if 'thread_settings_template' in platform else 0),
            'applied settings event is missing, duplicated or not preregistered')
    expected_applied=platform_template(platform,'thread_settings_template',role_input['workspace'],{})
    for position,applied in applied_settings:
        require(applied.get('thread_id')==context_id and applied.get('thread_settings')==expected_applied,
                'applied thread identity or complete settings differ from baseline')
    if 'model_provider_id' in expected_applied:
        require(meta.get('model_provider')==expected_applied['model_provider_id'],'provider identity differs from applied model settings')
    require(len(turns)==len(starts)==len(finishes)==1,'one complete turn required; continuation is not silently ignored')
    if len(turns)==len(starts)==len(finishes)==1:
        turn=turns[0]
        turn_id=turn.get('turn_id')
        require(isinstance(turn_id,str) and re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_-]{0,79}',turn_id) is not None
                and turn_id==starts[0].get('turn_id')==finishes[0].get('turn_id'),'completion turn identity missing or mismatched')
        require(all(item.get('root_turn_id')==turn_id for item in (turn,starts[0],finishes[0])),
                'fresh execution must retain its own root turn identity')
        require(turn.get('cwd')==role_input['workspace'] and turn.get('model')==platform['model'],'model or turn workspace differs from baseline')
        settings={key:value for key,value in turn.items() if key not in ('turn_id','root_turn_id','cwd')}
        require(settings==expected_settings,'observable turn settings differ from frozen platform')
        require(provider_time(starts[0].get('started_at'))>=timestamp(role_input['reserved_at']),'provider started before reservation')
        require(provider_time(finishes[0].get('completed_at'))>=provider_time(starts[0].get('started_at')),'completion predates start')
        require(records[-1].get('type')=='event_msg' and records[-1]['payload'].get('type')=='task_complete',
                'records continue beyond the captured completion')
    expected=[(m['role'],sha(m['text_template'].replace('{workspace}',role_input['workspace']))
               if platform.get('capture_contract') in VISIBLE_CONTRACTS else m['sha256'])
              for m in platform['injected_messages']]
    expected.extend([('user',sha(platform['environment_template'].replace('{workspace}',role_input['workspace']))),
                     ('user',sha(role_input['prompt']))])
    inputs=[(role,sha(text)) for role,text,phase in messages if role!='assistant']
    require(inputs==expected,'complete visible inputs differ from frozen platform and role prompt')
    require(len(messages)>=len(expected) and all(role!='assistant' for role,text,phase in messages[:len(expected)])
            and all(role=='assistant' for role,text,phase in messages[len(expected):]),
            'assistant history precedes current input or later input continues the session')
    answers=[text for role,text,phase in messages if role=='assistant' and phase=='final_answer']
    require(len(answers)==1,'one actual final assistant message required')
    final=answers[0] if len(answers)==1 else None
    audit={}
    if platform.get('capture_contract') in VISIBLE_CONTRACTS:
        audit['permission_instruction_digests']=[permission_digest(w['state']) for w in worlds]
    if len(turns)==len(starts)==len(finishes)==len(answers)==1 and len(message_positions)>=len(expected):
        start_at=next(i for i,row in enumerate(records) if row['payload'] is starts[0])
        turn_at=next(i for i,row in enumerate(records) if row['payload'] is turns[0])
        finish_at=next(i for i,row in enumerate(records) if row['payload'] is finishes[0])
        final_at=next(pos for pos,(role,text,phase) in zip(message_positions,messages) if role=='assistant' and phase=='final_answer')
        require(start_at<turn_at<message_positions[len(expected)-1]<final_at<finish_at,
                'provider start, context, current prompt, final and completion are out of order')
        require(all(turn_at<position<message_positions[len(expected)-1] for position,payload in applied_settings),
                'applied settings occur outside context-to-prompt initialization interval')
        previous_result=message_positions[len(expected)-1]
        if paired:
            # Integer task times have one-second precision, item times are milliseconds.
            finish=finishes[0]['completed_at']
            window=(round(provider_time(starts[0]['started_at']).timestamp()*1000),
                    round(provider_time(finish).timestamp()*1000)+(999 if type(finish) is int else 0))
            if reasoning_pairs_valid(records,reasoning_positions,context_id,turn_id=turn_id,
                                     prompt_at=previous_result,final_at=final_at,
                                     commands=scoped['commands'],window=window):
                audit['reasoning_pairs']=len(reasoning_positions)//2
            else:
                findings.append('unverified reasoning event pair')
        for command in scoped['commands']:
            require(previous_result<command['call_position']<command['result_position']<final_at,
                    'tool lifecycle is outside current work or overlaps another call')
            previous_result=command['result_position']
    for item in completed_items:
        content=item.get('content')
        if not isinstance(content,list) or any(not isinstance(part,dict) or not isinstance(part.get('text'),str) for part in content):
            findings.append('unverifiable completed message content'); continue
        text=''.join(part['text'] for part in content)
        require(text==(role_input['prompt'] if item['type']=='UserMessage' else final),
                'provider completion event contains unaccounted message text')
    if finishes: require(finishes[0].get('last_agent_message')==final,'completion does not bind actual final')
    require(all(isinstance(row,dict) for row in output),'invalid launcher output records')
    if any(not isinstance(row,dict) for row in output): raise ValidationError('invalid launcher output')
    warnings=[]; launcher_commands=[]
    for position,row in enumerate(output):
        if row.get('type') in ('thread.started','turn.started','turn.completed'): continue
        if row.get('type')=='item.completed' and isinstance(row.get('item'),dict) and row['item'].get('type')=='agent_message': continue
        if row.get('type')=='item.completed' and isinstance(row.get('item'),dict) and row['item'].get('type')=='command_execution':
            launcher_commands.append((position,row['item'])); continue
        if row.get('type')=='item.completed' and isinstance(row.get('item'),dict) and row['item'].get('type')=='error':
            message=row['item'].get('message')
            if isinstance(message,str) and sha(message) in platform.get('launcher_warnings',[]):
                warnings.append(position); continue
        findings.append('unaccounted launcher event; no tool activity may be omitted')
    sessions=[row.get('thread_id') for row in output if row.get('type')=='thread.started']
    output_finals=[row['item'].get('text') for row in output if row.get('type')=='item.completed' and isinstance(row.get('item'),dict) and row['item'].get('type')=='agent_message']
    completed=[row for row in output if row.get('type')=='turn.completed']
    started=[i for i,row in enumerate(output) if row.get('type')=='turn.started']
    require(len(launcher_commands)==len(scoped['commands']),'launcher tool count differs from canonical calls')
    command_ids=set()
    for (position,item),command in zip(launcher_commands,scoped['commands']):
        ident=item.get('id')
        require(isinstance(ident,str) and bool(ident) and ident not in command_ids,'launcher tool identity missing or reused')
        if isinstance(ident,str): command_ids.add(ident)
        require(set(item)=={'type','id','command','exit_code','aggregated_output'} and type(item.get('exit_code')) is int
                and item['exit_code']==command['exit_code'] and item.get('command')==command['command']
                and isinstance(item.get('aggregated_output'),str)
                and normalize_newlines(item['aggregated_output'])==command['output'],
                'launcher tool result differs from canonical complete read')
    require(sessions==[context_id] and output_finals==[final] and len(completed)==len(started)==1,'launcher and canonical lifecycle differ')
    if sessions==[context_id] and len(output_finals)==len(completed)==len(started)==1:
        thread_at=next(i for i,row in enumerate(output) if row.get('type')=='thread.started')
        final_at=next(i for i,row in enumerate(output) if row.get('type')=='item.completed' and isinstance(row.get('item'),dict) and row['item'].get('type')=='agent_message')
        completion_at=next(i for i,row in enumerate(output) if row.get('type')=='turn.completed')
        require(thread_at==0 and thread_at<started[0]<final_at<completion_at==len(output)-1,
                'launcher lifecycle is out of order or continues after completion')
        require(all(thread_at<position<started[0] for position in warnings),'startup warning occurred during or after model work')
        require(all(started[0]<position<final_at for position,item in launcher_commands),'launcher tool outside active work')
    elapsed=((provider_time(finishes[0].get('completed_at'))-provider_time(starts[0].get('started_at'))).total_seconds()
             if len(starts)==len(finishes)==1 else None)
    return dict(findings=findings,final=final,usage=completed[0].get('usage') if len(completed)==1 else None,
                elapsed_seconds=elapsed,
                platform_audit=audit,
                tool_trace=tool_trace,reads=scoped['reads'],operations=scoped['operations'],
                created_requests=scoped['created_requests'],writes=scoped['writes'])
