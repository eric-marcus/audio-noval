"""Source-time checked audition nominations bound by the independent macro review."""
import copy
from bisect import bisect_right
from artistic_brief import require
from pipeline_contract import read_json, SCHEMAS, Draft202012Validator
from casting_cards import QUOTED, UNSAFE, attributed_spans


def location(project, ref, text=None):
    require(isinstance(ref,dict) and set(ref)=={'chapter_id','start_line','end_line','quote'}, 'exact reviewed audition source required')
    chapter=project.chapter(ref['chapter_id']);lines=project.source(chapter)[1].splitlines()
    lo,hi=ref['start_line'],ref['end_line']
    require(type(lo) is int and type(hi) is int and 1<=lo<=hi<=len(lines), 'reviewed audition evidence lines invalid')
    quote=ref['quote']
    require(isinstance(quote,str) and 0<len(quote)<=2000, 'bounded reviewed audition quote required')
    block='\n'.join(lines[lo-1:hi]);start=block.find(quote)
    require(start>=0 and block.find(quote,start+1)<0, 'reviewed audition quote absent or ambiguous; narrow the source range')
    base=sum(len(s)+1 for s in lines[:lo-1]);start+=base;end=start+len(quote)
    if text is not None:
        offset=quote.find(text)
        require(offset>=0 and quote.find(text,offset+1)<0, 'reviewed audition text absent or ambiguous in exact source quote')
        start+=offset;end=start+len(text)
    starts=[0]
    for line in lines:starts.append(starts[-1]+len(line)+1)
    first=bisect_right(starts,start);last=bisect_right(starts,end-1)
    return dict(chapter_id=chapter['id'],start=start,end=end,first_line=first,last_line=last,
                line=lines[first-1],column=start-starts[first-1])


def validate(project, doc):
    if not any('audition_trials' in r for r in doc['roles'].values()):
        return
    schema=read_json(SCHEMAS/'casting-catalog.schema.json')
    shape=copy.deepcopy(schema['properties']['roles']['additionalProperties']['properties']['trials'])
    item=shape['items']
    item['required']+=['source','kind','attribution']
    item['properties'].update(kind={'enum':['dialogue','narration','role_rehearsal']},attribution={
        'type':'object','additionalProperties':False,'required':['speaker','status','reason','evidence'],
        'properties':{'speaker':{'type':'string','minLength':1},'status':{'const':'confirmed'},
                      'reason':{'type':'string','minLength':1,'maxLength':800,'pattern':r'\S'},
                      'evidence':{'type':'array','minItems':1,'maxItems':4,'uniqueItems':True,'items':{'$ref':'#/$defs/source'}}}})
    validator=Draft202012Validator(dict(shape,**{'$defs':schema['$defs']}))
    order={c['id']:i for i,c in enumerate(project.data['chapters'])}
    claimed=[]
    for name,role in doc['roles'].items():
        if 'audition_trials' not in role:continue
        single=role.get('anonymous_event',{}).get('audition_scope')=='single_event'
        scoped=Draft202012Validator(dict(shape,minItems=1,maxItems=1,**{'$defs':schema['$defs']})) if single else validator
        rows=role['audition_trials'];errors=list(scoped.iter_errors(rows))
        require(not errors,'invalid reviewed audition trials: '+'; '.join(e.message for e in errors[:3]))
        emotions=[r['emotion'] for r in rows]
        require(single or 'neutral' in emotions and len(set(emotions))==len(emotions), 'reviewed trials require neutral and distinct expressive deliveries')
        for row in rows:
            text=row['text'];kind=row['kind'];proof=row['attribution']
            require(text.isprintable() and not UNSAFE.search(text), 'reviewed audition text must be plain single-line source text')
            at=location(project,row['source'],text)
            require(at['first_line']==at['last_line'], 'reviewed audition trial must fit one source line')
            require(row['source']['end_line']==at['last_line'], 'reviewed trial source cannot extend into future lines')
            bounds=[location(project,r) for r in role['evidence']]
            require(any(b['chapter_id']==at['chapter_id'] and b['start']<=at['start']<at['end']<=b['end'] for b in bounds), 'reviewed trial exceeds its independently reviewed role evidence')
            quoted=[]
            for match in QUOTED.finditer(at['line']):
                group=next(i for i in range(1,5) if match.group(i) is not None)
                quoted.append((match.start(group),match.end(group)))
            start=at['column'];end=start+len(text)
            if kind=='dialogue':
                require(name!='narrator' and proof['speaker']==name, 'reviewed dialogue attribution must confirm the exact separate role')
                require(any(a<=start<end<=b for a,b in quoted), 'reviewed dialogue must select exact quoted source words')
                for other,prior in claimed:
                    require(other==name or prior['chapter_id']!=at['chapter_id'] or prior['end']<=at['start'] or at['end']<=prior['start'], 'conflicting role attribution for the same audition source span')
                for other in doc['roles']:
                    if other!=name and other!='narrator':
                        require(not any(a<end and start<b for _,a,b in attributed_spans(at['line'],[other])),
                                'reviewed attribution conflicts with a different explicit named source speaker')
                claimed.append((name,at))
            else:
                require((kind=='narration')==(name=='narrator') and proof['speaker']=='narrator', 'source rehearsal is narration, not attributed character speech')
                require(not any(start<b and a<end for a,b in quoted), 'narration rehearsal cannot use another quoted speech span')
            for ref in proof['evidence']:
                evidence=location(project,ref)
                require(order[evidence['chapter_id']]<order[at['chapter_id']] or
                        (evidence['chapter_id']==at['chapter_id'] and ref['end_line']<=at['last_line']),
                        'reviewed audition attribution cannot cite future source evidence')


def trials(project, role):
    """Keep the reviewed attribution in native audition provenance; compile only text."""
    selected=[]
    for row in role['audition_trials']:
        at=location(project,row['source'],row['text'])
        selected.append(dict(copy.deepcopy(row),source_text=row['text'],scene='Independently reviewed source audition',
                             source_span=dict(line=at['first_line'],start=at['column'],end=at['column']+len(row['text'])),
                             oralization='verbatim reviewed source; no generated words'))
    return selected


def catalog_projection(rows):
    return [{k:row[k] for k in ('emotion','text','source')} for row in rows]
