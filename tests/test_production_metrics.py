import json
from pathlib import Path
import sqlite3
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
from execution_control import Ledger
from production_metrics import report, snapshot


def accepted(minutes, version="v1", **kwargs):
    return dict(stage="artistic_accepted", chapter="c1", seconds=minutes*60, version=version, **kwargs)


def task(key, minutes, **kwargs):
    return dict(id=key, seconds=minutes*60 if minutes is not None else None,
                stage="listening", source="manual", chapter="c1") | kwargs


def charge(key, dollars, **kwargs):
    return dict(id=key, currency="USD", micros=dollars*1_000_000, receipt="bill-"+key) | kwargs


def project(**kwargs):
    return dict(book="b", scope="production", fees_complete=True, labor_complete=True) | kwargs


class ProductionMetrics(unittest.TestCase):
    def test_m01_cost_and_scope(self):
        data = project(activities=[task("a", 15, scope="setup"), task("b", 30, stage="handoff"),
                                   task("x", 25, scope="experiment")],
                       outcomes=[accepted(90), accepted(20, scope="experiment")],
                       charges=[charge("a", 3), charge("x", 8, scope="experiment")])
        result = report(data)
        self.assertEqual(result["project"]["minutes_per_hour"], 30)
        self.assertEqual(result["project"]["paid_per_hour"], {"USD": 2})
        self.assertEqual(result["production"]["handoff_minutes_per_hour"], 20)
        self.assertEqual(result["setup"]["minutes"], 15)
        self.assertEqual(result["experiment"]["paid"], {"USD": 8})

    def test_m02_replacement_keeps_sunk_costs(self):
        data = project(outcomes=[accepted(20), accepted(22, "v2"), accepted(20, revoked=True),
                                 accepted(60) | dict(stage="technical_candidate")],
                       activities=[task("a", 5, touch="t"), task("b", 6, touch="t")],
                       charges=[charge("a", 1), charge("b", 2)],
                       revisions=[dict(batch="a", chapter="c1", attempt=1)]*2, revisions_complete=True)
        r = report(data)["project"]
        self.assertAlmostEqual(r["accepted_hours"], 22/60)
        self.assertEqual(r["technical_hours"], 1)
        self.assertEqual(r["minutes_per_hour"], 30)
        self.assertEqual(r["paid"], {"USD": 3})
        self.assertEqual(r["first_pass_fraction"], 0)
        self.assertEqual(r["chapters"]["c1"], dict(known_minutes=11, touches=1, revisions=1))

    def test_m03_unknowns(self):
        r = report(project(outcomes=[accepted(60)], activities=[task("a", 3), task("b", None)],
                           charges=[charge("a", 2), dict(id="b", currency="USD", budget=50)]))["project"]
        self.assertEqual(r["coverage"], .5)
        self.assertEqual(r["known_paid"], {"USD": 2})
        self.assertEqual(r["unpriced_requests"], ["b"])
        self.assertEqual(r["known_minutes"], 3)
        for k in ("paid", "paid_per_hour", "minutes", "minutes_per_hour"):
            self.assertIsNone(r[k])

    def test_m04_overlap_and_waits(self):
        data = project(activities=[task("a", 10, operator="u", start=0, end=600),
                                   task("b", 10, operator="u", start=360, end=960, stage="handoff"),
                                   task("c", 8, operator="v", start=0, end=480)],
                       waits=[dict(id=str(n), kind="machine", seconds=n) for n in (100, 200)])
        r = report(data)["project"]
        self.assertEqual(r["minutes"], 24)
        self.assertEqual(r["known_minutes_by_stage"]["handoff"], 8)
        self.assertEqual(r["waits_seconds"]["machine"], dict(count=2, median=150, p90=190))

    def test_m05_revocation(self):
        r = report(project(outcomes=[accepted(20), accepted(20, revoked=True)],
                           charges=[charge(str(i), 2, status="failed") for i in range(3)]))["project"]
        self.assertEqual(r["accepted_hours"], 0)
        self.assertEqual(r["paid"], {"USD": 6})
        self.assertIsNone(r["paid_per_hour"])
        self.assertIsNone(r["minutes_per_hour"])

    def test_m06_duplicate_and_conflict(self):
        timer = task("t", 2, source="timer", operator="u", start=0, end=120)
        data = project(activities=[timer, task("t", 2, source="ledger")]*2)
        self.assertEqual(report(data)["project"]["minutes"], 2)
        data["activities"].append(task("t", 3))
        result = report(data)
        self.assertEqual(result["conflicts"], [dict(id="t", sources=["ledger", "manual", "timer"])])
        self.assertIsNone(result["project"]["minutes"])
        self.assertEqual(result["project"]["known_minutes"], 0)

    def test_bare_ticket_can_be_completed_in_either_order(self):
        bare = dict(id="t", stage="listening", source="ledger", seconds=None)
        timer = task("t", 2, operator="u", start=0, end=120)
        for rows in ([bare, timer], [timer, bare]):
            r = report(project(activities=rows))["project"]
            self.assertEqual(r["chapters"]["c1"]["known_minutes"], 2)
            self.assertEqual(r["coverage"], 1)
            self.assertEqual(r["duration_only"], [])

    def test_currency_refunds_and_receipts(self):
        data = project(charges=[charge("a", 3), charge("a", 3), charge("b", -1),
                                charge("c", 0, currency="CNY")])
        self.assertEqual(report(data)["project"]["paid"], {"USD": 2, "CNY": 0})
        for row in (charge("d", 0, receipt=None), charge("d", 3, receipt="bill-a"), charge("a", 2)):
            with self.assertRaises(ValueError):
                report(data | dict(charges=data["charges"] + [row]))

    def test_read_only_ledger_and_legacy(self):
        with TemporaryDirectory() as tmp:
            ledger = Ledger(SimpleNamespace(output=Path(tmp)))
            ledger.effort("r", 180)
            ledger.outcome("artistic_accepted", "c1", "v1", 3600, "secret")
            with sqlite3.connect(ledger.path) as db:
                db.executemany("INSERT INTO events(id,stage,status,amount,purpose) VALUES(?,?,?,?, 'secret')",
                               [(1,"render","ok",3), (2,"render","cached",1), (3,"art","unknown",5),
                                (4,"objective","ok",1), (5,"benchmark","ok",2), (6,"art","ok",4)])
                db.execute("INSERT INTO actual_fees VALUES(1,250000)")
            before = ledger.path.read_bytes()
            data = snapshot(ledger.path, "b", "production")
            self.assertEqual(before, ledger.path.read_bytes())
            self.assertNotIn("secret", json.dumps(data))
            r = report(data)["project"]
            self.assertEqual(r["known_paid"], {"USD": .25})
            self.assertEqual(r["known_usage"], dict(fish_syntheses=3, gemini_seconds=4))
            self.assertEqual(r["known_minutes"], 3)
            self.assertIsNone(r["minutes_per_hour"])
            self.assertEqual(r["unpriced_requests"], ["3", "6"])
            with sqlite3.connect(ledger.path) as db:
                for table in ("actual_fees", "labor", "outcomes", "improvements", "reservations"):
                    db.execute("DROP TABLE " + table)
            old = report(snapshot(ledger.path, "b", "production"))
            self.assertEqual(old["project"]["unpriced_requests"], ["1", "3", "6"])
            self.assertIsNone(old["project"]["minutes"])
            self.assertIn("outcomes", old["missing_tables"])
