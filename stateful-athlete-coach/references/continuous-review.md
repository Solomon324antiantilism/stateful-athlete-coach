# Continuous Reference review

Use existing question and round commands. Host AI chooses relevance, research
direction and evidence quality. Keep the local library path explicit. Independent
libraries can run this workflow without Soul.

## Entry and related work

At each use, after urgent athlete protection, query
`research-queue --as-of <current-time-with-offset>`. This reads open or deferred
questions due now. A host without a scheduler checks on its next use and reports
the actual check time. It must not claim work occurred during its absence.
An empty due queue requires no weekly network round.

For a source review, session question or strategic discussion, query
`research-queue --reference <exact-key>` or `research-queue --term <public-term>`.
Repeat flags for alternatives. Matching uses any exact Reference key and any
case-insensitive public-term substring; both groups together require both.
Merged aliases participate. Without `--as-of`, related questions can appear
before their due date. AI judges relevance after inspection. Local filter terms
are never sent to a provider. `--question-id` cannot combine with related filters.

If related work justifies checking early, preserve prior attempts and save the
new direction, explicit reason and evidence-backed decision using
`upsert_research_question` with current expected_version before dispatch.
Without a new direction, retain the due date. Material uncertainty about source
identity, license, reading scope, contradictions or freshness can justify an
investigation after checking local sources.

## Reuse a bounded round

1. Inspect `rounds` summaries for the current local ISO week using their recorded
   timezone, then inspect a matching ID with `research-round`. Summaries include
   all latest rounds even when their selected questions no longer match the queue.
   Reuse the existing weekly scope and budget. A stopped, closed or expired round
   waits for the next review unless a separate task justifies another explicitly
   budgeted investigation. Never change task IDs to reset the same task's quota.
2. If there is no current weekly round, select due questions within the configured
   limit and begin one round for this period. After a long absence, leave missed
   periods unexecuted. Save the returned ID. Concurrent scope conflicts require
   rereading and using the winning round; do not retry with different identities.
3. Related daily work uses one stable task_id throughout the task. Follow the
   [budget and receipt protocol](research-queue.md). Each search, page or video
   read requires its own reservation, including subqueries in tool batches.
4. Inspect `round_attempts` and legacy `attempts`. Pending reservations retain
   their full allocation. After interruption, verify the external tool's actual
   result before saving a receipt. A replayed reservation never authorizes a
   repeated external call.
5. Save failures, inaccessible, empty and partial results with honest scope and
   cost. Unknown consumption stops further reads. Closing a round does not
   resolve its questions. Close after review, preserving outstanding receipts
   for later reconciliation.

## Save the next review

For unresolved evidence, use `upsert_research_question` with a fresh input
snapshot, expected_version and reasoned AI decision. Preserve Reference links
and history. Normally set deferred and due_at to seven elapsed days (168 hours)
after the actual review instant, rendered with the workspace timezone offset.
Record why a shorter or longer interval is justified when needed.

Failure or budget exhaustion with no new direction defaults to that next review.
If the host was offline and obtained no evidence, state that explicitly. The
tool requires a supplied due_at; the host supplies this default. It never
silently reschedules. If saving fails, report the unsaved deferral and recover
the same envelope after projection failure. On a stale version, reread and
reconsider. Next use must inspect stopped rounds before any new dispatch.

Resolve or dismiss only with an explicit reviewed reason and evidence. Keep
conflicts and reopening history. Update a merged question's canonical target.
Search completion, elapsed time and empty results cannot verify a claim.

## Applying limited practice evidence

An uncorroborated team workout or video may remain a candidate while its gaps
stay in the queue. After target-library review, AI may use it as low-confidence
practice evidence with personal applicability reasoning, differences in athlete
level and circumstances, expected observations, monitoring and stop conditions.
Preserve original purpose, athlete-level source/date and unknown context.
Single examples cannot independently justify major load changes or clear
clinical restrictions. Actual adjustments use existing athlete decision commands,
current safety checks and pinned plan/model state.

Research retains prior Reference versions. Model or plan adoption needs its own
justified decision. FINAL weekly reports remain historical and cannot supply
decision evidence. Quality, independence and relevance remain AI judgments.
