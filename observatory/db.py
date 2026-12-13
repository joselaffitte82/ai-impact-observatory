"""Append-only SQLite store."""
import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DB_PATH = ROOT / "db" / "observatory.sqlite"


def now():
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def connect(path=DB_PATH):
    con = sqlite3.connect(path)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA foreign_keys = ON")
    return con


def init(con):
    con.executescript((ROOT / "db" / "schema.sql").read_text())
    cat = json.loads((ROOT / "catalogue" / "catalogue.json").read_text())
    for k in cat["kpis"]:
        con.execute(
            """INSERT OR REPLACE INTO kpis VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (k["id"], k["pillar"], k["KPI"], 1 if k["core"] == "Y" else 0, k["unit"], k["direction"],
             k["definition"], k["source name"], k["source URL"], k["geography"], k["update frequency"],
             k["leading/lagging"], k["data_type"], k["confidence"], k["ai_causality (typical)"],
             k["history available since"], k["known biases / limitations"]))
    con.commit()


KEY = ("kpi_id", "period", "geography", "breakdown")


def append(con, row, collector, run_log):
    """Insert an observation if it is new or a revision. Never overwrites.

    Returns 'new', 'revision' or 'same'."""
    cur = con.execute(
        """SELECT value, unit FROM latest_observations
           WHERE kpi_id=? AND period=? AND geography=? AND breakdown=?""",
        (row["kpi_id"], row["period"], row["geography"], row.get("breakdown", "")))
    prev = cur.fetchone()
    if prev is not None and abs(prev["value"] - row["value"]) < 1e-9 and prev["unit"] == row["unit"]:
        return "same"
    status = "revision" if prev is not None else "new"
    con.execute(
        """INSERT INTO observations (kpi_id, period, value, unit, geography, breakdown, source_url,
           retrieved_at, vintage, data_type, verification, ai_causality, confidence, collector, note)
           VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
        (row["kpi_id"], row["period"], float(row["value"]), row["unit"], row["geography"],
         row.get("breakdown", ""), row["source_url"], now(), row.get("vintage") or now()[:10],
         row["data_type"], row["verification"], row["ai_causality"], row["confidence"], collector,
         row.get("note", "")))
    if status == "revision":
        run_log.append(f"revision {row['kpi_id']} {row['geography']} {row['period']}: {prev['value']} -> {row['value']}")
    return status
