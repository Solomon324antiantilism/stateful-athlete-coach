# Public knowledge packages

The host authors a separate public curation manifest. This is not an automatic
export of an athlete database. Public curation and target-library review are
different records; private decisions are never copied into a package.

## Manifest and export

`coach.py export-knowledge-package <manifest.json> <output.json>` validates and
atomically writes a deterministic `public-knowledge-package-v1` JSON envelope.
The manifest has `id`, positive `version`, `nodes` and `relations`. Each node entry
is `{node, review}`; each relation entry is `{relation, review}`. Use the existing
node/relation schemas and the generated `import_knowledge_package` payload schema.

Every review requires `reviewer`, `reviewed_at`, `decision: approved`,
`reading_state: abstract|excerpt|full_text`, `reading_scope`, `permission_basis`,
`rationale`, `uncertainty` and `public_content: true`. A metadata listing alone
does not meet the reading declaration. These are explicit host attestations;
the tool cannot prove actual reading, permission or semantic anonymity.

All nodes must be public with `redistribution: permitted`. Relation endpoints
and evidence must resolve to exact nodes inside the package. Optional explicit
evidence bindings must match those nodes. Metadata hashes are recomputed;
source-byte hashes remain external source identity declarations. The package
SHA-256 covers canonical JSON for the entire manifest, including reviews.
No paths, embedded files, athlete decisions or unknown fields are accepted.
Limits: 1,500,000 canonical UTF-8 bytes, 100 nodes, 300 relations; the CLI also
limits input files to 2 MB. License text and excerpts still require human/AI review.

## Target library workflow

1. Apply `import_knowledge_package` with `{package: <exported envelope>}` using
   the normal request/session/time envelope. All validation and writes share one
   transaction. New nodes remain candidates; existing nodes keep their status.
   Every relation remains a proposal. Imports never release knowledge or alter
   Soul, Athlete Model, Active Plan or FINAL reports.
2. Inspect `coach.py --workspace <library> knowledge-package <id> --version <n>`.
   It returns the immutable public package, current node statuses and each
   proposal's pending/accepted/rejected target review. The stored package's
   `pending_review` value describes import state, not aggregate live status.
3. Review nodes through `review_reference`. Submit `review_knowledge_relation`
   with `package_id`, `package_version`, `relation_id`, `disposition`
   (`accepted|rejected`), `reason` and a fresh, evidence-bound `decision`.
   Acceptance requires usable endpoints and matching current input snapshots;
   rejection may cite candidate evidence. A proposal has one terminal review.
4. Issue `upgrade_reference` separately to release reviewed nodes. Public
   curation does not replace target review, and neither replaces personal
   applicability assessment or explicit plan/model adoption.

Reference import, review, graph, research and registry operations work without
Soul. Athlete operations still require initialization. In an athlete workspace,
include exact Soul dependencies when making personal applicability judgments.
Do not manufacture an athlete to initialize an independent library.

Package ID/version pairs are immutable. An identical package under a new request
is recorded as a duplicate; the same request replays its original result. Relation
IDs share the existing graph's global identity scope: an imported proposal reserves
its ID, so another package/version or direct `link_reference` cannot claim it.
Use new relation IDs for new proposals; this first format does not merge proposals
across package versions. Source aliases and contradictory permissions must be
reconciled explicitly. An exact source version already stored with another benign
retrieval timestamp remains that original stored source; explicit evidence bindings
must match it during import, otherwise the entire import is rejected atomically.

On projection failure, retry the identical envelope to finish publication. Do not
create a new request or edit SQLite. `audit` checks package hashes, source identity,
review provenance and accepted edge correspondence. SQLite layout remains 1;
new immutable JSON object kinds use existing object storage.

During review, material provenance, scope, permission, conflict or currency gaps
trigger bounded research after local search. Candidate evidence may justify a
research decision without becoming usable training evidence. Offline or failed
verification leaves candidates/proposals pending. See [research.md](research.md).
