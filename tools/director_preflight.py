"""Advisory source-semantic risk inventory. Never a native review or approval."""
import argparse
import copy
import json
import re
from execution_control import digest
from dialogue_particles import QUOTES
from pipeline_contract import Project, read_json, write_json, local_path, validate_schema
from preproduction import wrap, sources

SPEECH=re.compile(r'说道|说[：:]|问道|问[：:]|答道|喊道|叫道|开口|said\b|asked\b',re.I)
THOUGHT=re.compile(r'心想|暗想|想道|默念|自忖|thought\b',re.I)
REPORTED=re.compile(r'想起|回忆|曾经|曾说|转述|recalled\b|remembered\b',re.I)
PENDING=re.compile(r'准备|打算|想要|将要|试图|计划|propos|intend|plan',re.I)
AUDIBLE=re.compile(r'开口|出声|说道|问道|喊道|询问|问起|spoke|asked',re.I)
WAKING=re.compile(r'醒来|醒了|苏醒|睁眼|awoke|woke',re.I)
CONTEXT_THOUGHT=re.compile(r'心道|心中暗道|暗自想|暗道|腹诽|心想|默念')
CONTEXT_SPEECH=re.compile(r'自言自语|喃喃自语|自语|低语|说道|问道|开口')
DONE=re.compile(r'已经|终于|完成|醒来|醒了|离开了|completed|awoke',re.I)


def scan(document, lines, source_sha256):
    risks={}
    from director_semantic_review import future_index, guard_text
    index=future_index(lines)
    dependencies=digest({k:document.get(k) for k in ('characters','listener_proofs','speaker_continuity','memory_inputs','thread_inputs','memory_prefix_sha256')})
    def add(n,reason,path,claim):
        if not 1<=n<=len(lines):return
        key=f'L{n}:{reason}'
        group=risks.setdefault(key,dict(id=key,line=n,reason=reason,claims=[],
            evidence=[dict(line=i,quote=lines[i-1]) for i in range(max(1,n-1),min(len(lines),n+1)+1)],
            instruction='Potential risk only. Independently compare claim, source-time and alternatives; accept/reject/uncertain. Do not automatically change mode or issue native approval.'))
        item=dict(path=path,claim=copy.deepcopy(claim))
        if item not in group['claims']:group['claims'].append(item)
    for i,beat in enumerate(document.get('beats',[])):
        refs=beat.get('evidence',[])
        lo=min((r['start_line'] for r in refs),default=1)
        hi=max((r['end_line'] for r in refs),default=lo)
        evidence='\n'.join(lines[max(0,lo-1):hi])
        for field in ('event',):
            claim=beat.get(field,'')
            outside_evidence=QUOTES.sub('',evidence)
            if AUDIBLE.search(claim) and not (SPEECH.search(outside_evidence) or CONTEXT_SPEECH.search(outside_evidence)):
                add(hi,'event_vocalization_support',f'beats[{i}].{field}',claim)
            if WAKING.search(claim) and not WAKING.search(outside_evidence):
                add(hi,'event_state_support',f'beats[{i}].{field}',claim)
            if DONE.search(claim) and PENDING.search(evidence):add(lo,'completion_or_intention',f'beats[{i}].{field}',claim)
        for kind,rows in (('roles',beat.get('scene',{}).get('roles',[])),('spans',beat.get('spans',[]))):
            for j,row in enumerate(rows):
                n=row['line'];mode=row.get('mode');path=f'beats[{i}].{kind}[{j}]'
                if not 1<=n<=len(lines):continue
                text=lines[n-1];outside=QUOTES.sub('',text)
                if QUOTES.search(text):
                    if mode in ('dialogue','inner') and not (SPEECH.search(outside) or THOUGHT.search(outside)):
                        add(n,'vocalization_evidence',path,row)
                    elif (mode=='inner' and SPEECH.search(outside)) or (mode=='dialogue' and THOUGHT.search(outside)):
                        add(n,'vocalization_evidence',path,row)
                    elif mode=='reported' and not REPORTED.search(outside):add(n,'reported_frame',path,row)
                hints=[]
                guard_text(index,row.get('knows',''),n,hints)
                if hints:add(n,'source_time_knowledge',path+'.knows',row['knows'])
                if DONE.search(row.get('knows','')) and PENDING.search('\n'.join(lines[max(0,n-2):n])):
                    add(n,'source_time_knowledge',path+'.knows',row['knows'])
        for ref in refs:
            a,b=ref['start_line'],ref['end_line']
            if not 1<=a<=b<=len(lines) or ref['quote'] not in '\n'.join(lines[a-1:b]):
                add(min(max(a,1),len(lines)),'invalid_evidence',f'beats[{i}].evidence',ref)
    for i,char in enumerate(document.get('characters',[])):
        at=char.get('as_of_line',max((r['end_line'] for r in char.get('evidence',[])),default=len(lines)))
        for field in ('knowledge','state_before','state_after'):
            value=char.get(field,[])
            hints=[]
            guard_text(index,' '.join(value) if isinstance(value,list) else value,at,hints)
            if hints:add(at,'source_time_snapshot',f'characters[{i}].{field}',value)
    summary=document.get('summary','')
    if DONE.search(summary) and PENDING.search('\n'.join(lines)):
        add(len(lines),'summary_completion','summary',summary)
    rows=[]
    for key in sorted(risks):
        row=risks[key];row['fingerprint']=digest([source_sha256,dependencies,row]);rows.append(row)
    report=dict(version='director-preflight/1',status='advisory_not_review',source_sha256=source_sha256,
                project_id=document.get('project_id'),chapter_id=document.get('scope_id'),
                document_sha256=digest(document),dependency_sha256=dependencies,risks=rows,
                native_gate='All native source/order/final independent checks and exact targets still required; no review rows are reused.')

    report['triage']=triage(rows,lines)
    return report


def triage(risks,lines):
    by_id={}
    for risk in risks:
        n=risk['line'];outside=QUOTES.sub('',lines[n-1])
        markers=[]
        for kind,pattern in (('thought',CONTEXT_THOUGHT),('speech',CONTEXT_SPEECH),('reported',REPORTED)):
            markers.extend(dict(kind=kind,line=n,text=m.group()) for m in pattern.finditer(outside))
        modes={c['claim'].get('mode') for c in risk['claims'] if isinstance(c['claim'],dict)}
        conflict=('inner' in modes and any(m['kind']=='speech' for m in markers)) or ('dialogue' in modes and any(m['kind']=='thought' for m in markers))
        specific=risk['reason'] in ('invalid_evidence','event_vocalization_support','event_state_support') or conflict
        category='mechanism_check' if specific else 'context_marker_present' if markers else 'context_needed'
        by_id[risk['id']]=dict(category=category,markers=markers,priority=0 if specific else 2 if markers else 1,
            meaning='Ordering hint only, not confidence, fault or approval. Verify actor, frame and context.')
    return dict(by_id=by_id,ordered_ids=sorted(by_id,key=lambda k:(by_id[k]['priority'],k)),suppressed=[])


def delta(current,previous):
    if previous.get('version')!='director-preflight/1' or previous.get('status')!='advisory_not_review':raise ValueError('expected prior advisory report')
    old={r['id']:r['fingerprint'] for r in previous['risks']}
    same_source=all(current.get(k)==previous.get(k) for k in ('source_sha256','project_id','chapter_id'))
    unchanged=[r['id'] for r in current['risks'] if same_source and old.get(r['id'])==r['fingerprint']]
    return dict(unchanged_local_evidence=unchanged, revisit=[r['id'] for r in current['risks'] if r['id'] not in unchanged],
        no_longer_flagged=sorted(set(old)-{r['id'] for r in current['risks']}),
        global_cross_field_review='fresh required; local equality is not semantic independence or approval')


def focus(report, identities):
    available={r['id']:r for r in report['risks']}
    if not isinstance(identities,list) or len(identities)>12 or len(identities)!=len(set(identities)) or not set(identities)<=set(available):raise ValueError('select at most 12 distinct risk IDs')
    packet=dict(status='advisory_prefilter_only',report_sha256=digest(report),targets=[available[k] for k in identities],
        instruction='Independent prefilter only; give source-grounded findings or uncertainty for each risk. This is not the native semantic review. Do not guess vocalization or complete an intended action.')
    if len(json.dumps(packet,ensure_ascii=False))>12000:raise ValueError('focus exceeds 12000 characters; choose fewer risks')
    return packet


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    for flag in ('project','chapter','input','output'):parser.add_argument('--'+flag,required=True)
    parser.add_argument('--previous');parser.add_argument('--focus',help='comma-separated exact diagnostic IDs')
    args=parser.parse_args();project=Project(args.project);chapter=project.chapter(args.chapter)
    incoming=read_json(local_path(project.root,args.input))
    doc=wrap(project,'chapter',chapter['id'],[chapter],incoming['body']) if 'body' in incoming else incoming
    if incoming.get('listener_proofs'):doc['listener_proofs']=incoming['listener_proofs']
    validate_schema(doc,'analysis')
    if doc['project_id']!=project.id or doc['scope']!='chapter' or doc['scope_id']!=chapter['id'] or doc['sources']!=sources(project,[chapter]):raise ValueError('wrong or stale source scope')
    from pipeline_contract import sha256
    raw,text=project.source(chapter);report=scan(doc,text.splitlines(),sha256(raw))
    if args.previous:
        report['delta']=delta(report,read_json(local_path(project.root,args.previous)))
        ids=report['triage']['ordered_ids']; changed=set(report['delta']['revisit'])
        report['triage']['revisit_first']=[k for k in ids if k in changed]+[k for k in ids if k not in changed]
    if args.focus is not None:report=focus(report,args.focus.split(',') if args.focus else [])
    write_json(local_path(project.root,args.output),report)

if __name__=='__main__':main()
