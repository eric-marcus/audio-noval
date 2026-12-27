"""Read-only production diagnostics for the human-listening evidence.

The actual compilation and budget binding remain authoritative; diagnostics
do not change a plan, a voice, a request, an approval or a cache key.
"""
import re
import wave

from fish_audiobook import base_language
import s3_free


def stacked_hesitation(segment):
    """Detect a newly inserted hesitation adjacent to a source hesitation.

    Original dialogue (including intentionally repeated hesitation) is never
    edited by this rule. Other particle/source validation remains separate.
    """
    particle = segment.get("particle") or {}
    original, spoken = particle.get("original"), segment.get("text")
    if not isinstance(original, str) or not isinstance(spoken, str):
        return False
    size = len(spoken) - len(original)
    if size not in (1, 2):
        return False
    gap = r"[\s，,、；;：:…—]*"
    boundary = r"(?:^|[\s，,、；;：:…—。！？!?])"
    for i, char in enumerate(spoken):
        if char not in "嗯呃哦" or (size == 2 and spoken[i:i+2] != char + "，"):
            continue
        if spoken[:i] + spoken[i+size:] != original:
            continue
        before, after = original[:i], original[i:]
        if (re.search(boundary + r"[嗯呃哦]" + gap + r"$", before)
                or re.match(gap + r"[嗯呃哦](?:$|[\s，,、；;：:…—。！？!?])", after)):
            return True
    return False


def validate_generated_particles(project, segments):
    """Automatic generation/worker only; approved manual import is unchanged."""
    if not project.data.get("dialogue_particles") or base_language(project.data["language"]) != "zh":
        return
    render = project.data.get("render", {})
    if render.get("provider", "fish") != "fish" or render.get("model", s3_free.MODEL) != s3_free.MODEL:
        return
    config = render.get("config")
    if not config:
        return
    from fish_audiobook import load_config
    from pipeline_contract import local_path
    if load_config(local_path(project.root, config))[0]["compile"].get("profile") != s3_free.MODEL:
        return
    for segment in segments:
        if stacked_hesitation(segment):
            raise ValueError("new generated particle creates stacked hesitation; retain source wording or choose a different authorized edit")


def alignment(project, plan, config, model):
    """Report where intentional delivery has voice-specific evidence.

    An unverified cue may be a deliberate historical/manual choice. Surface
    it for existing review rather than rejecting or silently removing it.
    """
    if (project.data.get("render", {}).get("provider", "fish") != "fish"
            or config["compile"].get("profile") != s3_free.MODEL
            or model != s3_free.MODEL or base_language(plan["language"]) != "zh"):
        return None
    from s3_free_benchmark import verified

    plain = controlled = particles = 0
    by_control, by_speaker, review, unavailable, stacked = {}, {}, [], [], []
    for scene in plan["scenes"]:
        for index, segment in enumerate(scene["segments"], 1):
            cue = segment.get("delivery") or {}
            at = f"{scene['id']}#{index}"
            particles += int(bool(segment.get("particle")))
            if stacked_hesitation(segment):
                stacked.append(at)
            if not cue and not segment.get("direction"):
                plain += 1
                continue
            controlled += 1
            speaker = segment["speaker"]
            if speaker not in by_speaker:
                try:
                    by_speaker[speaker] = set(verified(project, speaker))
                except (ValueError, OSError, KeyError, TypeError, wave.Error, EOFError):
                    # Import/review compatibility: mark evidence unavailable,
                    # never equate corrupt/missing evidence with approval.
                    by_speaker[speaker] = set()
                    unavailable.append(speaker)
            control = cue.get("action", cue.get("effect", "legacy-direction"))
            by_control[control] = by_control.get(control, 0) + 1
            exact = set(cue) in ({"action"}, {"focus", "effect"})
            if not exact or control not in by_speaker[speaker]:
                review.append({"at": at, "speaker": speaker, "control": control})
    return {"scope": "advisory_only", "plain_segments": plain,
            "controlled_segments": controlled, "particle_edits": particles,
            "controls": by_control, "unverified_manual_cues": review,
            "evidence_unavailable_speakers": unavailable, "stacked_particle_review": stacked,
            "particle_policy": "opt_in" if project.data.get("dialogue_particles") else "off"}
