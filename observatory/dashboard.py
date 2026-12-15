"""Phase 5 – builds dashboard/index.html: one self-contained page (data embedded as JSON)."""
import json
from collections import defaultdict

from .db import ROOT
from .scoring import pillar_code


# Display in metric (European) units. Stored values stay exactly as published by the source;
# conversion happens only here, and each converted point says so in its note.
METRIC = {
    "bn gallons": ("bn litres", 3.785411784, "US gallons"),
    "gallons": ("litres", 3.785411784, "US gallons"),
    "m gallons": ("m litres", 3.785411784, "US gallons"),
    "miles": ("km", 1.609344, "miles"),
}


def to_metric(unit, pts):
    conv = METRIC.get(unit)
    if not conv:
        return unit, pts
    new_unit, f, src_unit = conv
    out = []
    for p in pts:
        q = list(p)
        q[1] = round(p[1] * f, 2)
        q[7] = "; ".join(x for x in [p[7], f"converted from {p[1]:g} {unit} ({src_unit}) as published"] if x)
        out.append(q)
    return new_unit, out


def payload(con, cfg, changes, scores, changelog, alerts, run_id):
    cat = json.loads((ROOT / "catalogue" / "catalogue.json").read_text())
    kpis = []
    for k in cat["kpis"]:
        kpis.append(dict(id=k["id"], p=pillar_code(k["pillar"]), pl=k["pillar"], name=k["KPI"], core=k["core"] == "Y",
                         unit=k["unit"], dir=k["direction"], def_=k["definition"], src=k["source name"],
                         url=k["source URL"], geo=k["geography"], freq=k["update frequency"], timing=k["leading/lagging"],
                         dtype=k["data_type"], conf=k["confidence"], caus=k["ai_causality (typical)"],
                         since=k["history available since"], bias=k["known biases / limitations"],
                         ver=k["value verified in Phase 1"], latest=k["latest value & date"],
                         base=k["baseline value & date"], main=k.get("main series label", ""),
                         cum=k.get("cumulative") == "Y"))
    series = defaultdict(list)
    grp = defaultdict(list)
    for r in con.execute("SELECT * FROM latest_observations ORDER BY period"):
        grp[(r["kpi_id"], r["geography"], r["breakdown"], r["unit"])].append(
            [r["period"], r["value"], r["data_type"], r["verification"], r["ai_causality"], r["confidence"],
             r["source_url"], r["note"], r["retrieved_at"][:10]])
    for (kid, geo, br, unit), pts in grp.items():
        unit, pts = to_metric(unit, pts)
        series[kid].append(dict(geo=geo, br=br, unit=unit, pts=pts))
    ch = {kid: dict(p=c["pillar"], geo=c["geo"], base=c["base"], short=c["short_history"], o=c["orient"],
                    scored=c["scored"], scorable=c["scorable"], x={str(y): round(x, 4) for y, x in c["x"].items()},
                    weak={str(y): w for y, w in c["weak"].items()}) for kid, c in changes.items()}
    events = []
    for e in con.execute("SELECT * FROM events ORDER BY date"):
        srcs = [dict(name=s["name"], url=s["url"]) for s in
                con.execute("SELECT name, url FROM event_sources WHERE event_id=?", (e["event_id"],))]
        events.append(dict(d=e["date"], t=e["title"], c=e["country"], sec=e["sector"], p=json.loads(e["pillars"]),
                           type=e["event_type"], sev=e["severity"], ver=e["verification"], caus=e["ai_causality"],
                           sent=e["sentiment"], aw=bool(e["ai_washing_flag"]), pr=bool(e["propaganda_flag"]),
                           ann=bool(e["annotate"]), src=srcs))
    runs = [dict(r) for r in con.execute("SELECT * FROM runs ORDER BY run_id DESC LIMIT 12")]
    py_scores = [dict(p=p, y=y, s=r["score"], n=r["n"], k=r["kpis"]) for (p, y), r in scores.items()]
    return dict(run_id=run_id, cfg=dict(pillars=cfg["pillar_weights"], scoring=cfg["scoring"], scope=cfg["scope"]),
                kpis=kpis, series=series, ch=ch, scores=py_scores, events=events, changelog=changelog,
                alerts=alerts, dc=datacenters(), briefs=(json.loads((ROOT / "data" / "briefs.json").read_text(encoding="utf-8")) if (ROOT / "data" / "briefs.json").exists() else []), gaps=cat["gaps"], sources=cat["sources"], coverage=cat["coverage"], runs=runs)


def _ne1(lon, lat, scale, tx, ty):
    """Natural Earth I projection (same formula as d3.geoNaturalEarth1) used to draw data/world_map.json."""
    import math
    l, p = math.radians(lon), math.radians(lat)
    p2 = p * p
    p4 = p2 * p2
    x = l * (0.8707 - 0.131979 * p2 + p4 * (-0.013791 + p4 * (0.003971 * p2 - 0.001529 * p4)))
    y = p * (1.007226 + p2 * (0.015085 + p4 * (-0.044475 + 0.028874 * p2 - 0.005916 * p4)))
    return round(tx + scale * x, 2), round(ty - scale * y, 2)


def datacenters():
    """Epoch AI data-centre sites with projected map positions, plus the world outline and zoom views."""
    f, m = ROOT / "data" / "datacenters.json", ROOT / "data" / "world_map.json"
    if not (f.exists() and m.exists()):
        return None
    dc, wm = json.loads(f.read_text(encoding="utf-8")), json.loads(m.read_text())
    sc, (tx, ty) = wm["scale"], wm["translate"]
    for s in dc["sites"]:
        s["x"], s["y"] = _ne1(s["lon"], s["lat"], sc, tx, ty)
    fe = ROOT / "data" / "datacenters_europe.json"
    eu = json.loads(fe.read_text(encoding="utf-8")) if fe.exists() else {"meta": {}, "sites": []}
    for s in eu["sites"]:
        s["x"], s["y"] = _ne1(s["lon"], s["lat"], sc, tx, ty)

    def view(lon0, lon1, lat0, lat1):
        pts = [_ne1(lo, la, sc, tx, ty) for lo in (lon0, (lon0 + lon1) / 2, lon1) for la in (lat0, (lat0 + lat1) / 2, lat1)]
        xs, ys = [p[0] for p in pts], [p[1] for p in pts]
        return [min(xs), min(ys), max(xs) - min(xs), max(ys) - min(ys)]
    views = {"world": [0, 0, wm["w"], wm["h"]], "na": view(-127, -65, 23, 51), "europe": view(-25, 34, 35, 71), "iberia": view(-10.5, 4.5, 35.5, 44.2),
             "asia": view(90, 152, -40, 47)}
    return dict(meta=dc["meta"], sites=dc["sites"], eu=eu, map=dict(w=wm["w"], h=wm["h"], land=wm["land"], borders=wm["borders"]), views=views)


def export_csv(con):
    """Writes downloads/observatory-data.csv: every current value with its labels and source (one row per value)."""
    import csv
    cat = {k["id"]: k for k in json.loads((ROOT / "catalogue" / "catalogue.json").read_text())["kpis"]}
    out = ROOT / "downloads"
    out.mkdir(exist_ok=True)
    cols = ["kpi_id", "indicator", "pillar", "period", "value", "unit", "geography", "breakdown", "data_type", "verification",
            "ai_causality", "confidence", "source_url", "note", "retrieved_at"]
    with open(out / "observatory-data.csv", "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(cols)
        for r in con.execute("SELECT * FROM latest_observations ORDER BY kpi_id, geography, breakdown, period"):
            k = cat.get(r["kpi_id"], {})
            w.writerow([r["kpi_id"], k.get("KPI", ""), k.get("pillar", ""), r["period"], r["value"], r["unit"], r["geography"],
                        r["breakdown"], r["data_type"], r["verification"], r["ai_causality"], r["confidence"], r["source_url"],
                        r["note"], (r["retrieved_at"] or "")[:10]])
    return out / "observatory-data.csv"


def build(con, cfg, changes, scores, changelog, alerts, run_id):
    export_csv(con)
    data = json.dumps(payload(con, cfg, changes, scores, changelog, alerts, run_id), ensure_ascii=False,
                      separators=(",", ":")).replace("</", "<\\/")
    html = (ROOT / "dashboard" / "template.html").read_text(encoding="utf-8").replace("__DATA__", data)
    out = ROOT / "dashboard" / "index.html"
    out.write_text(html, encoding="utf-8")
    return out
