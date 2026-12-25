"""Measurements and clip extraction from the decoded final audiobook mix."""

import array
import json
import math
import re
import subprocess
import sys
import tempfile
from pathlib import Path


SILENCE_DBFS = -50
SILENCE_MIN_SECONDS = 0.25
CLIP_LEVEL = 0.9999
CLIP_WINDOW_SECONDS = 0.1


class AudioError(RuntimeError):
    pass


def _format(source):
    try:
        reply = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "a:0",
            "-show_entries", "stream=sample_rate,channels", "-of", "json", str(source)],
            check=True, capture_output=True, timeout=30)
        audio = json.loads(reply.stdout)["streams"][0]
        sample_rate, channels = int(audio["sample_rate"]), int(audio["channels"])
        if not 0 < sample_rate <= 768000 or not 0 < channels <= 64:
            raise ValueError
        return sample_rate, channels
    except FileNotFoundError:
        raise AudioError("ffprobe is required for objective audio checks") from None
    except (subprocess.SubprocessError, OSError, ValueError, KeyError, IndexError, TypeError):
        raise AudioError("ffprobe could not identify a decodable audio stream") from None


def _decode(source, sample_rate, channels, log):
    filters = (f"silencedetect=n={SILENCE_DBFS}dB:d={SILENCE_MIN_SECONDS},"
               "ebur128=peak=true:framelog=verbose")
    command = ["ffmpeg", "-nostdin", "-nostats", "-xerror", "-err_detect", "explode",
               "-i", str(source), "-map", "0:a:0", "-af", filters, "-c:a", "pcm_f32le", "-f", "f32le", "-"]
    window_frames = max(1, round(sample_rate * CLIP_WINDOW_SECONDS))
    frame_bytes = channels * 4
    cursor, peak, windows = 0, 0.0, []
    try:
        with subprocess.Popen(command, stdout=subprocess.PIPE, stderr=log) as decoder:
            try:
                while raw := decoder.stdout.read(window_frames * frame_bytes):
                    if len(raw) % frame_bytes:
                        raise AudioError("FFmpeg produced incomplete PCM frames")
                    frame_count = len(raw) // frame_bytes
                    samples = array.array("f")
                    samples.frombytes(raw)
                    if sys.byteorder != "little":
                        samples.byteswap()
                    window_peak = max(max(samples), -min(samples))
                    if not math.isfinite(window_peak) or not math.isfinite(sum(samples)):
                        raise AudioError("FFmpeg produced nonfinite samples")
                    peak = max(peak, window_peak)
                    if window_peak >= CLIP_LEVEL:
                        count, first, last = 0, None, None
                        for position, value in enumerate(samples):
                            if abs(value) >= CLIP_LEVEL:
                                frame = cursor + position // channels
                                if first is None:
                                    first = frame
                                last = frame
                                count += 1
                        windows.append((first / sample_rate, (last + 1) / sample_rate, count))
                    cursor += frame_count
            except BaseException:
                decoder.kill()
                raise
            if decoder.wait() or not cursor:
                raise AudioError("FFmpeg could not decode the complete audio stream")
    except FileNotFoundError:
        raise AudioError("ffmpeg is required for objective audio checks") from None
    except OSError:
        raise AudioError("FFmpeg objective audio checks could not run") from None
    return cursor / sample_rate, peak, windows


def _read_log(log, duration):
    silence, start, loudness, true_peak, version = [], None, None, None, None
    events = re.compile(r"silence_(start|end):\s*(-?[\d.e+\-]+)")
    measurement = re.compile(r"^\s*(I|Peak):\s*(-?\d+(?:\.\d+)?)\s+(?:LUFS|dBFS)")
    log.seek(0)
    for raw in log:
        line = raw.decode("utf-8", "replace")
        if line.startswith("ffmpeg version "):
            version = line.split(maxsplit=3)[2]
        if event := events.search(line):
            time = min(duration, max(0.0, float(event[2])))
            if event[1] == "start":
                start = time
            elif start is not None:
                if time > start:
                    silence.append((start, time))
                start = None
        if match := measurement.search(line):
            if match[1] == "I":
                loudness = float(match[2])
            else:
                true_peak = float(match[2])
    if start is not None and start < duration:
        silence.append((start, duration))
    return silence, loudness, true_peak, version


def measure(source):
    sample_rate, channels = _format(source)
    with tempfile.TemporaryFile() as log:
        duration, peak, clipping = _decode(source, sample_rate, channels, log)
        silence, loudness, true_peak, version = _read_log(log, duration)
    return {"duration": duration, "sample_rate": sample_rate, "channels": channels,
            "integrated_lufs": loudness, "true_peak_dbtp": true_peak,
            "sample_peak": peak, "clipping": clipping, "silence": silence, "ffmpeg_version": version}


def extract(source, output, start, end):
    """Create an actual mono 16 kHz PCM clip and return its exact WAV duration."""
    import wave

    if not (math.isfinite(start) and math.isfinite(end) and 0 <= start < end):
        raise AudioError("invalid audio clip time range")
    try:
        subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-xerror", "-y", "-ss", f"{start:.6f}",
            "-i", str(source), "-t", f"{end - start:.6f}", "-map", "0:a:0", "-ac", "1", "-ar", "16000",
            "-c:a", "pcm_s16le", str(Path(output))], check=True, capture_output=True, timeout=120)
        with wave.open(str(output), "rb") as clip:
            duration = clip.getnframes() / clip.getframerate()
        if duration <= 0 or abs(duration - (end - start)) > 0.03:
            raise ValueError
        return duration
    except (subprocess.SubprocessError, OSError, ValueError, EOFError, wave.Error):
        raise AudioError("FFmpeg could not extract the requested clip from the final audio") from None
