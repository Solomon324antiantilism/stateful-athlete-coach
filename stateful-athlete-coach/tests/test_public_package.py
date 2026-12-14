"""Public archive boundary, exercised through the packaging command."""
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
import zipfile

ROOT = Path(__file__).resolve().parents[1]


def synthetic_skill(work):
    skill = work / 'stateful-athlete-coach'
    (skill / 'scripts').mkdir(parents=True)
    shutil.copyfile(ROOT / 'scripts/package_skill.py', skill / 'scripts/package_skill.py')
    names = ['SKILL.md', 'knowledge/r7/daniels-population.json']
    for name in names:
        (skill / name).parent.mkdir(parents=True, exist_ok=True)
        (skill / name).write_bytes(b'{}')
    (skill / 'PUBLIC_FILES.json').write_text(json.dumps({'schema_version': 1, 'files': names}), encoding='utf-8')
    return skill


class PublicPackageTests(unittest.TestCase):
    def test_hard_link_preserves_existing_archive(self):
        for name in ('PUBLIC_FILES.json', 'SKILL.md'):
            with self.subTest(name=name), tempfile.TemporaryDirectory() as directory:
                work = Path(directory)
                skill = synthetic_skill(work)
                (work / 'outside').hardlink_to(skill / name)
                output = work / 'skill.zip'
                output.write_bytes(b'previous')
                result = subprocess.run([sys.executable, '-B', '-X', 'utf8',
                                         str(skill / 'scripts/package_skill.py'), str(output)],
                                        capture_output=True, text=True)
                self.assertNotEqual(result.returncode, 0)
                self.assertEqual(output.read_bytes(), b'previous')

    def test_noncanonical_or_duplicate_manifest_paths_are_rejected(self):
        with tempfile.TemporaryDirectory() as directory:
            work = Path(directory)
            skill = synthetic_skill(work)
            manifest = skill / 'PUBLIC_FILES.json'
            approved = json.loads(manifest.read_text(encoding='utf-8'))
            for entry in ('knowledge/../SKILL.md', './SKILL.md', 'SKILL.md'):
                with self.subTest(entry=entry):
                    manifest.write_text(json.dumps({**approved, 'files': approved['files'] + [entry]}), encoding='utf-8')
                    output = work / 'skill.zip'
                    output.write_bytes(b'previous release')
                    result = subprocess.run([sys.executable, '-B', '-X', 'utf8', str(skill / 'scripts/package_skill.py'), str(output)],
                                            capture_output=True, text=True)
                    self.assertNotEqual(result.returncode, 0)
                    self.assertEqual(output.read_bytes(), b'previous release')

    def test_missing_approved_file_preserves_existing_archive(self):
        with tempfile.TemporaryDirectory() as directory:
            work = Path(directory)
            skill = synthetic_skill(work)
            (skill / 'SKILL.md').unlink()
            output = work / 'skill.zip'
            output.write_bytes(b'previous valid release placeholder')
            result = subprocess.run([sys.executable, '-B', '-X', 'utf8', str(skill / 'scripts/package_skill.py'), str(output)],
                                    capture_output=True, text=True)
            self.assertNotEqual(result.returncode, 0)
            self.assertEqual(output.read_bytes(), b'previous valid release placeholder')

    def test_unlisted_private_note_never_enters_skill_archive(self):
        with tempfile.TemporaryDirectory() as directory:
            work = Path(directory)
            skill = synthetic_skill(work)
            (skill / 'knowledge' / 'private-note.json').write_text(
                '{"note":"SYNTHETIC_PRIVATE_CANARY"}', encoding='utf-8')
            output = work / 'skill.zip'
            result = subprocess.run([sys.executable, '-B', '-X', 'utf8', str(skill / 'scripts/package_skill.py'), str(output)],
                                    capture_output=True, text=True)
            self.assertEqual(result.returncode, 0, result.stderr)
            with zipfile.ZipFile(output) as archive:
                self.assertNotIn('stateful-athlete-coach/knowledge/private-note.json', archive.namelist())
                self.assertIn('stateful-athlete-coach/knowledge/r7/daniels-population.json', archive.namelist())


if __name__ == '__main__':
    unittest.main()
