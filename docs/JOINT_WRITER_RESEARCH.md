# Joint writer / full-QA research v1 — default off

Owner-authorized isolated pilot. This standalone program is **not registered in
`audiobook.py`** and changes no project setting, production mode, native schema,
review receipt or accepted artifact. Every operation requires `--experimental`.
Every candidate/review has a separate version/kind and `renderable: false`.
Even passing full QA leaves production and selective acceptance disabled. A real
matched pilot and Eric's further approval are required before any live gate change.

## Contract and bounds

`prepare` reads one current source (<=12,000 decoded characters), original hash,
project hash, existing artistic brief and current approved Bible if available.
Only reviewed scoped/baseline artistic guidance is delivered, never the whole
macro synopsis or future book cast. Later-available/crossing guidance holds;
v1 does not silently trim it. Ordinary native checks validate approvals. Missing
or stale Bible becomes an explicit production hold, not an invented approval.
Only the narrator's approved ID is exposed initially. Other exact source-time
known roles are looked up after local interpretation; unknown actors cannot
borrow a global alias/voice. A voice ID is structural binding, not proof that a
new performance intent suits it. Actual audition/S3/Final Bible gates remain.

For a later chapter provide an exact predecessor reference. It must be either a
current native staged accepted preceding analysis or a full-QA research unit for
the immediately preceding chapter. Research chains stop at two chapters. The
bounded preceding source is included as evidence (also <=12,000 characters),
not an unrestricted global identity map. No later sources are supplied. Native
seed receipt validation may still audit existing history; no provider is called.

The source-facing writer returns local interpretation and artistic screenplay
rows together. Local analysis uses the existing analysis body schema. Historical
thread IDs cannot be invented. Each spoken line needs explicit writer
speaker/mode assignment, including narration; quoted text is not automatically
dialogue. Screenplay rows contain exactly:
`{line,start,end,speaker,mode,performance_intent}`. Python derives exact text,
IDs, Unicode/byte offsets and hashes, verifies complete ordered partition and
agreement with analysis, and retains indentation and nonspoken source coverage.
Text editing/oralization and raw provider tags are off in v1. No literary anchors,
identities or approval facts are inferred. Native identity/mode/proof screening
is reused; unsupported contextual/reconciliation cases hold rather than being
forced. This pilot is not a complete replacement for every native proof shape.

A response file has exact keys `authors`, `analysis`, `screenplay`, with
`authors: {analysis: ACTUAL_AUTHOR, screenplay: ACTUAL_AUTHOR}`. The task card
supplies `output_schema`; model output contains analysis/screenplay (or the
separate arm's component). The trusted private worker/operator wraps actual
author identities from retained provenance, not invented by the model. Keep
raw model I/O and all terminal/failure/unknown receipts via the existing private
worker/harness. This tool imports proposals; it does not resolve provider
outcomes or authenticate identities. Do not relabel an unknown dispatch as
completed, resubmit unresolved work or copy native approvals into this namespace.

## Invocation

Run from the repository with the existing interpreter and no provider command:

```bash
python tools/joint_writer_research.py prepare --experimental --project "$project" --chapter "$chapter"
python tools/joint_writer_research.py writer-input --experimental --project "$project" --packet packet.json
python tools/joint_writer_research.py candidate --experimental --project "$project" --packet packet.json --response response-ref.json
python tools/joint_writer_research.py review-input --experimental --project "$project" --candidate candidate.json
python tools/joint_writer_research.py review --experimental --project "$project" --candidate candidate.json --review full-verdict.json
```

Each command prints `{result, python_elapsed_ms}`. Save only `result` into a new
private input file for the next command; retain timing separately. The tool
itself writes no files. `response-ref.json` contains `{path,sha256}` for the exact
response, relative to project root. `--previous` likewise takes a JSON reference
file. Input artifacts are bounded to 512 KB; targets <=1024 and configured cards
<=256 KB combined. These are research bounds, not model context-window claims.

For the current-style authoring arm, request `writer-input --arm current` first
without analysis, then with `--analysis analysis-body.json` for screenplay.
Assemble its two actual authored components with provenance into the same
response shape. Prepare its candidate with `--arm current`; joint uses the default.
The current arm is a configured two-task baseline, **not a claim that native
commands mandate two model calls**. Existing manual generation/import can reuse
work. The research comparison holds full QA constant and isolates authoring;
it does not compare different native approval rules or fabricate their receipts.

## Full QA first, selective policy only in shadow

`review-input` produces the same blinded fields/rubric in both arms, excluding
arm/card/risk/sampling metadata. Verdict shape:
`{target,reviewer,axes,decisions}`. `target` is the supplied digest; `axes` is
`source, identity_time, mode_audience, artistic_direction`. Reviewer must be
independent of both authors. `decisions` covers **every** supplied target, with
`{decision: accept|reject|hold, severity: none|ordinary|critical, reason, evidence}`.
Evidence is 1–6 exact `{chapter_id,line,quote}` raw-line citations from the
current or explicitly bound predecessor source. Script/nonspoken-scope decisions
must cite their actual line. Missing/fabricated/out-of-scope citations reject.
Accept requires severity none; rejected/held targets need actual reasoning.
These are real independent judgments on private replay, not template values to
fill or old verdicts to copy. Any material change requires a fresh candidate and
full exact-target review. The code checks binding/coverage, not reviewer truth.

Candidate construction freezes a deterministic risk inventory and ordinary
sample before full QA. Identity/uncertainty/knowledge/POV/thread/attribution
claims, non-narration, quotations, nonspoken scope and dynamic native proofs are
conservative risk nominations. Ordinary narration and generic whole-document QA
axes are sampled only in the **shadow counterfactual**, never in actual full QA.
The classifier is incomplete; a synthetic ordinary factual contradiction exposes
a critical miss. No production miss rate or safety is inferred from six fixtures.

Use `review-input --selected` for a separately blinded shadow reviewer. Keep the
full-QA oracle hidden from that reviewer. Freeze `--seed` and `--sample-period`
before seeing full verdicts. Run `shadow --current full-review.json --review
shadow-verdict.json` with the same exact-target verdict shape over only the
frozen selection. It reports critical misses (ordinary and total), unnecessary
holds and unnecessary escalations relative to the full-QA oracle separately,
and required escalation. Post-escalation potential misses assume full QA is
actually completed. All results stay shadow-only. The default candidate report
also shows risk-review workload; accepted risk nominations are **not** evidence
of proven false positives or unnecessary review.

## Matched measurement and failure accounting

`compare --current current-full-review.json --joint joint-full-review.json`
requires the same packet and identical full rubric. It reports configured card
counts, serialized card bytes and repeated source/context byte proxies, not
provider calls/tokens/savings. No provider is dispatched; actual usage defaults
to null. Actual worker latency and cache effects require retained real traces.

Optional `--measurements trace-ref.json` reads a hash-bound trace file:
`{packet_sha256,current:{candidate,outcome,attempts},joint:{candidate,outcome,attempts}}`.
Candidate is its digest, or null when none was produced. Outcome is reviewed,
structural_hold, unknown or not_produced. Each attempt records
`{stage,state,dispatched,elapsed_ms,input_bytes,repair,usage,receipt}`.
Stage is analysis/screenplay/joint/review/repair; state is
success/unknown/rejected/not_dispatched; dispatched is true/false/null;
usage has input_tokens/output_tokens/reasoning_tokens, each integer or null.
Receipt is a local path/hash reference (raw bytes allowed). Known dispatches
require retained receipt/request evidence. Include all failed/unknown attempts,
repairs and full review costs. Bind actual model/cache details in those receipts;
do not infer quota, credits or monetary cost.

If either arm has no valid candidate, **do not drop it**: use `attempts --packet
packet.json --measurements trace-ref.json`. It retains both arms' failed/unknown
attempt counts and unknown usage without pretending a full-QA candidate exists.
This collector does not retry, resolve outcomes or authenticate provider reports.

## Private pilot and migration

1. Verify default/native regressions first. Keep existing verified chapter artifacts,
   approved macro brief, casting/Bible and receipts immutable. Source-only
   judgments are not relabeled final; existing current native receipts remain
   reusable in their own protocol. Use a native predecessor seed where valid.
2. On a tiny matched source set, use the same model, source windows, guidance,
   generation budget and **full independent QA** for both authoring arms. Ordinary,
   ambiguous, reveal/time and continuity failures stay in the denominator. Retain
   provider raw output/request hashes and unknown dispatches; no blind repeats.
3. On those same joint outputs, replay the frozen selective policy in shadow.
   Report critical ordinary-bucket misses, unnecessary holds/escalations, repair
   scope, complete coverage, native hold preservation, calls/tokens/bytes and
   Python time separately. Candidate quality and measured policy performance
   are different benefits. Count manual review workload too.
4. Stop/escalate anomalies. Six synthetic families and two ordered pairs establish
   orchestration only, not actual writing ability, real miss rate or savings.
   Dot's matched private pilot and Eric's explicit later approval are required
   for any production integration or reduced live independent-review gate.

#29/tiered casting, new voice admission and role-specific audition severity are
separate. This code cannot enable incremental casting or grant a Bible lock.

## Offline verification receipt

Focused command (no full suite):

```bash
PYTHONPATH=tools:tests /workspace/audio-noval/.venv/bin/python -m unittest \
  test_joint_writer_research test_writer_handoff test_precast test_macro_bible \
  test_artistic_brief test_postposed_speaker test_postposed_proofs \
  test_observed_speaker_listener test_author_notices \
  test_performance_boundaries test_external_casting
```

120 tests passed in the DEV environment. New tests include six matched families,
two ordered pairs, full/blind/shadow evidence coverage, false holds/escalations,
a seeded unsampled ordinary contradiction, unknown mode, default-off CLI/native
schema rejection, stale config/source/dependency, exact byte offsets, no inferred
narration, no global cast enumeration and failed/unknown attempt accounting.
Synthetic dispatch receipts and QA labels are test fixtures, never real approval.

The six-family card export configured 12 current-style cards versus 6 joint
cards, totaling 73,324 versus 59,729 serialized JSON card bytes. These are local
artifact byte proxies under this specific configured baseline, **not** measured
provider calls, tokens, quota, cost or production speedup. Actual provider calls
were zero. Output-schema overhead is included; the screenplay-only card does not
repeat unused analysis definitions. Python timing on synthetic missing-Bible
fixtures does not predict real native approval validation cost. No whole-book or
literary-quality result follows from this export.
