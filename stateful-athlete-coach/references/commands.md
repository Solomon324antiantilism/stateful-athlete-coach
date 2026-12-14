# Command contracts

All commands run from the installed skill directory with Python 3.10+.
Windows users should select a real interpreter; the WindowsApps alias may not
be installed. The package has no runtime pip dependencies.

```text
python scripts/coach.py --workspace <private-dir> apply <envelope.json>
python scripts/coach.py --workspace <private-dir> context [--session s1] [--strategic]
python scripts/coach.py --workspace <private-dir> context --task daily --max-bytes 32768 --as-of 2026-10-26T09:00:00+08:00
python scripts/coach.py --workspace <private-dir> context --task session --session s1
python scripts/coach.py --workspace <private-dir> read-object plan phase-one --version 1
python scripts/coach.py --workspace <private-dir> search beginner recovery
python scripts/coach.py --workspace <private-dir> reference public:nhs-c25k@1
python scripts/coach.py --workspace <private-dir> records --from-date 2026-10-01 --to-date 2026-10-22 --limit 50
python scripts/coach.py --workspace <private-dir> audit [--decision decision-id]
python scripts/coach.py --workspace <private-dir> repair
python scripts/coach.py --workspace <private-dir> run-research research-id --session-id chat-id --at 2026-10-22T18:00:00+08:00
python scripts/coach.py --workspace <private-dir> export-registry <public-metadata.json>
python scripts/coach.py prepare-import <node-metadata.json> <authorized-source.pdf> <candidate.json>
python scripts/coach.py export-schemas <domain.schema.json>
```

Task context (`--task daily|session|weekly|strategic|reference`) measures the complete UTF-8 JSON stdout,
including the final LF, against `--max-bytes` (positive integer, default 32768).
`budget.used_bytes` is the actual size; the byte/4 token estimate is advisory.
Required safety information is never truncated: if it cannot fit, stdout is
empty, exit status is 2, and a separate stderr JSON diagnostic (at most 4096
bytes) returns `budget_exceeded`, `requested_bytes`, and `required_bytes`.
All Soul text, including unclassified preferences, remains required. Optional
omitted model hypotheses have counts and exact version locators
in `missing_sections`; absent data and task exclusions are separately marked.
The legacy context entry remains compatible and does **not** guarantee a byte
budget. `--task` and legacy `--strategic` cannot be combined.

`--as-of` defaults to the current clock; daily dates use the workspace timezone.
Validity is evaluated at that time without rewriting historical readiness.
Daily includes every session on that date; session requires a known ID.
Indexes are not proof that their sources have been read. `read-object` accepts
soul, data, model, plan, activity, reflection, model_change and model_confirmation.
Each read requires an exact positive version. An unknown version never falls back to the latest. It returns the full object and its
canonical content hash, explicitly outside the task context byte budget.

`weekly` requires `--from-date YYYY-MM-DD --to-date YYYY-MM-DD`, inclusive in
the workspace timezone. It returns authoritative training summary and effective
recovery observations with exact correction bindings, never report prose. Date
membership follows corrected timestamps; originals remain available through
`effective-record`. Summary details have a 20-item window with omitted counts
and deep-read commands. Recovery windows start at 20 entries and grow with
`--max-bytes` (`max(20, max_bytes // 2048)`); their continuation retries the same
effective date window with a larger budget. This can discover corrected-in
records that a raw-date `records` query would miss. The final byte check still
applies, and may require another larger budget for unusually long records.
`strategic` selects the latest model while keeping the active plan's model pin
explicit; a bounded model-version index leads to exact historical hypotheses.
`reference` requires no Soul and uses no athlete heads. It exposes at most 50
source locators/statuses and 20 pending research question locators; source prose
and private reviews are not included. Use relevant `search`/`research-queue`
queries beyond that window; this is a selection index, not an exhaustive listing.
All index omissions distinguish `index_window` from `budget_omitted`.

## Reflection proposals (P4)

`create_reflection` takes `{reflection, decision}`. The reflection includes an
ID, raw `observation_ids`, `claim`, bound `evidence`, qualitative `confidence`
(`level` and `reason`), `affected_model_components`, `proposed_change`, `horizon`
and boolean `requires_confirmation`. The decision carries the analysis-time
`input_snapshot`. Evidence follows the existing source contracts; Weekly Reports
cannot be observations or evidence. The engine binds exact evidence versions,
stores original observation correction versions, and starts status `proposed`.

`review_reflection` takes `reflection_id`, `expected_version`, `disposition`,
`reason`, and `decision`. `deferred` additionally requires a future `due_at`;
`superseded` requires `superseded_by: {id, version}` naming an existing current
proposal version. `rejected` takes neither field. Self/cyclic successors,
stale versions and reopening rejected/superseded proposals are rejected atomically.
Each review appends a version; original claim, evidence and analysis snapshot
stay unchanged. These actions do not change Soul/Data/Model/Plan heads.
There is no accepted/applied state or model approval action in P4.

`context --task strategic` shows pending proposal locators, never adopted facts.
Its proposal window expands with the byte budget; omitted proposals have an
explicit continuation. `read-object reflection ID --version N` returns the exact
historical proposal and a separate current-input-change indication. Corrections
or changed training heads can flag reanalysis without rewriting original evidence.
Immutable JSON versions are projected under `reflections/<id>/<version>.json`;
repair/retry and audit use the existing transaction and projection mechanism.

The canonical machine-readable contract is [domain.schema.json](../schemas/domain.schema.json).
Definitions `command_<route>` specify exact command payloads; `$defs.envelope`
specifies the wrapper. `schema.py` is the schema source and the export is tested
for equality. Unknown fields, empty required text, invalid timestamps, future
observations, non-finite metrics and unknown reference IDs are rejected.

Envelope example (a complete runnable file exists at
[initialize.json](../examples/initialize.json)):

```json
{
  "request_id": "unique-operation-id",
  "session_id": "current-conversation-id",
  "at": "2026-10-22T18:00:00+08:00",
  "action": "log_training",
  "payload": {"record": {"...": "See the record schema; this fragment is explanatory only"}}
}
```

Use real timezone offsets and session IDs. Command times must be monotonic within
a workspace; historical observations retain their own earlier `occurred_at`.
Stable external identities are `(provider, external_id)`. An exact record replay
is a no-op even under a new command ID; conflicting content under that identity
is rejected. Cross-provider duplicates need AI reconciliation before ingestion;
the tool does not assume similar distance/time proves the same activity.

Evidence identifiers are `soul:<fact-id>`, `record:<record-id>`,
`ref:<namespace>:<node-id>@<version>` or `decision:<decision-id>`. Each must resolve.
`report:` identifiers are forbidden. All references used in new models must have
completed AI review. Candidate sources may only be cited in reference reviews.

`initialize` writes Soul/Data, not a fabricated model. Follow with reference
import/review and AI-authored model proposal, explicit confirmation and application, then `plan_phase`. See the
[synthetic scenario](../examples/scenario.py) for complete payload constructors;
do not copy synthetic content into a real athlete workspace.

API use: `Engine(path).apply(envelope)`, `context(session_id=None, strategic=False)`,
`search(terms, limit=12)`, `audit(decision_id=None)`, `repair()`, `close()`.
CLI returns JSON to stdout, errors to stderr with exit code 2. Library exceptions
are `ValidationError`, `Conflict`, and SQLite/filesystem errors. After an I/O error
the canonical transaction may have committed: retry the *same envelope*.

Schema version is 1. Records, decisions, model/plan versions, registry snapshots
and reports are immutable rows. New incompatible database layouts require an
explicit migration, backup and validation; do not edit existing tables ad hoc.
# Execution commands (T05)

All decision-bearing commands also carry the input snapshot described below.
`log_training` stores immutable observations only. Optional hints must pair
`planned_plan_id` with `planned_session_id`; the target must exist, but may be
cancelled or historic. A hint never completes a lesson, creates an Activity or
changes the plan. Recovery observations cannot use hints.

`link_execution` payload:

```json
{
  "activity_id": "run-1", "expected_activity_version": 0,
  "record_ids": ["watch-1", "manual-1"],
  "plan_id": "phase-one", "session_id": "s1", "expected_plan_version": 1,
  "decision": {"...": "full decision including input_snapshot"}
}
```

First Activity expects version 0; later appends expect the current version. For
an unplanned Activity omit all three plan fields. A raw record belongs to at
most one Activity. Duplicate imports return canonical record_id; use that ID.
Appends retain existing sources. An identical source set saves the decision but
does not increment Activity/plan or double count. Reassignment and allocation
across lessons are unsupported. Source measurements remain separate: no combined
duration/distance is generated. Data.record_count counts raw sources;
activity_count counts distinct Activities. Execution changes increment Data.

`set_execution_outcome` requires `plan_id`, `session_id`,
`expected_plan_version`, `outcome`, `record_ids`, `basis: "user_statement"`,
`report` (explicit athlete report), and full `decision`. Partial/aborted/completed
need at least one source already linked to this lesson. Skipped requires no
associated execution. Not_reported is the initial state, unchanged by time or
raw records. Unknown can record an explicit correction/uncertainty. Correcting
completed/aborted/skipped requires `correction_reason`. When a late source
contradicts skipped, explicitly correct to unknown, then link and report actual
execution. Software cannot prove that a host truthfully captured a user report.

Schedule and execution_outcome are independent. Operational adjustment cannot
reopen terminal outcomes. Safety review protects remaining lessons. Late sources
can append after completed; explicit outcome corrections append a new plan
version and outcome_history. FINAL reports never change. Unique plan IDs prevent
same-session-ID confusion across phases. Updating historic execution does not
replace Active Plan. Context displays associated Activities.

SQLite layout stays 1; Activities reuse immutable versioned objects. No physical
migration or automatic athlete database rewrite is needed. Old objects, requests
and FINAL files stay byte-for-byte unchanged. Legacy completed displays
schedule_status closed / execution_outcome unknown / legacy/no_explicit_confirmation.
Old hint-only records can be explicitly associated later. New hint pairs and
explicit reports replace old convenience behavior; old committed requests still
replay. Any future physical migration must use SQLite backup API for a consistent
WAL snapshot and migrate a separate copy, never copy just a live main DB file.

# Decision input snapshots (T04.2)

Read `context` before analysing a proposal and preserve its `input_snapshot` in
the decision. It contains `as_of`, `heads` (Soul/Data/Model/Plan id + version, or
null for absent), `record_ids`, and `references` (key + status). Context returns
four absent heads before initialization. Its as_of is the last known event time
(epoch for a new workspace), not a claim that current readiness is valid.

New decisions require this field. Athlete analysis actions must declare all four
heads; Soul updates require Soul. Other decisions declare the objects actually
read, with Soul required when cited. Include every referenced raw record and
source from the proposal, adding older records or other sources read through
`records` / `reference` to the snapshot. Candidate source reviews may declare
candidate status. Source status is checked as well as its immutable version key.

The write transaction checks idempotent request replay before checking inputs.
Changed relevant inputs raise StaleInputs; the CLI returns exit 2 with
`error: stale_inputs` and `differences` (input/expected/actual). No partial state
is committed. Reread and reanalyse, then submit a new request; do not only refresh
the snapshot to bypass the conflict. An identical committed envelope retries
with the same request ID, including after file publication failure. Historical
requests without snapshots can still replay. Legacy objects remain unchanged.
Unrelated source imports do not cause a global conflict. Snapshots can validate
declared reads but cannot prove what a host model actually considered.

# Versioned decision evidence (T04.1)

New saved decisions use `evidence_contract: 2`. Each evidence entry retains
`id`, `role` and `locator` and has a `binding` containing `kind`, `object_id`,
`version`, `content_hash`; Soul facts additionally have `fact_id`.
Kinds: `soul_fact`, `record`, `reference`, `decision`. Reference object IDs reuse
`namespace:id@version`; immutable records and decisions use version 1.

Omitting binding is accepted as a convenience on input and locks the reference
inside the committing transaction. Explicit bindings are validated exactly;
invalid identity/version/fact/hash rejects the whole transaction. On initialize
and update_soul, shorthand Soul references mean the proposed new Soul; an
explicit binding may reference an existing older version. Content hashes are
SHA-256 of UTF-8 canonical JSON (sorted keys, compact separators, no ASCII
escaping): the complete Soul fact including provenance, or the complete stored
record/reference/decision. A reference binding hash is distinct from the source
document's own content_hash.

`audit --decision ID` adds `resolved_evidence`, including binding and original
content. Historical reference resolution reports current_source_status even if
the source is now deprecated. Legacy decisions remain byte-for-byte unchanged;
unique event-sequence recovery returns `legacy/recovered`, otherwise
`legacy/unresolved` with a reason. Timestamp ties never select current Soul.
Database layout remains 1; no physical migration is needed. New decision files
contain the saved bound decision. Old decision/event/report files are preserved.
## Model proposals and confirmation

`apply` action `create_model_change` accepts `proposal` and an audited `decision`.
Use `export-schemas` for the exact payload. The proposal contains a complete target
model, exact `base_model` (null for initial creation), explained change classification,
observations/evidence/alternatives, retained principles, challenged hypotheses,
plan impact, risk, adopted review window, unknowns and `confirmation_required: true`.
Safety proposals also require a cannot-wait `safety_reason`. Operational adjustments
continue through their existing workflow and are not model changes.

Creation returns `proposal_id`, version, status and fixed-content hash. It changes
no training heads and grants no authority to apply. Read the full historical object
with `read-object model_change <id> --version N`; strategic task context contains
only a bounded pending index and dependency validity. Read an indexed object before
claiming its evidence was reviewed. The initial proposal can be read before any
model exists. Daily/session context excludes these proposal indexes.

`confirm_model_change` takes `proposal_id`, `expected_version`, `content_hash`,
`presentation` and `response` (each with source locator, timestamp and text), and
an audited decision. Record the real explicit reply only after showing the fixed
content; source locators for display and reply must differ. A reply source is used
only once, and a proposal has at most one unconsumed confirmation. The returned
`confirmation_id` is a single-use local authorization receipt, not authentication.

`approve_model_change` takes proposal ID/version, confirmation ID, `expected_model`
(null initially, otherwise exact ID/version), and decision; overdue ordinary
application needs `late_reason`. Inputs must still match the saved proposal.
Application writes the model, consumes confirmation and marks the proposal applied
atomically; it never migrates the plan. Identical request retries recover the same
result; a new request cannot reuse the consumed receipt. Read exact confirmation
history with `read-object model_confirmation <id> --version N`.

`review_model_change` takes proposal ID, `expected_version`, `disposition`,
`reason` and decision. Use `deferred` with a future `due_at`, `rejected`,
`cancelled`, or `superseded` with an existing exact `superseded_by: {id, version}`.
Self-links and supersession cycles are rejected. Each disposition appends history
and revokes outstanding authorization atomically. Terminal proposals cannot reopen.
The due date is a review reminder, not automatic adoption. A deferred proposal
needs a fresh explicit reply bound to its new version before any application.

`revoke_model_confirmation` takes confirmation ID, `expected_version`, `reason`
and decision. It revokes only unused authorization, leaving the proposal intact.
Reconfirmation needs a new explicit reply source; the revoked receipt stays invalid.
Changed analysis inputs require a newly analysed successor proposal, even if its
target is unchanged. Stale proposals may still be disposed of using a current
decision snapshot. Restoring old principles requires a new proposal, current usable
evidence, new confirmation and a subsequent model version; no historical deletion
or backward head movement is supported.

New `build_model`/`review_phase` direct requests are rejected with migration guidance.
Historical objects/events remain readable; an identical already-committed legacy
request returns its old result without writing a new model or inventing consent.
