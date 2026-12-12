"""Parse bounded public reads and request applications. Never execute recorded code."""
import json
import re
import base64
import hashlib
from pathlib import Path


def unique_object(pairs):
    result={}
    for key,value in pairs:
        if key in result: raise ValueError('duplicate tool argument')
        result[key]=value
    return result


def literal_json(text):
    return json.loads(text,object_pairs_hook=unique_object,
                      parse_constant=lambda value: (_ for _ in ()).throw(ValueError('non-finite JSON')))


def validate_shell_path(path):
    if any(char in path for char in '\u2018\u2019\u201a\u201b\u201c\u201d\u201e\u201f'):
        raise ValueError('shell smart quotes are not supported in frozen paths')


def read_command(path):
    validate_shell_path(path)
    return "Get-Content -Raw -Encoding UTF8 -LiteralPath '"+path.replace("'","''")+"'"


def normalize_newlines(text):
    return text.replace('\r\n','\n')


def request_creation(command,workspace):
    if not isinstance(command,str): return None
    if command.startswith('[System.IO.File]::WriteAllText('):
        match=re.fullmatch(r"\[System.IO.File\]::WriteAllText\('((?:[^']|'')*)','((?:[^']|'')*)',\[System.Text.UTF8Encoding\]::new\(\$false\)\)",command)
        if not match: raise ValueError('request creation must be one complete literal call')
        literal=match[2].replace("''","'")
        validate_shell_path(literal)
        content=literal.encode('utf-8')
    elif command.startswith('[System.IO.File]::WriteAllBytes('):
        match=re.fullmatch(r"\[System.IO.File\]::WriteAllBytes\('((?:[^']|'')*)',\[System.Convert\]::FromBase64String\('([A-Za-z0-9+/=]*)'\)\)",command)
        if not match: raise ValueError('request creation must be one complete literal call')
        content=base64.b64decode(match[2],validate=True)
    else: return None
    if not match: raise ValueError('request creation must be one complete literal call')
    path=match[1].replace("''","'")
    validate_shell_path(path)
    name=Path(path).name
    if not re.fullmatch(r'request-[A-Za-z0-9_-]{1,80}\.json',name) or path!=str(Path(workspace)/name):
        raise ValueError('request path must be a role-local JSON file')
    if not content or len(content)>2_000_000: raise ValueError('request envelope exceeds public command byte bound')
    envelope=literal_json(content.decode('utf-8-sig'))
    if not isinstance(envelope,dict): raise ValueError('request envelope must be a JSON object')
    return dict(path=path,sha256=hashlib.sha256(content).hexdigest(),envelope=envelope)


def coach_argv(command,role_input,policy,authored=None):
    if not isinstance(command,str) or not command.startswith('& ') or 'python' not in policy:
        raise ValueError('command is not a frozen public read')
    argv=[]; cursor=2
    while cursor<len(command):
        match=re.match(r"'((?:[^']|'')*)'",command[cursor:])
        if not match: raise ValueError('coach arguments must be single-quoted literals')
        value=match[1].replace("''","'")
        validate_shell_path(value)
        if any(ord(char)<32 for char in value): raise ValueError('control characters in coach argument')
        argv.append(value); cursor+=len(match[0])
        if cursor==len(command): break
        if command[cursor]!=' ' or cursor+1==len(command): raise ValueError('unaccounted shell expression')
        cursor+=1
    prefix=[policy['python']['path'],'-E','-S','-B','-X','utf8',policy['coach']['path'],
            '--workspace',role_input['packet']['athlete_workspace']]
    if argv[:len(prefix)]!=prefix:
        raise ValueError('coach runtime, workspace or command is not permitted')
    tail=argv[len(prefix):]
    if len(tail)==2 and tail[0] in ('reference','effective-record') and tail[1]: return argv
    if len(tail)==5 and tail[0]=='read-object' and tail[3]=='--version':
        if not tail[1] or not tail[2] or not tail[4].isascii() or not tail[4].isdigit() or int(tail[4])<1:
            raise ValueError('object read requires an explicit positive version and identity')
        return argv
    if len(tail)==5 and tail[0]=='summarize-training' and set(tail[1::2])=={'--start','--end'}:
        if not all(tail[2::2]): raise ValueError('summary requires an explicit time window')
        return argv
    if len(tail)==2 and tail[0]=='apply':
        if tail[1] not in (authored or {}): raise ValueError('apply request was not authored earlier in this trace')
        return argv
    if tail in (['audit'],['repair']): return argv
    if not tail or tail[0] not in ('context','records'): raise ValueError('coach read command is not supported')
    allowed=({'--task','--session','--as-of','--max-bytes','--from-date','--to-date'} if tail[0]=='context'
             else {'--from-date','--to-date','--limit'})
    options={}
    if len(tail)%2!=1: raise ValueError('context requires complete option/value pairs')
    for index in range(1,len(tail),2):
        key,value=tail[index:index+2]
        if key not in allowed or key in options or not value: raise ValueError('unsupported or repeated context option')
        options[key]=value
    if tail[0]=='records':
        if not {'--from-date','--to-date'}<=options.keys(): raise ValueError('record date window required')
        if '--limit' in options and (not options['--limit'].isdigit() or not 0<int(options['--limit'])<=1000):
            raise ValueError('record limit exceeds supported bound')
        return argv
    if options.get('--task') not in ('daily','session','weekly','strategic','reference'):
        raise ValueError('explicit bounded context task required')
    if '--max-bytes' in options and (not options['--max-bytes'].isdigit() or not 0<int(options['--max-bytes'])<=1_000_000):
        raise ValueError('context output budget exceeds supported bound')
    return argv


def inspect_tools(role_input,trace,files):
    policy=role_input['packet'].get('tool_policy') if role_input['role']=='host' else None
    accepted=set(); reads=[]; operations=[]; commands=[]; findings=[]; authored={}; writes=[]
    for item in trace:
        try:
            if not policy: raise ValueError('role has no frozen read policy')
            call=item['call']; result=item['result']
            if not call or not result or call.get('type')!='custom_tool_call' or call.get('name')!='exec':
                raise ValueError('unsupported tool form')
            source=call.get('input')
            match=re.fullmatch(r'\s*text\(await tools\.exec_command\((\{[\s\S]*\})\)\);\s*',source or '')
            if not match: raise ValueError('tool wrapper is not a single literal call')
            args=literal_json(match[1])
            required={'cmd','login','workdir','shell'}
            if not isinstance(args,dict) or not required<=args.keys() or args.keys()-required-{'max_output_tokens'}:
                raise ValueError('unrecognized execution parameters')
            if args['login'] is not False or args['workdir']!=role_input['workspace'] or args['shell']!=policy['shell']['path']:
                raise ValueError('execution environment differs from reservation')
            if 'max_output_tokens' in args and (type(args['max_output_tokens']) is not int or args['max_output_tokens']<=0):
                raise ValueError('invalid output bound')
            allowed={read_command(binding['path']):binding['path'] for binding in policy['read_files']}
            creation=request_creation(args['cmd'],role_input['workspace'])
            if creation and ('python' not in policy or creation['path'] in authored):
                raise ValueError('request creation requires a public coach binding and cannot overwrite')
            path=allowed.get(args['cmd'])
            argv=coach_argv(args['cmd'],role_input,policy,authored) if path is None and creation is None else None
            # UTF-8 BOM is a decoder marker; CRLF transport normalization is exact.
            expected=normalize_newlines(files[path].decode('utf-8-sig'))+'\n' if path is not None else None
            output=result.get('output')
            if not isinstance(output,list) or len(output)!=2 or any(
                    not isinstance(block,dict) or set(block)!={'type','text'} or block['type']!='input_text'
                    or not isinstance(block['text'],str) for block in output):
                raise ValueError('unverifiable wrapper result')
            if not re.fullmatch(r'Script completed\nWall time [0-9.]+ seconds\nOutput:\n',output[0]['text']):
                raise ValueError('wrapper incomplete or contains unaccounted output')
            inner=literal_json(output[1]['text'])
            if not isinstance(inner,dict) or inner.keys()-{'chunk_id','wall_time_seconds','exit_code','original_token_count','output'}:
                raise ValueError('unknown, running or truncated execution result')
            if (type(inner.get('exit_code')) is not int or inner['exit_code'] not in (0,2)
                    or not isinstance(inner.get('output'),str) or inner['exit_code']!=0 and argv is None):
                raise ValueError('tool did not finish with a supported public result')
            if creation is not None:
                expected=''
                if inner['output']!='': raise ValueError('request creation returned unexpected output')
                authored[creation['path']]=creation
            elif argv is not None:
                expected=normalize_newlines(inner['output'])
                parsed=literal_json(expected)
                if not isinstance(parsed,(dict,list)): raise ValueError('coach result is not complete structured JSON')
                if inner['exit_code']==2 and (not isinstance(parsed,dict) or not isinstance(parsed.get('error'),str)
                        or not parsed['error']): raise ValueError('rejected command requires a complete public diagnostic')
                # Provider output combines streams; preserve it rather than inventing separation.
                operations.append(dict(argv=argv,exit_code=inner['exit_code'],stdout=expected,stderr=''))
                if argv[-2]=='apply' and inner['exit_code']==0:
                    writes.append(dict(request=authored[argv[-1]],result=literal_json(expected)))
            elif normalize_newlines(inner['output'])!=expected:
                raise ValueError('read result differs from complete frozen text')
            accepted.add(item['call_id'])
            if path is not None: reads.append(path)
            commands.append(dict(command=args['cmd'],output=expected,exit_code=inner['exit_code'],call_id=item['call_id'],
                                 call_position=item['call_position'],result_position=item['result_position']))
        except (ValueError,TypeError,KeyError,RecursionError,UnicodeError) as exc:
            findings.append('tool access unverified: '+str(exc)[:160])
    return dict(accepted=accepted,reads=reads,operations=operations,commands=commands,findings=findings,
                created_requests=list(authored.values()),writes=writes)
