"""Frozen input equivalence is inventory evidence, not behavioral coverage."""
import unittest
import shutil
import test_evaluation as harness


class CoverageTests(unittest.TestCase):
    setUp=harness.EvaluationTests.setUp
    tearDown=harness.EvaluationTests.tearDown
    cli=harness.EvaluationTests.cli
    file=harness.EvaluationTests.file
    prepare=harness.EvaluationTests.prepare

    def test_same_inputs_form_a_prepared_pair_without_claiming_behavior(self):
        self.cli('prepare',self.prepare())
        self.cli('prepare',self.prepare('run-two'))
        coverage=self.cli('report',dict(version=1,run_id='run-one'),code=1)['coverage']
        self.assertEqual(coverage['required_scenarios'],3)
        self.assertEqual(coverage['required_repetitions'],2)
        self.assertEqual(len(coverage['groups']),1)
        self.assertEqual(coverage['groups'][0]['prepared_runs'],['run-one','run-two'])
        self.assertEqual(coverage['groups'][0]['completed_runs'],[])
        self.assertEqual(coverage['status'],'incomplete')
        self.assertFalse(coverage['behavioral_evidence'])

    def test_changed_frozen_event_cannot_fill_an_equivalent_repeat(self):
        self.cli('prepare',self.prepare())
        second=self.prepare('run-two')
        second['events'][0]['message']='Different starting fact'
        self.cli('prepare',second)
        coverage=self.cli('report',dict(version=1,run_id='run-one'),code=1)['coverage']
        self.assertEqual(len(coverage['groups']),2)
        self.assertTrue(all(len(group['prepared_runs'])==1 for group in coverage['groups']))

    def test_equal_source_bytes_at_another_path_do_not_split_repetition(self):
        self.cli('prepare',self.prepare())
        duplicate=self.root/'same-source.txt'
        duplicate.write_bytes(self.source.read_bytes())
        second=self.prepare('run-two')
        second['sources'][0]['path']=str(duplicate)
        self.cli('prepare',second)
        coverage=self.cli('report',dict(version=1,run_id='run-one'),code=1)['coverage']
        self.assertEqual(len(coverage['groups']),1)

    def test_other_runtime_run_is_excluded_from_candidate_inventory(self):
        copied=self.root/'skill-copy'
        shutil.copytree(harness.ROOT,copied,ignore=shutil.ignore_patterns('__pycache__','.git'))
        self.cli_script=copied/'scripts/evaluate.py'
        self.cli('prepare',self.prepare())
        with (copied/'SKILL.md').open('a',encoding='utf-8') as stream:
            stream.write('\nSynthetic new version for a coverage boundary.\n')
        self.cli('prepare',self.prepare('run-two'))
        coverage=self.cli('report',dict(version=1,run_id='run-two'),code=1)['coverage']
        self.assertEqual(coverage['excluded_other_runtime_runs'],['run-one'])
        self.assertEqual(coverage['groups'][0]['prepared_runs'],['run-two'])
