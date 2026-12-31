"""Offline direction checks. Synthetic readings, never a model accuracy claim."""
import copy
import json
import unittest
from unittest.mock import patch

import test_preproduction as fixture
from context_builder import ContextBuilder, compact
from pipeline_contract import Project, read_json, write_json
import preproduction as prep


# Five deliberately different scene types. Keep expected readings outside the prompts.
CASES = [
    ("反讽", ["阿云替林简收起碎瓷。", "林简对阿云说：“你可真细心。”"],
     "林简", "阿云", "让对方察觉不满", "同事间有怨气", "把细心说得过分端正", "不要笑出声"),
    ("隐瞒", ["阿云问林简：“昨晚有人来吗？”", "林简将两只茶杯叠起：“没有。”"],
     "林简", "阿云", "结束追问", "同伴之间有所保留", "没有答得快而轻", "不要刻意压低声音"),
    ("多人对话", ["林简催阿云动身，方禾堵住门。", "方禾对阿云说：“先听我说完。”"],
     "方禾", "阿云", "夺回发言权", "方禾临时阻拦阿云", "先字短促，后半句放稳", "不要向林简喊话"),
    ("人物转变", ["阿云一直跟在林简身后。", "阿云走到前面对林简说：“这回我来。”"],
     "阿云", "林简", "主动承担责任", "从跟随到带领", "气息放稳，重音落在我", "不要读成请示"),
    ("伏笔", ["阿云把旧钥匙递给林简。", "林简对阿云说：“留着吧。”"],
     "林简", "阿云", "让对方保管钥匙", "暂时互信", "接话前略停再轻轻收尾", "不要加重钥匙二字"),
]


class ReadingTests(unittest.TestCase):
    def setUp(self):
        self.book = fixture.PreproductionTests()
        self.book.setUp()
        self.addCleanup(self.book.doCleanups)
        self.root, self.cli = self.book.root, self.book.cli
        self.file = self.root / "sources/arrival.txt"

    def prepare(self, case=CASES[0]):
        _, lines, speaker, target, want, relation, play, avoid = case
        self.file.write_text("\n".join(lines) + "\n")
        project = Project(self.book.config)
        chapter = project.chapter("arrival")
        doc = self.book.body()
        refs = [{"chapter_id":"arrival", "start_line":i, "end_line":i, "quote":line}
                for i, line in enumerate(lines, 1)]
        doc["threads"] = []
        base = doc["characters"][0]
        doc["characters"] = [dict(base, name=name, as_of_line=1, evidence=[refs[0]],
                                  traits=["谨慎"], relationships=[relation], knowledge=["只知眼前"],
                                  portrait={"mask":"PRIVATE_MASK", "speech":"常用短句",
                                            "address":[{"to":target, "style":"礼貌疏远"}]} if name==speaker
                                  else {"speech":"少言"}) for name in [speaker,target]]
        scene = {"pov":target, "distance":"近", "turn_line":2, "shift":"PRIVATE_TURN",
                 "roles":[{"speaker":speaker, "to":target, "line":2, "want":want,
                           "obstacle":"PRIVATE_OBSTACLE", "surface":lines[1], "subtext":"PRIVATE_INTENT",
                           "knows":"PRIVATE_KNOWLEDGE", "play":play, "avoid":avoid}]}
        doc["beats"][0].update(scene=scene, evidence=refs)
        return project, chapter, prep.wrap(project,"chapter","arrival",[chapter],doc)

    def test_five_scene_contracts(self):
        from director_reading import proposals, visible_cues, validate_notes
        for case in CASES:
            label, lines, actor, target, intent, relation, play, avoid = case
            with self.subTest(label=label):
                project, chapter, doc = self.prepare(case)
                prep.validate_analysis(project, doc, "chapter","arrival",[chapter],[])
                cards = proposals({"arrival":doc})
                validate_notes(cards, {"arrival":doc}, {})
                scene = doc["beats"][0]["scene"]
                late = visible_cues(cards, "arrival", 2, 2, {}, {actor,target})[0]
                self.assertEqual(late["speaker"],actor)
                self.assertEqual(scene["roles"][0]["want"],intent)
                self.assertEqual((late["to"],doc["characters"][0]["relationships"][0]),(target,relation))
                self.assertEqual((scene["turn_line"], late["line"],late["play"],late["avoid"]),(2,2,play,avoid))
                self.assertFalse(visible_cues(cards,"arrival",1,1,{}, {actor,target}) or "PRIVATE" in compact(late))

    def test_scene_source_and_role_guardrails(self):
        project, chapter, doc = self.prepare()
        for mutation in ({"speaker":"未知角色"},{"line":3},{"to":"未知角色"}):
            invalid = copy.deepcopy(doc)
            invalid["beats"][0]["scene"]["roles"][0].update(mutation)
            with self.assertRaises(ValueError):
                prep.validate_analysis(project, invalid,"chapter","arrival",[chapter],[])

    def test_previous_reading_is_scoped_cached_and_stale_on_change(self):
        self.book.analyze_all()
        project = Project(self.book.config)
        path = prep.analysis_path(project,"chapter","arrival")
        doc = read_json(path)
        doc["characters"].append(dict(doc["characters"][0], name="Offstage", traits=["OFFSTAGE_ONLY"]))
        write_json(path,doc)
        args = ["analyze","--chapter","loss","--force"]
        dry = self.cli(*args,"--dry-run")
        prompt = (self.root / dry["artifacts"]["prompts"] / "part-001.txt").read_text()
        for value in ("welcoming","Quiet arrival","patient","return motif"):
            self.assertIn(value,prompt)
        for value in ("OFFSTAGE_ONLY","Later loss","grieving"):
            self.assertNotIn(value,prompt)
        with patch("preproduction.ask",return_value=self.book.body("loss")) as model:
            self.cli(*args)
            self.assertEqual(model.call_args.args[2],prompt)
        doc["summary"] = "Changed reading"
        write_json(path,doc)
        with self.assertRaisesRegex(ValueError,"memory"):
            prep.load_chapter(project, project.chapter("loss"))

    def test_same_emotion_category_keeps_wording_without_false_cut(self):
        from director_outline import stage_boundaries
        a=dict(emotion="不安",emotion_class="fear",intensity=2,tension=2)
        b=dict(a,emotion="忐忑")
        docs=[("a",[a],[]),("b",[b],[])]
        self.assertEqual(stage_boundaries(docs),[])
        b["intensity"]=5
        self.assertEqual(stage_boundaries(docs),[1])

    def test_approved_revisit_reaches_only_its_window(self):
        self.assert_approved_revisit()

    def test_event_chain_and_payoff_revisit_share_approved_outline(self):
        self.assert_approved_revisit(event_chain=True)

    def assert_approved_revisit(self, *, event_chain=False):
        self.book.analyze_all()
        path = prep.analysis_path(Project(self.book.config), "chapter", "arrival")
        doc = read_json(path)
        doc["characters"][0].update(as_of_line=1, portrait={"mask":"PRIVATE_MASK","speech":"SHORT_SENTENCES"})
        beat = doc["beats"][0]
        beat["evidence"].append({"chapter_id":"arrival","start_line":2,"end_line":2,"quote":"Welcome home"})
        beat["scene"] = {"pov":"keeper","distance":"near","turn_line":2,"shift":"PRIVATE_SHIFT",
                         "roles":[{"line":2,"speaker":"keeper","want":"PRIVATE_WANT","obstacle":"hesitation",
                                   "surface":"Welcome home","subtext":"PRIVATE_INTENT","knows":"PRIVATE_KNOWS",
                                   "play":"ORIGINAL_PLAY","avoid":"ORIGINAL_AVOID"}]}
        if event_chain:
            doc["threads"][0]["evidence"] = [beat["evidence"][-1]]
            loss_path = prep.analysis_path(Project(self.book.config), "chapter", "loss")
            loss = read_json(loss_path)
            loss["threads"][0]["status"] = "resolved"
            write_json(loss_path, loss)
        write_json(path, doc)
        self.book.volumes()

        def answer(project, args, text, tag):
            self.assertLessEqual(len(text), 12000)
            data = json.loads(text.splitlines()[-1])
            if data.get("task") == "event_chain":
                return {"events": [{"beat_ids": [row["id"] for row in data["beats"]],
                                    "continues_previous": False, "title": "Harbor test", "importance": 2,
                                    "cause": "", "participants": ["keeper"], "actions": [], "discoveries": [],
                                    "outcome": "PRIVATE_EVENT_OUTCOME", "next_link": "",
                                    "beat_context": {data["beats"][0]["id"]: {
                                        "through_line": 2, "so_far": "ORIGINAL_EVENT_CONTEXT",
                                        "goals": [{"speaker": "keeper", "goal": "Ask for a reply"}]}}}]}
            if data.get("task") == "payoff_revisit":
                first, = data["targets"]
                return {first["id"]: {"intent": "LOCAL_GOAL", "play": "REVISED_PLAY", "avoid": "REVISED_AVOID",
                                      "reason": "PRIVATE_REASON", "evidence": [first["payoff"]["id"]]}}
            stages = data["movement"]
            if not stages:
                key = data["material"][0]["id"]
                return {"findings":[{"kind":"inference","axis":"reader","text":"PRIVATE_FINDING","evidence":[key]}]}
            if event_chain:
                self.assertEqual(data["event_chain"]["events"][0]["title"], "Harbor test")
                self.assertNotIn("payoff_targets", data)
                revisits = {}
            else:
                first = stages[0]["look_back"]
                later = stages[-1]["id"]
                revisits = {first["id"]: {"intent": "LOCAL_GOAL", "play": "REVISED_PLAY", "avoid": "REVISED_AVOID",
                                          "reason": "PRIVATE_REASON", "evidence": [later]}}
            return {"theme":"PRIVATE_THEME","narration":"Quiet","uncertainties":[],
                    "findings":[dict(data["material"][0],axis=k) for k in ("event","reader","character","performance")],
                    "movements":[{"from":m["from"],"through":m["through"],"subtext":"PRIVATE_TEXT",
                                  "delivery":"PRIVATE_STAGE","evidence":[m["id"]]} for m in stages],
                    "revisits": revisits}

        with patch("director_synthesis.ask", side_effect=answer) as model:
            flags = ["--event-chain"] if event_chain else []
            if event_chain:
                dry = self.cli("build-bible", "--director-model", *flags, "--dry-run",
                               "--director-calls", "8", "--approver", "Offline director")
                contract = read_json(self.root / dry["artifacts"]["director_contract"])
                self.assertIn("payoff_plan_sha256", contract)
                self.assertEqual(dry["metrics"]["payoff_batches"], 1)
                self.assertEqual(dry["metrics"]["min_calls_before_cache"], 5)
                model.assert_not_called()
            draft = self.cli("build-bible", "--director-model", *flags)
            self.assertEqual(model.call_count, 5 if event_chain else 3)
            if event_chain:
                self.assertEqual(draft["metrics"]["payoff_revisit_targets"], 1)
                self.assertIn("director_events", draft["artifacts"])
                self.cli("build-bible", "--director-model", *flags, "--force")
                self.assertEqual(model.call_count, 5)
        template = self.root / draft["artifacts"]["outline_review_template"]
        booklet = (self.root / draft["artifacts"]["scene_book"]).read_text()
        for term in ("PRIVATE_MASK", "PRIVATE_WANT", "PRIVATE_REASON", "ORIGINAL_PLAY", "REVISED_PLAY"):
            self.assertIn(term, booklet)
        review = read_json(template)
        if event_chain:
            note, = review["event_notes"].values()
            self.assertEqual(note["so_far"], "ORIGINAL_EVENT_CONTEXT")
            note["so_far"] = "APPROVED_EVENT_CONTEXT"
        cue = review["scene_notes"]["arrival"][0]
        self.assertEqual(cue["play"], "REVISED_PLAY")
        self.assertEqual(cue["revisit"]["reason"], "PRIVATE_REASON")
        cue["play"] = "APPROVED_PLAY"
        citations = read_json(self.root / draft["artifacts"]["director_evidence"])["citations"]
        early = next(k for k, row in citations.items() if row["field"] == "characters"
                     and row["sources"][0]["chapter_id"] == "arrival")
        review["performance_guidance"] = [{"chapter_id": "arrival", "start_line": 1, "end_line": 1,
                                           "evidence": early, "cue": "light_breath"}]
        write_json(template, review)
        with patch.object(self.book, "draft", return_value=draft):
            self.book.approve()
        project = Project(self.book.config)
        builder = ContextBuilder(project)
        chapter = project.chapter("arrival")
        opening = builder.prepare(chapter, 1, 1)[0]
        self.assertNotIn("APPROVED_PLAY", opening)
        self.assertNotIn("APPROVED_EVENT_CONTEXT", opening)
        self.assertIn("Keep breaths light", opening)
        whole, packet = builder.prepare(chapter, 1, 2)
        self.assertEqual(packet["support"][0]["kind"], "scene_direction")
        self.assertIn("Keep breaths light", whole)
        self.assertIn("APPROVED_PLAY", whole)
        fallback = [item for item in packet["support"] if item["kind"] == "local_direction"]
        self.assertEqual([(item["start_line"], item["end_line"]) for item in fallback], [(1,1)])
        self.assertNotIn("PRIVATE_", whole)
        for mode in ("plan", "patch"):
            prompt, packet = builder.prepare(chapter,2,2,output_mode=mode)
            self.assertEqual(packet["support"][0]["kind"], "scene_direction")
            for term in ("APPROVED_PLAY","REVISED_AVOID","LOCAL_GOAL","patient","SHORT_SENTENCES"):
                self.assertIn(term, prompt)
            if event_chain:
                self.assertIn("APPROVED_EVENT_CONTEXT", prompt)
                self.assertIn("Ask for a reply", prompt)
            for term in ("PRIVATE_", "ORIGINAL_", "REVISED_PLAY", "local_direction", "grieving", "Keep breaths light"):
                self.assertNotIn(term, prompt)
        builder.budget["max_support_chars"] = 1
        with self.assertRaisesRegex(ValueError, "scene_direction"):
            builder.prepare(chapter,2,2)

    def test_revisit_requires_a_later_source(self):
        from director_reading import validate_revisits
        key, other = "a"*20, "b"*20
        chapters = [{"id":"a"},{"id":"b"}]
        targets = {key:{"chapter":"a","line":2}}
        revisions = {key:{"intent":"ask","play":"slow","avoid":"loud","reason":"later","evidence":[other]}}
        with self.assertRaisesRegex(ValueError, "visible evidence"):
            validate_revisits(chapters, targets, revisions, {})
        with self.assertRaisesRegex(ValueError, "later evidence"):
            validate_revisits(chapters, targets, revisions, {other:{"sources":[{"chapter_id":"a","start_line":1}]}})

    def test_memory_uses_old_alias_and_portrait_but_new_state_and_suppresses_payoff(self):
        from director_reading import rolling_memory, MEMORY_LIMIT
        self.book.analyze_all()
        config = read_json(self.book.config)
        config["chapters"].append({"id":"return","source":"sources/return.txt","title":"Return"})
        write_json(self.book.config, config)
        (self.root / "sources/return.txt").write_text("The gatewatcher was alone.")
        project = Project(self.book.config)
        for key in ["arrival", "loss"]:
            path = prep.analysis_path(project,"chapter",key)
            doc = read_json(path)
            if key == "arrival":
                doc["characters"][0].update(aliases=["gatewatcher"], portrait={"speech":"OLD_SPEECH"})
            else:
                doc["threads"][0]["status"] = "resolved"
                doc["characters"][0]["knowledge"] = ["x"*3000]
            write_json(path,doc)
        entries, refs = rolling_memory(project, project.chapter("return"))
        memory = compact(entries)
        self.assertLessEqual(len(memory), MEMORY_LIMIT)
        self.assertEqual(len(refs), 2)
        for term in ("gatewatcher","grieving","OLD_SPEECH"):
            self.assertIn(term, memory)
        for term in ("return motif","welcoming","xxx"):
            self.assertNotIn(term, memory)

    def test_manual_edit_cannot_swap_speakers_or_cite_earlier_evidence(self):
        from director_reading import proposals, validate_notes
        _, _, doc = self.prepare()
        chapters = {"arrival":doc}
        notes = proposals(chapters)
        cue = notes["arrival"][0]
        cue["speaker"], cue["to"] = cue["to"], cue["speaker"]
        with self.assertRaisesRegex(ValueError,"participants"):
            validate_notes(notes, chapters, {})
        cue["speaker"], cue["to"] = cue["to"], cue["speaker"]
        cue["revisit"] = {"reason":"hindsight","evidence":["a"*20]}
        with self.assertRaisesRegex(ValueError,"later evidence"):
            validate_notes(notes, chapters, {"a"*20:{"sources":doc["beats"][0]["evidence"]}})

    def test_model_cannot_anchor_portrait_outside_current_chunk(self):
        body = self.book.body()
        body["characters"][0].update(portrait={"speech":"quiet"}, evidence=[
            {"chapter_id":"arrival", "start_line":2, "end_line":2, "quote":"Welcome home"}])
        with patch("preproduction.ask", return_value=body):
            result = self.cli("analyze","--chapter","arrival","--chunk-chars","20",status=1)
        self.assertIn("outside the analysis chunk",str(result))

    def test_crowded_memory_reserves_closing_threads_and_portrait(self):
        from director_reading import project_memory
        doc = self.book.body()
        doc["summary"] = "Opening " * 120 + " late reversal"
        doc["closing_state"] = {"text": "CLOSING_REVERSAL", "evidence": doc["beats"][0]["evidence"]}
        people = [f"Actor{i}" for i in range(7)]
        doc["characters"] = [dict(doc["characters"][0], name=name, state_after="State " * 45,
                                  portrait={"speech": "Stable speech"}) for name in people]
        doc["threads"] = [dict(doc["threads"][0], name=f"Thread{i}", note="Pending evidence")
                          for i in range(7)]
        (self.root / "sources/loss.txt").write_text(" ".join(people) + "\n")
        project = Project(self.book.config)
        entries, _ = project_memory(project, project.chapter("loss"),
                                    [(project.chapter("arrival"), doc, {"sha256":"fixture"})])
        self.assertIn("CLOSING_REVERSAL", compact(entries))
        self.assertIn("Thread0", [r["open_thread"] for r in entries if "open_thread" in r])
        self.assertTrue(any("portrait" in entry for entry in entries))
        self.assertLessEqual(len(compact(entries)), 1800)
        del doc["closing_state"]
        fallback, _ = project_memory(project, project.chapter("loss"),
                                     [(project.chapter("arrival"), doc, {"sha256":"fixture"})])
        self.assertIn("late reversal", fallback[0]["summary"])

    def test_same_projected_memory_survives_new_hash_and_checkpoint_reuses(self):
        from unittest.mock import Mock
        self.book.analyze_all()
        project = Project(self.book.config)
        with patch("preproduction.ask", return_value=self.book.body("loss")):
            self.cli("analyze", "--chapter", "loss", "--force")
        arrival = prep.analysis_path(project, "chapter", "arrival")
        doc = read_json(arrival)
        doc["uncertainties"].append("Unrelated director-only question")
        write_json(arrival, doc)
        loss = project.chapter("loss")
        prep.load_chapter(project, loss)
        # Losing the published document can be recovered from the same model checkpoint.
        prep.analysis_path(project, "chapter", "loss").unlink()
        no_request = Mock(side_effect=AssertionError("unexpected model call"))
        with patch("preproduction.ask", no_request):
            self.cli("analyze", "--chapter", "loss")
        no_request.assert_not_called()
        doc["summary"] = "A newly established ending"
        write_json(arrival, doc)
        with self.assertRaisesRegex(ValueError, "memory changed"):
            prep.load_chapter(project, loss)

    def test_payoff_reserves_room_for_quiet_plant_and_leaf_shrinks_dense_scene(self):
        from director_reading import add_revisit_targets
        from director_synthesis import synthesis_row, partition
        _, _, doc = self.prepare(CASES[-1])
        beat = doc["beats"][0]
        role = beat["scene"]["roles"][0]
        beat["scene"]["roles"] = [dict(role, speaker=f"Role{i}", want="x"*120, obstacle="x"*120,
                                       surface="x"*120, subtext="x"*120, knows="x"*120,
                                       play="x"*120, avoid="x"*120) for i in range(12)]
        def row(key, kind, chapter, item):
            return {"scope":["chapter", chapter], "kind":kind, "id":key*20, "item":item}
        plant = row("a", "beats", "arrival", beat)
        dramatic = row("b", "beats", "arrival", dict(beat, tension=5))
        thread = {"name":"钥匙", "status":"planted", "note":"", "evidence":[beat["evidence"][1]]}
        resolved = dict(thread, status="resolved",
                        evidence=[dict(beat["evidence"][1], chapter_id="loss", quote="later payoff")])
        chapters = [{"id":"arrival","volume_id":"v1"},{"id":"loss","volume_id":"v2"}]
        stages = [{"from":"arrival","through":"loss"}]
        targets = add_revisit_targets(
            [[plant, dramatic, row("c", "threads", "arrival", thread), row("d", "threads", "loss", resolved)]],
            stages, chapters)
        self.assertEqual(targets[plant["id"]]["payoff"]["id"], "d"*20)
        self.assertEqual(stages[0]["look_back"]["id"], dramatic["id"])
        self.assertGreater(len(compact(plant)), 8500)
        self.assertEqual(len(list(partition([synthesis_row(plant)], 8500))), 1)


    def test_confirmed_alias_uses_one_current_state(self):
        from director_reading import project_memory
        data = read_json(self.book.config)
        data["aliases"].update({"gatewatcher":"keeper"})
        write_json(self.book.config, data)
        (self.root / "sources/loss.txt").write_text("The gatewatcher spoke.\n")
        project = Project(self.book.config)
        doc = self.book.body()
        doc["characters"].append(dict(doc["characters"][0], name="gatewatcher",
                                      as_of_line=2, state_after="resolved to leave"))
        doc["characters"][0]["as_of_line"] = 1
        entries, _ = project_memory(project, project.chapter("loss"),
                                    [(project.chapter("arrival"), doc, {"sha256":"fixture"})])
        states = [entry for entry in entries if "state" in entry]
        self.assertEqual([(entry["name"], entry["state"]) for entry in states],
                         [("keeper", "resolved to leave")])

    def test_prefix_detects_new_evidence_from_unselected_chapter(self):
        from director_reading import checked_history
        self.book.analyze_all()
        config = read_json(self.book.config)
        config["chapters"].append({"id":"return","source":"sources/return.txt","title":"Return"})
        write_json(self.book.config, config)
        (self.root / "sources/return.txt").write_text("The keeper grieved.\n")
        project = Project(self.book.config)
        arrival = prep.analysis_path(project, "chapter", "arrival")
        old = read_json(arrival)
        old["threads"] = []
        write_json(arrival, old)
        with patch("preproduction.ask", return_value=self.book.body("return")):
            self.cli("analyze", "--chapter", "return")
        last = read_json(prep.analysis_path(project, "chapter", "return"))
        self.assertTrue(all(not ref["path"].endswith("/arrival.json") for ref in last["memory_inputs"]))
        old["threads"] = [dict(self.book.body()["threads"][0], name="Uncovered mystery")]
        write_json(arrival, old)
        with self.assertRaisesRegex(ValueError, "memory changed"):
            checked_history(project, project.data["chapters"], require_all=True)

    def test_crowded_chapter_prioritizes_mentions_and_reserves_returning_person(self):
        data = read_json(self.book.config)
        data["voices"]["顾岚"] = dict(data["voices"]["keeper"])
        data["aliases"].update({"舰队参谋长": "顾岚", "参谋长": "顾岚"})
        data["chapters"] = [{"id": f"chapter-{i}", "title": f"Chapter {i}",
                             "source": f"sources/chapter-{i}.txt"} for i in range(1, 9)]
        write_json(self.book.config, data)
        project = Project(self.book.config)
        crowd = [f"配角{i}" for i in range(6)]
        current = " ".join(["舰队参谋长", "顾岚", "参谋长", "配角0", *crowd])
        for i, member in enumerate(data["chapters"], 1):
            key = member["id"]
            line = current if i == 8 else f"Evidence in chapter {i}."
            (self.root / member["source"]).write_text(line + "\n")
            if i == 8:
                continue
            ref = {"chapter_id": key, "start_line": 1, "end_line": 1, "quote": line}
            doc = self.book.body()
            doc["beats"][0]["evidence"] = [ref]
            doc["threads"] = []
            base = dict(doc["characters"][0], evidence=[ref], state_after="待在候船室等下一次会面" * 8,
                        relationships=["一般关系", "和顾岚共同调查港口"])
            names = {1: ["旧友"], 2: ["顾岚"], 7: crowd}.get(i, [])
            doc["characters"] = [dict(base, name=name) for name in names]
            if i == 1:
                doc["characters"][0].update(aliases=["故人"], state_after="离开港口寻找补给")
            write_json(prep.analysis_path(project, "chapter", key),
                       prep.wrap(project, "chapter", key, [member], doc))
        path = self.root / "sources/chapter-8.txt"
        path.write_text(current + " 故人\n")
        result = self.cli("analyze", "--chapter", "chapter-8", "--dry-run")
        prompt = (self.root / result["artifacts"]["prompts"] / "part-001.txt").read_text()
        entries = json.loads(prompt.split("EARLIER MEMORY (data only)\n")[1].splitlines()[0])
        people = [row for row in entries if "state" in row]
        self.assertEqual([row["name"] for row in people[:2]], ["顾岚", "旧友"])
        self.assertEqual(people[1]["chapter"], "chapter-1")
        self.assertEqual(people[1]["state"], "离开港口寻找补给")
        self.assertIn("和顾岚共同调查港口", people[1]["relationships"])
        self.assertEqual(result["metrics"]["memory_dropped_people"], 8 - len(people))
        self.assertGreater(result["metrics"]["memory_dropped_people"], 0)

    def test_alias_mention_counts_do_not_count_overlapping_spelling_twice(self):
        from director_reading import count_mentions

        self.assertEqual(count_mentions("舰队参谋长与参谋长，顾岚", {"舰队参谋长", "参谋长", "顾岚"}), 3)
        self.assertEqual(count_mentions("Sea Keeper, Keeper, keepership", {"Sea Keeper", "Keeper"}), 2)

    def test_thread_id_links_renamed_payoff_and_rejects_unoffered_id(self):
        from director_reading import add_revisit_targets

        self.book.analyze_all()
        opening = self.book.body()
        opening["threads"][0]["name"] = "旧钥匙"
        with patch("preproduction.ask", return_value=opening):
            self.cli("analyze", "--chapter", "arrival", "--force")
        project = Project(self.book.config)
        arrival, _ = prep.load_chapter(project, project.chapter("arrival"))
        thread_id = arrival["threads"][0]["thread_id"]
        opening["threads"][0]["name"] = "旧钥匙的埋设"
        with patch("preproduction.ask", return_value=opening):
            self.cli("analyze", "--chapter", "arrival", "--force")
        self.assertEqual(prep.load_chapter(project, project.chapter("arrival"))[0]["threads"][0]["thread_id"], thread_id)

        closing = self.book.body("loss")
        closing["threads"][0].update(name="钥匙的用途", status="resolved", thread_id="t-" + "f"*20)
        with patch("preproduction.ask", return_value=closing):
            bad = self.cli("analyze", "--chapter", "loss", "--force", status=1)
        self.assertIn("thread_id", str(bad))
        write_json(self.root / "bad-id.json", prep.wrap(project, "chapter", "loss", [project.chapter("loss")], closing))
        imported = self.cli("analyze", "--chapter", "loss", "--force", "--input", "bad-id.json", status=1)
        self.assertIn("thread_id", str(imported))
        closing["threads"][0]["thread_id"] = thread_id
        with patch("preproduction.ask", return_value=closing) as model:
            self.cli("analyze", "--chapter", "loss", "--force")
        index = json.loads(model.call_args.args[2].split("OPEN THREAD INDEX (data only)\n")[1].splitlines()[0])
        self.assertEqual(index[0]["thread_id"], thread_id)
        self.assertLessEqual(len(compact(index)), 600)
        resolved, _ = prep.load_chapter(project, project.chapter("loss"))
        self.assertEqual(resolved["threads"][0]["thread_id"], thread_id)

        beat = arrival["beats"][0]
        beat["scene"] = {"roles": [{"line": 1, "speaker": "keeper", "subtext": "Suspicion"}]}
        group = [{"scope": ["chapter", chapter], "kind": kind, "id": key*20, "item": item}
                 for chapter, kind, key, item in [
                     ("arrival", "beats", "a", beat), ("arrival", "threads", "b", arrival["threads"][0]),
                     ("loss", "threads", "c", resolved["threads"][0])]]
        targets = add_revisit_targets([group], [{"from": "arrival", "through": "loss"}],
                                      project.data["chapters"], project_id=project.id)
        self.assertEqual(targets["a"*20]["payoff"]["id"], "c"*20)

    def test_director_merge_is_audited_and_used_for_same_evidence(self):
        from director_fixture import reviewed
        from outline_review import accepted_thread_merges

        self.book.analyze_all()
        project = Project(self.book.config)
        loss_path = prep.analysis_path(project, "chapter", "loss")
        loss = read_json(loss_path)
        loss["threads"][0].update(name="钥匙的用途", status="resolved")
        write_json(loss_path, loss)
        self.book.volumes()
        draft = self.cli("build-bible")
        template = self.root / draft["artifacts"]["outline_review_template"]
        review = read_json(template)
        catalog = read_json(self.root / draft["artifacts"]["thread_catalog"])
        by_chapter = {rows[0]["chapter_id"]: key for key, rows in catalog.items()}
        review["thread_merges"] = {by_chapter["loss"]: by_chapter["loss"]}
        write_json(template, review)
        with patch.object(self.book, "cli"):
            reviewed(self.book, draft)
        error = self.cli("outline-review", "--input", "fixture-review.json", status=1)
        self.assertIn("thread_merges", str(error))

        review["thread_merges"] = {by_chapter["loss"]: by_chapter["arrival"]}
        write_json(template, review)
        approved = reviewed(self.book, draft)
        receipt = read_json(self.root / approved["artifacts"]["outline_review"])
        self.assertEqual(receipt["review"]["thread_merges"], review["thread_merges"])
        self.assertEqual(accepted_thread_merges(project, receipt["inputs_sha256"]), review["thread_merges"])
        self.assertEqual(accepted_thread_merges(project, "0"*64), {})
        fresh = self.cli("build-bible", "--force")
        self.assertEqual(read_json(self.root / fresh["artifacts"]["outline_review_template"])["thread_merges"],
                         review["thread_merges"])

    def test_thread_index_bounds_and_retires_legacy_alias_after_resolution(self):
        from director_threads import thread_identity, thread_index

        doc = self.book.body()
        ref = {"path": "arrival.json", "sha256": "0"*64}
        doc["threads"] = [dict(doc["threads"][0], name=f"线索{i:02}", note="尚待核查" * 50)
                          for i in range(14)]
        doc["threads"][11]["triggers"] = ["银钥匙"]
        history = [({"id": "arrival"}, doc, ref)]
        late = dict(self.book.body("loss"),
                    threads=[dict(doc["threads"][0], status="resolved", name="已揭示",
                                  thread_id=thread_identity("book-a", doc["threads"][0]))])
        index, _ = thread_index("book-a", [*history, ({"id": "loss"}, late, ref)], "本章提到银钥匙")
        names = [row["name"] for row in index]
        self.assertNotIn("线索00", names)
        self.assertEqual(names[:3], ["线索11", "线索01", "线索13"])
        self.assertLessEqual(len(compact(index)), 600)
        self.assertNotEqual(thread_identity("book-a", doc["threads"][0]), thread_identity("book-b", doc["threads"][0]))

    def test_payoff_batches_cover_twelve_anchors_and_cap_spans_book(self):
        from director_reading import payoff_batches, select_payoffs

        chapters = [{"id": f"c{i}", "volume_id": "v1"} for i in range(12)]
        targets = {
            f"{i:020x}": {"id": f"{i:020x}", "chapter": f"c{i}", "line": 1,
                         "quote": "开场", "payoff": {"id": f"{i + 20:020x}",
                                                 "chapter": "c11", "line": 2, "quote": "回收"}}
            for i in range(12)
        }
        selected = select_payoffs(targets, chapters, 40)
        self.assertEqual(set(selected), set(targets))
        self.assertEqual([len(batch) for batch in payoff_batches(selected)], [8, 4])
        capped = select_payoffs(targets, chapters, 3)
        self.assertEqual([int(item["chapter"][1:]) // 4 for item in capped.values()], [0, 1, 2])
        self.assertEqual(next(iter(capped.values()))["chapter"], "c0")

    def test_memory_impact_and_explicit_acceptance_preserve_analysis_and_source_gate(self):
        from pipeline_contract import file_sha256

        self.book.analyze_all()
        with patch("preproduction.ask", return_value=self.book.body("loss")):
            self.cli("analyze", "--chapter", "loss", "--force")
        project = Project(self.book.config)
        earlier = prep.analysis_path(project, "chapter", "arrival")
        current = prep.analysis_path(project, "chapter", "loss")
        checksum = file_sha256(current)
        doc = read_json(earlier)
        doc["characters"][0]["state_after"] = "quietly welcoming"
        write_json(earlier, doc)
        with patch("preproduction.ask", side_effect=AssertionError("unexpected dispatch")) as model:
            report = self.cli("analyze", "--memory-impact")
            entry, = read_json(self.root / report["artifacts"]["memory_impact"])["chapters"]
            self.assertEqual(entry["chapter_id"], "loss")
            self.assertIn("memory.state", entry["changed_fields"])
            self.assertEqual(report["metrics"]["estimated_calls"], 1)
            self.cli("analyze", "--chapter", "loss", "--accept-stale-memory",
                     "--memory-reviewer", "Director", "--memory-decision-sha256", "0"*64, status=1)
            accepted = self.cli("analyze", "--chapter", "loss", "--accept-stale-memory",
                                "--memory-reviewer", "Director", "--memory-decision-sha256", entry["decision_sha256"])
        model.assert_not_called()
        receipt = read_json(self.root / accepted["artifacts"]["memory_acceptance"])
        self.assertEqual(receipt["review"]["reviewer"], "Director")
        self.assertEqual(file_sha256(current), checksum)
        prep.load_chapter(project, project.chapter("loss"))
        doc["characters"][0]["state_after"] = "withdrew"
        write_json(earlier, doc)
        with self.assertRaisesRegex(ValueError, "memory changed"):
            prep.load_chapter(project, project.chapter("loss"))
        with (self.root / "sources/loss.txt").open("a") as source:
            source.write("New source line.\n")
        invalid = self.cli("analyze", "--chapter", "loss", "--accept-stale-memory",
                           "--memory-reviewer", "Director", "--memory-decision-sha256", entry["decision_sha256"], status=1)
        self.assertIn("analysis sources changed", str(invalid))

    def test_open_thread_name_reuse_does_not_depend_on_index(self):
        from director_threads import assign_thread_ids, open_threads, thread_index

        base = self.book.body()["threads"][0]
        early = assign_thread_ids("book", "arrival", [dict(base, name=f"线索{i:02}", note="待证实"*50)
                                                       for i in range(20)])
        history = [({"id": "arrival"}, {"threads": early}, {"path": "arrival.json", "sha256": "0"*64})]
        index, _ = thread_index("book", history, "此处以前未点名任何线索")
        self.assertNotIn(early[15]["thread_id"], {item["thread_id"] for item in index})
        active = open_threads("book", history)
        payoff = dict(base, name=early[15]["name"], status="resolved")
        linked, = assign_thread_ids("book", "loss", [payoff], unresolved=active)
        self.assertEqual(linked["thread_id"], early[15]["thread_id"])
        new_name = assign_thread_ids("book", "loss", [dict(payoff, status="planted")], unresolved=active)[0]
        self.assertNotEqual(new_name["thread_id"], early[15]["thread_id"])
        active[early[16]["thread_id"]] = (*active[early[16]["thread_id"]][:2],
                                         dict(early[16], name=payoff["name"]), active[early[16]["thread_id"]][3])
        ambiguous, = assign_thread_ids("book", "loss", [payoff], unresolved=active)
        self.assertNotIn(ambiguous["thread_id"], active)

    def test_payoff_without_scene_remains_private_and_unlinked_resolution_is_counted(self):
        from director_reading import add_revisit_targets, apply_revisits

        chap = [{"id": "a"}, {"id": "b"}]
        first = {"chapter_id": "a", "start_line": 2, "end_line": 3, "quote": "Earlier evidence"}
        later = {"chapter_id": "b", "start_line": 5, "end_line": 6, "quote": "Later evidence"}
        planted = {"name": "钥匙", "status": "developing", "evidence": [first]}
        payoff = {"name": "钥匙", "status": "resolved", "thread_id": "t-" + "f"*20, "evidence": [later]}
        rows = [{"scope": ["chapter", chapter], "kind": "threads", "id": key*20, "item": item}
                for chapter, key, item in [("a", "a", planted), ("b", "b", payoff),
                                           ("b", "c", dict(payoff, name="其他线索"))]]
        metrics = {}
        notes = add_revisit_targets([rows], [{"from": "a", "through": "b"}], chap, metrics=metrics)
        target, = notes.values()
        self.assertTrue(target["director_only"])
        self.assertEqual((target["line"], target["end_line"]), (2, 3))
        self.assertEqual(target["payoff"]["id"], "b"*20)
        self.assertEqual(metrics["payoff_unlinked"], 1)
        self.assertEqual(metrics["payoff_selected"], 1)
        public = {}
        apply_revisits(public, [{"target": target, "intent": "SECRET"}])
        self.assertEqual(public, {})

    def test_pronominal_opening_carries_only_evidenced_previous_scene_people(self):
        from director_reading import project_memory

        project = Project(self.book.config)
        chapter = project.chapter("loss")
        path = self.root / "sources/loss.txt"
        path.write_text("他压低声音继续说。\n她没有动。\n")
        doc = self.book.body()
        doc["closing_state"] = {"text": "话未说完", "participants": ["keeper"],
                                "evidence": doc["beats"][0]["evidence"]}
        doc["characters"].append(dict(doc["characters"][0], name="offstage"))
        history = [(project.chapter("arrival"), doc, {"path": "arrival.json", "sha256": "0"*64})]
        entries, _ = project_memory(project, chapter, history)
        people = [row for row in entries if "state" in row]
        self.assertEqual([entry["name"] for entry in people], ["keeper"])
        self.assertEqual(people[0]["carryover"], "previous_scene")
        path.write_text("The traveler arrived.\n")
        unrelated, _ = project_memory(project, chapter, history)
        self.assertFalse(any(entry.get("carryover") for entry in unrelated))


class CastCueTests(unittest.TestCase):
    def test_silent_source_addressee_is_not_a_cast_requirement(self):
        from director_reading import visible_cues
        notes={'c':[dict(line=1,speaker='approved',to='observed listener',play='Quietly')]}
        cue=visible_cues(notes,'c',1,1,{}, {'approved'})[0]
        self.assertEqual(cue['speaker'],'approved');self.assertEqual(cue['to'],'observed listener')
        with self.assertRaises(ValueError):visible_cues(notes,'c',1,1,{},set())
        notes['c'][0]['speaker']='unknown'
        with self.assertRaises(ValueError):visible_cues(notes,'c',1,1,{}, {'approved'})
