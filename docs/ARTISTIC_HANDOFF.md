# Global artistic director → source-facing writer

The product role split is fixed: director owns artistic thesis, macro narrative/event arc and principal character trajectories; writer/source-analysis owns precise local interpretation, source-time knowledge, attribution/mode/uncertainty and faithful artistic screenplay, permitted oralization and performance intent. Python performs deterministic preparation/routing/validation. Independent QA checks fidelity, continuity, reveals and art. This optional integration makes the handoff concrete without rewriting historical artifacts or weakening native source/order/final/Bible/cast/render gates.

## Provisional global direction before chapter finalization

Prepare explicitly authored local JSON notes, not raw chapters. A note has chapter_id, source_sha256, summary (<=1200 chars), uncertainties (<=6 strings, <=200 chars each). A range/hierarchical note instead has sources:[{chapter_id,source_sha256},...] (<=256 distinct sources) plus the same summary/uncertainties. Source hashes bind exact bytes; summaries/coverage are provisional claims, not evidence that a model understood/read everything. Keep the actual author/model/input/response provenance in the originating immutable records. Python verifies source bindings, never literary truth.

Write inputs.json as 1..8 exact local {path,sha256} refs to these notes. Then:

```sh
python tools/artistic_brief.py prepare --project project.json --input inputs.json --output macro-input.json
```

This does not load accepted chapter analyses, require an accepted prefix or call a provider. It produces <=12000 characters of summary/uncertainty/compact coverage and input refs; no full source text is inserted. For a large book, produce bounded range notes and feed their summaries forward, retaining original source bindings/provenance. The coverage first/last/count is not a claim of contiguous or complete coverage. No native readiness follows. Hierarchy orchestration and actual semantic reading remain explicit external tasks, not automatic model work performed by this command.

## Versioned reviewed artifact

A director proposes an immutable JSON object:

```
{
 "version":"artistic-brief/1", "project_id":"book-id", "revision":1,
 "author":"actual-global-director", "inputs":[{"path":"note.json","sha256":"..."}],
 "macro":{"artistic_thesis":"...","narrative_arc":"...","principal_arcs":["..."],"uncertainties":["..."]},
 "guidance":[{"id":"g1","chapter_id":"chapter-001","source_sha256":"...",
              "start_line":10,"end_line":30,"available_from":10,
              "text":"Conditional artistic direction, only where this source supports it."}],
 "review":{"target_sha256":"...","reviewer":"actual-independent-reviewer","decision":"approved",
           "scope":"actual scope assessment","source_time":"actual reveal/time assessment","uncertainty":"actual uncertainty assessment"}
}
```

review.target_sha256 is execution_control.digest of the exact object WITHOUT review. A distinct genuine reviewer supplies approval and reasons; missing, stale, rejected or same-author review is rejected. This is an artistic-direction review, NOT a fabricated native source/final receipt. Reviewer must inspect supporting records/source where necessary, verify provenance and flag unsupported macro claims. Hash/field completeness cannot prove semantic work or independence. Macro is bounded; <=24 guidance items, each <=600 chars, complete brief <=16000 chars. No speaker/cast/voice/delivery instruction fields are accepted. Do not put novel text/full-book summaries in required local guidance to evade the macro boundary.

```sh
python tools/artistic_brief.py validate --project project.json --input brief-v1.json
```

Validation reports reviewed_artistic_direction_only, never Bible/readiness/render approval. All referenced notes and source bytes are rechecked. No automatic semantic review, model call, project edit or plan publication occurs.

## Opt in and use the existing workflow

In an explicitly authorized versioned project configuration, add:

```
"artistic_brief":{"path":"brief-v1.json","sha256":"<raw file SHA256>"}
```

Do not modify production config or V5 merely to test this. Project/source/approved artifacts remain immutable. Existing native source-stage packets now explicitly assign local facts/attribution/uncertainty to SOURCE-FACING WRITER / LOCAL SOURCE ANALYSIS when this option is configured. That phase retains its native body/schema and independent source/order/final checks; its historical director filenames remain unchanged. It does not consume global macro text, so artistic direction is not treated as evidence for local facts. This opt-in source prompt change legitimately invalidates old pending source targets; reissue/review them, never relabel receipts. Existing accepted analyses are not rewritten.

For the later writer, use the existing context command:

```sh
python tools/audiobook.py context --project project-v2.json --chapter chapter-001 --start-line 10 --end-line 20
```

Normal Final Bible/cast/project requirements still apply. ContextBuilder validates the brief, projects only matching chapter/range items and source SHA, and records the exact artistic_brief ref in the context packet/prompt hash. Macro thesis/arcs/other chapter guidance are NOT placed in the writer prompt. Applicable projected guidance is <=2400 chars and included within the existing total prompt bound; it is not silently dropped as optional support. Global direction is reference, not source truth, spoken text or voice authorization. Writer must report contradictions and preserve local uncertainty.

available_from must be at/before the writer window's start. A window crossing later-available guidance holds: split/narrow it rather than exposing later text early. Existing identity_windows/guard_cue checks reject known future names even in negative guidance. These structural/lexical checks are not complete semantic spoiler detection; genuine source-time review remains required. Projected start/end ranges delimit where a direction applies and do not extend source availability.

Native plan envelopes bind the configured brief reference. Validation requires matching current configuration, review, note inputs and source bindings; stale or removed brief configuration holds dependent plans. The envelope records the applicable direction version, not proof an imported manual proposal actually read it; context/raw model provenance and independent review still matter. Configuration changes during a task are rejected. Changed brief/note/source must create a new version/reference and regenerate/review affected writer work, not patch a receipt hash.

## Compatibility, rollback and remaining gates

Projects without artistic_brief keep original prompts, artifact shapes and behavior. The three schemas only gain an optional reference. Accepted chapter reviews retain original schemas/rubric; no old receipt is renamed or upgraded. Enabling direction does not make an old plan based on that direction: missing/mismatched plan ref holds. Keep original configuration/output timeline for exact rollback. New output timelines must also satisfy derived Bible path/dependency requirements; do not copy/unlock a Bible or suppress preproduction.required to work around them.

Brief approval does not replace full-book comprehension checks, local source/final QA, ordered prefix validation or approved Bible/cast. Global artistic preparation can begin early; formal qualified stages must still actually complete before their consumers. A new brief need not mean every source fact is regenerated, but writer/projection dependencies and pending targets must be reviewed accurately. Broad source binding invalidation is conservative; fine-grained invalidation is not implemented here.

Writer-generated actual text/performance retains existing narration/source checks, default-off narrow dialogue_particles, S3 Pro Free native generated-particle and voice-specific benchmark checks. No new provider, delivery mapping, casting ID, voice allocation or rendering path was added. Unknown speaker/mode remains held; partial PRECAST is diagnostic-only. Art direction cannot authorize a later identity or unsupported whisper/effect. All prior #16–22 gates stay in place.

## Independent replay after delivery

Use a private isolated project/configuration, leaving accepted source/analysis/Bible and production originals byte-identical. Prepare notes from already existing provisional readings; create a genuine independently reviewed small brief. Validate it and preview two local writer windows: one with applicable guidance and one unrelated or before its availability. Verify no global macro text is injected, bounds/source hashes and context/plan refs match, and stale input, altered review, later-window and future-name cases hold. Existing no-option artifacts should load as before. Verify missing/unknown voice and unverified S3 effects still fail normal gates.

Engineering tests are synthetic/offline. The preliminary text pilot supports usability, not actual DeepSeek behavior, audio/listening quality, novel-wide improvement or V5 readiness. Dot owns actual independent replay and assessing the original pause reasons. Code delivery does not resume production.
