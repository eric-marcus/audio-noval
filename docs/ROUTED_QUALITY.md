# Chapter quality workflow

Install one trusted configuration outside the book and point
`AUDIOBOOK_QUALITY_FILE` at its absolute path. Both `run-chapter` and
`auto-produce` then use this workflow on every new production batch.
No separate machine-qc invocation is required. Without that installation
setting the original v3 contracts remain available. Unset the variable
when resuming an unchanged legacy contract. Do not edit an approved contract.
Keep the selected settings, workers and local assets unchanged through resume.

Example for a Mandarin project (paths are installation-specific):

```json
{
  "version": 1,
  "tinyasr": {"binary": "/opt/qc/runner", "model": "/opt/qc/zh.tzf.gz", "vad": "/opt/qc/silero_vad.onnx.gz"},
  "daily": {"transport":"dots","provider":"dots","model":"dots3-note-prev","audio_artistic":true},
  "expedited": {"transport":"worker","provider":"astra","model":"gpt-6.3-astra","executable":"/opt/qc/authorized-listener","audio_artistic":true},
  "critical_speakers": [],
  "critical_scenes": {},
  "max_scene_seconds": 60
}
```

L1 measures the actual mix. L2 defaults to the local Mandarin runner below.
Explicit `--asr-command` can select the fingerprinted Whisper adapter where
appropriate. L2 discrepancies are evidence for review, never automatic synthesis
instructions. A missing transcript or broken mix blocks remote screening.

L3 uses two replaceable listening roles. Select audio-capable artistic evaluators
that have actually been tested. The capability declaration identifies operator
authorization and cannot prove listening quality. Either role accepts either
transport. Use distinct provider/model bindings. Dots accepts its verified response
alias. For other models supply a trusted executable that performs one authorized
request, without retries, other providers, public uploads or private logging.
The executable receives one JSON object on stdin with role, provider and request.
The request has model and messages with text and private WAV data URL.
It returns JSON on stdout with integer status (actual HTTP code) and response
(the provider envelope with exact model and a single stopped message). The message
content must encode JSON with verdict (clear, concern, major, uncertain), anchor
(a literal script fragment), and delivery (audible evidence). Transport ambiguity
or missing terminal receipt must exit nonzero. No hosted worker or account access
is provisioned by this repository. Protect worker credentials at installation.

Ordinary scenes get Daily only. Climax, nominated scenes (critical_scenes maps
chapter IDs to scene ID lists), first appearance in the chapter of a listed
critical speaker, presentation changes within a chapter, or concurrent ASR
and pacing/level anomalies go directly to Expedited. Daily major or uncertain
escalates once with the same complete audio and independent prompt. Existing
major findings and local evidence remain open even if the second observation
is clear. Other concerns remain reviewable. Never treat model time claims as
measured evidence. Above the configured duration limit (1–600 seconds), a scene
holds intact. Select a supported cap before approving the batch.

```sh
python tools/audiobook.py run-chapter --project project.json --chapter CHAPTER --action prepare --max-syntheses N --max-model-calls CALLS --listening-seconds SECONDS
python tools/audiobook.py run-chapter --project project.json --task-id SHA --action resume --approved-batch-sha256 SHA
python tools/audiobook.py run-chapter --project project.json --task-id SHA
```

Use the reviewed task_id from prepare. For direct auto-produce, preview with
the same ceilings and explicit --max-redos, then repeat with its approved batch
SHA. Both roles consume the same cumulative call and audio seconds budgets.
The legacy ledger column gemini_seconds stores the shared listening seconds.
Each provider needs its own fresh zero-price authorization and quota check.
The optional legacy alternate-take workflow remains separate.
The chapter evidence file contains tiers.listening.coverage and per-role
receipts. For a pause inspect progress.json chapters[chapter].last_error.
Resume the same batch after verified reconciliation. Successful scene responses
are cached by request and checked against the ledger and role binding.
A transport error never selects another model. No machine outcome grants
production listening approval. The existing named full-listening and delivery
requirements remain in force.

## Standalone scene screening on an existing render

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
