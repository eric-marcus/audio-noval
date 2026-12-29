# Macro-backed production Bible

Optional independently reviewed per-character voice windows and their native
audition/Bible/runtime path are described in [VOICE_STAGES.md](VOICE_STAGES.md).
An independently established single audible event with unknown person identity
can use the narrowly scoped [anonymous performer path](ANONYMOUS_VOICE.md).

Refs #23. This opt-in path supports independently reviewed whole-book literary understanding, broad plot and principal character arcs, followed by genuine auditions and an approved Bible, followed by just-in-time source-facing chapter work and screenplay. Legacy chapter-backed production remains the default.

Use a new versioned production configuration and output directory. Set `preproduction.required` to `true` and `preproduction.basis` to `"macro"`. Keep the full real chapter catalog and exact sources. Configure a genuinely independently reviewed `artistic_brief` using [ARTISTIC_HANDOFF.md](ARTISTIC_HANDOFF.md). Its referenced reading notes must explicitly cover every catalogued chapter. A manifest alone cannot establish literary understanding. The independent readers must assess that substance against the book.

## Whole-book input

Supply a private JSON document with the following required fields and the optional casting group field. `tests/test_macro_bible.py` constructs a synthetic executable example. It contains synthetic review and audio fixtures solely for testing.

| Field | Supplied content |
| --- | --- |
| `schema_version` | `macro/1` |
| `project_id`, `author` | Actual project and director identities |
| `sources` | Exact ordered `preproduction.sources(project, project.data['chapters'])` result, including every source path and SHA |
| `artistic_brief` | Exact configured `{path, sha256}` reference to the reviewed brief |
| `narration` | `{direction}` with at most 500 characters, used for auditions |
| `roles` | Role-name map, including `narrator`, with `profiles`, `evidence` and optional independently reviewed `audition_trials` ([contract](REVIEWED_CASTING.md)) |
| `core_roles` | Unique names from roles, including narrator, requiring core auditions |
| `questions` | At most 30 explicit questions, each resolved in the independent review |
| `review` | Actual independent review described below |
| `casting_voice_groups` | Optional reviewed casting-only groups using the #27 shape described below |

Each role has 1–4 audition profile strings of at most 400 characters and 1–8 actual source excerpts. Each excerpt is `{chapter_id, start_line, end_line, quote}` with exact source text at valid 1-based lines and a quote of at most 1500 characters. These are casting materials, not accepted local chapter facts. The reviewer must assess identity, stable vocal evidence, ambiguity, trial suitability and coverage. A mere character mention does not establish who speaks. Use genuine source excerpts suitable for the existing audition planner and inspect its preview. All speakers eventually used by a formal screenplay need approved locks. An undeclared speaker holds and requires a revised, re-reviewed input and genuine casting approval.

The review has exact keys `target_sha256`, `reviewer`, `decision`, `comprehension`, `coverage`, `identity`, `casting`, `uncertainty`, and `resolutions`. Compute the target using `execution_control.digest` on the whole document with `review` omitted. Actual approval uses `decision="approved"`; reviewer identity must differ from both director authors, ignoring case and surrounding whitespace. Each explanation is nonblank and at most 800 characters. `resolutions` maps exactly every question to a nonblank actual decision. Do not fabricate review statements or copy an old target SHA. Reviewers must hold unresolved material comprehension, identity or casting uncertainties. Source/hash validation cannot prove literary comprehension or honest review.

The private input is bounded to 16 MB and at most 2000 roles. Existing artistic brief and note bounds still apply. It is validated locally and is never injected wholesale into writer prompts. Whole-book prose, plot arcs and audition profiles stay outside local writer context. Only the existing reviewed baseline and applicable source-time-scoped artistic advice are projected.

## Native commands

With `project` set to the new production configuration, first compile the externally reviewed inputs without provider calls.

```bash
python tools/audiobook.py build-bible --project "$project" --macro-input incoming/macro-bible.json --dry-run
python tools/audiobook.py build-bible --project "$project" --macro-input incoming/macro-bible.json
```

This path does not combine with `--director-model`, `--event-chain`, legacy director budgets or volume reuse. The macro input already contains independently reviewed global direction. Its review replaces the chapter-derived outline review for this explicit mode. It does not replace any local chapter review.

Run [native autonomous auditions](CASTING.md) against the new draft, using a genuine provider-backed catalog, explicit approved budget and actual audio review. For example, with explicitly authorized values set in the shell, preview the exact contract.

```bash
python tools/audiobook.py casting-auto --project "$project" --input incoming/catalog.json --model "$audio_model" --max-requests "$requests" --max-audio-seconds "$audio_seconds" --max-model-calls "$calls"
```

`casting-auto` holds the whole dispatch with `partial` and per-role `metrics.unresolved` if any role has no usable trials, empty compiled text or no compatible candidate. Inspect these diagnostics before approving a budget. See [source-bound admission](CASTING.md#source-bound-autonomous-audition-admission). Actual audition execution additionally requires its exact preview SHA via `--approved-sha256`. This document grants no provider or budget authorization. `approve-bible --input <native-casting-approval.json>` verifies the generated approval by recomputing the existing native audio decision from local receipts without making new provider calls. Changed choices, missing receipts, incomplete decisions and unapproved IDs hold. The new mode currently integrates this native autonomous evidence path only. Hand-editing a manual casting map cannot approve it. Sparse audition excerpts do not establish absence of later co-scenes. This mode therefore compares every principal-role pair and defaults to distinct actors. Explicit independently reviewed casting-only groups may permit actor reuse through the existing #27 audio gates. Casting aliases are not introduced. Legacy manual approval and reviewed groups retain their existing behavior.

## Optional reviewed casting groups

`casting_voice_groups` is optional on `macro/1`. Omitting it preserves the original macro behavior and serialized plan shape. It uses the existing #27 group shape and bounds. Each of at most 16 groups has exactly `roles`, `reason` and `evidence`. Supply 2–8 unique canonical character roles, a nonblank independent-review reason, and 1–8 unique evidence IDs. Groups must be disjoint and contain only declared character roles. Narrator, aliases and unknown roles are rejected.

Evidence IDs refer to the already source-validated audition excerpts in `roles`. Generate their deterministic index locally with `macro_bible.casting_evidence(document)`. Each key is `execution_control.digest(["macro-casting-evidence/1", role_name, exact_excerpt])[:20]`. A group must cite at least one such excerpt for every member and no excerpt belonging to another role. This binds the group to actual chapter/line/quote evidence and to each separate role. Existing full-catalog source hashes and the current reviewed brief remain required.

The whole macro document, including these groups, is included in the independent review target SHA. The reviewer must confirm separate source-time roles, suitable role-specific casting evidence and permitted performance differentiation. The group conveys casting permission. It conveys no identity, alias, relationship or future-plot facts to a writer. It does not mean one person using different stage voices. It does not require choosing the same voice ID. The normal source-time identity and reveal guards continue to decide local interpretation.

For a genuinely reviewed group, the native audition plan includes the exact group and requires a timed paired performance review even for supporting roles with no overlapping audition scene. Every role still needs its own actual trial material, compatible provider candidate and passing audio evaluation. Identical audio cannot stand in for separate role auditions. Grouped voices must pass performance differentiation under their supplied role directions. Ungrouped roles retain the conservative distinct-actor rule, and narrator cannot join a group.

Existing automatic approval recomputes the plan and decision from native audio receipts locally. Editing group membership/reason/evidence, source text, role profiles, the review or chosen voices invalidates the corresponding bindings. Add or change groups by preparing a new actually reviewed macro document, rebuilding its Bible draft and obtaining a current native audition decision and Bible approval. Do not copy a legacy evidence ID into the new namespace, reuse an old review target, patch a receipt or manually edit an approval. Reuse of cached material is governed by the existing exact native bindings.

The source-facing writer still receives only the applicable reviewed artistic baseline and local source/analysis materials. Group membership and group reasons remain outside that context. No change is made to the local acceptance sequence, plan provenance or independent script/render approval gates.

## Before each formal writer window

After Bible approval, use existing `analyze --stage source`, `order`, `review`, `accept` for the chapter being produced. The source-facing writer supplies precise local interpretation. Independent native reviewers assess it. All preceding catalogued chapters must have current accepted ordered analyses before the current chapter can be accepted. No later chapter analysis is required. Macro mode enforces staged semantic review for every chapter, even without `semantic_review_from`.

Then use the real native entry points.

```bash
python tools/audiobook.py context --project "$project" --chapter "$chapter" --start-line "$start" --end-line "$end"
python tools/audiobook.py generate --project "$project" --chapter "$chapter" --dry-run
```

Actual generation uses the existing authorized script route. Existing bounded source windows, source-time identity/reveal rules, attribution, fidelity, independent script review, style pilot, batch ownership and render/listening gates remain. The current accepted analysis reference is recorded as `local_analysis` in contexts and plans. Its SHA also binds the prompt and generation checkpoints. Current chapter or ordered-prefix changes invalidate dependent plans and in-flight generation. Source changes anywhere still invalidate the whole-book Bible. Context and plan validation recheck dependencies without trusting an old approval label.

Pilot selection and batch creation operate on the locally ready range. They do not make an unreviewed chapter ready. Macro direction remains in the director-only batch packet. Existing chapter-backed Bible files and projects without the new option keep their original requirements and serialization.

## Migration and verification limits

Existing provisional macro notes and reviewed briefs may be reused only if their current exact source and review bindings validate and their explicit coverage includes the full current catalog. They are not native chapter receipts. Create the actual macro input and independent comprehension/casting review, build a new draft, obtain its real audition decision and approve that exact Bible. Preserve old configurations and artifacts for rollback. Do not transplant an old approval SHA or disable native review settings.

DEV verification uses temporary synthetic books, locally generated test waveforms and simulated audio judgments. It covers native draft, audition receipt validation, Bible approval, just-in-time chapter acceptance, context, generation preparation, plan import/validation and read-only render preview, plus source/review/hash rejection and legacy regressions. It establishes no real-source comprehension, audition quality, literary quality, production throughput or paid-provider success. Dot owns the independent private replay and actual approvals.
