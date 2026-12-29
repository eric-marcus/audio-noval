"""Non-destructive legacy provenance inventory; never creates semantic approval."""
import argparse
import json
from collections import Counter
from execution_control import digest
from pipeline_contract import Project, local_path, read_json, sha256, write_json
from preproduction import BODY_KEYS, analysis_path, load_chapter, validate_analysis


def audit(project, chapter_ids, evidence=()):
    if not chapter_ids or len(set(chapter_ids))!=len(chapter_ids):raise ValueError('explicit distinct chapter IDs required')
    if not isinstance(evidence,(list,tuple)):raise ValueError('explicit evidence reference list required')
    if any(not isinstance(e,dict) or set(e)!={'chapter_id','path','sha256'} or e['chapter_id'] not in chapter_ids for e in evidence):
        raise ValueError('evidence refs must bind a requested chapter/path/SHA')
    rows=[]
    for key in chapter_ids:
        chapter=project.chapter(key);path=analysis_path(project,'chapter',key)
        row=dict(chapter_id=key,status='missing_analysis',native_review_verified=False,render_ready=False,evidence=[])
        rows.append(row)
        if not path.exists():continue
        raw=path.read_bytes();row['original_sha256']=sha256(raw)
        try:
            doc=read_json(path)
            if not isinstance(doc,dict):raise ValueError('analysis must be an object')
        except (ValueError,OSError) as exc:
            row.update(status='invalid_analysis',validation_error=str(exc));continue
        body={k:doc[k] for k in (*BODY_KEYS,'closing_state') if k in doc}
        row['body_sha256']=digest(body)
        source_sha=sha256(project.source(chapter)[0]);row['source_sha256']=source_sha
        row['status']='legacy_requires_current_source_and_final_review'
        try:
            if 'semantic_review' in doc:
                checked,_=load_chapter(project,chapter)
                row.update(status='native_review_verified',native_review_verified=True)
                from director_semantic_review import attribution
                try:attribution(checked);row['attribution_status']='resolved_not_voice_or_render_approval'
                except ValueError as exc:row['attribution_status']='held';row['attribution_error']=str(exc)
            else:
                validate_analysis(project,doc,'chapter',key,[chapter])
                row['legacy_structure']='current_validation_passed_not_reviewed'
        except (ValueError,OSError,KeyError,TypeError) as exc:
            row['validation_error']=str(exc)
            if 'semantic_review' in doc:row['status']='invalid_native_receipt_or_dependencies'
        for ref in (e for e in evidence if e['chapter_id']==key):
            result=dict(reference=ref,status='unverified_legacy_evidence',gaps=[])
            row['evidence'].append(result)
            try:
                raw_review=local_path(project.root,ref['path']).read_bytes()
                if sha256(raw_review)!=ref['sha256']:raise ValueError('review file SHA mismatch')
                old=json.loads(raw_review)
                if not isinstance(old,dict):raise ValueError('unmapped legacy schema')
                for field in ('author','reviewer'):
                    if not isinstance(old.get(field),str) or not old[field].strip():result['gaps'].append('missing/unmapped '+field)
                if not result['gaps'] and old['author'].strip().casefold()==old['reviewer'].strip().casefold():result['gaps'].append('reviewer is author')
                for field,expected in (('source_sha256',source_sha),('body_sha256',digest(body)),('chapter_id',key)):
                    if old.get(field)!=expected:result['gaps'].append('missing/stale/unmapped '+field)
                if old.get('decision')!='approved':result['gaps'].append('missing/rejected/unmapped decision')
                if not result['gaps']:result['status']='legacy_provenance_matched_NOT_native_approval'
            except (ValueError,OSError,KeyError,TypeError) as exc:result['gaps'].append(str(exc))
        # This tool never upgrades legacy status from a preliminary review file.
    return dict(version='legacy-director-audit/1',status='inventory_only',project_id=project.id,
        chapter_ids=chapter_ids,chapters=rows,counts=dict(Counter(r['status'] for r in rows)),
        gates='No receipt created. Reuse content/evidence only through genuine current source/order/final review; no plan/cast/render authorization.')


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--project',required=True);parser.add_argument('--chapters',required=True)
    parser.add_argument('--evidence',help='project-relative JSON list of explicit chapter_id/path/sha256 refs')
    args=parser.parse_args();project=Project(args.project)
    evidence=read_json(local_path(project.root,args.evidence)) if args.evidence else []
    result=audit(project,args.chapters.split(','),evidence)
    path=project.output/'legacy-audit'/(digest(result)+'.json')
    write_json(path,result)
    print(json.dumps(dict(status='inventory_only',report=path.relative_to(project.root).as_posix(),counts=result['counts'])))

if __name__=='__main__':main()
