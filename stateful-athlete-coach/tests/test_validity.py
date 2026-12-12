import sys
import tempfile
import unittest
import hashlib
import json
from unittest.mock import patch
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT/'scripts'), str(ROOT/'examples')]
from scenario import Scenario, record, assessment, soul, decision, adjustment
from athlete_coach.store import Conflict
from athlete_coach.schema import ValidationError
from athlete_coach.engine import Engine


class ValidityTests(unittest.TestCase):
    def setUp(self):
        (ROOT.parent/'.evaluation').mkdir(exist_ok=True)
        self.temp = tempfile.TemporaryDirectory(dir=ROOT.parent/'.evaluation')
        self.s = Scenario(Path(self.temp.name)/'athlete').setup()
        self.s.call('log_training', {'record': record('recovery-1', kind='recovery', link=False)})
        self.s.call('assess_readiness', assessment(readiness='ready'))

    def tearDown(self):
        self.s.engine.close()
        self.temp.cleanup()

    def test_old_ready_cannot_survive_new_restriction(self):
        changed = soul()
        changed['constraints'].append('No running until reassessed')
        self.s.call('update_soul', {'expected_version': 1, 'soul': changed,
                                  'decision': decision('d-restrict')})
        before = self.s.engine.audit()
        with self.assertRaises(Conflict):
            self.s.call('adjust_session', adjustment())
        self.assertEqual(before, self.s.engine.audit())

    def test_active_safety_constraint_cannot_be_silently_removed(self):
        changed = soul()
        changed['safety_constraints'] = [dict(id='restriction', status='active',
            reason='Synthetic restriction', clearance_source='unknown')]
        self.s.call('update_soul', dict(expected_version=1, soul=changed, decision=decision('d-safety')))
        with self.assertRaises((Conflict, ValidationError)):
            self.s.call('update_soul', dict(expected_version=2, soul=soul(), decision=decision('d-remove')))

    def test_unrelated_preference_preserves_declared_assessment(self):
        value = assessment('precise', readiness='ready')
        content = {'fields': {'constraints': soul()['constraints']}, 'facts': {}}
        value['soul_dependency'] = dict(version=1, field_paths=['constraints'], fact_ids=[],
            input_hash=hashlib.sha256(json.dumps(content, ensure_ascii=False, sort_keys=True,
                separators=(',', ':')).encode()).hexdigest())
        self.s.call('assess_readiness', value)
        changed = soul()
        changed['preferences'].append('Different output formatting')
        self.s.call('update_soul', dict(expected_version=1, soul=changed, decision=decision('d-pref'),
            change_reviews=[dict(field='preferences', before_hash=hashlib.sha256(json.dumps(soul()['preferences'], ensure_ascii=False, sort_keys=True, separators=(',', ':')).encode()).hexdigest(),
                after_hash=hashlib.sha256(json.dumps(changed['preferences'], ensure_ascii=False, sort_keys=True, separators=(',', ':')).encode()).hexdigest(), impact='unrelated', rationale='Only output formatting')]))
        self.assertEqual(self.s.engine.context()['validity']['status'], 'valid')
        request = adjustment()
        request['assessment_id'] = 'precise'
        self.assertEqual(self.s.call('adjust_session', request)['status'], 'adjusted')

    def test_new_restriction_allows_protection_and_keeps_model_pin(self):
        changed = soul()
        changed['constraints'].append('Reassessment required')
        self.s.call('update_soul', dict(expected_version=1, soul=changed, decision=decision('d-restrict')))
        before = self.s.engine.context()['active_plan']['model_version']
        self.s.call('adjust_session', adjustment(action='protect'))
        self.assertEqual(self.s.engine.context()['active_plan']['model_version'], before)
        self.assertEqual(self.s.engine.context()['active_plan']['sessions'][0]['status'], 'protected')

    def test_clinical_clearance_requires_verified_record(self):
        changed = soul()
        changed['safety_constraints'] = [dict(id='restriction', status='active',
            reason='Synthetic restriction', clearance_source='unknown')]
        self.s.call('update_soul', dict(expected_version=1, soul=changed, decision=decision('d-safety')))
        clearance = record('clearance', kind='verified_fact', link=False)
        clearance['basis'] = 'independently_verified'
        clearance['verification'] = dict(method='Athlete explicitly confirms clinician clearance',
            source='Synthetic clinician document', verified_by='synthetic athlete')
        self.s.call('log_training', {'record': clearance})
        changed['safety_constraints'][0].update(status='cleared', clearance_source='Synthetic clinician document',
            clearance_record_ids=['clearance'], clearance_basis='athlete_reported_clinician')
        self.s.call('update_soul', dict(expected_version=2, soul=changed, decision=decision('d-clear')))
        self.assertEqual(self.s.engine.context()['soul']['safety_constraints'][0]['status'], 'cleared')

    def test_expired_assessment_cannot_prevent_protection(self):
        self.s.at = '2026-10-27T09:00:00+08:00'
        self.s.call('adjust_session', adjustment(action='protect'))
        self.assertEqual(self.s.engine.context()['active_plan']['sessions'][0]['status'], 'protected')
        event = json.loads(sorted((self.s.engine.store.root/'decision/events').glob('*.json'))[-1].read_text(encoding='utf-8'))
        self.assertEqual(event['action'], 'adjust_session')
        self.assertIn('expired', (self.s.engine.store.root/'active_plan.md').read_text(encoding='utf-8'))

    def test_new_record_protection_saves_invalidation_reason(self):
        self.s.call('log_training', {'record': record('late-recovery', kind='recovery', link=False)})
        self.s.call('adjust_session', adjustment(action='protect'))
        # The audit checks persisted objects and projections. Inspect the human-facing
        # plan projection for the reason rather than private runtime helpers.
        self.assertTrue(self.s.engine.audit()['ok'])
        self.assertIn('new_observation', (self.s.engine.store.root/'active_plan.md').read_text(encoding='utf-8'))

    def test_wrong_dependency_hash_rejected_atomically(self):
        value = assessment('invalid', readiness='ready')
        value['soul_dependency'] = dict(version=1, field_paths=['constraints'], fact_ids=[], input_hash='0'*64)
        before = self.s.engine.audit()
        with self.assertRaises(Conflict):
            self.s.call('assess_readiness', value)
        self.assertEqual(before, self.s.engine.audit())

    def test_unverified_clearance_rejected(self):
        changed = soul()
        changed['safety_constraints'] = [dict(id='restriction', status='cleared', reason='Synthetic',
            clearance_source='AI guess', clearance_record_ids=['recovery-1'],
            clearance_basis='athlete_reported_clinician')]
        with self.assertRaises(ValidationError):
            self.s.call('update_soul', dict(expected_version=1, soul=changed, decision=decision('d-false-clear')))

    def test_expiry_boundary_rejects_ordinary_adjustment(self):
        self.s.at = assessment()['valid_until']
        with self.assertRaises(Conflict):
            self.s.call('adjust_session', adjustment())

    def test_original_envelope_replay_after_restriction(self):
        self.s.call('adjust_session', adjustment())
        events = sorted((self.s.engine.store.root/'decision/events').glob('*.json'))
        event = json.loads(events[-1].read_text(encoding='utf-8'))
        envelope = {k:event[k] for k in ('request_id','session_id','at','action','payload')}
        changed = soul(); changed['constraints'].append('New restriction')
        self.s.call('update_soul', dict(expected_version=1, soul=changed, decision=decision('d-change')))
        before = self.s.engine.audit()
        self.assertEqual(self.s.engine.apply(envelope), event['result'])
        self.assertEqual(self.s.engine.audit(), before)

    def test_other_connection_restriction_invalidates_old_proposal(self):
        payload = adjustment()
        snapshot = self.s.engine.context()['input_snapshot']
        payload['decision']['input_snapshot'] = snapshot
        changed = soul(); changed['constraints'].append('New restriction')
        self.s.call('update_soul', dict(expected_version=1, soul=changed, decision=decision('d-change')))
        other = Engine(self.s.engine.store.root)
        try:
            with self.assertRaisesRegex(Conflict, 'stale_inputs'):
                other.apply(dict(request_id='stale', session_id='second', at=self.s.at,
                    action='adjust_session', payload=payload))
        finally:
            other.close()

    def test_declared_fact_removal_invalidates_assessment(self):
        current = soul()
        fact = current['statements'][0]
        value = assessment('fact-dependent', readiness='ready')
        content = {'fields': {}, 'facts': {fact['id']: fact}}
        value['soul_dependency'] = dict(version=1, field_paths=[], fact_ids=[fact['id']],
            input_hash=hashlib.sha256(json.dumps(content, ensure_ascii=False, sort_keys=True,
                separators=(',', ':')).encode()).hexdigest())
        self.s.call('assess_readiness', value)
        current['statements'] = [dict(id='replacement', text='Unknown background', basis='unknown',
            source='Synthetic', observed_at=self.s.at)]
        d = decision('d-replace')
        d['evidence'] = [dict(id='soul:replacement', role='unknown', locator='statement')]
        self.s.call('update_soul', dict(expected_version=1, soul=current, decision=d))
        self.assertIn('dependency_removed', self.s.engine.context()['validity']['invalidation_reasons'])
        request = adjustment(); request['assessment_id'] = 'fact-dependent'
        with self.assertRaises(Conflict):
            self.s.call('adjust_session', request)

    def test_current_safety_blocks_ready_even_with_fresh_inputs(self):
        changed = soul()
        changed['safety_constraints'] = [dict(id='restriction', status='unknown',
            reason='Unresolved', clearance_source='unknown')]
        self.s.call('update_soul', dict(expected_version=1, soul=changed, decision=decision('d-safety')))
        with self.assertRaises(Conflict):
            self.s.call('assess_readiness', assessment('new-ready', readiness='ready'))
        with self.assertRaises(Conflict):
            self.s.call('adjust_session', adjustment())

    def test_soul_projection_failure_recovers_same_request(self):
        changed = soul(); changed['constraints'].append('Synthetic new restriction')
        payload = dict(expected_version=1, soul=changed, decision=decision('d-disk'))
        payload['decision']['input_snapshot'] = self.s.engine.context()['input_snapshot']
        envelope = dict(request_id='disk-change', session_id='test', at=self.s.at,
                        action='update_soul', payload=payload)
        with patch('athlete_coach.store.os.replace', side_effect=OSError('synthetic disk failure')):
            with self.assertRaises(OSError):
                self.s.engine.apply(envelope)
        self.assertEqual(self.s.engine.apply(envelope)['soul_version'], 2)
        self.assertTrue(self.s.engine.audit()['ok'])
        with self.assertRaises(Conflict):
            self.s.call('adjust_session', adjustment())

    def test_unclassified_preference_requires_review(self):
        value = assessment('precise', readiness='ready')
        content = {'fields': {}, 'facts': {}}
        value['soul_dependency'] = dict(version=1, field_paths=[], fact_ids=[],
            input_hash=hashlib.sha256(json.dumps(content, sort_keys=True, separators=(',', ':')).encode()).hexdigest())
        self.s.call('assess_readiness', value)
        changed = soul(); changed['preferences'].append('Ambiguous new preference')
        self.s.call('update_soul', dict(expected_version=1, soul=changed, decision=decision('d-ambiguous')))
        self.assertEqual(self.s.engine.context()['validity']['status'], 'needs_review')
