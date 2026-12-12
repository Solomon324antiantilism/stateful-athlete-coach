# AI review and qualitative weights

The host AI supplies domain judgments. The runtime intentionally has no coach
selector, template-score averaging, load-risk prediction formula or automatic
model-generation fallback. An offline session can use available local evidence;
if the host model itself needs the internet to operate, this package does not
replace it with a local LLM. Tests exercise synthetic proposals, not clinical
validity or an LLM's accuracy.

For a model proposal/review, make these judgments explicit in the schema:

- Goal and stage: what adaptation path serves the athlete's long-term objective?
  What is known about current ability, continuity and practical constraints?
- Evidence: what does each source actually say, what did AI extract, and what
  inference is being made? Is the population transferable? Which evidence is
  supportive, conflicting, missing or out of date?
- Composition: what stimulus does each component contribute? When does it belong,
  what other work does it displace, and how does it interact with recovery and
  other key sessions? A single protocol can be adopted without its entire system.
- Alternatives: record adopted, rejected and deferred options and their reasons.
  Reject incompatible combinations explicitly; no score can cancel a hard
  recovery, time, safety or current-capacity constraint.
- Weights: `primary`, `supporting`, `experimental`, `excluded` describe contextual
  emphasis. Optional [lower, upper] intervals indicate uncertainty, not measured
  optimization. Every component gets a reasoned weight and evidence. The policy
  declares scope, dimensions and principles; weights do not have to sum to one.
- Hypotheses: observations refer to raw record IDs; give possible and competing
  explanations, confidence and future verification conditions. An untested
  proposition remains unverified. One good session is not established adaptation.
- Coherence: explain stage/goals, stimulus overlap, workload/recovery feasibility,
  contradictions, blind spots, adjustable details and protected principles.

For strategic changes, provide before/after implications and explain why the
change is appropriate now. The runtime records exact JSON differences and
versions. For normal daily conversations, retain existing weights and strategic
logic. A new paper is a candidate update, not a reason to overwrite a model.

Automatic validation verifies shape, provenance resolution, state transitions,
versions and explicitly declared constraints. It cannot verify that a narrative
is scientifically sound, that an AI really read a citation, or that a public query
contains no indirect identifying detail. Those remain substantive review tasks.
Do not overstate a passing test suite as proof of good coaching.
