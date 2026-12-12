"""Task-specific reads with a byte-exact, fail-closed safety envelope."""
import copy
import json
from datetime import date, datetime, time, timedelta, timezone

from .execution import session_view
from .inputs import snapshot
from .schema import DAY, ValidationError, timestamp, validate
from .store import digest, dumps
from .validity import evaluate

TASKS = ('daily', 'session', 'weekly', 'strategic', 'reference')
OBJECT_KINDS = ('soul', 'data', 'model', 'plan', 'activity', 'reflection', 'model_change', 'model_confirmation')


class BudgetExceeded(ValidationError):
    def __init__(self, requested, required):
        self.requested = requested
        self.required = required
        super().__init__('required context exceeds byte budget')


def encode(value):
    """This is also the CLI wire encoding, including its single LF."""
    return (dumps(value) + '\n').encode('utf-8')


def measure(value):
    budget = value['budget']
    while True:
        size = len(encode(value))
        estimate = (size + 3) // 4
        if (budget['used_bytes'], budget['estimated_tokens']) == (size, estimate):
            return size
        budget.update(used_bytes=size, estimated_tokens=estimate)


def locator(kind, body):
    return dict(kind=kind, id=body['id'], version=body['version'], content_hash=digest(body)) if body else None


def read_object(engine, kind, ident, version):
    if kind not in OBJECT_KINDS:
        raise ValidationError('unsupported read-object kind')
    if type(version) is not int or version < 1:
        raise ValidationError('read-object requires a positive exact version')
    engine.store.check_projection()
    body = engine.store.get(kind, ident, version)
    if body is None:
        raise ValidationError('unknown object version')
    result = dict(locator=locator(kind, body), object=body, budgeted=False)
    if kind in ('reflection', 'model_change'):
        from .reflections import changed_inputs
        result['validity'] = changed_inputs(engine.store, body)
    if kind == 'model_confirmation':
        from .reflections import changed_inputs
        proposal = engine.store.get('model_change',body['proposal_id'],body['proposal_version'])
        result['validity'] = changed_inputs(engine.store,proposal)
        result['current_status'] = engine.store.get(kind,ident)['status']
    return result


def context(engine, task, session_id=None, as_of=None, max_bytes=32768, from_date=None, to_date=None):
    if task not in TASKS:
        raise ValidationError('unsupported task')
    if type(max_bytes) is not int or max_bytes < 1:
        raise ValidationError('max-bytes must be a positive integer')
    if task == 'session' and not session_id:
        raise ValidationError('session task requires --session')
    if task != 'session' and session_id:
        raise ValidationError('--session requires session task')
    if task == 'weekly':
        validate(from_date, DAY)
        validate(to_date, DAY)
        if from_date > to_date:
            raise ValidationError('invalid weekly date range')
    elif from_date is not None or to_date is not None:
        raise ValidationError('date range requires weekly task')
    at = as_of or datetime.now(timezone.utc).isoformat()
    instant = timestamp(at)
    engine.db.execute('BEGIN')
    try:
        engine.store.check_projection()
        result = reference_context(engine, at) if task == 'reference' else athlete_context(engine, task, session_id, at, instant)
        if task == 'weekly':
            add_weekly(engine, result, from_date, to_date, max_bytes)
        elif task == 'strategic':
            add_strategic(engine, result)
            from .reflections import changed_inputs
            pending = ("FROM objects o WHERE kind='reflection' "
                "AND version=(SELECT MAX(version) FROM objects WHERE kind=o.kind AND id=o.id) "
                "AND json_extract(body,'$.status') IN ('proposed','deferred')")
            limit = max(20, max_bytes // 2048)
            rows = engine.db.execute('SELECT body ' + pending + ' ORDER BY id LIMIT ?', (limit,))
            result['reflection_proposals'] = [dict(locator('reflection', body), status=body['status'],
                validity=changed_inputs(engine.store, body), scope='proposal_index_only')
                for body in (json.loads(row[0]) for row in rows)]
            count = engine.db.execute('SELECT COUNT(*) ' + pending).fetchone()[0]
            if count > limit:
                omit(result, 'reflection_proposals', count-limit,
                     'context --task strategic --as-of ' + at + ' --max-bytes ' + str(max_bytes*2), 'index_window')
            result['excluded'].remove('reflection_proposals')
            from .model_changes import add_index
            add_index(engine, result, max_bytes)
        result['budget'] = dict(max_bytes=max_bytes, used_bytes=0, estimated_tokens=0,
                                estimate_algorithm='ceil(utf8_bytes/4); not a tokenizer count')
        size = measure(result)
        if size > max_bytes:
            candidate = copy.deepcopy(result)
            if candidate.get('athlete_model'):
                hypotheses = candidate['athlete_model'].pop('hypotheses', [])
                section = 'athlete_model.hypotheses'
                candidate['missing_sections'].append(dict(section=section, reason='budget_omitted',
                    count=len(hypotheses), locator=candidate['versions']['model']))
                candidate['truncation']['omitted_count'] += len(hypotheses)
                candidate['truncation']['sections'].append(section)
            required = measure(candidate)
            if required > max_bytes:
                candidate = trim_indexes(candidate, max_bytes)
                required = measure(candidate)
                if required > max_bytes:
                    raise BudgetExceeded(max_bytes, min(size, required))
            result = candidate
        engine.db.commit()
        return result
    except Exception:
        engine.db.rollback()
        raise


def omit(result, section, count, continuation, reason='budget_omitted'):
    marker = next((m for m in result['missing_sections'] if m['section'] == section and m['reason'] == reason), None)
    if marker:
        marker['count'] += count
    else:
        result['missing_sections'].append(dict(section=section, reason=reason, count=count, continuation=continuation))
    result['truncation']['omitted_count'] += count
    if section not in result['truncation']['sections']:
        result['truncation']['sections'].append(section)


def trim_indexes(result, maximum):
    # Each list has a fixed initial window. Remove whole entries, never substrings.
    sections = [('model_history', 'read-object model <id> --version N'),
                ('research_questions', 'research-queue --term <public-term>')]
    if result['task'] == 'strategic':
        sections.append(('model_change_proposals', 'context --task strategic --as-of ' + result['as_of'] +
                         ' --max-bytes ' + str(maximum*2)))
        sections.append(('reflection_proposals', 'context --task strategic --as-of ' + result['as_of'] +
                         ' --max-bytes ' + str(maximum*2)))
    if result['task'] == 'reference':
        sections.append(('references', 'search <relevant-public-terms>; reference <exact-key>'))
    for section, command in sections:
        while result.get(section) and measure(result) > maximum:
            removed = result[section].pop()
            if section == 'references':
                result['input_snapshot']['references'] = [r for r in result['input_snapshot']['references'] if r['key'] != removed['key']]
            omit(result, section, 1, command)
    return result


def add_strategic(engine, result):
    model = result['athlete_model']
    result['model_history'] = []
    if model:
        rows = engine.db.execute("SELECT version FROM objects WHERE kind='model' AND id=? ORDER BY version DESC LIMIT 20", (model['id'],))
        result['model_history'] = [dict(kind='model', id=model['id'], version=row[0], scope='index_only') for row in rows]
        total = engine.db.execute("SELECT COUNT(*) FROM objects WHERE kind='model' AND id=?", (model['id'],)).fetchone()[0]
        if total > 20:
            omit(result, 'model_history', total-20, 'read-object model ' + model['id'] + ' --version N', 'index_window')


def add_weekly(engine, result, start, end, max_bytes):
    from .engine import zone
    from .training_data import summarize
    if not result['soul']:
        raise ValidationError('weekly task requires initialized workspace timezone')
    tz = zone(result['soul']['timezone'])
    begin = datetime.combine(date.fromisoformat(start), time.min, tz).isoformat()
    finish = datetime.combine(date.fromisoformat(end) + timedelta(days=1), time.min, tz).isoformat()
    summary = summarize(engine, begin, finish)
    result['window'] = dict(from_date=start, to_date=end, inclusive=True, timezone=result['soul']['timezone'])
    result['training_summary'] = summary
    for key in ('included', 'unresolved'):
        count = len(summary[key])
        summary[key] = summary[key][:20]
        if count > 20:
            omit(result, 'training_summary.'+key, count-20,
                 'summarize-training --start ' + begin + ' --end ' + finish, 'index_window')
    recovery_query = ("WITH effective AS (SELECT r.id, COALESCE(json_extract(c.body,'$.replacement'),r.body) body "
        "FROM records r LEFT JOIN objects c ON c.kind='correction' AND c.id=r.id "
        "AND c.version=(SELECT MAX(version) FROM objects WHERE kind='correction' AND id=r.id)) "
        "SELECT id FROM effective WHERE json_extract(body,'$.kind')='recovery' "
        "AND julianday(json_extract(body,'$.occurred_at'))>=julianday(?) "
        "AND julianday(json_extract(body,'$.occurred_at'))<julianday(?)")
    limit = max(20, max_bytes // 2048)
    rows = engine.db.execute(recovery_query + " ORDER BY json_extract(body,'$.occurred_at'),id LIMIT ?", (begin, finish, limit+1)).fetchall()
    effective = [engine._effective_record(row[0]) for row in rows[:limit]]
    result['recovery_records'] = [item['record'] for item in effective]
    result['recovery_versions'] = [dict(id=item['record']['id'], correction_version=item['correction_version'],
        correction_binding=item['correction_binding'], raw_content_hash=digest(item['raw_record']),
        read_command='effective-record ' + item['record']['id']) for item in effective]
    if len(rows) > limit:
        count = engine.db.execute('SELECT COUNT(*) FROM (' + recovery_query + ')', (begin, finish)).fetchone()[0]
        omit(result, 'recovery_records', count-limit,
             'context --task weekly --from-date ' + start + ' --to-date ' + end +
             ' --as-of ' + result['as_of'] + ' --max-bytes ' + str(max_bytes * 2), 'index_window')
    result['input_snapshot']['record_ids'] = sorted(set(result['input_snapshot']['record_ids']) |
        {r['id'] for r in result['recovery_records']} |
        {v['record_id'] for i in summary['included'] for v in i['values']} |
        {i['record_id'] for i in summary['unresolved'] if 'record_id' in i})
    if not result['recovery_records']:
        result['missing_sections'].append(dict(section='recovery_records', reason='missing_data'))
    result['raw_evidence_note'] = 'Effective recovery observations with exact correction bindings; originals remain immutable.'


def reference_context(engine, at):
    # Select bibliographic locators only; source prose/reviews may contain private text.
    references = [dict(key=row[0], status=row[1], content_hash=row[2], scope='index_only')
                  for row in engine.db.execute('SELECT r.key,s.status,r.content_hash FROM references_store r '
                      'JOIN reference_status s ON s.key=r.key ORDER BY r.key LIMIT 50')]
    total = engine.db.execute('SELECT COUNT(*) FROM references_store').fetchone()[0]
    questions = [dict(id=row[0], version=row[1], read_command='research-queue --question-id ' + row[0])
                 for row in engine.db.execute("SELECT id,version FROM objects o WHERE kind='research_question' "
                     "AND version=(SELECT MAX(version) FROM objects WHERE kind=o.kind AND id=o.id) "
                     "AND json_extract(body,'$.status') IN ('open','deferred') ORDER BY id LIMIT 20")]
    question_count = engine.db.execute("SELECT COUNT(*) FROM objects o WHERE kind='research_question' "
        "AND version=(SELECT MAX(version) FROM objects WHERE kind=o.kind AND id=o.id) "
        "AND json_extract(body,'$.status') IN ('open','deferred')").fetchone()[0]
    missing = []
    if total > len(references):
        missing.append(dict(section='references', reason='index_window', count=total-len(references),
                            continuation='search <relevant-public-terms>; reference <exact-key>'))
    if question_count > len(questions):
        missing.append(dict(section='research_questions', reason='index_window', count=question_count-len(questions),
                            continuation='research-queue --as-of <time> --term <public-term>'))
    if not references:
        missing.append(dict(section='references', reason='missing_data'))
    return dict(task='reference', as_of=at, references=references, research_questions=questions,
        versions=dict(reference_count=total, research_question_count=question_count),
        input_snapshot=dict(as_of=at, heads={}, record_ids=[],
            references=[dict(key=r['key'], status=r['status']) for r in references]),
        missing_sections=missing, truncation=dict(omitted_count=total-len(references)+question_count-len(questions),
            sections=[m['section'] for m in missing if m['reason']=='index_window']),
        excluded=['athlete_background', 'private_reviews', 'weekly_reports', 'source_bodies'], network_requested=False)


def athlete_context(engine, task, session_id, at, instant):
    # Import lazily to reuse the workspace timezone policy without a module cycle.
    from .engine import zone
    store = engine.store
    soul, data, latest_model, plan = [store.head(k) for k in ('soul', 'data', 'model', 'plan')]
    model = store.get('model', plan['model_id'], plan['model_version']) if plan and task != 'strategic' else latest_model
    refs = sorted({key for c in (model or {}).get('components', []) for key in c['reference_ids']} |
                  set((plan or {}).get('reference_versions', [])))
    readiness = (data or {}).get('current_readiness')
    missing = []
    for name, body in (('soul', soul), ('data', data), ('model', model), ('plan', plan), ('readiness', readiness)):
        if body is None:
            missing.append(dict(section=name, reason='missing_data'))
    local_day = instant.astimezone(zone(soul['timezone'])).date().isoformat() if soul else None
    selected = [s for s in (plan or {}).get('sessions', [])
                if s['id'] == session_id] if task == 'session' else [
                    s for s in (plan or {}).get('sessions', []) if s['date'] == local_day]
    if task in ('weekly', 'strategic'):
        selected = []
    if task == 'session' and not selected:
        raise ValidationError('unknown current session')
    if not selected and task in ('daily', 'session'):
        missing.append(dict(section='sessions', reason='missing_data'))
    sessions = []
    for raw in selected:
        item = copy.deepcopy(raw)
        item['adjustment_count'] = len(item.pop('adjustments', []))
        activities = [store.get('activity', ident) for ident in item.get('activity_ids', [])]
        item = session_view(item)
        item['activities'] = [locator('activity', body) for body in activities]
        sessions.append(item)
    return dict(task=task, as_of=at, local_day=local_day, initialized=bool(soul),
        soul={k: v for k, v in soul.items() if k not in ('decision_id', 'change_reviews')} if soul else None,
        readiness=readiness, validity=evaluate(store, readiness, at) if soul else dict(status='needs_review',
            invalidation_reasons=['missing_soul', 'missing_assessment'], checked_at=at),
        athlete_model={k: v for k, v in model.items() if k != 'change'} if model else None,
        active_plan={k: v for k, v in plan.items() if k not in ('sessions', 'change_ids')} if plan else None,
        sessions=sorted(sessions, key=lambda s: s['id']),
        versions={k: locator(k, v) for k, v in (('soul', soul), ('data', data),
                  ('model', model), ('plan', plan))} | {'latest_model': locator('model', latest_model)},
        references=[dict(key=k, read_command='reference', scope='index_only') for k in refs],
        reference_alerts=engine.reference_alerts(refs),
        input_snapshot=snapshot(store, at, refs, (readiness or {}).get('record_ids', [])),
        missing_sections=missing, truncation=dict(omitted_count=0, sections=[]),
        excluded=['weekly_reports', 'historical_conversations', 'reflection_proposals', 'model_change_proposals'],
        deep_read=dict(command='read-object <kind> <id> --version N', scope='explicit_unbudgeted_read'))
