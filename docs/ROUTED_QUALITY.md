# Scene screening on an existing render

Opt in on standalone `machine-qc`. Existing batch contracts, Whisper, Gemini, casting,
human full listening and delivery are unchanged. This command cannot synthesize,
approve or deliver. Use the exact active manifest v3 render and its final mix SHA.
The Dots option authorizes sending private scene WAV and scene text/performance to
the specified service. Omit it for local-only checks. Never put credentials in argv.

## Local runner

Install a trusted local TinyASR executable adapter outside the repository. The
following is the **Audio Noval bridge contract**, not an upstream CLI claim.
Use the tested dkaraush/tinyasr revision 82df8aaa266baacd80f54f80459028dd24e55b31
and verify local compressed assets before use:

- zh.tzf.gz SHA256 533cd1ccf30fc6f4e0308dfa81f80f0323bacc51a927c1850a24e7a8e176bb59
- silero_vad.onnx.gz SHA256 4f4fd094f7d05a852d037c5c190c91fd2c0b87047f4f788da63ad7322e7fbc13

The runner accepts `--model PATH --vad PATH --language zh --beam 4 --threads 2 --full-context`.
Read 16 kHz mono little-endian float32 samples on stdin, process the whole file
including final flush, emit one JSON object with string field `text`, exit nonzero
on any failure. Bind the actual executable and assets, including native libraries
in a self-contained build. Python fingerprints binary, adapter, model and VAD,
discards confidence and uses the existing per-run alignment and cache.
A runner with a different interface needs a local binding. An existing WAV-to-JSON
command can also use the generic ASR argv directly without adapter caching.
Use Whisper only on demand for disputed runs. Neither transcript establishes pronunciation.

## One bounded pass

Use DOTS_API_KEY in the environment and existing fresh AUDIOBOOK_QUOTA_FILE and
AUDIOBOOK_PROVIDER_FILE readings. The latter needs provider `dots` with authorized
true and a verified zero max_request_microusd. Stop if free access changes.
Use an operator-controlled invocation, serialize within the account and respect
provider request/token limits across projects. No automatic fallback.

```sh
python tools/audiobook.py machine-qc --project project.json --chapter CHAPTER --run-dir RELATIVE_RENDER_DIR \
  --asr-command '["/absolute/python","/absolute/tools/local_asr.py","--engine","tinyasr","--binary","/local/runner","--model","/local/zh.tzf.gz","--vad","/local/silero_vad.onnx.gz","--language","zh","{audio}"]' \
  --dots-review '{"audio_sha256":"REPLACE_WITH_MIX_SHA","seconds":60,"critical_scenes":[],"material_runs":[]}'
```

Seconds cap new uploads per invocation. Supply plan scene IDs for critical narrative
or principal performances and run IDs for known significant problems or unresolved
contradictions that affect acceptance. The explicit lists are the operator's risk
assessment. Do not assume an empty list detects breath/restart problems.
Inspect `artifacts.machine_review` → `tiers.dots` and the original local evidence.

- L1 failures or incomplete L2 block upload. ASR differences are advisory in
  this path, even with high reported confidence. No automatic redo.
- Complete scenes up to 60 seconds receive one Dots screening each within budget.
  Longer ordinary scenes hold for context planning. No partial pass.
- Routine clear observations need no duplicate model review. Concerns, uncertainty
  and local flags require evidence verification. A reported major defect,
  climax, critical scene or material run routes the complete scene to
  `astra_queue`. Forward only necessary context under separate authorization.
  After local triage add unresolved consequential run IDs to material_runs and
  rerun with zero seconds to reuse unchanged cached observations. No Astra dispatch.
- Only native timeline bounds locate scenes. Treat all model prose and anchors as
  unverified evidence, including any times. A missing script anchor or unexpected
  field prevents routine clearance. Independent listening still owns artistic
  acceptance. A screen cannot close an existing finding.
- Transport holds pause fresh uploads. A repeated exact request reuses ledger-bound
  evidence or reports the pending event. Inspect before retrying. Use
  `python tools/execution_control.py --project project.json --event ID --receipt REF --status retry`
  only after verified terminal failure and authorization, observing cooldown.
  Never retry an unresolved send or route around denial. Reconcile externally first.
  A missing or changed successful cache holds. Keep reports and ledger private.

Offline check with `PYTHONPATH=tools:tests python -m unittest test_routed_quality`.
Before rollout verify the actual native runner ABI, exact transcription on known
controls, service wire compatibility, false negatives and queue volume on retained
material. Synthetic fixtures cannot measure artistic quality or speedup.
