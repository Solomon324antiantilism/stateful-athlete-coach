"""Read-time validity; historical assessments and Soul objects stay immutable."""
from .store import digest
from .schema import ValidationError, timestamp

FIELDS = ('goals', 'constraints', 'preferences', 'unknowns', 'statements')


def selected(soul, fields, facts):
    if len(set(fields)) != len(fields) or len(set(facts)) != len(facts):
        raise ValidationError('duplicate readiness dependency')
    if not set(fields) <= set(FIELDS):
        raise ValidationError('unknown Soul dependency field')
    indexed = {f['id']: f for f in soul['statements']}
    if not set(facts) <= indexed.keys():
        raise ValidationError('unknown Soul dependency fact')
    return {'fields': {k: soul[k] for k in sorted(fields)},
            'facts': {k: indexed[k] for k in sorted(facts)}}


def evaluate(store, assessment, at=None):
    soul = store.head('soul')
    reasons = []
    if any(c['status'] != 'cleared' for c in soul.get('safety_constraints', [])):
        reasons.append('current_safety_restriction')
    if not assessment:
        reasons.append('missing_assessment')
        version = None
    else:
        dep = assessment.get('soul_dependency')
        version = (dep or {}).get('version')
        if dep:
            try:
                value = selected(soul, dep['field_paths'], dep['fact_ids'])
                if digest(value) != dep['input_hash']:
                    reasons.append('dependency_changed')
            except ValidationError:
                reasons.append('dependency_removed')
            original = store.get('soul', soul['id'], version)
            if not original:
                reasons.append('missing_dependency_version')
            else:
                for v in range(version + 1, soul['version'] + 1):
                    newer = store.get('soul', soul['id'], v)
                    reviewed = {r['field']: r for r in newer.get('change_reviews', [])}
                    for field in FIELDS:
                        if original[field] != newer[field] and reviewed.get(field, {}).get('impact') != 'unrelated':
                            reasons.append('semantic_change_needs_review:' + field)
                    original = newer
        else:
            version = assessment.get('decision', {}).get('input_snapshot', {}).get('heads', {}).get('soul', {}).get('version')
            if version != soul['version']:
                reasons.append('legacy_soul_changed_or_unknown')
        if at and timestamp(assessment['valid_until']) <= timestamp(at):
            reasons.append('expired')
        if assessment.get('stale_after_record'):
            reasons.append('new_observation')
    return {'assessment_id': assessment['id'] if assessment else None,
            'evaluated_against_soul_version': soul['version'],
            'assessment_soul_version': version,
            'status': 'needs_review' if reasons else 'valid',
            'invalidation_reasons': sorted(set(reasons)), 'checked_at': at,
            'temporal_status': ('expired' if 'expired' in reasons else 'current') if at and assessment else 'not_checked'}
