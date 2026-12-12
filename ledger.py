"""Calibration ledger. The demo uses a temporary database unless --db is given."""

import argparse
import csv
import math
import sqlite3
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parent


def connect(path=":memory:"):
    db = sqlite3.connect(path)
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA foreign_keys=ON")
    return db


def initialize(db):
    db.executescript((ROOT / "schema.sql").read_text())
    with db:
        db.executemany(
            "INSERT INTO instrument VALUES (?,?,?,?,?,?)",
            [
                ("PT-101", "bar", 0, 100, 0.5, 180),
                ("LT-204", "m", 0, 5, 0.5, 90),
                ("TT-302", "degC", -50, 150, 0.5, 180),
                ("FT-410", "L/min", 0, 200, 0.5, 180),
                ("PT-506", "bar", -1, 9, 0.5, 365),
                ("TT-607", "degC", 0, 80, 0.5, 90),
            ],
        )


def record(db, run_id, tag, day, reference, uncertainty, rows):
    """The caller supplies a clean connection. Insert all ten readings or none."""
    if db.in_transaction:
        raise ValueError("record requires a clean transaction boundary")
    with db:
        db.executemany(
            "INSERT INTO reading VALUES (?,?,?,?)", ((run_id, *point) for point in rows)
        )
        db.execute(
            "INSERT INTO calibration VALUES (?,?,?,?,?)",
            (run_id, tag, day, reference, uncertainty),
        )


def seed(db):
    runs = [
        ("PT-101", "2025-12-01", 0.04),
        ("PT-101", "2026-05-01", 0.18),
        ("LT-204", "2026-05-12", 0.60),
        ("TT-302", "2026-04-17", 0.46),
        ("FT-410", "2025-10-01", -0.15),
        ("PT-506", "2025-06-15", 0.12),
    ]
    for index, (tag, day, bias) in enumerate(runs):
        rows = [
            (d, p, round(4 + 0.16 * (p + bias + h), 6))
            for d, h in [("up", -0.02), ("down", 0.02)]
            for p in range(0, 101, 25)
        ]
        record(db, f"DEMO-{index}", tag, day, "SIM-01", 0.05, rows)


def queue(db, as_of):
    return db.execute(
        (ROOT / "queue.sql").read_text(),
        {"as_of": date.fromisoformat(as_of).isoformat()},
    ).fetchall()


def read_sweep(source):
    """Stream a three-column sweep so a late error aborts the transaction."""
    rows = csv.reader(source, strict=True)
    if next(rows, None) != ["direction", "point_pct", "measured_ma"]:
        raise ValueError("expected direction,point_pct,measured_ma")
    for row in rows:
        if len(row) != 3:
            raise ValueError(f"line {rows.line_num}: expected 3 fields, got {len(row)}")
        direction, point, current = row
        try:
            point = int(point)
            current = float(current)
        except ValueError as exc:
            raise ValueError(f"line {rows.line_num}: invalid point or current") from exc
        if not math.isfinite(current):
            raise ValueError(f"line {rows.line_num}: current must be finite")
        yield direction, point, current


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", default=":memory:")
    parser.add_argument(
        "--init", action="store_true", help="Create schema and demo registry"
    )
    parser.add_argument("--seed", action="store_true", help="Add sample runs once")
    parser.add_argument(
        "--as-of", default="2026-06-01", help="Due-date comparison, YYYY-MM-DD"
    )
    parser.add_argument("--import-csv", type=Path)
    parser.add_argument("--run", nargs=5, metavar=("ID", "TAG", "DAY", "REF", "U_PCT"))
    args = parser.parse_args()
    if bool(args.import_csv) != bool(args.run):
        parser.error("provide both --import-csv and --run")
    db = connect(args.db)
    if args.init or args.db == ":memory:":
        initialize(db)
    if args.seed or (args.db == ":memory:" and not args.run):
        seed(db)
    if args.run:
        try:
            with args.import_csv.open(newline="", encoding="utf-8-sig") as source:
                record(db, *args.run, read_sweep(source))
        except (
            ValueError,
            csv.Error,
            sqlite3.IntegrityError,
            OSError,
            OverflowError,
        ) as exc:
            parser.error(f"cannot import {args.import_csv}: {exc}")
    results = queue(db, args.as_of)
    for row in [results[0].keys(), *results] if results else []:
        print(
            "  ".join(f"{str(x) if x is not None else '-':<15}" for x in row).rstrip()
        )
    db.close()


if __name__ == "__main__":
    main()
