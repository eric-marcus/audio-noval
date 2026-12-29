"""Offline bounded writer proposals. No dispatch, native plan publication or rendering."""
import argparse
import copy
import json
import math

from execution_control import digest
from pipeline_contract import Project, read_json, write_json
from precast import validate_packet


def require(condition, message):
    if not condition:
        raise ValueError(message)


def prepare(project, baseline, targets):
    validate_packet(project, baseline)
    require(not baseline.get('allow_unresolved'), 'partial PRECAST is diagnostic only')
    require(isinstance(targets,list) and 0 < len(targets) <= 10 and len(set(targets)) == len(targets), 'select 1..10 distinct source targets')
    available, contexts = {}, {}
    for chapter in baseline['chapters']:
        for scene in chapter['scenes']:
            for segment in scene['segments']:
                key=chapter['chapter_id']+'/'+segment['id']
                available[key]=dict(segment, chapter_id=chapter['chapter_id'], scene_id=scene['id'])
            contexts[chapter['chapter_id']+'/'+scene['id']]=dict(source_range=scene['source_range'], beat_ids=scene['beat_ids'])
    require(set(targets) <= set(available), 'target outside immutable baseline')
    selected={key:available[key] for key in targets}
    scenes={s['chapter_id']+'/'+s['scene_id'] for s in selected.values()}
    require(len(scenes)<=3, 'select at most three scenes')
    from preproduction import load_chapter
    for key in scenes:
        chapter_id,_=key.split('/',1)
        doc,_=load_chapter(project,project.chapter(chapter_id))
        wanted=[s['source_span']['line'] for s in selected.values() if s['chapter_id']+'/'+s['scene_id']==key]
        contexts[key]['director']=[dict(beat_id=b['id'], event=b['event'], emotion=b['emotion'], tension=b['tension'],
            turn_line=b.get('scene',{}).get('turn_line'), shift=b.get('scene',{}).get('shift'),
            cues=[r for r in b.get('scene',{}).get('roles',[]) if any(abs(r['line']-n)<=2 for n in wanted)])
            for b in doc['beats'] if b['id'] in contexts[key]['beat_ids']]
    packet=dict(version='writer-handoff/1', status='proposals_only', baseline_sha256=digest(baseline),
        project_sha256=digest(project.data), targets=selected, contexts={k:contexts[k] for k in sorted(scenes)},
        oralization_enabled=bool(project.data.get('dialogue_particles',False)),
        gates='Not a native writer plan. Locked Bible, voice-specific S3 evidence, native import and independent QA remain required.')
    require(len(json.dumps(packet,ensure_ascii=False))<=12000,'handoff exceeds 12000 characters; select fewer targets')
    return packet


def validate(project,baseline,packet):
    require(packet==prepare(project,baseline,list(packet['targets'])), 'stale or altered writer handoff')


def request(packet, previous=None):
    policy=dict(oralization_enabled=packet['oralization_enabled'],
        output_fields=['text','particle','performance_intent'],
        instructions='Writer supplies literary intent. Keep exact source unless existing narrow particle policy authorizes an edit. Unchanged text is valid. Do not infer missing context or future knowledge; hold/request bounded evidence if needed. Never change speaker/mode/identity. Proposals only; no delivery/voice/render authorization.')
    if previous is None:
        return dict(policy=policy,packet_sha256=digest(packet), targets=packet['targets'], contexts=packet['contexts'], feedback={}, parent=None)
    require(previous['packet_sha256']==digest(packet) and previous['status']=='reviewed', 'review prior attempt before feedback')
    frozen=copy.deepcopy(previous); verdict=frozen.pop('review'); frozen['status']='awaiting_independent_review'
    for key in frozen['request']['targets']: frozen['decisions'][key]=dict(decision='pending',reason='needs independent review')
    require(digest(frozen)==verdict['target'], 'reviewed proposals changed; do not regenerate approved work')
    rejected={k:v for k,v in previous['decisions'].items() if v['decision']=='reject'}
    require(bool(rejected), 'no rejected targets; retain approved work')
    scenes={packet['targets'][k]['chapter_id']+'/'+packet['targets'][k]['scene_id'] for k in rejected}
    return dict(policy=policy,packet_sha256=digest(packet), targets={k:packet['targets'][k] for k in rejected},
        contexts={k:v for k,v in packet['contexts'].items() if k in scenes},feedback=rejected,parent=digest(previous))


def record(project,baseline,packet,req,attempt,previous=None):
    validate(project,baseline,packet)
    require(req==request(packet,previous), 'altered feedback scope or parent')
    require(set(attempt)=={'author','model','dispatch_id','outcome','elapsed_seconds','usage','receipt','raw_response','proposals'}, 'strict attempt fields required')
    require(all(isinstance(attempt[k],str) and attempt[k].strip() for k in ('author','model','dispatch_id')), 'actual dispatch provenance required')
    require(attempt['outcome'] in ('success','unknown','not_dispatched'), 'unknown dispatch must remain unknown')
    require(type(attempt['elapsed_seconds']) in (int,float) and math.isfinite(attempt['elapsed_seconds']) and attempt['elapsed_seconds']>=0, 'measured elapsed required')
    usage=attempt['usage']
    require(isinstance(usage,dict) and set(usage)=={'input_tokens','output_tokens','reasoning_tokens'}, 'explicit usage or null fields required')
    require(all(v is None or type(v) is int and v>=0 for v in usage.values()), 'invalid measured tokens')
    receipt=attempt['receipt']
    if receipt is not None:
        from precast import bound_bytes
        bound_bytes(project,receipt)
    if previous is not None:
        require(attempt['dispatch_id']!=previous['attempt']['dispatch_id'], 'revision needs its own actual dispatch receipt')
    proposals=attempt['proposals']
    if attempt['outcome']!='success':
        require(not proposals and attempt['raw_response'] is None,'unconfirmed dispatch cannot publish proposals')
    else:
        require(receipt is not None and isinstance(proposals,dict) and set(proposals)==set(req['targets']), 'success needs receipt and exact scoped proposals')
        from precast import bound_bytes, unique_object
        require(attempt['raw_response'] is not None, 'immutable raw structured writer output required')
        require(json.loads(bound_bytes(project,attempt['raw_response']).decode('utf-8-sig'), object_pairs_hook=unique_object)==dict(proposals=proposals), 'raw writer output differs from proposals')
        for key,row in proposals.items():
            require(isinstance(row,dict) and set(row)=={'text','particle','performance_intent'}, 'proposal fields cannot change speaker/mode/identity')
            require(isinstance(row['performance_intent'],str) and 0<len(row['performance_intent'])<=800 and row['performance_intent'].isprintable(), 'bounded writer intent required')
            segment=packet['targets'][key]
            require(isinstance(row['text'],str) and 0<len(row['text'])<=2000, 'bounded text required')
            original=segment['text']
            if row['text']==original:
                require(row['particle'] is None,'unchanged source needs no particle')
            else:
                from dialogue_particles import validate_dialogue
                from render_listening import validate_generated_particles
                require(packet['oralization_enabled'] and segment['mode']=='dialogue' and isinstance(row['particle'],dict), 'oralization default off; source must otherwise remain exact')
                require(row['particle'].get('original')==original,'particle must retain exact immutable original')
                chapter=project.chapter(segment['chapter_id'])
                edit=dict(speaker=segment['speaker'],text=row['text'],particle=row['particle'])
                validate_dialogue({'scenes':[dict(id='sc0001',segments=[edit])]}, project.source(chapter)[1],True)
                validate_generated_particles(project,[edit])
    merged=copy.deepcopy(previous['proposals']) if previous else {}
    merged.update(copy.deepcopy(proposals))
    decisions=copy.deepcopy(previous['decisions']) if previous else {}
    for key in req['targets']: decisions[key]=dict(decision='pending',reason='needs independent review')
    result=dict(decisions=decisions,packet_sha256=digest(packet),request=copy.deepcopy(req),attempt=copy.deepcopy(attempt),
                proposals=merged,status='awaiting_independent_review' if attempt['outcome']=='success' else 'dispatch_'+attempt['outcome'])

    result['integrity']=digest(result)
    return result


def review(candidate, verdict):
    require(candidate.get('integrity')==digest({k:v for k,v in candidate.items() if k!='integrity'}), 'altered candidate')
    require(candidate['status']=='awaiting_independent_review','unknown dispatch cannot be retried or reviewed as success')
    require(set(verdict)=={'target','reviewer','targets'} and verdict['target']==digest(candidate), 'review binds exact candidate')
    require(isinstance(verdict['reviewer'],str) and verdict['reviewer'].strip() and verdict['reviewer'].strip().casefold()!=candidate['attempt']['author'].strip().casefold(), 'distinct independent reviewer required')
    require(set(verdict['targets'])==set(candidate['request']['targets']), 'review exact revised targets only')
    for row in verdict['targets'].values():
        require(set(row)=={'decision','reason'} and row['decision'] in ('accept','reject') and isinstance(row['reason'],str) and 0<len(row['reason'].strip())<=800,'explicit per-target semantic feedback required')
    decisions=copy.deepcopy(candidate['decisions']); decisions.update(copy.deepcopy(verdict['targets']))
    return dict(candidate, decisions=decisions,status='reviewed',review=copy.deepcopy(verdict))


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('command',choices=['prepare','request','record','review'])
    parser.add_argument('--project',required=True);parser.add_argument('--baseline',required=True)
    for key in ('packet','targets','previous','request','attempt','candidate','review','output'):parser.add_argument('--'+key)
    args=parser.parse_args(); project=Project(args.project)
    from pipeline_contract import local_path
    def read(key):return read_json(local_path(project.root,getattr(args,key)))
    baseline=read('baseline')
    if args.command=='prepare':result=prepare(project,baseline,read('targets'))
    else:
        packet=read('packet');validate(project,baseline,packet)
        previous=read('previous') if args.previous else None
        if args.command=='request':result=request(packet,previous)
        elif args.command=='record':result=record(project,baseline,packet,read('request'),read('attempt'),previous)
        else:result=review(read('candidate'),read('review'))
    write_json(local_path(project.root,args.output),result)

if __name__=='__main__':main()
