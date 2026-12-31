# Offline technical audition prescreen

Run before dispatching expensive hearing on retained stock/original audition
assets. This wrapper reuses `audio_measurements.measure`; it never imports a
provider client, synthesizes, hears, recovers, normalizes or approves anything.
Existing final-mix QC and native casting review/receipt gates are unchanged.

Create a private manifest beside the retained asset directory:

```json
{"version":"audition-technical/1","assets":[{"id":"candidate-1","raw":{"path":"clips/original.wav","sha256":"ACTUAL_RAW_SHA256"},"review_audio":{"path":"clips/listening.wav","sha256":"ACTUAL_LISTENING_SHA256"}}]}
```

Paths are relative to the manifest directory and cannot escape it. Use actual
SHA256 values. When no derivative exists, use the same exact reference twice.
Keep original request/provider/reviewer receipts separately: this manifest
records the declared raw/listening relationship, not proof of its authenticity.
Never replace an original hash or listening receipt with a recovered derivative.

```bash
python tools/audition_prescreen.py --manifest /private/work/prescreen.json > /private/work/prescreen-report.json
```

The command reads at most 16 assets, each at most 64 MiB, and uses existing
FFmpeg/ffprobe locally. It decodes each distinct hash once per invocation; it
creates no persistent PCM/audio files or model requests. Use short audition
assets; decoding runtime is not a hard wall-clock bound. Reports bind the
manifest hash, raw/listening hashes, measurements and FFmpeg version. Inputs are
rehashed to detect mutation. Keep the report private with the exact assets.

Exit 1 means invalid/stale input; exit 0 means a report was produced, **including
when assets are held**. Inspect each asset's `status`, `holds`, `context_flags`
and `measurements` before scheduling hearing:

- `technical_hold`: investigate strict decode/tool failure, digital silence
  (zero peak, at least .25 seconds), or repeated full-scale samples (at least
  three .1-second windows and .1% of channel samples). These are investigation
  thresholds, not irreversible voice exclusion or proof of audible damage.
- `technical_pass_requires_hearing`: no selected technical hold. Genuine
  independent artistic hearing remains required, including an otherwise clean
  clip previously rejected on artistic grounds. No score or approval is emitted.
- Context flags: isolated full-scale samples, >=3-second pauses, >=50% silence,
  near-total below-threshold signal with nonzero peak, extreme measured loudness
  (<-35 or >-8 LUFS), and >0 dBTP true peak. Review in context; never automatically
  exclude natural breathing, pitch, personality, age or performance.

If raw strict decode fails but the existing listening copy passes, retain the
raw integrity hold and both hashes. Diagnose the container/tool issue; this is
not evidence that the audible signal is damaged. Any deliberate recovery must
create a separately reviewed derivative with explicit provenance, followed by
fresh prescreen; this command does not perform or authorize recovery.

Dot replay: run on the retained small matched set and synthetic controls, record
wall time and technical statuses before any hearing calls. Check false holds
against actual container diagnosis and genuine independent listening, retaining
artistically rejected technical-pass controls. Schedule necessary independent
hearing explicitly; preserve existing unknown dispatches, metering, cached
reviews, native take/admission and approval gates. Record actual calls deferred,
resumed and completed; do not infer savings from metric runtime or a held asset.
This is an explicit pre-hearing operating step, not an automatic change to native
provider queues or historical approval validity. No measured production saving
or calibration on private clips has been established by DEV.

For the narrowly observed open-ended PCM WAV case, see
[explicit lossless container recovery](STREAM_WAV_RECOVERY.md). An optional
`container_recovery` receipt reference can resolve the raw container-only hold
when its full mechanical proof is reverified against exact raw/canonical files.
Raw integrity diagnostics and provider-completeness-unknown warning remain;
other technical holds and genuine independent hearing are unaffected. Ordinary
files or manifests without that explicit proof retain the behavior above.
