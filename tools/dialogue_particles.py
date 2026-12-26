"""Source checks for optional, explicitly documented Chinese dialogue edits."""
from itertools import accumulate
import re

PARTICLES = "嗯呃啊哦呀啦呢吧嘛哎"
END = "。！？!?…."
PAUSE = END + "，,、；;：:—"
QUOTES = re.compile(r'“[^“”\r\n]*”|「[^「」\r\n]*」|『[^『』\r\n]*』|"[^"\r\n]*"|‘[^‘’\r\n]*’')
PROMPT = (
    "Keep dialogue verbatim, including punctuation, except for a rare character-specific particle "
    "inside dialogue with paired quotation marks on one source line. "
    f"Insert ONE of {PARTICLES} at the start or after a pause (optional following ，), "
    "or before final punctuation, OR replace sentence-final 了 with 啦. Never inside words. "
    "Only for an edit, put the spoken line in text and add particle:{line:1-based chapter line, "
    "original:exact SOURCE substring excluding outer quotes,reason:short motivation}. "
    "No narration edits, other words or sound effects. "
)


def single_edit(source, start, original, spoken):
    """Check both sides in the source so a segment split cannot manufacture a pause."""
    end = start + len(original)
    body = original.rstrip(END)
    terminal = len(body) < len(original) or end == len(source) or source[end] in END + '”」』’"\r\n'
    if not body or not any(char.isalnum() for char in body):
        return False
    if len(spoken) == len(original):
        return (terminal and body.endswith("了")
                and spoken == body[:-1] + "啦" + original[len(body):])
    size = len(spoken) - len(original)
    if size not in (1, 2):
        return False
    for i in range(len(body) + 1):
        at = start + i
        prefix = i < len(body) and (not at or source[at - 1] in PAUSE + '“「『‘"\r\n')
        suffix = terminal and i == len(body) and size == 1
        if not (prefix or suffix) or spoken[i] not in PARTICLES:
            continue
        if (size == 1 or spoken[i + 1] == "，") and spoken[:i] + spoken[i + size:] == original:
            return True
    return False


def validate_dialogue(plan, source, enabled):
    offsets = [0, *accumulate(map(len, source.splitlines(keepends=True)))] if enabled else []
    cursor = 0
    for scene in plan["scenes"]:
        span = scene.get("source_range")
        for n, segment in enumerate(scene["segments"], 1):
            edit = segment.get("particle")
            where = f"{scene['id']}#{n}"
            if edit and (not enabled or segment["speaker"] == "narrator"):
                raise ValueError(f"{where}: particle requires dialogue_particles and a character speaker")
            if not enabled:
                continue
            lo, hi = (int(span["start_line"]), int(span["end_line"])) if span else (1, len(offsets) - 1)
            original = segment["text"]
            if edit:
                if type(edit["line"]) is not int or not lo <= edit["line"] <= hi:
                    raise ValueError(f"{where}: particle line outside source window")
                lo = hi = edit["line"]
                original = edit["original"]
                reason = edit["reason"]
                if not reason.strip() or not reason.isprintable() or any(c in reason for c in "<>[]"):
                    raise ValueError(f"{where}: particle requires a plain-text reason")
                if not original.isprintable() or not re.search(r"[\u3400-\u9fff]", original):
                    raise ValueError(f"{where}: particle requires a Chinese dialogue original")
            # Consume occurrences in source order, including unedited lines, to
            # prevent omitting evidence or reusing the same line with a new particle.
            if edit:
                start = -1
                for quote in QUOTES.finditer(source, offsets[lo - 1], offsets[hi]):
                    start = source.find(original, max(cursor, quote.start() + 1), quote.end() - 1)
                    if start >= 0:
                        break
                if start < 0:
                    raise ValueError(f"{where}: missing or repeated quoted dialogue in source line")
            else:
                start = source.find(original, max(cursor, offsets[lo - 1]), offsets[hi])
            if start < 0:
                raise ValueError(f"{where}: missing or repeated verbatim text in source window")
            if edit and not single_edit(source, start, original, segment["text"]):
                raise ValueError(f"{where}: expected one dialogue particle at a phrase boundary")
            cursor = start + len(original)
