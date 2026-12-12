import sqlite3
import unittest
from io import StringIO
from pathlib import Path

from ledger import connect, initialize, queue, read_sweep, record, seed


def sweep(bias=0):
    return [
        (d, p, 4 + 0.16 * (p + bias)) for d in ("up", "down") for p in range(0, 101, 25)
    ]


class LedgerTests(unittest.TestCase):
    def setUp(self):
        self.db = connect()
        self.addCleanup(self.db.close)
        initialize(self.db)

    def test_bad_last_line_never_seals_a_partial_run(self):
        example = Path(__file__).with_name("sweep.csv").read_text()
        for bad in [
            "down,0,4.02,extra",
            "down,0",
            "down,0,nan",
            "down,0,inf",
            "down,0,?",
        ]:
            with self.subTest(bad=bad):
                rows = read_sweep(StringIO(example.replace("down,0,4.02", bad)))
                with self.assertRaisesRegex(ValueError, "line 11"):
                    record(self.db, "bad", "TT-607", "2026-05-31", "REF", 0.05, rows)
                self.assertFalse(self.db.in_transaction)
                for table in ("reading", "calibration"):
                    self.assertEqual(
                        self.db.execute(f"SELECT count(*) FROM {table}").fetchone()[0],
                        0,
                    )

    def test_example_import(self):
        with Path(__file__).with_name("sweep.csv").open(newline="") as source:
            record(
                self.db, "ok", "TT-607", "2026-05-31", "REF", 0.05, read_sweep(source)
            )
        self.assertEqual(
            self.db.execute("SELECT count(*) FROM reading").fetchone()[0], 10
        )

    def test_all_queue_states(self):
        seed(self.db)
        rows = queue(self.db, "2026-06-01")
        self.assertEqual(
            [r["status"] for r in rows],
            ["FAIL", "REVIEW", "NO HISTORY", "OVERDUE", "DUE SOON", "CURRENT"],
        )
        self.assertEqual(rows[-1]["bias_change_pct"], 0.14)
        self.assertEqual(rows[-1]["hysteresis_pct"], 0.04)

    def test_transaction_rollback(self):
        for rows in [
            sweep()[:-1],
            sweep() + [sweep()[0]],
            [("up", 10, 12)] + sweep()[1:],
        ]:
            with self.assertRaises(sqlite3.IntegrityError):
                record(self.db, "r", "PT-101", "2026-04-03", "REF", 0.05, rows)
            self.assertEqual(
                self.db.execute("SELECT count(*) FROM reading").fetchone()[0], 0
            )

    def test_limits(self):
        for i, (error, outcome) in enumerate(
            [(0.45, "PASS"), (-0.55, "REVIEW"), (0.551, "FAIL")]
        ):
            record(
                self.db,
                str(i),
                "PT-101",
                f"2026-03-0{i + 1}",
                "REF",
                0.05,
                sweep(error),
            )
            row = self.db.execute(
                "SELECT verdict FROM latest WHERE tag='PT-101'"
            ).fetchone()
            self.assertEqual(row[0], outcome)

    def test_read_only_history(self):
        seed(self.db)
        for sql in [
            "UPDATE instrument SET interval_days=90",
            "DELETE FROM calibration",
            "UPDATE reading SET measured_ma=10",
            "INSERT OR REPLACE INTO reading VALUES('DEMO-0','up',0,5)",
            "INSERT OR REPLACE INTO instrument VALUES('PT-101','bar',0,20,.1,30)",
        ]:
            with self.assertRaises(sqlite3.IntegrityError), self.db:
                self.db.execute(sql)

    def test_no_orphans(self):
        with self.assertRaises(sqlite3.IntegrityError), self.db:
            self.db.execute("INSERT INTO reading VALUES('orphan','up',25,8)")

    def test_invalid_metadata(self):
        for tag, day in [("MISSING", "2026-02-02"), ("PT-101", "2026-02-30")]:
            with self.assertRaises(sqlite3.IntegrityError):
                record(self.db, "r", tag, day, "REF", 0.05, sweep())

    def test_latest_by_date_not_insertion(self):
        for i, day in enumerate(["2026-04-05", "2026-01-12"]):
            record(self.db, str(i), "TT-302", day, "REF", 0.05, sweep(i))
        item = self.db.execute("SELECT * FROM latest WHERE tag='TT-302'").fetchone()
        self.assertEqual(item["run_id"], "0")
        self.assertEqual(item["bias_change_pct"], -1)
        self.assertEqual(
            self.db.execute(
                "SELECT input_value FROM point_error WHERE point_pct=50"
            ).fetchone()[0],
            50,
        )
