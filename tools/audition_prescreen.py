"""Read-only, offline audition triage. Never artistic approval or audio recovery."""
import argparse
import json
from pathlib import Path

from audio_measurements import AudioError, measure
from pipeline_contract import file_sha256, local_path

VERSION = 'audition-technical/1'


def classify(metrics):
    """Conservative investigation thresholds, not audible quality predictions."""
    holds, flags = [], []
    duration = metrics['duration']
    silence = sum(b-a for a,b in metrics['silence'])
    samples = sum(n for _,_,n in metrics['clipping'])
    fraction = samples / (duration*metrics['sample_rate']*metrics['channels'])
    if duration >= .25 and metrics['sample_peak'] == 0:
        holds.append('digital_silence')
    elif silence/duration >= .98:
        flags.append('near_total_silence_or_low_level_context')
    if len(metrics['clipping']) >= 3 and fraction >= .001:
        holds.append('repeated_full_scale_samples')
    elif samples:
        flags.append('isolated_full_scale_samples')
    if any(b-a >= 3 for a,b in metrics['silence']):
        flags.append('long_pause_context')
    if silence/duration >= .5 and not holds:
        flags.append('high_silence_context')
    lufs, peak = metrics['integrated_lufs'], metrics['true_peak_dbtp']
    if lufs is not None and (lufs < -35 or lufs > -8):
        flags.append('extreme_level_context')
    if peak is not None and peak > 0:
        flags.append('true_peak_context')
    return holds, flags


def screen(manifest_path):
    path = Path(manifest_path).resolve()
    if path.stat().st_size > 65536:
        raise ValueError('manifest exceeds 64 KiB')
    manifest_hash = file_sha256(path)
    manifest = json.loads(path.read_text())
    if set(manifest) != {'version','assets'} or manifest['version'] != VERSION:
        raise ValueError('expected audition-technical/1 manifest')
    assets = manifest['assets']
    if not isinstance(assets,list) or not 1 <= len(assets) <= 16:
        raise ValueError('choose 1–16 assets')
    seen, reports, cache = set(), [], {}
    for asset in assets:
        if (not isinstance(asset,dict) or set(asset)-{'container_recovery'} != {'id','raw','review_audio'}
                or not isinstance(asset['id'],str) or not asset['id'].strip()
                or len(asset['id'])>80 or asset['id'] in seen):
            raise ValueError('distinct bounded asset IDs and exact raw/review_audio refs required')
        seen.add(asset['id'])
        findings, flags, measurements = [], [], {}
        for kind in ('raw','review_audio'):
            ref = asset[kind]
            if not isinstance(ref,dict) or set(ref) != {'path','sha256'}:
                raise ValueError('audio refs require path and sha256')
            audio = local_path(path.parent,ref['path'])
            if audio.stat().st_size > 64*1024*1024:
                raise ValueError('asset exceeds 64 MiB; choose an explicitly scoped audition file')
            actual = file_sha256(audio)
            if ref['sha256'] != actual:
                raise ValueError('stale or altered audio reference')
            if actual not in cache:
                try:
                    cache[actual] = dict(status='measured',metrics=measure(audio))
                except AudioError as exc:
                    cache[actual] = dict(status='integrity_hold',error=str(exc),
                        meaning='strict decode/tool failure; not proof of audible corruption')
            result = cache[actual]
            measurements[kind] = result
            if result['status'] != 'measured':
                findings.append(kind+':strict_decode_or_tool_hold')
            else:
                hold, context = classify(result['metrics'])
                findings.extend(kind+':'+h for h in hold)
                flags.extend(kind+':'+f for f in context)
            if file_sha256(audio) != actual:
                raise ValueError('audio changed during measurement')
        if 'container_recovery' in asset:
            ref=asset['container_recovery']
            if not isinstance(ref,dict) or set(ref)!={'path','sha256'}:
                raise ValueError('recovery receipt needs exact path/SHA')
            receipt=local_path(path.parent,ref['path'])
            if receipt.stat().st_size>65536 or file_sha256(receipt)!=ref['sha256']:
                raise ValueError('stale recovery receipt')
            from stream_wav_recovery import verify
            import subprocess
            try:
                record=verify(local_path(path.parent,asset['raw']['path']),local_path(path.parent,asset['review_audio']['path']),json.loads(receipt.read_text()))
            except (OSError,subprocess.SubprocessError) as exc:
                raise ValueError('container recovery verification unavailable; keep technical hold') from exc
            if file_sha256(receipt)!=ref['sha256']:
                raise ValueError('recovery receipt changed during verification')
            if (record['raw_strict_exit']!=0 and measurements['review_audio']['status']=='measured'):
                findings=[f for f in findings if f!='raw:strict_decode_or_tool_hold']
            flags.append('lossless_container_rewrap_provider_completeness_unknown')
        reports.append(dict(**asset,measurements=measurements,holds=findings,context_flags=flags,
            status='technical_hold' if findings else 'technical_pass_requires_hearing',
            artistic_status='not_assessed',next_action='investigate_without_overwriting_raw' if findings else 'independent_artistic_hearing_required'))
    if file_sha256(path) != manifest_hash:
        raise ValueError('manifest changed during measurement')
    return dict(version=VERSION,manifest_sha256=manifest_hash,assets=reports,
        policy='advisory technical triage only; no voice/role approval, dispatch, normalization or recovery',
        thresholds=dict(digital_silence_peak=0,min_silence_duration=.25,near_total_silence_context=.98,
            clipping_windows=3,clipped_sample_fraction=.001,long_pause_seconds=3,
            context_lufs=[-35,-8],context_true_peak_dbtp=0),
        limitations='No breath, pitch, personality, age, content fidelity or artistic fit inference. Raw/derived relation is declared, not authenticated provider or listening provenance.')


def main(argv=None):
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--manifest',required=True)
    args=parser.parse_args(argv)
    try:
        print(json.dumps(screen(args.manifest),ensure_ascii=False,allow_nan=False))
        return 0
    except (ValueError,OSError,KeyError,TypeError) as exc:
        print(json.dumps(dict(status='error',error=str(exc))))
        return 1


if __name__=='__main__':
    raise SystemExit(main())
