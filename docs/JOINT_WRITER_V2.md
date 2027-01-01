# Native joint writer, protocol joint/2

This opt-in vertical slice uses `tools/audiobook.py writer` and publishes an actual
native plan. It does not activate a project, contact a model/provider, synthesize,
hear audio or create casting/Bible approval. Legacy generation, accepted analyses,
plans, director approvals and audio recovery paths remain available unchanged.

## Ownership and trust

- The macro director supplies the existing reviewed artistic brief and safe scoped
  writer guidance. No raw full-book context or detailed macro plot is injected.
- The writer proposes local actors, mode, scoped claims, contiguous scene grouping,
  performance intent and qualified performer references together. Python copies
  exact source text and owns offsets, hashes, source ordering and native plan IDs.
- The independent reviewer judges fidelity, attribution, reveal, allocation,
  editorial classification and uncertainty. A separate cross-field decision covers
  literary consistency. Actual explicit script approval of the exact preview can
  be supplied in that same review; it is never inferred from unit acceptance.
- The same model family may occupy multiple roles, but role contexts, immutable
  task references and actual author identities remain separate. A writer cannot
  review its own candidate. Actual model imports require the existing task-harness
  terminal receipt and exact response/request binding. The module makes no calls.
- Manual attestation is a trusted operator boundary for an authentic manual
  response. It is not a way for a model/operator to disguise a denied, unknown or
  unmetered model result as human approval. Reviewer IDs in project configuration
  must be registered by the authorized operator. Hashes bind records; they do not
  cryptographically prove a person's identity or that a review was competent.

Source actor IDs are local to the packet. A performer slot is not a source name,
alias, canonical identity or future fact. Initial actor identity remains explicit;
later identity, knowledge, audience, continuity and designation changes are scoped
claims with exact evidence and availability. Optional `available_until` represents
expiry. Historical observations and transferable names/titles are not durable
aliases. No engine rule automatically merges actors because labels/voices match.

## Enable only in an authorized isolated pilot

Add the following optional configuration to a project that already has its real
approved macro Bible and qualified voices. Do not edit the catalog, original source
or old approval to force readiness. No production project is enabled by this commit.

```json
"joint_writer": {
  "version": "joint/2",
  "reviewers": ["independent-review-context"]
}
```

Each CLI action returns the normal result schema with artifact paths and typed
metrics. The persisted task contains a JSON output schema, target IDs, current
source excerpts, bounded evidence, scoped guidance, allowed slots, prior accepted
facts and concise rules. The writer does not return source words or offsets.
Native code binds task/author/hashes from the actual job, not a model's guesses.
Full envelopes remain accepted when exact, but the generated model schema omits
those mechanical fields. Do not add tools or provider settings speculatively.

## Machine-operable steps

Use project-relative artifact paths returned by each preceding action. `P`, `C`,
`T` and `R` below are paths, not hand-edited JSON or invented hashes.

```sh
python tools/audiobook.py writer --project project.json --chapter chapter-id --action prepare
python tools/audiobook.py writer --project project.json --chapter chapter-id --action task --packet P
```

The default writer task selects up to eight missing targets. An adapter supplies
that artifact as a fresh writer-role context. Its existing task-harness input must
include `{"joint_task":{"path":"T","sha256":"<actual file SHA>"}}`; retain the
actual provider request/raw/usage through the existing worker receipt path. The
provider-specific adapter stays responsible for truthful on-wire evidence. The
native import verifies terminal state, exact result bytes, scope and actual author.

```sh
python tools/audiobook.py writer --project project.json --chapter chapter-id --action submit \
  --task T --input exact-writer-response.json --author writer-context --ledger-task actual-writer-job
```

For an actually manual response only, `--attest-manual` replaces `--ledger-task`.
A model does not get to choose which provenance path is truthful.

Writer output has `actors` and `items`; the precise typed schema is in the task.
Each item selects an existing unit ID, actor, mode, performer or null, intent, scene
group, dependencies and typed claims. Unknown/null is valid uncertainty, not an
executable allocation. Unrequested/duplicate/missing/invalid targets cannot become
new accepted assets. Valid other targets survive. Raw bytes are archived before
parsing. Source-authored names cannot be replaced by generated pronouns because
source text is not a model-authored output field in this slice.

`submit` reports `errors`, `repair_targets`, `changed` and `invalidated`. Create a
new task with `--candidate C --targets U0001,U0003`, rather than rewriting all rows.
Existing actor declarations are immutable within the proposal branch; use a new
actor ID for a genuinely corrected local interpretation, or a scoped claim for a
later identity/title change. No global alias is created.

```sh
python tools/audiobook.py writer --project project.json --chapter chapter-id --action review-task \
  --packet P --candidate C
python tools/audiobook.py writer --project project.json --chapter chapter-id --action review \
  --task T --input exact-independent-response.json --author independent-review-context \
  --ledger-task actual-independent-review-job
```

Review output contains `decisions`, `cross_field` and `script_review`. Decisions
are accept/reject/hold with severity, all six axes, actual reasons and evidence IDs.
Python binds each to its immutable target; absence of a verdict is not acceptance.
The last complete review task may contain an executable plan preview. A genuine
`script_review: {"decision":"approved","issues":[]}` means actual review of that
preview; Python fills only its mechanical native fields. Null is valid and grants
no director/render approval. Unknown execution or unsupported capability has no
executable preview and cannot acquire script approval.

For semantic repair, pass the actual prior review path with `--previous-review R`
to the new writer task. It includes scoped actual feedback. For subsequent review
batches/repairs, pass it to `review-task`; only unchanged matching decisions are
reused. Malformed, duplicate or missing QA rows retain their raw evidence and the
other genuinely valid decisions; the next review task selects only uncovered
units. An input echo creates no verdict. A later genuine reject/hold supersedes
an older positive decision for that exact target. Flat references to original
review records avoid a growing chain of copied verdicts. A new candidate needs a
fresh cross-field verdict; if all unit decisions remain valid, a zero-unit review
task can supply only that actual global assessment. Review tasks include the
candidate's literary context, not only the changed delivery row.

All source units still need complete independent review in this release.

```sh
python tools/audiobook.py writer --project project.json --chapter chapter-id --action materialize --candidate C
python tools/audiobook.py validate --project project.json --chapter chapter-id
python tools/audiobook.py render --project project.json --chapter chapter-id --dry-run
```

Materialization validates before writing and is idempotent for identical bytes.
A different existing plan needs explicit `--force`; native archival preserves its
old bytes. The native plan's `joint_writer` reference is its real versioned semantic
provenance, never a fabricated legacy `local_analysis`/`semantic_review` receipt.
The native source, current Bible/voice, compiler, director, budget and dispatch
checks remain active. No `--approved-sha256`, provider permission, audio hearing,
processing condition or delivery approval follows from materialization.

## Slots, scale and recovery

Slots have stable IDs derived from role/presentation, not their array position.
The task contains at most 32 qualified candidates, not a truncated/relabelled Bible.
For a large library, exact source-citation overlap is only a shortlist search, never
an actor binding. Use `--performers P...,P...` on a writer task for an explicit
qualified shortlist. A new unqualified ID is rejected. The writer receives opaque
candidates/current-source matches; independent review also receives the actual
selected casting materials needed to judge the relation. It must not promote
casting-only knowledge into source identity or reveal facts.

Existing approved presentation pools and chronological voice stages are reused;
Python derives exact provider IDs from the selected approved presentation/source
position. Same-span simultaneous layers remain an explicit capability hold,
expressed as a proposed `capability` claim, not silently flattened. Controlled
processed roles retain the existing future-use per-asset processing/quality hold.
No automatic gain processing, resynthesis or hearing occurs.

Transport stays in the existing task harness: known malformed/empty/clipped output
is terminal, unknown work is quarantined, policy denial is not retried or switched.
Neither submit nor review dispatches/retries anything. An unknown/denied task cannot
be imported as a candidate even if an output file happens to exist. Exact duplicate
work under another ledger ID remains rejected by the existing harness.

A `status` action reports missing units and typed advisory risks. Hints are not
literary verdicts. Claims, uncertainty, nonspoken decisions and presentations are
review targets; ordinary sampling is frozen before full review and is **shadow
only**. Review results count critical ordinary misses in that shadow; no reduced
live review is enabled or implied.

## Reuse, dependencies and legacy migration

Accepted decisions retain flat references to the actual original independent
verdicts, not growing copied approval chains. Latest reject/hold on the same target
withdraws its full acceptance; an old positive cannot silently restore it. Reuse
verifies raw review/task/transport and current authority. Fresh cross-field judgment
is required for a materially new candidate. An identical candidate/plan reuses its
actual unchanged evidence without rewriting history.

Targets include exact source spans, actor records, declared evidence/dependency
closure, relevant guidance and consumed qualified slots. A local repair invalidates
its consumers, not unrelated targets. Literary history excludes performance IDs
and delivery-only fields. An allocation-only failure can hold execution without
erasing separately accepted source axes, provided literary cross-field acceptance
remains genuine. A source/reveal contradiction still invalidates its consumers.

`rebase --packet P --candidate C` supports unchanged source/units/literary prefix
with refreshed direction/qualification metadata. It reports changed targets; the
new candidate needs genuine review for changed targets and a fresh cross-field
verdict. Removed/unqualified references hold; no voice fallback or receipt upgrade.
Old source facts are not execution authorization under a changed Bible.

Do not migrate a ready legacy chapter just to adopt this protocol. Its source,
accepted analysis, native plan/director approval and qualified assets remain exact.
New revisions use native history archival; no original is renamed or reset. Native
legacy validation/rendering remains valid for its original provenance. New legacy
authoring after a v2 literary prefix is explicitly held: use joint/2 or an explicit
preserved legacy branch, never fabricate v1 rows from v2 claims. Legacy semantic
receipts are not automatically upgraded to joint/2; a blocked legacy chapter's
first v2 interpretation requires genuine new-scope review. The adapter supplies
bounded accepted earlier facts, with historical names scoped as observations.

This first slice bounds a source to 48KB / 256 mechanical units, a response to
128KB, an artifact to 1MB, and a model task to 48KB. Exceeding a bound is an actionable
hold, never evidence that the story is invalid and never permission to truncate or
silently change a catalog/source. Larger chapter-window assembly is not included.
Source words are verbatim here; optional legacy particle/oralization workflows are
unchanged and are not silently enabled in v2. Role-tier casting and new providers
are separate product changes. Ordered-history verification memoizes shared ancestors only within a single
synchronous verification traversal; no approval cache survives the operation.
Actual weaker-model capability/quality remains
unverified until the matched private pilot.

## Offline evidence and private pilot

`tests/fixtures/joint_writer_24.json` contains 24 wholly invented cases: eight
families across plain, formal Chinese and nonlinear styles. Each new writer replay
receives an input echo, duplicate/missing targets or wrong field/performer first,
then repairs only the rejected targets. The same intended source interpretation
is replayed through the legacy native source/order/review/context/plan path with
valid native-shaped inputs: legacy gets a best-case structural control, not an
artificially incompatible v2 payload. Thus this compares native readiness and
repair mechanics, **not** actual model instruction following or literary quality.
Expected fixture answers are test oracles, never engine recognition rules.

Run `PYTHONPATH=tools:tests /workspace/audio-noval/.venv/bin/python -m unittest test_local_writer`.
The test writes `/tmp/joint-writer-24-metrics.json`: native readiness, preserved
units, repair targets, request/output byte proxies and Python wall time, with zero
actual inference/TTS calls and unknown actual tokens. Full focused compatibility
commands/results and an issue-family coverage table accompany the delivery.

Dot's first real pilot should preserve a SHA manifest of source/legacy artifacts,
use one small blocked chapter plus an unchanged ready legacy control, keep full
independent review, and retain every actual dispatch/raw/result/usage record. Use
fresh role contexts even if all roles use one family. Compare accepted source
units/minute including repair/review, first-pass/final quality, independently
adjudicated false holds, repeated decisions/evidence bytes and invalidation scope.
Run selective policy only in shadow on the same outputs, risk flags frozen before
full QA. Do not infer a production miss rate, fixed cost saving, voice suitability
or permission to activate from synthetic tests. No full-book batch or production
switch is part of this code delivery.
