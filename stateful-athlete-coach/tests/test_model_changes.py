"""Public-seam contracts for AI proposals and explicit athlete authorization."""
import copy
from pathlib import Path
import sys
import tempfile
import unittest
import subprocess
import json
import base64
from unittest.mock import patch
import concurrent.futures

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / 'scripts'), str(ROOT / 'examples')]
from scenario import Scenario, decision, evidence, model, record, soul, seed_nodes
from athlete_coach.schema import ValidationError
from athlete_coach.store import Conflict


def change_payload(s, ident='change-one', initial=False):
    old = s.engine.context(strategic=True)['athlete_model']
    target = model()
    if old:
        target['version'] = old['version'] + 1
        target['organization'] = 'Synthetic revised observation strategy, awaiting explicit approval'
    return dict(proposal=dict(id=ident, base_model=None if initial else dict(id=old['id'], version=old['version']),
        target_model=target, change_type='initial_creation' if initial else 'parameter_revision',
        observation_ids=[], observations=['Current tolerance remains unknown'],
        alternatives=['Retain current method until more evidence'], retained_principles=['No inferred current capacity'],
        challenged_hypotheses=['Exposure repeatability unverified'], impact_on_pinned_plan='Keep existing plan pinned',
        risk_tier='normal', review_window=None if initial else old['review_window'],
        confirmation_required=True, evidence=[evidence()], unknowns=['Response to repeated exposure']),
        decision=decision('d-'+ident))


class ModelChangeTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(dir=ROOT.parent / '.evaluation')
        self.s = Scenario(Path(self.temp.name) / 'athlete').setup()

    def tearDown(self):
        self.s.engine.close()
        self.temp.cleanup()

    def confirmation(self, ident='change-one', reply='reply-one', version=1):
        saved = self.s.engine.read_object('model_change',ident,version)['object']
        return dict(proposal_id=ident,expected_version=version,content_hash=saved['content_hash'],
            presentation=dict(source='synthetic-chat:display-'+ident,at=self.s.at,text='Displayed exact proposal '+ident),
            response=dict(source='synthetic-chat:'+reply,at=self.s.at,text='I explicitly confirm proposal '+ident),
            decision=decision('d-confirm-'+reply))

    def test_confirmation_applies_once_and_keeps_plan_pinned(self):
        self.s.call('create_model_change',change_payload(self.s))
        before = self.s.engine.context()['input_snapshot']['heads']
        approved = self.s.call('confirm_model_change',self.confirmation())
        self.assertEqual(before,self.s.engine.context()['input_snapshot']['heads'])
        payload = dict(proposal_id='change-one',expected_version=1,confirmation_id=approved['confirmation_id'],
            expected_model=before['model'],decision=decision('d-apply'))
        result = self.s.call('approve_model_change',payload)
        self.assertEqual(result['model_version'],2)
        after = self.s.engine.context()['input_snapshot']['heads']
        for kind in ('soul','data','plan'):
            self.assertEqual(after[kind],before[kind])
        self.assertEqual(self.s.engine.context()['active_plan']['model_version'],1)
        audit = self.s.engine.audit()
        with self.assertRaises(Conflict):
            self.s.call('approve_model_change',payload)
        self.assertEqual(self.s.engine.audit(),audit)

    def test_legacy_direct_model_write_is_rejected(self):
        payload = dict(expected_version=1,model=model(),trigger='phase_review',
            review_window=model()['review_window'],decision=decision('legacy'))
        payload['model']['version'] = 2
        before = self.s.engine.audit()
        with self.assertRaisesRegex(Conflict,'model change proposal'):
            self.s.call('review_phase',payload)
        self.assertEqual(before,self.s.engine.audit())

    def test_committed_legacy_model_request_replays_but_new_identity_is_rejected(self):
        from athlete_coach.engine import Engine
        fixture=json.loads((ROOT/'tests/fixtures/b0-history.json').read_text(encoding='utf-8'))
        root=Path(self.temp.name)/'legacy'; root.mkdir()
        (root/'state.sqlite3').write_bytes(base64.b64decode(fixture['sqlite_base64']))
        for name,value in fixture['files'].items():
            path=root/name; path.parent.mkdir(parents=True,exist_ok=True)
            path.write_text(value,encoding='utf-8',newline='')
        engine=Engine(root)
        try:
            event=json.loads(fixture['files']['decision/events/00000008.json'])
            envelope={k:event[k] for k in ('request_id','session_id','at','action','payload')}
            before=engine.audit()
            self.assertEqual(engine.apply(envelope),event['result'])
            self.assertEqual(engine.audit(),before)
            envelope['request_id']='new-legacy-call'
            envelope['at']='2026-11-24T10:00:00+08:00'
            with self.assertRaisesRegex(Conflict,'model change proposal'):
                engine.apply(envelope)
            self.assertEqual(engine.audit(),before)
        finally:
            engine.close()

    def test_confirmation_mismatch_replay_and_stale_basis_are_rejected(self):
        self.s.call('create_model_change',change_payload(self.s))
        before = self.s.engine.audit()
        wrong = self.confirmation()
        wrong['content_hash']='0'*64
        with self.assertRaises(Conflict): self.s.call('confirm_model_change',wrong)
        self.assertEqual(before,self.s.engine.audit())
        first = self.s.call('confirm_model_change',self.confirmation())
        before = self.s.engine.audit()
        with self.assertRaises(Conflict): self.s.call('confirm_model_change',self.confirmation(reply='second'))
        self.assertEqual(before,self.s.engine.audit())
        self.s.call('log_training',dict(record=record('new',link=False)))
        before = self.s.engine.audit()
        # A freshly read envelope must not make the original proposal current again.
        with self.assertRaisesRegex(Conflict,'stale_inputs'):
            self.s.call('approve_model_change',dict(proposal_id='change-one',expected_version=1,
                confirmation_id=first['confirmation_id'],expected_model=dict(id='personal-method',version=1),
                decision=decision('apply-stale')))
        with self.assertRaisesRegex(Conflict,'stale_inputs'):
            self.s.call('confirm_model_change',self.confirmation(reply='fresh-reply'))
        self.assertEqual(before,self.s.engine.audit())

    def test_no_confirmation_and_wrong_expected_model_leave_state_unchanged(self):
        self.s.call('create_model_change',change_payload(self.s))
        apply = dict(proposal_id='change-one',expected_version=1,confirmation_id='nonexistent',
                     expected_model=dict(id='personal-method',version=1),decision=decision('apply'))
        before = self.s.engine.audit()
        with self.assertRaises(Conflict): self.s.call('approve_model_change',apply)
        self.assertEqual(before,self.s.engine.audit())
        saved = self.s.call('confirm_model_change',self.confirmation())
        apply['confirmation_id']=saved['confirmation_id']
        apply['expected_model']['version']=2
        before = self.s.engine.audit()
        with self.assertRaises(Conflict): self.s.call('approve_model_change',apply)
        self.assertEqual(before,self.s.engine.audit())

    def test_apply_failure_retry_consumes_confirmation_only_once(self):
        self.s.call('create_model_change',change_payload(self.s))
        confirmed = self.s.call('confirm_model_change',self.confirmation())
        d = decision('apply-retry')
        d['input_snapshot']=self.s.engine.context(strategic=True)['input_snapshot']
        envelope = dict(request_id='apply-retry',session_id='test',at=self.s.at,action='approve_model_change',
            payload=dict(proposal_id='change-one',expected_version=1,confirmation_id=confirmed['confirmation_id'],
                         expected_model=dict(id='personal-method',version=1),decision=d))
        with patch('athlete_coach.store.os.replace',side_effect=OSError('Synthetic disk failure')):
            with self.assertRaises(OSError): self.s.engine.apply(envelope)
        result = self.s.engine.apply(envelope)
        before = self.s.engine.audit()
        self.assertEqual(result,self.s.engine.apply(envelope))
        self.assertEqual(before,self.s.engine.audit())
        self.assertEqual(self.s.engine.read_object('model_confirmation',confirmed['confirmation_id'],2)['object']['status'],'consumed')

    def test_window_checks_and_safety_application_leave_plan_unchanged(self):
        payload = change_payload(self.s,'future-window')
        payload['proposal']['target_model']['review_window']={'starts':'2026-11-10','ends':'2026-11-12'}
        self.s.call('create_model_change',payload)
        c = self.s.call('confirm_model_change',self.confirmation('future-window'))
        self.s.call('approve_model_change',dict(proposal_id='future-window',expected_version=1,
            confirmation_id=c['confirmation_id'],expected_model=dict(id='personal-method',version=1),decision=decision('adopt-window')))
        payload = change_payload(self.s,'early')
        payload['proposal']['target_model']['review_window']={'starts':'2026-11-10','ends':'2026-11-12'}
        self.s.call('create_model_change',payload)
        c=self.s.call('confirm_model_change',self.confirmation('early','early-reply'))
        request=dict(proposal_id='early',expected_version=1,confirmation_id=c['confirmation_id'],
                     expected_model=dict(id='personal-method',version=2),decision=decision('early-apply'))
        before=self.s.engine.audit()
        with self.assertRaises(Conflict): self.s.call('approve_model_change',request)
        self.assertEqual(before,self.s.engine.audit())
        safety=change_payload(self.s,'safety')
        safety['proposal'].update(risk_tier='safety',safety_reason='Synthetic observed risk requires immediate method revision')
        self.s.call('create_model_change',safety)
        c=self.s.call('confirm_model_change',self.confirmation('safety','safety-reply'))
        before_plan=self.s.engine.context()['active_plan']
        self.s.call('approve_model_change',dict(request,proposal_id='safety',confirmation_id=c['confirmation_id'],decision=decision('safety-apply')))
        self.assertEqual(before_plan,self.s.engine.context()['active_plan'])
        self.assertTrue(self.s.engine.audit()['ok'])

    def test_two_connections_cannot_consume_one_confirmation_twice(self):
        from athlete_coach.engine import Engine
        self.s.call('create_model_change',change_payload(self.s))
        c=self.s.call('confirm_model_change',self.confirmation())
        snap=self.s.engine.context(strategic=True)['input_snapshot']
        root=self.s.engine.store.root
        def attempt(i):
            engine=Engine(root)
            try:
                d=decision('concurrent-'+str(i)); d['input_snapshot']=snap
                try:
                    return engine.apply(dict(request_id='race-'+str(i),session_id='race',at=self.s.at,
                        action='approve_model_change',payload=dict(proposal_id='change-one',expected_version=1,
                        confirmation_id=c['confirmation_id'],expected_model=dict(id='personal-method',version=1),decision=d)))
                except Conflict:
                    return 'rejected'
            finally:
                engine.close()
        with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
            values=list(pool.map(attempt,[1,2]))
        self.assertEqual(values.count('rejected'),1)
        self.assertEqual(self.s.engine.context()['latest_model']['version'],2)
        self.assertTrue(self.s.engine.audit()['ok'])

    def test_revoke_preserves_proposal_and_requires_a_new_reply(self):
        self.s.call('create_model_change',change_payload(self.s))
        original=self.s.engine.read_object('model_change','change-one',1)['object']
        c=self.s.call('confirm_model_change',self.confirmation())
        self.s.call('revoke_model_confirmation',dict(confirmation_id=c['confirmation_id'],expected_version=1,
            reason='Synthetic user withdrew consent',decision=decision('withdraw')))
        self.assertEqual(self.s.engine.read_object('model_change','change-one',1)['object'],original)
        self.assertEqual(self.s.engine.read_object('model_confirmation',c['confirmation_id'],2)['object']['status'],'revoked')
        before=self.s.engine.audit()
        with self.assertRaises(Conflict): self.s.call('confirm_model_change',self.confirmation())
        with self.assertRaises(Conflict):
            self.s.call('approve_model_change',dict(proposal_id='change-one',expected_version=1,
                confirmation_id=c['confirmation_id'],expected_model=original['base_model'],decision=decision('old-consent')))
        self.assertEqual(before,self.s.engine.audit())
        renewed=self.s.call('confirm_model_change',self.confirmation(reply='new-explicit-reply'))
        self.assertNotEqual(renewed['confirmation_id'],c['confirmation_id'])
        self.s.call('approve_model_change',dict(proposal_id='change-one',expected_version=1,
            confirmation_id=renewed['confirmation_id'],expected_model=original['base_model'],decision=decision('apply-new-consent')))
        with self.assertRaises(Conflict):
            self.s.call('revoke_model_confirmation',dict(confirmation_id=renewed['confirmation_id'],expected_version=2,
                reason='Cannot undo an applied model',decision=decision('late-withdraw')))
        self.assertTrue(self.s.engine.audit()['ok'])

    def review(self, ident, version, disposition, **extras):
        return dict(proposal_id=ident,expected_version=version,disposition=disposition,
            reason='Synthetic review disposition',decision=decision('review-'+ident+'-'+str(version)),**extras)

    def test_dispositions_revoke_authority_and_preserve_original_content(self):
        self.s.call('create_model_change',change_payload(self.s))
        original=self.s.engine.read_object('model_change','change-one',1)['object']
        c=self.s.call('confirm_model_change',self.confirmation())
        self.s.call('review_model_change',self.review('change-one',1,'deferred',due_at='2026-11-01T08:00:00+08:00'))
        self.assertEqual(self.s.engine.read_object('model_confirmation',c['confirmation_id'],2)['object']['status'],'revoked')
        self.s.call('create_model_change',change_payload(self.s,'successor'))
        self.s.call('review_model_change',self.review('change-one',2,'superseded',superseded_by=dict(id='successor',version=1)))
        self.s.call('review_model_change',self.review('successor',1,'rejected'))
        self.assertEqual(self.s.engine.read_object('model_change','change-one',1)['object'],original)
        self.assertEqual(self.s.engine.context(task='strategic')['model_change_proposals'],[])
        before=self.s.engine.audit()
        with self.assertRaises(Conflict):
            self.s.call('review_model_change',self.review('successor',2,'deferred',due_at='2026-11-02T08:00:00+08:00'))
        self.assertEqual(before,self.s.engine.audit())

    def test_deferred_proposal_requires_new_reply_and_exact_disposition_version(self):
        self.s.call('create_model_change',change_payload(self.s))
        old=self.s.call('confirm_model_change',self.confirmation())
        self.s.call('review_model_change',self.review('change-one',1,'deferred',due_at='2026-11-01T08:00:00+08:00'))
        before=self.s.engine.audit()
        with self.assertRaises(Conflict): self.s.call('confirm_model_change',self.confirmation(reply='new'))
        with self.assertRaises(Conflict): self.s.call('confirm_model_change',self.confirmation(version=2))
        self.assertEqual(before,self.s.engine.audit())
        renewed=self.s.call('confirm_model_change',self.confirmation(reply='new',version=2))
        self.s.call('approve_model_change',dict(proposal_id='change-one',expected_version=2,
            confirmation_id=renewed['confirmation_id'],expected_model=dict(id='personal-method',version=1),decision=decision('renewed-apply')))
        self.assertEqual(self.s.engine.read_object('model_confirmation',old['confirmation_id'],2)['object']['status'],'revoked')
        self.assertTrue(self.s.engine.audit()['ok'])

    def test_invalid_dispositions_are_atomic_and_stale_proposals_can_be_cancelled(self):
        for ident in ('one','two'):
            self.s.call('create_model_change',change_payload(self.s,ident))
        for extra in (dict(disposition='deferred'),dict(disposition='deferred',due_at=self.s.at),
                      dict(disposition='superseded',superseded_by=dict(id='one',version=1)),
                      dict(disposition='superseded',superseded_by=dict(id='missing',version=1))):
            before=self.s.engine.audit()
            with self.assertRaises((ValidationError,Conflict)):
                self.s.call('review_model_change',self.review('one',1,**extra))
            self.assertEqual(before,self.s.engine.audit())
        self.s.call('review_model_change',self.review('one',1,'superseded',superseded_by=dict(id='two',version=1)))
        before=self.s.engine.audit()
        with self.assertRaises(ValidationError):
            self.s.call('review_model_change',self.review('two',1,'superseded',superseded_by=dict(id='one',version=2)))
        self.assertEqual(before,self.s.engine.audit())
        self.s.call('log_training',dict(record=record('new-data',link=False)))
        self.s.call('review_model_change',self.review('two',1,'cancelled'))
        self.assertTrue(self.s.engine.audit()['ok'])

    def test_rollback_requires_a_new_model_version_and_new_confirmation(self):
        original=self.s.engine.read_object('model','personal-method',1)['object']
        self.s.call('create_model_change',change_payload(self.s))
        first=self.s.call('confirm_model_change',self.confirmation())
        self.s.call('approve_model_change',dict(proposal_id='change-one',expected_version=1,
            confirmation_id=first['confirmation_id'],expected_model=dict(id='personal-method',version=1),decision=decision('first-apply')))
        rollback=change_payload(self.s,'rollback')
        rollback['proposal']['target_model']['organization']=original['organization']
        rollback['proposal']['observations']=['Synthetic review supports restoring the original organization']
        self.s.call('create_model_change',rollback)
        request=dict(proposal_id='rollback',expected_version=1,confirmation_id=first['confirmation_id'],
            expected_model=dict(id='personal-method',version=2),decision=decision('rollback-apply'))
        with self.assertRaises(Conflict): self.s.call('approve_model_change',request)
        second=self.s.call('confirm_model_change',self.confirmation('rollback','rollback-reply'))
        self.s.call('approve_model_change',dict(request,confirmation_id=second['confirmation_id']))
        self.assertEqual(self.s.engine.context()['latest_model']['version'],3)
        self.assertEqual(self.s.engine.read_object('model','personal-method',3)['object']['organization'],original['organization'])
        self.assertEqual(self.s.engine.read_object('model','personal-method',1)['object'],original)
        self.assertEqual(self.s.engine.context()['active_plan']['model_version'],1)
        self.assertTrue(self.s.engine.audit()['ok'])

    def test_create_fixed_proposal_reads_exact_version_without_changing_heads(self):
        before = self.s.engine.context()['input_snapshot']['heads']
        result = self.s.call('create_model_change', change_payload(self.s))
        self.assertEqual(result['status'], 'proposed')
        saved = self.s.engine.read_object('model_change', 'change-one', 1)['object']
        self.assertEqual(saved['target_model']['version'], 2)
        self.assertEqual(saved['base_model'], {'id':'personal-method', 'version':1})
        self.assertEqual(len(saved['content_hash']), 64)
        self.assertEqual(saved['evidence'][0]['binding']['kind'], 'soul_fact')
        self.assertEqual(saved['target_model']['weights'][0]['evidence'][0]['binding']['version'],1)
        self.assertEqual(before, self.s.engine.context()['input_snapshot']['heads'])
        self.assertTrue(self.s.engine.audit()['ok'])

    def test_disposition_persistence_failure_rolls_back_receipt_and_proposal(self):
        import sqlite3
        self.s.call('create_model_change',change_payload(self.s))
        c=self.s.call('confirm_model_change',self.confirmation())
        before=self.s.engine.audit()
        # Fault injection at SQLite's commit boundary, not a business write shortcut.
        self.s.engine.db.execute("CREATE TEMP TRIGGER fail_event BEFORE INSERT ON events BEGIN SELECT RAISE(ABORT,'synthetic storage fault'); END")
        try:
            with self.assertRaises(sqlite3.IntegrityError):
                self.s.call('review_model_change',self.review('change-one',1,'cancelled'))
        finally:
            self.s.engine.db.execute('DROP TRIGGER fail_event')
        self.assertEqual(self.s.engine.audit(),before)
        self.assertEqual(self.s.engine.read_object('model_confirmation',c['confirmation_id'],1)['current_status'],'confirmed')
        self.s.call('review_model_change',self.review('change-one',1,'cancelled'))
        self.assertEqual(self.s.engine.read_object('model_confirmation',c['confirmation_id'],2)['object']['status'],'revoked')
        before=self.s.engine.audit()
        self.s.engine.repair()
        self.assertEqual(self.s.engine.audit(),before)

    def test_initial_proposal_is_discoverable_without_a_model(self):
        fresh = Scenario(Path(self.temp.name) / 'initial')
        try:
            fresh.call('initialize', dict(soul=soul(), decision=decision('init')))
            for i, node in enumerate(seed_nodes()):
                result = fresh.call('import_reference', dict(node=node))
                fresh.call('review_reference', dict(key=result['key'], disposition='reviewed', quality=node['quality'],
                    relevance='Synthetic initial context', provenance_verified=True, provenance_method='Synthetic fixture',
                    conflicts=[], applicability=node['applicability'], uncertainty=node['uncertainty'],
                    decision=decision('review-'+str(i), [evidence('ref:'+result['key'])])))
            before = fresh.engine.context()['input_snapshot']['heads']
            fresh.call('create_model_change', change_payload(fresh, initial=True))
            view = fresh.engine.context(task='strategic', as_of=fresh.at)
            self.assertIsNone(view['athlete_model'])
            self.assertEqual(view['model_change_proposals'][0]['id'], 'change-one')
            self.assertEqual(view['model_change_proposals'][0]['validity']['status'], 'unchanged')
            self.assertEqual(before, view['input_snapshot']['heads'])
            self.assertNotIn('model_change_proposals', fresh.engine.context(task='daily'))
            self.assertTrue(fresh.engine.audit()['ok'])
        finally:
            fresh.engine.close()

    def test_invalid_base_classification_or_evidence_is_atomic(self):
        before = self.s.engine.audit()
        for field, value in [('base_model', None), ('change_type','operational_adjustment'),
                             ('confirmation_required',False), ('observation_ids',['weekly:2026-W44'])]:
            payload = change_payload(self.s)
            payload['proposal'][field] = value
            with self.subTest(field=field), self.assertRaises((ValidationError,Conflict)):
                self.s.call('create_model_change',payload)
            self.assertEqual(self.s.engine.audit(),before)
        payload = change_payload(self.s)
        payload['proposal']['target_model']['weights'][0]['emphasis'] = 'supporting'
        with self.assertRaises(ValidationError):
            self.s.call('create_model_change',payload)
        self.assertEqual(self.s.engine.audit(),before)

    def test_corrected_observation_marks_proposal_without_rewriting_it(self):
        self.s.call('log_training',dict(record=record('obs',link=False)))
        payload = change_payload(self.s)
        payload['proposal']['observation_ids'] = ['obs']
        payload['proposal']['evidence'].append(evidence('record:obs'))
        self.s.call('create_model_change',payload)
        old = self.s.engine.read_object('model_change','change-one',1)['object']
        replacement = record('obs',link=False)
        replacement['summary'] = 'Corrected synthetic tolerance report'
        self.s.call('correct_record',dict(record_id='obs',expected_version=0,replacement=replacement,
            reason='Synthetic correction',decision=decision('correct')))
        current = self.s.engine.read_object('model_change','change-one',1)
        self.assertEqual(current['object'],old)
        self.assertIn('observation:obs',current['validity']['changed'])
        self.assertTrue(self.s.engine.audit()['ok'])

    def test_cli_exact_read_budget_and_projection_retry(self):
        payload = change_payload(self.s)
        from athlete_coach.inputs import snapshot, dependencies
        records, refs = dependencies(payload)
        payload['decision']['input_snapshot'] = snapshot(self.s.engine.store,self.s.at,refs,records)
        envelope = dict(action='create_model_change',payload=payload,at=self.s.at,session_id='test',request_id='fixed-retry')
        with patch('athlete_coach.store.os.replace',side_effect=OSError('Synthetic failure')):
            with self.assertRaises(OSError):
                self.s.engine.apply(envelope)
        self.s.engine.apply(envelope)
        audit = self.s.engine.audit()
        self.s.engine.apply(envelope)
        self.assertEqual(self.s.engine.audit(),audit)
        command = [sys.executable,'-B',str(ROOT/'scripts/coach.py'),'--workspace',str(self.s.engine.store.root)]
        read = subprocess.run(command+['read-object','model_change','change-one','--version','1'],capture_output=True)
        self.assertEqual(read.returncode,0,read.stderr)
        self.assertEqual(json.loads(read.stdout)['object']['id'],'change-one')
        bad = subprocess.run(command+['read-object','model_change','change-one','--version','2'],capture_output=True)
        self.assertEqual(bad.returncode,2)
        budget = self.s.engine.context(task='strategic',as_of=self.s.at)['budget']['used_bytes'] + 1024
        for i in range(22):
            self.s.call('create_model_change',change_payload(self.s,'many-'+str(i)))
        small = self.s.engine.context(task='strategic',as_of=self.s.at,max_bytes=budget)
        self.assertLessEqual(small['budget']['used_bytes'],budget)
        self.assertLess(len(small['model_change_proposals']),23)
        big = self.s.engine.context(task='strategic',as_of=self.s.at,max_bytes=131072)
        self.assertEqual(len(big['model_change_proposals']),23)
        self.assertTrue(self.s.engine.audit()['ok'])


if __name__ == '__main__':
    unittest.main()
