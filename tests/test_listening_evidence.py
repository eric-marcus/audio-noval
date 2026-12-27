"""Offline control benchmark and production comparison evidence."""
import copy
import json
import shutil
import unittest
from unittest.mock import patch

import test_preproduction
import test_machine_quality
from director_fixture import reviewed, approve_script
from pipeline_contract import Project, file_sha256, read_json, write_json
from preproduction import file_ref
from test_s3_benchmark import wav
from s3_free_benchmark import verified
from execution_control import digest


class EvidenceTests(unittest.TestCase):
    def setUp(self):
        self.book = test_preproduction.PreproductionTests()
        self.book.setUp()
        self.addCleanup(self.book.doCleanups)
        self.root, self.config, self.cli = self.book.root, self.book.config, self.book.cli

    def benchmark(self, name, n, hold=False):
        flags = ('--controls', name, '--max-requests', '8')
        preview = self.cli('tts-benchmark', *flags)
        with patch('fish_audiobook.api_key', return_value='fixture'), patch(
                'fish_audiobook.synthesize', side_effect=[wav(n+i) for i in range(8)]):
            output = self.cli('tts-benchmark', *flags, '--approved-sha256', preview['metrics']['approval_sha256'])
        sheet = read_json(self.root / output['artifacts']['blind'])
        targets = {r['key'] for r in read_json(self.root / output['artifacts']['protocol'])['rows'] if r['control'] == name}
        sheet['reviewer'] = 'fixture'
        for pair in sheet['pairs']:
            selected = 'A' if any(key in pair['A']['path'] for key in targets) else 'B'
            pair.update(preferred=selected, natural_and_verbatim=True, note='test')
        write_json(self.root / 'fixture.json', sheet)
        return self.cli('tts-benchmark', *flags, '--review', 'fixture.json', *(['--withhold', name] if hold else []))

    def library(self, op, *opts, status=0):
        return self.cli('control-library', '--action', op, '--reviewer', 'fixture', *opts, status=status)

    def revisions(self):
        config = read_json(self.config)
        config['benchmark_versions'] = {'model': 'm1', 'voices': {config['voices']['narrator']['id']: 'v1'}}
        write_json(self.config, config)
        return config

    def test_partial_retest_hold_release_and_local_disable(self):
        self.benchmark('slow', 0, True)
        self.benchmark('soft', 20)
        self.benchmark('slow', 50)
        states = self.library('inspect')['metrics']
        self.assertEqual(states['writer_controls'], ['soft'])
        self.assertEqual(states['controls']['slow']['state'], 'held')
        flags = ('--control', 'slow', '--note', 'fixture', '--approved-sha256', states['controls']['slow']['basis'])
        self.library('release', *flags, '--approved-sha256', 'stale', status=1)
        self.assertIn('slow', self.library('release', *flags)['metrics']['writer_controls'])
        self.library('disable', *flags)
        self.assertEqual(verified(Project(self.config), 'narrator'), ['soft'])
        self.library('export', status=1)

    def test_migrate_legacy_explicit_comparison(self):
        result = self.benchmark('slow', 0)
        project = Project(self.config)
        table = self.root / result['artifacts']['capabilities']
        legacy = project.output / 'benchmark' / (digest(read_json(table)['profile']) + '.json')
        write_json(legacy, file_ref(project, table))
        (self.root / result['artifacts']['library']).unlink()  # pre-index installation
        self.revisions()
        self.assertEqual(verified(Project(self.config), 'narrator'), [])
        result = self.library('migrate', '--input', str(legacy.relative_to(self.root)), '--approved-sha256',
                              file_sha256(legacy), '--note', 'offline verified revisions')
        self.assertEqual(result['metrics']['comparison']['slow'], {'before': 'allowed', 'after': 'allowed'})
        self.assertEqual(verified(Project(self.config), 'narrator'), ['slow'])

    def test_compiler_permissions_reject_a_changed_cache_duration(self):
        self.benchmark('fast', 0)
        project = Project(self.config)
        self.assertEqual(verified(project, 'narrator'), ['fast'])
        receipt = next((project.output / 'benchmark' / 'cache').glob('*.json'))
        record = read_json(receipt)
        record['duration'] += 0.1
        write_json(receipt, record)
        with self.assertRaisesRegex(ValueError, 'invalid or incomplete blind pair'):
            verified(project, 'narrator')

    def test_two_books_no_requests_no_raw_votes_and_reject_drift_or_damage(self):
        config = self.revisions()
        self.benchmark('fast', 0)
        out = self.library('export')
        packet = self.root / out['artifacts']['packet']
        self.assertNotIn('pairs', packet.read_text())
        config['preproduction']['bible'] = 'other/preproduction/final_bible.json'
        config.update(id='other', output_dir='other')
        write_json(self.config, config)
        flags = ('--input', out['artifacts']['packet'], '--approved-sha256', file_sha256(packet))
        with patch('fish_audiobook.synthesize') as synth:
            self.assertEqual(verified(Project(self.config), 'narrator'), [])
            result = self.library('import', *flags)
            first = read_json(self.root / result['artifacts']['library'])
            self.library('import', *flags)
            self.assertEqual(read_json(self.root / result['artifacts']['library']), first)
            self.assertEqual(verified(Project(self.config), 'narrator'), ['fast'])
            self.assertEqual(verified(Project(self.config), 'keeper'), [])
            for target in ('model', 'voices'):
                changed = copy.deepcopy(config)
                if target == 'model':
                    changed['benchmark_versions']['model'] = 'm2'
                else:
                    changed['benchmark_versions']['voices'][config['voices']['narrator']['id']] = 'v2'
                write_json(self.config, changed)
                self.library('import', *flags, status=1)
                self.assertEqual(verified(Project(self.config), 'narrator'), [])
            write_json(self.config, config)
            imported = read_json(self.root / first['path'])['imports'][0]
            (self.root / imported['path']).write_text('{}')
            with self.assertRaisesRegex(ValueError, 'evidence changed'):
                verified(Project(self.config), 'narrator')
            synth.assert_not_called()

@unittest.skipUnless(shutil.which('ffmpeg') and shutil.which('ffprobe'), 'FFmpeg required')
class ComparisonTests(unittest.TestCase):
    def setUp(self):
        fixture = test_machine_quality.MachineQualityTests()
        fixture.setUp()
        self.addCleanup(fixture.doCleanups)
        self.fixture = fixture
        self.root = fixture.root
        config = read_json(fixture.config)
        config['preproduction'] = {'required': True, 'bible': 'artifacts/preproduction/final_bible.json'}
        config['voices']['guest'] = {'id': 'guest', 'title': 'Guest'}
        write_json(fixture.config, config)
        (self.root / 'sources/arrival.txt').write_text('The harbor was quiet.\n"Welcome home,"\n"You knew!"\n')
        book = test_preproduction.PreproductionTests()
        book.root, book.config = self.root, fixture.config
        book.analyze_all()
        analysis = self.root / 'artifacts/preproduction/chapters/arrival.json'
        body = read_json(analysis)
        body['characters'].append(dict(body['characters'][0], name='guest'))
        write_json(analysis, body)
        name = reviewed(book, book.cli('build-bible'))['artifacts']['casting']
        casting = read_json(self.root / name)
        casting['reviewer'] = 'fixture'
        write_json(self.root / name, casting)
        book.cli('approve-bible', '--input', name)
        fixture.project = Project(fixture.config)
        fixture.chapter = fixture.project.chapter('arrival')
        self.spec = {'mode': 'chapter', 'max_redos': 1,
                     'windows': {'setup': [1, 1], 'dialogue': [2, 2], 'reveal': [3, 3]}}
        for index, side in enumerate(('baseline', 'candidate')):
            incoming = read_json(self.root / 'input-plan.json')
            incoming['summary'] = 'fixture ' + side
            incoming['scenes'][0]['segments'][2] = {'speaker': 'guest', 'text': 'You knew!'}
            write_json(self.root / 'comparison-plan.json', incoming)
            fixture.cli('import-plan', '--input', 'comparison-plan.json', '--force')
            receipt = approve_script(fixture.project, fixture.chapter)
            fixture.plan = read_json(fixture.plan_path)
            fixture.directory = fixture.plan_path.parent / 'renders' / side
            fixture.directory.mkdir()
            fixture.audio = fixture.directory / 'mix.wav'
            fixture.rows[2]['speaker'] = 'guest'
            fixture.publish(fixture._wav(lambda t, v: v - index * 100))
            for i, row in enumerate(fixture.manifest['scenes']):
                raw = fixture.directory / f'{i}.wav'
                raw.write_bytes(fixture.clean if i == 0 else fixture._wav(lambda t, v: v - index * 100 - i))
                row.update(raw_asset=raw.name, raw_sha256=file_sha256(raw), voice=fixture.plan['voices'][row['speaker']]['id'])
            fixture.manifest.update(runs_synthesized=2, runs_from_cache=1)
            write_json(fixture.directory / 'manifest.json', fixture.manifest)
            fixture.run_record.update(director_approval=receipt,
                                      render_manifest_sha256=file_sha256(fixture.directory / 'manifest.json'))
            write_json(fixture.directory / 'run.json', fixture.run_record)
            self.spec[side] = {'origin': 'fixture ' + side, 'rework': [],
                               'run_dir': str(fixture.directory.relative_to(self.root))}
        write_json(self.root / 'pair.json', self.spec)

    def compare(self, *args, status=0):
        return self.fixture.cli('chapter-comparison', '--input', 'pair.json', *args, status=status)

    def test_full_qc_blind_order_and_bound_ratings(self):
        before = file_sha256(self.fixture.plan_path)
        self.assertEqual(self.compare('--dry-run')['metrics']['shared_recordings'], 1)
        result = self.compare('--asr-command', json.dumps(self.fixture.command()))
        self.assertEqual(before, file_sha256(self.fixture.plan_path))
        key = read_json(self.root / result['artifacts']['mapping'])
        template = self.root / result['artifacts']['template']
        self.assertNotIn('candidate', template.read_text())
        self.assertNotIn('baseline', template.read_text())
        form = read_json(template)
        selected = next(k for k, v in key['mapping'].items() if v == 'candidate')
        form.update(reviewer='fixture', preference=selected, reason='test')
        for version in form['versions'].values():
            version.update(decision='approved', effort_seconds=4, listened_ranges=[{'start': 0, 'end': 3}])
            for check in version['checks'].values():
                check.update(status='pass', note='test', evidence=[{'start': 1, 'end': 2}])
            for observation in version['observations'].values():
                observation.update(start=1, end=2, note='test', problem=False)
        def score(status=0):
            write_json(self.root / 'ballot.json', form)
            return self.compare('--review', 'ballot.json', status=status)['metrics']
        self.assertEqual(score()['recommendation'], 'expand_pilot')
        form['preference'] = 'tie'
        self.assertEqual(score()['recommendation'], 'insufficient_evidence')
        form['versions'][selected]['observations']['reveal']['problem'] = True
        self.assertEqual(score()['recommendation'], 'rework')
        form['versions'][selected]['listened_ranges'][0]['end'] = 2
        score(status=1)
        (template.parent / '01.wav').write_bytes(b'changed')
        self.compare(status=1)

    def test_unrendered_approved_plans_only_preview(self):
        for side in ('baseline', 'candidate'):
            self.spec[side].pop('run_dir')
        write_json(self.root / 'pair.json', self.spec)
        with patch('fish_audiobook.synthesize') as synth:
            preview = self.compare('--dry-run')
            self.assertGreater(preview['metrics']['estimated_minutes'], 0)
            self.assertEqual(preview['metrics']['missing']['candidate'], 3)
            synth.assert_not_called()

    def test_failed_asr_and_invalid_scope(self):
        result = self.compare('--asr-command', json.dumps(self.fixture.command('omit')), status=3)
        self.assertEqual(result['metrics']['recommendation'], 'rework_technical')
        self.assertNotIn('mapping', result['artifacts'])
        self.spec['windows']['setup'] = [2, 3]
        write_json(self.root / 'pair.json', self.spec)
        self.compare('--dry-run', status=1)

    def test_voice_control_uses_separate_short_same_script_projects(self):
        # Technical samples can inform the voice control only, never the chapter decision.
        for side in ('baseline', 'candidate'):
            child = self.root / side
            child.mkdir()
            shutil.copytree(self.root / 'sources', child / 'sources')
            config = read_json(self.fixture.config)
            config.pop('voice_catalog')
            config.update(id='sample-' + side, voices=dict(self.fixture.project.voices),
                          preproduction={'required': False}, workflow={'mode': 'test', 'chapter_ids': ['arrival']})
            config['voices']['guest']['id'] = side
            write_json(child / 'project.json', config)
            spec = self.spec[side]
            spec['project'] = side + '/project.json'
            directory = child / spec['run_dir']
            shutil.copytree(self.root / spec['run_dir'], directory)
            plan = read_json(directory / 'plan.json')
            plan.pop('bible_sha256')
            plan.update(workflow=config['workflow'], project_id=config['id'])
            plan['voices']['guest']['id'] = side
            write_json(directory / 'plan.json', plan)
            manifest = read_json(directory / 'manifest.json')
            manifest['scenes'][2]['voice'] = side
            manifest['plan_sha256'] = file_sha256(directory / 'plan.json')
            write_json(directory / 'manifest.json', manifest)
            run = read_json(directory / 'run.json')
            run.pop('director_approval')
            run.update(project_id=config['id'], workflow=config['workflow'], plan_sha256=manifest['plan_sha256'],
                       render_manifest_sha256=file_sha256(directory / 'manifest.json'))
            write_json(directory / 'run.json', run)
        write_json(self.root / 'pair.json', self.spec)
        self.compare('--dry-run', status=1)
        self.spec['mode'] = 'voice'
        write_json(self.root / 'pair.json', self.spec)
        self.assertEqual(self.compare('--dry-run')['metrics']['minimum_minutes'], 0.1)
