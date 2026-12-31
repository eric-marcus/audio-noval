"""Read-only mechanical PRECAST hold inventory. Never a script or approval."""
import argparse
import json
from collections import Counter

from pipeline_contract import Project,read_json,local_path,sha256,validate_schema
from preproduction import analysis_path,load_chapter,wrap
from precast import MODES,editorial
from execution_control import READ_ONLY
from source_ingest import narration_start, author_notices


def scan(doc,source,chapter,*,grouping=None,coverage=(),limit=100,approved_performers=()):
    lines=source.splitlines();start=narration_start(lines,chapter.get('source_title_line'))
    findings=[]
    def add(kind,line=None,**refs):
        findings.append(dict(kind=kind,**({'line':line} if line is not None else {}),**refs))
    spans={};roles={}
    for b in doc['beats']:
        for s in b.get('spans',[]):spans.setdefault(s['line'],[]).append(s)
        for r in b.get('scene',{}).get('roles',[]):roles.setdefault(r['line'],[]).append(r)
    known={'narrator',*(c['name'] for c in doc['characters'] if c.get('identity_status')!='unknown')}
    known.update(approved_performers)
    notice_lines={r['line'] for r in author_notices(source)}
    for n in sorted(notice_lines):
        if any((r.get('speaker'),r.get('mode'))!=('narrator','narration') for r in [*spans.get(n,[]),*roles.get(n,[])]):
            add('author_notice_attribution_conflict',n,interpretation='hold for independent scope review; do not discard narrative')
    nonempty={n for n,t in enumerate(lines,1) if n>=start and t.strip() and n not in notice_lines}
    for n in sorted(nonempty):
        text=lines[n-1];assigned=sorted(spans.get(n,[]),key=lambda s:s['start'])
        if not assigned:
            cues=roles.get(n,[]);choices={(r['speaker'],r.get('mode')) for r in cues}
            if len(choices)>1 or len(cues)!=len(choices):add('ambiguous_whole_line_assignment',n)
            elif choices:
                speaker,mode=next(iter(choices));assigned=[dict(start=0,end=len(text),speaker=speaker,mode=mode)]
            elif any(c in text for c in '“”「」『』"'):
                add('missing_quote_line_assignment',n,interpretation='quote marker alone does not establish speech; source review or explicit justified narrative span required')
        cursor=0
        for row in assigned:
            lo,hi=row['start'],row['end']
            if lo!=cursor or not 0<=lo<hi<=len(text):add('span_partition',n,start=lo,end=hi,expected_start=cursor)
            cursor=hi
            if row['speaker'] not in known or row.get('mode') not in MODES:
                add('unresolved_vocalization',n,start=lo,end=hi,speaker_unresolved=row['speaker'] not in known,mode_unresolved=row.get('mode') not in MODES,
                    interpretation='strict preparation holds; honest partial preparation may retain this uncertainty')
            if 0<=lo<hi<=len(text) and not text[lo:hi].strip() and ((row['speaker'],row.get('mode'))!=('narrator','narration') or not text[:hi].isspace()):
                add('nonleading_or_nonnarrative_whitespace',n,start=lo,end=hi)
        if assigned and cursor!=len(text):add('span_end_coverage',n,covered_end=cursor,source_end=len(text))
    beats={b['id']:b for b in doc['beats']}
    groups=grouping if grouping is not None else [[b['id']] for b in doc['beats']]
    valid=isinstance(groups,list) and bool(groups) and all(isinstance(g,list) and g for g in groups) and [k for g in groups for k in g]==list(beats)
    covered=set();last=start-1
    if not valid:add('invalid_grouping',interpretation='must cover each native beat once in original order; no automatic regrouping')
    else:
        for i,group in enumerate(groups):
            ranges=[(max(start,min(r['start_line'] for r in beats[k]['evidence'])),max(r['end_line'] for r in beats[k]['evidence'])) for k in group]
            lo=min(a for a,b in ranges);hi=max(b for a,b in ranges)
            if lo<=last:add('scene_range_overlap',lo,group=i+1,beat_ids=group,previous_end=last,end_line=hi)
            if len(group)>1:
                gaps=[n for n in sorted(nonempty) if lo<=n<=hi and not any(a<=n<=b for a,b in ranges)]
                for n in gaps:add('grouping_semantic_gap',n,group=i+1,beat_ids=group)
            selected={n for n in nonempty if lo<=n<=hi}
            if not selected:add('empty_scene_group',lo,group=i+1,beat_ids=group)
            covered.update(selected);last=hi
        metadata=next((n for n in range(start,len(lines)+1) if editorial(lines[n-1])),len(lines)+1)
        missing={n for n in nonempty-covered if n<metadata}
        supplied=set()
        if not isinstance(coverage,(list,tuple)):add('invalid_coverage_map')
        else:
            for row in coverage:
                n=row.get('line') if isinstance(row,dict) else None
                if type(n) is not int or n not in missing or n in supplied or set(row)!={'line','quote'} or row['quote']!=lines[n-1]:
                    add('invalid_coverage_entry',n if type(n) is int else None)
                else:supplied.add(n)
        for n in sorted(missing-supplied):add('uncovered_narrative_line',n,interpretation='supply independently justified exact coverage or hold; no inferred scene boundary')
    counts=dict(Counter(f['kind'] for f in findings))
    return dict(status='diagnostic_only',renderable=False,approval=False,readiness='not_assessed',
                not_exhaustive=True,counts=counts,counts_may_overlap=True,total_findings=len(findings),truncated=len(findings)>limit,findings=findings[:limit])


def cast_inventory(doc,voices,aliases,limit=32):
    """Labels against configured locks only; never infer people, aliases or approval."""
    entries={}
    for beat in doc['beats']:
        for row in [*beat.get('spans',[]),*beat.get('scene',{}).get('roles',[])]:
            label=row['speaker'];name=aliases.get(label,label);mode=row.get('mode')
            kind=('unresolved_mode_or_identity' if label=='unknown' or mode not in MODES else
                  'configured_speaker' if name in voices else 'unassigned_speaker')
            item=dict(line=row['line'],label=label,resolved=name,mode=mode,kind=kind,
                      declared_alias=name!=label,event_only=row.get('anonymous_voice_role')==label)
            entries[(row['line'],label,mode,'speaker')]=item
            if 'to' in row:
                target=row['to']
                entries[(row['line'],target,None,'addressee')]=dict(line=row['line'],label=target,
                    kind='source_addressee_only',requires_voice=False)
    rows=sorted(entries.values(),key=lambda r:(r['line'],r['kind'],r['label']))
    return dict(status='configured_catalog_comparison_only',approval=False,
                counts=dict(Counter(r['kind'] for r in rows)),labels=rows[:limit],omitted=max(0,len(rows)-limit))


def main(argv=None):
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--project',required=True);parser.add_argument('--chapters',required=True)
    parser.add_argument('--input',help='one private candidate body/analysis JSON; one chapter only; never considered accepted')
    parser.add_argument('--grouping');parser.add_argument('--coverage');parser.add_argument('--limit',type=int,default=100)
    args=parser.parse_args(argv)
    token=READ_ONLY.set(True)
    try:
        project=Project(args.project);ids=args.chapters.split(',')
        if not 1<=len(ids)<=2 or len(ids)!=len(set(ids)) or not 1<=args.limit<=200 or (args.input and len(ids)!=1):raise ValueError('select one or two distinct chapters, limit 1..200; candidate input needs one chapter')
        grouping=read_json(local_path(project.root,args.grouping)) if args.grouping else {}
        coverage=read_json(local_path(project.root,args.coverage)) if args.coverage else {}
        if not isinstance(grouping,dict) or not isinstance(coverage,dict):raise ValueError('grouping and coverage must be chapter maps')
        reports=[]
        for key in ids:
            chapter=project.chapter(key);raw,source=project.source(chapter)
            path=local_path(project.root,args.input) if args.input else analysis_path(project,'chapter',key)
            if path.stat().st_size>8000000:raise ValueError('analysis input exceeds 8 MB')
            data=path.read_bytes();doc=json.loads(data)
            if 'schema_version' not in doc:doc=wrap(project,'chapter',key,[chapter],doc)
            validate_schema(doc,'analysis')
            from preproduction import sources
            if doc['scope_id']!=key or doc['project_id']!=project.id or doc['sources']!=sources(project,[chapter]):raise ValueError('analysis/source binding differs; no stale cross-source scan')
            acceptance='unverified_candidate';native_error=None
            if not args.input:
                try:load_chapter(project,chapter);acceptance='native_analysis_validated'
                except (ValueError,OSError,KeyError,TypeError) as exc:native_error=type(exc).__name__ # No raw source or claims in output.
            mapped=[]
            if acceptance=='native_analysis_validated':
                from anonymous_voice import project_document
                try:
                    doc=project_document(project,chapter,doc,partial=True)
                    mapped=[s for b in doc['beats'] for s in b.get('spans',[]) if s.get('anonymous_voice_role')==s['speaker']]
                except (ValueError,OSError,KeyError,TypeError):native_error='AnonymousAssignmentHold'
            report=scan(doc,source,chapter,grouping=grouping.get(key),coverage=coverage.get(key,()),limit=args.limit,
                        approved_performers={s['speaker'] for s in mapped})
            report['cast_label_inventory']=cast_inventory(doc,project.voices,project.aliases,args.limit)
            report['anonymous_performance_assignments']=[dict(line=s['line'],start=s['start'],end=s['end'],source_identity='unknown',performer='approved_event_only') for s in mapped[:args.limit]]
            report.update(chapter_id=key,source_sha256=sha256(raw),analysis_sha256=sha256(data),analysis_status=acceptance,native_validation_error=native_error)
            reports.append(report)
        print(json.dumps(dict(status='diagnostic_only',renderable=False,approval=False,chapters=reports),ensure_ascii=False));return 0
    except (ValueError,OSError,KeyError,TypeError) as exc:
        print(json.dumps(dict(status='error',error_type=type(exc).__name__,renderable=False,approval=False)));return 1
    finally:READ_ONLY.reset(token)


if __name__=='__main__':raise SystemExit(main())
