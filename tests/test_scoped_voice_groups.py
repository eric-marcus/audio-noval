"""Exact presentation permissions; no private material, audio or providers."""
import copy
import unittest

import test_macro_bible as fixtures
from pipeline_contract import Project,write_json,read_json
from preproduction import file_ref
from execution_control import digest
from macro_bible import casting_evidence,chapter_cast
from voice_stages import expand_cast


class ScopedGroups(unittest.TestCase):
    setUp=fixtures.MacroBibleTests.setUp
    manual_project=fixtures.MacroBibleTests.manual_project
    fixture=fixtures.MacroBibleTests.fixture
    install=fixtures.MacroBibleTests.install
    macro=fixtures.MacroBibleTests.macro
    cli=fixtures.MacroBibleTests.cli

    def document(self):
        _,doc=self.macro()
        for name,keys in (('keeper',['early','mature']),('traveler',['original','mature','return'])):
            doc['roles'][name]['voice_presentations']=[dict(key=k,profiles=['Clear fixture presentation'],evidence=copy.deepcopy(doc['roles'][name]['evidence'])) for k in keys]
        pairs=[[dict(role='keeper',presentation='early'),dict(role='traveler',presentation='return')],
               [dict(role='keeper',presentation='mature'),dict(role='traveler',presentation='mature')]]
        endpoints={(r['role'],r['presentation']) for pair in pairs for r in pair}
        evidence=[key for key,row in casting_evidence(doc).items() if (row['role'],row.get('presentation')) in endpoints]
        doc['casting_voice_groups']=[dict(roles=['keeper','traveler'],reason='Only these independently reviewed presentation pairs may share an actor',evidence=evidence,presentation_pairs=pairs)]
        self.save(doc)
        return doc

    def save(self,doc):
        doc['review']['target_sha256']=digest({k:v for k,v in doc.items() if k!='review'})
        write_json(self.root/'macro.json',doc)

    def expanded(self,doc):
        self.cli('build-bible','--macro-input','macro.json','--force')
        roles,_,_,scenes,_=chapter_cast(Project(self.config))
        expanded,_,_,groups,_=expand_cast(roles,set(doc['core_roles']),{},doc['casting_voice_groups'],scenes)
        return expanded,groups

    def test_only_reviewed_edges_share_and_original_retains_distinction(self):
        doc=self.document();roles,groups=self.expanded(doc)
        lookup={(r['canonical_role'],r['voice_stage']['key']):name for name,r in roles.items() if 'canonical_role' in r}
        allowed={frozenset(g['roles']) for g in groups}
        expected={frozenset([lookup['keeper','early'],lookup['traveler','return']]),
                  frozenset([lookup['keeper','mature'],lookup['traveler','mature']])}
        self.assertEqual(allowed,expected)
        from voice_stages import permits_shared_actor
        plan=dict(roles=roles,casting_voice_groups=groups)
        for a in ('early','mature'):
            for b in ('original','mature','return'):
                self.assertEqual(permits_shared_actor(plan,lookup['keeper',a],lookup['traveler',b]),
                                 (a,b) in {('early','return'),('mature','mature')})
        self.assertTrue(permits_shared_actor(plan,lookup['traveler','original'],lookup['traveler','return']))
        self.assertEqual(set(roles)-set(lookup.values()),{'narrator'})

    def test_missing_wrong_endpoint_evidence_duplicate_or_unknown_scope_hold(self):
        good=self.document()
        changes=[lambda d:d['casting_voice_groups'][0]['presentation_pairs'][0][1].update(presentation='unknown'),
                 lambda d:d['casting_voice_groups'][0]['presentation_pairs'].append(list(reversed(d['casting_voice_groups'][0]['presentation_pairs'][0]))),
                 lambda d:d['casting_voice_groups'][0]['evidence'].pop(),
                 lambda d:d['casting_voice_groups'][0]['presentation_pairs'][0][1].update(role='keeper'),
                 lambda d:d['casting_voice_groups'][0]['presentation_pairs'][0][1].update(presentation='original')]
        for change in changes:
            bad=copy.deepcopy(good);change(bad);self.save(bad)
            self.cli('build-bible','--macro-input','macro.json','--dry-run',status=1)
        bad=copy.deepcopy(good);bad['casting_voice_groups'][0].pop('presentation_pairs');write_json(self.root/'macro.json',bad)
        self.cli('build-bible','--macro-input','macro.json','--dry-run',status=1)

    def test_legacy_group_still_expands_explicit_role_permission(self):
        doc=self.document();group=doc['casting_voice_groups'][0];group.pop('presentation_pairs')
        group['evidence']=[key for key,row in casting_evidence(doc).items() if row['role'] in group['roles'] and 'presentation' not in row]
        self.save(doc);roles,groups=self.expanded(doc)
        self.assertEqual(len(groups),1);self.assertEqual(len(groups[0]['roles']),5)

    def test_native_preview_keeps_exact_pairs_and_unshared_distinction(self):
        doc=self.document();self.expanded(doc);p=Project(self.config)
        ids=['vn','v0','v1','original']
        write_json(self.root/'provider.json',dict(items=[dict(_id=v,state='trained',title=v,description='Clear voice') for v in ids]))
        write_json(self.root/'catalog.json',dict(schema_version='1.0',method='api-recommended',note='Synthetic source-free metadata',
            voices=[dict(id=v,title=v,description='Clear voice',evidence=file_ref(p,self.root/'provider.json')) for v in ids],
            roles={'narrator':dict(candidates=['vn']),
                   'keeper':dict(stage_candidates={'early':['v0'],'mature':['v1']}),
                   'traveler':dict(stage_candidates={'original':['original'],'mature':['v1'],'return':['v0']})}))
        result=self.cli('casting-auto','--input','catalog.json','--model','fixture-audio','--max-requests','0','--max-audio-seconds','0','--max-model-calls','0')
        plan=read_json(self.root/result['artifacts']['casting_plan'])
        from voice_stages import permits_shared_actor
        lookup={(r['canonical_role'],r['voice_stage']['key']):n for n,r in plan['roles'].items() if 'canonical_role' in r}
        for a,b in [('early','return'),('mature','mature')]:
            left,right=lookup['keeper',a],lookup['traveler',b]
            self.assertTrue(permits_shared_actor(plan,left,right))
            self.assertIn(sorted((left,right)),plan['co_scene_pairs'])
            self.assertEqual(plan['roles'][left]['candidates'],plan['roles'][right]['candidates'])
        original=lookup['traveler','original']
        for a in ('early','mature'):
            other=lookup['keeper',a]
            self.assertFalse(permits_shared_actor(plan,other,original))
            self.assertIn(sorted((other,original)),plan['co_scene_pairs'])
        self.assertNotIn('casting_approval',result['artifacts'])
