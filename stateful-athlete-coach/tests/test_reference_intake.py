"""R01 public-interface tests; all input content is synthetic."""
import copy
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))
sys.path.insert(0, str(ROOT / 'examples'))
from athlete_coach.engine import Engine
from athlete_coach.schema import ValidationError
from athlete_coach.store import Conflict
from scenario import seed_nodes, START


class ReferenceIntakeTests(unittest.TestCase):
    def setUp(self):
        temporary_root = ROOT.parent / '.evaluation'
        temporary_root.mkdir(exist_ok=True)
        self.temp = tempfile.TemporaryDirectory(dir=temporary_root)
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.engine = Engine(self.root / 'library')
        self.addCleanup(self.engine.close)
        self.node = seed_nodes()[0]
        self.node.update(id='synthetic-intake', title='Synthetic intake source')

    def envelope(self, node=None, request='intake-1'):
        return dict(request_id=request, session_id='intake-test', at=START,
                    action='import_reference', payload={'node': node or self.node})

    def cli(self, *args):
        return subprocess.run([sys.executable, '-B', '-X', 'utf8', str(ROOT / 'scripts/coach.py'),
                               *map(str, args)], capture_output=True, encoding='utf-8')

    def test_library_import_without_athlete_is_idempotent_and_auditable(self):
        envelope = self.envelope()
        result = self.engine.apply(envelope)
        self.assertEqual(self.engine.apply(envelope), result)
        duplicate = self.engine.apply(self.envelope(request='intake-2'))
        self.assertTrue(duplicate['duplicate'])
        self.assertEqual(self.engine.search(['Synthetic']),
                         [{'key': result['key'], 'status': 'candidate'}])
        self.assertFalse(self.engine.context()['initialized'])
        self.assertEqual(self.engine.audit()['events'], 2)

    def test_practice_observations_preserve_unknown_athlete_level(self):
        self.node['practice'] = dict(kind='video', reading_scope='00:30-01:00 only',
            items=[dict(topic='session', text='Two repetitions visible', basis='observation',
                locator='00:30-01:00', attributed_to='video observation')],
            unknowns=['Athlete level', 'Training purpose', 'Remaining session'])
        result = self.engine.apply(self.envelope())
        stored = self.engine.inspect_reference(result['key'])
        self.assertEqual(stored['node']['practice'], self.node['practice'])
        self.assertEqual(stored['status'], 'candidate')
        self.assertFalse(self.engine.context()['initialized'])
        self.assertTrue(self.engine.audit()['ok'])

    def test_same_source_new_reading_scope_creates_new_version(self):
        first = copy.deepcopy(self.node)
        first['intake'] = dict(reading_state='unknown', processed_scope='File hashed only',
            hash_basis='source_bytes', permission_basis='Private copy')
        self.engine.apply(self.envelope(first))
        second = copy.deepcopy(first)
        second['version'] = 2
        second['intake']['reading_state'] = 'excerpt'
        second['intake']['processed_scope'] = 'Read pages 2 to 3'
        result = self.engine.apply(self.envelope(second, 'second-version'))
        self.assertFalse(result['duplicate'])
        self.assertEqual(self.engine.inspect_reference(result['key'])['intake']['processed_scope'], 'Read pages 2 to 3')
        self.assertEqual(self.engine.inspect_reference('public:synthetic-intake@1')['intake']['reading_state'], 'unknown')

    def test_same_bytes_other_identity_cannot_discard_different_permissions(self):
        first = copy.deepcopy(self.node)
        first['intake'] = dict(reading_state='unknown', processed_scope='File hashed only',
            hash_basis='source_bytes', permission_basis='Private copy')
        self.engine.apply(self.envelope(first))
        second = copy.deepcopy(first)
        second['id'] = 'another-source'
        second['intake']['permission_basis'] = 'Separate permission applies'
        with self.assertRaises(Conflict):
            self.engine.apply(self.envelope(second, 'different-permission'))

    def test_prepare_file_preserves_permissions_and_does_not_claim_reading(self):
        source = self.root / 'synthetic.txt'
        source.write_bytes(b'abc')
        metadata, output = self.root / 'metadata.json', self.root / 'prepared.json'
        metadata.write_text(json.dumps(self.node), encoding='utf-8')
        run = self.cli('prepare-import', metadata, source, output)
        self.assertEqual(run.returncode, 0, run.stderr)
        packet = json.loads(output.read_text(encoding='utf-8'))
        self.assertEqual(packet['content_hash'],
                         'ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad')
        result = self.engine.apply(self.envelope(packet))
        saved = self.engine.inspect_reference(result['key'])
        self.assertEqual(saved['intake']['hash_basis'], 'source_bytes')
        self.assertEqual(saved['intake']['reading_state'], 'unknown')
        self.assertEqual(saved['node']['redistribution'], 'metadata_only')

    def test_link_only_preparation_is_explicit_and_repeatable(self):
        metadata, output = self.root / 'metadata.json', self.root / 'prepared.json'
        metadata.write_text(json.dumps(self.node), encoding='utf-8')
        run = self.cli('prepare-import', metadata, output, '--metadata-only')
        self.assertEqual(run.returncode, 0, run.stderr)
        packet = json.loads(output.read_text(encoding='utf-8'))
        self.assertEqual(packet['intake']['hash_basis'], 'metadata')
        self.assertEqual(packet['intake']['reading_state'], 'metadata_only')
        first = self.engine.apply(self.envelope(packet))
        # A later retrieval timestamp is not a new source version.
        packet['retrieved_at'] = '2026-10-23T17:00:00+08:00'
        metadata.write_text(json.dumps(packet), encoding='utf-8')
        self.assertEqual(self.cli('prepare-import', metadata, output, '--metadata-only').returncode, 0)
        again = json.loads(output.read_text(encoding='utf-8'))
        self.assertEqual(packet['content_hash'], again['content_hash'])
        self.assertEqual(self.engine.apply(self.envelope(again, 'second'))['key'], first['key'])
        self.assertEqual(self.engine.inspect_reference(first['key'])['status'], 'candidate')

    def test_failed_intake_preserves_state_and_legacy_content(self):
        first = self.engine.apply(self.envelope())
        before = self.engine.audit()
        legacy = self.engine.inspect_reference(first['key'])
        self.assertEqual(legacy['node'], self.node)
        self.assertEqual(legacy['intake']['hash_basis'], 'unknown')
        bad = copy.deepcopy(self.node)
        bad.update(id='private-example', redistribution='private')
        with self.assertRaises(ValidationError):
            self.engine.apply(self.envelope(bad, 'rejected'))
        self.assertEqual(self.engine.audit(), before)
        changed = copy.deepcopy(self.node)
        changed['title'] = 'Changed without version increment'
        with self.assertRaises(Conflict):
            self.engine.apply(self.envelope(changed, 'changed'))
        self.assertEqual(self.engine.inspect_reference(first['key']), legacy)

    def test_metadata_hash_tampering_is_rejected_before_write(self):
        metadata, output = self.root / 'metadata.json', self.root / 'prepared.json'
        metadata.write_text(json.dumps(self.node), encoding='utf-8')
        self.assertEqual(self.cli('prepare-import', metadata, output, '--metadata-only').returncode, 0)
        packet = json.loads(output.read_text(encoding='utf-8'))
        packet['title'] = 'Changed after preparation'
        with self.assertRaises(ValidationError):
            self.engine.apply(self.envelope(packet))
        self.assertEqual(self.engine.audit()['events'], 0)

    def test_invalid_processing_claim_leaves_output_untouched(self):
        metadata, source, output = (self.root / name for name in ('metadata.json', 'source.txt', 'out.json'))
        bad = copy.deepcopy(self.node)
        bad['intake'] = ['invalid processing declaration']
        metadata.write_text(json.dumps(bad), encoding='utf-8')
        source.write_text('synthetic source', encoding='utf-8')
        output.write_text('keep existing output', encoding='utf-8')
        result = self.cli('prepare-import', metadata, source, output)
        self.assertEqual(result.returncode, 2)
        self.assertEqual(json.loads(result.stderr)['error'], 'ValidationError')
        self.assertEqual(output.read_text(encoding='utf-8'), 'keep existing output')

    def test_metadata_preparation_preserves_specific_permission_basis(self):
        node = copy.deepcopy(self.node)
        node.update(namespace='local', redistribution='private')
        node['intake'] = dict(reading_state='unknown', processed_scope='Not yet read',
            hash_basis='metadata', permission_basis='Author email: private archive only; no public distribution')
        metadata, output = self.root / 'metadata.json', self.root / 'out.json'
        metadata.write_text(json.dumps(node), encoding='utf-8')
        result = self.cli('prepare-import', metadata, output, '--metadata-only')
        self.assertEqual(result.returncode, 0, result.stderr)
        prepared = json.loads(output.read_text(encoding='utf-8'))
        saved = self.engine.apply(self.envelope(prepared))
        self.assertEqual(self.engine.inspect_reference(saved['key'])['intake']['permission_basis'],
                         node['intake']['permission_basis'])

    def test_prepare_rejects_undated_athlete_level_without_overwriting_output(self):
        self.node['practice'] = dict(kind='video',reading_scope='00:30',unknowns=[],items=[dict(
            topic='athlete_level',text='Synthetic level',basis='source_statement',locator='00:30',attributed_to='Publisher')])
        metadata, output = self.root/'metadata.json', self.root/'out.json'
        metadata.write_text(json.dumps(self.node),encoding='utf-8')
        output.write_text('keep',encoding='utf-8')
        result = self.cli('prepare-import',metadata,output,'--metadata-only')
        self.assertEqual(result.returncode,2)
        self.assertEqual(output.read_text(encoding='utf-8'),'keep')


if __name__ == '__main__':
    unittest.main()
