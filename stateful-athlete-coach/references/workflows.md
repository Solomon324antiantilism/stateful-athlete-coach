# State-changing workflows

## Initialize

1. Establish the explicit private directory, timezone, current goals, constraints,
   expressed preferences, data provenance, unknowns and conflicting statements.
   Ask only for material unknowns. `initialize` accepts a Soul and a reasoned
   decision referencing the provided fact IDs. It records no fictional history.
2. Import available raw observations with `log_training`. A performance result is
   a dated observation, never proof of current ability after a break.
3. Search local Reference. The two shipped sources are a small starting index,
   not sufficient evidence for every sport/goal. Import reviewed material as
   candidate nodes, then complete `review_reference`; add justified graph edges.
4. AI compares methods/components and emits `create_model_change`: provisional FOUNDATION,
   RE_ENTRY or TRANSITION is valid. Include goals, organizing logic, evidence,
   weights, uncertainty, assumptions, progression/deload and review triggers.
   Display the fixed proposal; only after an explicit athlete reply record
   `confirm_model_change`, then apply through `approve_model_change`. Even initial
   or provisional models require confirmation. No confirmation means no model.
5. After confirmed application, `plan_phase` publishes the first schedule with explicit model/reference pins,
   phase dates, stimulus, importance, requirements, recovery and constraints.

## Log and adjust

`log_training` accepts both objective measurements and subjective responses with
explicit provenance. Metrics are observations; they do not calculate a hidden
readiness score. Up to 12 recent records enter current Data. Larger historical
queries use indexed raw records when needed for a strategic question.

`update_data` records an AI-authored current ability summary with separate
observations, interpretations and unknowns, resolvable raw-record IDs and a
decision. It updates Data only, not the model or plan. It does not treat an old PB
as current capacity. Any new raw observation marks an existing readiness
assessment stale; reassess before a subsequent adjustment.

`log_training` preserves an observation only. Its optional `planned_plan_id` /
`planned_session_id` pair is an intent hint. Use `link_execution` to associate
sources to an Activity and an exact plan/session, or an unplanned Activity.
`set_execution_outcome` records the explicit athlete report, separately from the
schedule; legacy completed means unknown. Completion
is never inferred from a proposal, an elapsed calendar date, or a weekly report.

AI writes `assess_readiness` using current observations and identifies missing
information, implications for goals/recovery and stop conditions. Its validity
window must be no longer than 48 hours; this is an engineering freshness ceiling,
**not a medical clearance rule**. A shorter period may be required. A ready
assessment cannot carry unresolved readiness information.

`adjust_session` requires the latest unexpired assessment, current plan version,
original effective stimulus, alternatives in a decision, goal/recovery effects,
follow-up and a replacement prescription. `stop` permits cancel/protect only;
`unknown` permits postpone/cancel/protect. Completed/closed sessions cannot be
rewritten. Cancellation never schedules make-up work. Non-numeric prescriptions
and compatibility judgments must be checked by the host AI; schema validation
does not prove training safety.

## Strategic review and next phase

Use `context --task strategic`, targeted raw records and source/decision history.
AI must explain observations versus hypotheses and competing explanations.
`create_model_change` proposes the next version of the same model ID; weights/policy changes must
increment the policy version and give a new reason. Normal changes must occur
inside the review window already adopted in the existing model. The supplied
window must match it exactly; ordinary chats cannot open a new window. A new
model version records its next review window. AI must justify that schedule
from the phase and evidence.
If the window was missed, an overdue review may use the original adopted window
plus an explicit `late_reason`; this does not allow moving a review earlier.

Obtain explicit confirmation of the fixed proposal before `approve_model_change`.
Significant safety evidence plus a cannot-wait reason and explicit confirmation can
override the model window. Session protection runs independently through the
existing readiness/adjustment workflow and never waits for model confirmation.
Model application does not itself protect or migrate sessions; the old phase
preserves its model/reference pins. To adopt a new model
in a new phase, close unresolved old sessions with explicit decisions, then call
`plan_phase` with a new plan ID and `expected_version` of the old plan. A phase is
bounded to 84 sessions so the daily context does not become the entire season.
This is an implementation capacity limit, not a training recommendation.

Operational change history is append-only in `decision/plan_changes.jsonl` and
the immutable event store. No route regenerates an existing plan from scratch.

## Weekly historical review

`review_week` uses an ISO week, timezone-aware cutoff, feedback and contemporary
evaluation. FINAL is allowed only after the week has ended in the athlete's
timezone. It includes records known by cutoff, phase snapshots that intersect
that week, model/Soul/Data snapshots, source versions, adjustments and session ID.
Late-arriving observations are not silently inserted into an old FINAL.

One FINAL per week is enforced. A repeat returns the original report, even if the
caller supplies different prose. `correct_report` creates a linked new record
with independently verified record IDs. It never edits the original.

Do not use reports as planning, model, weight or Soul/Data evidence. If discussion
reveals a factual correction, check the underlying source or ask the athlete to
verify the observation; enter it with `kind=verified_fact`,
`basis=independently_verified`, and explicit verification metadata. Only that
new record may enter a decision. Merely relabelling a report is not verification.
