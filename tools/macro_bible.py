"""Opt-in, reviewed whole-book Bible inputs. Local analysis remains just in time."""
import copy
import json
from artistic_brief import checked, current, require
from execution_control import digest
from pipeline_contract import local_path, read_json, validate_schema, write_json, sha256


def enabled(project):
    return project.data.get('preproduction', {}).get('basis') == 'macro'


def validate(project, doc):
    from preproduction import sources
    require(enabled(project) and project.data['preproduction']['required'], 'macro basis requires production Bible')
    require(isinstance(doc,dict) and set(doc)-{'casting_voice_groups'} == {'schema_version','project_id','author','sources','artistic_brief','narration','roles','core_roles','questions','review'}, 'strict macro Bible input fields required')
    require(doc['schema_version']=='macro/1' and doc['project_id']==project.id, 'macro Bible identity/version mismatch')
    require(isinstance(doc['author'],str) and doc['author'].strip(), 'macro director author required')
    require(doc['sources']==sources(project,project.data['chapters']), 'macro Bible full source catalog/order/hash changed')
    brief=current(project)
    require(brief is not None and doc['artistic_brief']==project.data.get('artistic_brief'), 'macro Bible requires current reviewed artistic brief')
    # A source manifest alone is not evidence of reading. Require the underlying
    # reviewed brief's explicit note coverage to include every catalogued source.
    covered=[]
    for ref in brief['inputs']:
        note=checked(project,ref)
        covered.extend([r['chapter_id'] for r in note['sources']] if 'sources' in note else [note['chapter_id']])
    require(set(covered)=={c['id'] for c in project.data['chapters']}, 'macro reading notes must cover every catalogued chapter')
    require(isinstance(doc['narration'],dict) and set(doc['narration'])=={'direction'} and isinstance(doc['narration']['direction'],str) and 0<len(doc['narration']['direction'])<=500, 'bounded narration audition direction required')
    roles=doc['roles']
    require(isinstance(roles,dict) and 1<=len(roles)<=2000 and 'narrator' in roles, 'macro audition roles including narrator required')
    for name,role in roles.items():
        require(isinstance(name,str) and name.strip() and len(name)<=100 and name.isprintable(), 'invalid macro role name')
        require(isinstance(role,dict) and set(role)-{'audition_trials','voice_stages','voice_presentations','anonymous_event'}=={'profiles','evidence'}, 'macro role requires profiles, source evidence and optional reviewed audition material')
        require(isinstance(role['profiles'],list) and 1<=len(role['profiles'])<=4 and all(isinstance(p,str) and 0<len(p)<=400 for p in role['profiles']), 'bounded audition profiles required')
        require(isinstance(role['evidence'],list) and 1<=len(role['evidence'])<=8, 'bounded source audition evidence required')
        for ref in role['evidence']:
            require(isinstance(ref,dict) and set(ref)=={'chapter_id','start_line','end_line','quote'}, 'exact audition source evidence required')
            chapter=project.chapter(ref['chapter_id']); lines=project.source(chapter)[1].splitlines()
            lo,hi=ref['start_line'],ref['end_line']
            require(type(lo) is int and type(hi) is int and 1<=lo<=hi<=len(lines), 'invalid audition evidence lines')
            require(isinstance(ref['quote'],str) and 0<len(ref['quote'])<=1500 and ref['quote'] in '\n'.join(lines[lo-1:hi]), 'audition quote absent from cited source')
    require(isinstance(doc['core_roles'],list) and all(isinstance(n,str) for n in doc['core_roles']) and len(doc['core_roles'])==len(set(doc['core_roles'])) and 'narrator' in doc['core_roles'] and set(doc['core_roles'])<=roles.keys(), 'invalid core audition roles')
    require(isinstance(doc['questions'],list) and len(doc['questions'])<=30 and all(isinstance(q,str) and 0<len(q)<=300 for q in doc['questions']), 'bounded macro questions required')
    validate_groups(doc)
    from anonymous_voice import validate_macro as validate_anonymous
    validate_anonymous(project,doc)
    from voice_stages import validate_macro
    validate_macro(project, doc)
    review=doc['review']; body={k:v for k,v in doc.items() if k!='review'}
    require(isinstance(review,dict) and set(review)=={'target_sha256','reviewer','decision','comprehension','coverage','identity','casting','uncertainty','resolutions'}, 'independent macro review required')
    require(review['target_sha256']==digest(body) and review['decision']=='approved', 'macro review rejected or stale')
    require(all(isinstance(review[k],str) and 0<len(review[k].strip())<=800 for k in ('reviewer','comprehension','coverage','identity','casting','uncertainty')), 'macro review must explain all checks')
    require(review['reviewer'].strip().casefold() not in (doc['author'].strip().casefold(),brief['author'].strip().casefold()), 'macro review must be independent of authors')
    require(isinstance(review['resolutions'],dict) and set(review['resolutions'])==set(doc['questions']) and all(isinstance(v,str) and v.strip() for v in review['resolutions'].values()), 'resolve blocking macro questions before auditions')
    from reviewed_casting import validate as validate_materials
    validate_materials(project, doc)
    return doc


def build(project,args,result):
    from preproduction import bible_path, signature, relative, publish, markdown
    require(not any((args.director_model,args.event_chain,args.reuse_volume_analyses,args.director_calls is not None,args.approver,args.approved_director_sha256,args.retry_director_node,args.successor_of,args.max_provider_microusd,args.event_feedback)), 'macro input cannot be combined with legacy director execution options')
    ref={'path':args.macro_input,'sha256':sha256(local_path(project.root,args.macro_input).read_bytes())}
    # This larger private contract contains catalog bindings and audition excerpts,
    # never a writer prompt. Individual brief/note bounds remain unchanged.
    require(local_path(project.root,ref['path']).stat().st_size<=16000000, 'macro Bible input exceeds 16 MB')
    doc=validate(project,read_json(local_path(project.root,ref['path'])))
    result['metrics'].update(basis='macro',covered_chapters=len(doc['sources']),roles=len(doc['roles']))
    if args.dry_run:
        result['status']='dry_run'
        return
    path=bible_path(project)
    bible=dict(schema_version='1.1',basis='macro',project_id=project.id,title=project.data['title'],language=project.data['language'],status='draft',
               sources=doc['sources'],inputs=[ref,doc['artistic_brief']],production_sha256=signature(project),volumes={},chapters={},
               characters={n:dict(aliases=[],profile_refs=[]) for n in doc['roles'] if n!='narrator' and 'anonymous_event' not in doc['roles'][n]},casting={},reviewer=None,resolutions=[],
               questions=doc['questions'],outline=ref)
    validate_schema(bible,'bible');publish(project,path,bible,args.force)
    from pipeline_contract import atomic_write
    atomic_write(path.with_name('FINAL_BIBLE.md'),markdown(bible).encode())
    casting=dict(schema_version='1.0',project_id=project.id,bible_sha256=sha256(path.read_bytes()),reviewer='',voices={n:dict(id=None,title=n,description=n) for n in doc['roles']},aliases={},resolutions=[])
    target=path.with_name('casting-'+casting['bible_sha256'][:12]+'.json')
    if not target.exists(): write_json(target,casting)
    result['artifacts'].update(bible=relative(project,path),outline=ref['path'],casting=relative(project,target))
    result['metrics'].update(status='draft',bible_sha256=casting['bible_sha256'])


def validate_bible(project,bible):
    from preproduction import signature, sources
    require(read_json(project.path)==project.data, 'macro project configuration changed during task')
    require(enabled(project) and bible.get('basis')=='macro','Bible input basis differs from project')
    require(bible['schema_version'] in ('1.1','1.2'), 'macro Bible schema version mismatch')
    require(bible['project_id']==project.id and bible['production_sha256']==signature(project),'macro Bible project settings changed')
    require(bible['sources']==sources(project,project.data['chapters']),'macro Bible source catalog/order/hash changed')
    ref=bible['outline']; path=local_path(project.root,ref['path'])
    require(path.stat().st_size<=16000000, 'macro Bible input exceeds 16 MB')
    raw=path.read_bytes()
    require(sha256(raw)==ref['sha256'],'macro Bible input SHA changed')
    doc=validate(project,json.loads(raw))
    require(bible['inputs']==[ref,doc['artistic_brief']] and bible['chapters']=={} and bible['volumes']=={} and 'ranges' not in bible, 'macro Bible dependency set changed')
    require(bible['characters']=={n:dict(aliases=[],profile_refs=[]) for n in doc['roles'] if n!='narrator' and 'anonymous_event' not in doc['roles'][n]} and bible['questions']==doc['questions'], 'macro Bible role/question set changed')
    if bible['status']=='approved':
        require(bible['schema_version']=='1.2' and 'casting_decision' in bible,'macro Bible requires audio-reviewed casting decision')
        from casting import checked as checked_casting
        decision_path=checked_casting(project,bible['casting_decision'],'approved autonomous casting decision')
        decision=read_json(decision_path)
        if decision.get('mode')=='verified-external-audio-reviewed':
            from external_casting import Evidence
            evidence=Evidence(project,decision['external_admission'])
            require(decision['plan']==evidence.audit['plan'] and evidence.plan['outline']==bible['outline'], 'external approval outline/plan changed')
        require(bible['voice_catalog']==project.data.get('voice_catalog'),'macro Bible voice catalog differs from project')
    return doc


def chapter_cast(project):
    from preproduction import bible_path
    bible=read_json(bible_path(project)); doc=validate_bible(project,bible)
    roles={}
    for name,row in doc['roles'].items():
        roles[name]=copy.deepcopy(row)
        roles[name]['states']=[dict(chapter_id=r['chapter_id'],before='',after='',relationships=[]) for r in row['evidence']]
    # Only actual overlapping cited excerpts imply a co-scene for audition tests.
    from casting import overlaps
    scenes=[]
    for role in roles.values():
        for ref in role['evidence']:
            names=[n for n,r in roles.items() if any(overlaps(ref,e) for e in r['evidence'])]
            if len(names)>1: scenes.append(dict(roles=sorted(names),source=ref,kind='reviewed_macro_excerpt'))
    return roles,{},bible['inputs'],scenes,{c['id']:[] for c in project.data['chapters']}


def local_ref(project,chapter):
    """Full ordered source-facing acceptance is just in time, independent of Bible inputs."""
    from director_reading import checked_history
    members=project.data['chapters']; index=next(i for i,c in enumerate(members) if c['id']==chapter['id'])
    history,_=checked_history(project,members[:index+1],require_all=True)
    return history[chapter['id']][2]


def verify_contexts(project, chapter, prepared):
    if not enabled(project):
        return
    from preproduction import approved_bible
    _, bible_sha = approved_bible(project)
    ref = local_ref(project, chapter)
    require(all(packet.get('local_analysis') == ref and packet['bible_sha256'] == bible_sha
                for _, packet in prepared), 'writer local analysis/Bible changed during generation')


def casting_evidence(doc):
    """Stable casting citations bind separate roles to exact source excerpts."""
    citations={digest(['macro-casting-evidence/1', name, ref])[:20]:
            dict(role=name, sources=[ref])
            for name, role in doc['roles'].items() for ref in role['evidence']}
    citations.update({digest(['macro-presentation-evidence/1',name,row['key'],ref])[:20]:
                      dict(role=name,presentation=row['key'],sources=[ref])
                      for name,role in doc['roles'].items() for row in role.get('voice_presentations',[]) for ref in row['evidence']})
    return citations


def validate_groups(doc):
    if 'casting_voice_groups' not in doc:
        return
    # Reuse the existing #27 group shape, including all bounds and exact fields.
    from pipeline_contract import SCHEMAS, Draft202012Validator
    from outline_review import validate_voice_groups
    schema = read_json(SCHEMAS / 'outline-review.schema.json')
    validator = Draft202012Validator(dict(schema['properties']['casting_voice_groups'],
                                         **{'$defs': schema['$defs']}))
    rows = doc['casting_voice_groups']
    errors = list(validator.iter_errors(rows))
    require(not errors, 'invalid macro casting voice groups: ' + '; '.join(e.message for e in errors[:3]))
    citations = casting_evidence(doc)
    validate_voice_groups(rows, doc['roles'], citations)
    for group in rows:
        cited_roles = {citations[key]['role'] for key in group['evidence']}
        require(cited_roles == set(group['roles']),
                'macro casting group must cite validated excerpts for each exact member role')
        if 'presentation_pairs' in group:
            targets={(r['role'],r['presentation']) for pair in group['presentation_pairs'] for r in pair}
            cited={(citations[key]['role'],citations[key].get('presentation')) for key in group['evidence']}
            require(cited==targets,'scoped casting group must cite exact presentation evidence for every permitted endpoint')
