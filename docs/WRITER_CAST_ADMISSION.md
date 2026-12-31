# Local cast admission before writing

Refs #44. An accepted source label is not necessarily a new person, canonical
identity, required voice or alias. Native source/order/final semantic review and
current qualified casting/Bible approval remain separate prerequisites.

Macro writer preparation now constructs its scene cues **after** the existing
exact anonymous-event projection. It retains the original accepted document and
hash unchanged. If projection removes an unknown cue for the exact approved
one-event span, an empty cue list replaces the original list too; stale unknown
speaker notes cannot survive beside the correctly projected performance span.
The anonymous source person remains unknown, with no global alias/identity/voice
reuse implied. Missing event approval, mismatched spans, uncertain mode or other
unresolved speakers remain held by existing native checks.

Only an audible cue's speaker must be in the approved cast. A reviewed `to`
label is a source-only addressee and can remain literal without a voice lock.
It is not added to SPEAKERS unless it already has a configured lock; no lookup
or inference creates one. Declared approved aliases retain normal behavior;
source-local names/titles are not automatically canonicalized. Actually using
that addressee as a speaker still needs real source/identity and casting evidence.

## Bounded pre-writer inventory

```bash
python tools/precast_preflight.py --project "$project" --chapters "$chapter_id" --limit 32
```

Use a bounded selected set of chapters, not a fresh model/read of the book.
`cast_label_inventory` compares projected source roles/spans to configured catalog
names and declared aliases, reports bounded labels/omitted counts and categorizes:

- `configured_speaker`: catalog name or explicitly declared alias;
- `unassigned_speaker`: source-facing audible label absent from that catalog;
- `unresolved_mode_or_identity`: unknown speaker or missing/unknown mode;
- `source_addressee_only`: a relation target, not itself a voice requirement.

`event_only` distinguishes the existing exact anonymous performance mapping.
These are **label occurrences**, not inferred people or new voices. The inventory
is explicitly configured-catalog comparison only, `approval:false`. Check the
outer analysis status, native errors and exact source/analysis SHA; unverified
candidate scans are not reviewed facts. It cannot attest genuine qualification
or temporal identity and does not replace real writer context admission.
Keep actual source labels/reports private.

Dot should first verify the accepted source, exact event projection and unchanged
raw source receipt; inspect the inventory rather than assigning voices to every
label. Use existing independently reviewed source-time identity mechanisms for
any genuinely established local reference. Unproven aliases, future identity,
competing actors, truly missing cast or unknown mode remain holds. Preserve
existing selected voice evidence where its exact scope matches. Never relabel an
unresolved sound as narration or turn a silent listener into a new speaking role.

Then run `context --chapter ... --start-line ... --end-line ...` and
`generate --chapter ... --dry-run` under the current real approved Bible/local
ordered prefix. Recheck anonymous original analysis bytes and caller scope,
source-only receiver handling, genuinely uncast speaker/missing-mode negatives,
source/approval tamper and unchanged prior source-time cases. This document
activates no production and authorizes no model/TTS calls.

Offline: `PYTHONPATH=tools:tests /workspace/audio-noval/.venv/bin/python -m unittest test_anonymous_voice test_director_reading test_context test_precast_preflight test_observed_speaker_listener test_single_event_audition`
— 73 passed, 6.204 s (4 new tests, including native staged anonymous reproduction
and context receiver projection). The two reported code paths failed before the
repair and pass after. Synthetic fixtures prove no private production correctness;
Dot owns actual replay/acceptance. No full suite or new provider calls.
