"""Bounded global artistic direction; never establishes local facts, casting or readiness."""
import argparse
import json
from execution_control import digest
from pipeline_contract import Project, local_path, read_json, sha256, write_json


def require(ok,message):
    if not ok:raise ValueError(message)

def checked(project,ref):
    require(isinstance(ref,dict) and set(ref)=={'path','sha256'},'exact brief input reference required')
    path=local_path(project.root,ref['path']);require(path.stat().st_size<=48000,'brief input exceeds bounded size')
    raw=path.read_bytes();require(sha256(raw)==ref['sha256'],'stale artistic brief/input SHA')
    return json.loads(raw)

def source_ok(project,chapter_id,key):
    chapter=project.chapter(chapter_id);raw,text=project.source(chapter)
    require(sha256(raw)==key,'brief source changed')
    return text.splitlines()

def prepare(project,refs):
    require(isinstance(refs,list) and 0<len(refs)<=8,'use 1..8 bounded reading notes, not whole-book raw text')
    notes=[]
    for ref in refs:
        note=checked(project,ref)
        require(set(note) in ({'chapter_id','source_sha256','summary','uncertainties'},{'sources','summary','uncertainties'}),'expected provisional macro reading note')
        bindings=note.get('sources',[{k:note[k] for k in ('chapter_id','source_sha256')}] if 'chapter_id' in note else [])
        require(isinstance(bindings,list) and 0<len(bindings)<=256,'bounded source coverage manifest required')
        ids=[]
        for binding in bindings:
            require(set(binding)=={'chapter_id','source_sha256'},'source binding schema')
            source_ok(project,binding['chapter_id'],binding['source_sha256']);ids.append(binding['chapter_id'])
        require(len(ids)==len(set(ids)),'duplicate source coverage')
        require(isinstance(note['summary'],str) and 0<len(note['summary'])<=1200,'bounded macro summary required')
        require(isinstance(note['uncertainties'],list) and len(note['uncertainties'])<=6 and all(isinstance(x,str) and 0<len(x)<=200 for x in note['uncertainties']),'bounded uncertainty required')
        order={c['id']:i for i,c in enumerate(project.data['chapters'])};ids.sort(key=order.get)
        notes.append(dict(summary=note['summary'],uncertainties=note['uncertainties'],coverage=dict(first=ids[0],last=ids[-1],count=len(ids),meaning='explicit supplied source set, not necessarily contiguous')))
    packet=dict(version='artistic-brief-input/1',project_id=project.id,inputs=refs,notes=notes,status='provisional_not_native_readiness',
        instructions='Global director: literary/artistic thesis, macro event arc and principal character trajectories. Preserve uncertainty. Produce private macro brief, optional book-wide writer_baseline of non-spoiling artistic principles (no events, identities or reveal facts), plus scope-specific conditional guidance. Local guidance may explicitly replace baseline IDs only inside its source/time window. No local attribution, oralization, voice allocation or exact plot-memory task. Source-facing writer owns local interpretation and faithful artistic screenplay. No native chapter finalization prerequisite for these provisional notes.')
    require(len(json.dumps(packet,ensure_ascii=False))<=12000,'macro input exceeds 12000 characters; prepare smaller bounded summaries')
    return packet

def validate(project,brief):
    require(set(brief)-{'writer_baseline'}=={'version','project_id','revision','author','inputs','macro','guidance','review'},'strict artistic brief fields required')
    require(brief['version']=='artistic-brief/1' and brief['project_id']==project.id and type(brief['revision']) is int and brief['revision']>=1,'brief identity/version mismatch')
    require(isinstance(brief['author'],str) and brief['author'].strip(),'actual director author required')
    prepare(project,brief['inputs']) # Provisional inputs are provenance, never promoted chapter approvals.
    macro=brief['macro'];require(isinstance(macro,dict) and set(macro)=={'artistic_thesis','narrative_arc','principal_arcs','uncertainties'},'macro direction schema')
    require(all(isinstance(macro[k],str) and 0<len(macro[k])<=1600 for k in ('artistic_thesis','narrative_arc')),'bounded artistic direction required')
    require(all(isinstance(macro[k],list) and len(macro[k])<=8 and all(isinstance(x,str) and 0<len(x)<=400 for x in macro[k]) for k in ('principal_arcs','uncertainties')),'bounded arcs/uncertainty required')
    require(isinstance(brief['guidance'],list) and len(brief['guidance'])<=24,'bounded scoped guidance required')
    baseline=brief.get('writer_baseline',[])
    require(isinstance(baseline,list) and len(baseline)<=4,'bounded writer baseline required')
    ids=[]
    for row in baseline:
        require(isinstance(row,dict) and set(row)=={'id','text'},'baseline cannot supply facts/cast/delivery fields')
        require(isinstance(row['id'],str) and row['id'].strip() and isinstance(row['text'],str) and 0<len(row['text'])<=300 and row['text'].isprintable(),'bounded printable writer baseline required')
        ids.append(row['id'])
    require(len(ids)==len(set(ids)),'duplicate baseline ID')
    baseline_ids=set(ids)
    for g in brief['guidance']:
        require(set(g)-{'replaces'}=={'id','chapter_id','source_sha256','start_line','end_line','available_from','text'},'guidance cannot supply speaker/cast/delivery facts')
        lines=source_ok(project,g['chapter_id'],g['source_sha256'])
        require(all(type(g[k]) is int for k in ('start_line','end_line','available_from')) and 1<=g['available_from']<=g['start_line']<=g['end_line']<=len(lines),'guidance source-time/range invalid')
        require(isinstance(g['id'],str) and g['id'] and isinstance(g['text'],str) and 0<len(g['text'])<=600 and g['text'].isprintable(),'bounded printable conditional direction required')
        replacements=g.get('replaces',[])
        require(isinstance(replacements,list) and all(isinstance(x,str) and x in baseline_ids for x in replacements) and len(replacements)==len(set(replacements)),'invalid baseline replacement IDs')
        ids.append(g['id'])
    require(len(ids)==len(set(ids)),'duplicate guidance ID')
    review=brief['review'];body={k:v for k,v in brief.items() if k!='review'}
    require(isinstance(review,dict) and set(review)=={'target_sha256','reviewer','decision','scope','source_time','uncertainty'},'actual independent brief review required')
    require(review['target_sha256']==digest(body) and review['decision']=='approved' and isinstance(review['reviewer'],str) and review['reviewer'].strip() and review['reviewer'].strip().casefold()!=brief['author'].strip().casefold(),'missing/stale/rejected or same-author artistic review')
    require(all(isinstance(review[k],str) and 0<len(review[k].strip())<=800 for k in ('scope','source_time','uncertainty')),'independent scope/source-time/uncertainty reasons required')
    require(len(json.dumps(brief,ensure_ascii=False))<=16000,'brief exceeds bounded size')
    return brief

def current(project):
    ref=project.data.get('artistic_brief')
    if ref is None:
        require(not project.path.is_file() or read_json(project.path).get('artistic_brief') is None,'artistic brief configuration changed during task')
        return None
    require(read_json(project.path).get('artistic_brief')==ref,'artistic brief configuration changed during task')
    return validate(project,checked(project,ref)) if ref else None

def project_guidance(project,chapter,start,end,doc=None):
    brief=current(project)
    if brief is None:return None,[]
    from director_semantic_review import guard_cue,identity_windows
    lines=project.source(chapter)[1].splitlines();names=identity_windows(doc,lines)[0] if doc else {}
    selected=[];replaced=set()
    for g in brief['guidance']:
        if g['chapter_id']!=chapter['id'] or g['end_line']<start or g['start_line']>end:continue
        # Later-available guidance is never shown to a writer window starting earlier.
        require(g['available_from']<=start,'writer window crosses later-available artistic guidance; split the window')
        replacements=g.get('replaces',[])
        if replacements:
            require(g['start_line']<=start and end<=g['end_line'],'writer window crosses artistic replacement boundary; split the window')
            require(not replaced.intersection(replacements),'competing artistic baseline replacements; narrow scope')
            replaced.update(replacements)
        guard_cue(names,g['text'],start)
        row=dict(id=g['id'],start_line=max(start,g['start_line']),end_line=min(end,g['end_line']),text=g['text'])
        if replacements:row['replaces']=replacements
        selected.append(row)
    inherited=[]
    for row in brief.get('writer_baseline',[]):
        if row['id'] in replaced:continue
        guard_cue(names,row['text'],start)
        inherited.append(dict(id=row['id'],scope='book',text=row['text']))
    selected=inherited+selected
    require(len(json.dumps(selected,ensure_ascii=False))<=2400,'scoped artistic brief exceeds 2400 characters; narrow scope')
    return project.data['artistic_brief'],selected

def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('command',choices=['prepare','validate']);p.add_argument('--project',required=True);p.add_argument('--input',required=True);p.add_argument('--output')
    args=p.parse_args();project=Project(args.project);data=read_json(local_path(project.root,args.input))
    result=prepare(project,data) if args.command=='prepare' else validate(project,data)
    if args.output:write_json(local_path(project.root,args.output),result)
    print(json.dumps(dict(status='bounded_macro_input_only' if args.command=='prepare' else 'reviewed_artistic_direction_only',sha256=digest(result))))
if __name__=='__main__':main()
