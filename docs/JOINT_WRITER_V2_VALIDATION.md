# joint/2 delivery evidence and limits

Baseline: `8b14d3df8f26f713a9f3bb0445c62a4bd8cae080`. This is an
explicitly configured, default-off native vertical slice. No production project,
source, legacy approval, provider setting or audio path is activated or migrated.
Use [the operator protocol](JOINT_WRITER_V2.md) for commands and trust boundaries.

## What the implementation changes

The old local source analysis, ordered reconciliation and constrained writer
handoff remain the legacy protocol. Their literary-name/cast coupling is not
removed globally. The optional native protocol replaces those duplicated local
representations with one source-facing writer candidate and one genuine review
queue. Source-local actors and time-scoped literary claims are separate from
opaque qualified performance allocations. Python prepares exact source units,
checks references/provenance/coverage/dependency changes, and materializes normal
native scenes and segments. Existing native qualification, exact-plan director
approval, compiler, render budget, authorization and provider receipt machinery
remain consumers. No legacy semantic verdict is manufactured.

A task supplies a JSON schema, at most eight targets, evidence, explicit unknowns
and qualified slots. Python binds mechanical task/author/hash fields. Invalid
JSON/input echo, missing/duplicate/wrong IDs or fields are terminal repairable
proposals, never successful assets. Valid rows survive a neighboring error.
Genuine unchanged review decisions can be referenced without copying a verdict;
changed targets and cross-field consistency need actual new review. Unknown
transport and policy denial remain quarantined in the existing harness. No
replay, provider switch or limit increase is performed here.

## Frozen 24-case comparison

Fixture: `tests/fixtures/joint_writer_24.json`; runner:
`test_local_writer.LocalWriterTests.test_24_diverse_cases_native_legacy_vs_joint_and_metrics`.
Eight families each have plain, formal Chinese and nonlinear variants: ordinary
exchange, actor/performer wording separation, local audience, postposed/reported
speech, transferable titles, returning local actor, editorial/layout, scoped repair.
The engine contains no fixture answers or genre/name-specific recognizer.

Both protocols receive the same fictional source and intended interpretation;
legacy receives valid native-shaped source/order/QA/context inputs. New writer
outputs are deliberately corrupted before a bounded repair. Reviews/hearing and
model responses are explicit synthetic test fixtures, not actual inference or
production approval. The new path also exercises native validate and render
**dry-run** eligibility; actual unauthorized dispatch remains blocked.

Observed on the delivery run:

| Measure | Result |
|---|---:|
| Cases with joint native plan and eligible dry-run after full fixture QA | 24/24 |
| Legacy adapter reaching native plan validation | 6/24 |
| Exact mechanical units in the 24 cases | 130 |
| Valid first-attempt units retained unchanged | 55 |
| Invalid/missing target rows repaired | 75 |
| Synthetic writer attempts (deliberately two per case) | 48 |
| Initial writer task JSON byte proxy, total | 96,270 |
| Bounded repair task JSON byte proxy, total | 107,447 |
| Independent review task JSON byte proxy, total | 206,238 |
| Complete writer response JSON byte proxy, total | 28,926 |
| Actual inference/TTS calls | 0 |
| Actual model tokens, live throughput and billing saving | unmeasured |

These bytes serialize whole persisted task artifacts, including provenance/schema
metadata; they are **not** measured on-wire prompts. The fixture intentionally
performs repairs, so it does not establish a reduction in call count. The emitted
JSON records per-case Python wall time and outcomes; timings include local native
checks and fixture I/O and do not estimate real model latency.

The other 18 legacy adapter outcomes are holds, **not 18 independently established
product false positives**. Observed holds include source-local participant/cast coupling;
three editorial/layout variants stop at legacy review evidence validation for a
punctuation-only row produced by this fixture adapter. Alternative valid legacy
representations have not been exhausted. This comparison establishes executable
new representation and recovery mechanics, not superior literary accuracy.

Negative controls separately cover unknown mode/capability, ambiguity/rejection,
explicit unavailable identity/knowledge claim, unauthorized voice, invalid/stale
source/review/target/plan, actual same-author review, input echo, duplicate/missing
writer and QA targets, unknown/denied transport, wrong native approval SHA, and
unauthorized real rendering. A shadow test inserts a critical error into the
ordinary bucket: the shadow reports the miss while full QA blocks acceptance.
Selective live acceptance is disabled.

## Regression and issue-family coverage

| Family / prior issues | Treatment in this slice | Focused evidence / residual gap |
|---|---|---|
| A: actor, listener, continuity, performance #16 #17 #27 #30 #31 #33 #36 #39 #44 | Separate local actors/claims from qualified slots; replace name heuristics only inside reviewed v2; preserve v1 proofs | Local 24 cases and legacy listener, postposed/alias, continuity, anonymous/single-event, stage/presentation/shared-actor tests. No actual manuscript replay or universal semantic correctness proof. |
| B: exact source vs delivery #32 #34 #35 #37, terminal metadata | Python copies original text/offsets; reviewed nonspoken coverage; old lexical hints advisory in v2 | Legacy source ingestion/tasks/units, notices, PRECAST and particles tests. Ambiguous editorial text needs genuine QA. New optional oralization/layered sound design is not implemented. |
| C: ownership/readiness/review/reuse #18 #19 #20 #21 #22 #23 #29 | One candidate/review queue and exact-target reuse; existing macro/Bible/casting remains actual authority | Macro/artistic brief/context/writer/research, partial PRECAST, external/processed casting gates; old ready plan/source/analysis/director bytes survive opt-in. No automatic conversion of legacy approvals or new casting policy. |
| D: receipt/capacity/recovery #14 #24 #25 #26 #41 #43 | Reuse existing terminal receipt and exact request/result binding; no new scheduler/provider | Harness/providers/inference/terminal tests plus native model import unknown/denied/duplicate controls. No provider reliability, quota or actual weaker-model performance verified. |
| E: technical audio vs artistic #28 #38 #40 #42 | Existing paths retained; ordinary processed-voice render hold exercised | No audio algorithm/request change, new synthesis, hearing or acoustic claim. Audio suite is not rerun wholesale because these files are unchanged. |
| F: #13 smoke workflow | Legacy entry points remain; no new publication workflow | CLI structured result and existing pipeline tests. No external smoke/production deployment. |

Target invalidation tests distinguish delivery-only changes from literary-prefix
changes; allocation withdrawal retains only genuinely accepted source axes and
still blocks execution. Old positives cannot override a later negative. A ten-node
synthetic dependency traversal verifies each shared ancestor once per operation
and verifies it again on the next operation (no persistent stale approval cache).

Focused commands (no discovery/full suite):

```sh
PYTHONPATH=tools:tests /workspace/audio-noval/.venv/bin/python -m unittest \
  test_local_writer test_pipeline test_context test_macro_bible test_artistic_brief \
  test_anonymous_voice test_single_event_audition test_observed_speaker_listener \
  test_postposed_speaker test_postposed_proofs test_attribution_alias \
  test_event_speaker_continuity test_author_notices test_writer_handoff \
  test_joint_writer_research test_task_harness test_task_harness_providers \
  test_writer_inference test_writer_terminal test_voice_stages test_voice_presentations \
  test_scoped_voice_groups test_external_casting \
  test_processed_casting.ProcessedCasting.test_native_writing_allowed_but_render_and_quality_entry_points_hold

PYTHONPATH=tools:tests /workspace/audio-noval/.venv/bin/python -m unittest \
  test_precast test_precast_preflight test_source_workflow test_source_units \
  test_source_tasks test_dialogue_particles test_performance_boundaries test_render_budget
```

The first command passed **271 tests in 51.877s**, including the 18 new tests
(and their 24-case subtest matrix). The second passed **61 tests in 8.522s**.
`git diff --check` also passed. No full test suite was run.

## Private matched replay and migration

1. Preserve a manifest of one already-ready legacy control and one small blocked
   chapter. Keep source/catalog/history/approvals immutable; use an isolated copy
   of project configuration/output. Do not relabel an old catalog or approval SHA.
2. Verify actual current macro Bible and consumed voice qualifications first.
   Enable `joint/2` only in that isolated copy; `prepare` emits a bounded packet.
   Do not rewrite literary actor wording to match a cast role. The writer chooses
   from qualified opaque slots, while independent QA sees actual casting context.
3. Use separate real writer and reviewer role contexts with the structured task
   artifacts and existing harness receipts. Retain original requests/raw/results,
   failures, usage and elapsed time. Reuse genuine exact decisions; repair only
   invalid/changed targets. Do not use manual attestation to disguise model work.
4. Keep **identical full independent review** for baseline and joint outputs.
   Check fidelity/reveal/identity, allocation, editorial coverage and exact native
   preview. Only actual explicit preview approval can produce the native script
   review. Materialize, validate and dry-run; no provider dispatch in this pilot.
5. On the same outputs, replay frozen risk flags/sample in shadow. Count critical
   misses in ordinary material, unnecessary holds, escalations, repeated decisions,
   evidence I/O, repair count, invalidation scope and accepted units/minute including
   all actual work. Do not attribute scheduling/provider changes to this protocol.
6. Confirm old control hashes and native approvals remain byte-identical. A revised
   plan requires explicit archival, not replacement of old evidence. Roll back by
   continuing the preserved legacy branch; do not reinterpret v2 facts as v1 rows.

Bounds (48KB source, 256 units, 8 targets/task, 48KB task) deliberately hold larger
assemblies rather than truncate them. Detailed multi-layer execution, v2 optional
oralization, automatic legacy migration, reduced live QA and large-window assembly
remain outside this vertical slice. Real literary miss rate, weaker-model usability
and actual efficiency need Dot's matched source-bound replay. Production switch or
reduced live independent review still needs the owner's later approval.
