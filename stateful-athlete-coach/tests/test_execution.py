"""Observation, actual activity and explicit outcome are separate facts."""
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT/'scripts'), str(ROOT/'examples')]
from scenario import Scenario, START, record, decision, evidence, plan, assessment, adjustment
from athlete_coach.store import Conflict
from athlete_coach.schema import ValidationError
from athlete_coach.engine import Engine
import base64
import json
import concurrent.futures
from unittest.mock import patch


class ExecutionTests(unittest.TestCase):
    def setUp(self):
        (ROOT.parent / '.evaluation').mkdir(exist_ok=True)
        self.temp = tempfile.TemporaryDirectory(dir=ROOT.parent/'.evaluation')
        self.root = Path(self.temp.name)/'athlete'
        self.s = Scenario(self.root).setup()

    def tearDown(self):
        self.s.engine.close()
        self.temp.cleanup()

    def test_warmup_record_does_not_complete_the_planned_lesson(self):
        warmup = record('warmup')
        warmup.update(summary='Only three warmup minutes, stopped early',metrics={'duration_minutes':3})
        self.s.call('log_training', {'record':warmup})
        session = self.s.engine.context()['active_plan']['sessions'][0]
        self.assertEqual(session['status'], 'planned')
        self.assertEqual(session.get('execution_outcome','not_reported'), 'not_reported')
        self.assertEqual(session['record_ids'], [])

    def link(self, records, activity='run', av=0, pv=1, plan_id='phase-one'):
        payload = dict(activity_id=activity,expected_activity_version=av,record_ids=records,
            decision=decision('link-'+str(self.s.counter+1),[evidence('record:'+r) for r in records]))
        if plan_id:
            payload.update(plan_id=plan_id,session_id='s1',expected_plan_version=pv)
        return self.s.call('link_execution',payload)

    def test_multiple_sources_share_one_activity_without_implicit_completion(self):
        self.s.call('log_training',{'record':record('watch')})
        self.link(['watch'])
        self.s.call('log_training',{'record':record('manual')})
        self.link(['manual'],av=1,pv=2)
        view = self.s.engine.context()
        session = view['active_plan']['sessions'][0]
        self.assertEqual(session['execution_outcome'],'not_reported')
        self.assertEqual(session['record_ids'],['watch','manual'])
        self.assertEqual(len(session['activities']),1)
        self.assertEqual(session['activities'][0]['record_ids'],['watch','manual'])
        self.assertEqual(view['data']['activity_count'],1)
        self.assertNotIn('duration_minutes',session['activities'][0])

    def outcome(self, value, pv, records=(), correction=None, plan_id='phase-one'):
        payload = dict(plan_id=plan_id,session_id='s1',expected_plan_version=pv,outcome=value,
            record_ids=list(records),basis='user_statement',report='Synthetic athlete explicitly reports '+value,
            decision=decision('outcome-'+str(self.s.counter+1),
                [evidence('record:'+r) for r in records] or [evidence()]))
        if correction:
            payload['correction_reason'] = correction
        return self.s.call('set_execution_outcome',payload)

    def test_partial_aborted_and_explicit_completion_are_separate_from_schedule(self):
        self.s.call('log_training',{'record':record('warmup')})
        self.link(['warmup'])
        self.outcome('partial',2,['warmup'])
        self.assertEqual(self.s.engine.context()['active_plan']['sessions'][0]['execution_outcome'],'partial')
        self.outcome('aborted',3,['warmup'])
        self.outcome('completed',4,['warmup'],correction='Athlete corrected the report after checking notes')
        session = self.s.engine.context()['active_plan']['sessions'][0]
        self.assertEqual(session['schedule_status'],'planned')
        self.assertEqual(session['execution_outcome'],'completed')
        self.assertEqual([h['outcome'] for h in session['outcome_history']],['partial','aborted','completed'])

    def test_elapsed_time_does_not_mean_skipped_and_completion_needs_sources(self):
        self.s.at = '2026-11-02T08:00:00+08:00'
        self.s.call('log_training',{'record':record('sleep','recovery',False)})
        session = self.s.engine.context()['active_plan']['sessions'][0]
        self.assertEqual(session['execution_outcome'],'not_reported')
        with self.assertRaises(ValidationError):
            self.outcome('completed',1)
        self.outcome('skipped',1)
        session = self.s.engine.context()['active_plan']['sessions'][0]
        self.assertEqual(session['execution_outcome'],'skipped')
        self.assertEqual(session['schedule_status'],'planned')

    def test_unplanned_activity_and_duplicate_sources_do_not_double_count(self):
        self.s.call('log_training',{'record':record('unplanned',link=False)})
        self.link(['unplanned'],activity='free-run',plan_id=None)
        duplicate = record('other-id',link=False)
        duplicate['external_id']='unplanned'
        self.assertTrue(self.s.call('log_training',{'record':duplicate})['duplicate'])
        self.assertTrue(self.link(['unplanned'],activity='free-run',av=1,plan_id=None)['duplicate'])
        view = self.s.engine.context()
        self.assertEqual(view['data']['record_count'],1)
        self.assertEqual(view['data']['activity_count'],1)
        self.assertEqual(view['active_plan']['sessions'][0]['execution_outcome'],'not_reported')
        with self.assertRaises(Conflict):
            self.link(['unplanned'],activity='second-activity',plan_id=None)

    def test_cancelled_schedule_can_have_actual_execution(self):
        self.s.call('log_training',{'record':record('recovery-1','recovery',False)})
        self.s.call('assess_readiness',assessment())
        self.s.call('adjust_session',adjustment(action='cancel'))
        self.s.call('log_training',{'record':record('actual')})
        self.link(['actual'],pv=2)
        self.outcome('aborted',3,['actual'])
        session = self.s.engine.context()['active_plan']['sessions'][0]
        self.assertEqual(session['schedule_status'],'cancelled')
        self.assertEqual(session['execution_outcome'],'aborted')
        self.assertEqual(session['original'],plan()['sessions'][0])

    def test_late_source_and_correction_leave_final_report_unchanged(self):
        self.s.call('log_training',{'record':record('first')})
        self.link(['first'])
        self.outcome('completed',2,['first'])
        self.s.at='2026-11-02T08:00:00+08:00'
        self.s.call('review_week',dict(week='2026-W44',cutoff=self.s.at,feedback=[],evaluation='Synthetic report'))
        path = self.root/'reports/weekly/2026-W44.md'
        original = path.read_bytes()
        self.s.call('log_training',{'record':record('late')})
        self.link(['late'],av=1,pv=3)
        self.assertEqual(self.s.engine.context()['active_plan']['sessions'][0]['execution_outcome'],'completed')
        with self.assertRaises(Conflict):
            self.outcome('partial',4,['first','late'])
        self.outcome('partial',4,['first','late'],correction='Original report overstated completion')
        self.assertEqual(path.read_bytes(),original)
        self.assertTrue(self.s.engine.audit()['ok'])

    def test_same_session_id_in_new_phase_does_not_capture_old_execution(self):
        self.s.call('log_training',{'record':record('first')})
        self.link(['first'])
        self.outcome('completed',2,['first'])
        next_plan = plan()
        next_plan.update(id='phase-two',starts='2026-11-02',ends='2026-11-08')
        next_plan['sessions'][0]['date']='2026-11-02'
        self.s.call('plan_phase',dict(expected_version=3,plan=next_plan,decision=decision('next-phase')))
        self.s.call('log_training',{'record':record('late-old')})
        result = self.link(['late-old'],av=1,pv=3)
        self.assertEqual(result['activity']['plan_id'],'phase-one')
        current = self.s.engine.context()['active_plan']
        self.assertEqual(current['id'],'phase-two')
        self.assertEqual(current['version'],1)
        self.assertEqual(current['sessions'][0]['record_ids'],[])

    def test_two_connections_retry_one_link_without_losing_or_duplicating_sources(self):
        self.s.call('log_training',{'record':record('race')})
        d = decision('race-link',[evidence('record:race')])
        d['input_snapshot']=self.s.engine.context()['input_snapshot']
        envelope=dict(request_id='race-link',session_id='test',at=START,action='link_execution',
            payload=dict(activity_id='race-activity',expected_activity_version=0,record_ids=['race'],
                plan_id='phase-one',session_id='s1',expected_plan_version=1,decision=d))
        before=self.s.engine.audit()['events']
        def invoke(_):
            engine=Engine(self.root)
            try: return engine.apply(envelope)
            finally: engine.close()
        with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
            results=list(pool.map(invoke,range(2)))
        self.assertEqual(results[0],results[1])
        self.assertEqual(self.s.engine.audit()['events'],before+1)
        self.assertEqual(self.s.engine.context()['data']['activity_count'],1)
        self.assertEqual(self.s.engine.context()['active_plan']['sessions'][0]['record_ids'],['race'])

    def test_link_publication_failure_recovers_with_original_request(self):
        self.s.call('log_training',{'record':record('crash')})
        d=decision('crash-link',[evidence('record:crash')])
        d['input_snapshot']=self.s.engine.context()['input_snapshot']
        envelope=dict(request_id='crash-link',session_id='test',at=START,action='link_execution',
            payload=dict(activity_id='crash-activity',expected_activity_version=0,record_ids=['crash'],
                plan_id='phase-one',session_id='s1',expected_plan_version=1,decision=d))
        with patch('athlete_coach.store.os.replace',side_effect=OSError('synthetic publication crash')):
            with self.assertRaises(OSError): self.s.engine.apply(envelope)
        self.s.engine.apply(envelope)
        self.assertTrue(self.s.engine.audit()['ok'])
        self.assertEqual(self.s.engine.context()['active_plan']['sessions'][0]['record_ids'],['crash'])

    def test_b0_completed_is_unknown_and_late_link_preserves_immutable_history(self):
        root=Path(self.temp.name)/'legacy'
        root.mkdir()
        fixture=json.loads((ROOT/'tests/fixtures/b0-completed.json').read_text(encoding='utf-8'))
        (root/'state.sqlite3').write_bytes(base64.b64decode(fixture['sqlite_base64']))
        for name,text in fixture['files'].items():
            path=root/name
            path.parent.mkdir(parents=True,exist_ok=True)
            path.write_text(text,encoding='utf-8',newline='')
        old={p:p.read_bytes() for folder in ('decision','reports') for p in (root/folder).rglob('*') if p.is_file()}
        legacy=Scenario(root)
        legacy.counter=1000
        legacy.at='2026-11-02T08:00:00+08:00'
        try:
            view=legacy.engine.context()['active_plan']
            self.assertEqual(view['sessions'][0]['execution_outcome'],'unknown')
            self.assertEqual(view['sessions'][0]['schedule_status'],'closed')
            self.assertEqual(view['sessions'][0]['outcome_source'],'legacy/no_explicit_confirmation')
            legacy.call('link_execution',dict(activity_id='legacy-actual',expected_activity_version=0,
                record_ids=['r1'],plan_id='phase-one',session_id='s1',expected_plan_version=view['version'],
                decision=decision('legacy-link',[evidence('record:r1')])))
            self.assertTrue(legacy.engine.audit()['ok'])
            for path,data in old.items():
                if path.name=='plan_changes.jsonl': self.assertTrue(path.read_bytes().startswith(data))
                else: self.assertEqual(path.read_bytes(),data)
        finally:
            legacy.engine.close()

    def test_completed_outcome_is_not_reopened_by_operational_adjustment(self):
        self.s.call('log_training',{'record':record('first')})
        self.link(['first'])
        self.outcome('completed',2,['first'])
        self.s.call('log_training',{'record':record('recovery-1','recovery',False)})
        self.s.call('assess_readiness',assessment())
        before=self.s.engine.audit()
        with self.assertRaises(Conflict):
            self.s.call('adjust_session',adjustment(version=3))
        self.assertEqual(self.s.engine.audit(),before)

    def test_late_actual_execution_requires_explicit_correction_of_skipped(self):
        self.outcome('skipped',1)
        self.s.call('log_training',{'record':record('late-actual')})
        with self.assertRaises(Conflict):
            self.link(['late-actual'],pv=2)
        self.outcome('unknown',2,['late-actual'],correction='Late source contradicts prior no-training report')
        self.link(['late-actual'],pv=3)
        self.outcome('completed',4,['late-actual'])
        session=self.s.engine.context()['active_plan']['sessions'][0]
        self.assertEqual([h['outcome'] for h in session['outcome_history']],['skipped','unknown','completed'])
