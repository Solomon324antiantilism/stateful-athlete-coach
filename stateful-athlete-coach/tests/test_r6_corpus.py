"""Exercise the shipped real-source corpus through the standalone library seam."""
import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))
from athlete_coach.engine import Engine
from athlete_coach.schema import ValidationError


class R6CorpusTests(unittest.TestCase):
    def test_sources_import_without_soul_and_remain_candidates_on_retry(self):
        nodes = []
        for name in ('candidates.json', 'expanded-candidates.json', 'additional-candidates.json',
                     'review-01/nodes.json', 'systems/nodes.json'):
            nodes.extend(json.loads((ROOT / 'knowledge/r6' / name).read_text(encoding='utf-8'))['nodes'])
        with tempfile.TemporaryDirectory() as directory:
            engine = Engine(Path(directory) / 'library')
            try:
                for node in nodes:
                    request = dict(request_id='corpus-' + node['id'] + '-v' + str(node['version']), session_id='corpus-validation',
                        at='2026-11-23T00:00:00+08:00', action='import_reference', payload={'node': node})
                    result = engine.apply(request)
                    self.assertEqual(engine.apply(request), result)
                    saved = engine.inspect_reference(result['key'])
                    self.assertEqual(saved['status'], 'candidate')
                    self.assertEqual(saved['node']['content_hash'], node['content_hash'])
                    self.assertEqual(saved['intake'], node['intake'])
                for name in ('Bakken', 'Rubio', 'Painter', 'Lydiard', 'Daniels'):
                    self.assertTrue(engine.search([name]), name)
                self.assertFalse(engine.context()['initialized'])
                self.assertTrue(engine.audit()['ok'])
                before = engine.audit()
                changed = dict(nodes[0], statement='Unsupported replacement claim')
                with self.assertRaises(ValidationError):
                    engine.apply(dict(request_id='tampered-corpus', session_id='corpus-validation',
                        at='2026-11-22T00:00:00+08:00', action='import_reference', payload={'node': changed}))
                self.assertEqual(engine.audit(), before)
            finally:
                engine.close()
