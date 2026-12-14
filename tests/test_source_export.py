"""History-free source export through its public command."""
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
import zipfile

ROOT = Path(__file__).resolve().parents[1]


class SourceExportTests(unittest.TestCase):
    def test_export_has_exact_public_files_and_rebuilds_skill(self):
        with tempfile.TemporaryDirectory() as directory:
            work = Path(directory)
            output = work / 'source.zip'
            result = subprocess.run([sys.executable, '-B', '-X', 'utf8',
                str(ROOT / 'scripts/export_source.py'), str(output)], capture_output=True, encoding='utf-8')
            self.assertEqual(result.returncode, 0, result.stderr)
            with zipfile.ZipFile(output) as archive:
                names = archive.namelist()
                expected = json.loads((ROOT / 'PUBLIC_FILES.json').read_text(encoding='utf-8'))['files']
                self.assertEqual(set(names), set(expected) | {'RELEASE_MANIFEST.json', '.gitattributes'})
                self.assertEqual(archive.read('.gitattributes'), b'* -text\n')
                self.assertFalse(any(n.startswith(('.git/', '.scratch/', 'planning/', '.evaluation/')) for n in names))
                self.assertIn('stateful-athlete-coach/knowledge/r6/systems/nodes.json', names)
                self.assertIn('stateful-athlete-coach/knowledge/r7/daniels-population.json', names)
                receipt = json.loads(archive.read('RELEASE_MANIFEST.json'))
                self.assertEqual(receipt['candidate'], '1.0.0')
                self.assertEqual(receipt['runtime_baseline'], '78317ee777407d198ab0ede2583fc169a5afee27')
                self.assertEqual((receipt['p6_status'], receipt['real_pilot_runs']), ('hold', '0/6'))
                for path in ('README.md', 'RELEASE_NOTES.md', 'stateful-athlete-coach/SKILL.md',
                             'stateful-athlete-coach/RELEASE_STATUS.md'):
                    self.assertNotIn(b'1.0.0-experimental.1', archive.read(path), path)
                self.assertIn(b'0/6', archive.read('VALIDATION.md'))
                self.assertIn(b'0/6', archive.read('stateful-athlete-coach/RELEASE_STATUS.md'))
                self.assertIn('stateful-athlete-coach/THIRD_PARTY_NOTICES.md', names)
                self.assertIn('stateful-athlete-coach/THIRD_PARTY_INVENTORY.json', names)
                self.assertEqual(set(receipt['sha256']), set(expected) | {'.gitattributes'})
                for name, digest in receipt['sha256'].items():
                    self.assertEqual(hashlib.sha256(archive.read(name)).hexdigest(), digest, name)
                archive.extractall(work / 'installed')
            rebuilt = subprocess.run([sys.executable, '-B', '-X', 'utf8',
                str(work / 'installed/stateful-athlete-coach/scripts/package_skill.py'), str(work / 'skill.zip')],
                capture_output=True, encoding='utf-8')
            self.assertEqual(rebuilt.returncode, 0, rebuilt.stderr)
            repeated = work / 'source-again.zip'
            repeat = subprocess.run([sys.executable, '-B', '-X', 'utf8',
                str(work / 'installed/scripts/export_source.py'), str(repeated)],
                capture_output=True, encoding='utf-8')
            self.assertEqual(repeat.returncode, 0, repeat.stderr)
            self.assertEqual(output.read_bytes(), repeated.read_bytes())
            demo = subprocess.run([sys.executable, '-B', '-X', 'utf8',
                str(work / 'installed/stateful-athlete-coach/examples/scenario.py'),
                '--workspace', str(work / 'synthetic-athlete')], capture_output=True, encoding='utf-8')
            self.assertEqual(demo.returncode, 0, demo.stderr)
            self.assertTrue(json.loads(demo.stdout)['ok'])


if __name__ == '__main__':
    unittest.main()
