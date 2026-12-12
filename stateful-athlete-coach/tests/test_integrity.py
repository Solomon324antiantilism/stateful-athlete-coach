import concurrent.futures
import copy
import json
import subprocess
import sys
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "examples"))
from test_workflows import WorkflowTests
from scenario import START, decision, model, plan, record
from athlete_coach.engine import Engine, PAYLOADS
from athlete_coach.schema import SCHEMA, ValidationError
from athlete_coach.store import Conflict
from package_skill import package


class IntegrityTests(WorkflowTests):
    def test_overdue_review_is_explicit_without_reopening_earlier_window(self):
        self.s.at = "2026-10-28T08:00:00+08:00"
        newer = model()
        newer["version"] = 2
        p = {"expected_version": 1, "model": newer, "trigger": "phase_review",
             "review_window": model()["review_window"], "decision": decision("d-overdue")}
        with self.assertRaises(Conflict):
            self.s.adopt_model(p)
        p["late_reason"] = "Athlete returned after the scheduled review day; reviewing the original question now"
        self.s.adopt_model(p)
        self.assertEqual(self.e.store.head("model")["version"], 2)

    def test_reference_safety_alert_visible_without_changing_model(self):
        before = self.e.store.head("model")
        self.s.call("upgrade_reference", {"namespace": "public", "version": 2,
            "keys": ["public:nhs-c25k@1", "public:ioc-load@1"], "deprecated_keys": [],
            "change_type": "safety", "changelog": "Synthetic safety review signal", "decision": decision("d-alert")})
        self.assertEqual(self.e.store.head("model"), before)
        self.assertEqual(len(self.e.context()["reference_alerts"]), 1)

    def test_chat_cannot_invent_a_new_strategic_window(self):
        newer = model()
        newer["version"] = 2
        with self.assertRaises(Conflict):
            self.s.adopt_model({"expected_version": 1, "model": newer, "trigger": "phase_review",
                "review_window": {"starts": "2026-10-26", "ends": "2026-10-28"}, "decision": decision("d-drift")})
        self.assertEqual(self.e.store.head("model")["version"], 1)

    def test_new_observation_invalidates_existing_readiness(self):
        self.readiness()
        self.s.call("log_training", {"record": record("later-observation", "recovery", False)})
        from scenario import adjustment
        with self.assertRaises(Conflict):
            self.s.call("adjust_session", adjustment())

    def test_capacity_summary_is_evidenced_and_independent_of_model(self):
        self.s.call("log_training", {"record": record()})
        before = self.e.store.head("model")
        self.s.call("update_data", {"expected_version": 2, "ability": "One short easy session was reported; sustained capacity unknown",
            "observations": ["12 self-reported minutes, RPE 2"], "interpretations": ["Single exposure tolerated"],
            "unknowns": ["Repeatability", "Current performance"], "record_ids": ["r1"], "decision": decision("d-data")})
        self.assertEqual(self.e.store.head("model"), before)
        self.assertEqual(self.e.store.head("data")["capacity_assessment"]["record_ids"], ["r1"])

    def test_targeted_reference_and_raw_record_queries(self):
        self.s.call("log_training", {"record": record()})
        item = self.e.inspect_reference("public:nhs-c25k@1")
        self.assertEqual(item["status"], "released")
        self.assertEqual(len(item["relations"]), 1)
        found = self.e.record_history("2026-10-26", "2026-10-26")
        self.assertEqual(found["records"][0]["id"], "r1")
        self.assertFalse(found["truncated"])

    def test_platform_identifiers_do_not_break_projection(self):
        self.s.call("log_training", {"record": record("device:CON", link=False)})
        self.s.call("log_training", {"record": record("NUL", link=False)})
        self.s.call("log_training", {"record": record("trailing.", link=False)})
        self.assertTrue((self.root / "records/device%3ACON.json").exists())
        self.assertTrue((self.root / "records/_NUL.json").exists())
        self.assertTrue((self.root / "records/trailing%2E.json").exists())
        self.assertTrue(self.e.audit()["ok"])

    def test_daily_context_uses_pinned_model_after_strategic_update(self):
        newer = model()
        newer.update(version=2, organization="A changed strategic organization for the next phase")
        self.s.adopt_model({"expected_version": 1, "model": newer, "trigger": "phase_review",
            "review_window": {"starts": "2026-10-26", "ends": "2026-10-27"}, "decision": decision("d-new-model")})
        self.assertEqual(self.e.context()["athlete_model"]["version"], 1)
        self.assertEqual(self.e.context()["latest_model"]["version"], 2)
        self.assertEqual(self.e.context(strategic=True)["athlete_model"]["version"], 2)

    def test_manifest_remains_bounded_as_events_grow(self):
        size_before = (self.root / "state-index.json").stat().st_size
        for i in range(25):
            self.s.call("log_training", {"record": record("bounded-" + str(i), link=False)})
        size_after = (self.root / "state-index.json").stat().st_size
        self.assertLess(size_after - size_before, 30)
        self.assertEqual(len(self.e.store.manifest()["files"]), 4)

    def test_atomic_rollback_when_record_links_missing_session(self):
        bad = record()
        bad["planned_session_id"] = "missing"
        before = self.e.store.head("data")
        with self.assertRaises(ValidationError):
            self.s.call("log_training", {"record": bad})
        self.assertEqual(self.e.store.head("data"), before)
        self.assertEqual(self.e.db.execute("SELECT COUNT(*) FROM records").fetchone()[0], 0)

    def test_two_connections_replaying_same_request_commit_once(self):
        envelope = {"request_id": "parallel", "session_id": "test", "at": START,
                    "action": "log_training", "payload": {"record": record()}}
        def invoke():
            engine = Engine(self.root)
            try:
                return engine.apply(envelope)
            finally:
                engine.close()
        with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(lambda _: invoke(), range(2)))
        self.assertEqual(results[0], results[1])
        self.assertEqual(self.e.store.head("data")["record_count"], 1)
        self.assertEqual(self.e.db.execute("SELECT COUNT(*) FROM events WHERE request_id='parallel'").fetchone()[0], 1)

    def test_partial_log_tail_recovers_without_duplicate_complete_events(self):
        envelope = {"request_id": "partial", "session_id": "test", "at": START,
                    "action": "log_training", "payload": {"record": record()}}
        with patch.object(self.e.store, "project", side_effect=OSError("crash")):
            with self.assertRaises(OSError):
                self.e.apply(envelope)
        path = self.root / "decision/plan_changes.jsonl"
        with path.open("ab") as stream:
            stream.write(b'{"seq":')
        self.e.apply(envelope)
        self.assertTrue(path.with_suffix(".partial-recovery.txt").exists())
        self.assertTrue(self.e.audit()["ok"])

    def test_schema_export_matches_runtime(self):
        exported = json.loads((ROOT / "schemas/domain.schema.json").read_text(encoding="utf-8"))
        expected = {**SCHEMA, "$defs": {**SCHEMA["$defs"], **{"command_" + k: v for k, v in PAYLOADS.items()}}}
        self.assertEqual(exported, expected)

    def test_package_contains_only_public_artifacts_and_executes(self):
        output = Path(self.temp.name) / "skill.zip"
        info = package(output)
        self.assertGreater(info["files"], 15)
        with zipfile.ZipFile(output) as archive:
            names = archive.namelist()
            self.assertTrue(all(n.startswith("stateful-athlete-coach/") for n in names))
            self.assertFalse(any("sqlite" in n or ".evaluation" in n or "CODEX_TRAINING" in n or "__pycache__" in n for n in names))
            extracted = Path(self.temp.name) / "installed"
            archive.extractall(extracted)
        result = subprocess.run([sys.executable, "-X", "utf8", str(extracted / "stateful-athlete-coach/examples/scenario.py"),
                                 "--workspace", str(Path(self.temp.name) / "installed-athlete")],
                                capture_output=True, text=True, encoding="utf-8")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue(json.loads(result.stdout)["ok"])

    def test_cli_rejects_invalid_action_and_emits_json(self):
        packet = Path(self.temp.name) / "bad.json"
        packet.write_text(json.dumps({"request_id": "bad", "session_id": "test", "at": START,
                                      "action": "invent_model", "payload": {}}), encoding="utf-8")
        result = subprocess.run([sys.executable, "-X", "utf8", str(ROOT / "scripts/coach.py"),
                                 "--workspace", str(self.root), "apply", str(packet)], capture_output=True,
                                text=True, encoding="utf-8")
        self.assertEqual(result.returncode, 2)
        self.assertEqual(json.loads(result.stderr)["error"], "ValidationError")

    def test_report_does_not_include_late_observations(self):
        self.s.call("log_training", {"record": record()})
        self.s.at = "2026-11-03T08:00:00+08:00"
        self.s.call("log_training", {"record": record("late", link=False)})
        self.s.call("review_week", {"week": "2026-W44", "cutoff": "2026-11-02T08:00:00+08:00",
            "feedback": [], "evaluation": "Historical cutoff"})
        body = json.loads(self.e.db.execute("SELECT body FROM reports WHERE id='2026-W44'").fetchone()[0])
        self.assertEqual(body["record_ids"], ["r1"])
        self.assertEqual(body["data"]["record_count"], 1)

    def test_completed_cycle_keeps_previous_model_pin(self):
        self.s.call("log_training", {"record": record()})
        self.s.confirm_execution(['r1'])
        newer = model()
        newer["version"] = 2
        self.s.adopt_model({"expected_version": 1, "model": newer, "trigger": "phase_review",
            "review_window": {"starts": "2026-10-26", "ends": "2026-10-27"}, "decision": decision("d-next-model")})
        next_plan = plan()
        next_plan.update(id="phase-two", model_version=2, starts="2026-11-02", ends="2026-11-08")
        next_plan["sessions"][0].update(id="s2", date="2026-11-02")
        self.s.call("plan_phase", {"expected_version": 3, "plan": next_plan, "decision": decision("d-next-plan")})
        self.assertEqual(self.e.store.head("plan")["model_version"], 2)
        self.assertEqual(self.e.store.get("plan", "phase-one", 3)["model_version"], 1)


for _name in list(WorkflowTests.__dict__):
    if _name.startswith("test_") and _name not in IntegrityTests.__dict__:
        setattr(IntegrityTests, _name, None)
del WorkflowTests

if __name__ == "__main__":
    unittest.main()
