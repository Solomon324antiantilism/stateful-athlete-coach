"""Canonical schemas and a deliberately small, strict JSON Schema validator.

Only the keywords emitted here are implemented. External arbitrary schemas are
not accepted. Exported schemas are Draft 2020-12 compatible.
"""
import math
import re
from datetime import date, datetime


class ValidationError(ValueError):
    pass


def obj(required, **optional):
    return {"type": "object", "properties": {**required, **optional},
            "required": list(required), "additionalProperties": False}


def arr(item, minimum=0):
    return {"type": "array", "items": item, "minItems": minimum}


def enum(*values):
    return {"type": "string", "enum": list(values)}


def ref(name):
    return {"$ref": "#/$defs/" + name}


TEXT = {"type": "string", "minLength": 1, "maxLength": 12000}
ID = {"type": "string", "pattern": r"^[A-Za-z0-9][A-Za-z0-9_.:-]{0,119}$"}
TIME = {"type": "string", "format": "date-time"}
DAY = {"type": "string", "format": "date"}
POS = {"type": "integer", "minimum": 1}
NUM = {"type": "number", "minimum": 0}
TEXTS = arr(TEXT)
IDS = arr(ID)
DEFS = {}
DEFS["fact"] = obj(dict(id=ID, text=TEXT,
    basis=enum("user_statement", "measurement", "ai_inference", "unknown"),
    source=TEXT, observed_at=TIME))
DEFS["soul"] = obj(dict(athlete_id=ID, timezone=TEXT,
    goals=arr(TEXT, 1), statements=arr(ref("fact"), 1), constraints=TEXTS,
    preferences=TEXTS, unknowns=TEXTS))
DEFS["soul"]["properties"]["safety_constraints"] = arr(obj(dict(id=ID,
    status=enum("active", "unknown", "cleared"), reason=TEXT,
    clearance_source=TEXT), clearance_record_ids=arr(ID, 1),
    clearance_basis=enum("athlete_reported_clinician")))
DEFS['soul_change_review'] = obj(dict(field=enum('goals','constraints','preferences','unknowns','statements'),
    before_hash=TEXT, after_hash=TEXT, impact=enum('unrelated','readiness','unknown'), rationale=TEXT))
DEFS["evidence_binding"] = obj(dict(kind=enum("soul_fact", "record", "reference", "decision", "correction"),
    object_id=TEXT, version=POS,
    content_hash={"type": "string", "pattern": "^[a-f0-9]{64}$"}), fact_id=ID)
DEFS["evidence"] = obj(dict(id=TEXT,
    role=enum("supports", "contradicts", "unknown"), locator=TEXT), binding=ref("evidence_binding"))
DEFS['input_snapshot'] = obj(dict(as_of=TIME,
    heads=obj({}, **{k: {'anyOf': [{'type':'null'}, obj(dict(id=ID,version=POS))]}
                     for k in ('soul','data','model','plan')}), record_ids=IDS,
    references=arr(obj(dict(key=TEXT,status=enum('candidate','reviewed','released','rejected','deprecated'))))))
DEFS["decision"] = obj(dict(id=ID, author=TEXT, rationale=TEXT,
    alternatives=arr(obj(dict(option=TEXT, disposition=enum("adopt", "reject", "defer"),
                              reason=TEXT)), 1),
    evidence=arr(ref("evidence"), 1), uncertainty=TEXTS,
    safety_checks=arr(TEXT, 1), coherence=TEXT), evidence_contract={"type": "integer", "const": 2},
    input_snapshot=ref('input_snapshot'))
DEFS["weight"] = obj(dict(component_id=ID,
    emphasis=enum("primary", "supporting", "experimental", "excluded"),
    rationale=TEXT, evidence=arr(ref("evidence"), 1)),
    interval=arr({"type": "number", "minimum": 0, "maximum": 1}, 2))
DEFS["policy"] = obj(dict(id=ID, version=POS, scope=TEXT,
    dimensions=arr(TEXT, 1), principles=arr(TEXT, 1),
    change_reason=TEXT))
DEFS["hypothesis"] = obj(dict(id=ID, observation_ids=IDS,
    observation=TEXT, explanation=TEXT, alternatives=arr(TEXT, 1),
    confidence=enum("low", "medium", "high", "unknown"),
    verification=TEXT, status=enum("unverified", "supported", "challenged")))
DEFS["component"] = obj(dict(id=ID, reference_ids=arr(TEXT, 1),
    stimulus=TEXT, phase_role=TEXT, compatibility=TEXT,
    risks=TEXTS, costs=TEXTS))
DEFS["model"] = obj(dict(id=ID, version=POS,
    state=enum("FOUNDATION", "RE_ENTRY", "TRANSITION", "MODEL_MATCHED"),
    status=enum("provisional", "active"), long_term_goals=arr(TEXT, 1),
    organization=TEXT, boundaries=arr(TEXT, 1), components=arr(ref("component"), 1),
    weights=arr(ref("weight"), 1), policy=ref("policy"),
    hypotheses=arr(ref("hypothesis")), progression=TEXT, deload=TEXT,
    adjustable=TEXTS, protected=arr(TEXT, 1), coherence=TEXT,
    blind_spots=TEXTS, review_conditions=arr(TEXT, 1),
    review_window=obj(dict(starts=DAY, ends=DAY))))
DEFS['planned_segment'] = obj(dict(id=ID, repeat_index=POS), target_distance_m=NUM, target_duration_s=NUM)
DEFS["session"] = obj(dict(id=ID, date=DAY, title=TEXT,
    stimulus=TEXT, phase_role=TEXT, priority=enum("key", "supporting", "optional"),
    prescription=TEXT, requirements=TEXTS, recovery=TEXT,
    constraints=TEXTS), planned_segments=arr(ref('planned_segment')))
DEFS["plan"] = obj(dict(id=ID, version=POS, phase=TEXT,
    starts=DAY, ends=DAY, goals=arr(TEXT, 1), model_id=ID,
    model_version=POS, reference_versions=arr(TEXT, 1),
    sessions=arr(ref("session"), 1)))
DEFS["record"] = obj(dict(id=ID, provider=ID, external_id=ID,
    occurred_at=TIME, kind=enum("training", "recovery", "performance", "verified_fact"),
    basis=enum("measurement", "user_statement", "independently_verified"),
    source=TEXT, summary=TEXT, metrics=obj({}, duration_minutes=NUM,
    distance_km=NUM, rpe={"type": "number", "minimum": 0, "maximum": 10},
    sleep_hours={"type": "number", "minimum": 0, "maximum": 24}),
    uncertainty=TEXTS), planned_session_id=ID, planned_plan_id=ID, planned_plan_version=POS,
    verification=obj(dict(method=TEXT, source=TEXT, verified_by=TEXT)))
DEFS['measurement'] = obj(dict(id=ID, metric=enum('duration','distance','heart_rate','lactate','elevation','rpe','vo2max'),
    value=NUM, unit=TEXT, method=enum('manual','device_measurement','device_estimate','user_statement'),
    source=TEXT, observed_at=TIME, quality_flags=TEXTS, uncertainty=TEXTS), device=TEXT)
DEFS['segment'] = obj(dict(id=ID, order=POS, sport=TEXT,
    purpose=enum('warmup','work','recovery','cooldown','other'), repetitions=POS,
    measurement_ids=IDS, recovery_mode=TEXT), terrain=TEXT, starts_at=TIME, ends_at=TIME, planned_segment_id=ID)
DEFS['record']['properties'].update(measurements=arr(ref('measurement')), segments=arr(ref('segment')))
DEFS['intake'] = obj(dict(reading_state=enum('unknown','metadata_only','abstract','excerpt','full_text'),
    processed_scope=TEXT, hash_basis=enum('source_bytes','metadata'), permission_basis=TEXT))
DEFS['practice'] = obj(dict(kind=enum('video','schedule','session_account'), reading_scope=TEXT,
    items=arr(obj(dict(topic=enum('session','purpose','athlete_level','background'), text=TEXT,
        basis=enum('source_statement','observation','ai_inference'), locator=TEXT, attributed_to=TEXT), as_of=TEXT),1),
    unknowns=TEXTS), segments=arr(obj(dict(id=ID, order=POS,
        execution=enum('prescribed','observed','reported','unknown'), repetitions=POS,
        quantities=arr(obj(dict(metric=enum('distance','duration','pace','speed','heart_rate','lactate'),
            value=NUM, unit=TEXT))), recovery=TEXT,
        basis=enum('source_statement','observation','ai_inference'), locator=TEXT))))
DEFS["node"] = obj(dict(id=ID, version=POS, namespace=enum("public", "local"),
    tags=arr(enum("source", "claim", "protocol", "system"), 1),
    layers=arr(enum("practice", "mechanisms"), 1), title=TEXT,
    url={"type": "string", "pattern": r"^(https?://|urn:).+", "maxLength": 12000},
    authors=arr(TEXT, 1), published=TEXT, retrieved_at=TIME,
    source_type=TEXT, population=arr(TEXT, 1), locator=TEXT,
    license=TEXT, redistribution=enum("metadata_only", "permitted", "private"),
    statement=TEXT, statement_kind=enum("source_statement", "ai_extraction", "ai_inference"),
    quality=TEXT, applicability=TEXT, uncertainty=TEXTS,
    content_hash={"type": "string", "pattern": "^[a-f0-9]{64}$"}),
    excerpt=TEXT, intake=ref('intake'), practice=ref('practice'),
    source_links=arr(obj(dict(key=TEXT, relationship=enum('repost_of','derived_from'), locator=TEXT)),1))
DEFS["relation"] = obj(dict(id=ID, origin=TEXT, target=TEXT,
    kind=enum("supports", "contradicts", "implements", "targets", "compatible-with"),
    rationale=TEXT, context=TEXT, evidence=arr(ref("evidence"), 1)))
DEFS["reference_review"] = obj(dict(key=TEXT,
    disposition=enum("reviewed", "rejected"), quality=TEXT, relevance=TEXT,
    provenance_verified={"type": "boolean"}, provenance_method=TEXT,
    conflicts=TEXTS, applicability=TEXT, uncertainty=TEXTS,
    decision=ref("decision")))
DEFS["assessment"] = obj(dict(id=ID,
    readiness=enum("ready", "limited", "unknown", "stop"),
    observed_at=TIME, valid_until=TIME, record_ids=IDS,
    goal_implications=TEXT, recovery_implications=TEXT,
    missing_information=TEXTS, stop_conditions=TEXTS,
    decision=ref("decision")))
DEFS["assessment"]["properties"]["soul_dependency"] = obj(dict(
    version=POS, field_paths=arr(enum("goals", "constraints", "preferences", "unknowns", "statements")),
    fact_ids=IDS, input_hash={"type": "string", "pattern": "^[a-f0-9]{64}$"}))
DEFS["adjustment"] = obj(dict(expected_version=POS, session_id=ID,
    assessment_id=ID, action=enum("reduce", "postpone", "substitute", "cancel", "protect"),
    original_stimulus=TEXT, goal_effect=TEXT, recovery_effect=TEXT,
    follow_up=TEXT, replacement=ref("session"), decision=ref("decision")))
DEFS["research"] = obj(dict(id=ID,
    trigger=enum("initial_gap", "coverage_gap", "conflict", "stale", "retraction",
                 "phase_mismatch", "user_request", "valuable_update"),
    question=TEXT, query=TEXT, public_terms=arr(TEXT, 1),
    private_context_excluded={"type": "boolean", "const": True},
    from_date=DAY, to_date=DAY, source_scope=arr(enum("crossref"), 1),
    local_terms=arr(TEXT, 1), max_requests={"type": "integer", "minimum": 1, "maximum": 5},
    max_results={"type": "integer", "minimum": 1, "maximum": 20},
    max_bytes={"type": "integer", "minimum": 1000, "maximum": 1000000},
    token_budget=POS, stop_condition=TEXT,
    decision=ref("decision")), round_binding=obj(dict(round_id=ID, question_id=ID)))
DEFS["envelope"] = obj(dict(request_id=ID, session_id=ID, at=TIME,
    action=TEXT, payload={"type": "object"}))


def extended(base, **fields):
    original = DEFS[base]
    return {**original, "properties": {**original["properties"], **fields},
            "required": original["required"] + list(fields)}


NULL = {"type": "null"}
STAMP = {"created_at": TIME, "session_id": ID}
MODEL_LOCATOR = {'anyOf': [NULL, obj(dict(id=ID, version=POS))]}
REVIEW_WINDOW = {'anyOf': [NULL, obj(dict(starts=DAY, ends=DAY))]}
HASH = {'type':'string', 'pattern':'^[a-f0-9]{64}$'}
DEFS['model_change'] = obj(dict(id=ID, base_model=MODEL_LOCATOR, target_model=ref('model'),
    change_type=enum('initial_creation','parameter_revision','component_revision','structural_revision','model_rebuild'),
    observation_ids=IDS, observations=arr(TEXT,1), alternatives=arr(TEXT,1), retained_principles=TEXTS,
    challenged_hypotheses=TEXTS, impact_on_pinned_plan=TEXT, risk_tier=enum('normal','safety'),
    review_window=REVIEW_WINDOW, confirmation_required={'type':'boolean','const':True},
    evidence=arr(ref('evidence'),1), unknowns=TEXTS), safety_reason=TEXT,
    reflection_refs=arr(obj(dict(id=ID,version=POS))))
DEFS['model_change_state'] = extended('model_change', version=POS,
    status=enum('proposed','deferred','rejected','cancelled','superseded','applied'),
    decision_id=ID, creation_decision_id=ID, input_snapshot=ref('input_snapshot'),
    observation_versions=arr(obj(dict(id=ID,correction_version={'type':'integer','minimum':0}))),
    previous_model={'anyOf':[NULL,ref('model')]}, changed_fields=TEXTS, content_hash=HASH, **STAMP)
DEFS['model_change_state']['properties'].update(applied_model=MODEL_LOCATOR, confirmation_id=ID,
    reason=TEXT,due_at=TIME,superseded_by=obj(dict(id=ID,version=POS)))
DEFS['confirmation_message'] = obj(dict(source=TEXT, at=TIME, text=TEXT))
DEFS['model_confirmation_state'] = obj(dict(id=ID,version=POS,
    status=enum('confirmed','consumed','revoked'), proposal_id=ID, proposal_version=POS,
    content_hash=HASH, base_model=MODEL_LOCATOR, presentation=ref('confirmation_message'),
    response=ref('confirmation_message'), decision_id=ID, creation_decision_id=ID, **STAMP), reason=TEXT)
DEFS['reflection'] = obj(dict(id=ID, observation_ids=IDS, claim=TEXT,
    evidence=arr(ref('evidence'), 1), confidence=obj(dict(level=enum('low','medium','high','unknown'), reason=TEXT)),
    affected_model_components=IDS, proposed_change=TEXT, horizon=TEXT, requires_confirmation={'type':'boolean'}))
DEFS['reflection_state'] = extended('reflection', version=POS,
    status=enum('proposed','deferred','rejected','superseded'), decision_id=ID, creation_decision_id=ID,
    input_snapshot=ref('input_snapshot'), observation_versions=arr(obj(dict(id=ID, correction_version={'type':'integer','minimum':0}))),
    **STAMP)
DEFS['reflection_state']['properties'].update(reason=TEXT, due_at=TIME,
    superseded_by=obj(dict(id=ID, version=POS)))
DEFS['research_question'] = obj(dict(id=ID, question=TEXT, public_terms=arr(TEXT,1),
    private_context_excluded={'type':'boolean','const':True}, reference_ids=TEXTS,
    priority=enum('high','normal','low'), priority_reason=TEXT,
    status=enum('open','deferred','resolved','dismissed'), due_at=TIME,
    research_ids=IDS, reason=TEXT), merge_into=obj(dict(id=ID,version=POS)))
DEFS['research_question_state'] = extended('research_question',version=POS,decision_id=ID,**STAMP)
DEFS["soul_state"] = extended("soul", id=ID, version=POS, decision_id=ID, **STAMP)
DEFS['soul_state']['properties']['change_reviews'] = arr(ref('soul_change_review'))
DEFS["record_state"] = extended("record", **STAMP)
DEFS["decision_state"] = extended("decision", version=POS, **STAMP)
DEFS["assessment_state"] = extended("assessment", version=POS, **STAMP)
DEFS["assessment_state"]["properties"]["stale_after_record"] = ID
DEFS["data_state"] = obj(dict(id=ID, version=POS, record_count={"type": "integer", "minimum": 0},
    latest_records=arr(ref("record_state")),
    current_readiness={"anyOf": [NULL, ref("assessment_state")]}, ability=TEXT, record_index=TEXT, **STAMP),
    capacity_assessment=obj(dict(observations=arr(TEXT, 1), interpretations=TEXTS,
        unknowns=TEXTS, record_ids=arr(ID, 1), decision_id=ID, assessed_at=TIME)),
    activity_count={'type':'integer','minimum':0}, execution_revision=ID, correction_revision=ID)
DEFS["model_state"] = extended("model", decision_id=ID,
    previous_version={"anyOf": [NULL, POS]}, change={"type": "object"}, **STAMP)
DEFS["session_state"] = extended("session", original=ref("session"),
    status=enum("planned", "adjusted", "cancelled", "protected", "completed"),
    record_ids=IDS, adjustments=arr({"type": "object"}))
DEFS['session_state']['properties'].update(execution_outcome=enum('not_reported','partial','completed','aborted','skipped','unknown'),
    activity_ids=IDS, outcome_history=arr({'type':'object'}))
DEFS['activity_state'] = obj(dict(id=ID,version=POS,record_ids=arr(ID,1),
    plan_id={'anyOf':[NULL,ID]}, planned_session_id={'anyOf':[NULL,ID]},decision_id=ID,**STAMP))
DEFS["plan_state"] = extended("plan", decision_id=ID, change_ids=IDS, **STAMP)
DEFS["plan_state"]["properties"]["sessions"] = arr(ref("session_state"), 1)
DEFS['correction_state'] = obj(dict(id=ID, version=POS, replacement=ref('record'),
    reason=TEXT, decision_id=ID, **STAMP))
DEFS['measurement_selection_state'] = obj(dict(id=ID, version=POS, activity_version=POS,
    selections=arr(obj(dict(record_id=ID, correction_version={'type':'integer','minimum':0},
    measurement_ids=arr(ID,1))),1), reason=TEXT, decision_id=ID, **STAMP),
    accounting=obj(dict(occurred_at=TIME, reason=TEXT)),
    accounting_sources=arr(obj(dict(record_id=ID, correction_version={'type':'integer','minimum':0})),1))
DEFS["weekly_report"] = obj(dict(id=ID, status=enum("FINAL"), week_start=DAY,
    week_end_exclusive=DAY, timezone=TEXT, cutoff=TIME, record_ids=IDS,
    records=arr(ref("record_state")), plans=arr(ref("plan_state")),
    model={"anyOf": [NULL, ref("model_state")]}, soul={"anyOf": [NULL, ref("soul_state")]},
    data={"anyOf": [NULL, ref("data_state")]}, feedback=TEXTS, evaluation=TEXT, **STAMP))
DEFS["event"] = obj(dict(request_id=ID, session_id=ID, at=TIME, action=TEXT,
    payload={"type": "object"}, result={"type": "object"},
    prev_hash={"type": "string", "pattern": "^[a-f0-9]{64}$"}))

SCHEMA = {"$schema": "https://json-schema.org/draft/2020-12/schema",
          "$id": "urn:stateful-athlete-coach:domain:1", "$defs": DEFS}


def timestamp(value):
    try:
        result = datetime.fromisoformat(value.replace("Z", "+00:00"))
        if result.tzinfo is None or result.utcoffset() is None:
            raise ValueError("timezone required")
        return result
    except (ValueError, AttributeError) as exc:
        raise ValidationError("invalid timezone-aware timestamp: " + str(value)) from exc


def validate(value, schema, path="$"):
    if isinstance(schema, str):
        schema = DEFS[schema]
    if "$ref" in schema:
        return validate(value, DEFS[schema["$ref"].split("/")[-1]], path)
    if "anyOf" in schema:
        for choice in schema["anyOf"]:
            try:
                return validate(value, choice, path)
            except ValidationError:
                pass
        raise ValidationError(f"{path}: does not match any allowed shape")
    kind = schema.get("type")
    checks = {"object": lambda x: isinstance(x, dict), "array": lambda x: isinstance(x, list),
              "string": lambda x: isinstance(x, str), "boolean": lambda x: type(x) is bool,
              "integer": lambda x: type(x) is int,
              "number": lambda x: type(x) in (int, float) and math.isfinite(x),
              "null": lambda x: x is None}
    if kind and not checks[kind](value):
        raise ValidationError(f"{path}: expected {kind}")
    if "enum" in schema and value not in schema["enum"]:
        raise ValidationError(f"{path}: invalid choice {value!r}")
    if "const" in schema and value != schema["const"]:
        raise ValidationError(f"{path}: must equal {schema['const']!r}")
    if kind == "object":
        props = schema.get("properties", {})
        missing = set(schema.get("required", [])) - value.keys()
        extra = value.keys() - props.keys() if schema.get("additionalProperties") is False else set()
        if missing or extra:
            raise ValidationError(f"{path}: missing={sorted(missing)}, unexpected={sorted(extra)}")
        for key, item in value.items():
            if key in props:
                validate(item, props[key], f"{path}.{key}")
    if kind == "array":
        if len(value) < schema.get("minItems", 0):
            raise ValidationError(f"{path}: too few items")
        for i, item in enumerate(value):
            validate(item, schema["items"], f"{path}[{i}]")
    if kind == "string":
        if not schema.get("minLength", 0) <= len(value.strip()) <= schema.get("maxLength", 1000000):
            raise ValidationError(f"{path}: invalid text length")
        if "pattern" in schema and not re.search(schema["pattern"], value):
            raise ValidationError(f"{path}: invalid identifier/pattern")
        if schema.get("format") == "date-time":
            timestamp(value)
        if schema.get("format") == "date":
            try:
                if date.fromisoformat(value).isoformat() != value:
                    raise ValueError()
            except ValueError as exc:
                raise ValidationError(f"{path}: invalid date") from exc
    if kind in ("number", "integer"):
        if value < schema.get("minimum", -math.inf) or value > schema.get("maximum", math.inf):
            raise ValidationError(f"{path}: out of range")
    return value
