import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / 'scripts'), str(ROOT / 'examples')]
from scenario import Scenario, soul, decision, record, assessment, plan, session, model
from athlete_coach.schema import ValidationError
from athlete_coach.engine import Engine
from athlete_coach.store import digest
from scenario import seed_nodes


class TaskContextTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(dir=ROOT.parent / '.evaluation')
        self.workspace = Path(self.temp.name) / 'athlete'
        self.scenario = Scenario(self.workspace).setup()

    def tearDown(self):
        self.scenario.engine.close()
        self.temp.cleanup()

    def cli(self, *args):
        return subprocess.run([sys.executable, '-B', '-X', 'utf8', str(ROOT / 'scripts/coach.py'),
                               '--workspace', str(self.workspace), *args], capture_output=True)

    def test_chinese_safety_envelope_fails_closed_when_budget_is_insufficient(self):
        changed = soul()
        changed['constraints'].append('未经复核不可恢复跑步。' * 600)
        self.scenario.call('update_soul', dict(expected_version=1, soul=changed,
                                             decision=decision('d-long-safety')))
        before = self.scenario.engine.audit()
        result = self.cli('context', '--task', 'daily', '--as-of', '2026-10-26T09:00:00+08:00',
                          '--max-bytes', '100')
        self.assertEqual(result.returncode, 2)
        self.assertEqual(result.stdout, b'')
        self.assertLessEqual(len(result.stderr), 4096)
        error = json.loads(result.stderr)
        self.assertEqual(error['error'], 'budget_exceeded')
        self.assertGreater(error['required_bytes'], 100)
        self.assertEqual(before, self.scenario.engine.audit())

    def test_success_is_byte_exact_stable_and_optional_lists_are_bounded(self):
        self.scenario.engine.close()
        self.workspace = Path(self.temp.name) / 'hypotheses'
        fixture = model()
        fixture['hypotheses'] = [dict(fixture['hypotheses'][0], id='h' + str(i),
                                    explanation='待核假设内容' * 500) for i in range(25)]
        with patch('scenario.model', return_value=fixture):
            self.scenario = Scenario(self.workspace).setup()
        args = ('context', '--task', 'daily', '--as-of', '2026-10-26T09:00:00+08:00',
                '--max-bytes', '18000')
        result = self.cli(*args)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertLessEqual(len(result.stdout), 18000)
        value = json.loads(result.stdout)
        self.assertEqual(value['budget']['used_bytes'], len(result.stdout))
        self.assertEqual(value['soul']['constraints'], soul()['constraints'])
        self.assertTrue(any(x['reason'] == 'budget_omitted' for x in value['missing_sections']))
        self.assertEqual(result.stdout, self.cli(*args).stdout)

    def test_exact_read_and_temporal_validity_keep_old_interface(self):
        s = self.scenario
        s.call('log_training', {'record': record('recovery-1', kind='recovery', link=False)})
        s.call('assess_readiness', assessment(readiness='ready'))
        before = s.engine.audit()
        value = s.engine.context(task='session', session_id='s1', as_of='2026-10-28T08:00:00+08:00')
        self.assertIn('expired', value['validity']['invalidation_reasons'])
        self.assertEqual(value['sessions'][0]['execution_outcome'], 'not_reported')
        old = s.engine.context()
        self.assertEqual(old['validity']['temporal_status'], 'not_checked')
        obj = s.engine.read_object('plan', 'phase-one', 1)
        self.assertEqual(obj['object']['model_version'], 1)
        self.assertFalse(obj['budgeted'])
        for kind, ident, version in [('plan', 'phase-one', 2), ('report', 'anything', 1)]:
            result = self.cli('read-object', kind, ident, '--version', str(version))
            self.assertEqual(result.returncode, 2)
            self.assertEqual(result.stdout, b'')
        self.assertEqual(before, s.engine.audit())

    def test_multiple_sessions_timezone_and_pinned_model(self):
        self.scenario.engine.close()
        self.workspace = Path(self.temp.name) / 'multiple'
        fixture = plan()
        fixture['sessions'] += [session('s2'), session('tomorrow', '2026-10-27')]
        with patch('scenario.plan', return_value=fixture):
            self.scenario = Scenario(self.workspace).setup()
        s = self.scenario
        newer = model()
        newer['version'] = 2
        newer['organization'] = 'Revised strategic organization'
        s.adopt_model(dict(expected_version=1, model=newer, trigger='phase_review',
            review_window=newer['review_window'], decision=decision('d-new-model')))
        value = s.engine.context(task='daily', as_of='2026-10-25T17:00:00+00:00')
        self.assertEqual([x['id'] for x in value['sessions']], ['s1', 's2'])
        self.assertEqual(value['athlete_model']['version'], 1)
        self.assertEqual(value['versions']['latest_model']['version'], 2)
        self.assertEqual(value['versions']['latest_model']['kind'], 'model')
        self.assertEqual(s.engine.read_object('model', 'personal-method', 1)['object']['version'], 1)
        absent = s.engine.context(task='daily', as_of='2026-11-02T09:00:00+08:00')
        self.assertEqual(absent['sessions'], [])
        for kwargs in [dict(task='session'), dict(task='session', session_id='missing'),
                       dict(task='daily', max_bytes=0), dict(task='daily', strategic=True)]:
            with self.assertRaises(ValidationError):
                s.engine.context(**kwargs)

    def test_current_restriction_is_never_hidden_by_old_ready(self):
        s = self.scenario
        s.call('log_training', {'record': record('recovery-1', kind='recovery', link=False)})
        s.call('assess_readiness', assessment(readiness='ready'))
        changed = soul()
        changed['safety_constraints'] = [dict(id='restriction', status='active',
            reason='Synthetic current restriction', clearance_source='unknown')]
        s.call('update_soul', dict(expected_version=1, soul=changed, decision=decision('d-restrict')))
        value = s.engine.context(task='daily', as_of='2026-10-26T09:00:00+08:00')
        self.assertEqual(value['soul']['safety_constraints'], changed['safety_constraints'])
        self.assertIn('current_safety_restriction', value['validity']['invalidation_reasons'])
        self.assertEqual(value['validity']['status'], 'needs_review')

    def test_exact_budget_accepts_complete_envelope(self):
        s = self.scenario
        value = s.engine.context(task='daily', as_of='2026-10-26T09:00:00+08:00')
        size = value['budget']['used_bytes']
        result = self.cli('context', '--task', 'daily', '--as-of', '2026-10-26T09:00:00+08:00',
                          '--max-bytes', str(size))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertLessEqual(len(result.stdout), size)

    def test_unclassified_preference_is_also_required_safety_text(self):
        changed = soul()
        changed['preferences'] = ['Clinician prohibits running pending review', '显示偏好' * 500] * 25
        self.scenario.call('update_soul', dict(expected_version=1, soul=changed,
                                             decision=decision('d-unclassified')))
        result = self.cli('context', '--task', 'daily', '--max-bytes', '18000')
        self.assertEqual(result.returncode, 2)
        self.assertEqual(result.stdout, b'')
        self.assertEqual(json.loads(result.stderr)['error'], 'budget_exceeded')

    def test_reference_task_is_independent_and_private_context_free(self):
        library = Scenario(Path(self.temp.name) / 'library')
        try:
            library.call('import_reference', {'node': seed_nodes()[0]})
            value = library.engine.context(task='reference', as_of='2026-10-26T09:00:00+08:00')
            self.assertEqual(value['input_snapshot']['heads'], {})
            self.assertEqual(value['references'][0]['status'], 'candidate')
            self.assertNotIn('soul', value)
            athlete_value = self.scenario.engine.context(task='reference', as_of='2026-10-26T09:00:00+08:00')
            text = json.dumps(athlete_value)
            self.assertNotIn('synthetic-runner', text)
            self.assertNotIn('personal-method', text)
            self.assertNotIn('Fictional adult', text)
        finally:
            library.engine.close()

    def test_weekly_and_strategic_views_use_raw_inputs_and_distinct_pins(self):
        s = self.scenario
        s.finish()
        weekly = s.engine.context(task='weekly', from_date='2026-10-26', to_date='2026-11-01',
                                  as_of='2026-11-02T09:00:00+08:00')
        self.assertIn('weekly_reports', weekly['excluded'])
        self.assertNotIn('One completed session does not establish adaptation', json.dumps(weekly))
        self.assertEqual([r['id'] for r in weekly['recovery_records']], ['recovery-1'])
        self.assertEqual(weekly['training_summary']['unresolved'][0]['reason'], 'source_selection_unresolved')
        new = model()
        new['version'] = 2
        s.adopt_model(dict(expected_version=1, model=new, trigger='phase_review',
            review_window=new['review_window'], late_reason='Synthetic late review', decision=decision('d-strategic')))
        strategic = s.engine.context(task='strategic', as_of='2026-11-02T09:00:00+08:00')
        self.assertEqual(strategic['athlete_model']['version'], 2)
        self.assertEqual(strategic['active_plan']['model_version'], 1)
        self.assertEqual([v['version'] for v in strategic['model_history']], [2, 1])
        with self.assertRaises(ValidationError):
            s.engine.context(task='weekly')

    def test_reference_index_scales_and_budget_trims_whole_entries(self):
        library = Scenario(Path(self.temp.name) / 'large-library')
        try:
            for i in range(60):
                node = seed_nodes()[0]
                node['id'] = 'source-' + str(i)
                node['url'] = 'urn:synthetic:source:' + str(i)
                node['content_hash'] = digest(node)
                library.call('import_reference', {'node': node})
            queries = []
            library.engine.db.set_trace_callback(queries.append)
            value = library.engine.context(task='reference', as_of='2026-10-26T09:00:00+08:00', max_bytes=4000)
            library.engine.db.set_trace_callback(None)
            self.assertLessEqual(value['budget']['used_bytes'], 4000)
            self.assertLess(len(value['references']), 50)
            self.assertEqual(len(value['references']) + value['truncation']['omitted_count'], 60)
            self.assertTrue(any(m['reason'] == 'budget_omitted' for m in value['missing_sections']))
            self.assertLess(len([q for q in queries if q.startswith('SELECT')]), 20)
            self.assertTrue(library.engine.audit()['ok'])
        finally:
            library.engine.close()

    def test_window_and_budget_omissions_are_both_counted(self):
        self.scenario.engine.close()
        self.workspace = Path(self.temp.name) / 'mixed-omissions'
        fixture = model()
        fixture['hypotheses'][0]['explanation'] = '待核假设' * 2000
        with patch('scenario.model', return_value=fixture):
            self.scenario = Scenario(self.workspace).setup()
        for i in range(21):
            self.scenario.call('log_training', {'record': record('recovery-'+str(i), kind='recovery', link=False)})
        value = self.scenario.engine.context(task='weekly', from_date='2026-10-26', to_date='2026-10-26',
            as_of='2026-10-26T09:00:00+08:00', max_bytes=25000)
        self.assertEqual(value['truncation']['omitted_count'], 2)
        self.assertEqual(set(value['truncation']['sections']), {'recovery_records', 'athlete_model.hypotheses'})

    def test_weekly_uses_corrected_recovery_date_and_keeps_provenance(self):
        s = self.scenario
        raw = record('dated-recovery', kind='recovery', link=False)
        raw['occurred_at'] = '2026-10-20T08:00:00+08:00'
        s.call('log_training', {'record': raw})
        corrected = dict(raw, occurred_at='2026-10-26T08:00:00+08:00')
        s.call('correct_record', dict(record_id=raw['id'], expected_version=0, replacement=corrected,
            reason='Synthetic date correction', decision=decision('d-date-correction')))
        value = s.engine.context(task='weekly', from_date='2026-10-26', to_date='2026-11-01')
        self.assertEqual([r['id'] for r in value['recovery_records']], ['dated-recovery'])
        self.assertEqual(value['recovery_versions'][0]['correction_version'], 1)
        earlier = s.engine.context(task='weekly', from_date='2026-10-20', to_date='2026-10-20')
        self.assertEqual(earlier['recovery_records'], [])

    def test_weekly_query_count_does_not_grow_per_irrelevant_record(self):
        s = self.scenario
        def read_count():
            queries = []
            s.engine.db.set_trace_callback(queries.append)
            try:
                s.engine.context(task='weekly', from_date='2026-10-26', to_date='2026-11-01',
                                 as_of='2026-10-26T09:00:00+08:00')
            finally:
                s.engine.db.set_trace_callback(None)
            return len(queries)
        initial = read_count()
        for i in range(10):
            old = record('old-'+str(i), kind='recovery', link=False)
            old['occurred_at'] = '2026-10-01T08:00:00+08:00'
            s.call('log_training', {'record': old})
        self.assertLessEqual(read_count(), initial + 3)

    def test_larger_budget_recovers_window_omitted_corrected_records(self):
        s = self.scenario
        for i in range(21):
            raw = record('moved-'+str(i), kind='recovery', link=False)
            raw['occurred_at'] = '2026-10-01T08:00:00+08:00'
            s.call('log_training', {'record': raw})
            s.call('correct_record', dict(record_id=raw['id'], expected_version=0,
                replacement=dict(raw, occurred_at='2026-10-26T08:00:00+08:00'),
                reason='Synthetic date correction', decision=decision('d-moved-'+str(i))))
        small = s.engine.context(task='weekly', from_date='2026-10-26', to_date='2026-10-26')
        self.assertEqual(len(small['recovery_records']), 20)
        large = s.engine.context(task='weekly', from_date='2026-10-26', to_date='2026-10-26', max_bytes=65536)
        self.assertEqual(len(large['recovery_records']), 21)
        self.assertFalse(any(m['section']=='recovery_records' for m in large['missing_sections']))


if __name__ == '__main__':
    unittest.main()
