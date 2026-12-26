"""Offline acoustic comparisons. These proxies never enable a delivery cue."""
import csv
import io
import tempfile
import wave
from pathlib import Path
from statistics import median

from audio_measurements import extract, measure, pitch_profile
from pipeline_contract import atomic_write, local_path, write_json
from preproduction import relative


def features(audio):
    import numpy as np

    with tempfile.TemporaryDirectory() as tmp:
        # Fish streams WAV containers with placeholder lengths. Preserve the
        # original bytes and use a seekable copy of the same PCM for FFmpeg.
        source = Path(tmp) / "source.wav"
        from benchmark_listening import playable
        source.write_bytes(playable(audio.read_bytes()))
        stats = measure(source)
        clip = Path(tmp) / "speech.wav"
        extract(source, clip, 0, stats["duration"])
        pitch = pitch_profile(clip)
        with wave.open(str(clip), "rb") as wav:
            pcm = np.frombuffer(wav.readframes(wav.getnframes()), dtype="<i2").astype(float)
    # Keep the longest internal quiet interval separate from lead-in and tail.
    rms = np.sqrt(np.mean(pcm[:len(pcm)//160*160].reshape(-1, 160)**2, axis=1))
    active = np.flatnonzero(rms > max(100, rms.max() * .025))
    if len(active) < 2:
        raise ValueError("too little active speech for benchmark")
    gaps = np.diff(active) - 1
    return {"duration": round(stats["duration"], 3), "lufs": stats["integrated_lufs"],
            "active_s": len(active) / 100, "span_s": int(active[-1] - active[0] + 1) / 100,
            "gap_s": int(max(gaps)) / 100, "f0_hz": pitch["f0_median_hz"],
            "f0_range_hz": round(pitch["f0_p90_hz"] - pitch["f0_p10_hz"], 2) if pitch["voiced_frames"] else None,
            "voiced_s": pitch["voiced_frames"] * .04, "clipped": bool(stats["clipping"])}


def measure_trials(project, folder, rows, clips, result):
    measurements, groups = [], {}
    for row in rows:
        audio = clips[row["key"]]["audio"]
        path = local_path(project.root, audio["path"])
        values = features(path)
        measurements.append({**row, **values, **audio})
        if row["control"] == "plain":
            baseline = values
        deltas = groups.setdefault(row["control"], {})
        for key in ("span_s", "active_s", "gap_s", "lufs", "f0_hz", "f0_range_hz", "voiced_s"):
            if values[key] is not None and baseline[key] is not None:
                deltas.setdefault(key, []).append(round(values[key] - baseline[key], 3))
    table = {name: {k: {"median": round(median(v), 3), "paired_deltas": v} for k, v in group.items()}
             for name, group in groups.items()}
    data = io.StringIO()
    writer = csv.DictWriter(data, fieldnames=list(measurements[0]))
    writer.writeheader()
    writer.writerows(measurements)
    atomic_write(folder / "measurements.csv", data.getvalue().encode("utf-8-sig"))
    write_json(folder / "paired-deltas.json", table)
    result["artifacts"].update(measurements=relative(project, folder / "measurements.csv"),
                               paired_deltas=relative(project, folder / "paired-deltas.json"))
    from benchmark_report import write_report
    write_report(project, folder, measurements, table, result)
