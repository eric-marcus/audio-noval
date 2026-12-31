"""Explicit lossless container recovery of observed streamed PCM; never completeness/approval."""
import argparse
import io
import json
from pathlib import Path
import struct
import subprocess
import tempfile
import wave
from pipeline_contract import sha256

VERSION='stream-wav-recovery/1'
LIMIT=64*1024*1024


def payload(raw):
    if not 44<=len(raw)<=LIMIT or raw[:4]!=b'RIFF' or raw[8:12]!=b'WAVE' or struct.unpack_from('<I',raw,4)[0]!=0xffffff8a:
        raise ValueError('unsupported streaming RIFF signature/length; no generic repair')
    pos=12;fmt=None;ancillary=[]
    while pos+8<=len(raw):
        name,size=struct.unpack_from('<4sI',raw,pos);pos+=8
        if name==b'data':
            if fmt is None or size!=0xffffff00:
                raise ValueError('expected observed open-ended data sentinel after PCM fmt')
            pcm=raw[pos:]
            if not pcm or len(pcm)%fmt[4]:raise ValueError('empty or incomplete PCM frame; refuse truncation repair')
            return pcm,dict(sample_rate=fmt[2],channels=fmt[1],sample_width=2,data_offset=pos,
                            ancillary=ancillary,frames=len(pcm)//fmt[4],pcm_bytes=len(pcm),pcm_sha256=sha256(pcm))
        if size>len(raw)-pos or size%2 and pos+size==len(raw):
            raise ValueError('truncated chunk/header')
        chunk=raw[pos:pos+size]
        if name==b'fmt ' and fmt is None and not ancillary:
            if size!=16:raise ValueError('unsupported extended PCM format')
            fmt=struct.unpack('<HHIIHH',chunk)
            if fmt!=(1,1,44100,88200,2,16):raise ValueError('only observed PCM16 mono 44100 format is supported')
        elif name==b'fshw' and fmt is not None and not ancillary:
            ancillary.append(dict(id='fshw',bytes=size,sha256=sha256(chunk)))
        else:raise ValueError('unsupported or duplicate pre-data chunk')
        pos+=size+(size%2)
    raise ValueError('missing data chunk')


def canonical(pcm):
    output=io.BytesIO()
    with wave.open(output,'wb') as w:
        w.setparams((1,2,44100,0,'NONE','not compressed'));w.writeframes(pcm)
    return output.getvalue()


def decoded(path,strict):
    cmd=['ffmpeg','-nostdin','-v','error']
    if strict:cmd+=['-xerror','-err_detect','explode']
    cmd+=['-i',str(path),'-map','0:a:0','-c:a','pcm_s16le','-f','s16le','-']
    result=subprocess.run(cmd,capture_output=True,timeout=30)
    return result.returncode,result.stdout


def proof(raw,wrapped):
    pcm,info=payload(raw)
    if wrapped!=canonical(pcm):raise ValueError('derivative is not exact canonical lossless PCM rewrap')
    with tempfile.TemporaryDirectory() as directory:
        original=Path(directory)/'raw.wav';output=Path(directory)/'canonical.wav'
        original.write_bytes(raw);output.write_bytes(wrapped)
        code,actual=decoded(original,False)
        if code or actual!=pcm:raise ValueError('lenient decoder does not prove exact physical PCM bytes')
        raw_strict,_=decoded(original,True)
        code,actual=decoded(output,True)
        if code or actual!=pcm:raise ValueError('strict canonical decode differs from physical PCM')
    decoder_version=subprocess.run(['ffmpeg','-version'],capture_output=True,check=True,timeout=10).stdout.splitlines()[0].decode('utf-8','replace')
    return dict(decoder_version=decoder_version,version=VERSION,raw_sha256=sha256(raw),canonical_sha256=sha256(wrapped),**info,
                raw_strict_exit=raw_strict,canonical_strict_exit=0,
                provider_completeness='unknown',approval='none',meaning='equal available PCM bytes only; upstream completion/content/hearing not certified')


def verify(raw_path,canonical_path,record):
    raw=bounded_read(raw_path);wrapped=bounded_read(canonical_path)
    if record!=proof(raw,wrapped):raise ValueError('stale or altered streamed WAV recovery proof')
    return record


def bounded_read(path):
    path=Path(path)
    if path.stat().st_size>LIMIT:raise ValueError('WAV exceeds recovery byte bound')
    with path.open('rb') as f:raw=f.read(LIMIT+1)
    if len(raw)>LIMIT:raise ValueError('WAV exceeds recovery byte bound')
    return raw


def recover(raw_path,expected_sha,output_dir):
    raw=bounded_read(raw_path)
    if sha256(raw)!=expected_sha:raise ValueError('raw SHA changed')
    pcm,_=payload(raw);wrapped=canonical(pcm);record=proof(raw,wrapped)
    if sha256(bounded_read(raw_path))!=expected_sha:raise ValueError('raw changed during recovery')
    directory=Path(output_dir)
    directory.mkdir(mode=0o700)  # Deliberately exclusive; never replace originals/results.
    with (directory/'canonical.wav').open('xb') as f:f.write(wrapped)
    with (directory/'recovery.json').open('x') as f:json.dump(record,f,ensure_ascii=False,indent=2)
    return record


def main(argv=None):
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--raw',required=True);parser.add_argument('--raw-sha256',required=True)
    parser.add_argument('--output-dir',required=True,help='new private directory; must not exist')
    args=parser.parse_args(argv)
    try:
        print(json.dumps(recover(args.raw,args.raw_sha256,args.output_dir)));return 0
    except (ValueError,OSError,subprocess.SubprocessError) as exc:
        print(json.dumps(dict(status='held',error=str(exc))));return 1


if __name__=='__main__':raise SystemExit(main())
