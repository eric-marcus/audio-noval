# Reviewed source-time voices

Macro-backed production optionally auditions different presentations of one
canonical character. A stage is a casting slot, not a character, alias or identity
revelation. Single-voice books and the legacy Bible path are unchanged.

In the private `macro/1` input, a character role may add `voice_stages` alongside
its existing `profiles` and `evidence`. Each of 2–8 rows contains:

```json
{
  "key": "s1",
  "start": {"chapter_id": "arrival", "line": 1},
  "end": {"chapter_id": "arrival", "line": 12},
  "profiles": ["Source-supported presentation for this window only"],
  "evidence": [{"chapter_id":"arrival", "start_line":2, "end_line":2,
                "quote":"Exact synthetic source excerpt"}]
}
```

Rows must be ordered, disjoint and contiguous from the first source line of the
first catalog chapter to the last line of the last chapter, including blank and
non-speaking lines. Positions are inclusive original chapter line IDs. Choose
boundaries from source evidence; Python does not infer age, identity, flashbacks
or transitions. A return is another explicit row and can choose the same voice
as an earlier row. An uncovered position never falls back to a voice.

Each row needs its own profiles and exact audition evidence inside that window.
Optional `audition_trials` use the existing independently reviewed attribution
contract with the **canonical** speaker, not a slot key; put these inside the
stage, not also on its parent role. Otherwise the existing mechanical trial
selector is used, including insufficient-material holds. The macro reviewer must
independently verify boundaries, source-time presentation, identity uncertainty
and material. Changing any row invalidates that review's target digest. All
source bytes and catalog order remain SHA-bound.

Use the normal sequence:

1. Obtain actual independent approval of the updated macro input and build a
   fresh draft with `build-bible --macro-input <file> --force`.
2. Preview `casting-auto` with the ordinary explicit model, catalog and budget.
   Inspect each stage's source material, private slot key, candidates, pair checks
   and request budget before authorizing that exact plan SHA. A catalog may
   narrow candidates per stage, without approving them:
   `roles.<canonical>.stage_candidates: {"s1":["provider-id"],"s2":["other-id"]}`.
   Unknown stage keys and unreviewed material overrides hold. Existing canonical
   `candidates` are the default for all its stages.
3. Run the exact previewed native audition plan. Every slot requires real full
   clip hearing, fit/identity/quality checks and exact metered receipts. Related
   stages may share an ID; unrelated role distinction and approved shared actor
   group rules still apply. Same-character stages are not different co-scene
   people. Separate stage hearing remains mandatory.
4. Use the emitted native casting approval with `approve-bible --input <file>`.
   It replays cached evidence without provider calls. Missing/rejected/stale or
   altered hearing cannot make an approval. Manual stage dictionaries are not an
   alternative approval route. The immutable shard retains one canonical role,
   private stage windows and exact source hashes.
5. Continue existing source/order/final acceptance and ordinary writer/import
   flow. Writer speakers remain canonical names. Python aligns ordered source
   (using `particle.original` for permitted oralization), adds per-segment
   `voice_id`, and validates it again before publication/rendering. Writers must
   split a segment crossing different approved IDs; Python does not infer a
   semantic split or speaker. Punctuation-only stage segments, missing/stale
   source, omitted material and wrong supplied IDs hold. Render requests/cache
   keys use the selected voice and split same-character runs at ID changes.
   Identity and source attribution checks remain separate and mandatory.

## Compatibility and limits

- This path is macro-backed production only. It does not relabel distinct source
  identities as one character or create early aliases. Existing native identity
  and reveal rules must independently establish any canonical label.
- Stage keys, windows, later profiles and later actor IDs are not injected into
  writer context. Prior accepted-audio vocal memory is not carried into another
  stage. Current source-grounded character analysis remains available.
- Canonical first-voice S3 control benchmarks cannot authorize later actors.
  Generated control allowlists for staged roles are conservatively empty;
  stage-specific control benchmarking is not provided in this change. Plain
  synthesis, source-grounded performance intent and independent review remain
  available. Existing manual cues remain visible to their existing unverified-cue
  review, not silently certified. Non-staged evidence is unchanged.
- A style pilot window must fit one voice ID for each active role; narrow a
  window crossing a change. Its isolated sample uses that actual selected ID.
- Existing plans/receipts are not re-signed or imported into a new stage plan.
  Preview actual missing dispatches and costs first; do not blindly repeat
  unknown dispatches or re-synthesize external clips as an import method.
- Speaker-centroid QC is advisory and can flag an intentional actor transition;
  inspect run/voice provenance and actual audio. Such a flag is neither automatic
  failure nor approval. Deterministic selection does not prove audible quality.

## Minimal independent private replay

Use one genuinely supported early/later/return character, real independent macro
review and the authorized Free audition/hearing workflow. Check three source
positions against native request previews, separate character naming from voice
selection, and inspect a same-character boundary. Alter one boundary, source byte
and hearing receipt in disposable copies to confirm holds; restore originals.
Confirm Final Bible, local source and script approvals remain necessary. Compare
actual heard stage fit/continuity; report newly dispatched, cached and unknown
calls separately. DEV's synthetic WAV/review fixtures prove mechanics only.
