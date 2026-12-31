"""Synthetic streamed container -> exact #42 canonical -> scoped cosine candidate."""
import copy
import struct
import unittest
from pathlib import Path
from unittest.mock import patch
import test_processed_casting as fixtures
import stream_wav_recovery as recovery
import interval_gain_cosine as cosine
import processed_casting as proc
from pipeline_contract import Project,read_json,write_json,sha256
from preproduction import file_ref
from execution_control import digest

class ProcessedRecovery(unittest.TestCase):
    setUp=fixtures.ProcessedCasting.setUp
    manual_project=fixtures.ProcessedCasting.manual_project
    fixture=fixtures.ProcessedCasting.fixture
    install=fixtures.ProcessedCasting.install
    macro=fixtures.ProcessedCasting.macro
    cli=fixtures.ProcessedCasting.cli
    prepare=fixtures.ProcessedCasting.prepare
    review=fixtures.ProcessedCasting.review
    target=fixtures.ProcessedCasting.target
    save=fixtures.ProcessedCasting.save
    args=fixtures.ProcessedCasting.args
    human_packet=fixtures.ProcessedCasting.human_packet
    separate_qualification=fixtures.ProcessedCasting.separate_qualification
    human_args=fixtures.ProcessedCasting.human_args
    admit_human=fixtures.ProcessedCasting.admit_human
    processed=fixtures.ProcessedCasting.processed
    refresh_approval=fixtures.ProcessedCasting.refresh_approval
    refresh_targets=fixtures.ProcessedCasting.refresh_targets

    def chain(self):
        p=self.processed();take=self.packet['takes'][0]
        canonical=(self.root/take['audio']['path']).read_bytes()
        # Same synthetic PCM, explicitly observed #42 sentinel/header shape.
        pcm=canonical[44:];fmt=canonical[20:36]
        raw=b'RIFF'+struct.pack('<I',0xffffff8a)+b'WAVEfmt '+struct.pack('<I',16)+fmt+b'fshw'+struct.pack('<I',94)+b'\0'*94+b'data'+struct.pack('<I',0xffffff00)+pcm
        (self.root/'provider-stream.wav').write_bytes(raw)
        record=recovery.proof(raw,canonical);write_json(self.root/'exact-recovery.json',record)
        take['audio']=file_ref(p,self.root/'provider-stream.wav')
        write_json(self.root/'stream-request.json',dict(synthetic=True,raw_audio=take['audio'],binding=take['binding']))
        take['request_receipt']=file_ref(p,self.root/'stream-request.json')
        processing=take['processing']
        processing['container_recovery']=dict(version=recovery.VERSION,canonical_audio=file_ref(p,self.root/'narrator.wav'),
            receipt=file_ref(p,self.root/'exact-recovery.json'),implementation_sha256=sha256(Path(recovery.__file__).read_bytes()))
        recipe=read_json(self.root/processing['recipe']['path']);recipe['schema_version']=cosine.VERSION
        write_json(self.root/'chain-recipe.json',recipe)
        derived,_=cosine.transform(canonical,recipe);(self.root/'chain-derived.wav').write_bytes(derived)
        processing.update(recipe=file_ref(p,self.root/'chain-recipe.json'),derived_audio=file_ref(p,self.root/'chain-derived.wav'))
        processing['implementation_sha256']=proc.processor(p,take)[1]
        self.refresh_approval()
        write_json(self.root/'chain-authorization.json',dict(synthetic=True,target=proc.target(p,self.plan,self.plan_ref,take)))
        processing['approval']['receipt']=file_ref(p,self.root/'chain-authorization.json')
        self.refresh_targets();self.save();return p

    def test_exact_chain_native_approval_retains_unknown_and_future_hold(self):
        p=self.chain();result=self.admit_human()
        choice=read_json(self.root/result['artifacts']['casting_decision'])['selected']['narrator']
        info=choice['processing_requirement']['container_recovery']
        self.assertEqual(info['verification']['provider_completeness'],'unknown')
        self.assertEqual(info['verification']['canonical_strict_exit'],0)
        self.assertEqual(info['receipt'],self.packet['takes'][0]['processing']['container_recovery']['receipt'])
        take=read_json(self.root/choice['take']['path'])
        self.assertEqual(take['raw_audio'],self.packet['takes'][0]['audio'])
        self.assertNotEqual(take['raw_audio']['sha256'],info['canonical_audio']['sha256'])
        self.assertNotEqual(take['audio']['sha256'],info['canonical_audio']['sha256'])
        self.cli('approve-bible','--input',result['artifacts']['casting_approval'])
        with self.assertRaisesRegex(ValueError,'controlled processing required'):
            proc.guard_future_use(Project(self.config),dict(scenes=[dict(segments=[dict(speaker='narrator')])]))

    def test_native_recovery_verifier_is_used_and_bad_receipt_cannot_pass(self):
        self.chain()
        with patch('stream_wav_recovery.verify',side_effect=ValueError('synthetic native verifier hold')):
            result=self.cli('casting-reuse',*self.human_args(),status=1)
        self.assertIn('native verifier hold',str(result['errors']))

    def test_missing_stale_or_wrong_typed_chain_bindings_hold(self):
        self.chain();good=copy.deepcopy(self.packet)
        for mutate in (lambda d:d['takes'][0]['processing'].update(container_recovery=None),
            lambda d:d['takes'][0]['processing']['container_recovery'].update(version='invented'),
            lambda d:d['takes'][0]['processing']['container_recovery'].update(implementation_sha256='0'*64),
            lambda d:d['takes'][0]['processing']['container_recovery']['receipt'].update(sha256='0'*64),
            lambda d:d['takes'][0]['processing']['container_recovery']['canonical_audio'].update(sha256='0'*64),
            lambda d:d['takes'][0]['processing']['scope'].update(role='keeper')):
            self.packet=copy.deepcopy(good);mutate(self.packet);self.save()
            self.cli('casting-reuse',*self.human_args(),status=1)

    def test_replaced_receipt_cannot_claim_complete_or_erase_raw_failure(self):
        p=self.chain();chain=self.packet['takes'][0]['processing']['container_recovery']
        original=read_json(self.root/'exact-recovery.json')
        for field,value in (('provider_completeness','complete'),('raw_strict_exit',-1),('pcm_sha256','0'*64)):
            record=dict(original);record[field]=value
            write_json(self.root/'replacement-recovery.json',record)
            chain['receipt']=file_ref(p,self.root/'replacement-recovery.json')
            self.refresh_approval();self.refresh_targets();self.save()
            result=self.cli('casting-reuse',*self.human_args(),status=1)
            self.assertIn('recovery proof',str(result['errors']))

    def test_replaced_canonical_with_own_valid_hash_cannot_replace_physical_pcm(self):
        p=self.chain();take=self.packet['takes'][0];chain=take['processing']['container_recovery']
        canonical=bytearray((self.root/chain['canonical_audio']['path']).read_bytes());canonical[-2]^=1
        (self.root/'replacement-canonical.wav').write_bytes(canonical)
        chain['canonical_audio']=file_ref(p,self.root/'replacement-canonical.wav')
        recipe=read_json(self.root/'chain-recipe.json');recipe['input_sha256']=chain['canonical_audio']['sha256']
        write_json(self.root/'chain-recipe.json',recipe)
        take['processing']['recipe']=file_ref(p,self.root/'chain-recipe.json')
        derived,_=cosine.transform(bytes(canonical),recipe);(self.root/'chain-derived.wav').write_bytes(derived)
        take['processing']['derived_audio']=file_ref(p,self.root/'chain-derived.wav')
        self.refresh_approval();self.refresh_targets();self.save()
        result=self.cli('casting-reuse',*self.human_args(),status=1)
        self.assertIn('not exact canonical lossless PCM',str(result['errors']))

    def test_unsupported_provider_format_and_mismatching_derived_hold(self):
        p=self.chain();good=copy.deepcopy(self.packet)
        raw=(self.root/'provider-stream.wav').read_bytes().replace(b'WAVE',b'RF64',1)
        (self.root/'unsupported.wav').write_bytes(raw)
        self.packet['takes'][0]['audio']=file_ref(p,self.root/'unsupported.wav');self.save()
        self.cli('casting-reuse',*self.human_args(),status=1)
        self.packet=good;take=self.packet['takes'][0]
        derived=bytearray((self.root/'chain-derived.wav').read_bytes());derived[-2]^=1
        (self.root/'chain-derived.wav').write_bytes(derived)
        take['processing']['derived_audio']=file_ref(p,self.root/'chain-derived.wav')
        self.refresh_approval();self.refresh_targets();self.save()
        result=self.cli('casting-reuse',*self.human_args(),status=1)
        self.assertIn('exact approved transformation',str(result['errors']))

    def test_raw_canonical_receipt_and_recipe_tamper_after_grant_hold(self):
        p=self.chain();result=self.admit_human()
        from external_casting import Evidence
        admission=file_ref(p,self.root/result['artifacts']['external_admission'])
        for name in ('provider-stream.wav','narrator.wav','exact-recovery.json','chain-recipe.json','chain-derived.wav'):
            path=self.root/name;old=path.read_bytes();path.write_bytes(old+b' ')
            with self.assertRaises(ValueError):Evidence(p,admission)
            path.write_bytes(old)
        evidence=Evidence(p,admission)
        self.assertEqual(evidence.processing[('narrator',self.packet['takes'][0]['voice'])]['container_recovery']['verification'],
                         read_json(self.root/'exact-recovery.json'))
