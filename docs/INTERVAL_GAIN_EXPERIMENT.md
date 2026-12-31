# Reviewer-localized gain experiment (default off)

`tools/interval_gain.py` is a standalone offline experiment. It is not imported
by rendering, audition, admission, L1–L3 or delivery. It requires `--experimental`
and writes only a new directory. It detects no breaths, authorizes no workflow
and does not change S3 requests, native originals, take caches, Bible locks or
existing reviews. Do not feed its derivative back as the original audition.

## What current controls do

`tools/s3_free.py` fixes S3 Pro Free WAV/44100/balanced/normalize=true. There is
no supported breath suppression parameter. `delivery.action` creates a delivery
cue; `focus/effect` creates a supported local tag. Neither is a reliable waveform
breath attenuator. In particular `recover` means “release a breath, regain
composure”; it is not a breath-removal control. `soft` is not established as a
breath remedy. `docs/RENDER_CONTRACT.md` keeps ordinary narration plain, control
use sparse and dependent on the current voice's capability evidence. Keep
natural phrase continuity, avoid unjustified repeated emphasis/restarts, and
preserve meaningful breaths as writer/director guidance; this is not proof of a
provider-supported acoustic fix. Do not inject new free-form tags, change source
punctuation/words or override fixed provider normalization to simulate one.

A preference between an original and a gain-attenuated **same waveform** is a
postprocessing preference, not prompt/model/voice causality evidence. One short
comparison establishes neither consonant safety, role fit nor book-wide benefit.
The utility makes only its mechanical operation reproducible.

## Exact manual recipe

Use a complete strict PCM16 mono 44100 WAV, at most 120 seconds/16 MiB. Streaming
sentinels, truncation, resampling and format conversions are held. Where a
separately verified lossless container recovery is necessary, retain its raw
original and `recovery.json` chain; this utility does not perform recovery or
establish provider completeness. Use the SHA of the exact WAV actually edited.
Do not crop anew and reuse old time coordinates.

```json
{
  "schema_version": "interval-gain/1",
  "input_sha256": "SHA256_OF_EXACT_INPUT_WAV",
  "reviewer": "actual person/local hearing session that marked intervals",
  "reason": "actual reason for this bounded comparison",
  "intervals": [
    {"start_frame": 88200, "end_frame": 97020,
     "gain_db": -7, "ramp_frames": 1544,
     "reason": "actual localized distraction; verify speech boundaries"}
  ],
  "protected_ranges": [
    {"start_frame": 0, "end_frame": 88200,
     "reason": "reviewer-protected speech or intentional breath"}
  ]
}
```

Coordinates are zero-based sample frames, `[start,end)`, relative to this exact
input; 1544 frames is about 35 ms, **not** a silent assumption about earlier
experiments. Record actual integer boundaries. Intervals must be ordered,
nonoverlapping and wholly in bounds. Each end has a linear-amplitude ramp from
unity to the selected gain and back; the first/last edited sample retains unity.
Ramps must fit without overlapping. Only -12..0 dB is permitted as an engineering
bound, **not** an acoustic recommendation. Zero gain or an empty edit list is a
byte-exact no-op. Choose the smallest useful reduction by listening, not a fixed
book-wide value. At most 64 edit and 128 protected ranges keep this bounded.

Protected ranges are explicit reviewer marks, never inferred consonants or
silences. Any edit intersection holds. Low energy can be a fricative, aspiration,
quiet syllable, phrase tail or intentional dramatic breath: energy is not enough
to classify it. Missing protection cannot prove there is no speech. If the
boundary is uncertain, omit the edit and keep the original. Gain reduction
cannot repair repeated spoken words, changed articulation, overemphasis or
phrase restarts with speech content.

```bash
python tools/interval_gain.py --experimental \
  --input "$exact_wav" --recipe "$manual_recipe" --output-dir "$new_directory"
```

The directory contains `derived.wav`, a byte-exact copy of the recipe and
`provenance.json`: original/recipe/derived and PCM hashes, exact frame count,
operation and unapproved/unassessed status. Outside intervals **all bytes**
(including headers and ancillary chunks) remain identical; sample count, format
and timing remain unchanged. No trimming, global normalization, denoising,
limiting or detection occurs. Existing paths cannot be overwritten. Reviewer
names are declarations: the utility does not authenticate hearing or approval.
Keep native request/take/run/source receipts alongside this new chain; their
hashes and authority do not transfer to a different derived audio hash.

## Minimal private validation, no automatic rollout

1. Freeze original audio/request/take hashes and the owner preference receipt.
   Reproduce only the already authorized short comparison with exact markers,
   gain and ramp definition. Retain A and derived B, not just B. No re-synthesis.
2. A genuine hearer checks each edit with both neighboring voiced consonants,
   unvoiced consonants/aspiration, sibilants, quiet vowels and phrase tails in
   context. Compare complete short excerpts blind and level-matched without
   separately normalizing A and B. Explicitly record diction/phonetic damage,
   clicks/pumping, distracting intake/restarts and necessary/artistic breaths.
   The owner's breath preference is not a verdict on these unassessed dimensions.
3. Use a small authorized set from the **same accepted voice and conditions**:
   distracting intake, a speech-adjacent uncertain boundary, an intentional breath
   that must remain, and a no-op control. Keep uncertain regions unedited. Stop
   or narrow on damage; never increase attenuation to compensate for mislabeling.
   No live call or full-book batch is required by this protocol.
4. Verify input/recipe/derived SHA, exact timing and unchanged PCM outside edits.
   L1 still checks complete technical integrity/seams/levels; L2 still checks
   text/pronunciation alignment (ASR alone is not phonetic safety); L3 remains
   genuine independently authorized listening with unprimed observations and
   coverage limits. A new derived hash requires its own relevant review; the
   native casting/Bible and final plan/run/audio receipts remain mandatory.
5. Record negative findings and the bounded preference honestly. Dot decides
   artistic acceptance and any later rollout; no ordinary render or formal
   delivery path is enabled here. The tool emits no native approval/review and
   cannot promote the derivative. A production adoption/interface decision is
   separate; do not silently replace final/run assets or claim the Bible approved.

Synthetic tests prove arithmetic/immutability/protection checks only. They do
not establish that any marked real sample is actually breath or that speech,
artistic quality, narrator fit or full-book performance is preserved.
