"""Bounded Responses API transport for audio-bearing Astra judgments."""

import base64
import http.client
import io
import json
import os
import urllib.error
import urllib.request
import wave
from pathlib import Path
from urllib.parse import urlsplit


MODEL = "gpt-6.3-astra"
TRANSPORT_VERSION = "1.0"
MAX_AUDIO_BYTES = 16 * 1024 * 1024
MAX_CLIP_SECONDS = 20 * 60
MAX_RESPONSE_BYTES = 1024 * 1024


class AstraError(RuntimeError):
    def __init__(self, reason, kind):
        super().__init__(reason)
        self.kind = kind


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def _encode_audio(paths):
    if not paths:
        raise AstraError("Astra requires actual WAV clips", "audio_error")
    content = []
    remaining = MAX_AUDIO_BYTES
    for path in paths:
        try:
            with Path(path).open("rb") as stream:
                raw = stream.read(remaining + 1)
            if len(raw) > remaining:
                raise ValueError("audio limit exceeded")
            with wave.open(io.BytesIO(raw)) as sound:
                frames = sound.getnframes()
                size = frames * sound.getnchannels() * sound.getsampwidth()
                if (frames <= 0 or frames / sound.getframerate() > MAX_CLIP_SECONDS or
                        len(sound.readframes(frames)) != size):
                    raise ValueError("missing audio frames")
        except (OSError, EOFError, ValueError, wave.Error):
            raise AstraError("Astra WAV clips are invalid or exceed the upload limit", "audio_error") from None
        content.append({"type": "input_audio", "audio_url":
                        "data:audio/wav;base64," + base64.b64encode(raw).decode("ascii")})
        remaining -= len(raw)
    return content


def _http_error(exc):
    code = exc.code
    if code in (401, 403):
        return AstraError(f"Astra authentication failed (HTTP {code})", "auth")
    if code in (402, 429):
        detail = ""
        try:
            detail = exc.read(4096).decode("utf-8", "replace").casefold()
        except (OSError, http.client.HTTPException):
            pass
        if code == 402 or any(word in detail for word in ("quota", "billing", "credit", "balance")):
            return AstraError(f"Astra quota unavailable (HTTP {code})", "quota")
        return AstraError("Astra rate limited (HTTP 429)", "rate_limit")
    return AstraError(f"Astra request failed (HTTP {code})", "unavailable")


def _judgment(raw):
    try:
        body = json.loads(raw)
        if not isinstance(body, dict) or body.get("status", "completed") != "completed" or body.get("error"):
            raise ValueError
        model = body.get("model", MODEL)
        if not isinstance(model, str) or (model != MODEL and not model.startswith(f"{MODEL}-")):
            raise ValueError
        chunks = []
        for item in body.get("output", []):
            if item.get("type") != "message":
                continue
            for part in item.get("content", []):
                if part.get("type") == "refusal":
                    raise ValueError
                if part.get("type") == "output_text":
                    chunks.append(part["text"])
        result = json.loads("".join(chunks) if chunks else body.get("output_text", ""))
        if not isinstance(result, dict):
            raise ValueError
        return result
    except (ValueError, TypeError, AttributeError, KeyError):
        raise AstraError("Astra returned an incomplete or invalid JSON judgment", "invalid_response") from None


def evaluate(prompt, audio, *, timeout=90, before_send=None, max_output_tokens=1600):
    """Send actual clips, ordered to match the prompt, and return a JSON object."""
    if type(max_output_tokens) is not int or not 1 <= max_output_tokens <= 8192:
        raise ValueError("Astra max output tokens must be between 1 and 8192")
    astra_key = os.environ.get("ASTRA_API_KEY")
    key = astra_key or os.environ.get("OPENAI_API_KEY")
    if not key:
        raise AstraError("ASTRA_API_KEY or OPENAI_API_KEY is required for Astra audio review", "auth")
    official = "https://api.openai.com/v1"
    base = os.environ.get("ASTRA_BASE_URL") or os.environ.get("OPENAI_BASE_URL") or official
    if not astra_key and base.rstrip("/") != official:
        raise AstraError("ASTRA_API_KEY is required for a custom Astra API base URL", "auth")
    try:
        parsed = urlsplit(base)
        if (parsed.scheme != "https" or not parsed.hostname or parsed.username is not None or
                parsed.password is not None or parsed.query or parsed.fragment):
            raise ValueError
    except ValueError:
        raise AstraError("Astra base URL must be an HTTPS API base URL", "unavailable") from None
    content = [{"type": "input_text", "text": prompt}, *_encode_audio(audio)]
    body = {"model": MODEL, "store": False, "max_output_tokens": max_output_tokens,
            "text": {"format": {"type": "json_object"}},
            "input": [{"role": "user", "content": content}]}
    request = urllib.request.Request(f"{base.rstrip('/')}/responses",
        data=json.dumps(body, ensure_ascii=False).encode("utf-8"),
        headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"}, method="POST")
    if not callable(before_send):
        raise AstraError("An execution budget reservation is required", "budget_exhausted")
    before_send()
    try:
        with urllib.request.build_opener(_NoRedirect()).open(request, timeout=timeout) as response:
            raw = response.read(MAX_RESPONSE_BYTES + 1)
    except urllib.error.HTTPError as exc:
        raise _http_error(exc) from None
    except (OSError, ValueError, http.client.HTTPException):
        raise AstraError("Astra request could not reach the audio service", "unavailable") from None
    if len(raw) > MAX_RESPONSE_BYTES:
        raise AstraError("Astra returned an oversized judgment", "invalid_response")
    result = _judgment(raw)
    if key in json.dumps(result, ensure_ascii=False):
        raise AstraError("Astra returned sensitive content", "invalid_response")
    return result
