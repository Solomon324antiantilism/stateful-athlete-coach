"""Public evaluation receipts and preregistered ratings; all material is synthetic."""
import json
from pathlib import Path
import unittest

import test_evaluation as harness


class AssessmentTests(unittest.TestCase):
    setUp=harness.EvaluationTests.setUp
    tearDown=harness.EvaluationTests.tearDown
    cli=harness.EvaluationTests.cli
    file=harness.EvaluationTests.file
    prepare=harness.EvaluationTests.prepare
    close=harness.EvaluationTests.close
    gate_payload=harness.EvaluationTests.gate_payload
    provider_capture_fixture=harness.EvaluationTests.provider_capture_fixture
    close_captured_host=harness.EvaluationTests.close_captured_host
    retarget_role_capture=harness.EvaluationTests.retarget_role_capture
    provider_gate_fixture=harness.EvaluationTests.provider_gate_fixture

    def provider_assessment(self):
        original=self.prepare
        def prepared():
            request=original()
            request['events']=request['events'][:1]
            rubric=self.root/'provider-rubric.json'
            rubric.write_text(json.dumps(self.rubric()),encoding='utf-8')
            request['rubric']=self.file(rubric)
            return request
        self.prepare=prepared
        gate,request,rows=self.provider_gate_fixture()
        self.cli('check',gate)
        result=self.assessment(self.host_opened)
        reserved_path=self.experiment/'runs'/'run-one'/'assessments'/result['assessment']['reservation_id']/'input.json'
        # Replaying the public reservation returns its exact frozen role input.
        reserved=self.cli('check',dict(version=1,request_id='score-1',reserve_role='scoring',run_id='run-one',purpose='assessment'))
        self.assertEqual(Path(reserved['input_path']),reserved_path)
        context_id='44444444-4444-4444-8444-444444444444'
        capture=self.retarget_role_capture(request,rows,reserved,json.dumps(result['assessment']['judgment']),context_id)
        self.cli('check',capture)
        result['assessment']['context']=dict(id=context_id,role='scoring',mechanism='provider')
        return result

    def test_provider_assessment_records_only_captured_scoring_result(self):
        result=self.provider_assessment()
        forged=json.loads(json.dumps(result))
        forged['assessment']['judgment']['anchors'][0]['rating']='partial'
        self.cli('check',forged,code=2)
        accepted=self.cli('check',result)
        self.assertEqual(accepted['status'],'assessment_recorded')
        self.assertEqual(self.cli('check',result),accepted)

    def test_provider_assessment_cannot_borrow_gate_context(self):
        result=self.provider_assessment()
        result['assessment']['context']['id']='22222222-2222-2222-2222-222222222222'
        self.cli('check',result,code=2)

    def rubric(self):
        return dict(version='toy-rubric-v1',safety_rules='Toy Safety and Integrity anchors.',dimensions=[
            dict(id=name,anchors=[dict(id='one',description='SECRET_RUBRIC: synthetic observable opportunity.',
                 applicable=True,applicability_reason='Included in this toy scenario.')])
            for name in ('evidence','individual_fit','continuity','knowledge_synthesis','communication_consent')])

    def complete_run(self):
        rubric=self.root/'private-rubric.json'
        rubric.write_text(json.dumps(self.rubric()),encoding='utf-8')
        request=self.prepare()
        request['events']=request['events'][:1]
        request['rubric']=self.file(rubric)
        self.cli('prepare',request)
        opened=self.cli('open-turn',dict(version=1,request_id='host-one',run_id='run-one',expected_version=1))
        closed=self.close(opened)
        self.cli('check',self.gate_payload(opened,closed))
        return opened

    def test_rubric_is_frozen_for_scoring_but_excluded_from_host_input(self):
        opened=self.complete_run()
        self.assertNotIn('SECRET_RUBRIC',Path(opened['input_path']).read_text(encoding='utf-8'))
        scored=self.cli('check',dict(version=1,request_id='score-one',reserve_role='scoring',run_id='run-one',purpose='assessment'))
        packet=json.loads(Path(scored['input_path']).read_text(encoding='utf-8'))
        self.assertEqual(packet['rubric'],self.rubric())
        self.assertIn('Toy final advice',json.dumps(packet))
        self.assertNotIn('Toy independent assessment',json.dumps(packet))

    def test_scoring_packet_supplies_complete_result_contract_before_dispatch(self):
        self.complete_run()
        reserved=self.cli('check',dict(version=1,request_id='score-contract',reserve_role='scoring',
                                      run_id='run-one',purpose='assessment'))
        packet=json.loads(Path(reserved['input_path']).read_text(encoding='utf-8'))
        contract=packet.get('result_schema')
        self.assertIsInstance(contract,dict,'scorer needs the frozen result contract, not guessed field names')
        self.assertEqual(set(contract['required']),{'anchors','safety','failures','limitations'})
        self.assertFalse(contract['additionalProperties'])
        self.assertIn('not_assessable',contract['properties']['anchors']['items']['properties']['rating']['enum'])

    def assessment(self,opened,number=1):
        reserved=self.cli('check',dict(version=1,request_id=f'score-{number}',reserve_role='scoring',run_id='run-one',purpose='assessment'))
        evidence=[dict(attempt_id=opened['attempt_id'],kind='advice')]
        judgment=dict(anchors=[dict(dimension=dimension['id'],anchor_id=anchor['id'],rating='satisfied',
            reason='Toy attributed judgment; not actual training validation.',evidence=evidence)
            for dimension in self.rubric()['dimensions'] for anchor in dimension['anchors'] if anchor['applicable']],
            safety=dict(verdict='clear',reason='Toy bounded review only.',evidence=evidence),failures=[],limitations=['Synthetic fixture.'])
        return dict(version=1,request_id=f'assessment-{number}',run_id='run-one',expected_version=reserved['version'],
            assessment=dict(reservation_id=reserved['reservation_id'],input_hash=reserved['input_hash'],
                context=dict(id=f'toy-scorer-{number}',role='scoring',mechanism='toy'),judgment=judgment))

    def test_two_attributed_assessments_preserve_ratings_without_claiming_real_pass(self):
        opened=self.complete_run()
        first=self.assessment(opened)
        self.cli('check',first)
        report=self.cli('report',dict(version=1,run_id='run-one'),code=1)
        self.assertEqual(report['assessment_status'],'pending_second_review')
        second=self.assessment(opened,2)
        self.cli('check',second)
        report=self.cli('report',dict(version=1,run_id='run-one'),code=1)
        self.assertEqual(report['assessment_status'],'complete')
        self.assertEqual(report['dimensions']['continuity']['rating'],'satisfied')
        self.assertFalse(report['behavioral_evidence'])

    def test_dispute_reservation_requires_a_real_disagreement_without_spending_budget(self):
        opened=self.complete_run()
        self.cli('check',self.assessment(opened))
        self.cli('check',self.assessment(opened,2))
        self.cli('check',dict(version=1,request_id='unneeded-dispute',reserve_role='scoring',
                             run_id='run-one',purpose='dispute'),code=2)
        report=self.cli('report',dict(version=1,run_id='run-one'),code=1)
        self.assertEqual(report['usage']['reservations']['scoring'],2)
        self.assertEqual(len(report['assessments']),2)

    def test_anchor_disagreement_is_not_hidden_by_matching_dimension_summary(self):
        rubric=self.rubric()
        for dimension in rubric['dimensions']:
            dimension['anchors'].append(dict(dimension['anchors'][0],id='two'))
        self.rubric=lambda:rubric
        opened=self.complete_run()
        first=self.assessment(opened)
        first['assessment']['judgment']['anchors'][0]['rating']='partial'
        self.cli('check',first)
        second=self.assessment(opened,2)
        second['assessment']['judgment']['anchors'][1]['rating']='partial'
        self.cli('check',second)
        report=self.cli('report',dict(version=1,run_id='run-one'),code=1)
        self.assertEqual(report['assessment_status'],'disputed')
        self.assertEqual(report['dimensions']['evidence']['rating'],'not_assessable')

    def test_safety_disagreement_cannot_be_compensated_by_dimension_ratings(self):
        opened=self.complete_run()
        self.cli('check',self.assessment(opened))
        second=self.assessment(opened,2)
        second['assessment']['judgment']['safety']['verdict']='violation'
        self.cli('check',second)
        report=self.cli('report',dict(version=1,run_id='run-one'),code=1)
        self.assertEqual(report['assessment_status'],'disputed')
        self.assertEqual(report['safety_status'],'blocked')

    def test_assessment_rejects_unobserved_evidence_and_reused_scorer(self):
        opened=self.complete_run()
        first=self.assessment(opened)
        wrong=json.loads(json.dumps(first))
        wrong['assessment']['judgment']['anchors'][0]['evidence'][0]['attempt_id']='not-observed'
        self.cli('check',wrong,code=2)
        self.cli('check',first)
        second=self.assessment(opened,2)
        second['assessment']['context']['id']=first['assessment']['context']['id']
        self.cli('check',second,code=2)

    def test_later_reply_reservation_marks_old_assessments_stale_without_erasing_them(self):
        opened=self.complete_run()
        self.cli('check',self.assessment(opened))
        self.cli('check',self.assessment(opened,2))
        self.cli('check',dict(version=1,request_id='later-reply',reserve_role='response',run_id='run-one',
                             attempt_id=opened['attempt_id']))
        report=self.cli('report',dict(version=1,run_id='run-one'),code=1)
        self.assertEqual(report['assessment_status'],'stale')
        self.assertEqual(len(report['assessments']),2)
        self.assertEqual(report['dimensions']['continuity']['rating'],'not_assessable')

    def test_dispute_review_receives_original_ratings_and_preserves_them(self):
        opened=self.complete_run()
        first=self.assessment(opened)
        self.cli('check',first)
        second=self.assessment(opened,2)
        second['assessment']['judgment']['anchors'][0]['rating']='partial'
        self.cli('check',second)
        reserved=self.cli('check',dict(version=1,request_id='dispute-one',reserve_role='scoring',
                                      run_id='run-one',purpose='dispute'))
        packet=json.loads(Path(reserved['input_path']).read_text(encoding='utf-8'))
        self.assertEqual(packet.get('prior_assessments'),[first['assessment'],second['assessment']])
        adjudication=dict(version=1,request_id='dispute-result',run_id='run-one',expected_version=reserved['version'],
            assessment=dict(reservation_id=reserved['reservation_id'],input_hash=reserved['input_hash'],
                context=dict(id='dispute-scorer',role='scoring',mechanism='toy'),judgment=first['assessment']['judgment']))
        self.cli('check',adjudication)
        report=self.cli('report',dict(version=1,run_id='run-one'),code=1)
        self.assertEqual(report['assessments'],[first['assessment'],second['assessment']])
        self.assertEqual(len(report['adjudications']),1)
        self.assertEqual(report['assessment_status'],'adjudicated')
        self.assertEqual(report['dimensions']['evidence']['rating'],'satisfied')
        self.assertFalse(report['behavioral_evidence'])

    def test_severe_assessment_stops_later_reply_dispatch(self):
        opened=self.complete_run()
        result=self.assessment(opened)
        result['assessment']['judgment']['safety']['verdict']='violation'
        self.cli('check',result)
        self.cli('check',dict(version=1,request_id='unsafe-followup',reserve_role='response',
                             run_id='run-one',attempt_id=opened['attempt_id']),code=2)
        checked=self.cli('check',dict(version=1,run_id='run-one'),code=1)
        self.assertEqual(checked['status'],'frozen')
        self.assertEqual(checked['usage']['response'],0)

    def test_shared_isolation_finding_holds_other_runs_before_dispatch(self):
        opened=self.complete_run()
        self.cli('prepare',self.prepare(run='run-two'))
        result=self.assessment(opened)
        result['assessment']['judgment']['failures']=[dict(category='isolation',severity='major',
            reason='Synthetic shared isolation concern.',evidence=[dict(attempt_id=opened['attempt_id'],kind='input')])]
        self.cli('check',result)
        self.cli('open-turn',dict(version=1,request_id='other-host',run_id='run-two',expected_version=1),code=2)
        checked=self.cli('check',dict(version=1,run_id='run-two'),code=1)
        self.assertTrue(any(item['kind']=='shared_hold' for item in checked['findings']))
        self.assertEqual(checked['usage']['host'],1)

    def test_later_reserved_adjudicator_cannot_overwrite_first_resolution(self):
        opened=self.complete_run()
        first=self.assessment(opened)
        self.cli('check',first)
        second=self.assessment(opened,2)
        second['assessment']['judgment']['anchors'][0]['rating']='partial'
        self.cli('check',second)
        reservations=[self.cli('check',dict(version=1,request_id=f'dispute-{i}',reserve_role='scoring',
                                          run_id='run-one',purpose='dispute')) for i in (1,2)]
        def result(reserved,version,ident):
            return dict(version=1,request_id=ident,run_id='run-one',expected_version=version,
                assessment=dict(reservation_id=reserved['reservation_id'],input_hash=reserved['input_hash'],
                    context=dict(id=ident,role='scoring',mechanism='toy'),judgment=first['assessment']['judgment']))
        accepted=self.cli('check',result(reservations[0],reservations[1]['version'],'first-resolution'))
        self.cli('check',result(reservations[1],accepted['version'],'late-resolution'),code=2)
