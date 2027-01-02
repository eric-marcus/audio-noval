#!/usr/bin/env python3
"""Generic audiobook pipeline. stdout is always a result.schema.json document."""
import argparse
import copy
import json
import os
import subprocess
import sys
import time
import uuid
from contextlib import ExitStack
from pathlib import Path

from pipeline_contract import (
    Project,
    atomic_write,
    local_path,
    read_json,
    sha256,
    validate_schema,
    write_json,
)

from execution_control import Paused

HERE = Path(__file__).resolve().parent


def starter(project_id, title, language):
    return {
        "schema_version": "1.0", "id": project_id, "title": title, "language": language,
        "output_dir": "artifacts", "context": "",
        "context_budget": {"max_prompt_chars": 12000, "max_support_chars": 3000,
                           "previous_chapters": 1, "neighbor_lines": 2, "max_references": 6,
                           "max_lookup_chars": 4000},
        "preproduction": {"required": True, "bible": "artifacts/preproduction/final_bible.json"},
        "rules": ["Preserve meaning, names and event order. Never omit or invent speech.",
                  "Preserve narration verbatim. Use direction only for delivery."],
        "voices": {"narrator": {"id": None, "title": "Narrator", "description": "Narration"}},
        "aliases": {}, "render": {"provider": "fish", "model": "s3-pro-free"},
        "chapters": [{"id": "chapter-001", "title": "First chapter", "source": "sources/chapter-001.txt"}],
    }


def no_overwrite(path):
    if path.exists():
        raise ValueError(f"refusing to overwrite existing file: {path}")


def create_project(root, project_id, title, language):
    config = root / "project.json"
    source = root / "sources" / "chapter-001.txt"
    no_overwrite(config)
    no_overwrite(source)
    # Chinese books use the evidence-aware strict compiler from creation.
    # Never migrate existing projects or change their approved audio implicitly.
    from fish_audiobook import base_language
    strict = base_language(language) == "zh"
    render_config = root / "render-s3-free.json"
    if strict:
        no_overwrite(render_config)
    # Construct a complete but uncast project: null voice IDs block generation
    # and rendering until the user has supplied approved provider IDs.
    data = starter(project_id, title, language)
    if strict:
        data["render"]["config"] = render_config.name
        data["rules"][-1] = "Preserve narration verbatim. Use only verified structured delivery for the current voice when needed."
    from pipeline_contract import validate_schema
    validate_schema(data, "project")
    if strict:
        atomic_write(render_config, (HERE.parent / "config" / "s3_free.json").read_bytes())
    atomic_write(source, (title + "\n\nReplace this text with your first chapter.\n").encode())
    write_json(config, data)
    return config


def init(args):
    return create_project(Path(args.directory).resolve(), args.id, args.title, args.language)


def init_book(args):
    """Create a workspace book under <root>/books/<id> with independent artifacts."""
    base = Path(args.root).resolve() if args.root else HERE.parent
    return create_project(base / "books" / args.id, args.id, args.title, args.language)


def normalize_body(project, body, chapter=None, *, window=None):
    """Resolve aliases and fill locked voices; never clean or rewrite text."""
    from scene_direction import normalize_scene
    if not isinstance(body, dict) or not isinstance(body.get("scenes"), list):
        raise TypeError("plan must be an object with scenes")
    body = copy.deepcopy(body)
    used = set()
    for scene in body["scenes"]:
        for segment in scene["segments"]:
            speaker = segment["speaker"]
            speaker = project.aliases.get(speaker, speaker)
            segment["speaker"] = speaker
            used.add(speaker)
        normalize_scene(project, scene)
    voices = {}
    for speaker in sorted(used):
        voice = project.voices.get(speaker)
        if not voice or not voice["id"]:
            raise ValueError(f"missing approved voice for speaker: {speaker}")
        if "voices" in body and speaker in body["voices"]:
            declared = body["voices"][speaker]
            declared_id = declared if isinstance(declared, str) else declared["id"]
            if declared_id != voice["id"]:
                raise ValueError(f"import voice differs from project: {speaker}; resolve casting first")
        voices[speaker] = {k: v for k, v in voice.items() if k in ("id", "title")}
    normalized = {"title": body["title"], "summary": body.get("summary") or body["title"],
            "language": body.get("language", project.data["language"]),
            "voices": voices, "scenes": body["scenes"]}
    if chapter is not None:
        from voice_stages import bind
        bind(project,chapter,normalized,window=window)
    elif any('stages' in project.voices[s] for s in used):
        raise ValueError('source chapter required for stage voice normalization')
    return normalized


def check(project, chapter, plan, *, checkpoint_window=None):
    project.validate_plan(plan, chapter, checkpoint_window=checkpoint_window)
    from fish_audiobook import norm_text, repeated_beyond_source, load_config, plan_runs
    config = project.data.get("render", {}).get("config")
    options = load_config(local_path(project.root, config) if config else None)[0]["compile"]
    plan_runs(plan, options)
    _, source = project.source(chapter)
    from source_ingest import spoken_source
    if "joint_writer" in plan:
        from local_writer import spoken_source as joint_source
        source=joint_source(project,chapter,plan)
    else:source = spoken_source(source, chapter.get("source_title_line"))
    errors = repeated_beyond_source(plan, source)
    # Fidelity checks are deterministic. They do not certify dialogue meaning
    # or missing lines, which remain part of human review.
    source_key = norm_text(source)
    for scene in plan["scenes"]:
        for number, segment in enumerate(scene["segments"], 1):
            if segment["speaker"] == "narrator" and norm_text(segment["text"]) not in source_key:
                errors.append(f"{scene['id']}#{number}: narration not found in source")
    if errors:
        raise ValueError("; ".join(errors))


def output_artifact(project, path):
    return Path(path).resolve().relative_to(project.root).as_posix()


def child(command, env=None):
    proc = subprocess.run(command, check=False, text=True, capture_output=True, env=env)
    if proc.stdout:
        print(proc.stdout, file=sys.stderr, end="")
    if proc.stderr:
        print(proc.stderr, file=sys.stderr, end="")
    return proc


def checkpoint_dir(project, chapter, args, source_sha, prepared):
    """Bind reusable work to the whole generation request, except the disposable worker lease."""
    from model_client import route_binding
    engine, model, settings = route_binding(args.engine, args.model)
    identity = [engine, model, settings, os.getenv("AUDIOBOOK_TEMPERATURE"), os.getenv("AUDIOBOOK_MAX_TOKENS"), source_sha, sha256(project.path.read_bytes()),
                getattr(args, "checkpoint_ticket", args.worker_ticket), [packet["prompt_sha256"] for _, packet in prepared]]
    key = sha256(json.dumps(identity, sort_keys=True).encode())
    return project.plan_path(chapter).parent / "generation-checkpoints" / key


def operate(args, project, chapter, result):
    from source_ingest import guard
    if args.command == "run-chapter":
        from chapter_flow import operate as run_chapter
        return run_chapter(project, args, result)
    if args.command in ("split-source", "set-workflow"):
        from source_ingest import set_workflow, split
        (split if args.command == "split-source" else set_workflow)(project, args, result)
        return
    if args.command == "cost-report":
        from execution_control import report
        return report(project, result)
    if args.command in ("batch-amend", "batch-cancel", "batch-migrate"):
        from budget_control import operate as change_budget
        return change_budget(project, args, result)
    guard(project, chapter, args.command)
    if args.command == 'casting-reuse':
        from external_casting import operate as reuse
        return reuse(project,args,result)
    if args.command == "chapter-comparison":
        from chapter_comparison import operate as compare
        return compare(project, chapter, args, result)
    if args.command == "control-library":
        from control_library import operate as controls
        return controls(project, args, result)
    if args.command == "tts-benchmark":
        from s3_free_benchmark import operate as benchmark
        return benchmark(project, args, result)
    if args.command == "casting-catalog":
        from casting_catalog import collect
        collect(project, args, result)
        return
    if args.command == "casting-auto":
        from autonomous_casting import operate as autonomous_casting
        return autonomous_casting(project, args, result)
    if args.command.startswith("casting-"):
        from casting import run_casting
        run_casting(project, args, result)
        return
    if args.command in ("auto-produce", "machine-qc"):
        from auto_produce import operate as automate
        automate(project, chapter, args, result)
        return
    if args.command.startswith("audition-"):
        from audition_control import candidate_set, compare, promote
        if args.command == "audition-candidates":
            plan_path = project.plan_path(chapter)
            plan_bytes = plan_path.read_bytes()
            plan = json.loads(plan_bytes)
            check(project, chapter, plan)
            candidate_set(project, chapter, plan, sha256(plan_bytes), args, result)
        elif args.command == "audition-compare":
            compare(project, args, result)
        else:
            promote(project, args, result)
        return
    if args.command in ("pilot-select", "pilot-build", "pilot-approve"):
        from pilot_production import operate as pilot
        pilot(project, args, result)
        return
    if args.command in ("batch-create", "batch-run", "batch-review"):
        from production_batch import operate as batch
        batch(project, args, result)
        return
    if args.command == "index-voices":
        if "voice_catalog" in project.data:
            result["metrics"].update(storage="indexed", speakers=len(project.voices))
            return
        if project.data.get("preproduction", {}).get("required", False):
            raise ValueError("required Bible projects acquire indexed locks through build-bible/approve-bible")
        from voice_catalog import create_catalog
        previous = project.path.read_bytes()
        catalog = create_catalog(project, project.voices, project.aliases)
        project.data.pop("voices")
        project.data.pop("aliases", None)
        project.data["voice_catalog"] = catalog
        validate_schema(project.data, "project")
        atomic_write(project.output / "preproduction" / "project-history" / f"{sha256(previous)}.json", previous)
        write_json(project.path, project.data)
        result["artifacts"].update(project=output_artifact(project, project.path),
                                    voice_catalog=catalog["path"])
        result["metrics"].update(storage="indexed", speakers=len(project.voices))
        return
    if args.command in ("context", "lookup"):
        from context_builder import ContextBuilder
        builder = ContextBuilder(project, load_bible=args.command == "context")
        directory = project.plan_path(chapter).parent / "contexts" / uuid.uuid4().hex
        if args.command == "lookup":
            excerpt = builder.lookup(chapter, args.start_line, args.end_line)
            path = directory / "excerpt.json"
            write_json(path, excerpt)
            result["artifacts"]["excerpt"] = output_artifact(project, path)
            result["metrics"].update(start_line=args.start_line, end_line=args.end_line,
                                      chars=len(excerpt["text"]), source_sha256=excerpt["source"]["sha256"])
        else:
            prompt, packet = builder.prepare(chapter, args.start_line, args.end_line)
            validate_schema(packet, "context")
            write_json(directory / "context.json", packet)
            atomic_write(directory / "prompt.txt", prompt.encode())
            result["artifacts"].update(context=output_artifact(project, directory / "context.json"),
                                        prompt=output_artifact(project, directory / "prompt.txt"))
            result["metrics"].update(packet["metrics"], omitted=packet["omitted"])
        return
    if chapter and (args.command in ('generate','import-plan') or args.command=='analyze' and getattr(args,'stage',None) in ('order','review','accept')):
        from local_writer import legacy_write_guard
        legacy_write_guard(project,chapter)
    if args.command in ("index-sources", "analyze", "summarize-volume", "summarize-range", "build-bible", "outline-review", "approve-bible"):
        from preproduction import operate as prepare
        prepare(project, args, result)
        return
    if args.command == "writer":
        from local_writer import operate as joint_operate
        joint_operate(project,chapter,args,result)
        return
    if args.command == "inspect":
        result["metrics"] = {"chapters": len(project.data["chapters"]),
                             "speakers": len(project.voices),
                             "uncast": [] if "voice_catalog" in project.data else
                             [s for s, v in project.voices.items() if not v["id"]],
                             "voice_storage": "indexed" if "voice_catalog" in project.data else "inline"}
        return
    if args.command in ("import-plan", "generate"):
        from preproduction import approved_bible
        approved_bible(project)
        source_sha = sha256(project.source(chapter)[0])
        if project.plan_path(chapter).exists() and not args.force:
            raise ValueError("plan already exists; use --force to archive and replace it")
        if args.command == "import-plan":
            path = args.input or chapter.get("legacy_plan")
            if not path:
                raise ValueError("pass --input or set this chapter's legacy_plan")
            raw = read_json(local_path(project.root, path))
            if "schema_version" in raw:
                check(project, chapter, raw)
            body = normalize_body(project, raw, chapter)
        else:
            if args.timeout <= 0 or args.chunk_chars <= 0:
                raise ValueError("--timeout and --chunk-chars must be positive")
            from context_builder import ContextBuilder, source_chunks
            from preproduction import ask
            authorized = None
            if args.worker_ticket:
                from production_batch import authorize
                authorized = authorize(project, args, chapter)
            elif args.worker_attempt:
                raise ValueError("worker attempt requires a worker ticket")
            if authorized and authorized.get("mode") == "rework":
                from plan_rework import produce
                produce(project, chapter, args, authorized, result)
                return
            builder = ContextBuilder(project, directives=authorized["directives"] if authorized else (),
                                     window_directives=authorized["corrections"] if authorized else ())
            chunks = source_chunks(project.source(chapter)[1], args.chunk_chars, chapter.get("source_title_line"))
            prepared = [builder.prepare(chapter, chunk["start_line"], chunk["end_line"], i, len(chunks))
                        for i, chunk in enumerate(chunks, 1)]
            if authorized:
                from production_batch import verify_prompts
                verify_prompts(project, authorized, prepared)
            directory = project.plan_path(chapter).parent / "prompts" / uuid.uuid4().hex
            for i, (prompt, packet) in enumerate(prepared, 1):
                validate_schema(packet, "context")
                atomic_write(directory / f"chunk-{i:03d}.txt", prompt.encode())
                write_json(directory / f"chunk-{i:03d}.context.json", packet)
            result["artifacts"]["prompts"] = output_artifact(project, directory)
            result["metrics"].update(chunks=len(prepared),
                max_prompt_chars=max(p[1]["metrics"]["prompt_chars"] for p in prepared),
                max_support_chars=max(p[1]["metrics"]["support_chars"] for p in prepared),
                omitted_items=sum(sum(p[1]["omitted"].values()) for p in prepared))
            if args.dry_run:
                result["status"] = "dry_run"
                return
            merged = []
            cache = None
            if args.resume_chunks or authorized:
                cache = checkpoint_dir(project, chapter, args, source_sha, prepared)
                result["artifacts"]["checkpoints"] = output_artifact(project, cache)
                result["metrics"]["reused_chunks"] = 0
            for i, (prompt, packet) in enumerate(prepared, 1):
                saved = cache / f"chunk-{i:03d}.json" if cache else None
                reuse = saved and saved.is_file()
                if reuse:
                    record = read_json(saved)
                    body = record["body"]
                    if (record["prompt_sha256"] != packet["prompt_sha256"] or
                            record["sha256"] != sha256(json.dumps(body, sort_keys=True).encode())):
                        raise ValueError(f"generation checkpoint changed for chunk {i}")
                    from execution_control import Ledger, digest
                    from model_client import route_binding
                    route, model, endpoint = route_binding(args.engine, args.model)
                    Ledger(project).reserve("script", chapter["id"], digest([prompt, route, model, endpoint]),
                                            cached=True, model=f"{route}/{model}")
                    result["metrics"]["reused_chunks"] += 1
                else:
                    body = ask(project, args, prompt, f"{project.id}/{chapter['id']} chunk {i}")
                from macro_bible import verify_contexts
                verify_contexts(project, chapter, prepared)
                partial = normalize_body(project, body, chapter, window=(packet['source']['start_line'],packet['source']['end_line']))
                from performance_design import check_generated_design
                check_generated_design(project, partial)
                from s3_free_benchmark import check_generated
                check_generated(project, (seg for sc in partial["scenes"] for seg in sc["segments"]))
                from render_listening import validate_generated_particles
                validate_generated_particles(project, (seg for sc in partial["scenes"] for seg in sc["segments"]))
                if partial["language"] != project.data["language"]:
                    raise ValueError("model returned the wrong language")
                for index, scene in enumerate(partial["scenes"], 1):
                    scene["id"] = f"sc{index:02d}"
                    scene["source_range"] = {key: packet["source"][key] for key in ("start_line", "end_line")}
                if saved:
                    check(project, chapter, project.envelope(partial, chapter),
                          checkpoint_window=(packet["source"]["start_line"], packet["source"]["end_line"]))
                    if not reuse:
                        write_json(saved, {"prompt_sha256": packet["prompt_sha256"], "body": partial,
                                           "sha256": sha256(json.dumps(partial, sort_keys=True).encode())})
                merged.extend(partial["scenes"])
            from macro_bible import verify_contexts
            verify_contexts(project, chapter, prepared)
            for i, scene in enumerate(merged, 1):
                scene["id"] = f"sc{i:02d}"
            body = normalize_body(project, {"title": chapter["title"], "summary": chapter["title"],
                                            "language": project.data["language"], "scenes": merged}, chapter)
            if authorized:
                # Revalidate the lease and style after external model calls.
                current = authorize(project, args, chapter)
                if current != authorized:
                    raise ValueError("worker dispatch changed during generation")
                body["production"] = authorized["provenance"]
        if sha256(project.source(chapter)[0]) != source_sha:
            raise ValueError("source changed during processing; retry against current source")
        plan = project.envelope(body, chapter)
        check(project, chapter, plan)
        path = project.publish(plan, chapter, force=args.force)
        result["artifacts"].update(plan=output_artifact(project, path),
                                    review=output_artifact(project, path.with_name("review.md")))
        result["metrics"]["plan_sha256"] = sha256(path.read_bytes())
        return

    if args.command in ("revision-current", "revision-rollback"):
        from revision_control import operate as revisions
        revisions(project, chapter, None, None, args, result)
        return
    plan_path = project.plan_path(chapter)
    if args.command in ("quality-template", "listen-review", "quality", "deliver"):
        directory = local_path(project.root, args.run_dir)
        if not directory.is_relative_to(plan_path.parent / "renders"):
            from revision_control import checked, current, version
            reference = current(project, chapter)
            accepted = version(project, chapter, reference) if reference else None
            if not accepted or directory != checked(project, accepted["manifest"]).parent:
                raise ValueError("quality directory is not this chapter's current accepted render")
            plan_path = checked(project, accepted["plan"])
    plan_bytes = plan_path.read_bytes()
    plan = json.loads(plan_bytes)
    check(project, chapter, plan)
    plan_sha = sha256(plan_bytes)
    result["metrics"]["plan_sha256"] = plan_sha
    result["artifacts"]["plan"] = output_artifact(project, plan_path)
    if args.command in ("render","quality-template","listen-review","quality","deliver","revision-template","revision-accept"):
        from processed_casting import guard_future_use
        guard_future_use(project,plan)
    if args.command in ("revision-accept", "deliver"):
        from director_gate import verify_run
        run = read_json(local_path(project.root, args.run_dir) / "run.json")
        verify_run(project, chapter, plan, plan_sha, run)
    if args.command.startswith("revision-"):
        from revision_control import operate as revisions
        revisions(project, chapter, plan, plan_sha, args, result)
        return
    if args.command == "patch-plan":
        from plan_rework import patch_command
        patch_command(project, chapter, plan, plan_sha, args, result)
        return
    if args.command == "voice-check":
        result["metrics"].update(speakers=sorted(plan["voices"]), checked=len(plan["voices"]),
                                  storage="indexed" if "voice_catalog" in project.data else "inline")
        return
    if args.command in ("quality-template", "listen-review", "quality", "deliver"):
        from production_quality import operate as quality
        quality(project, chapter, plan, plan_sha, args, result)
        return
    if args.command == "validate":
        from performance_design import checklist
        if tasks := checklist(plan):
            result["metrics"]["performance_checklist"] = tasks
        result["metrics"].update(scenes=len(plan["scenes"]),
                                  segments=sum(len(s["segments"]) for s in plan["scenes"]))
        return
    if args.command == "review":
        review = read_json(local_path(project.root, args.input))
        validate_schema(review, "review")
        for key, expected in (("project_id", project.id), ("chapter_id", chapter["id"]), ("plan_sha256", plan_sha)):
            if review[key] != expected:
                raise ValueError(f"review {key} does not match current plan")
        import re
        counts = {s["id"]: len(s["segments"]) for s in plan["scenes"]}
        for issue in review["issues"]:
            scene, lo, hi = re.fullmatch(r"(sc[0-9]+)#([0-9]+)(?:-([0-9]+))?", issue["at"]).groups()
            if not 1 <= int(lo) <= int(hi or lo) <= counts.get(scene, 0):
                raise ValueError(f"review points to missing plan segments: {issue['at']}")
        if review["decision"] == "approved" and any(i["status"] == "open" for i in review["issues"]):
            raise ValueError("approved review cannot contain open issues")
        path = plan_path.parent / "reviews" / f"{uuid.uuid4().hex}.json"
        write_json(path, review)
        if args.director:
            from director_gate import record
            decision = record(project, chapter, plan, plan_sha, path, args.note)
            result["artifacts"]["director_review"] = output_artifact(project, decision)
        result["artifacts"]["review"] = output_artifact(project, path)
        result["metrics"].update(decision=review["decision"], issues=len(review["issues"]))
        return
    if args.command == "render":
        import fish_audiobook as fish
        from revision_control import baseline_for_render, checked
        baseline_reference, accepted = baseline_for_render(project, chapter, args.baseline_version)
        render = project.data.get("render", {})
        config = local_path(project.root, render["config"]) if render.get("config") else None
        cfg, _ = fish.load_config(config)
        # Same normalized speaker runs as the renderer, no voice-library lookup.
        normalized = fish.load_plan(plan_path, strict=cfg["compile"].get("profile") == fish.DEFAULT_MODEL)
        runs = fish.plan_runs(normalized, cfg["compile"])
        from audition_control import selected_takes
        promoted_selections = selected_takes(project, chapter, plan_sha, [run["id"] for run in runs])
        effective_select = ",".join([*promoted_selections, *([args.select] if args.select else [])]) or None
        if promoted_selections:
            result["metrics"]["audition_selections"] = promoted_selections
        cache_root = project.output / ".run-cache"
        model = render.get("model", fish.DEFAULT_MODEL)
        result["metrics"].update(runs=len(runs), model=model)
        from types import SimpleNamespace

        from render_revision import prepare
        preflight = SimpleNamespace(plan=str(plan_path), config=str(config) if config else None,
            input=str(local_path(project.root, chapter["source"])), out_root=str(plan_path.parent / "renders"),
            cache_dir=str(cache_root), model=model, strict_voices=True, expected_plan_sha256=plan_sha,
            redo=args.redo, select=effective_select, scope=args.scope, global_remix=args.global_remix,
            baseline_manifest=str(checked(project, accepted["manifest"])) if accepted else None)
        if args.legacy_manifest:
            preflight.legacy_manifest = str(local_path(project.root, args.legacy_manifest))
        _path, _raw, _plan, _cfg, _voices, _runs, _cache, _old, _old_path, impact, _warnings = prepare(preflight)
        from render_revision import request_list
        requests = plan_path.parent / "previews" / (uuid.uuid4().hex + ".json")
        request_document = request_list(_runs, _cfg, model, _plan, impact, plan_sha256=plan_sha)
        preview_only = getattr(args, "read_only_preview", False)
        if not preview_only:
            write_json(requests, request_document)
            result["artifacts"]["requests"] = output_artifact(project, requests)
        if not preview_only and "delivery_trace" in request_document:
            from delivery_trace import review_markdown

            trace = requests.with_suffix(".delivery-trace.md")
            atomic_write(trace, review_markdown(request_document, plan_sha).encode())
            result["artifacts"]["delivery_trace_review"] = output_artifact(project, trace)
        # Diagnostic only: imported/manual/archived plans retain their
        # explicit editorial authority. This cannot alter compiled requests,
        # the provider reservation, or a previously approved plan.
        from render_listening import alignment
        if (listening := alignment(project, plan, _cfg, model)) is not None:
            result["metrics"]["listening_alignment"] = listening
        from performance_design import checklist
        if tasks := checklist(plan):
            result["metrics"]["performance_checklist"] = tasks
        result["metrics"].update(impact=impact, baseline=baseline_reference,
                                  cached=len(runs) - len(impact["synthesize_runs"]),
                                  to_synthesize=len(impact["synthesize_runs"]))
        from director_gate import approval
        from execution_control import digest
        try:
            evidence = approval(project, chapter, plan, plan_sha)
            result["metrics"]["director_approval"] = evidence
        except (ValueError, OSError) as exc:
            if not args.dry_run or getattr(args, "batch_preflight", None):
                raise
            result["metrics"]["director_blocker"] = str(exc)
        if getattr(args, "batch_preflight", None):
            args.batch_preflight(result, _runs)
        if args.dry_run:
            result["status"] = "dry_run"
            return
        if args.approved_sha256 != plan_sha:
            raise ValueError("render requires --approved-sha256 matching the reviewed plan")
        preflight.director_sha256 = digest(evidence)
        preflight.expected_requests = str(requests)
        command = [sys.executable, str(HERE / "fish_audiobook.py"), "render", "--plan", str(plan_path),
                   "--input", preflight.input, "--out-root", preflight.out_root,
                   "--cache-dir", str(cache_root), "--model", model,
                   "--strict-voices", "--expected-plan-sha256", plan_sha,
                   "--project", str(project.path), "--director-sha256", preflight.director_sha256]
        if config:
            command += ["--config", str(config)]
        if args.redo:
            command += ["--redo", args.redo]
        command += ["--expected-requests", preflight.expected_requests]
        if effective_select:
            command += ["--select", effective_select]
        if accepted:
            command += ["--baseline-manifest", str(checked(project, accepted["manifest"]))]
        if args.scope:
            command += ["--scope", args.scope]
        if args.global_remix:
            command += ["--global-remix"]
        if args.legacy_manifest:
            command += ["--legacy-manifest", preflight.legacy_manifest]
        env = dict(os.environ)
        env.pop("FISH_VOICE_OVERRIDES", None)
        # Take numbering and selection share a project cache. Serialize Fish
        # renders across chapters as well as publication within each chapter.
        import fcntl
        with (project.output / ".locks" / "render.lock").open("a") as lock:
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                raise ValueError("another chapter is rendering; retry after it finishes")
            from execution_control import CURRENT_BATCH, Ledger
            from render_budget import check_assignment, render_binding
            if approval(project, chapter, plan, plan_sha) != evidence:
                raise ValueError("director approval changed during preflight")
            ledger = Ledger(project)
            with ledger.db() as db:
                check_assignment(db, chapter["id"], plan_sha, CURRENT_BATCH.get())
            count = result["metrics"]["to_synthesize"]
            task = digest([plan_sha, args.redo, effective_select, getattr(args, "execution_round", None)])
            binding = render_binding(project, preflight, plan_sha, request_document, impact, _cfg, _old)
            event = ledger.reserve("render", chapter["id"], task, model=model,
                                   amount=count or len(_runs), budget=count or None,
                                   input_size=sum(len(r["compiled"]) for r in _runs),
                                   purpose=args.redo or "approved plan", cached=not count,
                                   dispatch_binding=binding)
            proc = None
            try:
                if count:
                    command += ["--render-reservation", str(event)]
                    if result["metrics"]["cached"]:
                        ledger.reserve("render", chapter["id"], task, amount=result["metrics"]["cached"], cached=True)
                proc = child(command, env)
            finally:
                if count and not ledger.release_unsent(event, "Fish renderer exited before dispatch"):
                    ledger.finish(event, status="unknown" if proc is None or proc.returncode else "ok")
        if proc.returncode == fish.RENDER_PAUSED:
            reason = next((line.removeprefix("PAUSED=") for line in proc.stdout.splitlines()
                           if line.startswith("PAUSED=")), "Fish render dispatch paused")
            raise Paused(reason)
        result["metrics"]["exit_code"] = proc.returncode
        for line in proc.stdout.splitlines():
            if line.startswith("OUTPUT_DIR="):
                out = Path(line.partition("=")[2])
                result["artifacts"].update(run_dir=output_artifact(project, out),
                                            manifest=output_artifact(project, out / "manifest.json"))
                manifest = read_json(out / "manifest.json")
                result["artifacts"]["audio"] = output_artifact(project, manifest["final_output"])
                run = {
                    "schema_version": "1.0", "project_id": project.id, "chapter_id": chapter["id"],
                    "plan_sha256": plan_sha, "source_sha256": plan["source"]["sha256"],
                    "status": "partial" if proc.returncode else "ok", "provider": "fish", "model": model,
                    "config": manifest["config"], "audio": result["artifacts"]["audio"],
                    "duration": manifest["final_duration"], "lufs": manifest["final_lufs"],
                    "runs": [{k: r.get(k) for k in ("id", "scene", "speaker", "status", "segments", "take",
                                                    "start", "duration", "output", "key", "raw_asset", "raw_sha256",
                                                    "output_sha256", "rework_status", "boundary_before",
                                                    "applied_boundary_before") if k in r}
                             for r in manifest["scenes"]],
                }
                if manifest.get("manifest_version") == 3:
                    run.update(render_manifest_sha256=sha256((out / "manifest.json").read_bytes()),
                               rework_status=manifest["rework_status"], failures=manifest["failures"],
                               impact=manifest["impact"], baseline_version=baseline_reference)
                if evidence:
                    run["director_approval"] = evidence
                if "workflow" in plan:
                    run["workflow"] = plan["workflow"]
                validate_schema(run, "run")
                write_json(out / "run.json", run)
                result["artifacts"]["run"] = output_artifact(project, out / "run.json")
        if proc.returncode:
            result["status"] = "partial" if proc.returncode == 3 else "error"
            result["errors"].append("render failed; inspect stderr and run manifest")
        elif "audio" not in result["artifacts"]:
            raise ValueError("renderer returned no output artifact")
        return
    if args.command == "qc":
        out = local_path(project.root, args.run_dir)
        if not out.is_relative_to(plan_path.parent / "renders"):
            raise ValueError("QC run directory must belong to this chapter's renders")
        manifest = read_json(out / "manifest.json")
        if manifest.get("plan_sha256") != plan_sha:
            raise ValueError("QC manifest does not match current plan SHA")
        command = [sys.executable, str(HERE / "qc_voice.py"), str(out), "--cache-dir",
                   str(project.output / ".run-cache")]
        if args.takes:
            command.append("--takes")
        proc = child(command)
        if proc.returncode:
            raise ValueError("QC failed; install requirements-qc.txt and inspect stderr")
        result["artifacts"].update(qc=output_artifact(project, out / "qc.json"),
                                    review=output_artifact(project, out / "qc.md"))
        result["metrics"]["flagged"] = read_json(out / "qc.json")["flagged"]


def acquire_lock(handle, mode, args, result, scope):
    import fcntl
    staged = getattr(args, "stage", None) in ("source", "order", "review", "accept")
    delays = (0.05, 0.1, 0.2) if staged else ()
    for attempt in range(len(delays) + 1):
        try:
            fcntl.flock(handle, mode | fcntl.LOCK_NB)
            return
        except BlockingIOError:
            if attempt == len(delays):
                if not staged:
                    raise
                result["metrics"].update(lock_scope=scope, lock_attempts=attempt+1,
                                         retryable=True, resume_stage=args.stage)
                raise Paused("lock_busy: retry the same stage with unchanged input") from None
            time.sleep(delays[attempt])


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    new = sub.add_parser("init", help="create a standalone book project")
    new.add_argument("directory")
    new.add_argument("--id", required=True)
    new.add_argument("--title", required=True)
    new.add_argument("--language", default="zh")
    book = sub.add_parser("init-book", help="create a book project under books/<id> at the repository root")
    book.add_argument("--id", required=True)
    book.add_argument("--title", required=True)
    book.add_argument("--language", default="zh")
    book.add_argument("--root", help="override the repository root that contains books/ (default: checkout root)")
    for action in ("batch-amend", "batch-cancel", "batch-migrate"):
        cmd = sub.add_parser(action, help="preview a budget decision, then confirm its SHA")
        cmd.add_argument("--project", required=True, type=Path)
        cmd.add_argument("--batch-id", required=True)
        cmd.add_argument("--operation-id", required=True)
        cmd.add_argument("--approver", required=True)
        cmd.add_argument("--reason", required=True)
        cmd.add_argument("--approved-change-sha256")
        if action == "batch-amend":
            for field in ("calls", "microusd", "syntheses", "gemini-seconds"):
                cmd.add_argument("--add-" + field, type=int, default=0)
        if action == "batch-migrate":
            cmd.add_argument("--to", help="target auto-produce or director preview SHA, omit for script route")
    sub.add_parser("cost-report").add_argument("--project", required=True, type=Path)
    sub.add_parser("listening-baseline", help="verify the archived human listening evidence offline")
    compare = sub.add_parser("chapter-comparison", help="blind local review of two completed renders")
    compare.add_argument("--project", required=True, type=Path)
    compare.add_argument("--chapter", required=True)
    compare.add_argument("--input", required=True)
    mode = compare.add_mutually_exclusive_group()
    mode.add_argument("--asr-command", help="JSON argv for trusted local ASR")
    mode.add_argument("--dry-run", action="store_true")
    mode.add_argument("--review")
    library = sub.add_parser("control-library", help="inspect or explicitly approve control evidence")
    library.add_argument("--project", required=True, type=Path)
    library.add_argument("--speaker", default="narrator")
    library.add_argument("--action", choices=("inspect", "migrate", "import", "export", "disable", "release"), default="inspect")
    for flag in ("input", "approved-sha256", "reviewer", "note", "control"):
        library.add_argument("--" + flag)
    bench = sub.add_parser("tts-benchmark", help="preview, render or blind-score repeated S3 pairs")
    bench.add_argument("--project", required=True, type=Path)
    bench.add_argument("--speaker", default="narrator")
    bench.add_argument("--controls", help="comma-separated control names, default all")
    bench.add_argument("--dialogue-particles", action="store_true",
                       help="compare Chinese dialogue variants without delivery tags")
    bench.add_argument("--dialogue-factorial", action="store_true",
                       help="compare Chinese dialogue edits and verified cues in two takes of four versions")
    bench.add_argument("--withhold", help="with --review, exclude these cues from writer use despite winning")
    bench.add_argument("--repeats", type=int, default=2)
    bench.add_argument("--max-requests", type=int, default=0)
    mode = bench.add_mutually_exclusive_group()
    mode.add_argument("--approved-sha256")
    mode.add_argument("--listen-only", action="store_true", help="rebuild the factorial page from cached audio")
    mode.add_argument("--measure", action="store_true", help="measure complete cached trials locally")
    mode.add_argument("--review", help="completed blind comparison sheet")
    mode.add_argument("--dry-run", action="store_true")
    catalog = sub.add_parser("casting-catalog", help="query Fish public voices for the book language")
    catalog.add_argument("--project", required=True, type=Path)
    catalog.add_argument("--query", help="optional public voice title, description or tag")
    catalog.add_argument("--limit", type=int, default=30)
    auto_cast = sub.add_parser("casting-auto", help="preview/run evidence-bound autonomous production casting")
    auto_cast.add_argument("--project", required=True, type=Path)
    auto_cast.add_argument("--input", required=True, help="provider-backed catalog relative to project")
    auto_cast.add_argument("--review-engine", choices=("gemini",), default="gemini", help="native audio adapter (Gemini implemented)")
    auto_cast.add_argument("--model", required=True, help="explicit audio-capable model for the chosen engine")
    auto_cast.add_argument("--max-candidates", type=int, default=6)
    auto_cast.add_argument("--max-requests", type=int, default=0)
    auto_cast.add_argument("--max-audio-seconds", type=int, default=0)
    auto_cast.add_argument("--max-model-calls", type=int, default=0)
    auto_cast.add_argument("--max-provider-microusd", type=int, default=0)
    auto_cast.add_argument("--approved-sha256", help="bind execution to this exact casting plan and budget")
    reuse = sub.add_parser('casting-reuse',help='offline admission of explicitly verified external audition evidence')
    reuse.add_argument('--project',required=True,type=Path)
    reuse.add_argument('--plan',required=True,help='current native casting preview relative to project')
    reuse.add_argument('--input',required=True,help='private external evidence packet relative to project')
    reuse.add_argument('--verifier',required=True,help='authorized operator who actually verified original provenance')
    reuse.add_argument('--authorized-reviewer',action='append',default=[],help='explicitly authorized independent hearing identity; repeatable')
    reuse.add_argument('--authorized-owner',action='append',default=[],help='genuine human decision authority verified by a distinct operator; repeatable')
    reuse.add_argument('--approved-sha256',help='exact inspected admission SHA, not plan SHA')
    reuse.add_argument('--attest-verified',action='store_true',help='attest genuine originals, independent hearing and accurate provenance')
    for name in ("casting-plan", "casting-audition", "casting-score", "casting-select"):
        cmd = sub.add_parser(name)
        cmd.add_argument("--project", required=True, type=Path)
        if name == "casting-plan":
            cmd.add_argument("--input", required=True, help="candidate catalog relative to project")
            cmd.add_argument("--from-chapter")
            cmd.add_argument("--to-chapter")
            cmd.add_argument("--max-candidates", type=int, default=3)
        elif name == "casting-audition":
            cmd.add_argument("--plan", required=True)
            cmd.add_argument("--execute", action="store_true")
            cmd.add_argument("--max-requests", type=int, default=12)
        else:
            cmd.add_argument("--auditions", required=True)
            if name == "casting-score":
                choice = cmd.add_mutually_exclusive_group()
                choice.add_argument("--input", help="completed blind score sheet")
                choice.add_argument("--astra", action="store_true", help="enable paid audio scoring")
                cmd.add_argument("--max-audio-seconds", type=float, default=60)
            else:
                cmd.add_argument("--scores", required=True)
    from chapter_flow import options
    options(sub.add_parser("run-chapter", help="inspect, prepare or resume an approved chapter batch"))
    for name in ("machine-qc", "auto-produce"):
        cmd = sub.add_parser(name)
        cmd.add_argument("--project", required=True, type=Path)
        cmd.add_argument("--asr-command", help="JSON argv for a trusted local ASR command")
        cmd.add_argument("--gemini-seconds", type=int, default=0, help="opt-in audio input budget, default off")
        if name == "machine-qc":
            cmd.add_argument("--dots-review", help="opt in to scene listening with exact mix SHA and seconds (JSON)")
            cmd.add_argument("--codex-review", help="record text-only dispositions for this run, without reassessment")
            cmd.add_argument("--full-review-audio-sha256", help="explicitly authorize full review of this exact mix")
            cmd.add_argument("--chapter", required=True)
            cmd.add_argument("--run-dir", required=True)
        else:
            cmd.add_argument("--listening-seconds", type=int)
            cmd.add_argument("--chapter", dest="members", action="append", required=True,
                             help="repeat for each chapter with a reviewed plan")
            cmd.add_argument("--max-model-calls", type=int, default=20)
            cmd.add_argument("--max-provider-microusd", type=int, default=0)
            cmd.add_argument("--max-syntheses", type=int, default=0, help="total new run takes including repairs")
            cmd.add_argument("--extra-take-percent", type=int, choices=range(16), default=0,
                             help="opt in to extra critical takes, 0 to 15 percent of run count")
            cmd.add_argument("--observe-extra-takes", action="store_true",
                             help="use remaining batch Gemini seconds on blind alternate intent windows")
            cmd.add_argument("--extra-take-decisions", help="local review decisions for anonymous takes")
            cmd.add_argument("--max-redos", type=int, default=1, help="extra localized renders per chapter")
            cmd.add_argument("--successor-of", help="previous batch ID for a replacement preview")
            cmd.add_argument("--approved-batch-sha256", help="execute/resume this exact preview, otherwise dry run")
    for name in ("inspect", "index-voices", "import-plan", "generate", "validate", "render", "qc", "review", "voice-check",
                 "quality-template", "listen-review", "quality", "deliver", "patch-plan",
                 "revision-template", "revision-accept", "revision-current", "revision-rollback",
                 "audition-candidates", "audition-compare", "audition-promote"):
        cmd = sub.add_parser(name)
        cmd.add_argument("--project", required=True, type=Path)
        if name not in ("inspect", "index-voices"):
            cmd.add_argument("--chapter", required=True)
        if name in ("generate", "render"):
            cmd.add_argument("--dry-run", action="store_true")
        if name in ("generate", "import-plan"):
            cmd.add_argument("--force", action="store_true")
        if name == "import-plan":
            cmd.add_argument("--input", help="relative plan path, otherwise chapter.legacy_plan")
        if name == "review":
            cmd.add_argument("--director", action="store_true", help="record a standalone director decision")
            cmd.add_argument("--note", default="", help="reason for director decision")
            cmd.add_argument("--input", required=True, help="relative review JSON path")
        if name == "generate":
            cmd.add_argument("--engine", default="auto", help="assigned text provider, default auto")
            cmd.add_argument("--model")
            cmd.add_argument("--timeout", type=int, default=900)
            cmd.add_argument("--chunk-chars", type=int, default=4000)
            cmd.add_argument("--resume-chunks", action="store_true", help="save and reuse validated chunks for identical prompts")
            cmd.add_argument("--worker-ticket", help="private immutable batch worker ticket")
            cmd.add_argument("--worker-attempt", help="active disposable worker lease")
        if name == "render":
            cmd.add_argument("--approved-sha256")
            cmd.add_argument("--redo")
            cmd.add_argument("--select")
            cmd.add_argument("--baseline-version", help="must match current accepted version; defaults to current")
            cmd.add_argument("--scope", help="allowed scene/run IDs for baseline edits or re-recording")
            cmd.add_argument("--global-remix", action="store_true")
            cmd.add_argument("--legacy-manifest", help="initial import of occurrence choices from manifest v2; requires global remix")
        if name == "patch-plan":
            cmd.add_argument("--input", required=True)
            cmd.add_argument("--apply", action="store_true", help="publish exact-scope patch; default is preview")
        if name in ("revision-template", "revision-accept"):
            cmd.add_argument("--run-dir", required=True)
        if name == "revision-accept":
            cmd.add_argument("--input", required=True)
        if name == "revision-rollback":
            cmd.add_argument("--version", required=True)
            cmd.add_argument("--note", required=True)
        if name == "audition-candidates":
            cmd.add_argument("--target-run", required=True)
            cmd.add_argument("--candidate-run-dir", required=True, action="append")
            cmd.add_argument("--candidate-id", action="append")
        if name == "audition-compare":
            cmd.add_argument("--candidate-set", required=True)
            cmd.add_argument("--target-run", required=True)
            cmd.add_argument("--left", required=True)
            cmd.add_argument("--right", required=True)
            cmd.add_argument("--left-start", type=float, required=True)
            cmd.add_argument("--left-end", type=float, required=True)
            cmd.add_argument("--right-start", type=float, required=True)
            cmd.add_argument("--right-end", type=float, required=True)
            cmd.add_argument("--acting-goal", required=True)
            cmd.add_argument("--reviewer", required=True)
            cmd.add_argument("--chosen", required=True)
        if name == "audition-promote":
            cmd.add_argument("--decision", required=True)
            cmd.add_argument("--target-run", required=True)
        if name == "qc":
            cmd.add_argument("--run-dir", required=True, help="relative run directory returned by render")
            cmd.add_argument("--takes", action="store_true")
        if name in ("quality-template", "listen-review", "quality", "deliver"):
            cmd.add_argument("--run-dir", required=True, help="chapter render directory containing run.json")
        if name in ("listen-review", "quality", "deliver"):
            cmd.add_argument("--input", required=True, help="audio-bound listening review JSON")
    for name in ("context", "lookup"):
        cmd = sub.add_parser(name)
        cmd.add_argument("--project", required=True, type=Path)
        cmd.add_argument("--chapter", required=True)
        cmd.add_argument("--start-line", required=True, type=int)
        cmd.add_argument("--end-line", required=True, type=int)
    for name in ("pilot-select", "pilot-build", "pilot-approve", "batch-create", "batch-run", "batch-review"):
        cmd = sub.add_parser(name)
        cmd.add_argument("--project", required=True, type=Path)
        if name in ("pilot-select", "batch-create"):
            cmd.add_argument("--from-chapter", required=True)
            cmd.add_argument("--to-chapter", required=True)
        if name == "pilot-select":
            cmd.add_argument("--count", type=int, default=4)
            cmd.add_argument("--sample-chars", type=int, default=1600)
        if name in ("pilot-build", "pilot-approve"):
            cmd.add_argument("--selection", required=True)
        if name == "pilot-build":
            cmd.add_argument("--sample", required=True)
            cmd.add_argument("--style", required=True, help="JSON with id and direction")
            cmd.add_argument("--input", help="external excerpt plan body instead of calling a model")
        if name in ("pilot-approve", "batch-review"):
            cmd.add_argument("--input", required=True)
        if name in ("pilot-build", "batch-run"):
            cmd.add_argument("--dry-run", action="store_true")
            cmd.add_argument("--engine", default="auto", help="assigned text provider, default auto")
            cmd.add_argument("--model")
            cmd.add_argument("--timeout", type=int, default=900)
        if name == "batch-create":
            cmd.add_argument("--max-model-calls", type=int, default=20)
            cmd.add_argument("--max-provider-microusd", type=int, default=0)
            cmd.add_argument("--style-approval", required=True)
            cmd.add_argument("--chapters-per-worker", type=int, default=2)
            cmd.add_argument("--parallel", type=int, default=1)
            cmd.add_argument("--worker-input-chars", type=int, default=24000)
            cmd.add_argument("--supervisor-chars", type=int, default=8000)
            cmd.add_argument("--chunk-chars", type=int, default=4000)
        if name in ("batch-run", "batch-review"):
            cmd.add_argument("--batch", required=True)
        if name == "batch-run":
            cmd.add_argument("--retry", action="store_true", help="fresh workers for failed/interrupted/rejected jobs")
    split = sub.add_parser("split-source", help="preview or losslessly split a complete UTF-8 text into chapters without inventing volumes")
    split.add_argument("--project", required=True, type=Path)
    split.add_argument("--input", required=True)
    split.add_argument("--destination", default="sources/chapters")
    split.add_argument("--volume-pattern", help="anchored volume heading regex, use (?!) to disable")
    split.add_argument("--source-overrides", help="JSON with original sha256 and 1-based line classifications")
    split.add_argument("--chapter-pattern", help="anchored heading regex; optional named number group enables sequence checks")
    split.add_argument("--apply", action="store_true")
    split.add_argument("--allow-number-gaps", action="store_true")
    workflow = sub.add_parser("set-workflow", help="select bounded technical test or production workflow")
    workflow.add_argument("--project", required=True, type=Path)
    workflow.add_argument("--mode", choices=("test", "production"), required=True)
    workflow.add_argument("--from-chapter")
    workflow.add_argument("--to-chapter")
    workflow.add_argument("--input", help="test-only casting with automatic recommendation provenance")
    for name in ("index-sources", "analyze", "summarize-volume", "summarize-range", "build-bible", "outline-review", "approve-bible"):
        cmd = sub.add_parser(name)
        cmd.add_argument("--project", required=True, type=Path)
        if name == "index-sources":
            cmd.add_argument("--source-dir", required=True)
        if name == "analyze":
            cmd.add_argument("--stage", choices=("source", "order", "review", "accept"),
                             help="V5.1 staged analysis. Use source --dry-run to export an independent prompt")
            cmd.add_argument("--chapter", help="required unless reporting impact for the entire book")
        if name == "summarize-volume":
            cmd.add_argument("--volume", required=True)
        if name == "summarize-range":
            cmd.add_argument("--from-chapter", required=True)
            cmd.add_argument("--to-chapter", required=True)
            cmd.add_argument("--range-id", required=True)
        if name in ("summarize-volume", "summarize-range"):
            cmd.add_argument("--batch-size", type=int, default=8)
        if name in ("analyze", "summarize-volume", "summarize-range"):
            choice = cmd.add_mutually_exclusive_group()
            choice.add_argument("--input", help="import an external Analysis v1 instead of calling a model")
            choice.add_argument("--dry-run", action="store_true")
            if name == "analyze":
                choice.add_argument("--memory-impact", action="store_true", help="report projected changes without model calls")
                choice.add_argument("--accept-stale-memory", action="store_true", help="retain one analyzed chapter with a review receipt")
                cmd.add_argument("--memory-reviewer")
                cmd.add_argument("--memory-decision-sha256")
        if name == "build-bible":
            cmd.add_argument("--macro-input", help="reviewed macro/1 whole-book Bible input; requires preproduction.basis=macro")
            cmd.add_argument("--retry-director-node", help="retry only the named uncached node after reviewing its receipt")
            cmd.add_argument("--successor-of", help="previous batch ID for a replacement preview")
            cmd.add_argument("--payoff-limit", type=int, default=40, help="maximum separately reviewed payoff scenes")
            cmd.add_argument("--director-calls", type=int, help="preview a bounded director synthesis contract")
            cmd.add_argument("--max-provider-microusd", type=int, default=0)
            cmd.add_argument("--approved-director-sha256")
            cmd.add_argument("--approver")
            cmd.add_argument("--event-chain", action="store_true",
                             help="recommended: build evidence-bound semantic event chain with --director-model")
            cmd.add_argument("--event-feedback", default="",
                             help="bounded review feedback to revise event packet prompts in a new budget contract")
            cmd.add_argument("--director-model", action="store_true",
                             help="request an evidence-bound interpretation on the analysis route")
            cmd.add_argument("--reuse-volume-analyses", action="store_true",
                             help="use verified volume analyses as completed chapter reductions with --director-model")
            cmd.add_argument("--dry-run", action="store_true", help="preview the director model prompts")
        if name in ("analyze", "summarize-volume", "summarize-range", "build-bible"):
            cmd.add_argument("--engine", default="auto", help="assigned text provider, default auto")
            cmd.add_argument("--model")
            cmd.add_argument("--timeout", type=int, default=900)
        if name == "analyze":
            cmd.add_argument("--chunk-chars", type=int, default=8000)
        if name == "outline-review":
            cmd.add_argument("--input", required=True, help="completed director review relative to the project")
        elif name == "approve-bible":
            cmd.add_argument("--input", required=True, help="human-reviewed Casting v1 JSON")
        else:
            cmd.add_argument("--force", action="store_true")
    joint = sub.add_parser('writer',help='default-off native joint/2 writer, review and materialization; no provider calls')
    joint.add_argument('--project',required=True,type=Path)
    joint.add_argument('--chapter',required=True)
    joint.add_argument('--action',required=True,choices=('prepare','task','submit','review-task','review','materialize','rebase','status'))
    for field in ('packet','candidate','task','input','previous-review','targets','performers','author','ledger-task'):
        joint.add_argument('--'+field)
    joint.add_argument('--attest-manual',action='store_true',help='authentic manual response provenance, never fabricated model receipt')
    joint.add_argument('--force',action='store_true')
    args = parser.parse_args(argv)
    result = {"schema_version": "1.0", "operation": args.command, "status": "ok", "project_id": None,
              "chapter_id": getattr(args, "chapter", None), "artifacts": {}, "metrics": {}, "errors": []}
    project = None
    inspect_flow = args.command == "run-chapter" and args.action == "status"
    try:
        if inspect_flow:
            project = Project(args.project)
            operate(args, project, None, result)
        elif args.command == "listening-baseline":
            from listening_baseline import report
            result["metrics"].update(requests=0, baseline=report())
        elif args.command in ("init", "init-book"):
            config = init(args) if args.command == "init" else init_book(args)
            project = Project(config)
            result["artifacts"]["project"] = str(config)
        else:
            project = Project(args.project)
            chapter = project.chapter(args.chapter) if getattr(args, "chapter", None) is not None else None
            # Preparation mutates the global snapshot exclusively; production
            # shares that snapshot and locks only its own chapter. This allows
            # independent disposable workers to produce different chapters.
            import fcntl
            project.output.joinpath(".locks").mkdir(parents=True, exist_ok=True)
            with ExitStack() as stack:
                lock = stack.enter_context((project.output / ".locks" / "project.lock").open("a"))
                try:
                    mode = fcntl.LOCK_SH if chapter or args.command == "batch-run" else fcntl.LOCK_EX
                    if getattr(args, "stage", None) == "accept":
                        mode = fcntl.LOCK_EX
                    # Cancellation uses only the ledger write lock so an active coordinator
                    # cannot prevent the operator from freezing subsequent dispatches.
                    if args.command != "batch-cancel" and not (args.command == "run-chapter" and args.action == "cancel"):
                        acquire_lock(lock, mode, args, result, "project")
                    if chapter:
                        chapter_lock = stack.enter_context((project.output / ".locks" / f"{args.chapter}.lock").open("a"))
                        acquire_lock(chapter_lock, fcntl.LOCK_EX, args, result, "chapter")
                except BlockingIOError:
                    raise ValueError("chapter is already being processed")
                project = Project(args.project)
                chapter = project.chapter(args.chapter) if getattr(args, "chapter", None) is not None else None
                operate(args, project, chapter, result)
        if project:
            result["project_id"] = project.id
    except Paused as exc:
        result["status"] = "partial"
        result["metrics"]["paused"] = True
        result["metrics"]["quota_pause"] = str(exc).startswith("quota_")
        result["metrics"]["pause_reason"] = str(exc).split(":")[0]
        result["errors"].append(str(exc))
    except Exception as exc:  # noqa: BLE001 -- CLI boundary always returns a structured error.
        result["status"] = "error"
        result["errors"].append(str(exc))
    if project and inspect_flow:
        result["project_id"] = project.id
    if project and not inspect_flow:
        result["project_id"] = project.id
        receipt = project.output / "results" / f"{args.command}-{uuid.uuid4().hex}.json"
        result["artifacts"]["result"] = output_artifact(project, receipt)
        try:
            write_json(receipt, result)
        except OSError as exc:
            result["status"] = "error"
            result["errors"].append(f"cannot persist result: {exc}")
    print(json.dumps(result, ensure_ascii=False, allow_nan=False))
    return 0 if result["status"] in ("ok", "dry_run") else (3 if result["status"] == "partial" else 1)


if __name__ == "__main__":
    sys.exit(main())
