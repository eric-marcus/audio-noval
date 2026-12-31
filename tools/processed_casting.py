"""Opt-in controlled audition derivatives; never raw provider takes or automatic processing."""
from pathlib import Path
import casting
from artistic_brief import require
from execution_control import digest
from pipeline_contract import sha256,local_path
import interval_gain

VERSION='external-casting/3'
PROCESS='controlled-processing/1'
CLASS='manual-interval-gain/1'
FUTURE='per-asset-controlled-processing-and-independent-quality-required'


def heard_audio(row):
    return row['processing']['derived_audio'] if 'processing' in row else row['audio']


def processor(project,row):
    from external_casting import checked_json
    recipe=checked_json(project,row['processing']['recipe'],'exact reviewed processing recipe')
    require(isinstance(recipe,dict),'processing recipe object required')
    linear_sha=sha256(Path(interval_gain.__file__).read_bytes())
    if recipe.get('schema_version')==interval_gain.VERSION:return interval_gain,linear_sha,CLASS
    import interval_gain_cosine
    require(recipe.get('schema_version')==interval_gain_cosine.VERSION,'unsupported processing recipe version')
    fingerprint=digest(dict(cosine_sha256=sha256(Path(interval_gain_cosine.__file__).read_bytes()),linear_validation_sha256=linear_sha))
    return interval_gain_cosine,fingerprint,'manual-interval-gain-cosine/1'


def target(project,plan,plan_ref,row):
    _,implementation,_=processor(project,row)
    result=dict(version=PROCESS,implementation_sha256=implementation,
                raw_audio=row['audio'],binding=row['binding'],recipe=row['processing']['recipe'],
                derived_audio=row['processing']['derived_audio'],scope=dict(plan_sha256=plan_ref['sha256'],
                role=row['role'],role_sha256=digest(plan['roles'][row['role']]),voice=row['voice']))
    if 'container_recovery' in row['processing']:result['container_recovery']=row['processing']['container_recovery']
    return result


def verify(project,plan,plan_ref,row,owners,verifier):
    from external_casting import answer,checked_json,text
    proc=row['processing']
    require(isinstance(proc,dict) and set(proc)-{'container_recovery'}=={'version','implementation_sha256','recipe','derived_audio','scope','approval'},'exact controlled processing fields required')
    expected=target(project,plan,plan_ref,row)
    require(proc['version']==PROCESS and proc['implementation_sha256']==expected['implementation_sha256']
            and proc['scope']==expected['scope'],'stale processing implementation or role/plan/voice scope')
    def audio(ref,label):
        require(isinstance(ref,dict) and set(ref)=={'path','sha256'},'exact processing audio reference required')
        require(local_path(project.root,ref['path']).stat().st_size<=interval_gain.LIMIT,'processing audio exceeds bound')
        return interval_gain.bounded_read(casting.checked(project,ref,label),interval_gain.LIMIT)
    raw=audio(row['audio'],'raw processed-candidate take')
    recovery_info=None;recovery_refs=[]
    if 'container_recovery' in proc:
        import stream_wav_recovery as recovery
        chain=proc['container_recovery']
        require(isinstance(chain,dict) and set(chain)=={'version','implementation_sha256','canonical_audio','receipt'},
                'exact container recovery chain required')
        require(chain['version']==recovery.VERSION and chain['implementation_sha256']==sha256(Path(recovery.__file__).read_bytes()),
                'unsupported or stale recovery verifier implementation')
        canonical=audio(chain['canonical_audio'],'exact canonical processing input')
        record=checked_json(project,chain['receipt'],'original exact container recovery receipt')
        verified=recovery.verify(casting.checked(project,row['audio'],'original provider stream'),
            casting.checked(project,chain['canonical_audio'],'canonical processing input'),record)
        require(verified.get('provider_completeness')=='unknown' and verified.get('approval')=='none'
                and verified.get('canonical_strict_exit')==0,'container recovery cannot grant completeness or approval')
        interval_gain.pcm_info(canonical)  # Strict complete format; never process the streaming header.
        raw=canonical
        recovery_refs=[chain['canonical_audio'],chain['receipt']]
        recovery_info=dict(chain,verification=verified)
    recipe=checked_json(project,proc['recipe'],'exact reviewed processing recipe')
    derived=audio(proc['derived_audio'],'processed audition')
    backend,_,processing_class=processor(project,row)
    computed,proof=backend.transform(raw,recipe)
    require(computed==derived,'derived audio is not exact approved transformation; unintended bytes changed')
    approval=proc['approval']
    require(isinstance(approval,dict) and set(approval)-{'answer_pointer'}=={'owner','session','receipt','answer'},'processing approval provenance required')
    allowed={o.strip().casefold() for o in owners}
    require(text(approval['owner']) and approval['owner'].strip().casefold() in allowed
            and approval['owner'].strip().casefold()!=verifier.strip().casefold() and text(approval['session']),
            'processing owner/session not authorized or independent of operator')
    receipt=casting.checked(project,approval['receipt'],'original processing authorization')
    require(receipt.stat().st_size>0,'original processing authorization empty')
    value=answer(project,approval)
    require(set(value)=={'decision','target_sha256','future_use','reason'} and value['decision']=='approved'
            and value['target_sha256']==digest(expected) and value['future_use']==FUTURE and text(value['reason']),
            'exact processing and conditional future-use approval required')
    refs=[proc['recipe'],proc['derived_audio'],approval['receipt'],approval['answer'],*recovery_refs]
    requirement=dict(version=PROCESS,processing_class=processing_class,future_use=FUTURE,
                     processing_sha256=digest(proc),scope=proc['scope'],proof=proof)
    if recovery_info is not None:requirement['container_recovery']=recovery_info
    return refs,requirement


def guard_future_use(project,plan):
    """No native per-render processing admission yet: fail closed, never raw fallback."""
    from preproduction import approved_bible
    from pipeline_contract import read_json
    bible,_=approved_bible(project)
    if not bible or not bible.get('casting_decision'):return
    decision=read_json(casting.checked(project,bible['casting_decision'],'conditional casting decision'))
    if not any('processing_requirement' in r for r in decision.get('selected',{}).values()):return
    casting_plan=read_json(casting.checked(project,decision['plan'],'conditional casting plan'))
    speakers={project.aliases.get(s['speaker'],s['speaker']) for scene in plan['scenes'] for s in scene['segments']}
    for role,choice in decision['selected'].items():
        if 'processing_requirement' not in choice:continue
        canonical=casting_plan['roles'][role].get('canonical_role',role)
        if canonical in speakers:
            raise ValueError('controlled processing required for '+canonical+
                '; ordinary raw rendering/promotion/delivery held pending per-asset processing and independent quality admission')
