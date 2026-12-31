# Controlled processed audition evidence (opt-in)

`external-casting/3` adds a separately identified controlled candidate to the
existing offline `casting-reuse` path. V1 raw and V2 human/raw evidence remain
unchanged. No existing take, review, grant, cached render or voice lock is
rewritten. No provider is called. A processed audition is **not** a raw response,
a prompt experiment, an automatic effect, blanket quality approval or proof of
full-book suitability.

This version supports exact `interval-gain/1` linear processing and the separately versioned [raised-cosine recipe](INTERVAL_GAIN_COSINE.md) of complete strict
PCM16 mono 44100 WAVs within that utility's bounds. It does not infer breaths,
convert unknown processing scripts, round earlier markers to fit a different
recipe, edit spoken source or permit unexplained waveform changes. See
[INTERVAL_GAIN_EXPERIMENT.md](INTERVAL_GAIN_EXPERIMENT.md). An optional verified #42 rewrap chain is supported through [the explicit recovery link](PROCESSED_RECOVERY_CHAIN.md). Other recovery/processing implementations need a separately supported contract;
never relabel its output as the raw original to fit this one.

## Packet and approval

Start with a new private packet using the V2 human choice + **separate independent
qualification** shape in [EXTERNAL_CASTING.md](EXTERNAL_CASTING.md). Set
`schema_version` to `external-casting/3`. Keep each take's `audio`, `binding`,
`request_receipt` and `usage` as the actual immutable **raw** take/request. V2
`delivery_revision` may still describe actual synthesis delivery only. Add this
field to a take that has controlled processing:

```text
processing: {
  version: "controlled-processing/1",
  implementation_sha256: exact version-specific processor fingerprint (see cosine guide),
  recipe: exact {path,sha256} of the reviewed full-input interval-gain recipe,
  derived_audio: exact {path,sha256} of the actual processed WAV,
  scope: {
    plan_sha256: current casting preview file SHA,
    role: exact casting role/presentation key,
    role_sha256: digest(plan.roles[role]),
    voice: exact actual provider voice ID
  },
  container_recovery: optional exact #42 chain (see PROCESSED_RECOVERY_CHAIN.md),
  approval: {
    owner: genuinely authorized decision identity,
    session: original actual authorization session,
    receipt: {path,sha256} of retained original authorization,
    answer: {path,sha256} of faithful structured authorization,
    answer_pointer: optional JSON pointer into that answer
  }
}
```

The approval answer has exactly:

```text
{
  decision: "approved",
  target_sha256: digest(processed_casting.target(project,plan,plan_ref,take)),
  future_use: "per-asset-controlled-processing-and-independent-quality-required",
  reason: actual nonblank decision
}
```

`target` deterministically includes the processing version/implementation SHA,
exact raw-audio ref, actual synthesis binding, recipe ref, derived-audio ref and
scope above. It excludes the approval itself, avoiding a circular hash. Compute
this **before** seeking/authenticating the actual approval; a newly calculated
SHA is not proof that the owner approved it. A faithful transcription may link
to the original statement, but must not invent scope or a decision. The owner
must be explicitly `--authorized-owner` and differ from the admitting operator.
The recipe marker name is not automatically authenticated; the operator must
verify its real provenance and exact approved markings.

The verifier independently recomputes the transformation and requires byte-exact
output, unchanged duration/format and untouched bytes outside allowed intervals.
The utility rejects overlaps/protected-range edits and unsupported gain/ramp
parameters; it does not establish phonetic/artistic safety. Input, recipe,
implementation, output, approval and scope changes hold. A processed excerpt
inserted into a full take must be reproducible from the **full original** with
its exact frame offsets, arithmetic, ramps and rounding. A merely similar
reconstruction cannot authenticate the existing waveform. Keep any earlier
experiment, script and original owner preference separately; do not pretend a
new recipe or full clip was approved by an older excerpt statement.

## Exact actually-heard candidate

For a processed take, **all** human choice, independent qualification and required
pair targets use `audio_sha256` of the **derived** WAV, the exact current role
hash, `binding_sha256` of the actual raw synthesis binding, and additionally
`processing_sha256: digest(take.processing)`. Pair slots retain their native
left/right order. Raw/unprocessed targets must not claim a processing hash.

A processed role requires the brief owner choice plus separate genuine
independent qualification from V2; a combined owner-only hearing record cannot
substitute. Qualification must supply real identity, role-fit, pronunciation,
all hard traits and complete ordered trial evidence for the exact derivative,
with known residual defects retained. The hearer must differ from all named
owners, producer and admitting operator. No numeric autonomous scores are
invented. Old raw/excerpt hearing is not transplanted; raw role-review rows for
that take must not be disguised as processed reviews in the new packet. Preserve
those original rows separately. Conflicting/missing current qualification holds.
Required independent ensemble/performance evidence must concern the actual
processed and other selected clips; raw pair evidence is reusable only when it
really binds unchanged actual targets. Other unchanged roles/evidence retain
normal exact reuse rules.

Preview/attest using the ordinary offline command, with actual private paths:

```bash
python tools/audiobook.py casting-reuse --project "$project" --plan "$plan" \
  --input "$new_v3_packet" --verifier "$distinct_operator" \
  --authorized-owner "$actual_owner" --authorized-reviewer "$actual_hearer"
# Inspect admission SHA, immutable evidence, authorization scope and remaining holds.
# Only after genuine verification repeat the command with:
# --approved-sha256 "$admission_sha" --attest-verified
```

The V3 attestation explicitly covers the raw/derived distinction, reproducible
processing, real processing/future-use authorization, separate choice and actual
processed hearing. Hashes and JSON names alone do not authenticate people or
sessions; the existing local operator trust boundary remains. A forged grant
without the ledger authorization cannot substitute, and a dishonest authorized
operator is not remotely detected by this tool.

The resulting take record keeps `raw_audio`, effective heard `audio`, raw
synthesis binding and `processing`; the decision retains a `processing_requirement`
including proof/class/scope. Its low-level transform proof still states no
casting approval: that mechanical proof is not the subsequent native decision.
V3 grants and all dependencies are immutable. Replay recomputes processing,
including after explicit Bible lock; source/recipe/approval/implementation or
output tamper is not accepted merely because a previous preview passed.

Partial decisions emit no casting approval. A complete one only emits the normal
approval **input**. `approve-bible` remains explicit and recomputes the decision.
The approved Bible binds that exact decision; its voice locks never assert that
the untreated raw take gained a passing role-fit verdict. No genuine raw failure
is rewritten, no owner choice supplies missing qualification, and no source/time,
identity, speaker, presentation, pronunciation or casting/ensemble rule is relaxed.

## Future-use enforcement and current boundary

A selected processed role is a **conditional presentation**, not permission to
use the untreated voice or auto-attenuate future speech. Admission reports
`conditional_processing_roles` and `ordinary_render_supported:false`.
The Bible-linked immutable decision carries the processing requirement.

This minimal delivery intentionally has **no native per-render processed-asset
admission interface**. Ordinary render (including native dry-run), direct project
renderer dispatch, quality/promotion and delivery paths hold affected roles before
dispatch/acceptance instead of silently dropping the condition. Source-facing
writer context, generation preparation and script gates can still operate under
a genuinely approved conditional Bible. Unaffected roles are not held merely
for sharing a project. For staged/presentation roles the initial guard is
conservative across that canonical role, rather than guessing a safe sibling
presentation. No native raw fallback or bypass flag is supplied.

Actual rendering of these roles needs a later bounded per-asset admission that
verifies the same controlled class with fresh exact local markings/approval,
raw/processed/hash provenance, genuine quality evidence and final run/mix
bindings. It must handle the renderer's later loudness/encoding and native
revision comparison honestly. This is an engineering boundary, not a request to
change the now-approved product rule. Until that interface exists and is
independently accepted, these roles cannot be rendered/promoted/delivered through
the ordinary native path, even when their audition/Bible evidence is complete.

## Minimal private replay

1. Preserve the raw take/provider and previous admission files/ledger unchanged.
   Freeze the full processed candidate and real full-input recipe/implementation.
   Verify exact reconstruction locally; unsupported/nonmatching processing holds.
2. Obtain/authenticate the exact scoped processing/future-use approval. Retain
   owner candidate selection separately from genuine independent processed
   qualification and required pair hearing. Audit existing evidence for genuine
   exact reuse; supply only actual missing findings, never inferred timestamps,
   traits, numerical ratings or wholesale quality approval.
3. New V3 packet/current preview; authenticate receipts, preview and attest its
   exact SHA with the same explicit owner/reviewer flags. Expect zero new provider
   events and preserved original usage. Inspect distinct raw/derived refs and
   conditional requirement. Check stale/missing/scope/recipe/derived copies hold.
4. Independently inspect the complete decision, then explicitly approve its
   current Bible if all real gates pass. Verify unchanged unrelated qualifications
   and old raw admissions. Verify writer preparation still checks local ordered
   source review and that affected render/quality/delivery paths **hold**, while
   ordinary raw workflows remain unchanged. Do not activate production or manually
   edit caches, locks, runs or accepted versions to get around that hold.

Synthetic tests establish orchestration/byte/provenance boundaries only. They
prove no real voice quality, phonetic safety, actual owner/reviewer authenticity,
full-book benefit or production readiness. Dot owns exact real replay/acceptance.

## Offline validation

```bash
PYTHONPATH=tools:tests /workspace/audio-noval/.venv/bin/python -m unittest test_processed_casting test_external_casting test_interval_gain test_macro_bible test_voice_stages test_autonomous_casting test_render_revision test_production_quality test_voice_catalog
# 111 passed, 88.178 s (12 new processed-candidate tests).
PYTHONPATH=tools:tests /workspace/audio-noval/.venv/bin/python -m unittest test_processed_casting test_external_casting
# Final attestation/reporting and legacy admission rerun: 37 passed, 8.288 s.
```

No full repository suite, private source/audio, actual provider, paid call or
production activation. The tests use synthetic reviewer/owner receipts and PCM;
they do not authenticate real people or establish production acceptance.
