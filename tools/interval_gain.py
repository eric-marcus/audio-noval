"""Default-off reviewer-marked PCM attenuation experiment; no detection or approval."""
import argparse
import json
import math
import struct
from pathlib import Path

from pipeline_contract import sha256

VERSION='interval-gain/1'
LIMIT=16*1024*1024


def require(condition,message):
    if not condition:raise ValueError(message)


def text(value):
    return isinstance(value,str) and 0<len(value.strip())<=800


def pcm_info(raw):
    require(44<=len(raw)<=LIMIT and raw[:4]==b'RIFF' and raw[8:12]==b'WAVE','bounded RIFF WAV required')
    require(struct.unpack_from('<I',raw,4)[0]==len(raw)-8,'incomplete/streamed RIFF held; no implicit recovery')
    pos=12;fmt=None;data=None
    while pos<len(raw):
        require(pos+8<=len(raw),'truncated chunk header')
        name,size=struct.unpack_from('<4sI',raw,pos);pos+=8
        require(pos+size+(size%2)<=len(raw),'incomplete WAV chunk')
        if name==b'fmt ':
            require(fmt is None and size==16,'one plain PCM fmt required')
            fmt=struct.unpack_from('<HHIIHH',raw,pos)
        elif name==b'data':
            require(data is None,'one data chunk required')
            data=(pos,size)
        pos+=size+(size%2)
    require(fmt==(1,1,44100,88200,2,16) and data is not None,'only PCM16 mono 44100 supported; no resampling')
    offset,size=data
    require(0<size<=44100*2*120 and size%2==0,'complete frames and at most 120 seconds required')
    return offset,size//2


def transform(raw,recipe):
    offset,frames=pcm_info(raw)
    require(isinstance(recipe,dict) and set(recipe)=={'schema_version','input_sha256','reviewer','reason','intervals','protected_ranges'},'exact manual recipe fields required')
    require(recipe['schema_version']==VERSION and recipe['input_sha256']==sha256(raw),'stale input or recipe version')
    require(text(recipe['reviewer']) and text(recipe['reason']),'actual marker reviewer and reason required; not authentication')
    intervals=recipe['intervals'];protected=recipe['protected_ranges']
    require(isinstance(intervals,list) and len(intervals)<=64 and isinstance(protected,list) and len(protected)<=128,'bounded explicit interval/protected lists required')
    def bounds(row,fields):
        require(isinstance(row,dict) and set(row)==fields and text(row['reason']),'exact marked range fields/reason required')
        start,end=row['start_frame'],row['end_frame']
        require(type(start) is int and type(end) is int and 0<=start<end<=frames,'range outside exact input frames')
        return start,end
    protected_bounds=[bounds(r,{'start_frame','end_frame','reason'}) for r in protected]
    cursor=0;out=bytearray(raw)
    for row in intervals:
        start,end=bounds(row,{'start_frame','end_frame','gain_db','ramp_frames','reason'})
        require(start>=cursor,'edit ranges must be ordered/nonoverlapping');cursor=end
        require(not any(start<b and a<end for a,b in protected_bounds),'edit touches protected speech/artistic breath range')
        db,ramp=row['gain_db'],row['ramp_frames']
        require(type(db) in (int,float) and math.isfinite(db) and -12<=db<=0,'only bounded attenuation -12..0 dB permitted')
        require(type(ramp) is int and 2<=ramp and 2*ramp<=end-start,'two nonoverlapping ramps of at least two frames required')
        if db==0:continue
        floor=10**(db/20)
        for frame in range(start,end):
            edge=min(frame-start,end-1-frame)
            factor=1-(1-floor)*min(1,edge/(ramp-1))
            sample=struct.unpack_from('<h',raw,offset+frame*2)[0]
            struct.pack_into('<h',out,offset+frame*2,round(sample*factor))
    derived=bytes(out)
    # The file/container and every untargeted sample are retained verbatim.
    cursor=0
    for row in intervals:
        a,b=offset+row['start_frame']*2,offset+row['end_frame']*2
        require(derived[cursor:a]==raw[cursor:a],'internal untouched-byte invariant failed');cursor=b
    require(derived[cursor:]==raw[cursor:] and len(derived)==len(raw),'internal length/unchanged tail invariant failed')
    return derived,dict(schema_version=VERSION,input_sha256=sha256(raw),output_sha256=sha256(derived),
        input_pcm_sha256=sha256(raw[offset:offset+frames*2]),output_pcm_sha256=sha256(derived[offset:offset+frames*2]),
        sample_rate=44100,channels=1,sample_width=2,frames=frames,data_offset=offset,
        duration_seconds=frames/44100,untouched_bytes_equal=True,timing_unchanged=True,
        operation='manual interval gain attenuation; not synthesis prompt or breath detection',
        phonetic_integrity='not_assessed',artistic_review='required',provider_completeness='not_assessed',
        production_approved=False,casting_approval=False)


def bounded_read(path,limit):
    with Path(path).open('rb') as f:raw=f.read(limit+1)
    require(len(raw)<=limit,'input file exceeds bound')
    return raw


def experiment(source,recipe_path,output_dir):
    source=Path(source);recipe_path=Path(recipe_path)
    raw=bounded_read(source,LIMIT);recipe_bytes=bounded_read(recipe_path,128*1024)
    recipe=json.loads(recipe_bytes)
    derived,record=transform(raw,recipe)
    require(bounded_read(source,LIMIT)==raw and bounded_read(recipe_path,128*1024)==recipe_bytes,'input changed during processing')
    record.update(recipe_sha256=sha256(recipe_bytes),input_path=str(source.resolve()),recipe_path=str(recipe_path.resolve()))
    directory=Path(output_dir)
    directory.mkdir(mode=0o700)  # Exclusive: cannot replace any original or prior experiment.
    for name,data in (('derived.wav',derived),('recipe.json',recipe_bytes),
                      ('provenance.json',json.dumps(record,ensure_ascii=False,indent=2).encode())):
        with (directory/name).open('xb') as f:f.write(data)
    return record


def main(argv=None):
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--experimental',action='store_true',required=True)
    parser.add_argument('--input',required=True);parser.add_argument('--recipe',required=True)
    parser.add_argument('--output-dir',required=True,help='new directory; must not exist')
    args=parser.parse_args(argv)
    try:
        print(json.dumps(experiment(args.input,args.recipe,args.output_dir)));return 0
    except (ValueError,OSError,struct.error) as exc:
        print(json.dumps(dict(status='held',error=str(exc))));return 1


if __name__=='__main__':raise SystemExit(main())
