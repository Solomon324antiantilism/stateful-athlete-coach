import copy
import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "examples"))
from test_workflows import WorkflowTests
from scenario import START, decision, seed_nodes, model
from athlete_coach.research import run
from athlete_coach.store import Conflict
from athlete_coach.schema import ValidationError
from coach import export_registry


def job(ident="research-1"):
    return {"id": ident, "trigger": "coverage_gap", "question": "What evidence addresses beginner running load progression?",
        "query": "beginner running progression", "public_terms": ["beginner", "running", "progression"],
        "private_context_excluded": True, "from_date": "2020-01-01", "to_date": "2026-10-22",
        "source_scope": ["crossref"], "local_terms": ["beginner"], "max_requests": 1,
        "max_results": 2, "max_bytes": 100000, "token_budget": 100000,
        "stop_condition": "Stop after one bounded page; review candidate citations before expanding",
        "decision": decision("d-" + ident)}


def bind_fixture(engine, request, at):
    """Prepare a bounded synthetic investigation with the fixture's existing evidence."""
    ident = request['id']
    def write(action,payload):
        return engine.apply(dict(action=action,payload=payload,request_id=action+'-'+ident,
            at=at,session_id='fixture'))
    proposal = copy.deepcopy(request['decision'])
    proposal['id'] = 'gap-'+ident
    proposal.setdefault('input_snapshot',engine.context()['input_snapshot'])
    write('upsert_research_question',dict(expected_version=0,decision=proposal,question=dict(
        id=ident,question=request['question'],public_terms=request['public_terms'],private_context_excluded=True,
        reference_ids=[],priority='normal',priority_reason='Synthetic',status='open',due_at=at,
        research_ids=[],reason='Synthetic')))
    result = write('begin_research_round',dict(mode='daily',task_id=ident,question_ids=[ident]))
    request.update(round_binding=dict(round_id=result['round_id'],question_id=ident),token_budget=10000)
    return request


class ResearchTests(WorkflowTests):
    def test_research_deduplicates_retrievals_and_versions_changed_metadata(self):
        def fetch_title(title):
            return lambda url, budget: json.dumps({"message": {"items": [{"DOI": "10.0000/repeat", "title": [title]}]}}).encode()
        for i, title in enumerate(("Synthetic title", "Synthetic title", "Corrected synthetic title")):
            self.s.at = f"2026-10-26T{8+i:02d}:00:00+08:00"
            ident = f"repeat-{i}"
            self.s.call("research_reference", bind_fixture(self.e,job(ident),self.s.at))
            self.assertEqual(run(self.e, ident, "test", self.s.at, fetch_title(title))["status"], "completed")
        versions = [r[0] for r in self.e.db.execute("SELECT version FROM references_store WHERE id LIKE 'doi-%' ORDER BY version")]
        self.assertEqual(versions, [1, 2])

    # Inherit setup only; unittest otherwise reruns all inherited test methods.
    def test_network_mock_is_bounded_and_only_creates_candidates(self):
        prepared = self.s.call("research_reference", bind_fixture(self.e,job(),START))
        self.assertTrue(prepared["local_results"])
        before = (self.e.store.head("model"), self.e.store.head("plan"))
        calls = []
        def fetch(url, budget):
            calls.append((url, budget))
            self.assertNotIn("synthetic-runner", url)
            self.assertNotIn("soul", url)
            return json.dumps({"message": {"items": [
                {"DOI": "10.0000/synthetic", "title": ["Synthetic research transport fixture"],
                 "author": [{"family": "Fixture"}], "published": {"date-parts": [[2025]]}}
            ]}}).encode()
        result = run(self.e, "research-1", "synthetic-research", START, fetch)
        self.assertEqual(result["status"], "completed")
        self.assertEqual(len(calls), 1)
        status = self.e.db.execute("SELECT status FROM reference_status WHERE key LIKE '%doi-%'").fetchone()[0]
        self.assertEqual(status, "candidate")
        self.assertEqual(before, (self.e.store.head("model"), self.e.store.head("plan")))
        with self.assertRaises(Conflict):
            run(self.e, "research-1", "synthetic-research", START, fetch)
        self.assertEqual(len(calls), 1)

    def test_transport_failure_is_logged_without_retry(self):
        self.s.call("research_reference", bind_fixture(self.e,job(),START))
        def fail(url, budget):
            raise TimeoutError("synthetic timeout")
        self.assertEqual(run(self.e, "research-1", "synthetic-research", START, fail)["status"], "failed")
        saved = self.e.store.get("research_result", "research-1")
        self.assertEqual(saved["requests_used"], 1)
        self.assertIn("TimeoutError", saved["log"][-1])

    def test_response_budget_stops_import(self):
        self.s.call("research_reference", bind_fixture(self.e,job(),START))
        def huge(url, budget):
            return b"x" * (budget + 1)
        result = run(self.e, "research-1", "synthetic-research", START, huge)
        self.assertEqual(result["status"], "budget_exhausted")
        self.assertEqual(self.e.db.execute("SELECT COUNT(*) FROM references_store").fetchone()[0], 2)

    def test_private_query_mismatch_and_missing_attestation(self):
        p = job()
        p["query"] += " athlete@example.com"
        with self.assertRaises(ValidationError):
            self.s.call("research_reference", p)
        p = job()
        p["private_context_excluded"] = False
        with self.assertRaises(ValidationError):
            self.s.call("research_reference", p)

    def test_local_namespace_cannot_be_published_as_public(self):
        node = seed_nodes()[0]
        node.update(namespace="local", redistribution="private")
        key = self.s.call("import_reference", {"node": node})["key"]
        output = Path(self.temp.name) / "public.json"
        export_registry(self.e, output)
        body = output.read_text(encoding="utf-8")
        self.assertNotIn("synthetic-runner", body)
        self.assertNotIn("soul", body)
        self.assertNotIn(key, body)
        self.assertNotIn("decision", body)
        self.assertEqual(len(json.loads(body)["nodes"]), 2)

    def test_disallowed_excerpt_and_source_uri(self):
        node = seed_nodes()[0]
        node["excerpt"] = "Cannot distribute full source by default"
        with self.assertRaises(ValidationError):
            self.s.call("import_reference", {"node": node})
        del node["excerpt"]
        node["url"] = "file:///private/local.pdf"
        with self.assertRaises(ValidationError):
            self.s.call("import_reference", {"node": node})


# Avoid counting inherited workflow tests twice while retaining common setup.
for _name in list(WorkflowTests.__dict__):
    if _name.startswith("test_") and _name not in ResearchTests.__dict__:
        setattr(ResearchTests, _name, None)
del WorkflowTests

if __name__ == "__main__":
    unittest.main()
