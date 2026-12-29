"""Short offline regressions. No book text, models or credentials required."""
import unittest
from pathlib import Path
import sys
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))

import test_preproduction
import test_director_reading as fixture
import preproduction as prep
from director_threads import assign_thread_ids


class Continuity(unittest.TestCase):
    def setUp(self):
        self.case = fixture.ReadingTests()
        self.case.setUp()
        self.addCleanup(self.case.doCleanups)
        self.project, self.chapter, self.doc = self.case.prepare()
        self.role = self.doc["beats"][0]["scene"]["roles"][0]

    def validate(self):
        prep.validate_analysis(self.project, self.doc, "chapter", "arrival", [self.chapter], [])

    def test_focal_actor_is_not_named_interlocutor(self):
        scene = self.doc["beats"][0]["scene"]
        self.doc["characters"].append(dict(self.doc["characters"][0], name="当前叙述焦点（身份未明）",
                                            identity_status="unknown", aliases=[]))
        with self.assertRaisesRegex(ValueError, "pov"):
            self.validate()
        scene.update(pov="第三人称贴近当前叙述焦点（身份未明）", focus_status="unknown")
        self.validate()

    def test_event_cannot_restore_uncertain_speaker(self):
        beat = self.doc["beats"][0]
        self.role["speaker"] = "unknown"
        beat["event"] = "林简称门已关闭"
        with self.assertRaisesRegex(ValueError, "event"):
            self.validate()
        beat["event"] = "引语称门已关闭，发话边界未明"
        self.validate()

    def test_outcome_needs_evidence_and_cutoff(self):
        from director_semantic_review import validate
        beat = self.doc["beats"][0]
        self.doc["threads"] = [dict(name="线索", status="developing", note="追击未果",
                                    evidence=beat["evidence"])]
        with self.assertRaisesRegex(ValueError, "unsupported outcome"):
            self.validate()
        warnings = []
        validate(self.doc, self.case.file.read_text().splitlines(), warnings=warnings)
        self.assertEqual(warnings[0]["path"], "threads[0].note")
        self.doc["threads"][0]["note"] = "开始追赶，结局未知"
        self.validate()

    def test_short_name_reveal_boundary(self):
        self.case.file.write_text(self.case.file.read_text() + "后来得知他叫叶生。\n")
        self.doc["sources"] = prep.sources(self.project, [self.chapter])
        self.doc["characters"].append(dict(self.doc["characters"][0], name="叶生", aliases=[],
            as_of_line=3, evidence=[dict(chapter_id="arrival",start_line=3,end_line=3,quote="叶生")]))
        for obj, field in [(self.role,"avoid"), (self.doc["beats"][0],"event"),
                           (self.doc["characters"][0],"voice_profile")]:
            old = obj[field]
            obj[field] = "叶生"
            with self.assertRaisesRegex(ValueError, "future identity"):
                self.validate()
            obj[field] = old

    def test_mention_does_not_unlock_actor_or_voice(self):
        from director_semantic_review import validate
        from director_reconcile import review_fields
        lines = ["有人说叶生不见了。", "蒙面人进门。", "来人自称叶生。"]
        self.case.file.write_text("\n".join(lines))
        doc = dict(characters=[dict(name="叶生", evidence=[dict(end_line=3)])],
                   beats=[dict(id="b", evidence=[dict(start_line=2, end_line=2)],
                               event="众人寻找叶生", emotion="焦急", scene={})])
        fields = review_fields(self.project, self.chapter, doc)
        self.assertIn("mention_only@2", fields["checks"])
        self.assertEqual(fields["warnings"][0]["mention_line"], 1)
        with self.assertRaisesRegex(ValueError, "future identity"):
            validate(doc, lines)
        beat = doc["beats"][0]
        for scene in [dict(pov="叶生"), dict(roles=[dict(line=2, speaker="叶生")]),
                      dict(roles=[dict(line=2, speaker="unknown", avoid="不像叶生")])]:
            beat["scene"] = scene
            with self.assertRaisesRegex(ValueError, "future identity"):
                validate(doc, lines, warnings=[])
        beat["scene"] = {}
        for event in ("蒙面人就是叶生", "叶生说门开了"):
            beat["event"] = event
            with self.assertRaisesRegex(ValueError, "future identity"):
                validate(doc, lines, warnings=[])

    def test_literal_title_is_not_an_identity_binding(self):
        from director_reconcile import review_fields
        from director_semantic_review import validate
        lines = ["小林提到周掌柜手艺好。", "周掌柜名叫周云，也叫周老板。"]
        self.case.file.write_text("\n".join(lines))
        early = dict(name="小林", as_of_line=1, knowledge=["听说周掌柜手艺好"],
                     evidence=[dict(end_line=1)])
        later = dict(name="周云", aliases=["周掌柜", "周老板"], evidence=[dict(end_line=2)])
        beat = dict(id="b", evidence=[dict(start_line=1, end_line=1)],
                    event="谈论手艺", emotion="平静", scene={})
        doc = dict(characters=[early, later], beats=[beat])
        fields = review_fields(self.project, self.chapter, doc)
        self.assertIn("mention_only@1", fields["checks"])
        self.assertEqual(fields["warnings"][0]["term"], "周掌柜")
        with self.assertRaisesRegex(ValueError, "future identity"):
            validate(doc, lines)
        for claim in ("周云手艺好", "周老板手艺好", "周掌柜就是店主", "谈及周掌柜后周掌柜说好"):
            with self.subTest(claim=claim), self.assertRaisesRegex(ValueError, "future identity"):
                validate(dict(doc, characters=[dict(early, knowledge=[claim]), later]), lines, warnings=[])
        for key, value in (("aliases", ["周云"]), ("voice_profile", "像周掌柜")):
            with self.assertRaisesRegex(ValueError, "future identity"):
                validate(dict(doc, characters=[dict(early, **{key: value}), later]), lines, warnings=[])
        for scene in [dict(pov="周掌柜"), dict(roles=[dict(line=1, speaker="周掌柜")]),
                      dict(roles=[dict(line=1, speaker="小林", play="模仿周掌柜")])]:
            beat["scene"] = scene
            with self.assertRaisesRegex(ValueError, "future identity"):
                validate(doc, lines, warnings=[])

    def test_trait_can_report_earlier_title_only_with_independent_review(self):
        from director_reconcile import review_fields
        from director_semantic_review import validate,check_review
        lines=['有人喊道：“等你师父来再谈。”','孩子退后半步。','师父走入屋内，自报姓名周云。']
        self.case.file.write_text('\n'.join(lines))
        early=dict(name='孩子',as_of_line=2,traits=['旁人曾提及师父，来者情况不明'],evidence=[dict(end_line=2)])
        later=dict(name='周云',aliases=['师父'],evidence=[dict(end_line=3)])
        doc=dict(characters=[early,later],beats=[])
        fields=review_fields(self.project,self.chapter,doc)
        warning=next(w for w in fields['warnings'] if w['reason']=='mention_only')
        self.assertEqual((warning['path'],warning['mention_line'],warning['later']),('characters[0].traits',1,3))
        self.assertIn(warning['check'],fields['checks'])
        with self.assertRaisesRegex(ValueError,'future identity'):validate(doc,lines)
        with self.assertRaisesRegex(ValueError,'independent semantic review'):
            check_review({},'target','author',fields['checks'],lines=lines)
        for field,text in [('traits','来者就是师父'),('traits','师父说别动'),('traits','周云曾被提及'),
                           ('voice_profile','听起来像师父'),('aliases',['周云'])]:
            with self.subTest(field=field,text=text),self.assertRaisesRegex(ValueError,'future identity'):
                validate(dict(doc,characters=[dict(early,**{field:text}),later]),lines,warnings=[])
        with self.assertRaisesRegex(ValueError,'future identity'):
            validate(doc,['有人喊道等你老师来再谈。',*lines[1:]],warnings=[])

    def test_literal_title_in_private_shift_and_want_needs_review_not_identity(self):
        import copy
        from director_reconcile import review_fields
        from director_semantic_review import validate,check_review
        lines=['孩子提及师尊。','另一个人等待。','孩子问来意。','有人抬手。','师尊现身，自称周云。']
        self.case.file.write_text('\n'.join(lines))
        doc=dict(characters=[dict(name='孩子',evidence=[dict(end_line=1)]),
            dict(name='周云',aliases=['师尊'],evidence=[dict(end_line=5)])],
            beats=[dict(id='b',event='询问安排',emotion='平静',evidence=[dict(start_line=3,end_line=4)],
                scene=dict(turn_line=3,shift='话题转向师尊的安排',roles=[
                    dict(line=3,speaker='孩子',want='想知道师尊的安排'),
                    dict(line=4,speaker='孩子',want='希望听到师尊的安排')]))])
        fields=review_fields(self.project,self.chapter,doc)
        mentions=[w for w in fields['warnings'] if w['reason']=='mention_only']
        self.assertEqual([(w['path'],w['line']) for w in mentions],[('b.shift',3),('b.want',3),('b.want',4)])
        self.assertEqual(len({w['check'] for w in mentions}),3)
        with self.assertRaises(ValueError):check_review({},'target','writer',fields['checks'],lines=lines)
        with self.assertRaisesRegex(ValueError,'future identity'):validate(doc,lines)
        for field in ('speaker','to','play','avoid'):
            bad=copy.deepcopy(doc);bad['beats'][0]['scene']['roles'][0][field]='师尊'
            with self.subTest(field=field),self.assertRaisesRegex(ValueError,'future identity'):
                validate(bad,lines,warnings=[])
        for text in ('师尊','来人就是师尊','师尊说别动','周云的安排'):
            bad=copy.deepcopy(doc);bad['beats'][0]['scene']['roles'][0]['want']=text
            with self.subTest(text=text),self.assertRaisesRegex(ValueError,'future identity'):
                validate(bad,lines,warnings=[])
        for line in (3,4):
            bad=copy.deepcopy(doc);bad['beats'][0]['scene']['roles'][line-3]['speaker']='周云'
            with self.assertRaisesRegex(ValueError,'future identity'):validate(bad,lines,warnings=[])
        with self.assertRaisesRegex(ValueError,'future identity'):
            validate(doc,['孩子提及老师。',*lines[1:]],warnings=[])

    def test_indirect_listener_requires_review_and_unique_title(self):
        from director_semantic_review import validate
        from director_reconcile import review_fields
        ref = dict(start_line=1, end_line=1, chapter_id="arrival")
        role = dict(line=1, speaker="unknown", to="林青", listener_status="confirmed",
                    recipient_evidence=[ref])
        doc = dict(scope_id="arrival", characters=[dict(name="林青", aliases=[], evidence=[ref])],
                   beats=[dict(id="b", evidence=[ref], event="交谈", emotion="平静", scene=dict(roles=[role]))])
        for text in ("“那个，林师姐，你来吗？”", "把信放在林青面前。“看吧。”",
                     "拿过林青的信，推到她的面前。“看吧。”"):
            ref["quote"] = text
            self.case.file.write_text(text)
            self.assertIn("indirect_address@1", review_fields(self.project, self.chapter, doc)["checks"])
            with self.assertRaisesRegex(ValueError, "direct address"):
                validate(doc, [text])
        doc["characters"].append(dict(name="林远", aliases=[], evidence=[ref]))
        for text in ("“林师姐，你来吗？”", "林青走了。“看吧。”"):
            ref["quote"] = text
            with self.assertRaisesRegex(ValueError, "direct address"):
                validate(doc, [text], warnings=[])

    def test_named_comfort_requires_review_of_the_whole_gesture(self):
        from director_semantic_review import validate, recipient_supported
        from director_reconcile import review_fields
        ref = dict(start_line=1, end_line=1, chapter_id="arrival")
        role = dict(line=1, speaker="苏青", to="陈云", listener_status="confirmed",
                    recipient_evidence=[ref])
        doc = dict(scope_id="arrival", characters=[dict(name=n, aliases=[], evidence=[ref])
                                                  for n in ("苏青", "陈云", "柳生")],
                   beats=[dict(id="b", evidence=[ref], event="安抚", emotion="平静", scene=dict(roles=[role]))])
        text = "见陈云落泪，苏青走到她身旁，扶住她的肩，轻声安慰道：“别怕。”"
        ref["quote"] = text
        self.case.file.write_text(text)
        self.assertFalse(recipient_supported(role, [ref], doc["characters"]))
        with self.assertRaisesRegex(ValueError, "direct address"):
            review_fields(self.project, self.chapter, doc)
        cases = [dict(chapter_id="arrival", line=1, speaker="苏青", to="陈云", quote=text)]
        self.project.data["preproduction"]["address_cases"] = cases
        self.assertIn("indirect_address@1", review_fields(self.project, self.chapter, doc)["checks"])
        with self.assertRaisesRegex(ValueError, "direct address"):
            validate(doc, [text])
        for bad in (text.replace("苏青", "柳生"), text.replace("她身旁", "柳生身旁"),
                    text.replace("她的肩", "他的肩"), text.replace("扶住她的肩，", ""),
                    text.replace("安慰道", "自言自语"), text.replace("落泪", "和柳生落泪")):
            ref["quote"] = bad
            with self.subTest(bad=bad), self.assertRaisesRegex(ValueError, "direct address"):
                validate(doc, [bad], warnings=[], address_cases=cases)

    def test_address_candidates_require_local_direction(self):
        from director_semantic_review import indirect_address
        role = dict(line=2, speaker="苏青", to="林小云")
        ref = dict(start_line=2, end_line=2)
        chars = [dict(name=n, evidence=[ref]) for n in ("苏青", "林小云")]
        for text in ("“小云，你去哪？”", "“天哪，林师姐，真的是你！”",
                     "她看向林小云，轻声问道：“下雨了。你有伞吗？”",
                     "苏青转身，看到林小云坐在那里。“你还好吗？”"):
            self.assertTrue(indirect_address(role, [dict(ref, quote=text)], chars))
            self.assertIsNone(indirect_address(role, [dict(ref, quote=text, start_line=1)], chars))
        chars.append(dict(name="陈小云", evidence=[ref]))
        for text in ("“小云，你去哪？”", "苏青看向林小云。“下雨了。”",
                     "林小云走进房间。“你来了吗？”", "苏青向少女展示照片。“你认识吗？”"):
            self.assertIsNone(indirect_address(role, [dict(ref, quote=text)], chars))

    @staticmethod
    def adjacent_fixture(prior="周宁把地图递到林青面前。", current="“你能认出这条路吗？”"):
        lines = ["林青走进屋，周宁拿起地图。", prior, current]
        def ref(n):
            return dict(chapter_id="arrival", start_line=n, end_line=n, quote=lines[n-1])
        role = dict(line=3, speaker="周宁", to="林青", listener_status="confirmed",
                    recipient_evidence=[ref(2), ref(3)])
        doc = dict(scope_id="arrival", characters=[dict(name=n, aliases=[], evidence=[ref(1)])
                                                  for n in ("周宁", "林青")],
                   beats=[dict(id="b", evidence=[ref(2), ref(3)], event="问路", emotion="平静",
                               scene=dict(roles=[role]))])
        return lines, doc, role

    def test_adjacent_listener_requires_independent_verdict_on_both_lines(self):
        from director_semantic_review import validate, check_review
        from director_reconcile import review_fields
        for prior in ("周宁把地图递到林青面前。", "周宁对林青说道：“我见过这条路。”"):
            with self.subTest(prior=prior):
                lines, doc, role = self.adjacent_fixture(prior)
                warnings = []
                validate(doc, lines, warnings=warnings)
                warning, = [w for w in warnings if w["reason"] == "indirect_address"]
                self.assertEqual(warning["line"], 3)
                self.assertEqual(warning["evidence_lines"], [2, 3])
                with self.assertRaisesRegex(ValueError, "direct address"):
                    validate(doc, lines)
                self.case.file.write_text("\n".join(lines))
                fields = review_fields(self.project, self.chapter, doc)
                key = "indirect_address@2,3"
                self.assertIn(key, fields["checks"])
                review = dict(target="fixture", decision="approved", reviewer="reader",
                              checks={key: [dict(line=3, quote=lines[2], decision="accept")]})
                with self.assertRaisesRegex(ValueError, "required lines"):
                    check_review(review, "fixture", "writer", [key], lines=lines)
                review["checks"][key].insert(0, dict(line=2, quote=lines[1], decision="accept"))
                check_review(review, "fixture", "writer", [key], lines=lines)

    def test_adjacent_listener_rejects_unrelated_interrupted_and_ambiguous_sources(self):
        from director_semantic_review import validate
        for prior, current in [
            ("林青走进屋，周宁拿起地图。", "“你能认出这条路吗？”"),
            ("周宁把地图递到林青面前。陈云说道：“等等。”", "“你能认出这条路吗？”"),
            ("陈云对林青说道：“我知道。”", "“你能认出这条路吗？”"),
            ("周宁把地图递到林青面前。", "陈云问：“你能认出这条路吗？”"),
            ("周宁把地图递到林青面前。", "“你们能认出这条路吗？”"),
            ("周宁把地图递到林青面前。", "“他能认出这条路吗？”"),
        ]:
            with self.subTest(prior=prior, current=current):
                lines, doc, role = self.adjacent_fixture(prior, current)
                doc["characters"].append(dict(name="陈云", aliases=[], evidence=doc["characters"][0]["evidence"]))
                with self.assertRaisesRegex(ValueError, "direct address"):
                    validate(doc, lines, warnings=[])
        for mutation in ("missing_prior", "cropped_prior", "future", "alias", "unknown", "other_role", "gap"):
            lines, doc, role = self.adjacent_fixture()
            if mutation == "missing_prior":
                role["recipient_evidence"].pop(0)
            elif mutation == "cropped_prior":
                role["recipient_evidence"][0]["quote"] = "递到林青面前。"
            elif mutation == "future":
                doc["characters"][1]["evidence"][0] = dict(chapter_id="arrival", start_line=3, end_line=3,
                                                         quote=lines[2])
            elif mutation == "alias":
                doc["characters"].append(dict(name="陈云", aliases=["地图"], evidence=doc["characters"][0]["evidence"]))
            elif mutation == "other_role":
                doc["beats"][0]["scene"]["roles"].append(dict(line=2, speaker="林青"))
            elif mutation == "gap":
                lines.insert(2, "“等等。”")
                role["line"] = 4
                role["recipient_evidence"][-1].update(start_line=4, end_line=4)
            else:
                doc["characters"][1]["identity_status"] = "unknown"
            with self.subTest(mutation=mutation), self.assertRaises(ValueError):
                validate(doc, lines, warnings=[])

    def test_book_scoped_adjacent_case_pins_both_full_lines(self):
        from director_semantic_review import validate
        from director_reconcile import review_fields
        from pipeline_contract import validate_schema
        lines, doc, role = self.adjacent_fixture("周宁举起地图，朝林青示意。")
        case = dict(chapter_id="arrival", line=3, speaker="周宁", to="林青",
                    quote=lines[2], prior_quote=lines[1])
        with self.assertRaisesRegex(ValueError, "direct address"):
            validate(doc, lines, warnings=[])
        self.project.data["preproduction"]["address_cases"] = [case]
        validate_schema(self.project.data, "project")
        self.case.file.write_text("\n".join(lines))
        self.assertIn("indirect_address@2,3", review_fields(self.project, self.chapter, doc)["checks"])
        with self.assertRaisesRegex(ValueError, "direct address"):
            validate(doc, lines, address_cases=[case])
        for key, value in [("prior_quote", lines[1]+" "), ("quote", lines[2]+" "),
                           ("chapter_id", "other"), ("line", 2), ("speaker", "林青"), ("to", "陈云")]:
            with self.subTest(key=key), self.assertRaisesRegex(ValueError, "direct address"):
                validate(doc, lines, warnings=[], address_cases=[dict(case, **{key: value})])
        lines, doc, role = self.adjacent_fixture("林青走进屋，周宁拿起地图。")
        case.update(prior_quote=lines[1])
        with self.assertRaisesRegex(ValueError, "direct address"):
            validate(doc, lines, warnings=[], address_cases=[case])

    def test_adjacent_paragraph_formatting_keeps_raw_evidence_and_actual_lines(self):
        from director_semantic_review import validate, check_review
        from director_reconcile import review_fields
        for offset, blanks in [(0, [""]), (105, [""]), (0, [" \t", ""]), (0, [])]:
            with self.subTest(offset=offset, blanks=blanks):
                lines = [""] * offset + ["    林青走进屋，周宁拿起地图。", "    周宁把地图递到林青面前。"]
                prior = len(lines)
                lines += blanks + ['    “你能认出这条路吗？”']
                current = len(lines)
                def ref(n):
                    return dict(chapter_id="arrival", start_line=n, end_line=n, quote=lines[n-1])
                role = dict(line=current, speaker="周宁", to="林青", listener_status="confirmed",
                            recipient_evidence=[ref(prior), ref(current)])
                doc = dict(scope_id="arrival", characters=[dict(name=n, aliases=[], evidence=[ref(offset+1)])
                                                          for n in ("周宁", "林青")],
                           beats=[dict(id="b", evidence=[ref(prior), ref(current)], event="问路", emotion="平静",
                                       scene=dict(roles=[role]))])
                warnings = []
                validate(doc, lines, warnings=warnings)
                self.assertEqual(warnings[0]["evidence_lines"], [prior, current])
                with self.assertRaisesRegex(ValueError, "direct address"):
                    validate(doc, lines)
                self.case.file.write_text("\n".join(lines))
                key = f"indirect_address@{prior},{current}"
                self.assertIn(key, review_fields(self.project, self.chapter, doc)["checks"])
                review = dict(target="fixture", decision="approved", reviewer="reader", checks={key: [
                    dict(line=current, quote=lines[current-1], decision="accept")]})
                with self.assertRaisesRegex(ValueError, "required lines"):
                    check_review(review, "fixture", "writer", [key], lines=lines)
                review["checks"][key].append(dict(line=prior, quote=lines[prior-1], decision="accept"))
                check_review(review, "fixture", "writer", [key], lines=lines)
                for cited in role["recipient_evidence"]:
                    raw = cited["quote"]
                    cited["quote"] = raw.strip()
                    with self.assertRaisesRegex(ValueError, "direct address"):
                        validate(doc, lines, warnings=[])
                    cited["quote"] = raw
                # Unusual wording still needs an exact book-scoped record.
                lines[prior-1] = "    周宁举起地图，朝林青示意。"
                role["recipient_evidence"][0]["quote"] = lines[prior-1]
                case = dict(chapter_id="arrival", line=current, speaker="周宁", to="林青",
                            prior_quote=lines[prior-1], quote=lines[current-1])
                validate(doc, lines, warnings=[], address_cases=[case])
                for field in ("prior_quote", "quote"):
                    with self.assertRaisesRegex(ValueError, "direct address"):
                        validate(doc, lines, warnings=[], address_cases=[dict(case, **{field: case[field].strip()})])
                # Never skip actual text or another speaker to reach the cited gesture.
                for text in ('    “等等。”', "    别处传来脚步声。"):
                    lines.insert(current-1, text)
                    role["line"] = current+1
                    role["recipient_evidence"][-1].update(start_line=current+1, end_line=current+1)
                    with self.assertRaisesRegex(ValueError, "direct address"):
                        validate(doc, lines, warnings=[], address_cases=[dict(case, line=current+1)])
                    lines.pop(current-1)
                    role["line"] = current
                    role["recipient_evidence"][-1].update(start_line=current, end_line=current)

    def test_uncertain_continuation_and_distinct_plants(self):
        row = self.case.book.body()["threads"][0]
        old = {"old": (None, "before", row, {})}
        def assign(*rows):
            return assign_thread_ids("p", "c", rows, unresolved=old)
        linked, = assign(dict(row, status="uncertain", identity="continue"))
        self.assertEqual((linked["thread_id"], linked["status"]), ("old", "uncertain"))
        candidate, = assign_thread_ids("p", "c", [dict(row, status="uncertain")], unresolved=old, strict=True)
        self.assertEqual(candidate["thread_id"], "old")
        with self.assertRaisesRegex(ValueError, "ambiguous"):
            assign(dict(row, status="uncertain"))
        a, b = assign(row, row)
        self.assertEqual(len({"old", a["thread_id"], b["thread_id"]}), 3)
        old["other"] = old["old"]
        with self.assertRaisesRegex(ValueError, "ambiguous"):
            assign(dict(row, status="uncertain", identity="continue"))

    def test_future_negative_and_voice(self):
        self.case.file.write_text(self.case.file.read_text() + "后来才听出尖锐鼻音。\n")
        self.doc["sources"] = prep.sources(self.project, [self.chapter])
        for obj, key in [(self.role, "avoid"), (self.doc["characters"][0], "voice_profile")]:
            good = obj[key]
            obj[key] = "不要带出尖锐鼻音"
            self.validate()
            from director_reconcile import review_fields
            self.assertTrue(any(w["term"] == "尖锐鼻音" for w in
                                review_fields(self.project, self.chapter, self.doc)["warnings"]))
            obj[key] = good
            self.validate()

    def test_recipient_needs_address_not_same_line_cooccurrence(self):
        beat = self.doc["beats"][0]
        self.role.update(listener_status="confirmed", recipient_evidence=[beat["evidence"][1]])
        self.validate()
        self.role["recipient_evidence"] = [dict(beat["evidence"][1], quote="阿云")]
        with self.assertRaisesRegex(ValueError, "direct address"):
            self.validate()

    def test_numeric_units_and_review_lines(self):
        from director_reconcile import review_fields
        self.case.file.write_text(self.case.file.read_text() + "表上只写着18。\n")
        self.doc["sources"] = prep.sources(self.project, [self.chapter])
        self.doc["summary"] = "记录为18年"
        with self.assertRaisesRegex(ValueError, "numeric unit"):
            self.validate()
        packet = review_fields(self.project, self.chapter, self.doc)
        self.assertTrue(any(k.startswith("numeric_units[") for k in packet["checks"]))
        for key in ("negative_cues@2", "pov@1", "voice_cutoffs@1"):
            self.assertIn(key, packet["checks"])
        self.doc["summary"] = "记录为18，单位未明"
        self.validate()

    def test_review_rejects_placeholder_repetition_and_missing_risk_lines(self):
        from director_semantic_review import check_review
        keys = ("identity", "negative_cues@1,2")
        lines = ["甲进门。", "乙离开。"]
        first, second = [dict(line=i, quote=q, decision="accept") for i, q in enumerate(lines, 1)]
        review = dict(target="x", reviewer="reviewer", decision="approved",
                      checks={keys[0]: [first], keys[1]: [first, second]})
        check_review(review, "x", "writer", keys, lines=lines)
        for bad in ("L1 L2 已核对演绎无问题", [first], [first, dict(second, quote="甲进门")],
                    [first, dict(second, decision="reject")], [first, dict(second, line=3)]):
            review["checks"][keys[1]] = bad
            with self.assertRaisesRegex(ValueError, "independent"):
                check_review(review, "x", "writer", keys, lines=lines)

    def test_whole_line_and_window_isolation(self):
        from director_semantic_review import attribution, validate_voices
        source = "门开了。\n等一下。"
        role = dict(line=2, speaker="unknown", mode="dialogue", listener_status="unknown")
        doc = {"beats":[{"scene":{"roles":[role]}}]}
        self.assertEqual(attribution(doc, 1, 1), [])
        with self.assertRaisesRegex(ValueError, "unresolved"):
            attribution(doc, 2, 2)
        role["speaker"] = "narrator"
        segment = dict(speaker="other", text=source)
        plan = {"scenes":[{"segments":[segment]}]}
        with self.assertRaisesRegex(ValueError, "speaker"):
            validate_voices(doc, source, plan, {})
        segment["speaker"] = "narrator"
        validate_voices(doc, source, plan, {})

    def test_silent_heading_keeps_unicode_and_line_attribution(self):
        from director_semantic_review import validate_voices
        source = "第十二章　雨夜\r\n\r\n灯灭。🌙“等等！”"
        doc = {"beats": [{"spans": [
            dict(line=3, start=0, end=4, speaker="narrator", mode="narration"),
            dict(line=3, start=4, end=9, speaker="甲", mode="dialogue")]}]}
        parts = [dict(speaker="narrator", text="灯灭。🌙"), dict(speaker="甲", text="等等！")]
        plan = {"scenes": [{"segments": parts}], "source_title_line": 1}
        with self.assertRaises(ValueError):  # draft cannot authorize an omission
            validate_voices(doc, source, plan, {})
        validate_voices(doc, source, plan, {}, source_title_line=1)
        parts.insert(0, dict(speaker="narrator", text="第十二章　雨夜"))
        validate_voices(doc, source, plan, {})
        with self.assertRaises(ValueError):
            validate_voices(doc, source, plan, {}, source_title_line=1)
        parts.pop(0)
        for bad in ("普通正文\n灯灭。等等！", "第八章"):
            with self.assertRaisesRegex(ValueError, "heading"):
                validate_voices(doc, bad, plan, {}, source_title_line=1)
        parts[-1]["speaker"] = "narrator"
        with self.assertRaisesRegex(ValueError, "speaker"):
            validate_voices(doc, source, plan, {}, source_title_line=1)

    def test_mixed_quotes_require_spans(self):
        from director_semantic_review import require_spans
        for line in ['“慢点。”', '"Wait."', '只有旁白。']:
            require_spans(line, 1)
        for line in ['他低声说：“慢点。”', '"Wait," she said.', '「慢点。」他回头。']:
            with self.assertRaisesRegex(ValueError, "spans"):
                require_spans(line, 1)

    def test_unknown_recipient_and_inner(self):
        self.role["listener_status"] = "confirmed"
        with self.assertRaisesRegex(ValueError, "evidence"):
            self.validate()
        self.role["recipient_evidence"] = self.doc["beats"][0]["evidence"]
        self.validate()
        self.role.pop("recipient_evidence")
        self.role["listener_status"] = "unknown"
        with self.assertRaisesRegex(ValueError, "recipient"):
            self.validate()
        self.role.pop("to")
        self.validate()
        self.role.update(mode="inner", to="narrator", listener_status="confirmed")
        with self.assertRaisesRegex(ValueError, "recipient"):
            self.validate()

    def test_unknown_voice_and_mixed(self):
        from director_semantic_review import attribution
        self.role.update(speaker="unknown")
        self.validate()
        with self.assertRaisesRegex(ValueError, "unresolved"):
            attribution(self.doc)
        self.role["speaker"] = "林简"
        line = self.case.file.read_text().splitlines()[1]
        spans = [{"line": 2, "start": 0, "end": 7, "mode": "narration", "speaker": "narrator"},
                 {"line": 2, "start": 7, "end": len(line), "mode": "dialogue", "speaker": "林简"}]
        self.doc["beats"][0]["spans"] = spans
        self.validate()
        from director_semantic_review import validate_voices
        source = self.case.file.read_text()
        parts = [{"speaker":"narrator", "text":source.splitlines()[0] + line[:7]},
                 {"speaker":"林简", "text":line[7:]}]
        plan = {"scenes":[{"segments":parts}]}
        validate_voices(self.doc, source, plan, {})
        parts[-1]["speaker"] = "narrator"
        with self.assertRaisesRegex(ValueError, "speaker"):
            validate_voices(self.doc, source, plan, {})
        spans[1]["start"] += 1
        with self.assertRaisesRegex(ValueError, "spans"):
            self.validate()


class Ordered(unittest.TestCase):
    def setUp(self):
        self.book = test_preproduction.PreproductionTests()
        self.book.setUp()
        self.addCleanup(self.book.doCleanups)

    def run_step(self, name, chapter, data=None, status=0):
        args = ["--chapter", chapter, "--stage", name]
        if data is not None:
            fixture.write_json(self.book.root / "request.json", data)
            args.extend(["--input", "request.json"])
        else:
            args.append("--dry-run")
        result = self.book.cli("analyze", *args, status=status)
        if status:
            return str(result["errors"])
        return result["metrics"].get("packet", result["metrics"])

    def approval(self, ref):
        packet = fixture.read_json(self.book.root / ref["path"])
        project = fixture.Project(self.book.config)
        name = packet["source"]["chapter"] if "source" in packet else packet["document"]["scope_id"]
        lines = project.source(project.chapter(name))[1].splitlines()
        return {"target": packet["target"], "reviewer": "checker", "decision": "approved",
                "checks": {k: [dict(line=1, quote=lines[0], decision="accept")] for k in packet["checks"]}}

    def draft(self, chapter):
        key = self.run_step("source", chapter)["source_key"]
        ref = self.run_step("source", chapter, {"source_key": key, "author":"writer",
                                               "body":self.book.body(chapter)})
        return {"draft":ref, "source_review":self.approval(ref), "recall":True}

    def test_accepted_prefix_typo_vs_changed_recall(self):
        project = fixture.Project(self.book.config)
        for name in ("arrival", "loss"):
            order = self.run_step("order", name, self.draft(name))
            action = dict(order=order, author="director", action="unchanged")
            if name == "loss":
                thread = dict(self.book.body(name)["threads"][0], status="uncertain")
                action.update(action="patch", changes={"threads": [thread]})
            ref = self.run_step("review", name, action)
            self.run_step("accept", name, dict(packet=ref, review=self.approval(ref)))
        # Correct text outside the cited material, then re-approve only chapter one.
        source = self.book.root / project.chapter("arrival")["source"]
        source.write_text(source.read_text().rstrip() + "！\n")
        order = self.run_step("order", "arrival", self.draft("arrival"))
        action = dict(order=order, author="director", action="unchanged")
        ref = self.run_step("review", "arrival", action)
        fixture.write_json(self.book.root / "correction.json", dict(packet=ref, review=self.approval(ref)))
        self.book.cli("analyze", "--chapter", "arrival", "--stage", "accept", "--force",
                      "--input", "correction.json")
        chapter = project.chapter("loss")
        prep.load_chapter(project, chapter)
        report = self.book.cli("analyze", "--memory-impact")
        self.assertEqual(report["metrics"]["affected_chapters"], 0)
        with fixture.patch("director_episodes.retrieve", return_value=[]):
            with self.assertRaisesRegex(ValueError, "episodes"):
                prep.load_chapter(project, chapter)
            report = self.book.cli("analyze", "--memory-impact")
            row, = fixture.read_json(self.book.root / report["artifacts"]["memory_impact"])["chapters"]
            self.assertIn("episodes", row["changed_fields"])
            self.assertNotIn("decision_sha256", row)

        # A change to the actual linked thread cannot be waived as stale memory.
        from director_threads import open_threads
        def changed_link(project_id, history):
            active = open_threads(project_id, history)
            for key, (start, prior, thread, old) in list(active.items()):
                active[key] = start, prior, dict(thread, certainty="inferred"), old
            return active

        with fixture.patch("director_reading.open_threads", side_effect=changed_link):
            with self.assertRaisesRegex(ValueError, "links"):
                prep.load_chapter(project, chapter)

        # Ordinary projection deltas still use the existing explicit acceptance path.
        from director_reading import project_memory
        def changed_memory(project, member, history, **kwargs):
            rows, refs = project_memory(project, member, history, **kwargs)
            if member["id"] == "loss":
                rows.append(dict(chapter="arrival", state="clarified"))
            return rows, refs

        with fixture.patch("director_reading.project_memory", side_effect=changed_memory):
            with self.assertRaisesRegex(ValueError, "memory changed"):
                prep.load_chapter(project, chapter)
            report = self.book.cli("analyze", "--memory-impact")
            row, = fixture.read_json(self.book.root / report["artifacts"]["memory_impact"])["chapters"]
            self.book.cli("analyze", "--chapter", "loss", "--accept-stale-memory",
                          "--memory-reviewer", "Director", "--memory-decision-sha256", row["decision_sha256"])
            prep.load_chapter(project, chapter)

    def test_order_rejection_replay_and_invalidation(self):
        later = self.draft("loss")
        self.assertTrue(self.run_step("order", "loss", later, 1))
        for name, req in [("arrival", self.draft("arrival")), ("loss", later)]:
            order = self.run_step("order", name, req)
            action = {"order":order, "author":"director", "action":"unchanged"}
            if name == "loss":
                self.assertTrue(fixture.read_json(self.book.root/order["path"])["episodes"])
                action.update(action="patch", changes={"summary":"corrected"})
            ref = self.run_step("review", name, action)
            qa = self.approval(ref)
            accept = {"packet":ref, "review":qa}
            qa["decision"] = "rejected"
            self.assertIn("independent", self.run_step("accept", name, accept, 1))
            qa["decision"] = "approved"
            self.run_step("accept", name, accept)
            self.run_step("accept", name, accept)
        project = fixture.Project(self.book.config)
        self.assertEqual(prep.load_chapter(project, project.chapter("loss"))[0]["summary"], "corrected")
        path = prep.analysis_path(project, "chapter", "arrival")
        doc = fixture.read_json(path)
        doc["summary"] = "mutated"
        fixture.write_json(path, doc)
        self.assertIn("stale", self.run_step("accept", "loss", accept, 1))

    def test_accept_lock_contention_is_retryable(self):
        import fcntl
        project = fixture.Project(self.book.config)
        directory = project.output / ".locks"
        directory.mkdir(parents=True, exist_ok=True)
        with (directory / "project.lock").open("a") as lock, fixture.patch("audiobook.time.sleep") as sleep:
            fcntl.flock(lock, fcntl.LOCK_SH)
            result = self.book.cli("analyze", "--chapter", "arrival", "--stage", "accept",
                                   "--input", "not-read.json", status=3)
            self.assertEqual(sleep.call_count, 3)
            self.assertEqual(result["metrics"]["pause_reason"], "lock_busy")
            self.assertTrue(result["metrics"]["retryable"])
            self.assertEqual(result["metrics"]["resume_stage"], "accept")

    def test_dispatch_cache(self):
        with fixture.patch.object(prep, "ask", return_value=self.book.body()) as ask:
            for _ in range(2):
                self.book.cli("analyze", "--stage", "source", "--chapter", "arrival")
            self.assertEqual(ask.call_count, 1)

    def test_required_range_and_author(self):
        config = fixture.read_json(self.book.config)
        config["preproduction"]["semantic_review_from"] = "loss"
        fixture.write_json(self.book.config, config)
        failure = self.book.cli("analyze", "--chapter", "loss", "--dry-run", status=1)
        self.assertIn("--stage", str(failure))
        req = self.draft("arrival")
        req["source_review"]["reviewer"] = "Writer"
        self.assertIn("independent", self.run_step("order", "arrival", req, 1))
        req["source_review"]["reviewer"] = "auditor"
        self.assertTrue(self.run_step("order", "arrival", req))
        (self.book.root / "sources/arrival.txt").write_text("Changed.\n")
        self.assertIn("stale", self.run_step("order", "arrival", req, 1))

    def test_far_history_anchors_and_bound(self):
        from director_episodes import retrieve
        from context_builder import compact
        project = fixture.Project(self.book.config)
        history = []
        for i in (1, 225, 501):
            body = self.book.body()
            body["characters"][0]["relationships"] = [f"relation {i}"]
            body["threads"] = []
            history.append(({"id": str(i)}, body, {"sha256": str(i)*20}))
        rows = retrieve(project, history, "keeper", {})
        self.assertEqual([r["chapter"] for r in rows], ["1", "501", "225"])
        self.assertLessEqual(len(compact(rows)), 1800)
        for i in range(4):
            body = self.book.body()
            body["characters"][0]["relationships"] = [f"new relation {i}"]
            body["characters"][0]["aliases"] = ["discarded"] if i == 0 else []
            history.append(({"id": str(i)}, body, {"sha256": str(i)*20}))
        self.assertEqual([r["chapter"] for r in retrieve(project, history, "discarded", {})],
                         ["1", "3", "2"])
        self.assertEqual(retrieve(project, history, "unrelated", {}), [])
        self.assertEqual(retrieve(project, history, "keeper", {}, limit=8), [])
        self.assertEqual(retrieve(project, history, "harbor", {}, anchors=["harbor"])[0]["kind"], "event")
        with self.assertRaisesRegex(ValueError, "literal"):
            retrieve(project, history, "keeper", {}, anchors=["future"])

    def test_missing_index_uncertain_end_to_end(self):
        from unittest.mock import patch
        project = fixture.Project(self.book.config)
        first = None
        with patch("director_reconcile.index_from_open_threads", return_value=([], [])):
            for name in ("arrival", "loss"):
                order = self.run_step("order", name, self.draft(name))
                action = {"order": order, "author": "editor", "action": "unchanged"}
                if first:
                    row = self.book.body(name)["threads"][0]
                    action.update(action="patch", changes={"threads":[dict(row, status="uncertain")]})
                ref = self.run_step("review", name, action)
                review = self.approval(ref)
                if first:
                    packet = fixture.read_json(self.book.root/ref["path"])
                    self.assertEqual(packet["links"][0]["previous"], first)
                    del review["checks"]["threads"]
                    self.assertIn("independent", self.run_step("accept", name,
                                  {"packet": ref, "review": review}, 1))
                    review = self.approval(ref)
                self.run_step("accept", name, {"packet": ref, "review": review})
                current = prep.load_chapter(project, project.chapter(name))[0]["threads"][0]
                if first:
                    self.assertEqual(current["thread_id"], first["thread_id"])
                    self.assertEqual(current["status"], "uncertain")
                first = current
