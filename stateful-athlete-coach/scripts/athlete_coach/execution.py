"""Execution read compatibility without rewriting historical plan objects."""
import copy

TERMINAL_OUTCOMES = frozenset(('completed', 'aborted', 'skipped'))


def session_view(session, activities=()):
    result = copy.deepcopy(session)
    legacy_completed = session['status'] == 'completed' and not session.get('outcome_history')
    result['schedule_status'] = 'closed' if session['status'] == 'completed' else session['status']
    result['execution_outcome'] = session.get('execution_outcome', 'unknown' if legacy_completed else 'not_reported')
    result['outcome_source'] = 'legacy/no_explicit_confirmation' if legacy_completed else (
        'explicit_report' if session.get('outcome_history') else 'not_reported')
    result['activities'] = list(activities)
    return result


def prepare(session):
    session.setdefault('execution_outcome', session_view(session)['execution_outcome'])
    session.setdefault('activity_ids', [])
    session.setdefault('outcome_history', [])
