# Verified external audition evidence

Explicit controlled **processed** candidates use the separate opt-in [packet V3 contract](PROCESSED_CASTING.md); never put their WAVs in a V1/V2 raw-original field. Conditional future rendering remains held as documented there.

Refs #29. `casting-reuse` is an explicit offline admission path for genuine
existing originals and independent listening. It never calls TTS or a hearing
provider, never creates native provider events, and never fills missing scores,
identity verdicts, timing, usage or approvals. The ordinary `casting-auto` path
is unchanged and does not automatically discover these external records.

## Trust and scope

Hashes prove unchanged bytes, not who heard them or whether a provider receipt
is authentic. An authorized operator must first verify the retained original
request records and actual authorized independent review/session, including
which full original audio was heard, the current role/stage/profile and trial
scope, and the meaning of any pair judgment. Do not run the attestation step on
an untrusted score file or solely because its shape validates. Reviewer identity
must be explicitly authorized by the caller and differ from both the original
producer and admitting operator. A producer can be the operator; it cannot be
its own independent hearer. This uses an explicit local authorization record,
not remote authentication of a reviewer service.

Any registered native batch cancellation remains authoritative. Offline
admission cannot revive an inactive native scope. No prior reservations or
unknown dispatches are cleared by admission.

The current native macro casting preview, source/order, reviewed outline,
profiles/stages, candidate metadata, exact compiled words, voice, request,
language, model and budget remain bound. Raw originals must satisfy the same
S3 WAV checks as native auditions. They are read intact; no replacement PCM is
claimed to have been heard. Actual original duration is used for review timing.
Keep originals and evidence at stable private project-relative paths.

## Packet v1

All `ref` objects below are `{path, sha256}` with actual file-byte SHA256. Preserve
the original request and hearing receipt bytes. A receipt may be a retained
provider log/export; do not invent provider metadata. The operator authenticates
its provenance and exact binding. The structured answer must be actual recorded
review output, not a new score sheet filled by an importer.
Lossless JSON extraction from a retained response is permitted: keep the raw
session export as `receipt` and the exact extracted answer as `answer`. Do not
infer new ratings, identity verdicts or timing while extracting.

```text
{
  schema_version: "external-casting/1",
  project_id: current project ID,
  plan: ref to the current casting-auto preview,
  producer: actual original producer identity,
  takes: [{
    role: exact native role/opaque casting-stage slot,
    voice: actual provider candidate ID,
    binding: {compiled, voice, request, language, tts_model},
    audio: ref to intact original WAV,
    request_receipt: ref to retained original request evidence,
    usage: actual recorded usage object or null
  }],
  reviews: [{
    kind: "role" or "pair",
    criterion: "role-fit", "voice-distinction" or "shared-actor-performance",
    reviewer: actual authorized independent hearing identity,
    session: retained thread/turn or equivalent actual session reference,
    receipt: ref to retained hearing provenance,
    answer: ref to original structured JSON response,
    answer_pointer: optional JSON pointer selecting the actual answer object,
    targets: [{slot, role, voice, audio_sha256, role_sha256}],
    usage: actual recorded usage object or null
  }]
}
```

`binding` must exactly equal the current native fields, not a similar text or
compatible voice. `role_sha256` is `execution_control.digest(plan['roles'][role])`:
this binds the full current profile, trials and stage. The operator must verify
that this binding is actually justified by the original review; calculating the
digest cannot retrospectively authorize a different profile. A stage slot is
casting-only, not a canonical character rename or alias.

Role targets use the actual native blind slot labels and order. Derive that
order from the preview's candidate rounds: core rounds of three, supporting
rounds of two, each sorted by `digest([plan_file_sha,role,voice])`, with slots
`candidate-01`, etc. Existing allocation can remove conflicting candidates; an
imported review is reused only if its exact ordered targets and slots match the
actual current request. Do not relabel ambiguous observations or round decimal
ratings. Incomplete reviews can be omitted, retaining the original separately;
admission then reports a hold instead of pretending the candidate was accepted.

Role answers use the existing native `candidates` contract: explicit identity
enum, required hard-trait map, five integer scores and ordered timed evidence
for every trial. Pair targets are ordered `left` (current candidate), `right`
(previously selected candidate). Pair answers use existing distinctness and two
timed observations. The criterion must match the current required pair: ordinary
voice distinction versus approved shared-actor performance. Same-character stage
siblings are not additional distinct-person pairs. Preserve actual non-passing
verdicts; valid evidence shape does not imply selection.
Reusable source-span presentation pools do require an initial shared-actor
performance comparison between members: they can share a scene. These are not
distinct-character identity comparisons. Local reuse of an already approved
member creates no new audition or pair requirement.

## Preview, attest, select

Use the existing current native preview; generating it performs no provider
call. Then, with actual identities and private paths:

```bash
python tools/audiobook.py casting-reuse --project "$project" \
  --plan "$native_plan" --input "$packet" \
  --verifier "$authorized_operator" --authorized-reviewer "$actual_hearer"
# Verify metrics.admission_sha256 and the complete packet/receipt provenance.
python tools/audiobook.py casting-reuse --project "$project" \
  --plan "$native_plan" --input "$packet" \
  --verifier "$authorized_operator" --authorized-reviewer "$actual_hearer" \
  --approved-sha256 "$admission_sha" --attest-verified
```

Repeat `--authorized-reviewer` for multiple genuinely authorized hearers. Preview
does not create authorization. Attestation records the exact audit/plan/packet
and operator in a separate local authorization table and immutable artifact;
hand-written score/authorization JSON alone cannot substitute for it. Preserve
the project ledger with the artifacts when moving the private project.

The selector runs the existing ranking, identity/quality floors, allocation,
duplicate-audio, shared-actor and ensemble gates using only admitted evidence.
Missing takes, matching round reviews or required pair comparisons yield partial
status (exit 3), with reasons and **no provider fallback**. A partial admission
cannot yield a casting approval. Add genuine missing evidence in a new packet,
preview and attest its new SHA. Retain earlier originals and audit artifacts.

Only a complete result emits `artifacts.casting_approval` with method
`verified-external`. Feed that to the ordinary `approve-bible --input` command.
It revalidates the current plan and recomputes the entire external selection,
without provider calls. Formal source/order/final review, canonical identity,
voice-stage boundaries and later production gates remain mandatory. Approved
macro Bible checks continue verifying the admitted dependency bytes and local
authorization; changing an original or receipt invalidates the binding.

## Accounting and limits

`new_dispatches: 0` describes this offline command only. `external_usage` retains
actual historical objects/nulls with their receipt references; it is not added
as fabricated native ledger calls, free historical work, a price estimate or
quota savings. Do not sum overlapping native/external historical receipts twice.

This first path is macro-only, at most 256 originals and 512 reviews per bounded
packet. It deliberately does not mix implicit native cache dispatch with external
admission or send anything to fill gaps. It does not authenticate remote sessions
on its own, infer review findings from qualitative prose, or migrate old reviews
to new source/profile/stage targets. No native dispatch metadata is manufactured.

For the smallest private replay, admit one verified supporting-role packet first:
expect partial full-book selection, zero new provider events and an explicit
missing-evidence list. Confirm altered request/profile/clip/receipt or unauthorized
reviewer holds. Complete only genuine required evidence, then check the ordinary
Final Bible gate. DEV's source-free fixtures validate mechanisms, not actual
private hearing quality or provenance authenticity.

## Owner-authorized human selection (opt-in packet v2)

Refs #29. Genuine human casting selection has decision authority. It is a
separate authority from autonomous numerical ranking, not a converted score or
a claim that the voice is defect-free. Existing `external-casting/1` packets,
authorizations, ratings and approvals retain their original validation. Preserve
those files; use a **new private packet filename** for a new admission. Do not
rewrite a prior packet/receipt to add another role. Unchanged evidence can be
referenced from the new packet when the current plan/profile/request/clip scope
still matches. Admission never updates or revokes other authorization rows.

Use `schema_version: "external-casting/2"`, retain the v1 fields, and add
`human_decisions: [...]`. Roles without a human decision still use the original
numeric review and allocation path. Every human row binds one selected take:

```text
{
  owner: genuine human decision authority identity,
  session: retained actual owner thread/turn or equivalent,
  receipt: ref to retained original owner decision/hearing provenance,
  answer: ref to the faithfully recorded qualitative decision below,
  answer_pointer: optional pointer to that object,
  targets: [{
    slot: "selected", role, voice, audio_sha256, role_sha256,
    binding_sha256: digest(the take's ACTUAL binding object)
  }]
}
```

For an existing combined full owner/hearing record, the qualitative object has
exactly the fields below. A brief owner choice with separate independent
qualification uses the additional form documented later; do not attribute a
hearer's detailed findings to the owner.

```text
{
  decision: "select", heard_complete: true,
  identity: "pass", role_fit: "pass", pronunciation: "pass",
  hard: {each current required trait: {verdict: "pass", note, trial: 1-based}},
  reason: actual selection rationale, findings: actual qualitative hearing findings,
  trials: [{trial: 1-based, start: actual seconds, end: actual seconds, note}],
  residual_defects: [actual known remaining defects, or genuinely none],
  quality_approval: false
}
```

No `fit/range/clarity/naturalness/consistency` scores are accepted or generated
for this path. Timing is evidence, not a score: every current source trial must
have an ordered in-clip observation. Identity, pronunciation, role fit and all
mandatory traits must have genuine passing findings; selection alone does not
supply them. Preserve known defects verbatim in the decision's risks. A faithful
structured record may be made from retained human statements and matching actual
hearing evidence, but never fill a missing finding from inference, a prior
nonmatching clip, or the mere fact of selection. Keep the originals as the
receipt. Missing evidence needs an authentic supplement, not invented fields.
An uncertain/conflicting finding remains a hold. Single-event roles retain the
existing native event-count review path; v2 human selection does not replace it.

Pass `--authorized-owner "$actual_owner"` in **both** the preview and attestation
commands above (repeatable). The owner must differ from the admitting operator. A human-only partial packet
with no rated role/pair review needs no invented `--authorized-reviewer`; once
any rated review is supplied its genuine independent reviewer is required.
The operator must authenticate the original owner statement, its selected clip
and the supporting current findings before attesting. The v2 authorization
explicitly records human authority separately from independent rated hearing.
It is still the existing local trust boundary: hashes and an identity string
cannot authenticate a human or remote session. A hand-written owner JSON file
alone has no grant; a verifier must not attest an unverified/forged statement.
The command cannot detect a malicious authorized operator making a false
attestation. This is not remote identity authentication or a digital signature.

### Adjusted delivery, truthful actual request

A v2 take can add `delivery_revision: [delivery_object, ...]` with one native S3
compiler delivery object per **existing trial, in the same order**. Each object
uses the existing action/intensity/focus/effect contract (`{}` means plain).
Python recompiles the unchanged reviewed trial words with the current locked
pronunciation configuration. Only these delivery cues can differ. The take's
`binding.compiled` must equal this actual revised compilation, while voice,
request controls, language and S3 Free model remain exact. The original request
receipt must substantiate that actual binding, not the obsolete planned string.
No new synthesis occurs. An unrepresentable request, changed words/trial count,
wrong voice, or unsupported control is held; do not recast it as the old plan.

A revised take requires an exact human decision. An old planned role score is
not reused for that changed delivery. Required ensemble/presentation pair hearing
is still independently rated against the **actual exact clips**. Its target
for a revised take must additionally contain `binding_sha256`; old pair evidence
is reusable only if the actual clip and request are identical. Missing pair
hearing, distinctness violations, duplicate audio and unapproved shared actors
remain holds. Human selection does not auto-fill them.

The selected record uses `authority: "verified-human-owner"`, `human_decision`,
`quality_approval: false` and explicit `residual_defects`; it has no numerical
`quality` or `score`. The take retains the actual binding. The existing immutable
decision and admission remain linked from any subsequent Bible lock, including
these residual risks. Partial results cannot yield an approval document. A
complete casting result only emits the ordinary approval **input**; it does not
run `approve-bible`, alter source/order/final review, approve a screenplay, or
waive later listening/delivery gates. Nothing here certifies acoustic improvement.

### Minimal private replay

1. Preserve all current approved originals, packets, ledger and Bible. Work on a
   private project copy with the same exact current preview. Confirm unchanged
   previously admitted packets still replay.
2. Create a new v2 packet referencing matching existing rated evidence for the
   other roles and the owner-selected actual original/request/retained statement.
   Add the actual delivery revision only if it recompiles exactly. Record real
   qualitative findings and remaining defects; do not invent scores or evidence.
3. Preview `casting-reuse` with the existing reviewer flags plus the genuine
   `--authorized-owner`. Verify exact bindings and the new admission SHA. Only
   after provenance verification attest that SHA. Expect zero new dispatches;
   missing evidence must produce a hold, with no provider fallback.
4. Check the selected human record and actual take binding, preserved defects,
   unchanged other roles, and every required actual-clip ensemble comparison.
   Try stale/mismatched copies: they must fail. Check the normal Bible gate
   separately on the private copy; selection is not production acceptance.

### Brief owner selection with separate independent qualification

A brief genuine selection is not a detailed hearing report. In v2 a human row
can add `qualification` to keep the two authorities separate. This is additive;
existing admitted v1 and combined v2 records remain unchanged. For the separate
form the owner's `answer` has **only**:

```json
{"decision":"select","reason":"actual owner preference/feedback","quality_approval":false}
```

Retain the original owner statement/session in its original `receipt`; a faithful
structured transcription can reference it. The record does not assert identity,
pronunciation, complete hearing, trait findings or invented timestamps on the
owner's behalf. Authenticate that the owner selected this exact role and clip.
The new field on that same human row is:

```text
qualification: {
  reviewer: actual authorized independent hearer,
  session: actual retained hearing session,
  receipt: ref to original hearing provenance,
  answer: ref to genuine structured qualification,
  answer_pointer: optional pointer into that answer,
  targets: identical to the human row's exact selected target
}
```

Its answer contains exactly `heard_complete`, `identity`, `role_fit`,
`pronunciation`, `hard`, `reason`, `findings`, `trials`, `residual_defects`, with
all the actual hearing requirements and formats above. It contains neither
`decision` nor `quality_approval` nor numeric autonomous ratings. The owner
selects; this hearer supplies actual qualification, observations and retained
limitations. The hearer must be explicitly `--authorized-reviewer` and distinct
from **all named owners**, producer and admitting operator. Hashes do not
establish identity: authenticate both original sessions before attesting.

Reuse exact matching independent hearing observations with truthful provenance;
a faithful transcription may organize actual findings, but cannot infer a
missing pronunciation verdict, trait, trial range or complete hearing. Only
those gaps need a genuine supplemental hearing. A new/changed clip needs its
own qualification. Missing/uncertain/conflicting evidence holds admission; the
brief owner choice never supplies it. Single-event and ensemble gates are
unchanged. Selected risks retain qualifier defects, while the immutable human
record retains separate owner and qualification refs. No blanket quality or
final Bible approval is implied.

### Adding an existing stock voice without rewriting reviewed material

The catalog, not the macro artistic input, nominates provider candidates.
`build_plan` reads the independently reviewed macro role/trials and separately
checks catalog metadata and eligibility. Do **not** hand-edit a stored plan or
put an out-of-plan voice in a packet. On a private copy with an unapproved draft
Bible:

1. Preserve old catalogs, metadata, plans, packets, receipts and ledger bytes.
   Write a **new catalog file**. Add genuinely retained provider metadata evidence
   for each new stock ID and nominate it in the relevant role `candidates`, or
   `stage_candidates` for an already reviewed presentation. Metadata is not
   audition qualification. Do not invent it or fetch new data in DEV.
2. Generate a new offline preview using the previous engine/model/limits, e.g.:

   ```bash
   python tools/audiobook.py casting-auto --project "$project" \
     --input "$new_catalog" --model "$existing_audio_model" \
     --max-requests 0 --max-audio-seconds 0 --max-model-calls 0
   ```

   Preserve the previous candidate-limit and other limits when applicable. Check
   the actual output: IDs can be excluded by conflicting metadata or truncated
   by candidate-limit. Resolve the nomination honestly, never bypass eligibility.
3. Compare old/new plans. Candidate/catalog-only changes do not change the
   reviewed macro brief, source, role profile or audition trial approval and
   require no fresh **macro artistic** sign-off. Changed artistic direction,
   role/profile, trial source/attribution, stage/presentation bounds or shared
   actor permissions do require genuine updated independent macro review and a
   regenerated draft. Actual owner-selected revised delivery can use the narrow
   unchanged-words `delivery_revision` path above plus separate qualification;
   it must not be represented as the original compiled request.
4. Write a **new packet** referencing the new plan. Copy unchanged take/review
   rows only after exact comparison: current role digest, original audio and
   actual request, slots/order, pair criterion and current source must still
   match. Adding a candidate to one role changes that role's full digest; a
   different plan SHA can also change multi-candidate blind ordering. Do not
   relabel old observations to fit. Evidence for the other unchanged roles is
   reusable; verify all previous selections and any missing pair dependencies.
   Retain the old packet/admission separately: no global migration or revocation.
5. For the two new choices, supply the actual request/clip, owner target and
   separate qualification described above. Preview/attest with both owner and
   independent hearer flags. Check zero dispatches, exact retained other role
   decisions and required ensemble findings. Only genuine missing evidence needs
   supplemental review; no automatic resynthesis, scores or provider fallback.
   `approve-bible` remains a separate final gate.

An already approved Bible cannot be silently reopened through this command.
Use the established versioned draft/reapproval procedure on a private copy;
never alter an accepted lock to admit a different actor. This change adds no
Bible invalidation exception and grants no production activation.
