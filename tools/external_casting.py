"""Operator-attested external audition evidence; never a provider dispatch.

Hashes establish integrity, not reviewer authenticity. Only an authorized local
operator may attest after checking the retained original requests/review session.
"""
import casting
from artistic_brief import require
from execution_control import digest
from pipeline_contract import local_path, read_json
from preproduction import file_ref, sources

VERSION='external-casting/1'


def attestation(version):
    if version=='external-casting/3':
        return 'verified immutable raw originals, exact reproducible derived audio, genuine authorized processing and conditional future-use approval, distinct owner choice and independent processed hearing, accurate request/profile/usage provenance'
    if version==VERSION:
        return 'verified originals, authorized independent hearing and accurate request/profile/usage provenance'
    return 'verified originals, genuine authorized human decision, required independent hearing and accurate actual request/profile/usage provenance'


def active_if_registered(project,plan_sha):
    """Offline admission must not revive an explicitly cancelled native scope."""
    from execution_control import Ledger
    if not (project.output/'.execution/ledger.sqlite3').exists():return
    ledger=Ledger(project)
    with ledger.db() as db:
        exists=db.execute('SELECT 1 FROM approvals WHERE batch=?',(plan_sha,)).fetchone()
    if exists:ledger.active(plan_sha)


def authorization(project,audit,ref,*,create=False):
    from execution_control import Ledger
    expected=(ref['sha256'],audit['plan']['sha256'],digest(audit),audit['verifier'])
    active_if_registered(project,audit['plan']['sha256'])
    with Ledger(project).db() as db:
        if create:
            db.execute('CREATE TABLE IF NOT EXISTS external_casting_authorizations (artifact_sha TEXT PRIMARY KEY,plan_sha TEXT,audit_sha TEXT,verifier TEXT)')
            db.execute('INSERT OR IGNORE INTO external_casting_authorizations VALUES (?,?,?,?)',expected)
        exists=db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='external_casting_authorizations'").fetchone()
        require(exists is not None,'external evidence has no explicit local operator authorization')
        row=db.execute('SELECT artifact_sha,plan_sha,audit_sha,verifier FROM external_casting_authorizations WHERE artifact_sha=?',(ref['sha256'],)).fetchone()
        require(row is not None and tuple(row)==expected,'external evidence authorization is absent or differs')


class MissingEvidence(ValueError):
    pass


def text(value):
    return isinstance(value,str) and 0<len(value.strip())<=400


def checked_json(project,ref,label):
    path=casting.checked(project,ref,label)
    require(path.stat().st_size<=4000000, label+' exceeds 4 MB')
    return read_json(path)


def current_plan(project,ref):
    from autonomous_casting import build_plan
    from source_ingest import test_mode
    require(not test_mode(project),'external casting admission requires formal production mode')
    active_if_registered(project,ref['sha256'])
    plan=checked_json(project,ref,'external admission plan')
    require(plan.get('macro_casting') and plan['project_id']==project.id,'external admission requires current native macro casting plan')
    budget=plan['budget']
    current=build_plan(project,casting.checked(project,plan['catalog'],'casting catalog'),model=plan['model'],
                       candidate_limit=plan['candidate_limit'],request_limit=budget['syntheses'],
                       audio_limit=budget['gemini_seconds'],call_limit=budget['calls'],fee_limit=budget['microusd'],engine=plan['engine'])
    require(current==plan,'external admission plan is stale')
    return plan


def binding(plan,name,voice):
    return dict(compiled=plan['roles'][name]['compiled'],voice=voice,request=plan['request'],
                language=plan['language'],tts_model=plan['tts_model'])


def answer(project,row):
    value=checked_json(project,row['answer'],'original external structured answer')
    # A pointer selects original JSON; no score rounding, defaults or rewriting.
    pointer=row.get('answer_pointer','')
    require(isinstance(pointer,str) and len(pointer)<=400 and (not pointer or pointer.startswith('/')),'invalid answer pointer')
    for token in pointer.split('/')[1:] if pointer else []:
        token=token.replace('~1','/').replace('~0','~')
        if isinstance(value,list):
            require(token.isdecimal() and token==str(int(token)) and int(token)<len(value),'answer array pointer outside original response')
            value=value[int(token)]
        else:
            require(isinstance(value,dict) and token in value,'answer pointer absent from original response')
            value=value[token]
    require(isinstance(value,dict),'original structured answer must be an object')
    return value


def inspect(project,plan_ref,packet_ref,verifier,reviewers,owners=None):
    from autonomous_casting import wave_data,validate_scores,validate_pair
    plan=current_plan(project,plan_ref)
    packet=checked_json(project,packet_ref,'external evidence packet')
    from human_casting import VERSION as HUMAN_VERSION
    from processed_casting import VERSION as PROCESSED_VERSION,heard_audio,verify
    processed=packet.get('schema_version')==PROCESSED_VERSION
    human=packet.get('schema_version') in (HUMAN_VERSION,PROCESSED_VERSION)
    fields={'schema_version','project_id','plan','producer','takes','reviews'}
    require(set(packet)==fields|({'human_decisions'} if human else set()),'strict external evidence packet fields required')
    require(packet['schema_version'] in (VERSION,HUMAN_VERSION,PROCESSED_VERSION) and packet['project_id']==project.id and packet['plan']==plan_ref,'external packet plan/project mismatch')
    require(text(verifier) and text(packet['producer']),'named external verifier and producer required')
    require(isinstance(reviewers,list) and (0 if human and not packet['reviews'] else 1)<=len(reviewers)<=16 and all(text(r) for r in reviewers),'explicit authorized external reviewers required')
    allowed={r.strip().casefold() for r in reviewers}
    require(len(allowed)==len(reviewers) and verifier.strip().casefold() not in allowed and packet['producer'].strip().casefold() not in allowed,
            'external hearing must be independent of producer and admitting operator')
    require(isinstance(packet['takes'],list) and 1<=len(packet['takes'])<=256 and isinstance(packet['reviews'],list) and len(packet['reviews'])<=512,'bounded external take/review lists required')
    takes={};durations={};refs=[plan_ref,packet_ref,plan['outline'],plan['catalog'],*plan['analyses'],*plan['source']]
    refs.extend(v['evidence'] for v in plan['voices'].values() if isinstance(v.get('evidence'),dict))
    for row in packet['takes']:
        require(set(row)-(({'delivery_revision'} if human else set())|({'processing'} if processed else set()))=={'role','voice','binding','audio','request_receipt','usage'},'strict external take fields required')
        name,voice=row['role'],row['voice']
        require(name in plan['roles'] and voice in plan['roles'][name]['candidates'],'external take role/stage or voice outside current plan')
        from human_casting import revised_binding
        expected=revised_binding(project,plan,row) if human else binding(plan,name,voice)
        require(row['binding']==expected,'external original request differs from current plan or declared actual delivery')
        require((name,voice) not in takes,'duplicate external take for role/voice')
        receipt=casting.checked(project,row['request_receipt'],'original external request receipt')
        require(receipt.stat().st_size>0,'original external request receipt empty')
        audio=casting.checked(project,row['audio'],'external original audio')
        require(audio.stat().st_size<=50000000,'external original exceeds 50 MB')
        durations[name,voice]=wave_data(audio.read_bytes())[2]
        require(row['usage'] is None or isinstance(row['usage'],dict),'external usage must retain actual object or null')
        if 'processing' in row:
            extra,_=verify(project,plan,plan_ref,row,owners or [],verifier);refs.extend(extra)
        takes[name,voice]=row
        refs.extend([row['audio'],row['request_receipt']])
    if human:
        from human_casting import inspect_decisions
        refs.extend(inspect_decisions(project,plan,packet,owners or [],verifier,takes,durations,reviewers))
    seen=set()
    for row in packet['reviews']:
        require(set(row)-{'answer_pointer'}=={'kind','criterion','reviewer','session','receipt','answer','targets','usage'},'strict external review fields required')
        require(text(row['reviewer']) and row['reviewer'].strip().casefold() in allowed and text(row['session']), 'external hearing reviewer/session not authorized')
        require(row['kind'] in ('role','pair') and isinstance(row['targets'],list) and 1<=len(row['targets'])<=3,'invalid external hearing target kind/count')
        require(row['usage'] is None or isinstance(row['usage'],dict),'external review usage must retain actual object or null')
        receipt=casting.checked(project,row['receipt'],'original external hearing receipt')
        require(receipt.stat().st_size>0,'original external hearing receipt empty')
        target_rows=[];names=set();keys=[]
        for target in row['targets']:
            require(set(target)-(({'binding_sha256'} if human else set())|({'processing_sha256'} if processed else set()))=={'slot','role','voice','audio_sha256','role_sha256'},'exact external hearing slot/role/stage/profile/audio binding required')
            name,voice=target['role'],target['voice'];key=(name,voice)
            require(key in takes and target['audio_sha256']==heard_audio(takes[key])['sha256'] and target['role_sha256']==digest(plan['roles'][name]),
                    'external hearing audio or current role/stage/profile differs')
            if 'processing' in takes[key]:
                require(target.get('processing_sha256')==digest(takes[key]['processing']),'hearing must bind exact processing approval/recipe')
            else:require('processing_sha256' not in target,'raw hearing cannot claim processing')
            if 'delivery_revision' in takes[key] or 'processing' in takes[key]:
                require(target.get('binding_sha256')==digest(takes[key]['binding']),'revised delivery hearing needs exact actual request binding')
            elif 'binding_sha256' in target:
                require(target['binding_sha256']==digest(takes[key]['binding']),'external hearing request binding differs')
            names.add(name);keys.append(key)
            target_rows.append((target['slot'],dict(duration=durations[key])))
        require(len(keys)==len(set(keys)),'duplicate heard external target')
        require(len({t['slot'] for t in row['targets']})==len(row['targets']),'external heard slots must be unique')
        if row['kind']=='role':
            require(not any('delivery_revision' in takes[k] or 'processing' in takes[k] for k in keys),'revised delivery uses human decision, not planned autonomous ratings')
            require(len(names)==1,'role hearing cannot mix separate roles/stages')
            require(row['criterion']=='role-fit','external role hearing criterion differs')
            validate_scores(plan,next(iter(names)),target_rows,answer(project,row))
        else:
            require(len(keys)==2 and len(names)==2 and [t['slot'] for t in row['targets']]==['left','right'],'pair hearing needs distinct left/right roles')
            pair=sorted(names)
            require(pair in plan['co_scene_pairs'],'external pair review outside required current pair scope')
            from voice_stages import permits_shared_actor
            shared=permits_shared_actor(plan,*pair)
            require(row['criterion']==('shared-actor-performance' if shared else 'voice-distinction'),'external ensemble hearing criterion differs')
            validate_pair(target_rows[0][1],target_rows[1][1],answer(project,row))
        key=digest([row['kind'],row['targets']]);require(key not in seen,'duplicate external review target set');seen.add(key)
        refs.extend([row['receipt'],row['answer']])
    # Freeze every dependency, including actual external receipt bytes, not just
    # editable pointers or a newly constructed rating shape.
    dependencies=sorted({(r['path'],r['sha256']) for r in refs})
    audit=dict(schema_version=packet['schema_version'],project_id=project.id,plan=plan_ref,packet=packet_ref,
               verifier=verifier,authorized_reviewers=reviewers,**({'authorized_owners':owners or []} if human else {}),dependencies=[dict(path=p,sha256=s) for p,s in dependencies])
    return plan,packet,audit


class Evidence:
    def __init__(self,project,admission):
        self.project=project;self.admission=admission
        self.seal=checked_json(project,admission,'external evidence authorization')
        require(set(self.seal)=={'audit','attestation'} and self.seal['attestation']==attestation(self.seal['audit']['schema_version']),
                'explicit external verification attestation required')
        self.audit=self.seal['audit'];self.plan=checked_json(project,self.audit['plan'],'external admitted plan')
        authorization(project,self.audit,admission)
        for ref in self.audit['dependencies']:casting.checked(project,ref,'external admitted dependency')
        self.packet=checked_json(project,self.audit['packet'],'external admitted packet')
        require(self.packet['plan']==self.audit['plan'] and self.plan['source']==sources(project,project.data['chapters']),'external admission source or plan changed')
        self.takes={(r['role'],r['voice']):r for r in self.packet['takes']}
        self.human={r['targets'][0]['role']:r for r in self.packet.get('human_decisions',[])}
        self.processing={}
        from processed_casting import verify
        for key,row in self.takes.items():
            if 'processing' in row:
                _,self.processing[key]=verify(project,self.plan,self.audit['plan'],row,
                    self.audit.get('authorized_owners',[]),self.audit['verifier'])

    def human_choice(self,name):
        row=self.human.get(name)
        return row['targets'][0]['voice'] if row else None

    def human_judgment(self,name):
        row=self.human[name]
        record=dict(origin=self.packet['schema_version'],admission=self.admission,decision=row)
        if 'qualification' in row:
            record['qualification']=row['qualification']
            verdict=answer(self.project,row['qualification'])
            verdict=dict(verdict,reason=answer(self.project,row)['reason'])
        else:verdict=answer(self.project,row)
        return casting.publish(self.project,'human-casting-decisions',record),verdict

    def take(self,name,voice):
        from autonomous_casting import wave_data
        try:row=self.takes[name,voice]
        except KeyError:raise MissingEvidence('missing admitted original for '+name) from None
        from processed_casting import heard_audio
        audio=heard_audio(row)
        raw=casting.checked(self.project,audio,'external heard audio').read_bytes()
        record=dict(origin=VERSION,admission=self.admission,role=name,voice=voice,audio=audio,duration=wave_data(raw)[2])
        if name in self.human:record.update(origin=self.packet['schema_version'],binding=row['binding'])
        if 'processing' in row:record.update(raw_audio=row['audio'],processing=row['processing'])
        ref=casting.publish(self.project,'external-takes',record)
        return ref,record

    def judge(self,name,prompt,takes,validator):
        from autonomous_casting import candidates_prompt,pair_prompt
        for row in self.packet['reviews']:
            targets=row['targets']
            if [(t['role'],t['voice'],t['audio_sha256']) for t in targets]!=[(t['role'],t['voice'],t['audio']['sha256']) for t in takes]:continue
            if row['kind']=='role':
                expected=candidates_prompt(self.plan,name,[(t['slot'],take) for t,take in zip(targets,takes)])
                if expected!=prompt:continue
            else:
                left,right=takes
                from voice_stages import same_character,permits_shared_actor
                related=same_character(self.plan,left['role'],right['role'])
                shared=permits_shared_actor(self.plan,left['role'],right['role'])
                # Stage siblings have no required pair; imported pairs must use
                # the same approved shared-actor versus distinction criterion.
                directions={'left':self.plan['roles'][left['role']]['profile']['preferences'],
                            'right':self.plan['roles'][right['role']]['profile']['preferences']} if shared else None
                if directions is not None and related:directions['same_character_presentations']=True
                if pair_prompt(left,right,shared=directions)!=prompt:continue
            value=answer(self.project,row)
            validated=validator(value)
            record=dict(origin=VERSION,admission=self.admission,review=row)
            return casting.publish(self.project,'external-reviews',record),validated
        raise MissingEvidence('missing admitted current hearing or ensemble evidence for '+name)


def approval(project,plan,decision_ref,decision,evidence):
    from autonomous_casting import approval_document
    doc=approval_document(project,plan,decision_ref,decision)
    doc.update(method='verified-external',reviewer='Verified external hearing admitted by '+evidence.audit['verifier'])
    return doc


def validate_approval(project,document):
    from autonomous_casting import execute_plan
    decision_ref=document['casting_decision'];decision=checked_json(project,decision_ref,'external casting decision')
    evidence=Evidence(project,decision['external_admission'])
    plan=current_plan(project,decision['plan'])
    require(plan==evidence.plan,'external decision plan mismatch')
    recomputed=execute_plan(project,decision['plan'],plan,external=evidence)
    require(recomputed==decision and decision['complete'],'external selection incomplete or altered')
    require(document==approval(project,plan,decision_ref,decision,evidence),'external approval differs from verified selection')
    return decision_ref


def operate(project,args,result):
    plan_path=local_path(project.root,args.plan);packet_path=local_path(project.root,args.input)
    plan_ref=file_ref(project,plan_path);packet_ref=file_ref(project,packet_path)
    plan,packet,audit=inspect(project,plan_ref,packet_ref,args.verifier,args.authorized_reviewer,getattr(args,'authorized_owner',None))
    audit_sha=digest(audit)
    result['metrics'].update(admission_sha256=audit_sha,takes=len(packet['takes']),reviews=len(packet['reviews']),new_dispatches=0)
    if packet['schema_version']!=VERSION:result['metrics']['human_decisions']=len(packet['human_decisions'])
    if args.approved_sha256 is None:
        result['status']='dry_run';return
    require(args.approved_sha256==audit_sha and args.attest_verified,'exact admission SHA and explicit authentic-evidence attestation required')
    ref=casting.publish(project,'external-authorizations',dict(audit=audit,attestation=attestation(audit['schema_version'])))
    authorization(project,audit,ref,create=True)
    evidence=Evidence(project,ref)
    from autonomous_casting import execute_plan
    decision=execute_plan(project,plan_ref,plan,external=evidence)
    decision_ref=casting.publish(project,'external-decisions',decision)
    conditional=[n for n,r in decision['selected'].items() if 'processing_requirement' in r]
    if conditional:result['metrics'].update(conditional_processing_roles=conditional,ordinary_render_supported=False)
    result['artifacts'].update(external_admission=ref['path'],casting_decision=decision_ref['path'])
    result['metrics'].update(complete=decision['complete'],unresolved=decision['unresolved'],
                             external_usage=[dict(kind=kind,receipt=r['request_receipt'] if kind=='synthesis' else r['receipt'],usage=r['usage'])
                                             for kind,rows in (('synthesis',packet['takes']),('review',packet['reviews'])) for r in rows])
    if not decision['complete']:
        result['status']='partial';return
    result['artifacts']['casting_approval']=casting.publish(project,'external-approvals',approval(project,plan,decision_ref,decision,evidence))['path']
