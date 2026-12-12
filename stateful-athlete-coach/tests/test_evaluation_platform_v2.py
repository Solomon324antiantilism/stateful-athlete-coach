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
    permission_text='<permissions instructions>Write only {workspace}; network restricted; approval never.</permissions instructions>'

    def cli(self,operation,payload,code=0):
        if operation=='prepare' and payload.get('bootstrap'):
            p=payload['platform'];p['capture_contract']='visible-v2'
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
