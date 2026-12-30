"""Bounded adjacent attribution hypotheses. Independent readers decide semantics."""
import re
from contextvars import ContextVar
from execution_control import digest
from postposed_attribution import _QUOTE


def entries(doc, lines):
    proofs=doc.get('speaker_attributions',[])
    if not proofs:return [],{}
    warnings,targets,used=[],{},set()
    rows=[r for b in doc['beats'] for r in [*b.get('spans',[]),*b.get('scene',{}).get('roles',[])]]
    beat_refs=[r for b in doc['beats'] for r in b['evidence']]
    def fail():raise ValueError('invalid, stale, ambiguous or unsupported adjacent speaker attribution proof')
    def full(ref,n):
        return ref.get('chapter_id')==doc['scope_id'] and ref.get('start_line')==ref.get('end_line')==n and ref.get('quote')==lines[n-1]
    for i,p in enumerate(proofs):
        name,tag,utterances=p['speaker'],p['attribution_line'],p['utterances']
        numbers=[u['line'] for u in utterances]
        if (p['project_id']!=doc['project_id'] or p['chapter_id']!=doc['scope_id']
                or not any(s['chapter_id']==doc['scope_id'] and s['sha256']==p['source_sha256'] for s in doc['sources'])
                or name in ('unknown','narrator') or not numbers or numbers!=sorted(set(numbers))
                or not 1<=numbers[0]<=numbers[-1]<tag<=len(lines) or tag-numbers[0]>=16):fail()
        if numbers!=[n for n in range(numbers[0],tag) if lines[n-1].strip()]:fail()
        prior=next((n for n in range(numbers[0]-1,0,-1) if lines[n-1].strip()),None)
        if prior and _QUOTE.fullmatch(lines[prior-1].strip()):fail()
        context=[r['start_line'] for r in p['evidence']]
        if (not context or context!=sorted(set(context)) or context[-1]!=tag or context[0]>numbers[0]
                or tag-context[0]>=16 or context!=[n for n in range(context[0],tag+1) if lines[n-1].strip()]
                or not all(1<=n<=len(lines) and full(r,n) for r,n in zip(p['evidence'],context))):fail()
        raw=lines[tag-1];text=raw.strip();source_name=p.get('source_name',name)
        if source_name!=name and (p['identity_scope']!='known' or not p.get('identity_binding')):fail()
        if source_name not in text or any(q in text for q in '“”「」『』"') or re.search(r'多年后|多年後|数日后|數日後|后来才|後來才|才知道|终于认出|終於認出|真实身份|真實身份|真名|原来是|原來是|其实是|其實是',text):fail()
        if p['kind']=='named_tag':
            match=re.match(r'(?P<prefix>[^。！？“”「」『』，,]{1,24}的)?'+re.escape(source_name)+r'(?:低声|轻声|大声|缓缓|轻轻|[一-鿿]{1,4}地)?(?:说道|说|道|问道|答道|喊道)[，,。！.!]',text)
            prefix=(match.group('prefix') or '') if match else ''
            others={n for c in doc['characters'] if c['name']!=name for n in [c['name'],*c.get('aliases',[])]}
            if (p['identity_scope']!='known' or not match or re.search(r'模仿|转述|轉述|假冒|听说|聽說|不是',prefix)
                    or any(n and n in prefix for n in others)):fail()
        elif p['kind']=='witnessed_speech':
            heard=re.search(r'听见|听到|听着|听完|聽見|聽到|聽著|聽完',text)
            named_speech=re.search(re.escape(source_name)+r'[^。！？]{0,20}(?:说|說|讲|講|喊|的话|的話|话语|話語|声音|聲音)',text)
            if p['identity_scope']!='known' or not heard or not named_speech:fail()
        elif p['kind']=='observed_caller':
            if p['identity_scope']!='source_local' or not (re.search(r'喊|叫|呼声|呼聲|出声|出聲',text)
                    or (any(mark in lines[numbers[-1]-1] for mark in '！!') and re.search(r'望|看|见|見',text))):fail()
        else:fail()
        profiles=[c for c in doc['characters'] if c['name']==name]
        if not profiles or not any(any(full(r,tag) for r in c['evidence']) for c in profiles):fail()
        if p['identity_scope']=='source_local':
            times=[c.get('as_of_line',max(r['end_line'] for r in c['evidence'])) for c in profiles]
            if (len(times)!=len(set(times)) or not any(t==tag for t in times)
                    or any(c.get('identity_status')!='unknown' or c['aliases'] for c in profiles)):fail()
        elif not any(c.get('identity_status')!='unknown' and any(full(r,tag) for r in c['evidence']) for c in profiles):fail()
        for u in utterances:
            n,lo,hi=u['line'],u['start'],u['end'];source=lines[n-1]
            if ((n,name) in used or not _QUOTE.fullmatch(source.strip()) or not 0<=lo<hi<=len(source)
                    or u['quote']!=source[lo:hi] or u['quote'].strip()!=source.strip()
                    or not any(full(r,n) for r in beat_refs)):fail()
            assigned=[r for r in rows if r['line']==n]
            speech=[]
            for r in assigned:
                if 'start' in r and r['speaker']=='narrator' and r.get('mode')=='narration' and source[r['start']:r['end']].isspace():continue
                speech.append(r)
            if (not speech or any(r['speaker']!=name or r.get('mode','dialogue')!='dialogue'
                    or ('start' in r and (r['start'],r['end'])!=(lo,hi)) for r in speech)):fail()
            used.add((n,name))
        key=f'postposed_proof[{i}]@'+','.join(map(str,context))
        target=dict(speaker=name,identity_scope=p['identity_scope'],utterances=utterances,proof_sha256=digest(p))
        if source_name!=name:target.update(source_name=source_name,identity_binding=p['identity_binding'])
        targets[key]=target
        warnings.append(dict(check=key,line=numbers[0],term=name,later=tag,reason='postposed_proof',
            evidence_lines=context,utterance_lines=numbers,attribution_target=target,
            verify='Independently verify all exact utterances and adjacent observation refer to the same actual speaker. Reject competing, reported/imitated speech, delayed revelation or identity/voice advancement. Python syntax is nomination only. Adjudicate source-local unknown identity honestly.'))
    return warnings,targets


def candidate(doc,lines,row):
    for warning in entries(doc,lines)[0]:
        if row.get('speaker')==warning['term'] and row.get('line') in warning['utterance_lines'] and row.get('mode','dialogue')=='dialogue':
            return warning
    return None


_ALIAS_VALIDATION = ContextVar('source_alias_validation', default=None)


def validate_aliases(project, chapter, doc):
    """A validation-scoped cache avoids recursive rechecking; never survives a call."""
    cache = _ALIAS_VALIDATION.get()
    token = _ALIAS_VALIDATION.set({}) if cache is None else None
    try:
        return _validate_aliases(project, chapter, doc, _ALIAS_VALIDATION.get())
    finally:
        if token is not None:
            _ALIAS_VALIDATION.reset(token)


def _validate_aliases(project, chapter, doc, cache):
    """Only explicit prior accepted alias evidence; never a project-wide resolver."""
    from director_reading import prior_chapters
    from preproduction import analysis_path, file_ref, load_chapter
    from pipeline_contract import sha256
    source_lines,warnings,targets={},{},{}
    earlier={c['id']:c for c in prior_chapters(project,chapter)}
    for i,p in enumerate(doc.get('speaker_attributions',[])):
        raw=p.get('source_name',p['speaker']);binding=p.get('identity_binding')
        if raw==p['speaker']:
            if binding is not None:raise ValueError('alias binding requires a distinct literal source_name')
            continue
        if not binding or p['identity_scope']!='known':raise ValueError('source_name requires prior accepted known alias evidence')
        pronouns={'unknown','narrator','he','she','they','it','you','i','他','她','你','我','他们','她们','此人','那人','这人','對方','对方','某人'}
        if len(raw)<2 or raw.casefold() in pronouns or p['speaker'].casefold() in pronouns:
            raise ValueError('generic referents cannot establish a canonical alias')
        previous=earlier.get(binding['source']['chapter_id'])
        if previous is None:raise ValueError('alias evidence must be from an accepted earlier chapter')
        path=analysis_path(project,'chapter',previous['id'])
        if not path.is_file() or binding['analysis']!=file_ref(project,path):raise ValueError('prior accepted alias analysis changed')
        cache_key=(str(project.root),str(path),binding['analysis']['sha256'])
        if cache_key not in cache:
            prior,_=load_chapter(project,previous)
            if binding['analysis']!=file_ref(project,path):raise ValueError('prior accepted alias analysis changed during validation')
            cache[cache_key]=prior
        prior=cache[cache_key]
        if 'semantic_review' not in prior or binding['source'] not in prior['sources']:raise ValueError('alias evidence needs current independently accepted source')
        prior_raw,prior_text=project.source(previous)
        if sha256(prior_raw)!=binding['source']['sha256']:raise ValueError('prior alias source changed')
        lines=prior_text.splitlines()
        numbers=[r['start_line'] for r in binding['evidence']]
        if (not numbers or numbers!=sorted(set(numbers)) or not 1<=numbers[0]<=numbers[-1]<=len(lines)
                or numbers[-1]-numbers[0]>=16
                or numbers!=[n for n in range(numbers[0],numbers[-1]+1) if lines[n-1].strip()]
                or any(r['chapter_id']!=previous['id'] or r['end_line']!=n or r['quote']!=lines[n-1]
                       for r,n in zip(binding['evidence'],numbers))):raise ValueError('alias proof requires complete exact prior source evidence')
        owners={c['name'] for c in prior['characters'] if raw in [c['name'],*c.get('aliases',[])]}
        known=[c for c in prior['characters'] if c['name']==p['speaker'] and c.get('identity_status')!='unknown' and raw in c.get('aliases',[])]
        if (owners!={p['speaker']} or not known or project.aliases.get(raw,p['speaker'])!=p['speaker']
                or not any(raw in lines[n-1] for n in numbers) or not any(p['speaker'] in lines[n-1] for n in numbers)
                or not any(any(r['start_line']<=n<=r['end_line'] for r in c['evidence']) for c in known for n in numbers if raw in lines[n-1])
                or any(c['name']!=p['speaker'] and raw in [c['name'],*c.get('aliases',[])] for c in doc['characters'])
                or not any(c['name']==p['speaker'] and raw in c.get('aliases',[]) for c in doc['characters'])):
            raise ValueError('missing or competing independently accepted canonical alias')
        key=f'prior_alias[{i}]@'+','.join(map(str,numbers))
        target=dict(speaker=p['speaker'],identity_scope='known',utterances=p['utterances'],proof_sha256=digest(p),source_name=raw,identity_binding=binding)
        source_lines[key]=lines;targets[key]=target
        warnings[key]=dict(reason='prior_alias',check=key,line=p['attribution_line'],evidence_lines=numbers,
            prior_source=binding['source'],prior_analysis=binding['analysis'],evidence=binding['evidence'],
            verify='Independently verify the prior accepted alias and current same actor; no competing name, new identity, voice or future-state inference. Keep canonical roles and listeners unchanged.')
    return source_lines,list(warnings.values()),targets
