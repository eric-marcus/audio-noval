"""Local comparison of two complete, approval-bound renders. No synthesis or cloud judge."""
import json
import re
import secrets
import shutil

import machine_quality
from director_gate import approval
from execution_control import Ledger, POLICY, digest
from pipeline_contract import Project, file_sha256, local_path, read_json, write_json
from preproduction import file_ref, relative
from production_quality import CRITERIA, check_range, validate_review
from source_ingest import spoken_source, test_mode

SIDES = ('baseline', 'candidate')
AXES = ('reveal', 'continuity', 'naturalness', 'fatigue')


def coverage(source, plan):
    # Ignore only typographic quotation marks and spacing. Preserve punctuation and digits.
    def clean(text):
        return re.sub(r'[\s“”「」『』"]', '', text)
    original = ''.join(seg.get('particle', {}).get('original', seg['text'])
                       for scene in plan['scenes'] for seg in scene['segments'])
    if clean(original) != clean(spoken_source(source, plan.get("source_title_line"))):
        raise ValueError('full ordered source coverage required before comparison')


def version(project, chapter, entry, voice_only, limit):
    if not entry.get('run_dir'):
        raise ValueError('complete both approved renders before local QC')
    if not entry['origin'].strip():
        raise ValueError('record script provenance for each version')
    render = local_path(project.root, entry['run_dir'])
    plan, run, binding, folder, audio = machine_quality._binding(project, chapter, render, archived=True)
    if not voice_only and (test_mode(project) or not project.data.get('preproduction', {}).get('required')):
        raise ValueError('formal chapter requires production approvals')
    decision = approval(project, chapter, plan, binding['plan_sha256'])
    if run.get('director_approval') != decision:
        raise ValueError('render director approval changed')
    coverage(project.source(chapter)[1], plan)
    manifest = read_json(folder / 'manifest.json')
    voices = {role: item['id'] for role, item in plan['voices'].items()}
    if not voice_only and len(voices.keys() - {'narrator'}) < 2:
        raise ValueError('select a chapter with multiple dialogue roles')
    if voice_only and run['duration'] > POLICY['spot_seconds']:
        raise ValueError('voice comparison requires a short sample')
    assets = {}
    from fish_audiobook import plan_runs
    from voice_stages import run_voice
    expected_voices = {r['id']:run_voice(plan,r) for r in plan_runs(plan,run['config']['compile'])}
    for row in manifest['scenes']:
        raw = local_path(folder, row['raw_asset'])
        if file_sha256(raw) != row['raw_sha256'] or row['voice'] != expected_voices.get(row['id']):
            raise ValueError('selected voice or raw recording changed')
        assets[row['id']] = row['raw_sha256']
    repairs = entry['rework']
    if (not isinstance(repairs, list) or len(repairs) > limit or
            any(r['run_id'] not in assets or not r['note'].strip() for r in repairs)):
        raise ValueError('invalid rework history or redo budget exceeded')
    info = {'binding': binding, 'voices': voices, 'origin': entry['origin'], 'assets': assets,
            'duration': run['duration'], 'runs_from_cache': manifest['runs_from_cache'],
            'runs_synthesized': manifest['runs_synthesized'], 'rework': repairs,
            'impact': manifest.get('impact'), 'director_approval': decision,
            'conditions': {k: run[k] for k in ('provider', 'model', 'config')}}
    return info, plan, run, audio


def preview_plan(project, chapter, entry, voice_only):
    from auto_produce import render
    from fish_audiobook import load_config, DEFAULT_MODEL
    path = project.plan_path(chapter)
    plan = read_json(path)
    coverage(project.source(chapter)[1], plan)
    if not entry['origin'].strip() or entry['rework']:
        raise ValueError('planned version requires an origin and empty rework history')
    if not voice_only and (test_mode(project) or not project.data.get('preproduction', {}).get('required')
                           or len(plan['voices'].keys() - {'narrator'}) < 2):
        raise ValueError('select a production chapter with multiple dialogue roles')
    dry = render(project, chapter, file_sha256(path))
    settings = project.data.get('render', {})
    config = load_config(local_path(project.root, settings['config']) if settings.get('config') else None)[0]
    conditions = {'provider': settings.get('provider', 'fish'), 'model': settings.get('model', DEFAULT_MODEL),
                  'config': config}
    info = {'conditions': conditions, 'binding': {'plan_sha256': file_sha256(path)},
            'voices': {role: item['id'] for role, item in plan['voices'].items()},
            'runs_from_cache': dry['metrics']['cached'], 'missing': dry['metrics']['to_synthesize'],
            'assets': {}, 'requests': dry['artifacts']['requests'], 'duration': None}
    return info, plan, None, None


def inspect(project, chapter, spec, dry_run):
    source = project.source(chapter)[1]
    mode = spec['mode']
    if mode not in ('chapter', 'voice') or type(spec['max_redos']) is not int or spec['max_redos'] < 0:
        raise ValueError('choose chapter or voice and a nonnegative redo budget')
    if mode == 'chapter':
        last = 0
        for key in ('setup', 'dialogue', 'reveal'):
            start, end = spec['windows'][key]
            if not (type(start) is type(end) is int and last < start <= end <= len(source.splitlines())):
                raise ValueError('three ordered source line windows required')
            last = end
    items = {}
    for side in SIDES:
        entry = spec[side]
        book = project
        if 'project' in entry:
            book = Project(local_path(project.root, entry['project']))
        member = book.chapter(chapter['id'])
        if book.source(member)[0] != project.source(chapter)[0] or book.data['language'] != project.data['language']:
            raise ValueError('different chapter source or language')
        if dry_run and not entry.get('run_dir'):
            data = preview_plan(book, member, entry, mode == 'voice')
        else:
            data = version(book, member, entry, mode == 'voice', spec['max_redos'])
        items[side] = (book, member, *data)
    a, b = [items[side][2] for side in SIDES]
    if a['conditions'] != b['conditions'] or (a['duration'] and b['duration'] and
            a['binding']['audio']['sha256'] == b['binding']['audio']['sha256']):
        raise ValueError('comparison requires distinct mixes with identical model, request and mix settings')
    if mode == 'chapter' and a['voices'] != b['voices']:
        raise ValueError('voice changes require a separate same-script voice comparison')
    if mode == 'voice' and (a['voices'] == b['voices'] or items['baseline'][3]['scenes'] != items['candidate'][3]['scenes']):
        raise ValueError('use identical scenes and different voices for a voice comparison')
    overlap = sorted(set(a['assets'].values()) & set(b['assets'].values()))
    contract = {'spec': spec, 'versions': {s: items[s][2] for s in SIDES}, 'shared_recordings': overlap,
                'source_lines': [1, len(source.splitlines())]}
    return items, contract


def template(label, info, run, audio):
    return {'audio': label + audio.suffix, 'audio_sha256': info['binding']['audio']['sha256'],
            'duration': run['duration'], 'runs': [{'id': str(i), 'start': row['start'], 'duration': row['duration']}
                        for i, row in enumerate(run['runs'], 1)],
            'decision': 'pending', 'effort_seconds': None, 'listened_ranges': [], 'issues': [],
            'checks': {k: {'status': 'pending', 'evidence': [], 'note': ''} for k in CRITERIA},
            'observations': {axis: {'start': None, 'end': None, 'note': '', 'problem': None} for axis in AXES}}


def comparison_criteria(plan, run):
    criteria = dict(CRITERIA)
    if machine_quality._uses_listening_baseline(plan, run):
        from listening_baseline import review_guidance
        criteria["acting"] += " 两版共用的听审经验提示：" + review_guidance()
    return criteria


def prepare(project, items, contract, folder, command, result):
    if not command:
        raise ValueError('supply a trusted local --asr-command for both versions')
    reports = {}
    for side, (book, chapter, info, _, run, audio) in items.items():
        report = machine_quality.assess(book, chapter, audio.parent, asr_command=command,
                                        focus=[], gemini_seconds=0, archived=True)
        if any(report[k] != v for k, v in info['binding'].items()):
            raise ValueError('comparison binding changed during QC')
        path = folder / 'private' / (digest(report) + '.json')
        write_json(path, report)
        reports[side] = file_ref(project, path)
        result['artifacts'][side + '_qc'] = relative(project, path)
    if any(read_json(project.root / ref['path'])['technical_status'] != 'technical_candidate' for ref in reports.values()):
        result['metrics']['recommendation'] = 'rework_technical'
        result['status'] = 'partial'
        return
    order = list(SIDES)
    secrets.SystemRandom().shuffle(order)
    mapping = dict(zip(('01', '02'), order))
    ballot = {'session': secrets.token_hex(16), 'reviewer': '', 'preference': '', 'reason': '', 'versions': {}}
    for label, side in mapping.items():
        _, _, info, _, run, audio = items[side]
        row = template(label, info, run, audio)
        ballot['versions'][label] = row
        dest = folder / 'blind' / row['audio']
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(audio, dest)
        if file_sha256(dest) != row['audio_sha256']:
            raise ValueError('anonymous audio changed')
    write_json(folder / 'blind/template.json', ballot)
    first, chapter, _, plan, run, _ = items['baseline']
    # Both renders have identical language and render conditions by inspect().
    # Add only symmetric criteria; never expose the version mapping or old winners.
    write_json(folder / 'blind/criteria.json', comparison_criteria(plan, run))
    write_json(folder / 'blind/source.json', {'lines': first.source(chapter)[1].splitlines(),
                                             'windows': contract['spec'].get('windows', {})})
    key = {'contract': contract, 'mapping': mapping, 'qc': reports, 'template': digest(ballot),
           'source': file_ref(project, folder / 'blind/source.json')}
    write_json(folder / 'private/mapping.json', key)
    write_json(folder / 'private/key.json', file_ref(project, folder / 'private/mapping.json'))


def authenticate(project, folder, contract):
    def read(ref):
        path = local_path(project.root, ref['path'])
        if file_sha256(path) != ref['sha256']:
            raise ValueError('comparison evidence changed')
        return read_json(path)
    key = read(read_json(folder / 'private/key.json'))
    read(key['source'])
    original = read_json(folder / 'blind/template.json')
    if key['contract'] != contract or key['template'] != digest(original):
        raise ValueError('review does not match current comparison')
    for label, side in key['mapping'].items():
        row = original['versions'][label]
        if (file_sha256(local_path(folder / 'blind', row['audio'])) != row['audio_sha256'] or
                read(key['qc'][side])['technical_status'] != 'technical_candidate'):
            raise ValueError('anonymous recording or QC changed')
    return key, original


def score(project, folder, items, key, original, review, result):
    if (review['session'] != original['session'] or set(review['versions']) != {'01', '02'} or
            not review['reviewer'].strip() or not review['reason'].strip() or
            review['preference'] not in ('01', '02', 'tie', 'uncertain')):
        raise ValueError('complete named director comparison required')
    blockers, observations, minutes, ballots = {}, {}, {}, {}
    for label, side in key['mapping'].items():
        row = review['versions'][label]
        base = original['versions'][label]
        if (set(row) != set(base) or any(row[k] != base[k] for k in ('audio', 'audio_sha256', 'duration', 'runs')) or
                set(row['observations']) != set(AXES) or row['decision'] == 'pending'):
            raise ValueError('incomplete or mismatched anonymous review')
        _, _, info, _, run, _ = items[side]
        bound = {k: info['binding'][k] for k in ('project_id', 'chapter_id', 'plan_sha256', 'run_sha256', 'audio')}
        human = {'schema_version': '1.0', **bound, 'reviewer': review['reviewer'],
                 **{k: row[k] for k in ('decision', 'effort_seconds', 'checks', 'listened_ranges', 'issues')}}
        run_ids = {str(i): r['id'] for i, r in enumerate(run['runs'], 1)}
        if any(issue['run_id'] not in run_ids for issue in human['issues']):
            raise ValueError('unknown anonymous run number')
        human['issues'] = [dict(issue, run_id=run_ids[issue['run_id']]) for issue in human['issues']]
        blockers[side] = validate_review(human, bound, run)
        if ('full_listen' in blockers[side] or any(c['status'] == 'pending' for c in row['checks'].values()) or
                row['effort_seconds'] < run['duration']):
            raise ValueError('both versions require a full eight-dimension listen')
        for note in row['observations'].values():
            check_range(note, run['duration'])
            if type(note['problem']) is not bool or not note['note'].strip():
                raise ValueError('provide timed listening observations')
        observations[side] = row['observations']
        minutes[side] = row['effort_seconds'] / 60
        ballots[side] = human
    preference = key['mapping'].get(review['preference'], review['preference'])
    independent = all(set(v['assets'].values()) - set(key['contract']['shared_recordings'])
                      for v in key['contract']['versions'].values())
    regression = any(observations['candidate'][k]['problem'] and not observations['baseline'][k]['problem']
                     for k in AXES)
    if any(blockers.values()) or regression:
        decision = 'rework'
    elif key['contract']['spec']['mode'] == 'voice':
        decision = 'voice_only'
    elif independent and preference == 'candidate' and not any(
            observations['candidate'][k]['problem'] for k in AXES):
        decision = 'expand_pilot'
    else:
        decision = 'insufficient_evidence'
    costs = {}
    for side, human in ballots.items():
        ledger = Ledger(items[side][0])
        ledger.effort(digest(human), human['effort_seconds'])
    for book, *_ in items.values():
        costs[relative(project, book.path)] = Ledger(book).report()
    path = folder / 'private' / ('review-' + digest(review) + '.json')
    write_json(path, review)
    report = {**key, 'review': file_ref(project, path), 'listening_reviews': ballots, 'observations': observations,
              'project_cumulative_costs': costs, 'blockers': blockers, 'preference': preference,
              'minutes': minutes, 'recommendation': decision, 'reason': review['reason']}
    report_path = path.with_name('comparison-' + digest(report) + '.json')
    write_json(report_path, report)
    result['artifacts']['comparison'] = relative(project, report_path)
    result['metrics'].update(recommendation=decision, minutes=minutes, preference=preference, blockers=blockers)


def operate(project, chapter, args, result):
    spec = read_json(local_path(project.root, args.input))
    items, contract = inspect(project, chapter, spec, args.dry_run)
    folder = project.output / 'comparisons' / digest(contract)
    versions = contract['versions']
    seconds = [item['duration'] for item in versions.values()]
    result['metrics'].update(syntheses=0, gemini_seconds=0, shared_recordings=len(contract['shared_recordings']),
                             minimum_minutes=sum(seconds) / 60 if all(seconds) else None,
                             missing={side: entry.get('missing', 0) for side, entry in versions.items()},
                             cached={side: entry['runs_from_cache'] for side, entry in versions.items()})
    if not all(seconds):
        # Planning estimates only. Never record these as listened minutes.
        chinese = project.data['language'].split('-')[0] == 'zh'
        source = project.source(chapter)[1]
        duration = len(re.sub(r'\s', '', source)) / 240 if chinese else len(source.split()) / 150
        result['metrics']['estimated_minutes'] = sum(s / 60 if s else duration for s in seconds)
    if args.dry_run:
        path = folder / 'private/preview.json'
        write_json(path, contract)
        result['artifacts']['preview'] = relative(project, path)
        result['status'] = 'dry_run'
        return
    if not (folder / 'private/key.json').exists():
        if args.review:
            raise ValueError('prepare this comparison before submitting a ballot')
        prepare(project, items, contract, folder, json.loads(args.asr_command or 'null'), result)
        if result['status'] == 'partial':
            return
    key, original = authenticate(project, folder, contract)
    result['artifacts'].update(mapping=relative(project, folder / 'private/mapping.json'),
                               template=relative(project, folder / 'blind/template.json'))
    if args.asr_command:
        from pipeline_contract import sha256
        command_sha = sha256(json.dumps(json.loads(args.asr_command), ensure_ascii=False).encode())
        if any(read_json(project.root / ref['path'])['tiers']['asr']['command_sha256'] != command_sha
               for ref in key['qc'].values()):
            raise ValueError('ASR command differs from the completed comparison')
    if args.review:
        score(project, folder, items, key, original, read_json(local_path(project.root, args.review)), result)
