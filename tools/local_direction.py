"""Window-scoped performance advice for the approved director workflow."""
from dialogue_particles import QUOTES


APPROVED_CUES = {
    "hold_back": "Keep the surface conversational. Let the strain register only in the last stressed word.",
    "build_pressure": "Start restrained. Shorten the gaps and build pressure through the exchange.",
    "break_composure": "Hold the opening steady, then let one phrase break the rhythm. Avoid a sustained shout.",
    "quiet_response": "Let the previous line land. Answer in a quieter register with deliberate spacing.",
    "measured_pace": "Keep an even, measured pace.",
    "quicker_phrasing": "Move through these phrases a little faster.",
    "brief_pause": "Leave a brief pause at a natural phrase boundary.",
    "gentle_emphasis": "Give the stressed words a little more weight.",
    "light_breath": "Keep breaths light between phrases.",
    "clear_articulation": "Give each word a clear onset.",
}


def approved_direction(guidance, chapter_id, start, end):
    """Project only stock, line-scoped cues out of the approved review."""
    visible = {(row["start_line"], row["end_line"], row["cue"]) for row in guidance
               if row["chapter_id"] == chapter_id and start <= row["start_line"] <= row["end_line"] <= end}
    return [{"kind": "director_performance", "start_line": lo, "end_line": hi, "cue": APPROVED_CUES[cue]}
            for lo, hi, cue in sorted(visible)]


def pacing(beats):
    """Anchor advice only to visible beats, keeping overlapping evidence together."""
    spans = []
    for beat in sorted(beats, key=lambda b: (b["start_line"], b["end_line"])):
        start, end, tension = beat["start_line"], beat["end_line"], beat["tension"]
        if spans and start <= spans[-1][1]:
            previous = spans.pop()
            start, end, tension = previous[0], max(end, previous[1]), max(tension, previous[2])
        spans.append((start, end, tension))
    if not spans:
        return None
    # A separate high point and recovery can both fall inside a single chunk.
    peak = max(range(len(spans)), key=lambda i: spans[i][2])
    first, last, high = spans[0], spans[-1], spans[peak]
    if first[2] < high[2]:
        cue = "Build toward the stressed words here. Keep the lead-in restrained."
    elif high[2] >= 4:
        cue = "Focus the pressure on the decisive phrase. Leave room for the response."
    elif high[2] <= 2:
        cue = "Keep the pace spacious. Let small changes in intent carry the scene."
    else:
        cue = "Keep a conversational pulse. Mark shifts of intent with phrasing."
    advice = {"start_line": high[0], "end_line": high[1], "cue": cue}
    if last[2] < high[2]:
        advice["release_at"] = last[0]
    return advice


def local_direction(beats, states, source, start, end, *, particles, s3):
    """Use already filtered evidence only. The director's book arc stays private."""
    direction = {"kind": "local_direction", "start_line": start, "end_line": end}
    rhythm = pacing(beats)
    if rhythm:
        direction["pacing"] = rhythm
    if states:
        direction["continuity"] = "Carry each cited state into the opening until SOURCE changes it."
    if particles and QUOTES.search(source):
        direction["dialogue"] = (
            "Keep urgent warnings direct. Consider a final particle only if familiarity supports it. "
            "Reserve fillers for audible hesitation."
        )
    if not rhythm and not states and "dialogue" not in direction:
        return None
    if s3:
        direction["delivery"] = "Use the speaker's allowed delivery only at a supported change. Otherwise omit it."
    return direction
