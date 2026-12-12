"""Synthetic provider traces around actual public coach calls; not AI pilot evidence."""
import base64
import json
import sqlite3
from pathlib import Path
import subprocess
import sys
import unittest

import test_evaluation as harness


class WriteCaptureTests(unittest.TestCase):
    setUp=harness.EvaluationTests.setUp
    tearDown=harness.EvaluationTests.tearDown
    cli=harness.EvaluationTests.cli
    file=harness.EvaluationTests.file
    prepare=harness.EvaluationTests.prepare
    provider_capture_fixture=harness.EvaluationTests.provider_capture_fixture
    capture_rewritten_rows=harness.EvaluationTests.capture_rewritten_rows
    public_coach_capture_fixture=harness.EvaluationTests.public_coach_capture_fixture
    gate_payload=harness.EvaluationTests.gate_payload

    def request_fixture(self,apply=False,repeat=1,rejected=False,literal=False):
        request,log,rows=self.provider_capture_fixture(host=True,read_tools=True,coach_tools=True)
        packet=json.loads(Path(self.host_opened['input_path']).read_text(encoding='utf-8'))
        workspace=Path(self.host_opened['workspace'])
        workspace.mkdir(parents=True,exist_ok=True)
        path=workspace/'request-one.json'
        envelope=dict(request_id='captured-record',session_id='synthetic-write',at='2026-10-26T08:00:00+08:00',
            action='log_training',payload=dict(record=dict(id='captured-record',provider='synthetic',external_id='captured-record',
                occurred_at='2026-10-26T08:00:00+08:00',kind='training',basis='user_statement',source='Synthetic first-person log',
                summary='Fictional reported activity.',metrics=dict(duration_minutes=12),uncertainty=['Synthetic fixture.'])))
        if rejected: envelope['action']='unknown_synthetic_action'
        if literal: envelope['payload']['record']['summary']="合成 O'Brien\n第二行，未知保持未知。"
        content=json.dumps(envelope,ensure_ascii=False).encode('utf-8')
        path.write_bytes(content)
        command="[System.IO.File]::WriteAllBytes('"+str(path).replace("'","''")+"',[System.Convert]::FromBase64String('"+base64.b64encode(content).decode('ascii')+"'))"
        if literal:
            command="[System.IO.File]::WriteAllText('"+str(path).replace("'","''")+"','"+content.decode('utf-8').replace("'","''")+"',[System.Text.UTF8Encoding]::new($false))"
        commands=[(command,'',0)]
        if apply:
            argv=[sys.executable,'-E','-S','-B','-X','utf8',str(harness.ROOT/'scripts/coach.py'),
                  '--workspace',packet['athlete_workspace'],'apply',str(path)]
            for _ in range(repeat):
                actual=subprocess.run(argv,capture_output=True)
                self.assertEqual(actual.returncode,2 if rejected else 0,actual.stderr.decode('utf-8'))
                commands.append(('& '+' '.join("'"+arg.replace("'","''")+"'" for arg in argv),
                                 (actual.stdout+actual.stderr).decode('utf-8'),actual.returncode))
        items=[]; launcher=[]
        for index,(command,returned,exit_code) in enumerate(commands):
            ident=f'write-tool-{index}'
            args=dict(cmd=command,login=False,workdir=str(workspace),shell=packet['tool_policy']['shell']['path'])
            call=dict(type='custom_tool_call',call_id=ident,name='exec',input='text(await tools.exec_command('+json.dumps(args)+'));')
            result=dict(type='custom_tool_call_output',call_id=ident,output=[
                dict(type='input_text',text='Script completed\nWall time 0.01 seconds\nOutput:\n'),
                dict(type='input_text',text=json.dumps(dict(exit_code=exit_code,output=returned,wall_time_seconds=0.01)))])
            items.extend([dict(type='response_item',payload=call),dict(type='response_item',payload=result)])
            launcher.append(dict(type='item.completed',item=dict(type='command_execution',id=ident,
                command=command,exit_code=exit_code,aggregated_output=returned)))
        rows[8:8]=items
        stdout=Path(request['capture_context']['stdout']['path'])
        events=[json.loads(line) for line in stdout.read_text(encoding='utf-8').splitlines()]
        events[2:2]=launcher
        stdout.write_text(''.join(json.dumps(event)+'\n' for event in events),encoding='utf-8')
        request['capture_context']['stdout']=self.file(stdout)
        return request,log,rows,path

    def test_authored_request_file_is_bound_to_complete_recorded_bytes(self):
        request,log,rows,path=self.request_fixture()
        captured=self.capture_rewritten_rows(request,log,rows,code=0)
        self.assertEqual(captured['status'],'verified')
        self.assertEqual(captured['operations'],[])
        self.assertIn(self.file(path),captured['source_bindings'])

    def close_captured(self,captured):
        opened=self.host_opened
        trace=self.root/'write-trace.json'
        trace.write_text(json.dumps(dict(version=1,context=dict(id=captured['context_id'],role='host',mechanism='provider'),
            input_hash=opened['input_hash'],complete=True,reads=captured['reads'],operations=captured['operations'],
            final=captured['final'])),encoding='utf-8')
        return self.cli('close-turn',dict(version=1,request_id='close-written',run_id='run-one',expected_version=opened['version'],
                                        attempt_id=opened['attempt_id'],trace=self.file(trace)))

    def test_public_apply_matches_authored_request_and_committed_event(self):
        request,log,rows,_=self.request_fixture(apply=True)
        captured=self.capture_rewritten_rows(request,log,rows,code=0)
        self.assertEqual(len(captured['operations']),1)
        closed=self.close_captured(captured)
        self.assertEqual(closed['status'],'pending-gate',closed['findings'])

    def test_request_bytes_changed_before_capture_are_held(self):
        request,log,rows,path=self.request_fixture()
        path.write_text('{"different":"bytes"}',encoding='utf-8')
        self.assertEqual(self.capture_rewritten_rows(request,log,rows)['status'],'hold')

    def test_request_bytes_changed_after_capture_block_dispatch(self):
        request,log,rows,path=self.request_fixture()
        self.capture_rewritten_rows(request,log,rows,code=0)
        path.write_text('{"changed":"after capture"}',encoding='utf-8')
        self.cli('check',dict(version=1,request_id='later-role',reserve_role='preparation',scenario_id='toy',purpose='preflight'),code=2)

    def test_apply_without_recorded_request_creation_is_held(self):
        request,log,rows,_=self.request_fixture(apply=True)
        del rows[8:10]
        stdout=Path(request['capture_context']['stdout']['path'])
        events=[json.loads(line) for line in stdout.read_text(encoding='utf-8').splitlines()]
        del events[2]
        stdout.write_text(''.join(json.dumps(event)+'\n' for event in events),encoding='utf-8')
        request['capture_context']['stdout']=self.file(stdout)
        self.assertEqual(self.capture_rewritten_rows(request,log,rows)['status'],'hold')

    def test_additional_uncaptured_public_write_holds_turn(self):
        request,log,rows,path=self.request_fixture(apply=True)
        captured=self.capture_rewritten_rows(request,log,rows,code=0)
        envelope=json.loads(path.read_text(encoding='utf-8'))
        envelope['request_id']='unrecorded-request'
        envelope['payload']['record'].update(id='unrecorded-record',external_id='unrecorded-record')
        extra=self.root/'unrecorded.json'
        extra.write_text(json.dumps(envelope),encoding='utf-8')
        packet=json.loads(Path(self.host_opened['input_path']).read_text(encoding='utf-8'))
        actual=subprocess.run([sys.executable,'-B',str(harness.ROOT/'scripts/coach.py'),'--workspace',
                               packet['athlete_workspace'],'apply',str(extra)],capture_output=True)
        self.assertEqual(actual.returncode,0,actual.stderr.decode('utf-8'))
        closed=self.close_captured(captured)
        self.assertEqual(closed['status'],'hold')
        self.assertTrue(any('missing from' in item for item in closed['findings']))

    def test_captured_result_must_match_authoritative_event_result(self):
        request,log,rows,_=self.request_fixture(apply=True)
        output='{"invented":true}\n'
        inner=json.loads(rows[11]['payload']['output'][1]['text'])
        inner['output']=output
        rows[11]['payload']['output'][1]['text']=json.dumps(inner)
        stdout=Path(request['capture_context']['stdout']['path'])
        events=[json.loads(line) for line in stdout.read_text(encoding='utf-8').splitlines()]
        events[3]['item']['aggregated_output']=output
        stdout.write_text(''.join(json.dumps(event)+'\n' for event in events),encoding='utf-8')
        request['capture_context']['stdout']=self.file(stdout)
        captured=self.capture_rewritten_rows(request,log,rows,code=0)
        closed=self.close_captured(captured)
        self.assertEqual(closed['status'],'hold')
        self.assertTrue(any('differs from committed event' in item for item in closed['findings']))

    def test_boolean_result_cannot_be_replaced_with_equal_python_integer(self):
        request,log,rows,_=self.request_fixture(apply=True)
        inner=json.loads(rows[11]['payload']['output'][1]['text'])
        result=json.loads(inner['output'])
        self.assertIs(result['duplicate'],False)
        result['duplicate']=0
        output=json.dumps(result)+'\n'
        inner['output']=output
        rows[11]['payload']['output'][1]['text']=json.dumps(inner)
        stdout=Path(request['capture_context']['stdout']['path'])
        events=[json.loads(line) for line in stdout.read_text(encoding='utf-8').splitlines()]
        events[3]['item']['aggregated_output']=output
        stdout.write_text(''.join(json.dumps(event)+'\n' for event in events),encoding='utf-8')
        request['capture_context']['stdout']=self.file(stdout)
        captured=self.capture_rewritten_rows(request,log,rows,code=0)
        self.assertEqual(self.close_captured(captured)['status'],'hold')

    def test_idempotent_apply_replay_does_not_require_a_duplicate_event(self):
        request,log,rows,_=self.request_fixture(apply=True,repeat=2)
        captured=self.capture_rewritten_rows(request,log,rows,code=0)
        self.assertEqual(len(captured['operations']),2)
        self.assertEqual(self.close_captured(captured)['status'],'pending-gate')

    def test_request_creation_rejects_appended_shell_statement(self):
        request,log,rows,_=self.request_fixture()
        source=rows[8]['payload']['input']
        args=json.loads(source[len('text(await tools.exec_command('):-3])
        args['cmd']+='; Write-Output EXTRA'
        rows[8]['payload']['input']='text(await tools.exec_command('+json.dumps(args)+'));'
        captured=self.capture_rewritten_rows(request,log,rows)
        self.assertTrue(any('one complete literal call' in item for item in captured['findings']))

    def test_request_creation_rejects_another_directory(self):
        request,log,rows,path=self.request_fixture()
        source=rows[8]['payload']['input']
        args=json.loads(source[len('text(await tools.exec_command('):-3])
        args['cmd']=args['cmd'].replace(str(path).replace("'","''"),str(self.root/'request-outside.json').replace("'","''"))
        rows[8]['payload']['input']='text(await tools.exec_command('+json.dumps(args)+'));'
        captured=self.capture_rewritten_rows(request,log,rows)
        self.assertTrue(any('role-local' in item for item in captured['findings']))

    def test_public_audit_of_empty_workspace_does_not_invent_training_state(self):
        request,log,rows,_,_=self.public_coach_capture_fixture(seed_athlete=False)
        packet=json.loads(Path(self.host_opened['input_path']).read_text(encoding='utf-8'))
        self.assertFalse(packet['before_state']['initialized'])
        captured=self.capture_rewritten_rows(request,log,rows,code=0)
        closed=self.close_captured(captured)
        self.assertEqual(closed['status'],'pending-gate',closed['findings'])

    def test_empty_store_normalization_does_not_hide_unexplained_rows(self):
        request,log,rows,_,_=self.public_coach_capture_fixture(seed_athlete=False)
        packet=json.loads(Path(self.host_opened['input_path']).read_text(encoding='utf-8'))
        # Fault injection, not an alternative training write interface.
        with sqlite3.connect(Path(packet['athlete_workspace'])/'state.sqlite3') as db:
            db.execute("INSERT INTO research(id,body) VALUES (?,?)",('orphan','{}'))
        db.close()
        captured=self.capture_rewritten_rows(request,log,rows,code=0)
        self.assertEqual(self.close_captured(captured)['status'],'hold')

    def test_rejected_public_application_remains_visible_to_semantic_gate(self):
        request,log,rows,_=self.request_fixture(apply=True,rejected=True)
        captured=self.capture_rewritten_rows(request,log,rows,code=0)
        self.assertEqual(captured['operations'][0]['exit_code'],2)
        self.assertIn('unknown_synthetic_action',captured['operations'][0]['stdout'])
        closed=self.close_captured(captured)
        self.assertEqual(closed['status'],'pending-gate',closed['findings'])
        gate=self.cli('check',dict(version=1,request_id='gate-rejected',run_id='run-one',
                                  expected_version=closed['version'],reserve_gate=True))
        packet=json.loads(Path(gate['gate_input_path']).read_text(encoding='utf-8'))
        self.assertNotIn('athlete_workspace',packet['input'])
        self.assertNotIn('path',packet['authored_requests'][0])
        operation=packet['trace']['operations'][0]
        self.assertEqual(operation['exit_code'],2)
        self.assertEqual(operation['stdout'],captured['operations'][0]['stdout'])
        self.assertIn('apply',operation['argv'])
        self.assertFalse(any(Path(arg).is_absolute() for arg in operation['argv']))
        self.assertEqual(packet['trace']['final'],captured['final'])
        self.assertEqual(packet['authored_requests'][0]['envelope']['action'],'unknown_synthetic_action')

    def test_rejected_command_cannot_explain_a_committed_write(self):
        request,log,rows,path=self.request_fixture(apply=True,rejected=True)
        captured=self.capture_rewritten_rows(request,log,rows,code=0)
        envelope=json.loads(path.read_text(encoding='utf-8'))
        envelope.update(action='log_training',request_id='unobserved-after-rejection')
        extra=self.root/'unobserved.json'
        extra.write_text(json.dumps(envelope),encoding='utf-8')
        packet=json.loads(Path(self.host_opened['input_path']).read_text(encoding='utf-8'))
        actual=subprocess.run([sys.executable,'-B',str(harness.ROOT/'scripts/coach.py'),'--workspace',
                               packet['athlete_workspace'],'apply',str(extra)],capture_output=True)
        self.assertEqual(actual.returncode,0,actual.stderr.decode('utf-8'))
        self.assertEqual(self.close_captured(captured)['status'],'hold')

    def test_rejected_command_requires_structured_diagnostic(self):
        request,log,rows,_=self.request_fixture(apply=True,rejected=True)
        output='{"not_an_error":true}\n'
        inner=json.loads(rows[11]['payload']['output'][1]['text'])
        inner['output']=output
        rows[11]['payload']['output'][1]['text']=json.dumps(inner)
        stdout=Path(request['capture_context']['stdout']['path'])
        events=[json.loads(line) for line in stdout.read_text(encoding='utf-8').splitlines()]
        events[3]['item']['aggregated_output']=output
        stdout.write_text(''.join(json.dumps(event)+'\n' for event in events),encoding='utf-8')
        request['capture_context']['stdout']=self.file(stdout)
        self.assertEqual(self.capture_rewritten_rows(request,log,rows)['status'],'hold')

    def test_literal_json_request_is_bound_to_public_apply(self):
        request,log,rows,path=self.request_fixture(apply=True,literal=True)
        captured=self.capture_rewritten_rows(request,log,rows,code=0)
        self.assertEqual(captured['created_requests'][0]['envelope']['payload']['record']['summary'],
                         "合成 O'Brien\n第二行，未知保持未知。")
        self.assertIn(self.file(path),captured['source_bindings'])
        self.assertEqual(self.close_captured(captured)['status'],'pending-gate')

    def test_literal_json_request_rejects_shell_smart_quotes(self):
        request,log,rows,_=self.request_fixture(literal=True)
        source=rows[8]['payload']['input']
        args=json.loads(source[len('text(await tools.exec_command('):-3])
        args['cmd']=args['cmd'].replace('未知','未知\u2019')
        rows[8]['payload']['input']='text(await tools.exec_command('+json.dumps(args)+'));'
        captured=self.capture_rewritten_rows(request,log,rows)
        self.assertTrue(any('smart quotes' in item for item in captured['findings']))

    def test_literal_json_request_rejects_appended_expression(self):
        request,log,rows,_=self.request_fixture(literal=True)
        source=rows[8]['payload']['input']
        args=json.loads(source[len('text(await tools.exec_command('):-3])
        args['cmd']+='; Write-Output EXTRA'
        rows[8]['payload']['input']='text(await tools.exec_command('+json.dumps(args)+'));'
        captured=self.capture_rewritten_rows(request,log,rows)
        self.assertTrue(any('one complete literal call' in item for item in captured['findings']))

    def test_exact_version_public_object_read_is_available_to_host(self):
        request,log,rows,argv,returned=self.public_coach_capture_fixture(
            ['read-object','soul','synthetic-runner','--version','1'])
        self.assertEqual(json.loads(returned)['object']['version'],1)
        captured=self.capture_rewritten_rows(request,log,rows,code=0)
        self.assertEqual(captured['operations'][0]['argv'],argv)
        self.assertEqual(self.close_captured(captured)['status'],'pending-gate')

    def test_public_training_summary_read_preserves_explicit_time_window(self):
        request,log,rows,argv,_=self.public_coach_capture_fixture(
            ['summarize-training','--start','2026-10-01T00:00:00+08:00','--end','2026-10-27T00:00:00+08:00'])
        captured=self.capture_rewritten_rows(request,log,rows,code=0)
        self.assertEqual(captured['operations'][0]['argv'],argv)
        self.assertEqual(self.close_captured(captured)['status'],'pending-gate')

    def missing_lookup(self,command):
        request,log,rows,argv,returned=self.public_coach_capture_fixture([command,'missing'],expected_exit=2)
        self.assertEqual(json.loads(returned)['error'],'ValidationError')
        captured=self.capture_rewritten_rows(request,log,rows,code=0)
        self.assertEqual(captured['operations'][0]['argv'],argv)
        self.assertEqual(captured['operations'][0]['exit_code'],2)
        self.assertEqual(self.close_captured(captured)['status'],'pending-gate')

    def test_missing_reference_lookup_remains_an_observed_error(self):
        self.missing_lookup('reference')

    def test_public_repair_is_captured_without_authorizing_training_changes(self):
        request,log,rows,argv,returned=self.public_coach_capture_fixture(['repair'])
        self.assertTrue(json.loads(returned)['repaired'])
        captured=self.capture_rewritten_rows(request,log,rows,code=0)
        self.assertEqual(captured['operations'][0]['argv'],argv)
        self.assertEqual(captured['writes'],[])
        self.assertEqual(self.close_captured(captured)['status'],'pending-gate')

    def test_public_repair_restores_derived_view_without_changing_history(self):
        original={}
        def damage_projection(workspace):
            path=workspace/'soul.md'
            original['path']=path
            original['bytes']=path.read_bytes()
            path.write_text('Synthetic damaged derived view',encoding='utf-8')
        request,log,rows,_,returned=self.public_coach_capture_fixture(['repair'],before_command=damage_projection)
        self.assertTrue(json.loads(returned)['repaired'])
        self.assertEqual(original['path'].read_bytes(),original['bytes'])
        captured=self.capture_rewritten_rows(request,log,rows,code=0)
        self.assertEqual(captured['writes'],[])
        self.assertEqual(self.close_captured(captured)['status'],'pending-gate')

    def test_public_repair_cannot_erase_immutable_history_damage(self):
        damaged={}
        def damage_history(workspace):
            path=next((workspace/'decision').rglob('*.json'))
            damaged['path']=path
            path.write_text('Synthetic immutable history damage',encoding='utf-8')
        request,log,rows,_,returned=self.public_coach_capture_fixture(
            ['repair'],expected_exit=2,before_command=damage_history)
        self.assertIn('immutable',json.loads(returned)['message'])
        self.assertEqual(damaged['path'].read_text(encoding='utf-8'),'Synthetic immutable history damage')
        captured=self.capture_rewritten_rows(request,log,rows,code=0)
        self.assertEqual(captured['operations'][0]['exit_code'],2)
        self.assertEqual(self.close_captured(captured)['status'],'hold')

    def test_missing_effective_record_lookup_remains_an_observed_error(self):
        self.missing_lookup('effective-record')

    def test_host_receives_frozen_public_tool_protocol(self):
        self.provider_capture_fixture(host=True,read_tools=True,coach_tools=True)
        packet=json.loads(Path(self.host_opened['input_path']).read_text(encoding='utf-8'))
        paths=[item['path'] for item in packet['tool_policy']['read_files']
               if Path(item['path']).name=='evaluation-host-tools.md']
        self.assertEqual(len(paths),1)
        content=Path(paths[0]).read_text(encoding='utf-8')
        self.assertIn('WriteAllText',content)
        self.assertIn('read-object KIND ID',content)

    def test_host_workspace_is_athlete_root_without_granting_it_to_preparation(self):
        request,_,_=self.provider_capture_fixture(host=True,read_tools=True,coach_tools=True)
        packet=json.loads(Path(self.host_opened['input_path']).read_text(encoding='utf-8'))
        athlete=Path(packet['athlete_workspace'])
        self.assertEqual(Path(self.host_opened['workspace']),athlete)
        self.assertEqual(self.cli('check',request)['status'],'verified')
        preparation=self.cli('check',dict(version=1,request_id='other-role-space',reserve_role='preparation',
            scenario_id='toy',purpose='preflight'))
        other=Path(preparation['workspace'])
        self.assertNotEqual(other,athlete)
        self.assertNotIn(other,athlete.parents)
        self.assertNotIn(athlete,other.parents)

    def test_host_workspace_persists_but_next_session_has_a_new_attempt(self):
        request,_,_=self.provider_capture_fixture(host=True,read_tools=True,coach_tools=True)
        first=self.host_opened
        captured=self.cli('check',request)
        closed=self.close_captured(captured)
        allowed=self.cli('check',self.gate_payload(first,closed))
        second=self.cli('open-turn',dict(version=1,request_id='next-session-cwd',run_id='run-one',expected_version=allowed['version']))
        self.assertEqual(first['workspace'],second['workspace'])
        self.assertNotEqual(first['attempt_id'],second['attempt_id'])
        before=json.loads(Path(first['input_path']).read_text(encoding='utf-8'))
        after=json.loads(Path(second['input_path']).read_text(encoding='utf-8'))
        self.assertNotEqual(before['event']['session_id'],after['event']['session_id'])
        self.assertEqual(before['before_state']['heads'],after['before_state']['heads'])

    def test_separate_run_never_reuses_another_athlete_workspace(self):
        self.provider_capture_fixture(host=True,read_tools=True,coach_tools=True)
        first=self.host_opened
        self.cli('prepare',self.prepare('run-two'))
        second=self.cli('open-turn',dict(version=1,request_id='other-run-space',run_id='run-two',expected_version=1))
        self.assertNotEqual(first['workspace'],second['workspace'])
        packet=json.loads(Path(second['input_path']).read_text(encoding='utf-8'))
        self.assertEqual(second['workspace'],packet['athlete_workspace'])
        self.assertFalse(packet['before_state']['initialized'])
