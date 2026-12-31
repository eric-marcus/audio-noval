# Explicit raised-cosine gain recipes

`interval-gain-cosine/1` is a separate opt-in recipe/implementation, not a change
to `interval-gain/1`. The original `tools/interval_gain.py` bytes and default
linear CLI are unchanged. Existing linear recipes, proofs and implementation
fingerprints are not migrated or reinterpreted. The new CLI requires
`--experimental`; it detects no breaths and authorizes nothing.

## Full-input recipe and exact arithmetic

The fields are exactly the existing manual gain recipe fields. Create a **new**
private file, explicitly using:

```json
{
  "schema_version": "interval-gain-cosine/1",
  "input_sha256": "SHA256_OF_EXACT_FULL_ORIGINAL_WAV",
  "reviewer": "actual marker/session",
  "reason": "actual bounded purpose",
  "intervals": [
    {"start_frame": 88200, "end_frame": 97020,
     "gain_db": -8, "ramp_frames": 1544, "reason": "actual reviewed local interval"}
  ],
  "protected_ranges": []
}
```

The numbers above are invented shape examples, not production markers. Use the
actual original's full-input zero-based `[start_frame,end_frame)` coordinates.
If earlier markings were relative to an excerpt, add the **verified integer
parent start frame** once; do not round times or use a different crop. List every
actual interval, exact gain and exact ramp length in order. Preserve truthful
protected speech/intentional-breath ranges. Every edit must remain outside them.
No required protection may be deleted just to make a recipe validate.

For a ramp of `n >= 2` samples, this implementation uses binary64:

```text
floor = 10**(gain_db / 20)
step = pi / (n - 1)
w[i] = 0.5 - 0.5 * math.cos(i * step)    for i=0..n-2
w[n-1] = 1.0                           explicit endpoint
plateau w = 1.0
falling ramp = rising ramp in reverse
factor = 1 - (1 - floor) * w
output_int16 = round(original_int16 * factor)  nearest, ties-to-even
```

No fused operation or intermediate integer quantization is requested. The first
and last interval sample retain unity gain. The two complete ramps may not
overlap. The old format/gain/range/protected checks are reused unchanged: strict
complete PCM16 mono 44100 WAV, at most 120 seconds/16 MiB, bounded manual edits,
-12..0 dB, no overlap, no resampling/trim/global normalization. Zero gain or an
empty interval list is a byte-exact no-op. All bytes outside intervals, including
container chunks, remain unchanged. Runtime NumPy is not required.

```bash
python tools/interval_gain_cosine.py --experimental --input "$full_original" \
  --recipe "$new_cosine_recipe" --output-dir "$new_private_directory"
```

This produces a new `derived.wav`, exact recipe copy and unapproved provenance;
it never overwrites the original or an existing result directory. Confirm:

1. The exact original SHA and full frame count match retained original evidence.
2. The generated full WAV is **byte-for-byte identical** to the already-heard
   retained derivative, with the same WAV SHA and PCM SHA, frames and timing.
3. The protected/outside PCM and exact boundary mapping still match. Do not
   silently rewrap/re-encode a retained clip to make its SHA match.

Use `read_bytes()` equality and the existing SHA utility locally, not a listening
similarity score. The short literal test vector and a deterministic 1544-frame
ramp vector match independently computed NumPy 2.5.5 float64/rint reference
results. That does not guarantee identity for all samples/platforms/NumPy/libm
builds: cosine or rounding near a half-integer may differ at a sample. A mismatch,
even one least-significant bit, is a held reproduction—not perceptual equivalence.
Investigate exact angle generation, sample indices, gain, ramp convention,
rounding and container provenance; do not fabricate a matching proof or claim
the old hearing applies to a merely similar reconstruction.

## Controlled casting binding

Use the existing opt-in [processed casting V3](PROCESSED_CASTING.md) packet.
Keep raw `audio`/request/usage original. `processing.recipe` references the new
cosine recipe; `processing.derived_audio` references the **actual retained**
processed WAV only after exact reconstruction succeeds.

For linear recipes the implementation fingerprint remains exactly the SHA of
the unchanged `interval_gain.py`. For cosine recipes it is:

```text
digest({
  cosine_sha256: SHA256(tools/interval_gain_cosine.py bytes),
  linear_validation_sha256: SHA256(tools/interval_gain.py bytes)
})
```

Use `processed_casting.processor(project,take)[1]` to obtain that fingerprint;
`processed_casting.target(project,plan,plan_ref,take)` builds the exact approval
target, including it. This pins both the new transform and reused validators.
Approved class is `manual-interval-gain-cosine/1`; linear class stays unchanged.
A changed recipe/implementation, wrong class version, source scope or mismatching
derived waveform is rejected. No generic recipe upgrade or old approval rewrite
is supplied. Obtain/authenticate the exact recipe/scope/future-use authorization
and owner choice separately from independent complete hearing/ensemble evidence.

The old actually-heard evidence may be reused **only** where the exact audio and
current role/profile/trial scope truly match and its actual findings suffice.
Faithful structured references to retained sessions do not mean a reviewer
approved a new recipe; processing authorization remains separate. Do not invent
missing traits, timestamps, decisions or ratings. A matching old B need not be
re-synthesized or re-heard merely because this deterministic representation was
added, but native qualification/attestation gaps still need genuine evidence.

Native preview/attestation and explicit Bible approval remain exactly as V3.
Existing future-render/quality/promotion/delivery holds are unchanged. No auto
processing, raw fallback, detector, audible-quality claim or production rollout
is enabled by this support.

## Focused validation

```bash
PYTHONPATH=tools:tests /workspace/audio-noval/.venv/bin/python -m unittest test_interval_gain_cosine test_interval_gain test_processed_casting test_external_casting
```

53 tests passed, 8.918 s (8 new: 5 arithmetic/CLI and 3 casting tests). Covers
fixed exact vectors, 1544 endpoints, default linear golden bytes, protections,
no-op, explicit versions, exclusive output, wrong fingerprints/versions,
mismatching reapproved output, native conditional Bible/future hold and existing
raw/linear processed admission. No full suite, private audio or provider call.
Actual private full-waveform equality and production acceptance remain Dot's work.
