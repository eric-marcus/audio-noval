# Render seam smoothing

New chapter mixes use a 2 ms half-cosine fade on each exposed speech
edge with a discontinuity. This is a mix operation after trim, speaker gain
and concatenation, before loudness measurement, master gain and MP3 encoding.
It adds no overlap, padding or trimming. The chapter opening and ending are
untouched. Each existing gap keeps its own frames.

Use the usual `audiobook.py render` preview and approval workflow.
To override, set `{"assembly":{"seam_fade_ms":1.5}}` in the render configuration.
The range is 0–5 ms. Zero disables smoothing. Changing assembly settings
on an accepted mix requires the existing explicit `--global-remix` workflow.
A local revision inherits its baseline duration, including 0 for older manifests
without a seam recipe. Use a global remix to adopt the new default on those.
No previously accepted audio is rewritten.

The manifest records the curve, rate, milliseconds and each applied start frame,
frame count and direction under `seam_fade`. Offsets are zero-based on the
joined PCM timeline. Only the temporary mono PCM16 mix is edited. Frame counts
come from the actual input WAVs, so display rounding does not accumulate.
The first edge sample next to the cut is zero and gain reaches unity at the
inner end of the window. Windows cannot extend beyond half a clip. Jumps of
32 PCM16 units or less (about −60 dBFS) are left alone. At a direct cut without
a gap, the jump must also exceed twice the larger adjacent single-sample slope.
These conservative heuristics can miss clicks during high-frequency material.
An abrupt consonant within the window can be attenuated. They do not restore
speech already lost to clipping or trimming.

## Offline reproduction

From the repository root with FFmpeg, ffprobe and the project interpreter:

```sh
PYTHONPATH=tools:tests python -m unittest test_seam_fade test_performance_boundaries
```

The render fixture replaces synthesis with three one-second 16 kHz PCM16 test
tones (220.5 Hz cosine, amplitude 6000) and two 125 ms silent gaps. It compares
disabled and default processing through the CLI, measuring adjacent samples on
both sides of each gap. Observed locally:

| Measurement | Disabled | Default |
|---|---:|---:|
| Master frames | 52,000 | 52,000 |
| Maximum master step (fraction of full scale) | 0.260436 | 0 |
| Maximum decoded MP3 step | 0.224711 | 0.000015 |
| Final integrated LUFS | −16.45 | −16.46 |
| Final true peak dBTP | −11.07 | −11.55 |

The default run reused all three raw takes, left the scene files unchanged,
and repeated with the same master hash. Redoing just the middle run preserved
the other two master regions. Direct-cut controls check unchanged samples outside
the two 32-frame ramps, quiet joins and a continuing slope. Encoder versions
can affect these numbers. The measurements do not establish speech quality.
On the first authorized real replay, compare the same retained takes with and
without fades at matched loudness, including exposed initial and final consonants,
breaths, rapid direct exchanges and deliberate pauses. Check the decoded export
as well as the master. Existing listening and delivery rules still apply.
