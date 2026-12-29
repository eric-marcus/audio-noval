# Bounded delegated writer handoff

`tools/writer_handoff.py` is an offline proposal workflow. Python retains the validated source-exact PRECAST baseline; the delegated writer supplies actual literary performance intent and, only where existing project policy permits, narrow particle proposals. This is not a native screenplay, voice lock or rendering authorization. No provider adapter, dispatch or automatic retry is implemented.

Use project-relative JSON files and an immutable strict PRECAST packet (partial packets are held). Select at most ten exact `chapter-id/Ln:start-end` source segment IDs from at most three scenes. A packet contains only selected source segments and corresponding accepted native beat summaries and cues within two lines of selected targets (no full beat evidence/chapter text), bounded to 12000 characters. Oversized context holds; choose fewer targets rather than truncate source/epistemic context. Unknown source mode/identity retains the #19 hold. Text, source offsets, accepted director and project hashes bind the baseline.

```
python tools/writer_handoff.py prepare --project project.json --baseline precast.json --targets targets.json --output writer-packet.json
python tools/writer_handoff.py request --project project.json --baseline precast.json --packet writer-packet.json --output request.json
```

Pass the request and the packet's source-exact/default-off rules to the already authorized writer workflow. Return exactly the requested target IDs. Each proposal has `text`, `particle` (null when unchanged), `performance_intent` (bounded plain text). Unchanged source is valid; no fillers are required. Changing speaker/mode/identity, adding targets or general paraphrase is rejected. Changed text requires the existing project dialogue_particles opt-in, dialogue mode, exact original and native `dialogue_particles.validate_dialogue`/generated-particle checks. Whole quoted spans that do not fit that native edit representation must stay exact; do not strip quotes or alter baseline to make an edit pass. This does not enable particle edits by default or extend rehearsal-only oralization to production.

Record an externally completed attempt as JSON with exact keys:

```
{"author":"writer identity","model":"actual model","dispatch_id":"actual call id",
 "outcome":"success","elapsed_seconds":33.608,
 "usage":{"input_tokens":null,"output_tokens":null,"reasoning_tokens":null},
 "receipt":{"path":"existing-provider-receipt.json","sha256":"<file SHA>"},
 "raw_response":{"path":"raw-writer-output.json","sha256":"<file SHA>"},
 "proposals":{"chapter/L3:0-10":{"text":"exact source segment","particle":null,"performance_intent":"writer's proposed acting intent"}}}
```

The immutable raw_response file must contain exactly {"proposals": <the same proposal map>}; its bytes/SHA are checked against the imported proposals. Keep the actual provider receipt separately. Unknown dispatch has raw_response null.

Usage/elapsed must be actually measured, not estimates. Receipt is an existing local immutable provider/ledger evidence file, not a fabricated acknowledgement; the tool verifies file bytes, not the truth of an arbitrary receipt. Keep actual receipt semantics/audit with the native ledger. Reasoning tokens may be a subset of output: do not add them blindly. Unknown dispatch uses outcome unknown, proposals {}, receipt null when absent and usage null fields; never encode missing usage as zero. An explicitly not-dispatched outcome also carries no proposals. This offline helper cannot prevent a human invoking another provider process; unknown records do not authorize that action, and its request(previous) refuses them. Reconcile provider outcome through the existing authorized workflow before any new dispatch; do not create a new first-attempt record to bypass the hold.

```
python tools/writer_handoff.py record --project project.json --baseline precast.json --packet writer-packet.json --request request.json --attempt attempt.json --output candidate.json
python tools/writer_handoff.py review --project project.json --baseline precast.json --packet writer-packet.json --candidate candidate.json --review qa.json --output reviewed.json
```

QA object: `{target:<digest(candidate)>, reviewer:<distinct independent reviewer>, targets:{<id>:{decision:accept|reject,reason:<source-grounded semantic feedback>}}}`. The reviewer must actually judge oralization, intent, identity/knowledge, timing and voice limitations; structural completeness is not semantic proof. Dot can risk-sample these results, but is not substituted for the writer. These decisions concern proposals only and cannot approve a native writer/render plan.

For revision, call request with `--previous reviewed.json`, then record the new attempt with the same previous file. Only rejected targets and their scenes/feedback are sent; approved proposal bytes and their decisions remain. Review binds the exact revised candidate, not the whole approved baseline. Candidate hashes and parent digests detect accidental edits; retain all immutable files. Final all-accepted proposals cannot generate another rejection-feedback request. No accepted native plan is published here: assemble/import a native writer proposal through existing source/voice checks, independent semantic review, Final Bible and casting gates. Existing `patch-plan` is the later SHA/segment allowlist route for an actual native plan, not a shortcut from these proposal records. Concrete S3 delivery fields are intentionally not accepted here; use existing voice-specific `s3_free_benchmark.check_generated`, locked voice/Bible and normal native gates before applying them. No audio is generated.

## Evidence and limits

Issue #20 reports C83 calls: initial 2265 input/1639 output (1215 reasoning), 33.608s; targeted revision 2438 input/408 output (178 reasoning), 11.905s. The two calls total 4703 input/2047 output and 45.513s, with reasoning not added again. This is reported PM evidence, not DEV-inspected raw provider receipts or a matched A/B token-saving result. Revision used fewer targets but *more* input tokens; context-reduction benefit must be measured, not assumed. C84 timed out at 60.01s without usage/receipt: outcome and token totals remain unknown, not free/zero. The separate prefilter and Python staging measurements have different tasks/scope and must not be combined into an account-wide saving or quota estimate.

DEV tests are synthetic and offline. No actual model latency/token improvement is established. Replay on the private C83 receipts by freezing baseline, accepted first proposal and its independent decision; revise the rejected target only and compare bytes plus native import/review results. Preserve C84 unknown state. Measure serialized bytes separately from provider input/cache/output tokens, wall time, retries, receipt coverage and deterministic staging time. No new provider call or spend is implied by these instructions.
