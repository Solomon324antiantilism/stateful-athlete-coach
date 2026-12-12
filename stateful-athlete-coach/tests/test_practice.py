"""Practice evidence uses Reference interfaces, never athlete execution."""
import copy
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT/'scripts'))
sys.path.insert(0, str(ROOT/'examples'))
from scenario import seed_nodes, START
from athlete_coach.engine import Engine
from athlete_coach.schema import ValidationError
from athlete_coach.store import Conflict
from athlete_coach.knowledge_package import prepare


def practice():
    return dict(kind='video', reading_scope='00:30–01:00 only', unknowns=['Remaining repetitions'],
        items=[dict(topic='athlete_level', text='Synthetic 1500m result', basis='source_statement',
            locator='Caption 00:32', attributed_to='Synthetic publisher', as_of='2026-01-01')],
        segments=[dict(id='work', order=1, execution='observed', repetitions=2,
            quantities=[dict(metric='distance', value=400, unit='m')],
            recovery='unknown', basis='observation', locator='00:30–01:00')])


class PracticeTests(unittest.TestCase):
    def setUp(self):
        (ROOT.parent/'.evaluation').mkdir(exist_ok=True)
        self.temp = tempfile.TemporaryDirectory(dir=ROOT.parent/'.evaluation')
        self.addCleanup(self.temp.cleanup)
        self.engine = Engine(Path(self.temp.name)/'library')
        self.addCleanup(self.engine.close)
        self.node = seed_nodes()[0]
        self.node['practice'] = practice()

    def put(self, node=None, request='import'):
        return self.engine.apply(dict(request_id=request,session_id='test',at=START,
            action='import_reference',payload={'node':node or self.node}))

    def test_structured_observation_roundtrip_does_not_create_execution(self):
        result = self.put()
        self.assertEqual(self.engine.inspect_reference(result['key'])['node']['practice'],practice())
        self.assertFalse(self.engine.context()['initialized'])
        self.assertEqual(self.engine.audit()['events'],1)

    def test_bad_units_duplicate_segments_and_missing_level_date_are_atomic(self):
        for case in ('unit','duplicate','date'):
            with self.subTest(case=case):
                node = copy.deepcopy(self.node)
                if case == 'unit': node['practice']['segments'][0]['quantities'][0]['unit'] = 'seconds'
                elif case == 'duplicate': node['practice']['segments'] *= 2
                else: del node['practice']['items'][0]['as_of']
                with self.assertRaises(ValidationError): self.put(node,case)
                self.assertEqual(self.engine.audit()['events'],0)

    def test_duplicate_source_cannot_silently_discard_practice(self):
        old = copy.deepcopy(self.node)
        del old['practice']
        self.put(old)
        self.node['id'] = 'another-extraction'
        with self.assertRaises(Conflict): self.put(request='different-practice')
        self.assertEqual(self.engine.audit()['events'],1)

    def test_repost_retains_exact_source_identity_without_independence_claim(self):
        original = self.put()['key']
        repost = copy.deepcopy(self.node)
        repost.update(id='repost',content_hash='c'*64)
        repost['source_links'] = [dict(key=original,relationship='repost_of',locator='Original video credit')]
        result = self.put(repost,'repost')
        saved = self.engine.inspect_reference(result['key'])
        self.assertEqual(saved['node']['source_links'],repost['source_links'])
        self.assertEqual(saved['status'],'candidate')
        missing = copy.deepcopy(repost)
        missing.update(id='missing',content_hash='d'*64)
        missing['source_links'][0]['key'] = 'public:absent@1'
        with self.assertRaises(ValidationError): self.put(missing,'missing')
        self.assertEqual(self.engine.audit()['events'],2)

    def test_package_resolves_lineage_independent_of_node_order(self):
        original = copy.deepcopy(self.node)
        original['redistribution'] = 'permitted'
        repost = copy.deepcopy(original)
        repost.update(id='repost',content_hash='e'*64)
        repost['source_links'] = [dict(key='public:nhs-c25k@1',relationship='repost_of',locator='Credit')]
        review = dict(reviewer='synthetic',reviewed_at=START,decision='approved',reading_state='excerpt',
            reading_scope='Synthetic fragment',permission_basis='Synthetic',rationale='Synthetic',
            uncertainty=[],public_content=True)
        manifest = dict(id='practice-package',version=1,nodes=[dict(node=n,review=review) for n in (repost,original)],relations=[])
        packet = prepare(manifest)
        self.engine.apply(dict(request_id='package',session_id='test',at=START,
            action='import_knowledge_package',payload={'package':packet}))
        self.assertEqual(self.engine.inspect_reference('public:repost@1')['node']['practice'],practice())
        self.assertEqual(self.engine.inspect_knowledge_package('practice-package',1)['package'],packet)
        self.assertTrue(self.engine.audit()['ok'])

    def test_package_rejects_missing_or_cyclic_lineage_and_invalid_practice(self):
        review = dict(reviewer='synthetic',reviewed_at=START,decision='approved',reading_state='excerpt',
            reading_scope='Synthetic',permission_basis='Synthetic',rationale='Synthetic',uncertainty=[],public_content=True)
        for case in ('cycle','missing','unit'):
            with self.subTest(case=case):
                node = copy.deepcopy(self.node)
                node['redistribution'] = 'permitted'
                if case == 'unit': node['practice']['segments'][0]['quantities'][0]['unit'] = 'bpm'
                else: node['source_links'] = [dict(key='public:nhs-c25k@1' if case=='cycle' else 'local:secret@1',
                    relationship='derived_from',locator='Synthetic')]
                with self.assertRaises(ValidationError):
                    prepare(dict(id='bad',version=1,nodes=[dict(node=node,review=review)],relations=[]))
                self.assertEqual(self.engine.audit()['events'],0)

    def test_new_practice_version_preserves_old_content_and_unknown_date(self):
        first = self.put()['key']
        newer = copy.deepcopy(self.node)
        newer['version'] = 2
        newer['practice']['items'][0]['as_of'] = 'unknown'
        newer['practice']['unknowns'].append('Performance date')
        second = self.put(newer,'v2')['key']
        self.assertEqual(self.engine.inspect_reference(first)['node']['practice']['items'][0]['as_of'],'2026-01-01')
        self.assertEqual(self.engine.inspect_reference(second)['node']['practice']['items'][0]['as_of'],'unknown')
        self.assertTrue(self.engine.audit()['ok'])

