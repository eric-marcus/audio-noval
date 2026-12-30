# One-event anonymous performer

Refs #30. This optional macro-backed path covers one independently established
audible voice whose person remains unknown. It does not resolve an unspecified
group, uncertain vocalization mode, or person identity. No voice is selected from
gender alone. Ordinary unknowns continue to hold.

## Reviewed casting material

In a new versioned macro document, declare a separate opaque production role
(for example `event_c12_l15`). Give it the normal source-supported `profiles`,
`evidence`, and explicit `audition_trials`, plus:

```json
{
  "anonymous_event": {
    "source": {"chapter_id": "example", "start_line": 15, "end_line": 15,
               "quote": "exact complete source line"},
    "start": 0,
    "end": 26,
    "voices": 1,
    "canonical_identity": null
  }
}
```

The example offsets are illustrative; use actual zero-based, end-exclusive
Python character offsets in that exact line. The span must contain only the
audible event. Each normal required audition trial must use precisely that
span's text with surrounding quote delimiters removed. Different deliveries of
the same short vocalization are allowed; invented extra words or a second
source event are not. This narrow path requires explicit suitable trial text;
it does not extract a scream automatically from prose. If the source cannot
supply suitable exact vocalization text, hold for an explicit production decision.

### Optional single-event audition scope

For a genuinely one-time performance with no person continuity or expressive
range claim, the independently reviewed `anonymous_event` may additionally set
`"audition_scope":"single_event"`. This opt-in requires **exactly one** reviewed
source trial, with its source-supported desired delivery. It need not be a
neutral delivery. It does not apply to ordinary character roles, narrator,
presentation pools or legacy event roles without the flag. Those retain their
existing multi-trial requirements. The ordinary catalog trial schema is unchanged;
supply this material in the macro role's `audition_trials`, not a one-trial
unreviewed catalog override.

The native plan and hearing prompt bind this scope. Genuine independent full-clip
hearing must report `event_count` (actual nonnegative integer, including repetitions)
and `event_match` (`pass`, `conflict` or `uncertain` for source-event fidelity).
Only one event with `event_match: pass`, passing required audible traits/identity
verdict and integer fit/clarity/naturalness scores each at least 3 can be selected.
Here the identity verdict concerns the supplied audible requirements, never an
inferred canonical person. Unknown age/person identity stays unknown. The fields
`range` and `consistency` must both be explicitly **null**, not fabricated good
scores or poor scores silently waived after rejection. Timed trial evidence
within the complete actual clip remains mandatory. The decision records that no
range, consistency or identity-continuity assessment was established.

A short WAV duration is neither proof of a complete event nor proof of truncation.
The reviewer must distinguish one complete source-faithful vocalization from
silence, clipping, repeated/extra sounds, unrelated delivery or uncertain traits.
Missing/rejected/uncertain evidence holds, as do all existing exact request/audio,
authorization, allocation, ensemble, Bible and local source/final gates.

**Do not reinterpret an old two-delivery take as a successful single-event audition.**
One heard event after requesting two is missing-trial evidence under that plan.
Keep that hold and the original reviewer verdict. Either obtain both genuinely
requested trials under the existing plan, or independently review a new one-event
scope, rebuild the native plan and obtain exact matching request/audio and hearing
evidence. Reuse via external admission is allowed only when its current exact
bindings genuinely match; a changed request cannot inherit an old receipt. No
automatic re-synthesis, re-labeling, repeated text, voice reuse or identity inference
is provided.

The actual independent macro reviewer must establish single-voice evidence,
source-supported vocal traits, anonymity and audition suitability. The role
cannot be a source character/alias, join a shared-actor group, or have identity
voice stages/presentation pools. It is excluded from Bible `characters` and
remains a casting-only performer. Build the macro Bible and use the existing
native casting preview, actual hearing, allocation/ensemble decision and
`approve-bible` workflow. Exact eligible external originals may use the existing
[external admission](EXTERNAL_CASTING.md) route; this feature grants no hearing,
receipt, provider, consent or budget authorization. A new role changes the
casting plan bindings; preserve old artifacts and do not transplant approval.

## Local source and review

The source-facing author retains the actual source identity and mode. In the
exact `beat.spans` entry, use:

```json
{"line": 15, "start": 0, "end": 26, "speaker": "unknown",
 "mode": "dialogue", "anonymous_voice_role": "event_c12_l15"}
```

Supply complete native line spans, scene grouping and source coverage as usual.
Do not change other unknown cues to this role. Both native source and final
independent semantic packets must genuinely accept the generated
`anonymous_voice[beat-index:span-index]@line` check. Reviewers must confirm that
the event is one audible source-bound voice, not a group/uncertain mode, and that
the exact casting event applies without person identity or continuity claims.
Use the existing source/order/review/accept sequence; never hand-edit receipts.

After current Bible and native chapter approval, `context`, strict PRECAST,
`import-plan` and `validate` project just that span to the approved performer.
The saved source analysis bytes retain `speaker: unknown`. Context explicitly
forbids interpreting the label as a person or speaking it. Plan validation
rejects this performer outside the exact chapter/line/span, particle rewrites,
known-speaker replacement, uncertain mode, duplicate event use, stale source or
casting bindings and missing independent approval. Narration and other material
must retain ordered source coverage. No voice fallback or cross-event reuse is
provided.

## Minimal private replay

1. Preserve the original source, accepted analysis and configuration. Prepare
   the one-event macro role and real independent review in a new version.
2. Inspect the native casting preview, obtain genuinely suitable auditions and
   independent hearing/selection, then approve the exact current Bible.
3. Reaccept the unchanged-identity local source with the exact span annotation
   through native source/order/final independent review.
4. Run `tools/precast_preflight.py --project <config> --chapters <id>` and the
   existing strict PRECAST export/context commands. Preflight separately reports
   `source_identity: unknown` and an approved event performer; diagnostic output
   is never readiness or approval. Inspect all remaining holds.
5. Import/validate the source-faithful script and inspect render dry-run only
   under existing authorization. The regular script, Bible, voice, budget,
   listening and final approval gates remain required.

DEV tests use synthetic source and mocked audition evidence. They establish no
real-source interpretation, actual vocal suitability or production acceptance.
