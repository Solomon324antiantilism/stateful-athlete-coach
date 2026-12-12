"""Synthetic CLI checks for pilot guards, not real pilot behavior evidence."""
import unittest
import json

import test_evaluation as harness
import test_evaluation_assessment as scoring
import test_evaluation_gate_review as triage


class PilotModeTests(unittest.TestCase):
    setUp = harness.EvaluationTests.setUp
    tearDown = harness.EvaluationTests.tearDown
    file = harness.EvaluationTests.file
    cli = harness.EvaluationTests.cli
    gate_payload = harness.EvaluationTests.gate_payload
    close_captured_host = harness.EvaluationTests.close_captured_host
    retarget_role_capture = harness.EvaluationTests.retarget_role_capture
    provider_gate_fixture = harness.EvaluationTests.provider_gate_fixture
    provider_response_fixture = harness.EvaluationTests.provider_response_fixture
    provider_assessment = scoring.AssessmentTests.provider_assessment
    rubric = scoring.AssessmentTests.rubric
    assessment = scoring.AssessmentTests.assessment
    reserve_review = triage.GateReviewTests.reserve_review
    review = triage.GateReviewTests.review
    batch_reservation = triage.GateReviewTests.batch_reservation
    batch_result = triage.GateReviewTests.batch_result

    def prepare(self, run='run-one'):
        request = harness.EvaluationTests.prepare(self, run)
        rubric = self.root/'pilot-rubric.json'
        rubric.write_text(json.dumps(self.rubric()), encoding='utf-8')
        request['rubric'] = self.file(rubric)
        request['response_policy'] = dict(version='synthetic-policy',
            rules='Only released facts; undefined answers remain unknown.',
            consent_rule='Respond only to an actually displayed specific proposal.', facts=[])
        return request

    def test_pilot_cannot_prepare_without_preregistered_rubric_or_response_policy(self):
        self.provider_capture_fixture()
        for missing in ('rubric', 'response_policy'):
            with self.subTest(missing=missing):
                request = dict(self.prepare('missing-'+missing.replace('_','-')), mode='pilot')
                del request[missing]
                self.cli('prepare', request, code=2)
        prepared = self.cli('prepare', dict(self.prepare(), mode='pilot'))
        self.assertEqual(prepared['status'], 'ready')

    def provider_capture_fixture(self, **kwargs):
        kwargs.setdefault('mode', 'pilot')
        return harness.EvaluationTests.provider_capture_fixture(self, **kwargs)

    def reject_toy_result(self, receipt, key):
        forged = json.loads(json.dumps(receipt))
        forged[key]['context']['mechanism'] = 'toy'
        self.cli('check', forged, code=2)
        return self.cli('check', receipt)

    def test_pilot_gate_cannot_claim_toy_provenance(self):
        receipt, _, _ = self.provider_gate_fixture()
        self.assertEqual(self.reject_toy_result(receipt, 'gate')['status'], 'ready')

    def test_pilot_response_cannot_claim_toy_provenance(self):
        self.reject_toy_result(self.provider_response_fixture(), 'response')

    def test_pilot_scorer_cannot_claim_toy_provenance(self):
        self.assertEqual(self.reject_toy_result(self.provider_assessment(), 'assessment')['status'],
                         'assessment_recorded')

    def test_pilot_gate_review_requires_captured_provider_result(self):
        self.check_review_provenance('gate_review', 'unknown')

    def test_pilot_batch_review_requires_captured_provider_result(self):
        self.check_review_provenance('batch_review', 'shared_hold')

    def check_review_provenance(self, key, verdict):
        gate, request, rows = self.provider_gate_fixture(verdict=verdict)
        self.cli('check', gate, code=1)
        reserved = self.reserve_review() if key=='gate_review' else self.batch_reservation()
        result = self.review(reserved) if key=='gate_review' else self.batch_result(reserved)
        self.cli('check', result, code=2)
        final = {field:result[key][field] for field in ('verdict','reason')}
        ident = '55555555-5555-4555-8555-555555555555'
        capture = self.retarget_role_capture(request, rows, reserved, json.dumps(final), ident)
        self.cli('check', capture)
        result[key]['context'] = dict(id=ident, role='scoring', mechanism='provider')
        accepted = self.cli('check', result)
        self.assertEqual(accepted['status'], 'ready' if key=='gate_review' else 'batch_released')

    def test_pilot_requires_frozen_platform_and_cannot_downgrade_batch(self):
        request = dict(version=1, request_id='bootstrap', bootstrap=True,
                       batch_id='toy-batch', mode='pilot')
        self.cli('prepare', request, code=2)
        self.provider_capture_fixture(mode='pilot')
        self.cli('prepare', dict(self.prepare(), mode='pilot'))
        self.cli('prepare', self.prepare('downgraded-run'), code=2)

    def test_pilot_rejects_toy_host_without_refunding_reserved_attempt(self):
        capture, _, _ = self.provider_capture_fixture(mode='pilot', host=True)
        opened = self.host_opened
        trace = self.root/'trace.json'
        body = dict(version=1, context=dict(id='fake-host', role='host', mechanism='toy'),
                    input_hash=opened['input_hash'], complete=True, reads=[], operations=[], final='PREPARED')
        trace.write_text(json.dumps(body), encoding='utf-8')
        close = dict(version=1, request_id='close-host', run_id='run-one',
                     expected_version=opened['version'], attempt_id=opened['attempt_id'], trace=self.file(trace))
        self.cli('close-turn', close, code=2)
        checked = self.cli('check', dict(version=1, run_id='run-one'), code=1)
        self.assertEqual(checked['usage']['host'], 1)
        self.assertEqual(checked['status'], 'reserved')
        self.cli('check', capture)
        body['context'] = dict(id=capture['capture_context']['context_id'], role='host', mechanism='provider')
        trace.write_text(json.dumps(body), encoding='utf-8')
        closed = self.cli('close-turn', dict(close, trace=self.file(trace)))
        self.assertEqual(closed['status'], 'pending-gate')


if __name__ == '__main__':
    unittest.main()
