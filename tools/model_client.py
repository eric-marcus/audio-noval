"""Book-independent model transport: DeepSeek API, CCode and Claude CLI.

The generic pipeline calls :func:`call_with_retries` and :func:`extract_json`
through this module. It never imports FINAL_BIBLE, speaker aliases, volume
paths or any book title; callers set the module-level ``ROOT``,
``USAGE_LOG`` and ``MODEL_SLOT_DIR`` for the active project before calling.
"""
import fcntl
import http.client
import json
import os
import re
import subprocess
import threading
import time
import urllib.error
import urllib.request
from contextlib import contextmanager, nullcontext
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from pathlib import Path

# Defaults are repository-neutral; the generic CLI overrides them per project
# (see preproduction.ask) so usage logs and model slots stay inside each book.
ROOT = Path(__file__).resolve().parents[1]
USAGE_LOG = ROOT / "usage.jsonl"
MODEL_SLOT_DIR = ROOT / ".model-slots"
MODEL_SLOT_COUNT = 2
DEFAULT_ENGINE = "auto"
CCODE_INSTRUCTIONS = (
    "本轮没有可用工具，任何 ls/grep/read 调用都会被拒绝并浪费一轮。"
    "下面已给出全部所需上下文，请直接输出要求的 JSON。\n\n"
)

def extract_json(text):
    text = text.strip()
    text = re.sub(r"^```(?:json)?\s*", "", text)
    text = re.sub(r"\s*```$", "", text)
    start, end = text.find("{"), text.rfind("}")
    if start < 0 or end <= start:
        raise ValueError("no JSON object in model output")
    return json.loads(text[start:end + 1])


class ModelCallError(RuntimeError):
    def __init__(self, message, kind="provider_error", status=None, retry_after=None, usage=None):
        super().__init__(message)
        self.kind = kind
        self.status = status
        self.retry_after = retry_after
        self.usage = usage or {}


_USAGE_LOCK = threading.Lock()
_TERMINAL_MODEL_ERRORS = {"auth", "quota", "config"}
_RETRYABLE_CALL_KINDS = {"rate_limit", "timeout", "provider_error"}


def _int_value(value):
    try:
        return int(value or 0)
    except (TypeError, ValueError):
        return 0


def _record_usage(tag, engine, model, elapsed_ms, usage, outcome,
                  error_kind=None, attempt=1, max_turns=None):
    usage = usage or {}
    record = {
        "time": datetime.now(timezone.utc).isoformat(),
        "tag": tag,
        "engine": engine,
        "model": model or usage.get("model") or "configured",
        "elapsed_ms": int(elapsed_ms),
        "attempt": attempt,
        "max_turns": max_turns,
        "outcome": outcome,
        "error_kind": error_kind,
        "input_tokens": _int_value(usage.get("input_tokens")),
        "cache_read_tokens": _int_value(usage.get("cache_read_tokens")),
        "cache_creation_tokens": _int_value(usage.get("cache_creation_tokens")),
        "cache_miss_tokens": _int_value(usage.get("cache_miss_tokens")),
        "output_tokens": _int_value(usage.get("output_tokens")),
        "num_turns": _int_value(usage.get("num_turns")),
    }
    line = json.dumps(record, ensure_ascii=False, separators=(",", ":"))
    try:
        with _USAGE_LOCK:
            USAGE_LOG.parent.mkdir(parents=True, exist_ok=True)
            with USAGE_LOG.open("a", encoding="utf-8") as fh:
                fh.write(line + "\n")
    except OSError:
        pass
    return line


def _usage_line(tag, usage):
    return _record_usage(tag, "deepseek", None, 0, usage, "success")


def _classify_model_error(message, status=None):
    text = str(message or "")
    lower = text.lower()
    if status == 429 or re.search(r"429|concurrent request limit|rate.?limit|too many requests|temporarily limiting", lower):
        return "rate_limit"
    if re.search(r"error_max_turns|maximum number of turns|max.?turns|reached.*turn", lower):
        return "max_turns"
    if status in (408, 504) or re.search(r"timed?\s*out|timeoutexpired|deadline exceeded", lower):
        return "timeout"
    if re.search(r"insufficient|balance|quota|credit|额度不足|余额不足|配额", lower):
        return "quota"
    if status == 403 or re.search(r"missing api key|api key.*(?:not set|missing|required)|authentication|unauthorized|invalid api|HTTP 401|HTTP 403", lower):
        return "auth"
    if re.search(r"command not found|no such file|filenotfounderror|unknown engine|not installed", lower):
        return "config"
    if re.search(r"finish_reason.*length|max_tokens|output.*truncat|truncated|maximum output", lower):
        return "truncated"
    if re.search(r"jsondecodeerror|expecting .* delimiter|unKonwn|no JSON object|invalid.*json", lower):
        return "invalid_output"
    if status and 500 <= status < 600:
        return "provider_error"
    if re.search(r"remote disconnected|connection reset|connection aborted|temporarily unavailable|service unavailable|bad gateway|HTTP 5\d\d", lower):
        return "provider_error"
    return "provider_error"


def _is_terminal_model_error(error):
    return getattr(error, "kind", None) in _TERMINAL_MODEL_ERRORS


def _retry_delay(error, attempt):
    retry_after = getattr(error, "retry_after", None)
    if retry_after is not None:
        return min(120.0, max(0.0, float(retry_after)))
    kind = getattr(error, "kind", "provider_error")
    if kind == "rate_limit":
        return min(60.0, 10.0 * (2 ** attempt))
    if kind in ("timeout", "provider_error"):
        return min(20.0, 3.0 * (2 ** attempt))
    return 0.0


def _parse_retry_after(value):
    if value is None:
        return None
    try:
        return max(0.0, float(value))
    except (TypeError, ValueError):
        pass
    try:
        when = parsedate_to_datetime(str(value))
    except (TypeError, ValueError):
        return None
    if when.tzinfo is None:
        when = when.replace(tzinfo=timezone.utc)
    return max(0.0, (when - datetime.now(timezone.utc)).total_seconds())


def _outer_usage(outer):
    usage = {}
    if not isinstance(outer, dict):
        return usage
    raw = outer.get("usage") if isinstance(outer.get("usage"), dict) else {}
    model_usage = outer.get("modelUsage") if isinstance(outer.get("modelUsage"), dict) else {}
    first_model = next((name for name in model_usage if isinstance(model_usage[name], dict)), None)
    first = model_usage.get(first_model, {}) if first_model else {}
    merged = {**first, **raw}

    def pick(*names):
        for source in (outer, merged):
            for name in names:
                if source.get(name) is not None:
                    return _int_value(source.get(name))
        return 0

    usage["input_tokens"] = pick("input_tokens", "prompt_tokens")
    usage["cache_read_tokens"] = pick("cache_read_input_tokens", "prompt_cache_hit_tokens", "cache_read_tokens")
    usage["cache_creation_tokens"] = pick("cache_creation_input_tokens", "cache_creation_tokens")
    usage["cache_miss_tokens"] = pick("prompt_cache_miss_tokens", "cache_miss_tokens")
    usage["output_tokens"] = pick("output_tokens", "completion_tokens")
    usage["num_turns"] = pick("num_turns")
    if first_model:
        usage["model"] = first_model
    return usage


@contextmanager
def _model_call_slot():
    MODEL_SLOT_DIR.mkdir(parents=True, exist_ok=True)
    while True:
        fd = None
        for slot in range(MODEL_SLOT_COUNT):
            candidate = os.open(MODEL_SLOT_DIR / f"slot-{slot}.lock", os.O_CREAT | os.O_RDWR, 0o666)
            try:
                fcntl.flock(candidate, fcntl.LOCK_EX | fcntl.LOCK_NB)
                fd = candidate
                break
            except OSError:
                os.close(candidate)
        if fd is not None:
            break
        time.sleep(0.25)
    try:
        yield
    finally:
        try:
            fcntl.flock(fd, fcntl.LOCK_UN)
        finally:
            os.close(fd)


def call_deepseek(prompt, model, timeout, tag="", attempt=1):
    """One stateless chat call.  Static rules come first in the prompt so the
    chunks of one chapter share a cached prefix (DeepSeek bills cache hits at
    a fraction of the miss price)."""
    started = time.monotonic()
    effective_model = model or os.environ.get("DEEPSEEK_MODEL", "deepseek-chat")
    key = os.environ.get("DEEPSEEK_API_KEY")
    if not key:
        message = "DEEPSEEK_API_KEY is not set (or use --engine ccode)"
        _record_usage(tag, "deepseek", effective_model, (time.monotonic() - started) * 1000,
                      {}, "error", "auth", attempt)
        raise ModelCallError(message, kind="auth")
    base = os.environ.get("DEEPSEEK_BASE_URL", "https://api.deepseek.com").rstrip("/")
    body = {
        "model": effective_model,
        "messages": [{"role": "user", "content": prompt}],
        "response_format": {"type": "json_object"},
        "max_tokens": int(os.environ.get("DEEPSEEK_MAX_TOKENS", "8192")),
        "temperature": float(os.environ.get("DEEPSEEK_TEMPERATURE", "0.7")),
        "stream": False,
    }
    req = urllib.request.Request(f"{base}/chat/completions", data=json.dumps(body).encode("utf-8"),
                                 headers={"Authorization": f"Bearer {key}",
                                          "Content-Type": "application/json"})

    def fail(message, kind, status=None, retry_after=None, usage=None):
        _record_usage(tag, "deepseek", effective_model, (time.monotonic() - started) * 1000,
                      usage or {}, "error", kind, attempt)
        raise ModelCallError(message, kind=kind, status=status,
                             retry_after=retry_after, usage=usage)

    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read().decode("utf-8")
    except urllib.error.HTTPError as exc:
        try:
            detail = exc.read().decode("utf-8", "replace")[:800]
        except Exception:
            detail = ""
        message = f"deepseek HTTP {exc.code}: {detail}"
        fail(message, _classify_model_error(message, exc.code), exc.code,
             _parse_retry_after(exc.headers.get("Retry-After") if exc.headers else None))
    except (urllib.error.URLError, TimeoutError, http.client.HTTPException, OSError) as exc:
        message = f"deepseek unreachable: {exc}"
        kind = "timeout" if isinstance(exc, TimeoutError) or "timed out" in str(exc).lower() else "provider_error"
        fail(message, kind)
    try:
        data = json.loads(raw)
    except ValueError as exc:
        fail(f"deepseek returned invalid JSON: {exc}", "invalid_output")
    raw_usage = data.get("usage") or {}
    hit = _int_value(raw_usage.get("prompt_cache_hit_tokens"))
    usage = {
        "input_tokens": _int_value(raw_usage.get("prompt_tokens")),
        "cache_read_tokens": hit,
        "cache_miss_tokens": _int_value(raw_usage.get("prompt_cache_miss_tokens")) or max(
            0, _int_value(raw_usage.get("prompt_tokens")) - hit),
        "output_tokens": _int_value(raw_usage.get("completion_tokens")),
        "model": effective_model,
    }
    choice = (data.get("choices") or [{}])[0]
    if choice.get("finish_reason") == "length":
        fail("deepseek output hit max_tokens; lower --chunk-chars", "truncated", usage=usage)
    content = (choice.get("message") or {}).get("content") or ""
    if not content.strip():
        fail("deepseek returned no content", "invalid_output", usage=usage)
    _record_usage(tag, "deepseek", effective_model, (time.monotonic() - started) * 1000,
                  usage, "success", attempt=attempt)
    return content


def resolve_engine(engine):
    if engine == "auto":
        return os.environ.get("AUDIOBOOK_TEXT_ENGINE", "deepseek")
    return engine


def text_route(engine, model):
    engine = resolve_engine(engine)
    if engine not in {"deepseek", "ccode", "claude"}:
        raise ValueError("unsupported text engine")
    default = os.environ.get("DEEPSEEK_MODEL", "deepseek-chat") if engine == "deepseek" else None
    pinned = os.environ.get("AUDIOBOOK_" + engine.upper() + "_MODEL", default)
    if not pinned or not pinned.strip() or (model and model != pinned) or "astra" in pinned.lower():
        raise ValueError(f"requested model is outside the pinned {engine} route")
    return engine, pinned


def call_engine(prompt, engine, model, timeout, tag="", max_turns=3, attempt=1):
    engine = resolve_engine(engine)
    with _model_call_slot():
        if engine == "deepseek":
            return call_deepseek(prompt, model, timeout, tag, attempt=attempt)
        if engine == "ccode":
            cmd = ["ccode", "-p", "--output-format", "json", "--max-turns", str(max_turns),
                   "--no-session-persistence", "--mode", "plan"]
            prompt = CCODE_INSTRUCTIONS + prompt
        elif engine == "claude":
            cmd = ["claude", "-p", "--max-turns", str(max_turns), "--no-session-persistence", "--tools", "", "--output-format", "json", "--permission-mode", "plan"]
            prompt = CCODE_INSTRUCTIONS + prompt
        else:
            raise SystemExit(f"unknown engine {engine!r}")
        if model:
            cmd += ["--model", model]

        started = time.monotonic()
        try:
            proc = subprocess.run(cmd, input=prompt, text=True, capture_output=True,
                                  timeout=timeout, cwd=str(ROOT))
        except subprocess.TimeoutExpired as exc:
            _record_usage(tag, engine, model, (time.monotonic() - started) * 1000,
                          {}, "error", "timeout", attempt, max_turns)
            raise ModelCallError(f"{engine} timed out after {timeout}s: {exc}", kind="timeout") from exc
        except OSError as exc:
            _record_usage(tag, engine, model, (time.monotonic() - started) * 1000,
                          {}, "error", "config", attempt, max_turns)
            raise ModelCallError(f"{engine} is unavailable: {exc}", kind="config") from exc

        raw = proc.stdout.strip()
        try:
            outer = json.loads(raw)
        except ValueError:
            outer = None
        usage = _outer_usage(outer)
        elapsed_ms = (time.monotonic() - started) * 1000
        if isinstance(outer, dict) and "result" in outer:
            if outer.get("is_error"):
                message = str(outer.get("result"))[:1500]
                kind = _classify_model_error(f"{outer.get('subtype', '')} {message}")
                _record_usage(tag, engine, model, elapsed_ms, usage, "error", kind, attempt, max_turns)
                raise ModelCallError(message, kind=kind, usage=usage)
            _record_usage(tag, engine, model, elapsed_ms, usage, "success",
                          attempt=attempt, max_turns=max_turns)
            return str(outer["result"])
        if proc.returncode != 0:
            detail = "\n".join(x for x in (raw, proc.stderr.strip()) if x)
            message = (detail or "engine failed")[-1500:]
            kind = _classify_model_error(message, proc.returncode if 400 <= proc.returncode < 600 else None)
            _record_usage(tag, engine, model, elapsed_ms, usage, "error", kind, attempt, max_turns)
            raise ModelCallError(message, kind=kind, usage=usage)
        if not raw:
            _record_usage(tag, engine, model, elapsed_ms, usage, "error", "invalid_output", attempt, max_turns)
            raise ModelCallError("engine returned no output", kind="invalid_output", usage=usage)
        _record_usage(tag, engine, model, elapsed_ms, usage, "success",
                      attempt=attempt, max_turns=max_turns)
        return raw


def call_with_retries(prompt, engine, model, timeout, tag="", retries=1,
                      max_turns=3, retry_kinds=None, meter=None):
    from execution_control import Paused
    retry_kinds = set(retry_kinds or _RETRYABLE_CALL_KINDS)
    for attempt in range(retries + 1):
        try:
            with meter() if meter else nullcontext() as outcome:
                text = call_engine(prompt, engine, model, timeout, tag,
                                   max_turns=max_turns, attempt=attempt + 1)
                if outcome is not None:
                    outcome["output_size"] = len(text)
                return text
        except Paused:
            raise
        except ModelCallError as exc:
            error = exc
        except Exception as exc:
            error = ModelCallError(str(exc), kind=_classify_model_error(str(exc)))
        if _is_terminal_model_error(error) or error.kind not in retry_kinds or attempt >= retries:
            raise error
        delay = _retry_delay(error, attempt)
        if delay:
            time.sleep(delay)
    raise AssertionError("unreachable")
