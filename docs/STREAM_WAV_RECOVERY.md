# Lossless streamed WAV container recovery

Explicit offline operation for the observed RIFF sentinel pair
`0xffffff8a`/`0xffffff00`, PCM format 1, 16-bit mono 44.1 kHz. This is a narrow
container operation, not a general corrupt-audio repair or native casting
admission. Other formats/sentinels remain held pending evidence.

```bash
python tools/stream_wav_recovery.py --raw /private/work/raw.wav \
  --raw-sha256 ACTUAL_RAW_SHA256 --output-dir /private/work/new-recovery
```

The output directory must not exist. Originals are never overwritten. Maximum
input is 64 MiB. The parser requires a valid bounded fmt chunk, permits one fshw
ancillary chunk before data, and treats only the physical frame-aligned data
bytes as available PCM. Unknown/duplicate chunks, unsupported format, missing
headers, empty/partial frames and ordinary finite declared-length mismatches
are refused rather than salvaged. No sample, padding frame, resampling, gain,
trimming or speech is generated. Ancillary bytes remain preserved in the raw
original and are hashed in the receipt; they are not copied into canonical WAV.

Before publishing `canonical.wav` and `recovery.json`, the command verifies:

- Original physical PCM bytes equal lenient FFmpeg PCM16 decode, byte-for-byte.
- Canonical bounded WAV contains exactly those PCM bytes/frames and format.
- Strict FFmpeg decode of the canonical copy equals the same bytes, with success.
- Original hash remains unchanged. Raw strict exit and decoder version are recorded.

Receipt verification recomputes these checks; it does not trust a handwritten
success claim. A tool/version change can require fresh explicit verification.
The synthetic short-packet sentinel case fails strict decode on the tested
FFmpeg build whereas the full-packet control succeeds; the recovery does not
assume packet modulo or an exit code is proof of corruption.

**Provider completeness stays unknown.** A sentinel container cut at a complete
frame is indistinguishable from an intended EOF using these bytes alone. A
successful rewrap only proves equality of physically available PCM. It cannot
prove upstream transport completeness, source-text coverage, intelligibility or
artistic fit. Known incomplete or unresolved dispatches stay held under their
original evidence; this receipt cannot resolve or relabel them. Actual
provider/dispatch receipts, content checks and genuine full
hearing remain separate. Never manufacture a completed dispatch or approval.

## Existing prescreen integration

Keep raw and canonical files below the private manifest root. Use canonical.wav
as review_audio and optionally add `container_recovery: {path,sha256}` pointing
to the exact recovery.json. Raw/review refs remain unchanged in shape. Run the
ordinary `audition_prescreen.py --manifest ...` command.

Without this explicit verified receipt, #40 behavior remains unchanged. With it,
prescreen can clear only raw strict container decode hold when raw strict decode
failed and canonical measurement succeeds. Raw integrity diagnostics remain in
measurements and a completeness-unknown context flag is mandatory. Clipping,
silence and all other technical holds remain. At best the result is
technical_pass_requires_hearing, artistic_status=not_assessed. Invalid/tampered
receipts or files fail closed; the prescreen itself performs no recovery.

Dot private replay: record original hashes and real existing dispatch provenance;
run explicit recovery separately for each held asset. Check physical PCM SHA,
frames, canonical strict success and the unknown-completeness warning. Re-run
prescreen with/without the receipt to compare only the container hold. Preserve
old hearing/admission records; new derivative hashes require exact provenance
and genuine applicable content/hearing/native review. If a 16 kHz listening copy
is needed, use the existing explicit extraction chain with its own hash evidence;
this receipt directly covers only the canonical same-format PCM copy. No native
take, external admission, casting selection, Bible lock or formal render is
automatically granted. Dot independently evaluates both actual assets.
