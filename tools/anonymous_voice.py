"""One-event performance assignment, never a source-person identity."""
import copy
from artistic_brief import require
from pipeline_contract import read_json,local_path,sha256


def validate_macro(project,doc):
    occupied=set()
    for name,role in doc['roles'].items():
        if 'anonymous_event' not in role:continue
        event=role['anonymous_event']
        require(name not in ('unknown','narrator') and not {'voice_stages','voice_presentations'} & role.keys(),'anonymous event needs its own casting-only role, not an identity/presentation')
        require(set(event)-{'audition_scope'}=={'source','start','end','voices','canonical_identity'} and event['voices']==1 and type(event['voices']) is int and event['canonical_identity'] is None,'anonymous event requires independently established single voice and no canonical identity')
        require('audition_scope' not in event or event['audition_scope']=='single_event','unsupported anonymous audition scope')
        if event.get('audition_scope')=='single_event':require(len(role.get('audition_trials',[]))==1,'single-event audition needs exactly one reviewed trial')
        ref=event['source'];chapter=project.chapter(ref['chapter_id']);lines=project.source(chapter)[1].splitlines()
        require(ref['start_line']==ref['end_line'] and 1<=ref['start_line']<=len(lines) and ref['quote']==lines[ref['start_line']-1],'anonymous event requires one exact complete source line')
        lo,hi=event['start'],event['end'];require(type(lo) is int and type(hi) is int and 0<=lo<hi<=len(ref['quote']) and ref['quote'][lo:hi].strip(),'anonymous event span invalid')
        key=(ref['chapter_id'],ref['start_line'],lo,hi)
        require(key not in occupied,'duplicate anonymous event assignment');occupied.add(key)
        require(role.get('audition_trials'),'anonymous event needs explicit independently reviewed source audition trials')
        for trial in role['audition_trials']:
            require(trial.get('kind')=='dialogue' and trial['source']==ref and trial['text']==ref['quote'][lo:hi].strip('“”「」『』"'),'anonymous audition must use only the exact audible event words')
        require(ref in role['evidence'],'anonymous event must be part of reviewed role evidence')
    for group in doc.get('casting_voice_groups',[]):
        require(not any('anonymous_event' in doc['roles'][n] for n in group['roles']),'anonymous event cannot inherit another role actor or identity permission')


def checks(doc):
    return [f"anonymous_voice[{i}:{j}]@{s['line']}" for i,b in enumerate(doc['beats']) for j,s in enumerate(b.get('spans',[])) if 'anonymous_voice_role' in s]


def roles(project):
    settings=project.data.get('preproduction',{})
    if settings.get('basis')!='macro' or not settings.get('bible'):return {}
    path=local_path(project.root,settings['bible']);bible=read_json(path)
    if bible.get('status')!='approved' or settings.get('bible_sha256')!=sha256(path.read_bytes()):return {}
    from casting import checked
    doc=read_json(checked(project,bible['outline'],'approved anonymous casting input'))
    return {n:r['anonymous_event'] for n,r in doc['roles'].items() if 'anonymous_event' in r}


def project_document(project,chapter,doc,*,partial=False):
    selected=[s for b in doc['beats'] for s in b.get('spans',[]) if 'anonymous_voice_role' in s]
    if not selected:return doc
    allowed=roles(project)
    if partial and not allowed:return doc
    from preproduction import approved_bible
    approved_bible(project)
    require('semantic_review' in doc,'anonymous performance needs accepted independent source/final review')
    result=copy.deepcopy(doc);mapped=set()
    for b in result['beats']:
        for s in b.get('spans',[]):
            if 'anonymous_voice_role' not in s:continue
            name=s['anonymous_voice_role'];require(name in allowed,'anonymous event has no approved cast role')
            require(name not in project.aliases and not any(name==c['name'] or name in c['aliases'] for c in doc['characters']), 'anonymous performer cannot be a source character or alias')
            event=allowed[name];ref=event['source']
            require(s['speaker']=='unknown' and s['mode']=='dialogue' and 'voice_presentation' not in s,'anonymous assignment cannot replace a known speaker, uncertain mode or presentation')
            require((chapter['id'],s['line'],s['start'],s['end'])==(ref['chapter_id'],ref['start_line'],event['start'],event['end']),'anonymous performance outside approved exact event')
            require(name not in mapped,'anonymous event reused more than once');mapped.add(name)
            s['speaker']=name
        lines={s['line'] for s in b.get('spans',[]) if 'anonymous_voice_role' in s}
        if 'scene' in b:
            b['scene']['roles']=[r for r in b['scene'].get('roles',[]) if not (r['line'] in lines and r['speaker']=='unknown')]
    return result


def validate_scope(project,chapter,plan,window=None):
    allowed=roles(project);used={s['speaker'] for b in plan['scenes'] for s in b['segments']}&allowed.keys()
    if not used:return
    from source_ingest import spoken_source
    lines=spoken_source(project.source(chapter)[1],chapter.get('source_title_line')).splitlines()
    lo,hi=window or (1,len(lines));chars=[(c,n,col) for n,t in enumerate(lines,1) if lo<=n<=hi for col,c in enumerate(t) if c.isalnum()];pos=0
    for scene in plan['scenes']:
        for seg in scene['segments']:
            text=''.join(c for c in seg.get('particle',{}).get('original',seg['text']) if c.isalnum());span=chars[pos:pos+len(text)];pos+=len(text)
            require(''.join(c for c,_,_ in span)==text,'anonymous assignment needs ordered source coverage')
            if seg['speaker'] in used:
                require('particle' not in seg,'anonymous event cannot add or rewrite spoken words')
                event=allowed[seg['speaker']];ref=event['source']
                require(span and all(chapter['id']==ref['chapter_id'] and n==ref['start_line'] and event['start']<=col<event['end'] for _,n,col in span),'anonymous cast voice outside its approved event')
    require(pos==len(chars),'anonymous assignment omits source')
