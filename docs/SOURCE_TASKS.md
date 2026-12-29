# Bounded source-facing field tasks

`analyze --stage source` intentionally validates one chapter body before independent source/order/final review. Its model path rejects a chunk smaller than the full source; the older non-staged analysis chunk/continuation/combine path does not produce a staged source request. A larger reasoning cap and blind retry are not reliable repairs for an unknown HTTP 524 outcome or length-truncated JSON. The new **optional offline** task exporter narrows output responsibility while preserving the complete, bounded local chapter and native gates. It does not call a model or change the default source prompt, artistic brief, production configuration or accepted artifacts.

```sh
python tools/source_tasks.py prepare --project project.json --chapter chapter-111 --output tasks-c111-v1.json
```

The pack has three independently executable tasks: people (characters/pronunciations), scenes (beats with native scene/span semantics), and continuity (summary/threads/uncertainties/optional closing_state). Each task has only its field schema plus transitively needed definitions, focused instructions and the same exact numbered local source. No macro, other chapters or history are injected. Source is <=12000 numbered characters, each full prompt <=24000 characters and <=72000 UTF-8 bytes. Exceeding any bound holds, never truncates or silently breaks a source line. This is field decomposition, **not** chronological source chunking. Very long chapters need separate justified handling; no generic safe chunk merge is claimed.

Preparation also writes individual immutable task files and a `.manifest.json` compatible with the optional [rolling task harness](TASK_HARNESS.md). The harness executes an explicit authorized external worker, never selects or calls a provider itself. Each worker receives one field task, not the whole pack; preserve inner source-task and outer scheduling keys separately. Native assembly/review remains unchanged.

Dot delegates the exact `task.prompt` to the authorized source-facing writer, retaining raw request/response and actual usage/outcome receipts separately. No task may access extra source or infer identities. Use one actual author identity across all parts: current native independent review supports one author, so a composite string must not conceal multiple authors from its self-review check. Each response file has exactly:

```json
{"task_key":"<exact exported task_key>","author":"actual-source-writer","result":{"characters":[],"pronunciations":[]}}
```

The example shows the *people* shape only, not a proposed empty answer. Scenes returns beats only; continuity returns its assigned fields. A task key binds prompt/schema/source_key and field group. No task supplies a review. All groups must be present once; source changes require re-export. Preserve usable response files and retry only a known completed/explicitly adjudicated failed part; HTTP 524/timeouts have unknown outcome and must not be blindly duplicated. An old full-body candidate may be split mechanically only as a transparent proposal from its actual original author, with its exact provenance retained; no approval follows.

Write a project-relative list of exact `{path,sha256}` raw response references, then:

```sh
python tools/source_tasks.py assemble --project project.json --chapter chapter-111 --responses responses-c111.json --output source-request-c111-v1.json
python tools/audiobook.py analyze --project project.json --chapter chapter-111 --stage source --input source-request-c111-v1.json
```

Assembly recomputes current source/task keys, validates every assigned schema, merges disjoint top-level fields deterministically, rejects old thread IDs and runs native body/citation/source-time/scene validation plus native review-field generation. The original source and accepted analyses remain unchanged. Output is the existing `{source_key,author,body}` import shape plus an exact-ref provenance sidecar, never a native receipt. CLI outputs must use new paths. Native import issues its actual target/checks; genuine independent source review, chronological order, genuine final review and accept/load are still mandatory. Cross-field errors are holds requiring targeted correction; Python does not guess speaker/name matches, repair quotes, relocate evidence, infer missing participants or accept literary claims. If a body needs optional listener/continuity proofs beyond this field-only contract, use the existing native proof workflow; this exporter does not invent or silently remove them. Such cases can hold at assembly until resolved through that supported path.

## Private replay and limits

On the same isolated fresh chapter and model settings, compare the existing whole-body attempt with this pack. Reuse immutable source, actual raw provider receipts and independent review rubric; do not assume the private C112 split passed. Measure all three attempts' input/cache/output/reasoning tokens, actual bytes, elapsed, queue wait and usable/independently accepted candidate count. Repeated source across three calls costs additional input; there is no proven token/time saving until matched execution. Reasoning saturation and 524 may remain; no streaming/retry/provider adapter or false usage estimate is introduced. Record unknown usage as unknown, not zero. Preserve source/identity/uncertainty/reveal and exact spans; compare #16, #22 and ordinary #23 writer routing. Missing voice/Bible/S3 evidence remains held downstream.

DEV tests use only synthetic source and check exact assembly, raw indentation/Unicode/source preservation, native import compatibility, disjoint schemas, bounded prompts, duplicate/stale/hash/author/quote/old-ID failures. They do not prove actual model usability, literary quality or production correctness. Dot owns private replay and acceptance; this optional path does not restart or modify running V5.
