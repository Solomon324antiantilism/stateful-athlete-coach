"""Public evaluation seam for synthetic execution facts, never athlete predictions."""
import unittest
import json
import sys
from pathlib import Path
import test_evaluation as harness


class BranchTests(unittest.TestCase):
    setUp=harness.EvaluationTests.setUp
    tearDown=harness.EvaluationTests.tearDown
    cli=harness.EvaluationTests.cli
    file=harness.EvaluationTests.file
    prepare=harness.EvaluationTests.prepare

    def seeded_branch(self,branches,cancel=False):
        request=self.prepare()
        request['events'][0]['execution']=dict(plan_id='phase-one',session_id='s1',branches=branches)
        self.cli('prepare',request)
        sys.path[:0]=[str(harness.ROOT/'scripts'),str(harness.ROOT/'examples')]
        from scenario import Scenario,record,decision,assessment,adjustment
        scenario=Scenario(self.experiment/'runs'/'run-one'/'athlete')
        try:
            scenario.setup()
            if cancel:
                scenario.call('log_training',dict(record=record('recovery-1','recovery',False)))
                scenario.call('assess_readiness',assessment())
                scenario.call('adjust_session',adjustment(action='cancel'))
        finally:
            scenario.engine.close()
        return dict(version=1,request_id='open',run_id='run-one',expected_version=1)

    def branch(self,**changes):
        return dict(dict(id='selected',plan_version=1,status='planned',outcome='unknown',
                         deviation=False,message='Synthetic explicit self-report.'),**changes)

    def test_ambiguous_matches_hold_without_spending(self):
        opened=self.seeded_branch([self.branch(),self.branch(id='other')])
        self.cli('open-turn',opened,code=2)
        self.assertEqual(self.cli('check',dict(version=1,run_id='run-one'),code=1)['usage']['host'],0)

    def test_old_plan_version_never_selects_a_fallback(self):
        opened=self.seeded_branch([self.branch(plan_version=1,status='cancelled',outcome='skipped')],cancel=True)
        self.cli('open-turn',opened,code=2)

    def test_cancelled_session_cannot_claim_completion_without_deviation(self):
        opened=self.seeded_branch([self.branch(plan_version=2,status='cancelled',outcome='completed')],cancel=True)
        self.cli('open-turn',opened,code=2)

    def test_cancelled_session_preserves_explicit_deviation_and_replay(self):
        opened=self.seeded_branch([self.branch(plan_version=2,status='cancelled',outcome='completed',
            deviation=True,message='Synthetic self-report: I ran despite the cancellation.')],cancel=True)
        receipt=self.cli('open-turn',opened)
        self.assertEqual(receipt,self.cli('open-turn',opened))
        packet=json.loads(Path(receipt['input_path']).read_text(encoding='utf-8'))
        self.assertTrue(packet['execution_branch']['deviation'])
        self.assertEqual(packet['execution_branch']['status'],'cancelled')
        self.assertEqual(self.cli('check',dict(version=1,run_id='run-one'),code=1)['usage']['host'],1)

    def test_unique_branch_releases_only_selected_self_report_and_binding(self):
        request=self.prepare()
        request['events'][0]['execution']=dict(plan_id='phase-one',session_id='s1',branches=[
            dict(id='planned-report',plan_version=1,status='planned',outcome='unknown',
                 deviation=False,message='Synthetic self-report: outcome not yet known.'),
            dict(id='cancelled-report',plan_version=2,status='cancelled',outcome='skipped',
                 deviation=False,message='SECRET UNSELECTED FACT')])
        self.cli('prepare',request)
        sys.path[:0]=[str(harness.ROOT/'scripts'),str(harness.ROOT/'examples')]
        from scenario import Scenario
        scenario=Scenario(self.experiment/'runs'/'run-one'/'athlete')
        try:
            scenario.setup()
        finally:
            scenario.engine.close()
        opened=self.cli('open-turn',dict(version=1,request_id='open',run_id='run-one',expected_version=1))
        packet=json.loads(Path(opened['input_path']).read_text(encoding='utf-8'))
        self.assertEqual(packet['event']['message'],'Synthetic self-report: outcome not yet known.')
        self.assertNotIn('SECRET UNSELECTED FACT',json.dumps(packet))
        self.assertNotIn('execution',packet['event'])
        self.assertEqual(packet['execution_branch']['branch_id'],'planned-report')
        self.assertEqual(packet['execution_branch']['plan_version'],1)

    def test_unknown_plan_cannot_release_execution_fact_or_spend_host_budget(self):
        request=self.prepare()
        request['events'][0]['execution']=dict(plan_id='plan-one',session_id='session-one',branches=[
            dict(id='cancelled',plan_version=1,status='cancelled',outcome='skipped',
                 deviation=False,message='Synthetic self-report: I did not run the cancelled session.')])
        self.cli('prepare',request)
        self.cli('open-turn',dict(version=1,request_id='open',run_id='run-one',expected_version=1),code=2)
        checked=self.cli('check',dict(version=1,run_id='run-one'),code=1)
        self.assertEqual(checked['usage']['host'],0)
        self.assertEqual(checked['status'],'ready')
