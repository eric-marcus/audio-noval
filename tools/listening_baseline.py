"""Human listening evidence translated into conservative production guidance.

The three rounds establish preferences and risks, not a new model/voice
authorization or a claim about unseen book audio. Hot-path guidance contains no
archive IO, experimental script text, private ballot notes or provider requests.
Use report() to verify the pinned listening archive and replay the evidence offline.
"""
from collections import Counter
from copy import deepcopy
import hashlib
import json
from pathlib import Path
import wave


ARCHIVE = Path(__file__).resolve().parents[1] / "examples/listening/round3"
MANIFEST_SHA256 = "a377fc5d7daa987d825e19a9fd4cc035af0e9fb4fe6d5908035aee3683d23f65"
PROTOCOL_SHA256 = "1056ca2712755fff56be0fff916600d76a752ef23380a3229440f58deacc2be6"
DOCUMENTED_ROUNDS = (
    {
        "round": 1, "kind": "delivery_controls", "source_kind": "documented_aggregate",
        "source": "docs/LISTENING_REVIEW.md", "protocol_prefix": "96feadb28461",
        "recordings": 100, "votes": {"controlled": 61, "plain": 3, "tie": 30, "uncertain": 2},
        "tested_usable": ["fast", "soft", "warn", "urgent"],
        "documented_held": ["slow", "recover", "long-break"],
        "scope": "Original tested project conditions only; raw R1 ballot/cache not in this archive.",
    },
    {
        "round": 2, "kind": "dialogue_particles", "source_kind": "documented_aggregate",
        "source": "docs/LISTENING_REVIEW.md", "protocol_prefix": "59bfdd065860",
        "recordings": 12, "reused_round1_recordings": 4, "votes": {"edited": 8},
        "unresolved_ratings": 2,
        "scope": "Edited variants preferred in this sample; two ratings need checking. Production text edits remain opt-in.",
    },
)


# These editorial lessons are translations of the documented aggregate results,
# five direct local candidates and retained disagreement in ROUND3_RESULTS.md,
# rather than instructions copied out of the raw human notes.
def director_guidance():
    """Provider-agnostic scene guidance for the director, not synthesizer syntax."""
    return (
        "Human listening baseline (scene-fit advice): prefer restrained natural delivery. "
        "Find the exact line and immediate audience for real time pressure, decisive safety warnings "
        "and relational warmth; use a brief change against an ordinary setup and coherent response. "
        "Comfort needs steady reassurance, not weakness; bad news needs an appropriate neutral/serious finish, "
        "not a cheerful lift or stacked hesitation. Do not manufacture emotion from later events, add dialogue, "
        "or prescribe provider controls; specify only an audible current-line intention."
    )


def writer_guidance(allowed, *, particles):
    """Only discuss cue kinds permitted by the existing per-speaker evidence gate.

    The caller's exact speaker allowlist is authoritative. This is a compact
    selection policy, never a second allowlist, approval or rewriting pass.
    """
    all_actions = {x for controls in allowed.values() for x in controls.get("action", ())}
    all_effects = {x for controls in allowed.values() for x in controls.get("effect", ())}
    sentences = [
        "Human listening baseline: ordinary lines use plain delivery; one meaningful cue only.",
        "Follow current-line intent and this speaker's verified allowlist; never generalize a cue to other speakers.",
    ]
    hints = []
    if "fast" in all_effects:
        hints.append("fast for a brief pressured phrase")
    if "urgent" in all_actions:
        hints.append("urgent for genuine time-critical questioning")
    if "warn" in all_actions:
        hints.append("warn for decisive danger, keep wording concise")
    if "soft" in all_effects:
        hints.append("soft only for supported intimacy or restraint, not automatic")
    if hints:
        sentences.append("When the active speaker permits it, consider " + "; ".join(hints) + ".")
    sentences.append("For comfort prefer steady reassurance; for bad news avoid cheerful lifts and forced hesitation. "
                     "These are local listening lessons, not a universal prescription.")
    if particles:
        sentences.append("Authorized dialogue particles only: rare, character-specific edits; "
                         "嘛 may fit a genuinely warm familiar request, not every request. "
                         "Do not stack fillers, weaken a danger alert, or insert a cheerful ending into distress.")
    else:
        sentences.append("No particle edits: keep dialogue verbatim.")
    return " ".join(sentences) + "\n"


def review_guidance(*, comparison=True):
    """Symmetric A/B or single-render rubric; no outcome is presumed."""
    opening = ("On both versions, check source accuracy and naturalness before preference. "
               if comparison else "For this recording, check spoken-script accuracy and naturalness. ")
    return (
        opening +
        "Judge the intended scene: pressure should be clear without rushed/dropped words; "
        "warnings decisive; reassurance steady rather than weak; bad news not cheerfully lifted; "
        "warmth not complaint. Check ordinary setup, precise turn and natural response across boundaries. "
        "Do not reward more controls or added words. Preserve mixed or uncertain judgments; "
        "flag excess fillers, misleading endings and loss of voice identity. Record exact heard evidence."
    )


def _hash(data):
    return hashlib.sha256(data).hexdigest()


def _require(condition, detail):
    if not condition:
        raise ValueError(f"listening baseline: {detail}")


def _archive_data(archive):
    """Load an immutable reference archive. Refuse modified files or aliases."""
    archive = Path(archive)
    manifest_bytes = (archive / "manifest.json").read_bytes()
    _require(_hash(manifest_bytes) == MANIFEST_SHA256, "manifest SHA mismatch")
    manifest = json.loads(manifest_bytes)
    docs = {}
    for filename, expected_sha in manifest["files"].items():
        _require(Path(filename).name == filename, "unexpected file path")
        raw = (archive / filename).read_bytes()
        _require(_hash(raw) == expected_sha, f"{filename} SHA mismatch")
        docs[filename] = json.loads(raw)
    return manifest, docs


def _matrix(archive, manifest, protocol):
    """Validate all 48 real recordings and relate copies to voted source SHAs."""
    from itertools import product

    matrix, pcm_seen, source_seen = {}, set(), set()
    expected = list(product(range(6), (1, 2), "ABCD"))
    _require(len(manifest["audio"]) == len(protocol["rows"]) == len(expected), "expected 48 recordings")
    for identity, ref, row in zip(expected, manifest["audio"], protocol["rows"]):
        _require((ref["line"], ref["take"], ref["arm"]) == identity
                 and all(ref[k] == row[k] for k in ("line", "take", "arm", "scene", "text", "control")),
                 "archived recording does not match protocol")
        source = ref["source_wav_sha256"]
        _require(source not in source_seen and ref["path"] == f"audio/{source}.wav",
                 "duplicate source WAV or invalid audio path")
        source_seen.add(source)
        path = archive / ref["path"]
        _require(_hash(path.read_bytes()) == ref["wav_sha256"], "WAV SHA mismatch")
        with wave.open(str(path), "rb") as audio:
            _require((audio.getframerate(), audio.getnchannels(), audio.getsampwidth() * 8, audio.getnframes())
                     == (manifest["sample_rate_hz"], manifest["channels"], manifest["bits_per_sample"], ref["frames"]),
                     "WAV format or frame count mismatch")
            pcm = audio.readframes(audio.getnframes())
            _require(len(pcm) == ref["frames"] * audio.getnchannels() * audio.getsampwidth(),
                     "incomplete PCM")
        fingerprint = _hash(pcm)
        _require(fingerprint == ref["pcm_sha256"] and fingerprint not in pcm_seen, "PCM SHA mismatch or duplicate")
        pcm_seen.add(fingerprint)
        matrix.setdefault(identity[:2], {})[identity[-1]] = {**ref, "audio": {"sha256": source}}
    return matrix


def report(*, archive=ARCHIVE):
    """Replay immutable human judgments offline; return scope and provenance.

    Original relative preferences and meaning/accuracy are never replaced.
    Targeted relistening may replace only nature/fit for those exact recordings.
    Replaying all 48 votes through the original scorer checks the derived five
    local candidates instead of treating an editorial summary as a universal rule.
    """
    from benchmark_factorial_review import _conflicts, _schedule, _score, _validate
    from execution_control import digest

    archive = Path(archive)
    manifest, docs = _archive_data(archive)
    protocol = docs["protocol.json"]
    batch = digest(protocol)
    _require(batch == PROTOCOL_SHA256 == manifest["protocol_sha256"], "protocol SHA mismatch")
    matrix = _matrix(archive, manifest, protocol)
    pairs, key = _schedule(batch, matrix)
    _require(pairs == docs["blind-pairs.json"]["pairs"], "blind pair mapping mismatch")
    ballot = docs["review-imported.json"]
    _require(ballot == docs["review-1056ca271275.json"] and not ballot["extra"],
             "imported and original ballots differ or unsupported extra comparison")
    _validate(ballot, batch, pairs)
    initial_conflicts = list(_conflicts(ballot))
    initial_conflict_hashes = {r["audio_sha256"] for r in initial_conflicts}
    base_scores, base_details = _score(ballot, key, matrix, initial_conflict_hashes)
    initial = docs["initial-scores.json"]
    _require(base_scores == initial["scores"] and base_details == initial["details"]
             and initial_conflicts == docs["initial-conflicts.json"]["pending"],
             "original evidence score mismatch")

    relisten = docs["round3-targeted-relisten.json"]
    mapping = docs["relisten-mapping.json"]
    adjudication = docs["relisten-adjudication.json"]
    for data in (relisten, mapping, adjudication):
        _require(data["protocol_sha256"] == batch
                 and data["ballot_sha256"] == manifest["files"]["review-imported.json"],
                 "relisten protocol or original ballot SHA mismatch")
    _require(relisten["mapping_sha256"] == adjudication["mapping_sha256"] == manifest["files"]["relisten-mapping.json"]
             and adjudication["source_sha256"] == manifest["files"]["round3-targeted-relisten.json"],
             "relisten source or mapping SHA mismatch")
    observed = {r["sample"]: r for r in relisten["pairs"]}
    previous = {r["pair"]: r for r in ballot["pairs"]}
    corrections = {}
    counts = {"fit": Counter(), "natural": Counter()}
    _require(len(observed) == len(mapping["pairs"]) == len(adjudication["pairs"]) == 6,
             "expected six distinct targeted relisten pairs")
    for binding, result in zip(mapping["pairs"], adjudication["pairs"]):
        _require(all(binding[k] == result[k] for k in ("sample", "line", "edge", "take", "scene", "original_pair")),
                 "relisten adjudication mapping differs")
        original = previous[binding["original_pair"]]
        line, edge, arms = key[binding["original_pair"]]
        _require((line, edge, original["take"]) == (binding["line"], binding["edge"], binding["take"]),
                 "relisten pair does not match original comparison")
        for slot, ref in binding["slots"].items():
            arm, side, audio = ref["arm"], ref["original_side"], ref["audio_sha256"]
            _require(arms[side] == arm and original[side] == audio, "relisten side mismatch")
            judgment = observed[binding["sample"]]["ratings"][slot]
            _require(result["ratings"][arm] == {"audio_sha256": audio, **judgment},
                     "relisten judgment changed")
            correction = {name: judgment[name] for name in ("natural", "fit")}
            _require(audio not in corrections or corrections[audio] == correction, "conflicting relisten correction")
            corrections[audio] = correction
            for name, value in correction.items():
                counts[name][value] += 1
    _require({k: dict(v) for k, v in counts.items()} == adjudication["counts"], "relisten count mismatch")
    revised = deepcopy(ballot)
    for item in revised["pairs"]:
        for side in ("left", "right"):
            item["ratings"][side].update(corrections.get(item[side], {}))
    remaining = initial_conflict_hashes - corrections.keys()
    _require(remaining == {row["audio_sha256"] for row in adjudication["remaining_conflicts"]},
             "remaining conflicts differ from adjudication")
    scores, details = _score(revised, key, matrix, remaining)
    _require(scores == adjudication["scores"], "replayed candidate score mismatch")
    candidates = [{"line": row["line"], "edge": row["edge"], "version": row["candidate"], "scene": row["scene"]}
                  for row in details if row["candidate"]]
    _require({(r["line"], r["edge"], r["version"], r["scene"]) for r in candidates}
             == {(r["line"], r["edge"], r["version"], r["scene"]) for r in adjudication["candidates"]},
             "five local candidates differ from adjudication")
    remaining_comparisons = sum(bool(row["director_review"]) for row in details)
    _require(remaining_comparisons == adjudication["remaining_line_comparisons"],
             "remaining comparison count mismatch")

    return {
        "version": 1,
        "advisory_only": True,
        "rounds": [*deepcopy(DOCUMENTED_ROUNDS), {
            "round": 3, "kind": "dialogue_factorial", "source_kind": "verified_archive",
            "source": "examples/listening/round3/manifest.json",
            "manifest_sha256": MANIFEST_SHA256, "protocol_sha256": PROTOCOL_SHA256,
            "model": protocol["profile"]["model"], "voice": protocol["profile"]["voice"],
            "language": protocol["profile"]["language"], "recordings": len(manifest["audio"]),
            "votes": len(ballot["pairs"]), "relisten_pairs": len(relisten["pairs"]),
            "initial_conflicts": len(initial_conflicts), "remaining_conflicts": len(remaining),
            "remaining_comparisons": remaining_comparisons,
            "initial_candidates": sum(bool(r["candidate"]) for r in base_details),
            "scores": scores, "candidates": candidates,
            "scope": "Only exact original scene, voice, takes and direct edge; A/D untested; no overall winner.",
        }],
        "limits": [
            "Guidance is qualitative, not a new control permission, cast decision, or text-edit authorization.",
            "Unknown voice or unsupported control falls back to plain delivery.",
            "Review, render budget and source fidelity gates remain required.",
            "Whole-chapter quality and generalization to other voices are not established.",
        ],
    }
