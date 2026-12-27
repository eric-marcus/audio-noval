"""Fixed, two-take Chinese dialogue experiment. Never publishes writer controls."""
import fish_audiobook as fish
import s3_free
import s3_free_benchmark as benchmark
from dialogue_particles import single_edit
from pipeline_contract import local_path, read_json

# The scenario is for the listener only. Compile just the utterance and its one cue.
SCENES = (
    ("催促同伴赶车", "快上车，马上就要开了。", "快上车，马上就要开啦。", "fast", "马上就要开"),
    ("安慰受惊的朋友", "别怕，我就在这里。", "别怕，我就在这里呢。", "soft", "我就在这里"),
    ("制止同伴触碰危险物", "别碰，那里有电。", "别碰，那里有电呢。", "warn", None),
    ("犹豫着告知坏消息", "我想，还是明天再说吧。", "我想，呃，还是明天再说吧。", "soft", "还是明天再说"),
    ("撒娇请求对方留下", "你就再陪我一会儿。", "你就再陪我一会儿嘛。", "soft", "再陪我一会儿"),
    ("追问关键信息，时间紧迫", "你到底把钥匙放哪儿了？", "你到底把钥匙放哪儿啦？", "urgent", None),
)


def protocol(project, args, profile):
    if args.controls is not None or args.dialogue_particles or args.withhold is not None:
        raise ValueError("dialogue factorial cannot be mixed with controls, dialogue particles or withhold")
    if args.measure:
        raise ValueError("paired measurements do not support factorial trials; use --listen-only for the page")
    if fish.base_language(profile["language"]) != "zh" or args.repeats != 2:
        raise ValueError("dialogue factorial requires Chinese and exactly two takes")
    if not 0 <= args.max_requests <= 48:
        raise ValueError("dialogue factorial allows at most 48 new requests")
    controls = sorted({case[3] for case in SCENES})
    missing = set(controls) - set(benchmark.verified(project, args.speaker))
    if missing:
        raise ValueError("unverified controls for this voice: " + ", ".join(sorted(missing)))
    profile = dict(profile, mode="dialogue-factorial", scripts=[], controls=controls, repeats=2)
    rows = []
    for line, (scene, original, edited, cue, focus) in enumerate(SCENES):
        if not single_edit(original, 0, original, edited):
            raise ValueError(f"line {line}: expected a single dialogue particle edit")
        if cue in s3_free.ACTIONS and focus is not None:
            raise ValueError(f"line {line}: an action must not have a focus")
        profile["scripts"].append(dict(scene=scene, original=original, edited=edited, control=cue, focus=focus))
        for take in (1, 2):
            for arm in "ABCD":
                text = original if arm in "AB" else edited
                control = cue if arm in "BD" else None
                # The compiler enforces a single, exact focus on both versions.
                compiled = benchmark.compile_case(text, focus, control) if control else s3_free.segment({"text": text}, {})
                rows.append(dict(line=line, take=take, arm=arm, scene=scene, text=text, control=control,
                                 compiled=compiled, key=benchmark.cache_key(profile, compiled, take)))
    if len(rows) != 48 or len({row["key"] for row in rows}) != len(rows):
        raise ValueError("expected 48 distinct factorial takes")
    return profile, rows


def evaluate(project, args, folder, batch, rows, clips, result):
    from benchmark_factorial_review import evaluate as review_trials
    review = None
    if args.review is not None:
        review = read_json(local_path(project.root, args.review))
        if not isinstance(review, dict):
            raise ValueError("expected a factorial review object")
    fields = ("line", "take", "arm", "scene", "text", "control")
    trials = [{**{k: row[k] for k in fields}, "audio": clips[row["key"]]["audio"]} for row in rows]
    review_trials(project, folder, batch, trials, review, result)
