# Practice instances and source lineage

Use an optional `practice` object on a Reference node for a team schedule, video
or session account. This is source evidence, never the athlete's Activity or an
execution outcome. Import and review use the existing Reference workflow.

`kind` is `video`, `schedule` or `session_account`; `reading_scope` describes the
actual passage/fragment examined. `items` contains at least one located statement:
`topic` (`session`, `purpose`, `athlete_level`, `background`), `text`, `basis`
(`source_statement`, `observation`, `ai_inference`), `locator`, `attributed_to`.
Athlete-level items require `as_of` as an ISO date or explicit `unknown`; other
items may include it. Use source dates, not today's retrieval date, for historical
performance. Preserve missing information in `unknowns` instead of filling it in.

Optional `segments` describe only the specified prescription or observed portion.
Each has a unique `id` and `order`, `execution` (`prescribed`, `observed`,
`reported`, `unknown`), positive `repetitions`, `quantities`, `recovery`, `basis`
and `locator`. Quantity metric/unit pairs are distance (m/km), duration (s/min),
pace (s/km or min/km), speed (m/s or km/h), heart rate (bpm), lactate (mmol/L).
Missing quantities are omitted; never insert a planned value as an observation.
Distance and duration describe each repetition, not the combined segment total;
pace, speed, heart rate and lactate are source-described values for that repeated
work, not automatically averaged measurements. If the source only gives a total
or the interpretation is unclear, use a text item rather than converting it by guess.
If a repetition count is unknown, keep the description as a located text item
rather than inventing a structured count. Recovery can explicitly be `unknown`.

Keep the coach's explanation separate from an inferred purpose. A video showing
two repetitions does not establish that the whole session was completed. An elite
team label does not establish a particular athlete's level or this user's capacity.
Reading declarations are host attestations: validation cannot prove video viewing.

Optional `source_links` preserve lineage as `{key, relationship, locator}` where
`key` is an exact stored Reference version and relationship is `repost_of` or
`derived_from`. Import the original first for standalone imports. Public nodes
cannot point to local sources. Public packages contain the entire source lineage;
import orders dependencies without changing the manifest, rejecting missing or
cyclic dependencies. These links describe provenance, not independent support or
formal reviewed knowledge-graph edges. Multiple reposts are not independent
corroboration; the host must explain independence when evaluating evidence.

Unknown provenance may remain an explicit uncertainty until a new version can
link a verified origin. Same source bytes with different practice/lineage metadata
are a conflict requiring explicit reconciliation, not silent deduplication.
Old nodes without these optional fields remain unchanged.

Review source identity, scope and context before using a practice instance.
Limited corroboration does not by itself prohibit a bounded, monitored application,
but explain athlete differences, uncertainty, alternatives and stop conditions.
Such evidence alone cannot clear a safety restriction or justify a major load
increase. Unresolved questions remain pending for subsequent research; neither
search completion nor one athlete's response establishes general effectiveness.
See [research](research.md) and [public packages](knowledge-packages.md).
