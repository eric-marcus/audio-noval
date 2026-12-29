"""Casting-only stage slots, collapsed to one source-time canonical voice lock.

The macro review approves boundaries/material; the ordinary native audition path
must independently hear every slot. No stage key is a writer speaker or alias.
"""
import copy

from artistic_brief import require
from execution_control import digest


def positions(project):
    rows=[]
    for chapter in project.data['chapters']:
        rows.extend((chapter['id'], n) for n in range(1, len(project.source(chapter)[1].splitlines())+1))
    return rows


def bounds(project, rows):
    points=positions(project)
    order={p:i for i,p in enumerate(points)}
    require(isinstance(rows,list) and 2<=len(rows)<=8, 'voice stages require 2..8 explicit contiguous windows')
    cursor=0;keys=set()
    for row in rows:
        key=row.get('key')
        require(isinstance(key,str) and 0<len(key)<=40 and key.isascii() and key.replace('_','').replace('-','').isalnum() and key not in keys,
                'unique opaque voice stage key required')
        keys.add(key)
        for field in ('start','end'):
            ref=row.get(field)
            require(isinstance(ref,dict) and set(ref)=={'chapter_id','line'} and type(ref['line']) is int,
                    'voice stage boundary requires exact chapter and line')
        lo=order.get((row['start']['chapter_id'],row['start']['line']),-1)
        hi=order.get((row['end']['chapter_id'],row['end']['line']),-1)
        require(lo==cursor and hi>=lo, 'voice stage boundaries overlap, have a gap or are out of source order')
        cursor=hi+1
    require(cursor==len(points), 'voice stage boundaries must cover the complete source catalog')
    return order


def validate_macro(project, doc):
    from reviewed_casting import location, validate
    for name, role in doc['roles'].items():
        if 'voice_stages' not in role:continue
        require(name!='narrator' and 'audition_trials' not in role, 'stage character material belongs inside each stage')
        rows=role['voice_stages'];order=bounds(project,rows)
        for row in rows:
            require(set(row)-{'audition_trials'}=={'key','start','end','profiles','evidence'}, 'strict voice stage fields required')
            require(isinstance(row['profiles'],list) and 1<=len(row['profiles'])<=4 and all(isinstance(s,str) and 0<len(s.strip())<=400 for s in row['profiles']),
                    'bounded stage-specific audition profiles required')
            require(isinstance(row['evidence'],list) and 1<=len(row['evidence'])<=8, 'stage-specific source audition evidence required')
            lo=order[(row['start']['chapter_id'],row['start']['line'])];hi=order[(row['end']['chapter_id'],row['end']['line'])]
            for ref in row['evidence']:
                location(project,ref)
                require(lo<=order[(ref['chapter_id'],ref['start_line'])]<=order[(ref['chapter_id'],ref['end_line'])]<=hi,
                        'stage audition evidence outside its approved source window')
            # Attribution remains the canonical role, never the private slot key.
            material={k:v for k,v in row.items() if k in ('profiles','evidence','audition_trials')}
            validate(project, {'roles':dict(doc['roles'],**{name:material})})


def expand_cast(roles, core, settings, groups, scenes):
    """Native audition slots only; no project alias or canonical identity change."""
    expanded={};members={};new_settings={};new_core=set()
    for name,role in roles.items():
        members[name]=[]
        choices=settings.get(name,{}).get('stage_candidates',{})
        require(not set(choices)-{r['key'] for r in role.get('voice_stages',[])}, 'unknown or unapproved casting stage candidate key')
        for row in role.get('voice_stages',[None]):
            slot=name if row is None else '__voice_stage_'+digest([name,row['key']])[:24]
            require(slot not in expanded and (row is None or slot not in roles), 'casting stage slot collision')
            members[name].append(slot)
            value=copy.deepcopy(role)
            if row is not None:
                value={k:copy.deepcopy(v) for k,v in row.items() if k in ('profiles','evidence','audition_trials')}
                value.update(canonical_role=name,voice_stage={k:copy.deepcopy(row[k]) for k in ('key','start','end')})
            expanded[slot]=value
            if name in core:new_core.add(slot)
            if name in settings:new_settings[slot]=copy.deepcopy(settings[name])
            if slot in new_settings:
                new_settings[slot].pop('stage_candidates',None)
            if row is not None and row['key'] in choices:
                new_settings.setdefault(slot,{})['candidates']=copy.deepcopy(choices[row['key']])
            # Canonical overrides cannot replace independent stage-specific trials.
            require(row is None or 'trials' not in new_settings.get(slot,{}), 'put stage trials in the reviewed macro material')
    new_groups=[dict(g,roles=[s for n in g['roles'] for s in members[n]]) for g in groups]
    new_scenes=[dict(scene,roles=[s for n in scene['roles'] for s in members[n]]) for scene in scenes]
    return expanded,new_core,new_settings,new_groups,new_scenes


def same_character(plan, left, right):
    a=plan['roles'][left];b=plan['roles'][right]
    return left!=right and a.get('canonical_role') is not None and a.get('canonical_role')==b.get('canonical_role')


def collapse(plan, selected):
    voices={}
    for name in plan['role_order']:
        role=plan['roles'][name]
        voice={k:plan['voices'][selected[name]['voice']][k] for k in ('id','title','description')}
        if 'voice_stage' not in role:
            voices[name]=voice
            continue
        canonical=role['canonical_role']
        lock=voices.setdefault(canonical,dict(voice,stages=[],stage_sources=plan['source']))
        lock['stages'].append(dict(role['voice_stage'],voice=voice))
    for lock in voices.values():
        if 'stages' in lock:
            order={r['chapter_id']:i for i,r in enumerate(lock['stage_sources'])}
            lock['stages'].sort(key=lambda r:(order[r['start']['chapter_id']],r['start']['line']))
            lock.update(lock['stages'][0]['voice'])
    return voices


def validate_lock(project, lock):
    if 'stages' not in lock:return
    from preproduction import sources
    require(project.data.get('preproduction',{}).get('required') and project.data['preproduction'].get('basis')=='macro',
            'voice stages require the native macro Bible approval path')
    require(lock['stage_sources']==sources(project,project.data['chapters']), 'voice stage source/order/hash changed')
    bounds(project,lock['stages'])
    require(all(row['voice']['id'].strip() for row in lock['stages']), 'stage voice IDs must not be blank')
    require({k:v for k,v in lock.items() if k in ('id','title','description')}==lock['stages'][0]['voice'],
            'default voice must match the first approved stage')


def at(project, lock, chapter_id, line):
    if 'stages' not in lock:return {k:v for k,v in lock.items() if k in ('id','title','description')}
    validate_lock(project,lock)
    require(type(line) is int and 1<=line<=len(project.source(project.chapter(chapter_id))[1].splitlines()),
            'voice selection position outside source')
    order={c['id']:i for i,c in enumerate(project.data['chapters'])}
    return _select(lock,order,(order[chapter_id],line))


def _select(lock,order,pos):
    for row in lock['stages']:
        if (order[row['start']['chapter_id']],row['start']['line'])<=pos<=(order[row['end']['chapter_id']],row['end']['line']):
            return dict(row['voice'])
    raise ValueError('missing approved voice stage at source position')


def bind(project, chapter, body, *, window=None, validate=False):
    """Derive per-segment IDs from full ordered source, never from writer choice.

    Alphanumeric alignment follows the existing native attribution contract;
    oralization must retain particle.original. A segment crossing a voice change
    must be split by the writer; Python never assigns new dialogue or words.
    """
    locks={n:project.voices[n] for n in body['voices']}
    if not any('stages' in v for v in locks.values()):
        require(not any('voice_id' in s for sc in body['scenes'] for s in sc['segments']), 'voice_id requires an approved source-time voice stage')
        return
    from source_ingest import spoken_source
    order={c['id']:i for i,c in enumerate(project.data['chapters'])}
    for lock in locks.values():validate_lock(project,lock)
    lines=spoken_source(project.source(chapter)[1],chapter.get('source_title_line')).splitlines()
    lo,hi=window or (1,len(lines))
    chars=[(c,n) for n,line in enumerate(lines,1) if lo<=n<=hi for c in line if c.isalnum()]
    cursor=0
    for scene in body['scenes']:
        for seg in scene['segments']:
            text=''.join(c for c in seg.get('particle',{}).get('original',seg['text']) if c.isalnum())
            span=chars[cursor:cursor+len(text)]
            require(''.join(c for c,_ in span)==text, 'source-time voice alignment differs from ordered source')
            cursor+=len(text)
            lock=locks[seg['speaker']]
            if 'stages' in lock:
                require(bool(span), 'stage voice segment needs source-bearing text')
                first=_select(lock,order,(order[chapter['id']],span[0][1]))
                used={_select(lock,order,(order[chapter['id']],n))['id'] for n in {n for _,n in span}}
                require(len(used)==1, 'split segment at approved voice stage boundary')
                if validate:
                    require(seg.get('voice_id')==first['id'], 'segment voice differs from approved source-time stage')
                else:
                    require('voice_id' not in seg or seg['voice_id']==first['id'], 'unapproved supplied stage voice')
                    seg['voice_id']=first['id']
            else:
                require('voice_id' not in seg, 'voice_id requires an approved source-time voice stage')
    require(cursor==len(chars), 'source-time voice plan omits source text')


def run_voice(plan, run):
    scene=next(s for s in plan['scenes'] if s['id']==run['scene'])
    ids={scene['segments'][n-1].get('voice_id',plan['voices'][run['speaker']]['id']) for n in run['segments']}
    require(len(ids)==1, 'render run crosses a voice stage change')
    return ids.pop()
