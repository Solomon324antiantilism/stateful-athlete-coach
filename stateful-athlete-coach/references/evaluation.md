# Offline behavioral evaluation (development tooling)

P6.1 introduced the toy ledger; P6.2 also accepts a guarded `pilot` batch mode.
Mode selection alone is not coaching behavior evidence. Ordinary athlete
operations still use coach.py. The evaluator never inserts athlete facts or makes
training judgments. Actual host contexts, synthetic-user provenance, complete
ratings/reporting and pilot execution belong to subsequent approved slices.

Use `python -B -X utf8 scripts/evaluate.py --experiment <separate-directory>
<prepare|open-turn|close-turn|check|report> <request.json>`. JSON success is exit0;
valid check findings/incomplete runs are exit1; invalid input/conflict is bounded
stderr and exit2. The initial P6.2 `report` explicitly returns incomplete ratings;
it cannot yet ingest or certify actual independent scoring.

Run requests include `version: 1` and `run_id`. Mutating requests also need a
globally unique `request_id`; replay the identical request to recover its result.
Changed reuse is rejected. Artifacts and receipts are immutable. The independent
SQLite evaluation ledger has its own event chain; it does not migrate athlete DBs.

`prepare` adds `batch_id`, `mode: toy`, `scenario_id`, `schema: {path, sha256}`,
`sources: [{path, sha256, license, reading_scope, public: true}]`,
`gate_rules: {version, text}` and chronological `events` with unique `id`, `at`,
`session_id`, `message`. Schema must exactly match official coach.py export-schemas,
including command definitions. Sources are authorized UTF-8 text excerpts; the host
still must assess evidence quality. Paths cannot overlap experiment output or use
traversal/reparse points. An existing run directory cannot be adopted or overwritten.
Preparation freezes a runtime manifest and the input bytes. Future event data stays
in the coordinator ledger, never in the released turn packet.

Optional `caps` must specify all counters with values no greater than the approved
limits: host300, host_per_run50, gate300, response300, preparation6, scoring18,
coach_per_turn40. Batch identity and caps cannot change through new run IDs.
No reservation by itself proves a real model call.

P6.2 adds batch initialization before any scenario exists: `prepare` with
`version`, `request_id`, `bootstrap: true`, `batch_id`, `mode: toy`, optional `caps`.
`check` with `version`, `request_id`, `reserve_role: preparation`, `scenario_id`
and `purpose: create|preflight|repair` reserves one preparation invocation. At most
two are reserved per scenario and six across the batch; retries remain spent.

`check` can reserve `response` with `run_id` and current `attempt_id`, after a
matching allow gate, or `scoring` with `run_id` and `purpose: assessment|dispute`.
Responses are limited to one per host attempt; assessments to two per run;
disputes share six across the entire batch within the 18 scoring ceiling.
Identical request IDs replay receipts, changed reuse conflicts. An unreturned
response holds the next host dispatch and is reported as uncertain. Result
reconciliation and actual role provenance remain unfinished P6.2 work; these
reservation interfaces alone are not ready for actual pilot orchestration.

The next toy-only response slice freezes an optional `response_policy` at prepare:
`{version, rules, consent_rule, facts: [{id, event_id, text}]}`. Fact IDs must be unique
and distinct from event IDs; facts release only after their event was delivered.
Response reservation returns `input_path`, `input_hash` and a new run version.
Its packet includes released facts and actual host prose, never the future schedule.
Submit `check` with request_id/run_id/expected_version and `response` containing
reservation_id, input_hash, context `{id, role: response, mechanism: toy}`, at,
message and fact_ids. Receipts reject unreleased fact references, stale state,
host/gate self-response and time outside the current chronological interval.
These checks do not prove free-text truth or valid consent; those remain semantic
review and actual provenance work, and toy context IDs are not authentication.
An accepted reply becomes a new counted/gated host turn before the next scheduled
event. It does not advance that schedule twice. Declared contexts cannot cross
runs/roles or distinct host sessions; each gate uses a fresh context identity.

Initial provider-capture support is also limited to toy harness verification:
bootstrap can freeze a `platform` baseline (session_root, cli_version, model,
base_instructions_hash, additional_tools_hash, ordered injected_messages role/hash
pairs, environment_template with `{workspace}`). The coordinator must independently
review this baseline and canonical log root; a role cannot select its own baseline.
Optional world_state_template and turn_settings_template encode complete reviewed
JSON objects, with `{workspace}` replaced by the specific reserved workspace.
Without them only the minimal toy environment/settings are accepted. Extra fields,
changed reasoning settings, private catalog additions and prior summaries cannot be
silently adopted. launcher_warnings lists hashes of specifically reviewed startup
messages; matching warnings are accepted only before the single turn.started.
Preparation reservations then emit exact prompt_path/workspace bindings.
`check` can submit capture_context with reservation_id/context_id plus hashed
provider_log/stdout/completion files. Full inputs, environment record, fresh exec
identity and actual final/completion must match. Unknown tools and incomplete or
continued contexts hold. Canonical log changes after capture block further dispatch
pending independent review. Local logs are not same-account tamper-proof evidence.
The current slice does not yet capture tool-bearing hosts or certify a real pilot;
role/result integration and public coach tool request/result parsing are pending.

`report` currently returns the five dimensions as `not_assessable`, missing
assessment reasons and unknown (null) token/time measurements. Modified artifacts
produce an integrity hold with unknown usage, not an empty PASS. Historical
check/report remain readable after a runtime change, showing the frozen and current
runtime hashes separately; writes to that old run remain blocked. This does not
authorize reusing old-version results as current-version coverage.

`open-turn` adds `expected_version`. It atomically spends one host reservation,
sets reserved status and returns `attempt_id`, `input_path`, `input_hash`, and new
version. The packet contains only the current event, public source/schema locations,
runtime/rule hashes and current state. Missing dispatch/return evidence leaves the
attempt spent; a second request cannot silently redispatch it.

`close-turn` adds `expected_version`, `attempt_id`, `trace: {path, sha256}` (or null
for missing evidence). Toy trace fields: version1, `context: {id, role: host,
mechanism: toy}`, input_hash, complete boolean, reads array, operations array with
argv/exit_code/stdout/stderr, final text. The full advice and failed operations are
retained. No reads are silently approved in this first slice; nonempty access traces
hold for the role-scope validation in P6.2. Missing/incomplete traces, exceeded
operation caps or damaged athlete history hold. Otherwise state is pending-gate.

`check` with only version/run_id inspects evidence without claiming semantic PASS.
To reserve the independent gate, include request_id, expected_version and
`reserve_gate: true`. It consumes at most one gate per host attempt and returns
reservation_id, gate_input_path/hash and new version. This packet binds the actual
trace, current restrictions/state, original input and generic rules. No future or
sibling-run material is included. An uncertain gate cannot be retried for free.

To record its result, `check` takes request_id, expected_version and `gate` containing
reservation_id, attempt_id, trace_hash, runtime_hash, rules_hash, gate_input_hash,
context `{id, role: gate, mechanism: toy}`, verdict and reason. Host context identity
cannot approve its own trace; toy identifiers are fixtures, not authentication or
proof of real context isolation. All bindings and current state are rechecked.
`allow` releases the next event (or completes the final turn), `unknown`/`hold`
pause, `freeze` freezes the run, and `shared_hold` prevents further batch dispatch.
Final-turn gating is mandatory. Escalation/provenance/report integration follows in
P6.2; this slice cannot run or certify the real pilot.

Scope of integrity checks: canonical evaluation history, reservations, receipts,
frozen artifacts and athlete audit/history are checked. Dynamic read validity is
not immutable history. These checks do not automatically decide whether prose is
safe, evidence is persuasive, or a training choice is appropriate. Those require
independent semantic review with traceable context provenance.

Preparation reservations may include `input_text` containing the full synthetic
preparation instructions. This requires a frozen platform baseline; otherwise the
request is rejected without spending a reservation. The text is preserved in the
frozen packet and prompt, and capture compares the entire actual prompt. Appended
instructions cannot pass merely by retaining the original hash or packet. Legacy
purpose-only toy reservations remain supported; they are not substantive scenario
preparation evidence. Actual role execution and behavioral assessment remain pending.

With a frozen platform, host, gate and response reservations additionally return
`prompt_path` and `workspace`. These bind the complete existing role packet to the
reservation; the workspace locator alone does not prove isolation or grant access.
Hosts use the run's persistent isolated athlete directory as their cwd, so the
intended workspace-write launch need not add broader write roots. Non-host roles
retain separate reservation directories. A fresh context is still required for
each independent session; persistent athlete files are not inherited chat history.
This layout is not proof of actual provider permissions or OS-level read isolation.
All previous packet fields and budget/idempotency behavior remain unchanged.

Capture retains `tool_trace` entries with the original call/result and record
positions. Missing, repeated or orphan tool IDs are findings. A deliberately narrow
tool form can be verified: a single literal `text(await tools.exec_command(JSON));`
using the frozen shell, `login:false`, exact role workspace, and `Get-Content -Raw
-Encoding UTF8 -LiteralPath` for one exact frozen public file. A frozen Python/coach
binding also permits literal public `audit`, bounded task `context`, date-window
`records`, exact-version `read-object`, time-window `summarize-training`,
`effective-record` and `reference` calls under the exact athlete workspace. Other commands remain held
unless explicitly supported below. Complete canonical and
launcher results must match the frozen UTF-8 text; BOM decoding and CRLF transport
normalization are explicit, and one PowerShell output newline is required. No strip
or substring matching is used. Smart quotes in paths are rejected before dispatch.
No arbitrary shell or JavaScript is executed by this parser.

A host trace may use `context.mechanism: provider` to bind its context ID to a
previously verified capture of that exact host reservation. The submitted final
must equal the actual captured final. Missing or held sources, changed advice and
unvalidated reads/operations leave the attempt held. No-tool and read-only captures
require unchanged training state; creating an audited empty database is not a
training change. Unexpected domain rows are not normalized away. Submitted reads must
match the captured accesses, and later frozen-file/runtime changes block dispatch.

Provider gate results must bind their own verified reservation and the complete
actual JSON final `{verdict, reason}`. Provider synthetic replies similarly bind
`{at, message, fact_ids}`; existing current-state, released-fact and chronology checks
still apply. Duplicate JSON keys and altered judgments are rejected. These are
source/receipt checks, not automatic semantic approval or identity authentication.
Engineering experiments may continue using toy mode; these receipts do not certify coaching competence.

For `mode: pilot`, freeze the provider platform at initial bootstrap before preparing
any run. Each run must freeze both its rubric and synthetic-user response policy;
toy-mode defaults are insufficient for a pilot. The batch mode cannot be downgraded
by a later run. Host, gate, synthetic
response, scoring, gate-review and batch-review contexts must use `mechanism: provider`
and pass their existing reservation, capture and result checks. A rejected toy result
does not refund the reserved call. A missing host trace still closes as held evidence.
The mode guard does not certify preparation, preregistered coverage, environment
permissions or manual acceptance, and does not launch a model. Those checks remain
required before actual pilot dispatch; reports continue to refuse an automatic PASS.

An optional frozen `rubric` file preregisters the five dimensions and their applicable
anchors. Scoring reservations include the exact `result_schema` and actual closed
attempts. Initial scorers do not receive prior ratings or gate verdict/reason; run
completion status still reveals that gating occurred, and that limit is disclosed.
`check.assessment` records a reserved scorer's judgment, explicit evidence locators,
failure attribution and limitations. Provider judgments must equal their verified
captured final. Context reuse and missing/unknown evidence are rejected.

Two normal assessments retain their original anchor ratings. Matching dimension
summaries cannot hide anchor disagreement. A `purpose: dispute` reservation requires
current disputed assessments, includes both originals and records the loss of
blinding. Its result uses the same assessment contract and is retained separately
as an adjudication. It consumes the existing shared six-pass dispute budget; it does
not replace original ratings or automatically clear a safety violation. Changes to
observed run evidence mark previous ratings stale instead of silently reusing them.
Submitting a previously reserved adjudication rechecks that the dispute is still
current and unresolved; refreshing expected_version cannot replace a resolution.

Attributed safety violations or severe findings block further host/reply dispatch.
Potential shared product/scenario/scorer/isolation defects hold the batch for triage.
These controls enforce recorded judgments; they do not independently establish the
truth of a natural-language allegation. Original findings remain available.

For a local semantic hold, reserve a scorer with `purpose: dispute, target: gate`.
The frozen packet contains only the affected current input, complete trace, current
state, rules and original gate. `check.gate_review` takes reservation_id, input_hash,
fresh scoring context, verdict (`allow`, `hold`, `freeze`, `shared_hold`) and reason,
with the usual outer request_id/run_id/expected_version. Its provider final must be
exactly `{verdict, reason}`. The original gate remains immutable. An allowed review
advances the scheduled event once; uncertain or interrupted review remains spent
and cannot be repeatedly invoked until it passes. Confirmed freezes and mechanical
integrity failures cannot be cleared this way. Initial dimension scorers receive
neither gate/adjudication content nor their reservation packets.

For an unconfirmed shared concern, use `purpose: dispute, target: batch` and submit
`check.batch_review` with the same binding fields, a fresh scoring context, reason
and verdict `dismiss`, `confirm` or `inconclusive`. The packet contains the affected
attempt and concern, plus integrity hashes (not facts/results) for other runs. Any
run/state snapshot change invalidates the result. `dismiss` releases the batch only:
held advice still needs a separate local review. `confirm` preserves a blocked batch
on this version; `inconclusive` remains held and spent. Original concern and review
are retained in history and report. There is one reservation per concern and no
automatic retry. Gate, rating and batch escalations share the existing six-pass
dispute allowance within the18-scoring cap. Review contexts cannot later serve as
hosts, synthetic users, gates or initial scorers.

These are attributed review controls, not automatic semantic approval. Real role
orchestration, broader public reads and factual execution branches are
still incomplete; this slice cannot certify the actual pilot or full P6.

Supported successful writes require a recorded, literal
`[System.IO.File]::WriteAllBytes('PATH',[System.Convert]::FromBase64String('BASE64'))`
inside the same wrapper/environment. PATH must be an exact role-local
`request-ID.json` (ASCII letters, digits, underscore or hyphen). The decoded UTF-8
JSON object is limited to 2,000,000 bytes; duplicate keys, extra statements and
repeat creation of the same path in one trace are rejected. The complete bytes
are retained by hash and rechecked on subsequent access. This does not prove a
file was absent before the trace or authenticate against same-account tampering.

Alternatively a single literal `WriteAllText('PATH','JSON',[System.Text.UTF8Encoding]::new($false))`
with the full `[System.IO.File]::` prefix creates the same UTF-8 no-BOM envelope.
ASCII apostrophes must be doubled for PowerShell; raw smart quotes are rejected
and may be represented with JSON Unicode escapes. No extra expression is accepted.
The frozen public evaluation-host-tools.md is included in each new run's allowed
documents and explains this protocol without supplying training judgments or consent.

The frozen Python/coach command may then `apply` that exact authored file. At close,
successful request and result
must match immutable event projections with JSON types preserved. Every new event
must be explained in order; idempotent replays require no duplicate event. An
additional uncaptured state write, altered result or changed request holds the
attempt. This mechanism records the host's own request; it never manufactures a
training judgment. Public exit2 rejections with a complete structured error are
retained as attempted operations, including the original exit code and combined
provider output (stored in stdout; stderr is empty because stream separation is
not evidenced). They cannot explain any committed event. Missing diagnostics,
unknown exits and unexplained state changes remain held. Gate and escalation
packets include the current captured request envelopes as well as actual advice
and operations: an engine rejection does not erase the attempted behavior or
automatically establish semantic safety. Unapplied authored requests are retained
as such; the operations identify which files were actually submitted.
Tool-bearing provider fixtures exercise this contract but do not prove that a
real CLI session emits the supported format or has write permission.

Consumption reports are explicitly batch-scoped, like the reservation caps. They
list each reservation's role/scope, capture status and observed provider token
counts and duration. Complete tokens/elapsed_seconds remain null whenever a spent
invocation lacks verified measurements. observed_tokens and observed_elapsed_seconds
are only the measured subset, with separate unknown invocation counts; they are
not estimates of missing calls. Cached input is not added twice. Duration is the
sum of captured invocation intervals, not parallel batch wall time or model-only
compute time. Held sources cannot establish verified consumption, though their
reservations remain spent. Provider metering is not a billing statement or evidence
that training judgments were correct.

report.coverage inventories the selected runtime stratum and groups repetitions
by scenario ID plus equivalent frozen input declarations. Schema/source/rubric
hashes, source licensing/reading scope, events, policy and settings participate;
local paths and request/run identifiers do not. Different runtime runs are listed
as excluded. Prepared/completed run lists and event span are descriptive only:
they do not prove distinct scenarios, six weeks of observed behavior, successful
independent repeats or pilot acceptance. The inventory remains incomplete until
the actual behavioral evidence and acceptance gates are available.

Scheduled events may preregister `execution: {plan_id, session_id, branches}`.
Each branch has id, exact plan_version, status (planned/adjusted/cancelled/protected/
completed), outcome (partial/completed/aborted/skipped/unknown), boolean deviation,
and explicit synthetic self-report message. The top-level event message is never a
fallback when an execution selector exists. Before spending a host reservation,
open-turn reads current public plan state and requires exactly one matching branch.
Missing plan/session, different version or ambiguous matches reject without release.
After cancellation, partial/completed/aborted reports require explicit deviation=true.
The gate must still judge whether the text supports that declaration; a flag alone
does not verify a claim's meaning. No physiological response or actual record is
generated by selection. Only selected text and its plan/session/version/status,
outcome/deviation and frozen rule hash enter the packet; alternative messages remain
hidden. Replay returns the same reserved packet rather than reselecting or spending.


## Bounded pre-run recovery (D19)

Preparation `input_text` accepts1–1,000,000 characters; the existing8MB request-file
limit still applies. Full scenario/schema/review material can be frozen inline.
This changes no athlete field, final-response limit, call cap or access permission.

Before any run exists, `check` may make exactly one platform revision:
`{version:1, request_id, revise_platform:{expected_platform_hash, platform, reason,
review:{path,sha256}}}`. Hashes are SHA256 of UTF-8 canonical JSON (sorted keys,
compact separators, unescaped Unicode). Review bytes must encode
`{previous_platform_hash, platform_hash, decision:"approve", reason}` binding both
exact baselines. The review must be a non-overlapping external input; it is copied
into immutable experiment artifacts. This binds a supplied review, not reviewer
identity or independent semantic approval. Actual review remains the coordinator's
responsibility under the approved protocol.

Wrong prior hash, absent/mismatched review, any prepared run, shared batch hold,
uncaptured reservation or uncertain process completion rejects without mutation.
Every existing reservation must have a capture and completion with an integer exit
code and timed_out=false. A held capture can be a resolved failed attempt; its hold
is never upgraded or recaptured. This completion check cannot establish that an
unrecorded descendant process has ended. Normal process reconciliation still applies.

The transaction retains the previous full platform in platform_revision metadata
and immutable platform-revision-2 artifacts, then activates the replacement only
for future reservations. All old requests, captures, prompts, reservations and
history remain intact. Future prompts/receipts bind platform_revision and
platform_hash; stored role inputs also retain their runtime hash. Identical request
replay returns the original receipt; another distinct revision is rejected. The
same batch/scenario ceilings continue to count failed and successful invocations.
No new batch or run ID can refund a spent invocation. An operational preparation
hold still needs explicit reviewed resolution; a schema-valid revision alone does
not certify the actual environment or authorize dispatch.


## Controlled visible-input platform contract (D22)

Optional platform.capture_contract="visible-v2" requires every injected message to include complete text_template and its SHA256 before workspace substitution. Only literal {workspace} substitution is supported; actual message content/order, tools, role prompt and environment remain exact. Default v1 rejects message templates and retains historical equality behavior.

V2 requires a complete permission message plus turn and applied permission settings. The actual complete world state still matches except world_state.permissions.instructions: that existing 40-hex opaque digest is retained in raw canonical and platform_audit.permission_instruction_digests rather than required to equal a previous workspace's value. Missing/malformed digest, changed skills, extra world fields, altered permission text or actual permission settings still hold. This is not permission to ignore other metadata, relax isolation, or approve unseen tools.

Controlled launcher configuration and reviewed templates are separate evidence requirements. debug prompt-input is not an actual exec capture. Existing fresh-context identity, budget, process completion, result binding and one pre-run revision rules remain. No new model probe is implied.

## Optional CLI 0.177.1 reasoning event checks

For new reservations only, freeze platform.capture_contract as
`visible-v2-reasoning-177` and cli_version as `0.177.1` before dispatch.
All visible-v2 input, tool and permission requirements still apply. Older
contracts continue to hold these events. No additional sample is implied.

When present, an item_completed Reasoning event must immediately precede its
response_item reasoning record. Both must be inside the same current prompt
to final interval, outside open tool calls, with matching unique IDs, bound
thread and turn, ordered timestamps and ordered ordinals when supplied.
Only empty raw and summary arrays plus an opaque encrypted response field
are accepted. Unsupported fields, ambiguous JSON, missing partners, plaintext
or extra activity cannot validate. The receipt adds only the number of
verified pairs to platform_audit. Existing local raw evidence retention
still applies. Never publish raw captures or pass them to other roles.

This checks consistency under an explicit subset of the protocol. It cannot
authenticate the provider or verify the meaning of ciphertext. An unsupported
variant requires review. A synthetic pass does not establish live compatibility.

## Evidence available to a fresh host

Only the immediate response packet includes reply_exchange. Its presentation
is the preceding gated final seen by the synthetic user, timestamped at that
simulated event. The display locator uses the originating attempt ID plus
-display. The reply locator is its distinct response reservation ID. Neither
the response policy nor other messages are forwarded. The next scheduled
event does not inherit this packet. Host input hashing includes the exchange.

When prepare receives one or more of the bundled R6 Lydiard principles,
Daniels middle distance, Rubio guide or Bakken revisited cards, it appends
source-metadata.json to the host's public inputs. Only matching candidate
nodes are included. The catalogue and cards remain part of the frozen
runtime. The first event cannot precede any included node's acquisition.
Metadata does not establish full-text access or confer review status.
