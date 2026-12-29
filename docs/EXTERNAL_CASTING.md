# Verified external audition evidence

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
