"""Source-free editorial coverage, no synthesis or implicit story deletion."""
import unittest
from unittest.mock import patch
from source_ingest import author_notices, spoken_source
from pipeline_contract import Project
from test_precast import PrecastTests
import precast

class AuthorNoticeTests(unittest.TestCase):
    setUp=PrecastTests.setUp
    fixture=PrecastTests.fixture
    run_step=PrecastTests.run_step
    approval=PrecastTests.approval
    def test_notice_source_mask_and_controls(self):
        notice='　作者公告：今晚的更新推迟，感谢支持。'
        source='叙述。\r\n'+notice+'\r\n后文。\r\n'
        rows=author_notices(source)
        self.assertEqual(len(rows),1)
        row=rows[0]
        self.assertEqual(source[row['char_start']:row['char_end']],notice)
        view=spoken_source(source,None)
        self.assertEqual(len(view),len(source))
        self.assertEqual(view.splitlines(),['叙述。',' '*len(notice),'后文。'])
        for text in ['他说：“作者公告：今晚更新推迟。”','作者公告：他走入大厅。','更新通知响起。','作者公告可能影响更新。','作者公告：更新城门上的告示。']:
            self.assertEqual(author_notices(text),[],text)
    def test_informal_update_and_reader_gratitude(self):
        positives=['稍晚还会加更两章，大家稍等。','谢谢读者甲的两万个平台币打赏。',
                   '明天晚些还有两章加更，请稍等。','感谢ExampleReader的20万起点币打赏。',
                   '今晚稍晚还会有3章加更，请大家稍等！','谢谢Reader_42的2000起点币打赏。',
                   '谢谢盟主的六千起点币打赏，承蒙关照！']
        for notice in positives:
            for indent in ['', '  ', '\u3000']:
                text=indent+notice
                source='故事前文。\r\n'+text+'\r\n故事后文。'
                rows=author_notices(source)
                self.assertEqual(len(rows),1,text)
                self.assertEqual(rows[0]['quote'],text)
                self.assertEqual(rows[0]['line'],2)
                self.assertEqual(source[rows[0]['char_start']:rows[0]['char_end']],text)
                self.assertEqual(spoken_source(source,None).splitlines(),['故事前文。',' '*len(text),'故事后文。'])
        controls=['他说：“稍晚还会加更两章，大家稍等。”','“谢谢读者甲的两万个平台币打赏。”',
                  '她看着公告：稍晚还会加更两章，大家稍等。','谢谢客人的两万枚金币打赏。',
                  '谢谢读者甲的支持。','稍晚也许会更新。','稍晚还会加更两章，大家稍等。他关上门。',
                  '谢谢读者甲的两万个平台币打赏。他转身离开。',
                  '“明天晚些还有两章加更，请稍等。”','他说感谢ExampleReader的20万起点币打赏。',
                  '感谢ExampleReader的20万金币打赏。','感谢ExampleReader的打赏。',
                  '明天晚些可能还有两章加更，请稍等。','明天晚些还有两章加更，请稍等。他笑了。',
                  '感谢ExampleReader的20万起点币打赏。她转身。']
        for text in controls:
            self.assertEqual(author_notices(text),[],text)

    def test_native_preparation_retains_exact_notice_without_spoken_segment(self):
        project=self.fixture()
        from preproduction import load_chapter
        doc,_=load_chapter(project,project.chapter("arrival"))
        raw,source=project.source(project.chapter('arrival'))
        original_source=source
        for notice in ('作者公告：今晚的更新推迟，感谢支持。','谢谢盟主的六千起点币打赏，承蒙关照！','感谢盟主的三千起点币打赏，多谢支持，感谢！！'):
            source=original_source.replace('林青点了点头。',notice)
            # Only substitute synthetic accepted input to exercise deterministic preparation.
            with patch('precast.load_chapter',return_value=(doc,{})), patch.object(Project,'source',return_value=(source.encode(),source)):
                packet=precast.prepare(project,['arrival'],selection=[])
            chapter=packet['chapters'][0]
            self.assertEqual(chapter['nonspoken_source'][0]['line'],5)
            import copy
            conflict=copy.deepcopy(doc)
            conflict['beats'][0]['scene']['roles'].append(dict(line=5,speaker='周宁',mode='dialogue'))
            with patch('precast.load_chapter',return_value=(conflict,{})), patch.object(Project,'source',return_value=(source.encode(),source)):
                with self.assertRaisesRegex(ValueError,'conflicts with native attribution'):
                    precast.prepare(project,['arrival'],selection=[])
            from precast_preflight import scan
            report=scan(conflict,source,project.chapter('arrival'))
            self.assertIn('author_notice_attribution_conflict',str(report))
            self.assertFalse(any(notice in s['text'] for s in chapter['source_segments']))

class NoticePlanTests(unittest.TestCase):
    from test_pipeline import PipelineTests
    setUp=PipelineTests.setUp
    cli=PipelineTests.cli
    def test_import_preview_and_tamper(self):
        import copy
        from pipeline_contract import read_json,write_json
        source=self.root/'sources/arrival.txt'
        notice='作者公告：今晚的更新推迟，感谢支持。'
        extra=['  稍晚还会加更两章，大家稍等。','　谢谢读者甲的两万个平台币打赏。',
               '　明天晚些还有两章加更，请稍等。','  感谢ExampleReader的20万起点币打赏。',
               '　谢谢盟主的六千起点币打赏，承蒙关照！',
               '  感谢盟主的三千起点币打赏，多谢支持，感谢！！',
               '　谢谢黄金盟主的七百起点币打赏，感谢支持，多谢！']
        source.write_text(source.read_text()+'\n'+notice+'\n'+'\n'.join(extra)+'\n')
        result=self.cli('import-plan','--input','input-plan.json')
        path=self.root/result['artifacts']['plan'];plan=read_json(path)
        self.assertEqual([r['quote'] for r in plan['nonspoken_source']],[notice,*extra])
        self.assertEqual(self.cli('render','--dry-run')['metrics']['to_synthesize'],3)
        for index in (0,-1):
            bad=copy.deepcopy(plan);bad['nonspoken_source'][index]['quote']='changed';write_json(path,bad)
            self.cli('validate',status=1)
        for text in (notice,extra[-1]):
            bad=copy.deepcopy(plan);bad['scenes'][-1]['segments'].append(dict(speaker='narrator',text=text));write_json(path,bad)
            self.cli('validate',status=1)
        write_json(path,plan);source.write_text(source.read_text()+'后来的叙述。')
        self.cli('validate',status=1)

class PlatformRewardTests(unittest.TestCase):
    def test_explicit_rank_reward_courtesy_and_traceable_offsets(self):
        notice='谢谢盟主的六千起点币打赏，承蒙关照！'
        for indent in ('','  ','　'):
            source='他问：“明天还走吗？”\r\n\r\n'+indent+notice+'\r\n\r\n(本章完)\r\n'
            rows=[r for r in author_notices(source) if r['kind']=='author_announcement']
            self.assertEqual(len(rows),1)
            row=rows[0]
            self.assertEqual(row['line'],3)
            self.assertEqual(source[row['char_start']:row['char_end']],indent+notice)
            view=spoken_source(source,None)
            self.assertEqual(len(source),len(view))
            self.assertEqual(view[:row['char_start']],source[:row['char_start']])
            self.assertEqual(view[row['char_end']:],spoken_source(source[row['char_end']:],None))
            self.assertEqual(view[row['char_start']:row['char_end']],' '*len(indent+notice))
        # Editorial recognition does not depend on a closing marker.
        self.assertEqual(len(author_notices(notice)),1)
        for variant in ['感谢白银盟主的3000起点币打赏，承蒙关照。','謝謝黃金盟主的六千起點幣打賞，承蒙關照！']:
            self.assertEqual(len(author_notices(variant)),1)

    def test_story_quotes_open_quote_blocks_and_ambiguous_apology_preserved(self):
        notice='谢谢盟主的六千起点币打赏，承蒙关照！'
        controls=['“'+notice+'”他说。','谢谢师父赏的银两，承蒙关照！',
                  '“不好意思，来迟了。”',
                  '他进了屋。\n不好意思，来迟了\n众人抬起头。',
                  '他说：“\n'+notice+'\n”', '他说："\n'+notice+'\n"',
                  '谢谢盟主的六千金币打赏，承蒙关照！','谢谢盟主的六千起点币打赏，承蒙关照！他拔出剑。',
                  '他看着公告：'+notice,'谢谢盟主的打赏，承蒙关照！']
        for source in controls:
            with self.subTest(source=source):
                self.assertEqual(author_notices(source),[])
                self.assertEqual(spoken_source(source,None),source)

class CompoundCourtesyTests(unittest.TestCase):
    def test_multiple_courtesy_clauses_and_repeated_punctuation(self):
        positives=['感谢盟主的三千起点币打赏，多谢支持，感谢！！',
                   '谢谢黄金盟主的七百起点币打赏，感谢支持，多谢！',
                   '感谢盟主的三千起点币打赏，感谢，多谢支持，承蒙关照，万分感谢！！',
                   '謝謝白銀盟主的六千起點幣打賞，感謝支持，多謝！！！']
        for text in positives:
            source='前面的故事：“明白了。”\r\n\r\n　'+text+'\r\n(本章完)\r\n'
            rows=[r for r in author_notices(source) if r['kind']=='author_announcement']
            self.assertEqual(len(rows),1,text)
            row=rows[0];self.assertEqual(source[row['char_start']:row['char_end']],'　'+text)
            view=spoken_source(source,None)
            self.assertEqual(view[:row['char_start']],source[:row['char_start']])
            self.assertEqual(view[row['char_end']:],spoken_source(source[row['char_end']:],None))
            self.assertEqual(len(view),len(source))

    def test_composed_courtesy_matrix_is_bounded_and_never_arbitrary_prose(self):
        import itertools
        prefix='感谢盟主的三千起点币打赏，'
        atoms=['感谢','多谢','谢谢支持','多谢支持','承蒙关照','万分感谢厚爱']
        for left,right in itertools.product(atoms,repeat=2):
            for punctuation in ('','！','！！。'):
                text=prefix+left+'，'+right+punctuation
                self.assertEqual(len(author_notices(text)),1,text)
                for bad in ('“'+text+'”他说。',text+'他离开了。',text+'，众人起身。'):
                    self.assertEqual(author_notices(bad),[],bad)
        for bad in [prefix+'感谢，'*4+'感谢',prefix+'感谢'+'！'*9,
                    prefix+'感谢支持，但是他举起剑。',prefix+'感谢大家今晚走出城门。',
                    '谢谢师父赏的银两，多谢支持，感谢！！',
                    '不好意思，来迟了']:
            self.assertEqual(author_notices(bad),[],bad)
            self.assertEqual(spoken_source(bad,None),bad)

        # A valid first line never consumes a later free courtesy/story line.
        multiline=prefix+'感谢\n多谢'
        self.assertEqual([r['line'] for r in author_notices(multiline)],[1])
        self.assertEqual(spoken_source(multiline,None).splitlines()[1],'多谢')

class TerminalMetadataTests(unittest.TestCase):
    def test_exact_terminal_marker_only_and_apology_retained(self):
        for marker in ('(本章完)','（本章完）','本章完','　(章完)  '):
            source='前文：“到此为止。”\r\n不好意思，来迟了\r\n'+marker+'\r\n\r\n'
            rows=author_notices(source)
            self.assertEqual(len(rows),1)
            self.assertEqual(rows[0]['kind'],'chapter_closure')
            self.assertEqual(rows[0]['quote'],marker)
            self.assertEqual(source[rows[0]['char_start']:rows[0]['char_end']],marker)
            view=spoken_source(source,None)
            self.assertEqual(len(view),len(source));self.assertIn('不好意思，来迟了',view)
            self.assertEqual(view[:rows[0]['char_start']],source[:rows[0]['char_start']])

    def test_terminal_marker_cannot_override_character_attribution(self):
        from source_ingest import validate_notice_scope
        rows=author_notices('叙述。\n(本章完)')
        doc={'beats':[{'scene':{'roles':[dict(line=2,speaker='林青',mode='dialogue')]}}]}
        with self.assertRaisesRegex(ValueError,'conflicts with native attribution'):
            validate_notice_scope(doc,rows)

    def test_quoted_narrative_nonterminal_or_malformed_uses_stay_spoken(self):
        for source in ['她说：“(本章完)”','他说本章完，然后离开。','(本章完)\n故事继续。',
                       '他说：“\n(本章完)','(本章完）','（本章未完）']:
            self.assertEqual(author_notices(source),[],source)
            self.assertEqual(spoken_source(source,None),source)

class TerminalPlanTests(unittest.TestCase):
    from test_pipeline import PipelineTests
    setUp=PipelineTests.setUp
    cli=PipelineTests.cli
    def test_formal_plan_retains_nonspoken_marker_and_rejects_speech_tamper(self):
        import copy
        from pipeline_contract import read_json,write_json
        path=self.root/'sources/arrival.txt';original=path.read_bytes()
        path.write_bytes(original+b'\n'+ '　（本章完）\n'.encode())
        frozen=path.read_bytes()
        result=self.cli('import-plan','--input','input-plan.json')
        plan_path=self.root/result['artifacts']['plan'];plan=read_json(plan_path)
        self.assertEqual(plan['nonspoken_source'][-1]['kind'],'chapter_closure')
        self.assertEqual(plan['nonspoken_source'][-1]['quote'],'　（本章完）')
        self.assertEqual(self.cli('render','--dry-run')['metrics']['to_synthesize'],3)
        self.assertEqual(path.read_bytes(),frozen)
        for mutate in (lambda p:p.pop('nonspoken_source'),
                       lambda p:p['nonspoken_source'][0].update(char_start=0),
                       lambda p:p['scenes'][-1]['segments'].append(dict(speaker='narrator',text='本章完'))):
            bad=copy.deepcopy(plan);mutate(bad);write_json(plan_path,bad)
            self.cli('validate',status=1)
