# Bounded rolling work-unit harness

This optional private harness executes an explicitly supplied local worker command with at most three occupied slots and a configured minimum start interval. It refills a slot when unrelated work completes, without a group barrier. SQLite checkpoints are per-project (`output_dir/.task-harness.sqlite3`); an exclusive coordinator lock prevents simultaneous ownership. There is **no provider adapter, endpoint, API key, financial authorization, fallback, rendering or automatic native publication**. Existing route/quota/admission checks remain the actual worker's responsibility. The cap is an upper bound, not a claim that three provider slots or included quota are available. Choose the lower actually authorized concurrency/rate.

Ledger schema version/project identity are checked. An unrecognized pre-existing database or different project's ledger holds; the harness does not reinitialize or overwrite it.

The supplied PM waves used different ranges, so their 36.1% wall difference is observational, not a matched causal saving. DEV's controlled fixture establishes rolling dispatch and checkpoint accounting only. No fixed model cost, quota or literary quality saving is claimed.

## Task files and ordinary use

An immutable manifest is a list of exactly `{id,input:{path,sha256},depends_on:[id,...]}`. IDs are opaque ASCII identifiers, not source text. Limits: 1..256 tasks, each input file <=512000 bytes; no cyclic, missing or duplicate dependencies. Exact same payload/dependencies cannot be resubmitted under another ID to avoid its existing outcome. Project ID is part of the task key. Dependencies release only after explicit **work-unit** independent acceptance, not mere transport completion. This is not a native source/ordered receipt.

An opt-in task may additionally declare immutable `provider` and
`result_contract` fields as described below. Legacy manifests and keys remain
unchanged. Recognized v1 ledgers migrate additively under the coordinator lock;
historical tasks/attempts are retained, never relabeled with a provider or replayed.

`source_tasks.py prepare` now additionally exports `<pack>.tasks/{people,scenes,continuity}.json` and `<pack>.manifest.json` for direct use. Only the single task's `payload.prompt` goes to the writer, never the outer pack, all tasks at once or full book. Task payloads retain source-field task_key; the outer harness task_key is a separate scheduling binding.

```sh
python tools/source_tasks.py prepare --project project.json --chapter chapter-111 --output tasks-c111-v2.json
python tools/task_harness.py add --project project.json --manifest tasks-c111-v2.manifest.json
python tools/task_harness.py run --project project.json --worker-argv worker-v1.json --slots 3 --interval 1 --timeout 180
python tools/task_harness.py report --project project.json
```

All paths/references are local to the project. `worker-v1.json` is `{ "argv":["/absolute/python","/absolute/book/authorized-worker.py"], "files":[{"path":"authorized-worker.py","sha256":"..."}] }`. Declare 1..8 exact code/nonsecret config refs; these and argv are hashed into worker_key, and files rechecked before each execution. No shell is used. Do not put credentials in argv or shared artifacts. The wrapper must use only the operator's currently authorized route and financial/native admission, with actual model identity checking, and must preserve raw request/provider receipts privately. No route/env is probed by the harness. Provider-specific authentication/rate semantics and genuine review remain external; the harness cannot prove the wrapper's declarations or full runtime dependency identity.

The worker reads JSON on stdin: `{task_id,task_key,payload}`, plus `provider` and
`result_contract` when explicitly bound by the task. These are local adapter
instructions, not a reason to repeat source/context to the model. It writes one
bounded (<=16384 B) JSON receipt on stdout and saves any source-facing result to
a private local file first. stderr is discarded, never copied to shared metrics.
Exit error, timeout, malformed/oversize/unbound receipt or an exception means
**unknown outcome**. Killing a local process cannot establish whether a provider
completed; no automatic retry follows. This runner expects a small trusted
wrapper receipt, not model text on stdout.

The CLI now saves worker stdout privately before parsing the receipt, including
partial output after a subprocess timeout. It records a SHA reference in private
attempt metrics, not its contents or path in reports. A failed/oversized worker
output is bounded to a 16 MiB prefix with actual byte count and explicit
truncation flag. This is wrapper evidence, **not** a fabricated provider receipt.
It cannot recover a provider body the worker discarded or guarantee capture
after a machine/coordinator crash before the subprocess runner returns.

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

Use only actual usage/request bytes/request SHA/receipt identifiers, otherwise null. Reasoning tokens are a subset of completion/output; cache hits a subset of input, never extra tokens to sum. A source-field result file itself must have `{task_key:<inner field task key>,author,result:<assigned fields>}`, for later source_tasks assembly. Worker state may be candidate, denied, rate_limited, quota_limited, unknown, truncated or invalid_output; it cannot set accepted/native readiness. HTTP 408/504/524 are always unknown, 401/403 denied, 429 rate_limited (or quota_limited with explicit insufficient_quota code), other HTTP errors conservatively unknown; finish_reason length is truncated and tool_calls invalid_output even if content parses. A candidate needs author, actual stop finish and matching nonempty result SHA. This is structural candidate status, not correct source interpretation. Native validators and independent semantic QA still decide.

Optional receipt fields are `error_code` (opaque actual provider error code),
`quota_reset_at` (documented provider reset converted to absolute Unix **seconds**,
or null), and `response_evidence` (exact local path/SHA). Quota observations require
an explicitly provider-bound task. A complete HTTP200 with absent/empty output is
`invalid_output`, not a usable candidate. A completed malformed model body must
also be reported as `invalid_output`, retaining its actual terminal status,
finish, usage and receipt; a truncated body with finish `length` is `truncated`.
Do not call these unknown merely because model JSON failed to parse. A reset or
lost response with no verified terminal receipt remains unknown.

The actual authorized worker must save the provider response **before** parsing
model content. It can call `task_harness.capture_response(project, raw_bytes)`
(<=16 MiB, private fsynced file, exact SHA), then include that reference as
`response_evidence`, and classify parsing failure without losing measured usage.
Persist actual request metadata, selected nonsecret response headers and receipt
ID separately as well; do not log Authorization, cookies or URL query secrets.
No HTTP adapter or provider capability is inferred by this helper. Supplied raw
references are checked on receipt and before candidate review/dependency use.

## Separate provider queues and complete targets

Add `"provider":"economy"` or `"provider":"flash"` to each **new**, already
authorized task. Use opaque IDs consistently in the manifest and actual receipt.
The harness does not discover endpoints, select accounts, route fallback or grant
quota. One worker can dispatch explicitly by the bound ID; it must still enforce
its real provider authorization. A mismatched provider receipt holds unknown.
An existing task's provider cannot change. Duplicate exact work cannot switch
providers, and denied/unknown/running payloads also cannot evade the hold by
changing task ID or dependencies. This does not detect semantic resubmission in
rewritten input: operators must never repackage policy-denied work to evade it.

The worker config may add a `providers` map, for example:

```json
{"providers":{"economy":{"slots":2,"interval":0},
              "flash":{"slots":3,"interval":6}}}
```

Merge this with its existing `argv` and exact `files` fields. These values are
explicit operator-selected operating points, not detected limits, guaranteed
availability, default brand settings or permission to spend. The global 1..3
slot cap and global start interval still apply. A new provider queue defaults
to one in-flight task and zero additional interval. Configured per-provider slots
and minimum start intervals persist, as does the next permissible start time.
Independent eligible queues can refill while another provider is in cooldown.

Actual 429 `Retry-After` seconds persist a **provider-specific** deadline.
An explicit 429 `insufficient_quota` persists its separate `quota_reset_at`;
missing reset holds that provider indefinitely instead of guessing a daily time.
Legacy unbound tasks retain their conservative global rate limiter. Do not mix
legacy unbound work into a claimed fully isolated provider comparison.
Known resets release admission only: no failed request is automatically retried.
If availability is genuinely confirmed out of band, save an observation JSON
`{"provider":"economy","available_at":<actual Unix seconds>}` and reference it
through `quota-reset --provider economy --evidence observation-ref.json`.
This records external evidence, clears only quota holds, and preserves any
independent rate-limit deadline. It cannot unlock denied or unknown tasks.
Do not use a fabricated observation or guessed reset to bypass limits.

For bounded target writing, an optional immutable manifest `result_contract` is:

```json
{"collection":"items","id_field":"id","target_ids":["a","b"],
 "required_fields":["text","emotion"]}
```

Target IDs are opaque exact strings (1–80 ASCII letters/digits/underscore/hyphen/colon), including native source spans such as `L1:0-2`. They are never normalized or interpreted as paths. Collection, ID-field and required-field names retain their narrower original syntax.

A required string may explicitly permit the literal empty string while remaining mandatory:

```json
{"collection":"items","id_field":"id","target_ids":["L1:0-2"],
 "required_fields":["text","risk"],"empty_string_fields":["risk"]}
```

`empty_string_fields` is optional and must be a distinct subset of `required_fields`. Those fields must contain strings: `""` or a nonblank string passes; missing, null, non-string and whitespace-only values fail. Thus `risk:""` means no risk, while omitted `risk` is incomplete. Other required fields retain their existing behavior; omitting this option changes no legacy manifest semantics.

The result file must then be valid JSON containing exactly one item per target,
no duplicate/missing/extra IDs or duplicate JSON object fields, and all required fields non-null (strings nonblank except the explicit empty-string option).
Empty text, a clipped JSON tail or a missing last target holds `invalid_output`
even with HTTP200/stop. This does not prove literary completeness, factual truth,
valid emotion vocabulary or native acceptance. Existing native field schemas,
source checks and independent semantic review remain necessary. This contract
is opt-in; it does not impose an `items` schema on legacy source-field tasks.
Contracts remain immutable, including the optional field list. Do not edit an existing task's contract or ledger, relabel an old hold, invent a new dispatch receipt, or retry/switch a denied or unknown request. To check an already retained terminal result without a provider call, construct the corrected contract locally and run `result_contract(contract)` followed by `complete_result(retained_result_bytes, contract)` from `tools/task_harness.py`. Use the exact result JSON bound by the existing receipt (not the outer provider envelope); this is read-only completeness verification, not a native approval or ledger state change. Keep original request/result hashes and usage. For newly scheduled authorized work, bind the appropriate contract before the first dispatch; continue existing feedback/recovery rules for prior attempts.

Incomplete packs remain held with their raw evidence. Do not silently publish a
valid-looking subset or redo already approved targets. Prepare an explicit
smaller correction packet through the existing writer feedback/native review
path, preserving its prior accepted rows and accounting for every attempt.
Never split or reroute policy-denied/unknown work to evade its hold.

Do not treat default zero fields in an older aggregate/client error log as observed provider usage: if the underlying receipt did not report a value, use null here. Receipt author must identify the actual result producer, consistently with the inner field proposal, not merely the wrapper operator.

## Recovery, quality and targeted correction

Completed candidates persist; a restart never repeats them. Interrupted running attempts become unknown. Stale input refs hold before dispatch; stale accepted input/result/quality evidence holds dependencies/reporting. Missing native identity/mode, bad quotes or source-time errors are not repaired by the harness. Use #25 field assembly/native diagnostics and actual targeted independent correction. It does not relocate quotes or guess identities. Reusing an output after exact quote repair is a newly evidenced proposal requiring the appropriate independent native reviews, not automatic acceptance.

For `review`, write an evidence-ref JSON file containing exact `{path,sha256}` to the real independent work-unit review record, then:

```sh
python tools/task_harness.py review --project project.json --task source-OPAQUE --reviewer actual-independent-reviewer --decision accepted --evidence review-ref.json
```

Reviewer must differ from the actual author. Evidence hash and verdict events persist. This checkpoint is **work-unit quality only**, never substitutes native source/order/final/Bible/cast/listening acceptance. For raw field proposals, independent assembly/cross-field review may be more useful than acceptance of each part. Parts have no dependencies and can be assembled without claiming individual harness approval; native genuine source/final reviews still follow.

There is no automatic retry. Explicit `retry --task ... --evidence evidence-ref.json` is available only for known rate_limited/quota_limited/truncated/invalid_output/rejected work and retains all attempt usage/history. Actual cooldowns apply as above. Future rate/quota deadlines remain checkpoints until a later authorized run. A 429 with no known Retry-After still requires explicit task retry; the worker's actual provider limiter must supply any additional policy. Denied/accepted/running/unknown work cannot be retried. An explicit content-policy 403 remains denied; no retry or provider-switch fallback is allowed. Denial remediation and new permissions are external, not fallback routing.

For an unknown outcome, query existing authorized receipts out of band without resending the request. If a genuine terminal provider receipt is recovered, save it in the exact receipt shape above, then reference it via `resolve --task ... --evidence receipt-ref.json`. Resolution requires actual provider ID and request SHA (and equality with any previously known request SHA), persists its provenance and produces at most a candidate/known terminal failure. If no qualifying receipt is available, the task stays unknown and blocked; do not fabricate one or rename the same request to evade the hold. Native readiness remains unaffected.

Reports include per-attempt worker configuration key, queue and worker-slot elapsed time, HTTP/error/finish class, retry/resolution/quality events, exact request hash, actual bytes when reported, token subtotals and unknown counts. Unknown usage stays null; tokens per accepted work unit include **all** attempts and become null when any contributing usage is unknown. This denominator checks immutable accepted input/result/review refs, but is still a work-unit measure, not native production acceptance. Input-file bytes and Python/task I/O are proxies distinct from actual model input bytes/tokens. Slot occupancy is sum of locally occupied worker-slot time divided by slots × local wave wall; not provider utilization or causal speedup. Incomplete waves have no occupancy estimate. Private DB and raw receipts remain local; report excludes source/result contents, result paths, author and exception/stderr text. Opaque identifiers may still be private metadata; review before sharing.

Default stdout is bounded to six task details/recent attempts/waves/events, with explicit omitted counts and **full-ledger** aggregates. Use `--detail-limit 1..32` for a bounded diagnostic expansion; the full history remains in private SQLite for targeted queries, not repeated model-context ingestion. A summary is not the complete raw evidence archive.

`queue_ms` measures waiting since eligibility within that coordinator run; it excludes previous downtime and time blocked on independent QA/dependencies. Local subprocess timeout, coordinator interruption, unverified receipt, provider timeout/unknown, denial, rate limit, truncation and invalid output have separate sanitized error classes; no exception/body text is needed for triage.

## Matched private replay

Start with a small immutable set of actual already-authorized packs, same model, prompt, source ranges, caps, worker code, rate policy and independent rubric. Compare the prior barrier dispatcher against rolling on that **same** set with defined repeat authorization and unknown-outcome exclusions; never duplicate an unresolved request for comparison. Account for all retries, queue time, actual input/cache/output/reasoning tokens, worker wall and independent usable/accepted units. Keep failure/unknown cases in the denominator; do not compare only fastest successes. For #25 compare complete whole-body cost vs all field tasks rather than pretending repeated input is free. Do not resubmit merely to obtain a benchmark if quota/authorization is absent. Existing actual execution evidence may support a descriptive comparison with its confounds stated.

DEV tests use only local synthetic workers and fixed tasks: rolling refill before a slow unrelated completion, max-three/start interval, Retry-After admission checkpoint, dependencies after independent review, immutable input/result/review, partial success preservation, explicit retry, timeout/interruption unknown holds and external-receipt recovery, invalid usage/binding/tool_calls/length/HTTP errors, plus exported field task → rolling worker → exact assembly → native source import. No real model, novel, paid call, V5 scheduler change or native approval is performed. Dot owns actual private replay and acceptance. Keep #23 baseline and all #16–22/S3/Bible/casting gates unchanged.

## Strict writer items and terminal diagnostics (Refs #43)

An HTTP200 JSON object is not evidence of a usable writer result. The existing
bound target contract already rejects an input-shaped `scenes`/`targets` echo
without the required collection; `finish_reason=length` always holds the whole
attempt as `truncated`, even if its content looks parseable. Unknown dispatches
and unverified worker receipts remain distinct and cannot be blindly replayed.
Native `writer_handoff.record` separately validates its own exact `proposals`
format, source/particle permissions and provenance; `items` is not a replacement
for that native contract or an independently accepted asset.

For workers whose assigned output is precisely `id/text/intent/risk`, opt into:

```json
{"collection":"items","id_field":"id",
 "target_ids":["L1:0-2","L2:0-2"],
 "required_fields":["text","intent","risk"],
 "empty_string_fields":["risk"],"output_schema":"writer-items/1"}
```

This additionally requires exactly one top-level `items` key, exact ordered
unique target IDs, exactly those four fields per row, and string values. `text`
and `intent` must be nonblank; `risk` may be the literal empty string only when
explicitly allowed as above. No missing, extra, duplicated or clipped rows/keys,
input echo or wrongly typed values qualify. There is no partial salvage. This
is a structural **candidate** only: source fidelity, identity/reveal boundaries,
independent literary QA and all native Bible/casting/final gates still apply.

The schema is opt-in, not an automatic reinterpretation of old generic/source
field contracts. Existing contracts keep their former semantics. Changing it
requires a new immutable task scope; do not rewrite an old task/ledger or
retroactively mark a held result successful. #41 binds the full result shape
into the evaluated inference policy: a policy for a different shape cannot
silently authorize this one. No model, output limit, reasoning effort, provider
routing, concurrency or prompt is changed by this schema.

`output_validation_reason` is an opaque diagnostic in attempt metrics. Examples:
`missing_collection` for an input echo without items, `malformed_json` for an
incomplete JSON body, `target_count`, `target_ids`, `target_order`,
`unexpected_fields`, `field_type`, `required_field`, `empty_output` or
`missing_result`. It is null when output validation passed or was not applicable;
null by itself never proves success. Terminal transport/finish precedence still
applies: a malformed length-limited result is `truncated`/`output_length` **with**
`malformed_json`; HTTP524 remains `unknown`, policy403 remains `denied`, and a
worker-declared invalid result is never promoted just because the shape passes.
The attempted result SHA/byte count is retained for verified terminal results;
actual finish, request/response refs, usage and author remain recorded without
placing raw text in the shared report. Reasoning tokens remain part of output
tokens, not additional tokens to sum.

Workers must capture the complete raw provider body with `capture_response`
**before** parsing, then emit the existing verified receipt with real terminal
HTTP/finish/usage and exact `result` bytes when available. On a confirmed terminal
body that cannot parse, return `invalid_output` (or actual `length`) plus retained
raw `response_evidence`; do not throw and disguise it as an unknown dispatch.
Conversely malformed worker stdout alone does not prove that a provider finished:
the harness keeps that receipt-unverified outcome unknown and saves its stdout.
No provider adapter or fabricated terminal receipt is introduced here.

For private read-only replay, call `result_contract(contract)` and
`result_failure(exact_retained_result_bytes,contract)` locally. Preserve the
outer response/request/usage receipts and use the exact retained inner content,
not a repaired JSON tail or manually relabeled output. This performs no provider
call, approval or ledger transition. Compare the echo, malformed-length response
and a valid unchanged control under the same declared scope. Verify the exact
state and diagnostic with a genuine worker receipt on a private harness copy.
Do not alter original history or unapproved inference settings. A known held
attempt may receive an explicitly authorized bounded correction with its own
receipt through existing retry/feedback paths; retain all failed-attempt cost,
keep approved targets frozen, and review the result independently. Never retry
unknown/policy-denied work or infer a generally suitable budget from one recovery.
