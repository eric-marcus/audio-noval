"""Synthetic accepted chapter, deterministic PRECAST, no network or voices."""
import copy
import json
import unittest
import io
from contextlib import redirect_stdout
from unittest.mock import patch

import test_speaker_continuity as staged
from pipeline_contract import Project, read_json, write_json
from execution_control import digest


class PrecastTests(unittest.TestCase):
    setUp = staged.SpeakerContinuityTests.setUp
    run_step = staged.SpeakerContinuityTests.run_step
    approval = staged.SpeakerContinuityTests.approval

    def fixture(self, *, response=True, bom=False, indentation=False, closure_covered=True, gap=False, overlap=False, unresolved=False):
        lines = ["第十八章　试探", "", "周宁把地图放到林青面前。", "周宁问：“你看清🌙了吗？”"]
        if response:
            lines.append("林青点了点头。")
        lines.append("（本章完）")
        if indentation:
            lines[3] = "    “你看清🌙了吗？”"
        self.lines = lines
        (self.book.root / "sources/arrival.txt").write_bytes((b"\xef\xbb\xbf" if bom else b"") + ("\r\n".join(lines)+"\r\n").encode())
        config = read_json(self.book.config)
        config["chapters"][0]["source_title_line"] = 1
        write_json(self.book.config, config)
        project = Project(self.book.config)
        body = self.book.body("arrival")
        refs = [dict(chapter_id="arrival", start_line=n, end_line=n, quote=lines[n-1]) for n in range(3, len(lines)+1)]
        if not closure_covered:
            refs.pop()
        if gap:
            refs = [r for r in refs if r["start_line"] != 5]
        base = body["characters"][0]
        body["characters"] = [dict(base, name=n, as_of_line=3, evidence=[refs[0]]) for n in ("周宁", "林青")]
        body["threads"] = []
        cut = lines[3].index("“")
        body["beats"][0].update(event="问路后等待回应", emotion="试探", tension=4, evidence=refs,
            scene=dict(pov="narrator", distance="近", turn_line=4, shift="问路", roles=[
                dict(line=4, speaker="周宁", mode="dialogue", listener_status="unknown", want="问清道路",
                     obstacle="缺少回应", surface="询问", subtext="等待确认", knows="眼前地图",
                     play="平稳发问", avoid="不假定答案")]), spans=[
                dict(line=4, start=0, end=cut, speaker="narrator", mode="narration"),
                dict(line=4, start=cut, end=len(lines[3]), speaker="周宁", mode="dialogue")])
        if overlap:
            last = copy.deepcopy(body["beats"][0])
            last.update(id="closing", event="回应后收尾", evidence=[r for r in refs if r["start_line"] >= 5])
            last.pop("scene")
            last.pop("spans")
            body["beats"][0]["evidence"] = [r for r in refs if r["start_line"] <= 5]
            body["beats"].append(last)
        if unresolved:
            body["beats"][0]["scene"]["roles"][0]["mode"] = "unknown"
            body["beats"][0]["spans"][-1]["mode"] = "unknown"
            tail = copy.deepcopy(body["beats"][0])
            tail.update(id="unaffected", evidence=[r for r in refs if r["start_line"] >= 5])
            tail.pop("scene"); tail.pop("spans")
            body["beats"][0]["evidence"] = [r for r in refs if r["start_line"] < 5]
            body["beats"].append(tail)
        key = self.run_step("source", "arrival")["source_key"]
        draft = self.run_step("source", "arrival", dict(source_key=key, author="writer", body=body))
        order = self.run_step("order", "arrival", dict(draft=draft, source_review=self.approval(draft)))
        packet = self.run_step("review", "arrival", dict(order=order, action="unchanged", author="director"))
        self.run_step("accept", "arrival", dict(packet=packet, review=self.approval(packet)))
        return project

    def response(self, packet):
        return dict(packet_sha256=digest(packet), author="artist", origin="manual", ledger=None,
                    scenes=[dict(scene_id=k, opening_emotion="试探", closing_emotion="确认",
                                 intent=dict(task="询问", goal="转折后等对方回应", audible="听清回应后的变化", avoid="不先替对方回答"))
                            for k in packet["allowed_scene_ids"]])

    def test_exact_skeleton_native_pivot_and_closure_is_not_response(self):
        import precast
        project = self.fixture(bom=True)
        packet = precast.prepare(project, ["arrival"])
        self.assertEqual(packet, precast.prepare(project, ["arrival"]))
        chapter = packet["chapters"][0]
        self.assertEqual(chapter["source_text"], "\r\n".join(self.lines)+"\r\n")
        segments = chapter["scenes"][0]["segments"]
        self.assertEqual("".join(s["text"] for s in segments), "".join(self.lines[2:-1]))
        self.assertNotIn("（本章完）",[s["text"] for s in segments])
        self.assertEqual(chapter["nonspoken_source"][-1]["quote"],"（本章完）")
        task, = packet["tasks"]
        self.assertEqual(task["structure"]["review_span"], dict(setup_segment=1, pivot_segment=3, response_segment=4))
        self.assertEqual(task["anchors"]["pivot"]["speaker"], "周宁")
        self.assertNotIn("source_text", json.dumps(task))
        self.assertNotIn(self.lines[3], json.dumps(task, ensure_ascii=False))
        span = segments[2]["source_span"]
        raw = project.source(project.chapter("arrival"))[0]
        self.assertEqual(raw[span["byte_start"]:span["byte_end"]].decode(), segments[2]["text"])
        self.assertEqual(chapter["bom_bytes"], 3)

    def test_absent_response_abstains_instead_of_using_chapter_end(self):
        import precast
        packet = precast.prepare(self.fixture(response=False), ["arrival"])
        self.assertEqual(packet["allowed_scene_ids"], [])
        self.assertEqual(packet["tasks"], [])
        self.assertIn("response", packet["chapters"][0]["scenes"][0]["abstain"])

    def test_strict_patch_and_independent_review_do_not_publish_a_plan(self):
        import precast
        project = self.fixture()
        packet = precast.prepare(project, ["arrival"])
        response = self.response(packet)
        raw = (json.dumps(response, ensure_ascii=False, indent=2)+"\n").encode()
        candidate = precast.apply_patch(project, packet, raw)
        self.assertEqual(candidate["raw_response"].encode(), raw)
        self.assertEqual(candidate["status"], "requires_independent_review")
        with self.assertRaises(ValueError):
            precast.reviewed_export(project, packet, candidate, {})
        task = packet["tasks"][0]
        review = dict(target_sha256=digest(candidate), reviewer="independent", decision="approved",
                      structure="Checked exact source and native positions", checks=[
                          dict(scene_id=task["scene_id"], review_span=task["structure"]["review_span"],
                               decision="accept", goal="Checked against actual pivot and response",
                               audible="Checked full post-pivot window", epistemic="No future knowledge invented")])
        exported = precast.reviewed_export(project, packet, candidate, review)
        self.assertEqual(exported["status"], "reviewed_preparation_only")
        self.assertFalse(project.plan_path(project.chapter("arrival")).exists())
        with self.assertRaises(ValueError):
            project.validate_plan(exported, project.chapter("arrival"))
        review["reviewer"] = "artist"
        with self.assertRaises(ValueError):
            precast.reviewed_export(project, packet, candidate, review)
        for mutation in ("extra", "index", "text", "unknown", "duplicate", "missing", "stale", "unlogged_model"):
            bad = copy.deepcopy(response)
            if mutation in ("extra", "index", "text"):
                bad["scenes"][0][{"extra":"voices", "index":"pivot_segment", "text":"segments"}[mutation]] = []
            elif mutation == "unknown": bad["scenes"][0]["scene_id"] = "arrival/sc9999"
            elif mutation == "duplicate": bad["scenes"].append(bad["scenes"][0])
            elif mutation == "missing": bad["scenes"] = []
            elif mutation == "stale": bad["packet_sha256"] = "a"*64
            else: bad["origin"] = "model"
            with self.subTest(mutation=mutation), self.assertRaises(ValueError):
                precast.apply_patch(project, packet, json.dumps(bad).encode())
        (project.root / "sources/arrival.txt").write_text("Changed source.")
        with self.assertRaises(ValueError):
            precast.apply_patch(project, packet, raw)

    def test_structural_fail_closed_and_explicit_grouping(self):
        import precast
        from preproduction import load_chapter
        project = self.fixture()
        doc, ref = load_chapter(project, project.chapter("arrival"))
        for kind in ("overlap", "gap", "unknown", "unassigned_quote", "duplicate_role", "omitted_range"):
            bad = copy.deepcopy(doc)
            beat = bad["beats"][0]
            if kind == "overlap": beat["spans"].append(copy.deepcopy(beat["spans"][0]))
            elif kind == "gap": beat["spans"][-1]["start"] += 1
            elif kind == "unknown": beat["spans"][-1]["speaker"] = "unknown"
            elif kind == "unassigned_quote":
                del beat["spans"]
                beat["scene"]["roles"] = []
            elif kind == "duplicate_role":
                del beat["spans"]
                beat["scene"]["roles"] *= 2
            else: beat["evidence"].pop(0)
            with self.subTest(kind=kind), patch.object(precast, "load_chapter", return_value=(bad, ref)), self.assertRaises(ValueError):
                precast.prepare(project, ["arrival"])
        for groups in ([["missing"]], [[doc["beats"][0]["id"]], [doc["beats"][0]["id"]]]):
            with self.assertRaises(ValueError):
                precast.prepare(project, ["arrival"], grouping={"arrival": groups})
        packet = precast.prepare(project, ["arrival"], grouping={"arrival": [[doc["beats"][0]["id"]]]})
        self.assertEqual(len(packet["chapters"][0]["scenes"]), 1)
        for ids in (["arrival/sc9999"], [packet["allowed_scene_ids"][0]]*2):
            with self.assertRaises(ValueError):
                precast.prepare(project, ["arrival"], selection=ids)
        for ids in (["arrival"]*3, ["loss", "arrival"]):
            with self.assertRaises(ValueError):
                precast.prepare(project, ids)
        for marker in ("（本章完）", "作者有话说：", "(End of chapter)", "作者的话"):
            self.assertTrue(precast.editorial(marker))
        self.assertFalse(precast.editorial("他指着本章完三个字。"))

    def test_modes_ambiguous_pivot_and_model_receipt_are_not_inferred(self):
        import precast
        from preproduction import load_chapter
        from execution_control import Ledger
        from context_builder import compact
        project = self.fixture()
        doc, ref = load_chapter(project, project.chapter("arrival"))
        for mode in ("inner", "reported"):
            changed = copy.deepcopy(doc)
            changed["beats"][0]["spans"][-1]["mode"] = mode
            changed["beats"][0]["scene"]["roles"][0]["mode"] = mode
            with patch.object(precast, "load_chapter", return_value=(changed, ref)):
                packet = precast.prepare(project, ["arrival"])
            self.assertEqual(packet["chapters"][0]["scenes"][0]["segments"][2]["mode"], mode)
        changed = copy.deepcopy(doc)
        changed["beats"][0]["scene"]["turn_line"] = 5
        with patch.object(precast, "load_chapter", return_value=(changed, ref)):
            self.assertEqual(precast.prepare(project, ["arrival"])["allowed_scene_ids"], [])
        packet = precast.prepare(project, ["arrival"])
        response = self.response(packet)
        response["origin"] = "model"
        response["author"] = "sol/offline"
        task = digest(packet["tasks"])
        ledger = Ledger(project)
        event = ledger.reserve("analysis", "precast", task, model="sol/offline", input_size=len(compact(packet["tasks"])))
        ledger.sending(event)
        receipt = dict(event=event, task_sha256=task, response_sha256=digest(response["scenes"]))
        path = project.root / "model-receipt.json"
        write_json(path, receipt)
        from preproduction import file_ref
        response["ledger"] = file_ref(project, path)
        model_raw = (json.dumps(dict(scenes=response["scenes"]), ensure_ascii=False, indent=2)+"\n").encode()
        (project.root / "raw-model.json").write_bytes(model_raw)
        response["raw_model"] = file_ref(project, project.root / "raw-model.json")
        with self.assertRaises(ValueError):
            precast.apply_patch(project, packet, json.dumps(response).encode())
        ledger.finish(event)
        candidate = precast.apply_patch(project, packet, json.dumps(response).encode())
        self.assertEqual(candidate["ledger"]["model"], "sol/offline")
        self.assertEqual(candidate["model_raw_response"].encode(), model_raw)
        response["scenes"][0]["intent"]["goal"] = "changed response"
        with self.assertRaises(ValueError):
            precast.apply_patch(project, packet, json.dumps(response).encode())

    def test_native_cli_artifacts_are_preparation_only(self):
        import precast
        project = self.fixture()
        args = ["--project", str(self.book.config)]
        def cli(*options):
            output = io.StringIO()
            with redirect_stdout(output): code = precast.main([*options, *args])
            self.assertEqual(code, 0, output.getvalue())
            return json.loads(output.getvalue())
        result = cli("prepare", "--chapters", "arrival", "--skeleton-only")
        packet = read_json(project.root / result["packet"])
        self.assertEqual(packet["allowed_scene_ids"], [])
        self.assertEqual(read_json(project.root / result["tasks"])["tasks"], [])
        cli("validate", "--packet", result["packet"])
        write_json(project.root / "response.json", self.response(packet))
        candidate = cli("patch", "--packet", result["packet"], "--response", "response.json")
        self.assertTrue(candidate["output"].startswith("artifacts/precast/candidates/"))
        write_json(project.root / "review.json", dict(target_sha256=digest(read_json(project.root / candidate["output"])),
            reviewer="independent", decision="approved", structure="Checked source, attribution and full coverage", checks=[]))
        exported = cli("export", "--packet", result["packet"], "--candidate", candidate["output"], "--review", "review.json")
        self.assertEqual(exported["status"], "reviewed_preparation_only")
        self.assertFalse(project.plan_path(project.chapter("arrival")).exists())

    def test_leading_formatting_and_uncovered_closure_preserve_native_bytes(self):
        import precast
        from preproduction import analysis_path
        project = self.fixture(indentation=True, closure_covered=False, bom=True)
        native = analysis_path(project, "chapter", "arrival")
        before = native.read_bytes()
        packet = precast.prepare(project, ["arrival"])
        chapter = packet["chapters"][0]
        self.assertEqual(native.read_bytes(), before)
        formatting, = chapter["formatting"]
        self.assertEqual(formatting["text"], "    ")
        self.assertEqual(formatting["source_span"]["start"], 0)
        self.assertEqual(formatting["source_span"]["end"], 4)
        self.assertTrue(all(s["text"].strip() for s in chapter["source_segments"]))
        pieces = sorted(chapter["source_segments"]+chapter["formatting"], key=lambda s: s["source_span"]["char_start"])
        self.assertEqual("".join(s["text"] for s in pieces), "".join(self.lines[2:-1]))
        raw = project.source(project.chapter("arrival"))[0]
        for s in pieces:
            pos = s["source_span"]
            self.assertEqual(raw[pos["byte_start"]:pos["byte_end"]].decode(), s["text"])
        self.assertEqual(chapter["scenes"][0]["source_range"]["end_line"], 5)
        self.assertEqual(chapter["coverage_only"],[])
        self.assertEqual(chapter["nonspoken_source"][-1]["kind"],"chapter_closure")
        self.assertEqual(packet["tasks"][0]["structure"]["review_span"]["response_segment"], 3)

    def test_narrative_coverage_requires_exact_map_and_cannot_supply_response(self):
        import precast
        project = self.fixture(indentation=True, closure_covered=False, gap=True)
        with self.assertRaisesRegex(ValueError, "coverage"):
            precast.prepare(project, ["arrival"])
        mapping = {"arrival": [dict(line=5, quote=self.lines[4])]}
        packet = precast.prepare(project, ["arrival"], coverage=mapping)
        chapter = packet["chapters"][0]
        self.assertEqual(chapter["scenes"][0]["source_range"]["end_line"], 4)
        self.assertEqual({r["kind"] for r in chapter["coverage_only"]}, {"explicit"})
        self.assertEqual(packet["tasks"], [])
        self.assertEqual(len(chapter["source_segments"]), 3)
        write_json(project.root / "coverage.json", mapping)
        output = io.StringIO()
        with redirect_stdout(output):
            code = precast.main(["prepare", "--project", str(self.book.config), "--chapters", "arrival",
                                 "--coverage", "coverage.json", "--skeleton-only"])
        self.assertEqual(code, 0, output.getvalue())
        saved = read_json(project.root / json.loads(output.getvalue())["packet"])
        precast.validate_packet(project, saved)
        self.assertEqual(saved["coverage"], mapping)
        for entries in ([dict(line=5, quote="wrong")], mapping["arrival"]*2,
                        [dict(line=4, quote=self.lines[3])], [dict(line=5, quote=self.lines[4], scene_id="sc0001")]):
            with self.assertRaises(ValueError):
                precast.prepare(project, ["arrival"], coverage={"arrival":entries})

    def test_shared_boundary_needs_explicit_grouping_not_native_repair(self):
        import precast
        from preproduction import analysis_path, load_chapter
        project = self.fixture(overlap=True)
        doc, _ = load_chapter(project, project.chapter("arrival"))
        native = analysis_path(project, "chapter", "arrival")
        before = native.read_bytes()
        with self.assertRaisesRegex(ValueError, "group"):
            precast.prepare(project, ["arrival"])
        packet = precast.prepare(project, ["arrival"], grouping={"arrival":[[b["id"] for b in doc["beats"]]]})
        self.assertEqual(native.read_bytes(), before)
        self.assertEqual(len(packet["chapters"][0]["scenes"]), 1)

    def test_grouping_cannot_absorb_a_genuine_semantic_gap(self):
        import precast
        from preproduction import load_chapter
        project = self.fixture(gap=True, overlap=True)
        doc, _ = load_chapter(project, project.chapter("arrival"))
        coverage = {"arrival":[dict(line=5, quote=self.lines[4])]}
        packet = precast.prepare(project, ["arrival"], coverage=coverage)
        self.assertEqual(packet["chapters"][0]["nonspoken_beats"][0]["beat_ids"],["closing"])
        self.assertEqual(packet["tasks"], [])
        with self.assertRaisesRegex(ValueError, "semantic gap"):
            precast.prepare(project, ["arrival"], coverage=coverage,
                            grouping={"arrival":[[b["id"] for b in doc["beats"]]]})

    def test_leading_formatting_must_still_be_native_narration(self):
        import precast
        from preproduction import load_chapter
        project = self.fixture(indentation=True)
        doc, ref = load_chapter(project, project.chapter("arrival"))
        changed = copy.deepcopy(doc)
        changed["beats"][0]["spans"][0].update(speaker="周宁", mode="dialogue")
        with patch.object(precast, "load_chapter", return_value=(changed, ref)), self.assertRaisesRegex(ValueError, "whitespace"):
            precast.prepare(project, ["arrival"])


    def test_explicit_partial_preserves_unknown_and_exact_offsets_without_export(self):
        import precast
        project=self.fixture(bom=True, unresolved=True)
        from preproduction import analysis_path
        path=analysis_path(project,"chapter","arrival"); before=path.read_bytes()
        with self.assertRaisesRegex(ValueError,"unknown speaker or mode"):
            precast.prepare(project,["arrival"])
        packet=precast.prepare(project,["arrival"],allow_unresolved=True)
        self.assertEqual(packet["status"],"partial_preparation_only")
        chapter=packet["chapters"][0]
        held=[s for s in chapter["source_segments"] if s.get("status")=="unresolved_vocalization"]
        self.assertEqual(len(held),1);self.assertEqual(held[0]["mode"],"unknown")
        self.assertTrue(chapter["scenes"][0]["unresolved"])
        self.assertFalse(chapter["scenes"][1]["unresolved"])
        raw=project.source(project.chapter("arrival"))[0]
        for segment in chapter["source_segments"]:
            span=segment["source_span"]
            self.assertEqual(raw[span["byte_start"]:span["byte_end"]].decode(),segment["text"])
        self.assertEqual(path.read_bytes(),before)
        precast.validate_packet(project,packet)
        with self.assertRaisesRegex(ValueError,"partial"):
            precast.apply_patch(project,packet,json.dumps(self.response(packet)).encode())
        with self.assertRaisesRegex(ValueError,"partial"):
            precast.reviewed_export(project,packet,{"raw_response":"{}"},{})
        changed=copy.deepcopy(packet);changed["status"]="unreviewed_preparation"
        with self.assertRaises(ValueError):precast.validate_packet(project,changed)


    def test_partial_cli_status_and_native_structure_holds(self):
        import precast
        project=self.fixture(unresolved=True)
        with self.assertRaises(ValueError):
            precast.prepare(project,["arrival"],allow_unresolved=True,grouping={"arrival":[]})
        output=io.StringIO()
        with redirect_stdout(output):
            result=precast.main(["prepare","--project",str(project.path),"--chapters","arrival","--allow-unresolved","--skeleton-only"])
        self.assertEqual(result,0)
        receipt=json.loads(output.getvalue()); self.assertEqual(receipt["status"],"partial_preparation_only")
        packet=read_json(project.root/receipt["packet"])
        self.assertEqual(packet["tasks"],[])
        self.assertTrue(packet["chapters"][0]["unresolved"])
        forged=copy.deepcopy(packet); forged["allow_unresolved"]=False
        with self.assertRaises(ValueError): precast.validate_packet(project,forged)


    def test_partial_does_not_hide_unassigned_source_coverage(self):
        import precast
        project=self.fixture(unresolved=True,gap=True)
        with self.assertRaisesRegex(ValueError,"unassigned narrative coverage"):
            precast.prepare(project,["arrival"],allow_unresolved=True)
