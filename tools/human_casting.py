"""Verified owner casting authority, separate from numerical autonomous ratings.

No identity authentication is inferred from JSON. The external admission's
separate local operator must authenticate the retained owner session first.
"""
from artistic_brief import require
from execution_control import digest

VERSION='external-casting/2'


def revised_binding(project,plan,row):
    """Only delivery can change: keep every reviewed source trial and control."""
    import s3_free
    from pipeline_contract import local_path,read_json
    from external_casting import binding
    expected=binding(plan,row['role'],row['voice'])
    if 'delivery_revision' not in row:return expected
    revisions=row['delivery_revision'];trials=plan['roles'][row['role']]['trials']
    require(isinstance(revisions,list) and len(revisions)==len(trials),'delivery revision must retain every exact source trial in order')
    options=s3_free.settings({})[1]
    config=project.data.get('render',{}).get('config')
    if config:
        render=read_json(local_path(project.root,config))
        if render.get('compile',{}).get('profile')==s3_free.MODEL:options=s3_free.settings(render)[1]
    table=options.get('pronunciations',{}) if plan['language'].split('-')[0]=='zh' else {}
    require(all(isinstance(d,dict) for d in revisions),'delivery revision needs compiler delivery objects')
    expected['compiled']='\n'.join(s3_free.segment(dict(text=t['text'],delivery=d),table) for t,d in zip(trials,revisions))
    require(len(expected['compiled'].encode())<=options['max_bytes'],'revised audition exceeds S3 byte limit')
    return expected


def validate_answer(plan,name,duration,value,*,qualification=False):
    """Validate authentic hearing findings, never synthesize numerical ratings."""
    from autonomous_casting import _number
    from external_casting import text
    fields={'decision','heard_complete','identity','role_fit','pronunciation','hard','reason','findings',
            'trials','residual_defects','quality_approval'}
    if qualification:fields-= {'decision','quality_approval'}
    require(isinstance(value,dict) and set(value)==fields,'exact qualitative hearing fields required; no inferred scores')
    require((qualification or value['decision']=='select' and value['quality_approval'] is False) and value['heard_complete'] is True,
            'complete actual hearing required; selection is not blanket quality approval')
    require(all(value[k]=='pass' for k in ('identity','role_fit','pronunciation')),
            'owner selection cannot override identity, role or pronunciation hold')
    require(text(value['reason']) and text(value['findings']),'actual hearing reasons and qualitative findings required')
    defects=value['residual_defects']
    require(isinstance(defects,list) and len(defects)<=32 and all(text(d) for d in defects),'explicit bounded residual defects required')
    trials=value['trials'];n=len(plan['roles'][name]['trials'])
    require(isinstance(trials,list) and len(trials)==n,'qualification hearing must cover every actual source trial')
    previous=0
    for i,row in enumerate(trials,1):
        require(isinstance(row,dict) and set(row)=={'trial','start','end','note'} and type(row['trial']) is int and row['trial']==i,
                'ordered actual trial evidence required')
        a,b=row['start'],row['end']
        require(_number(a) and _number(b) and previous<=a<b<=duration and text(row['note']),'qualification hearing range outside actual audio')
        previous=b
    hard=value['hard']
    require(isinstance(hard,dict) and set(hard)==set(plan['roles'][name]['profile']['hard']),'qualification required traits incomplete')
    for row in hard.values():
        require(isinstance(row,dict) and set(row)=={'verdict','note','trial'} and row['verdict']=='pass' and text(row['note'])
                and type(row['trial']) is int and 1<=row['trial']<=n,'qualification required trait needs actual passing audible evidence')
    if plan['roles'][name].get('audition_scope')=='single_event':
        # No conversion of event-specific evidence to ordinary role authority.
        require(False,'single-event casting retains its native event-count hearing contract')
    return value


def inspect_decisions(project,plan,packet,owners,verifier,takes,durations,reviewers):
    from external_casting import text,answer
    require(isinstance(owners,list) and len(owners)<=16 and all(text(o) for o in owners),'explicit authorized human owners required')
    allowed={o.strip().casefold() for o in owners}
    require(len(allowed)==len(owners) and verifier.strip().casefold() not in allowed,'owner provenance requires a distinct admitting operator')
    rows=packet['human_decisions']
    require(isinstance(rows,list) and len(rows)<=len(plan['roles']),'bounded human decisions required')
    seen=set();refs=[]
    import casting
    for row in rows:
        require(isinstance(row,dict) and set(row)-{'answer_pointer','qualification'}=={'owner','session','receipt','answer','targets'},'strict human decision provenance fields required')
        require(text(row['owner']) and row['owner'].strip().casefold() in allowed and text(row['session']),'human owner/session is not authorized')
        require(isinstance(row['targets'],list) and len(row['targets'])==1,'owner decision binds one exact selected role/take')
        target=row['targets'][0]
        require(set(target)-{'processing_sha256'}=={'slot','role','voice','audio_sha256','role_sha256','binding_sha256'} and target['slot']=='selected','exact human role/profile/request/audio target required')
        name,voice=target['role'],target['voice'];key=(name,voice)
        require(key in takes and name not in seen,'missing or duplicate human selected take')
        from processed_casting import heard_audio
        take=takes[key]
        if 'processing' in take:
            require('qualification' in row and target.get('processing_sha256')==digest(take['processing']),
                    'processed owner choice requires exact processing and separate independent qualification')
        else:require('processing_sha256' not in target,'raw owner choice cannot claim processing')
        require(target['audio_sha256']==heard_audio(take)['sha256'] and target['role_sha256']==digest(plan['roles'][name])
                and target['binding_sha256']==digest(takes[key]['binding']),'human selection audio/profile/actual request differs')
        receipt=casting.checked(project,row['receipt'],'original human owner decision receipt')
        require(receipt.stat().st_size>0,'original human owner decision receipt empty')
        if 'qualification' in row:
            selection=answer(project,row)
            require(set(selection)=={'decision','reason','quality_approval'} and selection['decision']=='select'
                    and selection['quality_approval'] is False and text(selection['reason']),
                    'brief owner selection requires actual decision/reason; no implied qualification')
            q=row['qualification']
            require(isinstance(q,dict) and set(q)-{'answer_pointer'}=={'reviewer','session','receipt','answer','targets'},
                    'separate independent qualification provenance required')
            reviewer=q['reviewer']
            excluded=allowed|{verifier.strip().casefold(),packet['producer'].strip().casefold()}
            require(text(reviewer) and reviewer.strip().casefold() in {r.strip().casefold() for r in reviewers}
                    and reviewer.strip().casefold() not in excluded and text(q['session']),
                    'qualification hearer must be authorized and independent of owner/producer/operator')
            require(q['targets']==row['targets'],'qualification must bind exact selected audio/profile/actual request')
            qr=casting.checked(project,q['receipt'],'original independent qualification receipt')
            require(qr.stat().st_size>0,'original independent qualification receipt empty')
            validate_answer(plan,name,durations[key],answer(project,q),qualification=True)
            refs.extend([q['receipt'],q['answer']])
        else:
            validate_answer(plan,name,durations[key],answer(project,row))
        refs.extend([row['receipt'],row['answer']]);seen.add(name)
    revised={r['role'] for r in packet['takes'] if 'delivery_revision' in r or 'processing' in r}
    require(revised<=seen,'adjusted delivery requires explicit exact human selection')
    return refs
