"""Synthetic athlete and AI-authored example proposals, NOT coaching defaults.

All dates and athlete responses below are fictional. Source metadata and short
paraphrases are real; no study is claimed to validate this synthetic prescription.
"""
import copy
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from athlete_coach.engine import Engine
from athlete_coach.store import digest

START = "2026-10-26T08:00:00+08:00"
KEYS = ["public:nhs-c25k@1", "public:ioc-load@1"]


def evidence(ident="soul:background"):
    return {"id": ident, "role": "supports", "locator": "declared background / indexed source"}


def decision(ident, refs=None):
    return {"id": ident, "author": "synthetic fixture AI proposal; not a live model evaluation",
        "rationale": "Rebuild consistency using current observations; historical performance does not establish current capacity.",
        "alternatives": [
            {"option": "Short easy run-walk practice with recovery monitoring", "disposition": "adopt",
             "reason": "Provides an adjustable exposure while preserving the long-term continuity goal."},
            {"option": "Elite-style dense hard sessions", "disposition": "reject",
             "reason": "Current tolerance is unverified; overlapping stress and recovery cost are incompatible with re-entry."}],
        "evidence": refs or [evidence()], "uncertainty": ["Individual response is not yet established"],
        "safety_checks": ["Do not proceed through concerning symptoms; current readiness overrides optional stimulus"],
        "coherence": "Separate exposure from progression; observations can revise the hypothesis at a phase review."}


def seed_nodes():
    common = {"version": 1, "namespace": "public", "retrieved_at": "2026-10-22T17:00:00+08:00",
        "license": "Third-party source rights retained; citation metadata and original short paraphrase only",
        "redistribution": "metadata_only", "statement_kind": "ai_extraction"}
    nodes = [
        {**common, "id": "nhs-c25k", "tags": ["source", "protocol"], "layers": ["practice"],
         "title": "NHS Couch to 5K running plan", "authors": ["NHS"], "published": "date not specified on inspected page",
         "url": "https://www.nhs.uk/better-health/get-active/get-running-with-couch-to-5k/couch-to-5k-running-plan/",
         "source_type": "public health beginner running programme", "population": ["beginner adult runners"],
         "locator": "Programme introduction and week-by-week plan",
         "statement": "The beginner programme combines walking and running with rest days between running sessions.",
         "quality": "Traceable institutional practice guidance; not a controlled individual-response experiment",
         "applicability": "A practice component to consider for beginner/re-entry planning; not an elite framework",
         "uncertainty": ["Does not determine this athlete's starting dose or readiness"]},
        {**common, "id": "ioc-load", "tags": ["source", "claim"], "layers": ["mechanisms", "practice"],
         "title": "How much is too much? (Part 1) IOC consensus statement on load in sport and risk of injury",
         "authors": ["Torbjorn Soligard", "Martin Schwellnus", "Juan-Manuel Alonso", "et al."],
         "published": "2016", "url": "https://doi.org/10.1136/bjsports-2016-096581",
         "source_type": "consensus statement", "population": ["sport athletes; much evidence from elite settings"],
         "locator": "Abstract; BJSM 50, pages 1030-1041",
         "statement": "Load management considers training and non-training stress alongside athlete well-being and injury monitoring.",
         "quality": "Expert synthesis; heterogeneous underlying evidence, not a causal individual threshold",
         "applicability": "Supports asking about response and recovery; does not set a universal safe load ratio",
         "uncertainty": ["Transfer from elite settings to a returning recreational runner needs justification",
                         "2016 source requires checking for newer evidence before substantial prescriptions"]}]
    for node in nodes:
        node["content_hash"] = digest({"url": node["url"], "statement": node["statement"]})
    return nodes


def soul():
    return {"athlete_id": "synthetic-runner", "timezone": "Asia/Shanghai",
        "goals": ["Rebuild comfortable running continuity before considering a recreational 5 km goal"],
        "statements": [{"id": "background", "text": "Fictional adult returning after a break; no current performance test",
                        "basis": "user_statement", "source": "synthetic intake", "observed_at": START}],
        "constraints": ["Limited training time; no assumption of current elite capacity"],
        "preferences": ["Enjoys short easy outdoor sessions"],
        "unknowns": ["Current running tolerance", "Response over multiple weeks"]}


def model(state="RE_ENTRY"):
    return {"id": "personal-method", "version": 1, "state": state, "status": "provisional",
        "long_term_goals": soul()["goals"],
        "organization": "Build repeatable easy exposure, observe response, then discuss progression at phase review.",
        "boundaries": ["No performance guarantee or elite periodization inferred from old results"],
        "components": [
            {"id": "exposure", "reference_ids": [KEYS[0]], "stimulus": "Low-demand locomotor exposure",
             "phase_role": "Restore routine and observe tolerance", "compatibility": "Dose can be reduced when monitoring indicates poor recovery",
             "risks": ["Starting dose may exceed current capacity"], "costs": ["Slower immediate performance progression"]},
            {"id": "monitoring", "reference_ids": [KEYS[1]], "stimulus": "No extra training dose; monitors response",
             "phase_role": "Protect continuity", "compatibility": "Modifies execution without replacing the exposure framework",
             "risks": ["Subjective reports can be incomplete"], "costs": ["Daily reporting effort"]}],
        "weights": [
            {"component_id": "exposure", "emphasis": "primary", "rationale": "Continuity is the current goal",
             "evidence": [evidence(), evidence("ref:" + KEYS[0])]},
            {"component_id": "monitoring", "emphasis": "supporting", "rationale": "Response is uncertain and must constrain exposure",
             "evidence": [evidence("ref:" + KEYS[1])]}],
        "policy": {"id": "contextual-priorities", "version": 1, "scope": "Re-entry phase",
                   "dimensions": ["goal fit", "current tolerance", "compatibility", "evidence uncertainty", "recovery cost"],
                   "principles": ["Safety and feasibility cannot be offset by a favorable weight"],
                   "change_reason": "Initial qualitative emphasis; no numeric ranking"},
        "hypotheses": [{"id": "repeatability", "observation_ids": [], "observation": "No observed adaptation yet",
                        "explanation": "Small exposures may be repeatable", "alternatives": ["Tolerance may be lower than expected"],
                        "confidence": "unknown", "verification": "Compare raw session and next-day responses over the phase",
                        "status": "unverified"}],
        "progression": "AI reviews repeated tolerable exposure before proposing more load",
        "deload": "Reduce or cancel execution when recovery is inadequate; do not make up missed work",
        "adjustable": ["Session duration", "Run/walk proportion", "Date within the phase"],
        "protected": ["Continuity goal", "Separation of observed response from adaptation claims"],
        "coherence": "Practice exposure and monitoring serve complementary roles with no duplicate hard stimulus",
        "blind_spots": ["No measured current performance", "Few individual observations"],
        "review_conditions": ["Early review of provisional starting assumptions", "End of phase", "Repeated mismatch", "Significant safety concern"],
        "review_window": {"starts": "2026-10-26", "ends": "2026-10-27"}}


def session(ident="s1", day="2026-10-26"):
    return {"id": ident, "date": day, "title": "Synthetic easy exposure",
        "stimulus": "Easy run-walk tolerance", "phase_role": "Re-establish routine",
        "priority": "supporting", "prescription": "Example only: brief comfortable run-walk, stop if not well tolerated",
        "requirements": ["Review current symptoms and readiness first"],
        "recovery": "Observe next-day response before next session", "constraints": ["No make-up session"]}


def plan():
    return {"id": "phase-one", "version": 1, "phase": "Re-entry observation",
        "starts": "2026-10-26", "ends": "2026-11-01", "goals": ["Observe repeatability"],
        "model_id": "personal-method", "model_version": 1, "reference_versions": KEYS,
        "sessions": [session()]}


def record(ident="r1", kind="training", link=True):
    value = {"id": ident, "provider": "synthetic", "external_id": ident, "occurred_at": START,
        "kind": kind, "basis": "user_statement", "source": "synthetic first-person practice log",
        "summary": "Fictional completed easy run-walk" if kind == "training" else "Fictional poor sleep and fatigue",
        "metrics": {"duration_minutes": 12, "rpe": 2} if kind == "training" else {"sleep_hours": 5},
        "uncertainty": ["Self-report; not device verified"]}
    if link:
        value["planned_session_id"] = "s1"
        value['planned_plan_id'] = 'phase-one'
    return value


def assessment(ident="readiness-1", readiness="limited"):
    return {"id": ident, "readiness": readiness, "observed_at": START,
        "valid_until": "2026-10-27T08:00:00+08:00", "record_ids": ["recovery-1"],
        "goal_implications": "Preserve continuity by lowering today's demand",
        "recovery_implications": "Fatigue makes the originally planned dose less suitable",
        "missing_information": ["Need symptom clarification"] if readiness == "unknown" else [],
        "stop_conditions": ["Stop with concerning symptoms"], "decision": decision("d-" + ident,
            [evidence("record:recovery-1")])}


def adjustment(version=1, action="reduce"):
    replacement = session()
    replacement["prescription"] = "Synthetic reduced session; cancel if recovery does not permit"
    return {"expected_version": version, "session_id": "s1", "assessment_id": "readiness-1", "action": action,
        "original_stimulus": "Easy run-walk tolerance", "goal_effect": "Less exposure today; same long-term direction",
        "recovery_effect": "Lower immediate demand", "follow_up": "Reassess; do not make up the reduced portion",
        "replacement": replacement, "decision": decision("d-adjust", [evidence("record:recovery-1")])}


class Scenario:
    def __init__(self, root):
        self.engine = Engine(root)
        self.counter = 0
        self.at = START

    def call(self, action, payload, request_id=None):
        # Synthetic fixture simulates a fresh host analysis. Real hosts must keep
        # the snapshot they actually read, never refresh it only to bypass a conflict.
        payload = copy.deepcopy(payload)
        if 'decision' in payload and 'input_snapshot' not in payload['decision']:
            from athlete_coach.inputs import dependencies
            records, refs = dependencies(payload)
            snap = self.engine.context(strategic=True)['input_snapshot']
            snap['record_ids'] = sorted(set(snap['record_ids']) | records)
            snap['references'] = [{'key':key,'status':self.engine.inspect_reference(key)['status']} for key in sorted(refs)]
            payload['decision']['input_snapshot'] = snap
        self.counter += 1
        return self.engine.apply({"request_id": request_id or f"demo-{self.counter}",
            "session_id": "synthetic-demo", "at": self.at, "action": action, "payload": payload})

    def setup(self, state="RE_ENTRY"):
        self.call("initialize", {"soul": soul(), "decision": decision("d-init")})
        for i, node in enumerate(seed_nodes()):
            result = self.call("import_reference", {"node": node})
            self.call("review_reference", {"key": result["key"], "disposition": "reviewed",
                "quality": node["quality"], "relevance": "Practice/monitoring context only",
                "provenance_verified": True, "provenance_method": "Publisher/institution page checked; see knowledge/reference.md",
                "conflicts": [], "applicability": node["applicability"], "uncertainty": node["uncertainty"],
                "decision": decision(f"d-ref-{i}", [evidence("ref:" + result["key"])])})
        self.call("link_reference", {"relation": {"id": "practice-monitoring", "origin": KEYS[0], "target": KEYS[1],
            "kind": "compatible-with", "rationale": "Practice can be adjusted in response to recovery monitoring",
            "context": "AI synthesis for re-entry; neither source claims this combined protocol is validated",
            "evidence": [evidence("ref:" + k) for k in KEYS]}, "decision": decision("d-link")})
        self.call("upgrade_reference", {"namespace": "public", "version": 1, "keys": KEYS,
            "deprecated_keys": [], "change_type": "new_evidence", "changelog": "Small metadata-only initial registry",
            "decision": decision("d-release")})
        self.adopt_model({"model": model(state), "decision": decision("d-model")})
        self.call("plan_phase", {"plan": plan(), "decision": decision("d-plan")})
        return self

    def prepare_model_change(self, payload):
        """Synthetic user confirmation for fixtures only; never use as a live approval adapter."""
        old = self.engine.context(strategic=True)['athlete_model']
        ident = 'synthetic-change-'+str(self.counter+1)
        proposal = dict(id=ident,base_model=dict(id=old['id'],version=payload.get('expected_version',old['version'])) if old else None,
            target_model=copy.deepcopy(payload['model']),change_type='parameter_revision' if old else 'initial_creation',
            observation_ids=[],observations=['Synthetic fixture observations'],alternatives=['Keep current state'],
            retained_principles=['Preserve evidence boundaries'],challenged_hypotheses=['Synthetic uncertainty'],
            impact_on_pinned_plan='Keep current plan pinned',risk_tier='safety' if payload.get('trigger')=='safety' else 'normal',
            review_window=payload.get('review_window',old['review_window']) if old else None,
            confirmation_required=True,evidence=copy.deepcopy(payload['decision']['evidence']),unknowns=['Synthetic case only'])
        if proposal['risk_tier']=='safety':
            proposal['safety_reason']='Synthetic safety evidence requires review without waiting; not a clinical judgment'
        creation = copy.deepcopy(payload['decision'])
        creation['id'] += '-p-'+str(self.counter+1)
        saved = self.call('create_model_change',dict(proposal=proposal,decision=creation))
        confirmed = self.call('confirm_model_change',dict(proposal_id=ident,expected_version=1,content_hash=saved['content_hash'],
            presentation=dict(source='synthetic-display:'+ident,at=self.at,text='Synthetic display of exact proposal '+ident),
            response=dict(source='synthetic-user:'+ident,at=self.at,text='Synthetic athlete explicitly confirms '+ident),
            decision=decision('confirm-'+ident)))
        result = dict(proposal_id=ident,expected_version=1,confirmation_id=confirmed['confirmation_id'],
                      expected_model=proposal['base_model'],decision=copy.deepcopy(payload['decision']))
        if 'late_reason' in payload:
            result['late_reason']=payload['late_reason']
        return result

    def adopt_model(self, payload):
        """Run public proposal/confirmation/application commands with declared synthetic consent."""
        return self.call('approve_model_change',self.prepare_model_change(payload))

    def confirm_execution(self, record_ids, outcome='completed'):
        """Synthetic explicit athlete report; never inferred by log_training."""
        current = self.engine.context()['active_plan']
        activity = 'activity-' + record_ids[0]
        refs = [evidence('record:'+r) for r in record_ids]
        linked = self.call('link_execution',dict(activity_id=activity,expected_activity_version=0,
            record_ids=record_ids,plan_id=current['id'],session_id=current['sessions'][0]['id'],
            expected_plan_version=current['version'],decision=decision('d-link-'+activity,refs)))
        return self.call('set_execution_outcome',dict(plan_id=current['id'],session_id=current['sessions'][0]['id'],
            expected_plan_version=linked['plan_version'],outcome=outcome,record_ids=record_ids,
            basis='user_statement',report='Synthetic explicit athlete confirmation: '+outcome,
            decision=decision('d-outcome-'+activity,refs)))

    def finish(self):
        self.call("log_training", {"record": record("recovery-1", "recovery", False)})
        self.call("assess_readiness", assessment())
        self.call("adjust_session", adjustment())
        self.call("log_training", {"record": record()})
        self.confirm_execution(['r1'])
        self.at = "2026-11-02T08:00:00+08:00"
        self.call("review_week", {"week": "2026-W44", "cutoff": self.at,
            "feedback": ["Fictional athlete found reduced exposure manageable"],
            "evaluation": "One completed session does not establish adaptation or future readiness"})
        return self.engine.audit()


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser(description="Run a fictional offline workflow; no network calls")
    parser.add_argument("--workspace", required=True, type=Path)
    args = parser.parse_args()
    scenario = Scenario(args.workspace)
    try:
        result = scenario.setup().finish()
        print(json.dumps({"synthetic": True, "workspace": str(args.workspace.resolve()), **result}, indent=2))
    finally:
        scenario.engine.close()
