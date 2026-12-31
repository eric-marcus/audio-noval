"""Explicit raised-cosine manual gain experiment. Linear v1 is never reinterpreted."""
import argparse
import json
import math
from pathlib import Path
import struct
import interval_gain as linear
from pipeline_contract import sha256

VERSION='interval-gain-cosine/1'


def transform(raw,recipe):
    linear.require(isinstance(recipe,dict) and recipe.get('schema_version')==VERSION,'explicit raised-cosine recipe version required; no migration')
    # Reuse the unchanged v1 format/range/protection validation, on a copy.
    # Its temporary linear result is discarded, never returned as this derivative.
    _,proof=linear.transform(raw,dict(recipe,schema_version=linear.VERSION))
    offset,frames=linear.pcm_info(raw);out=bytearray(raw)
    for row in recipe['intervals']:
        if row['gain_db']==0:continue
        start,end,ramp=row['start_frame'],row['end_frame'],row['ramp_frames']
        floor=10**(row['gain_db']/20)
        step=math.pi/(ramp-1)
        for frame in range(start,end):
            edge=min(frame-start,end-1-frame)
            if edge>=ramp-1:weight=1.0
            else:weight=0.5-0.5*math.cos(edge*step)
            factor=1-(1-floor)*weight
            sample=struct.unpack_from('<h',raw,offset+frame*2)[0]
            struct.pack_into('<h',out,offset+frame*2,round(sample*factor))
    derived=bytes(out)
    # Independent assertions for the actual returned cosine result.
    cursor=0
    for row in recipe['intervals']:
        a,b=offset+row['start_frame']*2,offset+row['end_frame']*2
        linear.require(derived[cursor:a]==raw[cursor:a],'cosine untouched-byte invariant failed');cursor=b
    linear.require(len(derived)==len(raw) and derived[cursor:]==raw[cursor:],'cosine length/tail invariant failed')
    proof.update(schema_version=VERSION,output_sha256=sha256(derived),
        output_pcm_sha256=sha256(derived[offset:offset+frames*2]),
        arithmetic='binary64 endpoint-inclusive raised cosine; symmetric; Python round ties-to-even')
    return derived,proof


def experiment(source,recipe_path,output_dir):
    source=Path(source);recipe_path=Path(recipe_path)
    raw=linear.bounded_read(source,linear.LIMIT);recipe_bytes=linear.bounded_read(recipe_path,128*1024)
    derived,record=transform(raw,json.loads(recipe_bytes))
    linear.require(linear.bounded_read(source,linear.LIMIT)==raw and linear.bounded_read(recipe_path,128*1024)==recipe_bytes,'input changed during processing')
    record.update(recipe_sha256=sha256(recipe_bytes),input_path=str(source.resolve()),recipe_path=str(recipe_path.resolve()))
    directory=Path(output_dir);directory.mkdir(mode=0o700)
    for name,data in (('derived.wav',derived),('recipe.json',recipe_bytes),
                      ('provenance.json',json.dumps(record,ensure_ascii=False,indent=2).encode())):
        with (directory/name).open('xb') as f:f.write(data)
    return record


def main(argv=None):
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--experimental',action='store_true',required=True)
    parser.add_argument('--input',required=True);parser.add_argument('--recipe',required=True)
    parser.add_argument('--output-dir',required=True,help='new private directory only')
    args=parser.parse_args(argv)
    try:
        print(json.dumps(experiment(args.input,args.recipe,args.output_dir)));return 0
    except (ValueError,OSError,struct.error) as exc:
        print(json.dumps(dict(status='held',error=str(exc))));return 1


if __name__=='__main__':raise SystemExit(main())
