"""Window-scoped performance advice for the approved director workflow."""
from dialogue_particles import QUOTES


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
