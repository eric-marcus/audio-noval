"""Synthetic casting-only sharing: never an identity or hearing shortcut."""
import io
import json
import hashlib
import unittest
import wave
from unittest.mock import patch

from test_autonomous_casting import AutonomousCastingTests as Fixtures
from pipeline_contract import Project, read_json, write_json
import fish_audiobook
import gemini_audio


class VoiceGroups(unittest.TestCase):
    setUp = Fixtures.setUp
    cli = Fixtures.cli
    prepare = Fixtures.prepare
    run_args = Fixtures.run_args
    restrict = Fixtures.restrict
    reviewer_fixture = Fixtures.reviewer_fixture
    fixed_synth = Fixtures.synth_fixture

    def setup_group(self, groups=True, shared=True):
        base_cli = self.cli
        def cli(command, *args, **kw):
            if command == 'outline-review':
                path = self.root / args[1]
                review = read_json(path)
                review['core_roles'] = ['narrator', 'keeper', 'traveler']
                if groups:
                    review['casting_voice_groups'] = [{
                        'roles': ['keeper', 'traveler'],
                        'reason': 'Approved optional actor reuse; retain separate roles and direction',
                        'evidence': [review['body']['findings'][0]['evidence'][0]]}]
                write_json(path, review)
            return base_cli(command, *args, **kw)
        with patch.object(self, 'cli', side_effect=cli):
            self.prepare()
        self.restrict()
        if shared:
            catalog = read_json(self.catalog)
            catalog['roles']['traveler']['candidates'] = ['fish-bravo']
            write_json(self.catalog, catalog)

    def synth(self, text, ids, language, model, request, *, max_attempts):
        self.assertEqual((model, max_attempts), ('s3-pro-free', 1))
        # Distinct actual fixture content for different role-specific material.
        amplitude = 500 + int(hashlib.sha256((text + ids[0]).encode()).hexdigest()[:4], 16) % 4000
        data = io.BytesIO()
        with wave.open(data, 'wb') as wav:
            wav.setparams((1, 2, 44100, 0, 'NONE', 'not compressed'))
            wav.writeframes(amplitude.to_bytes(2, 'little', signed=True) * 44100)
        return data.getvalue(), [1]

    def run_cast(self, status=0, reviewer=None):
        args = self.run_args()
        preview = self.cli('casting-auto', *args)
        with patch.object(fish_audiobook, 'api_key', return_value='fixture'), \
             patch.object(fish_audiobook, 'synthesize', side_effect=self.synth) as synth, \
             patch.object(gemini_audio, 'evaluate_casting', side_effect=reviewer or self.reviewer_fixture) as judge:
            result = self.cli('casting-auto', *args, '--approved-sha256', preview['metrics']['plan_sha256'], status=status)
        return result, synth.call_count, judge.call_count

    def test_explicit_group_allows_same_actor_with_separate_evidence_and_native_lock(self):
        self.setup_group()
        result, synths, judges = self.run_cast()
        self.assertTrue(result['metrics']['complete'])
        self.assertEqual(synths, 3)
        self.assertGreaterEqual(judges, 3)
        decision = read_json(self.root / result['artifacts']['casting_decision'])
        left, right = (decision['selected'][n] for n in ('keeper', 'traveler'))
        self.assertEqual(left['voice'], right['voice'])
        self.assertNotEqual(left['take'], right['take'])
        self.assertNotEqual(left['score'], right['score'])
        self.assertNotIn('traveler', read_json(self.root / result['artifacts']['casting_approval'])['aliases'])
        with patch.object(fish_audiobook, 'synthesize') as synth, patch.object(gemini_audio, 'evaluate_casting') as judge:
            self.cli('approve-bible', '--input', result['artifacts']['casting_approval'])
            synth.assert_not_called(); judge.assert_not_called()
        project = Project(self.config)
        self.assertEqual(project.voices['keeper']['id'], project.voices['traveler']['id'])
        plan = read_json(self.root / decision['plan']['path'])
        self.assertNotEqual(plan['roles']['keeper']['trials'], plan['roles']['traveler']['trials'])
        self.assertNotEqual(plan['roles']['keeper']['profile'], plan['roles']['traveler']['profile'])

        from context_builder import ContextBuilder
        prompt, packet = ContextBuilder(project).prepare(project.chapter('arrival'), 1, 1)
        self.assertEqual(packet['speakers'], ['narrator'])
        self.assertNotIn('casting_voice_groups', prompt)
        self.assertNotIn('Approved optional actor reuse', prompt)
        prompt, packet = ContextBuilder(project).prepare(project.chapter('arrival'), 2, 2)
        self.assertNotIn('traveler', packet['speakers'])

    def test_group_is_permission_not_same_id_requirement(self):
        self.setup_group(shared=False)
        result, _, _ = self.run_cast()
        decision = read_json(self.root / result['artifacts']['casting_decision'])
        self.assertNotEqual(decision['selected']['keeper']['voice'], decision['selected']['traveler']['voice'])

    def test_unapproved_collision_and_rejected_role_never_approve(self):
        self.setup_group(groups=False)
        result, _, _ = self.run_cast(status=3)
        self.assertNotIn('casting_approval', result['artifacts'])

    def test_shared_actor_does_not_skip_each_roles_hearing(self):
        self.setup_group()
        def review(prompt, paths, **kw):
            return self.reviewer_fixture(prompt, paths, reject='"role": "traveler"' in prompt, **kw)
        result, _, _ = self.run_cast(status=3, reviewer=review)
        self.assertNotIn('casting_approval', result['artifacts'])

    def test_separate_scene_group_still_requires_paired_audio(self):
        import casting
        self.setup_group()
        original = casting.chapter_cast
        def separated(*args, **kw):
            roles, aliases, analyses, scenes, beats = original(*args, **kw)
            # Unit fixture: two roles never share a scene.
            return roles, aliases, analyses, [], beats
        with patch.object(casting, 'chapter_cast', side_effect=separated):
            result, _, _ = self.run_cast()
        decision = read_json(self.root / result['artifacts']['casting_decision'])
        pairs = [row for entry in decision['decisions'].values() for row in entry['pair_checks']]
        self.assertEqual(len(pairs), 1)
        self.assertEqual(pairs[0]['criterion'], 'approved shared-actor performance')

    def test_pair_performance_is_still_independently_reviewed(self):
        self.setup_group()
        def review(prompt, paths, **kw):
            value = self.reviewer_fixture(prompt, paths, **kw)
            if 'Rate performance differentiation' in prompt:
                value['answer']['distinctness'] = 1
            return value
        result, _, _ = self.run_cast(status=3, reviewer=review)
        self.assertNotIn('casting_approval', result['artifacts'])

    def test_groups_require_real_disjoint_roles_and_current_evidence(self):
        from outline_review import validate_voice_groups
        from pipeline_contract import validate_schema
        self.setup_group()
        review = read_json(self.root / 'fixture-review.json')
        group = review['casting_voice_groups'][0]
        for roles in (['keeper', 'absent'], ['keeper', 'gatekeeper'], ['keeper', 'narrator']):
            with self.subTest(roles=roles), self.assertRaises(ValueError):
                validate_voice_groups([dict(group, roles=roles)], ['keeper', 'traveler'])
        with self.assertRaises(ValueError):
            validate_voice_groups([group, group], ['keeper', 'traveler'])
        with self.assertRaises(ValueError):
            validate_voice_groups([group], ['keeper', 'traveler'], {})
        for roles in (['keeper'], ['keeper', 'keeper']):
            with self.assertRaises(ValueError):
                validate_schema(dict(review, casting_voice_groups=[dict(group, roles=roles)]), 'outline-review')
        # Editing the saved approved review cannot change an existing plan.
        bible = read_json(self.root / 'artifacts/preproduction/final_bible.json')
        outline = read_json(self.root / bible['outline']['path'])
        path = self.root / outline['interpretation']['path']
        doc = read_json(path)
        doc['review']['casting_voice_groups'][0]['reason'] = 'tampered approval'
        write_json(path, doc)
        with patch.object(fish_audiobook, 'synthesize') as synth, patch.object(gemini_audio, 'evaluate_casting') as judge:
            self.cli('casting-auto', *self.run_args(), status=1)
            synth.assert_not_called(); judge.assert_not_called()

    def test_identical_audio_cannot_substitute_for_separate_material(self):
        self.setup_group()
        # Same voice fixture produces identical samples for both roles: fail closed.
        synth = lambda *a, **kw: self.fixed_synth(*a, **kw)
        args = self.run_args()
        sha = self.cli('casting-auto', *args)['metrics']['plan_sha256']
        with patch.object(fish_audiobook, 'api_key', return_value='fixture'), \
             patch.object(fish_audiobook, 'synthesize', side_effect=synth), \
             patch.object(gemini_audio, 'evaluate_casting', side_effect=self.reviewer_fixture):
            result = self.cli('casting-auto', *args, '--approved-sha256', sha, status=3)
        self.assertNotIn('casting_approval', result['artifacts'])


# Avoid collecting the imported fixture class as another test suite.
del Fixtures
