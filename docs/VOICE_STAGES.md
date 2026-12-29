# Reviewed source-time voices

## Presentation catalogue with local source selection

For non-linear returns, recorded/past speech, or multiple presentations in one
scene, use optional `roles.<canonical>.voice_presentations` in the private macro
input instead of a complete `voice_stages` schedule. Each of 2–8 **distinct
presentations** has `{key, profiles, evidence, audition_trials?}`. It has no
`start`/`end`; the catalogue is not a chapter-by-chapter director line plan. The
director approves the artistic family, profiles and representative audition
material; genuine native or explicitly verified-external hearing and Final Bible
approval remain required before screenplay. Do not combine both modes on a role.
Unlike mutually exclusive chronological stages, reusable pool members may share
a scene. Each pool pair therefore needs actual shared-actor **performance**
comparison before Bible approval, including genuine timed observations and the
existing minimum floor. Same or distinct voice IDs are permitted; one canonical
identity is preserved. Do not substitute a timbral distinctness rating for this
presentation-fit comparison. The initial preview includes these required pairs
and budgets. Local returns do not create new pair auditions.

The existing audition selector already permits one source excerpt repeated under
different deliveries, with `limited_source` risk. It does not require two distinct
source quotations. Neither repeating an excerpt nor a minimum passing score
proves artistic adequacy. A **return to an already approved presentation does not
create a new audition slot or trial at all**.

The source-facing writer proposes a relevant already-approved opaque key on an
exact local native `beat.spans` entry, for example:

```json
{"line":12,"start":5,"end":20,"speaker":"role-a","mode":"reported","voice_presentation":"p0"}
```

Coordinates are the existing zero-based Unicode `[start,end)` source slices;
mixed-line spans must still completely cover the original line. The example is
one entry, not a complete line annotation. Supply the writer only appropriate
source-time scoped artistic guidance and local source. Do not forward a future
presentation's private profile or invent a key-to-identity relationship. The
catalogue approves available voices; it does not establish who is speaking now.
The existing independently reviewed artistic brief can carry conditional,
non-spoiling key-selection guidance. A key must be justified by current source;
there is no automatic semantic matching of a description to a voice and no
"otherwise use the first voice" rule.

Each selected span adds its own mandatory `voice_presentation[beat:span]@line`
source/final independent review check. Review must establish the actual local
presentation from available source, including reported versus current speech,
uncertainty and reveal timing. Existing identity, listener, ordered-prefix and
source fidelity checks remain separate. The final native analysis digest binds
the exact choices. Unresolved speaker/mode remains unresolved; a presentation key
cannot resolve it. Bad or unavailable keys never select a default provider ID.

After native source/order/final acceptance, normal generation or `import-plan`
automatically derives each segment's voice ID from the accepted source spans and
the approved catalogue. Keys may recur in any order across any number of local
windows: return and flashback selection is not chronological ageing inference.
Two presentations of the same canonical character may use separate exact spans
on the same line. They retain that canonical speaker; no aliases or identities
are merged. A segment crossing different approved voices must be split. Overlap,
ambiguous coverage, stale/missing review and unsupported IDs hold. Simultaneous
audio layering over the very same source span is not implemented or inferred.

Writer context includes only selected local span keys, not the whole catalogue,
later actor IDs or later profiles. Native control evidence remains conservative
as described below. A style-pilot sample requires one independently selected ID
for each active pool role in its window; ambiguous or multi-ID samples hold for
narrower scope. No whole-book line schedule or new audition is needed merely to
add another locally reviewed use of an existing approved key.

Changing a catalogue, profile or audition material requires a new macro review,
casting plan and Bible approval. Existing chronological `voice_stages` and
single-voice books remain compatible. Do not rewrite old approvals as catalogue
approvals. The explicit external-evidence path may reuse genuine originals and
review only where its current request/profile/provenance checks really match;
it never silently migrates receipts. The pool is bounded to eight presentations,
not eight appearances or windows; no larger real-book requirement is claimed.

Minimal private replay: approve one small genuine presentation catalogue using
retained verified evidence where eligible. Accept a short local return with one
quote via native source/order/final review, import a source-exact screenplay and
check request IDs against the approved key. Repeat with source-supported past and
present spans on one line. Confirm an omitted final span verdict, unknown key,
unknown speaker, overlapping assignment or stale local analysis holds. Verify
that these local annotations do not change the catalogue/Bible or issue new
audition calls. DEV fixtures establish mechanics, not actual literary acceptance.

## Chronological schedule compatibility

### Scoped cross-role shared actors

A legacy `casting_voice_groups` entry grants role-wide permission, including all
presentations. For narrower consent, the independently reviewed macro group may
add `presentation_pairs`, an explicit list of two-endpoint edges:

```json
"presentation_pairs": [
  [{"role":"role-a","presentation":"p0"},
   {"role":"role-b","presentation":"q0"}]
]
```

Keep the existing `roles`, `reason` and `evidence` fields. Declared roles must
exactly cover the edge endpoints. Every endpoint must be a real key in that
role's reviewed `voice_presentations`. Each evidence ID must be the stable ID of
an exact endpoint excerpt, generated by `macro_bible.casting_evidence(doc)` as
`digest(['macro-presentation-evidence/1', role, key, source_ref])[:20]`. Cite all
and only the distinct permitted endpoints; root role citations alone do not
establish presentation-scoped consent. The overall macro independent review
target binds the pairs and their evidence.

Expansion creates one two-slot permission per declared edge. It does not create
a cross-product, transitive relationship or permission for any other presentation.
Unlisted cross-role pairs retain native actor-ID distinction and required ordinary
pair hearing. Permitted edges retain actual shared-actor performance hearing;
neither candidate pins nor this declaration alone approve any voice. Internal
same-character rules and separate canonical labels are unchanged. Omitting
`presentation_pairs` deliberately retains the old role-wide contract.

Revise the macro input and obtain real independent approval before a new native
casting preview. Inspect the expanded groups and required pair criteria before
using native hearing or #29 verified external admission. Old broad permissions or
hearing criteria are not silently narrowed/re-signed. Existing matching originals
can be reused only through the current exact provenance and review checks.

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
