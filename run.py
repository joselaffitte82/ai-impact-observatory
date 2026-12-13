#!/usr/bin/env python3
"""AI Impact Observatory – command line.

  python run.py all            # collect -> news -> validate -> score -> build dashboard
  python run.py collect        # statistics collectors only (monthly cadence)
  python run.py news           # news & press signals only (weekly cadence)
  python run.py build          # rebuild dashboard from the database
  python run.py all --offline  # no network: curated values + cached files only
"""
import json
import sys
from datetime import datetime, timezone

from observatory import db, news, quality, scoring
from observatory.collectors import REGISTRY, CollectorError
from observatory.dashboard import build

CFG = json.loads((db.ROOT / "config.json").read_text())


def collect(con, log, offline):
    ok = failed = new = rev = 0
    for name, fn in REGISTRY.items():
        try:
            if name == "indeed" and offline:
                rows = fn(CFG, offline_path=db.ROOT / "data" / "raw" / "indeed_AI_posting.csv")
            elif offline and name != "manual":
                log.append(f"{name}: skipped (offline)")
                continue
            else:
                rows = fn(CFG)
        except CollectorError as e:
            failed += 1
            log.append(f"{name}: FAILED – {e}")
            continue
        ok += 1
        for r in rows:
            st = db.append(con, r, name, log)
            new += st == "new"
            rev += st == "revision"
        log.append(f"{name}: {len(rows)} rows read")
    con.commit()
    return ok, failed, new, rev


def main(argv):
    stage = argv[1] if len(argv) > 1 else "all"
    offline = "--offline" in argv
    run_id = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    started = db.now()
    con = db.connect()
    db.init(con)
    log, ok, failed, new, rev = [], 0, 0, 0, 0
    if stage in ("all", "collect"):
        ok, failed, new, rev = collect(con, log, offline)
    if stage in ("all", "news"):
        n_seed = news.seed(con)
        log.append(f"news seed: {n_seed} new events")
        if not offline:
            news.run(con, CFG, log)
    issues = quality.validate(con, run_id)
    log.append(f"validation: {len(issues)} issues")
    changes, scores = scoring.run(con, CFG, run_id)
    path = build(con, CFG, changes, scores, quality.changelog(con, changes), quality.alerts(issues), run_id)
    log.append(f"dashboard: {path}")
    quality.log_run(con, run_id, started, stage, ok, failed, new, rev, log)
    print("\n".join(log))


if __name__ == "__main__":
    main(sys.argv)
