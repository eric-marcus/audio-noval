# Reviewed postposed speaker attribution

A source-facing writer may propose the named speaker for a standalone quoted line, or a continuous run of standalone quotations, immediately followed by a standalone explicit named speech tag. This is a source attribution candidate, not permission to move a character's identity/voice/knowledge timeline earlier.

Use the ordinary native `analyze --stage source`, `order`, `review`, `accept` workflow:

1. Keep original bytes and actual line IDs. Cite each complete raw quoted line as single-line beat evidence, and the complete raw tag line as single-line evidence for the named character. Keep character snapshots at their truthful cutoffs. Do not create an alias or move a snapshot backward to satisfy execution.
2. Explicitly assign every quotation in the uninterrupted run to the proposed speaker with dialogue mode, using ordinary scene roles and/or exact spans. Blank separators and indentation are accepted. Narration-only whitespace spans may remain separate. Every nonblank line up to the tag must be part of that quoted run. Incomplete citations, competing/unknown assignments, partial speech spans or non-dialogue modes are ineligible.
3. Inspect the generated `postposed_speaker[NAME]@QUOTE_LINES,TAG_LINE` check and warning. One check covers the entire run, avoiding repeated copies for every cue/span. The independent source reader must adjudicate **each full raw quotation and the tag**, separately on its actual line. A clear tag does not mechanically prove that all preceding quotations share its speaker. Reject genuinely competing turns, reported/imitated speech, ambiguity and delayed reveals. No model verdict is supplied by Python.
4. The final independent review must also include those exact verdict lines. Missing/rejected/stale review or cropped quotes cannot approve the result. Accepted reload recomputes the required attribution check and retains existing source/body/receipt hash checks. A legacy free-text review string cannot substitute for this evidence.
5. After native acceptance, use normal PRECAST preparation and existing casting/Bible/writer/final gates. Acceptance does not choose a voice or approve rendering. Direct unstaged import continues to reject the early named speaker.

The automatic nomination syntax remains intentionally narrow: one balanced standalone quotation per nonblank line (`“…”`, `「…」`, `『…』`, or straight double quotes), followed by the exact canonical name and `说道/说/道/问道/答道/喊道`, optionally preceded by one supported delivery adverb (`低声/轻声/大声/缓缓/轻轻`). The tag may end with a full stop or exclamation mark. No intervening nonblank narrative, directed/new quotation on the tag line, alias binding, nested quotes or complex attribution clause is inferred. Such unsupported forms remain held for investigation; do not simplify or rewrite the original to enter this path.

Private replay: run the real source draft unchanged apart from source-grounded attribution/evidence corrections, inspect the nominated run, obtain genuine independent source and final verdicts, then load and PRECAST. Compare exact source hashes, speaker spans and known negative cases. Do not relabel genuine narrative uncertainty as an execution hold. Synthetic regression validates engineering only; Dot owns real-source semantic acceptance.


## Explicit proof for additional adjacent forms

The automatic matcher is unchanged. For the following three additional forms, an external source-facing writer may put an optional `speaker_attributions` array **inside the analysis body**. This differs from top-level `listener_proofs`. It is accepted only through the native staged workflow; ordinary import or load without a genuine staged receipt fails closed. The array is carried in source/order/final body hashes without rebinding earlier approvals.

Supported nomination kinds:

- `named_tag`, `identity_scope:"known"`: the adjacent line begins with the exact canonical name plus a supported speech verb/delivery adverb and punctuation, and may continue with a physical/narrative clause. No embedded quotation is accepted on that line.
- `witnessed_speech`, `identity_scope:"known"`: the adjacent narrative line literally names the actor's speech/words/voice and contains an explicit hearing/listening expression. It need not be the narrow standalone “NAME said” tag. A listener's report does not mechanically prove attribution; the independent readers must verify that it concerns these exact current utterances, rather than memory, history, imitation, another conversation or a later identity reveal.
- `observed_caller`, `identity_scope:"source_local"`: an immediately observed, literally described local actor is proposed for the preceding shout. The adjacent line must contain a calling/shouting expression, or a visual observation following an exclamatory quote. The actor's canonical identity remains unknown, every same-label profile stays unknown with no aliases, and the observation-time snapshot is retained. An observed bystander is not automatically the caller.

Minimal fictional A input shape (additional to the ordinary body fields):

```json
{"speaker_attributions":[{
  "project_id":"harbor-demo","chapter_id":"arrival","source_sha256":"<exact original byte SHA256>",
  "speaker":"林舟","identity_scope":"known","kind":"named_tag","attribution_line":3,
  "utterances":[{"line":1,"start":0,"end":5,"quote":"“等等。”"}],
  "evidence":[
    {"chapter_id":"arrival","start_line":1,"end_line":1,"quote":"“等等。”"},
    {"chapter_id":"arrival","start_line":3,"end_line":3,"quote":"林舟低声说道，随后把灯放下。"}
  ]
}]}
```

Use actual raw zero-based Unicode offsets, never this example's placeholders or assumed lengths. Every declared utterance must cover one entire standalone quote apart from optional narration-only indentation. The declaration must include the whole uninterrupted run and match the existing roles/spans; partial utterances, competing/unknown assignments and skipped quotes are held. Each quote needs complete raw single-line beat evidence; the character profile must cite the complete adjacent observation line. Keep true snapshot cutoffs; do not move identity/voice knowledge backward. Evidence contains all nonblank raw lines from the chosen window start through the observation, in order. The window is at most 16 physical lines and the observation must immediately follow the quoted run, ignoring blank separators. At most 128 proofs; no duplicate utterance/speaker binding. Known-speaker proofs do not authorize aliases, and local caller proofs do not establish a canonical actor, continuity or voice. Obvious explicit delayed-identity wording remains ineligible; other temporal and semantic ambiguity must be independently rejected.

Inspect the generated `postposed_proof[i]@...` check and `attribution_targets`. Both source and final independent reviewers must adjudicate every complete evidence line with the ordinary line/quote/accept fields plus:

- `actual_speaker`: exact proposed name/descriptor; `speech_scope:"actual"`; `same_utterances:true`.
- `utterances`: exact full array from the target, including offsets and raw quotes.
- `identity_scope`: exact proposed scope; `canonical_speaker`: proposed known name, or explicit `null` for source_local.
- `identity_advanced:false`, `competing_speakers:[]`.
- `rationale`: exactly six nonempty bounded explanations: `attribution`, `temporal`, `identity`, `uncertainty`, `alternatives`, `scope`.

These are statements that genuine independent review must establish, not values to paste in to satisfy validation. Reject/abstain when attribution, observation timing, alternatives or identity scope is not supported. Missing, rejected, cropped, stale or same-author review cannot approve. Accepted reload revalidates exact source/body/proof/target bindings. POV, traits, knowledge, listener and voice timelines retain the original checks; this is a speaker-assignment exception only. In particular #36 listener proofs still need their own nonfuture observation/identity evidence and approval; this proof does not move their time boundary.

Unsupported forms remain held: mixed quotations/new speech on the observation line, nonliteral descriptive labels, nonadjacent observations, nested or partial quotes, larger windows and ungrounded/cross-chapter identity links. Do not rewrite original source to match a pattern. Report the exact unsupported structure for engineering review. C remains an unknown canonical speaker: strict PRECAST/casting/Bible/writer/render checks may still hold; source acceptance is not voice readiness.

Private replay: preserve original source bytes and intended attribution, add only accurate proof/citations to an unaccepted source draft or a properly reviewed ordered correction, and inspect all target lines. Obtain actual independent source and final review, accept/reload, compare exact spans and run existing PRECAST/voice checks. Replay all three private A/B/C cases plus the held controls. The synthetic matrix demonstrates contract behavior only, not actual chapter acceptance.

## Descriptive subjects and previously accepted short names

The **explicit** `named_tag` candidate may have a short descriptive subject modifier ending in `的` before the name (up to 24 characters), and one delivery adverb ending in `地` (1–4 Chinese characters before 地), in addition to the earlier supported adverbs. For example, the fictional `坐在车上的林舟费力地说道，随后放下手。` keeps its entire raw line. Prefixes naming another declared actor or explicitly describing imitation/reporting remain held; lexical nomination never replaces independent review. The automatic matcher and caller/unknown-identity contract are unchanged.

For an already established canonical actor whose exact adjacent source observation uses a short name, **keep `speaker` canonical**, preserve all later canonical roles/listener proofs, and optionally add two fields to that known-identity attribution proof:

```json
{"source_name":"小林","identity_binding":{
  "analysis":{"path":"artifacts/preproduction/chapters/previous.json","sha256":"<exact current accepted analysis SHA>"},
  "source":{"chapter_id":"previous","path":"sources/previous.txt","sha256":"<exact original source SHA>"},
  "evidence":[{"chapter_id":"previous","start_line":1,"end_line":1,"quote":"林舟又被称为小林。"}]
}}
```

The example must be replaced by genuine evidence. `source_name` is the exact literal source form used by the adjacent observation, not a new canonical role, global alias rule or normalized rewrite. A distinct source_name requires identity_scope known and the binding. The referenced chapter must precede the current chapter, its exact current accepted analysis must contain real staged semantic approval, and its source/hash/history must still validate. Its known canonical profile must already list the short name as an alias, with appropriate evidence. Cited prior lines are complete raw single-line quotes, at most six lines in a bounded contiguous nonblank window, containing both canonical and short forms. Ambiguous prior/current owners, generic pronouns, one-character guesses, unknown identities, conflicting global mappings, unaccepted/future/stale sources or fabricated reviews are not admitted. If accepted metadata does not establish the alias uniquely, report the missing evidence and hold; do not rename or edit prior artifacts to make the binding pass.

The current known profile retains the established alias and full current observation evidence. That **literal alias observation** supplies the current canonical actor boundary; it does not unlock earlier POV, traits, knowledge or voice instructions. Only the exact reviewed preceding utterances receive the existing speaker-attribution exception. Later canonical roles and separately valid receiver proofs are preserved, with their normal time/evidence/review checks. No character or voice is merged, and no project-wide alias map is written.

Source and final review now include `prior_alias[i]@...` checks as well as current `postposed_proof[i]@...` checks. Prior checks use the actual referenced earlier source lines; current checks use current source. Both sets require the existing attribution verdict fields **plus exact `source_name` and `identity_binding`**, and a seventh `alias` rationale explaining the prior accepted identity relation and why the current local observation is that same actor, excluding competing people, imitation and future knowledge. Do not copy old approval text: the old accepted relation is evidence for a fresh independent adjudication. Each check remains bound by the current target/proof hashes. Accept/load revalidate prior receipt/source and current bindings; a changed prior analysis invalidates the consumer. Validation caching is confined to one recursive validation call, never reused across later operations.

Private replay: preserve C53's whole raw subject/tag line and use explicit named_tag with genuine review. For C57, restore the canonical intended actor and untouched subsequent role/listener proof, cite the actual independently accepted earlier alias evidence, and set source_name to the literal short form. Inspect both prior/current checks; obtain genuine source review, ordered reconciliation and final review before accepting. Do not downgrade the canonical actor to the short name or fabricate an identity binding. Retain the accepted observed-caller C67 contract and its unknown identity/voice holds. Complex prefixes, absent/competing alias metadata or nonadjacent observations may still hold and must be reported honestly.
