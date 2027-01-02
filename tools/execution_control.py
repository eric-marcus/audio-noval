"""Durable, project-scoped admission and attribution for pipeline work."""
import json
import math
import os
import sqlite3
import time
from contextlib import contextmanager
from contextvars import ContextVar
from pathlib import Path

from gemini_audio import MODEL as GEMINI_MODEL
from pipeline_contract import atomic_write, read_json, sha256

POLICY = {"version": 3, "chapter_fraction": .125, "chapter_seconds": 120,
          "relisten_seconds": 60, "spot_seconds": 15, "candidates": 3,
          "repairs_per_issue": 2, "model_calls_per_scope": 20,
          "manager_seconds": 0, "extra_credits": 0}
ROUTES = {
    "objective": (0, "qc", "ffmpeg"), "asr": (1, "qc", "local-asr"),
    "render": (0, "renderer", "s3-pro-free"), "repair": (0, "renderer", "s3-pro-free"),
    "benchmark": (0, "lab", "s3-pro-free"),
    "audition": (0, "casting", "s3-pro-free"), "worker": (0, "scheduler", "python"),
    "analysis": (2, "analyst", None), "script": (2, "writer", None), "patch": (2, "writer", None),
    "daily": (3, "artistic-reviewer", None),
    "expedited": (3, "artistic-reviewer", None),
    "dots": (3, "artistic-reviewer", "dots/dots3-note-prev"),
    "art": (3, "artistic-reviewer", GEMINI_MODEL),
    "relisten": (3, "artistic-reviewer", GEMINI_MODEL),
    "full": (3, "artistic-reviewer", GEMINI_MODEL),
    "blind": (3, "casting-reviewer", "gpt-6.3-astra"),
    "auto-audition": (0, "casting", "s3-pro-free"),
    "auto-blind": (3, "casting-reviewer", None)}
AUDIO = {"daily", "expedited", "dots", "art", "relisten", "full", "blind", "auto-blind"}


class Paused(ValueError):
    """No new work was admitted. Existing reservations survive restart."""


class CastingPending(Paused):
    def __init__(self, info):
        self.info = info
        super().__init__("casting review " + info["state"])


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
    if state != "ready":
        raise Paused("quota_" + state + ": refresh the trusted included-quota reading")


def provider_quote(provider):
    """Independent trusted cost ceiling, expressed in integer USD micro-units."""
    try:
        data = read_json(Path(os.environ["AUDIOBOOK_PROVIDER_FILE"]))
        item = data["providers"][provider]
        stamp = data["observed_at"]
        fee = item["max_request_microusd"]
        remaining = item["remaining_microusd"]
        if (type(stamp) in (int, float) and 0 <= time.time() - stamp <= 300
                and item["authorized"] is True and type(fee) is int and type(remaining) is int
                and 0 <= fee <= remaining <= 10**15):
            return fee, remaining, stamp
    except (KeyError, TypeError, OSError, ValueError):
        pass
    raise Paused("provider_" + provider + ": missing, stale or insufficient authorization")


READ_ONLY = ContextVar("read_only_ledger", default=False)
CURRENT_BATCH = ContextVar("approved_batch", default=None)


@contextmanager
def batch_scope(identity):
    token = CURRENT_BATCH.set(identity)
    try:
        yield
    finally:
        CURRENT_BATCH.reset(token)


def limits(syntheses=0, seconds=0, calls=20, fee=0):
    amounts = dict(syntheses=syntheses, gemini_seconds=seconds, calls=calls, microusd=fee)
    if any(type(x) is not int or not 0 <= x <= 10**15 for x in amounts.values()):
        raise ValueError("expected nonnegative integer batch limits")
    return amounts


def call_ceiling(limit=None):
    if limit is None:
        limit = POLICY["model_calls_per_scope"]
    return max(0, min(limit, int(os.getenv("AUDIOBOOK_MAX_MODEL_CALLS", limit))))


def chapter_limit(duration):
    return math.floor(min(POLICY["chapter_seconds"], duration * POLICY["chapter_fraction"]) * 16000) / 16000


class Ledger:
    def __init__(self, project):
        self.path = project.output / ".execution" / "ledger.sqlite3"
        self.read_only = READ_ONLY.get()
        if self.read_only:
            return
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.db() as db:
            db.execute("""CREATE TABLE IF NOT EXISTS events(
                id INTEGER PRIMARY KEY, created REAL, stage TEXT, tier INTEGER, actor TEXT, model TEXT,
                scope TEXT, target TEXT, task TEXT, purpose TEXT, amount REAL, unit TEXT,
                budget REAL, status TEXT, input_size INTEGER, output_size INTEGER, credits REAL)""")
            db.execute("CREATE INDEX IF NOT EXISTS task_idx ON events(stage,scope,target,task)")
            db.execute("CREATE INDEX IF NOT EXISTS scope_idx ON events(scope,tier,status)")
            db.execute("""CREATE TABLE IF NOT EXISTS approvals(
                batch TEXT PRIMARY KEY, contract TEXT NOT NULL, ceilings TEXT NOT NULL)""")
            db.execute("""CREATE TABLE IF NOT EXISTS reservations(
                event INTEGER PRIMARY KEY, batch TEXT, request TEXT NOT NULL, provider TEXT,
                syntheses INTEGER, gemini_seconds REAL, calls INTEGER, microusd INTEGER,
                receipt TEXT UNIQUE, detail TEXT)""")
            db.execute("CREATE INDEX IF NOT EXISTS requests ON reservations(batch,request)")

            db.execute("CREATE TABLE IF NOT EXISTS assignments(scope TEXT PRIMARY KEY, batch TEXT NOT NULL)")

            db.execute("""CREATE TABLE IF NOT EXISTS budget_heads(
                batch TEXT PRIMARY KEY, origin TEXT NOT NULL, state TEXT NOT NULL,
                ceilings TEXT NOT NULL, revision TEXT NOT NULL)""")
            db.execute("CREATE INDEX IF NOT EXISTS budget_origin ON budget_heads(origin)")
            db.execute("""CREATE TABLE IF NOT EXISTS budget_changes(
                operation_id TEXT PRIMARY KEY, created REAL, approval TEXT UNIQUE, document TEXT)""")

            db.execute("""CREATE TABLE IF NOT EXISTS outcomes(
                stage TEXT, chapter TEXT, run_sha TEXT, seconds REAL, evidence TEXT,
                PRIMARY KEY(stage,chapter))""")
            db.execute("""CREATE TABLE IF NOT EXISTS labor(
                review TEXT PRIMARY KEY, seconds INTEGER)""")
            db.execute("""CREATE TABLE IF NOT EXISTS improvements(
                batch TEXT, chapter TEXT, attempt INTEGER, improved INTEGER,
                PRIMARY KEY(batch,chapter,attempt))""")
            db.execute("""CREATE TABLE IF NOT EXISTS actual_fees(
                event INTEGER PRIMARY KEY, microusd INTEGER NOT NULL)""")
            db.execute("""CREATE TABLE IF NOT EXISTS casting_overloads (
                event INTEGER PRIMARY KEY, received REAL NOT NULL)""")
            db.execute("""CREATE TABLE IF NOT EXISTS casting_receipts (
                event INTEGER PRIMARY KEY, sha256 TEXT NOT NULL)""")

    def outcome(self, stage, chapter, run_sha, seconds, evidence):
        if stage not in ("technical_candidate", "artistic_accepted") or not math.isfinite(seconds) or seconds <= 0:
            raise ValueError("invalid production outcome")
        with self.db() as db:
            db.execute("INSERT OR REPLACE INTO outcomes VALUES (?,?,?,?,?)",
                       (stage, chapter, run_sha, seconds, evidence))

    def effort(self, review, seconds):
        with self.db() as db:
            db.execute("INSERT OR IGNORE INTO labor VALUES (?,?)", (review, seconds))

    def improvement(self, batch, chapter, attempt, improved):
        with self.db() as db:
            db.execute("INSERT OR IGNORE INTO improvements VALUES (?,?,?,?)", (batch, chapter, attempt, int(improved)))

    def verify(self, identity, contract):
        with self.db() as db:
            row = db.execute("SELECT contract FROM approvals WHERE batch=?", (identity,)).fetchone()
            if not row or row[0] != digest(contract):
                raise Paused("missing or changed batch approval")

    @staticmethod
    def terms(db, batch, *, active=True):
        row = db.execute("""SELECT a.contract, COALESCE(h.origin,a.batch) AS origin,
            COALESCE(h.state,'active') AS state, COALESCE(h.ceilings,a.ceilings) AS caps,
            COALESCE(h.revision,a.contract) AS revision
            FROM approvals a LEFT JOIN budget_heads h USING(batch) WHERE a.batch=?""", (batch,)).fetchone()
        if not row:
            raise Paused("unapproved batch")
        if active and row["state"] != "active":
            raise Paused("inactive batch: " + row["state"])
        return {**row, "caps": json.loads(row["caps"])}

    def active(self, batch):
        with self.db() as db:
            return self.terms(db, batch)

    def approve(self, identity, ceilings, contract, scopes=()):
        if not identity or set(ceilings) != set(limits()):
            raise ValueError("invalid batch approval")
        limits(ceilings["syntheses"], ceilings["gemini_seconds"], ceilings["calls"], ceilings["microusd"])
        values = (identity, digest(contract), json.dumps(ceilings, sort_keys=True))
        with self.db() as db:
            db.execute("BEGIN IMMEDIATE")
            for scope in scopes:
                db.execute("INSERT OR IGNORE INTO assignments VALUES (?,?)", (scope, identity))
                owner = db.execute("SELECT batch FROM assignments WHERE scope=?", (scope,)).fetchone()[0]
                if owner != identity:
                    raise Paused(f"scope already assigned: resume batch {owner}")
            db.execute("INSERT OR IGNORE INTO approvals VALUES (?,?,?)", values)
            if tuple(db.execute("SELECT * FROM approvals WHERE batch=?", (identity,)).fetchone()) != values:
                raise Paused("batch terms or route changed")
            self.terms(db, identity)

    @staticmethod
    def _usage(db, batch, *, pending=False, cumulative=True):
        origin = Ledger.terms(db, batch, active=False)["origin"] if cumulative else batch
        extra = " OR r.batch IN (SELECT batch FROM budget_heads WHERE origin=:origin)" if cumulative else ""
        if cumulative and db.execute("""SELECT 1 FROM assignments a LEFT JOIN budget_heads h USING(batch)
                WHERE a.scope='director' AND COALESCE(h.origin,a.batch)=?""", (origin,)).fetchone():
            # Legacy director calls share the opening balance. Preserve their original event attribution.
            extra += " OR (r.batch IS NULL AND stage='analysis' AND scope='director')"
        unsettled = " AND status IN ('reserved','sending','unknown','auth','deferred')" if pending else ""
        return dict(db.execute("""SELECT COALESCE(SUM(syntheses),0) AS syntheses,
            TOTAL(gemini_seconds) AS gemini_seconds, COALESCE(SUM(calls),0) AS calls,
            COALESCE(SUM(microusd),0) AS microusd FROM reservations r JOIN events ON id=event
            WHERE (r.batch=:origin""" + extra + ")" + unsettled, {"origin": origin}).fetchone())

    def unbatched_director_calls(self):
        with self.db() as db:
            return db.execute("""SELECT COALESCE(SUM(calls),0) FROM reservations JOIN events ON id=event
                              WHERE batch IS NULL AND stage='analysis' AND scope='director'""").fetchone()[0]

    def usage(self, batch):
        with self.db() as db:
            return self._usage(db, batch)

    def _admit(self, db, batch, request, provider, amounts, explicit_retry=False):
        terms = self.terms(db, batch) if batch else None
        origin = terms["origin"] if terms else None
        previous = db.execute("""SELECT status,receipt FROM events JOIN reservations ON events.id=reservations.event
            WHERE (batch IS ? OR batch IN (SELECT batch FROM budget_heads WHERE origin=?))
            AND request=? ORDER BY event DESC LIMIT 1""", (origin, origin, request)).fetchone()
        if previous and previous[0] in ("reserved", "unknown", "sending", "auth", "deferred"):
            raise Paused("request pending reconciliation: " + previous[0])
        if previous and previous[0] == "ok" and not explicit_retry and (batch or previous["receipt"]):
            raise Paused("already completed request requires its cached receipt")
        unresolved = db.execute("""SELECT 1 FROM events JOIN reservations ON events.id=reservations.event
            WHERE request=? AND status IN ('reserved','sending','unknown','auth','deferred')""",
            (request,)).fetchone()
        if unresolved:
            raise Paused("request pending reconciliation: unresolved prior dispatch")
        if provider:
            check_quota()
            fee, remaining, observed = provider_quote(provider)
            amounts["microusd"] = fee
            if fee and not batch:
                raise Paused("paid provider requires explicit batch fee approval")
            held = db.execute("""SELECT COALESCE(SUM(microusd),0) FROM reservations
                JOIN events ON events.id=reservations.event WHERE provider=? AND
                (created>=? OR status IN ('reserved','sending','unknown'))""", (provider, observed)).fetchone()[0]
            if held + fee > remaining:
                raise Paused("provider balance exhausted")
        if batch:
            caps = terms["caps"]
            used = self._usage(db, batch)
            for name, value in amounts.items():
                if used[name] + value > caps[name]:
                    raise Paused("batch budget exhausted: " + name)

    @staticmethod
    def _release(db, event, purpose):
        updated = db.execute("UPDATE events SET status='unsent',purpose=? WHERE id=? AND status='reserved'",
                             (purpose, event))
        if updated.rowcount:
            db.execute("""UPDATE reservations SET calls=0, gemini_seconds=0, syntheses=0,
                          microusd=0 WHERE event=?""", (event,))
        return bool(updated.rowcount)

    def release_unsent(self, event, purpose):
        with self.db() as db:
            db.execute("BEGIN IMMEDIATE")
            return self._release(db, event, purpose)

    def sending(self, event, *, validate=None):
        """Recheck authorization after queueing. Cancel only a provably unsent request."""
        refusal = None
        with self.db() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("""SELECT batch, provider, microusd FROM reservations JOIN events
                ON events.id=reservations.event WHERE event=? AND status='reserved'""",
                (event,)).fetchone()
            if not row:
                raise Paused("request already dispatched")
            if validate:
                validate(db)
            if row["batch"]:
                try:
                    self.terms(db, row["batch"])
                except Paused as exc:
                    refusal = exc
            if not refusal and row["provider"]:
                try:
                    check_quota()
                    fee, remaining, observed = provider_quote(row["provider"])
                    held = db.execute("""SELECT COALESCE(SUM(microusd),0) FROM reservations
                        JOIN events ON events.id=reservations.event WHERE provider=? AND
                        (created>=? OR status IN ('reserved','sending','unknown'))""",
                        (row["provider"], observed)).fetchone()[0]
                    if fee > row["microusd"] or held > remaining:
                        raise Paused("provider_balance: quote or available balance changed")
                except Paused as exc:
                    refusal = exc
            if refusal:
                self._release(db, event, str(refusal))
            else:
                db.execute("UPDATE events SET status='sending' WHERE id=?", (event,))
        if refusal:
            raise refusal

    def reconcile(self, event, receipt, *, status, microusd=None):
        """Operator-verified provider reference, or explicit authorization for a new attempt."""
        if status not in {"ok", "retry", "unsent"} or not isinstance(receipt, str) or not receipt.strip():
            raise ValueError("receipt and disposition required")
        reference = digest([receipt, status, microusd])
        with self.db() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("""SELECT status,receipt,microusd,detail FROM reservations JOIN events
                              ON events.id=reservations.event WHERE event=?""", (event,)).fetchone()
            if not row:
                raise ValueError("unknown event")
            if row["receipt"] == receipt and row["detail"] == reference:
                return
            if row["receipt"] or row["status"] == "unsent" or (status == "unsent" and row["status"] != "reserved"):
                raise ValueError("conflicting or unverified disposition")
            if status == "retry" and row["status"] == "ok":
                raise ValueError("completed request")
            if microusd is not None and (type(microusd) is not int or not 0 <= microusd <= row["microusd"]
                                          or status != "ok"):
                raise ValueError("invalid receipt fee")
            if status == "unsent":
                db.execute("UPDATE reservations SET calls=0,gemini_seconds=0,syntheses=0,microusd=0 WHERE event=?", (event,))
            db.execute("""UPDATE reservations SET receipt=?,detail=?,microusd=COALESCE(?,microusd)
                       WHERE event=?""", (receipt, reference, microusd, event))
            if microusd is not None:
                db.execute("INSERT INTO actual_fees VALUES (?,?)", (event, microusd))
            db.execute("UPDATE events SET status=? WHERE id=?", (status, event))


    @contextmanager
    def db(self):
        db = (sqlite3.connect(self.path.resolve().as_uri() + "?mode=ro", uri=True, timeout=15)
              if self.read_only else sqlite3.connect(self.path, timeout=15))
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

    def casting_queue(self, task, db=None):
        """Read the last actual dispatch, ignoring dry runs and unsent pauses."""
        if db is None:
            with self.db() as conn:
                return self.casting_queue(task, conn)
        rows = db.execute("""SELECT id,status,received FROM events
            LEFT JOIN casting_overloads ON event=id WHERE task=? AND stage='auto-blind'
            AND status NOT IN ('paused','unsent','cached') ORDER BY id DESC""", (task,)).fetchall()
        if not rows:
            return None
        last = rows[0]
        info = dict(task=task, event=last["id"], attempts=len(rows))
        if last["received"] is not None and last["status"] == "failed":
            if len(rows) >= 3:
                return dict(info, state="exhausted")
            return dict(info, state="backoff", retry_at=last["received"] + 30 * 2**(len(rows)-1))
        if last["status"] in ("unknown", "reserved", "sending", "failed"):
            return dict(info, state="reconcile")
        return None

    def check_casting_queue(self, task, db=None):
        pending = self.casting_queue(task, db)
        if pending and (pending["state"] != "backoff" or time.time() < pending["retry_at"]):
            raise CastingPending(pending)
        return pending

    def casting_overload(self, event):
        with self.db() as db:
            changed = db.execute("""UPDATE events SET status='failed', purpose='Gemini HTTP 503'
                WHERE id=? AND stage='auto-blind' AND status='sending'""", (event,)).rowcount
            if not changed:
                raise ValueError("missing casting dispatch")
            db.execute("INSERT INTO casting_overloads VALUES (?,?)", (event, time.time()))

    def reserve(self, stage, scope, task, *, target="", purpose="", amount=1, budget=None,
                model=None, input_size=None, cached=False, actor=None, duration=None, on_admit=None,
                batch=None, request_id=None, explicit_retry=False, dispatch_binding=None):
        batch = batch or CURRENT_BATCH.get()
        tier, role, fixed = ROUTES[stage]
        provider = ("gemini" if stage in {"art", "full", "relisten"} else "astra" if stage == "blind"
                    else (model or "").split("/")[0] if tier >= 2 else None)
        synth = stage in {"render", "audition", "benchmark", "auto-audition"}
        request = digest([stage, scope, target, request_id or task])
        amounts = dict(syntheses=amount if synth else 0, calls=int(tier >= 2),
                       gemini_seconds=amount if stage in {"daily", "expedited", "art", "relisten", "full", "auto-blind"} else 0, microusd=0)
        if (fixed and model and model != fixed) or (not fixed and (not model or not model.partition("/")[0] or not model.partition("/")[2])):
            raise ValueError("model outside the assigned execution tier")
        unit = "seconds" if stage in AUDIO else "runs" if stage in {"render", "benchmark", "repair", "objective", "asr"} else "calls"
        if stage in {"art", "full"} and not cached and (
                duration is None or not math.isfinite(duration) or duration <= 0):
            raise ValueError("decoded duration required for audio budget")
        if synth and type(amount) is not int:
            raise ValueError("integer synthesis count required")
        if not math.isfinite(amount) or amount < 0 or (budget is not None and (
                not math.isfinite(budget) or budget < 0)):
            raise ValueError("invalid resource reservation")
        status = "cached" if cached else "reserved"
        reason = None
        with self.db() as db:
            db.execute("BEGIN IMMEDIATE")
            retry = None
            if stage == "auto-blind" and not cached:
                retry = self.check_casting_queue(task, db)
            if stage in {"dots","daily","expedited"} and not cached:
                previous = db.execute("""SELECT status FROM events JOIN reservations ON event=id
                    WHERE stage IN ('dots','daily','expedited') AND task=? ORDER BY id DESC LIMIT 1""", (task,)).fetchone()
                wrong_scope = bool(batch) if stage == "dots" else not batch
                if wrong_scope or (previous and previous[0] not in ("unsent", "retry")):
                    raise Paused("listening requires matching scope, reconciliation or cached evidence")
            if stage == "worker" and not cached:
                self.terms(db, scope)
            if stage == "audition":
                voices = {r[0] for r in db.execute("SELECT DISTINCT target FROM events "
                          "WHERE scope=? AND stage='audition' AND status!='paused'", (scope,))}
                if target not in voices and len(voices) >= POLICY["candidates"]:
                    reason = "candidate budget exhausted"
                    status = "paused"
            if not cached:
                if tier >= 2:
                    owner = None
                    if stage == "analysis" and scope == "director":
                        owner = db.execute("SELECT batch FROM assignments WHERE scope='director'").fetchone()
                    if owner:
                        if owner[0] != batch:
                            raise Paused("use the approved director budget")
                        ceiling = call_ceiling(self.terms(db, batch)["caps"]["calls"])
                        if self._usage(db, batch)["calls"] >= ceiling:
                            reason = "director budget exhausted"
                    elif db.execute("""SELECT COUNT(*) FROM events WHERE tier>=2 AND scope=?
                            AND status NOT IN ('cached','paused','unsent')""", (scope,)).fetchone()[0] >= call_ceiling():
                        reason = "scope model call budget exhausted"
                base = " FROM events WHERE stage=? AND scope=? AND status NOT IN ('cached','paused','unsent')"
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
                if stage in {"blind", "auto-blind"} and db.execute("SELECT 1" + base +
                        " AND task=? AND status IN ('reserved','ok')", (*params, task)).fetchone():
                    reason = "blind review already completed or pending"
                if tier >= 2 or synth or stage == "worker":
                    attempts = db.execute("SELECT COUNT(*)" + base + " AND task=?", (*params, task)).fetchone()[0]
                    if attempts >= 1 + POLICY["repairs_per_issue"]:
                        reason = "task attempt budget exhausted"
                if budget is not None and amount > budget:
                    reason = "request budget exhausted"
                if not reason and (provider or synth):
                    try:
                        self._admit(db, batch, request, provider, amounts, explicit_retry)
                        if stage in {"daily","expedited"} and amounts["microusd"]:
                            raise Paused("listening requires zero-cost authorization")
                        if retry and amounts["microusd"]:
                            raise Paused("503 replay requires a zero-cost provider quote")
                    except Paused as exc:
                        reason = str(exc)
                if reason:
                    status = "paused"
                elif on_admit:
                    on_admit()
            row = db.execute("""INSERT INTO events VALUES
                (NULL,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,NULL)""",
                (time.time(), stage, tier, actor or role, model or fixed, scope, target, task,
                 reason or purpose, amount, unit, budget, status, input_size, None))
            if status == "reserved" and (provider or synth):
                db.execute("INSERT INTO reservations VALUES (?,?,?,?,?,?,?,?,NULL,?)",
                           (row.lastrowid, batch, request, provider, *[amounts[k] for k in limits()], dispatch_binding))
        if reason:
            raise Paused(reason)
        return row.lastrowid

    def finish(self, event, output_size=None, *, status="ok", credits=None, receipt_sha256=None):
        if status not in {"ok", "failed", "auth", "deferred", "unknown"}:
            raise ValueError("invalid final status")
        if credits is not None and (type(credits) not in (int, float) or not math.isfinite(credits) or credits < 0):
            raise ValueError("invalid provider credit receipt")
        if receipt_sha256 is not None and (status != "ok" or not isinstance(receipt_sha256, str)
                or len(receipt_sha256) != 64 or any(c not in "0123456789abcdef" for c in receipt_sha256)):
            raise ValueError("invalid casting result receipt SHA")
        with self.db() as db:
            changed = db.execute("UPDATE events SET status=?,output_size=?,credits=? WHERE id=? AND status IN ('reserved','sending')",
                       (status, output_size, credits, event)).rowcount
            if receipt_sha256 is not None:
                if not changed or db.execute("SELECT stage FROM events WHERE id=?", (event,)).fetchone()[0] not in {"auto-audition", "auto-blind"}:
                    raise ValueError("casting result has no active reservation")
                db.execute("INSERT INTO casting_receipts VALUES (?,?)", (event, receipt_sha256))

    def report(self):
        with self.db() as db:
            identities = [r[0] for r in db.execute("SELECT batch FROM approvals")]
            batches = {key: self._usage(db, key, cumulative=False) for key in identities}
            changes = [{"approved_at": r["created"], "sha256": r["approval"], **json.loads(r["document"])["request"]}
                       for r in db.execute("SELECT created,approval,document FROM budget_changes ORDER BY rowid")]
            budgets = {key: {**self.terms(db, key, active=False), "cumulative": self._usage(db, key)}
                       for key in identities}
            pending = [dict(row) for row in db.execute("""SELECT event,batch,stage,status,provider,request,microusd
                FROM reservations JOIN events ON events.id=reservations.event
                WHERE status IN ('reserved','sending','unknown','auth','deferred')""")]
            hours = dict(db.execute("SELECT stage,TOTAL(seconds)/3600 FROM outcomes GROUP BY stage"))
            labor = dict(db.execute("""SELECT COUNT(*) AS reviews, SUM(seconds) AS reported_seconds,
                                       COUNT(*) - COUNT(seconds) AS unknown_reviews FROM labor""").fetchone())
            repairs = dict(db.execute("""SELECT COUNT(*) AS assessed, COALESCE(SUM(improved),0) AS improved
                                         FROM improvements""").fetchone())
            stages = [dict(row) for row in db.execute("""
                SELECT stage, tier, model, unit, COUNT(*) AS events,
                SUM(status='cached') AS hits,
                TOTAL(CASE WHEN status='cached' THEN amount END) AS cached_amount,
                SUM(input_size) AS input_size, SUM(output_size) AS output_size, SUM(status='paused') AS paused,
                SUM(status='failed') AS failed, SUM(status IN ('reserved','unknown','sending','auth','deferred')) AS pending,
                TOTAL(CASE WHEN status='ok' THEN amount END) AS completed,
                TOTAL(CASE WHEN status NOT IN ('cached','paused','unsent') THEN amount END) AS reserved,
                MAX(budget) AS max_event_budget,
                SUM(credits) AS known_credits,
                SUM(actual_fees.microusd) AS actual_microusd,
                COUNT(CASE WHEN status NOT IN ('cached','paused','unsent') AND
                      (reservations.provider IS NOT NULL OR stage IN ('render','audition','benchmark'))
                      AND actual_fees.event IS NULL THEN 1 END) AS unpriced_requests,
                COUNT(CASE WHEN status NOT IN ('cached','paused','unsent') AND credits IS NULL THEN 1 END) AS unknown_costs,
                COUNT(CASE WHEN status NOT IN ('cached','paused','unsent') THEN 1 END)
                  - COUNT(DISTINCT CASE WHEN status NOT IN ('cached','paused','unsent') THEN length(scope) || ':' || scope || task END) AS duplicates
                FROM events LEFT JOIN reservations ON reservations.event=events.id\n                LEFT JOIN actual_fees ON actual_fees.event=events.id GROUP BY stage,model ORDER BY tier,stage""")]
        for row in stages:
            requests = max(1, row["events"] - row["paused"])
            total = row["reserved"] + row["cached_amount"]
            row["cache_hit_rate"] = round(row["cached_amount"] / total, 4) if total else 0
            row["duplicate_rate"] = round(row["duplicates"] / max(1, requests - row["hits"]), 4)
            row["actual_microusd_per_hour"] = {
                name: round(row["actual_microusd"] / duration, 2)
                if duration and row["actual_microusd"] is not None and not row["unpriced_requests"] else None
                for name, duration in hours.items()}
        return {"output_hours": hours, "human_listening": labor, "rework": repairs, "batches": batches, "budgets": budgets,
                "budget_changes": changes, "pending_requests": pending, "stages": stages, "quota": quota(), "policy": POLICY,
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
    labor, repairs = summary["human_listening"], summary["rework"]
    lines += ["", "## 产量与实耗", "",
              f"按章各计最近一次通过的版本。技术候选 {summary['output_hours'].get('technical_candidate', 0):.4f} 小时，"
              f"艺术验收 {summary['output_hours'].get('artistic_accepted', 0):.4f} 小时。两者不相加。",
              f"听审申报工时（秒）{labor['reported_seconds'] if labor['reported_seconds'] is not None else '未知'}，"
              f"未申报 {labor['unknown_reviews']} 份。已评估返工 {repairs['assessed']} 次，机审排序改善 {repairs['improved']} 次。",
              "按项目累计实付回执除以各类产出小时数。缺回执不按报价估算。",
              "", "| 阶段 | 模型 | 已核销微美元 | 缺费用回执 | 微美元/候选小时 | 微美元/验收小时 |",
              "|---|---|---:|---:|---:|---:|"]
    for row in summary["stages"]:
        rates = row["actual_microusd_per_hour"]
        amounts = (row["actual_microusd"], row["unpriced_requests"], rates.get("technical_candidate"),
                   rates.get("artistic_accepted"))
        lines.append(f"| {row['stage']} | {row['model']} | " + " | ".join(
            "未知" if value is None else str(value) for value in amounts) + " |")
    for batch, used in summary["batches"].items():
        lines.append(f"\n批次 {batch} 已占用合成 {used['syntheses']} 次，听审 {used['gemini_seconds']:g} 秒，"
                     f"模型 {used['calls']} 次，供应商预算 {used['microusd']} 微美元。")
    path = ledger.path.with_name("cost-report.md")
    atomic_write(path, ("\n".join(lines) + "\n").encode())
    result["artifacts"].update(cost_report=str(path.relative_to(project.root)),
                               ledger=str(ledger.path.relative_to(project.root)))


def reconcile_cli():
    import argparse
    from pipeline_contract import Project
    parser = argparse.ArgumentParser(description="Apply one operator-verified receipt or retry decision")
    parser.add_argument("--project", type=Path, required=True)
    parser.add_argument("--event", type=int, required=True)
    parser.add_argument("--receipt", required=True)
    parser.add_argument("--status", choices=["ok", "retry", "unsent"], required=True)
    parser.add_argument("--microusd", type=int)
    args = parser.parse_args()
    ledger = Ledger(Project(args.project))
    ledger.reconcile(args.event, args.receipt, status=args.status, microusd=args.microusd)
    print(json.dumps({"event": args.event, "status": args.status}))


if __name__ == "__main__":
    reconcile_cli()
