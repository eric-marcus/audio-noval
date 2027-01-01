"""Local ASR command contract and a whisper.cpp adapter for preinstalled models."""

import argparse
import array
import wave
import json
import math
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unicodedata
from difflib import SequenceMatcher
from functools import lru_cache
from pathlib import Path

from pipeline_contract import file_sha256


MAX_TRANSCRIPT_BYTES = 1024 * 1024
MAX_ALIGNMENT_TOKENS = 6000
ASR_TIMEOUT = 180
CACHE_VERSION = "1.0"


class ASRError(RuntimeError):
    def __init__(self, reason, *, global_failure=False):
        super().__init__(reason)
        self.global_failure = global_failure


def validate_command(command):
    if command is not None and (not isinstance(command, (list, tuple)) or not command or
            any(not isinstance(part, str) or not part or "\x00" in part for part in command)):
        raise ValueError("local ASR command must be a nonempty list of argument strings")


def _arguments(command, clip):
    argv = [part.replace("{audio}", str(clip)) for part in command]
    if not any("{audio}" in part for part in command):
        argv.append(str(clip))
    return argv


def transcribe(command, clip):
    argv = _arguments(command, clip)
    env = {name: value for name, value in os.environ.items()
           if not name.upper().endswith(("API_KEY", "API_TOKEN", "ACCESS_TOKEN"))}
    try:
        with tempfile.TemporaryFile() as stdout:
            subprocess.run(argv, stdin=subprocess.DEVNULL, stdout=stdout, stderr=subprocess.DEVNULL,
                           check=True, env=env, timeout=ASR_TIMEOUT)
            stdout.seek(0)
            raw = stdout.read(MAX_TRANSCRIPT_BYTES + 1)
    except OSError:
        raise ASRError("The local ASR command could not start.", global_failure=True) from None
    except subprocess.TimeoutExpired:
        raise ASRError("The local ASR command timed out.", global_failure=True) from None
    except subprocess.CalledProcessError:
        raise ASRError("The local ASR command returned an error.", global_failure=True) from None
    try:
        if len(raw) > MAX_TRANSCRIPT_BYTES:
            raise ValueError
        text = raw.decode("utf-8").strip()
        return validated_transcript(json.loads(text) if text.startswith(("{", "[")) else {"text": text})
    except (UnicodeDecodeError, ValueError):
        raise ASRError("The local ASR command returned an invalid transcript.", global_failure=True) from None


def validated_transcript(reply):
    if not isinstance(reply, dict) or not isinstance(reply.get("text"), str):
        raise ValueError("ASR transcript must contain text")
    confidence = reply.get("confidence")
    if confidence is not None and (type(confidence) not in (int, float) or not 0 <= confidence <= 1):
        raise ValueError("ASR confidence must be between zero and one")
    return {"text": reply["text"], **({"confidence": confidence} if confidence is not None else {})}


_UNSPACED_SCRIPTS = re.compile(r"([\u3040-\u30ff\u3400-\u4dbf\u4e00-\u9fff\uac00-\ud7af\U00020000-\U000323af])")


def _tokens(text):
    text = unicodedata.normalize("NFKC", text).casefold()
    text = _UNSPACED_SCRIPTS.sub(r" \1 ", text)
    return re.findall(r"[^\W_]+", re.sub(r"(?<=\w)[’'](?=\w)", "", text))


@lru_cache(maxsize=1)
def _converter():
    from opencc import OpenCC
    return OpenCC("t2s")


def _simplify(text):
    return _converter().convert(text) if re.search("[一-鿿]", text) else text


def _tones(tokens, dictionary):
    """Infer readings in phrase context. The transcript cannot prove actual tones."""
    from pypinyin import Style, lazy_pinyin
    tones = list(tokens)
    protected = set()
    for group in re.finditer("[一-鿿]+", "".join(t if re.fullmatch("[一-鿿]", t) else " " for t in tokens)):
        start = group.start()
        phrase = group.group()
        readings = lazy_pinyin(phrase, style=Style.TONE3, neutral_tone_with_five=True)
        if len(readings) == len(phrase):
            tones[start:group.end()] = readings
        for term in sorted(dictionary, key=len, reverse=True):
            for match in re.finditer(re.escape(_simplify(term)), phrase):
                span = range(start + match.start(), start + match.end())
                if len(span) == len(dictionary[term]) and protected.isdisjoint(span):
                    tones[span.start:span.stop] = dictionary[term]
                    protected.update(span)
    return tones, protected


def align(expected_text, transcribed_text, dictionary=None):
    expected, observed = _tokens(_simplify(expected_text)), _tokens(_simplify(transcribed_text))
    if max(len(expected), len(observed)) > MAX_ALIGNMENT_TOKENS:
        raise ASRError("The local ASR transcript exceeds the per-run alignment limit.")
    changes, changed = [], 0
    readings = None
    for action, e0, e1, a0, a1 in SequenceMatcher(None, expected, observed, autojunk=False).get_opcodes():
        if action == "equal":
            continue
        kind = {"delete": "omission", "insert": "addition", "replace": "substitution"}[action]
        inserted = observed[a0:a1]
        if action == "insert" and (inserted == observed[max(0, a0 - len(inserted)):a0] or
                                   inserted == observed[a1:a1 + len(inserted)]):
            kind = "repetition"
        changes.append({"kind": kind, "expected_range": [e0, e1], "observed_range": [a0, a1],
                        "expected": expected[e0:e1], "observed": observed[a0:a1]})
        if any(re.fullmatch("[一-鿿]", x) for x in expected[e0:e1] + inserted):
            if readings is None:
                readings, protected = _tones(expected, dictionary or {})
                heard, _ = _tones(observed, {})
            left, right = readings[e0:e1], heard[a0:a1]
            change = changes[-1]
            change.update(expected_pinyin=left, transcript_pinyin=right)
            if not protected.isdisjoint(range(e0, e1)):
                change["uncertain"] = "dictionary_term"
            elif left == right:
                change["uncertain"] = "homophone"
            elif [x.rstrip("12345") for x in left] == [x.rstrip("12345") for x in right]:
                change["uncertain"] = "tone_only"
            elif any(x in "啊呀嗯哦哎嘿哼唉哈嘭啪砰咚哗喵呜" for x in expected[e0:e1] + inserted):
                change["uncertain"] = "interjection"
        changed += max(e1 - e0, a1 - a0)
    return {"expected_tokens": len(expected), "observed_tokens": len(observed), "changes": changes,
            "difference_ratio": round(changed / max(1, len(expected)), 6)}


class _Parser(argparse.ArgumentParser):
    def error(self, message):
        raise ValueError(message)


def _parser():
    parser = _Parser(description="Transcribe a WAV file using a local whisper.cpp model", allow_abbrev=False)
    parser.add_argument("--engine", choices=("whisper", "tinyasr"), default="whisper")
    parser.add_argument("--vad", type=Path)
    parser.add_argument("--model", type=Path, required=True)
    parser.add_argument("--binary", default="whisper-cli")
    parser.add_argument("--language", default="auto")
    parser.add_argument("--threads", type=int, default=2)
    parser.add_argument("audio", type=Path)
    return parser


def _file_stamp(path):
    stat = path.stat()
    return stat.st_dev, stat.st_ino, stat.st_mtime_ns, stat.st_ctime_ns, stat.st_size


def verify_assets(assets):
    try:
        if all(_file_stamp(path) == stamp for path, stamp in assets.items()):
            return
    except OSError:
        pass
    raise ASRError("The local ASR adapter, executable, or model changed during assessment.", global_failure=True)


def identify_adapter(command):
    """Fingerprint the bundled adapter and its actual assets once per assessment."""
    sentinel = Path("__audio_noval_asr_clip__")
    argv = _arguments(command, sentinel)
    interpreter = shutil.which(argv[0])
    if (not interpreter or len(argv) < 3 or Path(interpreter).resolve() != Path(sys.executable).resolve() or
            Path(argv[1]).resolve() != Path(__file__).resolve() or any(arg in {"-h", "--help"} for arg in argv[2:])):
        return None
    try:
        args = _parser().parse_args(argv[2:])
        binary = shutil.which(args.binary)
        if args.audio != sentinel or not binary or not args.model.is_file() or args.threads < 1:
            return None
        paths = {"adapter": Path(argv[1]).absolute(), "binary": Path(binary).absolute(),
                 "model": args.model.absolute()}
        if args.engine == "tinyasr":
            if not args.vad or args.language != "zh" or args.binary == "whisper-cli":
                raise ValueError("missing TinyASR runner, Mandarin or VAD")
            paths["vad"] = args.vad.absolute()
        assets = {path: _file_stamp(path) for path in paths.values()}
        fields = {name + "_sha256": file_sha256(path) for name, path in paths.items()}
    except (ValueError, OSError):
        return None
    verify_assets(assets)
    if args.engine == "tinyasr":
        fields.update(engine="tinyasr", beam=4, mode="full-context")
    return {"version": CACHE_VERSION, "language": args.language, "threads": args.threads, **fields}, assets


def tinyasr(args):
    """Trusted local runner ABI. No shell, no provider, no inferred confidence."""
    if args.language != "zh" or args.binary == "whisper-cli" or not args.vad or not args.vad.is_file():
        raise ValueError("Mandarin runner and VAD required")
    with wave.open(str(args.audio), "rb") as source:
        if source.getparams()[:3] != (1, 2, 16000):
            raise ValueError("expected mono 16k PCM16")
        samples = array.array("h", source.readframes(source.getnframes()))
        if len(samples) != source.getnframes() or not samples:
            raise ValueError("incomplete input")
    if sys.byteorder != "little":
        samples.byteswap()
    pcm = array.array("f", (value / 32768 for value in samples))
    if sys.byteorder != "little":
        pcm.byteswap()
    command = [args.binary, "--model", str(args.model.resolve()), "--vad", str(args.vad.resolve()),
               "--language", "zh", "--beam", "4", "--threads", str(args.threads), "--full-context"]
    result = subprocess.run(command, input=pcm.tobytes(), stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                            timeout=ASR_TIMEOUT - 5, check=True)
    return validated_transcript(json.loads(result.stdout))["text"]


def main():
    parser = _parser()
    try:
        args = parser.parse_args()
        if not args.model.is_file() or not args.audio.is_file() or args.threads < 1:
            raise ValueError("provide a local model, an existing WAV clip, and a positive thread count")
    except ValueError as exc:
        argparse.ArgumentParser.error(parser, str(exc))
    try:
        if args.engine == "tinyasr":
            print(json.dumps({"text": tinyasr(args)}, ensure_ascii=False))
            return
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / "transcript"
            subprocess.run([args.binary, "-m", str(args.model.resolve()), "-f", str(args.audio.resolve()),
                "-l", args.language, "-t", str(args.threads), "-ng", "-oj", "-of", str(output)],
                check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=ASR_TIMEOUT - 5)
            value = json.loads(output.with_suffix(".json").read_bytes())
            lines = value["transcription"]
            transcript = " ".join(segment["text"].strip() for segment in lines)
    except (OSError, wave.Error, EOFError, subprocess.SubprocessError, ValueError, TypeError, KeyError, AttributeError):
        parser.exit(1, "Local ASR could not produce a local transcript\n")
    print(json.dumps({"text": transcript}, ensure_ascii=False))


if __name__ == "__main__":
    main()
