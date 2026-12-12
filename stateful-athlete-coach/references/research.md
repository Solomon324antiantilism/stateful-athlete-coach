# Reference graph, source intake and research

Practice and mechanisms are overlapping views. A node can have multiple layers
and source/claim/protocol/system tags. Stable identity is
`public|local:<id>@<version>`. Relationships support `supports`, `contradicts`,
`implements`, `targets` and `compatible-with` with context and evidence. Cross-layer
and cross-system links are allowed; compatibility is an AI judgment.

## Manual intake and review

For Markdown, text, PDF, HTML or authorized structured training-source material,
`prepare-import` computes a SHA-256 without copying the source into the package.
The caller provides extracted claims, source metadata and page/timestamp locator.
For web/video links, provide that metadata directly. No PDF OCR, video downloading,
transcription or paywall bypass is built in. Use permitted host reading tools or
user-provided excerpts, then submit the same candidate node schema.

The source `url` must be HTTP(S) or a traceable URN. For a private file or an
unsourced user relay, use a stable identifier such as
`urn:local:notes:unverified-coach-claim` and put the real private file/page/line
location in `locator`. Label it as a user relay, not the coach's original source;
do not fabricate an author, date or URL. Keep it in the local namespace. The
schema makes this URL/URN restriction explicit; file URIs are not public sources.

`import_reference` checks source identity, namespaces, dates, rights fields and
deduplication. It creates a candidate only. Short original paraphrases and
bibliographic metadata may be shipped; source excerpts require explicit
redistribution permission. A supplied hash is an identity assertion; for local
files the prepare tool calculates it. Verify remote-source identity during review.

`review_reference` records provenance verification method, evidence quality,
relevance, conflicts, population/applicability and uncertainty, plus a reasoned
AI decision. Reviewed material can be composed locally; public release is a
separate registry decision. Rejected candidates are retained as history. To
correct an already-reviewed source, create a new consecutive version.

An unsourced lead may remain `candidate` while awaiting a source. `rejected`
means not accepted into usable knowledge in this review; it does not mean that
the claim is scientifically refuted. Explain that distinction in the decision.

## Research Decision Engine

Keep unresolved claims and attempted checks in the
[persistent research queue](research-queue.md). Creating or reading a question
does not start a network request or automatically resolve it.

The host AI decides whether a gap warrants research and records one supported
trigger: initial gap, coverage gap, conflict, staleness, retraction, phase mismatch,
explicit request or valuable update. It searches local nodes first and explains
why available material is insufficient; the runtime repeats that indexed search
and stores its results with the job. It does not use an opaque numeric trigger.

During source and knowledge-package review, use a lower threshold for verification:
when provenance, reading scope, permission, conflicting evidence or currency is
materially uncertain, initiate a bounded public-source check when network access is
available. Search the local index first. If offline, unavailable, or the source cannot
be verified, record the gap and keep the item pending; a search result alone is not
verification, approval, release, or evidence that source text was read.

`research_reference` prepares the question, public terms, exact derived query,
date/source scope, request/result/byte/token budgets and stopping condition.
`run-research` dispatches that prepared job after reserving a request in its
research round. Include `round_binding` with `round_id` and `question_id` when
preparing the job, or pass both `--round-id` and `--question-id` at dispatch
for an older job. The built-in adapter uses the
[official Crossref REST API](https://www.crossref.org/documentation/retrieve-metadata/rest-api/)
for a single bounded citation-metadata page. See the
[Crossref API contract](https://github.com/CrossRef/rest-api-doc) for parameters.
One page is the runtime stop; the AI also explains the domain stop criterion.

The outgoing request contains only the exact public query, publication date
window, result count and metadata-field list. It never serializes the athlete
workspace. AI must affirm that terms contain no athlete identifiers or private
details. Code rejects obvious contacts/URLs/individual dates but cannot prove
semantic anonymity. Public training concepts are allowed. No LLM API keys are
read and no model calls are made by the adapter.

The adapter disallows redirects, caps time at 20 seconds, does not retry, and
reserves an attempt durably before transport. Crashed attempts must be inspected
before preparing a new job. Response size is capped by both byte budget and a
conservative one-UTF-8-byte-per-token context estimate; this is not billed LLM
usage. Network failures and budget stops are logged. Mock transport covers the
entire route offline. Search results contain **no extracted training conclusion**
until the host AI reads and reviews the actual source.

Crossref is not a complete coaching/practice search engine and does not verify
all retractions. Host browser/search tools can locate legal coach/interview/local
practice sources and import them through the same candidate workflow. The
present built-in autonomous adapter is deliberately limited to Crossref metadata.

## Registry releases and personal adoption

`upgrade_reference` creates an immutable namespace-specific registry version,
changelog and diff. It can release reviewed keys and deprecate old keys. Change
types distinguish citation fixes, new evidence, structure and safety alerts.
No registry operation edits Athlete Model or Active Plan. Safety alerts must be
surfaced immediately; an explicit protective operational/strategic decision is
still required. All old versions remain available to interpret executed phases.

Public and local namespaces never merge on publication. `export-registry`
exports only released public **citation metadata**, excluding athlete-specific
AI reviews, decisions, applicability narratives and graph edges. This export is
for distribution, not a fully reviewed graph import. Public claims/edges require
separate editorial review to ensure that local athlete details are absent.

For full public claims and relations, use the separate
[curated knowledge-package workflow](knowledge-packages.md). Import preserves
target candidates and relation proposals; source-side review is not target approval.
