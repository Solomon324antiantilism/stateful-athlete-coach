import sys
import tempfile
import unittest
import copy
import json
import subprocess
from unittest.mock import patch
import concurrent.futures
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT/'scripts'), str(ROOT/'examples')]
from athlete_coach.engine import Engine
from scenario import Scenario, record, START, decision, evidence, plan, assessment, adjustment
from athlete_coach.schema import ValidationError
from athlete_coach.store import Conflict


def measurement(ident='distance', value=300, unit='m'):
    return dict(id=ident, metric='distance', value=value, unit=unit,
                method='manual', source='synthetic track', observed_at=START,
                quality_flags=[], uncertainty=[])


class TrainingDataTests(unittest.TestCase):
    def setUp(self):
        (ROOT.parent/'.evaluation').mkdir(exist_ok=True)
        self.temp = tempfile.TemporaryDirectory(dir=ROOT.parent/'.evaluation')
        self.s = Scenario(Path(self.temp.name)/'athlete').setup()

    def tearDown(self):
        self.s.engine.close()
        self.temp.cleanup()

    def test_adjust_legacy_session_to_add_planned_segments(self):
        self.s.call('log_training', {'record': record('recovery-1', 'recovery', False)})
        self.s.call('assess_readiness', assessment())
        proposal = adjustment()
        proposal['replacement']['planned_segments'] = [dict(id='rep1', repeat_index=1, target_distance_m=300)]
        self.s.call('adjust_session', proposal)
        self.assertEqual(self.s.engine.context()['active_plan']['sessions'][0]['planned_segments'][0]['id'], 'rep1')
        rec = record('adjusted-segment')
        rec['planned_plan_version'] = 2
        rec['segments'] = [dict(id='actual', order=1, sport='running', purpose='work', repetitions=1,
            measurement_ids=[], recovery_mode='walking', planned_segment_id='rep1')]
        self.s.call('log_training', {'record': rec})
        result = self.s.engine.effective_record('adjusted-segment')['segment_comparison']
        self.assertEqual(result['plan_version'], 2)
        self.assertEqual(result['matched'][0]['planned_segment_id'], 'rep1')
        bad = copy.deepcopy(rec)
        bad['id'] = bad['external_id'] = 'missing-plan-version'
        bad['planned_plan_version'] = 99
        with self.assertRaises(ValidationError):
            self.s.call('log_training', {'record': bad})
        corrected = copy.deepcopy(rec)
        corrected['planned_plan_version'] = 1
        with self.assertRaises(ValidationError):
            self.s.call('correct_record', dict(record_id=rec['id'], expected_version=0, replacement=corrected,
                reason='Cannot silently change plan identity', decision=decision('bad-plan-correction')))
        del corrected['planned_plan_version']
        with self.assertRaises(ValidationError):
            self.s.call('correct_record', dict(record_id=rec['id'], expected_version=0, replacement=corrected,
                reason='Cannot remove plan version', decision=decision('remove-plan-version')))
        unplanned = record('missing-plan-identity', link=False)
        unplanned['planned_plan_version'] = 2
        with self.assertRaises(ValidationError):
            self.s.call('log_training', {'record': unplanned})

    def test_segmented_manual_measurement_is_preserved(self):
        rec = record('interval', link=False)
        rec['measurements'] = [measurement()]
        rec['segments'] = [dict(id='work-1', order=1, sport='running', purpose='work',
            repetitions=1, measurement_ids=['distance'], recovery_mode='walking')]
        self.s.call('log_training', {'record': rec})
        saved = self.s.engine.context()['data']['latest_records'][0]
        self.assertEqual(saved['measurements'][0]['value'], 300)
        self.assertEqual(saved['segments'][0]['measurement_ids'], ['distance'])

    def test_wrong_unit_rejected_without_partial_write(self):
        rec = record('invalid', link=False)
        rec['measurements'] = [measurement(unit='bpm')]
        before = self.s.engine.audit()
        with self.assertRaises(ValidationError):
            self.s.call('log_training', {'record': rec})
        self.assertEqual(self.s.engine.audit(), before)

    def test_correction_preserves_raw_and_exposes_effective_value(self):
        rec = record('track', link=False); rec['measurements'] = [measurement(value=3000)]
        self.s.call('log_training', {'record': rec})
        raw = (self.s.engine.store.root/'records/track.json').read_bytes()
        corrected = dict(rec, measurements=[measurement(value=300)])
        self.s.call('correct_record', dict(record_id='track', expected_version=0,
            replacement=corrected, reason='Synthetic extra zero',
            decision=decision('d-correct', [evidence('record:track')])))
        self.assertEqual((self.s.engine.store.root/'records/track.json').read_bytes(), raw)
        self.assertEqual(self.s.engine.effective_record('track')['record']['measurements'][0]['value'], 300)

    def test_summary_requires_explicit_source_selection(self):
        for ident in ('manual','device'):
            rec = record(ident, link=False); rec['measurements'] = [measurement()]
            self.s.call('log_training', {'record':rec})
        self.s.call('link_execution', dict(activity_id='activity', expected_activity_version=0,
            record_ids=['manual','device'], decision=decision('d-activity')))
        summary = self.s.engine.summarize_training('2026-10-26T00:00:00+08:00','2026-10-27T00:00:00+08:00')
        self.assertIsNone(summary['totals']['distance_m'])
        self.s.call('select_activity_measurements', dict(activity_id='activity', expected_activity_version=1,
            expected_version=0, selections=[dict(record_id='manual', correction_version=0, measurement_ids=['distance'])],
            reason='Measured track distance', decision=decision('d-selection',[evidence('record:manual')])))
        summary = self.s.engine.summarize_training('2026-10-26T00:00:00+08:00','2026-10-27T00:00:00+08:00')
        self.assertEqual(summary['totals']['distance_m'],300)
        self.assertEqual(len(summary['included']),1)

    def test_cannot_sum_two_whole_activity_measurements(self):
        rec=record('ambiguous',link=False)
        rec['measurements']=[measurement('a'),measurement('b')]
        self.s.call('log_training',{'record':rec})
        self.s.call('link_execution',dict(activity_id='a',expected_activity_version=0,
            record_ids=['ambiguous'],decision=decision('d-link-a')))
        with self.assertRaises(ValidationError):
            self.s.call('select_activity_measurements',dict(activity_id='a',expected_activity_version=1,
                expected_version=0,selections=[dict(record_id='ambiguous',correction_version=0,measurement_ids=['a','b'])],
                reason='Invalid overlapping totals',decision=decision('d-select-a')))

    def selected_activity(self):
        rec=record('source',link=False);rec['measurements']=[measurement(value=0.3,unit='km')]
        self.s.call('log_training',{'record':rec})
        self.s.call('link_execution',dict(activity_id='a',expected_activity_version=0,
            record_ids=['source'],decision=decision('d-link-a')))
        payload=dict(activity_id='a',expected_activity_version=1,expected_version=0,
            selections=[dict(record_id='source',correction_version=0,measurement_ids=['distance'])],
            reason='Synthetic source choice',decision=decision('d-choice'))
        self.s.call('select_activity_measurements',payload)
        return rec

    def summary(self):
        return self.s.engine.summarize_training('2026-10-26T00:00:00+08:00','2026-10-27T00:00:00+08:00')

    def test_correction_invalidates_selection_and_stale_retry(self):
        rec=self.selected_activity();self.assertEqual(self.summary()['totals']['distance_m'],300)
        rec['measurements'][0]['value']=0.4
        p=dict(record_id='source',expected_version=0,replacement=rec,reason='Correction',decision=decision('d-correction'))
        self.s.call('correct_record',p)
        self.assertIsNone(self.summary()['totals']['distance_m'])
        self.assertTrue(self.summary()['unresolved'])
        with self.assertRaises(Conflict):self.s.call('correct_record',p)
        self.assertEqual(self.s.engine.context()['data']['effective_recent_records'][0]['record']['measurements'][0]['value'],0.4)

    def test_summary_window_is_half_open_and_timezone_aware(self):
        self.selected_activity()
        result=self.s.engine.summarize_training('2026-10-25T16:00:00Z','2026-10-26T16:00:00Z')
        self.assertEqual(result['totals']['distance_m'],300)
        result=self.s.engine.summarize_training('2026-10-25T00:00:00+08:00',START)
        self.assertIsNone(result['totals']['distance_m'])
        with self.assertRaises(ValidationError):self.s.engine.summarize_training(START,START)

    def test_summary_cli_and_audit(self):
        self.selected_activity()
        run=subprocess.run([sys.executable,'-B','-X','utf8',str(ROOT/'scripts/coach.py'),
            '--workspace',str(self.s.engine.store.root),'summarize-training',
            '--start','2026-10-26T00:00:00+08:00','--end','2026-10-27T00:00:00+08:00'],
            capture_output=True,text=True,encoding='utf-8')
        self.assertEqual(run.returncode,0,run.stderr)
        self.assertEqual(json.loads(run.stdout)['totals']['distance_m'],300)
        self.assertTrue(self.s.engine.audit()['ok'])

    def test_invalid_measurement_and_segment_variants_atomic(self):
        rec=record('bad',link=False);rec['measurements']=[measurement()]
        cases=[]
        x=copy.deepcopy(rec);x['measurements'][0]['observed_at']='2099-01-01T00:00:00Z';cases.append(x)
        x=copy.deepcopy(rec);x['measurements'].append(measurement());cases.append(x)
        x=copy.deepcopy(rec);x['segments']=[dict(id='work',order=2,sport='running',purpose='work',
            repetitions=1,measurement_ids=['missing'],recovery_mode='unknown')];cases.append(x)
        before=self.s.engine.audit()
        for case in cases:
            with self.subTest(case=case):
                with self.assertRaises(ValidationError):self.s.call('log_training',{'record':case})
        self.assertEqual(self.s.engine.audit(),before)

    def test_correction_cannot_use_report_as_source(self):
        rec=self.selected_activity(); rec['source']='report:2026-W43'
        with self.assertRaises(ValidationError):
            self.s.call('correct_record',dict(record_id='source',expected_version=0,replacement=rec,
                reason='Invalid report substitution',decision=decision('d-report')))

    def test_overlapping_actual_segments_rejected(self):
        rec=record('overlap',link=False);rec['measurements']=[measurement('a'),measurement('b')]
        rec['segments']=[dict(id=mid,order=i+1,sport='running',purpose='work',repetitions=1,
            measurement_ids=[mid],recovery_mode='walking',starts_at='2026-10-26T07:00:00+08:00',
            ends_at='2026-10-26T07:05:00+08:00') for i,mid in enumerate(('a','b'))]
        with self.assertRaises(ValidationError): self.s.call('log_training',{'record':rec})

    def test_distinct_segments_sum_without_repetition_multiplier(self):
        rec=record('segments',link=False);rec['measurements']=[measurement('a',300),measurement('b',300)]
        rec['segments']=[dict(id=mid,order=i+1,sport='running',purpose='work',repetitions=3,
            measurement_ids=[mid],recovery_mode='walking') for i,mid in enumerate(('a','b'))]
        self.s.call('log_training',{'record':rec})
        self.s.call('link_execution',dict(activity_id='seg',expected_activity_version=0,
            record_ids=['segments'],decision=decision('d-seg')))
        self.s.call('select_activity_measurements',dict(activity_id='seg',expected_activity_version=1,
            expected_version=0,selections=[dict(record_id='segments',correction_version=0,measurement_ids=['a','b'])],
            reason='Actual measured segment totals, not planned repeats',decision=decision('d-seg-select')))
        self.assertEqual(self.summary()['totals']['distance_m'],600)

    def test_unlinked_record_does_not_imply_zero_or_counted_training(self):
        self.s.call('log_training',{'record':record('unlinked',link=False)})
        result=self.summary()
        self.assertIsNone(result['totals']['duration_s'])
        self.assertEqual(result['unresolved'][0]['reason'],'unlinked_observation')

    def test_correction_preserves_final_report(self):
        self.s.finish()
        reports={p:p.read_bytes() for p in (self.s.engine.store.root/'reports').rglob('*.md')}
        rec=self.s.engine.context()['data']['latest_records'][0]
        rec={k:v for k,v in rec.items() if k not in ('created_at','session_id')}
        rec['summary']='Independent synthetic correction'
        self.s.call('correct_record',dict(record_id=rec['id'],expected_version=0,replacement=rec,
            reason='Independent correction after FINAL',decision=decision('d-final-correct')))
        self.assertTrue(reports)
        for path,content in reports.items():self.assertEqual(path.read_bytes(),content)
        self.assertTrue(self.s.engine.audit()['ok'])

    def test_correction_retry_after_projection_failure(self):
        rec=self.selected_activity();rec['measurements'][0]['value']=0.4
        d=decision('d-crash');d['input_snapshot']=self.s.engine.context()['input_snapshot']
        envelope=dict(request_id='correction-crash',session_id='test',at=START,action='correct_record',
            payload=dict(record_id='source',expected_version=0,replacement=rec,reason='Synthetic',decision=d))
        with patch('athlete_coach.store.os.replace',side_effect=OSError('synthetic disk failure')):
            with self.assertRaises(OSError):self.s.engine.apply(envelope)
        result=self.s.engine.apply(envelope)
        other=Engine(self.s.engine.store.root)
        try:self.assertEqual(other.apply(envelope),result)
        finally:other.close()
        self.assertEqual(self.s.engine.effective_record('source')['correction_version'],1)
        self.assertTrue(self.s.engine.audit()['ok'])

    def test_late_correction_moves_effective_window_not_raw_record(self):
        rec=self.selected_activity()
        rec['occurred_at']='2026-10-25T23:55:00+08:00'
        self.s.call('correct_record',dict(record_id='source',expected_version=0,replacement=rec,
            reason='Device timezone corrected',decision=decision('d-time-correct')))
        effective=self.s.engine.effective_record('source')
        self.assertEqual(effective['raw_record']['occurred_at'],START)
        self.assertEqual(self.summary()['included'],[])

    def test_report_measurement_source_rejected_on_intake_and_correction(self):
        rec=record('report-measurement',link=False)
        rec['measurements']=[dict(measurement(),source='report:2026-W43')]
        before=self.s.engine.audit()
        with self.assertRaises(ValidationError):self.s.call('log_training',{'record':rec})
        self.assertEqual(self.s.engine.audit(),before)

    def test_two_connections_replay_one_correction(self):
        rec=self.selected_activity();rec['measurements'][0]['value']=0.4
        d=decision('d-parallel');d['input_snapshot']=self.s.engine.context()['input_snapshot']
        envelope=dict(request_id='parallel-correction',session_id='test',at=START,action='correct_record',
            payload=dict(record_id='source',expected_version=0,replacement=rec,reason='Synthetic',decision=d))
        before=self.s.engine.audit()['events']
        def invoke(_):
            engine=Engine(self.s.engine.store.root)
            try:return engine.apply(envelope)
            finally:engine.close()
        with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
            results=list(pool.map(invoke,range(2)))
        self.assertEqual(results[0],results[1])
        self.assertEqual(self.s.engine.audit()['events'],before+1)

    def test_late_second_source_invalidates_old_selection(self):
        self.selected_activity()
        rec=record('late-device',link=False);rec['measurements']=[measurement()]
        self.s.call('log_training',{'record':rec})
        self.s.call('link_execution',dict(activity_id='a',expected_activity_version=1,
            record_ids=['late-device'],decision=decision('d-late-source')))
        result=self.summary()
        self.assertIsNone(result['totals']['distance_m'])
        self.assertEqual(result['unresolved'][0]['reason'],'activity_changed_since_selection')

    def test_report_measurement_source_rejected_on_correction(self):
        rec=self.selected_activity();rec['measurements'][0]['source']='reports/weekly/2026-W43.md'
        before=self.s.engine.audit()
        with self.assertRaises(ValidationError):
            self.s.call('correct_record',dict(record_id='source',expected_version=0,replacement=rec,
                reason='Invalid',decision=decision('d-report-metric')))
        self.assertEqual(self.s.engine.audit(),before)

    def test_conflicting_times_require_explicit_activity_accounting(self):
        self.selected_activity()
        rec=record('night-source',link=False)
        rec['occurred_at']='2026-10-25T23:59:00+08:00'
        self.s.call('log_training',{'record':rec})
        self.s.call('link_execution',dict(activity_id='a',expected_activity_version=1,
            record_ids=['night-source'],decision=decision('d-night-link')))
        payload=dict(activity_id='a',expected_activity_version=2,expected_version=1,
            selections=[dict(record_id='source',correction_version=0,measurement_ids=['distance'])],
            reason='Manual distance',decision=decision('d-night-select'))
        with self.assertRaises(ValidationError):self.s.call('select_activity_measurements',payload)
        payload['accounting']=dict(occurred_at=START,reason='Athlete confirmed start date')
        self.s.call('select_activity_measurements',payload)
        result=self.summary()
        self.assertEqual(result['totals']['distance_m'],300)
        self.assertEqual(result['included'][0]['accounting']['occurred_at'],START)
        self.assertEqual(result['window']['allocation'],'whole_activity')

    def test_planned_segments_never_fill_missing_measurements(self):
        self.s.engine.close()
        planned=plan()
        planned['sessions'][0]['planned_segments']=[
            dict(id='rep1',repeat_index=1,target_distance_m=300),
            dict(id='rep2',repeat_index=2,target_distance_m=300)]
        with patch('scenario.plan',return_value=planned):
            self.s=Scenario(Path(self.temp.name)/'segmented-athlete')
            self.s.setup()
        rec=record('partial')
        rec['measurements']=[measurement(value=280)]
        rec['segments']=[dict(id='actual1',order=1,sport='running',purpose='work',
            repetitions=1,measurement_ids=['distance'],recovery_mode='walking',planned_segment_id='rep1')]
        self.s.call('log_training',{'record':rec})
        comparison=self.s.engine.effective_record('partial')['segment_comparison']
        self.assertEqual(comparison['matched'][0]['measurements'][0]['value'],280)
        self.assertEqual(comparison['missing'],['rep2'])
        self.assertEqual(comparison['unmatched'],[])
        rec['id']=rec['external_id']='bad-segment'
        rec['segments'][0]['planned_segment_id']='absent'
        with self.assertRaises(ValidationError):self.s.call('log_training',{'record':rec})

    def test_unselected_source_correction_invalidates_accounting(self):
        self.selected_activity()
        rec=record('other-time',link=False)
        self.s.call('log_training',{'record':rec})
        self.s.call('link_execution',dict(activity_id='a',expected_activity_version=1,
            record_ids=['other-time'],decision=decision('d-other-link')))
        self.s.call('select_activity_measurements',dict(activity_id='a',expected_activity_version=2,
            expected_version=1,selections=[dict(record_id='source',correction_version=0,measurement_ids=['distance'])],
            reason='Manual distance',decision=decision('d-other-select')))
        rec['occurred_at']='2026-10-25T23:59:00+08:00'
        self.s.call('correct_record',dict(record_id='other-time',expected_version=0,replacement=rec,
            reason='Correct device time',decision=decision('d-other-correct')))
        result=self.summary()
        self.assertIsNone(result['totals']['distance_m'])
        self.assertEqual(result['unresolved'][0]['reason'],'accounting_sources_changed')
