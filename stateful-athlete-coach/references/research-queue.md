# Persistent research questions

For task-triggered checks, weekly catch-up and the seven-day deferral default,
follow [continuous review](continuous-review.md). `--term` and `--reference` filter
pending questions locally. `rounds` returns latest round summaries independently
of question filters, keeping an already frozen scope visible when due items change.

Use `upsert_research_question` through the existing `apply` envelope to keep a
located uncertainty across sessions. Reference libraries do not need Soul.
Every creation, revision, resolution, dismissal or reopening carries a reasoned
AI `decision` with its real `input_snapshot`; candidate sources can justify an
investigation without becoming usable training evidence.

Payload: `expected_version` (0 for creation), `question`, `decision`.
Question fields: `id`, `question`, `public_terms`, `private_context_excluded: true`,
`reference_ids` (exact Reference keys), `priority` (high/normal/low),
`priority_reason`, `status` (open/deferred/resolved/dismissed), `due_at`
(timezone-aware), `research_ids` (existing research job IDs), `reason`.
The runtime increments versions and stores immutable history. Conflicting versions
fail atomically; retry the exact original envelope after a projection failure.

The question and reasons stay local; only explicitly approved public search terms
may later be sent out. Do not include private athlete details in public terms.
The privacy declaration and obvious identifier checks do not prove anonymity.
Questions are not automatically exported by either public export mechanism.

`coach.py --workspace <library> research-queue --as-of <timestamp>` lists open and
deferred questions due by that time, ordered by priority, due instant and ID.
Without `--as-of`, it lists all open/deferred questions. Querying never performs
network calls, changes dates or resolves a question.

Before dispatch, call `begin_research_round` with pending question IDs and a
stable task ID. A daily task shares six requests across two questions. Weekly
rounds share fifteen requests across five questions per local ISO week. Deep
rounds require explicit limits for questions, requests, bytes, tokens and seconds.
Use `configure_research_policy` for future daily or weekly budgets. Each round
pins its question versions, timezone and budget when opened.

For each host search, page or video, reserve once with `reserve_research_request`
before accessing the source. Use the actual dispatch time and only public terms
approved for the question. After a crash, inspect the reservation with
`research-round <round_id>` before any further dispatch. A pending reservation
continues to consume its full allocation. Record the source, reading scope,
result, candidate keys and measured costs with `complete_research_request`.
A null cost or an overrun stops further reservations. Record known costs on
failure too. Closing a round leaves outstanding reservations available for
receipts. The host is responsible for observing the deadline during external calls.

The host request's `public_query` must equal the pinned question's `public_terms`
joined by spaces. Crossref uses the separately reviewed job's public terms.
These checks enforce the recorded declaration; AI must still check semantic
privacy before dispatch. The local engine cannot control external calls that
bypass this protocol. Count each query or fetched page as a separate reservation,
including subqueries within a batched host call.

`round_attempts` in queue results includes reservations and receipts from merged
aliases. An absent receipt means the external outcome is unknown and the full
allocation remains held. Replay recovers the original reservation, so it must
never be interpreted as permission to repeat the external call after a crash.
Inspect the tool's external result first and record only verified consumption.

The byte cap covers the receipt's archived `result` text; counting uses at least
its UTF-8 length even when a lower byte cost is reported. Truncate the archived
result to its reservation limit, preserving source and reading scope. Keep the
actual measured overrun in the cost fields. Source locators and operational
metadata are separate schema-bounded fields. Token counts are estimates supplied
by the host; unknown consumption stops further reservations. Closed rounds can
receive outstanding receipts and retain their closed state.

Daily and deep rounds use the stable task ID, while weekly rounds use the local
ISO week. Calendar timezone is configured before the first round of that mode
and remains fixed to preserve weekly identity. Budget changes affect future
rounds only. Crossref checks elapsed monotonic time and uses a transport timeout
bounded by the remaining round time; host calls that cannot be cancelled must
record the overrun and stop additional reads. Provide the actual current event
time on every invocation.

Use `--question-id <id>` to inspect any status and its full version history. This
explicit inspection ignores the due/status filter. `attempts` includes every
research job referenced by any version, along with its immutable result when
available. A missing result means no recorded completion, not success. A failed
or exhausted search does not change question status; the host decides what to
investigate next and records the reasons in a new version.

For an explicit duplicate, update the existing duplicate to `dismissed` and add
`merge_into: {id: <canonical-question>, version: <version-read>}` with a decision
explaining the merge. The target must exist at that current version and must not
already be an alias. The duplicate becomes an immutable alias; update the target
thereafter. No history or research association is deleted. Target inspection
returns `aliases` and all their historical attempts, including chained aliases.
Merge does not copy a source question's priority/status over the target and does
not automatically reinterpret its evidence. Semantic duplication remains an AI
judgment; the tool does not merge questions just because their text is similar.

Reading a queue does not make a training decision. Preserve unknowns and old
Reference versions; source quality, personal applicability and safety clearance
remain separate. Weekly Reports are not valid evidence for queue decisions.
