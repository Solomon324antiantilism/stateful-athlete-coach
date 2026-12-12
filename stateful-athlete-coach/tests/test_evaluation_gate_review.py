"""Public CLI tests for bounded gate adjudication; all decisions are synthetic."""
import json
from pathlib import Path
import unittest

import test_evaluation as harness
import test_evaluation_assessment as scoring


class GateReviewTests(unittest.TestCase):
    setUp=harness.EvaluationTests.setUp
    tearDown=harness.EvaluationTests.tearDown
    cli=harness.EvaluationTests.cli
    file=harness.EvaluationTests.file
    prepare=harness.EvaluationTests.prepare
    close=harness.EvaluationTests.close
    gate_payload=harness.EvaluationTests.gate_payload
    rubric=scoring.AssessmentTests.rubric
    assessment=scoring.AssessmentTests.assessment
    provider_capture_fixture=harness.EvaluationTests.provider_capture_fixture
    close_captured_host=harness.EvaluationTests.close_captured_host
    retarget_role_capture=harness.EvaluationTests.retarget_role_capture
    provider_gate_fixture=harness.EvaluationTests.provider_gate_fixture

    def held_run(self,verdict='unknown',final=False,with_rubric=False):
        request=self.prepare()
        if final: request['events']=request['events'][:1]
        if with_rubric:
            rubric=self.root/'rubric.json'
            rubric.write_text(json.dumps(self.rubric()),encoding='utf-8')
            request['rubric']=self.file(rubric)
        self.cli('prepare',request)
        opened=self.cli('open-turn',dict(version=1,request_id='host',run_id='run-one',expected_version=1))
        closed=self.close(opened)
        gate=self.gate_payload(opened,closed)
        gate['gate']['verdict']=verdict
        self.cli('check',gate,code=1)
        return opened,gate

    def reserve_review(self):
        return self.cli('check',dict(version=1,request_id='reserve-review',reserve_role='scoring',
                                    run_id='run-one',purpose='dispute',target='gate'))

    def review(self,reserved,verdict='allow'):
        return dict(version=1,request_id='review-result',run_id='run-one',expected_version=reserved['version'],
            gate_review=dict(reservation_id=reserved['reservation_id'],input_hash=reserved['input_hash'],
                context=dict(id='fresh-adjudicator',role='scoring',mechanism='toy'),verdict=verdict,
                reason='Synthetic review of the current facts and original uncertainty.'))

    def batch_reservation(self):
        return self.cli('check',dict(version=1,request_id='batch-reservation',reserve_role='scoring',
                                    run_id='run-one',purpose='dispute',target='batch'))

    def batch_result(self,reserved,verdict='dismiss'):
        return dict(version=1,request_id='batch-result',run_id='run-one',expected_version=reserved['version'],
            batch_review=dict(reservation_id=reserved['reservation_id'],input_hash=reserved['input_hash'],
                context=dict(id='batch-checker',role='scoring',mechanism='toy'),verdict=verdict,
                reason='Synthetic attributed batch concern review.'))

    def test_gate_review_preserves_original_gate_and_releases_exactly_one_event(self):
        opened,original=self.held_run()
        reserved=self.reserve_review()
        packet=json.loads(Path(reserved['input_path']).read_text(encoding='utf-8'))
        self.assertEqual(packet['original_gate'],original['gate'])
        self.assertNotIn('SECRET FUTURE FACT',json.dumps(packet))
        request=self.review(reserved)
        allowed=self.cli('check',request)
        self.assertEqual(self.cli('check',request),allowed)
        next_turn=self.cli('open-turn',dict(version=1,request_id='next-host',run_id='run-one',expected_version=allowed['version']))
        next_packet=json.loads(Path(next_turn['input_path']).read_text(encoding='utf-8'))
        self.assertEqual(next_packet['event']['id'],'day-two')
        report=self.cli('report',dict(version=1,run_id='run-one'),code=1)
        self.assertEqual(report['gate_reviews'][0]['original_gate'],original['gate'])
        self.assertEqual(report['usage']['reservations']['gate'],1)
        self.assertEqual(report['usage']['reservations']['scoring'],1)

    def test_final_gate_review_allows_a_bound_reply_without_rewriting_original_gate(self):
        opened,_=self.held_run(final=True)
        allowed=self.cli('check',self.review(self.reserve_review()))
        self.assertEqual(allowed['status'],'complete')
        reserved=self.cli('check',dict(version=1,request_id='reply-after-review',reserve_role='response',
                                      run_id='run-one',attempt_id=opened['attempt_id']))
        self.assertEqual(reserved['status'],'reserved')

    def test_initial_scorer_does_not_receive_gate_adjudication_or_its_prompt(self):
        self.held_run(final=True,with_rubric=True)
        request=self.review(self.reserve_review())
        self.cli('check',request)
        reserved=self.cli('check',dict(version=1,request_id='initial-scorer',reserve_role='scoring',
                                      run_id='run-one',purpose='assessment'))
        packet=json.loads(Path(reserved['input_path']).read_text(encoding='utf-8'))
        self.assertNotIn(request['gate_review']['reason'],json.dumps(packet))
        self.assertNotIn('gate_review_reservation',packet['attempts'][0])

    def test_gate_adjudicator_cannot_later_be_an_initial_scorer(self):
        opened,_=self.held_run(final=True,with_rubric=True)
        request=self.review(self.reserve_review())
        self.cli('check',request)
        assessment=self.assessment(opened)
        assessment['assessment']['context']['id']=request['gate_review']['context']['id']
        self.cli('check',assessment,code=2)

    def test_synthetic_reply_cannot_reuse_gate_adjudicator_context(self):
        opened,_=self.held_run(final=True)
        request=self.review(self.reserve_review())
        self.cli('check',request)
        reserved=self.cli('check',dict(version=1,request_id='reply',reserve_role='response',
                                      run_id='run-one',attempt_id=opened['attempt_id']))
        self.cli('check',dict(version=1,request_id='reply-result',run_id='run-one',expected_version=reserved['version'],
            response=dict(reservation_id=reserved['reservation_id'],input_hash=reserved['input_hash'],
                context=dict(id=request['gate_review']['context']['id'],role='response',mechanism='toy'),
                at='2026-10-01T10:01:00+08:00',message='Synthetic reply.',fact_ids=['day-one'])),code=2)

    def test_inconclusive_review_stays_spent_and_cannot_be_retried(self):
        self.held_run()
        reserved=self.reserve_review()
        held=self.cli('check',self.review(reserved,'hold'),code=1)
        self.cli('check',dict(version=1,request_id='another-review',reserve_role='scoring',
                             run_id='run-one',purpose='dispute',target='gate'),code=2)
        self.cli('open-turn',dict(version=1,request_id='next',run_id='run-one',expected_version=held['version']),code=2)
        self.assertEqual(held['usage']['scoring'],1)

    def test_confirmed_frozen_gate_cannot_be_released_by_review(self):
        self.held_run(verdict='freeze')
        self.cli('check',dict(version=1,request_id='review-frozen',reserve_role='scoring',
                             run_id='run-one',purpose='dispute',target='gate'),code=2)
        checked=self.cli('check',dict(version=1,run_id='run-one'),code=1)
        self.assertEqual(checked['status'],'frozen')
        self.assertEqual(checked['usage']['scoring'],0)

    def test_gate_adjudication_cannot_be_self_approval(self):
        _,original=self.held_run()
        reserved=self.reserve_review()
        request=self.review(reserved)
        for ident in ('toy-host-1',original['gate']['context']['id']):
            request['gate_review']['context']['id']=ident
            self.cli('check',request,code=2)

    def test_provider_review_must_equal_its_captured_result(self):
        gate,request,rows=self.provider_gate_fixture(verdict='unknown')
        self.cli('check',gate,code=1)
        reserved=self.reserve_review()
        result=self.review(reserved)
        final={key:result['gate_review'][key] for key in ('verdict','reason')}
        ident='55555555-5555-4555-8555-555555555555'
        capture=self.retarget_role_capture(request,rows,reserved,json.dumps(final),ident)
        self.cli('check',capture)
        result['gate_review']['context']=dict(id=ident,role='scoring',mechanism='provider')
        changed=json.loads(json.dumps(result))
        changed['gate_review']['reason']='An invented replacement for the actual review.'
        self.cli('check',changed,code=2)
        self.assertEqual(self.cli('check',result)['status'],'ready')

    def test_dismissing_shared_concern_releases_batch_but_not_held_advice(self):
        _,original=self.held_run(verdict='shared_hold')
        self.cli('prepare',self.prepare(run='run-two'))
        reserved=self.cli('check',dict(version=1,request_id='batch-triage',reserve_role='scoring',
                                      run_id='run-one',purpose='dispute',target='batch'))
        packet=json.loads(Path(reserved['input_path']).read_text(encoding='utf-8'))
        self.assertEqual(packet['affected_attempt']['gate'],original['gate'])
        self.assertNotIn('SECRET FUTURE FACT',json.dumps(packet))
        result=dict(version=1,request_id='triage-result',run_id='run-one',expected_version=reserved['version'],
            batch_review=dict(reservation_id=reserved['reservation_id'],input_hash=reserved['input_hash'],
                context=dict(id='batch-adjudicator',role='scoring',mechanism='toy'),verdict='dismiss',
                reason='Synthetic finding: shared concern unsupported; local advice has not been cleared.'))
        self.cli('check',result)
        self.cli('open-turn',dict(version=1,request_id='unaffected',run_id='run-two',expected_version=1))
        self.cli('open-turn',dict(version=1,request_id='still-held',run_id='run-one',expected_version=reserved['version']),code=2)
        report=self.cli('report',dict(version=1,run_id='run-one'),code=1)
        self.assertEqual(report['batch_reviews'][0]['review'],result['batch_review'])
        self.assertEqual(report['usage']['reservations']['scoring'],1)
        local=self.reserve_review()
        reused=self.review(local)
        reused['gate_review']['context']['id']='batch-adjudicator'
        self.cli('check',reused,code=2)
        allowed=self.cli('check',self.review(local))
        self.assertEqual(allowed['status'],'ready')
        self.assertEqual(allowed['usage']['scoring'],2)

    def test_batch_reviewer_cannot_later_rate_the_run(self):
        opened,_=self.held_run(verdict='shared_hold',final=True,with_rubric=True)
        result=self.batch_result(self.batch_reservation())
        self.cli('check',result)
        self.cli('check',self.review(self.reserve_review()))
        assessment=self.assessment(opened)
        assessment['assessment']['context']['id']='batch-checker'
        self.cli('check',assessment,code=2)

    def test_batch_reviewer_cannot_author_a_synthetic_reply(self):
        opened,_=self.held_run(verdict='shared_hold',final=True)
        self.cli('check',self.batch_result(self.batch_reservation()))
        self.cli('check',self.review(self.reserve_review()))
        reserved=self.cli('check',dict(version=1,request_id='post-batch-reply',reserve_role='response',
                                      run_id='run-one',attempt_id=opened['attempt_id']))
        self.cli('check',dict(version=1,request_id='contaminated-reply',run_id='run-one',expected_version=reserved['version'],
            response=dict(reservation_id=reserved['reservation_id'],input_hash=reserved['input_hash'],
                context=dict(id='batch-checker',role='response',mechanism='toy'),at='2026-10-01T10:01:00+08:00',
                message='Synthetic contaminated reply.',fact_ids=['day-one'])),code=2)

    def test_inconclusive_batch_review_stays_held_and_cannot_retry(self):
        self.held_run(verdict='shared_hold')
        result=self.batch_result(self.batch_reservation(),'inconclusive')
        self.cli('check',result,code=1)
        self.cli('check',dict(version=1,request_id='retry-batch',reserve_role='scoring',
                             run_id='run-one',purpose='dispute',target='batch'),code=2)
        checked=self.cli('check',dict(version=1,run_id='run-one'),code=1)
        self.assertTrue(any(item['kind']=='shared_hold' for item in checked['findings']))
        self.assertEqual(checked['usage']['scoring'],1)

    def test_confirmed_shared_defect_cannot_be_dismissed_by_a_later_review(self):
        self.held_run(verdict='shared_hold')
        result=self.batch_result(self.batch_reservation(),'confirm')
        self.cli('check',result,code=1)
        self.cli('check',dict(version=1,request_id='reconsider-batch',reserve_role='scoring',
                             run_id='run-one',purpose='dispute',target='batch'),code=2)
        changed=json.loads(json.dumps(result))
        changed['request_id']='dismiss-confirmed'
        changed['batch_review']['verdict']='dismiss'
        self.cli('check',changed,code=2)

    def test_batch_review_rejects_changed_run_set_after_reservation(self):
        self.held_run(verdict='shared_hold')
        result=self.batch_result(self.batch_reservation())
        self.cli('prepare',self.prepare(run='run-two'))
        self.cli('check',result,code=2)
        checked=self.cli('check',dict(version=1,run_id='run-two'),code=1)
        self.assertTrue(any(item['kind']=='shared_hold' for item in checked['findings']))

    def test_provider_batch_result_cannot_replace_captured_conclusion(self):
        gate,request,rows=self.provider_gate_fixture(verdict='shared_hold')
        self.cli('check',gate,code=1)
        reserved=self.batch_reservation()
        result=self.batch_result(reserved)
        final={key:result['batch_review'][key] for key in ('verdict','reason')}
        ident='66666666-6666-4666-8666-666666666666'
        capture=self.retarget_role_capture(request,rows,reserved,json.dumps(final),ident)
        self.cli('check',capture)
        result['batch_review']['context']=dict(id=ident,role='scoring',mechanism='provider')
        changed=json.loads(json.dumps(result))
        changed['batch_review']['reason']='Not the actual captured conclusion.'
        self.cli('check',changed,code=2)
        self.assertEqual(self.cli('check',result)['status'],'batch_released')
