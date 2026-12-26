"""Task-bound chat-completion clients for the audiobook pipeline."""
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
from contextlib import contextmanager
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


def _call_endpoint(prompt, model, timeout, tag, attempt, engine):
    started = time.monotonic()
    effective_model = model
    key = os.environ.get(engine.upper() + "_API_KEY")
    if not key:
        message = f"{engine.upper()}_API_KEY is not set"
        _record_usage(tag, engine, effective_model, (time.monotonic() - started) * 1000,
                      {}, "error", "auth", attempt)
        raise ModelCallError(message, kind="auth")
    base = endpoint(engine)
    body = {
        "model": effective_model,
        "messages": [{"role": "user", "content": prompt}],
        "response_format": {"type": "json_object"},
        "max_tokens": int(os.environ.get("AUDIOBOOK_MAX_TOKENS", "8192")),
        "temperature": float(os.environ.get("AUDIOBOOK_TEMPERATURE", "0.7")),
        "stream": False,
    }
    req = urllib.request.Request(f"{base}/chat/completions", data=json.dumps(body).encode("utf-8"),
                                 headers={"Authorization": f"Bearer {key}",
                                          "Content-Type": "application/json"})

    def fail(message, kind, status=None, retry_after=None, usage=None):
        _record_usage(tag, engine, effective_model, (time.monotonic() - started) * 1000,
                      usage or {}, "error", kind, attempt)
        raise ModelCallError(message, kind=kind, status=status,
                             retry_after=retry_after, usage=usage)

    try:
        from astra_audio import _NoRedirect
        with urllib.request.build_opener(_NoRedirect()).open(req, timeout=timeout) as resp:
            raw = resp.read().decode("utf-8")
    except urllib.error.HTTPError as exc:
        try:
            detail = exc.read().decode("utf-8", "replace")[:800]
        except Exception:
            detail = ""
        message = f"text provider HTTP {exc.code}: {detail}"
        fail(message, _classify_model_error(message, exc.code), exc.code,
             _parse_retry_after(exc.headers.get("Retry-After") if exc.headers else None))
    except (urllib.error.URLError, TimeoutError, http.client.HTTPException, OSError) as exc:
        message = f"text provider unreachable: {exc}"
        kind = "timeout" if isinstance(exc, TimeoutError) or "timed out" in str(exc).lower() else "provider_error"
        fail(message, kind)
    try:
        data = json.loads(raw)
    except ValueError as exc:
        fail(f"text provider returned invalid JSON: {exc}", "invalid_output")
    if data.get("model", effective_model) != effective_model:
        fail("provider returned a different model", "invalid_output")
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
        fail("text provider output hit max_tokens; lower --chunk-chars", "truncated", usage=usage)
    content = (choice.get("message") or {}).get("content") or ""
    if not content.strip():
        fail("text provider returned no content", "invalid_output", usage=usage)
    _record_usage(tag, engine, effective_model, (time.monotonic() - started) * 1000,
                  usage, "success", attempt=attempt)
    return content


def endpoint(engine):
    from urllib.parse import urlsplit
    from execution_control import Paused
    value = os.getenv(engine.upper() + "_BASE_URL", "").rstrip("/")
    parts = urlsplit(value)
    if (not parts.hostname or parts.username or parts.password or parts.query or parts.fragment or
            not (parts.scheme == "https" or (parts.scheme == "http" and parts.hostname in {"localhost", "127.0.0.1", "::1"}))):
        raise Paused(f"route_unavailable: configure {engine.upper()}_BASE_URL")
    return value


def assignment(duty):
    """Resolve exactly one operator-selected provider. No search or fallback."""
    from execution_control import Paused
    duty = {"sol": "script", "luna": "analysis"}.get(duty, duty)
    defaults = {"script": "sol", "analysis": "luna"}
    if duty not in defaults:
        raise Paused("unknown text duty")
    raw = os.getenv("AUDIOBOOK_TEXT_ROUTES")
    if raw is None:
        return defaults[duty], {}
    try:
        config = json.loads(raw)
        task = config["tasks"][duty]
        provider = task["provider"]
        if provider == "auto" or not re.fullmatch("[a-z][a-z0-9_]{0,47}", provider):
            raise ValueError
        declared = config["providers"][provider]["capabilities"]
        required = task["requires"]
        if (not all(isinstance(v, list) and all(isinstance(x, str) and x for x in v)
                    for v in (declared, required)) or not set(required) <= set(declared)):
            raise ValueError
        return provider, {"task": task, "capabilities": declared}
    except (ValueError, KeyError, TypeError):
        raise Paused(f"route_unavailable: invalid or insufficient {duty} provider configuration") from None


def text_route(engine, model, duty="script"):
    from execution_control import Paused
    provider, _ = assignment(duty)
    if engine not in {"auto", provider}:
        raise Paused("requested engine does not match assigned duty")
    pinned = os.getenv(provider.upper() + "_MODEL", "").strip()
    if not pinned or model is not None and pinned != model:
        raise Paused(f"route_unavailable: configure {provider.upper()}_MODEL")
    # Text duties remain explicitly limited to the configured Sol/Luna-style
    # providers. A provider mapping may be renamed, but an Astra model must
    # never enter the text pipeline through configuration.
    if "astra" in pinned.lower():
        raise Paused("route_unavailable: astra text models are not permitted")
    return provider, pinned


def route_binding(engine, model, duty="script"):
    from execution_control import digest
    engine, model = text_route(engine, model, duty)
    return [engine, model, digest([endpoint(engine), assignment(duty)[1],
                                   os.getenv("AUDIOBOOK_MAX_TOKENS"), os.getenv("AUDIOBOOK_TEMPERATURE")])]


def call_engine(prompt, engine, model, timeout, tag="", max_turns=3, attempt=1, duty="script"):
    engine, model = text_route(engine, model, duty)
    return _call_endpoint(prompt, model, timeout, tag, attempt, engine)


def call_with_retries(prompt, engine, model, timeout, tag="", retries=1,
                      max_turns=3, retry_kinds=None, meter=None, duty="script"):
    from execution_control import Paused
    retry_kinds = set(retry_kinds or _RETRYABLE_CALL_KINDS)
    for attempt in range(retries + 1):
        try:
            if meter is None:
                raise Paused("execution meter required")
            with _model_call_slot(), meter() as outcome:
                text = call_engine(prompt, engine, model, timeout, tag,
                                   max_turns=max_turns, attempt=attempt + 1, duty=duty)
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
