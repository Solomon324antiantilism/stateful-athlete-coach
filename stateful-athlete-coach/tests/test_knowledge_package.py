"""Public package boundary; all curation statements are synthetic."""
import json
import copy
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'examples'))
from scenario import seed_nodes, START, decision, evidence, Scenario
from athlete_coach.engine import Engine
from athlete_coach.schema import ValidationError
from athlete_coach.store import Conflict, digest
from athlete_coach.knowledge_package import prepare
from athlete_coach.inputs import StaleInputs


class PackageLifecycleTests(unittest.TestCase):
    def setUp(self):
        (ROOT.parent/'.evaluation').mkdir(exist_ok=True)
        self.temp = tempfile.TemporaryDirectory(dir=ROOT.parent/'.evaluation')
        self.addCleanup(self.temp.cleanup)
        self.path = Path(self.temp.name)/'library'
        self.engine = Engine(self.path)
        self.addCleanup(self.engine.close)
        node = seed_nodes()[0]
        node.update(id='synthetic-public-source', title='Synthetic public source', redistribution='permitted', content_hash='a'*64)
        self.key = 'public:synthetic-public-source@1'
        review = dict(reviewer='synthetic', reviewed_at=START, decision='approved', reading_state='excerpt',
            reading_scope='Synthetic source', permission_basis='Synthetic permission', rationale='Synthetic',
            uncertainty=[], public_content=True)
        self.relation = dict(id='synthetic-edge', origin=self.key, target=self.key, kind='supports',
            rationale='Synthetic', context='Synthetic', evidence=[evidence('ref:'+self.key)])
        self.manifest = dict(id='synthetic-package', version=1, nodes=[dict(node=node,review=review)],
            relations=[dict(relation=self.relation,review=copy.deepcopy(review))])

    def envelope(self, action, payload, request):
        return dict(request_id=request,session_id='test',at=START,action=action,payload=payload)

    def decision(self, ident):
        value = decision(ident,[evidence('ref:'+self.key)])
        value['input_snapshot'] = self.engine.context()['input_snapshot']
        value['input_snapshot']['references'] = [dict(key=self.key,status=self.engine.inspect_reference(self.key)['status'])]
        return value

    def import_package(self):
        return self.engine.apply(self.envelope('import_knowledge_package',{'package':prepare(self.manifest)},'import'))

    def review_node(self):
        self.engine.apply(self.envelope('review_reference',dict(key=self.key,disposition='reviewed',quality='Synthetic',
            relevance='Public',provenance_verified=True,provenance_method='Synthetic checked',conflicts=[],
            applicability='Synthetic scope',uncertainty=[],decision=self.decision('node-review')),'node-review'))

    def relation_review(self, disposition, request='edge-review'):
        return self.envelope('review_knowledge_relation',dict(package_id=self.manifest['id'],package_version=1,
            relation_id=self.relation['id'],disposition=disposition,reason='Synthetic review',
            decision=self.decision(request)),request)

    def test_rejection_is_terminal_and_replayable_without_graph_edge(self):
        self.import_package()
        envelope = self.relation_review('rejected')
        result = self.engine.apply(envelope)
        other = Engine(self.path)
        try:
            self.assertEqual(other.apply(envelope),result)
        finally:
            other.close()
        before = self.engine.audit()
        with self.assertRaises(Conflict):
            self.engine.apply(self.relation_review('accepted','second-review'))
        self.assertEqual(self.engine.audit(),before)
        self.assertEqual(self.engine.inspect_reference(self.key)['relations'],[])
        self.assertEqual(self.engine.inspect_knowledge_package('synthetic-package',1)['relation_proposals'][0]['status'],'rejected')

    def test_stale_candidate_snapshot_cannot_accept_reviewed_endpoint(self):
        self.import_package()
        stale = self.relation_review('accepted')
        self.review_node()
        before = self.engine.audit()
        with self.assertRaises(StaleInputs):
            self.engine.apply(stale)
        self.assertEqual(self.engine.audit(),before)
        self.engine.apply(self.relation_review('accepted','fresh-review'))
        self.assertTrue(self.engine.audit()['ok'])

    def test_candidate_cannot_be_accepted_and_failure_is_atomic(self):
        self.import_package()
        before = self.engine.audit()
        with self.assertRaises((Conflict,ValidationError)):
            self.engine.apply(self.relation_review('accepted'))
        self.assertEqual(self.engine.audit(),before)
        self.assertEqual(self.engine.inspect_knowledge_package('synthetic-package',1)['relation_proposals'][0]['status'],'pending_review')

    def test_import_projection_failure_recovers_on_same_request(self):
        envelope = self.envelope('import_knowledge_package',{'package':prepare(self.manifest)},'import')
        with patch('athlete_coach.store.os.replace',side_effect=OSError('synthetic disk failure')):
            with self.assertRaises(OSError):
                self.engine.apply(envelope)
        self.engine.apply(envelope)
        self.assertEqual(self.engine.audit()['events'],1)
        self.assertEqual(self.engine.inspect_reference(self.key)['status'],'candidate')

    def test_same_package_version_cannot_change_curation(self):
        self.import_package()
        before = self.engine.audit()
        self.manifest['nodes'][0]['review']['rationale'] = 'Changed'
        with self.assertRaises(Conflict):
            self.engine.apply(self.envelope('import_knowledge_package',{'package':prepare(self.manifest)},'changed'))
        self.assertEqual(self.engine.audit(),before)

    def test_standalone_library_can_review_and_release_without_soul(self):
        self.import_package()
        self.review_node()
        accepted = self.relation_review('accepted')
        self.engine.apply(accepted)
        self.assertEqual(self.engine.apply(accepted)['disposition'],'accepted')
        self.engine.apply(self.envelope('upgrade_reference',dict(namespace='public',version=1,keys=[self.key],
            deprecated_keys=[],change_type='new_evidence',changelog='Synthetic standalone release',
            decision=self.decision('release')),'release'))
        self.assertFalse(self.engine.context()['initialized'])
        self.assertEqual(self.engine.inspect_reference(self.key)['status'],'released')
        self.assertTrue(self.engine.audit()['ok'])

    def test_invalid_manifest_boundaries(self):
        for mutation in ('reading','private','permission','endpoint','private-evidence','extra'):
            with self.subTest(mutation=mutation):
                manifest = copy.deepcopy(self.manifest)
                if mutation == 'reading': del manifest['nodes'][0]['review']['reading_state']
                elif mutation == 'private': manifest['nodes'][0]['node']['namespace'] = 'local'
                elif mutation == 'permission': manifest['nodes'][0]['node']['redistribution'] = 'metadata_only'
                elif mutation == 'endpoint': manifest['relations'][0]['relation']['target'] = 'public:absent@1'
                elif mutation == 'private-evidence': manifest['relations'][0]['relation']['evidence'] = [evidence('soul:background')]
                else: manifest['private_decision'] = {'athlete':'private'}
                with self.assertRaises(ValidationError): prepare(manifest)

    def test_import_preserves_initialized_athlete_and_final_report(self):
        scenario = Scenario(Path(self.temp.name)/'athlete')
        try:
            scenario.setup().finish()
            before = scenario.engine.context(strategic=True)
            files = {path:path.read_bytes() for path in (Path(self.temp.name)/'athlete').glob('reports/weekly/*.md')}
            self.assertTrue(files)
            scenario.call('import_knowledge_package',{'package':prepare(self.manifest)})
            after = scenario.engine.context(strategic=True)
            for field in ('soul','data','athlete_model','active_plan'):
                self.assertEqual(after.get(field),before.get(field),field)
            self.assertEqual(after['input_snapshot']['heads'],before['input_snapshot']['heads'])
            for path, content in files.items(): self.assertEqual(path.read_bytes(),content)
            self.assertTrue(scenario.engine.audit()['ok'])
        finally:
            scenario.engine.close()

    def test_offline_public_research_keeps_proposals_pending(self):
        from athlete_coach.research import run
        from test_research import job, bind_fixture
        self.import_package()
        research = job('package-gap')
        research['decision'] = self.decision('research-gap')
        self.engine.apply(self.envelope('research_reference',bind_fixture(self.engine,research,START),'research-gap'))
        def offline(url,budget):
            self.assertNotIn('soul',url)
            raise TimeoutError('Synthetic offline transport')
        self.assertEqual(run(self.engine,'package-gap','test',START,offline)['status'],'failed')
        self.assertEqual(self.engine.inspect_reference(self.key)['status'],'candidate')
        self.assertEqual(self.engine.inspect_knowledge_package('synthetic-package',1)['relation_proposals'][0]['status'],'pending_review')
        self.assertTrue(self.engine.audit()['ok'])

    def test_export_rejects_invalid_metadata_and_explicit_evidence_hashes(self):
        manifest = copy.deepcopy(self.manifest)
        manifest['nodes'][0]['node']['intake'] = dict(reading_state='excerpt',processed_scope='Synthetic',
            hash_basis='metadata',permission_basis='Synthetic permission')
        with self.assertRaises(ValidationError): prepare(manifest)

    def test_export_rejects_invalid_explicit_evidence_hash(self):
        manifest = copy.deepcopy(self.manifest)
        manifest['relations'][0]['relation']['evidence'][0]['binding'] = dict(kind='reference',object_id=self.key,
            version=1,content_hash='0'*64)
        with self.assertRaises(ValidationError): prepare(manifest)

    def test_existing_source_binding_conflict_rolls_back_entire_package(self):
        original = copy.deepcopy(self.manifest['nodes'][0]['node'])
        self.engine.apply(self.envelope('import_reference',{'node':original},'old-source'))
        imported = self.manifest['nodes'][0]['node']
        imported['retrieved_at'] = '2026-10-23T17:00:00+08:00'
        self.relation['evidence'][0]['binding'] = dict(kind='reference',object_id=self.key,version=1,content_hash=digest(imported))
        before = self.engine.audit()
        with self.assertRaises(ValidationError): self.import_package()
        self.assertEqual(self.engine.audit(),before)
        self.assertEqual(self.engine.inspect_reference(self.key)['node'],original)


class KnowledgePackageTests(unittest.TestCase):
    def test_package_cannot_claim_an_existing_relation_identity(self):
        node = seed_nodes()[0]
        node['redistribution'] = 'permitted'
        key = 'public:' + node['id'] + '@1'
        review = dict(reviewer='synthetic', reviewed_at=START, decision='approved', reading_state='excerpt',
            reading_scope='Synthetic', permission_basis='Synthetic permission', rationale='Synthetic',
            uncertainty=[], public_content=True)
        relation = dict(id='shared-edge', origin=key, target=key, kind='supports', rationale='Synthetic',
            context='Synthetic', evidence=[evidence('ref:' + key)])
        manifest = dict(id='first-package', version=1, nodes=[dict(node=node, review=review)],
            relations=[dict(relation=relation, review=review)])
        with tempfile.TemporaryDirectory(dir=ROOT.parent/'.evaluation') as directory:
            engine = Engine(Path(directory)/'library')
            try:
                engine.apply(dict(request_id='first',session_id='test',at=START,action='import_knowledge_package',
                    payload={'package':prepare(manifest)}))
                before = engine.audit()
                manifest['id'] = 'second-package'
                with self.assertRaises(Conflict):
                    engine.apply(dict(request_id='second',session_id='test',at=START,action='import_knowledge_package',
                        payload={'package':prepare(manifest)}))
                self.assertEqual(engine.audit(), before)
            finally:
                engine.close()

    def test_invalid_public_content_and_atomic_import(self):
        node = seed_nodes()[0]
        review = dict(reviewer='synthetic', reviewed_at=START, decision='approved', reading_state='excerpt', reading_scope='Synthetic excerpt',
            permission_basis='Synthetic permission', rationale='Synthetic', uncertainty=[], public_content=True)
        manifest = dict(id='atomic', version=1, nodes=[dict(node=node, review=review)], relations=[])
        with self.assertRaises(ValidationError):
            prepare(manifest)
        node['redistribution'] = 'permitted'
        package = prepare(manifest)
        with tempfile.TemporaryDirectory(dir=ROOT.parent/'.evaluation') as directory:
            engine = Engine(Path(directory)/'library')
            try:
                before = engine.audit()
                tampered = copy.deepcopy(package)
                tampered['manifest']['nodes'][0]['node']['statement'] = 'Tampered'
                with self.assertRaises(ValidationError):
                    engine.apply(dict(request_id='tampered',session_id='test',at=START,action='import_knowledge_package',payload={'package':tampered}))
                self.assertEqual(engine.audit(), before)
                second = copy.deepcopy(node)
                second.update(id='missing-predecessor', version=2, content_hash='1'*64)
                manifest['nodes'].append(dict(node=second, review=review))
                with self.assertRaises(ValidationError):
                    engine.apply(dict(request_id='atomic',session_id='test',at=START,action='import_knowledge_package',payload={'package':prepare(manifest)}))
                self.assertEqual(engine.audit(), before)
                self.assertEqual(engine.search(['Couch']), [])
            finally:
                engine.close()

    def test_export_requires_public_curation_and_preserves_source(self):
        node = seed_nodes()[0]
        node['redistribution'] = 'permitted'
        manifest = dict(id='synthetic-package', version=1, nodes=[dict(node=node,
            review=dict(reviewer='synthetic reviewer', reviewed_at=START, decision='approved',
                reading_state='excerpt', reading_scope='Synthetic located source passage', permission_basis='Synthetic authorized fixture',
                rationale='Synthetic public curation', uncertainty=[], public_content=True))], relations=[])
        key = f"public:{node['id']}@1"
        manifest['relations'] = [dict(relation=dict(id='synthetic-relation', origin=key, target=key,
            kind='supports', rationale='Synthetic graph fixture', context='Synthetic', evidence=[evidence('ref:' + key)]),
            review=copy.deepcopy(manifest['nodes'][0]['review']))]
        with tempfile.TemporaryDirectory(dir=ROOT.parent/'.evaluation') as directory:
            source, output = Path(directory)/'manifest.json', Path(directory)/'package.json'
            source.write_text(json.dumps(manifest), encoding='utf-8')
            result = subprocess.run([sys.executable, '-B', '-X', 'utf8', str(ROOT/'scripts/coach.py'),
                'export-knowledge-package', str(source), str(output)], capture_output=True, text=True)
            self.assertEqual(result.returncode, 0, result.stderr)
            saved = json.loads(output.read_text(encoding='utf-8'))
            self.assertEqual(saved['manifest']['nodes'][0]['node']['statement'], node['statement'])
            self.assertEqual(saved['format'], 'public-knowledge-package-v1')
            self.assertEqual(len(saved['content_hash']), 64)
            engine = Engine(Path(directory)/'library')
            try:
                envelope = dict(request_id='package-import', session_id='test', at=START,
                    action='import_knowledge_package', payload={'package': saved})
                result = engine.apply(envelope)
                self.assertEqual(engine.apply(envelope), result)
                self.assertEqual(engine.inspect_reference(result['node_keys'][0])['status'], 'candidate')
                self.assertFalse(engine.context()['initialized'])
                self.assertEqual(engine.inspect_reference(key)['relations'], [])
                self.assertEqual(engine.inspect_knowledge_package(manifest['id'],1)['relation_proposals'][0]['status'],'pending_review')
                key = result['node_keys'][0]
                d = decision('public-review', [evidence('ref:' + key)])
                d['input_snapshot'] = engine.context()['input_snapshot']
                d['input_snapshot']['references'] = [dict(key=key, status='candidate')]
                review = dict(key=key, disposition='reviewed', quality='Synthetic evidence', relevance='Public',
                    provenance_verified=True, provenance_method='Synthetic source checked', conflicts=[],
                    applicability='General synthetic scope', uncertainty=[], decision=d)
                engine.apply(dict(request_id='review', session_id='test', at=START, action='review_reference', payload=review))
                self.assertEqual(engine.inspect_reference(key)['status'], 'reviewed')
                d2 = decision('relation-review', [evidence('ref:' + key)])
                d2['input_snapshot'] = engine.context()['input_snapshot']
                d2['input_snapshot']['references'] = [dict(key=key, status='reviewed')]
                with self.assertRaises(Conflict):
                    engine.apply(dict(request_id='bypass',session_id='test',at=START,action='link_reference',
                        payload=dict(relation=manifest['relations'][0]['relation'],decision=d2)))
                engine.apply(dict(request_id='relation-review', session_id='test', at=START,
                    action='review_knowledge_relation', payload=dict(package_id=manifest['id'], package_version=1,
                        relation_id='synthetic-relation', disposition='accepted', reason='Target library review', decision=d2)))
                self.assertEqual(len(engine.inspect_reference(key)['relations']), 1)
                self.assertTrue(engine.audit()['ok'])
            finally:
                engine.close()
