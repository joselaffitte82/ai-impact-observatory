"""Phase 4 – scoring.

Method (all parameters in config.json, editable):
1. Each scored KPI gets one primary series: breakdown '' and the first geography
   available in GEO_PRIORITY. Annual value = last observation of each calendar year
   (no interpolation, no forward-fill).
2. Baseline = 2022 if observed; otherwise the latest year <= 2022; otherwise the first
   year observed (flagged short_history).
3. Change vs baseline x = ln(v_t / v_b) (or ln(1 + relative change) when a value is <= 0),
   capped at +/- log_change_cap.
4. Orientation: risk pillars -> + means more adverse; benefit pillar -> + means more benefit.
5. Weight = base (core/non-core) x confidence multiplier. KPIs whose direction is neutral,
   context, ambiguous or event get zero weight.
6. Pillar score, chain-linked: the first scored year is 100 * exp(sum(w*o*x) / sum(w)).
   Each later year moves from the previous scored year by the weighted mean change of the
   KPIs observed in BOTH years (like-for-like), so KPIs entering or leaving the basket do not
   move the score. Each step needs >= min_kpis_per_pillar_year KPIs and at least one that is
   not a vendor estimate or news-derived value. With no comparable set the year is re-based
   and flagged.
7. Risk index: needs >= min_pillars_risk_index scored pillars; chain-linked the same way on
   pillars scored in both years (>= min_common_pillars_risk_link). Benefit index = P8.
   Never merged into one score.
"""
import json
import math
from collections import defaultdict

GEO_PRIORITY = ["GLOBAL", "EU", "US", "UK", "DE", "FR", "ES", "BE", "IT", "NL", "IE", "CN"]
WEAK_TYPES = {"vendor_estimate", "news_derived"}


def pillar_code(pillar_label):
    return "C" if pillar_label.startswith("Context") else pillar_label[:2]


def is_scored(direction, pillar):
    d = direction.lower()
    if pillar == "C":
        return False
    return not d.startswith(("neutral", "context", "ambiguous", "event"))


def higher_is_good(direction):
    d = direction.lower().split("(")[0]
    if d.startswith("shorter"):
        return True  # e.g. doubling time: longer = slower = 'better' for risk exposure
    if d.startswith("lower") and "better" in d:
        return False
    if d.startswith("higher") and "better" in d:
        return True
    return False


def year_of(period):
    return int(period[:4])


def annualise(rows):
    """rows sorted by period -> {year: (value, period, data_type)} using the last obs of each year."""
    out = {}
    for r in sorted(rows, key=lambda r: r["period"]):
        out[year_of(r["period"])] = (r["value"], r["period"], r["data_type"])
    return out


def kpi_changes(con, cfg):
    sc = cfg["scoring"]
    kpis = {r["kpi_id"]: dict(r) for r in con.execute("SELECT * FROM kpis")}
    obs = defaultdict(list)
    for r in con.execute("SELECT * FROM latest_observations"):
        obs[(r["kpi_id"], r["geography"], r["breakdown"])].append(dict(r))
    result = {}
    for kid, k in kpis.items():
        p = pillar_code(k["pillar"])
        scored = is_scored(k["direction"], p)
        geo = next((g for g in GEO_PRIORITY if (kid, g, "") in obs), None)
        if geo is None:
            continue
        ann = annualise(obs[(kid, geo, "")])
        years = sorted(ann)
        if len(years) < 2:
            scored_here = False  # a single year carries no trend: shown, not scored
        else:
            scored_here = scored
        base = 2022 if 2022 in ann else max([y for y in years if y <= 2022], default=years[0])
        short = base > 2022 or base not in ann
        vb = ann[base][0]
        good = higher_is_good(k["direction"])
        if p == "P8":
            orient = 1 if good else -1
        else:
            orient = -1 if good else 1
        xs = {}
        for y in years:
            if y < base:
                continue
            v = ann[y][0]
            if vb == 0:
                continue
            if v > 0 and vb > 0:
                x = math.log(v / vb)
            else:
                rel = max(-0.9, min(9.0, (v - vb) / abs(vb)))
                x = math.log(1 + rel)
            xs[y] = max(-sc["log_change_cap"], min(sc["log_change_cap"], x))
        w = (sc["core_weight"] if k["core"] else sc["noncore_weight"]) * sc["confidence_multipliers"].get(k["confidence"], 0)
        result[kid] = dict(kpi_id=kid, conf=sc["confidence_multipliers"].get(k["confidence"], 0), pillar=p, geo=geo, base=base, short_history=short, orient=orient,
                           weight=w if scored_here else 0.0, scored=scored_here, scorable=scored, x=xs,
                           weak={y: ann[y][2] in WEAK_TYPES for y in ann}, values={y: ann[y][0] for y in ann})
    return result


def _wmean(pairs):
    W = sum(w for w, _ in pairs)
    return sum(w * v for w, v in pairs) / W


def pillar_scores(changes, cfg, weights=None):
    """Chain-linked scores.

    First scored year: level = weighted mean of each KPI's oriented change vs its own baseline.
    Later years: level = previous scored level + weighted mean of the change between the two
    years, using only KPIs observed in BOTH years (like-for-like). If no comparable set exists,
    the year is re-based on its own KPIs and flagged 'rebased' (not comparable with earlier years).
    """
    sc = cfg["scoring"]
    pw = weights or cfg["pillar_weights"]
    min_k = sc["min_kpis_per_pillar_year"]
    by_p = defaultdict(list)
    for c in changes.values():
        if c["scored"] and c["weight"] > 0:
            by_p[c["pillar"]].append(c)

    def valid(items, y):
        return len(items) >= min_k and (not sc["vendor_news_alone_cannot_score"] or any(not c["weak"].get(y, False) for c in items))

    out = {}
    for p, cs in by_p.items():
        prev = None
        for y in sorted({y for c in cs for y in c["x"]}):
            items = [c for c in cs if y in c["x"]]
            ids = [c["kpi_id"] for c in items]
            common = [c for c in items if prev is not None and prev in c["x"]]
            if prev is not None and valid(common, y):
                lg = out[(p, prev)]["log"] + _wmean([(c["weight"], c["orient"] * (c["x"][y] - c["x"][prev])) for c in common])
                method, link = "linked", [c["kpi_id"] for c in common]
            elif valid(items, y):
                lg = _wmean([(c["weight"], c["orient"] * c["x"][y]) for c in items])
                method, link = ("level" if prev is None else "rebased"), []
            else:
                out[(p, y)] = dict(score=None, n=len(items), kpis=ids, reason="insufficient data")
                continue
            conf = sum(c["conf"] for c in items) / len(items)
            out[(p, y)] = dict(score=round(100 * math.exp(lg), 1), n=len(items), kpis=ids, log=lg, method=method,
                               link_from=prev if method == "linked" else None, link_kpis=link, confidence=round(min(1.0, conf), 2))
            prev = y
    # composite risk index, chain-linked on pillars scored in both years
    risk = [p for p, m in pw.items() if m["index"] == "risk"]
    tot = sum(pw[p]["weight"] for p in risk)
    min_p = sc.get("min_pillars_risk_index", 3)
    min_link = sc.get("min_common_pillars_risk_link", 2)
    prev = None
    for y in sorted({y for (_, y) in out}):
        used = [p for p in risk if out.get((p, y), {}).get("score") is not None and pw[p]["weight"] > 0]
        if len(used) < min_p:
            continue
        common = [p for p in used if prev is not None and out.get((p, prev), {}).get("score") is not None]
        if prev is not None and len(common) >= min_link:
            lg = out[("RISK", prev)]["log"] + _wmean([(pw[p]["weight"], out[(p, y)]["log"] - out[(p, prev)]["log"]) for p in common])
            method = "linked"
        else:
            lg = _wmean([(pw[p]["weight"], out[(p, y)]["log"]) for p in used])
            method, common = ("level" if prev is None else "rebased"), []
        out[("RISK", y)] = dict(score=round(100 * math.exp(lg), 1), n=len(used), kpis=used, log=lg, method=method,
                                link_from=prev if method == "linked" else None, link_kpis=common,
                                coverage=round(sum(pw[p]["weight"] for p in used) / tot, 2))
        prev = y
    return out


def run(con, cfg, run_id):
    ch = kpi_changes(con, cfg)
    ps = pillar_scores(ch, cfg)
    for (p, y), r in ps.items():
        con.execute("INSERT OR REPLACE INTO scores VALUES (?,?,?,?,?,?,?,?)",
                    (run_id, p, "benefit" if p == "P8" else "risk", y, r["score"], r["n"],
                     r.get("confidence", r.get("coverage")), json.dumps(r["kpis"])))
    con.commit()
    return ch, ps
