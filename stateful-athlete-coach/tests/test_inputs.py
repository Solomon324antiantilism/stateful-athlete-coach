"""Read-set conflicts through Engine.apply/context, with separate connections."""
import copy
import sys
import tempfile
import unittest
import json
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT/'scripts'), str(ROOT/'examples')]
from scenario import Scenario, START, decision, model, record, KEYS, seed_nodes, evidence
from athlete_coach.engine import Engine
from athlete_coach.store import Conflict
from athlete_coach.schema import ValidationError
from unittest.mock import patch


class InputTests(unittest.TestCase):
    def setUp(self):
        (ROOT.parent / '.evaluation').mkdir(exist_ok=True)
        self.temp = tempfile.TemporaryDirectory(dir=ROOT.parent/'.evaluation')
        self.root = Path(self.temp.name)/'athlete'
        self.s = Scenario(self.root).setup()

    def tearDown(self):
        self.s.engine.close()
        self.temp.cleanup()

    def proposal(self, ident='review-inputs'):
        newer = model()
        newer['version'] = 2
        payload = self.s.prepare_model_change(dict(expected_version=1,model=newer,trigger='phase_review',
            review_window=model()['review_window'],decision=decision(ident)))
        return dict(request_id=ident, session_id='analysis-A', at=START, action='approve_model_change',payload=payload)

    def test_other_connection_data_write_rejects_old_analysis_atomically(self):
        envelope = self.proposal()
        # Snapshot is a reading, not a live mutable reference.
        snapshot = dict(as_of=START, heads=dict(soul=dict(id='synthetic-runner',version=1),
            data=dict(id='current',version=1), model=dict(id='personal-method',version=1),
            plan=dict(id='phase-1',version=1)), record_ids=[], references=[])
        # Use the actual plan ID exposed by the existing public read view.
        snapshot['heads']['plan']['id'] = self.s.engine.context()['active_plan']['id']
        envelope['payload']['decision']['input_snapshot'] = snapshot
        other = Engine(self.root)
        try:
            other.apply(dict(request_id='new-observation', session_id='B', at=START,
                action='log_training', payload={'record':record('new',link=False)}))
        finally:
            other.close()
        before = self.s.engine.audit()
        with self.assertRaisesRegex(Conflict, 'stale_inputs') as error:
            self.s.engine.apply(envelope)
        self.assertTrue(any(d['input']=='head:data' for d in error.exception.differences))
        self.assertEqual(self.s.engine.audit(), before)
        self.assertEqual(self.s.engine.context()['latest_model']['version'], 1)
        packet = Path(self.temp.name)/'stale.json'
        packet.write_text(json.dumps(envelope),encoding='utf-8')
        cli = subprocess.run([sys.executable,'-B','-X','utf8',str(ROOT/'scripts/coach.py'),
            '--workspace',str(self.root),'apply',str(packet)],capture_output=True,text=True,encoding='utf-8')
        self.assertEqual(cli.returncode, 2)
        self.assertEqual(json.loads(cli.stderr)['error'], 'stale_inputs')
        self.assertEqual(json.loads(cli.stderr)['differences'], error.exception.differences)
        refreshed = self.s.engine.context(strategic=True)['input_snapshot']
        envelope['request_id'] = 'fresh-analysis'
        envelope['payload']['decision']['input_snapshot'] = refreshed
        # Refreshing only the envelope cannot revive the approved stale proposal.
        with self.assertRaisesRegex(Conflict,'stale_inputs'):
            self.s.engine.apply(envelope)
        envelope = self.proposal('successor-analysis')
        envelope['payload']['decision']['input_snapshot'] = self.s.engine.context(strategic=True)['input_snapshot']
        self.s.engine.apply(envelope)
        self.assertEqual(self.s.engine.context()['latest_model']['version'], 2)
        self.assertEqual(self.s.engine.apply(envelope)['model_version'], 2)

    def test_unrelated_source_is_not_a_global_staleness_trigger(self):
        envelope = self.proposal()
        envelope['payload']['decision']['input_snapshot'] = self.s.engine.context(strategic=True)['input_snapshot']
        node = seed_nodes()[0]
        node.update(id='unrelated', content_hash='1'*64)
        self.s.call('import_reference', {'node':node})
        self.s.engine.apply(envelope)
        # A subsequent Data change must not turn an already committed retry stale.
        self.s.call('log_training', {'record':record('later',link=False)})
        before = self.s.engine.audit()
        self.assertEqual(self.s.engine.apply(envelope)['model_version'], 2)
        self.assertEqual(self.s.engine.audit(), before)

    def test_missing_snapshot_rejected_and_absent_initialization_is_explicit(self):
        with self.assertRaisesRegex(ValidationError, 'require input_snapshot'):
            self.s.engine.apply(self.proposal())
        new = Engine(Path(self.temp.name)/'uninitialized')
        try:
            snap = new.context()['input_snapshot']
            self.assertEqual(snap['heads'], dict(soul=None,data=None,model=None,plan=None))
            self.assertEqual(snap['record_ids'], [])
        finally:
            new.close()

    def test_projection_failure_retries_original_envelope_before_stale_check(self):
        envelope = self.proposal()
        envelope['payload']['decision']['input_snapshot'] = self.s.engine.context(strategic=True)['input_snapshot']
        # File publication is an external boundary; state commits before it.
        with patch('athlete_coach.store.os.replace', side_effect=OSError('synthetic disk failure')):
            with self.assertRaises(OSError):
                self.s.engine.apply(envelope)
        # Committed model is v2; original proposal read v1. Retry must recover.
        self.assertEqual(self.s.engine.apply(envelope)['model_version'], 2)
        self.assertTrue(self.s.engine.audit()['ok'])

    def test_hypothesis_observations_cannot_be_omitted_from_read_set(self):
        self.s.call('log_training', {'record':record('hypothesis-source',link=False)})
        from test_model_changes import change_payload
        payload = change_payload(self.s,'hypothesis-proposal')
        payload['proposal']['target_model']['hypotheses'][0]['observation_ids'] = ['hypothesis-source']
        envelope = dict(request_id='hypothesis-input',session_id='test',at=START,action='create_model_change',payload=payload)
        snapshot = self.s.engine.context(strategic=True)['input_snapshot']
        snapshot['record_ids'] = []
        envelope['payload']['decision']['input_snapshot'] = snapshot
        before = self.s.engine.audit()
        with self.assertRaisesRegex(ValidationError,'omits referenced records'):
            self.s.engine.apply(envelope)
        self.assertEqual(self.s.engine.audit(), before)

    def test_nested_relation_soul_evidence_requires_soul_read(self):
        proposal = decision('nested-soul', [evidence('ref:'+KEYS[0])])
        proposal['input_snapshot'] = dict(as_of=START,heads={},record_ids=[],
            references=[dict(key=k,status='released') for k in KEYS])
        payload = dict(relation=dict(id='nested-relation',origin=KEYS[0],target=KEYS[1],
            kind='compatible-with',rationale='Synthetic',context='Synthetic',evidence=[evidence()]),decision=proposal)
        before = self.s.engine.audit()
        with self.assertRaisesRegex(ValidationError,'missing required heads'):
            self.s.engine.apply(dict(request_id='nested',session_id='test',at=START,
                                     action='link_reference',payload=payload))
        self.assertEqual(self.s.engine.audit(), before)
