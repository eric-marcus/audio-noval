# Macro-backed production Bible

Refs #23. This opt-in path supports independently reviewed whole-book literary understanding, broad plot and principal character arcs, followed by genuine auditions and an approved Bible, followed by just-in-time source-facing chapter work and screenplay. Legacy chapter-backed production remains the default.

Use a new versioned production configuration and output directory. Set `preproduction.required` to `true` and `preproduction.basis` to `"macro"`. Keep the full real chapter catalog and exact sources. Configure a genuinely independently reviewed `artistic_brief` using [ARTISTIC_HANDOFF.md](ARTISTIC_HANDOFF.md). Its referenced reading notes must explicitly cover every catalogued chapter. A manifest alone cannot establish literary understanding. The independent readers must assess that substance against the book.

## Whole-book input

Supply a private JSON document with the following exact fields. `tests/test_macro_bible.py` constructs a synthetic executable example. It contains synthetic review and audio fixtures solely for testing.

| Field | Supplied content |
| --- | --- |
| `schema_version` | `macro/1` |
| `project_id`, `author` | Actual project and director identities |
| `sources` | Exact ordered `preproduction.sources(project, project.data['chapters'])` result, including every source path and SHA |
| `artistic_brief` | Exact configured `{path, sha256}` reference to the reviewed brief |
| `narration` | `{direction}` with at most 500 characters, used for auditions |
| `roles` | Role-name map, including `narrator`, with `profiles` and `evidence` only |
| `core_roles` | Unique names from roles, including narrator, requiring core auditions |
| `questions` | At most 30 explicit questions, each resolved in the independent review |
| `review` | Actual independent review described below |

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

Actual audition execution additionally requires its exact preview SHA via `--approved-sha256`. This document grants no provider or budget authorization. `approve-bible --input <native-casting-approval.json>` verifies the generated approval by recomputing the existing native audio decision from local receipts without making new provider calls. Changed choices, missing receipts, incomplete decisions and unapproved IDs hold. The new mode currently integrates this native autonomous evidence path only. Hand-editing a manual casting map cannot approve it. Sparse audition excerpts do not establish absence of later co-scenes. This mode therefore compares every principal-role pair and uses distinct actors for all roles. Casting aliases and shared-voice groups are not introduced by this path. Legacy manual approval and reviewed shared groups retain their existing behavior.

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
