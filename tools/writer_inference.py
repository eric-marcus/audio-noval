"""Offline, opt-in Adaption writer request policy; no transport or training."""
import json
import math
from execution_control import digest


def request(project, spec, contract):
    from task_harness import read_ref, require, result_contract
    require(isinstance(spec,dict) and set(spec)=={'provider','body','task_class','target_ids','risk_flags','policy','source_scope'},'exact writer inference spec required')
    body=spec['body']
    require(spec['provider']=='adaption' and isinstance(body,dict),'documented Adaption scope only')
    require(set(body)=={'model','messages','max_tokens','temperature','stream','response_format'},'no-tools JSON body required; omit tool_choice')
    require(isinstance(body['model'],str) and body['model'].strip() and body['stream'] is False
            and type(body['temperature']) in (int,float) and math.isfinite(body['temperature'])
            and body['response_format']=={'type':'json_object'} and type(body['max_tokens']) is int and body['max_tokens']>0,'bounded JSON completion body required')
    require(isinstance(body['messages'],list) and body['messages'] and all(isinstance(m,dict) and set(m)=={'role','content'} and m['role'] in {'system','user'} and isinstance(m['content'],str) for m in body['messages']),'source-facing no-tool messages required')
    targets=spec['target_ids']
    require(isinstance(targets,list) and 1<=len(targets)<=256 and all(isinstance(t,str) and t for t in targets) and len(targets)==len(set(targets)),'distinct bounded target IDs required')
    result_contract(contract)
    require(contract['target_ids']==targets,'inference and result target IDs/order must match exactly')
    source_scope=spec['source_scope']
    require(isinstance(source_scope,dict) and set(source_scope)=={'project_id','chapter_id','source_sha256'}
            and source_scope['project_id']==project.id,'exact source scope required')
    chapter=project.chapter(source_scope['chapter_id'])
    from pipeline_contract import sha256
    require(sha256(project.source(chapter)[0])==source_scope['source_sha256'],'stale or different source scope')
    shape={k:v for k,v in contract.items() if k!='target_ids'}
    require(isinstance(spec['task_class'],str) and spec['task_class'] and isinstance(spec['risk_flags'],list) and all(isinstance(r,str) and r for r in spec['risk_flags']),'explicit task class and risk inventory required')
    effort,policy_sha='default',None
    if spec['policy'] is not None:
        policy=json.loads(read_ref(project,spec['policy']))
        fields={'version','provider','model','task_class','target_ids','effort','author','reviewer','decision','evaluation','source_scope','result_shape'}
        require(set(policy)==fields and policy['version']=='writer-inference/2' and policy['effort'] in {'none','low','medium','high'},'explicit documented effort policy required')
        require(isinstance(policy['target_ids'],list) and 1<=len(policy['target_ids'])<=256 and all(isinstance(t,str) and t for t in policy['target_ids']) and len(set(policy['target_ids']))==len(policy['target_ids']),'distinct bounded policy targets required')
        require(policy['source_scope']==source_scope and policy['result_shape']==shape and policy['provider']==spec['provider'] and policy['model']==body['model'] and policy['task_class']==spec['task_class'] and set(targets)<=set(policy['target_ids']),'policy provider/model/task/target scope mismatch')
        require(policy['decision']=='approved' and all(isinstance(policy[k],str) and policy[k].strip() for k in ('author','reviewer')) and policy['author'].strip().casefold()!=policy['reviewer'].strip().casefold(),'distinct independent policy reviewer required')
        evaluation=json.loads(read_ref(project,policy['evaluation']))
        scope={k:policy[k] for k in ('provider','model','task_class','target_ids','effort','source_scope','result_shape')}
        require(isinstance(evaluation,dict) and evaluation.get('reviewer')==policy['reviewer'] and evaluation.get('decision')=='approved' and evaluation.get('scope_sha256')==digest(scope) and evaluation.get('quality_pass') is True and type(evaluation.get('serious_errors')) is int and evaluation['serious_errors']==0,'matched independent evaluation quality gate required')
        policy_sha=spec['policy']['sha256']
        if not spec['risk_flags']:effort=policy['effort']
    result=dict(body)
    if effort!='default':result['reasoning_effort']=effort
    return result,dict(provider=spec['provider'],model=body['model'],task_class=spec['task_class'],effort=effort,policy_sha256=policy_sha,source_scope_sha256=digest(source_scope),result_shape_sha256=digest(shape))


def wire_matches(raw, expected):
    """Reject ambiguous duplicate wire keys, even when the final value matches."""
    def unique(pairs):
        result={}
        for key,value in pairs:
            if key in result:raise ValueError('duplicate wire request field')
            result[key]=value
        return result
    return json.loads(raw,object_pairs_hook=unique)==expected
