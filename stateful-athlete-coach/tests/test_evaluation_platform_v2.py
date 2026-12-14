"""Public CLI tests with synthetic provider evidence only."""
import hashlib
import json
import unittest
import test_evaluation as h

class VisiblePlatformTests(unittest.TestCase):
    setUp=h.EvaluationTests.setUp
    tearDown=h.EvaluationTests.tearDown
    file=h.EvaluationTests.file
    provider_capture_fixture=h.EvaluationTests.provider_capture_fixture
    contract='visible-v2'
    permission_text='<permissions instructions>Write only {workspace}; network restricted; approval never.</permissions instructions>'

    def cli(self,operation,payload,code=0):
        if operation=='prepare' and payload.get('bootstrap'):
            p=payload['platform'];p['capture_contract']=self.contract
            if self.contract=='visible-v2-reasoning-177': p['cli_version']='0.177.1'
            p['injected_messages']=[dict(role='developer',sha256=hashlib.sha256(self.permission_text.encode()).hexdigest(),text_template=self.permission_text)]
            world=json.loads(p['world_state_template']);world['permissions']=dict(instructions='a'*40,approved_command_prefixes=[])
            p['world_state_template']=json.dumps(world)
            settings=json.loads(p['turn_settings_template'])
            settings.update(sandbox_policy=dict(type='workspace-write',network_access=False,exclude_tmpdir_env_var=False,exclude_slash_tmp=False),approval_policy='never',permission_profile=dict(type='managed',file_system=dict(type='restricted',entries=[dict(path=dict(type='path',value='{workspace}'),access='write')]),network='restricted'))
            p['turn_settings_template']=json.dumps(settings)
            applied=dict(settings,cwd='{workspace}');del applied['sandbox_policy']
            p['thread_settings_template']=json.dumps(applied)
            self.baseline=json.loads(json.dumps(p))
        return h.EvaluationTests.cli(self,operation,payload,code)

    def fixture(self):
        request,log,rows=self.provider_capture_fixture(full_platform=True,settings_event=True)
        rows[0]['payload']['cli_version']=self.baseline['cli_version']
        cwd=rows[0]['payload']['cwd']
        for row in rows:
            p=row['payload']
            if row['type']=='response_item' and p.get('role')=='developer':
                p['content'][0]['text']=self.permission_text.replace('{workspace}',cwd)
            elif row['type']=='world_state':
                p['state']['permissions']=dict(instructions='b'*40,approved_command_prefixes=[])
            elif row['type']=='turn_context':
                p.update(json.loads(self.baseline['turn_settings_template'].replace('{workspace}',json.dumps(cwd)[1:-1])))
            elif row['type']=='event_msg' and p.get('type')=='thread_settings_applied':
                p['thread_settings']=json.loads(self.baseline['thread_settings_template'].replace('{workspace}',json.dumps(cwd)[1:-1]))
        return request,log,rows

    def capture(self,request,log,rows,code=0):
        log.write_text(''.join(json.dumps(row)+'\n' for row in rows),encoding='utf-8')
        request['capture_context']['provider_log']=self.file(log)
        return self.cli('check',request,code)

    def test_workspace_permission_content_matches_despite_opaque_digest_change(self):
        request,log,rows=self.fixture()
        result=self.capture(request,log,rows)
        self.assertEqual(result['status'],'verified')
        self.assertEqual(result['platform_audit']['permission_instruction_digests'],['b'*40])

    def test_changed_permission_message_remains_held(self):
        request,log,rows=self.fixture()
        rows[3]['payload']['content'][0]['text']+=' Extra write permission.'
        result=self.capture(request,log,rows,1)
        self.assertIn('complete visible inputs differ from frozen platform and role prompt',result['findings'])

    def test_changed_actual_write_root_remains_held(self):
        request,log,rows=self.fixture()
        rows[6]['payload']['permission_profile']['file_system']['entries'][0]['path']['value']='C:\\'
        result=self.capture(request,log,rows,1)
        self.assertIn('observable turn settings differ from frozen platform',result['findings'])

    def test_changed_skill_catalog_remains_held(self):
        request,log,rows=self.fixture()
        rows[5]['payload']['state']['host_skills']['body']='Unexpected skill catalog.'
        result=self.capture(request,log,rows,1)
        self.assertIn('environment fields differ from the reviewed complete baseline',result['findings'])

    def test_missing_opaque_digest_remains_held(self):
        request,log,rows=self.fixture()
        del rows[5]['payload']['state']['permissions']['instructions']
        result=self.capture(request,log,rows,1)
        self.assertIn('environment fields differ from the reviewed complete baseline',result['findings'])

    def test_unknown_world_field_remains_held(self):
        request,log,rows=self.fixture()
        rows[5]['payload']['state']['unreviewed_input']='hidden history'
        result=self.capture(request,log,rows,1)
        self.assertIn('environment fields differ from the reviewed complete baseline',result['findings'])

    def test_extra_message_and_appended_prompt_remain_held(self):
        request,log,rows=self.fixture()
        rows[8]['payload']['content'][0]['text']+=' Extra instructions.'
        rows.insert(4,dict(type='response_item',payload=dict(type='message',role='developer',
            content=[dict(type='input_text',text='Unregistered memory.')])))
        result=self.capture(request,log,rows,1)
        self.assertIn('complete visible inputs differ from frozen platform and role prompt',result['findings'])

    def test_v2_bootstrap_requires_all_message_and_permission_bindings(self):
        self.fixture()
        for field in ['text_template','sha256','permissions','thread_settings_template','permission_profile']:
            with self.subTest(field=field):
                baseline=json.loads(json.dumps(self.baseline))
                if field in ('text_template','sha256'):del baseline['injected_messages'][0][field]
                elif field=='permissions':
                    world=json.loads(baseline['world_state_template']);del world[field]
                    baseline['world_state_template']=json.dumps(world)
                elif field=='permission_profile':
                    settings=json.loads(baseline['turn_settings_template']);del settings[field]
                    baseline['turn_settings_template']=json.dumps(settings)
                else:del baseline[field]
                self.experiment=self.root/('invalid-'+field)
                h.EvaluationTests.cli(self,'prepare',dict(version=1,request_id='invalid',bootstrap=True,
                    batch_id='invalid',mode='toy',platform=baseline),2)

    def test_malformed_permissions_returns_persisted_hold(self):
        request,log,rows=self.fixture()
        rows[5]['payload']['state']['permissions']=None
        result=self.capture(request,log,rows,1)
        self.assertEqual(result['status'],'hold')
        self.assertEqual(result,self.cli('check',request,1))

    def test_empty_or_reversed_permission_block_cannot_enable_exception(self):
        self.fixture()
        for i,text in enumerate(['<permissions instructions></permissions instructions>',
                '</permissions instructions><permissions instructions>']):
            baseline=json.loads(json.dumps(self.baseline))
            baseline['injected_messages']=[dict(role='developer',text_template=text,sha256=hashlib.sha256(text.encode()).hexdigest())]
            self.experiment=self.root/('empty-permission-'+str(i))
            h.EvaluationTests.cli(self,'prepare',dict(version=1,request_id='invalid',bootstrap=True,
                batch_id='invalid',mode='toy',platform=baseline),2)

    def test_missing_permission_entries_cannot_enable_exception(self):
        self.fixture()
        baseline=json.loads(json.dumps(self.baseline))
        for key in ['turn_settings_template','thread_settings_template']:
            settings=json.loads(baseline[key]);del settings['permission_profile']['file_system']['entries']
            baseline[key]=json.dumps(settings)
        self.experiment=self.root/'missing-entries'
        h.EvaluationTests.cli(self,'prepare',dict(version=1,request_id='invalid',bootstrap=True,
            batch_id='invalid',mode='toy',platform=baseline),2)

    def test_current_cli_path_payload_in_reviewed_settings(self):
        self.fixture()
        baseline=dict(self.baseline)
        for key in ('turn_settings_template','thread_settings_template'):
            settings=json.loads(baseline[key])
            path=settings['permission_profile']['file_system']['entries'][0]['path']
            path['path']=path.pop('value')
            baseline[key]=json.dumps(settings)
        self.experiment=self.root/'current-path'
        h.EvaluationTests.cli(self,'prepare',dict(version=1,request_id='current',bootstrap=True,
            batch_id='current',mode='toy',platform=baseline))

    def test_reviewed_long_message_keeps_complete_text_at_capture(self):
        self.permission_text='Reviewed instructions. '*1400+self.permission_text
        request,log,rows=self.fixture()
        self.assertEqual(self.capture(request,log,rows)['status'],'verified')

    def reasoning_fixture(self,contract='visible-v2-reasoning-177'):
        self.contract=contract
        request,log,rows=self.fixture()
        completion=dict(type='item_completed',thread_id=rows[0]['payload']['id'],turn_id='turn-one',
            item=dict(type='Reasoning',id='rs_1',summary_text=[],raw_content=[]),
            started_at_ms=1893456000100,completed_at_ms=1893456000200)
        response=dict(type='reasoning',id='rs_1',summary=[],encrypted_content='U1lOVEhFVElD',
            internal_chat_message_metadata_passthrough=dict(turn_id='turn-one',create_time=1893456000.1))
        stamp='2030-01-01T00:00:00.210Z'
        rows[-2:-2]=[dict(type='event_msg',timestamp=stamp,ordinal=9,payload=completion),
                      dict(type='response_item',timestamp=stamp,ordinal=10,payload=response,
                           metadata=dict(history_sequence=4,sampled_through_sequence=3))]
        return request,log,rows

    def test_reasoning_pair_binds_to_current_turn_without_disclosing_payload(self):
        result=self.capture(*self.reasoning_fixture())
        self.assertEqual(result['status'],'verified')
        self.assertEqual(result['platform_audit']['reasoning_pairs'],1)
        self.assertEqual(result['platform_audit']['permission_instruction_digests'],['b'*40])
        self.assertNotIn('U1lOVEhFVElD',json.dumps(result))

    def test_old_contract_still_holds_reasoning(self):
        request,log,rows=self.reasoning_fixture('visible-v2')
        self.assertEqual(self.capture(request,log,rows,1)['status'],'hold')

    def test_reasoning_rejects_unbound_or_unsafe_pairs(self):
        def replay(rows):
            import copy
            pair=copy.deepcopy(rows[-4:-2])
            for n,row in enumerate(pair): row['ordinal']=11+n
            rows[-2:-2]=pair

        def extra_input(rows):
            rows.insert(-2,dict(type='response_item',payload=dict(type='message',role='user',
                content=[dict(type='input_text',text='EXTRA')])))

        def tool(rows):
            rows.insert(-2,dict(type='event_msg',payload=dict(type='item_completed',
                item=dict(type='ToolCall',id='abc'))))

        cases={
            'unpaired-response':lambda r:r.pop(-4),
            'unpaired-event':lambda r:r.pop(-3),
            'reversed':lambda r:r.__setitem__(slice(-4,-2),r[-4:-2][::-1]),
            'before-prompt':lambda r:r.insert(-2,r.pop(-5)),
            'after-final':lambda r:r.insert(-3,r.pop(-2)),
            'wrong-thread':lambda r:r[-4]['payload'].update(thread_id='other'),
            'wrong-turn':lambda r:r[-4]['payload'].update(turn_id='other'),
            'wrong-response-turn':lambda r:r[-3]['payload']['internal_chat_message_metadata_passthrough'].update(turn_id='other'),
            'wrong-id':lambda r:r[-3]['payload'].update(id='rs_2'),
            'unknown-key':lambda r:r[-4]['payload']['item'].update(tool='unexpected'),
            'extra-field':lambda r:r[-3]['payload'].update(content=[]),
            'metadata':lambda r:r[-3]['metadata'].update(input='unexpected'),
            'plaintext':lambda r:r[-4]['payload']['item'].update(raw_content=['SYNTHETIC_CANARY']),
            'time-order':lambda r:r[-4]['payload'].update(completed_at_ms=1),
            'ordinal':lambda r:r[-3].update(ordinal=8),
            'reused-id':replay,'extra-input':extra_input,'tool':tool,
        }
        for name,change in cases.items():
            with self.subTest(case=name):
                case=VisiblePlatformTests()
                case.setUp()
                try:
                    request,log,rows=case.reasoning_fixture()
                    change(rows)
                    result=case.capture(request,log,rows,1)
                    self.assertEqual(result['status'],'hold')
                    self.assertNotIn('SYNTHETIC_CANARY',json.dumps(result))
                finally:
                    case.tearDown()

    def test_reasoning_rejects_duplicate_json_fields(self):
        request,log,rows=self.reasoning_fixture()
        data=''.join(json.dumps(row)+'\n' for row in rows)
        log.write_text(data.replace('"type": "reasoning"','"type": "tool_call", "type": "reasoning"'),encoding='utf-8')
        request['capture_context']['provider_log']=self.file(log)
        result=self.cli('check',request,1)
        self.assertEqual(result['status'],'hold')
        self.assertEqual(self.cli('check',request,1),result)

    def test_reasoning_contract_rejects_other_cli_version(self):
        self.reasoning_fixture()
        self.experiment=self.root/'wrong-cli'
        h.EvaluationTests.cli(self,'prepare',dict(version=1,request_id='wrong-cli',bootstrap=True,
            batch_id='wrong-cli',mode='toy',platform=dict(self.baseline,cli_version='0.177.2')),2)

    def test_reasoning_outside_turn_clock_is_held(self):
        request,log,rows=self.reasoning_fixture()
        rows[-4]['payload'].update(started_at_ms=1,completed_at_ms=2)
        self.assertEqual(self.capture(request,log,rows,1)['status'],'hold')

    def test_reasoning_identity_cannot_alias_message(self):
        request,log,rows=self.reasoning_fixture()
        rows[-2]['payload']['id']='rs_1'
        self.assertEqual(self.capture(request,log,rows,1)['status'],'hold')

    def test_completion_cannot_be_recorded_before_it_occurs(self):
        request,log,rows=self.reasoning_fixture()
        for row in rows[-4:-2]:
            row['timestamp']='2030-01-01T00:00:00.150Z'
        self.assertEqual(self.capture(request,log,rows,1)['status'],'hold')

    def test_reasoning_server_metadata_accepts_only_literal_false(self):
        for value in (False,True,0,None,'false',{}):
            with self.subTest(value=value):
                case=VisiblePlatformTests()
                case.setUp()
                try:
                    request,log,rows=case.reasoning_fixture()
                    rows[-3]['metadata']['client_authored']=value
                    allowed=value is False
                    result=case.capture(request,log,rows,0 if allowed else 1)
                    self.assertEqual(result['status'],'verified' if allowed else 'hold')
                    if allowed:
                        self.assertEqual(result['platform_audit']['reasoning_pairs'],1)
                    else:
                        self.assertIn('unverified reasoning event pair',result['findings'])
                finally:
                    case.tearDown()
