"""Rework regression tests: fake synthesis, real FFmpeg, no paid services."""
import copy
import io
import math
import shutil
import struct
import subprocess
import unittest
import urllib.error
import wave
from concurrent.futures import ThreadPoolExecutor
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import MagicMock, patch

import fish_audiobook as fish
import test_pipeline as fixture
from pipeline_contract import Project, file_sha256, read_json, write_json
from production_quality import CRITERIA
from revision_control import checked, current, version


def tone(frequency=220, amplitude=3000):
    stream = io.BytesIO()
    with wave.open(stream, "wb") as audio:
        audio.setparams((1, 2, 8000, 0, "NONE", "not compressed"))
        audio.writeframes(b"".join(struct.pack("<h", int(amplitude * math.sin(2 * math.pi * frequency * i / 8000)))
                                   for i in range(8000)))
    return stream.getvalue()


class PatchTests(unittest.TestCase):
    cli = fixture.PipelineTests.cli
    import_plan = fixture.PipelineTests.import_plan

    def setUp(self):
        fixture.PipelineTests.setUp(self)
        self.import_plan()
        self.path = self.root / "artifacts/arrival/plan.json"
        self.base = read_json(self.path)

    def document(self, at="sc01#2", changes=None):
        return {"base_plan_sha256": file_sha256(self.path), "allowed": [at],
                "edits": [{"at": at, "anchor": self.base["scenes"][0]["segments"][1]["text"],
                           "changes": changes or {"direction": "Quiet but relieved"}}]}

    def test_preview_then_multiple_local_rounds_preserve_other_segments(self):
        original = self.path.read_bytes()
        write_json(self.root / "patch.json", self.document())
        preview = self.cli("patch-plan", "--input", "patch.json")
        self.assertEqual(self.path.read_bytes(), original)
        self.assertEqual(preview["metrics"]["impact"]["changed_runs"], ["sc01#2"])
        self.cli("patch-plan", "--input", "patch.json", "--apply")
        self.cli("patch-plan", "--input", "patch.json", "--apply", status=1)
        write_json(self.root / "patch.json", self.document(changes={"direction": "More restrained release"}))
        self.cli("patch-plan", "--input", "patch.json", "--apply")
        result = read_json(self.path)
        for index in (0, 2):
            self.assertEqual(result["scenes"][0]["segments"][index], self.base["scenes"][0]["segments"][index])
        self.assertEqual(result["voices"], self.base["voices"])
        self.assertEqual(result["source"], self.base["source"])
        self.assertEqual(len(list(self.path.parent.glob("history/*.json"))), 2)

    def test_stale_sha_scope_anchor_and_noop_are_rejected_before_publication(self):
        original = self.path.read_bytes()
        for mutate in (
            lambda p: p.update(base_plan_sha256="0" * 64),
            lambda p: p.update(allowed=["sc01#1"]),
            lambda p: p["edits"][0].update(anchor="wrong anchor"),
            lambda p: p["edits"][0].update(changes={"direction": "Warm and unhurried"}),
            lambda p: p["edits"].append(copy.deepcopy(p["edits"][0])),
            lambda p: p["edits"][0]["changes"].update(segments=[]),
        ):
            document = self.document()
            mutate(document)
            write_json(self.root / "patch.json", document)
            self.cli("patch-plan", "--input", "patch.json", "--apply", status=1)
            self.assertEqual(self.path.read_bytes(), original)

    def test_take_gaps_and_corrupt_cache_do_not_overwrite_or_silently_reuse(self):
        cache = fish.RunCache(self.root / "cache", "wav")
        cache.add("key", b"first", {})
        second = cache.add("key", b"second", {})
        cache.add("key", b"third", {})
        second.unlink()
        fourth = cache.add("key", b"fourth", {})
        self.assertEqual(fourth.name, "take-4.wav")
        self.assertEqual((fourth.parent / "take-3.wav").read_bytes(), b"third")
        fourth.unlink()
        self.assertEqual(cache.add("key", b"fifth", {}).name, "take-5.wav")
        with ThreadPoolExecutor(max_workers=4) as pool:
            added = list(pool.map(lambda n: cache.add("key", str(n).encode(), {"input": n}), range(6)))
        self.assertEqual(len({p.name for p in added}), 6)
        self.assertEqual({p.read_bytes() for p in added}, {str(n).encode() for n in range(6)})
        (fourth.parent / "take-1.wav").write_bytes(b"tampered")
        with self.assertRaisesRegex(fish.Fatal, "cached take changed"):
            cache.reusable("key")

    def test_partial_source_overlap_does_not_authorize_a_whole_scene(self):
        from plan_rework import windows
        project = Project(self.config)
        body = copy.deepcopy(self.base)
        body["scenes"][0]["source_range"] = {"start_line": 1, "end_line": 3}
        corrections = [{"chapter_id": "arrival", "start_line": 1, "end_line": 1, "text": "Local change"}]
        with self.assertRaisesRegex(ValueError, "explicit at target"):
            windows(project, project.chapter("arrival"), body, corrections, [])


@unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "FFmpeg required")
class RenderRevisionTests(unittest.TestCase):
    cli = PatchTests.cli
    import_plan = PatchTests.import_plan
    document = PatchTests.document

    def setUp(self, include_later=False):
        fixture.PipelineTests.setUp(self)
        config = {"request": {"sample_rate": 8000}, "assembly": {"per_speaker_gain": False}}
        write_json(self.root / "render-config.json", config)
        data = read_json(self.config)
        data["render"]["config"] = "render-config.json"
        if include_later:
            data["chapters"].append({"id": "later", "title": "Later", "source": "sources/later.txt"})
            (self.root / "sources/later.txt").write_text("The keeper grieved.\n")
        write_json(self.config, data)
        from director_fixture import prepare_book
        prepare_book(self)
        self.import_plan()
        self.path = self.root / "artifacts/arrival/plan.json"
        self.base = read_json(self.path)
        self.project = Project(self.config)
        self.chapter = self.project.chapter("arrival")

    def render(self, *options, fail=False, status=0, audio=None):
        from director_fixture import approve_script
        if "director_blocker" in self.cli("render", "--dry-run", *options)["metrics"]:
            approve_script(self.project, self.chapter)
        def child(command, _env=None):
            output = io.StringIO()
            with redirect_stdout(output):
                code = fish.main(command[2:])
            return subprocess.CompletedProcess(command, code, output.getvalue(), "")
        synth = patch.object(fish, "synthesize", side_effect=fish.SceneError("requested redo failed")) if fail else patch.object(
            fish, "synthesize", return_value=(audio or tone(), [1]))
        with patch("audiobook.child", side_effect=child), synth as calls:
            result = self.cli("render", "--approved-sha256", file_sha256(self.path), *options, status=status)
        return result, calls.call_count

    def http_render(self, responses, *options, status=3):
        from director_fixture import approve_script
        approve_script(self.project, self.chapter)

        def child(command, _env=None):
            output = io.StringIO()
            with redirect_stdout(output):
                code = fish.main(command[2:])
            return subprocess.CompletedProcess(command, code, output.getvalue(), "")

        with patch("audiobook.child", side_effect=child), patch.object(fish, "api_key", return_value="fixture-secret"), \
                patch.object(fish.urllib.request, "urlopen", side_effect=responses) as calls:
            result = self.cli("render", "--approved-sha256", file_sha256(self.path), *options, status=status)
        return result, calls.call_count

    @staticmethod
    def http_audio():
        response = MagicMock()
        response.__enter__.return_value.read.return_value = tone()
        return response

    def test_unknown_http_outcome_halts_and_quarantines_restart_preserving_cache(self):
        from execution_control import Ledger
        result, count = self.http_render([self.http_audio(), urllib.error.URLError(
            TimeoutError("response lost after dispatch; outcome unknown")), self.http_audio()])
        self.assertEqual(count, 2)
        self.assertNotIn("manifest", result["artifacts"])
        self.assertIn("unknown transport outcome", result["errors"][0])
        cache = self.project.output / ".run-cache"
        receipts = [read_json(p) for p in (cache / ".dispatch").glob("*.json")]
        pending = next(r for r in receipts if r["status"] == "unknown")
        self.assertEqual(pending["plan_sha256"], file_sha256(self.path))
        self.assertIn("payload", pending["request"])
        with Ledger(self.project).db() as db:
            row = db.execute("SELECT status FROM events WHERE id=?", (pending["reservation"],)).fetchone()
        self.assertEqual(row["status"], "unknown")
        assets = {p: file_sha256(p) for p in cache.glob("*/take-*.wav")}
        self.assertEqual(len(assets), 1)
        for options in [(), ("--redo", pending["request"]["id"])]:
            replay, calls = self.http_render([], *options)
            self.assertEqual(calls, 0)
            self.assertIn("pending reconciliation", replay["errors"][0])
            self.assertNotIn("manifest", replay["artifacts"])
        self.assertEqual(assets, {p: file_sha256(p) for p in assets})
        self.assertFalse(list(self.path.parent.glob("renders/*/manifest.json")))

    def test_started_receipt_after_platform_termination_blocks_before_dispatch(self):
        preview = self.cli("render", "--dry-run")
        request = read_json(self.root / preview["artifacts"]["requests"])["runs"][1]
        receipt = self.project.output / ".run-cache/.dispatch" / (request["key"] + ".json")
        write_json(receipt, {"status": "started", "request": request})
        result, calls = self.http_render([])
        self.assertEqual(calls, 0)
        self.assertNotIn("manifest", result["artifacts"])
        self.assertEqual(read_json(receipt)["status"], "started")

    def test_known_http_error_retains_scene_failure_policy(self):
        result, calls = self.http_render([urllib.error.HTTPError("http://fixture", 400, "bad request", {},
                                          io.BytesIO(b"known rejection")), self.http_audio(), self.http_audio()])
        self.assertEqual(calls, 3)
        self.assertEqual(result["status"], "partial")
        receipts = [read_json(p) for p in (self.project.output / ".run-cache/.dispatch").glob("*.json")]
        self.assertEqual(sum(r["status"] == "known_error" for r in receipts), 1)

    def promote(self, rendered, accept=True):
        folder = self.root / rendered["artifacts"]["run_dir"]
        run = read_json(folder / "run.json")
        review_result = self.cli("quality-template", "--run-dir", rendered["artifacts"]["run_dir"])
        review = read_json(self.root / review_result["artifacts"]["review"])
        evidence = [{"start": 0, "end": run["duration"]}]
        review.update(reviewer="offline test fixture", decision="approved", listened_ranges=evidence)
        for value in review["checks"].values():
            value.update(status="pass", note="Synthetic fixture; no artistic listening claim.", evidence=evidence)
        self.assertEqual(set(review["checks"]), set(CRITERIA))
        write_json(folder / "review.json", review)
        template = self.cli("revision-template", "--run-dir", rendered["artifacts"]["run_dir"])
        path = self.root / template["artifacts"]["acceptance"]
        comparison = read_json(path)
        parent = current(self.project, self.chapter)
        old = read_json(checked(self.project, version(self.project, self.chapter, parent)["manifest"])) if parent else None
        comparison.update(review=(folder / "review.json").relative_to(self.root).as_posix(), reviewer="offline test fixture",
                          decision="approved", note="Synthetic A/B fixture; no listening claim.",
                          unaffected_verified=True, neighbor_verified=True)
        new = read_json(folder / "manifest.json")
        for item in comparison["comparisons"]:
            item.update(problem="Fixture target", criterion="Regression verification", result="improved", note="Fixture only")
            for field, manifest in (("baseline_evidence", old), ("candidate_evidence", new)):
                row = next((r for r in manifest["scenes"] if r["id"] == item["run_id"]), None) if manifest else None
                item[field] = [{"start": row["start"], "end": row["start"] + row["duration"]}] if row else []
        write_json(path, comparison)
        if not accept:
            return None, path
        promoted = self.cli("revision-accept", "--run-dir", rendered["artifacts"]["run_dir"],
                            "--input", path.relative_to(self.root).as_posix())
        return promoted, path

    def test_technical_workflow_marks_audio_and_reuses_cache_without_production_approval(self):
        data = read_json(self.config)
        data["workflow"] = {"mode": "test", "chapter_ids": ["arrival"]}
        write_json(self.config, data)
        self.cli("import-plan", "--input", "input-plan.json", "--force")
        first, calls = self.render()
        self.assertEqual(calls, 3)
        run = read_json(self.root / first["artifacts"]["run"])
        self.assertEqual(run["workflow"], data["workflow"])
        self.assertEqual(run["model"], "s3-pro-free")
        self.assertGreater(run["duration"], 0)
        self.cli("quality-template", "--run-dir", first["artifacts"]["run_dir"], status=1)
        again, calls = self.render()
        self.assertEqual(calls, 0)
        self.assertEqual(again["metrics"]["cached"], 3)

    def test_failed_redo_is_failed_even_with_playable_fallback_and_baseline_stays_current(self):
        first, _ = self.render()
        accepted, _ = self.promote(first)
        before = current(self.project, self.chapter)
        failed, calls = self.render("--redo", "sc01#2", "--scope", "sc01#2", fail=True, status=3)
        self.assertEqual(calls, 1)
        self.assertTrue((self.root / failed["artifacts"]["audio"]).exists())
        self.assertEqual(read_json(self.root / failed["artifacts"]["run"])["rework_status"], "failed")
        self.cli("quality-template", "--run-dir", failed["artifacts"]["run_dir"], status=1)
        self.cli("revision-template", "--run-dir", failed["artifacts"]["run_dir"], status=1)
        self.assertEqual(current(self.project, self.chapter), before)
        self.assertTrue((self.root / accepted["artifacts"]["audio"]).exists())

    def test_scope_dry_run_and_frozen_gain_preserve_unaffected_audio(self):
        first, _ = self.render()
        self.promote(first)
        write_json(self.root / "patch.json", self.document())
        self.cli("patch-plan", "--input", "patch.json", "--apply")
        self.assertIn("outside explicit", self.cli("render", "--dry-run", status=1)["errors"][0])
        preview = self.cli("render", "--dry-run", "--scope", "sc01#2")
        self.assertEqual(preview["metrics"]["impact"]["synthesize_runs"], ["sc01#2"])
        second, calls = self.render("--scope", "sc01#2", audio=tone(330, 1000))
        self.assertEqual(calls, 1)
        old = read_json(self.root / first["artifacts"]["manifest"])
        new = read_json(self.root / second["artifacts"]["manifest"])
        self.assertEqual(old["master_gain_db"], new["master_gain_db"])
        self.assertEqual(old["speaker_gain_db"], new["speaker_gain_db"])
        for index in (0, 2):
            self.assertEqual(old["scenes"][index]["output_sha256"], new["scenes"][index]["output_sha256"])
        self.assertEqual(new["impact"]["review_runs"], ["sc01#1", "sc01#2", "sc01#3"])
        self.promote(second)

    def test_identical_occurrences_select_independently_and_new_take_does_not_change_baseline(self):
        body = read_json(self.path)
        body["scenes"].append({"id": "sc02", "segments": [copy.deepcopy(body["scenes"][0]["segments"][1])]})
        write_json(self.path, body)
        first, _ = self.render()
        self.promote(first)
        before = current(self.project, self.chapter)
        second, calls = self.render("--redo", "sc01#2", "--scope", "sc01#2", audio=tone(440, 1000))
        self.assertEqual(calls, 1)
        rows = read_json(self.root / second["artifacts"]["manifest"])["scenes"]
        self.assertEqual(rows[1]["key"], rows[3]["key"])
        self.assertNotEqual(rows[1]["take"], rows[3]["take"])
        self.assertEqual(current(self.project, self.chapter), before)
        third, calls = self.render()
        self.assertEqual(calls, 0)
        self.assertEqual(read_json(self.root / third["artifacts"]["manifest"])["scenes"][1]["take"], 1)
        self.promote(second)
        fourth, calls = self.render()
        self.assertEqual(calls, 0)
        rows = read_json(self.root / fourth["artifacts"]["manifest"])["scenes"]
        self.assertEqual((rows[1]["take"], rows[3]["take"]), (2, 1))

    def test_promote_rollback_and_deliver_from_archived_version_after_candidate_removal(self):
        first, _ = self.render()
        initial, _ = self.promote(first)
        initial_plan = self.path.read_bytes()
        write_json(self.root / "patch.json", self.document())
        self.cli("patch-plan", "--input", "patch.json", "--apply")
        second, _ = self.render("--scope", "sc01#2", audio=tone(330, 1000))
        self.promote(second)
        self.cli("revision-rollback", "--version", initial["artifacts"]["version"], "--note", "Restore approved version")
        self.assertEqual(self.path.read_bytes(), initial_plan)
        self.assertEqual(self.cli("revision-current")["artifacts"]["version"], initial["artifacts"]["version"])
        shutil.rmtree(self.root / first["artifacts"]["run_dir"])
        document = version(self.project, self.chapter, current(self.project, self.chapter))
        directory = Path(document["manifest"]["path"]).parent.as_posix()
        delivery = self.cli("deliver", "--run-dir", directory, "--input", document["review"]["path"])
        self.assertEqual(file_sha256(self.root / delivery["artifacts"]["audio"]), document["audio"]["sha256"])

    def test_comparison_and_candidate_bindings_reject_unaccepted_stale_and_tampered_assets(self):
        first, _ = self.render()
        # No listening or acceptance can be silently inferred from synthesis.
        template = self.cli("revision-template", "--run-dir", first["artifacts"]["run_dir"])
        self.cli("revision-accept", "--run-dir", first["artifacts"]["run_dir"],
                 "--input", template["artifacts"]["acceptance"], status=1)
        self.assertIsNone(current(self.project, self.chapter))
        self.promote(first)
        self.cli("revision-template", "--run-dir", first["artifacts"]["run_dir"], status=1)
        document = version(self.project, self.chapter, current(self.project, self.chapter))
        manifest_path = checked(self.project, document["manifest"])
        row = read_json(manifest_path)["scenes"][0]
        asset = manifest_path.parent / row["raw_asset"]
        asset.write_bytes(b"corrupt")
        self.assertIn("SHA changed", self.cli("render", "--dry-run", status=1)["errors"][0])

    def test_global_remix_requires_explicit_flag_and_expands_comparison_scope(self):
        first, _ = self.render()
        self.promote(first)
        config_path = self.root / "render-config.json"
        config = read_json(config_path)
        config["assembly"]["gap_ms"] = {"narration_dialogue": 500}
        write_json(config_path, config)
        self.assertIn("global-remix", self.cli("render", "--dry-run", status=1)["errors"][0])
        rendered, calls = self.render("--global-remix")
        self.assertEqual(calls, 0)
        template = self.cli("revision-template", "--run-dir", rendered["artifacts"]["run_dir"])
        self.assertEqual(len(read_json(self.root / template["artifacts"]["acceptance"])["comparisons"]), 3)
        self.promote(rendered)

    def test_promotion_requires_exact_ab_bindings_goals_evidence_and_closed_issues(self):
        rendered, _ = self.render()
        _none, path = self.promote(rendered, accept=False)
        original = read_json(path)
        directory = rendered["artifacts"]["run_dir"]
        # Full listening approval alone does not promote or deliver a candidate.
        self.cli("deliver", "--run-dir", directory, "--input", original["review"], status=1)
        for mutate in (
            lambda d: d.update(baseline={"path": "stale.json", "sha256": "0" * 64}),
            lambda d: d["candidate"].update(sha256="0" * 64),
            lambda d: d.update(neighbor_verified=False),
            lambda d: d.update(unaffected_verified=False),
            lambda d: d.update(comparisons=[]),
            lambda d: d["comparisons"][0].update(result="regressed"),
            lambda d: d["comparisons"][0].update(criterion=""),
            lambda d: d["comparisons"][0].update(candidate_evidence=[]),
            lambda d: d["comparisons"][0].update(candidate_evidence=[{"start": 0, "end": 999}]),
        ):
            value = copy.deepcopy(original)
            mutate(value)
            write_json(path, value)
            self.cli("revision-accept", "--run-dir", directory, "--input", path.relative_to(self.root).as_posix(), status=1)
            self.assertIsNone(current(self.project, self.chapter))
        write_json(path, original)
        review_path = self.root / original["review"]
        review = read_json(review_path)
        review["issues"].append({"run_id": "sc01#2", "category": "acting", "start": 1.4, "end": 1.8,
                                 "status": "open", "note": "Unresolved target"})
        write_json(review_path, review)
        self.cli("revision-accept", "--run-dir", directory, "--input", path.relative_to(self.root).as_posix(), status=1)

    def test_explicit_selection_is_local_and_legacy_shared_selected_is_ignored(self):
        first, _ = self.render()
        self.promote(first)
        manifest = read_json(self.root / first["artifacts"]["manifest"])
        row = manifest["scenes"][1]
        cache = fish.RunCache(self.root / "artifacts/.run-cache", "wav")
        cache.add(row["key"], tone(550, 1000), {})
        cache.select(row["key"], 2)
        unchanged, calls = self.render()
        self.assertEqual(calls, 0)
        self.assertEqual(read_json(self.root / unchanged["artifacts"]["manifest"])["scenes"][1]["take"], 1)
        changed, calls = self.render("--select", "sc01#2=2", "--scope", "sc01#2")
        self.assertEqual(calls, 0)
        self.assertEqual(read_json(self.root / changed["artifacts"]["manifest"])["scenes"][1]["take"], 2)
        self.assertEqual((cache.root / row["key"] / "selected").read_text(), "take-2.wav")
        # A new occurrence's initial asset is deterministic, ignoring selected.
        self.assertEqual(cache.reusable(row["key"]).name, "take-1.wav")

    def test_stale_baseline_version_and_unrelated_rollback_are_rejected(self):
        first, _ = self.render()
        initial, _ = self.promote(first)
        second, _ = self.render("--redo", "sc01#2", "--scope", "sc01#2", audio=tone(330, 1000))
        self.promote(second)
        self.assertIn("not current", self.cli("render", "--dry-run", "--baseline-version",
                                             initial["artifacts"]["version"], status=1)["errors"][0])
        write_json(self.root / "fake-version.json", {"not": "an accepted ancestor"})
        self.assertIn("not an accepted ancestor", self.cli("revision-rollback", "--version", "fake-version.json",
                                                         "--note", "Invalid target", status=1)["errors"][0])

    def test_invalid_new_take_and_removed_run_keep_safe_asset_and_comparison_behavior(self):
        first, _ = self.render()
        self.promote(first)
        failed, _ = self.render("--redo", "sc01#2", "--scope", "sc01#2", audio=b"not audio", status=3)
        row = read_json(self.root / failed["artifacts"]["manifest"])["scenes"][1]
        self.cli("render", "--dry-run", "--select", "sc01#2=2", "--scope", "sc01#2", status=1)
        cache = fish.RunCache(self.root / "artifacts/.run-cache", "wav")
        self.assertEqual(cache.reusable(row["key"]).name, "take-1.wav")
        # Moving the dialogue to narrator regroups runs; removed IDs require
        # scope and baseline evidence even when a new merged run replaces them.
        write_json(self.root / "patch.json", self.document(changes={"speaker": "narrator", "direction": None}))
        self.cli("patch-plan", "--input", "patch.json", "--apply")
        rendered, _ = self.render("--scope", "sc01", audio=tone(330, 1000))
        manifest = read_json(self.root / rendered["artifacts"]["manifest"])
        self.assertEqual(set(manifest["impact"]["removed_runs"]), {"sc01#1", "sc01#2", "sc01#3"})
        self.promote(rendered)

    def test_approved_history_and_candidate_remain_portable_when_project_moves(self):
        first, _ = self.render()
        self.promote(first)
        second, _ = self.render("--redo", "sc01#2", "--scope", "sc01#2", audio=tone(330, 1000))
        previous = self.root
        self.root = previous.with_name("relocated-book")
        shutil.move(previous, self.root)
        self.config = self.root / "project.json"
        self.path = self.root / "artifacts/arrival/plan.json"
        self.project = Project(self.config)
        self.chapter = self.project.chapter("arrival")
        self.promote(second)
        rendered, calls = self.render()
        self.assertEqual(calls, 0)
        self.assertTrue((self.root / rendered["artifacts"]["audio"]).exists())

    def test_legacy_adoption_imports_occurrence_choices_without_new_synthesis_or_shared_selection(self):
        first, _ = self.render()
        legacy = read_json(self.root / first["artifacts"]["manifest"])
        legacy["manifest_version"] = 2
        write_json(self.root / "legacy.json", legacy)
        cache = fish.RunCache(self.root / "artifacts/.run-cache", "wav")
        for row in legacy["scenes"]:
            (cache.root / row["key"] / f"take-{row['take']}.json").unlink()
            cache.add(row["key"], tone(550, 1000), {})
            cache.select(row["key"], 2)
        self.cli("render", "--dry-run", "--legacy-manifest", "legacy.json", status=1)
        rendered, calls = self.render("--legacy-manifest", "legacy.json", "--global-remix")
        self.assertEqual(calls, 0)
        manifest = read_json(self.root / rendered["artifacts"]["manifest"])
        self.assertTrue(all(r["take"] == 1 and r["text_chars"] == len(r["text"]) for r in manifest["scenes"]))
        self.assertEqual(manifest["impact"]["legacy_source_sha256"], file_sha256(self.root / "legacy.json"))
        self.promote(rendered)
        self.cli("render", "--dry-run", "--legacy-manifest", "legacy.json", "--global-remix", status=1)

    def test_sha_bound_pairwise_audition_promotes_only_evaluated_run(self):
        first, _ = self.render()
        second, _ = self.render("--redo", "sc01#2", "--scope", "sc01#2", audio=tone(330, 1000))
        pool_result = self.cli("audition-candidates", "--target-run", "sc01#2",
                               "--candidate-run-dir", first["artifacts"]["run_dir"],
                               "--candidate-run-dir", second["artifacts"]["run_dir"])
        pool_path = pool_result["artifacts"]["candidate_set"]
        pool = read_json(self.root / pool_path)
        self.assertEqual([item["id"] for item in pool["candidates"]], ["candidate-1", "candidate-2"])
        decision = self.cli("audition-compare", "--candidate-set", pool_path, "--target-run", "sc01#2",
                            "--left", "candidate-1", "--right", "candidate-2",
                            "--left-start", "0.05", "--left-end", "0.3",
                            "--right-start", "0.05", "--right-end", "0.3",
                            "--acting-goal", "restrained relief", "--reviewer", "listener", "--chosen", "candidate-2")
        decision_path = decision["artifacts"]["decision"]
        self.assertEqual(read_json(self.root / decision_path)["candidates"][1]["audio_sha256"],
                         pool["candidates"][1]["audio"]["sha256"])
        promoted = self.cli("audition-promote", "--decision", decision_path, "--target-run", "sc01#2")
        selection = read_json(self.root / promoted["artifacts"]["selection"])
        self.assertEqual(selection["target_run"], "sc01#2")
        self.assertEqual(selection["selected_candidate"], "candidate-2")
        self.assertEqual(selection["audio"]["sha256"], pool["candidates"][1]["audio"]["sha256"])
        selections = list((self.root / "artifacts/arrival/auditions/selections").glob("*.json"))
        self.assertEqual(len(selections), 1)
        self.assertEqual(read_json(selections[0])["target_run"], "sc01#2")
        self.assertEqual(read_json(self.root / first["artifacts"]["run"])["runs"][0]["take"],
                         read_json(self.root / second["artifacts"]["run"])["runs"][0]["take"])

    def test_pairwise_audition_rejects_stale_audio_and_wrong_target(self):
        first, _ = self.render()
        second, _ = self.render("--redo", "sc01#2", "--scope", "sc01#2", audio=tone(330, 1000))
        pool = self.cli("audition-candidates", "--target-run", "sc01#2",
                        "--candidate-run-dir", first["artifacts"]["run_dir"],
                        "--candidate-run-dir", second["artifacts"]["run_dir"])
        path = self.root / pool["artifacts"]["candidate_set"]
        original = read_json(path)
        self.cli("audition-compare", "--candidate-set", pool["artifacts"]["candidate_set"], "--target-run", "sc01#1",
                 "--left", "candidate-1", "--right", "candidate-2", "--left-start", "0", "--left-end", "0.2",
                 "--right-start", "0", "--right-end", "0.2", "--acting-goal", "clear intention",
                 "--reviewer", "listener", "--chosen", "candidate-1", status=1)
        audio = self.root / original["candidates"][0]["audio"]["path"]
        audio.write_bytes(b"tampered")
        self.cli("audition-compare", "--candidate-set", pool["artifacts"]["candidate_set"], "--target-run", "sc01#2",
                 "--left", "candidate-1", "--right", "candidate-2", "--left-start", "0", "--left-end", "0.2",
                 "--right-start", "0", "--right-end", "0.2", "--acting-goal", "clear intention",
                 "--reviewer", "listener", "--chosen", "candidate-1", status=1)

    def test_approved_delivery_is_independent_of_unaccepted_working_script(self):
        first, _ = self.render()
        self.promote(first)
        approved = version(self.project, self.chapter, current(self.project, self.chapter))
        write_json(self.root / "patch.json", self.document())
        self.cli("patch-plan", "--input", "patch.json", "--apply")
        edited = self.path.read_bytes()
        result = self.cli("deliver", "--run-dir", Path(approved["manifest"]["path"]).parent.as_posix(),
                          "--input", approved["review"]["path"])
        folder = (self.root / result["artifacts"]["delivery"]).parent
        self.assertEqual(file_sha256(folder / "plan.json"), approved["plan"]["sha256"])
        self.assertEqual(self.path.read_bytes(), edited)
