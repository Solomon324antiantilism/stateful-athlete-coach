"""Observation semantics and deterministic unit normalization, never coaching."""
from .schema import ValidationError, timestamp
from .store import Conflict
import json

UNITS = {'duration': {'s': 1, 'min': 60}, 'distance': {'m': 1, 'km': 1000},
         'heart_rate': {'bpm': 1}, 'lactate': {'mmol/L': 1},
         'elevation': {'m': 1}, 'rpe': {'0-10': 1}, 'vo2max': {'ml/kg/min': 1}}


def validate_observation(record, at):
    if record['source'].startswith(('report:', 'reports/')):
        raise ValidationError('use independent evidence, not a weekly report')
    measurements = record.get('measurements', [])
    ids = [m['id'] for m in measurements]
    if len(set(ids)) != len(ids):
        raise ValidationError('duplicate measurement ID')
    for m in measurements:
        if m['source'].startswith(('report:', 'reports/')):
            raise ValidationError('measurement requires independent evidence, not a weekly report')
        if m['unit'] not in UNITS[m['metric']]:
            raise ValidationError('unit does not match metric')
        if timestamp(m['observed_at']) > timestamp(at):
            raise ValidationError('future measurement')
        if m['metric'] == 'rpe' and m['value'] > 10:
            raise ValidationError('RPE exceeds scale')
    segments = record.get('segments', [])
    if len({s['id'] for s in segments}) != len(segments):
        raise ValidationError('duplicate segment ID')
    if [s['order'] for s in segments] != list(range(1, len(segments) + 1)):
        raise ValidationError('segments must have consecutive ordered positions')
    assigned = set()
    previous_end = None
    for segment in segments:
        selected = segment['measurement_ids']
        if len(set(selected)) != len(selected) or not set(selected) <= set(ids) or assigned & set(selected):
            raise ValidationError('segment measurement references must be unique and resolve')
        assigned.update(selected)
        if ('starts_at' in segment) != ('ends_at' in segment):
            raise ValidationError('segment interval requires both boundaries')
        if 'starts_at' in segment and not timestamp(segment['starts_at']) <= timestamp(segment['ends_at']) <= timestamp(at):
            raise ValidationError('invalid segment observation interval')
        if 'starts_at' in segment:
            if previous_end is not None and timestamp(segment['starts_at']) < previous_end:
                raise ValidationError('actual segment intervals overlap or are out of order')
            previous_end = timestamp(segment['ends_at'])


def selected_values(engine, activity, selections, observations=None):
    values, seen, metric_sources, metric_segments = [], set(), {}, {}
    for selection in selections:
        ident = selection['record_id']
        if ident not in activity['record_ids']:
            raise ValidationError('selected source is not associated with Activity')
        effective = observations[ident] if observations is not None else engine._effective_record(ident)
        if effective['correction_version'] != selection['correction_version']:
            raise Conflict('selected measurement correction version is stale')
        measurements = {m['id']: m for m in effective['record'].get('measurements', [])}
        segments = {mid: s['id'] for s in effective['record'].get('segments', []) for mid in s['measurement_ids']}
        for mid in selection['measurement_ids']:
            if (ident, mid) in seen or mid not in measurements:
                raise ValidationError('selected measurement missing or repeated')
            seen.add((ident, mid))
            m = measurements[mid]
            if m['metric'] not in ('distance', 'duration'):
                raise ValidationError('only distance and duration are additive summary metrics')
            if m['metric'] in metric_sources and metric_sources[m['metric']] != ident:
                raise ValidationError('cannot add competing sources for the same Activity metric')
            metric_sources[m['metric']] = ident
            prior = metric_segments.setdefault(m['metric'], [])
            segment = segments.get(mid)
            if prior and (segment is None or None in prior or segment in prior):
                raise ValidationError('overlapping whole-activity or segment measurements')
            prior.append(segment)
            values.append(dict(record_id=ident, measurement_id=mid, metric=m['metric'],
                original_value=m['value'], original_unit=m['unit'],
                normalized_value=m['value']*UNITS[m['metric']][m['unit']],
                correction_version=selection['correction_version'], method=m['method'],
                source=m['source'], device=m.get('device'), observed_at=m['observed_at'],
                quality_flags=m['quality_flags'], uncertainty=m['uncertainty']))
    return values


def summarize(engine, start, end):
    begin, finish = timestamp(start), timestamp(end)
    if begin >= finish:
        raise ValidationError('summary window must be increasing [start,end)')
    included, unresolved, owned = [], [], set()
    totals = {'distance_m': None, 'duration_s': None}
    activities = engine.db.execute("SELECT body FROM objects o WHERE kind='activity' AND version="
        "(SELECT MAX(version) FROM objects WHERE kind='activity' AND id=o.id)").fetchall()
    # One batch resolves correction versions for observations needed by the
    # summary. Do not issue per-record reads over unrelated recovery history.
    observations = {}
    for row in engine.db.execute("SELECT r.id,r.body,c.body FROM records r LEFT JOIN objects c "
            "ON c.kind='correction' AND c.id=r.id AND c.version=(SELECT MAX(version) FROM objects "
            "WHERE kind='correction' AND id=r.id) WHERE "
            "json_extract(COALESCE(json_extract(c.body,'$.replacement'),r.body),'$.kind')='training' "
            "OR r.id IN (SELECT j.value FROM objects a,json_each(a.body,'$.record_ids') j "
            "WHERE a.kind='activity' AND a.version=(SELECT MAX(version) FROM objects WHERE kind='activity' AND id=a.id))"):
        correction = json.loads(row[2]) if row[2] else None
        observations[row[0]] = dict(record=correction['replacement'] if correction else json.loads(row[1]),
                                   correction_version=correction['version'] if correction else 0)
    for row in activities:
        activity = json.loads(row[0]); owned.update(activity['record_ids'])
        times = [timestamp(observations[r]['record']['occurred_at']) for r in activity['record_ids']]
        matches = [begin <= t < finish for t in times]
        selection = engine.store.get('measurement_selection', activity['id'])
        accounting = selection.get('accounting') if selection else None
        in_window = begin <= timestamp(accounting['occurred_at']) < finish if accounting else any(matches)
        if not in_window and not any(matches):
            continue
        reason = None
        if not selection:
            reason = 'source_selection_unresolved'
        elif selection['activity_version'] != activity['version']:
            reason = 'activity_changed_since_selection'
        elif selection.get('accounting_sources') != [dict(record_id=r,
                correction_version=observations[r]['correction_version']) for r in activity['record_ids']]:
            reason = 'accounting_sources_changed'
        elif not accounting and len(set(times)) != 1:
            reason = 'source_time_conflict'
        if reason:
            unresolved.append(dict(activity_id=activity['id'], reason=reason)); continue
        try:
            values = selected_values(engine, activity, selection['selections'], observations)
        except (Conflict, ValidationError) as exc:
            unresolved.append(dict(activity_id=activity['id'], reason=str(exc))); continue
        if not in_window:
            continue
        included.append(dict(activity_id=activity['id'], selection_version=selection['version'],
            decision_id=selection['decision_id'], values=values, accounting=accounting,
            metrics={metric: 'selected_observations' if any(v['metric']==metric for v in values)
                     else 'not_selected_or_missing' for metric in ('distance','duration')}))
        for value in values:
            key = 'distance_m' if value['metric']=='distance' else 'duration_s'
            totals[key] = (totals[key] or 0) + value['normalized_value']
    for ident, effective in observations.items():
        record = effective['record']
        if ident not in owned and record['kind']=='training' and begin <= timestamp(record['occurred_at']) < finish:
            unresolved.append(dict(record_id=ident, reason='unlinked_observation'))
    return dict(window={'start':start,'end':end,'end_exclusive':True,'allocation':'whole_activity'}, calculation_version='p2-1',
        totals=totals, included=included, unresolved=unresolved,
        coverage='partial_or_unknown', note='Only explicitly selected observations; missing is not zero training.')
