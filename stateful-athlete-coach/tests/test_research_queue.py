"""Persistent investigation questions through the public Engine interface."""
import copy
import sys
import tempfile
import unittest
import json
import subprocess
from unittest.mock import patch
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'examples'))
from scenario import START, seed_nodes, decision, evidence
from athlete_coach.engine import Engine
from athlete_coach.store import Conflict
from athlete_coach.schema import ValidationError


class ResearchQueueTests(unittest.TestCase):
    def setUp(self):
        (ROOT.parent/'.evaluation').mkdir(exist_ok=True)
        self.temp = tempfile.TemporaryDirectory(dir=ROOT.parent/'.evaluation')
        self.addCleanup(self.temp.cleanup)
        self.path = Path(self.temp.name)/'library'
        self.e = Engine(self.path)
        self.addCleanup(self.e.close)
        self.key = self.call('import_reference',{'node':seed_nodes()[0]},'seed')['key']

    def call(self,action,payload,request):
        return self.e.apply(dict(request_id=request,session_id='test',at=START,action=action,payload=payload))

    def proposal(self,ident='gap',version=0,status='open'):
        d = decision(f'{ident}-{version}',[evidence('ref:'+self.key)])
        d['input_snapshot'] = self.e.context()['input_snapshot']
        d['input_snapshot']['references'] = [dict(key=self.key,status='candidate')]
        return dict(expected_version=version,question=dict(id=ident,question='What supports this progression?',
            public_terms=['running','progression'],private_context_excluded=True,reference_ids=[self.key],
            priority='normal',priority_reason='Synthetic coverage gap',status=status,due_at=START,
            research_ids=[],reason='Synthetic review'),decision=d)

    def test_question_survives_restart_and_keeps_versions(self):
        self.call('upsert_research_question',self.proposal(),'create')
        other = Engine(self.path)
        try:
            queue = other.research_queue(as_of=START)
            self.assertEqual(queue['questions'][0]['question']['id'],'gap')
        finally: other.close()
        self.call('upsert_research_question',self.proposal(version=1,status='resolved'),'resolve')
        self.assertEqual(self.e.research_queue(as_of=START)['questions'],[])
        self.call('upsert_research_question',self.proposal(version=2),'reopen')
        history = self.e.research_queue(question_id='gap')['questions'][0]['history']
        self.assertEqual([v['status'] for v in history],['open','resolved','open'])
        self.assertTrue(self.e.audit()['ok'])

    def test_daily_task_cannot_reset_six_requests_by_restarting_round(self):
        self.call('upsert_research_question',self.proposal(),'create')
        payload = dict(mode='daily',task_id='session-analysis',question_ids=['gap'])
        first = self.call('begin_research_round',payload,'begin')
        for index in range(6):
            reservation = dict(round_id=first['round_id'],question_id='gap',operation='search',
                public_query='running progression',byte_limit=100,token_limit=100)
            self.call('reserve_research_request',reservation,'search-'+str(index))
        again = self.call('begin_research_round',payload,'another-envelope')
        self.assertEqual(first['round_id'],again['round_id'])
        before = self.e.audit()
        with self.assertRaises(Conflict):
            self.call('reserve_research_request',reservation,'seventh')
        self.assertEqual(self.e.audit(),before)

    def test_host_query_uses_approved_public_terms(self):
        self.call('upsert_research_question',self.proposal(),'create')
        rid = self.call('begin_research_round',dict(mode='daily',task_id='privacy',question_ids=['gap']),'begin')['round_id']
        with self.assertRaises(ValidationError):
            self.call('reserve_research_request',dict(round_id=rid,question_id='gap',operation='page',
                public_query='private athlete recovery history',byte_limit=100,token_limit=100),'private')

    def test_pending_reservation_survives_restart_and_receipt_counts_archived_bytes(self):
        self.call('upsert_research_question',self.proposal(),'create')
        budget = dict(questions=1,requests=3,bytes=100,tokens=100,seconds=180)
        rid = self.call('begin_research_round',dict(mode='deep',task_id='crash',question_ids=['gap'],budget=budget),'begin')['round_id']
        reservation = dict(round_id=rid,question_id='gap',operation='page',public_query='running progression',
            byte_limit=100,token_limit=100)
        first = self.call('reserve_research_request',reservation,'page')
        reopened = Engine(self.path)
        try:
            envelope = dict(at=START,session_id='test',action='reserve_research_request',payload=reservation,request_id='page')
            self.assertEqual(reopened.apply(envelope),first)
            envelope['request_id'] = 'extra'
            with self.assertRaises(Conflict): reopened.apply(envelope)
        finally:
            reopened.close()
        self.call('complete_research_request',dict(round_id=rid,reservation_id='page',outcome='completed',
            bytes_used=0,tokens_used=0,source='Synthetic',reading_scope='Synthetic',result='x'*100,candidate_keys=[]),'receipt')
        with self.assertRaises(Conflict): self.call('reserve_research_request',reservation,'after-receipt')
        self.call('close_research_round',dict(round_id=rid,reason='Synthetic'),'close')
        self.assertEqual(self.e.research_round(rid)['status'],'closed')
        self.assertTrue(self.e.audit()['ok'])

    def test_crossref_reservation_only_finishes_with_its_job(self):
        from test_research import job, bind_fixture
        request = job('owned')
        request['decision'] = self.proposal()['decision']
        bind_fixture(self.e,request,START)
        self.call('research_reference',request,'prepare')
        self.call('start_research',dict(research_id='owned'),'start')
        rid = request['round_binding']['round_id']
        with self.assertRaises(Conflict):
            self.call('complete_research_request',dict(round_id=rid,reservation_id='start',outcome='completed',
                bytes_used=0,tokens_used=0,source='Crossref',reading_scope='Metadata',result='Synthetic',candidate_keys=[]),'wrong-owner')
        self.call('complete_research',dict(research_id='owned',outcome='completed',requests_used=1,
            bytes_used=0,tokens_estimated=0,round_bytes=0,candidate_keys=[],log=['Synthetic']),'finish')
        with self.assertRaises(Conflict): self.call('start_research',dict(research_id='owned'),'restart')
        self.assertIn('receipt',self.e.research_round(rid)['requests']['start'])
        self.assertTrue(self.e.audit()['ok'])

    def test_reservation_must_fall_inside_round_time_window(self):
        self.call('upsert_research_question',self.proposal(),'create')
        rid = self.call('begin_research_round',dict(mode='daily',task_id='clock',question_ids=['gap']),'begin')['round_id']
        from datetime import datetime, timedelta
        start = datetime.fromisoformat(START)
        for seconds in (-1,180):
            with self.subTest(seconds=seconds), self.assertRaises((Conflict,ValidationError)):
                self.e.apply(dict(at=(start+timedelta(seconds=seconds)).isoformat(),session_id='test',
                    request_id='time-'+str(abs(seconds)),action='reserve_research_request',
                    payload=dict(round_id=rid,question_id='gap',operation='page',
                        public_query='running progression',byte_limit=100,token_limit=100)))

    def test_unknown_receipt_stops_round_without_resolving_question(self):
        self.call('upsert_research_question',self.proposal(),'create')
        rid = self.call('begin_research_round',dict(mode='weekly',task_id='tick',question_ids=['gap']),'begin')['round_id']
        reservation = dict(round_id=rid,question_id='gap',operation='video',public_query='running progression',
            byte_limit=500,token_limit=500)
        self.call('reserve_research_request',reservation,'video')
        receipt = dict(round_id=rid,reservation_id='video',outcome='failed',bytes_used=None,tokens_used=None,
            source='synthetic video',reading_scope='Unavailable',result='Timeout',candidate_keys=[])
        self.assertEqual(self.call('complete_research_request',receipt,'timeout')['status'],'stopped')
        with self.assertRaises(Conflict): self.call('reserve_research_request',reservation,'next')
        self.assertEqual(self.e.research_queue(question_id='gap')['questions'][0]['question']['status'],'open')
        attempts = self.e.research_queue(question_id='gap')['questions'][0]['round_attempts']
        self.assertEqual(len(attempts),1)
        self.assertEqual(attempts[0]['request']['receipt']['reading_scope'],'Unavailable')

    def test_crossref_round_reserves_before_transport(self):
        from test_research import job
        from athlete_coach.research import run
        self.call('upsert_research_question',self.proposal(),'create')
        rid = self.call('begin_research_round',dict(mode='daily',task_id='task',question_ids=['gap']),'begin')['round_id']
        request = job('bounded')
        request.update(round_binding=dict(round_id=rid,question_id='gap'),token_budget=1000)
        request['decision'] = self.proposal()['decision']
        request['decision']['id'] = 'adapter-decision'
        self.call('research_reference',request,'prepare')
        with self.assertRaises(Conflict):
            self.call('complete_research',dict(research_id='bounded',outcome='completed',
                requests_used=0,bytes_used=0,tokens_estimated=0,candidate_keys=[],log=['premature']),'premature')
        result = run(self.e,'bounded','test',START,lambda url,limit:b'{"message":{"items":[]}}')
        self.assertEqual(result['status'],'completed')
        with self.assertRaises(Conflict):
            run(self.e,'bounded','test',START,lambda *args:self.fail('replayed transport'))

    def test_tiny_crossref_overrun_closes_attempt_and_stops_round(self):
        from test_research import job, bind_fixture
        from athlete_coach.research import run
        request = job('tiny')
        request['decision'] = self.proposal()['decision']
        bind_fixture(self.e,request,START)
        request['token_budget'] = 1
        self.call('research_reference',request,'prepare')
        result = run(self.e,'tiny','test',START,lambda *args:b'xx')
        self.assertEqual(result['status'],'budget_exhausted')
        attempt = self.e.store.get('research_attempt','tiny')
        body = self.e.store.get('research_round',attempt['round_binding']['round_id'])
        self.assertEqual(body['status'],'stopped')
        self.assertEqual(body['requests'][attempt['reservation_id']]['receipt']['bytes_used'],2)

    def test_slow_crossref_stops_round_with_measured_cost(self):
        from test_research import job, bind_fixture
        from athlete_coach.research import run
        request = job('slow')
        request['decision'] = self.proposal()['decision']
        bind_fixture(self.e,request,START)
        self.call('research_reference',request,'prepare')
        ticks = iter([0,181])
        result = run(self.e,'slow','test',START,lambda *args:b'{"message":{"items":[]}}',clock=lambda:next(ticks))
        self.assertEqual(result['status'],'budget_exhausted')
        self.assertEqual(self.e.research_round(request['round_binding']['round_id'])['status'],'stopped')

    def test_unbound_legacy_job_requires_explicit_binding_and_long_id_runs(self):
        from test_research import job
        from athlete_coach.research import run
        self.call('upsert_research_question',self.proposal(),'create')
        ident = 'x'*100
        request = job(ident)
        request.update(token_budget=1000)
        request['decision'] = self.proposal()['decision']
        request['decision']['id'] = 'long-job'
        self.call('research_reference',request,'prepare')
        with self.assertRaises(ValidationError):
            run(self.e,ident,'test',START,lambda *args:self.fail('unreserved transport'))
        rid = self.call('begin_research_round',dict(mode='daily',task_id='legacy',question_ids=['gap']),'begin')['round_id']
        binding = dict(round_id=rid,question_id='gap')
        result = run(self.e,ident,'test',START,lambda *args:b'{"message":{"items":[]}}',binding)
        self.assertEqual(result['status'],'completed')
        self.assertTrue(self.e.audit()['ok'])

    def test_weekly_last_slot_is_atomic_across_connections(self):
        from concurrent.futures import ThreadPoolExecutor
        from threading import Barrier
        self.call('upsert_research_question',self.proposal(),'create')
        rid = self.call('begin_research_round',dict(mode='weekly',task_id='one',question_ids=['gap']),'begin')['round_id']
        reservation = dict(round_id=rid,question_id='gap',operation='page',public_query='running progression',
            byte_limit=100,token_limit=100)
        for i in range(14):
            self.call('reserve_research_request',reservation,'page-'+str(i))
        barrier = Barrier(2)
        def compete(index):
            engine = Engine(self.path)
            try:
                barrier.wait(timeout=10)
                engine.apply(dict(action='reserve_research_request',payload=reservation,request_id='last-'+str(index),
                    at=START,session_id='concurrent'))
                return True
            except Conflict:
                return False
            finally:
                engine.close()
        with ThreadPoolExecutor(2) as pool:
            self.assertEqual(sorted(pool.map(compete,[1,2])),[False,True])
        with self.assertRaises(Conflict): self.call('reserve_research_request',reservation,'sixteenth')
        self.assertTrue(self.e.audit()['ok'])

    def test_timezone_and_fixed_policy_snapshot(self):
        self.call('upsert_research_question',self.proposal(),'create')
        policy = dict(mode='weekly',timezone='UTC',expected_version=0,reason='Synthetic calendar',
            budget=dict(questions=1,requests=2,bytes=1000,tokens=1000,seconds=180))
        self.call('configure_research_policy',policy,'config')
        def begin(at,ident):
            return self.e.apply(dict(session_id='test',at=at,request_id=ident,action='begin_research_round',
                payload=dict(mode='weekly',task_id=ident,question_ids=['gap'])))
        sunday = begin('2026-11-02T01:00:00+08:00','sunday')
        self.assertEqual(begin('2026-11-02T07:59:59+08:00','later')['round_id'],sunday['round_id'])
        monday = begin('2026-11-02T08:00:00+08:00','monday')
        self.assertNotEqual(sunday['round_id'],monday['round_id'])
        self.assertTrue(self.e.audit()['ok'])

    def test_merge_keeps_alias_history_and_rejects_stale_target(self):
        self.call('upsert_research_question',self.proposal('a'),'a')
        self.call('upsert_research_question',self.proposal('b'),'b')
        merge = self.proposal('b',1,'dismissed')
        merge['question']['merge_into'] = dict(id='a',version=1)
        self.call('upsert_research_question',merge,'merge')
        result = self.e.research_queue(question_id='a')['questions'][0]
        self.assertEqual([q['id'] for q in result['aliases']],['b'])
        self.assertEqual(self.e.research_queue(question_id='b')['questions'][0]['question']['merge_into'],dict(id='a',version=1))
        before = self.e.audit()
        with self.assertRaises(Conflict):
            self.call('upsert_research_question',self.proposal('b',2),'reopen-alias')
        self.assertEqual(self.e.audit(),before)

    def test_stale_write_and_missing_attempt_leave_history_unchanged(self):
        payload = self.proposal()
        envelope = dict(request_id='create',session_id='test',at=START,action='upsert_research_question',payload=payload)
        first = self.e.apply(envelope)
        second = Engine(self.path)
        try: self.assertEqual(second.apply(envelope),first)
        finally: second.close()
        before = self.e.audit()
        with self.assertRaises(Conflict): self.call('upsert_research_question',payload,'stale')
        bad = self.proposal(version=1)
        bad['question']['research_ids'] = ['missing']
        with self.assertRaises(ValidationError): self.call('upsert_research_question',bad,'missing')
        self.assertEqual(self.e.audit(),before)

    def test_failed_attempt_remains_visible_after_reopen_and_merge(self):
        from test_research import job
        from athlete_coach.research import run
        request = job('search-gap')
        request['decision'] = self.proposal()['decision']
        from test_research import bind_fixture
        bind_fixture(self.e,request,START)
        self.call('research_reference',request,'search')
        def offline(url,budget): raise TimeoutError('Synthetic offline')
        run(self.e,'search-gap','test',START,offline)
        payload = self.proposal('gap')
        payload['decision']['id'] = 'question-create'
        payload['question']['research_ids'] = ['search-gap']
        self.call('upsert_research_question',payload,'create')
        item = self.e.research_queue(question_id='gap')['questions'][0]
        self.assertEqual(item['question']['status'],'open')
        self.assertEqual(item['attempts'][0]['result']['outcome'],'failed')
        # Omitting an old association in a new version never erases its history.
        self.call('upsert_research_question',self.proposal(version=1),'update')
        self.assertEqual(len(self.e.research_queue(question_id='gap')['questions'][0]['attempts']),1)
        self.call('upsert_research_question',self.proposal('canonical'),'canonical')
        merge = self.proposal(version=2,status='dismissed')
        merge['question']['merge_into'] = dict(id='canonical',version=1)
        self.call('upsert_research_question',merge,'merge')
        self.assertEqual(len(self.e.research_queue(question_id='canonical')['questions'][0]['attempts']),1)
        self.assertTrue(self.e.audit()['ok'])

    def test_due_filter_and_cli_are_read_only(self):
        later = self.proposal('later',status='deferred')
        later['question']['due_at'] = '2026-11-01T00:00:00+08:00'
        self.call('upsert_research_question',later,'later')
        self.call('upsert_research_question',self.proposal('now'),'now')
        before = self.e.audit()
        result = subprocess.run([sys.executable,'-B','-X','utf8',str(ROOT/'scripts/coach.py'),
            '--workspace',str(self.path),'research-queue','--as-of',START],capture_output=True,text=True)
        self.assertEqual(result.returncode,0,result.stderr)
        self.assertEqual([i['question']['id'] for i in json.loads(result.stdout)['questions']],['now'])
        self.assertEqual(self.e.audit(),before)

    def test_related_queue_filters_public_terms_and_exact_reference(self):
        self.call('upsert_research_question',self.proposal(),'create')
        other = self.proposal('other')
        other['question'].update(public_terms=['strength'],reference_ids=[])
        self.call('upsert_research_question',other,'other')
        before = self.e.audit()
        result = self.e.research_queue(terms=['PROGRESS'],reference_ids=[self.key])
        self.assertEqual([item['question']['id'] for item in result['questions']],['gap'])
        self.assertEqual(self.e.research_queue(terms=['strength'],reference_ids=[self.key])['questions'],[])
        self.assertEqual(self.e.research_queue(terms=['Synthetic coverage gap'])['questions'],[])
        self.assertEqual(self.e.audit(),before)

    def test_weekly_scope_remains_discoverable_when_due_questions_change(self):
        self.call('upsert_research_question',self.proposal(),'create')
        opened = self.call('begin_research_round',dict(mode='weekly',task_id='first',question_ids=['gap']),'begin')
        self.call('upsert_research_question',self.proposal(version=1,status='resolved'),'resolve')
        self.call('upsert_research_question',self.proposal('new-gap'),'new-gap')
        reopened = Engine(self.path)
        try:
            queue = reopened.research_queue(as_of=START)
            self.assertEqual([item['question']['id'] for item in queue['questions']],['new-gap'])
            self.assertEqual(queue['rounds'][0]['id'],opened['round_id'])
            self.assertEqual(queue['rounds'][0]['question_ids'],['gap'])
        finally:
            reopened.close()

    def test_offline_review_defers_seven_days_and_catches_up_once(self):
        from datetime import datetime, timedelta
        self.call('upsert_research_question',self.proposal(),'create')
        opened = self.call('begin_research_round',dict(mode='weekly',task_id='review',question_ids=['gap']),'begin')
        rid = opened['round_id']
        self.call('reserve_research_request',dict(round_id=rid,question_id='gap',operation='page',
            public_query='running progression',byte_limit=100,token_limit=100),'offline-read')
        self.call('complete_research_request',dict(round_id=rid,reservation_id='offline-read',outcome='failed',
            bytes_used=None,tokens_used=None,source='Synthetic',reading_scope='Unavailable',result='Offline',candidate_keys=[]),'offline-result')
        due = datetime.fromisoformat(START)+timedelta(days=7)
        deferred = self.proposal(version=1,status='deferred')
        deferred['question'].update(due_at=due.isoformat(),reason='Offline; no new direction; review in seven days')
        self.call('upsert_research_question',deferred,'defer')
        self.assertEqual(self.e.research_queue(as_of=(due-timedelta(seconds=1)).isoformat())['questions'],[])
        self.assertEqual(len(self.e.research_queue(as_of=due.isoformat())['questions']),1)
        # The host was absent for several weeks and begins only the current review.
        resumed_at = (due+timedelta(days=21)).isoformat()
        reopened = Engine(self.path)
        try:
            payload = dict(mode='weekly',task_id='resumed-review',question_ids=['gap'])
            first = reopened.apply(dict(at=resumed_at,session_id='test',request_id='resume',action='begin_research_round',payload=payload))
            second = reopened.apply(dict(at=resumed_at,session_id='test',request_id='repeat',action='begin_research_round',payload=payload))
            self.assertEqual(first['round_id'],second['round_id'])
            queue = reopened.research_queue(as_of=resumed_at)
            self.assertEqual(len(queue['rounds']),2)
            self.assertEqual(queue['questions'][0]['question']['status'],'deferred')
            self.assertEqual(queue['questions'][0]['round_attempts'][0]['request']['receipt']['result'],'Offline')
            self.assertTrue(reopened.audit()['ok'])
        finally:
            reopened.close()

    def test_related_cli_and_alias_filters_are_read_only(self):
        self.call('upsert_research_question',self.proposal('a'),'a')
        other = self.proposal('b')
        other['question'].update(public_terms=['sprint'],reference_ids=[])
        self.call('upsert_research_question',other,'b')
        merged = self.proposal('a',version=1,status='dismissed')
        merged['question']['merge_into'] = dict(id='b',version=1)
        self.call('upsert_research_question',merged,'merge')
        before = self.e.audit()
        command = [sys.executable,'-B','-X','utf8',str(ROOT/'scripts/coach.py'),'--workspace',str(self.path),
            'research-queue','--term','PROGRESS','--reference',self.key]
        result = subprocess.run(command,capture_output=True,text=True)
        self.assertEqual(result.returncode,0,result.stderr)
        self.assertEqual([item['question']['id'] for item in json.loads(result.stdout)['questions']],['b'])
        for kwargs in (dict(terms=[' ']),dict(terms='running'),dict(question_id='a',terms=['running'])):
            with self.assertRaises(ValidationError): self.e.research_queue(**kwargs)
        self.assertEqual(self.e.audit(),before)

    def test_projection_failure_recovers_original_envelope(self):
        envelope = dict(request_id='create',session_id='test',at=START,action='upsert_research_question',payload=self.proposal())
        with patch('athlete_coach.store.os.replace',side_effect=OSError('Synthetic disk failure')):
            with self.assertRaises(OSError): self.e.apply(envelope)
        self.assertEqual(self.e.apply(envelope)['version'],1)
        self.assertEqual(len(self.e.research_queue(question_id='gap')['questions'][0]['history']),1)
        self.assertTrue(self.e.audit()['ok'])

    def test_stale_merge_target_and_self_merge_are_atomic(self):
        self.call('upsert_research_question',self.proposal('a'),'a')
        self.call('upsert_research_question',self.proposal('b'),'b')
        self.call('upsert_research_question',self.proposal('a',1),'a2')
        before = self.e.audit()
        p = self.proposal('b',1,'dismissed')
        p['question']['merge_into'] = dict(id='a',version=1)
        with self.assertRaises(Conflict): self.call('upsert_research_question',p,'stale')
        p['question']['merge_into'] = dict(id='b',version=1)
        with self.assertRaises(ValidationError): self.call('upsert_research_question',p,'self')
        self.assertEqual(self.e.audit(),before)

