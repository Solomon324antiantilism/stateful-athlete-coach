# State architecture and recovery

## Authority

`state.sqlite3` is the transactional store. Current heads point into immutable
versioned JSON objects. The four current Markdown files are human-readable
projections of those heads; the Active Plan head is the sole current schedule.
There is no second writable JSON/Markdown truth source. `state-index.json` is a
compact projection commit marker, containing current heads and hashes only.

Tables: `objects` (Soul/Data/model/plan/decisions/registry/reviews), `heads`,
`records`, `references_store`, `reference_status`, FTS5 `reference_search`,
`relations`, `reports`, `research`, `events`, `requests`, `projection_files`.
Immutable tables have SQLite UPDATE/DELETE rejection triggers. Versioned object
IDs and external observation identities are unique. The DB uses WAL and FULL
synchronous commits with a 10-second writer-lock timeout.

## Mutation protocol

1. Validate envelope and strict schema. Acquire `BEGIN IMMEDIATE`.
2. Resolve request identity; identical replays return the original result.
   A reused ID with different content is a conflict.
3. Check projection/current-version consistency, timestamps, reference/evidence
   integrity and domain transition constraints.
4. Commit new immutable versions/records, head pointers and a hash-chained event
   in one transaction. Failures before commit roll back all of them.
5. Acquire a writer lock, write only changed current projections and new historical
   files, append plan events, then atomically replace the manifest last.

Multiple filesystem paths cannot be made atomic as one operation portably.
Readers must validate the manifest. If the process crashes after DB commit,
the old manifest/event sequence mismatch blocks reads/writes; retry the same
request or run `repair`. Current views can be regenerated. Complete historical
files and FINAL reports are never overwritten. A partial uncommitted JSONL tail
is preserved in a recovery file, then rebuilt from canonical events.

`audit` performs full history/file/hash-chain/SQLite integrity checks. `repair`
refuses modified or missing immutable artifacts rather than silently erasing
evidence of manual edits. Daily context checks only current projection hashes
and log size; it does not read old reports or all records. A same-size history-file
tamper is detected by full audit, not every daily read. Physical access to the DB
can defeat application-level protections; this is not cryptographic WORM storage
or an encrypted medical record system.

## Two adaptation rates and pins

Operational events update plan execution, readiness and effective prescriptions.
They cannot call the model updater implicitly. Strategic review creates a new
model revision and explicit policy revision where needed. Old plans remain pinned
to old model/reference versions. Daily context returns the plan's pinned model;
strategic context returns the latest model. Reference publication only creates
registry state and alerts; personal adoption is a separate decision.

## Bounded reads

Current Data holds at most 12 recent raw records, plus the latest explicit
readiness assessment. Daily context uses fixed-count head lookups, at most one
active phase (84 sessions max), and references linked to the selected model.
Plan adjustment history and model diffs are omitted from daily output. No historical
report/conversation scan occurs. Full audits and retrospective reports intentionally
scan relevant history. State grows on disk; periodic external backups are needed.

## Privacy and distribution

An athlete directory must be outside the skill. Prefer a separate private folder
or private repository. The repository ignores `athlete-workspace/`, `.demo/`,
`.evaluation/`, database files and `private/`; an arbitrary custom private folder
requires the user's repository exclusions. The package builder uses an explicit
public-file allowlist and excludes all runtime directories, not only `.gitignore`.

No private user records are included. The two historical Reference seeds and
the R6/R7 corpus store citations, original short notes and research summaries;
third-party rights remain separate from MIT. See [distribution notices](../THIRD_PARTY_NOTICES.md).
Never publish this user's supplied build specification without their permission.
The root guide is retained locally as the implementation baseline and excluded
from the distributable skill archive. No remote repository is created or pushed.

## Versioning and limitations

Runtime/package version: 1.0.0. Schema/database layout: 1. Model, plan, weight
policy, source and registry versions are independent. Model changes save JSON
before/after differences; reports preserve period/source/model pins. No future
schema migration is implicit. A migration must take a consistent SQLite backup,
check the input layout, transform a separate copy, validate, then replace it.

The implementation is a functional host-AI skill, not a standalone autonomous
coach. It does not include Garmin ingestion, OCR, video transcription, local LLM
deployment, automatic injury diagnosis, universal load formulas, or an unattended
scheduler. Rights, scientific quality, training compatibility and de-identification
require substantive AI/human review. UTC and modern Asia/Shanghai work without
tzdata; other IANA zones require system timezone data. Changing an existing
athlete's timezone is rejected until an explicit reindex migration is provided.

# State integrity development revision

Evidence contract 2 freezes versions and canonical content hashes; new decisions
declare read sets checked under BEGIN IMMEDIATE. Activities use immutable objects,
optimistic activity/plan versions and a writer transaction protecting source
ownership. Observation, Activity, lesson outcome and schedule are distinct.
T04.1/T04.2/T05 add no physical tables or layout version. Legacy interpretation
is a read adapter. See [commands](commands.md) for exact compatibility contracts.
