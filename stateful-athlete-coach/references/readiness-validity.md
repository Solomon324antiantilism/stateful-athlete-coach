# Soul dependency validity (P1)

Existing commands remain available. New assessments may declare `soul_dependency`:
`version`, `field_paths`, `fact_ids`, `input_hash`. Field paths are top-level Soul keys:
goals, constraints, preferences, unknowns, statements. Fact IDs select individual
statements. Hash canonical UTF-8 JSON (sorted keys, compact separators) of
`{"fields": {selected fields}, "facts": {selected fact IDs: full facts}}` using SHA-256.
The write transaction verifies the version and hash. Do not regenerate a hash merely
to force an obsolete assessment through.

Soul may contain `safety_constraints`: id, status (active/unknown/cleared), reason,
clearance_source. Cleared entries additionally require clearance_basis set to
athlete_reported_clinician and clearance_record_ids pointing to independently_verified
verified_fact records. Preserve IDs when clearing. The host must actually verify the
athlete's clinical evidence; structured fields alone do not prove medical clearance.

`context.validity` explains Soul/dependency validity. It is not medical clearance or
a substitute for checking valid_until against caller time. An invalid assessment
cannot authorize ordinary adjustment. Protective cancel/protect/postpone can use the
latest known assessment; existing stop-level rules permit only cancel/protect.
Plan adjustments save the evaluated validity snapshot. Historical inputs remain
available via the assessment decision's input snapshot and immutable Soul versions.

Legacy assessments without dependencies use the recorded Soul version conservatively.
Missing provenance is unknown. No historical metadata is fabricated. Physical layout
remains 1; new software reads old data, but old software may reject the added fields.

`update_soul.change_reviews` optionally classifies changed top-level fields. Each item
contains field, before_hash, after_hash, impact (unrelated/readiness/unknown), rationale.
Hashes bind canonical JSON values to this exact update. Undeclared semantic changes
require review, including preferences. Explicit dependencies still invalidate when
changed, regardless of an unrelated classification. Current safety is always checked.
Each intermediate Soul version is considered; reverting text does not erase a prior
unreviewed change. Field classifications are AI judgments, not code-derived science.

`context.validity.temporal_status=not_checked` makes clear that context checks dependency
validity only. Adjustment snapshots include checked_at and current/expired temporal
status, plus new_observation when relevant. The assessment expiry remains mandatory for
ordinary actions. Protective actions preserve invalidity reasons in plan history.
