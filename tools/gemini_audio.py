"""Single-attempt, bounded native Gemini audio transport for chapter QC."""
import base64
import http.client
import io
import json
import os
import urllib.error
import urllib.request
import wave

MODEL = "gemini-3.5-flash"
URL = f"https://generativelanguage.googleapis.com/v1beta/models/{MODEL}:generateContent"
TRANSPORT_VERSION = "1"
MAX_AUDIO_BYTES = 16 * 1024 * 1024
MAX_CLIP_SECONDS = 500
MAX_OUTPUT = 512
DIMENSIONS = ("emotion", "atmosphere", "character", "rhythm", "drama")


class GeminiError(RuntimeError):
    def __init__(self, reason, kind):
        super().__init__(reason)
        self.kind = kind


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


def _record(**fields):
    return {"type": "OBJECT", "properties": fields, "required": list(fields)}


def schema():
    text = {"type": "STRING"}
    number = {"type": "NUMBER"}
    finding = _record(category={"type": "STRING", "enum": list(DIMENSIONS)},
                     reason=text, start=number, end=number)
    return _record(verdict={"type": "STRING", "enum": ["pass", "review", "fail"]},
                   dimensions=_record(**dict.fromkeys(DIMENSIONS, text)),
                   findings={"type": "ARRAY", "items": finding, "maxItems": 6})


def observation_schema():
    text = {"type": "STRING"}
    number = {"type": "NUMBER"}
    moment = _record(start=number, end=number, sound=text)
    return _record(summary=text, moments={"type": "ARRAY", "items": moment, "maxItems": 6}, limits=text)


def _audio(clip):
    try:
        with clip.open("rb") as stream:
            raw = stream.read(MAX_AUDIO_BYTES + 1)
        with wave.open(io.BytesIO(raw)) as wav:
            n = wav.getnframes()
            if (wav.getparams()[:3] != (1, 2, 16000) or len(raw) > MAX_AUDIO_BYTES
                    or not 0 < n <= MAX_CLIP_SECONDS * 16000 or len(wav.readframes(n)) != n * 2):
                raise ValueError
    except (ValueError, OSError, EOFError, wave.Error):
        raise GeminiError("Invalid 16 kHz PCM excerpt", "audio_error") from None
    return {"mimeType": "audio/wav", "data": base64.b64encode(raw).decode("ascii")}


def _parse(raw, key):
    try:
        data = json.loads(raw)
        candidate, = data["candidates"]
        if candidate["finishReason"] != "STOP" or data.get("modelVersion") not in (MODEL, "gemini-3.6-flash"):
            raise ValueError
        parts = candidate["content"]["parts"]
        value = json.loads("".join(p["text"] for p in parts if not p.get("thought")))
        if not isinstance(value, dict) or key in json.dumps(value, ensure_ascii=False):
            raise ValueError
        usage = data.get("usageMetadata", {})
        counts = {k: usage[k] for k in ("promptTokenCount", "candidatesTokenCount",
                  "thoughtsTokenCount", "totalTokenCount", "cachedContentTokenCount") if k in usage}
        if any(type(n) is not int or n < 0 for n in counts.values()):
            raise ValueError
        value["usage"] = counts
        value["model_version"] = data["modelVersion"]
        return value
    except (AttributeError, TypeError, KeyError, ValueError, RecursionError):
        raise GeminiError("Invalid or incomplete Gemini response", "invalid_response") from None


def evaluate(prompt, clip, *, before_send):
    return _evaluate(prompt, clip, before_send=before_send, response_schema=schema())


def observe(clip, *, before_send):
    """Describe the WAV with a fixed prompt that takes no production metadata."""
    return _evaluate(OBSERVATION_PROMPT, clip, before_send=before_send, response_schema=observation_schema())


# Keep this constant independent of plan, rubric targets, script and controls.
OBSERVATION_PROMPT = (
    "Listen to the attached recording in order. In Chinese, give a brief audible summary, up to six "
    "chronological timed moments, and any limits on what can be heard. Describe audible changes in voice, "
    "timing, pauses, rhythmic flow, intensity, and reactions when supported. Identify voices by audible turn "
    "order only when needed. Report uncertainty if sounds are unclear. Each moment has start and end "
    "in seconds from the start of the recording and a short sound description. Use an empty moments list "
    "when no reliable moment can be placed. Give observations only, with no verdict, inferred intent, or repairs."
)


def _evaluate(prompt, clip, *, before_send, response_schema):
    key = os.environ.get("GEMINI_API_KEY", "").strip()
    if not key or not key.isascii() or not key.isprintable():
        raise GeminiError("GEMINI_API_KEY required", "auth")
    if len(prompt.encode()) > 32768:
        raise GeminiError("Art context too large", "invalid_request")
    body = {"contents": [{"role": "user", "parts": [{"text": prompt}, {"inlineData": _audio(clip)}]}],
            "generationConfig": {"temperature": 0, "candidateCount": 1, "maxOutputTokens": MAX_OUTPUT,
                                 "thinkingConfig": {"thinkingLevel": "MINIMAL"},
                                 "responseMimeType": "application/json", "responseSchema": response_schema}}
    request = urllib.request.Request(URL, data=json.dumps(body, ensure_ascii=False).encode(),
                                     headers={"Content-Type": "application/json", "x-goog-api-key": key})
    before_send()
    try:
        with urllib.request.build_opener(NoRedirect()).open(request, timeout=60) as response:
            raw = response.read(131073)
    except urllib.error.HTTPError as exc:
        kind = {401: "auth", 403: "auth", 429: "quota", 400: "invalid_request"}.get(exc.code, "unavailable")
        raise GeminiError(f"Gemini HTTP {exc.code}", kind) from None
    except (OSError, http.client.HTTPException, ValueError):
        raise GeminiError("Gemini transport failed", "unavailable") from None
    if len(raw) > 131072:
        raise GeminiError("Oversized Gemini response", "invalid_response")
    return _parse(raw, key)


def evaluate_casting(prompt, clips, *, model, before_send):
    """Native audio casting on an explicitly configured Gemini model.

    Multiple complete PCM clips carry ordered blind slot labels in the request
    prompt. Record the actual modelVersion: do not silently retry on a different
    model or hide a provider-resolved alias.
    """
    import re
    if not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_.-]{0,127}', model or ''):
        raise GeminiError('Invalid casting audio model', 'invalid_request')
    key = os.environ.get('GEMINI_API_KEY', '').strip()
    if not key or not key.isascii() or not key.isprintable():
        raise GeminiError('GEMINI_API_KEY required', 'auth')
    if not clips or len(prompt.encode()) > 32768 or sum(p.stat().st_size for p in clips)>MAX_AUDIO_BYTES:
        raise GeminiError('Casting audio or prompt exceeds transport limits', 'invalid_request')
    body={'contents':[{'role':'user','parts':[{'text':prompt}, *({'inlineData':_audio(p)} for p in clips)]}],
          'generationConfig':{'temperature':0,'candidateCount':1,'maxOutputTokens':4096,'responseMimeType':'application/json'}}
    url=f'https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent'
    request=urllib.request.Request(url,data=json.dumps(body,ensure_ascii=False).encode(),
                     headers={'Content-Type':'application/json','x-goog-api-key':key})
    before_send()
    try:
        with urllib.request.build_opener(NoRedirect()).open(request,timeout=90) as response:
            raw=response.read(131073)
        if len(raw)>131072:
            raise ValueError
    except urllib.error.HTTPError as exc:
        kind={503:'overload',401:'auth',403:'auth',429:'quota',400:'invalid_request'}.get(exc.code,'unavailable')
        raise GeminiError(f'Gemini HTTP {exc.code}',kind) from None
    except (OSError,http.client.HTTPException,ValueError):
        raise GeminiError('Casting audio transport failed','unavailable') from None
    try:
        obj=json.loads(raw)
        candidate,=obj['candidates']
        if candidate['finishReason']!='STOP' or not isinstance(obj.get('modelVersion'),str) or not obj['modelVersion'].strip():
            raise ValueError
        value=json.loads(''.join(part['text'] for part in candidate['content']['parts'] if not part.get('thought')))
        if not isinstance(value,dict) or key in json.dumps(value,ensure_ascii=False):
            raise ValueError
        usage=obj.get('usageMetadata',{})
        counts={k:usage[k] for k in ('promptTokenCount','candidatesTokenCount','thoughtsTokenCount','totalTokenCount','cachedContentTokenCount') if k in usage}
        if any(type(n) is not int or n<0 for n in counts.values()):
            raise ValueError
        return {'answer':value,'model_version':obj['modelVersion'],'usage':counts}
    except (ValueError,KeyError,TypeError,AttributeError):
        raise GeminiError('Invalid or incomplete Gemini casting response','invalid_response') from None
