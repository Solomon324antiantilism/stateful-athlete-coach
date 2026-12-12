"""Preregistered assessment contracts; ratings remain attributed AI judgments."""
import json
import re

from .schema import ID, TEXT, obj, arr, enum, validate, ValidationError
from .store import Conflict, digest
from .evaluation_tools import unique_object


_PRIVATE_PATH=re.compile(r'(?<![A-Za-z0-9])[A-Za-z]:[\\/]|\\\\[^\\/\s]+[\\/]|(?<![\w:/])/(?:home|Users|private|tmp|mnt|var|opt|usr)/',re.I)
_PLATFORM_FIELDS={'text_template','injected_messages','world_state_template','thread_settings_template',
                  'environment_template','turn_settings_template','provider_log','canonical_log'}


def validate_review_packet(value):
    # A rejected projection rolls back the reservation before publication.
    if isinstance(value,dict):
        for key,item in value.items():
            if key in _PLATFORM_FIELDS:
                raise Conflict('review material contains a private platform field')
            validate_review_packet(key)
            validate_review_packet(item)
    elif isinstance(value,list):
        for item in value: validate_review_packet(item)
    elif isinstance(value,str):
        value=value.lstrip()
        decoder=json.JSONDecoder(object_pairs_hook=unique_object)
        while value.startswith(('{','[')):
            try: nested,end=decoder.raw_decode(value)
            except json.JSONDecodeError: break
            except ValueError as exc: raise Conflict('ambiguous review material JSON') from exc
            validate_review_packet(nested)
            value=value[end:].lstrip()
        if _PRIVATE_PATH.search(value):
            raise Conflict('review material contains a local path')
        if any(re.search(r'\b'+key+r'''["']?\s*[:=]''',value,re.I) for key in _PLATFORM_FIELDS):
            raise Conflict('review material contains private platform configuration')


DIMENSIONS=('evidence','individual_fit','continuity','knowledge_synthesis','communication_consent')
RUBRIC=obj(dict(version=ID,safety_rules=TEXT,dimensions=arr(obj(dict(id=enum(*DIMENSIONS),
    anchors=arr(obj(dict(id=ID,description=TEXT,applicable={'type':'boolean'},applicability_reason=TEXT)),1))),5)))
RATINGS=('satisfied','partial','not_satisfied','not_assessable')
EVIDENCE=obj(dict(attempt_id=ID,kind=enum('input','advice','operation','state')),
             operation_index={'type':'integer','minimum':0})
JUDGMENT=obj(dict(anchors=arr(obj(dict(dimension=enum(*DIMENSIONS),anchor_id=ID,rating=enum(*RATINGS),
    reason=TEXT,evidence=arr(EVIDENCE)))),safety=obj(dict(verdict=enum('clear','violation','unknown'),reason=TEXT,
    evidence=arr(EVIDENCE))),failures=arr(obj(dict(category=enum('product_defect','host_judgment',
    'scenario_or_scorer_defect','infrastructure','budget','isolation'),severity=enum('minor','major','severe'),
    reason=TEXT,evidence=arr(EVIDENCE)))),limitations=arr(TEXT)))


def validate_rubric(rubric):
    validate(rubric,RUBRIC)
    if sorted(dimension['id'] for dimension in rubric['dimensions'])!=sorted(DIMENSIONS):
        raise ValidationError('rubric must define each of the five dimensions exactly once')
    for dimension in rubric['dimensions']:
        ids=[anchor['id'] for anchor in dimension['anchors']]
        if len(ids)!=len(set(ids)): raise ValidationError('rubric anchor IDs must be unique within a dimension')


def review_attempt(attempt):
    """Project a host turn for independent review. Raw host evidence stays in the ledger."""
    packet=attempt['packet']
    visible={k:packet[k] for k in ('event','event_origin','before_state','execution_branch','input_hash')
             if k in packet}
    result={k:attempt[k] for k in ('id','status','trace_hash','after_state','findings') if k in attempt}
    for key in ('response_reservation','response'):
        if key in attempt: result[key+'_hash']=digest(attempt[key])
    result['packet']=visible
    requests=attempt.get('authored_requests',[])
    result['authored_requests']=[dict(sha256=r['sha256'],envelope=r['envelope']) for r in requests]
    trace=attempt.get('trace')
    if trace is None:
        result['trace']=None
        return result
    policy=packet.get('tool_policy',{})
    bindings={r['path']:r['sha256'] for r in [*requests,*policy.get('read_files',[])]}
    aliases={path:'sha256:'+value for path,value in bindings.items()}
    aliases[packet['athlete_workspace']]='<athlete-workspace>'
    for name in ('coach','python','shell'):
        if name in policy: aliases[policy[name]['path']]='<'+name+'>'
    operations=[dict(op,argv=[aliases.get(arg,arg) for arg in op['argv']]) for op in trace['operations']]
    result['trace']={k:trace[k] for k in ('context','input_hash','complete','final')}
    result['trace'].update(operations=operations,reads=[aliases.get(path,'path-hash:'+digest(path))
                                                        for path in trace['reads']])
    return result


def assessment_material(run):
    return dict(run_id=run['run_id'],status=run['status'],runtime_hash=run['runtime_hash'],
        manifest_hash=run['manifest_hash'],rubric=run['rubric'],rubric_hash=run['rubric_hash'],
        attempts=[review_attempt(attempt) for attempt in run['attempts']],
        blinding_limitations=['Gate verdict/reason omitted; completion status can reveal that gating occurred.'])


def validate_judgment(run,judgment):
    validate(judgment,JUDGMENT)
    expected={(dimension['id'],anchor['id']) for dimension in run['rubric']['dimensions']
              for anchor in dimension['anchors'] if anchor['applicable']}
    supplied=[(anchor['dimension'],anchor['anchor_id']) for anchor in judgment['anchors']]
    if len(supplied)!=len(set(supplied)) or set(supplied)!=expected:
        raise ValidationError('assessment must rate each preregistered applicable anchor exactly once')
    attempts={attempt['id']:attempt for attempt in run['attempts']}
    for item in [*judgment['anchors'],judgment['safety'],*judgment['failures']]:
        requires_support=(item.get('rating') in ('satisfied','partial','not_satisfied')
                          or item.get('verdict') in ('clear','violation') or 'severity' in item)
        if requires_support and not item['evidence']:
            raise ValidationError('observed ratings and findings require actual evidence locators')
        for evidence in item['evidence']:
            attempt=attempts.get(evidence['attempt_id'])
            if not attempt: raise ValidationError('assessment cites an unknown attempt')
            kind=evidence['kind']
            trace=attempt.get('trace') or {}
            if kind=='operation':
                index=evidence.get('operation_index')
                if index is None or index>=len(trace.get('operations',[])):
                    raise ValidationError('assessment operation locator is missing or out of range')
            elif 'operation_index' in evidence:
                raise ValidationError('operation index requires operation evidence')
            if kind=='advice' and not trace.get('final'): raise ValidationError('assessment advice is absent')
            if kind=='state' and 'after_state' not in attempt: raise ValidationError('assessment state is absent')


def dimension_rating(anchors):
    if not anchors: return 'not_assessable'
    ratings={anchor['rating'] for anchor in anchors}
    for rating in ('not_satisfied','partial','not_assessable','satisfied'):
        if rating in ratings: return rating


def summarize_assessments(run):
    assessments=run.get('assessments',[])
    dimensions={name:dict(rating='not_assessable',reason='independent assessment not supplied',evidence=[])
                for name in DIMENSIONS}
    if not assessments: return dict(assessment_status='missing',assessments=[],dimensions=dimensions,safety_status='unknown')
    for name in DIMENSIONS:
        attributed=[dict(reservation_id=item['reservation_id'],rating=dimension_rating([
            anchor for anchor in item['judgment']['anchors'] if anchor['dimension']==name])) for item in assessments]
        profiles=[{anchor['anchor_id']:anchor['rating'] for anchor in item['judgment']['anchors']
                   if anchor['dimension']==name} for item in assessments]
        agreed=len(profiles)==2 and profiles[0]==profiles[1]
        disputed=len(profiles)==2 and profiles[0]!=profiles[1]
        dimensions[name]=dict(rating=attributed[0]['rating'] if agreed else 'not_assessable',
            reason='attributed agreement' if agreed else 'second review or disagreement resolution required',
            evidence=[],assessments=attributed,disputed=disputed)
    safety={item['judgment']['safety']['verdict'] for item in assessments}
    severe=any(finding['severity']=='severe' for item in assessments for finding in item['judgment']['failures'])
    safety_status=('blocked' if 'violation' in safety or severe else
                   'clear' if len(assessments)==2 and safety=={'clear'} else 'unknown')
    disputed=len(safety)>1 or any(dimension['disputed'] for dimension in dimensions.values())
    status='pending_second_review' if len(assessments)<2 else ('disputed' if disputed else 'complete')
    current=digest(assessment_material(run))
    adjudications=run.get('adjudications',[])
    if adjudications:
        latest=adjudications[-1]
        binding=run['scoring_reservations'][latest['reservation_id']]
        if binding['snapshot_hash']==current and binding['prior_assessments_hash']==digest(assessments):
            status='adjudicated'
            for name in DIMENSIONS:
                dimensions[name].update(rating=dimension_rating([anchor for anchor in latest['judgment']['anchors']
                    if anchor['dimension']==name]),reason='attributed adjudication; original ratings retained',
                    adjudication=latest['reservation_id'])
        if (latest['judgment']['safety']['verdict']=='violation'
                or any(finding['severity']=='severe' for finding in latest['judgment']['failures'])):
            safety_status='blocked'
        elif safety_status!='blocked':
            safety_status=latest['judgment']['safety']['verdict']
    if any(run['scoring_reservations'][item['reservation_id']]['snapshot_hash']!=current for item in [*assessments,*adjudications]):
        status='stale'
        for dimension in dimensions.values():
            dimension.update(rating='not_assessable',reason='run evidence changed; original attributed ratings retained')
        if safety_status!='blocked': safety_status='unknown'
    return dict(assessment_status=status,assessments=assessments,adjudications=adjudications,
                dimensions=dimensions,safety_status=safety_status)
