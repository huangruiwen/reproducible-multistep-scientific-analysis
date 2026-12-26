#!/usr/bin/env python3
"""Generate a synthetic SQLite database for the demo (text-only submission safe)."""
import sqlite3
import sys
from pathlib import Path


def main():
    dst = Path(sys.argv[1] if len(sys.argv) > 1 else "demo.db")
    if dst.exists():
        dst.unlink()
    con = sqlite3.connect(dst)
    con.execute("CREATE TABLE measurements (sample_id TEXT, treatment TEXT, response_mg_L REAL, temperature_C REAL)")
    rows = [
        ("S01", "control", 10.2, 20.0), ("S02", "control", 10.8, 20.1),
        ("S03", "control", 9.9, 19.9), ("S04", "control", None, 20.0),
        ("S05", "low", 14.1, 20.2), ("S06", "low", 13.7, 20.0),
        ("S07", "low", 14.4, 19.8), ("S08", "low", 14.0, 20.1),
        ("S09", "high", 18.5, 20.0), ("S10", "high", 19.2, 20.3),
        ("S11", "high", 99.9, 20.1), ("S12", "high", 18.9, 19.9),
    ]
    con.executemany("INSERT INTO measurements VALUES (?,?,?,?)", rows)
    con.commit()
    con.close()
    print(str(dst))


if __name__ == "__main__":
    main()
