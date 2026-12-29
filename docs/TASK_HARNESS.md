# Bounded rolling work-unit harness

This optional private harness executes an explicitly supplied local worker command with at most three occupied slots and a configured minimum start interval. It refills a slot when unrelated work completes, without a group barrier. SQLite checkpoints are per-project (`output_dir/.task-harness.sqlite3`); an exclusive coordinator lock prevents simultaneous ownership. There is **no provider adapter, endpoint, API key, financial authorization, fallback, rendering or automatic native publication**. Existing route/quota/admission checks remain the actual worker's responsibility. The cap is an upper bound, not a claim that three provider slots or included quota are available. Choose the lower actually authorized concurrency/rate.

Ledger schema version/project identity are checked. An unrecognized pre-existing database or different project's ledger holds; the harness does not reinitialize or overwrite it.

The supplied PM waves used different ranges, so their 36.1% wall difference is observational, not a matched causal saving. DEV's controlled fixture establishes rolling dispatch and checkpoint accounting only. No fixed model cost, quota or literary quality saving is claimed.

## Task files and ordinary use

An immutable manifest is a list of exactly `{id,input:{path,sha256},depends_on:[id,...]}`. IDs are opaque ASCII identifiers, not source text. Limits: 1..256 tasks, each input file <=512000 bytes; no cyclic, missing or duplicate dependencies. Exact same payload/dependencies cannot be resubmitted under another ID to avoid its existing outcome. Project ID is part of the task key. Dependencies release only after explicit **work-unit** independent acceptance, not mere transport completion. This is not a native source/ordered receipt.

`source_tasks.py prepare` now additionally exports `<pack>.tasks/{people,scenes,continuity}.json` and `<pack>.manifest.json` for direct use. Only the single task's `payload.prompt` goes to the writer, never the outer pack, all tasks at once or full book. Task payloads retain source-field task_key; the outer harness task_key is a separate scheduling binding.

```sh
python tools/source_tasks.py prepare --project project.json --chapter chapter-111 --output tasks-c111-v2.json
python tools/task_harness.py add --project project.json --manifest tasks-c111-v2.manifest.json
python tools/task_harness.py run --project project.json --worker-argv worker-v1.json --slots 3 --interval 1 --timeout 180
python tools/task_harness.py report --project project.json
```

All paths/references are local to the project. `worker-v1.json` is `{ "argv":["/absolute/python","/absolute/book/authorized-worker.py"], "files":[{"path":"authorized-worker.py","sha256":"..."}] }`. Declare 1..8 exact code/nonsecret config refs; these and argv are hashed into worker_key, and files rechecked before each execution. No shell is used. Do not put credentials in argv or shared artifacts. The wrapper must use only the operator's currently authorized route and financial/native admission, with actual model identity checking, and must preserve raw request/provider receipts privately. No route/env is probed by the harness. Provider-specific authentication/rate semantics and genuine review remain external; the harness cannot prove the wrapper's declarations or full runtime dependency identity.

The worker reads JSON on stdin: `{task_id,task_key,payload}`. It writes one bounded (<=16384 B) JSON receipt on stdout and saves any source-facing result to a private local file first. stderr is discarded, never copied to shared metrics. Exit error, timeout, malformed/oversize/unbound receipt or an exception means **unknown outcome**. Killing a local process cannot establish whether a provider completed; no automatic retry follows. This runner expects a small trusted wrapper receipt, not model text on stdout.

Worker receipt exact fields:

```json
{
 "task_key":"<outer scheduler key>", "state":"candidate", "author":"actual-writer",
 "provider":"actual-provider", "model":"actual-model", "provider_receipt":"actual-opaque-receipt-id",
 "finish_reason":"stop", "http_status":200,
 "usage":{"input_tokens":null,"cache_read_tokens":null,"cache_miss_tokens":null,"output_tokens":null,"reasoning_tokens":null},
 "model_input_bytes":null, "request_sha256":null,
 "result":{"path":"private-response.json","sha256":"<raw file SHA>"}, "retry_after_seconds":null
}
```

Use only actual usage/request bytes/request SHA/receipt identifiers, otherwise null. Reasoning tokens are a subset of completion/output; cache hits a subset of input, never extra tokens to sum. A source-field result file itself must have `{task_key:<inner field task key>,author,result:<assigned fields>}`, for later source_tasks assembly. Worker state may be candidate, denied, rate_limited, unknown, truncated or invalid_output; it cannot set accepted/native readiness. HTTP 408/504/524 are always unknown, 401/403 denied, 429 rate_limited, other HTTP errors conservatively unknown; finish_reason length is truncated and tool_calls invalid_output even if content parses. A candidate needs author, actual stop finish and matching result SHA. This is structural candidate status, not correct source interpretation. Native validators and independent semantic QA still decide.

Do not treat default zero fields in an older aggregate/client error log as observed provider usage: if the underlying receipt did not report a value, use null here. Receipt author must identify the actual result producer, consistently with the inner field proposal, not merely the wrapper operator.

## Recovery, quality and targeted correction

Completed candidates persist; a restart never repeats them. Interrupted running attempts become unknown. Stale input refs hold before dispatch; stale accepted input/result/quality evidence holds dependencies/reporting. Missing native identity/mode, bad quotes or source-time errors are not repaired by the harness. Use #25 field assembly/native diagnostics and actual targeted independent correction. It does not relocate quotes or guess identities. Reusing an output after exact quote repair is a newly evidenced proposal requiring the appropriate independent native reviews, not automatic acceptance.

For `review`, write an evidence-ref JSON file containing exact `{path,sha256}` to the real independent work-unit review record, then:

```sh
python tools/task_harness.py review --project project.json --task source-OPAQUE --reviewer actual-independent-reviewer --decision accepted --evidence review-ref.json
```

Reviewer must differ from the actual author. Evidence hash and verdict events persist. This checkpoint is **work-unit quality only**, never substitutes native source/order/final/Bible/cast/listening acceptance. For raw field proposals, independent assembly/cross-field review may be more useful than acceptance of each part. Parts have no dependencies and can be assembled without claiming individual harness approval; native genuine source/final reviews still follow.

There is no automatic retry. Explicit `retry --task ... --evidence evidence-ref.json` is available only for known rate_limited/truncated/invalid_output/rejected work and retains all attempt usage/history. An actual 429 Retry-After checkpoints a conservative harness-wide admission cooldown, in addition to the task deadline and configured minimum start interval. It does not sleep indefinitely while holding the operator: queued work remains until a later authorized run. A 429 with no known Retry-After still requires explicit task retry; the worker's actual provider limiter must supply any additional policy. Denied/accepted/running/unknown work cannot be retried. Denial remediation and new permissions are external, not fallback routing.

For an unknown outcome, query existing authorized receipts out of band without resending the request. If a genuine terminal provider receipt is recovered, save it in the exact receipt shape above, then reference it via `resolve --task ... --evidence receipt-ref.json`. Resolution requires actual provider ID and request SHA (and equality with any previously known request SHA), persists its provenance and produces at most a candidate/known terminal failure. If no qualifying receipt is available, the task stays unknown and blocked; do not fabricate one or rename the same request to evade the hold. Native readiness remains unaffected.

Reports include per-attempt worker configuration key, queue and worker-slot elapsed time, HTTP/error/finish class, retry/resolution/quality events, exact request hash, actual bytes when reported, token subtotals and unknown counts. Unknown usage stays null; tokens per accepted work unit include **all** attempts and become null when any contributing usage is unknown. This denominator checks immutable accepted input/result/review refs, but is still a work-unit measure, not native production acceptance. Input-file bytes and Python/task I/O are proxies distinct from actual model input bytes/tokens. Slot occupancy is sum of locally occupied worker-slot time divided by slots × local wave wall; not provider utilization or causal speedup. Incomplete waves have no occupancy estimate. Private DB and raw receipts remain local; report excludes source/result contents, result paths, author and exception/stderr text. Opaque identifiers may still be private metadata; review before sharing.

Default stdout is bounded to six task details/recent attempts/waves/events, with explicit omitted counts and **full-ledger** aggregates. Use `--detail-limit 1..32` for a bounded diagnostic expansion; the full history remains in private SQLite for targeted queries, not repeated model-context ingestion. A summary is not the complete raw evidence archive.

`queue_ms` measures waiting since eligibility within that coordinator run; it excludes previous downtime and time blocked on independent QA/dependencies. Local subprocess timeout, coordinator interruption, unverified receipt, provider timeout/unknown, denial, rate limit, truncation and invalid output have separate sanitized error classes; no exception/body text is needed for triage.

## Matched private replay

Start with a small immutable set of actual already-authorized packs, same model, prompt, source ranges, caps, worker code, rate policy and independent rubric. Compare the prior barrier dispatcher against rolling on that **same** set with defined repeat authorization and unknown-outcome exclusions; never duplicate an unresolved request for comparison. Account for all retries, queue time, actual input/cache/output/reasoning tokens, worker wall and independent usable/accepted units. Keep failure/unknown cases in the denominator; do not compare only fastest successes. For #25 compare complete whole-body cost vs all field tasks rather than pretending repeated input is free. Do not resubmit merely to obtain a benchmark if quota/authorization is absent. Existing actual execution evidence may support a descriptive comparison with its confounds stated.

DEV tests use only local synthetic workers and fixed tasks: rolling refill before a slow unrelated completion, max-three/start interval, Retry-After admission checkpoint, dependencies after independent review, immutable input/result/review, partial success preservation, explicit retry, timeout/interruption unknown holds and external-receipt recovery, invalid usage/binding/tool_calls/length/HTTP errors, plus exported field task → rolling worker → exact assembly → native source import. No real model, novel, paid call, V5 scheduler change or native approval is performed. Dot owns actual private replay and acceptance. Keep #23 baseline and all #16–22/S3/Bible/casting gates unchanged.
