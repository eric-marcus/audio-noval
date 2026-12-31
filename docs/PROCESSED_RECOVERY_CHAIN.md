# Verified streaming-container link for controlled auditions

This is an optional technical link inside the existing V3 processed-candidate
contract. It does not create a new recovery method, approve upstream completion,
change casting eligibility rules or authorize production. Raw provider bytes,
canonical lossless input and processed actually-heard output remain separate.
No recovery/processing is silently discovered or applied.

## Supported representation

Keep `take.audio` as the exact **provider response**, even when its container has
a strict-decode integrity warning. Keep the original actual request receipt,
binding and usage. Add this optional field inside `take.processing`:

```text
container_recovery: {
  version: "stream-wav-recovery/1",
  implementation_sha256: SHA256(current tools/stream_wav_recovery.py bytes),
  canonical_audio: {path,sha256} of the existing strict canonical WAV,
  receipt: {path,sha256} of the original exact recovery.json
}
```

This is a scoped wrapper, not merely the prescreen manifest's receipt pointer.
The native processing approval target now includes this entire field when
present, as well as raw audio, actual request, recipe, derived audio and exact
plan/role/profile/voice scope. Existing targets with no recovery field retain
their prior shape and hashes. Neither the recovery module nor linear/cosine
implementations are modified by this link.

Verification checks all file-byte refs and the pinned recovery implementation,
then calls the existing **`stream_wav_recovery.verify`** with the original raw,
canonical and receipt. That native verifier independently requires its known
streamed signature/format, exact canonical wrapping of physical available PCM,
lenient raw decode equal to those PCM bytes, strict canonical decode equal to
them, and exact unchanged recovery record including decoder/version/exit fields.
The processing input additionally passes strict complete `interval_gain.pcm_info`.
Only then is the exact scoped gain recipe applied to the **canonical** bytes,
and the complete derived WAV must match byte-for-byte.

The receipt, canonical file and original raw are frozen dependencies. The selected
`processing_requirement.container_recovery` retains those refs and the entire
verified original record, including `raw_strict_exit`, `canonical_strict_exit`,
PCM SHA and `provider_completeness:"unknown"`, `approval:"none"`. The transform's
own input hash is canonical; it is never presented as the provider-response SHA.
Take records keep raw, canonical (in the chain), and effective heard derived
references. Reverification occurs during admission replay and Bible validation.
No original diagnostic is overwritten with canonical success.

Unknown **container/provider completeness** is retained; this proof establishes
only equality of physically available PCM. It does not establish HTTP/provider
completion, resolve an unknown dispatch, create a provider receipt, waive a
policy denial or certify that every requested utterance is present. Existing
actual request/receipt authentication, complete audible trial/source checks and
all independent qualification requirements remain. Do not infer completion from
canonical strict exit 0. Existing #43 transport/unknown protections are unchanged.

## Exact private replay without synthesis or new hearing

1. Preserve raw provider response, original exact recovery receipt, canonical
   WAV, already-heard full derived B and all request/hearing/owner records.
   Authenticate their original provenance; do not recreate a receipt merely to
   change its failure or decoder metadata. Use the existing native verifier
   read-only before assembling the packet:

   ```python
   import json, stream_wav_recovery as recovery
   record=json.loads(recovery_receipt_path.read_bytes())
   recovery.verify(original_provider_path, canonical_path, record)
   ```

   Existing FFmpeg and the receipt's exact native verification conditions must
   match. A stale/incompatible receipt remains held; no verifier or decoder
   version is relabeled to force acceptance.
2. Keep the actual full-input gain recipe bound to the canonical WAV SHA and
   exact reviewed full-input frame markers. Recompute with its supported
   version (linear or explicit cosine) and compare the complete WAV bytes/hash
   with the retained actually-heard derivative. Do not substitute a similar
   waveform, a different header or new crop. No provider call is involved.
3. New private V3 packet: raw `take.audio` remains original provider bytes;
   processing links the canonical/recovery wrapper above; recipe input remains
   canonical; `processing.derived_audio` remains the actual matching B. Preserve
   the processor fingerprint and use the exact recovery-file SHA for the new
   wrapper. Use `processed_casting.target(project,plan,plan_ref,take)` to compute
   the full target, then obtain/authenticate its genuine scoped processing and
   future-use authorization. An old target that omitted the chain is not
   silently reinterpreted as approval of it.
4. Owner selection and independent qualification/pair targets still identify
   **derived** audio and the current `digest(take.processing)`. Genuine prior
   hearing can be reused only if the exact waveform and material/role/profile
   match and its actual findings cover the required checks. Binding a faithful
   record to verified provenance is not claiming a new hearing occurred or
   that the hearer approved the recovery algorithm. Never invent missing hard
   traits, pronunciation judgments, trial timings, scores or authority.
5. Run the existing `casting-reuse` preview with the current plan, new packet,
   distinct verifier, explicitly authorized owner(s) and independent hearer(s).
   Inspect raw/canonical/derived refs, original recovery diagnostics/unknowns,
   unresolved qualifications/pair evidence and zero dispatches. After genuine
   verification, attest its exact admission SHA. Only a complete current decision
   yields a separate Bible approval input; `approve-bible` remains explicit.
6. Verify old raw and direct-processed admissions remain unchanged. Check stale
   raw/canonical/receipt/recipe/derived copies hold. After a genuine conditional
   Bible approval, native writer preparation may proceed under normal source
   and ordered-review gates; ordinary affected rendering/quality/promotion/
   delivery remains fail-closed pending per-asset processing-quality admission.
   This extension does not implement or activate that future render interface.

Missing qualification, owner scope/choice, ensemble evidence or authentic
receipts remains a real hold. No further product-policy change is required to
represent this already accepted limited recovery plus controlled processing;
no actual production acceptance is inferred from DEV synthetic tests.

## Focused offline validation

```bash
PYTHONPATH=tools:tests /workspace/audio-noval/.venv/bin/python -m unittest test_processed_recovery test_stream_wav_recovery test_processed_casting test_interval_gain_cosine test_interval_gain test_external_casting
```

66 tests passed, 19.658 s (7 new chain tests). The new native chain test failed
before support, then passed with explicit Bible/future-use hold. Negative checks
cover native verifier rejection, wrong/missing typed refs and implementation,
replaced receipt/completeness/strict metadata, canonical PCM replacement with
fresh hashes, unsupported provider format, derived/scope mismatch and tamper
following a grant. Existing raw, linear/cosine processed and #42 checks pass.
No full suite, private manuscript/audio, provider calls or production activation.
Dot owns exact private-chain verification and final acceptance.
