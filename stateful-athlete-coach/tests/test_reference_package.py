"""The distributed coach includes its Reference workflow and independent intake."""
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import unittest
import zipfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))
from package_skill import package


class ReferencePackageTests(unittest.TestCase):
    def test_clean_package_routes_to_reference_and_archives_without_an_athlete(self):
        temp_root = ROOT.parent / '.evaluation'
        temp_root.mkdir(exist_ok=True)
        with tempfile.TemporaryDirectory(dir=temp_root) as directory:
            work = Path(directory)
            archive_path = work / 'skill.zip'
            package(archive_path)
            with zipfile.ZipFile(archive_path) as archive:
                archive.extractall(work / 'installed')
            installed = work / 'installed/stateful-athlete-coach'
            entry = installed / 'skills/reference/SKILL.md'
            self.assertTrue(entry.is_file(), 'Packaged Reference entry is missing')
            pending = [installed / 'SKILL.md', entry]
            seen = set()
            while pending:
                document = pending.pop()
                if document in seen:
                    continue
                seen.add(document)
                for link in re.findall(r'\]\(([^)]+)\)', document.read_text(encoding='utf-8')):
                    if '://' in link or link.startswith('#'):
                        continue
                    target = (document.parent / link.split('#')[0]).resolve()
                    self.assertTrue(target.is_relative_to(installed.resolve()), str(target))
                    self.assertTrue(target.is_file(), f'Broken packaged link: {document}: {link}')
                    if target.suffix == '.md':
                        pending.append(target)
            env = dict(os.environ)
            env.pop('PYTHONPATH', None)

            def cli(*args):
                result = subprocess.run([sys.executable, '-B', '-X', 'utf8',
                    str(installed / 'scripts/coach.py'), *map(str, args)],
                    cwd=installed, env=env, capture_output=True, encoding='utf-8')
                self.assertEqual(result.returncode, 0, result.stderr)
                return json.loads(result.stdout)

            node = json.loads((installed / 'knowledge/registry.json').read_text(encoding='utf-8'))['nodes'][0]
            node.update(id='synthetic-packaged-intake', namespace='local',
                        title='Synthetic packaged Reference intake')
            metadata, prepared, envelope = (work / n for n in ('metadata.json', 'prepared.json', 'envelope.json'))
            metadata.write_text(json.dumps(node), encoding='utf-8')
            cli('prepare-import', metadata, prepared, '--metadata-only')
            envelope.write_text(json.dumps(dict(request_id='packaged-intake', session_id='package-test',
                at='2026-10-28T12:00:00+08:00', action='import_reference',
                payload={'node': json.loads(prepared.read_text(encoding='utf-8'))})), encoding='utf-8')
            library = work / 'library'
            first = cli('--workspace', library, 'apply', envelope)
            self.assertEqual(cli('--workspace', library, 'apply', envelope), first)
            self.assertEqual(cli('--workspace', library, 'search', 'Synthetic'),
                [{'key': first['key'], 'status': 'candidate'}])
            saved = cli('--workspace', library, 'reference', first['key'])
            self.assertEqual(saved['intake']['reading_state'], 'metadata_only')
            self.assertFalse(cli('--workspace', library, 'context')['initialized'])
            self.assertEqual(cli('--workspace', library, 'audit')['events'], 1)

            # Exercise the public knowledge round trip using only installed CLI files.
            sys.path.insert(0, str(ROOT / 'examples'))
            from scenario import decision, evidence
            node.update(id='synthetic-public-package',namespace='public',redistribution='permitted',content_hash='b'*64)
            node['practice'] = dict(kind='video',reading_scope='Synthetic fragment only',unknowns=['Athlete level'],
                items=[dict(topic='purpose',text='Synthetic coach explanation',basis='source_statement',
                    locator='00:30',attributed_to='Synthetic coach')],
                segments=[dict(id='work',order=1,execution='observed',repetitions=2,
                    quantities=[dict(metric='distance',value=400,unit='m')],recovery='unknown',
                    basis='observation',locator='00:30–01:00')])
            key = 'public:synthetic-public-package@1'
            review = dict(reviewer='synthetic',reviewed_at='2026-10-28T12:00:00+08:00',decision='approved',
                reading_state='excerpt',reading_scope='Synthetic',permission_basis='Synthetic permission',
                rationale='Synthetic',uncertainty=[],public_content=True)
            manifest = dict(id='installed-package',version=1,nodes=[dict(node=node,review=review)],relations=[dict(
                relation=dict(id='installed-edge',origin=key,target=key,kind='supports',rationale='Synthetic',
                    context='Synthetic',evidence=[evidence('ref:'+key)]),review=review)])
            metadata.write_text(json.dumps(manifest),encoding='utf-8')
            cli('export-knowledge-package',metadata,prepared)
            def apply(action,payload,ident):
                envelope.write_text(json.dumps(dict(request_id=ident,session_id='package-test',
                    at='2026-10-28T12:00:00+08:00',action=action,payload=payload)),encoding='utf-8')
                return cli('--workspace',library,'apply',envelope)
            def proposal(ident):
                d = decision(ident,[evidence('ref:'+key)])
                d['input_snapshot'] = cli('--workspace',library,'context')['input_snapshot']
                d['input_snapshot']['references'] = [dict(key=key,status=cli('--workspace',library,'reference',key)['status'])]
                return d
            apply('import_knowledge_package',{'package':json.loads(prepared.read_text(encoding='utf-8'))},'pack-import')
            self.assertEqual(cli('--workspace',library,'knowledge-package','installed-package','--version','1')['relation_proposals'][0]['status'],'pending_review')
            apply('review_reference',dict(key=key,disposition='reviewed',quality='Synthetic',relevance='Public',
                provenance_verified=True,provenance_method='Synthetic checked',conflicts=[],applicability='Synthetic',
                uncertainty=[],decision=proposal('pack-node')),'pack-node')
            apply('review_knowledge_relation',dict(package_id='installed-package',package_version=1,
                relation_id='installed-edge',disposition='accepted',reason='Synthetic',decision=proposal('pack-edge')),'pack-edge')
            apply('upgrade_reference',dict(namespace='public',version=1,keys=[key],deprecated_keys=[],
                change_type='new_evidence',changelog='Synthetic',decision=proposal('pack-release')),'pack-release')
            self.assertEqual(cli('--workspace',library,'reference',key)['status'],'released')
            self.assertEqual(cli('--workspace',library,'reference',key)['node']['practice'],node['practice'])
            self.assertFalse(cli('--workspace',library,'context')['initialized'])
            self.assertTrue(cli('--workspace',library,'audit')['ok'])
            apply('upsert_research_question',dict(expected_version=0,question=dict(id='installed-gap',
                question='What evidence is still missing?',public_terms=['running','progression'],
                private_context_excluded=True,reference_ids=[key],priority='normal',priority_reason='Synthetic',
                status='open',due_at='2026-10-28T12:00:00+08:00',research_ids=[],reason='Synthetic gap'),
                decision=proposal('gap-decision')),'gap')
            queued = cli('--workspace',library,'research-queue','--question-id','installed-gap')
            self.assertEqual(queued['questions'][0]['question']['version'],1)
            opened = apply('begin_research_round',dict(mode='daily',task_id='installed-review',
                question_ids=['installed-gap']),'round')
            round_id = opened['round_id']
            apply('reserve_research_request',dict(round_id=round_id,question_id='installed-gap',
                operation='page',public_query='running progression',byte_limit=100,token_limit=100),'page')
            apply('complete_research_request',dict(round_id=round_id,reservation_id='page',
                outcome='completed',bytes_used=10,tokens_used=10,source='Synthetic source',
                reading_scope='Synthetic excerpt',result='Synthetic',candidate_keys=[key]),'receipt')
            apply('close_research_round',dict(round_id=round_id,reason='Synthetic completed'),'close')
            self.assertEqual(cli('--workspace',library,'research-round',round_id)['status'],'closed')
            attempts = cli('--workspace',library,'research-queue','--question-id','installed-gap')['questions'][0]['round_attempts']
            self.assertEqual(attempts[0]['request']['receipt']['reading_scope'],'Synthetic excerpt')
            related = cli('--workspace',library,'research-queue','--term','PROGRESS','--reference',key)
            self.assertEqual(related['questions'][0]['question']['id'],'installed-gap')
            self.assertEqual(related['rounds'][0]['id'],round_id)
            self.assertFalse(cli('--workspace',library,'context')['initialized'])
            self.assertTrue(cli('--workspace',library,'audit')['ok'])


if __name__ == '__main__':
    unittest.main()
