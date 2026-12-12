"""Reflection proposals are auditable suggestions, never training-state writes."""
import copy
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / 'scripts'), str(ROOT / 'examples')]
from scenario import Scenario, record, decision, evidence
from athlete_coach.schema import ValidationError
from athlete_coach.store import Conflict
from athlete_coach.inputs import StaleInputs


class ReflectionTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(dir=ROOT.parent / '.evaluation')
        self.workspace = Path(self.temp.name) / 'athlete'
        self.s = Scenario(self.workspace).setup()
        self.s.call('log_training', {'record': record('observation', link=False)})

    def tearDown(self):
        self.s.engine.close()
        self.temp.cleanup()

    def proposal(self, ident='reflection-one'):
        return dict(reflection=dict(id=ident, observation_ids=['observation'],
            claim='Synthetic tolerance hypothesis; not an established fact',
            evidence=[evidence('record:observation')],
            confidence=dict(level='unknown', reason='Only one synthetic observation'),
            affected_model_components=['exposure'], proposed_change='Review exposure after further observations',
            horizon='Next strategic review', requires_confirmation=True), decision=decision('d-'+ident))

    def test_create_persists_exact_evidence_without_changing_training_heads(self):
        before = self.s.engine.context()['input_snapshot']['heads']
        result = self.s.call('create_reflection', self.proposal())
        self.assertEqual(result['status'], 'proposed')
        saved = self.s.engine.read_object('reflection', 'reflection-one', 1)['object']
        self.assertEqual(saved['claim'], self.proposal()['reflection']['claim'])
        self.assertEqual(saved['evidence'][0]['binding']['object_id'], 'observation')
        self.assertEqual(before, self.s.engine.context()['input_snapshot']['heads'])
        strategic = self.s.engine.context(task='strategic')
        self.assertEqual(strategic['reflection_proposals'][0]['id'], 'reflection-one')
        self.assertNotIn('reflection_proposals', self.s.engine.context(task='daily'))
        self.assertTrue(self.s.engine.audit()['ok'])

    def review(self, ident, version, status, **extras):
        return dict(reflection_id=ident, expected_version=version, disposition=status,
            reason='Synthetic review reason', decision=decision(f'd-review-{ident}-{version}'), **extras)

    def test_defer_reject_and_supersede_keep_immutable_originals(self):
        s = self.s
        s.call('create_reflection', self.proposal())
        original = s.engine.read_object('reflection', 'reflection-one', 1)
        before = s.engine.context()['input_snapshot']['heads']
        deferred = s.call('review_reflection', self.review('reflection-one', 1, 'deferred', due_at='2026-11-02T08:00:00+08:00'))
        self.assertEqual(deferred['version'], 2)
        s.call('create_reflection', self.proposal('successor'))
        s.call('review_reflection', self.review('reflection-one', 2, 'superseded',
                                              superseded_by=dict(id='successor', version=1)))
        s.call('review_reflection', self.review('successor', 1, 'rejected'))
        self.assertEqual(s.engine.read_object('reflection', 'reflection-one', 1), original)
        self.assertEqual(before, s.engine.context()['input_snapshot']['heads'])
        self.assertEqual(s.engine.context(task='strategic')['reflection_proposals'], [])
        audit = s.engine.audit()
        with self.assertRaises(Conflict):
            s.call('review_reflection', self.review('successor', 2, 'deferred', due_at='2026-11-03T08:00:00+08:00'))
        self.assertEqual(s.engine.audit(), audit)

    def test_rejected_commands_are_atomic_and_cannot_approve_training(self):
        s = self.s
        s.call('create_reflection', self.proposal())
        before = s.engine.audit()
        invalid = [self.review('reflection-one', 2, 'rejected'),
            self.review('reflection-one', 1, 'deferred'),
            self.review('reflection-one', 1, 'deferred', due_at=s.at),
            self.review('reflection-one', 1, 'superseded', superseded_by=dict(id='missing', version=1)),
            self.review('reflection-one', 1, 'superseded', superseded_by=dict(id='reflection-one', version=1)),
            self.review('reflection-one', 1, 'accepted')]
        for payload in invalid:
            with self.subTest(payload=payload):
                with self.assertRaises((Conflict, ValidationError)):
                    s.call('review_reflection', payload)
                self.assertEqual(s.engine.audit(), before)
        bad = self.proposal('bad-observation')
        bad['reflection']['observation_ids'] = ['weekly:2026-W44']
        with self.assertRaises(ValidationError):
            s.call('create_reflection', bad)
        self.assertEqual(s.engine.audit(), before)

    def test_corrections_flag_original_proposal_without_rebinding_evidence(self):
        s = self.s
        s.call('create_reflection', self.proposal())
        old = s.engine.read_object('reflection', 'reflection-one', 1)['object']
        corrected = record('observation', link=False)
        corrected['summary'] = 'Synthetic corrected observation'
        s.call('correct_record', dict(record_id='observation', expected_version=0, replacement=corrected,
            reason='Synthetic correction', decision=decision('d-correct')))
        value = s.engine.read_object('reflection', 'reflection-one', 1)
        self.assertEqual(value['object'], old)
        self.assertIn('observation:observation', value['validity']['changed'])
        self.assertTrue(s.engine.audit()['ok'])

    def test_cycle_and_stale_decision_rejected(self):
        s = self.s
        s.call('create_reflection', self.proposal())
        s.call('create_reflection', self.proposal('second'))
        s.call('review_reflection', self.review('reflection-one', 1, 'superseded', superseded_by=dict(id='second', version=1)))
        before = s.engine.audit()
        with self.assertRaises(ValidationError):
            s.call('review_reflection', self.review('second', 1, 'superseded', superseded_by=dict(id='reflection-one', version=2)))
        self.assertEqual(s.engine.audit(), before)
        payload = self.review('second', 1, 'rejected')
        payload['decision']['input_snapshot'] = s.engine.context()['input_snapshot']
        s.call('log_training', {'record': record('later', link=False)})
        before = s.engine.audit()
        with self.assertRaises(StaleInputs):
            s.call('review_reflection', payload)
        self.assertEqual(s.engine.audit(), before)

    def test_identical_retry_repairs_projection_without_duplicate_version(self):
        payload = self.proposal()
        payload['decision']['input_snapshot'] = self.s.engine.context()['input_snapshot']
        envelope = dict(action='create_reflection', payload=payload, at=self.s.at,
                        session_id='synthetic', request_id='retry-reflection')
        with patch('athlete_coach.store.os.replace', side_effect=OSError('Synthetic disk failure')):
            with self.assertRaises(OSError):
                self.s.engine.apply(envelope)
        self.assertEqual(self.s.engine.apply(envelope)['version'], 1)
        before = self.s.engine.audit()
        self.assertEqual(self.s.engine.apply(envelope)['version'], 1)
        self.assertEqual(self.s.engine.audit(), before)
        with self.assertRaises(ValidationError):
            self.s.engine.read_object('reflection', 'reflection-one', 2)

    def test_proposal_index_has_recoverable_omissions_and_immutable_projection(self):
        for i in range(21):
            self.s.call('create_reflection', self.proposal('proposal-'+str(i)))
        value = self.s.engine.context(task='strategic')
        self.assertEqual(len(value['reflection_proposals']), 20)
        marker = next(m for m in value['missing_sections'] if m['section']=='reflection_proposals')
        self.assertEqual(marker['count'], 1)
        larger = self.s.engine.context(task='strategic', max_bytes=65536)
        self.assertEqual(len(larger['reflection_proposals']), 21)
        path = self.workspace / 'reflections/proposal-0/1.json'
        self.assertTrue(path.is_file())
        path.write_text('{}', encoding='utf-8')
        with self.assertRaises(Conflict):
            self.s.engine.audit()

    def test_optional_proposal_index_does_not_crowd_out_required_context(self):
        at = '2026-10-26T09:00:00+08:00'
        budget = self.s.engine.context(task='strategic', as_of=at)['budget']['used_bytes'] + 512
        for i in range(5):
            self.s.call('create_reflection', self.proposal('optional-'+str(i)))
        value = self.s.engine.context(task='strategic', as_of=at, max_bytes=budget)
        self.assertLessEqual(value['budget']['used_bytes'], budget)
        self.assertLess(len(value['reflection_proposals']), 5)
        marker = next(m for m in value['missing_sections'] if m['section']=='reflection_proposals')
        self.assertEqual(marker['reason'], 'budget_omitted')


if __name__ == '__main__':
    unittest.main()
