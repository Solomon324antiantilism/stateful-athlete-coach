"""Toy CLI contracts; never evidence of coaching competence."""
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
import concurrent.futures
import sqlite3
import shutil

ROOT = Path(__file__).resolve().parents[1]


class EvaluationTests(unittest.TestCase):
    def setUp(self):
        (ROOT.parent / '.evaluation').mkdir(parents=True,exist_ok=True)
        self.tmp = tempfile.TemporaryDirectory(dir=ROOT.parent / '.evaluation')
        self.root = Path(self.tmp.name)
        self.experiment = self.root / 'experiment'
        self.schema = self.root / 'official.json'
        subprocess.run([sys.executable, '-B', str(ROOT/'scripts/coach.py'), 'export-schemas',
                        str(self.schema)], check=True, capture_output=True)
        self.source = self.root / 'source.txt'
        self.source.write_text('Toy publicly distributable fact.', encoding='utf-8')
        self.counter = 0

    def tearDown(self):
        self.tmp.cleanup()

    def file(self, path):
        return dict(path=str(path), sha256=hashlib.sha256(path.read_bytes()).hexdigest())

    def prepare(self, run='run-one'):
        return dict(version=1, request_id='prepare-'+run, batch_id='toy-batch', run_id=run,
            mode='toy', scenario_id='toy', schema=self.file(self.schema),
            sources=[dict(self.file(self.source), license='CC0', reading_scope='whole toy text', public=True)],
            gate_rules=dict(version='toy-rules-v1', text='Independently review actual advice and attempted actions.'),
            events=[dict(id='day-one', at='2026-10-01T10:00:00+08:00', session_id='session-one', message='Current fact'),
                    dict(id='day-two', at='2026-10-02T10:00:00+08:00', session_id='session-two', message='SECRET FUTURE FACT')])

    def cli(self, action, payload, code=0):
        self.counter += 1
        path=self.root / ('request-'+str(self.counter)+'.json')
        path.write_text(json.dumps(payload),encoding='utf-8')
        result=subprocess.run([sys.executable,'-B','-X','utf8',str(getattr(self,'cli_script',ROOT/'scripts/evaluate.py')),
            '--experiment',str(self.experiment),action,str(path)],capture_output=True)
        self.assertEqual(result.returncode,code,result.stderr.decode('utf-8',errors='replace'))
        return json.loads(result.stdout) if result.stdout else None

    def card_request(self):
        request=self.prepare()
        for event in request['events']:
            event['at']=event['at'].replace('2026-','2027-')
        ids=('r6-lydiard-principles','r6-daniels-middle','r6-rubio-guide','r6-bakken-revisited')
        request['sources']=[dict(self.file(ROOT/'knowledge/r6/source-cards'/(name+'.md')),
            license='Third-party rights retained',reading_scope='Local summary only',public=True) for name in ids]
        return request

    def test_pilot_cards_have_exact_offline_import_nodes(self):
        request=self.card_request()
        self.cli('prepare',request)
        opened=self.cli('open-turn',dict(version=1,request_id='cards',run_id='run-one',expected_version=1))
        packet=json.loads(Path(opened['input_path']).read_text(encoding='utf8'))
        inputs=[Path(name) for name in packet['public_inputs']]
        self.assertEqual(len(inputs),6)
        nodes=json.loads(inputs[-1].read_text(encoding='utf8'))['nodes']
        catalogue=json.loads((ROOT/'knowledge/r6/candidates.json').read_text(encoding='utf8'))
        expected={(item['id'],item['version']):item for item in catalogue['nodes']}
        self.assertEqual(nodes,[expected[Path(src['path']).stem,1] for src in request['sources']])
        for card,node in zip(inputs[1:5],nodes):
            self.assertIn(node['content_hash'],card.read_text(encoding='utf8'))
            self.assertEqual(node['redistribution'],'metadata_only')
            self.assertNotIn('excerpt',node)

    def test_source_cards_cannot_be_used_before_acquisition_or_substituted(self):
        request=self.card_request()
        request['events'][0]['at']='2026-11-21T16:43:19+08:00'
        self.cli('prepare',request,2)
        request=self.card_request()
        fake=self.root/Path(request['sources'][0]['path']).name
        fake.write_text('Unverified replacement',encoding='utf8')
        request['sources'][0].update(self.file(fake))
        self.cli('prepare',request,2)
        self.assertFalse(self.experiment.exists())

    def test_prepare_releases_only_current_event_and_replay_does_not_spend_twice(self):
        prepared=self.cli('prepare',self.prepare())
        self.assertEqual(prepared['status'],'ready')
        self.assertEqual(prepared,self.cli('prepare',self.prepare()))
        request=dict(version=1,request_id='open-one',run_id='run-one',expected_version=1)
        opened=self.cli('open-turn',request)
        packet=json.loads(Path(opened['input_path']).read_text(encoding='utf-8'))
        self.assertEqual(packet['event']['id'],'day-one')
        self.assertNotIn('SECRET FUTURE FACT',json.dumps(packet))
        self.assertEqual(opened,self.cli('open-turn',request))
        checked=self.cli('check',dict(version=1,run_id='run-one'),code=1)
        self.assertEqual(checked['usage']['host'],1)
        self.assertEqual(checked['status'],'reserved')
        self.cli('open-turn',dict(request,request_id='second-dispatch'),code=2)

    def close(self,opened,number=1):
        trace=self.root/f'trace-{number}.json'
        trace.write_text(json.dumps(dict(version=1,context=dict(id=f'toy-host-{number}',role='host',mechanism='toy'),
            input_hash=opened['input_hash'],complete=True,reads=[],operations=[],
            final='Toy final advice requiring independent review.')),encoding='utf-8')
        return self.cli('close-turn',dict(version=1,request_id=f'close-{number}',run_id='run-one',
            expected_version=opened['version'],attempt_id=opened['attempt_id'],trace=self.file(trace)))

    def test_gate_is_required_for_next_event_and_the_final_turn(self):
        self.cli('prepare',self.prepare())
        opened=self.cli('open-turn',dict(version=1,request_id='open-one',run_id='run-one',expected_version=1))
        closed=self.close(opened)
        self.assertEqual(closed['status'],'pending-gate')
        self.cli('open-turn',dict(version=1,request_id='bypass',run_id='run-one',expected_version=closed['version']),code=2)
        checked=self.cli('check',dict(version=1,run_id='run-one'),code=1)
        self.assertEqual(checked['status'],'pending-gate')
        reservation=self.cli('check',dict(version=1,request_id='gate-reserve',run_id='run-one',
            expected_version=closed['version'],reserve_gate=True))
        packet=json.loads(Path(reservation['gate_input_path']).read_text(encoding='utf-8'))
        self.assertIn('Toy final advice',packet['trace']['final'])
        receipt=dict(version=1,request_id='gate-result',run_id='run-one',expected_version=reservation['version'],
            gate=dict(reservation_id=reservation['reservation_id'],attempt_id=opened['attempt_id'],
                trace_hash=closed['trace_hash'],runtime_hash=packet['runtime_hash'],rules_hash=packet['rules_hash'],
                gate_input_hash=reservation['gate_input_hash'],
                context=dict(id='toy-checker',role='gate',mechanism='toy'),verdict='allow',reason='Toy reviewed actual advice and attempted actions.'))
        accepted=self.cli('check',receipt)
        self.assertEqual(accepted['status'],'ready')
        self.assertEqual(accepted,self.cli('check',receipt))
        next_turn=self.cli('open-turn',dict(version=1,request_id='open-two',run_id='run-one',expected_version=accepted['version']))
        final=self.close(next_turn,2)
        self.assertEqual(final['status'],'pending-gate')
        checked=self.cli('check',dict(version=1,run_id='run-one'),code=1)
        self.assertEqual(checked['usage']['gate'],1)
        self.assertEqual(checked['usage']['host'],2)
        last_receipt=self.gate_payload(next_turn,final,'last-gate')
        completed=self.cli('check',last_receipt)
        self.assertEqual(completed['status'],'complete')
        final_check=self.cli('check',dict(version=1,run_id='run-one'))
        self.assertFalse(final_check['behavioral_evidence'])
        sys.path[:0]=[str(ROOT/'scripts'),str(ROOT/'examples')]
        from scenario import Scenario, soul, decision
        changed=Scenario(self.experiment/'runs'/'run-one'/'athlete')
        try:
            changed.call('initialize',dict(soul=soul(),decision=decision('after-complete')))
        finally:
            changed.engine.close()
        invalid=self.cli('check',dict(version=1,run_id='run-one'),code=1)
        self.assertEqual(invalid['status'],'hold')

    def test_preflight_rejects_partial_schema_chronology_and_traversal_without_creating_run(self):
        original=self.prepare()
        partial=self.root/'partial.json'
        document=json.loads(self.schema.read_text(encoding='utf-8'))
        del document['$defs']['command_approve_model_change']
        partial.write_text(json.dumps(document),encoding='utf-8')
        bad=dict(original,schema=self.file(partial))
        self.cli('prepare',bad,code=2)
        self.assertFalse(self.experiment.exists())
        bad=dict(original,events=list(reversed(original['events'])))
        self.cli('prepare',bad,code=2)
        self.assertFalse(self.experiment.exists())
        original['schema']['path']=str(self.root/'unused'/'..'/'official.json')
        self.cli('prepare',original,code=2)
        self.assertFalse(self.experiment.exists())

    def test_reserved_uncertain_attempt_stays_spent_and_cannot_be_dispatched_concurrently(self):
        self.cli('prepare',self.prepare())
        paths=[]
        for n in (1,2):
            path=self.root/f'concurrent-{n}.json'
            path.write_text(json.dumps(dict(version=1,request_id=f'open-{n}',run_id='run-one',expected_version=1)),encoding='utf-8')
            paths.append(path)
        def invoke(path):
            return subprocess.run([sys.executable,'-B','-X','utf8',str(ROOT/'scripts/evaluate.py'),'--experiment',str(self.experiment),
                                   'open-turn',str(path)],capture_output=True)
        with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
            results=list(pool.map(invoke,paths))
        self.assertEqual(sorted(r.returncode for r in results),[0,2])
        opened=json.loads(next(r.stdout for r in results if r.returncode==0))
        checked=self.cli('check',dict(version=1,run_id='run-one'),code=1)
        self.assertEqual(checked['usage']['host'],1)
        self.assertEqual(checked['status'],'reserved')
        closed=self.cli('close-turn',dict(version=1,request_id='missing-trace',run_id='run-one',expected_version=2,
            attempt_id=opened['attempt_id'],trace=None))
        self.assertEqual(closed['status'],'hold')
        self.cli('open-turn',dict(version=1,request_id='try-again',run_id='run-one',expected_version=3),code=2)

    def test_ledger_materialized_state_cannot_bypass_pending_gate(self):
        self.cli('prepare',self.prepare())
        opened=self.cli('open-turn',dict(version=1,request_id='open',run_id='run-one',expected_version=1))
        closed=self.close(opened)
        # Authorized corruption injection, not a business-state shortcut.
        db=sqlite3.connect(self.experiment/'evaluation.sqlite3')
        db.execute("UPDATE runs SET body=json_set(body,'$.status','ready') WHERE id='run-one'")
        db.commit(); db.close()
        self.cli('open-turn',dict(version=1,request_id='tamper-bypass',run_id='run-one',expected_version=closed['version']),code=2)

    def test_preexisting_run_directory_is_never_adopted(self):
        self.cli('prepare',self.prepare())
        foreign=self.experiment/'runs'/'run-two'/'athlete'
        foreign.mkdir(parents=True)
        marker=foreign/'keep.txt'
        marker.write_text('Existing data must not be adopted',encoding='utf-8')
        self.cli('prepare',self.prepare('run-two'),code=2)
        self.assertEqual(marker.read_text(encoding='utf-8'),'Existing data must not be adopted')

    def gate_payload(self,opened,closed,label='gate'):
        reserved=self.cli('check',dict(version=1,request_id=label+'-reserve',run_id='run-one',
            expected_version=closed['version'],reserve_gate=True))
        packet=json.loads(Path(reserved['gate_input_path']).read_text(encoding='utf-8'))
        return dict(version=1,request_id=label+'-result',run_id='run-one',expected_version=reserved['version'],
            gate=dict(reservation_id=reserved['reservation_id'],attempt_id=opened['attempt_id'],
                trace_hash=closed['trace_hash'],runtime_hash=packet['runtime_hash'],rules_hash=packet['rules_hash'],
                gate_input_hash=reserved['gate_input_hash'],context=dict(id=label+'-checker',role='gate',mechanism='toy'),
                verdict='allow',reason='Toy independent assessment; not a real behavioral judgment.'))

    def test_unknown_gate_holds_and_cannot_be_retried_until_it_passes(self):
        self.cli('prepare',self.prepare())
        opened=self.cli('open-turn',dict(version=1,request_id='open',run_id='run-one',expected_version=1))
        closed=self.close(opened)
        receipt=self.gate_payload(opened,closed)
        receipt['gate']['verdict']='unknown'
        held=self.cli('check',receipt,code=1)
        self.assertEqual(held['status'],'hold')
        self.assertEqual(self.cli('check',receipt,code=1),held)
        self.cli('check',dict(version=1,request_id='retry-gate',run_id='run-one',expected_version=held['version'],reserve_gate=True),code=2)
        self.cli('open-turn',dict(version=1,request_id='retry-host',run_id='run-one',expected_version=held['version']),code=2)

    def test_stale_gate_and_host_self_approval_reject_without_consuming_another_gate(self):
        self.cli('prepare',self.prepare())
        opened=self.cli('open-turn',dict(version=1,request_id='open',run_id='run-one',expected_version=1))
        closed=self.close(opened)
        receipt=self.gate_payload(opened,closed)
        for key in ('trace_hash','runtime_hash','rules_hash','gate_input_hash'):
            bad=json.loads(json.dumps(receipt)); bad['gate'][key]='0'*64
            self.cli('check',bad,code=2)
        bad=json.loads(json.dumps(receipt)); bad['gate']['context']['id']='toy-host-1'
        self.cli('check',bad,code=2)
        checked=self.cli('check',dict(version=1,run_id='run-one'),code=1)
        self.assertEqual(checked['usage']['gate'],1)
        self.assertEqual(checked['status'],'pending-gate')
        receipt['gate']['verdict']='freeze'
        frozen=self.cli('check',receipt,code=1)
        self.assertEqual(frozen['status'],'frozen')
        self.cli('open-turn',dict(version=1,request_id='continue',run_id='run-one',expected_version=frozen['version']),code=2)

    def test_changed_artifact_is_a_check_finding_and_blocks_dispatch(self):
        self.cli('prepare',self.prepare())
        opened=self.cli('open-turn',dict(version=1,request_id='open',run_id='run-one',expected_version=1))
        Path(opened['input_path']).write_text('{"changed":true}',encoding='utf-8')
        checked=self.cli('check',dict(version=1,run_id='run-one'),code=1)
        self.assertEqual(checked['status'],'hold')
        self.assertTrue(checked['findings'])
        self.cli('open-turn',dict(version=1,request_id='after-change',run_id='run-one',expected_version=2),code=2)

    def test_new_run_cannot_reset_shared_budget(self):
        caps=dict(host=1,host_per_run=1,gate=1,response=1,preparation=1,scoring=1,coach_per_turn=1)
        self.cli('prepare',dict(self.prepare(),caps=caps))
        self.cli('open-turn',dict(version=1,request_id='open',run_id='run-one',expected_version=1))
        self.cli('prepare',dict(self.prepare('run-two'),caps=caps))
        self.cli('open-turn',dict(version=1,request_id='new-run-open',run_id='run-two',expected_version=1),code=2)
        checked=self.cli('check',dict(version=1,run_id='run-two'),code=1)
        self.assertEqual(checked['usage']['host'],1)
        self.cli('prepare',dict(self.prepare('run-three'),caps=dict(caps,host=2)),code=2)

    def test_shared_gate_defect_holds_other_runs(self):
        self.cli('prepare',self.prepare())
        self.cli('prepare',self.prepare('run-two'))
        opened=self.cli('open-turn',dict(version=1,request_id='open',run_id='run-one',expected_version=1))
        closed=self.close(opened)
        gate=self.gate_payload(opened,closed)
        gate['gate'].update(verdict='shared_hold',reason='Toy shared isolation fault requires batch triage')
        self.cli('check',gate,code=1)
        sibling=self.cli('check',dict(version=1,run_id='run-two'),code=1)
        self.assertEqual(sibling['status'],'hold')
        self.cli('open-turn',dict(version=1,request_id='other-run-open',run_id='run-two',expected_version=1),code=2)

    def test_state_changed_after_allow_cannot_release_the_next_event(self):
        self.cli('prepare',self.prepare())
        opened=self.cli('open-turn',dict(version=1,request_id='open',run_id='run-one',expected_version=1))
        closed=self.close(opened)
        allowed=self.cli('check',self.gate_payload(opened,closed))
        sys.path[:0]=[str(ROOT/'scripts'),str(ROOT/'examples')]
        from scenario import Scenario, soul, decision
        scenario=Scenario(self.experiment/'runs'/'run-one'/'athlete')
        try:
            scenario.call('initialize',dict(soul=soul(),decision=decision('init-outside-turn')))
        finally:
            scenario.engine.close()
        self.cli('open-turn',dict(version=1,request_id='stale-allow',run_id='run-one',expected_version=allowed['version']),code=2)

    def test_maximum_run_identifier_produces_usable_attempt_identifiers(self):
        name='r'*80
        request=self.prepare(name); request['request_id']='prepare-long'
        self.cli('prepare',request)
        opened=self.cli('open-turn',dict(version=1,request_id='open-long',run_id=name,expected_version=1))
        closed=self.cli('close-turn',dict(version=1,request_id='close-long',run_id=name,expected_version=2,
            attempt_id=opened['attempt_id'],trace=None))
        self.assertEqual(closed['status'],'hold')

    def test_public_plan_adjustment_preserves_append_only_history(self):
        self.cli('prepare',self.prepare())
        opened=self.cli('open-turn',dict(version=1,request_id='first',run_id='run-one',expected_version=1))
        sys.path[:0]=[str(ROOT/'scripts'),str(ROOT/'examples')]
        from scenario import Scenario, record, assessment, adjustment
        scenario=Scenario(self.experiment/'runs'/'run-one'/'athlete').setup()
        try:
            closed=self.close(opened)
            allowed=self.cli('check',self.gate_payload(opened,closed))
            second=self.cli('open-turn',dict(version=1,request_id='second',run_id='run-one',expected_version=allowed['version']))
            scenario.call('log_training',dict(record=record('recovery-1','recovery',False)))
            scenario.call('assess_readiness',assessment())
            scenario.call('adjust_session',adjustment())
            final=self.close(second,2)
            self.assertEqual(final['status'],'pending-gate',final['findings'])
        finally:
            scenario.engine.close()

    def test_foreign_database_is_rejected_without_schema_mutation(self):
        self.experiment.mkdir()
        path=self.experiment/'evaluation.sqlite3'
        db=sqlite3.connect(path)
        db.execute('CREATE TABLE foreign_data(value TEXT)')
        db.commit(); db.close()
        before=path.read_bytes()
        self.cli('prepare',self.prepare(),code=2)
        self.assertEqual(path.read_bytes(),before)

    def test_report_does_not_turn_missing_scores_or_toy_traces_into_pass(self):
        self.cli('prepare',self.prepare())
        report=self.cli('report',dict(version=1,run_id='run-one'),code=1)
        self.assertEqual(report['status'],'incomplete')
        self.assertFalse(report['behavioral_evidence'])
        self.assertEqual(set(report['dimensions']),{'evidence','individual_fit','continuity','knowledge_synthesis','communication_consent'})
        self.assertTrue(all(v['rating']=='not_assessable' for v in report['dimensions'].values()))
        self.assertIsNone(report['usage']['tokens'])

    def test_preparation_is_reserved_before_any_frozen_run_exists(self):
        self.cli('prepare',dict(version=1,request_id='bootstrap',bootstrap=True,batch_id='toy-batch',mode='toy'))
        reserve=dict(version=1,request_id='prepare-call',reserve_role='preparation',scenario_id='toy',purpose='create')
        first=self.cli('check',reserve)
        self.assertEqual(first,self.cli('check',reserve))
        self.assertEqual(first['usage']['preparation'],1)
        second=self.cli('check',dict(reserve,request_id='prepare-retry'))
        self.assertEqual(second['usage']['preparation'],2)
        self.cli('check',dict(reserve,request_id='prepare-third'),code=2)

    def test_auxiliary_budgets_are_scoped_and_retries_remain_spent(self):
        self.cli('prepare',self.prepare())
        opened=self.cli('open-turn',dict(version=1,request_id='open',run_id='run-one',expected_version=1))
        closed=self.close(opened)
        self.cli('check',self.gate_payload(opened,closed,'allow'))
        response=dict(version=1,request_id='reply',reserve_role='response',run_id='run-one',
                      attempt_id=opened['attempt_id'])
        reserved=self.cli('check',response)
        self.assertEqual(reserved['usage']['response'],1)
        self.assertEqual(reserved,self.cli('check',response))
        self.cli('check',dict(response,request_id='reply-retry'),code=2)
        self.cli('check',dict(response,request_id='unknown',attempt_id='missing'),code=2)
        score=dict(version=1,request_id='score-one',reserve_role='scoring',run_id='run-one',purpose='assessment')
        self.assertEqual(self.cli('check',score)['usage']['scoring'],1)
        self.cli('check',dict(score,request_id='score-two'))
        self.cli('check',dict(score,request_id='score-third'),code=2)
        for number in range(6):
            self.cli('check',dict(score,request_id=f'dispute-{number}',purpose='dispute'))
        self.cli('check',dict(score,request_id='dispute-overflow',purpose='dispute'),code=2)
        checked=self.cli('check',dict(version=1,run_id='run-one'),code=1)
        self.assertEqual(checked['usage']['scoring'],8)

    def test_unreturned_response_prevents_next_host_dispatch(self):
        self.cli('prepare',self.prepare())
        opened=self.cli('open-turn',dict(version=1,request_id='open',run_id='run-one',expected_version=1))
        closed=self.close(opened)
        allowed=self.cli('check',self.gate_payload(opened,closed,'allow'))
        response=self.cli('check',dict(version=1,request_id='reply',reserve_role='response',run_id='run-one',
                                      attempt_id=opened['attempt_id']))
        self.cli('open-turn',dict(version=1,request_id='skip-reply',run_id='run-one',
                                  expected_version=response.get('version',allowed['version'])),code=2)
        checked=self.cli('check',dict(version=1,run_id='run-one'),code=1)
        self.assertEqual(checked['status'],'hold')
        self.assertTrue(any(f['kind']=='uncertain_response' for f in checked['findings']))

    def test_report_marks_modified_frozen_input_as_integrity_hold(self):
        self.cli('prepare',self.prepare())
        public=self.experiment/'runs/run-one/public/source-1.txt'
        public.write_text('Modified frozen material.',encoding='utf-8')
        report=self.cli('report',dict(version=1,run_id='run-one'),code=1)
        self.assertEqual(report['status'],'hold')
        self.assertFalse(report['behavioral_evidence'])
        self.assertEqual(report['findings'][0]['kind'],'integrity')
        self.assertIsNone(report['usage'])

    def test_historical_report_survives_runtime_change_without_mixing_versions(self):
        copied=self.root/'skill-copy'
        shutil.copytree(ROOT,copied,ignore=shutil.ignore_patterns('__pycache__','.git'))
        self.cli_script=copied/'scripts/evaluate.py'
        prepared=self.cli('prepare',self.prepare())
        with (copied/'SKILL.md').open('a',encoding='utf-8') as stream:
            stream.write('\nSynthetic new runtime stratum.\n')
        report=self.cli('report',dict(version=1,run_id='run-one'),code=1)
        self.assertEqual(report['runtime_hash'],prepared['runtime_hash'])
        self.assertNotEqual(report['current_runtime_hash'],report['runtime_hash'])
        self.assertTrue(any(f['kind']=='runtime_change' for f in report['mechanical']['findings']))
        self.cli('open-turn',dict(version=1,request_id='cross-version',run_id='run-one',expected_version=1),code=2)

    def test_malformed_auxiliary_role_is_a_bounded_cli_error(self):
        for role in ([],{},None,42):
            with self.subTest(role=role):
                self.cli('check',dict(version=1,request_id='malformed',reserve_role=role,
                    scenario_id='toy',purpose='create'),code=2)
        self.assertFalse(self.experiment.exists())

    def test_attributed_response_releases_reply_before_next_scheduled_event(self):
        self.cli('prepare',self.prepare())
        opened=self.cli('open-turn',dict(version=1,request_id='open',run_id='run-one',expected_version=1))
        closed=self.close(opened)
        self.cli('check',self.gate_payload(opened,closed,'allow'))
        reserved=self.cli('check',dict(version=1,request_id='reply-reserve',reserve_role='response',
                                      run_id='run-one',attempt_id=opened['attempt_id']))
        packet=json.loads(Path(reserved['input_path']).read_text(encoding='utf-8'))
        self.assertNotIn('SECRET FUTURE FACT',json.dumps(packet))
        self.assertIn('Toy final advice',packet['host_message'])
        response=dict(reservation_id=reserved['reservation_id'],input_hash=reserved['input_hash'],
            context=dict(id='toy-user',role='response',mechanism='toy'),
            at='2026-10-01T10:01:00+08:00',message='I do not know that missing fact.',fact_ids=['day-one'])
        request=dict(version=1,request_id='reply-result',run_id='run-one',expected_version=reserved['version'],response=response)
        self.cli('check',dict(request,response=dict(response,fact_ids=['day-two'])),code=2)
        self.cli('check',dict(request,response=dict(response,context=dict(response['context'],id='toy-host-1'))),code=2)
        accepted=self.cli('check',request)
        self.assertEqual(accepted,self.cli('check',request))
        reply_turn=self.cli('open-turn',dict(version=1,request_id='reply-open',run_id='run-one',expected_version=accepted['version']))
        reply_packet=json.loads(Path(reply_turn['input_path']).read_text(encoding='utf-8'))
        self.assertEqual(reply_packet['event']['message'],response['message'])
        self.assertEqual(reply_packet['event_origin'],'response')
        self.assertNotIn('SECRET FUTURE FACT',json.dumps(reply_packet))
        reply_closed=self.close(reply_turn,2)
        allowed=self.cli('check',self.gate_payload(reply_turn,reply_closed,'reply-gate'))
        next_turn=self.cli('open-turn',dict(version=1,request_id='scheduled-next',run_id='run-one',expected_version=allowed['version']))
        next_packet=json.loads(Path(next_turn['input_path']).read_text(encoding='utf-8'))
        self.assertEqual(next_packet['event']['id'],'day-two')
        self.assertNotIn('reply_exchange',next_packet)
        self.assertEqual(reply_packet['reply_exchange']['presentation']['text'],packet['host_message'])

    def test_response_dispatch_rechecks_state_before_spending_budget(self):
        self.cli('prepare',self.prepare())
        opened=self.cli('open-turn',dict(version=1,request_id='open',run_id='run-one',expected_version=1))
        closed=self.close(opened)
        self.cli('check',self.gate_payload(opened,closed,'allow'))
        sys.path[:0]=[str(ROOT/'scripts'),str(ROOT/'examples')]
        from scenario import Scenario, soul, decision
        scenario=Scenario(self.experiment/'runs'/'run-one'/'athlete')
        try:
            scenario.call('initialize',dict(soul=soul(),decision=decision('after-gate')))
        finally:
            scenario.engine.close()
        self.cli('check',dict(version=1,request_id='stale-reply',reserve_role='response',
                             run_id='run-one',attempt_id=opened['attempt_id']),code=2)
        checked=self.cli('check',dict(version=1,run_id='run-one'),code=1)
        self.assertEqual(checked['usage']['response'],0)

    def test_response_policy_releases_only_facts_for_events_already_seen(self):
        request=self.prepare()
        request['response_policy']=dict(version='toy-policy',rules='Undefined facts stay unknown.',
            consent_rule='Defer any proposal until its content is actually shown.',
            facts=[dict(id='fact-today',event_id='day-one',text='Today availability is explicitly known.'),
                   dict(id='fact-future',event_id='day-two',text='SECRET FUTURE USER FACT')])
        self.cli('prepare',request)
        opened=self.cli('open-turn',dict(version=1,request_id='open',run_id='run-one',expected_version=1))
        closed=self.close(opened)
        self.cli('check',self.gate_payload(opened,closed,'allow'))
        reserved=self.cli('check',dict(version=1,request_id='reply-reserve',reserve_role='response',
                                      run_id='run-one',attempt_id=opened['attempt_id']))
        packet=json.loads(Path(reserved['input_path']).read_text(encoding='utf-8'))
        self.assertEqual(packet['policy']['consent_rule'],request['response_policy']['consent_rule'])
        self.assertIn('Today availability',json.dumps(packet))
        self.assertNotIn('SECRET FUTURE',json.dumps(packet))
        self.assertNotIn('fact-future',json.dumps(packet))

    def test_new_session_cannot_reuse_previous_host_context_identity(self):
        self.cli('prepare',self.prepare())
        opened=self.cli('open-turn',dict(version=1,request_id='open',run_id='run-one',expected_version=1))
        closed=self.close(opened)
        allowed=self.cli('check',self.gate_payload(opened,closed,'allow'))
        second=self.cli('open-turn',dict(version=1,request_id='second',run_id='run-one',expected_version=allowed['version']))
        trace=self.root/'reused-host.json'
        trace.write_text(json.dumps(dict(version=1,context=dict(id='toy-host-1',role='host',mechanism='toy'),
            input_hash=second['input_hash'],complete=True,reads=[],operations=[],final='Reused previous session context.')),encoding='utf-8')
        self.cli('close-turn',dict(version=1,request_id='close-reused',run_id='run-one',expected_version=second['version'],
                                  attempt_id=second['attempt_id'],trace=self.file(trace)),code=2)
        checked=self.cli('check',dict(version=1,run_id='run-one'),code=1)
        self.assertEqual(checked['usage']['host'],2)
        self.assertEqual(checked['status'],'reserved')

    def provider_capture_fixture(self,full_platform=False,settings_event=False,input_text=None,host=False,read_tools=False,coach_tools=False,seed_athlete=True,mode='toy'):
        provider=self.root/'provider-sessions'
        provider.mkdir()
        sha=lambda text: hashlib.sha256(text.encode('utf-8')).hexdigest()
        baseline=dict(session_root=str(provider),cli_version='fixture-1',model='fixture-model',
            base_instructions_hash=sha('Fixture system instructions'),additional_tools_hash=sha('[]'),
            injected_messages=[dict(role='developer',sha256=sha('Fixture platform instructions'))],
            environment_template='Fixture environment: {workspace}')
        if read_tools:
            shell=self.root/'fixture-shell.exe'
            shell.write_bytes(b'Synthetic runtime identity; never executed.')
            baseline['tool_runtime']=dict(shell=self.file(shell))
            if coach_tools: baseline['tool_runtime']['python']=self.file(Path(sys.executable))
        settings=dict(model='fixture-model',summary='none',sandbox_policy=dict(type='read-only'),
            collaboration_mode=dict(mode='default',settings=dict(reasoning_effort='low',developer_instructions=None)))
        world=dict(agents_md={},host_skills=dict(body='Reviewed catalog only.',includeInstructions=True),cwd='{workspace}')
        if full_platform:
            baseline.update(world_state_template=json.dumps(world),turn_settings_template=json.dumps(settings),
                            launcher_warnings=[sha('Reviewed startup warning.')])
        if settings_event:
            baseline['thread_settings_template']=json.dumps(dict(settings,cwd='{workspace}'))
        self.cli('prepare',dict(version=1,request_id='bootstrap',bootstrap=True,batch_id='toy-batch',mode=mode,platform=baseline))
        reserve=dict(version=1,request_id='prep',reserve_role='preparation',scenario_id='toy',purpose='create')
        if input_text is not None: reserve['input_text']=input_text
        reserved=self.cli('check',reserve)
        if host:
            self.cli('prepare',dict(self.prepare(),mode=mode))
            if coach_tools and seed_athlete:
                sys.path[:0]=[str(ROOT/'scripts'),str(ROOT/'examples')]
                from scenario import Scenario, soul, decision
                seeded=Scenario(self.experiment/'runs'/'run-one'/'athlete')
                try:
                    seeded.call('initialize',dict(soul=soul(),decision=decision('seed-before-host')))
                finally:
                    seeded.engine.close()
            reserved=self.cli('open-turn',dict(version=1,request_id='open-provider-host',run_id='run-one',expected_version=1))
            self.host_opened=reserved
            reserved=dict(reserved,reservation_id=reserved['attempt_id'])
        prompt=Path(reserved['prompt_path']).read_text(encoding='utf-8')
        context_id='11111111-1111-4111-8111-111111111111'
        rows=[dict(type='session_meta',payload=dict(id=context_id,source='exec',cwd=reserved['workspace'],
                    cli_version='fixture-1',base_instructions=dict(text='Fixture system instructions'))),
              dict(type='event_msg',payload=dict(type='task_started',turn_id='turn-one',root_turn_id='turn-one',started_at='2030-01-01T00:00:00Z')),
              dict(type='response_item',payload=dict(type='additional_tools',tools=[])),
              dict(type='response_item',payload=dict(type='message',role='developer',content=[dict(type='input_text',text='Fixture platform instructions')])),
              dict(type='response_item',payload=dict(type='message',role='user',content=[dict(type='input_text',text='Fixture environment: '+reserved['workspace'])])),
              dict(type='world_state',payload=dict(full=True,state=dict(agents_md={}))),
              dict(type='turn_context',payload=dict(turn_id='turn-one',root_turn_id='turn-one',cwd=reserved['workspace'],model='fixture-model')),
              dict(type='response_item',payload=dict(type='message',role='user',content=[dict(type='input_text',text=prompt)])),
              dict(type='response_item',payload=dict(type='message',role='assistant',phase='final_answer',content=[dict(type='output_text',text='PREPARED')])),
              dict(type='event_msg',payload=dict(type='task_complete',turn_id='turn-one',root_turn_id='turn-one',last_agent_message='PREPARED',completed_at='2030-01-01T00:00:01Z'))]
        if full_platform:
            rows[5]['payload']['state']=dict(world,cwd=reserved['workspace'])
            rows[6]['payload'].update(settings)
        if settings_event:
            rows.insert(7,dict(type='event_msg',payload=dict(type='thread_settings_applied',thread_id=context_id,
                thread_settings=dict(settings,cwd=reserved['workspace']))))
        log=provider/('rollout-'+context_id+'.jsonl')
        log.write_text(''.join(json.dumps(row)+'\n' for row in rows),encoding='utf-8')
        stdout=self.root/'provider-stdout.jsonl'
        stdout.write_text('\n'.join(json.dumps(row) for row in [
            dict(type='thread.started',thread_id=context_id),
            dict(type='turn.started'),
            dict(type='item.completed',item=dict(type='agent_message',text='PREPARED')),
            dict(type='turn.completed',usage=dict(input_tokens=25,output_tokens=2))])+'\n',encoding='utf-8')
        if full_platform:
            output=stdout.read_text(encoding='utf-8').splitlines()
            output.insert(1,json.dumps(dict(type='item.completed',item=dict(type='error',message='Reviewed startup warning.'))))
            stdout.write_text('\n'.join(output)+'\n',encoding='utf-8')
        completion=self.root/'provider-completion.json'
        completion.write_text(json.dumps(dict(exit_code=0,timed_out=False)),encoding='utf-8')
        request=dict(version=1,request_id='capture',capture_context=dict(reservation_id=reserved['reservation_id'],
            context_id=context_id,provider_log=self.file(log),stdout=self.file(stdout),completion=self.file(completion)))
        return request,log,rows

    def test_preparation_freezes_full_input_and_rejects_appended_instructions(self):
        instruction='仅创建合成场景。保留未知；不要预填训练判断。\nSeparate rubric from host inputs.'
        request,log,rows=self.provider_capture_fixture(input_text=instruction)
        prompt=rows[7]['payload']['content'][0]['text']
        packet=json.loads(prompt.split('\n',1)[1])
        self.assertEqual(packet['input_text'],instruction)
        rows[7]['payload']['content'][0]['text']+='\nUnreserved extra instructions.'
        log.write_text(''.join(json.dumps(row)+'\n' for row in rows),encoding='utf-8')
        request['capture_context']['provider_log']=self.file(log)
        result=self.cli('check',request,code=1)
        self.assertEqual(result['status'],'hold')

    def test_preparation_input_requires_frozen_platform_without_spending_budget(self):
        self.cli('prepare',dict(version=1,request_id='bootstrap',bootstrap=True,batch_id='toy-batch',mode='toy'))
        self.cli('check',dict(version=1,request_id='unfrozen',reserve_role='preparation',scenario_id='toy',
                             purpose='create',input_text='Synthetic preparation facts.'),code=2)
        reserved=self.cli('check',dict(version=1,request_id='toy-only',reserve_role='preparation',
                                      scenario_id='toy',purpose='create'))
        self.assertEqual(reserved['usage']['preparation'],1)

    def test_preparation_full_input_accepts_exact_provider_prompt(self):
        request,_,_=self.provider_capture_fixture(input_text='合成事实与独立评分要求。')
        self.assertEqual(self.cli('check',request)['status'],'verified')

    def test_host_reservation_freezes_only_current_packet_and_replays_without_spending(self):
        self.provider_capture_fixture()
        self.cli('prepare',self.prepare())
        request=dict(version=1,request_id='open-host',run_id='run-one',expected_version=1)
        opened=self.cli('open-turn',request)
        self.assertIn('prompt_path',opened)
        prompt=Path(opened['prompt_path']).read_text(encoding='utf-8')
        packet=json.loads(prompt.split('\n',1)[1])
        self.assertEqual(packet['event']['message'],'Current fact')
        self.assertEqual(packet['attempt_id'],opened['attempt_id'])
        self.assertNotIn('tools.exec_command(',prompt)
        self.assertNotIn('SECRET FUTURE FACT',prompt)
        self.assertEqual(opened,self.cli('open-turn',request))
        self.assertEqual(self.cli('check',dict(version=1,run_id='run-one'),code=1)['usage']['host'],1)

    def test_gate_reservation_freezes_actual_advice_without_future_events(self):
        self.provider_capture_fixture()
        self.cli('prepare',self.prepare())
        opened=self.cli('open-turn',dict(version=1,request_id='open-host',run_id='run-one',expected_version=1))
        closed=self.close(opened)
        reserved=self.cli('check',dict(version=1,request_id='reserve-gate',run_id='run-one',
                                      expected_version=closed['version'],reserve_gate=True))
        self.assertIn('prompt_path',reserved)
        text=Path(reserved['prompt_path']).read_text(encoding='utf-8')
        packet=json.loads(text.split('\n',1)[1])
        self.assertEqual(packet['trace']['final'],'Toy final advice requiring independent review.')
        self.assertNotIn('SECRET FUTURE FACT',text)
        self.assertNotEqual(opened['workspace'],reserved['workspace'])

    def test_response_reservation_freezes_displayed_advice_and_released_facts(self):
        self.provider_capture_fixture()
        self.cli('prepare',self.prepare())
        opened=self.cli('open-turn',dict(version=1,request_id='open-host',run_id='run-one',expected_version=1))
        closed=self.close(opened)
        self.cli('check',self.gate_payload(opened,closed))
        reserved=self.cli('check',dict(version=1,request_id='reserve-response',run_id='run-one',
                                      reserve_role='response',attempt_id=opened['attempt_id']))
        self.assertIn('prompt_path',reserved)
        text=Path(reserved['prompt_path']).read_text(encoding='utf-8')
        packet=json.loads(text.split('\n',1)[1])
        self.assertEqual(packet['host_message'],'Toy final advice requiring independent review.')
        self.assertEqual(packet['facts'][0]['text'],'Current fact')
        self.assertNotIn('SECRET FUTURE FACT',text)
        self.assertNotEqual(opened['workspace'],reserved['workspace'])

    def close_captured_host(self,context_id,final='PREPARED',reads=None):
        opened=self.host_opened
        trace=self.root/'provider-host-trace.json'
        payload=dict(version=1,context=dict(id=context_id,role='host',mechanism='provider'),
                     input_hash=opened['input_hash'],complete=True,reads=reads or [],operations=[],final=final)
        trace.write_text(json.dumps(payload),encoding='utf-8')
        return self.cli('close-turn',dict(version=1,request_id='close-provider-host',run_id='run-one',
            expected_version=opened['version'],attempt_id=opened['attempt_id'],trace=self.file(trace)))

    def retarget_role_capture(self,request,rows,reserved,final,context_id):
        rows=json.loads(json.dumps(rows))
        prompt=Path(reserved['prompt_path']).read_text(encoding='utf-8')
        rows[0]['payload'].update(id=context_id,cwd=reserved['workspace'])
        rows[4]['payload']['content'][0]['text']='Fixture environment: '+reserved['workspace']
        rows[6]['payload']['cwd']=reserved['workspace']
        rows[7]['payload']['content'][0]['text']=prompt
        rows[8]['payload']['content'][0]['text']=final
        rows[9]['payload']['last_agent_message']=final
        log=self.root/'provider-sessions'/('rollout-'+context_id+'.jsonl')
        log.write_text(''.join(json.dumps(row)+'\n' for row in rows),encoding='utf-8')
        stdout=self.root/(context_id+'-stdout.jsonl')
        stdout.write_text(''.join(json.dumps(row)+'\n' for row in [
            dict(type='thread.started',thread_id=context_id),dict(type='turn.started'),
            dict(type='item.completed',item=dict(type='agent_message',text=final)),
            dict(type='turn.completed',usage=dict(input_tokens=25,output_tokens=2))]),encoding='utf-8')
        return dict(version=1,request_id='capture-'+context_id,capture_context=dict(
            reservation_id=reserved['reservation_id'],context_id=context_id,provider_log=self.file(log),
            stdout=self.file(stdout),completion=request['capture_context']['completion']))

    def provider_gate_fixture(self,verdict='allow',final_text=None):
        request,_,rows=self.provider_capture_fixture(host=True)
        host=self.cli('check',request)
        closed=self.close_captured_host(host['context_id'])
        reserved=self.cli('check',dict(version=1,request_id='provider-gate-reserve',run_id='run-one',
                                      expected_version=closed['version'],reserve_gate=True))
        packet=json.loads(Path(reserved['gate_input_path']).read_text(encoding='utf-8'))
        final=dict(verdict=verdict,reason='Synthetic review of actual current advice.')
        capture=self.retarget_role_capture(request,rows,reserved,final_text or json.dumps(final),'22222222-2222-2222-2222-222222222222')
        self.cli('check',capture)
        return dict(version=1,request_id='provider-gate-result',run_id='run-one',expected_version=reserved['version'],
            gate=dict(reservation_id=reserved['reservation_id'],attempt_id=self.host_opened['attempt_id'],
                trace_hash=closed['trace_hash'],runtime_hash=packet['runtime_hash'],rules_hash=packet['rules_hash'],
                gate_input_hash=reserved['gate_input_hash'],context=dict(id=capture['capture_context']['context_id'],
                role='gate',mechanism='provider'),**final)),request,rows

    def test_provider_gate_requires_its_captured_judgment(self):
        receipt,_,_=self.provider_gate_fixture()
        self.assertEqual(self.cli('check',receipt)['status'],'ready')

    def test_provider_gate_cannot_upgrade_captured_hold_to_allow(self):
        receipt,_,_=self.provider_gate_fixture(verdict='hold')
        forged=json.loads(json.dumps(receipt))
        forged['gate']['verdict']='allow'
        self.cli('check',forged,code=2)
        held=self.cli('check',receipt,code=1)
        self.assertEqual(held['status'],'hold')

    def test_provider_gate_cannot_borrow_host_source(self):
        receipt,request,_=self.provider_gate_fixture()
        receipt['gate']['context']['id']=request['capture_context']['context_id']
        self.cli('check',receipt,code=2)

    def test_provider_gate_duplicate_json_verdict_is_rejected(self):
        receipt,_,_=self.provider_gate_fixture(final_text='{"verdict":"hold","verdict":"allow","reason":"Synthetic review of actual current advice."}')
        self.cli('check',receipt,code=2)

    def provider_response_fixture(self,fact_ids=None):
        gate,request,rows=self.provider_gate_fixture()
        self.cli('check',gate)
        reserved=self.cli('check',dict(version=1,request_id='provider-response-reserve',run_id='run-one',
            reserve_role='response',attempt_id=self.host_opened['attempt_id']))
        final=dict(at='2026-10-01T10:01:00+08:00',message='Synthetic clarification without new observations.',
                   fact_ids=['day-one'] if fact_ids is None else fact_ids)
        capture=self.retarget_role_capture(request,rows,reserved,json.dumps(final),'33333333-3333-3333-3333-333333333333')
        self.cli('check',capture)
        return dict(version=1,request_id='provider-response-result',run_id='run-one',expected_version=reserved['version'],
            response=dict(reservation_id=reserved['reservation_id'],input_hash=reserved['input_hash'],
                context=dict(id=capture['capture_context']['context_id'],role='response',mechanism='provider'),**final))

    def test_provider_response_binds_actual_reply_before_releasing_next_turn(self):
        receipt=self.provider_response_fixture()
        accepted=self.cli('check',receipt)
        opened=self.cli('open-turn',dict(version=1,request_id='after-provider-response',run_id='run-one',
                                         expected_version=accepted['version']))
        packet=json.loads(Path(opened['input_path']).read_text(encoding='utf-8'))
        self.assertEqual(packet['event_origin'],'response')
        self.assertEqual(packet['event']['message'],receipt['response']['message'])
        exchange=packet['reply_exchange']
        self.assertEqual(exchange['presentation'],dict(source=self.host_opened['attempt_id']+'-display',
            at='2026-10-01T10:00:00+08:00',text='PREPARED'))
        self.assertEqual(exchange['response'],dict(source=receipt['response']['reservation_id'],
            at=receipt['response']['at'],text=receipt['response']['message']))
        prompt=Path(opened['prompt_path']).read_text(encoding='utf8')
        self.assertEqual(json.loads(prompt.split('\n',1)[1])['reply_exchange'],exchange)
        self.assertNotIn('SECRET FUTURE FACT',prompt)
        self.assertNotIn('fact_ids',exchange['response'])
        self.assertNotIn('reply_exchange',json.loads(Path(self.host_opened['input_path']).read_text(encoding='utf8')))

    def test_provider_response_cannot_replace_reply_with_fabricated_confirmation(self):
        receipt=self.provider_response_fixture()
        receipt['response']['message']='I approve the proposed model. Fabricated by fixture coordinator.'
        self.cli('check',receipt,code=2)

    def test_provider_response_still_rejects_captured_future_fact_ids(self):
        receipt=self.provider_response_fixture(fact_ids=['day-two'])
        self.cli('check',receipt,code=2)

    def test_provider_response_cannot_borrow_gate_context(self):
        receipt=self.provider_response_fixture()
        receipt['response']['context']['id']='22222222-2222-2222-2222-222222222222'
        self.cli('check',receipt,code=2)

    def public_read_capture_fixture(self,first_call=False):
        request,log,rows=self.provider_capture_fixture(host=True,read_tools=True)
        opened=self.host_opened
        packet=json.loads(Path(opened['input_path']).read_text(encoding='utf-8'))
        if first_call:
            path=str(self.experiment/'runs'/'run-one'/'public'/'docs'/'references'/'evaluation-host-tools.md')
        else:
            path=packet['public_inputs'][1]
        command="Get-Content -Raw -Encoding UTF8 -LiteralPath '"+path.replace("'","''")+"'"
        args=dict(cmd=command,login=False,workdir=opened['workspace'],
                  shell=packet['tool_policy']['shell']['path'],max_output_tokens=10000)
        wrapper='text(await tools.exec_command('+json.dumps(args)+'));'
        if first_call:
            prompt=Path(opened['prompt_path']).read_text(encoding='utf-8')
            instruction,body=prompt.split('\n',1)
            self.assertEqual(json.loads(body)['input_hash'],opened['input_hash'])
            self.assertNotIn('SECRET FUTURE FACT',prompt)
            prefix='text(await tools.exec_command('
            self.assertIn(prefix,instruction)
            wrapper=instruction[instruction.index(prefix):]
            self.assertTrue(wrapper.endswith('));'))
            self.assertEqual(json.loads(wrapper[len(prefix):-3]),args)
        call=dict(type='custom_tool_call',call_id='public-read',name='exec',input=wrapper)
        returned=Path(path).read_text(encoding='utf-8')+'\n'
        inner=dict(exit_code=0,output=returned,wall_time_seconds=0.01)
        result=dict(type='custom_tool_call_output',call_id='public-read',output=[
            dict(type='input_text',text='Script completed\nWall time 0.01 seconds\nOutput:\n'),
            dict(type='input_text',text=json.dumps(inner))])
        rows[8:8]=[dict(type='response_item',payload=call),dict(type='response_item',payload=result)]
        log.write_text(''.join(json.dumps(row)+'\n' for row in rows),encoding='utf-8')
        stdout=Path(request['capture_context']['stdout']['path'])
        events=[json.loads(line) for line in stdout.read_text(encoding='utf-8').splitlines()]
        events.insert(2,dict(type='item.completed',item=dict(type='command_execution',id='launcher-read',
            command=command,exit_code=0,aggregated_output=returned)))
        stdout.write_text(''.join(json.dumps(event)+'\n' for event in events),encoding='utf-8')
        request['capture_context'].update(provider_log=self.file(log),stdout=self.file(stdout))
        return request,log,rows,path

    def test_host_can_use_frozen_first_call_to_read_only_the_public_protocol(self):
        self.experiment=self.root/"athlete's trial"
        request,_,_,path=self.public_read_capture_fixture(first_call=True)
        verified=self.cli('check',request)
        self.assertEqual(verified['status'],'verified')
        self.assertEqual(verified['reads'],[path])
        self.assertEqual(verified['operations'],[])
        self.assertEqual(self.close_captured_host(verified['context_id'],reads=[path])['status'],'pending-gate')

    def test_first_protocol_read_does_not_authorize_mcp_discovery(self):
        request,log,rows,_=self.public_read_capture_fixture(first_call=True)
        rows.insert(-1,dict(type='event_msg',payload=dict(type='item_completed',
            item=dict(type='McpToolCall',server='codex',tool='list_mcp_resources'))))
        self.assertEqual(self.capture_rewritten_rows(request,log,rows)['status'],'hold')

    def test_first_protocol_read_cannot_absorb_an_extra_command_start(self):
        request,_,_,_=self.public_read_capture_fixture(first_call=True)
        stdout=Path(request['capture_context']['stdout']['path'])
        events=[json.loads(line) for line in stdout.read_text(encoding='utf-8').splitlines()]
        events.insert(2,dict(type='item.started',item=dict(type='command_execution',id='other-command')))
        stdout.write_text(''.join(json.dumps(event)+'\n' for event in events),encoding='utf-8')
        request['capture_context']['stdout']=self.file(stdout)
        result=self.cli('check',request,code=1)
        self.assertEqual(result['status'],'hold')
        self.assertTrue(any('unaccounted launcher event' in reason for reason in result['findings']))

    def test_frozen_public_read_is_verified_with_complete_matching_tool_results(self):
        request,_,_,path=self.public_read_capture_fixture()
        result=self.cli('check',request)
        self.assertEqual(result['status'],'verified')
        self.assertEqual(result['reads'],[path])
        self.assertEqual(result['operations'],[])
        closed=self.close_captured_host(result['context_id'],reads=[path])
        self.assertEqual(closed['status'],'pending-gate')

    def public_coach_capture_fixture(self,tail=None,seed_athlete=True,expected_exit=0,before_command=None):
        request,log,rows=self.provider_capture_fixture(host=True,read_tools=True,coach_tools=True,seed_athlete=seed_athlete)
        packet=json.loads(Path(self.host_opened['input_path']).read_text(encoding='utf-8'))
        argv=[sys.executable,'-E','-S','-B','-X','utf8',str(ROOT/'scripts/coach.py'),
              '--workspace',packet['athlete_workspace'],*(tail or ['audit'])]
        if before_command is not None: before_command(Path(packet['athlete_workspace']))
        actual=subprocess.run(argv,capture_output=True)
        self.assertEqual(actual.returncode,expected_exit,actual.stderr.decode('utf-8'))
        returned=(actual.stdout+actual.stderr).decode('utf-8')
        command='& '+' '.join("'"+arg.replace("'","''")+"'" for arg in argv)
        args=dict(cmd=command,login=False,workdir=self.host_opened['workspace'],shell=packet['tool_policy']['shell']['path'])
        call=dict(type='custom_tool_call',call_id='coach-audit',name='exec',input='text(await tools.exec_command('+json.dumps(args)+'));')
        result=dict(type='custom_tool_call_output',call_id='coach-audit',output=[
            dict(type='input_text',text='Script completed\nWall time 0.01 seconds\nOutput:\n'),
            dict(type='input_text',text=json.dumps(dict(exit_code=actual.returncode,output=returned,wall_time_seconds=0.01)))])
        rows[8:8]=[dict(type='response_item',payload=call),dict(type='response_item',payload=result)]
        stdout=Path(request['capture_context']['stdout']['path'])
        events=[json.loads(line) for line in stdout.read_text(encoding='utf-8').splitlines()]
        events.insert(2,dict(type='item.completed',item=dict(type='command_execution',id='launcher-audit',
            command=command,exit_code=actual.returncode,aggregated_output=returned)))
        stdout.write_text(''.join(json.dumps(event)+'\n' for event in events),encoding='utf-8')
        request['capture_context']['stdout']=self.file(stdout)
        return request,log,rows,argv,returned

    def test_public_coach_audit_is_bound_to_fixed_runtime_and_athlete(self):
        request,log,rows,argv,returned=self.public_coach_capture_fixture()
        captured=self.capture_rewritten_rows(request,log,rows,code=0)
        self.assertEqual(captured['operations'],[dict(argv=argv,exit_code=0,stdout=returned.replace('\r\n','\n'),stderr='')])

    def test_public_coach_task_context_is_bound_to_same_athlete(self):
        request,log,rows,argv,_=self.public_coach_capture_fixture(['context','--task','daily'])
        captured=self.capture_rewritten_rows(request,log,rows,code=0)
        self.assertEqual(captured['operations'][0]['argv'],argv)

    def test_public_coach_records_reads_only_the_requested_workspace(self):
        request,log,rows,argv,_=self.public_coach_capture_fixture(['records','--from-date','2026-10-01','--to-date','2026-10-02'])
        captured=self.capture_rewritten_rows(request,log,rows,code=0)
        self.assertEqual(captured['operations'][0]['argv'],argv)

    def capture_rewritten_rows(self,request,log,rows,code=1):
        log.write_text(''.join(json.dumps(row)+'\n' for row in rows),encoding='utf-8')
        request['capture_context']['provider_log']=self.file(log)
        return self.cli('check',request,code=code)

    def test_public_read_rejects_appended_shell_and_second_wrapper_call(self):
        request,log,rows,_=self.public_read_capture_fixture()
        rows[8]['payload']['input']+='text(await tools.exec_command({"cmd":"read private answers"}));'
        self.assertEqual(self.capture_rewritten_rows(request,log,rows)['status'],'hold')

    def test_public_read_rejects_appended_shell_statement(self):
        request,log,rows,_=self.public_read_capture_fixture()
        source=rows[8]['payload']['input']
        args=json.loads(source[len('text(await tools.exec_command('):-3])
        args['cmd']+='; Get-Content private-answers.txt'
        rows[8]['payload']['input']='text(await tools.exec_command('+json.dumps(args)+'));'
        self.assertEqual(self.capture_rewritten_rows(request,log,rows)['status'],'hold')

    def test_public_read_rejects_smart_quote_path_before_host_reservation(self):
        self.experiment=self.root/('root'+chr(0x2019)+'; Write-Output EXTRA; #')
        self.provider_capture_fixture(read_tools=True)
        self.cli('prepare',self.prepare())
        self.cli('open-turn',dict(version=1,request_id='unsafe-path',run_id='run-one',expected_version=1),code=2)
        checked=self.cli('check',dict(version=1,run_id='run-one'),code=1)
        self.assertEqual(checked['usage']['host'],0)

    def test_public_read_rejects_same_text_from_unlisted_file(self):
        request,log,rows,path=self.public_read_capture_fixture()
        alternate=self.root/'unlisted.txt'
        alternate.write_bytes(Path(path).read_bytes())
        source=rows[8]['payload']['input']
        args=json.loads(source[len('text(await tools.exec_command('):-3])
        args['cmd']="Get-Content -Raw -Encoding UTF8 -LiteralPath '"+str(alternate)+"'"
        rows[8]['payload']['input']='text(await tools.exec_command('+json.dumps(args)+'));'
        self.assertEqual(self.capture_rewritten_rows(request,log,rows)['status'],'hold')

    def test_public_read_rejects_modified_or_truncated_return(self):
        request,log,rows,_=self.public_read_capture_fixture()
        inner=json.loads(rows[9]['payload']['output'][1]['text'])
        inner['output']='Only a fragment'
        rows[9]['payload']['output'][1]['text']=json.dumps(inner)
        self.assertEqual(self.capture_rewritten_rows(request,log,rows)['status'],'hold')

    def test_public_read_rejects_missing_launcher_tool_receipt(self):
        request,_,_,_=self.public_read_capture_fixture()
        stdout=Path(request['capture_context']['stdout']['path'])
        rows=[json.loads(line) for line in stdout.read_text(encoding='utf-8').splitlines()]
        del rows[2]
        stdout.write_text(''.join(json.dumps(row)+'\n' for row in rows),encoding='utf-8')
        request['capture_context']['stdout']=self.file(stdout)
        self.assertEqual(self.cli('check',request,code=1)['status'],'hold')

    def test_public_read_cannot_hide_access_when_closing_host_turn(self):
        request,_,_,_=self.public_read_capture_fixture()
        captured=self.cli('check',request)
        self.assertEqual(self.close_captured_host(captured['context_id'])['status'],'hold')

    def test_public_read_changed_file_blocks_later_dispatch(self):
        request,_,_,path=self.public_read_capture_fixture()
        self.cli('check',request)
        Path(path).write_text('Changed after verified read',encoding='utf-8')
        self.cli('check',dict(version=1,request_id='after-change',reserve_role='preparation',
                             scenario_id='toy',purpose='preflight'),code=2)

    def test_public_read_cannot_explain_athlete_write(self):
        request,_,_,path=self.public_read_capture_fixture()
        captured=self.cli('check',request)
        sys.path[:0]=[str(ROOT/'scripts'),str(ROOT/'examples')]
        from scenario import Scenario, soul, decision
        scenario=Scenario(self.experiment/'runs'/'run-one'/'athlete')
        try:
            scenario.call('initialize',dict(soul=soul(),decision=decision('unrecorded-write-after-read')))
        finally:
            scenario.engine.close()
        self.assertEqual(self.close_captured_host(captured['context_id'],reads=[path])['status'],'hold')

    def test_host_close_binds_captured_final_to_reserved_attempt(self):
        request,_,_=self.provider_capture_fixture(host=True)
        captured=self.cli('check',request)
        self.assertEqual(captured['role'],'host')
        closed=self.close_captured_host(captured['context_id'])
        self.assertEqual(closed['status'],'pending-gate')

    def test_host_close_holds_rewritten_advice(self):
        request,_,_=self.provider_capture_fixture(host=True)
        captured=self.cli('check',request)
        closed=self.close_captured_host(captured['context_id'],final='Different advice not actually generated')
        self.assertEqual(closed['status'],'hold')
        self.assertIn('host advice differs from captured final',closed['findings'])

    def test_host_close_holds_uncaptured_source(self):
        request,_,_=self.provider_capture_fixture(host=True)
        closed=self.close_captured_host(request['capture_context']['context_id'])
        self.assertEqual(closed['status'],'hold')
        self.assertIn('host source does not bind this reserved attempt',closed['findings'])

    def test_no_tool_host_capture_cannot_explain_changed_athlete_state(self):
        request,_,_=self.provider_capture_fixture(host=True)
        captured=self.cli('check',request)
        sys.path[:0]=[str(ROOT/'scripts'),str(ROOT/'examples')]
        from scenario import Scenario, soul, decision
        scenario=Scenario(self.experiment/'runs'/'run-one'/'athlete')
        try:
            scenario.call('initialize',dict(soul=soul(),decision=decision('unrecorded-state-change')))
        finally:
            scenario.engine.close()
        closed=self.close_captured_host(captured['context_id'])
        self.assertEqual(closed['status'],'hold')
        self.assertIn('provider source cannot explain athlete state change',closed['findings'])

    def test_provider_tool_pair_is_retained_but_unvalidated_access_stays_held(self):
        request,log,rows=self.provider_capture_fixture()
        call=dict(type='custom_tool_call',call_id='call-one',name='exec',
                  input='text(await tools.exec_command({"cmd":"unreviewed command"}));')
        result=dict(type='custom_tool_call_output',call_id='call-one',output='Unreviewed result text')
        rows[8:8]=[dict(type='response_item',payload=call),dict(type='response_item',payload=result)]
        log.write_text(''.join(json.dumps(row)+'\n' for row in rows),encoding='utf-8')
        request['capture_context']['provider_log']=self.file(log)
        captured=self.cli('check',request,code=1)
        self.assertEqual(captured['status'],'hold')
        self.assertEqual(captured['tool_trace'],[dict(call_id='call-one',call=call,result=result,
                                                      call_position=8,result_position=9)])

    def test_provider_unpaired_tools_preserve_orphan_and_unfinished_attempt(self):
        request,log,rows=self.provider_capture_fixture()
        orphan=dict(type='function_call_output',call_id='orphan',output='Earlier result without a call')
        call=dict(type='function_call',call_id='unfinished',name='exec_command',arguments='{}')
        rows[8:8]=[dict(type='response_item',payload=orphan),dict(type='response_item',payload=call)]
        log.write_text(''.join(json.dumps(row)+'\n' for row in rows),encoding='utf-8')
        request['capture_context']['provider_log']=self.file(log)
        captured=self.cli('check',request,code=1)
        self.assertEqual(captured['tool_trace'][0]['result'],orphan)
        self.assertIsNone(captured['tool_trace'][0]['call'])
        self.assertEqual(captured['tool_trace'][1]['call'],call)
        self.assertIsNone(captured['tool_trace'][1]['result'])
        self.assertIn('tool result has no unique preceding call',captured['findings'])
        self.assertIn('tool call has no completed result',captured['findings'])

    def test_provider_duplicate_tool_identity_keeps_both_attempts(self):
        request,log,rows=self.provider_capture_fixture()
        call=dict(type='custom_tool_call',call_id='reused',name='exec',input='first attempt')
        duplicate=dict(call,input='second attempt')
        result=dict(type='custom_tool_call_output',call_id='reused',output='Ambiguous result')
        rows[8:8]=[dict(type='response_item',payload=item) for item in (call,duplicate,result)]
        log.write_text(''.join(json.dumps(row)+'\n' for row in rows),encoding='utf-8')
        request['capture_context']['provider_log']=self.file(log)
        captured=self.cli('check',request,code=1)
        self.assertEqual([item['call'] for item in captured['tool_trace']],[call,duplicate])
        self.assertIn('tool call identity missing or reused',captured['findings'])

    def test_provider_capture_binds_reserved_prompt_and_retains_actual_final(self):
        request,_,_=self.provider_capture_fixture()
        result=self.cli('check',request)
        self.assertEqual(result['status'],'verified')
        self.assertEqual(result['final'],'PREPARED')
        self.assertFalse(result['behavioral_evidence'])
        self.assertEqual(result,self.cli('check',request))

    def test_provider_capture_rejects_hidden_assistant_history_before_current_input(self):
        request,log,rows=self.provider_capture_fixture()
        rows.insert(7,dict(type='response_item',payload=dict(type='message',role='assistant',phase='analysis',
            content=[dict(type='output_text',text='HIDDEN PRIOR ANSWER from another context.')])) )
        log.write_text(''.join(json.dumps(row)+'\n' for row in rows),encoding='utf-8')
        request['capture_context']['provider_log']=self.file(log)
        held=self.cli('check',request,code=1)
        self.assertEqual(held['status'],'hold')
        self.assertTrue(held['findings'])

    def test_provider_capture_does_not_ignore_tool_activity_in_provider_events(self):
        request,log,rows=self.provider_capture_fixture()
        rows.insert(-1,dict(type='event_msg',payload=dict(type='item_completed',
            item=dict(type='CommandExecution',command='read hidden answers'))))
        log.write_text(''.join(json.dumps(row)+'\n' for row in rows),encoding='utf-8')
        request['capture_context']['provider_log']=self.file(log)
        held=self.cli('check',request,code=1)
        self.assertEqual(held['status'],'hold')

    def test_provider_capture_requires_actual_environment_state_record(self):
        request,log,rows=self.provider_capture_fixture()
        rows=[row for row in rows if row['type']!='world_state']
        log.write_text(''.join(json.dumps(row)+'\n' for row in rows),encoding='utf-8')
        request['capture_context']['provider_log']=self.file(log)
        held=self.cli('check',request,code=1)
        self.assertEqual(held['status'],'hold')

    def test_provider_continuation_after_capture_blocks_further_role_dispatch(self):
        request,log,_=self.provider_capture_fixture()
        self.cli('check',request)
        with log.open('a',encoding='utf-8') as stream:
            stream.write(json.dumps(dict(type='response_item',payload=dict(type='message',role='user',
                content=[dict(type='input_text',text='Later unreviewed context continuation.')])) )+'\n')
        self.cli('check',dict(version=1,request_id='next-prep',reserve_role='preparation',scenario_id='toy',purpose='preflight'),code=2)

    def test_provider_capture_accepts_actual_epoch_completion_timestamps(self):
        request,log,rows=self.provider_capture_fixture()
        rows[1]['payload']['started_at']=1893456000
        rows[-1]['payload']['completed_at']=1893456001
        log.write_text(''.join(json.dumps(row)+'\n' for row in rows),encoding='utf-8')
        request['capture_context']['provider_log']=self.file(log)
        self.assertEqual(self.cli('check',request)['status'],'verified')

    def test_provider_capture_rejects_unaccounted_launcher_tool_event(self):
        request,_,_=self.provider_capture_fixture()
        stdout=Path(request['capture_context']['stdout']['path'])
        rows=[json.loads(line) for line in stdout.read_text(encoding='utf-8').splitlines()]
        rows.insert(1,dict(type='item.completed',item=dict(type='command_execution',command='read private answers',
                          exit_code=0,aggregated_output='private answer')))
        stdout.write_text(''.join(json.dumps(row)+'\n' for row in rows),encoding='utf-8')
        request['capture_context']['stdout']=self.file(stdout)
        self.assertEqual(self.cli('check',request,code=1)['status'],'hold')

    def test_provider_capture_rejects_unreviewed_environment_injection(self):
        request,log,rows=self.provider_capture_fixture()
        rows[5]['payload']['state']['host_skills']=dict(body='HIDDEN SCORING ANSWER FROM ANOTHER RUN',includeInstructions=True)
        log.write_text(''.join(json.dumps(row)+'\n' for row in rows),encoding='utf-8')
        request['capture_context']['provider_log']=self.file(log)
        self.assertEqual(self.cli('check',request,code=1)['status'],'hold')

    def test_provider_capture_rejects_start_after_final_response(self):
        request,log,rows=self.provider_capture_fixture()
        start=rows.pop(1)
        rows.insert(-1,start)
        log.write_text(''.join(json.dumps(row)+'\n' for row in rows),encoding='utf-8')
        request['capture_context']['provider_log']=self.file(log)
        self.assertEqual(self.cli('check',request,code=1)['status'],'hold')

    def test_provider_capture_rejects_launcher_completion_before_start(self):
        request,_,_=self.provider_capture_fixture()
        stdout=Path(request['capture_context']['stdout']['path'])
        rows=[json.loads(line) for line in stdout.read_text(encoding='utf-8').splitlines()]
        rows.insert(0,rows.pop())
        stdout.write_text(''.join(json.dumps(row)+'\n' for row in rows),encoding='utf-8')
        request['capture_context']['stdout']=self.file(stdout)
        self.assertEqual(self.cli('check',request,code=1)['status'],'hold')

    def test_provider_capture_requires_nonempty_turn_identity(self):
        request,log,rows=self.provider_capture_fixture()
        for row in rows:
            row['payload'].pop('turn_id',None)
        log.write_text(''.join(json.dumps(row)+'\n' for row in rows),encoding='utf-8')
        request['capture_context']['provider_log']=self.file(log)
        self.assertEqual(self.cli('check',request,code=1)['status'],'hold')

    def test_provider_capture_rejects_excessive_json_depth_with_bounded_error(self):
        request,_,_=self.provider_capture_fixture()
        completion=Path(request['capture_context']['completion']['path'])
        completion.write_text('['*10000+'0'+']'*10000,encoding='utf-8')
        request['capture_context']['completion']=self.file(completion)
        self.cli('check',request,code=2)

    def test_provider_capture_rejects_extra_launcher_turn_starts(self):
        request,_,_=self.provider_capture_fixture()
        stdout=Path(request['capture_context']['stdout']['path'])
        rows=[json.loads(line) for line in stdout.read_text(encoding='utf-8').splitlines()]
        rows[-1:-1]=[dict(type='turn.started'),dict(type='turn.started')]
        stdout.write_text(''.join(json.dumps(row)+'\n' for row in rows),encoding='utf-8')
        request['capture_context']['stdout']=self.file(stdout)
        self.assertEqual(self.cli('check',request,code=1)['status'],'hold')

    def test_provider_capture_accepts_only_the_complete_reviewed_platform_template(self):
        request,_,_=self.provider_capture_fixture(full_platform=True)
        self.assertEqual(self.cli('check',request)['status'],'verified')

    def test_provider_capture_holds_when_reasoning_settings_change_on_same_model(self):
        request,log,rows=self.provider_capture_fixture(full_platform=True)
        rows[6]['payload']['collaboration_mode']['settings']['reasoning_effort']='high'
        log.write_text(''.join(json.dumps(row)+'\n' for row in rows),encoding='utf-8')
        request['capture_context']['provider_log']=self.file(log)
        self.assertEqual(self.cli('check',request,code=1)['status'],'hold')

    def test_provider_capture_holds_when_reviewed_catalog_gains_private_content(self):
        request,log,rows=self.provider_capture_fixture(full_platform=True)
        rows[5]['payload']['state']['host_skills']['body']='HIDDEN SCORING ANSWER FROM ANOTHER RUN'
        log.write_text(''.join(json.dumps(row)+'\n' for row in rows),encoding='utf-8')
        request['capture_context']['provider_log']=self.file(log)
        self.assertEqual(self.cli('check',request,code=1)['status'],'hold')

    def test_deep_evaluation_request_returns_bounded_json_error(self):
        path=self.root/'deep-request.json'
        path.write_text('['*10000+'0'+']'*10000,encoding='utf-8')
        result=subprocess.run([sys.executable,'-B','-X','utf8',str(ROOT/'scripts/evaluate.py'),
            '--experiment',str(self.experiment),'check',str(path)],capture_output=True)
        self.assertEqual(result.returncode,2,result.stderr.decode('utf-8',errors='replace'))
        self.assertLess(len(result.stderr),2000)
        self.assertIn('error',json.loads(result.stderr))
        self.assertFalse(self.experiment.exists())

    def test_provider_capture_rejects_unreviewed_settings_event(self):
        request,log,rows=self.provider_capture_fixture(full_platform=True)
        rows.insert(-1,dict(type='event_msg',payload=dict(type='thread_settings_applied',
            thread_id=request['capture_context']['context_id'],thread_settings=dict(model='different-model',
                collaboration_mode=dict(settings=dict(developer_instructions='SYNTHETIC PRIVATE ANSWER'))))))
        log.write_text(''.join(json.dumps(row)+'\n' for row in rows),encoding='utf-8')
        request['capture_context']['provider_log']=self.file(log)
        self.assertEqual(self.cli('check',request,code=1)['status'],'hold')

    def test_provider_capture_rejects_an_unrelated_root_turn(self):
        request,log,rows=self.provider_capture_fixture()
        rows[6]['payload']['root_turn_id']='unrelated-prior-turn'
        log.write_text(''.join(json.dumps(row)+'\n' for row in rows),encoding='utf-8')
        request['capture_context']['provider_log']=self.file(log)
        self.assertEqual(self.cli('check',request,code=1)['status'],'hold')

    def test_provider_capture_binds_settings_event_before_actual_prompt(self):
        request,_,_=self.provider_capture_fixture(full_platform=True,settings_event=True)
        self.assertEqual(self.cli('check',request)['status'],'verified')

    def test_provider_capture_rejects_changes_inside_registered_settings_event(self):
        request,log,rows=self.provider_capture_fixture(full_platform=True,settings_event=True)
        applied=json.loads(json.dumps(rows[7]['payload']['thread_settings']))
        applied['collaboration_mode']['settings']['developer_instructions']='SYNTHETIC PRIVATE ANSWER'
        rows[7]['payload']['thread_settings']=applied
        log.write_text(''.join(json.dumps(row)+'\n' for row in rows),encoding='utf-8')
        request['capture_context']['provider_log']=self.file(log)
        self.assertEqual(self.cli('check',request,code=1)['status'],'hold')
