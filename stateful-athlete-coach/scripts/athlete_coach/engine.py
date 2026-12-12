"""Domain workflows. The caller supplies AI reasoning; this module never coaches."""
import copy
import hashlib
import json
import re
import sqlite3
from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from .schema import (DAY, ID, IDS, POS, TEXT, TEXTS, TIME, NUM, ValidationError,
                     arr, enum, obj, ref, timestamp, validate)
from .store import Conflict, Store, digest, dumps, filename_id
from .reference_intake import metadata_digest
from . import research_rounds
from .practice import validate_practice
from .knowledge_package import PACKAGE, prepare as prepare_knowledge_package, ordered_nodes
from .evidence import resolve, audit_evidence
from .inputs import check as check_inputs, snapshot as input_snapshot
from .training_data import validate_observation, selected_values, summarize
from .validity import evaluate as readiness_validity, selected as dependency_values
from .execution import TERMINAL_OUTCOMES, session_view, prepare as prepare_execution
from .model_changes import ACTIONS as MODEL_ACTIONS


PAYLOADS = {
    **MODEL_ACTIONS,
    'create_model_change': obj(dict(proposal=ref('model_change'), decision=ref('decision'))),
    'create_reflection': obj(dict(reflection=ref('reflection'), decision=ref('decision'))),
    'review_reflection': obj(dict(reflection_id=ID, expected_version=POS,
        disposition=enum('deferred','rejected','superseded'), reason=TEXT, decision=ref('decision')),
        due_at=TIME, superseded_by=obj(dict(id=ID, version=POS))),
    **research_rounds.ACTIONS,
    'upsert_research_question': obj(dict(expected_version={'type':'integer','minimum':0},
        question=ref('research_question'),decision=ref('decision'))),
    'import_knowledge_package': obj(dict(package=PACKAGE)),
    'review_knowledge_relation': obj(dict(package_id=ID, package_version=POS, relation_id=ID,
        disposition=enum('accepted','rejected'), reason=TEXT, decision=ref('decision'))),
    "initialize": obj(dict(soul=ref("soul"), decision=ref("decision"))),
    "update_soul": obj(dict(expected_version=POS, soul=ref("soul"), decision=ref("decision")), change_reviews=arr(ref("soul_change_review"))),
    "log_training": obj(dict(record=ref("record"))),
    "select_activity_measurements": obj(dict(activity_id=ID, expected_activity_version=POS,
        expected_version={'type':'integer','minimum':0}, selections=arr(obj(dict(record_id=ID,
        correction_version={'type':'integer','minimum':0}, measurement_ids=arr(ID,1))),1),
        reason=TEXT, decision=ref('decision')), accounting=obj(dict(occurred_at=TIME, reason=TEXT))),
    "correct_record": obj(dict(record_id=ID, expected_version={'type':'integer','minimum':0},
        replacement=ref('record'), reason=TEXT, decision=ref('decision'))),
    'link_execution': obj(dict(activity_id=ID,expected_activity_version={'type':'integer','minimum':0},
        record_ids=arr(ID,1),decision=ref('decision')),plan_id=ID,session_id=ID,expected_plan_version=POS),
    'set_execution_outcome': obj(dict(plan_id=ID,session_id=ID,expected_plan_version=POS,
        outcome=enum('partial','aborted','completed','skipped','unknown'),record_ids=IDS,
        basis=enum('user_statement'),report=TEXT,decision=ref('decision')),correction_reason=TEXT),
    "update_data": obj(dict(expected_version=POS, ability=TEXT,
        observations=arr(TEXT, 1), interpretations=TEXTS, unknowns=TEXTS,
        record_ids=arr(ID, 1), decision=ref("decision"))),
    "assess_readiness": ref("assessment"),
    "build_model": obj(dict(model=ref("model"), decision=ref("decision"))),
    "review_phase": obj(dict(expected_version=POS, model=ref("model"),
        trigger=enum("phase_review", "major_evidence", "safety"),
        review_window=obj(dict(starts=DAY, ends=DAY)), decision=ref("decision")), late_reason=TEXT),
    "plan_phase": obj(dict(plan=ref("plan"), decision=ref("decision")), expected_version=POS),
    "adjust_session": ref("adjustment"),
    "review_week": obj(dict(week={"type": "string", "pattern": r"^\d{4}-W\d{2}$"},
        cutoff=TIME, feedback=TEXTS, evaluation=TEXT)),
    "correct_report": obj(dict(report_id=ID, correction_id=ID, explanation=TEXT,
        verified_record_ids=arr(ID, 1))),
    "import_reference": obj(dict(node=ref("node"))),
    "review_reference": ref("reference_review"),
    "link_reference": obj(dict(relation=ref("relation"), decision=ref("decision"))),
    "upgrade_reference": obj(dict(namespace=enum("public", "local"), version=POS,
        keys=arr(TEXT, 1), deprecated_keys=TEXTS,
        change_type=enum("citation_fix", "new_evidence", "structural", "safety"),
        changelog=TEXT, decision=ref("decision"))),
    "research_reference": ref("research"),
    "start_research": obj(dict(research_id=ID),round_binding=obj(dict(round_id=ID,question_id=ID))),
    "complete_research": obj(dict(research_id=ID, outcome=enum("completed", "failed", "budget_exhausted"),
        requests_used=NUM, bytes_used=NUM, tokens_estimated=NUM,
        candidate_keys=TEXTS, log=arr(TEXT, 1)),round_bytes=research_rounds.COUNT),
}


def zone(name):
    # Windows installations can lack tzdata. Fixed-offset UTC zones work offline;
    # Asia/Shanghai is explicitly supported for modern training dates (1992+).
    if name in ("UTC", "Etc/UTC"):
        return timezone.utc
    if name == "Asia/Shanghai":
        return timezone(timedelta(hours=8), name)
    try:
        return ZoneInfo(name)
    except ZoneInfoNotFoundError as exc:
        raise ValidationError("timezone unavailable; install system tzdata or use UTC") from exc


def unique(items, label):
    if len(items) != len(set(items)):
        raise ValidationError(f"duplicate {label}")


def node_key(node):
    return f"{node['namespace']}:{node['id']}@{node['version']}"


class Engine:
    def __init__(self, root):
        self.store = Store(root)
        self.db = self.store.db

    def close(self):
        self.store.close()

    def apply(self, envelope):
        validate(envelope, "envelope")
        action, p = envelope["action"], copy.deepcopy(envelope["payload"])
        if action not in PAYLOADS:
            raise ValidationError("unknown action: " + action)
        validate(p, PAYLOADS[action])
        self.meta = {key: envelope[key] for key in ("request_id", "session_id", "at")}
        fingerprint = digest(envelope)
        self.db.execute("BEGIN IMMEDIATE")
        try:
            old = self.db.execute("SELECT fingerprint,result FROM requests WHERE id=?",
                                  (envelope["request_id"],)).fetchone()
            if old:
                if old[0] != fingerprint:
                    raise Conflict("request id reused with different content")
                self.db.commit()
                # A retry after projection failure must finish publication.
                self.repair_if_incomplete()
                return json.loads(old[1])
            self.store.check_projection()
            if action not in ("initialize", "import_reference", "import_knowledge_package", 'review_reference',
                    'link_reference', 'upgrade_reference', 'research_reference', 'start_research', 'complete_research',
                    'review_knowledge_relation', 'upsert_research_question') and action not in research_rounds.ACTIONS and not self.store.head("soul"):
                raise Conflict("initialize athlete workspace first")
            latest = self.db.execute("SELECT at FROM events ORDER BY seq DESC LIMIT 1").fetchone()
            if latest and timestamp(envelope["at"]) < timestamp(latest[0]):
                raise ValidationError("event timestamps must be monotonic; observations may be historical")
            if action in ('build_model','review_phase'):
                raise Conflict('direct model writes retired; create a model change proposal, confirm it, then approve_model_change')
            check_inputs(self.store, action, p, envelope['at'])
            if action in MODEL_ACTIONS:
                from .model_changes import apply as apply_model_change
                result = apply_model_change(self,action,p)
            else:
                result = research_rounds.apply(self,action,p) if action in research_rounds.ACTIONS else getattr(self, "_" + action)(p)
            self.store.event(envelope, result)
            self.db.execute("INSERT INTO requests VALUES (?,?,?)",
                            (envelope["request_id"], fingerprint, dumps(result)))
            self.db.commit()
        except Exception:
            self.db.rollback()
            raise
        self.publish()
        return result

    def publish(self):
        # Hold a DB writer lock across all projection files and final marker.
        self.db.execute("BEGIN IMMEDIATE")
        try:
            self.store.project()
            self.db.commit()
        except Exception:
            self.db.rollback()
            raise

    def repair_if_incomplete(self):
        manifest = self.store.manifest()
        if not manifest or manifest["event_seq"] != self.store.event_count():
            self.publish()
        else:
            self.store.check_projection()

    def repair(self):
        # Restores current derived views only; never overwrites FINAL/history files.
        for row in self.db.execute("SELECT name,hash FROM projection_files"):
            path = self.store.root / row[0]
            if not path.exists() or hashlib.sha256(path.read_bytes()).hexdigest() != row[1]:
                raise Conflict("immutable projection modified or missing: " + row[0])
        self.publish()
        self.store.check_projection(full=True)
        return {"repaired": True, "event_seq": self.store.event_count()}

    def _stamp(self, value, version=None):
        result = copy.deepcopy(value)
        result["created_at"] = self.meta["at"]
        result["session_id"] = self.meta["session_id"]
        if version is not None:
            result["version"] = version
        return result

    def _evidence(self, evidence, allow_soul=None, allow_candidate=False):
        for item in evidence:
            resolve(self.store, item, allow_soul, allow_candidate)

    def _decision(self, decision, allow_soul=None, allow_candidate=False):
        validate(decision, "decision")
        if self.store.get("decision", decision["id"]):
            raise Conflict("decision IDs are immutable and unique")
        for item in decision['evidence']:
            item['binding'] = resolve(self.store, item, allow_soul, allow_candidate)['binding']
        decision['evidence_contract'] = 2
        self.store.put("decision", self._stamp(decision, 1), current=False)
        return decision["id"]

    def _create_reflection(self, p):
        from .reflections import create
        return create(self, p)

    def _create_model_change(self, p):
        from .model_changes import create
        return create(self, p)

    def _review_reflection(self, p):
        from .reflections import review
        return review(self, p)

    def _initialize(self, p):
        if self.store.head("soul"):
            raise Conflict("athlete workspace already initialized")
        soul = p["soul"]
        zone(soul["timezone"])
        unique([f["id"] for f in soul["statements"]], "soul fact IDs")
        self._check_facts(soul)
        decision_id = self._decision(p["decision"], allow_soul={**soul, 'version': 1})
        body = self._stamp({**soul, "id": soul["athlete_id"], "decision_id": decision_id}, 1)
        self.store.put("soul", body)
        self.store.put("data", self._stamp({"id": "current", "record_count": 0,
            "latest_records": [], "current_readiness": None,
            "ability": "unknown; no performance inferred from historical bests",
            "record_index": "state.sqlite3:records; records/*.json"}, 1))
        return {"athlete_id": soul["athlete_id"], "soul_version": 1}

    def _check_facts(self, soul):
        unique([c['id'] for c in soul.get('safety_constraints', [])], 'safety constraint IDs')
        for constraint in soul.get('safety_constraints', []):
            if constraint['status'] == 'cleared':
                if not constraint.get('clearance_record_ids') or constraint.get('clearance_basis') != 'athlete_reported_clinician':
                    raise ValidationError('clearance requires athlete-reported clinical evidence')
                for ident in constraint['clearance_record_ids']:
                    row = self.db.execute('SELECT body FROM records WHERE id=?', (ident,)).fetchone()
                    rec = json.loads(row[0]) if row else {}
                    if rec.get('kind') != 'verified_fact' or rec.get('basis') != 'independently_verified' or not rec.get('verification'):
                        raise ValidationError('clearance requires independently verified fact records')
        for fact in soul["statements"]:
            if timestamp(fact["observed_at"]) > timestamp(self.meta["at"]):
                raise ValidationError("future soul observation")
            if fact["source"].startswith(("report:", "reports/")):
                raise ValidationError("report-derived facts require independent verification")

    def _update_soul(self, p):
        old = self.store.head("soul")
        if p["expected_version"] != old["version"] or p["soul"]["athlete_id"] != old["athlete_id"]:
            raise Conflict("stale or mismatched soul update")
        if p["soul"]["timezone"] != old["timezone"]:
            raise Conflict("timezone migration requires explicit record reindexing; create a separate workspace")
        reviews = p.get('change_reviews', [])
        unique([r['field'] for r in reviews], 'Soul change review fields')
        for review in reviews:
            field = review['field']
            if old[field] == p['soul'][field] or review['before_hash'] != digest(old[field]) or review['after_hash'] != digest(p['soul'][field]):
                raise Conflict('Soul change review must bind the actual before/after change')
        old_safety = {c['id']: c for c in old.get('safety_constraints', [])}
        new_safety = {c['id']: c for c in p['soul'].get('safety_constraints', [])}
        unique([c['id'] for c in p['soul'].get('safety_constraints', [])], 'safety constraint IDs')
        for ident, constraint in old_safety.items():
            if ident not in new_safety:
                raise Conflict('retain safety constraints and explicitly record clearance')
        self._check_facts(p["soul"])
        unique([f["id"] for f in p["soul"]["statements"]], "soul fact IDs")
        decision = self._decision(p["decision"], allow_soul={**p["soul"], 'version': old['version'] + 1})
        new = self._stamp({**p["soul"], "id": old["id"], "decision_id": decision}, old["version"] + 1)
        new['change_reviews'] = reviews
        self.store.put("soul", new)
        return {"soul_version": new["version"]}

    def _log_training(self, p):
        record = p["record"]
        validate_observation(record, self.meta["at"])
        self._segment_comparison(record)
        at = timestamp(record["occurred_at"])
        if at > timestamp(self.meta["at"]):
            raise ValidationError("future execution cannot be recorded as fact")
        if record["source"].startswith(("report:", "reports/")):
            raise ValidationError("use independent evidence, not a weekly report")
        if record["kind"] == "verified_fact" and (record["basis"] != "independently_verified" or "verification" not in record):
            raise ValidationError("verified facts require independent verification metadata")
        canonical = {k: v for k, v in record.items() if k != "id"}
        fingerprint = digest(canonical)
        existing = self.db.execute("SELECT id,fingerprint FROM records WHERE (provider=? AND external_id=?) OR id=?",
                                  (record["provider"], record["external_id"], record["id"])).fetchall()
        if existing:
            if len(existing) != 1 or existing[0][1] != fingerprint:
                raise Conflict("record identity collision; existing observations cannot be overwritten")
            return {"record_id": existing[0][0], "duplicate": True}
        soul = self.store.head("soul")
        local_day = at.astimezone(zone(soul["timezone"])).date().isoformat()
        saved = self._stamp(record)
        self.db.execute("INSERT INTO records VALUES (?,?,?,?,?,?,?)",
            (record["id"], record["provider"], record["external_id"],
             at.astimezone(timezone.utc).isoformat(), local_day, dumps(saved), fingerprint))
        data = self.store.head("data")
        data["version"] += 1
        data["record_count"] += 1
        if data["current_readiness"]:
            data["current_readiness"]["stale_after_record"] = record["id"]
        data["latest_records"] = [json.loads(row[0]) for row in self.db.execute(
            "SELECT body FROM records ORDER BY occurred_at DESC,id DESC LIMIT 12")]
        self.store.put("data", self._stamp(data))
        plan = self.store.head("plan")
        if 'planned_session_id' in record or 'planned_plan_id' in record:
            intended = self.store.get('plan', record.get('planned_plan_id',''))
            if record['kind'] != 'training' or not intended or not any(
                    s['id'] == record.get('planned_session_id') for s in intended['sessions']):
                raise ValidationError('record plan hint requires an exact plan/session identity')
        # A raw observation is neither an Activity association nor a completion claim.
        return {"record_id": record["id"], "duplicate": False,
                "plan_version": plan["version"] if plan else None}

    def summarize_training(self, start, end):
        self.db.execute('BEGIN')
        try:
            self.store.check_projection()
            result = summarize(self, start, end)
            self.db.commit()
            return result
        except Exception:
            self.db.rollback()
            raise

    def _select_activity_measurements(self, p):
        activity = self.store.get('activity', p['activity_id'])
        old = self.store.get('measurement_selection', p['activity_id'])
        if not activity or activity['version'] != p['expected_activity_version'] or p['expected_version'] != (old['version'] if old else 0):
            raise Conflict('stale activity or measurement selection')
        selected_values(self, activity, p['selections'])
        times = [self._effective_record(r)['record']['occurred_at'] for r in activity['record_ids']]
        accounting = p.get('accounting')
        if accounting is None:
            if len({timestamp(t) for t in times}) != 1:
                raise ValidationError('conflicting source times require explicit accounting time and reason')
            accounting = dict(occurred_at=times[0], reason='All effective sources agree')
        if timestamp(accounting['occurred_at']) > timestamp(self.meta['at']):
            raise ValidationError('future accounting time')
        ident = self._decision(p['decision'])
        saved = self._stamp(dict(id=p['activity_id'], activity_version=activity['version'],
            selections=copy.deepcopy(p['selections']), accounting=copy.deepcopy(accounting),
            accounting_sources=[dict(record_id=r, correction_version=self._effective_record(r)['correction_version'])
                                for r in activity['record_ids']],
            reason=p['reason'], decision_id=ident), p['expected_version']+1)
        self.store.put('measurement_selection', saved, current=False)
        self._execution_data()
        return {'selection_version':saved['version']}

    def effective_record(self, ident):
        self.db.execute('BEGIN')
        try:
            self.store.check_projection()
            result = self._effective_record(ident)
            self.db.commit()
            return result
        except Exception:
            self.db.rollback()
            raise

    def _effective_record(self, ident):
        row = self.db.execute('SELECT body FROM records WHERE id=?', (ident,)).fetchone()
        if not row:
            raise ValidationError('unknown observation')
        correction = self.store.get('correction', ident)
        record = correction['replacement'] if correction else json.loads(row[0])
        return {'record': record, 'segment_comparison': self._segment_comparison(record),
                'raw_record': json.loads(row[0]),
                'correction_version': correction['version'] if correction else 0,
                'correction_binding': dict(kind='correction', object_id=ident, version=correction['version'],
                                           content_hash=digest(correction)) if correction else None,
                'decision_id': correction['decision_id'] if correction else None}

    def _segment_comparison(self, record):
        segments = record.get('segments', [])
        version = record.get('planned_plan_version', 1)
        if 'planned_plan_version' in record and not (record.get('planned_plan_id') and record.get('planned_session_id')):
            raise ValidationError('plan version requires explicit plan and session identity')
        plan = self.store.get('plan', record['planned_plan_id'], version) if record.get('planned_plan_id') else None
        if 'planned_plan_version' in record and not plan:
            raise ValidationError('unknown planned plan version')
        session = next((s for s in plan['sessions'] if s['id'] == record.get('planned_session_id')), None) if plan else None
        if 'planned_plan_version' in record and not session:
            raise ValidationError('planned session does not exist in specified plan version')
        planned = session.get('planned_segments', []) if session else []
        ids = {s['id'] for s in planned}
        linked = [s['planned_segment_id'] for s in segments if 'planned_segment_id' in s]
        if not set(linked) <= ids or len(linked) != len(set(linked)):
            raise ValidationError('planned segment references must resolve uniquely within original plan session')
        measurements = {m['id']:m for m in record.get('measurements', [])}
        return dict(plan_version=version if plan else None, planned=planned,
            matched=[dict(planned_segment_id=s['planned_segment_id'], actual_segment_id=s['id'],
                measurements=[measurements[mid] for mid in s['measurement_ids']])
                for s in segments if 'planned_segment_id' in s],
            missing=[s['id'] for s in planned if s['id'] not in linked],
            unmatched=[s['id'] for s in segments if 'planned_segment_id' not in s])

    def _correct_record(self, p):
        current = self._effective_record(p['record_id'])
        if current['correction_version'] != p['expected_version']:
            raise Conflict('stale correction version')
        original, replacement = current['record'], p['replacement']
        for key in ('id','provider','external_id','kind','planned_plan_id','planned_session_id','planned_plan_version'):
            if original.get(key) != replacement.get(key):
                raise ValidationError('correction must retain source and plan identity')
        if original['kind'] not in ('training','recovery','performance'):
            raise ValidationError('verified facts require separate verification, not training correction')
        if timestamp(replacement['occurred_at']) > timestamp(self.meta['at']):
            raise ValidationError('future corrected observation')
        validate_observation(replacement, self.meta['at'])
        self._segment_comparison(replacement)
        ident = self._decision(p['decision'])
        saved = self._stamp(dict(id=p['record_id'], replacement=copy.deepcopy(replacement),
            reason=p['reason'], decision_id=ident), p['expected_version']+1)
        self.store.put('correction', saved, current=False)
        data = self.store.head('data')
        data['version'] += 1
        if data['current_readiness']:
            data['current_readiness']['stale_after_record'] = p['record_id']
        data['correction_revision'] = self.meta['request_id']
        self.store.put('data', self._stamp(data))
        return {'record_id':p['record_id'], 'correction_version':saved['version']}

    def _execution_target(self, p):
        plan = self.store.get('plan',p['plan_id'])
        if not plan or plan['version'] != p['expected_plan_version']:
            raise Conflict('stale or unknown execution plan')
        matches = [s for s in plan['sessions'] if s['id'] == p['session_id']]
        if len(matches) != 1:
            raise ValidationError('unknown session in specified plan')
        prepare_execution(matches[0])
        return plan, matches[0]

    def _save_execution_plan(self, plan):
        current = self.store.head('plan')
        plan['version'] += 1
        plan['change_ids'].append(self.meta['request_id'])
        self.store.put('plan',self._stamp(plan),current=bool(current and current['id']==plan['id']))

    def _execution_data(self):
        data = self.store.head('data')
        data['version'] += 1
        data['activity_count'] = self.db.execute("SELECT COUNT(DISTINCT id) FROM objects WHERE kind='activity'").fetchone()[0]
        data['execution_revision'] = self.meta['request_id']
        self.store.put('data',self._stamp(data))

    def _link_execution(self, p):
        unique(p['record_ids'],'activity source IDs')
        fields = {'plan_id','session_id','expected_plan_version'}
        if fields & p.keys() and not fields <= p.keys():
            raise ValidationError('execution link requires exact plan/session/version together')
        plan, session = self._execution_target(p) if 'plan_id' in p else (None,None)
        if session is not None and session['execution_outcome']=='skipped':
            raise Conflict('correct skipped report to unknown before linking contradictory actual execution')
        old = self.store.get('activity',p['activity_id'])
        if p['expected_activity_version'] != (old['version'] if old else 0):
            raise Conflict('stale activity version')
        target = (p.get('plan_id'),p.get('session_id'))
        if old and (old['plan_id'],old['planned_session_id']) != target:
            raise Conflict('activity reassignment or multi-session allocation is unsupported')
        for ident in p['record_ids']:
            row = self.db.execute('SELECT body FROM records WHERE id=?',(ident,)).fetchone()
            if not row or json.loads(row[0])['kind'] != 'training':
                raise ValidationError('activity sources must be existing training observations')
            for owner in self.db.execute("SELECT id,body FROM objects o WHERE kind='activity' AND version="
                "(SELECT MAX(version) FROM objects WHERE kind='activity' AND id=o.id)"):
                if owner[0] != p['activity_id'] and ident in json.loads(owner[1])['record_ids']:
                    raise Conflict('record already belongs to another activity')
        decision = self._decision(p['decision'])
        sources = list(dict.fromkeys((old or {}).get('record_ids',[]) + p['record_ids']))
        duplicate = bool(old and sources == old['record_ids'])
        if duplicate:
            return {'activity':old,'duplicate':True,'plan_version':plan['version'] if plan else None}
        activity = self._stamp(dict(id=p['activity_id'],record_ids=sources,plan_id=target[0],
            planned_session_id=target[1],decision_id=decision), (old['version'] if old else 0)+1)
        self.store.put('activity',activity,current=False)
        if session is not None:
            session['activity_ids'] = list(dict.fromkeys(session['activity_ids']+[p['activity_id']]))
            session['record_ids'] = list(dict.fromkeys(session['record_ids']+sources))
            self._save_execution_plan(plan)
        self._execution_data()
        return {'activity':activity,'duplicate':False,'plan_version':plan['version'] if plan else None}

    def _set_execution_outcome(self, p):
        plan, session = self._execution_target(p)
        unique(p['record_ids'],'outcome source IDs')
        sources = {r for a in session['activity_ids'] for r in self.store.get('activity',a)['record_ids']}
        if p['outcome'] == 'skipped':
            if p['record_ids'] or session['record_ids'] or session['activity_ids']:
                raise Conflict('skipped conflicts with associated actual execution')
        elif p['outcome'] != 'unknown' and (not p['record_ids'] or not set(p['record_ids']) <= sources):
            raise ValidationError('execution outcome requires sources linked to this exact lesson')
        if session['execution_outcome'] in TERMINAL_OUTCOMES and not p.get('correction_reason'):
            raise Conflict('terminal execution outcome correction requires correction_reason')
        decision = self._decision(p['decision'])
        history = dict(outcome=p['outcome'],record_ids=p['record_ids'],basis=p['basis'],
            report=p['report'],decision_id=decision,at=self.meta['at'])
        if p.get('correction_reason'):
            history['correction_reason'] = p['correction_reason']
        session['outcome_history'].append(history)
        session['execution_outcome'] = p['outcome']
        self._save_execution_plan(plan)
        self._execution_data()
        return dict(plan_id=plan['id'],plan_version=plan['version'],execution_outcome=p['outcome'])

    def _assess_readiness(self, p):
        dep = p.get('soul_dependency')
        current_soul = self.store.head('soul')
        if dep and (dep['version'] != current_soul['version'] or
                    digest(dependency_values(current_soul, dep['field_paths'], dep['fact_ids'])) != dep['input_hash']):
            raise Conflict('readiness dependency mismatch')
        if p['readiness'] == 'ready' and any(c['status'] != 'cleared' for c in current_soul.get('safety_constraints', [])):
            raise Conflict('current safety restriction prohibits ready')
        if timestamp(p["observed_at"]) > timestamp(self.meta["at"]) or timestamp(p["valid_until"]) <= timestamp(self.meta["at"]):
            raise ValidationError("readiness assessment must be observed and currently valid")
        if timestamp(p["valid_until"]) - timestamp(p["observed_at"]) > timedelta(days=2):
            raise ValidationError("operational readiness validity is limited to 48 hours")
        for ident in p["record_ids"]:
            if not self.db.execute("SELECT 1 FROM records WHERE id=?", (ident,)).fetchone():
                raise ValidationError("unknown readiness record")
        if p["readiness"] == "ready" and p["missing_information"]:
            raise ValidationError("unresolved readiness information cannot be marked ready")
        self._decision(p["decision"])
        saved = self._stamp(p, 1)
        self.store.put("assessment", saved, current=False)
        data = self.store.head("data")
        data["version"] += 1
        data["current_readiness"] = saved
        self.store.put("data", self._stamp(data))
        return {"assessment_id": p["id"], "readiness": p["readiness"]}

    def _update_data(self, p):
        data = self.store.head("data")
        if data["version"] != p["expected_version"]:
            raise Conflict("stale Data version")
        self._evidence([{"id": "record:" + i, "role": "supports", "locator": "raw observation"}
                        for i in p["record_ids"]])
        decision = self._decision(p["decision"])
        data["version"] += 1
        data["ability"] = p["ability"]
        data["capacity_assessment"] = {k: p[k] for k in ("observations", "interpretations", "unknowns", "record_ids")}
        data["capacity_assessment"].update({"decision_id": decision, "assessed_at": self.meta["at"]})
        self.store.put("data", self._stamp(data))
        return {"data_version": data["version"], "model_changed": False}

    def _validate_model(self, model):
        if model["review_window"]["starts"] > model["review_window"]["ends"]:
            raise ValidationError("invalid model strategic review window")
        unique([c["id"] for c in model["components"]], "component IDs")
        unique([w["component_id"] for w in model["weights"]], "weight IDs")
        if {c["id"] for c in model["components"]} != {w["component_id"] for w in model["weights"]}:
            raise ValidationError("every component requires exactly one explained weight")
        for component in model["components"]:
            for key in component["reference_ids"]:
                self._usable_ref(key)
        for weight in model["weights"]:
            self._evidence(weight["evidence"])
            interval = weight.get("interval")
            if interval and (len(interval) != 2 or interval[0] > interval[1]):
                raise ValidationError("weight uncertainty interval must be [lower,upper]")
        unique([h["id"] for h in model["hypotheses"]], "hypothesis IDs")
        for hypothesis in model["hypotheses"]:
            for ident in hypothesis["observation_ids"]:
                if not self.db.execute("SELECT 1 FROM records WHERE id=?", (ident,)).fetchone():
                    raise ValidationError("hypothesis observation must resolve to raw record")
            if hypothesis["status"] == "supported" and not hypothesis["observation_ids"]:
                raise ValidationError("supported hypothesis requires observations")

    def _plan_phase(self, p):
        plan, model, old = p["plan"], self.store.head("model"), self.store.head("plan")
        if not model or (plan["model_id"], plan["model_version"]) != (model["id"], model["version"]):
            raise Conflict("new plan must explicitly pin the current athlete model")
        if plan["version"] != 1:
            raise ValidationError("a new phase starts with plan version 1")
        if old:
            if p.get("expected_version") != old["version"]:
                raise Conflict("new phase requires exact current plan version")
            if plan["id"] == old["id"]:
                raise Conflict("do not regenerate current plan; adjust sessions or create a new phase")
            if any(s["status"] in ("planned", "adjusted") and s.get('execution_outcome') not in
                   TERMINAL_OUTCOMES for s in old["sessions"]):
                raise Conflict("resolve remaining sessions before replacing the current phase")
        if self.store.get('plan',plan['id']):
            raise Conflict('phase plan IDs cannot be reused')
        if len(plan["sessions"]) > 84:
            raise ValidationError("active phase limited to 84 sessions; split long seasons into phases")
        if plan["starts"] > plan["ends"]:
            raise ValidationError("invalid plan dates")
        unique([s["id"] for s in plan["sessions"]], "session IDs")
        for key in plan["reference_versions"]:
            self._usable_ref(key)
        component_refs = {key for c in model["components"] for key in c["reference_ids"]}
        if not component_refs <= set(plan["reference_versions"]):
            raise ValidationError("plan must pin all model component reference versions")
        for session in plan["sessions"]:
            unique([s['id'] for s in session.get('planned_segments', [])], 'planned segment IDs')
            if not plan["starts"] <= session["date"] <= plan["ends"]:
                raise ValidationError("session outside phase dates")
        decision = self._decision(p["decision"])
        saved = self._stamp({**plan, "decision_id": decision, "change_ids": [self.meta["request_id"]]})
        saved["sessions"] = [{**s, "original": copy.deepcopy(s), "status": "planned", "record_ids": [], "adjustments": []}
                             for s in plan["sessions"]]
        for session in saved['sessions']:
            prepare_execution(session)
        self.store.put("plan", saved)
        return {"plan_id": plan["id"], "plan_version": 1}

    def _adjust_session(self, p):
        plan = self.store.head("plan")
        if not plan or plan["version"] != p["expected_version"]:
            raise Conflict("stale plan version")
        if any(s['id']==p['session_id'] and s.get('execution_outcome') in TERMINAL_OUTCOMES
               for s in plan['sessions']):
            raise Conflict('reported terminal execution cannot be reopened by schedule adjustment')
        assessment = self.store.get("assessment", p["assessment_id"])
        protective = p['action'] in ('cancel', 'protect', 'postpone')
        current = self.store.head('data')['current_readiness']
        validity = readiness_validity(self.store, current if current and current['id'] == p['assessment_id'] else assessment, self.meta['at'])
        if validity['status'] != 'valid' and not protective:
            raise Conflict('readiness needs_review: ' + ','.join(validity['invalidation_reasons']))
        if not assessment or (not protective and timestamp(assessment["valid_until"]) <= timestamp(self.meta["at"])):
            raise Conflict("a current readiness assessment is required")
        current = self.store.head("data")["current_readiness"]
        if not current or current["id"] != assessment["id"] or (not protective and current.get("stale_after_record")):
            raise Conflict("use latest readiness assessment")
        if assessment["readiness"] == "stop" and p["action"] not in ("cancel", "protect"):
            raise Conflict("stop-level readiness cannot be traded off against training goals")
        if assessment["readiness"] == "unknown" and p["action"] not in ("cancel", "protect", "postpone"):
            raise Conflict("unknown readiness requires clarification or a protective adjustment")
        matches = [s for s in plan["sessions"] if s["id"] == p["session_id"]]
        if not matches:
            raise ValidationError("unknown session")
        session = matches[0]
        if session["status"] in ("completed", "cancelled", "protected"):
            raise Conflict("cannot revise a closed session")
        replacement = p["replacement"]
        unique([s['id'] for s in replacement.get('planned_segments', [])], 'planned segment IDs')
        if replacement["id"] != session["id"] or not plan["starts"] <= replacement["date"] <= plan["ends"]:
            raise ValidationError("replacement must retain session identity and phase boundaries")
        if p["original_stimulus"] != session["stimulus"]:
            raise Conflict("adjustment must accurately state the effective stimulus being changed")
        decision = self._decision(p["decision"])
        before = copy.deepcopy(session)
        session.update(replacement)
        session["status"] = {"cancel": "cancelled", "protect": "protected"}.get(p["action"], "adjusted")
        session["adjustments"].append({"decision_id": decision, "at": self.meta["at"],
            "session_id": self.meta["session_id"], "action": p["action"],
            "before": {k: before[k] for k in replacement if k in before}, "after": replacement,
            "assessment_validity": validity,
            "goal_effect": p["goal_effect"], "recovery_effect": p["recovery_effect"], "follow_up": p["follow_up"]})
        plan["version"] += 1
        plan["change_ids"].append(self.meta["request_id"])
        self.store.put("plan", self._stamp(plan))
        return {"plan_version": plan["version"], "model_version": plan["model_version"], "status": session["status"]}

    def _usable_ref(self, key):
        row = self.db.execute("SELECT r.body,s.status FROM references_store r JOIN reference_status s "
                             "ON s.key=r.key WHERE r.key=?", (key,)).fetchone()
        if not row or row[1] not in ("reviewed", "released"):
            raise ValidationError("reference must be reviewed/released: " + key)
        return json.loads(row[0])

    def _import_reference(self, p):
        node = p["node"]
        validate_practice(node)
        for link in node.get('source_links', []):
            source = resolve(self.store, {'id':'ref:' + link['key']}, allow_candidate=True)['content']
            if node['namespace'] == 'public' and source['namespace'] != 'public':
                raise ValidationError('public source lineage cannot reference local material')
        if node.get('intake', {}).get('hash_basis') == 'metadata' and metadata_digest(node) != node['content_hash']:
            raise ValidationError('metadata content hash mismatch')
        if timestamp(node["retrieved_at"]) > timestamp(self.meta["at"]):
            raise ValidationError("future reference acquisition")
        if not node["url"].startswith(("https://", "http://", "urn:")):
            raise ValidationError("source requires a traceable URL or URN")
        if node["namespace"] == "public" and node["redistribution"] == "private":
            raise ValidationError("private source cannot enter public namespace")
        if "excerpt" in node and node["redistribution"] != "permitted":
            raise ValidationError("excerpt redistribution requires explicit permission")
        key = node_key(node)
        exact = self.db.execute("SELECT body FROM references_store WHERE key=?", (key,)).fetchone()
        if exact:
            existing = json.loads(exact[0])
            if {k: v for k, v in existing.items() if k != "retrieved_at"} != {k: v for k, v in node.items() if k != "retrieved_at"}:
                raise Conflict("reference versions are immutable")
            return {"key": key, "duplicate": True}
        duplicates = self.db.execute("SELECT key,body FROM references_store WHERE namespace=? AND content_hash=? AND id<>?",
                                     (node["namespace"], node["content_hash"], node['id'])).fetchall()
        if duplicates:
            compared_fields = ('source_links','practice','intake','license','redistribution')
            if any(any(existing.get(field) != node.get(field) for field in compared_fields)
                   for existing in (json.loads(row[1]) for row in duplicates)):
                raise Conflict('duplicate source has different processing or permission metadata; reconcile explicitly')
            return {"key": duplicates[0][0], "duplicate": True}
        previous = self.db.execute("SELECT MAX(version) FROM references_store WHERE namespace=? AND id=?",
                                    (node["namespace"], node["id"])).fetchone()[0]
        if node["version"] != (previous or 0) + 1:
            raise ValidationError("reference versions must be consecutive")
        self.db.execute("INSERT INTO references_store VALUES (?,?,?,?,?,?)",
            (key, node["id"], node["version"], node["namespace"], node["content_hash"], dumps(node)))
        self.db.execute("INSERT INTO reference_status VALUES (?,?,NULL)", (key, "candidate"))
        self.db.execute("INSERT INTO reference_search VALUES (?,?)", (key,
            " ".join([node["title"], node["statement"], *node["tags"], *node["layers"], *node["population"]])))
        return {"key": key, "status": "candidate", "duplicate": False}

    def _import_knowledge_package(self, p):
        package = p['package']
        expected = prepare_knowledge_package(package['manifest'])
        if package != expected:
            raise ValidationError('knowledge package hash mismatch')
        manifest = package['manifest']
        old = self.store.get('knowledge_package', manifest['id'], manifest['version'])
        if old:
            if old['package'] != package:
                raise Conflict('knowledge package version is immutable')
            return {'node_keys': old['node_keys'], 'duplicate': True}
        relation_ids = {item['relation']['id'] for item in manifest['relations']}
        occupied = {row[0] for row in self.db.execute('SELECT id FROM relations')}
        for row in self.db.execute("SELECT body FROM objects WHERE kind='knowledge_package'"):
            occupied.update(item['relation']['id'] for item in json.loads(row[0])['package']['manifest']['relations'])
        if relation_ids & occupied:
            raise Conflict('relation identity already belongs to a graph edge or package proposal')
        keys = [node_key(item['node']) for item in manifest['nodes']]
        for node in ordered_nodes(manifest):
            result = self._import_reference({'node': node})
            if result['key'] != node_key(node):
                raise Conflict('package source identity collides with another source; reconcile before import')
        for item in manifest['relations']:
            for evidence in item['relation']['evidence']:
                resolve(self.store, evidence, allow_candidate=True)
        self.store.put('knowledge_package', self._stamp(dict(id=manifest['id'], version=manifest['version'],
            package=copy.deepcopy(package), node_keys=keys, status='pending_review')), current=False)
        return {'node_keys': keys, 'duplicate': False}

    def inspect_knowledge_package(self, ident, version):
        self.db.execute('BEGIN')
        try:
            self.store.check_projection()
            package = self.store.get('knowledge_package', ident, version)
            if not package:
                raise ValidationError('unknown knowledge package')
            proposals = []
            for item in package['package']['manifest']['relations']:
                review_id = digest([ident, version, item['relation']['id']])
                review = self.store.get('knowledge_relation_review', review_id)
                proposals.append({'proposal': item, 'target_review': review,
                    'status': review['disposition'] if review else 'pending_review'})
            result = {'package': package['package'], 'relation_proposals': proposals,
                'nodes': [{'key': key, 'status': self.inspect_reference(key)['status']} for key in package['node_keys']]}
            self.db.commit()
            return result
        except Exception:
            self.db.rollback()
            raise

    def _review_reference(self, p):
        row = self.db.execute("SELECT status FROM reference_status WHERE key=?", (p["key"],)).fetchone()
        if not row or row[0] != "candidate":
            raise Conflict("only candidate references can be reviewed; create a new version for re-review")
        if p["disposition"] == "reviewed" and not p["provenance_verified"]:
            raise ValidationError("usable knowledge requires provenance verification")
        decision = self._decision(p["decision"], allow_candidate=True)
        self.store.put("reference_review", self._stamp({**p, "id": decision}, 1), current=False)
        self.db.execute("UPDATE reference_status SET status=?,review_id=? WHERE key=?",
                        (p["disposition"], decision, p["key"]))
        return {"key": p["key"], "status": p["disposition"]}

    def _review_knowledge_relation(self, p):
        package = self.store.get('knowledge_package', p['package_id'], p['package_version'])
        if not package:
            raise ValidationError('unknown knowledge package')
        item = next((i for i in package['package']['manifest']['relations'] if i['relation']['id'] == p['relation_id']), None)
        if not item:
            raise ValidationError('unknown package relation')
        ident = digest([p['package_id'], p['package_version'], p['relation_id']])
        if self.store.get('knowledge_relation_review', ident):
            raise Conflict('relation proposal already reviewed')
        if p['disposition'] == 'accepted':
            check_inputs(self.store, 'link_reference', {'relation': item['relation'], 'decision': p['decision']}, self.meta['at'])
            self._link_reference({'relation': copy.deepcopy(item['relation']), 'decision': p['decision']}, proposal_review=True)
            decision_id = p['decision']['id']
        else:
            decision_id = self._decision(p['decision'], allow_candidate=True)
        self.store.put('knowledge_relation_review', self._stamp(dict(id=ident, package_id=p['package_id'],
            package_version=p['package_version'], relation_id=p['relation_id'], disposition=p['disposition'],
            reason=p['reason'], decision_id=decision_id), 1), current=False)
        return {'relation_id': p['relation_id'], 'disposition': p['disposition']}

    def _link_reference(self, p, proposal_review=False):
        relation = p["relation"]
        if not proposal_review:
            for row in self.db.execute("SELECT body FROM objects WHERE kind='knowledge_package'"):
                package = json.loads(row[0])
                if any(i['relation']['id'] == relation['id'] for i in package['package']['manifest']['relations']):
                    raise Conflict('imported relation requires review_knowledge_relation')
        self._usable_ref(relation["origin"])
        self._usable_ref(relation["target"])
        self._evidence(relation["evidence"])
        decision = self._decision(p["decision"])
        self.db.execute("INSERT INTO relations VALUES (?,?)", (relation["id"],
                        dumps(self._stamp({**relation, "decision_id": decision}))))
        return {"relation_id": relation["id"]}

    def _upgrade_reference(self, p):
        old = self.store.get("registry", p["namespace"])
        if p["version"] != (old["version"] if old else 0) + 1:
            raise Conflict("registry upgrade must increment version")
        unique(p["keys"], "registry keys")
        for key in p["keys"]:
            node = self._usable_ref(key)
            if node["namespace"] != p["namespace"]:
                raise ValidationError("registry namespaces must remain separate")
        if set(p["keys"]) & set(p["deprecated_keys"]):
            raise ValidationError("cannot release and deprecate same key")
        for key in p["deprecated_keys"]:
            node = self._usable_ref(key)
            if node["namespace"] != p["namespace"]:
                raise ValidationError("cannot deprecate another namespace")
        decision = self._decision(p["decision"])
        before = old["keys"] if old else []
        body = self._stamp({**p, "id": p["namespace"], "decision_id": decision,
            "diff": {"added": sorted(set(p["keys"]) - set(before)),
                     "removed": sorted(set(before) - set(p["keys"]))}})
        self.store.put("registry", body, current=False)
        for key in p["keys"]:
            self.db.execute("UPDATE reference_status SET status='released' WHERE key=?", (key,))
        for key in p["deprecated_keys"]:
            self.db.execute("UPDATE reference_status SET status='deprecated' WHERE key=?", (key,))
        return {"registry_version": p["version"], "diff": body["diff"],
                "safety_alert": p["change_type"] == "safety",
                "strategic_action": "review immediately" if p["change_type"] == "safety" else "evaluate at phase review",
                "model_changed": False, "plan_changed": False}

    def _review_week(self, p):
        year, week = map(int, p["week"].split("-W"))
        try:
            start = date.fromisocalendar(year, week, 1)
        except ValueError as exc:
            raise ValidationError("invalid ISO week") from exc
        end = start + timedelta(days=7)
        soul, data = self.store.head("soul"), self.store.head("data")
        cutoff = timestamp(p["cutoff"])
        if cutoff > timestamp(self.meta["at"]):
            raise ValidationError("report cutoff cannot be in future")
        if cutoff.astimezone(zone(soul["timezone"])).date() < end:
            raise ValidationError("FINAL weekly report requires the week to have ended")
        if self.db.execute("SELECT 1 FROM reports WHERE id=?", (p["week"],)).fetchone():
            return {"report_id": p["week"], "duplicate": True}
        # Snapshots as known at cutoff, not current-state hindsight.
        def head_at(kind):
            rows = self.db.execute("SELECT body FROM objects WHERE kind=? ORDER BY rowid DESC", (kind,))
            for row in rows:
                body = json.loads(row[0])
                if timestamp(body["created_at"]) <= cutoff:
                    return body
            return None
        soul, data, model, plan = [head_at(k) for k in ("soul", "data", "model", "plan")]
        records = [json.loads(row[0]) for row in self.db.execute(
            "SELECT body FROM records WHERE day>=? AND day<? ORDER BY occurred_at", (start.isoformat(), end.isoformat()))]
        records = [r for r in records if timestamp(r["created_at"]) <= cutoff and timestamp(r["occurred_at"]) <= cutoff]
        versions = {}
        # Include all phases intersecting the week, including archived phases.
        for row in self.db.execute("SELECT body FROM objects WHERE kind='plan' ORDER BY rowid"):
            candidate = json.loads(row[0])
            if (timestamp(candidate["created_at"]) <= cutoff and candidate["starts"] < end.isoformat()
                    and candidate["ends"] >= start.isoformat()):
                versions[candidate["id"]] = candidate
        snapshot = self._stamp({"id": p["week"], "status": "FINAL", "week_start": start.isoformat(),
            "week_end_exclusive": end.isoformat(), "timezone": self.store.head("soul")["timezone"],
            "cutoff": p["cutoff"], "record_ids": [r["id"] for r in records], "records": records,
            "plans": list(versions.values()), "model": model, "soul": soul, "data": data,
            "feedback": p["feedback"], "evaluation": p["evaluation"]})
        validate(snapshot, "weekly_report")
        markdown = f"# {p['week']} · FINAL\n\nHistorical review only; excluded from decisions.\n\n```json\n" + json.dumps(snapshot, ensure_ascii=False, indent=2) + "\n```\n"
        self.db.execute("INSERT INTO reports VALUES (?,?,?,?,?)", (p["week"], "weekly", dumps(snapshot),
                        markdown, hashlib.sha256(markdown.encode()).hexdigest()))
        return {"report_id": p["week"], "duplicate": False}

    def _correct_report(self, p):
        if not self.db.execute("SELECT 1 FROM reports WHERE id=? AND kind='weekly'", (p["report_id"],)).fetchone():
            raise ValidationError("unknown original weekly report")
        self._evidence([{"id": "record:" + i, "role": "supports", "locator": "independent record"}
                        for i in p["verified_record_ids"]])
        body = self._stamp(p)
        markdown = f"# Correction {p['correction_id']}\n\nOriginal: [{p['report_id']}]({p['report_id']}.md)\n\n" + p["explanation"] + "\n\n```json\n" + json.dumps(body, ensure_ascii=False, indent=2) + "\n```\n"
        self.db.execute("INSERT INTO reports VALUES (?,?,?,?,?)", (p["correction_id"], "correction", dumps(body),
                        markdown, hashlib.sha256(markdown.encode()).hexdigest()))
        return {"correction_id": p["correction_id"], "original_unchanged": True}

    def _research_reference(self, p):
        if p["from_date"] > p["to_date"]:
            raise ValidationError("invalid research date interval")
        # Only public terms form the outbound query. Explicit attestation is an AI
        # responsibility, not a claim that code can solve semantic de-identification.
        if p["query"] != " ".join(p["public_terms"]):
            raise ValidationError("query must exactly equal approved public terms")
        if any(re.search(r"@|https?://|\b\d{4}-\d\d-\d\d\b", term) for term in p["public_terms"]):
            raise ValidationError("public search terms must not include contacts, URLs or individual dates")
        local = self.search(p["local_terms"], limit=p["max_results"])
        # A candidate can justify investigating a gap without becoming usable training evidence.
        decision = self._decision(p["decision"], allow_candidate=True)
        body = self._stamp({**p, "decision_id": decision, "local_results": local, "status": "prepared"})
        self.db.execute("INSERT INTO research VALUES (?,?)", (p["id"], dumps(body)))
        return {"research_id": p["id"], "local_results": local, "status": "prepared"}

    def _upsert_research_question(self, p):
        question = p['question']
        old = self.store.get('research_question',question['id'])
        if p['expected_version'] != (old['version'] if old else 0):
            raise Conflict('research question version changed')
        if old and old.get('merge_into'):
            raise Conflict('merged question is an immutable alias; update its target')
        merge = question.get('merge_into')
        if merge:
            target = self.store.get('research_question',merge['id'])
            if not old or question['status'] != 'dismissed' or merge['id'] == question['id']:
                raise ValidationError('merge requires an existing question dismissed into another question')
            if not target or target['version'] != merge['version'] or target.get('merge_into'):
                raise Conflict('merge target changed or is not canonical')
        for field in ('reference_ids','research_ids'):
            unique(question[field],field)
        for key in question['reference_ids']:
            resolve(self.store,{'id':'ref:'+key},allow_candidate=True)
        for ident in question['research_ids']:
            if not self.db.execute('SELECT 1 FROM research WHERE id=?',(ident,)).fetchone():
                raise ValidationError('unknown research attempt')
        if any(re.search(r'@|https?://|\b\d{4}-\d\d-\d\d\b',term) for term in question['public_terms']):
            raise ValidationError('public terms must exclude private identifiers')
        decision_id = self._decision(p['decision'],allow_candidate=True)
        body = self._stamp({**question,'decision_id':decision_id},p['expected_version']+1)
        self.store.put('research_question',body,current=False)
        return {'question_id':question['id'],'version':body['version'],'status':body['status']}

    def research_round(self, round_id):
        self.db.execute('BEGIN')
        try:
            self.store.check_projection()
            result = self.store.get('research_round',round_id)
            if result is None:
                raise ValidationError('unknown research round')
            self.db.commit()
            return result
        except Exception:
            self.db.rollback()
            raise

    def research_queue(self, as_of=None, question_id=None, terms=None, reference_ids=None):
        terms = [] if terms is None else terms
        reference_ids = [] if reference_ids is None else reference_ids
        validate(terms,TEXTS)
        validate(reference_ids,TEXTS)
        if question_id is not None and (terms or reference_ids):
            raise ValidationError('question-id cannot be combined with related filters')
        terms = [term.strip().casefold() for term in terms]
        if any(not term for term in terms):
            raise ValidationError('related search terms must not be blank')
        if as_of is not None:
            timestamp(as_of)
        self.db.execute('BEGIN')
        try:
            self.store.check_projection()
            rows = self.db.execute("SELECT body FROM objects WHERE kind='research_question' ORDER BY id,version").fetchall()
            grouped = {}
            for row in rows:
                body = json.loads(row[0])
                grouped.setdefault(body['id'],[]).append(body)
            result = []
            round_attempts = {}
            rounds = []
            for row in self.db.execute("SELECT body FROM objects o WHERE kind='research_round' AND version=(SELECT MAX(version) FROM objects WHERE kind=o.kind AND id=o.id) ORDER BY id"):
                round_body = json.loads(row[0])
                rounds.append({key:round_body[key] for key in ('id','mode','period','timezone','status','question_ids','started_at')})
                for reservation_id,request in round_body['requests'].items():
                    round_attempts.setdefault(request['question_id'],[]).append(dict(
                        round_id=round_body['id'],reservation_id=reservation_id,
                        status=round_body['status'],request=request))
            def canonical(ident):
                seen = set()
                while grouped[ident][-1].get('merge_into'):
                    if ident in seen:
                        raise Conflict('cyclic research aliases')
                    seen.add(ident)
                    ident = grouped[ident][-1]['merge_into']['id']
                return ident
            for ident,history in grouped.items():
                current = history[-1]
                if question_id is not None:
                    if ident != question_id: continue
                elif current['status'] not in ('open','deferred') or (as_of and timestamp(current['due_at']) > timestamp(as_of)):
                    continue
                aliases = [versions[-1] for alias,versions in grouped.items() if alias != ident and canonical(alias) == ident]
                related_questions = [current] + aliases
                if reference_ids and not any(key in question['reference_ids'] for question in related_questions for key in reference_ids):
                    continue
                if terms and not any(term in public_term.casefold() for question in related_questions
                        for public_term in question['public_terms'] for term in terms):
                    continue
                histories = history + [version for alias in aliases for version in grouped[alias['id']]]
                attempts = []
                for rid in sorted({rid for version in histories for rid in version['research_ids']}):
                    row = self.db.execute('SELECT body FROM research WHERE id=?',(rid,)).fetchone()
                    attempts.append({'research':json.loads(row[0]),'result':self.store.get('research_result',rid)})
                related_ids = [ident] + [alias['id'] for alias in aliases]
                related_rounds = [attempt for key in related_ids for attempt in round_attempts.get(key,[])]
                result.append({'question':current,'history':history if question_id else [],
                    'attempts':attempts,'aliases':aliases,'round_attempts':related_rounds})
            result.sort(key=lambda item: ({'high':0,'normal':1,'low':2}[item['question']['priority']],timestamp(item['question']['due_at']),item['question']['id']))
            self.db.commit()
            return {'questions':result,'rounds':rounds}
        except Exception:
            self.db.rollback()
            raise

    def _complete_research(self, p):
        row = self.db.execute("SELECT body FROM research WHERE id=?", (p["research_id"],)).fetchone()
        if not row:
            raise ValidationError("unknown prepared research")
        if self.store.get("research_result", p["research_id"]):
            raise Conflict("research run already closed")
        job = json.loads(row[0])
        attempt = self.store.get('research_attempt',p['research_id'])
        if not attempt:
            raise Conflict('research has not started')
        if 'round_binding' in attempt:
            if 'round_bytes' not in p:
                raise ValidationError('bound research completion requires a reservation and measured or unknown bytes')
            research_rounds.apply(self,'complete_research_request',dict(round_id=attempt['round_binding']['round_id'],
                reservation_id=attempt['reservation_id'],outcome=p['outcome'],bytes_used=p['round_bytes'],
                tokens_used=p['round_bytes'],source='Crossref',reading_scope='Citation metadata only',
                result=p['log'][-1].encode('utf-8')[:min(job['max_bytes'],job['token_budget'])].decode('utf-8','ignore') or '?',
                candidate_keys=p['candidate_keys']),adapter=True)
        for used, limit in (("requests_used", "max_requests"), ("bytes_used", "max_bytes"), ("tokens_estimated", "token_budget")):
            if p[used] > job[limit]:
                raise ValidationError("research budget exceeded: " + used)
        for key in p["candidate_keys"]:
            row = self.db.execute("SELECT status FROM reference_status WHERE key=?", (key,)).fetchone()
            if not row:
                raise ValidationError("unknown research candidate")
        self.store.put("research_result", self._stamp({**p, "id": p["research_id"]}, 1), current=False)
        return {"research_id": p["research_id"], "status": p["outcome"]}

    def _start_research(self, p):
        row = self.db.execute("SELECT body FROM research WHERE id=?", (p["research_id"],)).fetchone()
        if not row:
            raise ValidationError("unknown research job")
        if self.store.get("research_attempt", p["research_id"]) or self.store.get("research_result", p["research_id"]):
            raise Conflict("research already attempted; inspect its log before preparing another job")
        job = json.loads(row[0])
        binding = job.get('round_binding',p.get('round_binding'))
        if not binding or ('round_binding' in p and binding != p['round_binding']):
            raise ValidationError('research dispatch requires a matching round binding')
        ceiling = min(job['max_bytes'],job['token_budget'])
        research_rounds.apply(self,'reserve_research_request',dict(**binding,
            operation='crossref',public_query=job['query'],byte_limit=ceiling,token_limit=ceiling),adapter=True)
        self.store.put("research_attempt", self._stamp({"id": p["research_id"],
            "status": "started", "request_budget_reserved": 1, "round_binding":binding,
            "reservation_id":self.meta['request_id']}, 1), current=False)
        return {"research_id": p["research_id"], "status": "started"}

    def search(self, terms, limit=12):
        if not 1 <= limit <= 50:
            raise ValidationError("search limit must be 1..50")
        if not terms:
            return []
        query = " OR ".join('"' + term.replace('"', '""') + '"' for term in terms)
        return [{"key": row[0], "status": row[1]} for row in self.db.execute(
            "SELECT f.key,s.status FROM reference_search f JOIN reference_status s ON s.key=f.key "
            "WHERE reference_search MATCH ? ORDER BY rank LIMIT ?", (query, limit))]

    def inspect_reference(self, key):
        row = self.db.execute("SELECT r.body,s.status,s.review_id FROM references_store r JOIN reference_status s "
                              "ON r.key=s.key WHERE r.key=?", (key,)).fetchone()
        if not row:
            raise ValidationError("unknown reference key")
        edges = [json.loads(r[0]) for r in self.db.execute(
            "SELECT body FROM relations WHERE json_extract(body,'$.origin')=? OR json_extract(body,'$.target')=?",
            (key, key))]
        node = json.loads(row[0])
        intake = node.get('intake', dict(reading_state='unknown',
            processed_scope='Legacy source: processing scope not recorded',
            hash_basis='unknown', permission_basis=node['license']))
        return {"key": key, "node": node, "intake": intake, "status": row[1],
                "review": self.store.get("reference_review", row[2]) if row[2] else None, "relations": edges}

    def record_history(self, start, end, limit=50):
        validate(start, DAY)
        validate(end, DAY)
        if start > end or not 1 <= limit <= 200:
            raise ValidationError("invalid record range/limit")
        rows = self.db.execute("SELECT body FROM records WHERE day>=? AND day<=? ORDER BY occurred_at,id LIMIT ?",
                               (start, end, limit + 1)).fetchall()
        return {"records": [json.loads(r[0]) for r in rows[:limit]], "truncated": len(rows) > limit,
                "note": "Narrow the date range if truncated; results are raw records, never weekly summaries"}

    def read_object(self, kind, ident, version):
        from .task_context import read_object
        return read_object(self, kind, ident, version)

    def context(self, session_id=None, strategic=False, *, task=None, as_of=None, max_bytes=32768,
                from_date=None, to_date=None):
        if task is not None:
            if strategic:
                raise ValidationError('--task and --strategic are mutually exclusive')
            from .task_context import context
            return context(self, task, session_id, as_of, max_bytes, from_date, to_date)
        self.db.execute("BEGIN")
        try:
            self.store.check_projection()
            soul, data, model, plan = [self.store.head(k) for k in ("soul", "data", "model", "plan")]
            if not soul:
                result = {'initialized': False, 'input_snapshot': input_snapshot(self.store,
                    '1970-01-01T00:00:00+00:00')}
                self.db.commit()
                return result
            if data:
                recent = {r['id']:r for r in data['latest_records']}
                placeholders = ','.join('?' for _ in recent) or 'NULL'
                corrections = {row[0]:json.loads(row[1]) for row in self.db.execute(
                    "SELECT id,body FROM objects o WHERE kind='correction' AND id IN ("+placeholders+
                    ") AND version=(SELECT MAX(version) FROM objects WHERE kind='correction' AND id=o.id)", tuple(recent))}
                data['effective_recent_records'] = [dict(record=corrections[r]['replacement'] if r in corrections else raw,
                    raw_record=raw, correction_version=corrections[r]['version'] if r in corrections else 0,
                    decision_id=corrections[r]['decision_id'] if r in corrections else None) for r,raw in recent.items()]
            latest_model = {"id": model["id"], "version": model["version"]} if model else None
            if plan and not strategic:
                model = self.store.get("model", plan["model_id"], plan["model_version"])
            if data and data["current_readiness"]:
                data["current_readiness"]["freshness_note"] = "Check valid_until against the current caller time before use."
            # Deliberately select current bounded fields, never growth-heavy change history.
            if model:
                model = {k: v for k, v in model.items() if k not in ("change",)}
            if plan:
                plan = copy.deepcopy(plan)
                plan.pop("change_ids", None)
                if session_id:
                    plan["sessions"] = [s for s in plan["sessions"] if s["id"] == session_id]
                    if not plan["sessions"]:
                        raise ValidationError("unknown current session")
                for session in plan["sessions"]:
                    session["adjustment_count"] = len(session.pop("adjustments"))
                plan['sessions'] = [session_view(s,[self.store.get('activity',a)
                    for a in s.get('activity_ids',[])]) for s in plan['sessions']]
            refs = sorted({key for c in (model or {}).get("components", []) for key in c["reference_ids"]})
            reference_context = []
            for key in refs:
                row = self.db.execute("SELECT r.body,s.status FROM references_store r JOIN reference_status s "
                                      "ON s.key=r.key WHERE r.key=?", (key,)).fetchone()
                if row:
                    reference_context.append({"key": key, "status": row[1], "node": json.loads(row[0])})
            result = {"soul": soul, "data": data, "athlete_model": model, "active_plan": plan,
                      "latest_model": latest_model, "mode": "strategic" if strategic else "daily",
                      "validity": readiness_validity(self.store, data["current_readiness"]),
                      "reference_alerts": self.reference_alerts(refs),
                      "references": reference_context, "excluded": ["weekly_reports", "historical_conversations"]}
            # Resolve only the indexed sequence watermark; never load event history.
            latest = self.db.execute('SELECT at FROM events WHERE seq=(SELECT MAX(seq) FROM events)').fetchone()
            result['input_snapshot'] = input_snapshot(self.store, latest[0], refs,
                [r['id'] for r in (data or {}).get('latest_records',[])])
            self.db.commit()
            return result
        except Exception:
            self.db.rollback()
            raise

    def reference_alerts(self, pinned_keys):
        alerts = []
        for namespace in ("public", "local"):
            row = self.db.execute("SELECT body FROM objects WHERE kind='registry' AND id=? "
                "AND json_extract(body,'$.change_type')='safety' ORDER BY version DESC LIMIT 1", (namespace,)).fetchone()
            registry = json.loads(row[0]) if row else None
            if registry:
                alerts.append({"namespace": namespace, "registry_version": registry["version"],
                    "decision_id": registry["decision_id"], "message": registry["changelog"],
                    "pinned_keys_affected": sorted(set(pinned_keys) & (set(registry["keys"]) | set(registry["deprecated_keys"]))),
                    "action": "Assess immediately; no automatic model adoption"})
        return alerts

    def audit(self, decision_id=None):
        self.store.check_projection(full=True)
        previous, count = "0" * 64, 0
        for row in self.db.execute("SELECT body,prev_hash,hash FROM events ORDER BY seq"):
            event = json.loads(row[0])
            if row[1] != previous or event["prev_hash"] != previous or digest(event) != row[2]:
                raise Conflict("event hash chain broken")
            previous, count = row[2], count + 1
            validate(event, "event")
            projected = self.store.root / f"decision/events/{count:08d}.json"
            if not projected.exists() or json.loads(projected.read_text(encoding="utf-8")) != {**event, "hash": row[2]}:
                raise Conflict("event projection missing or inconsistent")
        for row in self.db.execute("SELECT kind,body FROM objects WHERE kind IN ('soul','data','model','plan','decision','assessment','activity','correction','measurement_selection','knowledge_package','knowledge_relation_review','research_question','research_round','research_policy','reflection','model_change','model_confirmation')"):
            body = json.loads(row[1])
            validate(body, row[0] + "_state")
            if row[0] == 'model_change':
                from .model_changes import audit as audit_model_change
                audit_model_change(self.store, body)
            if row[0] == 'model_confirmation':
                from .model_changes import audit_confirmation
                audit_confirmation(self.store,body)
            if row[0] == 'reflection':
                from .reflections import audit as audit_reflection
                audit_reflection(self.store, body)
            if row[0] == 'decision' and body.get('evidence_contract') == 2:
                audit_evidence(self.store, body)
            if row[0] == 'research_round':
                research_rounds.audit(self.store,body)
            if row[0] == 'research_question':
                if not self.store.get('decision',body['decision_id']):
                    raise Conflict('research question missing decision')
                if body['version'] > 1 and not self.store.get('research_question',body['id'],body['version']-1):
                    raise Conflict('research question missing predecessor')
                for key in body['reference_ids']:
                    resolve(self.store,{'id':'ref:'+key},historical=True)
                for ident in body['research_ids']:
                    if not self.db.execute('SELECT 1 FROM research WHERE id=?',(ident,)).fetchone():
                        raise Conflict('research question missing attempt')
                if body.get('merge_into'):
                    merge = body['merge_into']
                    if not self.store.get('research_question',merge['id'],merge['version']):
                        raise Conflict('research alias missing exact target')
            if row[0] == 'knowledge_package':
                expected = prepare_knowledge_package(body['package']['manifest'])
                if (body['id'] != expected['manifest']['id'] or body['version'] != expected['manifest']['version']
                        or expected != body['package'] or body['node_keys'] != [node_key(i['node']) for i in expected['manifest']['nodes']]):
                    raise Conflict('knowledge package integrity mismatch')
                for item in expected['manifest']['nodes']:
                    stored = self.inspect_reference(node_key(item['node']))['node']
                    if {k:v for k,v in stored.items() if k != 'retrieved_at'} != {k:v for k,v in item['node'].items() if k != 'retrieved_at'}:
                        raise Conflict('knowledge package node differs from stored source')
            if row[0] == 'knowledge_relation_review':
                package = self.store.get('knowledge_package', body['package_id'], body['package_version'])
                decision = self.store.get('decision', body['decision_id'])
                if not package or not decision or not any(i['relation']['id'] == body['relation_id'] for i in package['package']['manifest']['relations']):
                    raise Conflict('dangling knowledge relation review')
                if body['id'] != digest([body['package_id'], body['package_version'], body['relation_id']]) or body['version'] != 1:
                    raise Conflict('knowledge relation review identity mismatch')
                if body['disposition'] == 'accepted':
                    relation = self.db.execute('SELECT body FROM relations WHERE id=?', (body['relation_id'],)).fetchone()
                    if not relation or json.loads(relation[0])['decision_id'] != body['decision_id']:
                        raise Conflict('accepted relation review missing its graph edge')
                    proposal = next(i['relation'] for i in package['package']['manifest']['relations'] if i['relation']['id'] == body['relation_id'])
                    if any(json.loads(relation[0]).get(key) != value for key, value in proposal.items()):
                        raise Conflict('accepted graph edge differs from its proposal')
        for row in self.db.execute("SELECT id,body FROM records"):
            projected = self.store.root / f"records/{filename_id(row[0])}.json"
            if not projected.exists() or json.loads(projected.read_text(encoding="utf-8")) != json.loads(row[1]):
                raise Conflict("raw record projection missing or inconsistent")
        for row in self.db.execute("SELECT kind,id,version FROM heads"):
            if not self.store.get(row[0], row[1], row[2]):
                raise Conflict("dangling current head")
        for row in self.db.execute("SELECT markdown,hash FROM reports"):
            if hashlib.sha256(row[0].encode()).hexdigest() != row[1]:
                raise Conflict("report hash mismatch")
        if self.db.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
            raise Conflict("SQLite integrity check failed")
        result = {"ok": True, "events": count, "last_hash": previous}
        if decision_id:
            result["decision"] = self.store.get("decision", decision_id)
            if not result["decision"]:
                raise ValidationError("unknown decision")
            result['resolved_evidence'] = audit_evidence(self.store, result['decision'])
        return result
