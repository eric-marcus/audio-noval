# Source-exact author notices

Refs #37. `source_ingest.author_notices` recognizes bounded **whole-line**
editorial forms. The original source remains unchanged. PRECAST records exact
line/quote/character ranges in `nonspoken_source`; validation masks the same
ranges with equal-length spaces only in its spoken coverage view. The native
plan must contain exactly the recomputed records. Recognition is not permission
to rewrite source, transfer review or patch an approved plan in place.

## Explicit platform-rank reward gratitude

In addition to existing schedule/reader-handle forms, a standalone expression
can match this narrow combination:

- 谢谢/感谢 (including the supported traditional variants), followed by 盟主
  or its 白银/黄金 variants;
- 的, a bounded written amount, explicit 起点币/起點幣, and 打赏/打賞;
- a comma and **one to four comma-separated courtesy clauses**, followed by
  zero to eight final `。.!！` punctuation characters. A courtesy clause is
  承蒙关照/承蒙關照, or 谢谢/感谢/多谢 (supported traditional variants), optionally
  prefixed by 非常/十分/万分 and optionally followed by 支持/厚爱/关照.

This is a bounded composition of courtesy words, not arbitrary text after a
reward keyword. For example, these wholly invented suffixes are supported:
`多谢支持，感谢！！` and `感谢支持，多谢！`. A fifth clause, unknown/narrative
words, speech tags, embedded quotations, or an appended story sentence prevents
the whole-line match. A valid first line does not consume any following free
line; another `多谢` on the next line remains untouched.

Wholly invented example:

```text
他问：“明天还走吗？”

　谢谢盟主的六千起点币打赏，承蒙关照！

(本章完)
```

Only the explicit reward line is nonspoken. Blank lines and indentation retain
their exact source offsets. The closing marker is **not** evidence for this
classification, and is not removed by the new rule; the reward expression also
matches without one. Whole-line boundaries reject speech tags, introductory
story prose, unrecognized courtesy/prose suffixes and appended narrative. An open
multiline quotation conservatively prevents this new form matching, even if the
focused line itself has no quote marks. An earlier completed unrelated quote
is compatible with a subsequent standalone notice. Existing detection forms
retain their prior behavior.

Fictional thanks involving 银两/金币, quoted reward language and narrative uses
must remain source/spoken coverage or explicit holds. Native accepted character
speech or non-narration attribution conflicting with a detected notice still
raises `author announcement conflicts with native attribution`; it is not
silently discarded. The pattern is finite: other ranks/currencies/courtesies are
not automatically accepted based on resemblance.

## Ambiguous apology: unresolved, no auto exclusion

`不好意思，来迟了` is a deliberately invented ambiguous control. It does not
become a notice before `(本章完)`, between story sentences, or inside quotation.
Absence of a character cue, a narrator/narration label, and proximity to a
chapter closing do not establish author editorial intent.

The current native contract has no authenticated contextual extra-notice
annotation path: `plan.nonspoken_source` is deterministic detector output,
not a user-supplied independent verdict. A real contextual editorial decision
would need an exact source/hash/range-bound independently reviewed native
representation across source/order/plan/coverage validation. That engineering
extension is not included here; the owner's existing editorial policy need not
be redefined. Until a justified decision/path exists, keep such material held.
Do not silently delete it, label a story fact uncertain just to skip it, edit
source wording, add an unsupported plan record or send it to TTS as a workaround.

## Minimal private replay

1. Freeze the exact current source SHA, accepted local analysis and old held
   artifacts. Run the pure detector locally on that exact source and verify the
   focused reward line's line/quote/char offsets. Inspect surrounding story and
   real quotation boundaries privately; synthetic tests do not establish intent.
2. Re-run native PRECAST/preflight using the same current accepted source and
   explicit grouping/coverage. Check an exact nonspoken record exists for the
   reward only, no reward text is emitted in source_segments/TTS, neighboring
   story and quotes remain, and attribution conflicts hold. Do not mask the
   ambiguous apology or treat unchanged/zero detection controls as approved.
3. Rebuild any affected **candidate** plan under normal native source/order,
   exact coverage and independent approval gates. New recognition can make an
   older plan/receipt stale; do not mutate it or transplant an old approval SHA.
   Verify metadata tamper, reinserted notice speech and source changes reject.
   This document authorizes no generation, rendering or rollout.
4. Dot independently accepts the actual explicit reward case and separately
   reports whether the ambiguous case remains held. Leave #37 open until the
   applicable real scope passes; no whole-book reprocessing is implied.

Offline checks:

```bash
PYTHONPATH=tools:tests /workspace/audio-noval/.venv/bin/python -m unittest test_author_notices test_precast_preflight test_source_workflow
```

42 tests passed in 2.153 s, including the new compound-courtesy fixtures (failed
before this extension), 108 composed two-clause variations with quote/story controls, indented/CRLF exact offsets, quotation/story/apology controls,
old/new native PRECAST trace and attribution guards, import/TTS preview,
nonspoken/spoken reinsertion tamper and source freshness. No full suite, private
novel/audio, provider calls or production activation. Actual acceptance is Dot's.
