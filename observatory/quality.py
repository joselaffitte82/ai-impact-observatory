"""Phase 2/10 – validation, alerts and changelog."""
import json
import statistics
from collections import defaultdict
from datetime import date

from .db import now

FREQ_DAYS = {"daily": 2, "weekly": 10, "monthly": 45, "biweekly": 25, "fortnightly": 25, "quarterly": 110,
             "semi-annual": 200, "bi-monthly": 75, "annual": 400}


def _series(con):
    s = defaultdict(list)
    for r in con.execute("SELECT * FROM latest_observations ORDER BY period"):
        s[(r["kpi_id"], r["geography"], r["breakdown"])].append(dict(r))
    return s


def period_end(p):
    y = int(p[:4])
    if len(p) == 4:
        return date(y, 12, 31)
    if "Q" in p:
        q = int(p[-1])
        return date(y, 3 * q, 28)
    if len(p) == 7:
        return date(y, int(p[5:7]), 28)
    return date(y, int(p[5:7]), int(p[8:10]))


def validate(con, run_id, today=None):
    today = today or date.today()
    issues = []
    kpis = {r["kpi_id"]: dict(r) for r in con.execute("SELECT * FROM kpis")}
    for key, rows in _series(con).items():
        kid = key[0]
        units = {r["unit"] for r in rows}
        if len(units) > 1:
            issues.append((kid, "unit_mismatch", f"{key[1]} {key[2]}: {sorted(units)}"))
        vals = [r["value"] for r in rows]
        if len(vals) >= 8:
            diffs = [b - a for a, b in zip(vals, vals[1:])]
            sd = statistics.pstdev(diffs[:-1]) or 0
            if sd and abs(diffs[-1] - statistics.mean(diffs[:-1])) > 2.0 * sd:
                issues.append((kid, "trend_deviation", f"{key[1]}: last change {diffs[-1]:+.2f} vs sd {sd:.2f}"))
        freq = (kpis.get(kid, {}).get("update_frequency") or "").lower()
        lim = max((d for f, d in FREQ_DAYS.items() if f in freq), default=None)
        if lim:
            age = (today - period_end(rows[-1]["period"])).days
            if age > lim * 1.5 + 120:  # allow publication lag
                issues.append((kid, "stale_source", f"{key[1]}: last period {rows[-1]['period']} ({age} days)"))
    for kid, kind, detail in issues:
        con.execute("INSERT INTO anomalies VALUES (?,?,?,?,?)", (run_id, kid, kind, detail, now()))
    con.commit()
    return issues


def changelog(con, changes, limit=10):
    """Most significant movements between the last two observations of each primary series."""
    kpis = {r["kpi_id"]: dict(r) for r in con.execute("SELECT * FROM kpis")}
    s = _series(con)
    items = []
    for kid, c in changes.items():
        rows = s.get((kid, c["geo"], ""), [])
        if len(rows) < 2:
            continue
        a, b = rows[-2], rows[-1]
        if a["value"] == 0:
            continue
        rel = (b["value"] - a["value"]) / abs(a["value"])
        k = kpis[kid]
        weight = (2 if k["core"] else 1)
        verb = "rose" if rel > 0 else "fell"
        unit = b["unit"]
        text = (f"{k['name']} ({c['geo']}) {verb} from {fmt(a['value'])} ({a['period']}) to "
                f"{fmt(b['value'])} ({b['period']}), {unit}.")
        items.append(dict(kpi_id=kid, text=text, rel=rel, score=abs(rel) * weight, source=b["source_url"],
                          data_type=b["data_type"], confidence=b["confidence"], causality=b["ai_causality"]))
    items.sort(key=lambda i: -i["score"])
    return items[:limit]


def fmt(v):
    if abs(v) >= 1000:
        return f"{v:,.0f}"
    return f"{v:.1f}".rstrip("0").rstrip(".") if v != int(v) else f"{int(v)}"


def alerts(issues):
    return [dict(kpi_id=k, kind=t, detail=d) for k, t, d in issues if t in ("trend_deviation", "stale_source")]


def log_run(con, run_id, started, stage, ok, failed, new, rev, log):
    con.execute("INSERT OR REPLACE INTO runs VALUES (?,?,?,?,?,?,?,?,?)",
                (run_id, started, now(), stage, ok, failed, new, rev, json.dumps(log)))
    con.commit()
