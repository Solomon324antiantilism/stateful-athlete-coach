import copy
import json
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "examples"))
from scenario import (Scenario, START, KEYS, decision, evidence, model, plan, record,
                      assessment, adjustment, seed_nodes)
from athlete_coach.engine import Engine
from athlete_coach.schema import ValidationError, validate
from athlete_coach.store import Conflict, digest
from athlete_coach.research import run


class WorkflowTests(unittest.TestCase):
    def setUp(self):
        sandbox = ROOT.parent / ".evaluation"
        sandbox.mkdir(exist_ok=True)
        self.temp = tempfile.TemporaryDirectory(dir=sandbox)
        self.root = Path(self.temp.name) / "athlete"
        self.s = Scenario(self.root).setup()
        self.e = self.s.engine

    def tearDown(self):
        self.e.close()
        assert Path(self.temp.name).resolve().is_relative_to((ROOT.parent / ".evaluation").resolve())
        self.temp.cleanup()

    def readiness(self, state="limited"):
        self.s.call("log_training", {"record": record("recovery-1", "recovery", False)})
        self.s.call("assess_readiness", assessment(readiness=state))

    def test_end_to_end_immutable_report(self):
        self.assertTrue(self.s.finish()["ok"])
        path = self.root / "reports/weekly/2026-W44.md"
        original = path.read_bytes()
        result = self.s.call("review_week", {"week": "2026-W44", "cutoff": self.s.at,
            "feedback": ["Different wording must not overwrite"], "evaluation": "new text"})
        self.assertTrue(result["duplicate"])
        self.assertEqual(path.read_bytes(), original)
        self.s.call("correct_report", {"report_id": "2026-W44", "correction_id": "correction-1",
            "explanation": "Clarify self-report uncertainty", "verified_record_ids": ["r1"]})
        self.assertEqual(path.read_bytes(), original)
        with self.assertRaises(sqlite3.IntegrityError):
            self.e.db.execute("UPDATE reports SET markdown='changed'")

    def test_foundation_and_reentry_do_not_need_elite_system(self):
        current = self.e.context()["athlete_model"]
        self.assertEqual(current["state"], "RE_ENTRY")
        self.assertEqual(current["status"], "provisional")
        other = Scenario(Path(self.temp.name) / "beginner")
        try:
            other.setup("FOUNDATION")
            self.assertEqual(other.engine.context()["athlete_model"]["state"], "FOUNDATION")
        finally:
            other.engine.close()

    def test_cross_source_composition_and_reasoned_rejection(self):
        current = self.e.store.head("model")
        refs = {key for c in current["components"] for key in c["reference_ids"]}
        self.assertEqual(refs, set(KEYS))
        d = self.e.audit("d-model")["decision"]
        self.assertTrue(any(a["disposition"] == "reject" and a["reason"] for a in d["alternatives"]))
        self.assertEqual(self.e.db.execute("SELECT COUNT(*) FROM relations").fetchone()[0], 1)

    def test_adjustment_preserves_model_and_original(self):
        before = self.e.store.head("model")
        self.readiness()
        result = self.s.call("adjust_session", adjustment())
        after = self.e.store.head("plan")
        self.assertEqual(result["plan_version"], 2)
        self.assertEqual(self.e.store.head("model"), before)
        self.assertEqual(after["sessions"][0]["original"], plan()["sessions"][0])
        self.assertEqual(len(after["sessions"][0]["adjustments"]), 1)
        self.assertTrue((self.root / "decision/plan_changes.jsonl").exists())

    def test_stop_level_cannot_be_scored_away(self):
        self.readiness("stop")
        with self.assertRaises(Conflict):
            self.s.call("adjust_session", adjustment())
        self.s.call("adjust_session", adjustment(action="protect"))
        self.assertEqual(self.e.store.head("plan")["sessions"][0]["status"], "protected")

    def test_unknown_readiness_requires_protection(self):
        self.readiness("unknown")
        with self.assertRaises(Conflict):
            self.s.call("adjust_session", adjustment())
        self.s.call("adjust_session", adjustment(action="postpone"))

    def test_expired_assessment_rejected(self):
        self.readiness()
        self.s.at = "2026-10-28T08:00:00+08:00"
        with self.assertRaises(Conflict):
            self.s.call("adjust_session", adjustment())

    def test_optimistic_version_conflict_and_atomic_rollback(self):
        self.readiness()
        count = self.e.store.event_count()
        with self.assertRaises(Conflict):
            self.s.call("adjust_session", adjustment(version=99))
        self.assertEqual(self.e.store.event_count(), count)
        self.assertIsNone(self.e.store.get("decision", "d-adjust"))

    def test_strategic_weights_need_version_and_review_window(self):
        newer = model()
        newer["version"] = 2
        newer["weights"][1]["emphasis"] = "primary"
        payload = {"expected_version": 1, "model": newer, "trigger": "phase_review",
                   "review_window": {"starts": "2026-10-26", "ends": "2026-10-27"}, "decision": decision("d-review")}
        with self.assertRaises(ValidationError):
            self.s.adopt_model(payload)
        newer["policy"]["version"] = 2
        newer["policy"]["change_reason"] = "Repeated response uncertainty increases monitoring emphasis"
        self.s.adopt_model(payload)
        self.assertEqual(self.e.store.head("model")["version"], 2)
        self.assertEqual(self.e.store.head("plan")["model_version"], 1)
        self.assertEqual(self.e.store.get("model", "personal-method", 1)["version"], 1)

    def test_closed_window_and_safety_override(self):
        newer = model()
        newer["version"] = 2
        p = {"expected_version": 1, "model": newer, "trigger": "major_evidence",
             "review_window": {"starts": "2026-11-01", "ends": "2026-11-02"}, "decision": decision("d-safe")}
        with self.assertRaises(Conflict):
            self.s.adopt_model(p)
        p["trigger"] = "safety"
        p['review_window'] = model()['review_window']
        before_plan = self.e.store.head('plan')
        self.s.adopt_model(p)
        self.assertEqual(self.e.store.head('plan'),before_plan)
        self.readiness('stop')
        self.s.call('adjust_session',adjustment(action='protect'))
        self.assertEqual(self.e.store.head('plan')['sessions'][0]['status'],'protected')

    def test_reference_upgrade_never_changes_personal_state(self):
        before = (self.e.store.head("model"), self.e.store.head("plan"))
        node = seed_nodes()[0]
        node.update(version=2, statement="A new citation clarification", content_hash=digest("new source representation"))
        key = self.s.call("import_reference", {"node": node})["key"]
        self.assertEqual(before, (self.e.store.head("model"), self.e.store.head("plan")))
        self.s.call("review_reference", {"key": key, "disposition": "reviewed", "quality": "metadata only",
            "relevance": "citation correction", "provenance_verified": True, "provenance_method": "Synthetic fixture verification",
            "conflicts": [], "applicability": "unchanged", "uncertainty": [], "decision": decision("d-ref2", [evidence("ref:" + key)])})
        self.s.call("upgrade_reference", {"namespace": "public", "version": 2, "keys": [key, KEYS[1]],
            "deprecated_keys": [KEYS[0]], "change_type": "citation_fix", "changelog": "Correction",
            "decision": decision("d-upgrade")})
        self.assertEqual(before, (self.e.store.head("model"), self.e.store.head("plan")))
        self.assertEqual(self.e.context()["references"][1 if KEYS[0] > KEYS[1] else 0]["status"], "deprecated")

    def test_candidate_cannot_be_used_or_released_without_review(self):
        node = seed_nodes()[0]
        node.update(id="new-practice", content_hash=digest("new"))
        key = self.s.call("import_reference", {"node": node})["key"]
        with self.assertRaises(ValidationError):
            self.s.call("upgrade_reference", {"namespace": "public", "version": 2, "keys": [key],
                "deprecated_keys": [], "change_type": "new_evidence", "changelog": "Unreviewed",
                "decision": decision("d-bad")})

    def test_record_dedup_and_request_idempotency(self):
        envelope = {"request_id": "exact-request", "session_id": "test", "at": START,
                    "action": "log_training", "payload": {"record": record()}}
        first = self.e.apply(envelope)
        count = self.e.store.event_count()
        self.assertEqual(first, self.e.apply(envelope))
        self.assertEqual(count, self.e.store.event_count())
        duplicate = record("other-id")
        duplicate["external_id"] = "r1"
        self.assertTrue(self.s.call("log_training", {"record": duplicate})["duplicate"])
        self.assertEqual(self.e.store.head("data")["record_count"], 1)
        # A record hint no longer mutates plan intent or execution outcome.
        self.assertEqual(self.e.store.head("plan")["version"], 1)
        envelope["payload"]["record"]["summary"] = "Changed"
        with self.assertRaises(Conflict):
            self.e.apply(envelope)

    def test_raw_record_time_provenance_and_future_checks(self):
        bad = record()
        bad["occurred_at"] = "2026-10-26T08:00:00"
        with self.assertRaises(ValidationError):
            self.s.call("log_training", {"record": bad})
        bad["occurred_at"] = "2026-10-27T08:00:00+08:00"
        with self.assertRaises(ValidationError):
            self.s.call("log_training", {"record": bad})
        bad = record()
        del bad["source"]
        with self.assertRaises(ValidationError):
            self.s.call("log_training", {"record": bad})

    def test_reports_excluded_from_decision_inputs(self):
        p = decision("d-contaminated", [evidence("report:2026-W44")])
        newer = model()
        newer["version"] = 2
        with self.assertRaises(ValidationError):
            self.s.adopt_model({"expected_version": 1, "model": newer, "trigger": "phase_review",
                "review_window": {"starts": "2026-10-26", "ends": "2026-10-27"}, "decision": p})
        bad = record("discussion", "verified_fact", False)
        bad.update(source="report:2026-W44", basis="independently_verified")
        with self.assertRaises(ValidationError):
            self.s.call("log_training", {"record": bad})
        bad["source"] = "new direct athlete verification"
        bad["verification"] = {"method": "Confirmed against original observation", "source": "athlete direct clarification", "verified_by": "test AI"}
        self.s.call("log_training", {"record": bad})
        self.assertEqual(self.e.store.head("data")["record_count"], 1)

    def test_context_cost_does_not_read_reports_or_raw_history(self):
        queries = []
        self.e.db.set_trace_callback(queries.append)
        before = self.e.context()
        self.e.db.set_trace_callback(None)
        self.assertFalse(any("FROM reports" in q or "FROM events" in q and "MAX(seq)" not in q for q in queries))
        self.assertNotIn("reports", before)
        # Unrelated historical records do not change the number of SQL reads.
        for i in range(20):
            self.s.call("log_training", {"record": record("history-" + str(i), link=False)})
        queries2 = []
        self.e.db.set_trace_callback(queries2.append)
        after = self.e.context()
        self.e.db.set_trace_callback(None)
        self.assertEqual(len(queries), len(queries2))
        self.assertEqual(len(after["data"]["latest_records"]), 12)

    def test_projection_drift_detected_and_repairable(self):
        path = self.root / "active_plan.md"
        original = path.read_bytes()
        path.write_text("unaudited change", encoding="utf-8")
        with self.assertRaises(Conflict):
            self.e.context()
        self.e.repair()
        self.assertEqual(path.read_bytes(), original)

    def test_commit_survives_projection_crash_and_retry(self):
        envelope = {"request_id": "crash", "session_id": "test", "at": START,
                    "action": "log_training", "payload": {"record": record()}}
        with patch.object(self.e.store, "project", side_effect=OSError("simulated disk failure")):
            with self.assertRaises(OSError):
                self.e.apply(envelope)
        with self.assertRaises(Conflict):
            self.e.context()
        self.e.apply(envelope)
        self.assertEqual(self.e.context()["data"]["record_count"], 1)
        self.assertTrue(self.e.audit()["ok"])

    def test_final_report_tampering_not_silently_repaired(self):
        self.s.finish()
        path = self.root / "reports/weekly/2026-W44.md"
        path.write_text("tampered", encoding="utf-8")
        with self.assertRaises(Conflict):
            self.e.audit()
        with self.assertRaises(Conflict):
            self.e.repair()

    def test_schema_rejects_unknown_fields_nan_and_invalid_intervals(self):
        bad = record()
        bad["metrics"]["rpe"] = float("nan")
        with self.assertRaises(ValidationError):
            validate(bad, "record")
        bad = record()
        bad["report_input"] = "wrong"
        with self.assertRaises(ValidationError):
            validate(bad, "record")

    def test_no_unreviewed_plan_regeneration(self):
        p = plan()
        with self.assertRaises(Conflict):
            self.s.call("plan_phase", {"plan": p, "expected_version": 1, "decision": decision("d-replan")})


if __name__ == "__main__":
    unittest.main()
