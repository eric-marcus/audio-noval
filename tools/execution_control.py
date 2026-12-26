"""Durable, project-scoped admission and attribution for pipeline work."""
import json
import math
import os
import sqlite3
import time
from contextlib import contextmanager
from pathlib import Path

from gemini_audio import MODEL as GEMINI_MODEL
from pipeline_contract import atomic_write, read_json, sha256

POLICY = {"version": 2, "chapter_fraction": .125, "chapter_seconds": 120,
          "relisten_seconds": 60, "spot_seconds": 15, "candidates": 3,
          "repairs_per_issue": 2, "model_calls_per_scope": 20,
          "manager_seconds": 0, "extra_credits": 0}
ROUTES = {
    "objective": (0, "qc", "ffmpeg"), "asr": (1, "qc", "local-asr"),
    "render": (0, "renderer", "s3-pro-free"), "repair": (0, "renderer", "s3-pro-free"),
    "audition": (0, "casting", "s3-pro-free"), "worker": (0, "scheduler", "python"),
    "analysis": (2, "analyst", None), "script": (2, "writer", None), "patch": (2, "writer", None),
    "art": (3, "artistic-reviewer", GEMINI_MODEL),
    "relisten": (3, "artistic-reviewer", GEMINI_MODEL),
    "full": (3, "artistic-reviewer", GEMINI_MODEL),
    "blind": (3, "casting-reviewer", "gpt-6.3-astra")}
AUDIO = {"art", "relisten", "full", "blind"}


class Paused(ValueError):
    """No new work was admitted. Existing reservations survive restart."""


def digest(value):
    return sha256(json.dumps(value, sort_keys=True, allow_nan=False).encode())


def quota():
    """Trust only a fresh reading from the operator-configured meter."""
    path = os.environ.get("AUDIOBOOK_QUOTA_FILE")
    if not path:
        return {"state": "unknown", "remaining_percent": None, "extra_credits": 0}
    try:
        data = read_json(Path(path))
        percent, stamp = data["remaining_percent"], data["observed_at"]
        if (type(percent) in (int, float) and 0 <= percent <= 100 and
                type(stamp) in (int, float) and 0 <= time.time() - stamp <= 300 and
                data["included_only"] is True):
            return {"state": "low" if percent <= 20 else "ready",
                    "remaining_percent": percent, "extra_credits": 0}
    except (OSError, ValueError, KeyError, TypeError):
        pass
    return {"state": "unverified", "remaining_percent": None, "extra_credits": 0}


def check_quota():
    state = quota()["state"]
    if state in ("low", "unverified") or (state == "unknown" and
            os.environ.get("AUDIOBOOK_REQUIRE_QUOTA_METER") == "1"):
        raise Paused("quota_" + state + ": refresh the trusted included-quota reading")


def call_ceiling():
    limit = POLICY["model_calls_per_scope"]
    return max(0, min(limit, int(os.getenv("AUDIOBOOK_MAX_MODEL_CALLS", limit))))


def chapter_limit(duration):
    return math.floor(min(POLICY["chapter_seconds"], duration * POLICY["chapter_fraction"]) * 16000) / 16000


class Ledger:
    def __init__(self, project):
        self.path = project.output / ".execution" / "ledger.sqlite3"
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.db() as db:
            db.execute("""CREATE TABLE IF NOT EXISTS events(
                id INTEGER PRIMARY KEY, created REAL, stage TEXT, tier INTEGER, actor TEXT, model TEXT,
                scope TEXT, target TEXT, task TEXT, purpose TEXT, amount REAL, unit TEXT,
                budget REAL, status TEXT, input_size INTEGER, output_size INTEGER, credits REAL)""")
            db.execute("CREATE INDEX IF NOT EXISTS task_idx ON events(stage,scope,target,task)")
            db.execute("CREATE INDEX IF NOT EXISTS scope_idx ON events(scope,tier,status)")

    @contextmanager
    def db(self):
        db = sqlite3.connect(self.path, timeout=15)
        db.row_factory = sqlite3.Row
        try:
            with db:
                yield db
        finally:
            db.close()

    def heard(self, chapter, target):
        with self.db() as db:
            return bool(db.execute("""SELECT 1 FROM events WHERE scope=? AND target=?
                AND stage IN ('art','relisten') AND status='ok'""", (chapter, target)).fetchone())

    def reserve(self, stage, scope, task, *, target="", purpose="", amount=1, budget=None,
                model=None, input_size=None, cached=False, actor=None, duration=None, on_admit=None):
        tier, role, fixed = ROUTES[stage]
        if (fixed and model and model != fixed) or (not fixed and (not model or "astra" in model.lower())):
            raise ValueError("model outside the assigned execution tier")
        unit = "seconds" if stage in AUDIO else "runs" if stage in {"render", "repair", "objective", "asr"} else "calls"
        if stage in {"art", "full"} and not cached and (
                duration is None or not math.isfinite(duration) or duration <= 0):
            raise ValueError("decoded duration required for audio budget")
        if not math.isfinite(amount) or amount < 0 or (budget is not None and (
                not math.isfinite(budget) or budget < 0)):
            raise ValueError("invalid resource reservation")
        status = "cached" if cached else "reserved"
        reason = None
        with self.db() as db:
            db.execute("BEGIN IMMEDIATE")
            if stage == "audition":
                voices = {r[0] for r in db.execute("SELECT DISTINCT target FROM events "
                          "WHERE scope=? AND stage='audition' AND status!='paused'", (scope,))}
                if target not in voices and len(voices) >= POLICY["candidates"]:
                    reason = "candidate budget exhausted"
                    status = "paused"
            if not cached:
                if tier >= 2:
                    try:
                        check_quota()
                    except Paused as exc:
                        reason = str(exc)
                    ceiling = call_ceiling()
                    if (ceiling < 1 or db.execute(
                            "SELECT COUNT(*) FROM events WHERE tier>=2 AND scope=? "
                            "AND status NOT IN ('cached','paused')", (scope,)).fetchone()[0] >= ceiling):
                        reason = "scope model call budget exhausted"
                base = " FROM events WHERE stage=? AND scope=? AND status NOT IN ('cached','paused')"
                params = (stage, scope)
                if stage in {"art", "relisten", "full"}:
                    if stage == "art":
                        budget = chapter_limit(duration)
                    if stage == "relisten":
                        budget = POLICY["relisten_seconds"]
                        spot = db.execute("SELECT TOTAL(amount)" + base + " AND target=?", (*params, target)).fetchone()[0]
                        if spot + amount > POLICY["spot_seconds"]:
                            reason = "local relisten budget exhausted"
                    if stage == "full":
                        budget = math.ceil(duration * 16000) / 16000
                    used = db.execute("SELECT TOTAL(amount)" + base, params).fetchone()[0]
                    if budget is None or used + amount > budget + 1e-9:
                        reason = "chapter audio budget exhausted"
                if stage in {"art", "relisten"} and db.execute("""
                        SELECT 1 FROM events WHERE scope=? AND target=? AND task=?
                        AND stage IN ('art','relisten') AND status IN ('ok','reserved')""",
                        (scope, target, task)).fetchone():
                    reason = "unchanged audio already reviewed or pending"
                if stage == "repair":
                    budget = POLICY["repairs_per_issue"]
                    if db.execute("SELECT COUNT(*)" + base + " AND target=?", (*params, target)).fetchone()[0] >= budget:
                        reason = "repair budget exhausted"
                if stage == "blind" and db.execute("SELECT 1" + base +
                        " AND task=? AND status IN ('reserved','ok')", (*params, task)).fetchone():
                    reason = "blind review already completed or pending"
                if tier >= 2 or stage in {"worker", "audition"}:
                    attempts = db.execute("SELECT COUNT(*)" + base + " AND task=?", (*params, task)).fetchone()[0]
                    if attempts >= 1 + POLICY["repairs_per_issue"]:
                        reason = "task attempt budget exhausted"
                if budget is not None and amount > budget:
                    reason = "request budget exhausted"
                if reason:
                    status = "paused"
                elif on_admit:
                    on_admit()
            row = db.execute("""INSERT INTO events VALUES
                (NULL,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,NULL)""",
                (time.time(), stage, tier, actor or role, model or fixed, scope, target, task,
                 reason or purpose, amount, unit, budget, status, input_size, None))
        if reason:
            raise Paused(reason)
        return row.lastrowid

    def finish(self, event, output_size=None, *, status="ok", credits=None):
        if credits is not None and (type(credits) not in (int, float) or not math.isfinite(credits) or credits < 0):
            raise ValueError("invalid provider credit receipt")
        with self.db() as db:
            db.execute("UPDATE events SET status=?,output_size=?,credits=? WHERE id=? AND status='reserved'",
                       (status, output_size, credits, event))

    def report(self):
        with self.db() as db:
            stages = [dict(row) for row in db.execute("""
                SELECT stage, tier, model, unit, COUNT(*) AS events,
                SUM(status='cached') AS hits,
                TOTAL(CASE WHEN status='cached' THEN amount END) AS cached_amount,
                SUM(input_size) AS input_size, SUM(output_size) AS output_size, SUM(status='paused') AS paused,
                SUM(status='failed') AS failed, SUM(status='reserved') AS pending,
                TOTAL(CASE WHEN status='ok' THEN amount END) AS completed,
                TOTAL(CASE WHEN status NOT IN ('cached','paused') THEN amount END) AS reserved,
                MAX(budget) AS max_event_budget,
                SUM(credits) AS known_credits,
                COUNT(CASE WHEN status NOT IN ('cached','paused') AND credits IS NULL THEN 1 END) AS unknown_costs,
                COUNT(CASE WHEN status NOT IN ('cached','paused') THEN 1 END)
                  - COUNT(DISTINCT CASE WHEN status NOT IN ('cached','paused') THEN length(scope) || ':' || scope || task END) AS duplicates
                FROM events GROUP BY stage,model ORDER BY tier,stage""")]
        for row in stages:
            requests = max(1, row["events"] - row["paused"])
            total = row["reserved"] + row["cached_amount"]
            row["cache_hit_rate"] = round(row["cached_amount"] / total, 4) if total else 0
            row["duplicate_rate"] = round(row["duplicates"] / max(1, requests - row["hits"]), 4)
        return {"stages": stages, "quota": quota(), "policy": POLICY,
                "model_call_ceiling_per_scope": call_ceiling()}


def report(project, result):
    ledger = Ledger(project)
    summary = ledger.report()
    usage = {"calls": 0, "input_tokens": 0, "output_tokens": 0, "cache_read_tokens": 0,
             "cache_creation_tokens": 0, "sources": []}
    usage_path = project.output / "usage.jsonl"
    if usage_path.exists():
        for line in usage_path.read_text(encoding="utf-8").splitlines():
            try:
                row = json.loads(line)
            except ValueError:
                continue
            usage["calls"] += 1
            for key in ("input_tokens", "output_tokens", "cache_read_tokens", "cache_creation_tokens"):
                usage[key] += int(row.get(key) or 0)
        usage["sources"].append(str(usage_path.relative_to(project.root)))
    summary["reported_model_usage"] = usage
    result["metrics"].update(summary)
    lines = ["# 项目累计用量", "", "预留含失败和中断。未知费用不折算。上限列取本阶段单条记录最大预算。",
             "", f"平台用量回执共 {usage['calls']} 次，输入 {usage['input_tokens']} tokens，输出 {usage['output_tokens']} tokens，"
             f"缓存读取 {usage['cache_read_tokens']} tokens，缓存写入 {usage['cache_creation_tokens']} tokens。"
             "这些 token 仍不换算成 credits。",
             "", "| 阶段 | 模型 | 成功 / 预留 | 单位 | 上限 | 命中率 | 重复率 | 暂停 | 已知 credits | 未知费用笔数 |",
             "|---|---|---:|---|---:|---:|---:|---:|---:|---:|"]
    for r in summary["stages"]:
        credits = r["known_credits"] if r["known_credits"] is not None else "未知"
        lines.append(f"| {r['stage']} | {r['model']} | {r['completed']:g} / {r['reserved']:g} | {r['unit']} "
                     f"| {r['max_event_budget'] or '—'} | {r['cache_hit_rate']:.1%} | {r['duplicate_rate']:.1%} "
                     f"| {r['paused']} | {credits} | {r['unknown_costs']} |")
    path = ledger.path.with_name("cost-report.md")
    atomic_write(path, ("\n".join(lines) + "\n").encode())
    result["artifacts"].update(cost_report=str(path.relative_to(project.root)),
                               ledger=str(ledger.path.relative_to(project.root)))
