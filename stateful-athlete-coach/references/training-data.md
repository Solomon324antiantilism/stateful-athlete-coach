# P2 training observations, correction and summaries

Raw `log_training` records remain immutable. Optional `measurements` describe actual
observations: id, metric, value, unit, method, source, observed_at, quality_flags,
uncertainty and optional device. Methods distinguish manual, device_measurement,
device_estimate and user_statement. AI interpretations belong in Data assessments,
not disguised as measured values. Missing measurements remain absent.

Supported metric/unit pairs: duration s/min, distance m/km, heart_rate bpm,
lactate mmol/L, elevation m, rpe 0-10, vo2max ml/kg/min. Only distance and duration
are additive. A zero supplied by a source is preserved; an absent measurement is unknown.

Optional ordered `segments`: id, order (consecutive from 1), sport, purpose
(warmup/work/recovery/cooldown/other), repetitions, measurement_ids, recovery_mode,
optional terrain and paired starts_at/ends_at. These are actual observations. Measured
values represent the segment total and are never multiplied by repetitions. A planned
prescription is not a measurement. Timed segments cannot overlap or be out of order.

Plan sessions optionally define `planned_segments` (id, repeat_index, optional
target_distance_m/target_duration_s). An actual segment's `planned_segment_id`
references the record's explicit planned_plan_id/planned_session_id and optional
planned_plan_version. If omitted, the original plan version 1 is used. The explicit
version is part of the immutable record identity. `effective-record` returns segment_comparison: planned, matched, missing,
unmatched. Missing means no corresponding segment observation, never skipped or zero.
Corrections must preserve whether planned_plan_version was present as well as its value;
omitting it and explicitly writing 1 have the same comparison meaning but are different
record identities. During session adjustment, omit planned_segments to preserve them;
use an explicit empty array to remove them from the new plan version.
The comparison uses the pinned version, which may differ from the current prescription.
Existing text-only plans remain valid.

`correct_record` payload: record_id, expected_version (0 before first correction),
replacement (complete record), reason, decision. Source identity, kind and plan intent
cannot change through correction. The original record and all corrections remain.
Use `effective-record <record_id>` to inspect raw/current values, correction version
and responsible decision. Corrections invalidate current readiness and previous
measurement selections. Re-importing the original source remains idempotent.
The effective-record result includes correction_binding for the exact correction
version. To cite corrected information in a new decision, use evidence ID
`correction:<record_id>` with that complete binding. A `record:<record_id>` citation
continues to resolve to the immutable original. Never remove or replace a historical
binding with the latest correction.

`select_activity_measurements` payload: activity_id, expected_activity_version,
expected_version (selection version, initially 0), selections, reason, decision.
Each selection supplies record_id, correction_version, measurement_ids. Sources must
already belong to that Activity. One metric cannot combine competing source records.
Within a source, multiple values of the same metric must describe distinct segments;
whole-activity totals cannot be added to segment totals. Partial segment selections
remain partial observed coverage, never a complete workout assertion.

`summarize-training --start <aware timestamp> --end <aware timestamp>` is read-only.
The half-open window assigns the whole Activity to its accounting.occurred_at, not
report weeks or arrival times. Selection accepts optional accounting {occurred_at,
reason}; differing effective source times require it, while unanimous times supply
the default. Output declares whole_activity allocation, never segment-time splitting.
There is no invented proportional allocation of cross-midnight workouts. Output gives
calculation version, normalized selected distance/time, source IDs and versions,
unresolved activities/unlinked observations and explicitly partial/unknown coverage.
No selected value means null, not zero training. New sources or corrections require
a new reviewed selection. Legacy flat metrics remain readable but are not silently
promoted to selected measurements.

Each new selection pins correction versions for all Activity sources used to establish
accounting, including sources not chosen for a metric. Any source correction requires
review; pre-contract selections without this dependency snapshot are unresolved.

Corrections and selections use immutable versioned objects in SQLite layout 1. No DDL
migration or historical rewrite occurs. All commands use existing transaction, input
snapshot, event-chain and replay rules. FINAL reports and model/plan pins are unchanged.
Summaries deliberately inspect history; this is not the bounded daily context route.
