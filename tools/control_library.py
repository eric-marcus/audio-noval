"""Project-owned index of single-line trials, private decisions and approved summaries."""
from datetime import datetime, timezone
import re

import s3_free
from execution_control import digest
from pipeline_contract import file_sha256, local_path, read_json, write_json
from preproduction import file_ref, relative


def conditions(project, profile):
    import s3_free_benchmark as bench
    versions = project.data.get('benchmark_versions', {})
    return {'provider': 'fish', 'model_version': versions.get('model'),
            'voice_version': versions.get('voices', {}).get(profile['voice']),
            'definitions_sha256': digest([s3_free.ACTIONS, s3_free.TAGS, bench.EXPERIMENTS,
                                           [bench.compile_case(*profile['scripts'][0], c) for c in bench.CONTROLS]]),
            'profile_sha256': digest(profile), **{k: profile[k] for k in
                ('model', 'voice', 'language', 'request', 'compiler', 'endpoint_sha256', 'version')}}


def checked(project, ref):
    path = local_path(project.root, ref['path'])
    if file_ref(project, path) != ref:
        raise ValueError('benchmark evidence changed')
    return read_json(path)


def local_records(project, profile, ref):
    import s3_free_benchmark as bench
    table = checked(project, ref)
    # Old protocols predate revisioned cache keys. Migration binds the exact old
    # pointer to the project revisions without relabelling the original audio.
    if 'voice_version' not in table['profile']:
        profile = {k: v for k, v in profile.items() if k not in ('model_version', 'voice_version')}
    review = checked(project, table['review'])
    folder = local_path(project.root, ref['path']).parent
    contract = read_json(folder / 'protocol.json')
    rows = contract['rows']
    controls = list(dict.fromkeys(r['control'] for r in rows if r['control'] != 'plain'))
    repeats = max(r['take'] for r in rows)
    if (digest(contract) != folder.name or contract['project'] != project.id or
            review['protocol_sha256'] != folder.name or digest(table['profile']) != digest(profile) or
            digest(contract['profile']) != digest(profile) or not 2 <= repeats <= 5 or
            set(controls) - set(bench.CONTROLS) or rows != list(bench.matrix(profile, controls, repeats)) or
            folder / ('capabilities-' + digest(table) + '.json') != local_path(project.root, ref['path']) or
            folder / ('review-' + digest(review) + '.json') != local_path(project.root, table['review']['path'])):
        raise ValueError('invalid benchmark protocol or review')
    # Pair IDs bind each complete cache receipt, including duration and audio SHA.
    # Revalidate those IDs against the approved ballot below. The cached WAV is
    # already hashed, so its samples need not be scanned again to check duration.
    clips = {r['key']: bench.cached(project, r, verify_duration=False) for r in rows}
    if not all(clips.values()):
        raise ValueError('missing benchmark recording')
    sheet, key = bench.pair_sheet(profile, folder.name, rows, clips)
    scores = bench.count_votes(review, sheet, key, profile)
    recordings_by_key = {k: {'audio': clip['audio']['sha256'], 'pcm': bench.pcm_hash(project, clip)}
                         for k, clip in clips.items()}
    for name, score in scores.items():
        recordings = [recordings_by_key[r['key']] for r in rows if r['control'] in ('plain', name)]
        independent = len({r['pcm'] for r in recordings}) == len(recordings)
        held = table['scores'][name]['withheld']
        score.update(independent=independent, withheld=held,
                     effective=independent and score['wins'] == score['pairs'] and not held)
        if type(held) is not bool or score != table['scores'][name]:
            raise ValueError('capability score does not match original votes')
        yield {'control': name, 'protocol': folder.name, 'review': digest(review),
               'recordings': recordings, 'wins': score['wins'], 'held': held}
    if set(scores) != set(table['scores']):
        raise ValueError('unexpected benchmark scores')


def verified_record(record):
    from s3_free_benchmark import CONTROLS
    recordings = record['recordings']
    hashes = [record['protocol'], record['review']]
    for row in recordings:
        hashes.extend((row['audio'], row['pcm']))
    if (any(set(row) != {'audio', 'pcm'} for row in recordings) or
            set(record) != {'protocol', 'review', 'control', 'recordings', 'wins', 'held'} or
            record['control'] not in CONTROLS or type(record['held']) is not bool or
            len(recordings) not in (8, 12, 16, 20) or type(record['wins']) is not int or
            not 0 <= record['wins'] <= len(recordings) // 2 or
            any(not re.fullmatch('[a-f0-9]{64}', h) for h in hashes)):
        raise ValueError('invalid control evidence')
    return (record['wins'] == len(recordings) // 2 and
            len({r['pcm'] for r in recordings}) == len(recordings))


class Library:
    def __init__(self, project, profile, *, legacy=False):
        self.project, self.profile = project, profile
        self.base = project.output / 'benchmark'
        self.match = conditions(project, profile)
        if legacy:
            self.match.update(model_version=None, voice_version=None)
        self.path = self.base / 'library' / (digest(self.match) + '.json')
        self._records = None
        self.data = {'project': project.id, 'match': self.match, 'local': [], 'imports': [], 'decisions': []}
        if self.path.exists():
            saved = checked(project, read_json(self.path))
            if saved['project'] != project.id or saved['match'] != self.match:
                raise ValueError('control library conditions changed')
            self.data = saved
        elif legacy or not project.data.get('benchmark_versions'):
            pointer = self.base / (digest(profile) + '.json')
            if pointer.exists():
                self.data['local'].append(read_json(pointer))

    def store(self, family, doc):
        path = self.path.parent / family / (digest(doc) + '.json')
        if path.exists():
            if read_json(path) != doc:
                raise ValueError('modified control library artifact')
        else:
            write_json(path, doc)
        return file_ref(self.project, path)

    def add(self, family, ref):
        if ref not in self.data[family]:
            self.data[family].append(ref)
            self._records = None

    def records(self):
        if self._records is not None:
            return self._records
        rows = []
        for ref in self.data['local']:
            rows.extend(local_records(self.project, self.profile, ref))
        for ref in self.data['imports']:
            packet = checked(self.project, ref)
            if (set(packet) != {'schema_version', 'source_project', 'authorized_by', 'match', 'records', 'records_sha256'} or
                    digest(packet['records']) != packet['records_sha256'] or packet['match'] != self.match or not packet['authorized_by'].strip() or
                    not packet['source_project'].strip() or packet['schema_version'] != '1.0'):
                raise ValueError('incompatible evidence packet')
            rows.extend(packet['records'])
        # A later editorial hold on the same ballot is not another vote.
        records = {}
        for row in rows:
            verified_record(row)
            identity = digest([row[k] for k in ('control', 'protocol', 'review', 'recordings')])
            previous = records.get(identity)
            if previous and previous['wins'] != row['wins']:
                raise ValueError('inconsistent score for the same ballot')
            if not previous or row['held']:
                records[identity] = row
        self._records = records
        return records

    def status(self):
        grouped = {}
        for row in self.records().values():
            item = grouped.setdefault(row['control'], {'evidence': [], 'positive': False,
                                                       'negative': False, 'held': False})
            item['evidence'].append(digest(row))
            item['held'] |= row['held']
            item['positive' if verified_record(row) else 'negative'] = True
        for name, item in grouped.items():
            item['basis'] = digest(sorted(item['evidence']))
            item['state'] = ('held' if item['held'] else 'conflict' if item['negative'] and item['positive']
                             else 'failed' if item['negative'] else 'allowed')
            for decision in self.data['decisions']:
                if decision['control'] == name:
                    if decision['action'] == 'disable':
                        item['state'] = 'disabled'
                    elif decision['basis'] == item['basis'] and item['positive']:
                        item['state'] = 'allowed'
        return grouped

    def save(self):
        self.status()
        write_json(self.path, self.store('snapshots', self.data))

    def allowed(self):
        states = self.status()
        return [c for c in (*s3_free.ACTIONS, *s3_free.TAGS) if states.get(c, {}).get('state') == 'allowed']


def operate(project, args, result):
    from s3_free_benchmark import protocol
    render = project.data.get('render', {})
    if render.get('provider', 'fish') != 'fish' or render.get('model', s3_free.MODEL) != s3_free.MODEL:
        raise ValueError('control evidence requires the matching Fish model')
    library = Library(project, protocol(project, args.speaker))
    op = args.action
    if op != 'inspect' and not (args.reviewer or '').strip():
        raise ValueError('named authorization required')
    if op in ('import', 'export', 'migrate') and any(
            (library.match[k] or '').strip().lower() in ('', 'unknown', 'latest', 'pending', '未核实', '未知')
            for k in ('model_version', 'voice_version')):
        raise ValueError('verify model and voice versions first')
    if op in ('import', 'migrate'):
        if not args.input:
            raise ValueError('provide --input relative to the book')
        path = local_path(project.root, args.input)
        if file_sha256(path) != args.approved_sha256:
            raise ValueError('approve exact evidence file SHA')
        if op == 'import':
            packet = read_json(path)
            if packet['match'] != library.match or not packet['records']:
                raise ValueError('benchmark version or protocol mismatch')
            ref = library.store('imports', packet)
            library.add('imports', ref)
        else:
            legacy = {k: v for k, v in library.profile.items() if k not in ('model_version', 'voice_version')}
            old = Library(project, legacy, legacy=True)
            pointer = library.base / (digest(legacy) + '.json')
            if path != (old.path if old.path.exists() else pointer) or not (args.note or '').strip():
                raise ValueError('approve the current unversioned index and provide a version verification note')
            before = old.status()
            if not before:
                raise ValueError('no legacy evidence')
            ref = file_ref(project, path)
            for table in old.data['local']:
                library.add('local', table)
            for decision in old.data['decisions']:
                if decision not in library.data['decisions']:
                    library.data['decisions'].append(decision)
            states = library.status()
            comparison = {k: {'before': v['state'], 'after': states[k]['state']} for k, v in before.items()}
            result['metrics']['comparison'] = comparison
            if any(row['before'] != row['after'] for row in comparison.values()):
                raise ValueError('migration would change a legacy decision')
        library.data.setdefault('authorizations', {}).setdefault(ref['sha256'], {
            'action': op, 'reviewer': args.reviewer, 'note': args.note, 'approved_sha256': args.approved_sha256})
    elif op == 'export':
        # Only a digest summary of locally reviewed trials may leave this book.
        records = [row for ref in library.data['local'] for row in local_records(project, library.profile, ref)]
        if not records:
            raise ValueError('no local versioned evidence')
        packet = {'schema_version': '1.0', 'source_project': project.id, 'authorized_by': args.reviewer,
                  'match': library.match, 'records': records, 'records_sha256': digest(records)}
        ref = library.store('exports', packet)
        result['artifacts']['packet'] = ref['path']
        result['metrics']['packet_sha256'] = ref['sha256']
    elif op in ('disable', 'release'):
        item = library.status().get(args.control)
        if (not item or not (args.note or '').strip() or args.approved_sha256 != item['basis'] or
                op == 'release' and not item['positive']):
            raise ValueError('decision requires a tested control, current basis SHA, reason and positive evidence for release')
        decision = {'action': op, 'control': args.control, 'reviewer': args.reviewer, 'note': args.note,
                    'basis': item['basis']}
        history = library.data['decisions']
        if not history or any(history[-1][k] != v for k, v in decision.items()):
            history.append({**decision, 'time': datetime.now(timezone.utc).isoformat()})
    if op == 'inspect':
        from director_reading import uses_chinese_s3
        if uses_chinese_s3(project):
            from listening_baseline import report
            from performance_design import scene_cards, history
            archive = report()["rounds"][2]
            result["metrics"]["scene_library"] = {
                "advisory_only": True, "archive_sha256": archive["manifest_sha256"],
                "tested_voice": archive["voice"], "scenes": scene_cards(library.allowed(), archive),
                "local_observations": history(project, library.profile)}
        index = library.path if library.path.exists() else library.base / (digest(library.profile) + '.json')
        if index.exists():
            result['metrics']['index'] = file_ref(project, index)
    else:
        library.save()
        result['artifacts']['library'] = relative(project, library.path)
    result['metrics'].update(requests=0, match=library.match, controls=library.status(), writer_controls=library.allowed(),
                             decisions=library.data['decisions'], sources={k: library.data[k] for k in ('imports', 'local')})
