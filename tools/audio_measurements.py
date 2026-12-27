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


def _decode(source, sample_rate, channels, log, seams):
    filters = (f"silencedetect=n={SILENCE_DBFS}dB:d={SILENCE_MIN_SECONDS},"
               "ebur128=peak=true:framelog=verbose")
    command = ["ffmpeg", "-nostdin", "-nostats", "-xerror", "-err_detect", "explode",
               "-i", str(source), "-map", "0:a:0", "-af", filters, "-c:a", "pcm_f32le", "-f", "f32le", "-"]
    window_frames = max(1, round(sample_rate * CLIP_WINDOW_SECONDS))
    frame_bytes = channels * 4
    cursor, peak, windows = 0, 0.0, []
    previous = None
    boundaries = {round(t * sample_rate): t for t in seams}
    jumps = {}
    pending = iter(sorted(boundaries))
    boundary = next(pending, None)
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
                    while boundary is not None and boundary < cursor + frame_count:
                        offset = (boundary - cursor) * channels
                        before = samples[offset - channels:offset] if offset else previous
                        if before:
                            jumps[boundaries[boundary]] = max(abs(a - b) for a, b in
                                                              zip(before, samples[offset:offset + channels]))
                        boundary = next(pending, None)
                    previous = samples[-channels:]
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
    return cursor / sample_rate, peak, windows, jumps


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


def measure(source, seams=()):
    sample_rate, channels = _format(source)
    with tempfile.TemporaryFile() as log:
        duration, peak, clipping, jumps = _decode(source, sample_rate, channels, log, seams)
        silence, loudness, true_peak, version = _read_log(log, duration)
    return {"duration": duration, "sample_rate": sample_rate, "channels": channels,
            "integrated_lufs": loudness, "true_peak_dbtp": true_peak,
            "sample_peak": peak, "seam_jumps": jumps, "clipping": clipping, "silence": silence, "ffmpeg_version": version}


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


def pitch_profile(clip):
    """Estimate F0 on voiced 40 ms windows of a mono 16 kHz PCM extraction."""
    import wave
    import numpy as np

    pitch, levels = [], []
    with wave.open(str(clip), "rb") as wav:
        if (wav.getframerate(), wav.getnchannels(), wav.getsampwidth()) != (16000, 1, 2):
            raise AudioError("pitch analysis requires 16 kHz mono PCM16")
        while raw := wav.readframes(640):
            samples = np.frombuffer(raw, dtype="<i2").astype(float)
            if samples.size < 640:
                break
            samples -= samples.mean()
            rms = samples.std()
            if rms < 100:
                continue
            levels.append(float(rms))
            ac = np.fft.irfft(np.abs(np.fft.rfft(samples, n=2048)) ** 2)[:640]
            peaks = np.flatnonzero((ac[40:247] >= ac[39:246]) & (ac[40:247] > ac[41:248])) + 40
            if peaks.size:
                lag = peaks[ac[peaks].argmax()]
                if ac[lag] >= .45 * ac[0]:
                    pitch.append(16000 / lag)
    low, mid, high = np.percentile(pitch, [10, 50, 90]).round(2).tolist() if pitch else (None,) * 3
    active_level = round(float(20 * np.log10(np.median(levels) / 32768)), 2) if levels else None
    return {"active_rms_dbfs": active_level, "active_frames": len(levels),
            "voiced_frames": len(pitch), "f0_median_hz": mid, "f0_p10_hz": low, "f0_p90_hz": high}
