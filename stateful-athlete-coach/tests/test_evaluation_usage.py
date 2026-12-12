"""Observed provider consumption is separate from coaching evidence and budgets."""
import unittest
import json
from pathlib import Path
import test_evaluation as harness


class UsageTests(unittest.TestCase):
    setUp=harness.EvaluationTests.setUp
    tearDown=harness.EvaluationTests.tearDown
    cli=harness.EvaluationTests.cli
    file=harness.EvaluationTests.file
    prepare=harness.EvaluationTests.prepare
    provider_capture_fixture=harness.EvaluationTests.provider_capture_fixture

    def test_report_retains_verified_provider_token_counts_and_duration(self):
        request,_,_=self.provider_capture_fixture()
        self.cli('check',request)
        self.cli('prepare',self.prepare())
        report=self.cli('report',dict(version=1,run_id='run-one'),code=1)
        self.assertEqual(report['usage']['tokens'],dict(input_tokens=25,output_tokens=2,total_tokens=27))
        self.assertEqual(report['usage']['elapsed_seconds'],1)
        self.assertEqual(report['usage']['scope'],'batch')
        self.assertFalse(report['behavioral_evidence'])

    def test_unobserved_reserved_call_keeps_total_unknown_and_spent(self):
        request,_,_=self.provider_capture_fixture()
        self.cli('check',request)
        self.cli('prepare',self.prepare())
        self.cli('check',dict(version=1,request_id='second-preparation',reserve_role='preparation',scenario_id='toy',purpose='preflight'))
        report=self.cli('report',dict(version=1,run_id='run-one'),code=1)
        self.assertEqual(report['usage']['reservations']['preparation'],2)
        self.assertIsNone(report['usage']['tokens'])
        self.assertIsNone(report['usage']['elapsed_seconds'])
        self.assertEqual(report['usage']['observed_tokens']['total_tokens'],27)
        self.assertEqual(report['usage']['unknown_token_invocations'],1)

    def test_invalid_token_type_is_unknown_not_zero_or_integer(self):
        request,_,_=self.provider_capture_fixture()
        path=Path(request['capture_context']['stdout']['path'])
        rows=[json.loads(line) for line in path.read_text(encoding='utf-8').splitlines()]
        rows[-1]['usage']['input_tokens']=True
        path.write_text(''.join(json.dumps(row)+'\n' for row in rows),encoding='utf-8')
        request['capture_context']['stdout']=self.file(path)
        self.cli('check',request)
        self.cli('prepare',self.prepare())
        usage=self.cli('report',dict(version=1,run_id='run-one'),code=1)['usage']
        self.assertIsNone(usage['tokens'])
        self.assertEqual(usage['unknown_token_invocations'],1)
        self.assertEqual(usage['elapsed_seconds'],1)

    def test_held_source_cannot_supply_verified_usage(self):
        request,path,rows=self.provider_capture_fixture()
        rows[7]['payload']['content'][0]['text']='Different synthetic input'
        path.write_text(''.join(json.dumps(row)+'\n' for row in rows),encoding='utf-8')
        request['capture_context']['provider_log']=self.file(path)
        self.cli('check',request,code=1)
        self.cli('prepare',self.prepare())
        usage=self.cli('report',dict(version=1,run_id='run-one'),code=1)['usage']
        self.assertEqual(usage['reservations']['preparation'],1)
        self.assertIsNone(usage['tokens'])
        self.assertIsNone(usage['elapsed_seconds'])
        self.assertEqual(usage['observations'][0]['capture_status'],'hold')
