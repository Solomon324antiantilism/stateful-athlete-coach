"""Historical evidence behavior through the public command and audit seams."""
import tempfile
import unittest
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / 'scripts'), str(ROOT / 'examples')]
from scenario import Scenario, soul, decision, evidence, record, KEYS
from athlete_coach.schema import ValidationError
from athlete_coach.engine import Engine
import json
import base64


class EvidenceTests(unittest.TestCase):
    def setUp(self):
        (ROOT.parent / '.evaluation').mkdir(exist_ok=True)
        self.temp = tempfile.TemporaryDirectory(dir=ROOT.parent / '.evaluation')
        self.s = Scenario(Path(self.temp.name) / 'athlete').setup()

    def tearDown(self):
        self.s.engine.close()
        self.temp.cleanup()

    def test_correction_evidence_remains_pinned_after_later_correction(self):
        rec = record('corrected', link=False)
        self.s.call('log_training', {'record': rec})
        rec['metrics']['distance_km'] = 4
        self.s.call('correct_record', dict(record_id='corrected', expected_version=0, replacement=rec,
            reason='Fix distance', decision=decision('correct-one')))
        item = evidence('correction:corrected')
        item['binding'] = self.s.engine.effective_record('corrected')['correction_binding']
        bad = dict(item, binding=dict(item['binding'], content_hash='0'*64))
        with self.assertRaises(ValidationError):
            self.s.call('update_soul', dict(expected_version=1, soul=soul(), decision=decision('bad-correction', [bad])))
        missing = dict(item, binding=dict(item['binding'], version=99))
        with self.assertRaises(ValidationError):
            self.s.call('update_soul', dict(expected_version=1, soul=soul(), decision=decision('missing-correction', [missing])))
        with self.assertRaises(ValidationError):
            self.s.call('update_soul', dict(expected_version=1, soul=soul(), decision=decision('unpinned-correction', [evidence('correction:corrected')])))
        self.s.call('update_soul', dict(expected_version=1, soul=soul(), decision=decision('uses-correction', [item])))
        rec['metrics']['distance_km'] = 5
        self.s.call('correct_record', dict(record_id='corrected', expected_version=1, replacement=rec,
            reason='Fix distance again', decision=decision('correct-two')))
        resolved = self.s.engine.audit('uses-correction')['resolved_evidence'][0]
        self.assertEqual(resolved['content']['replacement']['metrics']['distance_km'], 4)
        self.assertEqual(resolved['binding']['version'], 1)

    def test_old_decision_keeps_original_fact_after_change_and_deletion(self):
        original = soul()['statements'][0]
        for version in (2, 3):
            changed = soul()
            changed['statements'][0]['text'] = 'Different current background'
            if version == 3:
                changed['statements'][0]['id'] = 'replacement'
            proposal = decision('change-' + str(version))
            proposal['evidence'][0]['id'] = 'soul:' + changed['statements'][0]['id']
            self.s.call('update_soul', {'expected_version': version-1, 'soul': changed, 'decision': proposal})
            audit = self.s.engine.audit('d-model')
            resolved = audit['resolved_evidence'][0]
            self.assertEqual(resolved['binding']['version'], 1)
            self.assertEqual(resolved['content'], original)
            self.assertEqual(resolved['status'], 'bound')

    def test_each_origin_is_bound_and_bad_binding_rolls_back(self):
        self.s.call('log_training', {'record': record('unplanned', link=False)})
        refs = [evidence('record:unplanned'), evidence('ref:' + KEYS[0]), evidence('decision:d-model')]
        self.s.call('update_soul', {'expected_version': 1, 'soul': soul(), 'decision': decision('all-origins', refs)})
        audited = self.s.engine.audit('all-origins')
        self.assertEqual([r['binding']['kind'] for r in audited['resolved_evidence']], ['record', 'reference', 'decision'])
        bound = self.s.engine.audit('d-model')['decision']['evidence'][0]
        import copy
        for key, value in [('version', 99), ('fact_id', 'missing'), ('content_hash', '0'*64)]:
            bad = copy.deepcopy(bound)
            bad['binding'][key] = value
            before = self.s.engine.audit()
            with self.assertRaises(ValidationError):
                self.s.call('update_soul', {'expected_version': 2, 'soul': soul(),
                                           'decision': decision('invalid', [bad])})
            self.assertEqual(self.s.engine.audit(), before)
            self.assertEqual(self.s.engine.context()['soul']['version'], 2)

    def test_b0_same_timestamp_history_resolves_by_sequence_without_rewriting(self):
        root = Path(self.temp.name) / 'legacy'
        fixture = json.loads((ROOT / 'tests/fixtures/b0-history.json').read_text(encoding='utf-8'))
        root.mkdir()
        # Restore a frozen B0 input; behavioral assertions below use only Engine/files.
        (root/'state.sqlite3').write_bytes(base64.b64decode(fixture['sqlite_base64']))
        for name, text in fixture['files'].items():
            path = root/name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text, encoding='utf-8', newline='')
        immutable = {p: p.read_bytes() for p in (root/'decision').rglob('*') if p.is_file()}
        engine = Engine(root)
        try:
            old = engine.audit('d-model')
            self.assertNotIn('evidence_contract', old['decision'])
            resolved = old['resolved_evidence'][0]
            self.assertEqual(resolved['binding']['version'], 1)
            self.assertEqual(resolved['content']['text'], soul()['statements'][0]['text'])
            self.assertEqual(resolved['status'], 'legacy/recovered')
            new = engine.audit('legacy-change')['resolved_evidence'][0]
            self.assertEqual(new['binding']['version'], 2)
            self.assertEqual(new['content']['text'], 'B0 second background at identical event timestamp')
            unresolved = engine.audit('orphan-decision')['resolved_evidence'][0]
            self.assertEqual(unresolved['status'], 'legacy/unresolved')
            self.assertNotIn('binding', unresolved)
            first_event = json.loads((root/'decision/events/00000001.json').read_text(encoding='utf-8'))
            envelope = {key:first_event[key] for key in ('request_id','session_id','at','action','payload')}
            self.assertEqual(engine.apply(envelope), first_event['result'])
            engine.repair()
            for path, data in immutable.items():
                self.assertEqual(path.read_bytes(), data)
        finally:
            engine.close()
