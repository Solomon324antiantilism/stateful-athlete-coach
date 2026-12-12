"""Public CLI recovery tests use synthetic provider records, never real pilot evidence."""
import hashlib
import json
from pathlib import Path
import unittest

import test_evaluation as harness


def platform_hash(value):
    return hashlib.sha256(json.dumps(value,ensure_ascii=False,sort_keys=True,
        separators=(',',':'),allow_nan=False).encode('utf-8')).hexdigest()


class RecoveryTests(unittest.TestCase):
    setUp = harness.EvaluationTests.setUp
    tearDown = harness.EvaluationTests.tearDown
    file = harness.EvaluationTests.file
    cli = harness.EvaluationTests.cli
    prepare = harness.EvaluationTests.prepare
    provider_capture_fixture = harness.EvaluationTests.provider_capture_fixture
    retarget_role_capture = harness.EvaluationTests.retarget_role_capture

    def revision_request(self):
        old=json.loads((self.root/'request-1.json').read_text(encoding='utf-8'))['platform']
        new=dict(old,cli_version='fixture-2')
        review=self.root/'review.json'
        review.write_text(json.dumps(dict(previous_platform_hash=platform_hash(old),
            platform_hash=platform_hash(new),decision='approve',reason='Synthetic review only.')),encoding='utf-8')
        return dict(version=1,request_id='revise-platform',revise_platform=dict(
            expected_platform_hash=platform_hash(old),platform=new,
            reason='Retain failed preparation and correct fixture launcher baseline.',review=self.file(review)))

    def test_pre_run_revision_preserves_held_capture_prompt_and_spent_budget(self):
        capture,log,rows=self.provider_capture_fixture(input_text='Create a synthetic scenario.')
        rows[0]['payload']['cli_version']='fixture-unexpected'
        log.write_text(''.join(json.dumps(row)+'\n' for row in rows),encoding='utf-8')
        capture['capture_context']['provider_log']=self.file(log)
        held=self.cli('check',capture,code=1)
        prompt=next((self.experiment/'roles').glob('*/prompt.txt'))
        before=prompt.read_bytes()
        request=self.revision_request()
        revised=self.cli('check',request)
        self.assertEqual(revised['status'],'platform_revised')
        self.assertEqual(revised['usage'],dict(preparation=1,host=0,gate=0,response=0,scoring=0))
        self.assertEqual(revised,self.cli('check',request))
        self.assertEqual(held,self.cli('check',capture,code=1))
        self.assertEqual(prompt.read_bytes(),before)
        reserved=self.cli('check',dict(version=1,request_id='preflight',reserve_role='preparation',
            scenario_id='toy',purpose='preflight',input_text='Independently assess the held draft.'))
        self.assertEqual(reserved['usage']['preparation'],2)
        self.assertEqual(reserved['platform_revision'],2)
        self.assertEqual(reserved['platform_hash'],platform_hash(request['revise_platform']['platform']))
        self.cli('check',dict(version=1,request_id='no-third-prep',reserve_role='preparation',
            scenario_id='toy',purpose='repair'),code=2)


    def test_complete_schema_input_at_limit_is_frozen_and_over_limit_spends_nothing(self):
        schema=self.schema.read_text(encoding='utf-8')
        instruction=schema+'x'*(999999-len(schema))+'尾'
        capture,_,rows=self.provider_capture_fixture(input_text=instruction)
        self.assertEqual(json.loads(rows[7]['payload']['content'][0]['text'].split('\n',1)[1])['input_text'],instruction)
        self.assertEqual(self.cli('check',capture)['status'],'verified')
        request=dict(version=1,request_id='oversized',reserve_role='preparation',scenario_id='toy',
            purpose='preflight',input_text=instruction+'x')
        self.cli('check',request,code=2)
        accepted=self.cli('check',dict(request,request_id='within-budget',input_text='Preflight.'))
        self.assertEqual(accepted['usage']['preparation'],2)


    def test_revision_rejects_wrong_hash_missing_or_mismatched_review_and_second_change(self):
        capture,_,_=self.provider_capture_fixture()
        self.cli('check',capture)
        request=self.revision_request()
        wrong=json.loads(json.dumps(request))
        wrong['revise_platform']['expected_platform_hash']='0'*64
        self.cli('check',wrong,code=2)
        missing=json.loads(json.dumps(request));del missing['revise_platform']['review']
        self.cli('check',missing,code=2)
        path=self.root/'review.json'
        review=json.loads(path.read_text(encoding='utf-8'))
        path.write_text(json.dumps(dict(review,platform_hash='0'*64)),encoding='utf-8')
        bad=json.loads(json.dumps(request));bad['revise_platform']['review']=self.file(path)
        self.cli('check',bad,code=2)
        path.write_text(json.dumps(review),encoding='utf-8')
        request['revise_platform']['review']=self.file(path)
        revised=self.cli('check',request)
        self.assertEqual(revised['usage']['preparation'],1)
        second=json.loads(json.dumps(request));second['request_id']='second-revision'
        second['revise_platform']['expected_platform_hash']=revised['platform_hash']
        second['revise_platform']['platform']['cli_version']='fixture-3'
        path.write_text(json.dumps(dict(review,previous_platform_hash=revised['platform_hash'],
            platform_hash=platform_hash(second['revise_platform']['platform']))),encoding='utf-8')
        second['revise_platform']['review']=self.file(path)
        self.cli('check',second,code=2)
        self.assertEqual(revised,self.cli('check',request))

    def test_revision_rejects_uncaptured_reservation_then_accepts_resolved_completion(self):
        capture,_,_=self.provider_capture_fixture()
        request=self.revision_request()
        self.cli('check',request,code=2)
        self.cli('check',capture)
        self.assertEqual(self.cli('check',request)['usage']['preparation'],1)

    def test_revision_rejects_uncertain_completion_and_preserves_spending(self):
        capture,_,_=self.provider_capture_fixture()
        completion=self.root/'provider-completion.json'
        completion.write_text(json.dumps(dict(exit_code=0,timed_out=True)),encoding='utf-8')
        capture['capture_context']['completion']=self.file(completion)
        self.cli('check',capture,code=1)
        self.cli('check',self.revision_request(),code=2)
        reserved=self.cli('check',dict(version=1,request_id='second-synthetic',reserve_role='preparation',
            scenario_id='other',purpose='create',input_text='Synthetic only.'))
        self.assertEqual(reserved['usage']['preparation'],2)
        self.assertEqual(reserved['platform_revision'],1)

    def test_revision_is_rejected_after_a_run_is_prepared(self):
        capture,_,_=self.provider_capture_fixture()
        self.cli('check',capture)
        self.cli('prepare',self.prepare())
        self.cli('check',self.revision_request(),code=2)
        checked=self.cli('check',dict(version=1,run_id='run-one'),code=1)
        self.assertEqual(checked['status'],'ready')
        self.assertEqual(checked['usage']['preparation'],1)

    def test_large_input_capture_rejects_even_one_appended_character(self):
        instruction=self.schema.read_text(encoding='utf-8')+'Frozen end.'
        capture,log,rows=self.provider_capture_fixture(input_text=instruction)
        rows[7]['payload']['content'][0]['text']+='!'
        log.write_text(''.join(json.dumps(row)+'\n' for row in rows),encoding='utf-8')
        capture['capture_context']['provider_log']=self.file(log)
        result=self.cli('check',capture,code=1)
        self.assertIn('complete visible inputs differ from frozen platform and role prompt',result['findings'])

    def test_future_capture_uses_revised_platform_and_retains_original_result(self):
        capture,_,rows=self.provider_capture_fixture()
        original=self.cli('check',capture)
        revised=self.cli('check',self.revision_request())
        reserved=self.cli('check',dict(version=1,request_id='new-context',reserve_role='preparation',
            scenario_id='toy',purpose='preflight',input_text='Synthetic preflight.'))
        prompt=json.loads(Path(reserved['prompt_path']).read_text(encoding='utf-8').split('\n',1)[1])
        self.assertEqual(prompt['platform_hash'],revised['platform_hash'])
        self.assertEqual(prompt['platform_revision'],2)
        rows[0]['payload']['cli_version']='fixture-2'
        next_capture=self.retarget_role_capture(capture,rows,reserved,'NEW-PLATFORM',
            '22222222-2222-4222-8222-222222222222')
        self.assertEqual(self.cli('check',next_capture)['status'],'verified')
        self.assertEqual(original,self.cli('check',capture))


if __name__=='__main__':
    unittest.main()
