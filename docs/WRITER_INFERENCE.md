# Scoped writer reasoning policy

This is an opt-in offline Adaption request builder and binding for existing
`task_harness` workers. Legacy/native model routes and scheduling defaults are
unchanged. It does not call a provider, train, upload datasets, automatically
route work, select concurrency, retry, or certify screenplay acceptance.

An immutable task input may contain `writer_inference` with exact keys:

- `provider`: `adaption` (only this documented provider contract is supported).
- `body`: `model`, `messages` (system/user role + content only), `max_tokens`,
  `temperature`, `stream: false`, `response_format: {"type":"json_object"}`.
  Tools, tool_choice and arbitrary extra provider parameters are rejected.
- `task_class`: explicit operator-scoped writer work class.
- `target_ids`: exact current source span IDs, maximum 256.
- `source_scope`: exact `{project_id,chapter_id,source_sha256}` for the current
  local project chapter bytes. Python verifies these against Project, so the same
  bare span ID cannot silently carry a policy into another chapter/source.
- `risk_flags`: explicit source/reveal/audience/complexity risk inventory. Any
  nonempty list keeps provider default reasoning. Python does not judge literary
  ambiguity or infer that a task is safe merely because flags are empty.
- `policy`: null (default) or exact local `{path,sha256}` reference.

The task manifest must bind provider queue `adaption`. Keep the normal exact
`result_contract` as a required contract for every opt-in task, even default
reasoning. Its target list/order must exactly equal inference target_ids. Its
collection/id_field/required_fields/empty_string_fields shape is policy-bound;
missing or downgraded fields cannot borrow an evaluation for a richer contract. The coordinator validates
policy before queuing and again before dispatch. The worker receives
`inference_request` and `inference_binding` beside its existing payload/task keys.
`writer_inference.request(project,spec,result_contract)` is the same offline builder for private
adapters. It omits reasoning_effort by default. Explicit none/low/medium/high
requires a scoped approved policy; compatibility is provider-specific, not
assumed for other endpoints or future models.

A policy JSON has exact keys `version: writer-inference/2`, `provider`, `model`,
`task_class`, `target_ids` (explicit rollout allowlist), `effort`, `author`,
`reviewer`, `source_scope`, `result_shape`, `decision: approved`, and
`evaluation: {path,sha256}`. `result_shape` is the exact result_contract excluding
only target_ids; policy target_ids remains the explicit rollout allowlist. Reviewer must
be distinct from author. Evaluation evidence must contain the same reviewer,
`decision: approved`, `quality_pass: true`, `serious_errors: 0`, and
`scope_sha256 = execution_control.digest({provider,model,task_class,target_ids,effort,source_scope,result_shape})`
of the policy scope. The evaluation file may retain additional matched receipts,
blind scores, sample limits/cache confounds and held-out results privately.
These are claims backed by actual independent work, not fields to fabricate.
The code checks binding/shape, not reviewer authenticity or truth of hearing/text
judgments. A pilot evaluation does not prove every allowlisted target was tested.
Keep rollout bounded and record that distinction. Missing/rejected/stale/same-
author/out-of-scope policy holds before sending; declared risky tasks use default.

For an authorized existing provider worker:

1. Serialize only `inference_request` as the body for the existing authorized
   inference route. Save its exact bytes privately using harness capture_response
   (or an equivalent immutable local ref) *before sending*. Never save auth headers.
2. Preserve raw provider response bytes before parsing using capture_response.
   Return existing actual receipt fields plus `request_evidence` referencing the
   exact wire body and `request_sha256` of those bytes. Preserve actual usage,
   provider receipt, HTTP/finish/error states and response_evidence, including
   failure/empty/length/tool-call cases. Do not replace unknowns with zero.
3. Harness verifies exact body/provider/model against immutable policy. A request
   mismatch/missing binding becomes unverified unknown, never candidate/approval.
   Candidate acceptance and dependencies revalidate policy/evaluation/request refs.
   Independent native writer/source/final/Bible/cast gates remain required.

Reports add per-attempt inference metadata and bounded `inference_cohorts`
aggregated over the full ledger by provider/model/class/effort/policy hash. They
include all attributed attempts/states, worker-slot elapsed sums, unique accepted
work units and actual token subtotals/unknown counts. Unverified/legacy attempts
are separately counted as unattributed; global totals still include them. Worker
wall is not pure network latency, request-wall sums are not concurrent makespan,
and accepted work units are not native production acceptance. Raw requests,
source and response refs are excluded from public report summaries. Review all
opaque metadata before sharing. No savings estimate or policy promotion occurs.

Dot private replay: preserve existing completed matched receipts first. Choose a
small explicitly authorized held-out allowlist and a provisional independently
reviewed policy; use the existing worker with the steps above, same prompts/model/
caps/source windows and native QA rubric. Keep complex/uncertain packs on default.
Do not duplicate unresolved work or change policy to bypass denied/unknown tasks.
An evaluation arm is a new authorized comparison, not a retry/fallback. Retain
all attempt usage, cache status in raw evidence, queue time, worker time, native
quality failures and independent accepted yield; compare matched tasks and state
confounds. Do not pool unmatched cohorts or drop failed/unknown attempts. Rollback
for new work uses policy null/new immutable input under existing authority; it
never overwrites history or retries an existing unknown/denied/accepted task.
The provisional three-in-flight cohort is not a universal concurrency limit;
existing explicit provider limits remain unchanged. No training is involved.

## Scope repair migration (#41 QA)

Ordinary tasks without writer_inference retain their existing optional generic
result contract and default behavior. Pre-fix opt-in tasks/policies cannot prove
this stronger scope and now fail closed; do not rewrite or relabel old requests,
receipts or approvals. Preserve archived comparisons as legacy evidence. For new
known-not-dispatched work create correctly scoped immutable input, manifest and
v2 policy/evaluation backed by actual independent scope review. Do not use new
scope metadata as a retry or alternate route for unknown/denied/accepted work.
Default reasoning still requires explicit source/result scope when opted in.
This binds bookkeeping and rollout scope; it does not parse a prompt to prove
that all source semantics are faithfully represented or replace native QA.
