# Independently reviewed macro audition materials

Refs #23 / #27. The automatic selector intentionally accepts a limited set of explicit named attributions. Name presence, complete quotation and short length do not establish a speaker. For example, `沈砚接过灯，停了片刻才开口：“先关上门。”` needs source interpretation beyond the selector's adjacent speech-marker pattern.

## Existing override contract and gap

The legacy `catalog.roles[role].trials` entry accepts 2–3 `{emotion, text, source}` rows. It checks exact source quotations, literal trial text and line-range overlap with role evidence. The catalog's provider references verify voice IDs. These checks do not establish independent review of the selected text's speaker or mode. A source line mentioning a role can also contain another person's speech or unresolved speech. A catalog note does not create attribution approval.

Legacy production keeps that existing operator-authored override contract. Macro production now requires explicit overrides to be included in the actual independent macro review. Source material can be valid while still being unresolved for role attribution. Do not broaden a regular expression, infer an alias or rename a speaker to make a preview pass.

## Optional macro input field

Each `macro/1` role retains `profiles` and `evidence` and may add `audition_trials`. Omitting the new field retains automatic selection and its unresolved-input holds. The new list contains 2–3 rows, including `neutral` and distinct expressive deliveries. Each row has exactly the following fields.

| Field | Admission contract |
| --- | --- |
| `emotion` | Existing native trial delivery enum |
| `text` | 1–140 printable characters, copied literally from one source line, with no control/provider markup |
| `source` | Exact `{chapter_id,start_line,end_line,quote}` identifying the selected words uniquely |
| `kind` | `dialogue`, `narration` or `role_rehearsal` |
| `attribution` | Exact `{speaker,status,reason,evidence}` claim reviewed with the entire macro input |

`attribution.status` must be `confirmed`. Use the exact canonical role as speaker for dialogue. Narration uses speaker `narrator`, and only the narrator role uses kind `narration`. A character's explicitly labeled source-narration rehearsal uses kind `role_rehearsal` and speaker `narrator`. It does not assert that the character spoke those words. Quoted speech cannot be disguised as narration rehearsal.

Supply a nonblank attribution reason of at most 800 characters and 1–4 exact source references supporting that conclusion. Their chapter order and line ranges must be available by the selected trial line. The trial source range must end on that line. Text must occur uniquely inside its exact source quote, which must itself occur uniquely within the cited range. Narrow ambiguous repeated excerpts using real surrounding source words. The selected characters must lie within the original independently reviewed evidence of that same role.

Dialogue selects literal words inside a source quotation. Different roles cannot claim overlapping spoken source positions, including within a reviewed shared-actor group. A nomination conflicting with another explicit named source speaker holds. Sharing an actor never changes who a source passage belongs to.

The author must record actual candidate authorship in the macro input. The independent reviewer must assess the selected speaker, dialogue versus thought/reported speech, source-time identity, uncertainty and suitability of each nomination. The macro `review.identity` and `review.casting` explanations must cover these materials. Do not use a new reviewer label for the same actual author. An uncertain source attribution must remain unresolved. Code cannot prove the truth of an approval statement or literary interpretation. Quote containment and a `confirmed` label alone are insufficient human acceptance evidence.

Adding or editing `audition_trials` changes the whole macro review target. Compute `execution_control.digest` on the full macro document with `review` omitted, then obtain a genuine independent review of that exact document. Rebuild its native Bible draft. Do not reuse an earlier review SHA or patch an approval receipt.

## Native preview and dispatch

Keep provider recommendations/candidates in the provider-backed catalog. Prefer omitting catalog `trials` when reviewed macro trials are supplied. If catalog trials are present, they must equal the reviewed rows projected to `{emotion,text,source}`, including order and delivery. The helper `reviewed_casting.catalog_projection(rows)` provides that exact projection. An unmatched or unreviewed macro catalog override holds before dispatch.

```bash
python tools/audiobook.py build-bible --project "$project" --macro-input incoming/macro-bible.json --dry-run
python tools/audiobook.py build-bible --project "$project" --macro-input incoming/macro-bible.json --force
python tools/audiobook.py casting-auto --project "$project" --input incoming/catalog.json --model "$audio_model" --max-requests "$requests" --max-audio-seconds "$seconds" --max-model-calls "$calls"
```

Use `--force` only for the intentionally versioned draft replacement after reviewing the changes. Preview creates no provider authorization. Inspect every role's native trial text, `kind`, exact `source_span`, attribution evidence and compiled text. Missing usable input for any role still holds the entire dispatch. Unsupported automatic attribution can be addressed with genuinely reviewed nominations, suitable different source material or an explicit unresolved result.

The resulting native plan retains the reviewed attribution, exact source/character span and audition profile. Its current macro/Bible, catalog and source hashes bind approval and cache identity. Later material, review, source or catalog changes invalidate the corresponding graph. The existing autonomous audio decision is still recomputed from native receipts before Bible approval. This source-review interface cannot approve a voice, substitute for hearing, waive a paired shared-actor check or complete the Bible.

Material proof and casting groups remain outside source-facing writer prompts. Local source/order/final reviews, source-time/reveal safeguards and screenplay gates remain unchanged. Actual provider availability and authorization are separate execution requirements. No provider fallback or additional spending is implied by a successful preview.

## DEV evidence and limits

`tests/test_reviewed_casting.py` uses authored Chinese fixtures and native CLI previews, including a contextual speaker nomination outside the automatic grammar, unreviewed/changed catalog rejection, stale or self-review rejection, conflicting roles, future proof, source bounds, narration rehearsal and mocked execution admission. Existing automatic material, legacy casting and shared-actor regressions remain covered. These tests establish contract behavior. They do not establish comprehension, genuine source review, actual listening quality or production approval.
