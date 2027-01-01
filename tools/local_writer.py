"""Native opt-in joint/2: immutable small writer/reviewer tasks, no provider calls.

Actors and literary claims are source data; performance slots are qualified
operational references. Neither a schema pass nor this module creates hearing.
"""
import copy
import json
import re
from collections import Counter
from contextvars import ContextVar
from functools import wraps

from artistic_brief import require
from execution_control import digest
from pipeline_contract import local_path, read_json, sha256, write_json, validate_schema
from preproduction import approved_bible, file_ref

VERSION='joint/2'
AXES={'fidelity','attribution','reveal','allocation','editorial','uncertainty'}
MODES={'narration','dialogue','inner','reported','unknown','editorial','layout'}

# Memoize only one synchronous verification traversal. No approval/source cache
# survives an operation: later edits/withdrawals must be read again.
_verification=ContextVar('joint_verification',default=None)


def verified_once(fn):
    @wraps(fn)
    def run(project,*args,**kwargs):
        cache=_verification.get();token=None
        if cache is None:
            cache={};token=_verification.set(cache)
        key=(fn.__name__,str(project.root),project.id,digest([args,kwargs]))
        try:
            if key not in cache:cache[key]=fn(project,*args,**kwargs)
            return cache[key]
        finally:
            if token is not None:_verification.reset(token)
    return run


def enabled(project):
    require(project.data.get('joint_writer',{}).get('version')==VERSION,'joint/2 is default-off; explicitly configure joint_writer')


def load(project,ref,kind=None):
    require(isinstance(ref,dict) and set(ref)=={'path','sha256'},'exact artifact reference required')
    path=local_path(project.root,ref['path']);raw=path.read_bytes()
    require(len(raw)<=1048576 and sha256(raw)==ref['sha256'],'artifact missing, oversized or changed')
    def unique(pairs):
        obj={}
        for k,v in pairs:
            require(k not in obj,'duplicate JSON field');obj[k]=v
        return obj
    obj=json.loads(raw,object_pairs_hook=unique)
    if kind:require(isinstance(obj,dict) and obj.get('version')==VERSION and obj.get('kind')==kind,'wrong joint artifact kind/version')
    return obj


def store(project,kind,value):
    value={'version':VERSION,'kind':kind,**value}
    path=project.output/'joint-writer'/kind/(digest(value)+'.json')
    encoded=(json.dumps(value,ensure_ascii=False,sort_keys=True,indent=2,allow_nan=False)+'\n').encode()
    require(not path.exists() or path.read_bytes()==encoded,'immutable joint artifact collision or tamper')
    if not path.exists():
        from pipeline_contract import atomic_write
        atomic_write(path,encoded)
    return file_ref(project,path)


def literary_facts(candidate):
    rows=list(candidate['items'].values())
    active={r['actor'] for r in rows}
    active.update(q['value'] for r in rows for q in r['claims'] if q['kind']=='audience')
    return dict(actors={k:v for k,v in candidate['actors'].items() if k in active},
        units=[dict(id=r['id'],actor=r['actor'],mode=r['mode'],claims=[q for q in r['claims'] if q['kind'] not in {'performance','capability'}]) for r in rows])


@verified_once
def prefix(project,chapter):
    """Literary dependencies exclude performance IDs and delivery-only changes."""
    from preproduction import load_chapter
    result=[]
    for c in project.data['chapters']:
        if c['id']==chapter['id']:break
        path=project.plan_path(c)
        plan=read_json(path) if path.exists() else {}
        if 'joint_writer' in plan:
            candidate,_,_=accepted(project,plan['joint_writer'],historical=True)
            require(candidate['packet']['chapter_id']==c['id'],'wrong prefix chapter')
            facts=literary_facts(candidate)
            source=sha256(project.source(c)[0]);require(candidate['packet']['source']['sha256']==source,'stale prefix source')
            result.append(dict(id=c['id'],source_sha256=source,facts_sha256=digest(facts)))
        else:
            doc,ref=load_chapter(project,c)
            result.append(dict(id=c['id'],source_sha256=sha256(project.source(c)[0]),analysis=ref))
    return result


def history(project,chapter):
    """Bounded exact accepted facts, with original authority and no performance merge."""
    from preproduction import load_chapter
    prior=project.data['chapters'][:next(i for i,c in enumerate(project.data['chapters']) if c['id']==chapter['id'])]
    facts={}
    for c in prior[-2:]:
        path=project.plan_path(c);plan=read_json(path) if path.exists() else {}
        if 'joint_writer' in plan:
            value,_,_=accepted(project,plan['joint_writer'],historical=True)
            rows=[dict(chapter_id=c['id'],actor=a,claims=[q for r in value['items'].values() if r['actor']==a['id'] for q in r['claims'] if q['kind'] not in {'performance','capability'}]) for a in literary_facts(value)['actors'].values()]
        else:
            doc,ref=load_chapter(project,c)
            rows=[]
            for a in doc['characters'][-8:]:
                snapshot=copy.deepcopy(a);names=snapshot.pop('aliases',[])
                rows.append(dict(chapter_id=c['id'],origin=ref,snapshot=snapshot,observed_names=names,scope='historical observation only; names/titles are not durable aliases or current performer permissions'))
        for row in rows:
            if len(json.dumps(row,ensure_ascii=False).encode())<=4000 and len(facts)<16:facts['H'+digest(row)[:12]]=row
    require(len(json.dumps(facts,ensure_ascii=False).encode())<=16000,'accepted history context too large; use bounded native lookup, never truncate facts')
    return facts


def prepare(project,chapter):
    enabled(project);bible,bible_sha=approved_bible(project)
    require(bible and bible.get('basis')=='macro','joint writer requires actual approved macro Bible')
    raw,source=project.source(chapter);require(len(raw)<=48000,'bounded chapter/scene source exceeds 48KB; explicitly split source upstream, never truncate')
    from source_ingest import narration_start,author_notices
    lines=source.splitlines(keepends=True);start=narration_start(source.splitlines(),chapter.get('source_title_line'))
    hints={n['line']:n['kind'] for n in author_notices(source)}
    units=[];offset=0;byte_offset=3 if raw.startswith(b'\xef\xbb\xbf') else 0
    for n,line in enumerate(lines,1):
        text=line.rstrip('\r\n');cuts={0,len(text)}
        # Mechanical quote boundaries, not speech/actor inference.
        for match in re.finditer(r'[“「『][^”」』]*[”」』]|"[^"\r\n]*"',text):cuts.update(match.span())
        if n>=start and text:
            for lo,hi in zip(sorted(cuts),sorted(cuts)[1:]):
                if lo==hi:continue
                units.append(dict(id=f'U{len(units)+1:04}',line=n,start=lo,end=hi,text=text[lo:hi],char_start=offset+lo,char_end=offset+hi,
                    byte_start=byte_offset+len(text[:lo].encode()),byte_end=byte_offset+len(text[:hi].encode()),formatting=not text[lo:hi].strip(),hint=hints.get(n)))
        offset+=len(line);byte_offset+=len(line.encode())
    require(1<=len(units)<=256,'bounded source needs 1..256 mechanical units')
    from artistic_brief import project_guidance
    brief,guidance=project_guidance(project,chapter,start,len(lines))
    slots={}
    for role,lock in project.voices.items():
        variants=lock['stages'] if lock.get('selection')=='source_spans' else [None]
        for variant in variants:
            slots['P'+digest([role,variant['key'] if variant else None])[:12]]=dict(role=role,lock_sha256=digest(lock),presentation=variant['key'] if variant else None)
    return dict(version=VERSION,kind='packet',project_id=project.id,chapter_id=chapter['id'],source=dict(path=chapter['source'],sha256=sha256(raw)),
                bible_sha256=bible_sha,artistic_brief=brief,guidance=guidance,prefix=prefix(project,chapter),units=units,slots=slots,
                history=history(project,chapter),readiness='proposal_only',transport='existing_task_harness_or_attested_manual')


def packet_ok(project,packet,historical=False):
    if historical:
        chapter=project.chapter(packet['chapter_id']);raw,source=project.source(chapter)
        require(packet['project_id']==project.id and packet['source']==dict(path=chapter['source'],sha256=sha256(raw)) and packet['prefix']==prefix(project,chapter),'stale historical source or consumed literary prefix')
        lines=source.splitlines();offsets=[];char=0;byte=3 if raw.startswith(b'\xef\xbb\xbf') else 0
        for line in source.splitlines(keepends=True):offsets.append((char,byte));char+=len(line);byte+=len(line.encode())
        for u in packet['units']:
            text=lines[u['line']-1];lo=u['start'];hi=u['end'];a,b=offsets[u['line']-1]
            require(0<=lo<hi<=len(text) and u['text']==text[lo:hi] and (u['char_start'],u['char_end'],u['byte_start'],u['byte_end'])==(a+lo,a+hi,b+len(text[:lo].encode()),b+len(text[:hi].encode())),'historical source span changed')
        return
    require(packet==prepare(project,project.chapter(packet['chapter_id'])),'stale source, macro direction, qualified cast or ordered literary dependency')


def plain(value,limit=400,empty=False):
    return isinstance(value,str) and len(value)<=limit and (empty or bool(value.strip())) and all(c not in value for c in '\n\r<>[]')


def actor_ok(actor,units):
    return (isinstance(actor,dict) and set(actor)=={'id','label','identity','evidence'} and isinstance(actor['id'],str)
            and re.fullmatch(r'A[0-9]{1,3}',actor['id']) and plain(actor['label'],100)
            and actor['identity'] in {'unknown','confirmed'} and isinstance(actor['evidence'],list)
            and 1<=len(actor['evidence'])<=8 and all(isinstance(x,str) for x in actor['evidence']) and len(set(actor['evidence']))==len(actor['evidence']) and set(actor['evidence'])<=units)


def item_error(row,packet,actors):
    units={u['id']:u for u in packet['units']};evidence_ids=set(units)|set(packet['history']);slots=packet['slots']
    if not isinstance(row,dict) or set(row)!={'id','actor','mode','performer','intent','scene','depends_on','claims'}:return 'item_fields'
    if not isinstance(row['id'],str) or row['id'] not in units:return 'unknown_target'
    if not isinstance(row['actor'],str) or row['actor'] not in {'narrator','unknown',*actors}:return 'unknown_actor'
    if not isinstance(row['mode'],str) or row['mode'] not in MODES or (not plain(row['intent'],240,True) or any(c in row['intent'] for c in '()')) or not isinstance(row['scene'],str) or not re.fullmatch(r'S[0-9]{1,3}',row['scene']):return 'mode_intent_scene'
    if row['performer'] is not None and (not isinstance(row['performer'],str) or row['performer'] not in slots):return 'unauthorized_performer'
    if not isinstance(row['depends_on'],list) or len(row['depends_on'])>16 or not all(isinstance(x,str) and x in units for x in row['depends_on']) or len(set(row['depends_on']))!=len(row['depends_on']):return 'dependencies'
    if not isinstance(row['claims'],list) or len(row['claims'])>8:return 'claims'
    for c in row['claims']:
        if (not isinstance(c,dict) or not {'kind','value','evidence','available_from','status'}<=set(c) or set(c)-{'available_until'}!={'kind','value','evidence','available_from','status'} or not isinstance(c['kind'],str) or c['kind'] not in {'identity','audience','continuity','knowledge','performance','capability','designation'}
                or not isinstance(c['status'],str) or c['status'] not in {'proposed','unknown'} or not (c['value'] is None or plain(c['value'],240))
                or not isinstance(c['available_from'],str) or c['available_from'] not in units or not isinstance(c['evidence'],list) or not c['evidence']
                or len(c['evidence'])>8 or not all(isinstance(x,str) and x in evidence_ids for x in c['evidence'])):return 'claim_reference'
        if c.get('available_until') is not None and (not isinstance(c['available_until'],str) or c['available_until'] not in units or c['available_until']<c['available_from']):return 'claim_lifetime'
        if c['kind']=='audience' and c['value'] not in {None,*actors}:return 'unknown_audience'
        if c['kind']=='continuity' and c['value'] not in {None,*packet['history']}:return 'unknown_history_fact'
    return None


def candidate_ok(project,candidate,historical=False):
    require(candidate.get('version')==VERSION and candidate.get('kind')=='candidate','joint candidate required')
    packet_ok(project,candidate['packet'],historical)
    require(all(actor_ok(a,{u['id'] for u in candidate['packet']['units']}) and k==a['id'] for k,a in candidate['actors'].items()),'invalid actor store')
    require(set(candidate['origins'])==set(candidate['authors'])==set(candidate['items']),'writer provenance missing')
    for key,origin in candidate['origins'].items():
        provenance=origin['provenance'];raw=local_path(project.root,provenance['raw']['path']).read_bytes()
        require(sha256(raw)==provenance['raw']['sha256'],'writer raw evidence changed')
        t=load(project,origin['task'],'task')
        require(t['role']=='writer' and key in t['targets'] and all(load(project,t['packet'],'packet')[f]==candidate['packet'][f] for f in ('project_id','chapter_id','source')),'writer task scope changed')
        _,response,_=input_bytes(project,origin['task'],provenance['raw']['path'],candidate['authors'][key],manual=provenance.get('manual_attestation',False),ledger_task=provenance.get('ledger_task'),historical=True)
        require(isinstance(response,dict) and response.get('author')==candidate['authors'][key] and response.get('task')==origin['task']['sha256'] and sum(r==candidate['items'][key] for r in response.get('items',[]))==1,'writer item differs from exact raw proposal')
    require(all(k==r['id'] and item_error(r,candidate['packet'],candidate['actors']) is None for k,r in candidate['items'].items()),'invalid candidate units')


def target(candidate,key):
    rows=candidate['items'];deps=set();todo=[key]
    while todo:
        k=todo.pop()
        if k in deps:continue
        deps.add(k)
        if k in rows:
            row=rows[k];todo.extend(row['depends_on']);todo.extend(x for c in row['claims'] for x in c['evidence'] if x.startswith('U'))
            actor=candidate['actors'].get(row['actor'])
            if actor:todo.extend(actor['evidence'])
            for claim in row['claims']:
                other=candidate['actors'].get(claim['value']) if claim['kind']=='audience' else None
                if other:todo.extend(other['evidence'])
    people={r['actor'] for k,r in rows.items() if k in deps}
    people.update(c['value'] for k,r in rows.items() if k in deps for c in r['claims'] if c['kind']=='audience')
    return digest(dict(source=candidate['packet']['source'],guidance=candidate['packet']['guidance'],prefix=candidate['packet']['prefix'],
        spans={u['id']:u for u in candidate['packet']['units'] if u['id'] in deps},slots={r['performer']:candidate['packet']['slots'][r['performer']] for k,r in rows.items() if k in deps and r['performer'] is not None},units={k:rows.get(k) for k in sorted(deps)},actors={a:candidate['actors'][a] for a in sorted(people-{None,'narrator','unknown'})}))


def output_schema(kind,targets):
    string={'type':'string'};ids={'type':'array','maxItems':16,'uniqueItems':True,'items':string}
    def obj(properties,required=None):return dict(type='object',additionalProperties=False,required=required or list(properties),properties=properties)
    actor=obj(dict(id=dict(type='string',pattern='^A[0-9]{1,3}$'),label=dict(type='string',minLength=1,maxLength=100),identity=dict(enum=['unknown','confirmed']),evidence=ids))
    claim=obj(dict(kind=dict(enum=['identity','audience','continuity','knowledge','performance','capability','designation']),value=dict(type=['string','null']),evidence=ids,available_from=string,status=dict(enum=['proposed','unknown']),available_until=dict(type=['string','null'])),required=['kind','value','evidence','available_from','status'])
    row=obj(dict(id=dict(enum=targets),actor=string,mode=dict(enum=sorted(MODES)),performer=dict(type=['string','null']),intent=dict(type='string',maxLength=240),scene=dict(type='string',pattern='^S[0-9]{1,3}$'),depends_on=ids,claims=dict(type='array',maxItems=8,items=claim)))
    if kind=='writer':return obj(dict(actors=dict(type='array',maxItems=16,items=actor),items=dict(type='array',maxItems=len(targets),items=row)))
    decision=obj(dict(id=dict(enum=targets),decision=dict(enum=['accept','reject','hold']),severity=dict(enum=['none','ordinary','critical']),axes=obj({a:dict(enum=['accept','reject','hold']) for a in sorted(AXES)}),reason=string,evidence=ids))
    return obj(dict(decisions=dict(type='array',minItems=len(targets),maxItems=len(targets),items=decision),cross_field=obj(dict(decision=dict(enum=['accept','reject','hold']),reason=string)),script_review=dict(type=['object','null'])))


def rebase(project,packet_ref,candidate_ref):
    old=load(project,candidate_ref,'candidate');candidate_ok(project,old,historical=True)
    packet=load(project,packet_ref,'packet');packet_ok(project,packet)
    require(all(old['packet'][f]==packet[f] for f in ('project_id','chapter_id','source','units','prefix')),'rebase preserves exact source/units/literary dependencies; changed facts require writer repair')
    result=copy.deepcopy(old);result['packet']=packet
    errors={k:item_error(r,packet,result['actors']) for k,r in result['items'].items()}
    require(not any(errors.values()),'removed performer/reference requires explicit writer repair; never fallback')
    ref=store(project,'candidate',{k:v for k,v in result.items() if k not in {'version','kind'}})
    return dict(candidate=ref,invalidated=[k for k in result['items'] if target(old,k)!=target(result,k)],readiness='fresh_cross_field_review_required')


def diagnostics(candidate):
    risks={};selected=[]
    for key,row in candidate['items'].items():
        flags=[]
        if row['actor']=='unknown' or candidate['actors'].get(row['actor'],{}).get('identity')=='unknown':flags.append('identity_uncertain')
        if row['mode']=='unknown':flags.append('mode_uncertain')
        if row['mode'] in {'editorial','layout'}:flags.append('nonspoken_classification')
        flags.extend(c['kind']+'_claim' for c in row['claims'])
        if row['performer'] and candidate['packet']['slots'][row['performer']]['presentation']:flags.append('presentation_choice')
        risks[key]=sorted(set(flags))
        if flags or int(digest([candidate['packet']['source'],key])[:8],16)%4==0:selected.append(key)
    return dict(status='advisory_not_approval',risks=risks,shadow_selected=selected,selective_acceptance_enabled=False,
                rule='typed claims plus frozen deterministic ordinary sample; full review remains mandatory')


def task(project,packet_ref,candidate_ref=None,targets=None,kind='writer',inherit=(),performers=None):
    packet=load(project,packet_ref,'packet');packet_ok(project,packet)
    c=load(project,candidate_ref,'candidate') if candidate_ref else None
    if c:candidate_ok(project,c);require(c['packet']==packet,'candidate belongs to another packet')
    available=[u['id'] for u in packet['units'] if not u['formatting']]
    inherited,unusable=existing_decisions(project,c) if c else ({},[])
    if c:
        for prior in inherit:inherited.update(collect(project,prior,c))
    ids=targets or ([k for k in available if k in c['items'] and k not in inherited][:8] if kind=='review' and c else [k for k in available if c is None or k not in c['items']][:8])
    require(kind in {'writer','review'} and (0 if kind=='review' and c and set(available)<=set(inherited) else 1)<=len(ids)<=8 and len(set(ids))==len(ids) and set(ids)<=set(available),'choose 1..8 exact distinct targets')
    if kind=='review':require(c and set(ids)<=set(c['items']),'review requires valid proposed units')
    selected={u['id']:{'text':u['text'],'line':u['line'],'hint':u['hint']} for u in packet['units'] if u['id'] in ids}
    evidence=set(ids)
    all_ids=[u['id'] for u in packet['units']]
    for key in ids:
        i=all_ids.index(key);evidence.update(all_ids[max(0,i-1):i+2])
    if c:
        for k in ids:
            if k in c['items']:
                evidence.update(c['items'][k]['depends_on']);evidence.update(x for q in c['items'][k]['claims'] for x in q['evidence'])
                actor=c['actors'].get(c['items'][k]['actor']);evidence.update(actor['evidence'] if actor else [])
    if kind=='review':selected_slots={c['items'][k]['performer'] for k in ids if c['items'][k]['performer'] is not None}
    elif performers is not None:selected_slots=set(performers)
    elif len(packet['slots'])<=32:selected_slots=set(packet['slots'])
    else:
        # An exact source-citation overlap is a candidate search, never an actor binding.
        bible,_=approved_bible(project);outline=read_json(local_path(project.root,bible['outline']['path']))
        selected_lines={u['line'] for u in packet['units'] if u['id'] in ids}
        selected_slots={k for k,v in packet['slots'].items() if v['role']=='narrator' or any(r['chapter_id']==packet['chapter_id'] and any(r['start_line']<=n<=r['end_line'] for n in selected_lines) for r in outline['roles'][v['role']]['evidence'])}
    require(len(selected_slots)<=32 and selected_slots<=set(packet['slots']),'select <=32 qualified --performers; no catalog truncation or new approval')
    body=dict(packet=packet_ref,candidate=candidate_ref,targets=ids,role=kind,source={k:v for k,v in selected.items()},
              evidence=[{k:u[k] for k in ('id','line','text')} for u in packet['units'] if u['id'] in evidence and u['id'] not in ids],guidance=packet['guidance'],
              history=packet['history'],actors=c['actors'] if c else {},slots={k:v for k,v in packet['slots'].items() if k in selected_slots},items={k:c['items'][k] for k in ids} if kind=='review' else {},inherit=list(inherit),
              rules=dict(source='Python copies source text; never emit rewritten text',actor='source-local actor is not a performer identity; identity field is initial observation, later identity/title changes are scoped claims',
                 unknown='explicit unknown/null is valid; do not guess',history='historical observations are not durable title aliases or new performance grants',review='independent evidence, accept/reject/hold; no manufactured verdict',cross_field='source/identity/reveal consistency across units; allocation is separately judged per unit',tools='none; output JSON only'),
              output_contract=(dict(required=['actors','items'],item_fields=['id','actor','mode','performer','intent','scene','depends_on','claims'],
                 actor_fields=['id','label','identity','evidence'],claim_fields=['kind','value','evidence','available_from','status'],modes=sorted(MODES)) if kind=='writer' else
                 dict(required=['decisions','cross_field','script_review'],axes=sorted(AXES),decision=['accept','reject','hold'],script_review='optional actual native review of preview plan SHA; null is valid')))
    body['output_contract']={'role':kind,'schema':'output_schema','unknown_and_null_are_valid':True}
    bible,_=approved_bible(project)
    outline=read_json(local_path(project.root,bible['outline']['path']))
    if kind=='writer':
        body['slots']={key:dict(presentation=slot['presentation'],source_matches=[u['id'] for u in packet['units'] if u['id'] in ids and any(r['chapter_id']==packet['chapter_id'] and r['start_line']<=u['line']<=r['end_line'] for r in outline['roles'][slot['role']]['evidence'])],meaning='qualified performer candidate, not a source identity or automatic assignment') for key,slot in packet['slots'].items() if key in selected_slots}
    else:
        chosen={c['items'][key]['performer'] for key in ids if c['items'][key]['performer'] is not None}
        body['casting_context']={key:outline['roles'][packet['slots'][key]['role']] for key in chosen}
    body['output_schema']=output_schema(kind,ids)
    body['feedback']=[]
    body['inherited_coverage']={k:v['receipt'] for k,v in inherited.items()}
    body['unusable_prior_decisions']=unusable
    if c:
        body['diagnostics']=diagnostics(c)
        for prior in inherit:
            past=load(project,prior,'review')
            body['feedback'].extend(d for d in past['validated_decisions'] if d['id'] in ids and d['target_sha256']==target(c,d['id']))
    if kind=='review':
        body['target_sha256']={k:target(c,k) for k in ids};body['cross_field_target']=digest(c)
        body['literary_context']=literary_facts(c)
        try:
            ready={u['id'] for u in packet['units'] if not u['formatting']}
            body['plan_preview']=preview(project,c,candidate_ref) if ready<=set(ids)|set(inherited) else None
        except ValueError:body['plan_preview']=None
    require(len(json.dumps(body,ensure_ascii=False).encode())<=48000,'task too large; select fewer targets/evidence, never silently truncate')
    return store(project,'task',body)


def input_bytes(project,task_ref,path,author,*,manual=False,ledger_task=None,historical=False):
    task_doc=load(project,task_ref,'task');packet=load(project,task_doc['packet'],'packet');packet_ok(project,packet,historical)
    raw=local_path(project.root,path).read_bytes();require(len(raw)<=131072,'model response exceeds bound')
    require(plain(author,100),'actual author/reviewer identity required')
    provenance={'author':author,'raw':file_ref(project,local_path(project.root,path))}
    if ledger_task:
        from task_harness import Harness,read_ref
        h=Harness(project)
        try:
            row=h.db.execute('SELECT * FROM tasks WHERE id=?',(ledger_task,)).fetchone()
            require(row is not None,'transport task not found')
            states={'unknown':'unknown/denied: unknown dispatch; reconcile, never replay','denied':'unknown/denied: policy denial; no retry or provider switch','truncated':'terminal invalid output: inspect retained receipt, explicit bounded repair only','invalid_output':'terminal invalid output: inspect retained receipt, explicit bounded repair only'}
            require(row['state'] in {'candidate','accepted'},states.get(row['state'],'unconfirmed transport; do not duplicate running or queued work'))
            metrics=h.checked_candidate(row);require(metrics.get('author')==author,'actual transport author differs from claimed role context');request=json.loads(read_ref(project,json.loads(row['input'])))
            require(request.get('joint_task')==task_ref and read_ref(project,metrics['result'])==raw,'task/result receipt scope mismatch')
            provenance['ledger_task']=ledger_task;provenance['result']=metrics['result']
        finally:h.close()
    else:require(manual,'manual input requires explicit authentic-source attestation; model output requires existing task_harness receipt');provenance['manual_attestation']=True
    archived=project.output/'joint-writer/raw'/(sha256(raw)+'.json')
    from pipeline_contract import atomic_write
    require(not archived.exists() or archived.read_bytes()==raw,'raw evidence collision')
    if not archived.exists():atomic_write(archived,raw)
    provenance['raw']=file_ref(project,archived)
    try:
        def unique(pairs):
            obj={}
            for k,v in pairs:require(k not in obj,'duplicate JSON field');obj[k]=v
            return obj
        response=json.loads(raw,object_pairs_hook=unique)
    except (ValueError,TypeError):return task_doc,None,provenance
    # Bind mechanical envelope fields to the actual role context/task, not model guesses.
    if isinstance(response,dict) and task_doc['role']=='writer' and set(response)=={'actors','items'}:
        response=dict(task=task_ref['sha256'],author=author,**response)
    if isinstance(response,dict) and task_doc['role']=='review' and set(response)<={'decisions','cross_field','script_review'} and 'decisions' in response:
        response=copy.deepcopy(response);response.update(task=task_ref['sha256'],reviewer=author)
        if isinstance(response['decisions'],list):
            for d in response['decisions']:
                if isinstance(d,dict) and isinstance(d.get('id'),str) and d['id'] in task_doc['targets'] and 'target_sha256' not in d:
                    d['target_sha256']=task_doc['target_sha256'][d['id']]
        if isinstance(response.get('cross_field'),dict) and set(response['cross_field'])=={'decision','reason'}:
            response['cross_field']['target']=task_doc['cross_field_target']
        script=response.get('script_review')
        if isinstance(script,dict) and set(script)<={'decision','issues','performance_checks'} and {'decision','issues'}<=set(script):
            require(task_doc['plan_preview'] is not None,'no executable preview exists for script approval')
            plan=task_doc['plan_preview'];script.update(schema_version='1.0',project_id=plan['project_id'],chapter_id=plan['chapter_id'],reviewer=author,
                plan_sha256=sha256((json.dumps(plan,ensure_ascii=False,indent=2,allow_nan=False)+'\n').encode()))
    return task_doc,response,provenance


def submit(project,task_ref,path,author,**origin):
    t,response,provenance=input_bytes(project,task_ref,path,author,**origin)
    require(t['role']=='writer','writer task required')
    packet=load(project,t['packet'],'packet');previous=load(project,t['candidate'],'candidate') if t['candidate'] else None
    if previous:candidate_ok(project,previous)
    c=dict(packet=packet,actors=copy.deepcopy(previous['actors']) if previous else {},items=copy.deepcopy(previous['items']) if previous else {},authors=dict(previous['authors']) if previous else {},origins=copy.deepcopy(previous['origins']) if previous else {})
    errors={};changed=[]
    if not isinstance(response,dict) or set(response)!={'task','author','actors','items'} or response.get('task')!=task_ref['sha256'] or response.get('author')!=author or not isinstance(response.get('actors'),list) or not isinstance(response.get('items'),list) or len(response['actors'])>16 or len(response['items'])>256:
        errors={k:'terminal_invalid_output' for k in t['targets']}
    else:
        conflicts=set();seen=set()
        for a in response['actors']:
            if not actor_ok(a,{u['id'] for u in packet['units']}):
                errors['actors']='actor_fields'
                if isinstance(a,dict) and isinstance(a.get('id'),str):conflicts.add(a['id'])
                continue
            k=a['id']
            if k in seen or k in c['actors'] and c['actors'][k]!=a:conflicts.add(k)
            else:c['actors'][k]=a
            seen.add(k)
        counts=Counter(r.get('id') for r in response['items'] if isinstance(r,dict) and isinstance(r.get('id'),str))
        for k in t['targets']:
            rows=[r for r in response['items'] if isinstance(r,dict) and r.get('id')==k]
            error='missing_target' if not rows else 'duplicate_target' if len(rows)>1 else item_error(rows[0],packet,c['actors'])
            if not error and rows[0]['performer'] is not None and rows[0]['performer'] not in t['slots']:error='performer_not_in_requested_shortlist'
            if not error and rows[0]['actor'] in conflicts:error='conflicting_actor; use a new actor ID, never rewrite unchanged actors'
            if error:errors[k]=error;continue
            if c['items'].get(k)!=rows[0]:
                changed.append(k);c['authors'][k]=author;c['origins'][k]=dict(task=task_ref,provenance=provenance)
            c['items'][k]=rows[0]
        if set(counts)-set(t['targets']):errors['extra_targets']='not_requested'
    ref=store(project,'candidate',c)
    attempt=store(project,'attempt',dict(task=task_ref,provenance=provenance,candidate=ref,errors=errors,classification='terminal_repairable' if errors else 'candidate_unreviewed'))
    old={k:target(previous,k) for k in previous['items']} if previous else {}
    new=load(project,ref,'candidate');invalidated=[k for k in old if k in new['items'] and old[k]!=target(new,k)]
    return dict(candidate=ref,attempt=attempt,errors=errors,repair_targets=[k for k in t['targets'] if k in errors],changed=changed,invalidated=invalidated,readiness='not_approved')


def verified_review(project,receipt_ref,candidate):
    r=load(project,receipt_ref,'review');t=load(project,r['task'],'task');old=load(project,t['candidate'],'candidate');candidate_ok(project,old,historical=True)
    require(all(old['packet'][f]==candidate['packet'][f] for f in ('project_id','chapter_id','source')),'review inheritance needs exact source identity')
    # Reverify retained raw evidence, not a copied generated verdict.
    load_ref=r['provenance']['raw'];require(file_ref(project,local_path(project.root,load_ref['path']))==load_ref,'review raw evidence changed')
    who=r['provenance']['author']
    require(who in project.data['joint_writer']['reviewers'] and who.strip().casefold() not in {a.strip().casefold() for a in old['authors'].values()} and t['role']=='review','reviewer no longer authorized or independent')
    _,actual,_=input_bytes(project,r['task'],load_ref['path'],who,manual=r['provenance'].get('manual_attestation',False),ledger_task=r['provenance'].get('ledger_task'),historical=True)
    require(actual==r['response'],'review differs from exact retained actual response')
    scope_ok=isinstance(actual,dict) and actual.get('task')==r['task']['sha256'] and actual.get('reviewer')==who
    decisions,errors,_=review_parts(t,old,actual if scope_ok else None)
    require(decisions==r['validated_decisions'] and errors==r['errors'],'retained review validation changed')
    return r,t


def collect(project,receipt_ref,candidate,depth=0,historical=False):
    # Flat references to actual original decisions: no growing rereview chain.
    cache={}
    def checked(ref):
        if ref['sha256'] not in cache:cache[ref['sha256']]=verified_review(project,ref,candidate)
        return cache[ref['sha256']]
    r,t=checked(receipt_ref);valid={}
    for source_ref in [*r['reused'],receipt_ref]:
        source,_=checked(source_ref)
        for decision in source['validated_decisions']:
            k=decision['id']
            if k not in candidate['items'] or decision['target_sha256']!=target(candidate,k):continue
            pointer=project.output/'joint-writer/decisions'/(decision['target_sha256']+'.json')
            require(pointer.is_file(),'decision authority missing')
            latest_ref=read_json(pointer);latest,_=checked(latest_ref)
            found=[d for d in latest['validated_decisions'] if d['id']==k and d['target_sha256']==decision['target_sha256']]
            require(len(found)==1,'decision authority target differs')
            d=found[0]
            source_approved=all(d['axes'][axis]=='accept' for axis in AXES-{'allocation'})
            if d['decision']=='accept' or historical and source_approved:valid[k]=dict(receipt=latest_ref,decision=d,scope='source_axes_only' if historical else 'complete_unit')
            else:valid.pop(k,None)
    return valid


def existing_decisions(project,candidate):
    references={};unusable=[]
    for key in candidate['items']:
        path=project.output/'joint-writer/decisions'/(target(candidate,key)+'.json')
        if path.exists():
            try:
                ref=read_json(path);references[ref['sha256']]=ref
            except (ValueError,KeyError,TypeError):unusable.append(key)
    coverage={}
    for ref in references.values():
        try:coverage.update(collect(project,ref,candidate))
        except (ValueError,OSError,KeyError,TypeError):unusable.append(ref['sha256'])
    return coverage,unusable


def review_parts(t,c,response):
    errors={};valid=[]
    if (not isinstance(response,dict) or set(response)-{'task','reviewer','decisions','cross_field','script_review'}
            or response.get('task') is None or not isinstance(response.get('decisions'),list)):
        return [],{k:'terminal_invalid_review_output' for k in t['targets']},False
    units={u['id'] for u in c['packet']['units']}|set(c['packet']['history'])
    for key in t['targets']:
        rows=[d for d in response['decisions'] if isinstance(d,dict) and d.get('id')==key]
        if len(rows)!=1:errors[key]='missing_or_duplicate_review_target';continue
        d=rows[0]
        try:
            require(set(d)=={'id','target_sha256','decision','severity','axes','reason','evidence'} and d['target_sha256']==target(c,key) and d['decision'] in {'accept','reject','hold'}
                    and d['severity'] in {'none','ordinary','critical'} and ((d['decision']=='accept')==(d['severity']=='none'))
                    and isinstance(d['axes'],dict) and set(d['axes'])==AXES and all(x in {'accept','reject','hold'} for x in d['axes'].values())
                    and (d['decision']=='accept')==all(x=='accept' for x in d['axes'].values()) and plain(d['reason'],800)
                    and isinstance(d['evidence'],list) and key in d['evidence'] and all(isinstance(x,str) for x in d['evidence']) and set(d['evidence'])<=units,'invalid verdict')
        except (ValueError,TypeError,KeyError):errors[key]='invalid_review_fields_scope_or_evidence';continue
        valid.append(d)
    if any(not isinstance(d,dict) or d.get('id') not in t['targets'] for d in response['decisions']):errors['extra_targets']='unrequested_review_target'
    cross=response.get('cross_field')
    cross_ok=(isinstance(cross,dict) and set(cross)=={'target','decision','reason'} and cross['target']==digest(c)
              and isinstance(cross['decision'],str) and cross['decision'] in {'accept','reject','hold'} and plain(cross['reason'],800))
    if not cross_ok:errors['cross_field']='fresh_cross_field_verdict_required'
    return valid,errors,cross_ok


def review(project,task_ref,path,reviewer,**origin):
    t,response,provenance=input_bytes(project,task_ref,path,reviewer,**origin)
    require(t['role']=='review','review task required');c=load(project,t['candidate'],'candidate');candidate_ok(project,c)
    require(reviewer in project.data['joint_writer']['reviewers'] and reviewer.strip().casefold() not in {a.strip().casefold() for a in c['authors'].values()},'authorized genuinely independent review context required')
    scope_ok=isinstance(response,dict) and response.get('task')==task_ref['sha256'] and response.get('reviewer')==reviewer
    ds,errors,cross_ok=review_parts(t,c,response if scope_ok else None)
    inherited,_=existing_decisions(project,c)
    for prior in t['inherit']:inherited.update(collect(project,prior,c))
    reused={entry['receipt']['sha256']:entry['receipt'] for entry in inherited.values()}
    ref=store(project,'review',dict(task=task_ref,response=response,provenance=provenance,validated_decisions=ds,errors=errors,reused=[reused[k] for k in sorted(reused)]))
    for decision in ds:write_json(project.output/'joint-writer/decisions'/(decision['target_sha256']+'.json'),ref)
    coverage=collect(project,ref,c);missing=[u['id'] for u in c['packet']['units'] if not u['formatting'] and u['id'] not in coverage]
    accepted_now=not errors and not missing and cross_ok and response['cross_field']['decision']=='accept'
    if cross_ok and (not errors or response['cross_field']['decision']!='accept' or any(d['decision']!='accept' for d in ds)):
        path_accept=project.output/'joint-writer/accepted'/(t['candidate']['sha256']+'.json')
        write_json(path_accept,ref)  # Genuine current reject/hold withdraws readiness; malformed attempts do not forge a withdrawal.
    diag=diagnostics(c);selected=set(diag['shadow_selected'])
    return dict(review=ref,accepted=accepted_now,missing=missing,errors=errors,repair_targets=sorted(set(k for k in errors if k in t['targets'])|{d['id'] for d in ds if d['decision']!='accept'}),
        shadow=dict(selective_acceptance_enabled=False,critical_missed_in_ordinary=sum(d['severity']=='critical' and not diag['risks'][d['id']] and d['id'] not in selected for d in ds),
            reviewed_targets=len(ds),selected_targets=len(selected.intersection(t['targets']))),production_activation=False)


@verified_once
def accepted(project,candidate_ref,historical=False):
    enabled(project);c=load(project,candidate_ref,'candidate');candidate_ok(project,c,historical)
    path=project.output/'joint-writer/accepted'/(candidate_ref['sha256']+'.json')
    require(path.is_file(),'joint candidate lacks complete genuine independent acceptance')
    ref=read_json(path);r=load(project,ref,'review');t=load(project,r['task'],'task')
    require(t['candidate']==candidate_ref and not r['errors'] and isinstance(r['response'],dict) and r['response'].get('cross_field',{}).get('target')==digest(c) and r['response']['cross_field']['decision']=='accept','stale joint acceptance')
    covered=collect(project,ref,c,historical=historical)
    require(all(u['formatting'] or u['id'] in covered for u in c['packet']['units']),'joint review coverage incomplete')
    return c,ref,r


def body(project,c):
    scenes=[];notices=[];missing=[];packet=c['packet'];active_scene=None;used=set()
    for u in packet['units']:
        if u['formatting']:continue
        r=c['items'].get(u['id'])
        if not r:missing.append(u['id']);continue
        if r['mode'] in {'editorial','layout'}:
            notices.append(dict(line=u['line'],quote=u['text'],char_start=u['char_start'],char_end=u['char_end'],kind='reviewed_editorial' if r['mode']=='editorial' else 'source_layout'));continue
        if r['mode']=='unknown' or r['performer'] is None:missing.append(u['id']);continue
        slot=packet['slots'][r['performer']];role=slot['role']
        lock=project.voices[role]
        selected_voice=None
        if 'stages' in lock:
            from voice_stages import validate_lock,at
            validate_lock(project,lock)
            if lock.get('selection')=='source_spans':
                variants=[v['voice'] for v in lock['stages'] if v['key']==slot['presentation']]
                require(len(variants)==1,'unapproved performance presentation');selected_voice=variants[0]
            else:selected_voice=at(project,lock,packet['chapter_id'],u['line'])
        if r['actor']=='narrator':require(r['mode']=='narration' and role=='narrator','narration cannot acquire another voice')
        else:require(role!='narrator' and r['mode'] in {'dialogue','inner','reported'},'audible actor needs a qualified performer, never narration fallback')
        for claim in r['claims']:
            if claim['kind']=='capability':require(claim['status']=='proposed' and claim['value']=='single_voice','unsupported production capability: '+str(claim['value']))
            if claim['kind'] in {'identity','knowledge'} and claim['status']=='proposed':require(claim['available_from']<=u['id'] and (claim.get('available_until') is None or u['id']<=claim['available_until']),'explicit future/expired identity/knowledge claim cannot be active outside declared availability')
        if active_scene!=r['scene']:
            active_scene=r['scene']  # Python owns unique contiguous scene-instance IDs, including returns.
            scenes.append(dict(id=f'sc{len(scenes)+1:04}',segments=[]))
        seg=dict(speaker=role,text=u['text'])
        if r['intent']:seg['direction']=r['intent']
        if selected_voice is not None:seg['voice_id']=selected_voice['id']
        scenes[-1]['segments'].append(seg)
    require(not missing,'unresolved/missing execution units: '+','.join(missing))
    require(scenes,'no spoken screenplay units')
    voices={r['speaker']:{k:v for k,v in project.voices[r['speaker']].items() if k in {'id','title'}} for s in scenes for r in s['segments']}
    return dict(title=project.chapter(packet['chapter_id'])['title'],summary=project.chapter(packet['chapter_id'])['title'],language=project.data['language'],voices=voices,scenes=scenes),notices


def preview(project,c,candidate_ref):
    b,notices=body(project,c);chapter=project.chapter(c['packet']['chapter_id'])
    plan=project.envelope({**b,'joint_writer':candidate_ref},chapter)
    if notices:plan['nonspoken_source']=notices
    else:plan.pop('nonspoken_source',None)
    return json.loads(json.dumps(plan,ensure_ascii=False,sort_keys=True))


def spoken_source(project,chapter,plan):
    """Only exact reviewed metadata, not lexical hints, masks joint source."""
    source=project.source(chapter)[1];chars=list(source)
    from source_ingest import narration_start
    lines=source.splitlines();narration_start(lines,chapter.get('source_title_line'))
    if chapter.get('source_title_line'):chars[:len(lines[0])]=' '*len(lines[0])
    for r in plan.get('nonspoken_source',[]):chars[r['char_start']:r['char_end']]=' '*(r['char_end']-r['char_start'])
    return ''.join(chars)


def validate_native(project,chapter,plan):
    require('local_analysis' not in plan and 'production' not in plan,'joint plan cannot counterfeit legacy analysis or batch approval')
    c,_,_=accepted(project,plan['joint_writer'])
    require(c['packet']['chapter_id']==chapter['id'] and plan==preview(project,c,plan['joint_writer']),'joint native plan differs from exact reviewed materialization')


def materialize(project,candidate_ref,force=False):
    c,_,r=accepted(project,candidate_ref);chapter=project.chapter(c['packet']['chapter_id']);plan=preview(project,c,candidate_ref)
    from audiobook import check
    check(project,chapter,plan)
    script=r['response']['script_review']
    if script is not None:
        validate_schema(script,'review')
        expected_sha=sha256((json.dumps(plan,ensure_ascii=False,indent=2,allow_nan=False)+'\n').encode())
        require(script['plan_sha256']==expected_sha and script['project_id']==project.id and script['chapter_id']==chapter['id'] and script['reviewer']==r['response']['reviewer'],'script review differs from the exact preview or reviewer')
        from performance_design import check_review
        if script['decision']=='approved':check_review(plan,script)
        from director_gate import binding
        binding(project,chapter,plan,expected_sha)
    existing=project.plan_path(chapter)
    encoded=(json.dumps(plan,ensure_ascii=False,indent=2,allow_nan=False)+'\n').encode()
    if not existing.exists() or existing.read_bytes()!=encoded:project.publish(plan,chapter,force)
    if script is not None:
        validate_schema(script,'review');require(script['reviewer']==r['response']['reviewer'],'do not attribute another reviewer script approval')
        path=project.output/'joint-writer/script-reviews'/(digest(script)+'.json');write_json(path,script)
        from director_gate import record
        record(project,chapter,plan,sha256(project.plan_path(chapter).read_bytes()),path,'Actual explicit joint/2 script review; not hearing or voice qualification')
    return file_ref(project,project.plan_path(chapter))


def legacy_write_guard(project,chapter):
    """Do not feed v2 claims into legacy authoring by ignoring them or fabricating v1 rows.

    Existing version-bound legacy validation/rendering remains unchanged.
    """
    if project.data.get('joint_writer',{}).get('version')!=VERSION:return
    for prior in project.data['chapters']:
        if prior['id']==chapter['id']:break
        path=project.plan_path(prior)
        if path.exists() and 'joint_writer' in read_json(path):
            raise ValueError('v2 literary prefix requires native writer joint/2 authoring or an explicit preserved legacy branch; no automatic v2-to-v1 semantic conversion')


def operate(project,chapter,args,result):
    enabled(project)
    def ref(name):
        require(isinstance(getattr(args,name),str) and getattr(args,name),'missing --'+name.replace('_','-'))
        path=local_path(project.root,getattr(args,name));return file_ref(project,path)
    if args.action=='prepare':out={'packet':store(project,'packet',prepare(project,chapter))}
    elif args.action=='rebase':out=rebase(project,ref('packet'),ref('candidate'))
    elif args.action in {'task','review-task'}:
        inherited=[ref('previous_review')] if args.previous_review else []
        out={'task':task(project,ref('packet'),ref('candidate') if args.candidate else None,args.targets.split(',') if args.targets else None,'review' if args.action=='review-task' else 'writer',inherited,args.performers.split(',') if args.performers else None)}
    elif args.action in {'submit','review'}:
        fn=submit if args.action=='submit' else review
        out=fn(project,ref('task'),args.input,args.author,manual=args.attest_manual,ledger_task=args.ledger_task)
    elif args.action=='materialize':out={'plan':materialize(project,ref('candidate'),args.force)}
    else:
        c=load(project,ref('candidate'),'candidate');candidate_ok(project,c)
        out={'diagnostics':diagnostics(c),'valid_targets':list(c['items']),'missing':[u['id'] for u in c['packet']['units'] if not u['formatting'] and u['id'] not in c['items']], 'approval':False}
    for k,v in out.items():
        if isinstance(v,dict) and set(v)=={'path','sha256'}:result['artifacts'][k]=v['path']
    result['metrics']=out
